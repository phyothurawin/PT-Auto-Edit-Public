"""User-started local measurements. No ASR, network calls or project mutations."""
from bisect import bisect_left
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading

import numpy as np

import source_waveform
import clip
from speech_ending import pitch_contour

VERSION = 3
JOBS = {}
GUARD = threading.RLock()


def stamp(p):
    alternate = p.get("audio")
    ids = [VERSION,source_waveform.identity(p["source"]),clip.SR]
    if alternate and Path(alternate).is_file():
        ids.append(source_waveform.identity(alternate))
    return hashlib.sha256(json.dumps(ids).encode()).hexdigest()


def location(p):
    return p.dir / ".cache" / "browser-audio.json"


@lru_cache(maxsize=4)
def _read(file, modified, length):
    return json.loads(file.read_bytes())


def result(p):
    try:
        path = location(p)
        st = path.stat()
        data = _read(path, st.st_mtime_ns, st.st_size)
        if data["source"] == stamp(p) and isinstance(data["gaps"], list):
            return data
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def measure(samples, envelope, progress):
    rate = clip.SR
    hop = rate // 100
    db = np.frombuffer(envelope[1], dtype="u1").astype(np.float32) * .5 - 96
    length = len(db)
    if length < 20:
        raise ValueError("Too little audio to analyze.")
    peak = float(np.max(db))
    if not np.isfinite(peak) or peak < -72:
        raise ValueError("No clear audio detected. Check the recording’s audio track.")
    # Use a separate floor for each minute so a louder guest does not mask the host.
    quiet = np.empty(length, dtype=bool)
    for i in range(0, length, 6000):
        chunk = db[i:i+6000]
        floor, voice = np.percentile(chunk, [12, 92])
        threshold = min(max(voice, peak-15)-13, -29, max(-58, floor+6, voice-26))
        quiet[i:i+6000] = chunk < threshold
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    gaps = []
    for n,(i,j) in enumerate(edges):
        if n % 40 == 0:
            progress(45+int(54*n/len(edges)))
        if j-i < 6:
            continue
        change = None
        if j-i >= 12 and 25 <= i <= len(samples)//hop:
            change = pitch_contour(samples[max(0, i-55)*hop:i*hop], rate)
        gaps.append([int(i)/100, int(j)/100, round(float(np.mean(db[i:j])),1),
                     None if change is None else round(change,1)])
    return dict(gaps=gaps, seconds=length/100, peak=round(peak,1))


def run(p, key, task):
    def report(percent):
        if task["cancel"].is_set():
            raise InterruptedError()
        task["percent"] = percent
    try:
        target = location(p)
        cache = target.parent
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            # Match the waveform's source, preferred stream and PTS clock. The
            # Whisper mono cache may instead belong to an external sidecar.
            envelope = source_waveform.prepare(cache,p)
            if not envelope[1]:
                raise ValueError("No audio track. Check the source recording.")
            report(10)
            media = p["source"]
            stream = source_waveform.audio_stream(media)
            if stream is None:
                media = p["audio"]
                stream = source_waveform.audio_stream(media)
            pcm = Path(temp)/"pitch.f32"
            # Pitch needs actual samples. Keep the aligned mono copy only for the scan.
            args = ["ffmpeg","-v","error","-nostdin","-threads","1","-i",str(media),
                    "-map",f"0:{stream}","-vn","-af","aresample=16000:async=1:first_pts=0",
                    "-ac","1","-ar",str(clip.SR),"-f","f32le",str(pcm)]
            with subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  creationflags=source_waveform.FLAGS) as proc:
                try:
                    while proc.poll() is None:
                        size = pcm.stat().st_size if pcm.exists() else 0
                        report(10+min(34,int(size*34/(640*len(envelope[1])))))
                        task["cancel"].wait(.15)
                    if proc.returncode or not pcm.is_file() or not pcm.stat().st_size:
                        raise ValueError("Could not read the audio for pitch analysis.")
                finally:
                    if proc.poll() is None:
                        proc.kill()
            report(45)
            samples = np.memmap(pcm, dtype="<f4", mode="r")
            try:
                data = measure(samples, envelope, report)
            finally:
                del samples
            if key != stamp(p):
                raise ValueError("Recording changed during analysis. Run Audio Analysis again.")
            staged = Path(temp)/"analysis.json"
            staged.write_text(json.dumps(dict(source=key, **data), allow_nan=False),encoding="utf-8")
            report(99)
            os.replace(staged, target)
    except InterruptedError:
        task["message"] = "Audio Analysis stopped."
    except Exception as exc:
        task["message"] = str(exc) or type(exc).__name__
    finally:
        task["running"] = False


def status(p, action="status"):
    with GUARD:
        key = stamp(p)
        task = JOBS.get(str(p.dir), {})
        if task.get("running"):
            if action == "cancel":
                task["cancel"].set()
            return dict(state="running", percent=task["percent"], stopping=task["cancel"].is_set())
        data = result(p)
        if data is not None:
            return dict(state="ready", count=len(data["gaps"]), seconds=data["seconds"])
        if action == "analyze":
            task = dict(running=True, percent=1, cancel=threading.Event(), key=key)
            JOBS[str(p.dir)] = task
            threading.Thread(target=run, args=(p,key,task), daemon=True, name="Local audio analysis").start()
            return dict(state="running", percent=1)
        return dict(state="missing", message=task.get("message","") if task.get("key")==key else "")


class Evidence:
    """Intersect each acoustic gap with the space between aligned words."""
    def __init__(self, data, words, duration):
        self.words = words
        self.duration = min(duration, data["seconds"])
        self.gaps = data["gaps"]
        self.starts = [g[0] for g in self.gaps]

    def after(self, index):
        end = self.words[index][2]
        limit = self.words[index+1][1] if index+1 < len(self.words) else self.duration
        first = max(0,bisect_left(self.starts,end)-1)
        for start,stop,db,pitch in self.gaps[first:first+4]:
            # The final word can run past the predicted time. Only use the first
            # quiet interval, bounded by another known word and a firm time limit.
            late = start > end+.22
            if start >= limit or (late and (index+1 >= len(self.words) or start>end+2.5)):
                break
            if late and (stop-start < .1199 or (pitch is not None and pitch>1.5)
                         or any(x<start and y>end for x,y,*_ in self.gaps[first:first+4])):
                break
            if start < end-.28:
                continue
            a,b = max(start,end), min(stop,limit,self.duration)
            if b-a < .0599:
                continue
            if late and b-a < .1199:
                break
            return dict(realigned=late, gap_ms=round((b-a)*1000), quiet=[round(a,3),round(b,3)],
                        out=round(a+min(.32,(b-a)*.5),3), db=db,
                        pitch_semitones=pitch, rising=pitch is not None and pitch>1.5)
        return None

    def start(self, index):
        when = self.words[index][1]
        if not index:
            return round(max(0,when-.08),3)
        # A long break between selected excerpts may contain other sounds.
        # Look backwards from the new word rather than forwards from the old one.
        limit = self.words[index-1][2]
        i = bisect_left(self.starts,when)-1
        if i>=0:
            start,stop,*_ = self.gaps[i]
            a,b = max(start,limit),min(stop,when)
            if (b-a>=.06 and b>=when-.13) or (b-a>=.1199 and when-2.5<=b<when-.13):
                return round(max((a+b)/2,b-.08),3)
        return round(when,3)
