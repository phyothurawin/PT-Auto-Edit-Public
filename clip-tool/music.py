"""Pick stable music per clip and render one speech-aware backing track for both players."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import local_music
from tempfile import NamedTemporaryFile

MIX_VERSION = "speech-bed-v2"

EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}


def collection(folder):
    root = Path(folder).expanduser().resolve()
    tracks = sorted(f.name for f in root.iterdir() if f.is_file() and f.suffix.lower() in EXTENSIONS)
    if not tracks:
        raise ValueError("Choose a folder containing music files.")
    return {"folder": str(root), "tracks": tracks, "seed": secrets.token_hex(8)}


def selected(p, c, *, include_off=False):
    pool = p.get("music") or {}
    tracks = pool.get("tracks", [])
    d = p["decisions"].get(c, {})
    if d.get("music_off") and not include_off: return None
    if d.get("local_music"):
        return local_music.source(p.dir, d["local_music"])
    chosen=d.get("music_track")
    if chosen and Path(chosen).is_absolute():return Path(chosen)
    if not tracks: return None
    if d.get("music_track") in tracks:
        track = Path(pool["folder"]) / d["music_track"]
        saved = pool.get("saved_file")
        if saved and Path(saved).name == track.name:
            return Path(saved)
        return track
    number = int.from_bytes(hashlib.sha256((pool["seed"]+c).encode()).digest()[:8], "big")
    return Path(pool["folder"]) / tracks[(number + d.get("music_next", 0)) % len(tracks)]


def level(p, c):
    return min(.4, max(0., float(p["decisions"].get(c, {}).get("music_level", .16))))


def signature(p, c):
    track = selected(p,c)
    if not track: return None
    recipe = p["decisions"].get(c, {}).get("local_music")
    if recipe:
        return [str(track), recipe, level(p,c), MIX_VERSION]
    return [str(track), track.stat().st_mtime_ns if track.is_file() else None, level(p,c), MIX_VERSION]


def bed(p, c, cuts):
    track = selected(p,c)
    recipe = p["decisions"].get(c, {}).get("local_music")
    if track and recipe:
        local_music.ensure_source(p.dir, recipe)
    if not track or not track.is_file():
        raise ValueError(f"Music file unavailable: {track}. Choose another track or turn music off.")
    voice = p["source"]
    key = [signature(p,c)[:2], voice, Path(voice).stat().st_mtime_ns, cuts, MIX_VERSION]
    cache = p.dir / ".cache" / "music"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (hashlib.sha256(json.dumps(key).encode()).hexdigest() + ".m4a")
    if target.is_file(): return target
    inputs, filters = [], []
    for i,(s,e) in enumerate(cuts):
        inputs += ["-ss",str(s),"-t",str(e-s),"-i",voice]
        filters.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=mono,asetpts=PTS-STARTPTS[a{i}]")
    count = len(cuts)
    duration = sum(e-s for s,e in cuts)
    chain = "".join(f"[a{i}]" for i in range(count))
    voice_graph = f"{chain}concat=n={count}:v=0:a=1"
    # Integrated loudness ignores pauses. Use one level for the whole edit so
    # quiet narration keeps its balance and music continues between sentences.
    meter = ";".join([*filters, voice_graph+",ebur128=framelog=verbose[meter]"])
    measurement = subprocess.run(["ffmpeg","-nostdin","-hide_banner","-nostats","-loglevel","info",
                                  *inputs,"-filter_complex",meter,"-map","[meter]","-f","null","-"],
                                 stderr=subprocess.PIPE, check=True)
    readings = re.findall(rb"\bI:\s*(-?\d+(?:\.\d+)?) LUFS",measurement.stderr)
    loudness = float(readings[-1]) if readings else -70
    # Very short and silent sources give no gated reading.
    target_lufs = max(-30,min(-17,loudness)) if loudness > -70 else -17
    inputs += ["-stream_loop","-1","-i",str(track)]
    filters += [
        f"{voice_graph}[key]",
        f"[{count}:a]atrim=duration={duration},asetpts=PTS-STARTPTS,loudnorm=I={target_lufs}:TP=-2:LRA=10,"
        "aresample=48000,aformat=channel_layouts=stereo[music]",
        "[music][key]sidechaincompress=threshold=.09:ratio=2:attack=20:release=300[ducked]",
        f"[ducked]afade=t=in:d=0.12,afade=t=out:st={max(0,duration-.3)}:d={min(duration,.3)}[out]"
    ]
    # A preview request and an export may finish concurrently. Publish only complete files.
    with NamedTemporaryFile(dir=cache,suffix=".m4a",delete=False) as tmp: partial = Path(tmp.name)
    try:
        subprocess.run(["ffmpeg","-v","error","-y",*inputs,"-filter_complex",";".join(filters),
                        "-map","[out]","-t",str(duration),"-c:a","aac","-b:a","160k",str(partial)],check=True)
        os.replace(partial,target)
    finally:
        partial.unlink(missing_ok=True)
    return target
