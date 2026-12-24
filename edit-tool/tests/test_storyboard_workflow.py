import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edit-tool"))
sys.path.append(str(ROOT / "clip-tool"))
import codex_client
import storyboard as sb
import storyboard_agent as agent
import storyboard_keys as keys
import storyboard_providers as providers
import storyboard_web as web


class AgentConnections(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sb, "ROOT", Path(self.enterContext(tempfile.TemporaryDirectory()))))
        self.enterContext(patch.object(keys, "WINDOWS", False))
        self.enterContext(patch.dict(os.environ, {"PT_AUTO_EDIT_ENV":str(sb.ROOT/".env")}))
        self.enterContext(patch.dict(os.environ, {"AI_AGENT_API_KEY":"", "MIXROUTE_API_KEY":""}))
        self.opts = {"provider":"agent","base":"https://first.example/v1","model":"editor","protocol":"openai"}

    def test_switching_hosts_and_legacy_credentials(self):
        keys.configure("mixroute","old-key")
        self.assertEqual(agent.token(agent.settings()),"old-key")
        public=web.post("keys",{**self.opts,"value":"agent-secret"},None)
        self.assertNotIn("agent-secret", json.dumps(public))
        self.assertEqual(agent.token(agent.settings()),"agent-secret")
        with patch.object(providers,"request") as net:
            with self.assertRaisesRegex(ValueError,"this Base URL"):
                web.post("test-key",{**self.opts,"base":"https://second.example/v1"},None)
            net.assert_not_called()

    def test_model_list_and_protocols(self):
        web.post("keys",{**self.opts,"value":"key"},None)
        with patch.object(providers,"request",return_value={"data":[{"id":"editor"}]}) as net:
            self.assertEqual(web.post("models",self.opts,None),{"models":["editor"]})
            self.assertTrue(net.call_args.args[0].endswith("/models"))
        for protocol,route,reply in [
                ("openai","/chat/completions",{"choices":[{"message":{"content":"OK"}}]}),
                ("responses","/responses",{"output":[{"type":"message","content":[{"type":"output_text","text":"OK"}]}]}),
                ("anthropic","/messages",{"content":[{"type":"text","text":"OK"}]})]:
            with self.subTest(protocol=protocol), patch.object(providers,"request",return_value=reply) as net:
                web.post("test-key",{**self.opts,"protocol":protocol},None)
                dest,headers,data=net.call_args.args
                self.assertEqual(dest,self.opts["base"]+route)
                self.assertIn("key" if protocol=="anthropic" else "Bearer key", headers.values())
                self.assertEqual(data["model"],"editor")

    def test_codex_error_includes_safe_actionable_message(self):
        failed=(1, "Error: authentication failed, token=sample-token")
        with patch.object(codex_client,"executable",return_value="codex"), patch.object(codex_client,"_run",return_value=failed):
            with self.assertRaisesRegex(ValueError,"codex login") as caught:
                codex_client.complete("private script")
        self.assertNotIn("sample-token",str(caught.exception))

    def test_local_cli_check_and_bounded_live_test(self):
        with patch.object(codex_client, "executable", return_value="codex"), patch.object(
                codex_client, "_run", side_effect=[(0, "codex-cli 1.2.3"), (0,"Logged in using ChatGPT")]) as run:
            self.assertIn("local login with ChatGPT", codex_client.local_setup())
            self.assertEqual([call.args[0][1:] for call in run.call_args_list], [["--version"],["login","status"]])
        with patch.object(providers, "codex_client",return_value=codex_client), patch.object(codex_client,"_run",
                return_value=(1,"ERROR: unexpected status 502 Bad Gateway url: https://private.example")) as run, patch.object(
                codex_client, "executable", return_value="codex"):
            with self.assertRaisesRegex(ValueError, "HTTP 502") as err:
                web.post("test-key",{"provider":"codex"},None)
            self.assertNotIn("private.example", str(err.exception))
            self.assertEqual(run.call_args.args[2:], (codex_client.storyboard_directory(),20))
        with self.assertRaises(subprocess.TimeoutExpired):
            codex_client._run([sys.executable,"-c","import time; time.sleep(5)"], "", ROOT, .12)

    def test_cli_wrapper_uses_project_folder_and_reads_stdin(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="codex test ")))
        shim = root/"fake.py"
        shim.write_text("import json,sys,os,pathlib\n"
                        "a=sys.argv\n"
                        "if '--ephemeral' in a: print(\"error: unexpected argument '--ephemeral'\",file=sys.stderr);sys.exit(2)\n"
                        "out=pathlib.Path(a[a.index('--output-last-message')+1])\n"
                        "out.write_text(json.dumps([os.getcwd(),sys.stdin.buffer.read().decode('utf-8'),a[-2:]]),encoding='utf-8')\n")
        if os.name == "nt":
            cli = root/"codex.cmd"
            cli.write_text(f'@echo off\n@"{sys.executable}" "%~dp0fake.py" %*\n')
        else:
            import shlex
            cli = root/"codex"
            cli.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(shim))} "$@"\n')
            cli.chmod(0o755)
        with patch.dict(os.environ, {"PT_CODEX_EXECUTABLE":str(cli),"PT_CODEX_WORKDIR":str(root)}):
            payload = codex_client.complete("Use the customer’s inbox.", cwd=codex_client.storyboard_directory(), timeout=5)
        cwd,text,tail=json.loads(payload)
        self.assertEqual(Path(cwd), root.resolve())
        self.assertEqual(text, "Use the customer’s inbox.")
        self.assertEqual(tail,["--","-"])

    def test_faceless_scene_repair_keeps_other_scenes(self):
        beats = [{"id":"s1", "line":"See the price."},{"id":"s2", "line":"Open the form."}]
        ctx={"board":{"active":[],"brief":"Demo","scenes":[]},"assets":[], "beats":beats, "graphics":[],
             "timing":"test", "choices":[], "stale":False,"source_kind":"video"}
        bad=dict(id="s1",visual="source",direction="Cut back to the presenter.")
        good=dict(id="s2",visual="source",direction="Scroll to the form.")
        correction={**bad,"direction":"Zoom into the price table."}
        make=lambda *scenes: {**sb.signature(ctx),"scenes":list(scenes)}
        with patch.object(providers,"completion", side_effect=[json.dumps(make(bad,good)),
                json.dumps(make(correction,{**good,"direction":"Unrelated new shot"}))]):
            result=providers.draft({"mode":"codex"},ctx)
        self.assertEqual(result["scenes"],[correction,good])
        for invalid in (bad,dict(good,id="s1",shows_presenter=True),dict(bad,direction="The speaker appears in the shot."),dict(bad,direction="Show the host on camera with a voiceover.")):
            scenes=sb.checked(ctx,[invalid,good], imported=True)
            self.assertEqual([s["visual"] for s in scenes], ["missing","source"])
        for direction in ("Show the presenter’s hands opening the box.","No talking head.", "The presenter stays off-screen."):
            self.assertFalse(sb.unsuitable_visual(ctx,dict(bad,direction=direction)))
        self.assertTrue(sb.unsuitable_visual(dict(ctx,source_kind="narration_canvas"),good))
        ctx["board"]["presenterAllowed"]=True
        self.assertFalse(sb.unsuitable_visual(ctx,bad))
        self.assertEqual(sb.packet_context(ctx)["presentation"],"presenter_allowed")

    def test_retry_deeply_nested_reply(self):
        ctx={"board":{"active":[],"brief":"One line","scenes":[]},"assets":[], "beats":[], "graphics":[],
             "timing":"timing", "choices":[], "stale":False}
        plan={**sb.signature(ctx),"scenes":[]}
        with patch.object(providers,"completion",side_effect=["["*1500+"]"*1500,json.dumps(plan)]) as cli:
            self.assertEqual(providers.draft({"mode":"codex"},ctx),plan)
            self.assertEqual(cli.call_count,2)
