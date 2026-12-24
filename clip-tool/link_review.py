"""On-demand visual URL review of the finished vertical composition."""
from argparse import Namespace
from pathlib import Path
from tempfile import NamedTemporaryFile
import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time


import clip
import link_motion
import link_scan
import link_cloud

FLAGS = {"creationflags":getattr(subprocess,"CREATE_NO_WINDOW",0)}
JOBS = {}
# Bare domains use familiar suffixes to avoid treating filenames or release numbers as links.
DOMAIN = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
URL = re.compile(r"(?<![\w@.-])(?:(?:https?://|www\.)"+DOMAIN+r"[a-z]{2,24}|"+DOMAIN+
                 r"(?:com|org|net|edu|gov|co|io|ai|app|dev|me|tv|gg|ly|link|site|tech|tools|xyz|uk|us|ca|de|in|to|pro|info|biz|cloud|live|be|fm|academy|sh|so))"
                 r"(?![\w.-][\w-])(?:[/#?][^\s<>\[\]]*)?",re.I)


def preferences():
    path=clip.APPDATA/"link-ocr.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

def set_preferences(**updates):
    clip.APPDATA.mkdir(parents=True,exist_ok=True)
    write(clip.APPDATA/"link-ocr.json",{**preferences(),**updates})

def folder_setting():
    return preferences().get("folder","")

def cloud_settings(body):
    provider=body.get("provider")
    if provider not in ("local","cloud"):raise ValueError("Choose an OCR provider.")
    token=str(body.get("key") or "").strip()
    if token and (not token.isascii() or not token.isalnum() or len(token)>160):
        raise ValueError("Enter the API key from OCR.space.")
    if body["action"]=="ocr-test":
        token=token or link_cloud.key()
        if not token:raise ValueError("Enter your OCR.space key first.")
        return {"message":link_cloud.test_key(token)}
    if provider=="cloud" and not(token or link_cloud.key()):raise ValueError("Enter your OCR.space key first.")
    if token:link_cloud.credential_env.write("ocr-space",token)
    set_preferences(provider=provider)
    return ocr_status()

def in_folder(folder):
    path = Path(folder)/("tesseract.exe" if os.name=="nt" else "tesseract")
    if not path.is_file():
        raise ValueError("Choose the installation folder containing " + path.name + ".")
    return str(path)


def choose_folder(folder):
    exe = in_folder(folder)
    result = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, errors="replace",
                            timeout=10, **FLAGS)
    if result.returncode or "eng" not in result.stdout.splitlines():
        raise ValueError("Tesseract could not load its English language data. Check the tessdata folder.")
    clip.APPDATA.mkdir(parents=True, exist_ok=True)
    set_preferences(folder=str(Path(folder).resolve()))


def ocr_status():
    folder = folder_setting()
    common={"provider":preferences().get("provider","local"),"configured":bool(link_cloud.key())}
    try:
        return {**common,"path":executable(), "manual":bool(folder), "message":"Selected folder" if folder else "Auto-detected"}
    except ValueError as exc:
        return {**common,"path":folder, "manual":bool(folder), "message":str(exc)}


def executable():
    folder = folder_setting()
    if folder:
        return in_folder(folder)
    found = shutil.which("tesseract")
    if found:
        return found
    for base in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA"):
        for path in ("Tesseract-OCR/tesseract.exe","Programs/Tesseract-OCR/tesseract.exe"):
            candidate = Path(os.environ.get(base,""))/path
            if candidate.is_absolute() and candidate.is_file():
                return str(candidate)
    raise ValueError("Install Tesseract OCR with English language data, then reopen Clip Tool. The setup link is in this panel.")


def read_links(tsv, size):
    """Join punctuation split by OCR, retaining the word boxes that actually form each URL."""
    lines = {}
    for word in csv.DictReader(io.StringIO(tsv),delimiter="\t",quoting=csv.QUOTE_NONE):
        if word["level"]=="5" and word["text"].strip():
            lines.setdefault(tuple(word[k] for k in ("block_num","par_num","line_num")),[]).append(word)
    return word_links(lines.values(),size)

def word_links(lines,size):
    hits=[]
    for words in lines:
        text=""; spans=[]
        for word in words:
            part=word["text"].strip()
            if not part:continue
            if text and text[-1] not in "./:" and part[0] not in "./:":
                text+=" "
            spans.append((len(text),len(text)+len(part),word))
            text+=part
        for match in URL.finditer(text):
            boxes=[w for a,b,w in spans if b>match.start() and a<match.end()]
            x=min(int(w["left"]) for w in boxes);y=min(int(w["top"]) for w in boxes)
            r=max(int(w["left"])+int(w["width"]) for w in boxes);b=max(int(w["top"])+int(w["height"]) for w in boxes)
            margin=max(5,(b-y)*.3)
            rect=[max(0,(x-margin)/size[0]),max(0,(y-margin)/size[1]),
                  min(1,(r+margin)/size[0]),min(1,(b+margin)/size[1])]
            hits.append((match[0].rstrip(".,;:!?)"),rect))
    return hits


def collect(rows, hits, t, step, length):
    for text,box in hits:
        a,b=max(0,t-step),min(length,t+step)
        def distance(row):
            return max(abs(x-y) for x,y in zip(row["previous"],box))
        matches=[row for row in rows if row["text"].casefold()==text.casefold()
                 and 0<t-row["last"]<=step*1.1 and distance(row)<.32]
        old=min(matches,key=distance,default=None)
        if old:
            if distance(old)>.2:old["uncertain"]=True
            old.update(last=t,end=b,previous=box)
            old["observed"].append([t,*box])
        else:
            rows.append(dict(id=str(len(rows)),text=text,box=box,previous=box,start=a,end=b,last=t,
                             sample=t,observed=[[t,*box]],samples=[]))


def write(path,data):
    with NamedTemporaryFile("w",dir=path.parent,encoding="utf-8",delete=False) as tmp:
        json.dump(data,tmp,ensure_ascii=False)
    try:
        for attempt in range(9):
            try:
                os.replace(tmp.name,path)
                break
            except PermissionError:
                if attempt==8:raise
                time.sleep(.02*(attempt+1))
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def stamp(p,c):
    source=Path(p["source"]).stat()
    return [clip.clip_key(p,c,False),source.st_size,source.st_mtime_ns]


def worker(settings):
    a=Namespace(folder=settings["folder"],out=settings["out"])
    folder=Path(settings["cache"]);state=folder/"state.json"
    try:
        p=clip.load(a);c=settings["clip"];step=settings["step"]
        if stamp(p,c)!=settings["stamp"]:raise ValueError("This Short changed. Start the scan again.")
        media=folder/"review.mp4";length=sum(b-a for a,b in clip.eff_segs(p,c))
        if not media.is_file():
            existing=None
            for setting in folder.parent.glob("*/settings.json"):
                candidate=setting.parent/"review.mp4"
                if candidate.is_file() and json.loads(setting.read_text(encoding="utf-8")).get("stamp")==settings["stamp"]:
                    existing=candidate;break
            for h in reversed(p.get("history",[])):
                for row in h["clips"]:
                    candidate=Path(row["file"])
                    if (row["name"]==clip.eff_name(p,c) and isinstance(row["enc"],bool) and candidate.is_file()
                            and row["key"]==clip.clip_key(p,c,row["enc"]) and candidate.stat().st_mtime_ns>=Path(p["source"]).stat().st_mtime_ns):
                        existing=candidate;break
                if existing:break
            if existing:
                try:os.link(existing,media)
                except OSError:
                    copy=folder/"copy.tmp"
                    shutil.copyfile(existing,copy);os.replace(copy,media)
            else:
                cmd=[sys.executable,str(Path(clip.__file__).resolve()),"export",a.folder,"--out",a.out,"--dest",str(folder/"render"),
                     "--clips",json.dumps([c]),"--current","--no-xml","--threads","2","--handoff-key",settings["stamp"][0]]
                subprocess.run(cmd,check=True,**FLAGS)
                os.replace(folder/"render"/(clip.eff_name(p,c)+".mp4"),media)
                shutil.rmtree(folder/"render",ignore_errors=True)
        provider=settings.get("provider","local")
        token=link_cloud.key() if provider=="cloud" else None
        if provider=="cloud" and not token:raise ValueError("Save an OCR.space key in OCR settings.")
        exe=None if provider=="cloud" else settings.get("ocr") or executable()
        cache=folder/"samples.json"
        known=json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else {}
        rows=[];buffer=[];calls=0;reused=0;total=max(1,math.ceil(length*link_scan.RATE))
        every=max(1,round(step*link_scan.RATE))
        def observe(sample,frame):
            nonlocal calls,reused
            # Include size to disambiguate otherwise identical byte streams.
            digest=hashlib.sha256(frame.tobytes()).hexdigest()
            ck=f"{frame.width}x{frame.height}-{digest}"
            if ck in known:
                reused+=1
            else:
                if provider=="cloud":
                    hits=word_links(link_cloud.recognize(frame,token),frame.size)
                else:
                    png=io.BytesIO();frame.save(png,format="PNG",compress_level=1)
                    raw=subprocess.run([exe,"stdin","stdout","-l","eng","--psm","11","tsv"],input=png.getvalue(),
                        capture_output=True,timeout=45,env={**os.environ,"OMP_THREAD_LIMIT":"1"},**FLAGS)
                    if raw.returncode:raise ValueError("Tesseract could not read a frame.")
                    hits=read_links(raw.stdout.decode("utf-8","replace"),frame.size)
                calls+=1;known[ck]=hits
                if provider=="cloud":write(cache,known)
            collect(rows,known[ck],sample,step,length)
            if len(buffer)>1:link_scan.refine(rows,buffer)
        decoded=0;last_sample=-1
        for i,frame in enumerate(link_scan.frames(media)):
            t=i/link_scan.RATE
            if t>=length:break
            decoded+=1;buffer.append((t,link_scan.small(frame)))
            if i%every==0:
                write(state,dict(state="running",message=("OCR.space" if token else "Local OCR")+
                    f" · {calls} OCR calls · {reused} reused · tracking motion",done=i,total=total))
                observe(t,frame);last_sample=i;buffer=buffer[-1:]
            last_frame=frame
        if not decoded:raise ValueError("No review frames could be decoded.")
        if last_sample!=decoded-1:observe((decoded-1)/link_scan.RATE,last_frame)
        if provider=="local":write(cache,known)
        link_scan.finalize(rows)
        result=dict(state="ready",tracking_version=1,rows=rows,length=length,done=decoded,total=decoded,step=step,
                    calls=calls,reused=reused,provider=provider)
        write(folder/"result.json",result);write(state,result)
    except Exception as exc:
        write(state,dict(state="error",message=str(exc)))
        raise


def state(a,job_id):
    job=JOBS.get(a.out)
    if not job or job["id"]!=job_id:raise ValueError("Reopen the link check for this Short.")
    data=json.loads((job["folder"]/"state.json").read_text(encoding="utf-8"))
    if data["state"]=="running" and job["proc"] and job["proc"].poll() is not None:
        data=dict(state="error",message="The scan stopped. Check the scan log and retry.")
    return dict(data,id=job_id,clip=job["clip"])


def start(a,c,fine):
    p=clip.load(a)
    if p["mode"]!="vertical" or p.get("batch") or c not in p["resolved"] or not clip.eff_segs(p,c):
        raise ValueError("Select a Short with kept footage.")
    provider=preferences().get("provider","local")
    mark=stamp(p,c);step=.25 if fine else (1.0 if provider=="cloud" else .5)
    token=hashlib.sha256(json.dumps([4,c,mark,step,provider]).encode()).hexdigest()[:24]
    old=JOBS.get(a.out)
    if old and old["proc"] and old["proc"].poll() is None:
        if old["id"]==token:return state(a,token)
        raise ValueError("Finish or stop the active link scan first.")
    folder=clip.pdir(a)/".cache"/"visible-links"/hashlib.sha256(c.encode()).hexdigest()[:16]/token
    folder.mkdir(parents=True,exist_ok=True)
    settings=dict(folder=a.folder,out=a.out,clip=c,stamp=mark,step=step,cache=str(folder),provider=provider)
    job=dict(id=token,clip=c,stamp=mark,folder=folder,proc=None)
    if (folder/"result.json").is_file() and (folder/"review.mp4").is_file():
        write(folder/"state.json",json.loads((folder/"result.json").read_text(encoding="utf-8")))
    else:
        if provider=="local":settings["ocr"]=executable()
        elif not link_cloud.key():raise ValueError("Save an OCR.space API key first.")
        write(folder/"settings.json",settings)
        write(folder/"state.json",dict(state="running",message="Preparing the composed Short",done=0,total=0))
        with (folder/"scan.log").open("w") as log:
            job["proc"]=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),str(folder/"settings.json")],
                    stdout=log,stderr=log,start_new_session=os.name!="nt",**FLAGS)
    JOBS[a.out]=job
    for other in folder.parent.iterdir():
        file=other/"settings.json"
        if other.is_dir() and other!=folder and file.is_file() and json.loads(file.read_text(encoding="utf-8")).get("stamp")!=mark:
            shutil.rmtree(other,ignore_errors=True)
    return state(a,token)


def stop(a,key):
    data=state(a,key);job=JOBS[a.out];proc=job["proc"]
    if data["state"]=="running" and proc and proc.poll() is None:
        if os.name=="nt":subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True,timeout=10,**FLAGS)
        else:
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
        proc.wait(timeout=10)
        write(job["folder"]/"state.json",dict(state="cancelled",message="Scan stopped."))
    return state(a,key)


def intervals(p,c,start,end):
    clock=0
    for index,s,e in clip.flow(p,c):
        a=max(start,clock);b=min(end,clock+e-s)
        if a<b:yield index,s+a-clock,s+b-clock
        clock+=e-s


def remember(a, data):
    """Publish finished OCR results once, only if the project still matches the scan."""
    if data["state"] != "ready":
        return data
    job = JOBS[a.out]
    if job.get("published"):
        return data
    c = job["clip"]
    p = clip.load(a)
    if c not in p["resolved"] or stamp(p,c) != job["stamp"]:
        raise ValueError("This Short changed during the scan. Check visible links again.")
    review = {key:data[key] for key in ("id","rows","length","step")}
    review["tracking_version"] = data.get("tracking_version", 0)
    review["stamp"] = job["stamp"]
    previous=p["decisions"].get(c,{}).get("link_detection",{})
    if previous.get("stamp")==job["stamp"]:
        extras=[hit for hit in previous.get("rows",[]) if hit.get("single_frame")
                and not any(row["text"].casefold()==hit["text"].casefold() and row["start"]<=hit["sample"]<row["end"]
                            and max(abs(x-y) for x,y in zip(row["box"],hit["box"]))<.04 for row in review["rows"])]
        if extras:
            review["rows"]=[*review["rows"],*extras]
            data={**data,"editor_rows":review["rows"]}
    p["decisions"].setdefault(c,{})["link_detection"] = review
    clip.save(a,p)
    job["published"] = True
    return data


def rebase_rows(rows, old_flow, new_flow, parents):
    """Map output times through the surviving pieces, including repeated source ranges."""
    offsets = {}
    clock = 0
    for index, start, end in old_flow:
        offsets[index] = clock - start
        clock += end - start
    retained = []
    clock = 0
    for index, start, end in new_flow:
        offset = offsets[parents[index]]
        retained.append((offset+start, offset+end, clock))
        clock += end-start
    result = []
    for row in rows:
        spans = []
        path=[]
        sample = None
        for left, right, at in retained:
            lo, hi = max(left,row["start"]), min(right,row["end"])
            if hi <= lo + 1e-6:
                continue
            spans.append((at+lo-left, at+hi-left))
            if row.get("motion"):
                piece=link_motion.slice_points(row["motion"],lo,hi,at-left)
                if path and abs(path[-1][0]-piece[0][0])<1e-6:path[-1][0]-=1e-6
                path.extend(piece)
            if lo <= row["sample"] < hi:
                sample = at+row["sample"]-left
        if spans:
            result.append({**row, **({"motion":path} if path else {}), "start":spans[0][0], "end":spans[-1][1],
                           "sample":sample if sample is not None else sum(spans[0])/2})
    return result


def decisions(a,p,c,b):
    if b.get("editor"):
        result = p["decisions"].get(c,{}).get("link_detection",{})
        if result.get("id") != b["id"] or result.get("stamp") != stamp(p,c):
            raise ValueError("The Short changed. Check visible links again before applying a fix.")
    else:
        result=state(a,b["id"]);job=JOBS[a.out]
        if result["state"]!="ready" or c!=job["clip"] or stamp(p,c)!=job["stamp"]:
            raise ValueError("The Short changed. Scan the current edit before applying fixes.")
    cuts={};masks=[]
    found={row["id"]:row for row in result["rows"]}
    for choice in b["choices"]:
        row=found[choice["id"]];mode=choice["mode"]
        timing = row if b.get("editor") else choice
        start,end=float(timing["start"]),float(timing["end"])
        if mode not in ("cut","cover","blur") or not 0<=start<end<=result["length"]+.00001:
            raise ValueError("Choose a valid review range.")
        clock=start
        for i,s,e in intervals(p,c,start,end):
            if mode=="cut":cuts.setdefault(i,[]).append((s,e))
            else:
                mask=dict(segment=i,start=s,end=e,box=row["box"],mode=mode)
                if row.get("motion"):mask["motion"]=link_motion.slice_points(row["motion"],clock,clock+e-s,s-clock)
                masks.append(mask)
            clock+=e-s
    return cuts,masks


def mask_graph(src,masks,segs,scopes=(),size=None):
    graph=[];cur=src
    for index,mask in enumerate(masks):
        windows=[];clock=0
        for i,(s,e) in enumerate(segs):
            a,b=max(s,mask["start"]),min(e,mask["end"])
            matches=not mask.get("scope") or (i<len(scopes) and scopes[i]==mask["scope"])
            if a<b and matches:windows.append(f"gte(t,{clock+a-s:.6f})*lt(t,{clock+b-s:.6f})")
            clock+=e-s
        if not windows:continue
        enable=":enable='"+"+".join(windows)+"'"
        x,y,r,b=mask["box"];dst=f"[protected_link{index}]"
        points=link_motion.output_points({**mask,"t0":mask["start"],"t1":mask["end"]},segs,scopes)
        if points and size:
            vw,vh=size;w=max(2,min(vw,2*math.ceil((r-x)*vw/2)));h=max(2,min(vh,2*math.ceil((b-y)*vh/2)))
            xx=link_motion.position_expr(points,1,x,vw-w,r-x,vw);yy=link_motion.position_expr(points,2,y,vh-h,b-y,vh)
            graph.append(f";{cur}split[lb{index}][lc{index}];[lc{index}]crop={w}:{h}:0:0,drawbox=0:0:iw:ih:black:fill[patch{index}];[lb{index}][patch{index}]overlay={xx}:{yy}{enable}{dst}")
        else:
            graph.append(f";{cur}drawbox=x=iw*{x:.8f}:y=ih*{y:.8f}:w=ceil(iw*{r-x:.8f})+1:h=ceil(ih*{b-y:.8f})+1:c=black:t=fill{enable}{dst}")
        cur=dst
    return "".join(graph),cur


if __name__=="__main__":
    worker(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
