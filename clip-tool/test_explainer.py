import json
import unittest
from unittest.mock import patch

import explainer
import footage


class ExplainerTests(unittest.TestCase):
    def test_saved_motion_ranges(self):
        from argparse import Namespace
        from tempfile import TemporaryDirectory
        import clip, server
        with TemporaryDirectory() as folder, patch.object(clip,"log_decision"):
            a=Namespace(out=folder)
            p=dict(source="demo.mp4",duration=10,explicit_clip_effects=True,history=[],
                   decisions={"A":{}},resolved={"A":dict(segments=[dict(s=0,e=4),dict(s=5,e=10)])})
            clip.save(a,p)
            def change(action,**kwargs):
                server.decide(a,dict(action=action,clip="A",**kwargs))
                return clip.load(a)["decisions"]["A"]
            item,=change("motionrange",start=2,end=6)["motion_ranges"]
            for start,end in [(2,6),(4.2,6),(3,4.8),(2,2.01)]:
                with self.assertRaises(ValueError):
                    change("motionrange",start=start,end=end)
            change("motionrange",start=7,end=9)
            change("motionrange",id=item["id"],start=1,end=6)
            self.assertEqual(len(change("motionrangeremove",id=item["id"])["motion_ranges"]),1)
            self.assertEqual(change("undo")["motion_ranges"][0]["start"],1)
            with patch("insert_media.prepare",return_value=dict(duration=5,file="demo.mp4")):
                d=change("footageadd",value=dict(target="canvas",start=1,end=6,file="demo.mp4",explainer=True))
            self.assertTrue(d["footage"][0]["explainer"])
            self.assertEqual([r["start"] for r in d["motion_ranges"]],[7])
            self.assertEqual(len(change("undo")["motion_ranges"]),2)

    def test_timed_plan(self):
        beats = [dict(at=0, source="Sketch", title="App", items=["Design","Build"], times=[0,1]),
                 dict(at=2, source="App", title="Release", items=["Test","Ship"], times=[2,3])]
        result=explainer.plan([[0,"Design"],[1,"Build"]],4,lambda prompt:json.dumps(beats))
        self.assertEqual(result[1]["times"],[0,.5])

    def test_invalid_plan_and_paths(self):
        with self.assertRaises(ValueError):
            explainer.plan([[0,"Hello"]],4,lambda prompt:"[]")
        with self.assertRaises(ValueError):
            explainer.sample("../server")
        with self.assertRaises(ValueError):
            explainer.output(None,"../../project")

    def test_full_frame_insertion_across_cut(self):
        for style in explainer.STYLES:
            path = explainer.sample(style)
            self.assertTrue(path.with_suffix(".js").is_file())
            data = dict(file=str(path),start=16,end=19.98,fullFrame=True,target="canvas")
            cuts = [(15,17),(18,22)]
            row, = footage.edit([],"footageadd",data,cuts,[],22)
            self.assertEqual((row["start"],row["end"],row["scale"]),(16,19.98,1))
            self.assertEqual(list(footage.spans(row,cuts))[1][2],2)
            self.assertFalse(row.get("aiCard"))
            self.assertEqual(footage.edit([row],"footageremove",row,cuts,[],22),[])
            with self.assertRaises(ValueError):
                footage.edit([],"footageadd",dict(data,end=21),cuts,[],22)
