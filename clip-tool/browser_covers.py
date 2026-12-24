"""Browser AI final checks. Session metadata belongs to the existing undo backup.
Callers hold server.LOCK except during expensive frame work on a private copy."""
import json
from pathlib import PureWindowsPath
import queue
from collections import OrderedDict
import re
import threading
from uuid import uuid4

import clip
import smart_cover
from shot_index import store_file

_jobs=queue.Queue()
_worker=None
# Only our own thumbnail writes can preserve a checked group's revision.
_revisions={}
_pending=set()
_strips=OrderedDict()
_warming={}


def warm(server,a,p,changes,proof):
    """One low-resolution pass while the extension rereads the checked speech.
    It never writes an edit. Only the matching applied proposal may reuse it."""
    if p["mode"]!="vertical" or not smart_cover.auto_enabled():return
    from browser_edit import apply
    apply(p,changes)
    clip.follow_view_edges(p)
    for n in changes:
        c=list(p["resolved"])[n-1]
        if manual(p["decisions"][c]):continue
        key=(a.out,c)
        if _warming.get(key)==proof or (proof,c) in _strips:continue
        _warming[key]=proof
        _jobs.put((server,a,None,c,(proof,p)))
    _start()


def _start():
    global _worker
    if not _jobs.empty() and not (_worker and _worker.is_alive()):
        _worker=threading.Thread(target=_run,daemon=True,name="Short cover picker")
        _worker.start()


def _warm_one(server,a,c,payload):
    proof,p=payload
    key=(a.out,c)
    with server.LOCK:
        if _warming.get(key)!=proof:return
    try:
        if not smart_cover.auto_enabled():return
        strip=smart_cover.shortlist(p,c)
        with server.LOCK:
            if _warming.get(key)==proof:
                _strips[proof,c]=strip
                while len(_strips)>20:_strips.popitem(last=False)
    except Exception:pass  # capture will rescan on demand
    finally:
        with server.LOCK:
            if _warming.get(key)==proof:_warming.pop(key,None)



def packet_revision(a,revision):
    actual,original=_revisions.get(a.out,(None,None))
    return original if actual==revision else revision


def _path(p,session):
    if not isinstance(session,str) or not re.fullmatch("[a-f0-9-]{32,36}",session):
        raise ValueError("Open Browser AI again.")
    return p.dir/"backups"/("browser-"+session+".json")


def save(path,meta):
    store_file(path,json.dumps(meta,ensure_ascii=False).encode())


def manual(d):
    from editor_export import manual_cover
    return manual_cover(d)


def record(meta,p,changes,proof):
    rows=meta.setdefault("reviews",{})
    for n,(_,report) in changes.items():
        c=list(p["resolved"])[n-1]
        d=p["decisions"][c]
        auto=p["mode"]=="vertical" and smart_cover.auto_enabled() and not manual(d)
        rows[c]=dict(proof=proof,number=n,speech=report["speech"],payoff=report["payoff"],
                     state="queued" if auto else "review",token=uuid4().hex,exclude=[],note="")


def schedule(server,a,session,meta):
    for c,row in meta.get("reviews",{}).items():
        token=row["token"]
        if row["state"]!="queued" or token in _pending:continue
        _pending.add(token)
        _jobs.put((server,a,session,c,token))
    _start()


def _run():
    while True:
        server,a,session,c,token=_jobs.get()
        if session is None:
            try:_warm_one(server,a,c,token)
            finally:_jobs.task_done()
            continue
        try:
            with server.LOCK:
                current=_check(server,a,session,c,token)
                if not current:continue
                p,path,meta,row=current
                exclude=list(row["exclude"])
                strip=_strips.pop((row.get("proof"),c),None)
            info={}
            opts={"ranked_strip":strip} if strip else {}
            cfg=smart_cover.generate(a,p,c,exclude=exclude,eye_report=info,**opts)
            with server.LOCK:
                current=_check(server,a,session,c,token)
                if not current:continue
                p,path,meta,row=current
                d=p["decisions"][c]
                old=d.get("cover",{})
                # Respect an explicit off switch and a one-second-only preference.
                cfg["enabled"]=old.get("enabled",False) if d.get("cover_switch_set") or cfg.get("at_one_second") else True
                cfg.update(text="",text_source="clip")
                d.update(cover=cfg,cover_created=True,generated_cover_snapshot=cfg["snapshot"])
                row.update(info,generated=True,state="review",token=uuid4().hex,note="")
                _save_edit(a,p,path,meta,background=True)
        except (Exception,SystemExit) as exc:
            with server.LOCK:
                try:
                    path=_path(clip.load(a),session)
                    meta=json.loads(path.read_bytes())
                    row=meta["reviews"][c]
                    if row["token"]==token:
                        row.update(state="issue",note=str(exc)[:250],token=uuid4().hex)
                        save(path,meta)
                except (Exception,SystemExit):pass  # project closed, moved or undone
        finally:
            with server.LOCK:_pending.discard(token)
            _jobs.task_done()


def _check(server,a,session,c,token):
    from browser_edit import digest,blocked
    p=clip.load(a)
    path=_path(p,session)
    if not path.is_file():return
    meta=json.loads(path.read_bytes())
    row=meta.get("reviews",{}).get(c)
    if not row or row["token"]!=token or row["state"]!="queued":return
    running=server.EXPORTS.get(a.out,{})
    if not smart_cover.auto_enabled() or blocked(p,c) or manual(p["decisions"][c]):
        row.update(state="review",note="Automatic capture skipped.")
    elif running.get("timer") or (running.get("proc") and running["proc"].poll() is None):
        row.update(state="issue",note="Export in progress. Retry after it finishes.")
    elif digest(p)!=meta["latest"]:
        return
    else:
        return p,path,meta,row
    save(path,meta)


def _save_edit(a,p,path,meta,background=False):
    from browser_edit import digest
    rev=meta["latest"]
    if digest(p)!=rev:raise ValueError("The project changed. Read the clips again.")
    clip.save(a,p)
    meta["latest"]=digest(p)
    if background:_revisions[a.out]=(meta["latest"],packet_revision(a,rev))
    save(path,meta)


def _view(p,c,r):
    d=p["decisions"][c]
    has=bool(p["mode"]=="vertical" and clip.short_covers.exists(d))
    cfg=d.get("cover",{})
    return dict(**r,clip=c,title=clip.raw_name(p,c),has=has,
                headline=(cfg.get("text") or clip.card_title(p,c)) if has else "",
                manual=has and manual(d) and not r.get("generated"),version=str((p.dir/"project.json").stat().st_mtime_ns))


def handle(server,a,p,b):
    from browser_edit import blocked,digest
    action=b["action"]
    path=_path(p,b.get("session"))
    if not path.is_file():return {"rows":[]}
    meta=json.loads(path.read_bytes())
    rows=meta.get("reviews",{})
    auto=p["mode"]=="vertical" and smart_cover.auto_enabled()
    if meta["latest"]!=digest(p):
        raise ValueError("Project changed outside this AI session. Start a new session to protect those edits.")
    if action=="stop-covers":
        for key in list(_warming):
            if key[0]==a.out:_warming.pop(key,None)
        for row in rows.values():
            if row["state"]=="queued":row.update(state="issue",note="Stopped",token=uuid4().hex)
        save(path,meta)
    elif action=="final-check":
        n=b.get("number")
        if type(n)!=int or not 1<=n<=len(p["resolved"]):raise ValueError("Choose a clip from the final checks.")
        c=list(p["resolved"])[n-1]
        row=rows.get(c)
        if not row or row["token"]!=b.get("token") or row["state"]=="queued" or blocked(p,c):
            raise ValueError("Wait for the latest cover and review it again.")
        d=p["decisions"][c]
        choice=b.get("choice")
        if choice=="retry":
            if not auto or manual(d):raise ValueError("Automatic replacement is off or the cover is manual.")
            at=d.get("cover",{}).get("source_time")
            if at is not None and at not in row["exclude"]:row["exclude"].append(at)
            row.update(state="queued",note="",token=uuid4().hex)
        elif choice=="cover_text":
            text=" ".join(str(b.get("title") or "").split())
            if not auto or not clip.short_covers.exists(d) or (manual(d) and not row.get("generated")):
                raise ValueError("Automatic covers must be enabled and manual covers are protected.")
            if not any(ch.isalnum() for ch in text) or len(text)>120:raise ValueError("Use a short cover headline.")
            running=server.EXPORTS.get(a.out,{})
            if running.get("timer") or (running.get("proc") and running["proc"].poll() is None):
                raise ValueError("Wait for the current export to finish.")
            d["cover"].update(text=text,text_source="custom")
            row.update(state="review",note="",token=uuid4().hex)
            _save_edit(a,p,path,meta)
        elif choice=="title":
            title=" ".join(str(b.get("title") or "").split())
            if not any(ch.isalnum() for ch in title) or len(title)>120 or (p["mode"]=="vertical" and len(title.split())>8) or PureWindowsPath(clip.safe_name(title)).is_reserved():
                raise ValueError("Use a plain title, up to eight words for a Short.")
            if any(i!=c and blocked(p,i)!="Excluded" and (clip.tkey(title)==clip.tkey(clip.raw_name(p,i)) or
                   clip.safe_name(title).casefold()==clip.safe_name(clip.raw_name(p,i)).casefold()) for i in p["resolved"]):
                raise ValueError("Another clip already uses that title.")
            running=server.EXPORTS.get(a.out,{})
            if running.get("timer") or (running.get("proc") and running["proc"].poll() is None):
                raise ValueError("Wait for the current export to finish.")
            if manual(d) and not d.get("cover",{}).get("text"):
                d["cover"].update(text=clip.raw_name(p,c),text_source="custom")
            elif not manual(d) and d.get("cover",{}).get("snapshot"):
                d["cover"].update(text="",text_source="clip")
            d["title" if p["mode"]=="vertical" else "name"]=title
            row.update(state="review",note="",token=uuid4().hex)
            _save_edit(a,p,path,meta)
        elif choice in ("match","flag"):
            reason=str(b.get("note") or "").strip()[:300]
            if not reason:raise ValueError("Describe the topic match or what needs attention.")
            if choice=="match" and auto and (not clip.short_covers.exists(d) or row["state"]=="issue"):
                raise ValueError("The requested cover is unavailable. Retry it or flag this clip.")
            row.update(state="matched" if choice=="match" else "flagged",note=reason,token=uuid4().hex)
        else:raise ValueError("Choose a final check action.")
        save(path,meta)
    if action!="stop-covers":schedule(server,a,b["session"],meta)
    return dict(auto=auto,rows=[_view(p,c,r) for c,r in rows.items()])
