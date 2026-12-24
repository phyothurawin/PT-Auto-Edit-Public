"""Read one visible frame. Publish a mark only for the time actually observed."""
import base64
import hashlib
import io
import json
import math
import os
import subprocess
from pathlib import Path
from uuid import uuid4

from PIL import Image
import clip
import link_review as links
import still_frame


def frame_info(p, name, body):
    if p["mode"] != "vertical" or p.get("batch") or name not in p["resolved"]:
        raise ValueError("Choose a Short first.")
    source = float(body["source"])
    part_id = int(body["segment"])
    clock = 0.
    for i, start, end in clip.flow(p, name):
        if i == part_id and start <= source < end:
            elapsed = clock + source - start
            fps = max(1., p.get("fps") or 30.)
            left = max(clock, math.floor(elapsed * fps + 1e-8) / fps)
            right = min(clock + end-start, (math.floor(elapsed*fps+1e-8)+1) / fps)
            return elapsed, left, right
        clock += end-start
    raise ValueError("Pause on a kept part of this Short.")


def picture(p, name, elapsed, source, body, a, stamp):
    preview = body.get("picture")
    if preview:
        if len(preview) > 5_000_000:
            raise ValueError("Preview frame is too large.")
        image = Image.open(io.BytesIO(base64.b64decode(preview, validate=True)))
        if image.format != "JPEG" or image.width * image.height > 3_000_000:
            raise ValueError("Choose a smaller preview frame.")
        return image.convert("RGB")
    for history in reversed(p.get("history", [])):
        for row in history.get("clips", []):
            file = Path(row["file"])
            if row["name"] != clip.eff_name(p,name) or type(row.get("enc")) is not bool or not file.is_file():
                continue
            if row["key"] != clip.clip_key(p,name,row["enc"]):
                continue
            proc = subprocess.run(["ffmpeg","-nostdin","-v","error","-ss",str(elapsed),"-i",str(file),
                                   "-frames:v","1","-threads","1","-f","image2pipe","-vcodec","png","pipe:1"],
                                  capture_output=True,timeout=12,**links.FLAGS)
            if proc.returncode == 0 and proc.stdout:
                return Image.open(io.BytesIO(proc.stdout)).convert("RGB")
    d = p["decisions"].get(name,{})
    native = (p["width"] * 16 == p["height"] * 9 and not p.get("pillar_fraction") and not p.get("letter_fraction")
              and not clip.burn(p,name) and not clip.blurs(p,name) and not clip.clip_grade(p,name)
              and not clip.broll_of(p,name) and not clip.captions.style(p,name)["enabled"]
              and clip.frame_of(p,name)==(0,0,1) and clip.screen_edit.style(p,name)["mode"]=="off"
              and not (clip.one_second_cover(p,name) and elapsed <= 1.000001)
              and not (clip.cover_enabled(p,name) and elapsed < 3/(p.get("fps") or 30))
              and (not clip.intro_zoom(p,name) or elapsed>=.8)
              and not any(d.get(k) for k in ("opening_hook","footage","source_views","screen_zooms",
                                             "screen_callouts","link_covers","motions","shared_fx")))
    raw = (still_frame.raw_still(p,source) if native else
           still_frame.render(a,{"id":uuid4().hex,"clip":name},elapsed=elapsed,expected_key=stamp[0]))
    return Image.open(io.BytesIO(raw)).convert("RGB")


def scan(a, body):
    p = clip.load(a)
    name = body["clip"]
    source = float(body["source"])
    at, left, right = frame_info(p,name,body)
    stamp = links.stamp(p,name)
    provider = links.preferences().get("provider","local")
    exe = links.executable() if provider=="local" else None
    key = links.link_cloud.key() if provider=="cloud" else ""
    if provider=="cloud" and not key:
        raise ValueError("Save an OCR.space key or choose Local in OCR settings.")
    if len(body.get("picture") or "")>5_000_000:raise ValueError("Preview frame is too large.")
    signature = [stamp,name,left,right,provider,hashlib.sha256((body.get("picture") or "").encode()).hexdigest()]
    digest = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    folder = clip.pdir(a)/".cache"/"link-frames"
    folder.mkdir(parents=True,exist_ok=True)
    path = folder/(digest+".json")
    cached = path.is_file()
    if cached:
        hits = json.loads(path.read_text(encoding="utf-8"))
    else:
        image = picture(p,name,at,source,body,a,stamp)
        image.thumbnail((1440,1920),Image.Resampling.LANCZOS)
        if provider=="cloud":
            hits=links.word_links(links.link_cloud.recognize(image,key),image.size)
        else:
            data=io.BytesIO()
            image.save(data,format="PNG",compress_level=1)
            proc=subprocess.run([exe,"stdin","stdout","-l","eng","--psm","11","tsv"],input=data.getvalue(),
                capture_output=True,timeout=20,env={**os.environ,"OMP_THREAD_LIMIT":"1"},**links.FLAGS)
            if proc.returncode:raise ValueError("Local OCR could not read this frame.")
            hits=links.read_links(proc.stdout.decode("utf-8","replace"),image.size)
        links.write(path,hits)
    rows=[dict(id=f"frame-{digest[:16]}-{i}",text=text,box=box,start=left,end=right,sample=at,single_frame=True)
          for i,(text,box) in enumerate(hits)]
    return name,stamp,rows,left,right,cached


def publish(a, scan):
    name,stamp,rows,left,right,cached=scan
    p=clip.load(a)
    if name not in p["resolved"] or links.stamp(p,name)!=stamp:
        raise ValueError("The Short changed during the frame check. Check the current frame again.")
    d=p["decisions"].setdefault(name,{})
    old=d.get("link_detection",{})
    previous=old.get("rows",[]) if old.get("stamp")==stamp else []
    retained=[r for r in previous if not(r.get("single_frame") and abs(r["start"]-left)<1e-7 and abs(r["end"]-right)<1e-7)]
    def matches(a,b):
        return (a["text"].casefold()==b["text"].casefold() and a["start"]<=b["sample"]<a["end"]
                and max(abs(x-y) for x,y in zip(a["box"],b["box"]))<.04)
    combined=list(retained)
    for r in rows:
        if not any(matches(old,r) for old in retained):combined.append(r)
    result=dict(id=uuid4().hex,rows=combined,length=sum(e-s for s,e in clip.eff_segs(p,name)),step=right-left,
                tracking_version=old.get("tracking_version",1) if old.get("stamp")==stamp else 1,stamp=stamp)
    d["link_detection"]=result
    clip.save(a,p)
    return {**result,"state":"ready","clip":name,"frame_hits":len(rows),"cached":cached}
