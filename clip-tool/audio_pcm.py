"""Prepare the local mono audio shared by the waveform and speech analysis."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
import time


def ready(path):
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    return size >= 4 and size % 4 == 0


@contextmanager
def writer_lock(cache):
    # The editor and the transcription worker may be separate processes.
    # The OS releases this lock if the owner exits during decoding.
    with (cache / "audio-pcm.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    time.sleep(.1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def ensure(cache, project, sample_rate):
    path = cache / "audio.f32"
    if ready(path):
        return path
    cache.mkdir(parents=True, exist_ok=True)
    with writer_lock(cache):
        if ready(path):
            return path
        source = Path(project.get("audio") or project["source"])
        if not source.is_file():
            raise ValueError("Audio source missing. Reconnect the recording and reopen the project.")
        with NamedTemporaryFile(dir=cache, suffix=".partial", delete=False) as temp:
            partial = Path(temp.name)
        try:
            sync = ["-af", "aresample=async=1:first_pts=0"] if project.get("batch") else []
            result = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source),
                 "-vn", *sync, "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", str(partial)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode or not ready(partial):
                raise ValueError("FFmpeg could not read the audio. Check the recording and reopen the project.")
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)
    return path
