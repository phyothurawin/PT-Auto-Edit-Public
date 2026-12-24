"""Reusable audio assets for Creation templates. Times and trims are in seconds."""
from array import array
import base64
import hashlib
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import wave


FOLDER = Path(__file__).resolve().parent / "template-library" / "sfx"
FORMATS = {".mp3", ".wav", ".wave", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".wma"}


def list_folder(folder):
    if not folder:
        return {"folder": "", "files": []}
    root = Path(folder)
    if not root.is_dir():
        return {"folder": str(root), "files": [], "error": "Folder unavailable. Choose the SFX folder again."}
    files = (p.relative_to(root).as_posix() for p in root.rglob("*")
             if p.suffix.lower() in FORMATS and p.is_file() and p.resolve().is_relative_to(root.resolve()))
    return {"folder": str(root), "files": sorted(files, key=str.casefold)}


def asset_path(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}\.wav", key):
        raise ValueError("Invalid template sound reference.")
    f = FOLDER / key
    if not f.is_file():
        legacy = FOLDER.parent / "media"
        candidate = legacy / key
        if candidate.is_file() and candidate.resolve().parent == legacy.resolve():
            return candidate
    if not f.is_file() or f.resolve().parent != FOLDER.resolve():
        raise ValueError("Missing template sound. Restore template-library/sfx/" + key)
    return f


def source_path(folder, relative):
    if not folder:
        raise ValueError("Choose an SFX folder first.")
    root = Path(folder).resolve()
    src = (root / relative).resolve()
    if not src.is_relative_to(root) or src.suffix.lower() not in FORMATS or not src.is_file():
        raise ValueError("Choose a sound from the current SFX folder.")
    return src


def decode_audio(source, output):
    run = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file,pipe",
                          "-i", str(source), "-map", "0:a:0", "-ac", "2", "-ar", "48000",
                          "-c:a", "pcm_s16le", str(output)], capture_output=True)
    if run.returncode:
        raise ValueError("Could not read audio from " + source.name)


def import_sound(folder, relative):
    src = source_path(folder, relative)
    FOLDER.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=FOLDER) as tmp:
        copy = Path(tmp) / ("source" + src.suffix)
        shutil.copyfile(src, copy)
        with copy.open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
        key = digest.hexdigest() + ".wav"
        dest = FOLDER / key
        if not dest.exists():
            wav = Path(tmp) / key
            decode_audio(copy, wav)
            wav.replace(dest)
        with wave.open(str(asset_path(key)), "rb") as audio:
            frames = audio.getnframes()
            if not frames:
                raise ValueError("This sound contains no audio samples.")
            duration = frames / audio.getframerate()
            # Peak bins cover the whole source so a cropped layer can redraw either trim.
            step = max(1, math.ceil(frames / 1024))
            peaks = bytearray()
            for _ in range(0, frames, step):
                samples = array("h", audio.readframes(step))
                if sys.byteorder != "little": samples.byteswap()
                peaks.append(min(255, max(max(samples), -min(samples)) * 255 // 32768))
    return {"asset": key, "name": src.name, "duration": duration,
            "peaks": base64.b64encode(peaks).decode("ascii")}


def filter_audio(index, offset, duration, start, volume, label, fade_in=0, fade_out=0):
    # Fit the two ramps proportionally if trimming makes the sound shorter.
    fade_in, fade_out = max(0, fade_in), max(0, fade_out)
    scale = duration / max(duration, fade_in + fade_out)
    fade_in *= scale
    fade_out *= scale
    filters = [f"atrim=start={offset:.6f}:duration={duration:.6f}", "asetpts=PTS-STARTPTS",
               f"volume={volume:.4f}"]
    if fade_in:
        filters.append(f"afade=t=in:st=0:d={fade_in:.6f}:curve=hsin")
    if fade_out:
        filters.append(f"afade=t=out:st={duration-fade_out:.6f}:d={fade_out:.6f}:curve=hsin")
    filters.append(f"adelay={round(start * 1000)}:all=1")
    return f"[{index}:a]" + ",".join(filters) + f"[{label}]"
