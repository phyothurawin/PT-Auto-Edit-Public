import hashlib
import json
import shutil
import subprocess
import wave

import numpy as np
import pytest

import local_music as lm


@pytest.mark.parametrize("style", sorted(lm.STYLES))
def test_composed_loop_and_exact_preview(tmp_path, style):
    track = f"v1-{style}-0123456789ab"
    path = lm.ensure_source(tmp_path, track)
    with wave.open(str(path)) as audio:
        assert (audio.getframerate(),audio.getnchannels()) == (lm.SAMPLE_RATE, 2)
        samples = np.frombuffer(audio.readframes(audio.getnframes()), "<i2").reshape(-1,2)
    assert .1 < np.abs(samples.astype(float)).max()/32768 < 1
    assert np.mean(samples.astype(float)**2)**.5 > 1000
    assert not np.array_equal(samples[:,0], samples[:,1])
    checksum = hashlib.sha256(path.read_bytes()).digest()
    path.unlink()
    assert hashlib.sha256(lm.ensure_source(tmp_path,track).read_bytes()).digest() == checksum
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        # Cross a loop seam as well as ending between beats.
        seconds = len(samples)/lm.SAMPLE_RATE + .371
        preview = lm.audition(tmp_path, track, lm.frame_count(seconds))
        meta = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(preview)]))
        assert abs(float(meta["streams"][0]["duration"]) - seconds) < .002


def test_variations_and_invalid_inputs(tmp_path):
    first, second = lm.new_track("focus"), lm.new_track("focus")
    assert first != second
    for track in ("../outside", "v2-focus-abcdefabcdef", "v1-salsa-abcdefabcdef"):
        with pytest.raises(ValueError):
            lm.source(tmp_path,track)
    with pytest.raises(ValueError):
        lm.new_track("unknown")
    with pytest.raises(ValueError):
        lm.frame_count(0)


def test_folder_and_generated_music_keep_independent_selection(tmp_path):
    import clip
    import music

    folder = tmp_path / "library"
    folder.mkdir()
    (folder / "track.mp3").touch()
    key = lm.new_track("pulse")
    p = clip.Proj(music=music.collection(folder), decisions={"one":{"local_music":key, "music_level":.22}})
    p.dir = tmp_path
    assert music.selected(p,"two") == folder / "track.mp3"
    assert music.selected(p,"one") == lm.source(tmp_path,key)
    assert music.signature(p,"one")[1:3] == [key,.22]
    assert not music.selected(p,"one").exists()  # Reading project state does not render audio.
    p["decisions"]["one"]["music_off"] = True
    assert music.selected(p,"one") is None
    p["decisions"]["one"].clear()
    assert music.selected(p,"one") == folder / "track.mp3"
