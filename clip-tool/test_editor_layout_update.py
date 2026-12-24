from argparse import Namespace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import appearance_styles
import clip
import layer_styles
import server
import taskbar_progress as tb
from test_appearance_styles import project


class EditorSettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = project(self.root/"project")
        self.p.update(rotation=0, word_index_version=2, history=[], source="source.mp4")
        self.a = Namespace(out=str(self.p.dir), folder=tmp.name)
        for name, target in (("APPDATA", "prefs"), ("ED", "editorial")):
            patcher = patch.object(clip, name, self.root/target)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_new_defaults_and_legacy_approvals(self):
        self.p.update(clip.new_cover_defaults())
        self.assertFalse(clip.intro_zoom(self.p, "first"))
        self.assertFalse(clip.burn(self.p, "first"))
        self.assertFalse(clip.cover_enabled(self.p, "first"))
        del self.p["explicit_clip_effects"]
        self.p["cover_default"] = {"enabled": True}
        self.p["decisions"]["next"].update(intro_zoom=True, cs=1.2, cover={"manual_frame":True})
        self.p["decisions"]["locked"].update(card=False, cs=1.2, cover={"manual_frame":True,"enabled":False})
        clip.save(self.a, self.p)
        result = clip.load(self.a)
        self.assertEqual([clip.burn(result, n) for n in result["resolved"]], [False, True, False])
        self.assertEqual([clip.cover_enabled(result, n) for n in result["resolved"]], [False, True, False])
        self.assertTrue(clip.intro_zoom(result, "next"))
        clip.save(self.a, result)
        self.assertEqual(result, clip.load(self.a))

    def test_camera_screen_library_and_undo(self):
        crop = dict(x=.1, y=.2, w=.4, h=.5)
        cam = dict(kind="camera", id="c", crop=crop, start=2.5, end=7.5, scale=.4, x=.8, y=.7, radius=6)
        screen = dict(cam, kind="screen", id="s", start=0, end=10, scale=.9, grade={"vignette":35})
        self.p["decisions"]["first"]["source_views"] = [cam, screen]
        self.p["decisions"]["next"].update(source_views=[dict(cam, id="kept", start=12, end=15, scale=.2)],
                                           title="My original title")
        clip.save(self.a, self.p)
        data = appearance_styles.capture_view_pair(self.p, "first")
        layer_styles.preset(clip.APPDATA, self.p.dir, dict(group="views", name="Interview", value=data))
        server.decide(self.a, {"action":"viewpair", "clip":"next", "name":"Interview"})
        row = clip.load(self.a)["decisions"]["next"]
        self.assertEqual(row["title"], "My original title")
        cam, *screens = row["source_views"]
        self.assertEqual((cam["id"],cam["start"],cam["end"],cam["scale"]), ("kept",12,15,.4))
        self.assertEqual([(s["start"],s["end"]) for s in screens], [(12,27)])
        self.assertTrue(all(s["grade"] == {"vignette":35} for s in screens))
        restored = clip.load(self.a)
        restored.update(width=1080, height=1920, fps=30)
        cover = clip.short_covers.plan(restored, "next", clip.eff_segs(restored, "next"), "Interview", (1080,1920))
        self.assertEqual(cover["layout"], "split")
        server.decide(self.a, {"action":"undo", "clip":"next"})
        self.assertEqual(len(clip.load(self.a)["decisions"]["next"]["source_views"]), 1)


class TaskbarTests(unittest.TestCase):
    def test_states_and_two_simultaneous_jobs(self):
        values = [
            ([("running", 0)], (tb.BUSY, 0, False)),
            ([("scheduled", 0)], (tb.WAIT, 1, False)),
            ([("done", 100),("running", 40)], (tb.NORMAL, 70, False)),
            ([("running", 100)], (tb.NORMAL, 99, False)),
            ([("done", 100)], (tb.NORMAL, 100, True)),
            ([("done", 100),("error",10)], (tb.ERROR, 100, True)),
            ([("cancelled", 42)], (tb.NONE, 0, True)),
        ]
        for samples, expected in values:
            with self.subTest(samples=samples):
                self.assertEqual(tb.aggregate(samples), expected)

    def test_clip_and_edit_worker_reports(self):
        job = {"state":"running", "done":1, "pct":.5, "total":3}
        app = SimpleNamespace(EXPORTS={"clip":{}}, args_for=lambda k:k, export_status=lambda _:job)
        read = tb.status_reader(app, "clip", "clip")
        self.assertEqual(read(), ("running", 50))
        job["state"] = "partial"
        self.assertEqual(read()[0], "error")
        ed = SimpleNamespace(LOCK=RLock(), JOBS={"project":{"export":{"state":"running","pct":33}}})
        self.assertEqual(tb.status_reader(SimpleNamespace(editor=ed), "edit", "project")(), ("running", 33))
        self.assertIsNone(tb.status_reader(app, "clip", "missing"))

    def test_clip_worker_does_not_count_a_finished_file_twice(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root/".cache").mkdir()
            (root/".cache"/"ffprog.txt").write_text("out_time_us=2000000")
            log = root/"export.log"
            log.write_text("working: First|2.0\nexported: First  2.0s\n")
            job = {"log":log, "at":None, "clips":["First", "Second"],
                   "proc":SimpleNamespace(poll=lambda:None,pid=456), "dest":temp}
            with patch.dict(server.EXPORTS,{temp:job}):
                status = server.export_status(Namespace(out=temp))
            self.assertEqual((status["done"],status["pct"],status["current"]),(1,0,""))

    def test_batch_uses_ffmpeg_fraction_and_ignores_excluded_rows(self):
        key = "a"*32
        rows = [{"export":"Done"}, {}, {"export":"Rendering"}]
        with TemporaryDirectory() as temp:
            path = Path(temp)/"ffprog.txt"
            path.write_bytes(b"out_time_us=1500000\n")
            batch = SimpleNamespace(LOCK=RLock(), RUNNING={(key,"export")}, EXPORT_PROGRESS={key:(path,3)},
                                    manifest=lambda _:{"items":rows})
            read = tb.status_reader(SimpleNamespace(batch_edit=batch), "batch", key)
            self.assertEqual(read(), ("running",75))
            rows[-1]["export"] = "Done"
            batch.RUNNING.clear()
            self.assertEqual(read(), ("done",100))
            rows[0]["export"]="Failed: export interrupted"
            self.assertEqual(read()[0], "error")

    def test_finished_indicator_is_removed_by_worker(self):
        from unittest.mock import Mock
        bar = Mock()
        jobs = {("clip","abc"):lambda:("done",100)}
        tb.WINDOWS[42] = jobs
        windows = SimpleNamespace(user32=SimpleNamespace(IsWindow=lambda _:True))
        with patch.object(tb.ctypes,"windll",windows,create=True), patch.object(tb,"Taskbar",return_value=bar), \
                patch.object(tb.time,"monotonic",side_effect=[100,100,105]), patch.object(tb.time,"sleep"):
            tb.watch(42, jobs)
        self.assertEqual([c.args for c in bar.show.call_args_list], [(42,tb.NORMAL,100),(42,tb.NONE,0)])
        self.assertNotIn(42,tb.WINDOWS)
        bar.close.assert_called_once()


# PT_LINKED_VIEWS_V1
