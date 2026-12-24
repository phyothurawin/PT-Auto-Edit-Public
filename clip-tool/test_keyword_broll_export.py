"""Exercise filename-based B-roll with the timed transcript used by the export worker."""
import json
import os
from argparse import Namespace
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image
import pytest

import broll
import clip


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="Requires FFmpeg")
def test_keyword_broll_export_tracks_project_transcript(tmp_path, monkeypatch):
    catalog = tmp_path / "stock"
    catalog.mkdir()
    monkeypatch.setattr(broll, "FOLDER", catalog)
    monkeypatch.setattr(broll, "ALIASES", catalog / "aliases.json")
    monkeypatch.setattr(clip, "APPDATA", tmp_path / "settings")
    stock = catalog / "Orca.png"
    Image.new("RGB", (160, 284), "lime").save(stock)

    source = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x284:r=24:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                    "-c:v", "libx264", "-c:a", "aac", str(source)], check=True)
    a = Namespace(folder=str(tmp_path), out=str(tmp_path / "project"), dest=str(tmp_path / "output"),
                  srt=None, clips=None, threads=2, force=False, no_xml=True, nvenc=False, copy=None)
    clip.cmd_new(a)
    p = clip.load(a)
    c = "Weekly short"
    p.update(mode="vertical", live_frame="fit", source_master=True, broll=True)
    p["resolved"] = {c: {"title": c, "segments": [{"s": 0, "e": 4, "flags": [], "first":"Orca", "last":"today"}],
                         "flags":[], "applied":[], "why":"", "needs_call":[], "checked_cuts":[[0,4]]}}
    p["decisions"] = {c: {"card":False, "intro_zoom":False, "cover":{"enabled":False}}}
    clip.save(a,p)
    assert clip.broll_of(p,c) == []

    transcript = p.dir / ".cache" / "words.json"
    transcript.parent.mkdir(exist_ok=True)
    transcript.write_text(json.dumps([["Orca", 0.5, 0.8]]))
    export_key = clip.clip_key(p,c,False)
    assert [(row["file"], row["t"]) for row in clip.broll_of(p,c)] == [(str(stock), 0.5)]
    # The UI launches export in a new process with an empty in-memory cache.
    subprocess.run([sys.executable, str(Path(clip.__file__)), "export", a.folder,
                    "--out", a.out, "--dest", a.dest, "--clips", json.dumps([c]), "--current", "--no-xml", "--threads", "2"],
                   env={**os.environ, "CLIP_BROLL": str(catalog), "APPDATA": str(tmp_path)}, check=True)
    rendered = Path(a.dest) / (clip.eff_name(p,c) + ".mp4")
    def sample(seconds):
        return subprocess.check_output(["ffmpeg","-v","error","-ss",str(seconds),"-i",str(rendered),
                                       "-frames:v","1","-vf","crop=2:2,scale=1:1",
                                       "-f","rawvideo","-pix_fmt","rgb24","pipe:1"])
    assert sample(1)[1] > 180
    assert max(sample(3.5)) < 30

    # Equal-length rewrites should invalidate a cached match when only the revision changes.
    stamp = transcript.stat().st_mtime_ns
    transcript.write_text(json.dumps([["Nova", 0.5, 0.8]]))
    os.utime(transcript,ns=(stamp,stamp+2_000_000_000))
    assert clip.broll_of(p,c) == []
    assert clip.clip_key(p,c,False) != export_key
