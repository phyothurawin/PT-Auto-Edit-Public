import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import clip
from pt_shared import export_settings as routing


class ExportRoutingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.enterContext(patch.dict(os.environ,APPDATA=temp.name))
        self.ctx=routing.context(r"D:\Live\Dec 9\TikTok Live\2026-12-09_recording.mp4","Clip Tool","Shorts","planShorts.json")

    def test_every_tool_keeps_its_mode_rules_and_folder_after_reopen(self):
        for i,tool in enumerate(routing.TOOLS):
            self.assertEqual(routing.prefs(tool)["folder"],"")
            routing.prefs(tool,{"mode":"auto" if i%2 else "manual","folder":str(self.root/tool),
                                "rules":[],"otherwise":str(self.root/str(i))})
        for i,tool in enumerate(routing.TOOLS):
            cfg=routing.prefs(tool)
            expected=self.root/(str(i) if i%2 else tool)
            self.assertEqual(Path(routing.resolve(cfg,self.ctx)["folder"]),expected)
            self.assertFalse(expected.exists())
        routing.prefs("Edit Tool",{"folder":"new folder"})
        self.assertEqual(routing.prefs("Batch Edit")["folder"],str(self.root/"Batch Edit"))

    def test_multiple_conditions_date_formats_and_missing_values(self):
        cfg=routing.defaults()
        rule=cfg["rules"][0]
        rule["conditions"].append({"field":"Output type","op":"equals","value":"Shorts"})
        cfg.update(mode="auto",otherwise=str(self.root/"other"))
        rule.update(root=str(self.root),sub="[Recording date]/[Plan name]")
        self.assertEqual(routing.resolve(cfg,self.ctx)["folder"],str(self.root/"Dec 9"/"planShorts"))
        cfg["format"]="2026/12/09"
        self.assertEqual(routing.resolve(cfg,self.ctx)["folder"],str(self.root/"2026"/"12"/"09"/"planShorts"))
        self.assertEqual(routing.resolve(cfg,{**self.ctx,"Output type":"Clips"})["folder"],cfg["otherwise"])
        self.assertEqual(routing.resolve(cfg,{**self.ctx,"date":None})["folder"],"")
        cfg["metadata"]={self.ctx["source"]:{"date":"2026-12-10"}}
        self.assertIn(str(Path("12")/"10"),routing.resolve(cfg,self.ctx)["folder"])

    def test_otherwise_and_prevent_parent_navigation(self):
        cfg={**routing.defaults(),"mode":"auto","rules":[]}
        self.assertEqual(routing.resolve(cfg,self.ctx)["folder"],"")
        cfg["rules"]=routing.defaults()["rules"]
        cfg["rules"][0]["sub"]="../escape"
        with self.assertRaises(ValueError):routing.valid_config(cfg)

    def test_safely_migrates_just_the_corresponding_previous_choice(self):
        import json
        d=self.root/"clip-tool";d.mkdir()
        (d/"batch-output.json").write_text(json.dumps({"folder":"old batch"}))
        (d/"editor.json").write_text(json.dumps({"out_dir":"old editor"}))
        self.assertEqual(routing.prefs("Edit Tool")["folder"],"old editor")
        self.assertEqual(routing.prefs("Batch Edit")["folder"],"old batch")
        self.assertEqual(routing.prefs("Auto Edit")["folder"],"")
        self.assertEqual(routing.prefs("Clip Tool")["folder"],"")
