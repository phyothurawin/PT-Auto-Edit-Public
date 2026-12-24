"""Pick a still from retained footage. Cache the inexpensive analysis independently of the cover editor."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import threading

from PIL import Image, ImageFilter, ImageStat
from shot_index import store_file

_lock = threading.Lock()


def cache_path(p, c, cuts):
    src = Path(p["source"])
    stamp = src.stat()
    signature = [c, str(src), stamp.st_size, stamp.st_mtime_ns, cuts]
    key = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    return p.dir / ".cache" / "cover-picks" / (key + ".json")


def auto_enabled():
    import clip
    try:
        return json.loads((clip.APPDATA/"auto-cover.json").read_bytes()) is True
    except (OSError,ValueError):
        return False


def set_auto(value):
    import clip
    if type(value) is not bool:raise ValueError("Choose on or off for automatic covers.")
    store_file(clip.APPDATA/"auto-cover.json",json.dumps(value).encode())


def eye_state(image,boxes):
    """Conservative blink filter. Compare iris depth with the horizontal lid in
    both eye regions. Small, low-contrast or angled eyes need visual review."""
    import numpy as np
    if not boxes:return "no face"
    w,h=image.size
    largest=max(b[2] for b in boxes)
    states=[]
    for x,y,bw,bh in boxes:
        if bw<largest*.6:continue
        if bw*w<46:
            states.append("uncertain")
            continue
        crop=image.crop((round(x*w),round(y*h),round((x+bw)*w),round((y+bh)*h)))
        pixels=np.asarray(crop.convert("L").resize((100,100),Image.Resampling.BILINEAR),dtype=float)
        pair=[]
        for center in (30,70):
            # Use the lower of the eye/brow bands. A blink is a narrow,
            # nearly continuous dark line with no deeper central pupil.
            patch=pixels[31:54,center-13:center+13]
            dark,light=np.percentile(patch,(5,77))
            if light-dark<19:pair.append("?");continue
            mask=patch < dark+.40*(light-dark)
            density=mask[:,3:-3].sum(axis=1)
            peaks=np.where(density>=max(6,density.max()*.68))[0]
            if not len(peaks):pair.append("?");continue
            mid=int(peaks[-1])
            if mid<=1 or mid>=21:pair.append("?");continue
            stripe=mask[max(0,mid-8):mid+5]
            column=stripe.sum(axis=0)
            core=np.convolve(column[4:-4],np.ones(3)/3,mode="valid").max()
            flank=float(np.median(np.r_[column[:5],column[-5:]]))
            if core>=5 and core-flank>=2:pair.append("open")
            elif core<=3.5 and density[mid]>=10:pair.append("closed")
            else:pair.append("?")
        if pair==["closed","closed"]:return "blink"
        states.append("open" if pair==["open","open"] else "uncertain")
    return "open" if states and all(k=="open" for k in states) else "uncertain"


def score(image):
    w,h=image.size
    center=image.convert("L").crop((w//8,h//5,7*w//8,4*h//5))
    if min(center.size)<3:return None
    edges=center.filter(ImageFilter.FIND_EDGES).crop((1,1,center.width-1,center.height-1))
    tone=ImageStat.Stat(center)
    import cover_review
    boxes=cover_review.faces(image)
    eyes=eye_state(image,boxes)
    face_bonus={"open":36,"uncertain":14,"no face":0,"blink":-60}[eyes]
    return face_bonus + min(28,ImageStat.Stat(edges).mean[0]) + min(64,tone.stddev[0])*.35 - abs(tone.mean[0]-120)*.14


def sample_many(source, times):
    # Independent input seeks avoid decoding the intervening livestream.
    cmd=["ffmpeg","-nostdin","-v","error","-filter_complex_threads","1"]
    filters=[]
    for i,at in enumerate(times):
        cmd+=["-threads","1","-ss",f"{at:.6f}","-i",str(source)]
        filters.append(f"[{i}:v:0]trim=end_frame=1,scale=180:-2,setsar=1,setpts=PTS-STARTPTS[s{i}]")
    tiles="".join(f"[s{i}]" for i in range(len(times)))
    filters.append(tiles+(f"hstack=inputs={len(times)}:shortest=1" if len(times)>1 else "null")+"[out]")
    cmd+=["-filter_complex",";".join(filters),"-map","[out]","-frames:v","1","-threads","1","-c:v","mjpeg","-f","image2pipe","-"]
    result=subprocess.run(cmd,capture_output=True,timeout=20,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode or not result.stdout:raise ValueError("No readable thumbnail strip.")
    with Image.open(BytesIO(result.stdout)) as image:
        return [score(image.crop((i*180,0,(i+1)*180,image.height))) for i in range(len(times))]


def frame(p,c,cuts):
    return 0.0


def auto_icons(p,c,title):
    import clip, icons, short_covers
    cues = clip.parse_srt(p["srt"]) if p.get("srt") and Path(p["srt"]).is_file() else []
    text = icons.clip_text(p,c,clip.words_of(p) or [],cues)
    chosen=[]
    for entry in icons.detect(title+" "+text):
        if not entry["file"]:continue
        try:key=short_covers.import_icon(entry["file"],p.dir/"cover-icons")
        except (ValueError,OSError):continue
        if key not in chosen:chosen.append(key)
        if len(chosen)==3:break
    return dict(zip(short_covers.ICON_SLOTS,chosen))



def clear_ranges(p,c):
    """Retained output-time ranges with a frame of clearance around masks and transitions."""
    import clip, footage_motion
    length=sum(b-a for a,b in clip.eff_segs(p,c))
    step=1/(p.get("fps") or 30)
    row=p["decisions"].get(c,{})
    blocked=[]
    for box in clip.blurs(p,c):
        windows=clip.blur_windows(p,c,box)
        if windows is None:return []
        blocked.extend(windows)
    source_blocks=[(m["start"],m["end"],m.get("scope")) for m in row.get("link_covers",[])]
    for fx in row.get("shared_fx",[]):
        if fx["kind"] in ("blur","lensblur","flash","burn"):
            source_blocks.append((fx["start"],fx["end"],None))
    for layer in row.get("footage",[]):
        entrance,exit_,head,tail,_=footage_motion.timing(layer)
        if entrance=="blur":source_blocks.append((layer["start"],layer["start"]+head,None))
        if exit_=="blur":source_blocks.append((layer["end"]-tail,layer["end"],None))
    offset=0
    for idx,s,e in clip.flow(p,c):
        scope=p["resolved"][c]["segments"][idx].get("link_scope")
        for a,b,owner in source_blocks:
            lo,hi=max(s,a),min(e,b)
            if hi>lo and (not owner or owner==scope):
                blocked.append((offset+lo-s,offset+hi-s))
        offset+=e-s
    clear=[]
    cursor=0.
    for a,b in sorted(blocked):
        if a-step>cursor:clear.append((cursor,min(length,a-step)))
        cursor=max(cursor,b+step)
    if cursor<length:clear.append((cursor,length))
    return clear


def clear_samples(p,c):
    import clip
    cuts=clip.eff_segs(p,c)
    step=1/(p.get("fps") or 30)
    clear=clear_ranges(p,c)
    total=sum(b-a for a,b in clear)
    if total<=0:return []
    samples=[]
    for fraction in (.08,.22,.38,.55,.72,.88):
        pos=total*fraction
        for a,b in clear:
            if pos<b-a:break
            pos-=b-a
        elapsed=a+pos
        offset=0
        for s,e in cuts:
            if elapsed<offset+e-s:break
            offset+=e-s
        candidate=(elapsed,s+elapsed-offset)
        if not samples or elapsed-samples[-1][0]>=step:samples.append(candidate)
    return samples


def sharp_enough(image):
    gray=image.convert("L")
    gray.thumbnail((270,420),Image.Resampling.LANCZOS)
    w,h=gray.size
    if min(w,h)<5:return False
    edges=gray.filter(ImageFilter.FIND_EDGES).crop((2,2,w-2,h-2))
    return ImageStat.Stat(gray).stddev[0]>=9 and ImageStat.Stat(edges).rms[0]>=8


def shortlist(p,c):
    return [],[]


def generate(a,p,c,*,exclude=(),eye_report=None,ranked_strip=None):
    """Follow the opening of the trimmed timeline unless the user pinned a frame."""
    import clip, short_covers
    if not clip.eff_segs(p,c):raise ValueError("No kept footage.")
    d=p["decisions"].get(c,{})
    cfg=short_covers.for_clip(p,c)
    generated=bool(cfg.get("snapshot") and cfg["snapshot"]==d.get("generated_cover_snapshot"))
    if not generated and (cfg.get("manual_frame") or cfg.get("snapshot") or cfg.get("capture")):
        return cfg
    cfg.update(frame=0.0,manual_frame=False,capture=None,snapshot=None,source_time=None)
    if not cfg.get("manual_icons"):cfg.update(auto_icons(p,c,clip.card_title(p,c)))
    if eye_report is not None:eye_report.update(eyes="First frame",blinks=0)
    return cfg
