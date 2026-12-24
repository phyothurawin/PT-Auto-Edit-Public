import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import clip
import livestream_review as live


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.queue = live.Live(self.root/"queue")
        self.addCleanup(setattr, self.queue, "audio_cache", None)
        self.video = self.root/"Training.mp4"

    def test_watch_stability_dedup_and_preset_snapshot(self):
        self.video.write_bytes(b"still copying")
        self.queue.configure({**live.DEFAULTS, "watch": str(self.root), "watching": True})
        for tick in (0, 10):
            with patch.object(live.time, "monotonic", return_value=tick):
                self.queue.scan()
        self.video.write_bytes(b"recording completed")
        for tick in (12, 25, 33, 44):
            with patch.object(live.time, "monotonic", return_value=tick):
                self.queue.scan()
        self.assertEqual(len(self.queue.state()["jobs"]), 1)
        self.queue.configure({**live.DEFAULTS, "captions": False})
        self.assertTrue(json.loads(self.queue.recording(1)["preset"])["captions"])
        restarted = live.Live(self.queue.root)
        self.assertTrue(restarted.pending())

    def test_duration_and_chunk_overlap(self):
        for mode, cut in (("vertical", [0, 60]), ("landscape", [0, 180]), ("vertical", [-1, 10])):
            with self.assertRaises(ValueError):
                live.bounds_ok(mode, [cut], 300)
        blocks = list(live.chunks([(i, i+1, "transcript "*8) for i in range(1200)]))
        self.assertGreater(len(blocks), 1)
        self.assertIn(blocks[0].splitlines()[-1], blocks[1].splitlines())

    def test_generated_srt_ignores_other_recordings(self):
        self.video.touch()
        (self.root/"Another.mp4").touch()
        (self.root/"Another.srt").write_text("unrelated")
        self.queue.configure({**live.DEFAULTS, "planner": "manual", "motions": False})
        self.queue.add(self.video)
        def timed(a, where): live.write_json(where, [["Hello", 1, 1.5], ["Creator.", 1.5, 2]])
        with patch.object(clip, "_transcribe", side_effect=timed) as whisper, patch.object(clip, "probe", return_value={"duration": 3, "rotation": 0}):
            self.queue.tick()
            self.assertEqual(self.queue.recording(1)["stage"], "manual")
            self.assertEqual(whisper.call_count, 1)
            self.assertIn("Hello Creator.", self.video.with_suffix(".srt").read_text())
        self.assertEqual((self.root/"Another.srt").read_text(), "unrelated")

    def test_demo_extension_never_includes_unreviewed_speech(self):
        from PIL import Image
        def frame(args, check): Image.new("RGB", (256, 144)).save(args[-1])

        def review(_, images):
            with Image.open(images[0]) as sheet:
                self.assertEqual(sheet.width, 1024)
            return {"status": "extend", "end": 13, "reason": "Result appears later."}
        with patch.object(live.subprocess, "run", side_effect=frame), patch.object(live, "answer", side_effect=review):
            args = ("source", [[2, 10]], {"segments": [["first", 2, "end", 10]]})
            self.assertEqual(live.inspect_demo(*args, [], "vertical", 30), ([[2, 13]], []))
            cuts, issues = live.inspect_demo(*args, [["speaking", 11, 15]], "vertical", 30)
            self.assertEqual(cuts, [[2, 10]])
            self.assertIn("13.00", issues[0])

    def test_delivery_and_exception_review(self):
        # Real acoustic checks, encodes, subtitles and archival search at both aspect ratios.
        # Only model outputs are fixtures, so this also runs without an account or model download.
        lines = [(0.15, .6, "Intro."), (2, 4, "Build your own system."), (8, 10, "Save the finished workflow."),
                 (12, 14, "Continue with this method."), (20, 22, "Place the new example."),
                 (24, 26, "Then finish this part."), (29, 30, "Now move on."),
                 (188, 190, "We completed the demonstration."), (192, 194, "Next question from chat.")]
        filt = "+".join(f"between(t,{s},{e})" for s, e, _ in lines)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=navy:s=160x90:r=1:d=195",
                        "-f", "lavfi", "-i", "sine=frequency=140:duration=195:sample_rate=16000",
                        "-af", f"volume='gt({filt},0)':eval=frame", "-c:v", "libx264", "-threads", "1", "-c:a", "aac", str(self.video)], check=True)
        original = self.video.with_suffix(".srt")
        clip.write_srt(original, lines)
        data = original.read_bytes()

        def item(a, b, **extra):
            return dict(segments=[[a[2], a[0], b[2], b[1]]], why="Standalone lesson", **extra)
        plans = {"shorts": {"clips": {"System": item(lines[1], lines[2], title="Build Your System"),
                                      "Example": item(lines[4], lines[5], title="Another Example", needs_call=["Check setup"])}},
                 "clips": {"clips": {"Workflow lesson": item(lines[1], lines[-2])}}}

        def fake_answer(rule, images=()):
            return {"status": "pass"} if images else plans

        def context(payload, **kwargs):
            return {"status": "hold", "reason": "Missing setup"} if payload["editorial_notes"] else {"status": "pass"}
        self.queue.configure({**live.DEFAULTS, "motions": False, "zoom": False})
        self.queue.add(self.video)
        def words(a, where): live.write_json(where, clip.srt_words(lines))
        with patch.object(clip, "_transcribe", side_effect=words) as whisper, patch.object(live, "answer", side_effect=fake_answer), patch.object(clip.context_review, "ask", side_effect=context):
            while self.queue.tick():
                pass
            state = self.queue.state("")
            self.assertEqual(state["ready"], 2, state)
            self.assertEqual(whisper.call_count, 1)
            self.assertEqual(original.read_bytes(), data)
            held = state["items"][0]
            self.assertEqual((held["stage"], held["message"]), ("review", "Missing setup"))
            for result in state["archive"]:
                path = Path(result["file"])
                info = clip.probe(path)
                self.assertEqual((info["width"], info["height"]), (1920, 1080))
                srt=clip.export_srt_path(path)
                if result["mode"]=="vertical":
                    self.assertFalse(srt.exists())
                    self.assertFalse((path.parent/"Covers"/(path.stem+" cover.png")).exists())
                    srt=path.parents[2]/"work"/str(result["id"])/".cache"/"archive.srt"
                subs = clip.parse_srt(srt)
                self.assertTrue(subs)
                self.assertLess(subs[0][0], .5)
                self.assertLessEqual(subs[-1][1], info["duration"]+.05)
            self.assertEqual(len(self.queue.state("finished workflow")["archive"]), 2)
            other = live.Live(self.queue.root)
            self.addCleanup(setattr, other, "audio_cache", None)
            with self.assertRaises(ValueError):
                other.action({"action": "approve", "id": held["id"], "cuts": [[2, 80]]})
            other.action({"action": "approve", "id": held["id"], "cuts": [[19.8, 26.4]]})
            while other.tick():
                pass
            self.assertEqual(other.state()["ready"], 3)
