import json
from argparse import Namespace
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image
import clip
import intake
import server
import short_covers


class GuidedIntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.video=self.root/"selected.mp4"
        self.video.write_bytes(b"small")
        (self.root/"large.mp4").write_bytes(b"large"*100)
        self.app=patch.object(clip,"APPDATA",self.root/"state")
        self.app.start()
        self.addCleanup(self.app.stop)
        self.metadata=patch.object(clip,"probe",return_value=dict(duration=10,width=180,height=320,codec="h264",fps=24,rotation=0))
        self.metadata.start()
        self.addCleanup(self.metadata.stop)
        with patch("intake.subprocess.Popen",side_effect=AssertionError("Selection started a media worker")):
            result=server.new_project(str(self.root),video=str(self.video))
        self.a=Namespace(folder=str(self.root),out=result["out"])
        self.lock=threading.Lock()

    def test_recent_project_uses_recorded_open_and_falls_back_for_older_projects(self):
        row={**server.registry()[0], "opened":"2020-01-02 14:25:30"}
        self.assertEqual(server.project_info(row)["recording"], self.video.name)
        self.assertEqual(server.project_last_opened(row), time.mktime(time.strptime(row["opened"], "%Y-%m-%d %H:%M:%S")))
        marker=Path(row["out"])/".last-opened"
        marker.touch()
        self.assertEqual(server.project_last_opened(row), marker.stat().st_mtime)
        marker.unlink()
        self.assertEqual(server.project_last_opened({**row,"opened":None}), 0)

    def test_open_existing_finds_saved_projects_without_recutting(self):
        saved=clip.load(self.a)
        saved["resolved"]={"My saved edit":{}}
        saved["decisions"]={"My saved edit":{"include":False}}
        target=self.root/"Shorts"/"project.json"
        target.parent.mkdir()
        target.write_text(json.dumps(saved),encoding="utf-8")
        original=target.read_bytes()
        with patch("intake.subprocess.Popen",side_effect=AssertionError("Opening started a worker")):
            choices=server.open_saved_project(str(self.root))["choices"]
            self.assertEqual({x["out"] for x in choices},{self.a.out,str(target.parent)})
            self.assertEqual(len(server.registry()),1)
            self.assertEqual(server.open_saved_project(target.parent),{"out":str(target.parent)})
            self.assertEqual(server.open_saved_project(target.parent),{"out":str(target.parent)})
        self.assertEqual(target.read_bytes(),original)
        self.assertEqual(len(server.registry()),2)
        empty=self.root/"Empty"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError,"No saved Clip Tool project"):
            server.open_saved_project(empty)

    def add_plan(self,name,title="Build AI Tools"):
        path=self.root/name
        path.write_text(json.dumps({"clips":{"Topic":{"title":title,"segments":[[.5,1.75],[6,8]]}}}))
        return path

    def start_cut(self,name):
        info=intake.inspect_plan(self.a,name)[0]
        with self.lock:
            return intake.start(self.a,dict(action="cut",choice=name,version=info["version"],proxy=False,words=False),self.lock)

    def wait(self,a):
        end=time.monotonic()+10
        while time.monotonic()<end:
            with self.lock:job=intake.state(a)
            if job.get("state")!="running":return job
            time.sleep(.03)
        self.fail("Setup worker timed out")

    def test_discovery_stays_idle_and_rejects_stale_choice(self):
        path=self.add_plan("Any name.json");self.add_plan("longplan.json")
        (self.root/"words.json").write_text('[["welcome",0,1]]')
        self.assertEqual(Path(clip.load(self.a)["source"]).resolve(),self.video.resolve())
        with patch("intake.subprocess.Popen",side_effect=AssertionError("Preview started work")):
            rows=intake.choices(self.a)["options"]
            self.assertEqual([r["label"] for r in rows],["Any name.json","longplan.json"])
            old=intake.inspect_plan(self.a,path.name)[0]
            self.assertEqual(old["rows"],[dict(title="Build AI Tools",seconds=3.25)])
            self.add_plan(path.name,"Changed")
            with self.assertRaisesRegex(ValueError,"changed"):
                intake.start(self.a,dict(action="cut",choice=path.name,version=old["version"]),self.lock)
        self.assertFalse(clip.load(self.a)["resolved"])

    def test_cancel_restart_and_separate_plan_project(self):
        self.add_plan("shortplan.json")
        self.add_plan("longplan.json","Long title")
        # With the lock held, a completed worker also cannot publish after cancellation.
        with self.lock:
            info=intake.inspect_plan(self.a,"shortplan.json")[0]
            job=intake.start(self.a,dict(action="cut",choice=info["id"],version=info["version"],words=False,proxy=False),self.lock)["job"]
            cancelled=intake.cancel(self.a,job["id"])
        self.assertEqual(cancelled["state"],"cancelled")
        self.assertFalse((self.root/"Shorts").exists())
        self.assertFalse((self.root/"Clips").exists())
        self.start_cut("shortplan.json")
        ready=self.wait(self.a)
        self.assertEqual(ready["state"],"done",ready)
        self.assertEqual(Path(ready["editor_out"]),self.root/"Shorts")
        shorts=server.args_for(ready["editor_out"])
        first=clip.load(shorts)
        self.assertEqual(clip.eff_segs(first,"Topic"),[(.5,1.75),(6,8)])
        self.assertFalse((self.root/"Clips").exists())
        self.start_cut("longplan.json")
        ready=self.wait(self.a)
        self.assertEqual(ready["state"],"done",ready)
        self.assertEqual(Path(ready["editor_out"]),self.root/"Clips")
        other=server.args_for(ready["editor_out"])
        self.assertEqual(clip.raw_name(clip.load(other),"Topic"),"Long title")
        self.assertEqual(clip.load(shorts)["resolved"],first["resolved"])

    def test_named_imports_format_override_reuse_and_collisions(self):
        for name in ("planClip.json","PlanClips.JSON","Clips-plan.json"):
            file=self.add_plan(name)
            self.assertEqual(Path(intake.inspect_plan(self.a,name)[0]["job_folder"]),self.root/"Clips")
        server.save_plan(self.a,file.read_text(),"planClip.json")
        self.assertEqual(intake.inspect_plan(self.a,"@project")[0]["mode"],"landscape")
        self.assertEqual(Path(intake.inspect_plan(self.a,"@project","vertical")[0]["job_folder"]),self.root/"Shorts")
        self.start_cut("@project")
        ready=self.wait(self.a)
        self.assertEqual(ready["state"],"done",ready)
        project=server.args_for(ready["editor_out"])
        p=clip.load(project)
        p["decisions"]["Topic"]["volume"]=.8
        clip.save(project,p)
        path=self.add_plan("planClip.json","Edited")
        self.start_cut(path.name)
        self.assertEqual(self.wait(self.a)["editor_out"],project.out)
        self.assertEqual(clip.load(project)["decisions"]["Topic"]["volume"],.8)
        self.add_plan("longplan.json","Separate")
        self.start_cut("longplan.json")
        second=self.wait(self.a)
        self.assertEqual(second["state"],"done",second)
        self.assertNotEqual(second["editor_out"],project.out)
        self.assertEqual(Path(intake.inspect_plan(self.a,"longplan.json")[0]["job_folder"]),Path(second["editor_out"]))
        video2=server.new_project(str(self.root),video=str(self.root/"large.mp4"))
        self.assertNotEqual(intake.inspect_plan(server.args_for(video2["out"]),path.name)[0]["job_folder"],project.out)
        self.assertEqual(clip.load(project)["decisions"]["Topic"]["volume"],.8)

    def test_reopens_legacy_project_with_only_a_saved_plan(self):
        legacy=Namespace(folder=str(self.root),out=str(self.root/"Clips"),source=str(self.video),srt=None)
        clip.cmd_new(legacy)
        old_plan=self.add_plan("planShorts.json")
        old_plan.rename(self.root/"Clips"/"plan.json")
        reopened=server.new_project(str(self.root),video=str(self.video))
        self.assertEqual(Path(reopened["out"]).resolve(),Path(legacy.out).resolve())
        info=intake.inspect_plan(server.args_for(reopened["out"]),"@project")[0]
        self.assertEqual(Path(info["job_folder"]).resolve(),(self.root/"Shorts").resolve())

    def test_headline_fill_is_per_project_and_matches_preview_direction(self):
        before=clip.load(self.a)
        fill=dict(color="#ffd700",end_color="#001aff",angle=0,gradient=True)
        short_covers.save_headline_default(clip.APPDATA,fill)
        later=Namespace(folder=self.a.folder,out=str(self.root/"new"),source=str(self.video),srt=None)
        clip.cmd_new(later)
        p=clip.load(later)
        self.assertEqual(p["headline_fill"],fill)
        self.assertFalse(before["headline_fill"]["gradient"])
        p["decisions"]={"c":{"cover":{"layers":{"speaker":{"x":42},"line1":{"angle":90}}}}}
        plan=short_covers.plan(p,"c",[(1,3)],"Build AI Tools",(180,320))
        style=plan["cfg"]["layers"]["line1"]
        mask=Image.new("L",(100,40),255)
        tile=short_covers.painted_text(mask,style)
        self.assertGreater(tile.getpixel((50,0))[0],245)
        self.assertLess(tile.getpixel((50,39))[0],10)
        self.assertEqual(tile.getpixel((0,20)),tile.getpixel((99,20)))
        with self.assertRaises(ValueError):short_covers.save_headline_default(clip.APPDATA,{"color":"broken"})
