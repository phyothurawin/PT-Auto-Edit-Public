"""User-picked visual footage on the original recording clock."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from uuid import uuid4

from screen_edit import number
import source_views
import footage_motion
import insert_media

IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEOS = {".mp4", ".m4v", ".mov", ".mkv", ".webm"}


TRACKS = ("graphic", "footage", "title", "main")


def valid_track_order(order):
    return (isinstance(order, list) and len(order) == len(TRACKS)
            and all(track in order for track in TRACKS))


def overlay_tracks(decision):
    """Visible tracks in paint order. Legacy media keep their original interleaving."""
    order = decision.get("track_order")
    hidden = decision.get("hidden_tracks", [])
    if not valid_track_order(order):
        return ([] if "title" in hidden else ["title"]) + ["media"]
    visible = [track for track in order if track not in hidden]
    if "main" in visible:
        visible = visible[:visible.index("main")]
    return list(reversed(visible))


def edit(rows, action, data, cuts, views, duration, cache=None):
    rows = list(rows)
    if action == "footageadd":
        target = data["target"]
        if target not in ("screen", "canvas"):
            raise ValueError("Choose Screen or Canvas.")
        start = number(data["start"], 0, duration)
        if not any(a <= start < b for a,b in cuts):
            raise ValueError("Place the playhead inside a kept part of this clip.")
        if target == "screen" and not any(v["kind"] == "screen" and not v["hidden"] and v["start"] <= start < v["end"] for v in views):
            raise ValueError("Lock a Screen view at the playhead before adding screen footage.")
        media = insert_media.prepare(data["file"], cache)
        end = min(start + (media["duration"] or 5), max(b for a,b in cuts))
        if target == "canvas" and "end" in data:
            end = number(data["end"], start, end)
        if end-start < .04:
            raise ValueError("Leave at least one frame after the playhead.")
        row = dict(id=uuid4().hex, target=target, **media, start=start, end=end, offset=0,
                   x=.5, y=.5, scale=.62, radius=0)
        if target=="canvas" and data.get("fullFrame"):
            row["scale"] = 1
        if target=="screen":row.update(screenX=.5,screenY=.5,screenScale=1,entrance="none",exit="none",inSeconds=.35,outSeconds=.35)
        return rows + [row]

    index = next((i for i,v in enumerate(rows) if v["id"] == data["id"]), None)
    if index is None:
        raise ValueError("This footage layer is no longer available.")
    if action == "footageremove":
        return rows[:index] + rows[index+1:]
    row = rows[index].copy()
    if action == "footagereplace":
        row.pop("aiCard",None)
        row.pop("explainer",None)
        row.update(insert_media.prepare(data["file"], cache, (row["width"],row["height"]), data.get("fit","fit")))
        row["offset"] = 0
        rows[index] = row
        return rows
    limits = dict(start=(0,duration),end=(0,duration),offset=(0,row["duration"] or duration),
                  x=(-2,3),y=(-2,3),scale=(.01,4),stretchX=(.25,3),stretchY=(.25,3),radius=(0,50))
    limits.update(inSeconds=(0,60),outSeconds=(0,60))
    if row.get("target")=="screen":limits.update(screenX=(-2,3),screenY=(-2,3),screenScale=(.01,8))
    for key in ("entrance","exit"):
        if key in data:
            if data[key] not in footage_motion.EFFECTS:raise ValueError("Choose a supported footage animation.")
            row[key]=data[key]
    for key,(lo,hi) in limits.items():
        if key in data:
            row[key] = number(data[key],lo,hi)
    if data.get("resetLength"):
        if not row["duration"] or not cuts:
            raise ValueError("Choose video footage inside a kept clip.")
        row["offset"] = 0
        row["end"] = min(row["start"] + row["duration"], max(end for _, end in cuts))
    if row["duration"] and row["offset"] >= row["duration"]:
        row["offset"] %= row["duration"]
    if row["end"]-row["start"] < .03999:
        raise ValueError("Leave at least 0.04 seconds of footage.")
    if ("end" in data or data.get("resetLength")) and row["end"] > rows[index]["end"] and (
            not cuts or row["end"] > max(end for _, end in cuts) + .0001):
        raise ValueError("The footage can extend to the end of this clip.")
    rows[index] = row
    return rows


def spans(row, cuts):
    clock = 0
    for a,b in cuts:
        start,end = max(a,row["start"]), min(b,row["end"])
        if start < end:
            yield clock+start-a, end-start, row["offset"]+start-row["start"]
        clock += b-a


def signature(rows):
    return [(r, Path(r["file"]).stat().st_mtime_ns if Path(r["file"]).is_file() else None) for r in rows]


def graph(src, rows, cuts, size, inputs, prefix, cache):
    """Composite silent insert media. Each input has a bounded source range and output clock."""
    w,h = size
    graph = ""
    for row in rows:
        if row["target"]=="screen" or row.get("desktop") or any(row.get(k,"none")!="none" for k in ("entrance","exit")):
            extra,src=footage_motion.composite(src,row,size,inputs,prefix,spans(row,cuts),cache)
            graph+=extra
            continue
        factor = min(w/row["width"],h/row["height"])*row["scale"]
        rw,rh = (max(2,2*round(dim*factor*row.get(axis,1)/2)) for dim,axis in ((row["width"],"stretchX"),(row["height"],"stretchY")))
        x,y = (round(row["x"]*w-rw/2),round(row["y"]*h-rh/2))
        left,top = max(0,x),max(0,y)
        right,bottom = min(w,x+rw), min(h,y+rh)
        visible_w,visible_h = right-left,bottom-top
        if min(visible_w,visible_h) <= 0:
            continue
        if visible_w < rw or visible_h < rh:
            # Crop first so a large or partly off-canvas shot costs at most one canvas.
            sw,sh=row["width"],row["height"]
            cx,cy=round((left-x)*sw/rw),round((top-y)*sh/rh)
            cx,cy=min(sw-1,cx),min(sh-1,cy)
            cw,ch=max(1,min(sw-cx,round(visible_w*sw/rw))),max(1,min(sh-cy,round(visible_h*sh/rh)))
            fit=f"crop={cw}:{ch}:{cx}:{cy}:exact=1,"
        else:
            fit=""
        for at,duration,offset in spans(row,cuts):
            idx = inputs.count("-i")
            tag = f"{prefix}_{idx}"
            extra,media = footage_motion.media_input(inputs,row["file"],row["duration"],offset,duration,prefix)
            graph += extra + f";[{media}]{fit}scale={visible_w}:{visible_h}:flags=lanczos,setsar=1,format=rgba,setpts=PTS-STARTPTS[{tag}img]"
            img = tag+"img"
            if row["radius"]:
                mask = source_views.picture_asset(cache,(visible_w,visible_h),(x-left,y-top,rw,rh),row["radius"],0,False)
                mask_idx = inputs.count("-i")
                inputs.extend(["-i",str(mask)])
                graph += (f";[{img}]split[{tag}rgb][{tag}ac];[{tag}ac]alphaextract[{tag}a];"
                          f"[{mask_idx}:v]format=gray[{tag}mask];[{tag}a][{tag}mask]blend=all_mode=multiply[{tag}round];"
                          f"[{tag}rgb][{tag}round]alphamerge[{tag}rounded]")
                img = tag+"rounded"
            graph += (f";[{img}]setpts=PTS+{at:.6f}/TB[{tag}timed];[{src}][{tag}timed]"
                      f"overlay={left}:{top}:enable='gte(t,{at:.6f})*lt(t,{at+duration:.6f})'[{tag}out]")
            src = tag+"out"
    return graph,src


def preview_proxy(path, cache):
    """Transcode only when the browser reports that it cannot decode the original video."""
    path = Path(path)
    key = hashlib.sha256(json.dumps([str(path),path.stat().st_mtime_ns]).encode()).hexdigest()
    cache.mkdir(parents=True,exist_ok=True)
    target = cache/(key+".mp4")
    if target.is_file():
        return target
    with NamedTemporaryFile(dir=cache,suffix=".mp4",delete=False) as f:
        temp = Path(f.name)
    try:
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(path),"-map","0:v:0","-an","-vf",
                        "scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2",
                        "-c:v","libx264","-pix_fmt","yuv420p","-preset","veryfast","-movflags","+faststart",str(temp)],check=True)
        os.replace(temp,target)
    finally:
        temp.unlink(missing_ok=True)
    return target
