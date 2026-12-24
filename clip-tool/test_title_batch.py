"""Clipboard title round trips through the same HTTP routes used by Live Clip."""
import json
import tempfile
import threading
import unittest
from argparse import Namespace
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import clip
import server


class TitleBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        cfg = patch.object(clip, "APPDATA", root)
        cfg.start()
        self.addCleanup(cfg.stop)
        self.args = Namespace(folder=str(root), out=str(root / "Shorts"))
        self.work = Path(self.args.out)
        self.work.mkdir()
        (root / "projects.json").write_text(json.dumps([vars(self.args)]))
        p = {"mode":"vertical", "source":"example.mp4", "rotation":0, "width":640, "height":360,
             "resolved":{"Demo":{"title":"Old demo", "segments":[{"s":4,"e":6},{"s":0,"e":2},{"s":2,"e":3}]},
                         "Result":{"title":"Old result","segments":[{"s":2,"e":4}]},
                         "Skipped":{"title":"Not selected","segments":[]}},
             "decisions":{"Demo":{"removed":[2],"caption":{"enabled":False},
                                  "cover":{"snapshot":"a"*64,"text":"Old demo"}},
                          "Result":{"cover":{"text":"My custom cover","text_source":"custom","snapshot":"b"*64}},
                          "Skipped":{"include":False}}, "caption_edits":{"0":"Corrected"}}
        clip.save(self.args, p)
        (self.work/".cache").mkdir()
        self.words = self.work/".cache/words.json"
        self.words.write_text(json.dumps([[w,i,i+1] for i,w in enumerate("start first point made ends now".split())]))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_port}"
        self.keys = ["Result","Demo"]

    def post(self, action, **data):
        req = Request(self.url+"/api/title-batch", json.dumps({"out":self.args.out,"action":action,**data}).encode())
        try:
            with urlopen(req) as r:
                return json.load(r)
        except HTTPError as e:
            with e:
                raise ValueError(json.load(e)["error"]) from e

    def copy_packet(self):
        packet = self.post("prepare", keys=self.keys)
        self.post("remember", keys=packet["keys"], stamp=packet["stamp"])
        return packet

    def test_round_trip_after_reorder_preserves_cut_and_cover(self):
        text = self.copy_packet()["text"]
        self.assertTrue(text.endswith("Video 1\npoint made\n\nVideo 2\nends now Corrected first"))
        self.assertNotIn("Not selected", text)
        self.assertIn("exactly 2 titles", text)
        p = clip.load(self.args)
        p["resolved"] = dict(reversed(list(p["resolved"].items())))
        clip.save(self.args, p)
        targets = self.post("targets")
        self.assertEqual(targets["keys"], self.keys)
        submit = dict(stamp=targets["stamp"], originals=targets["titles"], clip="Demo")
        before = (self.work/"project.json").read_bytes()
        for bad, error in [(["Missing"],"exactly 2"),(["Same","Same"],"same title")]:
            with self.assertRaisesRegex(ValueError, error):
                self.post("apply", titles=bad, **submit)
            self.assertEqual((self.work/"project.json").read_bytes(), before)
        self.assertEqual(self.post("apply", titles=["A New Result","A New Demo"], **submit)["count"], 2)
        after = clip.load(self.args)
        self.assertEqual([clip.raw_name(after,k) for k in self.keys], ["A New Result","A New Demo"])
        self.assertEqual(after["resolved"], p["resolved"])
        for key, cover_text in zip(self.keys, ["My custom cover","A New Demo"]):
            cover = clip.short_covers.for_clip(after,key)
            self.assertEqual(cover["text"] or clip.raw_name(after,key), cover_text)
        self.assertEqual(after["decisions"]["Demo"]["cover"]["snapshot"], "a"*64)
        self.assertEqual(next((self.work/"backups").glob("project-before-retitle-*")).read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "changed in another window"):
            self.post("apply", titles=["Stale","Reply"], **submit)
        self.assertEqual(len(server.UNDO[self.args.out]), 1)

    def test_missing_speech_and_changed_selection_do_not_replace_existing_batch(self):
        self.copy_packet()
        with self.assertRaisesRegex(ValueError, "selection changed"):
            self.post("prepare", keys=["Skipped"])
        self.words.unlink()
        with self.assertRaisesRegex(ValueError, "No transcript"):
            self.post("prepare", keys=["Demo"])
        self.assertEqual(self.post("targets")["keys"], self.keys)
        p = clip.load(self.args)
        p["decisions"]["Demo"]["removed"] = []
        clip.save(self.args,p)
        with self.assertRaisesRegex(ValueError, "cuts changed"):
            self.post("targets")

    def test_subtitle_only_long_clips_apply_to_export_name(self):
        self.words.unlink()
        p = clip.load(self.args)
        sub = self.work/"test.srt"
        clip.write_srt(sub, [(2,4,"Start first"),(4,6,"Point made"),(6,8,"Ends now")])
        p.update(mode="landscape", srt=str(sub), srt_offset=2)
        clip.save(self.args,p)
        text = self.copy_packet()["text"]
        self.assertTrue(text.endswith("Video 1\nPoint made\n\nVideo 2\nEnds now Start first"))
        targets = self.post("targets")
        self.post("apply", titles=["First long clip","Second long clip"], stamp=targets["stamp"], originals=targets["titles"])
        p = clip.load(self.args)
        self.assertEqual(clip.eff_name(p,"Result"), "First long clip")
        self.assertEqual(clip.eff_name(p,"Demo"), "Second long clip")
