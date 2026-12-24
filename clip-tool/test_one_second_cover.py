import hashlib
import json
import copy
import subprocess
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image

import clip
import server
import short_covers


class OneSecondCoverTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ("APPDATA", "ED"):
            change = patch.object(clip, name, self.root/name)
            change.start()
            self.addCleanup(change.stop)

    def project(self, rate="30", gate="null"):
        video = self.root/"live.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",f"color=red:s=90x160:r={rate}:d=4",
                        "-f","lavfi","-i","sine=frequency=443:sample_rate=48000:duration=4",
                        "-vf",gate,"-fps_mode","vfr","-c:v","libx264","-threads","1","-c:a","aac",str(video)],check=True)
        a = Namespace(source=str(video),folder=str(self.root),out=str(self.root/"project"),dest=str(self.root/"exports"),
                      threads=1,nvenc=False,force=True,no_xml=True,current=True,clips="First",srt=None,copy=None)
        clip.cmd_new(a,register=False)
        p = clip.load(a)
        cuts = [[.4,1.0],[1.6,3.4]]
        record = {"title":"First","segments":[{"s":s,"e":e,"flags":[],"first":"start","last":"end"} for s,e in cuts],
                  "flags":[],"applied":[],"why":"","needs_call":[],"plan_exact":True,"plan_cuts":cuts}
        p.update(mode="vertical",source_master=True,live_frame="fit",resolved={k:dict(record,title=k) for k in ("First","Other","Locked","Missing")})
        captures=p.dir/"cover-captures"
        captures.mkdir(exist_ok=True)
        p["decisions"]={}
        for name,color in (("First","blue"),("Other","green"),("Locked","orange")):
            image=self.root/(name+".png")
            Image.new("RGB",(90,160),color).save(image)
            data=image.read_bytes()
            digest=hashlib.sha256(data).hexdigest()
            (captures/(digest+".png")).write_bytes(data)
            p["decisions"][name]={"cover":{"enabled":False,"capture":digest,"source_time":.4,
                                            "darkness":0,"layers":{"speaker":{"scale":160}}},"card":False}
        p["decisions"]["Locked"]["appearance_locked"]=True
        clip.save(a,p)
        return a,p

    def rendered(self,a):
        clip.cmd_export(a)
        path=Path(a.dest)/"First.mp4"
        def ff(*flags):
            return subprocess.check_output(["ffmpeg","-v","error","-i",str(path),*flags])
        frames=ff("-vf","scale=8:8","-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","-")
        frames=np.frombuffer(frames,np.uint8).reshape(-1,8,8,3)
        blue=(frames[:,:,:,2].astype(float)-frames[:,:,:,0]).mean(axis=(1,2))>30
        stamps=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
            "frame=pts_time","-of","json",str(path)]))["frames"]
        audio=ff("-vn","-f","s16le","-")
        return [float(row["pts_time"]) for row in stamps],set(np.flatnonzero(blue)),audio

    def check_render(self,rate,gate,opening):
        a,p=self.project(rate,gate)
        p["decisions"]["First"]["cover"]["enabled"]=opening
        clip.save(a,p)
        baseline,marks,audio=self.rendered(a)
        self.assertEqual(marks,{0,1,2} if opening else set())
        server.decide(a,{"action":"coversecond","clip":"First","value":True})
        stamps,edited,sound=self.rendered(a)
        self.assertEqual(stamps,baseline)
        self.assertEqual(audio,sound)
        index=max(i for i,t in enumerate(stamps) if t<=1)
        self.assertEqual(edited,marks|{index})
        self.assertFalse((Path(a.dest)/"Covers").exists())

    def test_standalone_poster_uses_current_masked_source(self):
        a,p=self.project()
        # The saved still is blue. The current recording is red with a white bar.
        video=Path(p["source"])
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
            "color=red:s=90x160:r=30:d=4,drawbox=x=43:y=100:w=4:h=32:color=white:t=fill",
            "-f","lavfi","-i","sine=d=4","-c:v","libx264","-threads","1","-c:a","aac",str(video)],check=True)
        p["export_cover"]=True
        row=p["decisions"]["First"]
        row["cover"]["layers"]={}
        row["blurs"]=[dict(x=0,y=.5,w=1,h=.5,s=100,space="canvas")]
        clip.save(a,p)
        poster=self.root/"cover.png"
        clip.save_export_cover(a,p,"First",video,poster,None)
        with Image.open(poster) as picture:
            r,g,b=picture.convert("RGB").getpixel((45,115))
            self.assertGreater(r,180)
            self.assertLess(g,145)
            self.assertLess(b,145)

    def test_cfr_with_opening(self):
        self.check_render("30","null",True)

    def test_fractional_second_only(self):
        self.check_render("30000/1001","null",False)

    def test_bulk_changes_only_timing(self):
        a,p=self.project()
        server.decide(a,{"action":"coversecond","clip":"First","value":True,"all":True})
        q=clip.load(a)
        for name in ("First","Other"):
            self.assertTrue(clip.one_second_cover(q,name))
            self.assertEqual(q["decisions"][name]["cover"],{**p["decisions"][name]["cover"],"at_one_second":True})
        self.assertFalse(clip.one_second_cover(q,"Locked"))
        self.assertFalse(short_covers.exists(q["decisions"]["Missing"]))
        self.assertFalse(clip.one_second_cover(q,"Missing"))
        self.assertFalse(clip.copy_ok(q,"First"))
        self.assertNotEqual(clip.clip_key(q,"First",False),clip.clip_key(p,"First",False))
        server.decide(a,{"action":"undo","clip":"First"})
        self.assertFalse(clip.one_second_cover(clip.load(a),"Other"))

    def test_forty_batch_items_keep_their_artwork_and_locks(self):
        import batch_edit
        a,seed=self.project()
        data=batch_edit.create()
        args=[]
        for i in range(40):
            project=copy.deepcopy(seed)
            out=batch_edit.directory(data["id"])/str(i)
            item=Namespace(out=str(out),folder=a.folder)
            project.dir=out
            project["batch"]=data["id"]
            project["resolved"]={batch_edit.CLIP:seed["resolved"]["First"]}
            project["decisions"]={batch_edit.CLIP:{"cover":{"enabled":False,"text":f"Cover {i}"},
                                                    "appearance_locked":i==1}}
            if i==2:project["mode"]="landscape"
            clip.save(item,project)
            data["items"].append({"source":project["source"],"out":str(out)})
            args.append(item)
        batch_edit.save(data)
        result=server.decide(args[0],{"action":"coversecond","clip":batch_edit.CLIP,"value":True,"all":True})
        self.assertEqual(result,{"clips":38,"locked":1,"short":0,"missing":0})
        for i,item in enumerate(args):
            project=clip.load(item)
            cover=project["decisions"][batch_edit.CLIP]["cover"]
            self.assertEqual(cover["text"],f"Cover {i}")
            self.assertFalse(cover["enabled"])
            self.assertEqual(clip.one_second_cover(project,batch_edit.CLIP),i not in (1,2))

    def test_short_clip_and_master_switch(self):
        a,p=self.project()
        server.decide(a,{"action":"coversecond","clip":"First","value":True})
        for enabled in (False,True):
            server.decide(a,{"action":"detailtoggle","clip":"First","feature":"cover","enabled":enabled})
            project=clip.load(a)
            self.assertEqual(clip.one_second_cover(project,"First"),enabled)
            self.assertFalse(clip.cover_enabled(project,"First"))
        project["resolved"]["First"]["segments"]=[{"s":0,"e":1}]
        self.assertFalse(clip.one_second_cover(project,"First"))

    def test_batch_vfr_clock(self):
        # Hold one source frame across 1 second to ensure frame number alone cannot identify it.
        a,p=self.project("30","select='not(between(n,26,34))'")
        p.update(batch="fixture")
        p["resolved"]["First"]["segments"]=[{"s":0,"e":3}]
        clip.save(a,p)
        baseline,marks,audio=self.rendered(a)
        self.assertFalse(marks)
        p["decisions"]["First"]["cover"]["at_one_second"]=True
        clip.save(a,p)
        stamps,markers,new_audio=self.rendered(a)
        self.assertEqual(stamps,baseline)
        self.assertEqual(audio,new_audio)
        target=max(i for i,t in enumerate(stamps) if t<=1)
        self.assertLess(stamps[target],.90)
        self.assertEqual(markers,{target})
