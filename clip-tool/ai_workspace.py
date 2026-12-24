"""Project-scoped local handoff. The browser never supplies a filesystem path."""
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

import clip
import local_audio_analysis as audio

TEXT={".txt",".md",".json",".srt",".vtt",".csv"}
IMAGES={".jpg",".jpeg",".webp",".png"}
PAGE=12000
MAX=16*1024*1024
GROUPS=("Shared","Generated","Proposals","Covers")


def config():
    return clip.APPDATA/"ai-workspaces.json"


def read_config():
    try:
        return json.loads(config().read_text(encoding="utf8"))
    except FileNotFoundError:
        return {"base":"","projects":{}}


def write(path,data):
    if not isinstance(data,bytes):
        if not isinstance(data,str):
            data=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
        data=data.encode("utf8")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        name=Path(temp.name)
        try:
            temp.write(data)
            temp.close()
            os.replace(name,path)
        finally:
            temp.close()
            name.unlink(missing_ok=True)


def save_config(cfg):
    config().parent.mkdir(parents=True,exist_ok=True)
    write(config(),cfg)


def identity(p):
    key=[os.path.normcase(str(p.dir.resolve())),os.path.normcase(str(Path(p["source"]).resolve())),p["mode"]]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def linked(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st,"st_file_attributes",0)&0x400)


def directory(path):
    if not path.is_dir() or linked(path.lstat()) or path.resolve()!=path:
        raise ValueError("Workspace moved, unavailable or linked. Choose a local folder again.")
    return path


def root_for(cfg,p):
    saved=cfg["projects"].get(identity(p))
    if not saved:return None
    root=directory(Path(saved))
    marker=root/".pt-workspace"
    if not regular(marker) or marker.stat().st_size!=64 or marker.read_text(encoding="ascii")!=identity(p):
        raise ValueError("Workspace identity changed. Choose the original folder.")
    for group in GROUPS:directory(root/group)
    return root


def attach(cfg,p):
    if not cfg["base"]:raise ValueError("Choose a workspace folder first.")
    parent=directory(Path(cfg["base"]))
    label=re.sub(r'[^\w -]+','_',Path(p["source"]).stem)[:44].strip() or "Video"
    name="PT - "+label+" - "+("Shorts" if p["mode"]=="vertical" else "Clips")+" - "+identity(p)[:12]
    root=parent/name
    root.mkdir(exist_ok=True)
    directory(root)
    marker=root/".pt-workspace"
    if any(root.iterdir()):
        if not regular(marker) or marker.read_text(encoding="ascii")!=identity(p):
            raise ValueError("That directory already contains unrelated files. Choose another location.")
    else:
        write(marker,identity(p))
    for group in GROUPS:
        (root/group).mkdir(exist_ok=True)
        directory(root/group)
    cfg["projects"][identity(p)]=str(root)
    save_config(cfg)
    return root


def regular(f):
    try:st=f.lstat()
    except FileNotFoundError:return False
    return stat.S_ISREG(st.st_mode) and not linked(st) and st.st_nlink==1


def files(root):
    for group in GROUPS:
        for f in sorted((root/group).iterdir(),key=lambda f:f.name.casefold()):
            if (f.name.startswith((".","~")) or f.suffix.lower() not in TEXT|IMAGES
                    or re.search(r'(?i)(^|[._ -])(env|credentials?|secrets?|api[ _-]?keys?|tokens?|passwords?)([._ -]|$)',f.name)
                    or not regular(f)):continue
            yield group+"/"+f.name,f


def read_file(root,b):
    f=dict(files(root)).get(b.get("file"))
    if not f:raise ValueError("Choose a listed workspace file. Refresh if it changed.")
    with f.open("rb") as stream:
        st=os.fstat(stream.fileno())
        if not os.path.samestat(st,f.lstat()) or not regular(f) or f.resolve()!=f:
            raise ValueError("Only regular workspace files can be opened.")
        data=stream.read(MAX+1)
    if len(data)>MAX:raise ValueError("Preview limit is 16 MB. Split this file into smaller sections.")
    if f.suffix.lower() in IMAGES:
        from PIL import Image
        with Image.open(io.BytesIO(data),formats=["PNG","JPEG","WEBP"]) as image:
            if image.width*image.height>24000000:raise ValueError("Image is too large to preview.")
            image.thumbnail((1280,1280))
            out=io.BytesIO()
            image.convert("RGBA").save(out,"PNG")
            return dict(image=base64.b64encode(out.getvalue()).decode())
    text=data.decode("utf-8-sig")
    if "\x00" in text:raise ValueError("Choose a UTF-8 text file.")
    if b["action"]=="workspace-import":
        if f.parent.name not in ("Shared","Proposals") or f.suffix.lower()!=".json" or len(data)>256000:
            raise ValueError("Choose a decisions JSON under 250 KB in Shared or Proposals.")
        obj=json.loads(text)
        if isinstance(obj,list):obj={"rows":obj}
        if not isinstance(obj,dict) or not isinstance(obj.get("rows"),list) or not 1<=len(obj["rows"])<=5 or not all(isinstance(r,dict) for r in obj["rows"]):
            raise ValueError("Supply an array with one to five Browser AI decisions.")
        return dict(rows=obj["rows"],revision=obj.get("revision"),style=obj.get("style"))
    start=max(0,min(int(b.get("offset",0)),max(0,len(text)-1)))
    query=str(b.get("find",""))[:200]
    if query:
        match=re.compile(re.escape(query),re.I).search(text,start)
        if not match:raise ValueError("No more matches. Search from the beginning.")
        start=match.start()
    return dict(text=text[start:start+PAGE],offset=start,total=len(text),page=PAGE)


def snapshot(p,root,be):
    out=root/"Generated"
    words=be.transcript(p)
    gaps=audio.result(p)
    source=Path(p["source"]).name
    clips=[]
    for n,c in enumerate(p["resolved"],1):
        row=p["resolved"][c]
        clips.append(dict(number=n,title=clip.raw_name(p,c),state=be.blocked(p,c) or "Included",
                          segments=clip.eff_segs(p,c),review=row.get("browser_review")))
    data={"instructions.md":be.instructions.value(be.TASK),
          "decisions.json":dict(source=source,mode=p["mode"],clips=clips)}
    plan=p.dir/"plan.json"
    if regular(plan):data["plan.json"]=plan.read_bytes()
    if words:
        data["words.json"]="[\n"+",\n".join(json.dumps(dict(id=i,text=t,start=s,end=e),ensure_ascii=False) for i,(t,s,e) in enumerate(words))+"\n]"
        data["transcript.txt"]="\n".join(f"[{words[i][1]:.2f}s · #{i}] "+be.text(words,i,i+39) for i in range(0,len(words),40))
    elif p.get("srt") and Path(p["srt"]).is_file() and Path(p["srt"]).suffix.lower()==".srt":
        data["transcript.txt"]="\n".join(f"[{s:.2f}s] {t}" for s,e,t in clip.parse_srt(p["srt"]))
    if gaps:
        data["audio-analysis.json"]=dict(columns=["start_s","end_s","dB","pitch_change_semitones"],gaps=gaps["gaps"])
    for key in ("plan.json","words.json","transcript.txt","audio-analysis.json"):
        if key not in data:(out/key).unlink(missing_ok=True)
    for name,value in data.items():write(out/name,value)
    info=dict(updated=datetime.now(timezone.utc).isoformat(),source=source,clips=len(clips),words=len(words),
              transcript="transcript.txt" in data,audio=bool(gaps),plan="plan.json" in data)
    write(out/"project.json",info)
    return info


def after_check(p,b,proof):
    """Keep checked proposals separate from the committed timeline."""
    try:
        root=root_for(read_config(),p)
        if root is None:return {}
        name=("new-" if b["action"]=="check-new" else "edit-")+proof[:16]+".json"
        write(root/"Proposals"/name,dict(revision=b["revision"],style=b.get("style","Auto"),rows=b["rows"]))
        return {"workspace":"Saved in Proposals/"+name}
    except (OSError,ValueError) as e:
        return {"workspace":"Proposal copy failed. "+str(e)}


def request(server,b):
    import browser_edit as be
    cfg=read_config()
    action=b["action"]
    if action=="workspace-choose":
        selected=b.get("_picked")
        if selected:
            base=directory(Path(selected).resolve())
            if str(base).startswith(chr(92)*2):raise ValueError("Choose a local folder.")
            cfg["base"]=str(base)
            save_config(cfg)
    state=dict(base=cfg["base"],connected=False)
    if not b.get("out") or (action=="workspace-auto" and not cfg["projects"]):return state
    a=server.args_for(b["out"])
    p=clip.load(a)
    if p.get("batch") or p.get("editor_ai_copy"):raise ValueError("Open an original Clip Tool project.")
    state["project"]=Path(p["source"]).name
    if action=="workspace-disconnect":
        if identity(p) not in cfg.setdefault("disabled",[]):cfg["disabled"].append(identity(p))
        cfg["projects"].pop(identity(p),None)
        save_config(cfg)
        return state
    if action=="workspace-connect":
        if b.get("base")!=cfg["base"]:raise ValueError("Folder selection changed. Refresh the workspace.")
        if identity(p) in cfg.get("disabled",[]):cfg["disabled"].remove(identity(p))
        root=attach(cfg,p)
    else:
        try:root=root_for(cfg,p)
        except (OSError,ValueError):
            if action not in ("workspace-sync","workspace-choose","workspace-status"):raise
            return dict(state,missing=True)
    if not root:return state
    if action in ("workspace-read","workspace-import"):return read_file(root,b)
    if action=="workspace-open":
        subprocess.Popen(["explorer.exe",str(root/("Shared" if b.get("shared") else "."))])
        return {"opened":True}
    if action=="workspace-cover":
        import still_frame
        n=b.get("number")
        if type(n)!=int or not 1<=n<=len(p["resolved"]):raise ValueError("Choose a clip.")
        c=list(p["resolved"])[n-1]
        if p["mode"]!="vertical" or not clip.short_covers.exists(p["decisions"].get(c,{})):raise ValueError("No saved cover.")
        view=clip.standalone_cover_project(p,c)
        thumb=still_frame.cover_thumbnail(a,view,c,clip.cover_plan(view,c))
        name=f"clip-{n:03}.jpg"
        write(root/"Covers"/name,thumb)
        return {"file":"Covers/"+name}
    if action in ("workspace-auto","workspace-sync","workspace-connect"):
        state["info"]=snapshot(p,root,be)
    if action=="workspace-auto":return {"connected":True}
    covers=[dict(number=n,title=clip.raw_name(p,c)) for n,c in enumerate(p["resolved"],1)
            if p["mode"]=="vertical" and clip.short_covers.exists(p["decisions"].get(c,{}))]
    return dict(state,connected=True,path=str(root),atDefault=str(root.parent)==cfg["base"],covers=covers,
                files=[dict(name=name,size=f.stat().st_size) for name,f in files(root)])


# PT_EDITOR_BRAIN_V1
