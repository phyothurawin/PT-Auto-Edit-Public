"""Measure stationary black borders on the original recording, once per source."""
from functools import lru_cache
import json
import math
from pathlib import Path
import subprocess

import numpy as np
from shot_index import store_file

SAMPLE_W, SAMPLE_H = 360, 320


def stable_margin(samples, resolution):
    if len(samples) < 3:
        return 0.
    widths = []
    for bright in samples:
        if not bright.any():
            return 0.
        left = int(np.argmax(bright))
        right = int(np.argmax(bright[::-1]))
        if min(left,right) < 2 or max(left,right) > .35*resolution or abs(left-right) > 3:
            return 0.
        widths.append(max(left,right))
    if max(widths)-min(widths) > 3:
        return 0.
    # Include the interpolated edge pixel, which otherwise leaves a dark hairline at HD.
    return (max(widths)+1)/resolution


@lru_cache(maxsize=48)
def borders(source, stamp, size, duration, folder):
    path=Path(folder)/".cache"/"portrait-edges.json"
    tag=["borders-v2",source,stamp,size]
    if path.is_file():
        try:
            saved=json.loads(path.read_text())
            if saved["source"]==tag:return tuple(saved["borders"])
        except (ValueError,KeyError,OSError):pass
    columns,rows=[],[]
    for part in (.16,.47,.79,.34,.63):
        cmd=["ffmpeg","-v","error","-nostdin","-ss",str(duration*part),"-threads","2","-i",source,
             "-map","0:v:0","-frames:v","1","-vf",f"scale={SAMPLE_W}:{SAMPLE_H}:out_range=full,format=gray",
             "-filter_threads","1","-threads","1","-f","rawvideo","-"]
        try:r=subprocess.run(cmd,capture_output=True,timeout=8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except (OSError,subprocess.TimeoutExpired):return (0.,0.)
        if r.returncode or len(r.stdout)!=SAMPLE_W*SAMPLE_H:continue
        pixels=np.frombuffer(r.stdout,np.uint8).reshape(SAMPLE_H,SAMPLE_W)
        if np.quantile(pixels,.90)<35:continue
        columns.append(np.quantile(pixels[6:-6],.95,axis=0)>20)
        rows.append(np.quantile(pixels[:,6:-6],.95,axis=1)>20)
        if len(rows)==3:break
    result=(stable_margin(columns,SAMPLE_W),stable_margin(rows,SAMPLE_H))
    try:
        store_file(path,json.dumps({"source":tag,"borders":result}).encode())
    except OSError:
        pass  # A busy or read-only cache must not change the measured framing.
    return result


def measure(source,stamp,size,duration,folder):
    return borders(source,stamp,size,duration,folder)[0]


def source_borders(p):
    src=Path(p["source"])
    try:
        st=src.stat()
        x,y=borders(str(src),st.st_mtime_ns,st.st_size,p["duration"],str(p.dir))
    except OSError:return 0,0
    # Chroma-safe insets, in display coordinates (FFmpeg autorotates the source).
    return (2*math.ceil(p["width"]*x/2),2*math.ceil(p["height"]*y/2))
