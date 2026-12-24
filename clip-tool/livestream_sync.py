"""Clip Tool • local, non-destructive normalization of a new recording."""
import argparse
import atexit
from collections import Counter
from contextlib import contextmanager
from fractions import Fraction
import hashlib
import heapq
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryFile, TemporaryDirectory
import threading
import time
from uuid import uuid4

import clip

RECIPE = "pt-live-cfr-1"
MEDIA_DIR = "PT Sync"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
JOBS = {}
GUARD = threading.RLock()


def stamp(path):
    s = path.stat()
    return [os.path.normcase(str(path.resolve())), s.st_size, s.st_mtime_ns]


def fingerprint(path):
    return hashlib.sha256(json.dumps([RECIPE, stamp(path)]).encode()).hexdigest()[:20]


def number(value, fallback=0):
    try:
        n = float(value)
        return n if math.isfinite(n) else fallback
    except (ValueError, TypeError):
        return fallback


def fraction(value):
    try:
        fps = Fraction(value)
        if 1 <= fps <= 240:
            return fps.limit_denominator(100000)
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    return None


def source_rate(stream, intervals):
    """Use measured presentation intervals, with metadata to distinguish e.g. 29.97 and 30."""
    nominal = fraction(stream.get("r_frame_rate"))
    average = fraction(stream.get("avg_frame_rate"))
    if not intervals:
        return nominal or average or Fraction(30)
    # Ignore occasional stalls. Average nearby bins to handle 33/34 ms container rounding.
    peak = intervals.most_common(1)[0][0]
    bins = [(us, n) for us, n in intervals.items() if abs(us-peak) <= max(1100, peak*.04)]
    step = sum(us*n for us, n in bins) / sum(n for _, n in bins)
    for rate in (nominal, average):
        if rate and abs(1e6 / float(rate) - step) <= max(2, step*.00025):
            return rate
    rates = [Fraction(i) for i in (1, 5, 10, 12, 15, 20, 24, 25, 30, 48, 50, 60, 90, 100, 120, 240)]
    rates.extend(Fraction(i, 1001) for i in (24000, 30000, 60000, 120000))
    nearest = min(rates, key=lambda v: abs(1e6/float(v)-step))
    if abs(1e6/float(nearest)-step) < step*.035:
        return nearest
    return nominal or average or Fraction(max(1, min(240, round(1e6/step))))


def inputs(meta):
    video = next((s for s in meta["streams"] if s["codec_type"]=="video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise ValueError("No playable video stream was found.")
    tracks = [s for s in meta["streams"] if s["codec_type"]=="audio"]
    return video, tracks


class Timeline:
    """Process packets incrementally. Reorder B frames by presentation time before counting gaps."""
    def __init__(self, meta):
        self.video, self.audio = inputs(meta)
        self.duration = number(meta["format"].get("duration"))
        self.starts = {}
        self.ends = {}
        self.pending = []
        self.intervals = Counter()
        self.audio_last = {}
        self.audio_steps = {}
        self.audio_drift = Counter()
        self.peak_drift = 0
        self.audio_gaps = self.backwards = self.missing = self.duplicates = 0
        self.last_video = None
        self.dts = {}
        for stream in self.audio:
            sample_rate = number(stream.get("sample_rate"))
            if stream["codec_name"]=="aac" and sample_rate:
                count = 2048 if "HE-AAC" in stream.get("profile","") else 1024
                self.audio_steps[stream["index"]] = count/sample_rate
        self.ids = {s["index"] for s in self.audio+[self.video]}

    def picture(self, pts):
        if self.last_video is not None:
            delta = round((pts-self.last_video)*1000000)
            if delta <= 0:
                self.duplicates += 1
            else:
                self.intervals[min(2000000, delta)] += 1
        self.last_video = pts

    def packet(self, index, pts, dts, duration):
        if index not in self.ids:
            return
        if pts is None:
            self.missing += 1
            pts = dts
            if pts is None:
                return
        if dts is not None:
            if dts < self.dts.get(index, dts)-.002:
                self.backwards += 1
            self.dts[index] = dts
        self.starts[index] = min(pts, self.starts.get(index, pts))
        self.ends[index] = max(pts+duration, self.ends.get(index, pts))
        if index == self.video["index"]:
            heapq.heappush(self.pending, pts)
            if len(self.pending) > 32:
                self.picture(heapq.heappop(self.pending))
        else:
            before = self.audio_last.get(index)
            if before:
                delta = pts-before[0]
                expected = self.audio_steps.get(index, before[1])
                if (expected and abs(delta-expected) > .025) or delta > max(.15, expected*3):
                    self.audio_gaps += 1
                    self.audio_drift[index] = 0
                elif index in self.audio_steps and expected:
                    # An AAC clock can drift a fraction of a millisecond per packet.
                    self.audio_drift[index] += delta-expected
                    self.peak_drift = max(self.peak_drift, abs(self.audio_drift[index]))
            self.audio_last[index] = (pts, duration)

    def finish(self):
        while self.pending:
            self.picture(heapq.heappop(self.pending))
        vi = self.video["index"]
        if vi not in self.starts:
            raise ValueError("No readable video timestamps. Check the recording.")
        fps = source_rate(self.video, self.intervals)
        step = 1e6 / float(fps)
        total = sum(self.intervals.values())
        variable = sum(n for us,n in self.intervals.items() if abs(us-step) > max(1400, step*.05))
        stalls = sum(n for us,n in self.intervals.items() if us >= step*1.8)
        issues = []
        if stalls or variable >= max(3, total*.002):
            issues.append("uneven frame timing")
        if self.audio_gaps:
            issues.append("audio timestamp gaps")
        if self.peak_drift > .04:
            issues.append("accumulated audio clock drift")
        if self.duplicates or self.missing or self.backwards:
            issues.append("irregular timestamps")
        if any(i != vi and abs(start-self.starts[vi]) > .075 for i,start in self.starts.items()):
            issues.append("different audio and video start times")
        origin = min(self.starts.values())
        span = max(self.ends.values()) - origin
        if span > max(self.duration*2, self.duration+600) and self.duration > 0:
            raise ValueError("The recording has a large clock jump. Inspect it in Sync Repair first.")
        return dict(fps=str(fps), issues=issues, irregularFrames=variable, longFrames=stalls,
                    audioGaps=self.audio_gaps, repeatedFrames=self.duplicates, missingTimes=self.missing,
                    backwardTimes=self.backwards, seconds=round(span, 6),
                    audioEnds=[round(self.ends.get(s["index"],origin)-origin,6) for s in self.audio],
                    audioDriftMs=round(self.peak_drift*1000,2),
                    videoEnd=round(self.ends[vi]-origin, 6), packets=total+1)


def metadata(source):
    """Recognize only a file in a managed folder. The original path is display/routing metadata."""
    if source.parent.parent.name != MEDIA_DIR or source.is_symlink() or (source.parent/"sync.json").is_symlink():
        return {}
    try:
        data = json.loads((source.parent/"sync.json").read_bytes())
        if (data.get("recipe")==RECIPE and data.get("file")==source.name and
            Path(data["original"]).parent.resolve()==source.parent.parent.parent.resolve()):
            return data
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        pass
    return {}


def cached(target, signature):
    data = metadata(target)
    return bool(data and not target.is_symlink() and target.is_file() and data.get("input")==signature and data.get("output")==stamp(target)[1:])


def command(source, target, meta, report):
    video, audio = inputs(meta)
    fps = report["fps"]
    width, height = video["width"], video["height"]
    if width % 2 or height % 2:
        raise ValueError("H.264 Main needs even dimensions. Use Off to keep this recording at its original size.")
    blocks = ((width+15)//16)*((height+15)//16)
    level = ["-level:v", "4.0"] if (blocks<=8192 and blocks*float(Fraction(fps))<=245760
             and max(width,height)<=4096) else []
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-progress", "pipe:1", "-nostats", "-fflags", "+genpts", "-noautorotate", "-i", str(source),
            "-map", "0:"+str(video["index"]), "-map", "0:a?", "-map_chapters", "0", "-map_metadata", "0",
            "-vf", "fps=fps="+fps+":start_time=0:round=near", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "22", "-pix_fmt", "yuv420p", "-profile:v", "main", *level, "-maxrate", "20M",
            "-bufsize", "25M", "-x264-params", "ref=1:8x8dct=0:weightp=1:subme=2:mixed-refs=0:trellis=0:rc-lookahead=10"]
    if audio:
        # Preserve time across holes in decoded audio, including gaps after a freeze.
        args += ["-af", "aresample=async=1:min_hard_comp=0.025:first_pts=0", "-c:a", "aac", "-b:a", "160k", "-ac", "1"]
    return args + ["-f", "mp4", str(target)]


def verify(before, after, report):
    v, tracks = inputs(before)
    result, out_tracks = inputs(after)
    fps = fraction(result.get("avg_frame_rate"))
    expected = Fraction(report["fps"])
    if (result["codec_name"]!="h264" or not fps or abs(float(fps-expected))>.002 or
        any(v[k]!=result[k] for k in ("width", "height"))):
        raise ValueError("The working copy failed the frame rate or picture size check.")
    def rotation(stream):
        return next((int(item["rotation"])%360 for item in stream.get("side_data_list",[]) if "rotation" in item),0)
    if rotation(result)!=rotation(v) or (v.get("sample_aspect_ratio") not in (None,"N/A","0:1","1:1") and
                                        result.get("sample_aspect_ratio")!=v["sample_aspect_ratio"]):
        raise ValueError("The original rotation or pixel shape could not be preserved.")
    if len(tracks)!=len(out_tracks) or any(
        b["codec_name"]!="aac" or b["channels"]!=1 or a["sample_rate"]!=b["sample_rate"]
        for a,b in zip(tracks, out_tracks)):
        raise ValueError("The audio tracks could not be preserved with these settings.")
    if any(abs(number(s.get("start_time")))>0.06 for s in [result]+out_tracks):
        raise ValueError("The audio and video could not be aligned at the start.")
    if len(before.get("chapters",[])) != len(after.get("chapters",[])):
        raise ValueError("The working copy did not retain all chapter markers.")
    limit = max(.20, 2/float(expected))
    if any(abs(number(s.get("duration"))-end)>limit for s,end in zip(out_tracks,report["audioEnds"])):
        raise ValueError("The audio length changed unexpectedly. Check this recording in Sync Repair.")
    if abs(number(after["format"].get("duration"))-report["seconds"])>limit or abs(
            number(result.get("duration"))-report["videoEnd"])>limit:
        raise ValueError("The recording length changed unexpectedly. Check the source in Sync Repair.")


class Job:
    def __init__(self, a, mode, source, server_lock):
        self.a, self.mode, self.source, self.server_lock = a, mode, source, server_lock
        self.id = uuid4().hex
        self.status = dict(id=self.id, name=source.name, state="running", percent=0, message="Reading recording")
        self.cancelled = threading.Event()
        self.process = None
        self.finished = 0

    def update(self, **changes):
        with GUARD:
            self.status.update(changes)
            if self.status["state"] != "running":
                self.finished = time.monotonic()

    def check(self):
        if self.cancelled.is_set():
            raise InterruptedError("Sync correction cancelled.")

    def stop(self):
        with GUARD:
            if self.finished or self.status.get("publishing"):
                return
            self.cancelled.set()
            if self.process and self.process.poll() is None:
                try:
                    self.process.kill()
                except OSError:
                    pass

    @contextmanager
    def pipe(self, args):
        with TemporaryFile() as errors:
            with GUARD:
                self.check()
                child = self.process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=errors, creationflags=FLAGS)
            try:
                yield child.stdout
                code = child.wait()
                self.check()
                if code:
                    errors.seek(max(0, errors.seek(0, os.SEEK_END)-550))
                    detail = errors.read().decode("utf-8","replace").strip()
                    raise ValueError((detail or "FFmpeg could not process this file.") + " The original is unchanged.")
            finally:
                if child.poll() is None:
                    child.kill()
                child.stdout.close()
                child.wait()
                self.process = None

    def probe(self, path):
        with self.pipe(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-show_chapters",
                        "-of", "json", str(path)]) as data:
            content = data.read()
        return json.loads(content)

    def scan(self, meta):
        self.update(message="Checking video and audio timestamps", percent=1)
        clock = Timeline(meta)
        origin = number(meta["format"].get("start_time"))
        with self.pipe(["ffprobe", "-v", "error", "-show_packets", "-show_entries",
                        "packet=stream_index,pts_time,dts_time,duration_time", "-of", "csv=p=0", str(self.source)]) as rows:
            for n,line in enumerate(rows):
                parts = line.strip().split(b",",4)
                if len(parts)<4 or not parts[0].isdigit():
                    continue
                pts = number(parts[1], None)
                clock.packet(int(parts[0]), pts, number(parts[2],None), number(parts[3]))
                if n%250==0:
                    self.check()
                    if pts is not None and clock.duration>0:
                        self.update(percent=min(19,max(1,int(19*(pts-origin)/clock.duration))))
        return clock.finish()

    def normalize(self, target, meta, report):
        self.update(message="Making a constant frame rate copy", percent=20,
                    detail=", ".join(report["issues"]) or "Always selected")
        with self.pipe(command(self.source, target, meta, report)) as lines:
            for line in lines:
                if line.startswith(b"out_time_us="):
                    self.check()
                    elapsed = number(line.partition(b"=")[2])/1e6
                    self.update(percent=min(97, max(20, 20+int(77*elapsed/max(.001,report["seconds"])))))
        self.update(message="Verifying the working copy", percent=98)
        verify(meta, self.probe(target), report)

    def publish(self, target):
        # Only the new setup is registered. Keep its cache and media separate from the source.
        key = hashlib.sha256(os.path.normcase(str(target)).encode()).hexdigest()[:20]
        fresh = argparse.Namespace(out=str(clip.APPDATA/"intake"/key), folder=self.a.folder,
                                   source=str(target), srt=None)
        folder = clip.pdir(fresh)
        with self.server_lock:
            if not (folder/"project.json").exists():
                clip.cmd_new(fresh,register=False)
            project = clip.load(fresh)
            if (project.get("sync_original") != str(self.source) or project.get("source") != str(target)
                    or project.get("audio")):
                raise ValueError("This setup folder belongs to a different recording.")
            saved = clip.pdir(self.a)/"plan.json"
            if saved.is_file() and not (folder/"plan.json").exists() and not project.get("resolved"):
                from shot_index import store_file
                store_file(folder/"plan.json",saved.read_bytes())
                old = clip.load(self.a)
                project["saved_plan_name"] = old.get("saved_plan_name") or old.get("intake_plan")
                clip.save(fresh, project)
            clip.register_project(fresh)
        return fresh.out

    def run(self):
        try:
            source = self.source
            signature = stamp(source)
            key = fingerprint(source)
            base = source.parent/MEDIA_DIR
            directory = base/key
            if base.resolve()!=base or directory.resolve()!=directory or directory.is_symlink() or base.is_symlink():
                raise ValueError("Choose a recording with an unlinked PT Sync folder.")
            target = directory/(source.stem+".mp4")
            reused = cached(target, signature)
            if reused:
                report = metadata(target)["report"]
            else:
                meta = self.probe(source)
                report = self.scan(meta)
                self.check()
                if stamp(source)!=signature:
                    raise ValueError("The recording changed during the scan. Wait for it to finish saving.")
            if self.mode=="auto" and not report["issues"]:
                self.check()
                self.update(state="done", out=self.a.out, percent=100, report=report, corrected=False,
                            message="Auto found no timing issues. Using the original recording.")
                return
            if not reused:
                # An incomplete, changed or user-owned directory must never be overwritten.
                if directory.exists():
                    raise ValueError("An existing PT Sync copy could not be verified. Keep it safe and move that subfolder before retrying.")
                base.mkdir(exist_ok=True)
                with TemporaryDirectory(prefix=".preparing-", dir=base) as staging:
                    temp = Path(staging)/target.name
                    self.normalize(temp, meta, report)
                    if stamp(source)!=signature:
                        raise ValueError("The recording changed during conversion. Choose it again after saving.")
                    receipt = dict(recipe=RECIPE, original=str(source), file=target.name,
                                   input=signature, output=stamp(temp)[1:], report=report)
                    (temp.parent/"sync.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
                    with GUARD:
                        self.check()
                        self.update(publishing=True)
                    # Rename the complete directory on the same drive. Avoid replacing any file.
                    Path(staging).rename(directory)
            with GUARD:
                self.check()
                self.update(publishing=True, percent=99, message="Opening the corrected recording")
            out = self.publish(target)
            self.update(state="done", percent=100, out=out, corrected=True, reused=reused,
                        report=report, message="Reusing verified working copy." if reused else "Working copy ready.")
        except InterruptedError:
            self.update(state="cancelled", message="Cancelled. The original is unchanged.")
        except (Exception, SystemExit) as error:
            self.update(state="failed", message=str(error) or "Sync correction failed. The original is unchanged.")


def request(a, data, lock):
    action = data.get("action")
    with GUARD:
        for ident, old in list(JOBS.items()):
            if old.finished and time.monotonic()-old.finished>3600:
                JOBS.pop(ident,None)
        if action=="sync-start":
            mode = data.get("mode")
            if mode not in ("off","auto","always"):
                raise ValueError("Choose Off, Auto or Always.")
            p = clip.load(a)
            if mode=="off" or p.get("sync_original"):
                return dict(state="done", out=a.out, message="Using the selected recording.")
            source = Path(p["source"]).resolve()
            if p.get("batch") or source.parent!=Path(a.folder).resolve() or not source.is_file():
                raise ValueError("Choose the original video in Clip Tool.")
            for job in JOBS.values():
                if job.source==source and not job.finished:
                    if job.a.out==a.out and job.mode==mode:
                        return dict(job.status)
                    raise ValueError("This recording is already being prepared. Wait for that job to finish.")
            job = Job(a, mode, source, lock)
            JOBS[job.id] = job
            threading.Thread(target=job.run, name="PT-LiveSync", daemon=True).start()
        else:
            job = JOBS.get(data.get("id"))
            if job is None or job.a.out != a.out:
                raise ValueError("This sync job has ended. Choose the recording again.")
            if action=="sync-cancel":
                job.stop()
            elif action!="sync-status":
                raise ValueError("Unknown sync action.")
        return dict(job.status)


@atexit.register
def shutdown():
    with GUARD:
        for task in JOBS.values():
            task.stop()
