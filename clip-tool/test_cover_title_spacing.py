"""Cover title rows must retain a readable stack when moved past either edge."""
from copy import deepcopy
import batch_styles
from unittest import TestCase
import short_covers as covers


class CoverTitleSpacingTests(TestCase):
    def scene(self, batch=False, y=-19, layers=None, manual=False,
              title="Test Offers With Simple Landing Pages", emphasis=3):
        cfg = dict(artwork=dict(x=0, y=y, scale=155), emphasis=emphasis,
                   layers=layers or {}, overlap_lines=["TEST OFFERS WITH","SIMPLE","LANDING PAGES"] if manual else [])
        project = dict(mode="vertical", width=1920, height=1080, fps=30,
                       decisions={"clip":{"cover":cfg}})
        if batch:
            project["batch"] = "batch"
        plan = covers.plan(project, "clip", [(585.552,608)], title, (1080,1920))
        glyphs = covers.glyphs(plan)
        shapes = covers.geometry(plan, glyphs, None)
        for key, style in plan["cfg"]["layers"].items():
            shapes[key].update(style)
        covers.place_artwork(shapes, plan)
        return plan, [shapes[f"line{i}"] for i in range(3)]

    def test_live_and_batch_pack_identically_at_either_edge(self):
        for batch in (False,True):
            for y in (-19,85):
                with self.subTest(batch=batch,y=y):
                    plan,rows=self.scene(batch,y)
                    self.assertEqual(plan["lines"], ["TEST OFFERS WITH","SIMPLE","LANDING PAGES"])
                    self.assert_readable(rows)

    def assert_readable(self, rows):
        boxes = [(r["y"]-r["scale"]*r["h"]/2,r["y"]+r["scale"]*r["h"]/2) for r in rows]
        self.assertGreaterEqual(boxes[0][0], 3-1e-8)
        self.assertLessEqual(boxes[-1][1], 97+1e-8)
        for (_,end),(start,_) in zip(boxes,boxes[1:]):
            self.assertGreaterEqual(start-end, .49, boxes)

    def test_inherited_coordinates_and_width_matching_cannot_enable_overlap(self):
        layers = {f"line{i}":{"y":19,"scale":210-i*20} for i in range(3)}
        for batch in (False,True):
            with self.subTest(batch=batch):
                self.assert_readable(self.scene(batch,layers=deepcopy(layers))[1])

    def test_manual_opt_in_preserves_row_overlap_across_save_and_reload(self):
        layers = {f"line{i}":{"y":18} for i in range(3)}
        for batch in (False,True):
            plan,rows=self.scene(batch,layers=layers,manual=True)
            self.assertEqual(covers.settings(plan["cfg"])["overlap_lines"], plan["lines"])
            self.assertLess(max(r["y"] for r in rows)-min(r["y"] for r in rows),1e-8)

    def test_manual_permission_does_not_follow_changed_wording_or_emphasis(self):
        layers = {f"line{i}":{"y":18} for i in range(3)}
        for kwargs in (dict(title="Show Clients How Simple Landing Pages Work"),dict(emphasis=2)):
            plan,rows = self.scene(layers=layers,manual=True,**kwargs)
            self.assertNotEqual(plan["lines"],plan["cfg"]["overlap_lines"])
            self.assert_readable([row for line,row in zip(plan["lines"],rows) if line])

    def test_copying_batch_style_does_not_give_other_covers_permission_to_overlap(self):
        cfg = self.scene(manual=True)[0]["cfg"]
        src = {"mode":"vertical","decisions":{"Video":{"cover":cfg}}}
        dest = deepcopy(src)
        batch_styles.transfer(src,dest,sections=("cover",))
        self.assertFalse(dest["decisions"]["Video"]["cover"]["overlap_lines"])
        self.assertTrue(src["decisions"]["Video"]["cover"]["overlap_lines"])

    def test_apply_visible_placement_between_portrait_and_split_keeps_target_content(self):
        plan,_=self.scene()
        plan["artwork_anchor"]=[50,40]
        before={"cover":{"text":"Target words","icon":"none","capture":"1"*64},
                "cover_created":False}
        original=deepcopy(before)
        plan["cfg"]["layers"]["speaker"]={"x":11,"scale":90}
        group={"x":2,"y":-19,"scale":155}
        displayed={"line0":{"x":50,"y":22,"scale":120},"icon":{"x":33,"y":11,"scale":100,"rotation":12}}
        covers.apply_placement(before,plan,group,displayed)
        own=before["cover"]
        for key in original["cover"]:self.assertEqual(own[key],original["cover"][key])
        self.assertFalse(before["cover_created"])
        self.assertEqual(own["layers"]["speaker"],{"x":11,"scale":90})
        for key,row in displayed.items():
            local=own["layers"][key]
            for axis,anchor in zip(("x","y"),plan["artwork_anchor"]):
                self.assertAlmostEqual(anchor+(local[axis]-anchor)*1.55+group[axis],row[axis])
            self.assertAlmostEqual(local["scale"]*1.55,row["scale"])
        self.assertIn("icon",own["free_icon_placements"])
