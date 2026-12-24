"""Look up displayed frame timestamps near the playhead, including variable-rate media."""
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
import math

import clip


@lru_cache(maxsize=24)
def origin(path, stamp):
    raw = clip.run(["ffprobe", "-v", "error", "-show_entries", "format=start_time",
                    "-of", "default=nw=1:nk=1", path]).strip()
    return max(0.,float(raw)) if raw and raw != "N/A" else 0.


@lru_cache(maxsize=32)
def window(path, stamp, bucket, span):
    base = origin(path, stamp)
    start = base + max(0., bucket - span)
    end = base + bucket + span + 2
    args = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals",
            f"{start:.6f}%{end:.6f}", "-show_frames", "-show_entries",
            "frame=best_effort_timestamp_time", "-of", "csv=p=0", path]
    times = set()
    for line in clip.run(args).splitlines():
        try: stamp_s = float(line.split(",")[0]) - base
        except ValueError: continue
        if math.isfinite(stamp_s): times.add(round(stamp_s, 6))
    return sorted(times)


def nearby(a, mode, time, step=0):
    if not math.isfinite(time): raise ValueError("Invalid playhead time.")
    p = clip.load(a)
    path = Path(p["source"]) if mode == "orig" else p.dir / ".cache/proxy.mp4"
    if mode!="orig" and p.get("batch") and (p.dir/".cache/preview-sdr.mp4").is_file():
        path=p.dir/".cache/preview-sdr.mp4"
    end = p["duration"]
    t = min(end, max(0., time))
    bucket = int(t // 2) * 2
    span = 2
    while True:
        times = window(str(path), path.stat().st_mtime_ns, bucket, span)
        index=bisect_right(times,t+.000001)-1
        enough_before=(index+min(0,step)>=0 and times[0]<t)
        enough_after=(index+max(1,step)<len(times))
        if (bucket<=span or enough_before) and (bucket+span+2>=end or enough_after):
            if not times: raise ValueError("No readable video frames near the playhead.")
            return times
        span *= 2
