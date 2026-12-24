"""A 10 ms source-time audio envelope for the timeline, independent of Whisper."""
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
from tempfile import NamedTemporaryFile, TemporaryFile

from audio_pcm import writer_lock

HZ = 100
HEADER = struct.Struct("<4sIB")
MAGIC = b"PTW1"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RMS = b"lavfi.astats.Overall.RMS_level="


def identity(name):
    path = Path(name)
    stat = path.stat()
    return [os.path.normcase(str(path.resolve())), stat.st_size, stat.st_mtime_ns]


def audio_stream(source):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=index:stream_disposition=default", "-of", "json", str(source)],
        capture_output=True, creationflags=FLAGS)
    if result.returncode:
        raise ValueError(f"Could not read audio tracks from {Path(source).name}.")
    tracks = json.loads(result.stdout)["streams"]
    if tracks:
        chosen = next((s for s in tracks if s.get("disposition", {}).get("default")), tracks[0])
        return chosen["index"]
    return None


def levels(source, stream, cancel=None):
    # Preserve the decoder's input clock and sample every channel. A stereo mixdown
    # can cancel equal and opposite signals even when both speakers are audible.
    filters = ("aresample=16000:async=1:first_pts=0,asetnsamples=n=160:p=1,"
               "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
               "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-")
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-map", f"0:{stream}",
               "-vn", "-af", filters, "-f", "null", "-"]
    values = bytearray()
    at = 0
    with TemporaryFile() as errors, subprocess.Popen(command, stdout=subprocess.PIPE,
                                                     stderr=errors, creationflags=FLAGS) as proc:
        try:
            for line in proc.stdout:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError()
                if line.startswith(b"frame:"):
                    # PTS is in samples at 16 kHz after resampling.
                    at = max(0, int(line.partition(b"pts:")[2].split(None, 1)[0]) // 160)
                elif line.startswith(RMS):
                    db = float(line[len(RMS):])
                    level = min(255, max(0, round((db + 96) * 2))) if math.isfinite(db) else 0
                    if at >= len(values):
                        values.extend(bytes(at - len(values)))
                        values.append(level)
                    else:
                        values[at] = max(values[at], level)
            if proc.wait() or not values:
                errors.seek(max(0, errors.seek(0, os.SEEK_END)-350))
                reason = errors.read().decode("utf-8", errors="replace").strip()
                raise ValueError("Could not extract the audio waveform. " + (reason or "No samples were decoded."))
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
    return values


def read_cache(path):
    try:
        with path.open("rb") as f:
            header = f.read(HEADER.size)
            if len(header) != HEADER.size:
                return None
            magic, count, peak = HEADER.unpack(header)
            if magic == MAGIC and os.fstat(f.fileno()).st_size == count + HEADER.size:
                return peak, f.read()
    except FileNotFoundError:
        pass
    return None


def prepare(cache, project, cancel=None):
    """Reuse a completed envelope, or decode the original video's preferred audio track."""
    source = project["source"]
    alternate = project.get("audio")
    alternate = alternate if alternate and Path(alternate).is_file() else None
    key = json.dumps([identity(source), identity(alternate) if alternate else None])
    folder = cache / "waveforms"
    path = folder / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".bin")
    cached = read_cache(path)
    if cached is not None:
        return cached
    folder.mkdir(parents=True, exist_ok=True)
    with writer_lock(folder):
        cached = read_cache(path)
        if cached is not None:
            return cached
        stream = audio_stream(source)
        if stream is None and alternate:
            source, stream = alternate, audio_stream(alternate)
        values = b""
        if stream is not None:
            values = levels(source, stream) if cancel is None else levels(source, stream, cancel)
        peak = max(values, default=0)
        with NamedTemporaryFile(dir=folder, delete=False) as tmp:
            staged = Path(tmp.name)
        try:
            with staged.open("wb") as f:
                f.write(HEADER.pack(MAGIC, len(values), peak))
                f.write(values)
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
        return peak, values


def project_envelope(project_dir, cache=None):
    # Loading the full editor project can start a video-border scan. The audio
    # waveform needs only the two media paths recorded in project.json.
    project = json.loads((project_dir / "project.json").read_bytes())
    return prepare(cache if cache is not None else project_dir / ".cache", project)


def prepare_cut(project_dir, cache, warnings):
    try:
        project_envelope(project_dir, cache)
    except (OSError, ValueError) as exc:
        warnings.append(f"Waveform unavailable. {exc}")


def visible(envelope, start, end, count):
    peak, values = envelope
    if not values:
        return {"status": "no_audio"}
    if count < 1 or start >= end:
        return []
    # Always keep the requested time span, including silence after audio ends.
    # Integer bins can be narrower than one envelope sample at maximum zoom.
    step = (end-start) * HZ / count
    result = []
    for i in range(count):
        lo = math.floor(round(start*HZ + i*step, 8))
        hi = math.ceil(round(start*HZ + (i+1)*step, 8))
        amplitude = max(values[max(0,lo):max(0,hi)], default=0)
        result.append(round(max(0, 1 - (peak - amplitude)/96), 3) if amplitude else 0)
    return result
