import argparse
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import connect_chat
import mcp_edit as mcp
import pt_mcp


class ChatMcpTests(unittest.TestCase):
    def test_server_liveness_is_independent_of_tool_activity(self):
        jobs=mcp.mcp_jobs
        with patch.dict(jobs.SESSIONS,{},clear=True),patch.dict(jobs.SEEN,{},clear=True),patch.object(jobs.time,"monotonic") as now:
            now.return_value=100
            first=dict(session="a"*32,client="Codex")
            jobs.heartbeat(first)
            jobs.heartbeat(dict(session="b"*32,client="Other"))
            self.assertEqual(jobs.connection_status("p")["clients"],["Codex","Other"])
            self.assertFalse(jobs.connection_status("p")["recent"])
            jobs.heartbeat(dict(first,closed=True))
            self.assertEqual(jobs.connection_status("p")["clients"],["Other"])
            jobs.SEEN["p"]=101
            now.return_value=116
            self.assertEqual(jobs.connection_status("p")["clients"],[])
            self.assertTrue(jobs.connection_status("p")["recent"])

    def test_chat_settings_match_worker_defaults(self):
        import low_credit
        schema=pt_mcp.TOOLS["start_edit"]["inputSchema"]["properties"]["options"]["properties"]
        self.assertEqual(low_credit.options({}),{key:field["default"] for key,field in schema.items()})
        for value in ({"titles":"no"},{"badKey":True},{"budget":0}):
            with self.assertRaises(ValueError):low_credit.options({"options":value})
        self.assertFalse(low_credit.options({"options":{"covers":False}})["covers"])

    def test_protocol_negotiation_discovery_and_bad_input(self):
        def msg(i,method,params=None):
            return json.dumps(dict(jsonrpc="2.0",id=i,method=method,params=params or {}))
        wire="\n".join([msg(0,"unknown/probe"),msg(1,"tools/list"),msg(2,"initialize",{"protocolVersion":"2025-03-26"}),
                       '{"jsonrpc":"2.0","method":"notifications/initialized"}',msg(3,"tools/list"),
                       msg(4,"tools/call",{"name":"current_project","arguments":{"path":"/test"}}),
                       msg(5,"ping")])
        out=subprocess.run([sys.executable,pt_mcp.__file__],input=wire,text=True,capture_output=True,check=True).stdout
        rows=[json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["id"] for r in rows],list(range(6)))
        self.assertEqual(rows[0]["error"]["code"],-32601)
        self.assertEqual(rows[1]["error"]["code"],-32002)
        self.assertEqual(rows[2]["result"]["protocolVersion"],"2025-03-26")
        self.assertEqual({x["name"] for x in rows[3]["result"]["tools"]},set(pt_mcp.TOOLS))
        self.assertEqual(rows[4]["error"]["code"],-32602)
        self.assertEqual(rows[5]["result"],{})

    def test_focus_wins_over_background_and_closed_pages(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(mcp.WINDOWS,{},clear=True),patch.object(pt_mcp,"local_key"):
            roots=[Path(tmp)/s for s in ("first","second")]
            for root in roots:
                root.mkdir();(root/"project.json").write_text("{}")
            def ping(index,seq,**flags):
                body=dict(out=str(roots[index]),window=str(index)*24,sequence=seq,**flags)
                mcp.presence(body,lambda out:argparse.Namespace(out=out))
            with patch.object(mcp.time,"monotonic",return_value=mcp.time.monotonic()):
                ping(0,1,focus=True);ping(1,1,focus=True);ping(0,2)
            self.assertEqual(mcp.current()["out"],str(roots[1]))
            ping(1,4,closed=True);ping(1,3,focus=True)
            self.assertEqual(mcp.current()["out"],str(roots[0]))
            ping(0,3,closed=True)
            with self.assertRaisesRegex(ValueError,"Open or focus"):mcp.current()

    def test_graphics_only_windows_cannot_start_nested_edits(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(mcp.WINDOWS,{},clear=True),patch.object(pt_mcp,"local_key"):
            server=argparse.Namespace(args_for=lambda out:argparse.Namespace(out=out))
            for field in ("batch","editor_ai_copy"):
                root=Path(tmp)/field
                root.mkdir()
                (root/"project.json").write_text(json.dumps({field:True}))
                for seq in (1,2):
                    mcp.presence(dict(out=str(root),window=field.replace("_","-")*4,sequence=seq,focus=seq==1),server.args_for)
                info=mcp.call("current_project",{},server)
                self.assertTrue(info["graphics_only"])
                args=dict(project=info["project"])
                self.assertEqual(mcp.call("motion_requests",args,server)["requests"],[])
                with self.assertRaisesRegex(ValueError,"original livestream"):mcp.call("start_edit",args,server)

    def test_opencode_v1_preserves_jsonc_and_other_servers(self):
        text='// preferences\n{"url":"https://host/mcp", "mcp":{/* saved */"other":{"type":"remote"},},}'
        updated=connect_chat.v1_config(text)
        self.assertIn('/* saved */"other":{"type":"remote"},',updated)
        self.assertIn('"pt-auto-edit"',updated)
        self.assertEqual(updated,connect_chat.v1_config(updated))
        with patch.object(connect_chat,"COMMAND",["new-python","new/pt_mcp.py"]):
            changed=connect_chat.v1_config(updated)
            self.assertIn('"new-python"',changed)
            self.assertEqual(changed.count('"pt-auto-edit"'),1)
        with self.assertRaisesRegex(ValueError,"different server"):
            connect_chat.v1_config('{"mcp":{"pt-auto-edit":{"type":"remote"}}}')

    def test_topic_decisions_are_limited_to_the_pending_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            key="b"*32
            mcp.editor.write(work/"chat-pending.json",{"request":key,"kind":"topics","span":[32,80]})
            with patch.object(mcp,"active_run",return_value=({"state":"running"},work)):
                with self.assertRaisesRegex(ValueError,"indices"):
                    mcp.submit(None,"run",key,{"topics":[dict(title="Other clip",start=10,end=40)]})
                self.assertTrue(mcp.submit(None,"run",key,{"topics":[]})["accepted"])

    def test_late_and_repeated_decisions_are_scoped_to_the_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);a=argparse.Namespace(out=tmp);key="a"*32
            with patch.object(mcp,"active_run",return_value=({"state":"running"},work)):
                with self.assertRaisesRegex(ValueError,"expired"):
                    mcp.submit(a,"run",key,{"status":"pass","title":"A"})
                mcp.editor.write(work/"chat-pending.json",{"request":key,"kind":"cut"})
                with self.assertRaisesRegex(ValueError,"pairs"):mcp.submit(a,"run",key,{"status":"repair","ranges":[[5,2]]})
                decision={"status":"repair","ranges":[[3,4]]}
                self.assertEqual(mcp.submit(a,"run",key,decision),mcp.submit(a,"run",key,decision))
                with self.assertRaisesRegex(ValueError,"different answer"):mcp.submit(a,"run",key,{"status":"hold","reason":"missing"})
