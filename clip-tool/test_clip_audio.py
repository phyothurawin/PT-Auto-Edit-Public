"""Check per-clip audio decisions, saved projects and the resulting MP4 audio."""
from argparse import Namespace
from pathlib import Path
import json
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import clip
import plan_cuts
import server


class ClipAudioTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(clip, "APPDATA", root/"prefs").start()
        patch.object(clip, "ED", root/"editorial").start()
        source = root/"Live.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=160x90:r=10:d=6",
                        "-f","lavfi","-i","sine=frequency=440:duration=6:sample_rate=48000",
                        "-threads","1","-c:v","libx264","-c:a","aac",str(source)],check=True)
        self.a = Namespace(folder=tmp.name, source=str(source), out=str(root/"project"), dest=str(root/"output"),
                           srt=None, clips=None, threads=1, force=False, no_xml=True, nvenc=False, copy=None)
        clip.cmd_new(self.a,register=False)
        project = clip.load(self.a)
        plan = {"clips": {"First":{"segments":[[0,1],[1.5,2.5]]}, "Second":{"segments":[[3,5]]}}}
        project["resolved"] = plan_cuts.cuts(plan,project,mode="landscape")[0]
        project["source_master"] = True
        # Older installations already have a stored volume on every clip.
        project["decisions"] = {c:{"vol":.8,"intro_zoom":False,"card":False} for c in plan["clips"]}
        clip.save(self.a,project)

    def change(self,action,selected,**params):
        return server.decide(self.a,{"action":action,"clip":selected,**params})

    def test_canvas_switch_exports_and_undo(self):
        with self.assertRaises(ValueError):
            self.change("canvas","First",value="square")
        self.a.clips=json.dumps(["First"])
        for value,size in (("portrait",(1080,1920)),("landscape",(1920,1080))):
            self.change("canvas","First",value=value)
            p=clip.load(self.a)
            self.assertEqual(p["mode"],"landscape")
            self.assertEqual(clip.export_size(p,"Second"),size)
            clip.cmd_export(self.a)
            actual=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
                "-show_entries","stream=width,height","-of","csv=p=0",str(Path(self.a.dest)/"First.mp4")])
            self.assertEqual(tuple(map(int,actual.split(b","))),size)
        for action,size in (("undo",(1080,1920)),("undo",(160,90)),("redo",(1080,1920))):
            self.change(action,"First")
            self.assertEqual(clip.desktop_size(clip.load(self.a)),size)

    def levels(self):
        p = clip.load(self.a)
        return {name:(clip.vol(p,name),p["decisions"].get(name,{}).get("level_speech",False))
                for name in p["resolved"]}

    def test_volume_leveling_and_undo_are_independent(self):
        self.change("vol","First",value=0)
        self.assertEqual(self.levels(),{"First":(0,False),"Second":(.8,False)})
        self.change("level-speech","Second",enabled=True)
        self.change("vol","Second",value=1.45)
        self.assertEqual(self.levels(),{"First":(0,False),"Second":(1.45,True)})
        self.change("undo","Second")
        self.assertEqual(self.levels(),{"First":(0,False),"Second":(.8,True)})
        self.change("redo","Second")
        self.assertEqual(self.levels()["Second"],(1.45,True))
        for value in (float("nan"),float("inf")):
            with self.assertRaises(ValueError):self.change("vol","First",value=value)
        with self.assertRaises(ValueError):self.change("vol","missing",value=0)

    def test_derived_clips_copy_audio_once_and_new_clips_start_at_unity(self):
        self.change("level-speech","First",enabled=True)
        extracted=self.change("segclip","First",seg=1,name="Excerpt")
        self.assertEqual(self.levels()[extracted],(.8,True))
        self.change("vol",extracted,value=.3)
        split=self.change("split","First",t=.5)
        self.assertEqual(self.levels()[split],(.8,True))
        self.change("level-speech",split,enabled=False)
        new=self.change("newclip","First",name="New",s=4,e=5)
        self.assertEqual(self.levels(),{"First":(.8,True),"Second":(.8,False),extracted:(.3,True),split:(.8,False),new:(1,False)})

    def test_export_gain_changes_only_the_edited_mp4(self):
        def export(name):
            self.a.current=True
            self.a.clips=json.dumps([name])
            clip.cmd_export(self.a)
            p=clip.load(self.a)
            return Path(self.a.dest)/(clip.eff_name(p,name)+".mp4")
        def rms(path):
            raw=subprocess.check_output(["ffmpeg","-v","error","-ss","0.25","-i",str(path),"-t","0.5","-vn",
                                         "-ac","1","-ar","48000","-f","f32le","-"])
            return np.sqrt(np.mean(np.frombuffer(raw,dtype="<f4")**2))
        baseline=export("Second")
        before=baseline.read_bytes()
        self.change("vol","First",value=.4)
        first=rms(export("First"))
        second=rms(export("Second"))
        self.assertAlmostEqual(float(first/second),.5,delta=.025)
        self.assertEqual(before,baseline.read_bytes())

    def test_project_volume_combines_with_independent_clips_and_undo(self):
        self.change("main-volume", "First", value=.8)
        self.change("vol", "First", value=1.5)
        p = clip.load(self.a)
        self.assertAlmostEqual(clip.vol(p, "First"), 1.2)
        self.assertAlmostEqual(clip.vol(p, "Second"), .64)
        self.assertEqual(p["decisions"]["Second"]["vol"], .8)
        self.change("main-volume", "Second", value=0)
        self.assertEqual(self.levels(), {"First": (0, False), "Second": (0, False)})
        self.change("undo", "Second")
        self.assertAlmostEqual(self.levels()["First"][0], 1.2)
        self.change("redo", "Second")
        self.assertEqual(self.levels()["First"][0], 0)
        for value in ("invalid", float("inf")):
            with self.assertRaises(ValueError):
                self.change("main-volume", "Second", value=value)

    def test_speech_preview_matches_export_and_reuses_sub_unity_gains(self):
        import speech_level
        p = clip.load(self.a)
        source = Path(p["source"])
        # An eight-second quiet/loud signal, with interrupted/reordered source time.
        subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","color=s=160x90:r=10:d=10",
                        "-f","lavfi","-i",r"aevalsrc=sin(2*PI*230*t)*if(lt(t\,5)\,.018\,.45):d=10:s=48000",
                        "-threads","1","-c:v","libx264","-c:a","aac",str(source)],check=True)
        p["duration"] = 10
        p["resolved"]["First"]["segments"] = [{"s":1,"e":5},{"s":6,"e":10}]
        clip.save(self.a,p)
        self.change("vol","First",value=1.5)
        self.change("main-volume","First",value=.8)
        self.change("level-speech","First",enabled=True)
        p = clip.load(self.a)
        parts = clip.eff_segs(p, "First")

        def audition(gain):
            info = speech_level.preview(p,"First",parts,gain)
            return p.dir/".cache"/"voice-preview"/(info["key"]+".m4a"), info["baked_gain"]

        def samples(path):
            pcm = subprocess.check_output(["ffmpeg","-v","error","-i",str(path),"-vn","-ac","1",
                                         "-ar","48000","-f","f32le","-"])
            return np.frombuffer(pcm,dtype="<f4")

        def rms(x):
            return float(np.sqrt(np.mean(x**2)))

        wet, boost = audition(clip.vol(p, "First"))
        self.assertAlmostEqual(boost,1.2)
        self.a.current = True
        self.a.clips = '["First"]'
        clip.cmd_export(self.a)
        actual = samples(Path(self.a.dest)/"First.mp4")
        preview = samples(wet)
        self.assertAlmostEqual(len(preview)/48000,8,delta=.04)
        for second in (1, 5):
            window = slice(second*48000,(second+1)*48000)
            self.assertAlmostEqual(rms(preview[window])/rms(actual[window]),1,delta=.03)
        def contrast(x,a,b):
            return 20*np.log10(rms(x[b*48000:(b+1)*48000])/rms(x[a*48000:(a+1)*48000]))
        self.assertGreater(contrast(samples(source),2,7),26)
        self.assertLess(abs(contrast(preview,1,5)),5)
        neutral, _ = audition(.8)
        self.assertEqual(audition(.4),(neutral,1))
        self.assertNotEqual(neutral,wet)
        self.change("main-volume","First",value=0)
        clip.cmd_export(self.a)
        self.assertEqual(rms(samples(Path(self.a.dest)/"First.mp4")),0)
