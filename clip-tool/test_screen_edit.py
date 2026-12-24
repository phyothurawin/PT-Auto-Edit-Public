import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image

import screen_edit as screen


class ScreenEditTests(unittest.TestCase):
    def test_privacy_filters_keep_source_and_output_coordinates_separate(self):
        from clip import blur_graph
        box = dict(x=.25, y=.25, w=.50, h=.50, s=60, f=30, t0=1, t1=2)
        project = dict(width=100, height=60,
                       decisions={"clip": {"blurs": [box, {**box, "space": "canvas"}]}},
                       resolved={"clip": {"segments": [{"s": 1, "e": 2}]}})
        original, source_label = blur_graph(project, "clip")
        output, final_label = blur_graph(project, "clip", "finished", space="canvas", size=(160, 90))
        self.assertIn("crop=50:30:24:14", original)
        self.assertNotIn("canvas", original)
        self.assertIn("[finished]split", output)
        self.assertIn("crop=80:44:40:22", output)
        self.assertNotIn("source", output)
        self.assertNotEqual(source_label, final_label)

    def test_legacy_projects_and_inherited_desktop(self):
        project = {"decisions": {"First": {"desktop": {"mode":"color"}}}}
        self.assertEqual(screen.style(project, "Second")["mode"], "off")
        project["desktop_default"] = {"mode":"wallpaper","preset":"Dusk"}
        self.assertEqual(screen.style(project, "Second")["preset"], "Dusk")
        self.assertEqual(screen.style(project, "First")["mode"], "color")

    def test_new_project_defaults_to_none_and_reopen_keeps_saved_choice(self):
        import json
        import clip
        import server
        import livestream_review

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"Workshop.mp4").touch()
            (root/"Workshop.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nTest.\n")
            info = dict(width=640, height=360, rotation=0, duration=1, fps=24, codec="h264")
            with patch.object(clip, "APPDATA", root/"appdata"), patch.object(clip, "probe", return_value=info), patch.object(clip, "cmd_prepare"):
                project = Path(server.new_project(str(root))["out"])/"project.json"
                data = json.loads(project.read_text())
                self.assertEqual(screen.style(data, "Clip")["preset"], "Horizon")
                self.assertEqual(screen.style(data, "Clip")["mode"], "off")
                data["desktop_default"] = {"mode": "wallpaper", "preset":"Dusk"}
                project.write_text(json.dumps(data))
                server.new_project(str(root))
                self.assertEqual(screen.style(json.loads(project.read_text()), "Clip")["mode"], "wallpaper")
            cfg = livestream_review.preset({})["desktop"]
            self.assertEqual(cfg["mode"], "off")
            self.assertEqual(livestream_review.preset({"desktop":{"mode":"off"}})["desktop"]["mode"], "off")

    def test_custom_image_stays_available_after_original_moves(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root/"personal desktop.webp"
            Image.new("RGB",(200,120),"#634234").save(image, lossless=True)
            directory = root/"backgrounds"
            key = screen.import_image(image,directory)
            self.assertEqual(screen.import_image(image,directory),key)
            image.unlink()
            cfg = screen.settings({"mode":"image","image":key,"padding":10})
            plate = screen.matte(cfg,(160,90),(180,320),directory)
            self.assertEqual(plate.getpixel((0,0)),(99,66,52,255))
            self.assertEqual(plate.getpixel((90,160))[3],0)
            self.assertEqual(screen.geometry((160,90),(180,320),cfg),(18,120,144,80))
            for name in screen.PRESETS:
                cfg = screen.settings({"mode":"wallpaper","preset":name})
                self.assertEqual(screen.matte(cfg,(90,160),(180,320),directory).size,(180,320))

    def test_gradient_direction_corners_and_shadow(self):
        cfg = screen.settings({"mode":"gradient","angle":90,"color":"#ff0000","end_color":"#0000ff",
                               "padding":15,"radius":15,"shadow":0})
        with TemporaryDirectory() as tmp:
            size = (320,180)
            clear = screen.matte(cfg,size,size,Path(tmp))
            self.assertEqual(clear.getpixel((0,0)),(255,0,0,255))
            self.assertEqual(clear.getpixel((319,0)),(0,0,255,255))
            x,y,w,h = screen.geometry(size,size,cfg)
            self.assertEqual(clear.getpixel((x,y))[3],255)
            self.assertEqual(clear.getpixel((x+w//2,y))[3],0)
            shadow = screen.matte({**cfg,"shadow":100},size,size,Path(tmp))
            outside = (x+w//2,y+h+1)
            self.assertLess(sum(shadow.getpixel(outside)[:3]),sum(clear.getpixel(outside)[:3]))

    def test_minimum_scrubbed_duration_survives_decimal_roundoff(self):
        z = screen.zoom({"start":2.45,"end":2.57,"x":.5,"y":.5,"scale":2})
        (region,) = screen.timed_regions([z],[(2,3)])
        self.assertAlmostEqual(region["end"]-region["start"],.12)
        with self.assertRaises(ValueError):
            screen.zoom({**z,"end":2.5699})

    def test_timing_across_later_trims_and_invalid_settings(self):
        z = screen.zoom({"id":"zoom", "start":2, "end":12, "x":1, "y":0, "scale":2})
        parts = list(screen.timed_regions([z],[(1,3),(11,13)]))
        self.assertEqual([(p["start"],p["end"]) for p in parts],[(1,2),(2,3)])
        self.assertEqual(screen.zoom_graph("v",[],[(1,3)],30),("","v"))
        with self.assertRaises(ValueError):
            screen.zoom({**z,"x":float("nan")})
        with self.assertRaises(ValueError):
            screen.callout({**z,"label":"","side":"label"})
        with self.assertRaises(ValueError):
            screen.settings({"mode":"image","image":"../other"})

    def test_automatic_focus_revises_then_verifies_and_holds_unclear_targets(self):
        with TemporaryDirectory() as tmp:
            def frames(argv, **kwargs):
                Image.new("RGB",(300,180),"grey").save(argv[-1])
            approve = Mock(side_effect=[{"status":"zoom","x":.2,"y":.4,"scale":2},
                                        {"status":"revise","x":.6,"y":.5,"scale":1.5},{"status":"pass"}])
            args = ("source.mp4",[(0,8)],[("click",2,2.2),("settings",2.2,2.8)])
            with patch("subprocess.run",side_effect=frames):
                zooms,holds = screen.suggest_focus(*args,approve,tmp)
                self.assertFalse(holds)
                self.assertEqual([(z["x"],z["scale"]) for z in zooms],[(.6,1.5)])
                self.assertEqual([len(c.args[1]) for c in approve.call_args_list],[3,6,6])
                z,h = screen.suggest_focus(*args,Mock(return_value={"status":"skip"}),tmp)
                self.assertEqual((z,h),([],[]))
                z,h = screen.suggest_focus(*args,Mock(return_value={"status":"hold","reason":"two targets"}),tmp)
                self.assertFalse(z)
                self.assertIn("2.00s: two targets",h[0])
                z,h = screen.suggest_focus(*args,Mock(side_effect=ValueError("offline")),tmp)
                self.assertFalse(z)
                self.assertIn("offline",h[0])
