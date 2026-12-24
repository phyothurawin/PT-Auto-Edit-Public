"""Regression checks for local sync analysis, signed audio moves and persistent queuing."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
import sync_analysis as analysis
import sync_bridge
import sync_media as media
import sync_queue as jobs


def ff(*args):
    return subprocess.check_output(["ffmpeg","-loglevel","error","-nostdin","-threads","1","-filter_threads","1",*map(str,args)])


class Timing(unittest.TestCase):
    def test_offset_direction_and_ambiguous_stop(self):
        rng=np.random.default_rng(27)
        raw=rng.random(160)
        shift=8
        v=analysis.band(raw)[:,None]
        for direction in (-1,1):
            result=analysis.measure((v,np.roll(v[:,0],direction*shift)),np.array([1.]))
            self.assertTrue(result["reliable"])
            self.assertEqual(result["lag"],direction*shift/analysis.FPS)
        def row(t,lag):
            return dict(t=t,lag=lag,reliable=True)
        checked=[row(12,.32),row(18,.32),row(24,0)]
        cut=analysis.decide((10,11),60,0,checked)
        self.assertEqual(cut["decision"],"review")
        self.assertLess(cut["end"],30)
        self.assertEqual(analysis.decide((10,11),60,0,checked[:2])["delay"],-.32)
        self.assertEqual(analysis.decide((10,11),60,None,[])["decision"],"review")
        self.assertEqual(analysis.decide((9,10),10,0,[])["start"],9)
        self.assertIsNone(analysis.baseline([row(0,.4),row(6,.4)]))

    def test_queue_lock_prevents_a_second_worker(self):
        with tempfile.TemporaryDirectory() as d:
            store=jobs.Queue(d)
            with jobs.lock_worker(store.directory):
                self.assertIsNone(jobs.lock_worker(store.directory))
            with jobs.lock_worker(store.directory):
                pass

    def test_export_activity_only_during_actual_exports(self):
        from types import SimpleNamespace as S
        ed=S(LOCK=threading.Lock(),JOBS={"file":{"export":{"state":"done"}}})
        batch=S(LOCK=threading.Lock(),RUNNING={("a","words_job")})
        app=S(editor=ed,batch_edit=batch,EXPORTS={"scheduled":{"timer":object()}})
        self.assertFalse(sync_bridge.export_active(app))
        batch.RUNNING.add(("b","export"))
        self.assertTrue(sync_bridge.export_active(app))
        batch.RUNNING.clear()
        ed.JOBS["file"]["export"]["state"]="running"
        self.assertTrue(sync_bridge.export_active(app))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class Files(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.store=jobs.Queue(self.root/"app")
        self.src=self.root/"Recording.mkv"
        self.clean=self.root/"Moving.mkv"
        sub=self.root/"text.srt"
        sub.write_text("1\n00:00:00,500 --> 00:00:02,500\nOriginal subtitle\n")
        meta=self.root/"meta.txt"
        meta.write_text(";FFMETADATA1\ntitle=Replay\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=3000\ntitle=Opening\n")
        ff("-f","lavfi","-i","testsrc2=s=120x88:r=20:d=7","-f","lavfi","-i","sine=f=381:duration=7:sample_rate=16000",
           "-f","lavfi","-i","sine=f=917:duration=7:sample_rate=16000","-i",sub,"-i",meta,
           "-map","0:v","-map","1:a","-map","2:a","-map","3:s","-map_metadata","4","-map_chapters","4",
           "-vf","select='not(eq(mod(n,7),3))'","-fps_mode","vfr",
           "-c:v","libx264","-threads","1","-c:a","pcm_s16le","-c:s","srt","-metadata:s:a:1","language=eng",
           "-disposition:a:0","0","-disposition:a:1","default",self.clean)
        ff("-i",self.clean,"-filter_complex_threads","1","-filter_complex",
           "[0:v]fps=20,split[a][b];[a][b]freezeframes=first=36:last=60:replace=36[v]",
           "-map","[v]","-map","0:a","-c:v","libx264","-threads","1","-c:a","copy",self.src)

    def test_stream_copy_and_lossless_signed_audio(self):
        out=self.root/"fixed.mkv"
        info=media.media(self.clean)
        a=info["audio"]
        self.assertEqual(a["index"],2)
        rows=[dict(start=1,end=3,delay=.223),dict(start=4,end=6,delay=-.127)]
        media.write_copy(self.clean,info,rows,out,self.root)
        def packets(p,mapping):
            return ff("-i",p,"-map",mapping,"-c","copy","-f","streamhash","-hash","sha256","-")
        for stream in ("0:v:0","0:s:0"):
            self.assertEqual(packets(self.clean,stream),packets(out,stream))
        self.assertEqual(packets(self.clean,"0:a:0"),packets(out,"0:a:1"))
        def pcm(p,track):
            return np.frombuffer(ff("-i",p,"-map",track,"-f","s16le","-"),dtype="<i2")
        before,after=pcm(self.clean,"0:a:1"),pcm(out,"0:a:0")
        expected=before.copy()
        for row in rows:
            l,r,d=(round(16000*row[k]) for k in ("start","end","delay"))
            if d>0:
                expected[l+d:r]=before[l:r-d]
                expected[l:l+d]=0
            else:
                expected[l:r+d]=before[l-d:r]
                expected[r+d:r]=0
        np.testing.assert_array_equal(expected,after)
        desc=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_chapters","-show_streams","-of","json",out]))
        self.assertEqual(desc["chapters"][0]["tags"]["title"],"Opening")
        self.assertEqual(desc["streams"][1]["tags"]["language"],"eng")
        self.assertTrue(desc["streams"][1]["disposition"]["default"])

    def test_nonzero_container_start_and_late_audio(self):
        path=self.root/"late.mkv"
        ff("-f","lavfi","-i","testsrc2=s=64x80:r=20:d=5","-itsoffset","0.75",
           "-f","lavfi","-i","sine=f=330:sample_rate=16000:d=3","-c:v","libx264","-threads","1",
           "-c:a","pcm_s16le","-output_ts_offset","2",path)
        info=media.media(path)
        self.assertAlmostEqual(info["origin"],2.,delta=.06)
        self.assertAlmostEqual(info["duration"],5.,delta=.06)
        out=self.root/"late-fixed.mkv"
        media.write_copy(path,info,[dict(start=2,end=3,delay=.2)],out,self.root)
        pcm=np.frombuffer(ff("-i",out,"-map","0:a:0","-f","s16le","-"),dtype="<i2")
        first=np.flatnonzero(abs(pcm)>50)[0]/16000
        self.assertAlmostEqual(first,.75,delta=.005)
        self.assertTrue(np.all(pcm[2*16000:round(2.2*16000)]==0))
        self.assertAlmostEqual(media.media(out)["duration"],5.,delta=.06)

    def test_scan_review_continue_publish_and_restart(self):
        h=hashlib.sha256(self.src.read_bytes()).digest()
        key,clean=self.store.add([self.src,self.clean])
        self.assertEqual(self.store.add([self.src]),[key])
        self.assertIsNone(self.store.next())
        batch = self.store.start_scan()
        with patch.object(jobs,"exporting",return_value=False):
            jobs.worker(self.store)
        record=self.store.get(key)
        e=json.loads(record["events"])[0]
        self.assertEqual(record["state"],"scanned")
        self.assertAlmostEqual(e["freeze"],1.8,delta=.11)
        self.assertAlmostEqual(e["resume"],3.05,delta=.11)
        self.assertEqual(self.store.get(clean)["state"],"clean")
        self.assertFalse((self.root/"Sync Fixed").exists())
        self.assertEqual(self.store.render_batch(batch),0)
        with self.assertRaises(ValueError):
            self.store.review(key,0,"fix",3,2,.2)
        self.store.review(key,0,"fix",3.1,6.1,.2)
        self.assertEqual(self.store.render_batch(batch),1)
        reserved=jobs.next_target(self.src)
        reserved.write_bytes(b"existing export")
        reopened=jobs.Queue(self.store.directory)
        jobs.worker(reopened)
        row=reopened.get(key)
        self.assertEqual(row["state"],"done",row["message"])
        self.assertNotEqual(Path(row["target"]),reserved)
        self.assertEqual(reserved.read_bytes(),b"existing export")
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).digest(),h)
        count=len(list(reserved.parent.iterdir()))
        # Simulate a power loss between publication and marking the job finished.
        reopened.update(key,state="writing")
        jobs.worker(reopened)
        self.assertEqual(reopened.get(key)["state"],"done")
        self.assertEqual(len(list(reserved.parent.iterdir())),count)

    def test_batch_renders_only_verified_ranges_and_revisions_keep_the_previous_file(self):
        key,=self.store.add([self.src])
        batch=self.store.start_scan()
        info=media.media(self.src)
        fix=dict(freeze=1,resume=2,start=2,end=4,decision="fix",delay=-.2)
        unsure=dict(freeze=4,resume=5,start=5,end=6.5,decision="review",delay=0)
        self.store.update(key,info=json.dumps(info),freezes="[[1,2],[4,5]]",events=json.dumps([fix,unsure]),state="scanned")
        self.assertEqual(self.store.render_batch(batch),1)
        jobs.worker(self.store)
        row=self.store.get(key)
        self.assertEqual(row["state"],"done",row["message"])
        self.assertIn("uncertain",row["message"])
        first=Path(row["target"])
        stream=f"0:{info['audio']['index']}"
        before=ff("-i",self.src,"-map",stream,"-f","s16le","-")
        after=ff("-i",first,"-map","0:a:0","-f","s16le","-")
        self.assertNotEqual(before,after)
        boundary=round(4*int(info["audio"]["sample_rate"]))*2
        self.assertEqual(before[boundary:], after[boundary:])
        self.store.review(key,1,"keep",5,6.5,0)
        self.assertEqual(self.store.get(key)["state"],"done")
        self.assertEqual(first,Path(self.store.get(key)["target"]))
        self.store.review(key,1,"fix",5,6.5,.1)
        self.assertEqual(self.store.render_batch(batch),1)
        jobs.worker(self.store)
        second=Path(self.store.get(key)["target"])
        self.assertTrue(first.is_file() and second.is_file() and first!=second)
        new=self.store.stage_again(key)
        self.assertEqual(self.store.stage_again(key),new)
        self.assertIsNone(self.store.next())
        self.assertEqual(self.store.get(new)["state"],"added")
        self.assertEqual(self.store.get(key)["state"],"done")

    def test_cancel_during_export_pause(self):
        key,=self.store.add([self.src])
        self.store.start_scan()
        self.store.update(key,state="scanning")
        gate=jobs.Gate(self.store,key,export_check=lambda:True)
        errors=[]
        def blocked():
            try:
                gate()
            except media.Cancelled:
                errors.append("cancelled")
        t=threading.Thread(target=blocked)
        t.start()
        for _ in range(100):
            if self.store.get(key)["hold"]:
                break
            time.sleep(.02)
        self.assertIn("export",self.store.get(key)["hold"])
        self.store.cancel(key)
        t.join(3)
        self.assertEqual(errors,["cancelled"])
        self.store.recover()
        self.assertEqual(self.store.get(key)["state"],"cancelled")
        self.store.retry(key)
        self.assertEqual(self.store.get(key)["state"],"queued")


if __name__=="__main__":
    unittest.main()
