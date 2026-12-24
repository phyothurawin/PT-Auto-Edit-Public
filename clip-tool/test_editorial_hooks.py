import io
from contextlib import ExitStack
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import broll
import clip
import livestream_review as live
import live_editorial as edit
import opening_hooks as hooks


class EditorialTests(unittest.TestCase):
    def test_hook_words_cuts_and_captions(self):
        words = [["Before", 0, 1], ["Here", 4, 4.3], ["it", 4.3, 4.5], ["is.", 4.5, 5], ["next", 9, 9.5]]
        h = hooks.resolve({"style": "punch"}, [(4, 5.2), (9, 12)], words, "Separate headline", {"2": "that"})
        self.assertEqual((h["display"], h["duration"]), ("Here that is.", 1.2))
        project = {"resolved": {"test": {}}, "decisions": {"test": {}}}
        with patch.object(clip, "eff_segs", return_value=[(4, 5.2), (9, 12)]), patch.object(clip, "words_of", return_value=words):
            visible = clip.caption_rows(project, "test", placements=[], hook=h)
            sidecar = clip.caption_rows(project, "test", placements=[])
        self.assertEqual([row[-1] for row in visible], ["next"])
        self.assertIn("Here it is.", [row[-1] for row in sidecar])
        styles = [hooks.artwork(k, h["display"], "#88FFCB") for k in hooks.STYLES[1:]]
        self.assertEqual(len(set(styles)), 3)
        for image in styles:
            self.assertEqual(Image.open(io.BytesIO(image)).mode, "RGBA")
        self.assertIsNone(hooks.resolve({"style": "studio"}, [(6, 8)], words, "title"))
        with self.assertRaises(ValueError):
            hooks.settings({"style": "studio", "wording": "custom"})

    def test_stronger_duplicate_and_acoustic_alternatives(self):
        words = clip.srt_words([(0, 1, "Before."), (2, 4, "Build your own database."),
                               (6, 8, "Here is the saved record."), (11, 12, "Next topic.")])
        item = {"segments": [["Build your own", 2, "the saved record", 8]],
                "evidence": {"opening": "Build your own", "payoff": "the saved record"}}
        bad = dict(item, evidence={"opening": "a different video", "payoff": "invented result"})
        self.assertGreater(edit.rank_pick(("vertical", "x", item), words),
                           edit.rank_pick(("vertical", "x", bad), words))
        au = type("Audio", (), {"A": np.zeros(13*clip.SR, dtype=np.float32), "sil": [(8, 11)]})()
        window = {"keep": [1, 6], "base": 0, "words": [w[0] for w in words]}
        edit.alternatives({"issues": ["continuing tone"], "segments": [window]}, words, au, words)
        self.assertIn(9, window["settled_end_words"])

    def test_semantic_spots_require_unique_anchor_and_room(self):
        words = clip.srt_words([(0, 1, "Here we go"), (4, 6, "Click the green button"),
                               (9, 11, "Click the green button"), (16, 18, "See the saved result")])
        spot = {"at": 4, "anchor": "Click the green button", "file": "CRM Button.png",
                "seconds": 3, "purpose": "action", "show": "CRM button opens a form"}

        def place(s=spot, cuts=((0, 18),), opening=2, blocked=()):
            return edit.place_broll([s], words, cuts, {"CRM Button.png": "local"}, {}, opening, blocked)
        self.assertEqual(place()[0]["start"], 4)
        for result in (place(dict(spot, at=6.5)), place(dict(spot, at=27)), place(dict(spot, file="../other.png")),
                       place(dict(spot, show="a beach")), place(cuts=[(0, 5), (12, 18)]), place(opening=5),
                       place(blocked=[(4.1, 5)]), place(dict(spot, anchor="See the saved result", at=16))):
            self.assertEqual(result, [])

    def test_visual_rejection_and_unavailable_reviewer_preserve_source(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            asset = root/"Widget.png"
            buf = io.BytesIO()
            Image.new("RGB", (120, 80), "white").save(buf, format="PNG")
            asset.write_bytes(buf.getvalue())
            spot = dict(file=asset.name, start=4, end=7, why="Show a widget")
            args = ("source.mp4", [spot], {asset.name: str(asset)}, "same-source", root)
            with patch("subprocess.check_output", return_value=buf.getvalue()):
                def offline(*_): raise ValueError("offline")
                used, held = edit.review_footage(*args, offline)
                self.assertEqual(used, [])
                self.assertIn("offline", held[0]["reason"])

                def original(*_):
                    return {"spots": [{"id": 1, "decision": "keep", "reason": "The real result is already on screen."}]}
                used, held = edit.review_footage(*args, original)
                self.assertEqual(used, [])
                self.assertIn("already on screen", held[0]["reason"])
                self.assertEqual(edit.review_footage(*args, offline), (used, held))

    def test_real_delivery_ignores_legacy_hook_and_removes_broll(self):
        with TemporaryDirectory() as tmp, ExitStack() as cleanup:
            root = Path(tmp)
            assets = root/"footage"
            assets.mkdir()
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x90:r=8:d=17",
                            "-f","lavfi","-i","color=red:s=160x90:r=8:d=7","-filter_complex",
                            "[0:v][1:v]concat=n=2:v=1:a=0[v]","-map","[v]","-c:v","libx264","-threads","1",
                            str(assets/"CRM Button.mp4")],check=True)
            video = root/"Live.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=navy:s=160x90:r=6:d=15",
                            "-f", "lavfi", "-i", "sine=frequency=160:duration=15", "-af",
                            "volume='gt(between(t,0,.5)+between(t,2,4)+between(t,5.6,7.2)+between(t,10,12)+between(t,14,14.5),0)':eval=frame",
                            "-threads", "1", "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
            cues = [(0, .5, "Introduction."), (2, 4, "Build your own database."), (5.6, 7.2, "Click the green button."),
                    (10, 12, "Read the new record."), (14, 14.5, "Next topic.")]
            clip.write_srt(video.with_suffix(".srt"), cues)
            item = dict(title="Build A Database", why="Explain saved records", segments=[[cues[1][2], 2, cues[-2][2], 12]],
                        visual_spots=[dict(file="CRM Button.mp4", purpose="action", show="CRM button opens entry",
                                           anchor="Click the green button", at=5.6, seconds=3)])
            q = live.Live(root/"queue")
            cleanup.callback(setattr, q, "audio_cache", None)
            q.configure({**live.DEFAULTS, "motions": False, "zoom": False, "planner": "manual", "planned_broll": True,
                         "opening_hook": dict(style="studio", sound=True)})

            def timed(a, path): live.write_json(path, clip.srt_words(cues))

            def compare(prompt, images):
                if "search center" in prompt:
                    # Choose by the actual pixels in the sheets, never by their times.
                    for page, path in enumerate(images):
                        with Image.open(path) as sheet:
                            matches = [i for i in range(min(12,4*(sheet.height//208)))
                                       if sheet.getpixel(((i%4)*320+160,(i//4)*208+80))[0]>180]
                            if matches:
                                return {"sample":page*12+matches[len(matches)//2]+1}
                    return {"sample":None}
                with Image.open(images[0]) as sheet:
                    self.assertEqual(sheet.width, 1344)
                return {"spots": [{"id": 1, "decision": "use", "reason": "The selected button illustration is clearer."}]}
            with patch.object(live, "answer", side_effect=compare) as visual_check, patch.object(broll, "FOLDER", assets), patch.object(broll, "ALIASES", assets/"aliases.json"), patch.object(clip, "_transcribe", side_effect=timed), patch.object(clip.context_review, "ask", return_value={"status": "pass"}):
                q.add(video)
                q.tick()
                q.action(dict(action="import", id=1, plans={"shorts": {
                         "clips": {"CRM": item}}, "clips": {"clips": {}}}))
                while q.tick():
                    pass
                state = q.state("")
                self.assertEqual(state["ready"], 1, state["items"])
                path = Path(state["archive"][0]["file"])
                manifest = path.parent/"source.json"
                data = live.read_json(manifest)
                self.assertIsNone(data["hook"])
                self.assertEqual(len(data["broll"]), 1)
                in_point=data["broll"][0]["source_start"]
                self.assertGreaterEqual(in_point,17)
                self.assertLessEqual(in_point+3,24)
                self.assertTrue(list((q.root/"broll-index").glob("*/overview/seconds.json")))
                kept_ranges = data["segments"]
                archive_srt=path.parents[2]/"work"/path.parent.name/".cache"/"archive.srt"
                self.assertFalse(path.with_suffix(".srt").exists())
                srt = archive_srt.read_bytes()
                self.assertIn(b"Build your own database", srt)

                def frame(t):
                    buf = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                                                  "-vf", "scale=90:160", "-threads", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
                    return np.frombuffer(buf, dtype=np.uint8).reshape(160, 90, 3).astype(float)
                first, insert = frame(1), frame(5)
                self.assertGreater(insert[80, 45, 0], insert[80, 45, 2]+60)
                # A changed asset can pass the visual scan but fail at export.
                # The automatic second attempt keeps the voice and removes only optional B-roll.
                original_export = clip.cmd_export
                def fail_insert(args):
                    if clip.load(args)["resolved"]["CRM"]["broll"]:
                        raise subprocess.CalledProcessError(1,"ffmpeg")
                    original_export(args)
                with patch.object(clip,"cmd_export",side_effect=fail_insert) as attempts:
                    q.action(dict(action="save-hook",id=1,config={"style":"studio"},hidden=[]))
                    while q.tick():
                        pass
                    self.assertEqual(attempts.call_count,2)
                self.assertEqual(q.state()["ready"],1)
                fallback = live.read_json(manifest)
                self.assertEqual(fallback["broll"],[])
                self.assertTrue(fallback["kept_source"])
                self.assertEqual(srt,archive_srt.read_bytes())
                model = q.clip_hook(1)
                self.assertEqual(len(model["spots"]), 1)
                q.action(dict(action="save-hook", id=1, config={"style": "off"}, hidden=["CRM Button.mp4"]))
                while q.tick():
                    pass
                self.assertEqual(q.state()["ready"], 1)
                data = live.read_json(manifest)
                self.assertEqual(visual_check.call_count, 3)
                self.assertIsNone(data["hook"])
                self.assertEqual(data["broll"], [])
                self.assertEqual(data["segments"], kept_ranges)
                self.assertEqual(srt, archive_srt.read_bytes())
                self.assertLess(np.abs(first[20:45]-frame(1)[20:45]).mean(), 2)
                self.assertGreater(frame(5)[80, 45, 2], frame(5)[80, 45, 0]+45)
