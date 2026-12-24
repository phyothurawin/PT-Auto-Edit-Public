"""Persistent single-worker queue shared by the Sync Repair window and desktop launcher."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
import uuid

import sync_media as media

HERE = Path(__file__).resolve().parent
FORMATS = {".mp4",".mov",".mkv",".m4v",".webm",".ts",".m2ts",".avi",".flv"}
ACTIVE = ("scanning","checking","writing")
TERMINAL = ("done","clean","cancelled","failed")


def home():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_STATE_HOME") or Path.home()/".local"/"state"
    install = hashlib.sha256(os.fsencode(os.path.normcase(str(HERE.parent)))).hexdigest()[:16]
    return Path(base)/"PT-Auto-Edit"/"Sync Repair"/install


def decision_counts(events):
    return (sum(e["decision"] == "fix" for e in events),
            sum(e["decision"] == "review" for e in events))


def quantity(count,one,many=None):
    return f"{count} {one if count == 1 else many or one+'s'}"


def result_message(events, rendered=False):
    fixes, uncertain = decision_counts(events)
    if rendered:
        message = f"Repaired copy ready. {quantity(fixes,'audio correction')} applied."
    elif fixes:
        message = f"{quantity(fixes,'audio correction')} ready for Fix & render."
    elif events and not uncertain:
        message = "Speech stayed in sync. Original kept."
    elif not events:
        message = "No freeze of 0.65 seconds or longer detected."
    else:
        message = "No confirmed correction."
    if uncertain:
        message += f" {quantity(uncertain,'uncertain section')} kept as recorded."
    return message


class Queue:
    def __init__(self, directory=None):
        self.directory = Path(directory or home())
        self.directory.mkdir(parents=True,exist_ok=True)
        self.file = self.directory/"queue.sqlite"
        with self.db() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
              id TEXT PRIMARY KEY, source TEXT NOT NULL, stamp TEXT NOT NULL, state TEXT NOT NULL,
              pct INTEGER DEFAULT 0, message TEXT DEFAULT '', hold TEXT DEFAULT '', cancel INTEGER DEFAULT 0,
              info TEXT, freezes TEXT, events TEXT, target TEXT, seal TEXT, created REAL NOT NULL)""")
            db.execute("CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY,value INTEGER NOT NULL)")

            for column in ("batch","freeze_count","fixes","uncertain"):
                db.execute(f"ALTER TABLE jobs ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
            for row in db.execute("SELECT id,state,info,freezes,events,target,seal FROM jobs").fetchall():
                state = row["state"]
                if state == "queued" and row["info"] is None:
                    state = "added"
                elif state == "review" or (state == "ready" and not (row["target"] and row["seal"])):
                    state = "scanned"
                events = json.loads(row["events"] or "[]")
                freezes = json.loads(row["freezes"] or "[]")
                message = result_message(events) if state == "scanned" else None
                if state == "added":
                    message = "Choose Start scan when ready."
                db.execute("""UPDATE jobs SET state=?,batch=?,freeze_count=?,fixes=?,uncertain=?,
                              message=coalesce(?,message),pct=CASE WHEN ?='scanned' THEN 100 ELSE pct END WHERE id=?""",
                           (state, int(state != "added"), len(freezes), *decision_counts(events), message, state, row["id"]))
            db.execute("INSERT OR REPLACE INTO settings SELECT 'last_batch',coalesce(max(batch),0) FROM jobs")
            db.execute("PRAGMA user_version=1")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory=sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def add(self, paths):
        ids=[]
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for p in paths:
                path=Path(p).expanduser().resolve()
                if not path.is_file() or path.suffix.lower() not in FORMATS:
                    raise ValueError(f"Choose a video file. {path.name} is unsupported or missing.")
                src, stamp = str(path), media.fingerprint(path)
                collation=" COLLATE NOCASE" if os.name=="nt" else ""
                prior=db.execute("SELECT id FROM jobs WHERE source=?"+collation+" AND stamp=? AND state NOT IN ('failed','cancelled') ORDER BY created DESC LIMIT 1",(src,stamp)).fetchone()
                if prior:
                    ids.append(prior["id"])
                    continue
                key=uuid.uuid4().hex
                db.execute("INSERT INTO jobs(id,source,stamp,state,created) VALUES(?,?,?,'added',?)",
                           (key,src,stamp,time.time()))
                ids.append(key)
        return ids

    def stage_again(self,key):
        """Stage an independent rescan while retaining the original scan and any repaired copy."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            source=db.execute("SELECT source FROM jobs WHERE id=? AND state IN ('scanned','done','clean')",(key,)).fetchone()
            if source is None:
                raise ValueError("Select a finished scan to check again.")
            path=Path(source["source"])
            stamp=media.fingerprint(path)
            pending=db.execute("""SELECT id FROM jobs WHERE source=? AND stamp=? AND state IN
                                  ('added','queued','scanning','checking') ORDER BY created DESC LIMIT 1""",
                               (str(path),stamp)).fetchone()
            if pending:
                return pending["id"]
            new=uuid.uuid4().hex
            db.execute("INSERT INTO jobs(id,source,stamp,state,created) VALUES(?,?,?,'added',?)",
                       (new,str(path),stamp,time.time()))
            return new

    def start_scan(self):
        """Start only staged videos. Additions during an active scan can join it explicitly."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM jobs WHERE state='added' LIMIT 1").fetchone():
                return None
            batch = db.execute("SELECT max(batch) FROM jobs WHERE state IN ('queued','scanning','checking')").fetchone()[0]
            if not batch:
                last = db.execute("SELECT value FROM settings WHERE name='last_batch'").fetchone()[0]
                batch = last + 1
                db.execute("UPDATE settings SET value=? WHERE name='last_batch'", (batch,))
            db.execute("UPDATE jobs SET state='queued',batch=?,message='Waiting to scan' WHERE state='added'", (batch,))
            return batch

    def render_batch(self, batch):
        """Authorize only corrections in this completed scan. Uncertain ranges pass through unchanged."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            scanning = db.execute("SELECT 1 FROM jobs WHERE batch=? AND state IN ('queued','scanning','checking') LIMIT 1",
                                  (batch,)).fetchone()
            if scanning:
                return 0
            return db.execute("""UPDATE jobs SET state='ready',pct=0,hold='',message='Waiting to render'
                                 WHERE batch=? AND state='scanned' AND fixes>0 AND cancel=0""", (batch,)).rowcount

    def all(self):
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT id,source,state,hold,pct,batch,freeze_count,fixes,uncertain FROM jobs ORDER BY created")]
    def get(self,key):
        with self.db() as db:
            r=db.execute("SELECT * FROM jobs WHERE id=?",(key,)).fetchone()
        return dict(r) if r else None
    def update(self,key,**changes):
        allowed={"state","pct","message","hold","cancel","info","freezes","events","target","seal"}
        if not changes or not changes.keys()<=allowed:
            raise ValueError("Invalid queue update.")
        if "events" in changes:
            changes["fixes"], changes["uncertain"] = decision_counts(json.loads(changes["events"] or "[]"))
        if "freezes" in changes:
            changes["freeze_count"] = len(json.loads(changes["freezes"] or "[]"))
        with self.db() as db:
            db.execute("UPDATE jobs SET "+",".join(k+"=?" for k in changes)+" WHERE id=?",(*changes.values(),key))
    def preferences(self):
        with self.db() as db:
            return {"paused":0,"during_export":1,**dict(db.execute("SELECT name,value FROM settings"))}
    def setting(self,name,on):
        if name not in ("paused","during_export"):
            raise ValueError("Unknown Sync Repair preference.")
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(name,int(bool(on))))
    def cancel(self,key):
        with self.db() as db:
            db.execute("UPDATE jobs SET cancel=1, state=CASE WHEN state IN ('added','queued','ready','scanned') THEN 'cancelled' ELSE state END WHERE id=? AND state NOT IN ('clean','done','failed','cancelled')",(key,))
    def retry(self,key):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT events,batch,target,seal FROM jobs WHERE id=? AND state IN ('failed','cancelled')",(key,)).fetchone()
            if not row:
                return
            if row["events"] is None:
                state = "queued" if row["batch"] else "added"
            elif row["target"] and row["seal"] and seal(Path(row["target"])) == row["seal"]:
                state = "done"
            else:
                events = json.loads(row["events"])
                state = "scanned" if any(decision_counts(events)) else "clean"
            db.execute("UPDATE jobs SET cancel=0,hold='',pct=?,message='',state=? WHERE id=?",
                       (100 if state in ("done","clean","scanned") else 0,state,key))

    def review(self,key,index,choice,start,end,delay):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            r=db.execute("SELECT * FROM jobs WHERE id=? AND state IN ('scanned','done','clean')",(key,)).fetchone()
            if not r:
                raise ValueError("This recording is busy or its scan results are unavailable.")
            rows=json.loads(r["events"])
            if choice not in ("fix","keep") or not 0<=index<len(rows):
                raise ValueError("Select a freeze to review.")
            duration=json.loads(r["info"])["duration"]
            previous=media.validate_edits([e for e in rows if e["decision"]=="fix"],duration)
            if choice=="fix":
                rows[index].update(start=float(start),end=float(end),delay=float(delay))
            rows[index]["decision"]=choice
            rows[index]["manual"]=True
            edits=media.validate_edits([e for e in rows if e["decision"]=="fix"],duration)
            fixes, uncertain = decision_counts(rows)
            if r["state"]=="done" and edits==previous:
                db.execute("UPDATE jobs SET events=?,uncertain=?,message=? WHERE id=?",
                           (json.dumps(rows),uncertain,result_message(rows,rendered=True),key))
                return
            # A revised copy is rendered from the original. Keep any earlier file on disk.
            db.execute("""UPDATE jobs SET events=?,fixes=?,uncertain=?,state=?,pct=100,message=?,
                          target=NULL,seal=NULL WHERE id=?""",
                       (json.dumps(rows),fixes,uncertain,"scanned" if fixes or uncertain else "clean",
                        result_message(rows),key))

    def forget(self,key):
        with self.db() as db:
            db.execute("DELETE FROM jobs WHERE id=? AND state IN ('added','scanned','done','clean','failed','cancelled')",(key,))

    def recover(self):
        with self.db() as db:
            db.execute("""UPDATE jobs SET state=CASE WHEN cancel THEN 'cancelled' WHEN state='writing' THEN 'ready' ELSE 'queued' END,hold=''
                          WHERE state IN ('writing','scanning','checking')""")
    def next(self):
        with self.db() as db:
            r=db.execute("SELECT * FROM jobs WHERE state IN ('ready','queued') ORDER BY created LIMIT 1").fetchone()
            return dict(r) if r else None


def lock_worker(directory):
    fp=(directory/"worker.lock").open("a+b")
    try:
        if os.name=="nt":
            import msvcrt
            if fp.tell()==0:
                fp.write(b"0")
                fp.flush()
            fp.seek(0)
            msvcrt.locking(fp.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(fp.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        fp.close()
        return None
    return fp


def launch(worker=False):
    args=[sys.executable,str(HERE/"sync_repair.py")]
    if worker:
        args.append("--worker")
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    if worker:
        flags|=getattr(subprocess,"BELOW_NORMAL_PRIORITY_CLASS",0)
    return subprocess.Popen(args,cwd=HERE,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            creationflags=flags,start_new_session=os.name!="nt")


def exporting():
    http=build_opener(ProxyHandler({}))
    for port in (8765,8771):
        try:
            with http.open(f"http://127.0.0.1:{port}/desktop/export-active",timeout=.35) as response:
                if json.load(response).get("exporting") is True:
                    return True
        except (OSError,ValueError):
            continue
    return False


class Gate:
    def __init__(self,queue,key,export_check=exporting):
        self.queue,self.key,self.export_check=queue,key,export_check
        self.next_check=0
    def __call__(self,process=None):
        if time.monotonic()<self.next_check:
            return
        hold=""
        suspended=False
        try:
            while True:
                row=self.queue.get(self.key)
                if not row or row["cancel"]:
                    raise media.Cancelled()
                prefs=self.queue.preferences()
                why="Queue paused" if prefs["paused"] else ""
                if not why and prefs["during_export"] and self.export_check():
                    why="Paused during PT Auto Edit export"
                if why!=hold:
                    self.queue.update(self.key,hold=why)
                    hold=why
                if not why:
                    break
                if process and not suspended:
                    media.suspend(process,True)
                    suspended=True
                time.sleep(.5)
        finally:
            if suspended:
                media.suspend(process,False)
        self.next_check=time.monotonic()+1.


def next_target(source):
    folder=source.parent/"Sync Fixed"
    folder.mkdir(exist_ok=True)
    p=folder/(source.stem+".mkv")
    n=1
    while p.exists():
        n+=1
        p=folder/f"{source.stem} ({n}).mkv"
    return p


def seal(path):
    if not path.is_file():
        return None
    with path.open("rb") as f:
        size=f.seek(0,2)
        f.seek(0)
        digest=hashlib.sha256(f.read(65536))
        f.seek(max(0,size-65536))
        digest.update(f.read())
    return f"{size}:{digest.hexdigest()}"


def publish(staged, dest):
    if os.name=="nt":
        os.rename(staged,dest)    # Windows refuses to overwrite an existing destination.
    else:
        os.link(staged,dest)
        staged.unlink()


def process(queue, row, gate=None):
    key=row["id"]
    gate=gate or Gate(queue,key)
    path=Path(row["source"])
    def report(state, pct, message):
        queue.update(key,state=state,pct=int(pct),message=message)
    last=(-1,0)
    def progress(low,high):
        def update(value):
            nonlocal last
            n=int(low+(high-low)*value)
            if n!=last[0] and (time.monotonic()-last[1]>.35 or value==1):
                queue.update(key,pct=n)
                last=(n,time.monotonic())
        return update
    partial=None
    audio_work=None
    workspace=queue.directory/"work"/key
    try:
        if row["state"]=="ready" and row["target"] and row["seal"] and seal(Path(row["target"]))==row["seal"]:
            queue.update(key,state="done",pct=100,message=result_message(json.loads(row["events"]), rendered=True),hold="")
            return
        if not path.is_file() or media.fingerprint(path)!=row["stamp"]:
            raise ValueError("The source was moved or changed. Add the current file to the queue again.")
        workspace.mkdir(parents=True,exist_ok=True)
        gate()
        info=json.loads(row["info"]) if row["info"] else media.media(path,gate)
        if row["state"]=="queued":
            report("scanning",0,"Scanning picture for freezes")
            queue.update(key,info=json.dumps(info))
            freezes=json.loads(row["freezes"]) if row["freezes"] is not None else media.freeze_ranges(path,info,workspace,gate,progress(0,55))
            queue.update(key,freezes=json.dumps(freezes))
            report("checking",55,f"Checking speech around {len(freezes)} freeze(s)")
            from sync_analysis import analyze
            events=analyze(path,info,freezes,gate,progress(55,100))
            gate()
            state = "scanned" if any(decision_counts(events)) else "clean"
            # The last progress tick may have been throttled. Honor cancellation at the commit itself.
            with queue.db() as db:
                db.execute("""UPDATE jobs SET state=CASE WHEN cancel THEN 'cancelled' ELSE ? END,
                    message=CASE WHEN cancel THEN 'Cancelled' ELSE ? END,pct=100,events=?,fixes=?,uncertain=?,hold=''
                    WHERE id=?""",(state,result_message(events),json.dumps(events),*decision_counts(events),key))
            return
        events=json.loads(row["events"])
        edits=[e for e in events if e["decision"]=="fix"]
        report("writing",0,"Writing lossless repaired copy")
        target=next_target(path)
        partial=target.parent/f".pt-sync-{key}.partial.mkv"
        partial.unlink(missing_ok=True)
        audio_work=target.parent/f".pt-sync-work-{key}"
        audio_work.mkdir(exist_ok=True)
        media.write_copy(path,info,edits,partial,audio_work,gate,progress(0,99))
        if media.fingerprint(path)!=row["stamp"]:
            raise ValueError("The source changed while this copy was being written. Add the new version.")
        gate()
        if queue.get(key)["cancel"]:
            raise media.Cancelled()
        stamp=seal(partial)
        while True:
            queue.update(key,target=str(target),seal=stamp)
            try:
                publish(partial,target)
                break
            except FileExistsError:
                target=next_target(path)
        report("done",100,result_message(events, rendered=True))
    except media.Cancelled:
        queue.update(key,state="cancelled",message="Cancelled",hold="")
    except Exception as exc:
        queue.update(key,state="failed",message=str(exc) or type(exc).__name__,hold="")
    finally:
        if partial:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
        if audio_work:
            shutil.rmtree(audio_work,ignore_errors=True)
        shutil.rmtree(workspace,ignore_errors=True)


def worker(queue=None):
    queue=queue or Queue()
    if os.name!="nt":
        try:
            os.nice(8)
        except OSError:
            pass
    while True:
        handle=lock_worker(queue.directory)
        if handle is None:
            return
        with handle:
            queue.recover()
            while True:
                row=queue.next()
                if row is None:
                    break
                process(queue,row)
        # Cover the race with an Add/Retry whose worker observed our lock just before release.
        if queue.next() is None:
            return
