"""Local tests with invented timings and generated audio. No keys or online services."""
from argparse import Namespace
from pathlib import Path
import json
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

import numpy as np
import audio_review as ar
import audio_review_media as media


def idle(*args):
    pass


def row(**kw):
    return dict(dict(key="A",number=1,title="Example",flow=[(0,1.12,1.88)],included=True,scan=True,protected=""),**kw)


class Timing(unittest.TestCase):
    def test_long_drift_in_browser_check(self):
        import local_audio_analysis as audio
        w=[("old",790,792.5),("First",793.88,794),("Done.",831,831.54),("Next",834,835)]
        data=dict(seconds=840,gaps=[[792.6,793.1,-58,None],[833.2,833.6,-54,-2]])
        check=audio.Evidence(data,w,840)
        self.assertAlmostEqual(check.start(1),793.02)
        self.assertAlmostEqual(check.after(2)["out"],833.4)
        self.assertTrue(check.after(2)["realigned"])
        data["gaps"][-1][-1]=2.0
        self.assertIsNone(check.after(2))
        data["gaps"][-1][-1]=None
        w[-1]=("Next",832,833)
        self.assertIsNone(check.after(2))

    def test_cancel_cold_decode(self):
        import threading
        flag=threading.Event()
        flag.set()
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"quiet.wav"
            with wave.open(str(f),"wb") as wav:
                wav.setparams((1,2,16000,0,"NONE","uncompressed"))
                wav.writeframes(bytes(32000))
            with self.assertRaises(InterruptedError):
                ar.waveform.prepare(Path(tmp),dict(source=str(f)),flag)
            self.assertFalse(list(Path(tmp).rglob("*.bin")))

    def test_generated_phrase(self):
        # Optional fixture for FFmpeg builds that include the offline flite voice.
        filters=subprocess.check_output(["ffmpeg","-hide_banner","-filters"],stderr=subprocess.DEVNULL)
        if b" flite " not in filters:
            self.skipTest("Local ffmpeg lacks flite")
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"speech.wav"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                "flite=text='First describe the problem and then ask for a clear example.':voice=slt",
                "-af","adelay=700,apad=pad_dur=0.7","-ar","16000",str(path)],check=True)
            with wave.open(str(path)) as wav:
                x=np.frombuffer(wav.readframes(wav.getnframes()),dtype="<i2").astype(float)
            active=np.flatnonzero(np.abs(x)>300)
            start,end=active[0]/16000,active[-1]/16000
            before=[(0,round(start+.13,2),round(end-.13,2))]
            words=[("First",start,start+.38),("example.",end-.55,end)]
            data=ar.waveform.prepare(Path(tmp),dict(source=str(path)))[1]
            scanned=ar.scan([row(flow=before)],words,data,len(x)/16000,True,[],idle)["clips"][0]
            _,left,right=ar.proposed(scanned)[0]
            self.assertTrue(left<=start and right>=end,(left,start,end,right))
            self.assertTrue(before[0][1]>start and before[0][2]<end)

    def test_ends_both_clip_voice(self):
        data=bytes([0]*100+[160]*100+[0]*100)
        r=ar.scan([row()],[("Ready.",1,2)],data,3,True,[],idle)["clips"][0]
        self.assertEqual(r["moves"],2)
        self.assertEqual((r["flagged"],r["preview_flags"]),(2,0))
        self.assertEqual(ar.proposed(r),[[0,.89,2.17]])
        self.assertEqual(ar.proposed(r,[1]),[[0,1.12,2.17]])
        self.assertEqual(r["flow"],[(0,1.12,1.88)])

    def test_two_second_drift(self):
        levels=bytes([160]*340+[0]*60+[140]*20)
        r=ar.scan([row(flow=[(0,0,1.6)])],[("Done.",0,1.6),("Next",4,4.2)],levels,4.2,True,[],idle)
        self.assertEqual(r['clips'][0]['checks'][1]['suggested'],3.57)

    def test_does_not_take_next_word_or_finish_sentence(self):
        for word,after in [("Done.",2.04),("and",2.8)]:
            e=ar.Alignment([(word,1,2),("next",after,3)],[(2,2.7)],3)
            x=e.inspect(1.94,True,0,0,True)
            self.assertIsNone(x["suggested"])
            self.assertTrue(x["issues"])

    def test_ambiguous_and_silent(self):
        with self.assertRaisesRegex(ValueError,"No clear"):
            ar.quiet_intervals(bytes(500),5,idle)
        r=ar.scan([row()],[],bytes([160]*300),3,True,[],idle)["clips"][0]
        self.assertEqual((r["flagged"],r["moves"]),(2,0))

    def test_no_overlap(self):
        rows=[row(),row(key="B",scan=False,flow=[(0,2.05,3)])]
        r=ar.scan(rows,[("Ready.",1,2)],bytes([0]*100+[160]*100+[0]*100),3,True,[],idle)
        self.assertIsNone(r['clips'][0]['checks'][1]['suggested'])

    def test_length_guard(self):
        r=ar.scan([row(flow=[(0,0,59.97)])],[("Done.",0,60)],bytes([170]*6000+[0]*100),61,True,[],idle)
        self.assertFalse(r['clips'][0]['moves'])

    def test_join_uses_playback_order(self):
        flow=[(3,30,40),(0,1,3),(1,10,21)]
        self.assertEqual(media.sample(flow,42,"join",2),[(35,40),(1,3),(10,13)])
        self.assertEqual(media.sample(flow,42,"source",1),[(35,42)])
        self.assertEqual(media.sample(flow,42,"source",2),[(0,6)])
        self.assertEqual(media.sample(flow,42,"join",5),[(16,21)])

    def test_punctuation_and_pitch(self):
        e=ar.Alignment([("And",1,1.2),("there",1.4,2),("is",2.1,3)],[(0,1),(2,2.3)],3,[(2,2.3,-50,2.1)])
        self.assertIn("May need the preceding setup",e.inspect(.8,False,0,0,True)["issues"])
        self.assertIn("Pitch rises into the break",e.inspect(2.08,True,0,1,True)["issues"])


class Files(unittest.TestCase):
    def setUp(self):
        import clip,server
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.a=Namespace(out=str(root/"Shorts"),folder=str(root))
        self.addCleanup(patch.stopall)
        patch.object(clip,"APPDATA",root/"prefs").start()
        patch.object(clip,"ED",root/"logs").start()
        patch.object(server,"args_for",return_value=self.a).start()
        self.source=root/"test source.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=160x90:r=24:d=6",
            "-f","lavfi","-i","aevalsrc=0.2*sin(2*PI*440*t)*between(t\\,1\\,2)+0.2*sin(2*PI*880*t)*between(t\\,4\\,5):s=24000:d=6",
            "-c:a","aac","-c:v","libx264","-threads","1",str(self.source)],check=True)
        p=clip.Proj(duration=6,mode="vertical",source=str(self.source),rotation=0,
                    explicit_clip_effects=True,resolved={"A":{"title":"Two tones","segments":[dict(s=1.1,e=1.9),dict(s=4.1,e=4.9)]}},
                    decisions={"A":{"title":"Original","vol":.9,"cover":{"text":"Keep me"}}})
        p.dir=Path(self.a.out)
        (p.dir/".cache").mkdir(parents=True)
        (p.dir/".cache"/"words.json").write_text(json.dumps([["One.",1,2],["Two.",4,5]]))
        clip.save(self.a,p)
        self.p=p

    def job(self,action,**kw):
        import server
        def call(a,**data):return ar.request(server,dict(action=a,out=self.a.out,**data))
        ident=call(action,**kw)["id"]
        for _ in range(400):
            status=call("status",id=ident)
            if status["state"]!="running":
                self.assertEqual(status["state"],"ready",status)
                return status["result"]
            time.sleep(.025)
        self.fail("timeout")

    def test_scan_save_and_undo(self):
        import clip,server
        with patch.object(clip,"WhisperTranscriber",side_effect=AssertionError("unexpected transcription")):
            report=self.job("scan",scope="current",clip="A")["report"]
        self.assertEqual(report["clips"][0]["moves"],4)
        edit=dict(clip="A",review=report["id"],edges=[0,1,2,3],action="audio-review")
        server.decide(self.a,edit)
        p=clip.load(self.a)
        self.assertEqual(clip.eff_segs(p,"A"),[(.89,2.17),(3.89,5.17)])
        self.assertEqual(p["decisions"]["A"]["cover"]["text"],"Keep me")
        with self.assertRaisesRegex(ValueError,"Scan again"):server.decide(self.a,edit)
        server.decide(self.a,dict(clip="A",action="undo"))
        self.assertEqual(clip.eff_segs(clip.load(self.a),"A"),[(1.1,1.9),(4.1,4.9)])

    def test_protected(self):
        for option in (dict(approved=True),dict(approved=False),dict(include=False),dict(locked=True),dict(appearance_locked=True)):
            self.p["decisions"]["A"]=option
            with self.assertRaisesRegex(ValueError,"protected"):ar.stage(self.p,row(),[1])

    def test_preview_and_export(self):
        r=self.job("scan",scope="selected",clip="A")["report"]
        def play(kind,proposed=False):
            m=self.job("preview",kind=kind,clip="A",review=r["id"],proposed=proposed,index=1)
            return self.p.dir/".cache"/"audio-review"/m["file"]
        for kind in ["full","join","source"]:
            with wave.open(str(play(kind)),"rb") as f:
                self.assertAlmostEqual(f.getnframes()/f.getframerate(),6 if kind=="source" else 1.6,places=4)
        with wave.open(str(play("full",True)),"rb") as f:
            self.assertAlmostEqual(f.getnframes()/f.getframerate(),2.56,places=3)
        with wave.open(str(play("join",True)),"rb") as f:
            self.assertAlmostEqual(f.getnframes()/f.getframerate(),1.87,places=3)
        p=play("video")
        m=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(p)]))
        self.assertEqual([s["codec_name"] for s in m["streams"]],["h264","aac"])
        for s in m["streams"]:self.assertAlmostEqual(float(s["duration"]),1.6,delta=.045)
        buf=subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-ac","1","-ar","24000","-f","f32le","-"])
        samples=np.frombuffer(buf,dtype="<f4")
        def freq(a):return np.argmax(abs(np.fft.rfft(samples[a:a+12000])))*2
        self.assertEqual([freq(2400),freq(21600)],[440,880])
        with patch.object(media,"run",side_effect=AssertionError("unexpected render")):self.assertEqual(play("video"),p)

    def test_missing_or_traversal(self):
        with self.assertRaises(ValueError):ar.media_path(None,dict(file="../project.json"))
        with self.assertRaises(ValueError):ar.media_path(None,dict(file="x"*32+".mp4"))
