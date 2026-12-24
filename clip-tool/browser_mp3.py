"""Full recording MP3 for Browser AI. No project fields or editorial caches are modified."""
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
import atexit
import hashlib
import json
import math
import os
import subprocess
import sys
import threading

import clip
import source_waveform

GUARD = threading.RLock()
JOBS = {}
PROCESSES = set()
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TAG = "PT Auto Edit MP3 v1 "


def stamp(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def media_key(source):
    raw = json.dumps([os.path.normcase(source.name), *stamp(source)])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


@lru_cache(maxsize=192)
def inspect_mp3(path, revision):
    # revision is part of the cache key, so replacing an MP3 invalidates the result.
    try:
        proc = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_name:format=duration:format_tags=comment",
            "-of", "json", str(path)], capture_output=True, timeout=15, creationflags=FLAGS)
        if proc.returncode:
            return None
        data = json.loads(proc.stdout)
        if data["streams"][0]["codec_name"] != "mp3":
            return None
        info = data["format"]
        return float(info["duration"]), info.get("tags", {}).get("comment", "")
    except (KeyError, TypeError, IndexError, ValueError, subprocess.TimeoutExpired):
        return None


def matches(path, duration, key):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        return False
    result = inspect_mp3(path, stamp(path))
    if not result:
        return False
    length, comment = result
    if comment.startswith(TAG) and comment != TAG+key:
        return False
    return length > 0 and abs(length-duration) <= min(2.0, max(.25, duration*.002))


def find(source, duration, key):
    # Clip Tool's generic "audio" field can be a different MP3 of similar length.
    # Restrict discovery to the recording's own name and our own working files.
    folder = source.parent/"MP3"
    candidates = []
    if folder.is_dir() and folder.resolve() == folder:
        candidates += [folder/(source.stem+".mp3"), folder/(source.stem+" - "+key[:10]+".mp3")]
    candidates += [source.with_suffix(".mp3"), source.with_suffix(".MP3"), source.with_name(source.name+".mp3")]
    for path in dict.fromkeys(candidates):
        try:
            if matches(path, duration, key):
                return path
        except FileNotFoundError:
            continue
    return None


def reveal(path):
    if sys.platform == "win32":
        # Same Explorer selection syntax as the editor's Show in folder command.
        subprocess.Popen('explorer.exe /select,"'+str(path.resolve(strict=True))+'"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


def publish(temp, dest):
    # Both paths are on the same volume. Never replace a file that appeared concurrently.
    if os.name == "nt":
        os.rename(temp, dest)
    else:
        os.link(temp, dest)


def extract(source, duration, key, state):
    try:
        track = source_waveform.audio_stream(source)
        if track is None:
            raise ValueError("This recording has no audio track.")
        folder = source.parent/"MP3"
        folder.mkdir(exist_ok=True)
        if folder.resolve() != folder or folder.is_symlink():
            raise ValueError("The MP3 folder links elsewhere. Choose a regular folder beside the recording.")
        target = folder/(source.stem+".mp3")
        if os.path.lexists(target):
            target = folder/(source.stem+" - "+key[:10]+".mp3")
            if os.path.lexists(target):
                raise ValueError("Another file already uses this MP3 name. Move it and retry.")
        with TemporaryDirectory(dir=folder, prefix=".extract-") as tmp, TemporaryFile() as errors:
            partial = Path(tmp)/"audio.mp3"
            cmd = ["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-n",
                   "-progress","pipe:1","-nostats","-i",str(source),"-map",f"0:{track}",
                   "-vn","-sn","-dn","-map_metadata","-1","-map_chapters","-1",
                   "-af","aresample=async=1:min_hard_comp=0.025:first_pts=0,apad",
                   "-t",str(duration),"-ac","1","-ar","32000","-c:a","libmp3lame","-b:a","64k",
                   "-metadata","comment="+TAG+key,"-f","mp3",str(partial)]
            with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=errors, creationflags=FLAGS) as proc:
                with GUARD:
                    PROCESSES.add(proc)
                try:
                    for line in proc.stdout:
                        if line.startswith(b"out_time_us="):
                            try:
                                progress = int(line.partition(b"=")[2])/(10000*duration)
                            except ValueError:
                                continue
                            with GUARD:
                                state["percent"] = min(99,max(0,int(progress)))
                    if proc.wait():
                        errors.seek(max(0,errors.seek(0,os.SEEK_END)-250))
                        detail = errors.read().decode("utf-8","replace").strip()
                        raise ValueError("FFmpeg could not extract the recording. "+detail)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    with GUARD:
                        PROCESSES.discard(proc)
            if media_key(source) != key:
                raise ValueError("The recording changed. Reopen it and try again.")
            if not matches(partial,duration,key):
                raise ValueError("The MP3 failed its audio or duration check. Try again.")
            publish(partial, target)
        with GUARD:
            state.update(state="ready",percent=100)
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
        with GUARD:
            state.update(state="failed",message=str(exc) or "MP3 extraction failed.")
    finally:
        with GUARD:
            if state["state"]=="running":
                state.update(state="failed",message="Extraction stopped. Please retry.")


def request(server, body):
    # The browser supplies only a registered project id. No user-supplied output path.
    with server.LOCK:
        a = server.args_for(body["out"])
        if not (clip.pdir(a)/"project.json").is_file():
            raise ValueError("Open a Clip Tool recording first.")
        project = clip.load(a)
    if project.get("batch") or project.get("editor_ai_copy"):
        raise ValueError("Open the original Clip Tool project.")
    source = Path(project["source"]).resolve()
    duration = float(project["duration"])
    if not source.is_file() or not math.isfinite(duration) or duration<=0:
        raise ValueError("Reconnect the video and reopen the project.")
    action = body["action"]
    if action not in ("mp3-status","mp3-extract","mp3-open"):
        raise ValueError("Unknown MP3 action.")
    key = media_key(source)
    with GUARD:
        previous = JOBS.get(source)
        if previous and previous["state"]=="running":
            return dict(previous)
        if previous and previous["key"]!=key:
            previous=None
    path = find(source,duration,key)
    if path is not None:
        if action=="mp3-open":
            reveal(path)
        return dict(state="ready",name=path.name,path=str(path))
    if action=="mp3-open":
        return dict(state="missing",message="The MP3 was moved or removed. Extract it again.")
    with GUARD:
        # Two windows can ask for the same recording during discovery.
        latest=JOBS.get(source)
        if latest is not previous and latest and latest["key"]==key:
            return dict(state="running",percent=latest.get("percent",0))
        if action=="mp3-status":
            if previous and previous["state"]=="failed":
                return dict(previous)
            return dict(state="missing")
        state=JOBS[source]=dict(state="running",key=key,percent=0)
        worker=threading.Thread(target=extract,args=(source,duration,key,state),daemon=True,name="PT-MP3")
        worker.start()
        return dict(state)


@atexit.register
def shutdown():
    with GUARD:
        for proc in tuple(PROCESSES):
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
