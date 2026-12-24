"""Local image and silent video assets shared by Creation, the Editor and Clip Tool."""
import hashlib
import wave
import json
from pathlib import Path
import re
import subprocess
import tempfile



FOLDER = Path(__file__).resolve().parent / "template-library" / "media"
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
VIDEOS = {".mp4", ".m4v", ".mov", ".mkv", ".avi", ".webm"}


def asset_path(key):
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}\.(png|webm|wav)", key):
        raise ValueError("Invalid Creation media reference.")
    path = FOLDER / key
    if not path.is_file() or path.resolve().parent != FOLDER.resolve():
        raise ValueError(f"Missing Creation media file in template-library/media: {key}")
    return path


def media_info(path):
    if path.suffix == ".png":
        from PIL import Image
        with Image.open(path) as image:
            return {"width": image.width, "height": image.height, "kind": "image"}
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height:format=duration", "-of", "json", str(path)]))
    stream = data["streams"][0]
    return {"width": stream["width"], "height": stream["height"], "kind": "video",
            "duration": float(data["format"]["duration"])}


def normalize_video(source, destination):
    demuxer = {".webm": "matroska", ".mkv": "matroska", ".avi": "avi"}.get(source.suffix, "mov")
    input_args = ["-protocol_whitelist", "file,pipe", "-f", demuxer, "-i", str(source)]
    codec = ""
    if demuxer == "matroska":
        codec = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                         "-show_entries", "stream=codec_name", "-of", "csv=p=0",
                                         *input_args], text=True).strip()
    # Remux browser-native VP8/9 directly. This also preserves their separate alpha stream.
    encode = ["-c:v", "copy"] if codec in ("vp8", "vp9") else [
        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "23", "-b:v", "0",
        "-row-mt", "1", "-cpu-used", "5", "-g", "30"]
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *input_args,
                             "-map", "0:v:0", "-an", "-sn", "-dn", *encode, str(destination)],
                            capture_output=True)
    if result.returncode:
        raise ValueError("Could not import this video. " + result.stderr.decode(errors="replace")[-350:])


def import_stream(name, stream, length):
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    ext = Path(name).suffix.lower()
    if ext not in IMAGES | VIDEOS or length <= 0:
        raise ValueError("Choose a PNG, JPEG, WebP, MP4, MOV, M4V, MKV, AVI or WebM file.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    # Stage files beside the destination so only complete, verified assets become visible.
    with tempfile.TemporaryDirectory(dir=FOLDER) as temp:
        source = Path(temp) / ("source" + ext)
        digest = hashlib.sha256()
        with source.open("wb") as output:
            while length:
                chunk = stream.read(min(1024 * 1024, length))
                if not chunk:
                    raise ValueError("Media import was interrupted. Select the file again.")
                output.write(chunk)
                digest.update(chunk)
                length -= len(chunk)
        key = digest.hexdigest() + (".png" if ext in IMAGES else ".webm")
        final = FOLDER / key
        if final.exists():
            info = media_info(asset_path(key))
        else:
            normalized = Path(temp) / key
            if ext in IMAGES:
                from PIL import Image, ImageOps
                with Image.open(source) as image:
                    if getattr(image, "is_animated", False):
                        raise ValueError("For animated media, import a video version of the file.")
                    ImageOps.exif_transpose(image).convert("RGBA").save(normalized)
            else:
                normalize_video(source, normalized)
            info = media_info(normalized)
            normalized.replace(final)
    return {**info, "asset": key, "name": name}


AUDIO = {".wav", ".mp3", ".ogg", ".aac", ".m4a", ".flac", ".aif", ".aiff", ".opus", ".wma", ".caf"}


def sound_files(folder):
    root = Path(folder)
    if not folder or not root.is_dir():
        return []
    return sorted((p.relative_to(root).as_posix() for p in root.rglob("*")
                   if p.suffix.lower() in AUDIO and p.is_file() and p.resolve().is_relative_to(root.resolve())), key=str.casefold)


def import_sound(folder, name):
    import numpy as np
    if not folder:
        raise ValueError("Choose an SFX folder first.")
    root = Path(folder).resolve()
    source = (root / name).resolve()
    if not source.is_relative_to(root) or source.suffix.lower() not in AUDIO or not source.is_file():
        raise ValueError("Choose an audio file from the SFX folder.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=FOLDER) as temp:
        wav = Path(temp) / "effect.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                        "-i", str(source), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "48000",
                        "-c:a", "pcm_s16le", str(wav)], check=True, capture_output=True)
        with wav.open("rb") as stream:
            key = hashlib.file_digest(stream, "sha256").hexdigest() + ".wav"
        with wave.open(str(wav)) as audio:
            frames = audio.getnframes()
            if not frames:
                raise ValueError("This sound contains no audio samples.")
            duration = frames / audio.getframerate()
            peaks = []
            bins = min(frames, 256)
            for i in range(bins):
                samples = audio.readframes((i+1)*frames//bins - i*frames//bins)
                peaks.append(round(np.abs(np.frombuffer(samples, dtype="<i2").astype(np.int32)).max().item()*100/32768))
        final = FOLDER / key
        if not final.exists():
            wav.replace(final)
    return {"asset":key, "name":source.name, "duration":duration, "peaks":peaks}
