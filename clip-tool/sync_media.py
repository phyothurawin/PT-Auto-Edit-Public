"""Local media I/O for Sync Repair. All edit times refer to playback from zero."""
import ctypes
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile


class Cancelled(Exception):
    pass


def unrestricted(process=None):
    pass


def suspend(process, paused):
    """Suspend only the child this worker launched."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        name = "NtSuspendProcess" if paused else "NtResumeProcess"
        func = getattr(ctypes.WinDLL("ntdll"), name)
        func.argtypes = [ctypes.c_void_p]
        func.restype = ctypes.c_long
        status = func(int(process._handle))
        if status and process.poll() is None:
            raise OSError(f"Windows could not change the media worker state ({status}).")
    else:
        try:
            os.kill(process.pid, signal.SIGSTOP if paused else signal.SIGCONT)
        except ProcessLookupError:
            pass


def run(args, gate=unrestricted, tick=None):
    """Avoid pipe deadlocks and unbounded logs. Output is small except short raw analysis windows."""
    gate()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen([str(x) for x in args], stdin=subprocess.DEVNULL, stdout=output,
                              stderr=errors, creationflags=flags) as child:
            try:
                while True:
                    try:
                        child.wait(timeout=.2)
                        break
                    except subprocess.TimeoutExpired:
                        gate(child)
                        if tick:
                            tick()
            except BaseException:
                child.kill()
                child.wait()
                raise
        errors.seek(max(0, errors.seek(0, 2) - 6000))
        if child.returncode:
            msg = errors.read().decode("utf-8", "replace").strip()
            raise ValueError(msg[-900:] or f"{Path(args[0]).name} stopped with code {child.returncode}")
        output.seek(0)
        return output.read()


def ffmpeg(level="error"):
    return ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-loglevel", level,
            "-filter_threads", "1", "-filter_complex_threads", "1", "-threads", "1"]


def fingerprint(path):
    s = Path(path).stat()
    return f"{s.st_size}:{s.st_mtime_ns}"


def media(path, gate=unrestricted):
    data = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path], gate))
    streams = data["streams"]
    def pick(kind):
        rows = [s for s in streams if s["codec_type"] == kind and not s.get("disposition", {}).get("attached_pic")]
        return max(rows, key=lambda s: s.get("disposition", {}).get("default", 0), default=None)
    video, audio = pick("video"), pick("audio")
    if not video or not audio:
        raise ValueError("A picture track and an audio track are both required to check sync.")
    fmt=data["format"]
    def number(value,default=None):
        try:
            value=float(value)
            return value if math.isfinite(value) else default
        except (TypeError,ValueError):
            return default
    origin=number(fmt.get("start_time"),0.)
    ends=[]
    for stream in (video,audio):
        length=number(stream.get("duration"))
        if length is not None:
            ends.append(number(stream.get("start_time"),origin)+length)
        elif "matroska" in fmt.get("format_name","") or "webm" in fmt.get("format_name",""):
            stamp=stream.get("tags",{}).get("DURATION","")
            if re.fullmatch(r"\d+:\d{2}:\d{2}(?:\.\d+)?",stamp):
                h,m,s=stamp.split(":")
                ends.append(3600*int(h)+60*int(m)+float(s))
    duration=max(ends)-origin if len(ends)==2 else number(fmt.get("duration"),0.)
    if duration<=0:
        raise ValueError("The recording has no readable duration.")
    return dict(video=video,audio=audio,streams=streams,duration=duration,origin=origin)


def progress_reader(path, duration, update):
    def read():
        try:
            with path.open("rb") as f:
                f.seek(max(0, f.seek(0, 2) - 2048))
                values = re.findall(rb"(?m)^out_time_us=(\d+)", f.read())
            if values:
                update(min(.99, int(values[-1]) / 1e6 / duration))
        except FileNotFoundError:
            pass
    return read


def freeze_ranges(path, info, work, gate=unrestricted, update=lambda x: None):
    progress = Path(work) / "scan-progress"
    # Route metadata to stdout; the progress file is separate. fps also exposes long PTS gaps.
    vf = ("fps=12,scale=240:240:force_original_aspect_ratio=decrease:flags=fast_bilinear,"
          "format=gray,freezedetect=n=-52dB:d=0.65,metadata=mode=print:file=-")
    cmd = ffmpeg() + ["-progress", progress, "-i", path, "-map", f"0:{info['video']['index']}",
                      "-an", "-vf", vf, "-threads", "1", "-f", "null", "-"]
    raw = run(cmd, gate, progress_reader(progress, info["duration"], update)).decode(errors="replace")
    start = None
    ranges = []
    for name, value in re.findall(r"lavfi\.freezedetect\.freeze_(start|end)=([-\d.eE+]+)", raw):
        t = min(info["duration"], max(0., float(value)))
        if name == "start":
            start = t
        elif start is not None and t > start:
            ranges.append((start, t))
            start = None
    if start is not None and start < info["duration"]:
        ranges.append((start, info["duration"]))
    # Recheck short candidates at the source cadence. The fast scan timestamps are rounded to 1/12 s.
    for i,(a,b) in enumerate(ranges):
        if b>=info["duration"]-.001:
            continue
        origin=max(0.,a-.6) if b-a<=12 else max(0.,b-1.5)
        local=run(ffmpeg()+["-ss",f"{origin:.6f}","-i",path,"-t",f"{b-origin+.8:.6f}",
                  "-map",f"0:{info['video']['index']}","-an","-vf",vf.replace("fps=12,",""),
                  "-threads","1","-f","null","-"],gate).decode(errors="replace")
        matches=re.findall(r"lavfi\.freezedetect\.freeze_(start|end)=([-\d.eE+]+)",local)
        for (one,x),(two,y) in zip(matches,matches[1:]):
            aa,bb=origin+float(x),origin+float(y)
            if one=="start" and two=="end" and (b-a>12 or abs(a-aa)<.3) and abs(b-bb)<.3:
                ranges[i]=(a if b-a>12 else max(0.,aa),min(info["duration"],bb))
                break
    return ranges


def validate_edits(rows, duration):
    edits = []
    end = 0.
    for r in sorted(rows, key=lambda r: float(r["start"])):
        a, b, delay = (float(r[k]) for k in ("start", "end", "delay"))
        if not all(map(math.isfinite, (a, b, delay))) or not 0 <= a < b <= duration + .001:
            raise ValueError("Each repair needs a start and end inside the recording.")
        if a < end - .000001:
            raise ValueError("Repair ranges overlap. Adjust the start or end of one range.")
        if not 0 < abs(delay) <= 5 or abs(delay) >= b-a:
            raise ValueError("Use a nonzero offset up to five seconds, shorter than the selected range.")
        edits.append((a, min(b, duration), delay))
        end = b
    return edits


def pcm_format(audio):
    # AAC typically decodes to float. Preserve native sample precision for lossless inputs too.
    fmt = audio.get("sample_fmt", "fltp").rstrip("p")
    return {"u8": ("u8", "pcm_u8", 1, 128), "s16": ("s16le", "pcm_s16le", 2, 0),
            "s32": ("s32le", "pcm_s32le", 4, 0), "s64": ("s64le", "pcm_s64le", 8, 0),
            "flt": ("f32le", "pcm_f32le", 4, 0), "dbl": ("f64le", "pcm_f64le", 8, 0)}[fmt]


def write_copy(path, info, rows, destination, work, gate=unrestricted, update=lambda x: None):
    """Decode only primary audio. Copy samples outside each changed interval verbatim."""
    edits = validate_edits(rows, info["duration"])
    if not edits:
        raise ValueError("No audio repair was selected.")
    work, destination = Path(work), Path(destination)
    raw = work/"source.pcm"
    audio = info["audio"]
    rate, channels = int(audio["sample_rate"]), int(audio["channels"])
    fmt, codec, width, zero = pcm_format(audio)
    stride, duration = width*channels, info["duration"]
    def ff(args, lo, hi):
        progress = work/f"pass-{lo}"
        run(ffmpeg() + ["-progress", progress] + args, gate,
            progress_reader(progress, duration, lambda x: update(lo+(hi-lo)*x)))
    ff(["-y", "-i", path, "-map", f"0:{audio['index']}", "-af", "aresample=async=1:first_pts=0",
        "-c:a", codec, "-f", fmt, raw], 0, .38)
    total = raw.stat().st_size // stride
    if not total:
        raise ValueError("The recording contains no decodable audio samples.")
    # In-place moves proceed in memmove order. Only the sanctioned interval can be touched.
    with raw.open("r+b") as file:
        for i, (a, b, delay) in enumerate(edits):
            left, right = min(total, round(a*rate)), min(total, round(b*rate))
            shift = round(delay*rate)
            if right-left <= abs(shift):
                raise ValueError("A repair extends beyond the recorded audio.")
            first = left if shift > 0 else left-shift
            last = right-shift if shift > 0 else right
            remaining = last-first
            while remaining:
                gate()
                n = min(remaining, max(1, (1 << 20)//stride))
                src = first+remaining-n if shift > 0 else last-remaining
                file.seek(src*stride)
                block = file.read(n*stride)
                if len(block) != n*stride:
                    raise OSError("The temporary audio file is incomplete.")
                file.seek((src+shift)*stride)
                file.write(block)
                remaining -= n
            file.seek((left if shift > 0 else right+shift)*stride)
            file.write(bytes([zero])*(abs(shift)*stride))
            update(.38+.08*(i+1)/len(edits))
    # Clip Tool reads the first audio stream. Put corrected speech there and retain alternate tracks.
    args = ["-n", "-copyts", "-start_at_zero", "-i", path, "-f", fmt, "-ar", str(rate), "-ac", str(channels)]
    if audio.get("channel_layout") and audio["channel_layout"] != "unknown":
        args += ["-channel_layout", audio["channel_layout"]]
    args += ["-i", raw]
    mapping=list(info["streams"])
    first=next(i for i,s in enumerate(mapping) if s["codec_type"]=="audio")
    chosen=next(i for i,s in enumerate(mapping) if s["index"]==audio["index"])
    mapping[first],mapping[chosen]=mapping[chosen],mapping[first]
    for s in mapping:
        args += ["-map", "1:a:0" if s["index"] == audio["index"] else f"0:{s['index']}"]
    idx = first
    dispositions = "+".join(k for k,v in audio.get("disposition", {}).items() if v)
    args += ["-map_metadata", "0", "-map_chapters", "0", "-c", "copy",
             f"-map_metadata:s:{idx}", f"0:s:{audio['index']}", f"-disposition:{idx}", dispositions or "0",
             "-avoid_negative_ts", "disabled", "-f", "matroska", destination]
    ff(args, .46, .95)
    checked = media(destination, gate)
    if (any(checked["video"].get(k)!=info["video"].get(k) for k in ("codec_name","width","height"))
            or len(checked["streams"]) != len(info["streams"]) or checked["audio"]["codec_name"] != codec
            or int(checked["audio"]["sample_rate"]) != rate or int(checked["audio"]["channels"]) != channels
            or abs(checked["duration"]-duration) > .25):
        raise ValueError("The repaired file did not pass its track and duration checks.")
    update(1.)


def preview(path, info, row, at, dest, gate=unrestricted, preroll=0.):
    """A light H.264 preview with original or candidate audio, using the same range mapping."""
    start = max(0., min(info["duration"]-min(6.,info["duration"]), at-2.))
    length = min(6., info["duration"]-start)
    delay = float(row.get("delay", 0))
    a, b = row["start"], row["end"]
    audio = f"0:{info['audio']['index']}"
    # Seek a bounded input window, retaining enough leading/trailing material for the requested offset.
    seek = max(0., math.floor(start-max(abs(delay),preroll)-.12))
    def piece(lo, hi, shift):
        return f"[{audio}]aresample=async=1:first_pts=0,atrim=start={lo-seek-shift:.6f}:end={hi-seek-shift:.6f},asetpts=PTS-STARTPTS"
    edge = a+delay if delay>0 else b+delay
    splits = sorted(set(max(start,min(start+length,t)) for t in (start,start+length,a,b,edge)))
    filters = []
    for lo, hi in zip(splits, splits[1:]):
        mid = (lo+hi)/2
        inside = a <= mid < b
        shift = delay if inside else 0.
        if inside and not a <= mid-shift < b:
            graph = f"[{audio}]aresample=async=1:first_pts=0,atrim=start={lo-seek:.6f}:end={hi-seek:.6f},asetpts=PTS-STARTPTS,volume=0"
        else:
            graph = piece(lo, hi, shift)
        filters.append(graph+f"[s{len(filters)}]")
    count = len(filters)
    filters.append("".join(f"[s{i}]" for i in range(count))+f"concat=n={count}:v=0:a=1[p]")
    vf = f"trim=start={start-seek:.6f}:duration={length:.6f},setpts=PTS-STARTPTS,scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    run(ffmpeg()+["-y","-ss",f"{seek:.6f}","-i",path,"-filter_complex",";".join(filters),"-map",f"0:{info['video']['index']}",
                  "-map","[p]","-vf",vf,"-t",f"{length:.6f}","-c:v","libx264","-threads","1","-preset","ultrafast",
                  "-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",dest],gate)
