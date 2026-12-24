import json
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import batch_edit
import clip
import server


NAME = batch_edit.CLIP
PAINT = dict(action="coverpaint", clip=NAME, layers={"line1":{"color":"#123456"}})


class EditHistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        for name in ("APPDATA", "ED"):
            self.enterContext(patch.object(clip, name, self.root / name))
        for name in ("UNDO", "REDO", "JOBS"):
            self.enterContext(patch.object(server, name, {}))
        self.enterContext(patch.object(server, "registry", return_value=[]))
        self.a = self.project(self.root / "project")

    def project(self, path, **extra):
        a = Namespace(folder=str(self.root), out=str(path))
        clip.save(a, dict(mode="vertical", source=str(self.root/"video.mp4"), rotation=0,
                          resolved={NAME:{"segments":[{"s":0,"e":3}]}},
                          decisions={NAME:{"cover":{"layers":{"line1":{"color":"#ffffff"}}}}},
                          **extra))
        return a

    def batch(self):
        data = batch_edit.create()
        projects = []
        for i in range(3):
            a = self.project(batch_edit.directory(data["id"]) / str(i), batch=data["id"])
            data["items"].append(dict(source=str(self.root/"video.mp4"), out=a.out))
            projects.append(a)
        batch_edit.save(data)
        return projects

    def test_rejected_split_preserves_redo(self):
        server.decide(self.a, dict(action="exclude", clip=NAME))
        server.decide(self.a, dict(action="undo"))
        with self.assertRaisesRegex(ValueError, "playhead"):
            server.decide(self.a, dict(action="split", clip=NAME, t=0))
        self.assertFalse(server.UNDO[self.a.out])
        server.decide(self.a, dict(action="redo"))
        self.assertFalse(clip.load(self.a)["decisions"][NAME]["include"])

    def test_failed_undo_can_be_retried(self):
        server.decide(self.a, dict(action="exclude", clip=NAME))
        with patch.object(clip, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                server.decide(self.a, dict(action="undo"))
        self.assertFalse(server.REDO[self.a.out])
        server.decide(self.a, dict(action="undo"))
        self.assertTrue(clip.load(self.a)["decisions"][NAME].get("include", True))

    def test_paint_preserves_locked_peer_and_records_peer_undo(self):
        a, b, locked = self.batch()
        p = clip.load(locked)
        p["decisions"][NAME]["appearance_locked"] = True
        clip.save(locked, p)
        server.decide(a, PAINT)
        self.assertEqual(clip.load(locked), p)
        def color(item):
            return clip.load(item)["decisions"][NAME]["cover"]["layers"]["line1"]["color"]
        self.assertEqual([color(a), color(b)], ["#123456", "#123456"])
        server.decide(b, dict(action="undo"))
        self.assertEqual(color(b), "#ffffff")

    def test_paint_rolls_back_if_last_save_fails(self):
        projects = self.batch()
        before = [clip.load(a) for a in projects]
        save = clip.save
        def fail_last(a, p):
            if a.out == projects[-1].out:
                raise OSError("disk full")
            save(a, p)
        with patch.object(clip, "save", fail_last), self.assertRaises(OSError):
            server.decide(projects[0], PAINT)
        self.assertEqual([clip.load(a) for a in projects], before)
        self.assertFalse(any(server.UNDO.values()))

    def test_undo_cannot_consume_pending_recut(self):
        (Path(self.a.out)/"plan.json").write_text(json.dumps({NAME:[]}))
        with patch.object(server.subprocess, "Popen") as launch:
            launch.return_value.poll.return_value = None
            server.start_recut(self.a, NAME)
            with self.assertRaisesRegex(ValueError, "recut"):
                server.decide(self.a, dict(action="undo"))
            self.assertFalse(server.UNDO.get(self.a.out))

    def test_completed_recut_can_be_undone_once(self):
        (Path(self.a.out)/"plan.json").write_text(json.dumps({NAME:[]}))
        with patch.object(server.subprocess, "Popen") as launch:
            server.start_recut(self.a, NAME)
            changed=clip.load(self.a)
            changed["resolved"][NAME]["segments"][0]["e"]=2
            clip.save(self.a,changed)
            launch.return_value.poll.return_value=0
            server.decide(self.a,dict(action="undo"))
            self.assertEqual(clip.eff_segs(clip.load(self.a),NAME),[(0,3)])
            self.assertFalse(server.UNDO[self.a.out])

    def test_recut_launch_failure_preserves_history(self):
        (Path(self.a.out)/"plan.json").write_text(json.dumps({NAME:[]}))
        server.decide(self.a, dict(action="exclude", clip=NAME))
        server.decide(self.a, dict(action="undo"))
        with patch.object(server.subprocess, "Popen", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                server.start_recut(self.a, NAME)
        self.assertFalse(server.UNDO[self.a.out])
        server.decide(self.a, dict(action="redo"))
        self.assertFalse(clip.load(self.a)["decisions"][NAME]["include"])
