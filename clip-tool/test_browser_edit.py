"""Regression coverage using invented words and the three audited source clocks."""
from argparse import Namespace
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import numpy as np

import clip
import browser_edit as be
import local_audio_analysis as audio
import server


class TestEditing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root/"Shorts"
        self.a = Namespace(folder=tmp.name,out=str(self.out))
        self.addCleanup(patch.stopall)
        patch.object(server,"args_for",return_value=self.a).start()
        patch.object(clip,"APPDATA",self.root/"prefs").start()
        patch.object(be.instructions,"database",return_value=self.root/"instructions.sqlite").start()
        source = self.root/"example.mp4"
        source.write_bytes(b"test")
        p = clip.Proj(source=str(source),mode="vertical",rotation=0,duration=900,
                      explicit_clip_effects=True,resolved={},decisions={},srt=None)
        p.dir = self.out
        cache = self.out/".cache"
        cache.mkdir(parents=True)
        self.words,self.gaps,self.rows = [],[],[]
        self.ranges = [
            [(186.9,193.2),(389.4,412.8),(701,722.2)],
            [(657.2,668.8),(670.7,690),(844.8,860.1)],
            [(760.6,787.8),(796.8,800.2),(813.9,833.8)]]
        titles = ["You Need Buyers and Sellers","Use Ads to Find What Sells","Book Jobs for Local Cleaners"]
        endings = ["niche.","competitors.","qualify."]
        for i,segments in enumerate(self.ranges):
            c = str(i+1)
            p["resolved"][c] = {"title":"Original "+c,"segments":[{"s":s,"e":e-.2} for s,e in segments]}
            p["decisions"][c] = {"vol":.7,"caption":{"enabled":True}}
            self.rows.append(dict(number=i+1,title=titles[i],ranges=[],payoff="The first practical step."))
        p["decisions"]["1"]["cover"]={"manual_frame":True,"snapshot":"manual","text":"My Custom Cover"}
        for s,e,i,k in sorted((s,e,i,k) for i,v in enumerate(self.ranges) for k,(s,e) in enumerate(v)):
            num=len(self.words)
            self.words.extend([["Keep",s+.08,s+.3],["customers",s+.3,e-.6],
                               [endings[i] if k==2 else "here.",e-.6,e-.2],["Next",e+.23,e+.5]])
            self.rows[i]["ranges"].append([num,num+2])
            self.gaps.extend([[s-.18,s+.08,-60,None],[e-.2,e+.2,-49,-2.5]])
        self.gaps.sort()
        self.save_words()
        audio.location(p).write_text(json.dumps(dict(source=audio.stamp(p),gaps=self.gaps,seconds=900)))
        (self.out/"plan.json").write_text('{"clips":{}}')
        clip.save(self.a,p)
        self.session = str(uuid.uuid4())

    def save_words(self):
        (self.out/".cache"/"words.json").write_text(json.dumps(self.words))
        clip.WORDS.clear()

    def do(self,action,**kw):
        return be.request(server,dict(out=self.a.out,action=action,session=self.session,**kw))

    def proposal(self,scope=None):
        scope = scope or [1,2,3]
        read = self.do("read",scope=scope)
        return dict(scope=scope,revision=read["revision"],rows=[self.rows[n-1] for n in scope])

    def commit(self,scope):
        b=self.proposal(scope)
        check=self.do("check",**b)
        self.do("apply",**b,check=check["check"])
        return check

    def workspace(self):
        base=self.root/"AI files"
        base.mkdir(exist_ok=True)
        self.do("workspace-choose",_picked=str(base))
        return Path(self.do("workspace-connect",base=str(base.resolve()))["path"])

    def test_workspace_opt_in_and_isolation(self):
        self.assertFalse(self.do("workspace-sync")["connected"])
        original=(self.out/"project.json").read_bytes()
        ws=self.workspace()
        self.assertEqual((ws/"Generated/plan.json").read_bytes(),(self.out/"plan.json").read_bytes())
        self.assertEqual(json.loads((ws/"Generated/words.json").read_bytes())[0]["id"],0)
        self.assertTrue((ws/"Generated/audio-analysis.json").exists())
        self.assertEqual(original,(self.out/"project.json").read_bytes())
        shared=ws/"Shared/notes.md"
        shared.write_text("reserved for A")
        p=clip.load(self.a)
        other=self.root/"other.mp4";other.write_bytes(b"other");p["source"]=str(other)
        clip.save(self.a,p)
        self.assertFalse(self.do("workspace-sync")["connected"])
        ws2=self.workspace()
        self.assertNotEqual(ws,ws2)
        with self.assertRaises(ValueError):self.do("workspace-read",file="Shared/notes.md")
        self.assertEqual(shared.read_text(),"reserved for A")

    def test_workspace_allowlist(self):
        ws=self.workspace()
        folder=ws/"Shared"
        for name in [".env","credentials.json","a.cmd","notes.json","api-key.txt"]:
            (folder/name).write_text("[]")
        (folder/"sub").mkdir()
        (folder/"sub"/"nested.txt").write_text("private")
        names=[r["name"] for r in self.do("workspace-sync")["files"] if r["name"].startswith("Shared/")]
        self.assertEqual(names,["Shared/notes.json"])
        for name in ["../project.json","Shared/../Generated/plan.json","Shared/sub/nested.txt","Shared/api-key.txt",str(self.out/"project.json")]:
            with self.assertRaises(ValueError):self.do("workspace-read",file=name)
        with self.assertRaises(ValueError):self.do("workspace-import",file="Shared/notes.json")
        self.do("workspace-disconnect")
        self.assertFalse(self.do("workspace-read",file="Shared/notes.json")["connected"])
        self.assertTrue((folder/"notes.json").exists())

    def test_workspace_links_and_moved_folders(self):
        ws=self.workspace()
        try:(ws/"Shared/jump.txt").symlink_to(self.out/"project.json")
        except OSError:self.skipTest("Symbolic links unavailable")
        with self.assertRaises(ValueError):self.do("workspace-read",file="Shared/jump.txt")
        (ws/"Generated").rename(ws/"old")
        (ws/"Generated").symlink_to(self.out,target_is_directory=True)
        self.assertTrue(self.do("workspace-sync")["missing"])
        self.assertFalse((self.out/"instructions.md").exists())

    def test_workspace_no_implicit_jobs(self):
        (self.out/".cache"/"words.json").unlink()
        audio.location(clip.load(self.a)).unlink()
        clip.WORDS.clear()
        ws=self.workspace()
        self.assertFalse((ws/"Generated/words.json").exists())
        self.assertFalse((ws/"Generated/audio-analysis.json").exists())
        self.assertFalse(self.do("workspace-sync")["info"]["transcript"])
        self.assertFalse((self.out/".cache"/"words.json").exists())

    def test_workspace_proposals_and_refresh(self):
        ws=self.workspace()
        b=self.proposal([1])
        original=(self.out/"project.json").read_bytes()
        check=self.do("check",**b)
        file=next((ws/"Proposals").glob("*.json"))
        proposal=self.do("workspace-import",file="Proposals/"+file.name)
        self.assertEqual(proposal["rows"],b["rows"])
        self.assertEqual(proposal["revision"],b["revision"])
        self.assertEqual(original,(self.out/"project.json").read_bytes())
        self.do("apply",check=check["check"],**b)
        self.do("workspace-auto")
        self.assertEqual(json.loads((ws/"Generated/decisions.json").read_bytes())["clips"][0]["title"],self.rows[0]["title"])
        self.do("undo")
        self.do("workspace-auto")
        self.assertNotEqual(json.loads((ws/"Generated/decisions.json").read_bytes())["clips"][0]["title"],self.rows[0]["title"])

    def test_workspace_image_and_text(self):
        from PIL import Image
        ws=self.workspace()
        Image.new("RGB",(120,180),"navy").save(ws/"Shared/example.webp")
        self.assertTrue(self.do("workspace-read",file="Shared/example.webp")["image"].startswith("iVBOR"))
        (ws/"Shared/test.md").write_text("A"*12500+"End")
        self.assertEqual(self.do("workspace-read",file="Shared/test.md",find="end")["text"],"End")
        self.assertEqual(self.do("workspace-read",file="Shared/test.md",offset=12000)["total"],12503)

    def test_three_audits_and_single_session_undo(self):
        before=clip.load(self.a)
        self.commit([1,2])
        self.commit([3])
        saved=clip.load(self.a)
        for i,row in enumerate(self.rows):
            c=str(i+1)
            self.assertEqual(clip.raw_name(saved,c),row["title"])
            self.assertEqual(clip.eff_segs(saved,c),self.ranges[i])
            self.assertEqual(saved["decisions"][c]["caption"],{"enabled":True})
        self.assertEqual(saved["decisions"]["1"]["cover"],before["decisions"]["1"]["cover"])
        self.assertEqual((self.out/"plan.json").read_text(),'{"clips":{}}')
        self.do("undo")
        self.assertEqual(clip.load(self.a),before)

    def test_no_implicit_preparation_and_no_words(self):
        (self.out/".cache"/"words.json").unlink()
        (self.out/".cache"/"browser-audio.json").unlink()
        with patch.object(subprocess,"Popen",side_effect=AssertionError("launched worker")):
            self.assertEqual(self.do("status")["audio"]["state"],"missing")
            with self.assertRaisesRegex(ValueError,"Ask the user"):
                self.do("read",scope=[1])

    def test_guide_and_custom_style(self):
        g=self.do("guide")
        t=g["text"].replace("## Titles","## Style · Weekly news\nNews rules\n\n## Titles")
        self.do("save-guide",text=t,revision=g["revision"])
        with self.assertRaisesRegex(ValueError,"another window"):
            self.do("save-guide",text=t,revision=g["revision"])
        self.assertIn("Weekly news",self.do("read",scope=[1])["styles"])
        self.assertIn("News rules",be.instructions.director())
        self.assertNotIn("Audit 01",be.instructions.director())
        self.assertEqual(be.suggestion("How do I use Grok Bot with Grok Bot?"),"Tool Deep Dive")
        self.assertEqual(be.suggestion("AI Business Hot Seat"),"Q&A Shorts")
        self.assertEqual(be.suggestion("How AI affects your job"),"AI Masterclass")

    def test_scope_locked_and_excluded(self):
        p=clip.load(self.a)
        p["decisions"]["1"]["appearance_locked"]=True
        p["decisions"]["2"]["include"]=False
        clip.save(self.a,p)
        for n in (1,2):
            with self.assertRaisesRegex(ValueError,"locked or excluded"):
                self.do("check",**self.proposal([n]))
        b=self.proposal([3])
        b["rows"]=[self.rows[1]]
        with self.assertRaisesRegex(ValueError,"selected clip"):
            self.do("check",**b)

    def test_changed_title_after_check_and_manual_edit_after_commit(self):
        b=self.proposal([1])
        check=self.do("check",**b)["check"]
        b["rows"][0]["title"]="A New Name"
        with self.assertRaisesRegex(ValueError,"Check this exact group"):
            self.do("apply",check=check,**b)
        self.commit([1])
        with self.assertRaisesRegex(ValueError,"changed"):
            self.do("check",**b)
        p=clip.load(self.a)
        p["decisions"]["2"]["vol"]=.9
        clip.save(self.a,p)
        with self.assertRaisesRegex(ValueError,"Another edit"):
            self.do("undo")
        self.assertEqual(clip.load(self.a)["decisions"]["2"]["vol"],.9)

    def test_rejects_no_gap_dangling_word_and_bad_ids(self):
        row=self.rows[0]
        old=row["ranges"][-1][1]
        for index,reason in [(old-1,"measured pause"),(99999,"word IDs")]:
            row["ranges"][-1][1]=index
            with self.assertRaisesRegex(ValueError,reason):
                self.do("check",**self.proposal([1]))
        row["ranges"][-1][1]=old
        self.words[old][0]="and"
        self.save_words()
        with self.assertRaisesRegex(ValueError,"unfinished"):
            self.do("check",**self.proposal([1]))

    def test_duration_and_overlap(self):
        r=self.rows[0]
        full=list(r["ranges"])
        for ranges,reason in [(full[:1],"15"),(full+[full[0]],"Overlapping"),
                              (full+[self.rows[1]["ranges"][0]],"60")]:
            r["ranges"]=ranges
            with self.assertRaisesRegex(ValueError,reason):
                self.do("check",**self.proposal([1]))
        r["ranges"]=self.rows[1]["ranges"]
        with self.assertRaisesRegex(ValueError,"repeats"):
            self.do("check",**self.proposal([1]))

    def test_word_search_and_cache_identity(self):
        b=self.proposal([1])
        results=self.do("search",query="customers",revision=b["revision"])["results"]
        self.assertEqual(len(results.splitlines()),9)
        Path(clip.load(self.a)["source"]).write_bytes(b"changed")
        self.assertEqual(self.do("status")["audio"]["state"],"missing")

    def test_real_alignment_and_cache_without_transcription(self):
        p=clip.load(self.a)
        movie=self.root/"delayed.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=64x96:r=10:d=4",
                        "-itsoffset","1","-f","lavfi","-i","sine=frequency=220:duration=2",
                        "-threads","1","-c:v","libx264","-c:a","aac",str(movie)],check=True)
        p["source"]=str(movie)
        p["audio"]=str(self.root/"example.mp4")
        clip.save(self.a,p)
        (p.dir/".cache"/"words.json").unlink()
        with patch.object(clip,"WhisperTranscriber",side_effect=AssertionError("started ASR")):
            self.assertEqual(self.do("analyze")["audio"]["state"],"running")
            deadline=time.monotonic()+12
            while time.monotonic()<deadline and self.do("status")["audio"]["state"]=="running":
                time.sleep(.04)
            self.assertEqual(self.do("status")["audio"]["state"],"ready")
            self.assertAlmostEqual(audio.result(p)["gaps"][0][1],1,delta=.10)
            with patch.object(subprocess,"Popen",side_effect=AssertionError("extra decode")):
                self.assertEqual(self.do("analyze")["audio"]["state"],"ready")

    def test_rising_pitch_is_evidence_only(self):
        sr=clip.SR
        samples=.1*np.sin(2*np.pi*np.cumsum(np.linspace(100,220,sr))/sr)
        data=audio.measure(np.r_[samples,np.zeros(sr)],(160,bytes([160]*100+[20]*100)),lambda _:None)
        gap=audio.Evidence(data,[["Done",0,1]],2).after(0)
        self.assertTrue(gap["rising"])
        self.assertTrue(1<gap["out"]<2)

class CoverWorkflow(unittest.TestCase):
    def setUp(self):
        import browser_covers as jobs
        TestEditing.setUp(self)
        self.strip=patch("smart_cover.shortlist",return_value=([],[])).start()
        self.addCleanup(jobs._jobs.join)
    save_words=TestEditing.save_words
    do=TestEditing.do
    proposal=TestEditing.proposal
    commit=TestEditing.commit

    def test_off_and_manual(self):
        self.assertFalse(self.do("cover-setting")["enabled"])
        self.commit([1,2])
        self.assertEqual([r["state"] for r in self.do("final-checks")["rows"]],["review","review"])
        self.do("save-cover-setting",enabled=True)
        self.assertTrue(self.do("cover-setting")["enabled"])
        self.commit([1])
        row=self.do("final-checks")["rows"][0]
        self.assertTrue(row["manual"])
        with self.assertRaises(ValueError):
            self.do("final-check",number=1,choice="retry",token=row["token"])
        self.do("final-check",number=1,choice="title",title="Help Buyers Find Sellers",token=row["token"])
        self.assertEqual(clip.load(self.a)["decisions"]["1"]["cover"]["text"],"My Custom Cover")

    def test_worker_preserves_pending_proof_and_undo(self):
        from threading import Event
        import browser_covers as jobs
        ready,go=Event(),Event()
        before=clip.load(self.a)
        self.do("save-cover-setting",enabled=True)
        def generate(a,p,c,exclude,eye_report,**kwargs):
            ready.set()
            go.wait(5)
            eye_report.update(eyes="open",blinks=1)
            return {"snapshot":"a"*64,"manual_frame":True,"source_time":42}
        with patch("smart_cover.generate",side_effect=generate):
            self.commit([2])
            self.assertTrue(ready.wait(3))
            pending=self.proposal([1])
            proof=self.do("check",**pending)["check"]
            go.set()
            jobs._jobs.join()
            self.do("apply",**pending,check=proof)
            row=self.do("final-checks")["rows"][0]
            self.assertEqual(row["state"],"review")
            self.assertTrue(row["has"] and not row["manual"])
            self.do("final-check",choice="retry",number=2,token=row["token"])
            jobs._jobs.join()
            row=self.do("final-checks")["rows"][0]
            self.assertEqual(row["exclude"],[42])
            self.do("final-check",choice="title",number=2,title="Test Your Ads First",token=row["token"])
            row=self.do("final-checks")["rows"][0]
            self.assertEqual(row["headline"],"Test Your Ads First")
            self.do("final-check",choice="match",number=2,note="The answer is about testing ads.",token=row["token"])
            self.assertEqual(self.do("final-checks")["rows"][0]["state"],"matched")
        self.do("undo")
        self.assertEqual(clip.load(self.a),before)

    def test_late_picker_cannot_overwrite_manual_save(self):
        from threading import Event
        import browser_covers as jobs
        ready,go=Event(),Event()
        def generate(*args,**kw):
            ready.set()
            go.wait(5)
            return {"snapshot":"f"*64}
        self.do("save-cover-setting",enabled=True)
        with patch("smart_cover.generate",side_effect=generate):
            self.commit([2])
            self.assertTrue(ready.wait(3))
            with server.LOCK:
                p=clip.load(self.a)
                p["decisions"]["2"]["cover"]={"manual_frame":True,"text":"My edit"}
                clip.save(self.a,p)
            go.set()
            jobs._jobs.join()
        self.assertEqual(clip.load(self.a)["decisions"]["2"]["cover"]["text"],"My edit")

    def test_generated_cover_follows_trim_without_scanning(self):
        import smart_cover as sc
        p=clip.load(self.a)
        with patch.object(sc,"sample_many",side_effect=AssertionError("Unexpected automatic frame scan")), patch.object(sc,"auto_icons",return_value={}):
            cfg=sc.generate(self.a,p,"2")
            self.assertEqual(cfg["frame"],0)
            self.assertFalse(cfg["manual_frame"])
            p["decisions"]["2"]["cover"]={"manual_frame":True,"frame":2}
            self.assertEqual(sc.generate(self.a,p,"2")["frame"],2)


class CreateClips(unittest.TestCase):
    setUp=TestEditing.setUp
    save_words=TestEditing.save_words
    do=TestEditing.do

    def prepare(self):
        p=clip.load(self.a)
        for c in ("2","3"):
            del p["decisions"][c],p["resolved"][c]
        clip.save(self.a,p)
        r=self.do("discover")
        rows=[{k:v for k,v in row.items() if k!="number"} for row in self.rows[1:]]
        return r,dict(rows=rows,revision=r["revision"])

    def test_create_multi_and_undo(self):
        r,b=self.prepare()
        before=clip.load(self.a)
        self.assertTrue(r["gaps"])
        g=r["gaps"][0]
        self.assertIn("Next",self.do("gap-words",first=g["first"],last=g["last"],revision=b["revision"])["results"])
        proof=self.do("check-new",**b)["check"]
        self.assertEqual(clip.load(self.a),before)
        self.do("apply-new",check=proof,**b)
        saved=clip.load(self.a)
        self.assertEqual(saved["decisions"]["1"],before["decisions"]["1"])
        self.assertEqual(saved["resolved"]["1"],before["resolved"]["1"])
        for i,c in enumerate(list(saved["resolved"])[1:],1):
            self.assertEqual(clip.eff_segs(saved,c),self.ranges[i])
            self.assertEqual(clip.raw_name(saved,c),self.rows[i]["title"])
        self.assertEqual(len(self.do("final-checks")["rows"]),2)
        with self.assertRaises(ValueError):self.do("apply-new",check=proof,**b)
        self.do("undo")
        self.assertEqual(clip.load(self.a),before)

    def test_reject_duplicate_and_changes(self):
        r,b=self.prepare()
        proof=self.do("check-new",**b)["check"]
        b["rows"][0]["title"]="Changed"
        with self.assertRaises(ValueError):self.do("apply-new",check=proof,**b)
        b["rows"][0]["ranges"]=self.rows[0]["ranges"]
        with self.assertRaisesRegex(ValueError,"repeats"):self.do("check-new",**b)
        b["rows"][0]["number"]=1
        with self.assertRaises(ValueError):self.do("check-new",**b)

    def test_landscape(self):
        r,b=self.prepare()
        p=clip.load(self.a)
        p["mode"]="landscape"
        clip.save(self.a,p)
        b["revision"]=self.do("discover")["revision"]
        b["rows"]=[dict(title="Better Sales",ranges=[[0,len(self.words)-2]],payoff="Better sales")]
        proof=self.do("check-new",**b)["check"]
        self.do("apply-new",check=proof,**b)
        saved=clip.load(self.a)
        self.assertEqual(clip.raw_name(saved,list(saved["resolved"])[-1]),"Better Sales")
