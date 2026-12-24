import copy
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import editor
import server
import storyboard as sb
import storyboard_providers as providers
import storyboard_web as web


class StoryboardTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for obj,key,val in [(sb,"ROOT",self.root/"library"),(editor,"SETTINGS",self.root/"editor.json"),
                            (editor,"CACHE",self.root/"cache"),(editor,"PICK_FILE",self.root/"templates.json")]:
            self.enterContext(patch.object(obj,key,val))
        self.source=self.root/"demo.mp4"
        subprocess.run(["ffmpeg","-loglevel","error","-f","lavfi","-i","color=c=blue:s=160x90:r=8",
            "-f","lavfi","-i","sine=frequency=260:duration=2","-t","2","-c:v","libx264","-threads","1",
            "-c:a","aac",str(self.source)],check=True)
        self.d=Path(editor.open_video(str(self.source)))
        self.srt="1\n00:00:00,000 --> 00:00:01,000\nOpen your inbox.\n\n2\n00:00:01,000 --> 00:00:02,000\nReview the message."
        self.action("srt",srt=self.srt)

    def action(self,action,**kwargs):
        return web.post(action,dict(proj=str(self.d),revision=sb.board(self.d)["revision"],**kwargs),editor)

    def context(self):
        return sb.state(self.d,editor)

    def test_scene_review_uses_shot_offset_and_revises_only_target(self):
        from PIL import Image
        import scene_review
        media=self.root/"inbox.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x90:r=8:d=2",
                        "-f","lavfi","-i","color=red:s=160x90:r=8:d=2","-filter_complex",
                        "[0:v][1:v]concat=n=2:v=1:a=0[v]","-map","[v]","-c:v","libx264","-threads","1",str(media)],check=True)
        self.action("asset",path=str(media))
        ctx=self.context()
        scene=dict(sb.blank("s1"),visual="asset",asset=ctx["assets"][0]["id"],offset=2.)
        other=dict(sb.blank("s2"),visual="source",approved=True,locked=True)
        self.action("save",plan={**sb.signature(ctx),"scenes":[scene,other]})
        def frame(s):
            return Image.open(io.BytesIO(scene_review.frame(self.d,{"scene":s,"timing":ctx["timing"]},editor)))
        red=frame(scene).getpixel((80,45));blue=frame(dict(scene,offset=0)).getpixel((80,45))
        self.assertGreater(red[0]-red[2],180)
        self.assertGreater(blue[2]-blue[0],180)
        self.assertGreater(frame(other).getpixel((80,45))[2],180)
        self.action("preview")
        pixels=subprocess.check_output(["ffmpeg","-v","error","-ss","0.5","-i",str(self.d/"Storyboard"/"rough-cut.mp4"),
                                       "-frames:v","1","-vf","scale=1:1","-threads","1","-f","rawvideo","-pix_fmt","rgb24","-"])
        self.assertLess(abs(red[0]-pixels[0]),8)
        body={"proj":str(self.d),"revision":sb.board(self.d)["revision"],"scene":"s1","intent":"new","feedback":""}
        with zipfile.ZipFile(io.BytesIO(web.review_packet(body,editor))) as packet:
            info=json.loads(packet.read("context.json"))
            self.assertIn(b"Only return scene s1",packet.read("editor-prompt.txt"))
            self.assertGreater(Image.open(io.BytesIO(packet.read("current-frame.jpg"))).getpixel((80,45))[0],180)
            self.assertEqual([b["id"] for b in info["beats"]],["s1"])
        manual={**sb.signature(ctx),"scene_review":info["scene_review"],"scenes":[scene]}
        with self.assertRaisesRegex(ValueError,"repeated"):
            self.action("import",plan=manual)
        manual["scenes"]=[dict(scene,offset=0)]
        self.action("import",plan=manual)
        with self.assertRaisesRegex(ValueError,"changed"):
            self.action("import",plan=manual)
        with patch.object(providers,"draft",return_value={**sb.signature(ctx),"scenes":[dict(scene,direction="Hold the red result.")]}):
            self.action("draft",scene="s1",intent="revise",feedback="Show the result")
        current=sb.board(self.d)["scenes"]
        self.assertEqual(current[1],other)
        self.assertFalse(current[0]["approved"])
        self.assertEqual(current[0]["direction"],"Hold the red result.")
        with self.assertRaisesRegex(ValueError,"Unlock"):
            self.action("draft",scene="s2",intent="new")

    def test_http_packet_manual_build_render_reuse_and_protect_edits(self):
        h=server.ThreadingHTTPServer(("127.0.0.1",0),server.H)
        self.addCleanup(h.server_close)
        threading.Thread(target=h.serve_forever,daemon=True).start()
        self.addCleanup(h.shutdown)
        from PIL import Image
        im=self.root/"result.png"
        Image.new("RGB",(160,90),"yellow").save(im)
        self.action("asset",path=str(im),note="Inbox result")
        self.action("asset",path=str(im))
        im.unlink()
        ctx=self.context()
        self.assertEqual(len(ctx["assets"]),1)
        route=f"http://127.0.0.1:{h.server_port}/api/ed/storyboard/"
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(route+"packet?"+urllib.parse.urlencode({"proj":str(self.d)})) as resp:
            with zipfile.ZipFile(io.BytesIO(resp.read())) as z:
                fields=json.loads(z.read("context.json"))
                self.assertEqual(fields["timing"],ctx["timing"])
                self.assertIn("Open your inbox.",z.read("narration.srt").decode())
                self.assertTrue(any(n.startswith("shots/") for n in z.namelist()))
        scenes=[dict(sb.blank("s1"),visual="asset",asset=ctx["assets"][0]["id"]),
                dict(sb.blank("s2"),visual="source",remember=False)]
        plan={**sb.signature(ctx),"scenes":scenes}
        self.action("import",plan=plan)
        with self.assertRaises(ValueError):
            self.action("build",plan=plan)
        for s in scenes:s["approved"]=True
        scenes[0]["locked"]=True
        self.action("save",plan=plan)
        self.action("preview")
        output=self.d/"Storyboard"/"rough-cut.mp4"
        self.assertTrue(editor.has_audio(output))
        rgb=subprocess.check_output(["ffmpeg","-loglevel","error","-ss",".5".rjust(3,"0"),"-i",str(output),
            "-frames:v","1","-vf","scale=1:1","-pix_fmt","rgb24","-f","rawvideo","-"])
        self.assertGreater(rgb[0],150)
        self.assertGreater(rgb[1],150)
        self.action("build",plan=plan)
        self.action("build",plan=plan)
        p=editor.load(self.d)
        self.assertEqual(len(p["layers"]),1)
        stale_copy=copy.deepcopy(p)
        stale_copy.pop("storyRevision")
        with self.assertRaisesRegex(ValueError,"newer timeline"):
            editor.save(self.d,stale_copy)
        p["layers"][0]["x"]=.2
        editor.save(self.d,p)
        with self.assertRaisesRegex(ValueError,"edited on the timeline"):
            self.action("build",plan=plan)
        parent=self.d
        other=self.root/"other.mp4"
        other.write_bytes(self.source.read_bytes())
        self.d=Path(editor.open_video(str(other)))
        self.action("srt",srt=self.srt)
        ctx2=self.context()
        self.assertNotEqual(ctx["timing"],ctx2["timing"])
        self.assertEqual([s["visual"] for s in sb.suggestions(ctx2)],["asset","missing"])
        self.assertEqual(len(ctx2["choices"]),1)
        with self.assertRaisesRegex(ValueError,"different narration"):
            self.action("import",plan=plan)
        self.action("brief",scope="Another client")
        self.assertEqual(self.context()["assets"],[])
        self.assertEqual(self.context()["choices"],[])
        self.d=parent

    def test_preserve_locked_scenes_and_saved_graphic_version(self):
        self.action("graphic",name="Two steps",labels=["First","Second"],anim="pop")
        ctx=self.context()
        g=ctx["graphics"][0]
        scenes=[dict(sb.blank("s1"),visual="graphic",graphic=g["id"],texts=["Inbox","Reply"],locked=True,approved=True),
                dict(sb.blank("s2"),visual="source",approved=True)]
        plan={**sb.signature(ctx),"scenes":scenes}
        self.action("save",plan=plan)
        altered=copy.deepcopy(plan)
        altered["scenes"][0]=sb.blank("s1")
        self.action("import",plan=altered)
        self.assertEqual(sb.board(self.d)["scenes"][0],scenes[0])
        template=editor.pick_lib()[0]
        template["doc"]["pieces"][0]["color"]="#ff0033"
        editor.save_pick_lib([template])
        self.action("build",plan=plan)
        layer=editor.load(self.d)["layers"][0]
        self.assertEqual([p["text"] for p in layer["pieces"]],["Inbox","Reply"])
        self.assertNotEqual(layer["pieces"][0]["color"],"#ff0033")
        p=editor.load(self.d)
        p["layers"][0]["pieces"][0]["text"]="Final inbox"
        sb.remember_export(self.d,p)
        with sb.storage() as db:
            memory=json.loads(db.execute("SELECT data FROM choices WHERE scene='s1'").fetchone()[0])
        self.assertEqual(memory["texts"],["Final inbox","Reply"])
        with self.assertRaises(ValueError):
            web.post("save",{"proj":str(self.d),"revision":0,"plan":plan},editor)

    def test_narration_clock_and_elevenlabs_alignment(self):
        audio=self.root/"test.wav"
        subprocess.run(["ffmpeg","-v","error","-i",str(self.source),"-vn",str(audio)],check=True)
        audio.with_suffix(".srt").write_text(self.srt, encoding="utf8")
        with patch.object(editor,"start_transcribe",side_effect=AssertionError("unnecessary Whisper run")):
            project=web.open_narration({"path":str(audio),"aspect":"portrait"},editor)
            self.assertEqual(editor.load(project)["width"],1080)
            self.assertEqual(len(sb.timed_beats(project,editor)),2)
            import base64
            fixture={"audio_base64":base64.b64encode(audio.read_bytes()).decode(),"normalized_alignment":{
                     "characters":["H","i"],"character_start_times_seconds":[0,.1],"character_end_times_seconds":[.1,.2]}}
            with patch.object(providers,"request",return_value=fixture):
                tts=web.open_narration({"speech":True,"brief":"Hi","voice":"myvoice","key":"fixture"},editor)
            self.assertEqual(editor.words(tts),[["Hi",0,.2]])

    def test_terminal_roundtrip_and_stale_output(self):
        prompt=self.action("terminal-packet")["prompt"]
        rev=sb.board(self.d)["revision"]
        ctx=self.context()
        folder=self.d/"Storyboard"/"Codex"/f"{rev}-{ctx['timing'][:12]}"
        self.assertIn(str(folder),prompt)
        self.assertEqual(json.loads((folder/"context.json").read_text())["presentation"],"faceless")
        self.assertIn("Return your draft JSON now.",(folder/"editor-prompt.txt").read_text())
        with self.assertRaisesRegex(ValueError, "not ready"):
            self.action("terminal-result")
        plan={**sb.signature(ctx),"scenes":[{**sb.blank(beat["id"]),"visual":"source",
                "direction":"Show the host."} for beat in ctx["beats"]]}
        (folder/"draft.json").write_text(json.dumps(plan))
        self.action("terminal-result")
        self.assertTrue(all(s["visual"]=="missing" for s in sb.board(self.d)["scenes"]))
        with self.assertRaisesRegex(ValueError, "not ready"):
            self.action("terminal-result")

    def test_provider_drafts_share_contract(self):
        ctx=self.context()
        out={**sb.signature(ctx),"scenes":[dict(sb.blank(b["id"]),visual="source") for b in ctx["beats"]]}
        for mode in ["mixroute","codex"]:
            with patch.object(providers,"completion",return_value=json.dumps(out)) as call:
                self.action("draft",mode=mode)
                self.assertIn("past_choices",call.call_args.args[1])
                self.assertFalse(sb.board(self.d)["scenes"][0]["approved"])


if __name__=="__main__":
    unittest.main()
