import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import coverr_client
import storyboard as sb
import storyboard_keys as keys
import storyboard_providers as providers
import storyboard_web as web


class CoverrTests(unittest.TestCase):
    def setUp(self):
        self.video = {"id": "shot-1", "title": "Packing an order", "is_premium": False,
                      "contributor": {"name": "Sasha", "profile_url": "https://coverr.co/test-profile"},
                      "slug": "packing-an-order-shot-1",
                      "urls": {"mp4": "https://storage.coverr.co/test.mp4?token=short-lived",
                               "mp4_preview": "https://storage.coverr.co/preview"}}
        self.body = {"provider": "coverr", "key": "fixture", "query": "packing an order", "orientation": "portrait"}

    def test_search_is_free_oriented_and_does_not_track_previews(self):
        def fetch(req, timeout):
            args = parse_qs(urlsplit(req.full_url).query)
            self.assertEqual(req.get_header("X-api-key"), "fixture")
            self.assertNotIn("fixture", req.full_url)
            self.assertEqual(args["filter"], ["is_premium:false,is_vertical:true"])
            self.assertEqual(args["query"], ["packing an order"])
            self.assertEqual(args["urls"], ["true"])
            hits = [self.video, {**self.video, "is_premium": True}, {**self.video, "is_sponsored": True}]
            return io.BytesIO(json.dumps({"hits": hits}).encode())

        with patch.object(coverr_client, "_open", side_effect=fetch) as net:
            result, = providers.stock(self.body, "Test")
        net.assert_called_once()
        self.assertEqual(result["profile"], self.video["contributor"]["profile_url"])
        self.assertEqual(result["preview"], self.video["urls"]["mp4_preview"])
        self.assertNotIn("short-lived", json.dumps(result))

    def test_add_downloads_tracks_and_reuses_local_media(self):
        with tempfile.TemporaryDirectory() as td, patch.object(sb, "ROOT", Path(td)/"vault"):
            video = Path(td) / "test.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=64x64:d=0.2",
                            "-threads", "1", str(video)], check=True)
            picked = {**self.body, "videoId": "shot-1"}
            def fetch(req, timeout):
                if req.full_url == self.video["urls"]["mp4"]:
                    self.assertIsNone(req.get_header("X-api-key"))
                    return io.BytesIO(video.read_bytes())
                if req.get_method() == "PATCH":
                    self.assertTrue(req.full_url.endswith("/videos/shot-1/stats/downloads"))
                    return io.BytesIO()
                self.assertTrue(req.full_url.endswith("/videos/shot-1"))
                return io.BytesIO(json.dumps(self.video).encode())
            # The same file may already have been uploaded manually.
            local = sb.import_file(video, "Test", "My notes")
            with patch.object(coverr_client, "_open", side_effect=fetch) as net:
                picked_asset = providers.stock(picked, "Test")
                again = providers.stock(picked, "Test")
            self.assertEqual(net.call_count, 3)
            self.assertEqual(local["id"], again["id"])
            self.assertEqual(picked_asset, again)
            self.assertEqual(again["note"], "My notes")
            self.assertEqual(again["stockSource"]["author"], "Sasha")
            self.assertNotIn("short-lived", json.dumps(sb.assets("Test")))
            self.assertTrue((sb.ROOT / "assets" / again["id"]).is_file())

    def test_download_failure_does_not_publish_or_report_a_shot(self):
        picked = {**self.body, "videoId": "shot-1"}
        with tempfile.TemporaryDirectory() as td, patch.object(sb, "ROOT", Path(td)/"vault"):
            with patch.object(providers, "_coverr_api", return_value=self.video) as api:
                with patch.object(coverr_client, "_open", side_effect=OSError("offline")):
                    with self.assertRaisesRegex(ValueError, "download failed"):
                        providers.stock(picked, "Test")
                api.assert_called_once_with("/shot-1", "fixture")
            self.assertFalse(sb.assets("Test"))

    def test_failures_keep_provider_keys_separate(self):
        with patch.dict(os.environ, {"COVERR_API_KEY": "", "PEXELS_API_KEY": "other"}), patch.object(keys, "WINDOWS", False):
            with self.assertRaisesRegex(ValueError, "COVERR_API_KEY"):
                providers.stock({**self.body, "key": ""}, "Test")
        for code, message in [(401, "rejected the key"), (429, "limit")]:
            with patch.object(coverr_client, "_open",
                              side_effect=urllib.error.HTTPError("", code, "", {}, None)):
                with self.assertRaisesRegex(ValueError, message):
                    providers.stock(self.body, "Test")
        with patch.object(providers, "request", return_value={"videos": []}) as net:
            providers.stock({"query":"a shop", "key":"pexels-fixture"}, "Test")
        self.assertIn("api.pexels.com", net.call_args.args[0])


class KeySettingsTests(unittest.TestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,{"PT_AUTO_EDIT_ENV":str(folder/".env")}))

    def test_local_settings_return_only_status_and_fall_back_to_environment(self):
        with patch.object(keys, "WINDOWS", False), patch.dict(os.environ, {"COVERR_API_KEY": "env-example"}):
            def settings(**b):
                return web.post("keys", b, None)
            self.assertEqual(settings()["sources"]["coverr"], "Set in environment")
            status = settings(provider="coverr",value="new-example")
            self.assertNotIn("new-example", json.dumps(status))
            self.assertEqual(providers.key({}, "coverr"), "new-example")
            settings(provider="coverr",remove=True)
            self.assertEqual(providers.key({}, "coverr"), "env-example")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI integration")
    def test_windows_migrates_old_dpapi_key(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"LOCALAPPDATA":td}):
            path=keys._path("coverr");path.parent.mkdir(parents=True)
            path.write_bytes(keys._dpapi(b"new-example",True))
            status=keys.status()
            self.assertEqual(status["sources"]["coverr"], "Saved on this PC")
            self.assertFalse(path.exists())
            self.assertEqual(keys.env.values()["COVERR_API_KEY"],"new-example")
            self.assertEqual(keys.resolve("coverr"),"new-example")
            keys.configure("coverr",remove=True)
            self.assertFalse(keys._path("coverr").exists())
