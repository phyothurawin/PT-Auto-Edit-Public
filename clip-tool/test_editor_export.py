"""Regression checks for the unattended livestream editor."""
import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import editor_export as editor


class EditorExportTests(unittest.TestCase):
    def test_worker_lock_survives_missing_process_registry(self):
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder)
            with editor.acquire(work):
                self.assertTrue(editor.worker_active(work))
                self.assertIsNone(editor.acquire(work))
            self.assertFalse(editor.worker_active(work))

    def test_manual_cover_is_never_regenerated_or_repositioned(self):
        p={"mode":"vertical","decisions":{"A":{"cover":{"manual_frame":True,"artwork":{"y":28}}}}}
        with patch.object(editor,"cover_check",return_value=("A title covers the face",None)), \
             patch.object(editor.smart_cover,"generate") as generate:
            with self.assertRaisesRegex(ValueError,"Saved cover"):
                editor.finish_cover(None,p,"A","lower","rules",None)
            generate.assert_not_called()
        self.assertEqual(p["decisions"]["A"]["cover"]["artwork"],{"y":28})

    def test_vision_repair_is_checked_again_before_saving(self):
        p={"mode":"vertical","decisions":{"A":{}}}
        cover={"snapshot":"one","source_time":1,"layers":{},"artwork":{"x":0,"y":0,"scale":100}}
        model=Mock(side_effect=['{"action":"lower","reason":"Overlaps an icon"}','{"action":"keep"}'])
        with patch.object(editor.smart_cover,"generate",return_value=cover), \
             patch.object(editor,"cover_check",return_value=("",b"preview")), \
             patch.object(editor.clip,"card_title",return_value="A"),patch.object(editor.clip,"save") as save:
            editor.finish_cover(None,p,"A","keep","my director rules",model)
            self.assertEqual(model.call_count,2)
            self.assertIn("my director rules",model.call_args.args[0])
            self.assertEqual(model.call_args.args[1],[b"preview"])
            save.assert_called_once()
        self.assertEqual(p["decisions"]["A"]["cover"]["artwork"]["y"],7)

    def test_api_failure_is_a_job_error(self):
        with patch.object(editor.cut_workflow.agent,"config",return_value={}), \
             patch.object(editor.cut_workflow.providers,"completion",side_effect=ValueError("provider offline")):
            with self.assertRaisesRegex(editor.ProviderUnavailable,"provider offline"):
                editor.request_for({"editor_provider":"api"})("prompt")

    def test_only_unresolved_rows_appear_after_resuming(self):
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder)
            src=work/"live.mp4";src.write_bytes(b"source")
            export=work/"Finished.mp4";export.write_bytes(b"finished")
            p=editor.clip.Proj(source=str(src),mode="vertical",duration=60,resolved={n:{"segments":[{"s":4,"e":23,"first":"test","last":"test"}]} for n in "ABC"},
                decisions={"A":{},"B":{},"C":{"appearance_locked":True}})
            p.dir=work
            plan={"clips":{n:{"segments":[["",4,"",23]]} for n in p["resolved"]}}
            editor.write(work/"plan.json",plan)
            editor.write(work/"job.json",{"source":str(src),"source_stamp":editor.source_stamp(src),"mode":"vertical","seed":str(work)})
            editor.write(work/editor.PROGRESS,{"dest":str(work),"state":"running"})
            editor.write(work/"results.json",{"A":{"file":str(export),"stamp":editor.source_stamp(export),"reviewed":True,"signature":editor.review_signature(p,"A")}})
            args=argparse.Namespace(out=str(work),folder=str(work))
            with patch.object(editor,"initialize"),patch.object(editor.clip,"load",return_value=p), \
                 patch.object(editor.clip,"save"),patch.object(editor.clip,"ensure_srt"),patch.object(editor.clip,"cmd_transcribe"), \
                 patch.object(editor.clip,"words_of",return_value=[("word",5,6)]),patch.object(editor.clip,"Audio"), \
                 patch.object(editor.clip,"eff_name",side_effect=lambda p,n:n),patch.object(editor,"request_for"), \
                 patch.object(editor.plan_cuts,"cuts",return_value=(p["resolved"],plan,"vertical",[])), \
                 patch.object(editor.low_credit.audio,"status",return_value={"state":"ready"}), \
                 patch.object(editor.low_credit.audio,"result",return_value={"seconds":60,"gaps":[]}), \
                 patch.object(editor.low_credit.mcp_jobs,"compact",return_value="Rules"), \
                 patch.object(editor.low_credit,"ask",return_value=[{"id":"B","hold":"Missing payoff"}]) as decide:
                editor.run(args)
            self.assertEqual(decide.call_count,1)
            self.assertEqual(decide.call_args.args[4][0]["id"],"B")
            status=editor.read(work/editor.PROGRESS)
            self.assertEqual((status["exported"],status["skipped"],status["processed"]),(1,1,3))
            self.assertEqual([i["clip"] for i in status["issues"]],["B"])
            self.assertIn("Missing payoff",editor.read(work/"finalplan.json")["clips"]["B"]["needs_call"][0])
