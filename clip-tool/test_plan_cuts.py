import argparse
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import clip
import cut_workflow
import plan_cuts


class DirectCutTests(unittest.TestCase):
    def test_bad_optional_data_never_blocks_other_cuts(self):
        plan={"clips":{"first":{"title":"My Short","segments":[["unmatched",1.125,"words",3],["again",2,"",4],["bad",5,"",2]],
                                "broll":[{"file":"missing.mp4"}]}, "second":{"title":"My Short","segments":[[8,15]]},
                       "broken":{"segments":[["x","wrong","y","bad"]]}}}
        records,normalized,mode,notes=plan_cuts.cuts(plan,{"mode":"vertical","duration":10})
        p={"resolved":records,"decisions":{}}
        self.assertEqual(clip.eff_segs(p,"first"),[(1.125,3),(2,4)])
        self.assertEqual(records["second"]["segments"][0]["e"],10)
        self.assertTrue(clip.export_ready(p,"first"))
        self.assertEqual(records["second"]["title"],"My Short (2)")
        self.assertEqual(normalized["skipped"][0]["what"],"broken")
        self.assertGreaterEqual(len(notes),4)
        p["decisions"]["first"] = {"nudge":{"0":{"ds":0.075}}}
        self.assertTrue(clip.export_ready(p,"first"))
        self.assertFalse(clip.copy_ok(p,"first"))
        records["first"].pop("plan_cuts")
        self.assertFalse(clip.export_ready(p,"first"))

    def test_direct_after_failure_and_invalid_retry_preserves_saved_project(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);a=argparse.Namespace(folder=temp,out=temp)
            p={"source":str(d/"video.mp4"),"duration":10,"width":1920,"height":1080,"rotation":0,"srt":None,
               "mode":"vertical","word_index_version":2,"resolved":{},"decisions":{}}
            clip.save(a,p)
            (d/"resolve.log").write_text("Traceback: simulated prior failure")
            (d/"plan.json").write_text(json.dumps({"clips":{"Demo":{"segments":[["wrong",1,"wrong",4]],"title":"Demo"}}}))
            with patch.object(clip,"Audio",side_effect=AssertionError()),patch.object(clip,"parse_srt",side_effect=AssertionError()):
                cut_workflow.start(a,"direct",threading.Lock())
            saved=(d/"project.json").read_bytes()
            (d/"plan.json").write_text('{"clips":')
            with self.assertRaisesRegex(ValueError,"Edit plan"):
                cut_workflow.start(a,"direct",threading.Lock())
            self.assertEqual((d/"project.json").read_bytes(),saved)
