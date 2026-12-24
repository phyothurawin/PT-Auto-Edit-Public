"""One cancellable, isolated still-frame render per editor request."""
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import signal
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
import threading
import time

import clip
from shot_index import store_file

_lock = threading.Lock()
_jobs = {}
_cancelled = {}


def cancel(key):
    with _lock:
        if key in _jobs:
            _jobs[key].set()
        else:
            # Closing the dialog may reach the server just ahead of the render request.
            now = time.monotonic()
            for old,at in list(_cancelled.items()):
                if at < now-30:
                    del _cancelled[old]
            _cancelled[key] = now


def render(a, data, *, elapsed=None, expected_key=None, capture=None, source_at=None):
    uid = data["id"]
    if not re.fullmatch(r"[\w-]{1,64}",uid):
        raise ValueError("Invalid frame request.")
    p = clip.load(a)
    name = data["clip"]
    at = (elapsed,) if elapsed is not None else clip.clip_time(p,name,float(data["source"]),near=data.get("near")) if name in p["resolved"] else None
    if at is None:
        raise ValueError("Place the playhead inside a kept part of the clip.")
    stopped = threading.Event()
    key = (a.out,uid)
    with _lock:
        if key in _jobs or _cancelled.pop(key,None) is not None:
            raise ValueError("Frame request closed.")
        _jobs[key] = stopped
    try:
        with TemporaryDirectory(prefix="pt-still-") as tmp:
            cmd = [clip.worker_python(),str(Path(clip.__file__).resolve()),"export",a.folder,"--out",a.out,
                   "--clips",json.dumps([name]),"--current","--force","--no-xml","--threads","2",
                   "--dest",tmp,"--still-at",str(at[0])]
            if capture:cmd.extend(["--cover-capture",capture])
            if source_at is not None:cmd.extend(["--cover-source",str(source_at)])
            if expected_key:cmd.extend(["--handoff-key",expected_key])
            with open(Path(tmp)/"log.txt","w+") as log:
                own_group=os.name!="nt" and os.environ.get("PT_REVIEW_PROCESS_GROUP")!="1"
                proc = subprocess.Popen(cmd,stdout=log,stderr=log,start_new_session=own_group,
                                        creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
                while proc.poll() is None:
                    if stopped.wait(.12):
                        if os.name=="nt":
                            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
                        else:
                            try:
                                if own_group:os.killpg(proc.pid,signal.SIGTERM)
                                else:proc.terminate()
                            except ProcessLookupError: pass
                        proc.wait()
                        raise ValueError("Frame request closed.")
                path = Path(tmp)/"frame.png"
                if proc.returncode or not path.is_file():
                    log.seek(0)
                    raise ValueError("Could not render this frame. "+log.read()[-900:])
                return path.read_bytes()
    finally:
        with _lock:
            _jobs.pop(key,None)

# Serialise original-media captures and reuse them across editor sessions.
_cover_lock = threading.Lock()


def raw_still(p,source):
    width,height=clip.desktop_size(p)
    result=subprocess.run(
        ["ffmpeg","-nostdin","-v","error","-threads","2","-ss",f"{max(0,source-.00001):.6f}","-i",p["source"],
         "-map","0:v:0","-frames:v","1","-filter_threads","2","-threads","2",
         "-vf",clip.output_fit(p,(width,height)),
         "-f","image2pipe","-c:v","png","-compression_level","1","pipe:1"],capture_output=True,timeout=30,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode or not result.stdout:
        raise ValueError("Could not capture this frame. Move the playhead slightly earlier and try again.")
    return result.stdout


def prune_cache(folder,pattern,keep,grace=0):
    try:
        files=sorted(folder.glob(pattern),key=lambda f:f.stat().st_mtime,reverse=True)
        cutoff=time.time()-grace
        for file in files[keep:]:
            if file.stat().st_mtime<=cutoff:file.unlink(missing_ok=True)
    except OSError:
        pass  # Windows readers may still be using an entry.


def capture_path(a,key,*,keep=False):
    if not isinstance(key,str) or not re.fullmatch(r"[a-f0-9]{64}",key):raise ValueError("Invalid saved cover picture.")
    root=clip.pdir(a)
    saved=root/"cover-captures"/(key+".png")
    if saved.is_file():return saved
    trial=root/".cache"/"cover-scrub"/(key+".png")
    if not trial.is_file():raise ValueError("Saved picture missing. Capture the timeline frame again.")
    if keep:
        store_file(saved,trial.read_bytes())
        return saved
    return trial


def store_preview(a, name, source, data):
    """Keep a small flattened preview in the scrub cache until the cover is approved."""
    import math
    from io import BytesIO
    from PIL import Image
    p=clip.load(a)
    if p["mode"]!="vertical" or name not in p["resolved"] or not clip.eff_segs(p,name):
        raise ValueError("Choose a Short with kept footage.")
    source=float(source)
    if not math.isfinite(source) or not 0<=source<=p["duration"]:
        raise ValueError("Choose a frame within this recording.")
    with Image.open(BytesIO(data),formats=["PNG"]) as image:
        if image.width>540 or image.height>960 or getattr(image,"n_frames",1)!=1:
            raise ValueError("The preview frame exceeds cover capture dimensions.")
        # Normalize input and remove image metadata before it becomes project media.
        encoded=BytesIO()
        rgb=image.convert("RGB")
        rgb.info.clear()
        rgb.save(encoded,format="PNG",compress_level=1)
    png=encoded.getvalue()
    key=hashlib.sha256(png).hexdigest()
    folder=clip.pdir(a)/".cache"/"cover-scrub"
    path=folder/(key+".png")
    if not path.exists():store_file(path,png)
    prune_cache(folder,"*.png",48,3600)
    return {"capture":key,"source_time":source,"manual_frame":True,"snapshot":None}


def needs_composition(p,c,moment):
    d=p["decisions"].get(c,{})
    return (clip.blurs(p,c) or clip.screen_edit.style(p,c)["mode"]!="off"
              or any(d.get(k) for k in ("source_views","footage","motions","link_covers","shared_fx","screen_callouts",
                                        "screen_zooms","layer_grades","hidden_tracks"))
              or clip.broll_of(p,c) or clip.clip_grade(p,c) or clip.lut_of(p,c) or clip.frame_of(p,c)!=(0,0,1)
              or (moment and moment[0]<.8 and clip.intro_zoom(p,c)))


def capture_timeline(a, data):
    import math
    p=clip.load(a)
    c=data["clip"]
    if p["mode"]!="vertical" or c not in p["resolved"] or not clip.eff_segs(p,c):
        raise ValueError("Select a Short with kept footage.")
    source=float(data["source"])
    if not math.isfinite(source) or not 0<=source<=p["duration"]:
        raise ValueError("Move the playhead onto this recording.")
    import frame_times
    from bisect import bisect_right
    step=data.get("step",0)
    if type(step) is not int or step not in (-5,-1,0,1,5):raise ValueError("Step one or five frames.")
    times=frame_times.nearby(a,"orig",source,step)
    index=max(0,bisect_right(times,source+.000001)-1)+step
    source=max(0,times[min(len(times)-1,max(0,index))])
    near=float(data.get("near") or 0)
    moment=clip.clip_time(p,c,source,near=near)
    composed=needs_composition(p,c,moment)
    source_file=Path(p["source"])
    identity=["cover-timeline-v2",str(source_file),source_file.stat().st_mtime_ns,source_file.stat().st_size,
              source,clip.desktop_size(p),p.get("live_frame"),clip.portrait_crop(p)]
    if composed:
        identity.extend([clip.clip_key(p,c,False),moment])
    stamp=hashlib.sha256(repr(identity).encode()).hexdigest()
    root=clip.pdir(a)
    index_path=root/".cache"/"capture-index"/(stamp+".txt")
    key=None
    if index_path.is_file():
        try:
            candidate=index_path.read_text().strip()
            if re.fullmatch(r"[a-f0-9]{64}",candidate):
                capture_path(a,candidate,keep=not step)
                key=candidate
        except (OSError,ValueError):pass
    if not key:
        png=render(a,data,elapsed=near,capture="timeline",source_at=source) if composed else raw_still(p,source)
        key=hashlib.sha256(png).hexdigest()
        folder=root/".cache"/"cover-scrub" if step else root/"cover-captures"
        path=folder/(key+".png")
        if not path.is_file():store_file(path,png)
        store_file(index_path,key.encode())
        if step:prune_cache(folder,"*.png",48,3600)
        prune_cache(index_path.parent,"*.txt",512)
    return {"capture":key,"source_time":source,"at_start":index<0 or source==0,"at_end":index>=len(times)}




def cover_thumbnail(a,p,c,plan):
    from PIL import Image
    if not plan["end"] or not (plan["cfg"]["enabled"] or plan["cfg"]["at_one_second"]):raise ValueError("Enable a cover on a clip with kept footage.")
    with Image.open(cover_picture(a,p,c,plan)) as img:
        img.thumbnail((360,640),Image.Resampling.LANCZOS)
        return clip.short_covers.encode_image(img,"JPEG",quality=89)


def editor_sheet(a,p,c,plan):
    """Cache the clean original-media exposure independently of every editable layer."""
    import hashlib
    from uuid import uuid4
    from PIL import Image
    if plan.get("saved_sheet"):
        def read_picture(key):
            if key is None:return None
            with Image.open(capture_path(a,key)) as saved:return saved.convert("RGB")
        return tuple(read_picture(key) for key in plan["saved_sheet"])
    if plan["cfg"].get("capture"):
        file=capture_path(a,plan["cfg"]["capture"])
        with Image.open(file) as saved:return None,saved.convert("RGB")
    d=p["decisions"].get(c,{})
    clean=clip.Proj(p)
    clean.dir=clip.pdir(a)
    clean["decisions"]={**p["decisions"],c:{**d,"cover":{"enabled":False,"at_one_second":False}}}
    token=(clip.clip_key(clean,c,False),clip.desktop_size(p),plan["layout"],plan["frame"],"clean-sheet-2")
    folder=clip.pdir(a)/".cache"/"cover-frames"
    file=folder/(hashlib.sha256(repr(token).encode()).hexdigest()+".png")
    with _cover_lock:
        if not file.is_file():
            simple=(p.get("source") and not plan["camera_box"] and not clip.blurs(p,c)
                    and not any(d.get(k) for k in ("source_views","screen_zooms","screen_callouts","motions","layer_grades","link_covers"))
                    and not clip.lut_of(p,c)
                    and clip.screen_edit.style(p,c)["mode"]=="off" and not clip.clip_grade(p,c)
                    and not d.get("shared_fx") and clip.frame_of(p,c)==(0,0,1)
                    and not clip.broll_of(p,c) and not d.get("footage"))
            if simple:
                offset=plan["frame"]
                for start,end in clip.eff_segs(p,c):
                    if offset<end-start:break
                    offset-=end-start
                data=raw_still(p,start+offset)
            else:
                data=render(a,{"clip":c,"id":uuid4().hex},elapsed=plan["frame"],capture=plan["layout"])
            folder.mkdir(parents=True,exist_ok=True)
            with TemporaryDirectory(dir=folder) as tmp:
                temp=Path(tmp)/"capture.png";temp.write_bytes(data);os.replace(temp,file)
            for old in sorted(folder.glob("*.png"),key=lambda f:f.stat().st_mtime,reverse=True)[48:]:
                old.unlink(missing_ok=True)
        with Image.open(file) as raw:
            if plan["camera_box"]:
                w=raw.width//2
                return raw.crop((0,0,w,raw.height)),raw.crop((w,0,raw.width,raw.height))
            return None,raw.convert("RGB")


def cover_icons(a,p,c,plan):
    covers=clip.short_covers
    inherited=clip.card_icon(p,c) if "inherit" in (plan["cfg"][slot] for slot in covers.ICON_SLOTS) else None
    return {slot:covers.icon_image(plan,inherited,clip.pdir(a)/"cover-icons",slot) for slot in covers.ART_SLOTS}


def freeze_cover(a,p,c,cfg):
    """Publish editable artwork and the exact clean exposure before saving the project."""
    from io import BytesIO
    covers=clip.short_covers
    cfg={**cfg,"manual_frame":True,"manual_icons":True,"auto_icons":False,
         "text":cfg["text"].strip()}
    plan=clip.cover_plan(p,c,cfg)
    cfg=plan["cfg"]
    cfg["layers"]["line1"]={**covers.HEADLINE_FILL,**cfg["layers"].get("line1",{})}
    for slot in covers.ICON_SLOTS:
        if cfg[slot]=="inherit":
            icon=covers.icon_image(plan,clip.card_icon(p,c),p.dir/"cover-icons",slot)
            cfg[slot]=covers.import_icon(BytesIO(covers.encode_image(icon)),p.dir/"cover-icons") if icon else "none"
    if cfg["snapshot"]:return cfg
    if cfg["capture"]:
        capture_path(a,cfg["capture"],keep=True)
        sheets=[None,cfg["capture"]]
    else:
        sheets=[]
        for image in editor_sheet(a,p,c,plan):
            key=None
            if image is not None:
                data=covers.encode_image(image,"PNG",compress_level=1)
                key=hashlib.sha256(data).hexdigest()
                file=p.dir/"cover-captures"/(key+".png")
                if not file.is_file():store_file(file,data)
            sheets.append(key)
    geometry={k:plan[k] for k in ("layout","camera_box","shift","scope","artwork_anchor")}
    payload=json.dumps(dict(geometry=geometry,sheet=sheets),sort_keys=True).encode()
    cfg["snapshot"]=hashlib.sha256(payload).hexdigest()
    file=p.dir/"cover-snapshots"/(cfg["snapshot"]+".json")
    if not file.is_file():store_file(file,payload)
    return cfg


def picture_key(p,c,plan):
    if not plan.get("saved_sheet"):return clip.clip_key(p,c,False)
    version=clip.short_covers.TITLE_LAYOUT_VERSION
    artwork=[plan["cfg"],plan["lines"],clip.desktop_size(p),version]
    return hashlib.sha256(json.dumps(artwork,sort_keys=True).encode()).hexdigest()


def masked_poster(a,p,c,plan,path):
    """Recompose a standalone poster from a currently masked exposure, never a frozen sheet."""
    from io import BytesIO
    from uuid import uuid4
    from PIL import Image
    cfg=plan["cfg"]
    size=clip.desktop_size(p)
    if cfg.get("capture"):
        source=cfg["source_time"]
        if clip.clip_time(p,c,source,near=plan["frame"]) is None:
            raise ValueError("Choose a kept cover frame so the current privacy masks can be applied.")
        data=render(a,{"clip":c,"id":uuid4().hex},elapsed=plan["frame"],capture="timeline",source_at=source)
        with Image.open(BytesIO(data)) as frame:
            sheet=(None,frame.convert("RGB"))
    else:
        # Re-evaluate split framing as well. Canvas masks require the current placement.
        plan=clip.short_covers.plan(p,c,clip.eff_segs(p,c),clip.card_title(p,c),size,{**cfg,"snapshot":None})
        sheet=editor_sheet(a,p,c,plan)
    art=cover_icons(a,p,c,plan)
    clip.short_covers.compose(plan,sheet,art,size).convert("RGB").save(path)


def cover_picture(a,p,c,plan):
    folder=clip.pdir(a)/".cache"/"cover-pictures"
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(picture_key(p,c,plan)+".png")
    if not path.is_file():
        sheet=editor_sheet(a,p,c,plan)
        image=clip.short_covers.compose(plan,sheet,cover_icons(a,p,c,plan),clip.desktop_size(p)).convert("RGB")
        with NamedTemporaryFile(dir=folder,suffix=".png",delete=False) as f:tmp=Path(f.name)
        try:
            image.save(tmp);os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)
        for old in sorted(folder.glob("*.png"),key=lambda f:f.stat().st_mtime,reverse=True)[96:]:
            if old!=path:old.unlink(missing_ok=True)
    return path


def editor_layers(a,p,c,plan,include_sheet,*,sheet=None,icon=None):
    from PIL import Image
    covers=clip.short_covers
    def uri(image,photo=False):
        if image is None:return None
        img=image.copy()
        img.thumbnail((540,960),Image.Resampling.LANCZOS)
        fmt="JPEG" if photo else "PNG"
        data=covers.encode_image(img.convert("RGB") if photo else img,fmt,**({"quality":92} if photo else {}))
        return "data:image/"+fmt.lower()+";base64,"+base64.b64encode(data).decode("ascii")
    if icon is None:icon=cover_icons(a,p,c,plan)
    glyph=covers.glyphs(plan)
    sprites={}
    for i,g in enumerate(glyph):
        if g:
            text=Image.new("RGBA",g.size,"white");text.putalpha(g)
            sprites["line"+str(i)]=uri(text)
    sprites.update({slot:uri(image) for slot,image in icon.items()})
    if include_sheet:
        base,photo=sheet if sheet is not None else editor_sheet(a,p,c,plan)
        sprites.update(base=uri(base,True),speaker=uri(photo,True))
    return dict(plan=plan,shapes=covers.geometry(plan,glyph,icon),sprites=sprites)

# Limit duplicate simultaneous gallery requests while allowing other covers to advance.
_review_locks=[threading.Lock() for _ in range(8)]


def preview_cover(a,p,c,plan):
    import cover_review
    covers=clip.short_covers
    signature=json.dumps([picture_key(p,c,plan),plan],sort_keys=True)
    key=hashlib.sha256(signature.encode()).hexdigest()
    folder=clip.pdir(a)/".cache"/"cover-review-v1"
    file=folder/(key+".json")
    with _review_locks[int(key[:2],16)%len(_review_locks)]:
        try:return json.loads(file.read_bytes())
        except (OSError,ValueError):pass
        sheet=editor_sheet(a,p,c,plan)
        icons=cover_icons(a,p,c,plan)
        w,h=clip.desktop_size(p)
        ratio=min(1,360/w,640/h)
        preview_size=(max(1,round(w*ratio)),max(1,round(h*ratio)))
        thumb=covers.encode_image(covers.compose(plan,sheet,icons,preview_size).convert("RGB"),"JPEG",quality=89)
        ink=covers.compose(plan,None,icons,preview_size,ink_only=True)
        reason=cover_review.check(thumb,covers.encode_image(ink))
        result=dict(layers=editor_layers(a,p,c,plan,True,sheet=sheet,icon=icons),
                    notes=plan["notes"]+([reason] if reason else []),
                    image="data:image/jpeg;base64,"+base64.b64encode(thumb).decode("ascii"))
        store_file(file,json.dumps(result,separators=(",",":")).encode())
        prune_cache(folder,"*.json",96)
        return result
