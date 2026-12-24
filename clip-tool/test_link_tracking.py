import io
import json
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

import link_cloud
import link_motion
import link_review
import link_scan


def test_cloud_uses_provider_header_and_word_geometry(monkeypatch):
    word = {"WordText": "example.com", "Left": 10, "Top": 8, "Width": 48, "Height": 12}
    data = {"OCRExitCode": 1, "ParsedResults": [{
        "FileParseExitCode": 1, "ParsedText": "example.com",
        "TextOverlay": {"Lines": [{"Words": [word]}]},
    }]}

    class SampleEndpoint:
        def open(self, req, timeout):
            assert req.full_url == "https://api.ocr.space/parse/image"
            assert req.get_method() == "POST"
            assert req.get_header("Apikey") == "dummy-local-test"
            assert b"dummy-local-test" not in req.data
            assert b'name="isOverlayRequired"\r\n\r\ntrue' in req.data
            assert b'name="OCREngine"\r\n\r\n2' in req.data
            assert b"Content-Type: image/jpeg" in req.data
            return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(link_cloud.urllib.request, "build_opener", lambda handler: SampleEndpoint())
    image = Image.new("L", (100, 100))
    lines = link_cloud.recognize(image, "dummy-local-test")
    assert link_review.word_links(lines, image.size) == [("example.com", [.05, .03, .63, .25])]
    with pytest.raises(ValueError, match="did not complete"):
        link_cloud.overlay({"OCRExitCode": 3})
    with pytest.raises(ValueError, match="word positions"):
        data["ParsedResults"][0]["TextOverlay"] = {}
        link_cloud.overlay(data)


def test_failed_cloud_job_reuses_successful_frames_on_retry(tmp_path, monkeypatch):
    media = tmp_path / "review.mp4"
    media.touch()
    project = {"history": []}
    settings = dict(cache=str(tmp_path), folder=str(tmp_path), out=str(tmp_path),
                    clip="test", step=1, provider="cloud", stamp=["revision"])
    monkeypatch.setattr(link_review.clip, "load", lambda args: project)
    monkeypatch.setattr(link_review, "stamp", lambda project, clip: ["revision"])
    monkeypatch.setattr(link_review.clip, "eff_segs", lambda project, clip: [(0, 3)])
    monkeypatch.setattr(link_cloud, "key", lambda: "dummy")
    def frames(path):
        for i in range(24):
            yield Image.new("L", (80, 60), 255 if i < 16 else 205)
    monkeypatch.setattr(link_scan, "frames", frames)
    calls = []
    def recognize(image, key):
        pixel = image.getpixel((0, 0))
        calls.append(pixel)
        if pixel == 205 and calls.count(205) == 1:
            raise ValueError("test quota")
        return []
    monkeypatch.setattr(link_cloud, "recognize", recognize)
    with pytest.raises(ValueError, match="test quota"):
        link_review.worker(settings)
    assert json.loads((tmp_path / "state.json").read_text())["state"] == "error"
    link_review.worker(settings)
    result = json.loads((tmp_path / "result.json").read_text())
    assert calls == [255, 205, 205]
    assert (result["calls"], result["reused"], result["state"]) == (1, 3, "ready")
    assert all("dummy" not in p.read_text() for p in tmp_path.glob("*.json"))


def test_same_url_jumping_at_hard_cut_does_not_pan_over_picture():
    rows = []
    left = [.1, .1, .4, .2]
    right = [.1, .38, .4, .48]
    buffer = [(t, np.full((100, 100), val, dtype=np.uint8))
              for t, val in [(0, 3), (.125, 3), (.25, 250), (.375, 250), (.5, 250)]]
    for t, box in [(0, left), (.5, right)]:
        link_review.collect(rows, [("example.com", box)], t, .5, 1)
    link_scan.refine(rows, buffer)
    row, = link_scan.finalize(rows)
    assert row["uncertain"]
    assert link_motion.at(row["motion"], .248)[1] == pytest.approx(0)
    assert link_motion.at(row["motion"], .25)[1] == pytest.approx(.28)


def test_path_keeps_only_the_correct_occurrence_after_edits():
    mask = dict(scope="second", t0=10, t1=12, motion=[[10, 0, 0], [12, 0, .6]])
    path = link_motion.output_points(mask, [(10, 12), (11, 12)], ["first", "second"])
    assert path == [[2, 0, .3], [3, 0, .6]]
    row = dict(id="a", start=0, end=4, sample=3, motion=[[0, 0, 0], [4, 0, .4]])
    remapped, = link_review.rebase_rows([row], [(0, 10, 14)], [(0, 10, 11), (1, 13, 14)], {0: 0, 1: 0})
    assert link_motion.at(remapped["motion"], 1)[1] == pytest.approx(.3)
    assert link_motion.at(remapped["motion"], .5)[1] == pytest.approx(.05, abs=.00001)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is needed to render masks")
def test_exported_opaque_cover_moves_with_the_target():
    mask = dict(start=0, end=1, scope="s", box=[.1, .1, .3, .2], motion=[[0, 0, 0], [.75, .4, .4]])
    graph, label = link_review.mask_graph("[0:v]", [mask], [(0, 1)], ["s"], size=(160, 200))
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=160x200:r=4:d=1",
                                   "-filter_complex_threads", "1", "-filter_complex", graph[1:],
                                   "-map", label, "-pix_fmt", "gray", "-threads", "1", "-f", "rawvideo", "-"])
    frames = np.frombuffer(raw, np.uint8).reshape(4, 200, 160)
    assert frames[0, 29, 28] < 8 and frames[-1, 29, 28] > 245
    assert frames[-1, 110, 90] < 8 and frames[0, 110, 90] > 245
