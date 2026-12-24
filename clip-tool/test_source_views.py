import unittest

from source_views import edit, follow_edges, graph, style_mask, style_of, visible_geometry


def view(uid="cam", kind="camera", **kwargs):
    return dict(id=uid, kind=kind, crop=dict(x=.73, y=.36, w=.26, h=.28),
                x=.7, y=.8, scale=.5, start=1, end=5, hidden=False) | kwargs


class SourceViewTests(unittest.TestCase):
    def test_lock_move_and_split_keep_the_source_crop_and_other_track(self):
        cam, screen = view(), view("desktop", "screen")
        rows = edit([cam, screen], "viewset", {**cam, "x":1.3}, 10)
        split = edit(rows, "viewsplit", dict(id="cam", at=3, new_id="tail"), 10)
        self.assertEqual(next(v for v in split if v["id"]=="desktop"), screen)
        self.assertEqual([(v["start"], v["end"], v["crop"]) for v in split if v["kind"]=="camera"],
                         [(1,3,cam["crop"]), (3,5,cam["crop"])])
        self.assertEqual(cam["x"], .7)
        self.assertEqual(next(v["end"] for v in rows if v["id"]=="cam"), 5)
        self.assertEqual(len(edit(split, "viewremove", {"id":"tail"}, 10)), 2)

    def test_validate_source_bounds_and_allow_overlapping_views(self):
        for invalid in [view(crop=dict(x=.8,y=.2,w=.3,h=.4)), view(start=-1), view(scale=float("inf")),
                        view(crop=dict(x=.8,y=0,w=.1,h=.0001)), view(end=13)]:
            with self.assertRaises(ValueError):
                edit([], "viewset", invalid, 10)
        screen=view("screen","screen",end=3)
        camera=view("camera","camera")
        inset=view("inset","screen",start=3,end=4)
        rows=edit([screen,camera,inset],"viewset",{**screen,"end":5},10)
        self.assertEqual([r["id"] for r in rows],["screen","camera","inset"])
        self.assertEqual(rows[0]["end"],5)
        self.assertEqual(rows[1:],[camera,inset])
        split=edit(rows,"viewsplit",dict(id="screen",at=3.5,new_id="tail"),10)
        self.assertEqual([r["id"] for r in split],["screen","tail","camera","inset"])
        # A move or trim must not change the compositing order.
        self.assertEqual(edit(split,"viewset",{**inset,"start":2},10)[-1]["id"],"inset")
        self.assertEqual(graph("in", [], [(0,4)], (100,60), (120,200)), ("","in"))

    def test_clip_extensions_follow_the_outermost_ends_of_nested_views(self):
        rows=[view("base",start=0,end=6),view("inset",start=3,end=4),view("second",start=0,end=6)]
        follow_edges(rows,[(0,6)])
        follow_edges(rows,[(0,8)])
        self.assertEqual([r["end"] for r in rows],[8,4,8])

    def test_repeated_overlapping_crop_keeps_its_place_above_the_middle_crop(self):
        rows=[view("back"),view("middle",x=.3),view("front",start=2,end=4)]
        filters,last=graph("in",rows,[(0,6)],(200,100),(200,100))
        self.assertEqual(last,"view_mix2")
        self.assertIn("[view_mix1][view_img2]overlay=",filters)
        self.assertIn("gte(t,2.000000)*lt(t,4.000000)",filters)

    def test_portrait_and_off_canvas_scaling_are_clipped_before_render(self):
        full = view(crop=dict(x=0,y=0,w=1,h=1), x=.5, y=.5, scale=1)
        self.assertEqual(visible_geometry(full,(100,50),(100,200)),(0,0,100,50,100,50,0,75))
        self.assertEqual(visible_geometry({**full,"x":-.1},(100,50),(100,200)),(60,0,40,50,40,50,0,75))
        self.assertIsNone(visible_geometry({**full,"x":4},(100,50),(100,200)))
        high = visible_geometry({**full,"scale":30},(1920,1080),(1080,1920))
        self.assertLess(high[4], 1130)
        self.assertLess(high[5], 1970)

    def test_gaps_and_reordered_segments_keep_source_clock(self):
        cfg = view(start=1.5,end=9)
        s,_=graph("raw", [cfg], [(8,10),(1,3)], (1000,600),(400,200))
        self.assertIn("gte(t,0.000000)*lt(t,1.000000)+gte(t,2.500000)*lt(t,4.000000)", s)
        for invisible in [view(hidden=True), view(start=6,end=7), view(x=-10)]:
            s,last=graph("raw", [invisible], [(1,4)], (1000,600),(400,200))
            self.assertNotIn("overlay=", s)
            self.assertEqual(last,"view_base")

    def test_styles_inherit_only_on_screen_and_survive_splitting(self):
        desktop = dict(mode="color", radius=18, shadow=62)
        self.assertEqual(style_of(view(), desktop), (0, 0))
        self.assertEqual(style_of(view(kind="screen"), desktop), (18, 62))
        styled = view(radius=0, shadow=88)
        rows = edit([], "viewset", styled, 10)
        rows = edit(rows, "viewsplit", dict(id="cam", at=3, new_id="tail"), 10)
        self.assertEqual([style_of(row, desktop) for row in rows], [(0, 88), (0, 88)])
        for invalid in (view(radius=51), view(shadow=-1)):
            with self.assertRaises(ValueError):
                edit([], "viewset", invalid, 10)

    def test_rounding_respects_offscreen_edges_and_shadow_extends_below_picture(self):
        size = (120, 80)
        rect = (-20, 10, 100, 50)
        cutout = style_mask(size, rect, 40, 0, False)
        self.assertEqual(cutout.getpixel((0, 11)), 255)
        self.assertEqual(cutout.getpixel((79, 10)), 0)
        self.assertTrue(any(cutout.histogram()[1:255]))
        shadow = style_mask(size, rect, 40, 90, True)
        self.assertGreater(shadow.getpixel((30, 61))[3], 0)
        self.assertEqual(shadow.getpixel((119, 79))[3], 0)


def test_original_returns_only_in_uncovered_output_ranges():
    import subprocess
    import numpy as np
    from source_views import uncovered_ranges
    camera = view(start=4,end=5)
    screen = view("desk","screen",start=2,end=4,x=.15,y=.15,scale=.2)
    hidden = view("other","camera",start=0,end=2,hidden=True)
    cuts = [(3,6),(1,3)]
    gaps = uncovered_ranges([screen,camera,hidden],cuts)
    assert gaps == [(2,4)]
    assert uncovered_ranges([screen,camera],[(2,4.5)]) == []
    pixels = {}
    for transparent in [False,True]:
        fc,label=graph("0:v",[screen],cuts,(64,36),(64,36),blank=True,gaps=gaps,transparent=transparent)
        out=subprocess.check_output(["ffmpeg","-v","error","-filter_complex_threads","1","-f","lavfi","-i",
                                     "color=red:s=64x36:r=4:d=5","-filter_complex",fc.lstrip(";"),"-map",f"[{label}]",
                                     "-pix_fmt","rgba","-f","rawvideo","-"])
        pixels[transparent]=np.frombuffer(out,np.uint8).reshape(-1,36,64,4)[:,30,45]
    for i in [2,6,10,14,18]:
        in_gap = 8 <= i < 16
        assert (pixels[False][i,0] > 200) == in_gap
        assert (pixels[True][i,3] > 200) == in_gap


def test_main_transform_only_in_camera_screen_gaps():
    import subprocess
    import numpy as np
    import clip
    p = {"fps": 8, "decisions": {"Topic": {"fs": 1.5, "view_frame": [0,0,1]}}}
    size = (64,48)
    def render(filters):
        graph, label = filters
        vf = ["-filter_complex", graph.lstrip(";"), "-map", f"[{label}]"] if graph else ["-map","0:v"]
        raw = subprocess.check_output(["ffmpeg","-v","error","-filter_complex_threads","1","-f","lavfi","-i",
            "testsrc2=s=64x48:r=8:d=3",*vf,"-pix_fmt","rgb24","-f","rawvideo","-"])
        return np.frombuffer(raw,np.uint8).reshape(-1,48,64,3)
    branch, label = clip.frame_graph(p,"Topic","ordinary",size)
    switch, result = clip.select_picture("panel",label,[(0,1),(2,3)],3)
    both = render((";[0:v]split[panel][ordinary]"+branch+switch,result))
    full = render(clip.frame_graph(p,"Topic","0:v",size))
    panel = render(("", "0:v"))
    assert len(both)==len(full)==len(panel)==24
    np.testing.assert_array_equal(both[:8],full[:8])
    np.testing.assert_array_equal(both[8:16],panel[8:16])
    np.testing.assert_array_equal(both[16:],full[16:])


def test_clear_views_undo_restores_all_pieces_and_screen_inserts(tmp_path,monkeypatch):
    from argparse import Namespace
    from copy import deepcopy
    import clip,server
    row={"source_views":[view(),view("screen","screen"),view("cam2",hidden=True)],
         "view_frame":[.5,.25,2],"footage":[{"id":"inside","target":"screen"},{"id":"outside","target":"canvas"}],
         "blurs":[{"x":.25}],"desktop":{"mode":"color"},"layer_grades":{"view/cam":{},"title":{"vibrance":8}}}
    p=clip.Proj(mode="vertical",decisions={"one":deepcopy(row),"two":deepcopy(row)},
        resolved={name:{"segments":[{"s":0,"e":7}]} for name in ("one","two")})
    p.dir=tmp_path
    a=Namespace(out=str(tmp_path),folder=str(tmp_path))
    monkeypatch.setattr(clip,"load",lambda _:p)
    monkeypatch.setattr(clip,"log_decision",lambda *args,**kwargs:None)
    monkeypatch.setattr(server.batch_edit,"save_editor_change",lambda *_:None)
    server.decide(a,{"clip":"one","action":"clearviews"})
    assert p["decisions"]["one"]=={"footage":[row["footage"][1]],"blurs":row["blurs"],
                                   "desktop":row["desktop"],"layer_grades":{"title":{"vibrance":8}}}
    assert p["decisions"]["two"]==row and clip.eff_segs(p,"one")==[(0,7)]
    server.decide(a,{"clip":"one","action":"undo"})
    assert {k:v for k,v in p["decisions"]["one"].items() if k!="log"}==row
    server.decide(a,{"clip":"one","action":"redo"})
    assert not p["decisions"]["one"].get("source_views")
