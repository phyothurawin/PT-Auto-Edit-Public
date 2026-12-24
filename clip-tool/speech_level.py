"""Local narration leveling before music and effects. Requires the bundled FFmpeg filters."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from threading import Lock

SPEECH_LEVEL = "dynaudnorm=f=180:g=11:p=0.9:m=10:r=0.16:b=1:t=0.003,acompressor=threshold=0.22:ratio=3:attack=15:release=180,alimiter=limit=0.95:level=0:latency=1"
_preview_lock = Lock()


def speech_fades(duration):
    return f"afade=t=in:d=0.03,afade=t=out:st={max(0, duration-.03):.3f}:d=0.03"


def voice_filters(level, gain):
    chain = [SPEECH_LEVEL] if level else []
    if gain != 1:
        chain.append(f"volume={gain:.8g}")
    if gain > 1:
        chain.append("alimiter=limit=0.97:level=0:latency=1")
    return chain


def preview(project, name, segments, gain):
    """Build just the kept narration. Reuse the leveled track for all sub-unity gains."""
    level = bool(project["decisions"].get(name, {}).get("level_speech"))
    if not segments:
        raise ValueError("There is no kept audio to preview.")
    baked = gain if gain > 1 else 1.0
    source = Path(project["source"])
    stat = source.stat()
    batch = bool(project.get("batch"))
    filters = voice_filters(level, baked)
    signature = [str(source), stat.st_size, stat.st_mtime_ns, segments, filters, batch, 1]
    key = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    cache = project.dir / ".cache" / "voice-preview"
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / (key + ".m4a")
    with _preview_lock:
        if not dest.is_file():
            inputs, graph = [], []
            for i, (start, end) in enumerate(segments):
                duration = end - start
                inputs.extend(["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source)])
                part = "aresample=async=1:first_pts=0" if batch else "asetpts=PTS-STARTPTS," + speech_fades(duration)
                graph.append(f"[{i}:a:0]{part}[a{i}]")
            joins = "".join(f"[a{i}]" for i in range(len(segments)))
            graph.append(joins + f"concat=n={len(segments)}:v=0:a=1" + "".join(","+f for f in filters) + "[voice]")
            with NamedTemporaryFile(dir=cache, suffix=".partial", delete=False) as temp:
                staging = Path(temp.name)
            try:
                result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *inputs,
                    "-filter_complex_threads", "1", "-filter_complex", ";".join(graph), "-map", "[voice]",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4", str(staging)],
                    capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode:
                    raise ValueError("Could not prepare the voice preview. " + result.stderr.decode(errors="replace")[-400:])
                os.replace(staging, dest)
            finally:
                staging.unlink(missing_ok=True)
            # Bound old versions after cuts or boost adjustments; an open Windows player keeps its file.
            total = dest.stat().st_size
            for old in sorted(cache.glob("*.m4a"), key=lambda f: f.stat().st_mtime, reverse=True):
                if old == dest:
                    continue
                total += old.stat().st_size
                if total > 192 * 1024**2:
                    try:
                        old.unlink()
                    except OSError:
                        pass
        else:
            dest.touch()
    return {"key": key, "baked_gain": baked}
