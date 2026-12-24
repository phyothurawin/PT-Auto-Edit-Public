import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

import footage
from source_views import follow_edges, follow_segment


class FootageTests(unittest.TestCase):
    def test_stack_uses_only_tracks_in_front_of_main_and_keeps_legacy_media(self):
        self.assertEqual(footage.overlay_tracks({}), ["title", "media"])
        for invalid in (None, "main", ["title", "title", "main", "graphic"]):
            self.assertFalse(footage.valid_track_order(invalid))
        order = ["footage", "title", "main", "graphic"]
        self.assertTrue(footage.valid_track_order(order))
        self.assertEqual(footage.overlay_tracks({"track_order": order}), ["title", "footage"])
        self.assertEqual(footage.overlay_tracks({"track_order": ["main", "title", "footage", "graphic"]}), [])


    def test_hidden_main_reveals_lower_tracks_and_hidden_title_is_skipped(self):
        decision = {"track_order": ["title", "main", "graphic", "footage"], "hidden_tracks": ["main", "title"]}
        self.assertEqual(footage.overlay_tracks(decision), ["footage", "graphic"])
        self.assertEqual(footage.overlay_tracks({"hidden_tracks": ["title"]}), ["media"])

    def test_images_use_playhead_and_require_visible_screen(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp)/"slide.png"
            Image.new("RGB",(320,180)).save(file)
            value = dict(file=str(file),start=4,target="screen")
            cuts = [(0,2),(4,9)]
            with self.assertRaises(ValueError):
                footage.edit([], "footageadd", value, cuts, [], 12)
            view = dict(kind="screen",start=0,end=9,hidden=False)
            rows = footage.edit([], "footageadd", value, cuts, [view], 12)
            self.assertEqual((rows[0]["start"],rows[0]["end"],rows[0]["width"]), (4,9,320))
            with self.assertRaises(ValueError):
                footage.edit([], "footageadd", {**value,"target":"canvas","start":3}, cuts, [], 12)
            self.assertEqual(footage.edit(rows,"footageremove",rows[0],cuts,[],12),[])

    def test_source_time_across_removed_and_reordered_parts(self):
        row = dict(start=2,end=9,offset=1,duration=10,id="1")
        self.assertEqual(list(footage.spans(row,[(7,10),(1,4),(7,9)])), [(0,2,6),(4,2,1),(6,2,6)])
        updated = footage.edit([row],"footageedit",dict(id="1",offset=6),[(2,9)],[],12)[0]
        self.assertEqual(updated["offset"],6)
        reset = footage.edit([updated],"footageedit",dict(id="1",resetLength=True),[(2,9)],[],12)[0]
        self.assertEqual((reset["start"],reset["end"],reset["offset"]), (2,9,0))
        self.assertEqual(row["offset"],1)

    def test_following_clip_keeps_intentional_splits_and_gaps(self):
        rows = [dict(kind="screen",start=1,end=3), dict(kind="screen",start=4,end=7),
                dict(kind="camera",start=1,end=2),dict(kind="camera",start=2,end=6)]
        follow_edges(rows,[(1,3),(4,7)])
        follow_segment(rows,(1,3),(1,3.5))
        follow_segment(rows,(4,7),(3.75,7))
        follow_edges(rows,[(0,3.5),(3.75,8)])
        self.assertEqual([(r["start"],r["end"]) for r in rows],[(0,3.5),(3.75,8),(0,2),(2,6)])
        follow_segment(rows,(0,2),(0,2.25))
        self.assertEqual((rows[2]["end"],rows[3]["start"]),(2,2))
