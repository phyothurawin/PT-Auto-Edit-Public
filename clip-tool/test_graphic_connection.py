import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import server
import graphic_connection as gc


class GraphicConnectionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, value in [(gc.clip,"APPDATA"),(gc,"CHECKS")]:
            mocked = patch.object(target,value,Path(tmp.name) if value=="APPDATA" else {})
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_independent_settings_and_stale_save(self):
        card = gc.saved("card")
        self.assertEqual(card["provider"],"api")
        old = gc.saved("explainer")
        self.assertEqual(old["provider"],"codex")
        data = dict(feature="explainer",operation="save",provider="opencode",
                    model="vendor/model",previous=gc.identity(old))
        gc.settings(data)
        self.assertEqual(gc.saved("card"),card)
        self.assertEqual(gc.saved("explainer")["model"],"vendor/model")
        with self.assertRaises(ValueError):
            gc.settings(data)
        with patch.object(gc.clip_ai_cli,"complete",return_value='{"ok":true}') as call:
            self.assertTrue(gc.settings(dict(data,operation="test"))["check"]["ok"])
            self.assertEqual(call.call_args.args[2]["opencode_model"],"vendor/model")

    def test_codex_model_and_json_failure(self):
        b = dict(feature="card",operation="test",provider="codex",model="test-model")
        with patch.object(gc.codex_client,"complete",return_value="hello") as call:
            with self.assertRaises(ValueError):
                gc.settings(b)
            self.assertEqual(call.call_args.kwargs,dict(panel=True,model="test-model"))
        self.assertFalse(gc.settings(dict(b,operation="inspect"))["check"]["ok"])
        self.assertIsNone(gc.settings(dict(b,model="different",operation="inspect"))["check"])

    def test_api_model_override_does_not_change_endpoint(self):
        b = dict(feature="explainer",operation="test",provider="api",model="custom",base="https://invalid.example")
        with patch.object(gc.editor_ai,"secret",return_value="private"),patch.object(
                gc.editor_ai.providers,"completion",return_value='{"ok":true}') as call:
            result=gc.settings(b)
            self.assertNotIn("private",json.dumps(result))
            self.assertNotEqual(call.call_args.args[0]["base"],b["base"])
            self.assertEqual(call.call_args.args[0]["model"],"custom")

    def test_local_and_invalid_models(self):
        with patch.object(gc.clip_ai_cli,"complete",return_value='{"ok":true}') as call:
            gc.settings(dict(feature="card",provider="local",operation="test"))
            self.assertEqual(call.call_args.args[0],"local")
        for model in ("--flag","x & echo y"):
            with self.assertRaises(ValueError):
                gc.config("card",dict(provider="codex",model=model))
