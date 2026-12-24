import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import takeover_chat as chat
import takeover_provider as providers
from pt_shared import export_settings as routing


class TakeoverTests(unittest.TestCase):
    def test_explicit_empty_custom_key_never_uses_main_key(self):
        p={"provider":"api","base":"http://127.0.0.1:1490/v1","protocol":"openai","model":"example","reuse":False}
        with patch.object(providers,"separate_key",return_value=""), patch.object(providers.agent,"token",side_effect=AssertionError):
            with patch.object(providers.cut_workflow.providers,"request",return_value={"choices":[{"message":{"content":"OK"}}]}) as send:
                self.assertEqual(providers.complete(p,"Hi"),"OK")
                self.assertEqual(send.call_args.args[1],{})

    def test_cli_cover_adapters_attach_actual_bytes(self):
        image=b"local JPEG test"
        with patch.object(providers.codex_client,"complete") as codex:
            def codex_call(prompt,images,cwd,panel):
                self.assertTrue(panel)
                self.assertEqual(Path(images[0]).read_bytes(),image)
                return "codex reply"
            codex.side_effect=codex_call
            self.assertEqual(providers.complete({"provider":"codex"},"review",[image]),"codex reply")
        with patch.object(providers.clip_ai_cli.shutil,"which",return_value=sys.executable), patch.object(providers.clip_ai_cli,"invoke") as invoke:
            def opencode_call(argv,folder,env,prompt,timeout):
                self.assertEqual(argv.count("--file"),2)
                self.assertEqual(Path(folder,argv[-1]).read_bytes(),image)
                self.assertEqual(Path(folder,"prompt.txt").read_text(),"review")
                return json.dumps({"type":"text","part":{"text":"opencode reply"}})
            invoke.side_effect=opencode_call
            self.assertEqual(providers.complete({"provider":"opencode"},"review",[image]),"opencode reply")

    def test_conversation_actions_require_current_session_run_and_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=argparse.Namespace(out=tmp)
            path=chat.chat_file(a,"Shorts")
            body={"session":"verified-in-memory","message_id":"f"*32,"message":"Make the next titles shorter.","choice":"Shorts"}
            active={"profile":{"provider":"api"}}
            state={"id":"existing","state":"running","director":"panel"}
            with patch.object(chat,"project_context",return_value={"run":state}),patch.object(providers,"complete",return_value='{"reply":"Okay","action":"steer","guidance":"Use short titles"}') as model:
                first=chat.turn(a,body,path,active)
                self.assertEqual(chat.turn(a,body,path,active),first)
                self.assertEqual(model.call_count,1)
            self.assertNotIn(body["session"],path.read_text())
            self.assertNotEqual(path,chat.chat_file(a,"Clips"))
            directions=Path(tmp)/".editor-ai"/"existing"/"directions.json"
            directions.parent.mkdir();chat.editor.write(directions,{"notes":[],"keep_covers":True})
            with patch.object(chat.editor,"status",return_value={**state,"id":"other"}):
                with self.assertRaisesRegex(ValueError,"changed"):chat.apply_action(None,a,body,path,active)
            with patch.object(chat.editor,"status",return_value=state):
                chat.apply_action(None,a,{**body,"session":"different"},path,active)
                self.assertEqual(chat.editor.read(directions)["notes"],[])
                chat.apply_action(None,a,body,path,active)
                chat.apply_action(None,a,body,path,active)
                self.assertEqual(chat.editor.read(directions),{"notes":["Use short titles"],"keep_covers":True})

    def test_rule_report_distinguishes_missing_match_fallback_and_override(self):
        ctx=routing.context(r"D:\Live\TikTok\stream.mp4","Clip Tool","Shorts","planShorts.json")
        cfg={**routing.defaults(),"mode":"auto","otherwise":r"D:\Other"}
        result=routing.resolve(cfg,ctx)
        self.assertEqual(result["state"],"missing")
        self.assertEqual(result["missing"],["Recording date"])
        self.assertEqual(result["checks"][0]["conditions"][0]["actual"],"TikTok")
        cfg["meta:"+ctx["source"]]={"date":"2026-12-11"}
        resolved=routing.resolve(cfg,ctx)
        self.assertEqual(resolved["state"],"matched")
        self.assertTrue(resolved["folder"].endswith(r"\TikTok Shorts\Dec 11"))
        self.assertEqual(routing.resolve(cfg,{**ctx,"Platform":"Local"})["state"],"fallback")
        self.assertEqual(routing.resolve(cfg,routing.context(tool="Clip Tool"))["state"],"no_project")
