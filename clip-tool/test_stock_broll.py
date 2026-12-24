import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import broll
import clip
import live_editorial
import stock_broll as stock


class StockBrollTests(unittest.TestCase):
    def test_import_is_reusable_offline_and_has_credit(self):
        def download(video_id, token, dest):
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=64x64:d=2","-threads","1",str(dest)],check=True)
            return {"id":video_id,"title":"Printing a label","author":"Chris","page":"https://coverr.co"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(clip,"APPDATA",Path(tmp)):
            with patch.object(stock,"credential",return_value="fixture"), patch.object(stock.coverr_client,"download",side_effect=download) as net:
                row = stock.acquire("shot-42")
            with patch.object(stock,"credential",side_effect=AssertionError("Should reuse the local file")):
                self.assertEqual(stock.acquire("shot-42"),row)
            self.assertEqual(net.call_count,1)
            self.assertEqual(broll.assets()[row["name"]],row["file"])
            self.assertEqual(broll.descriptions()[row["name"]],"Printing a label")
            self.assertNotIn("fixture",json.dumps(stock.catalog()))
            self.assertEqual(row["source"]["author"],"Chris")

    def test_rejected_credential_preserves_previous_key(self):
        with patch.object(stock.coverr_client,"api",side_effect=ValueError("Rejected")), patch.object(stock.storyboard_keys,"configure") as save:
            with self.assertRaises(ValueError):
                stock.local_action({"action":"connect","key":"replacement"})
            save.assert_not_called()

    def test_online_candidates_keep_anchor_rules_and_reuse_choice(self):
        words=[[w,i,i+.5] for i,w in enumerate("this is how you print a label for a box today at work".split())]
        spot=dict(stock_query="printing shipping label",purpose="action",anchor="print a label",at=4,show="print label")
        row=dict(name="label.mp4",source={"author":"Chris"})
        def run(spots,cache):
            return live_editorial.coverr_candidates(spots,words,[(0,13)],{}, {},0,[],cache,lambda _:None)
        with tempfile.TemporaryDirectory() as tmp, patch.object(stock,"search",return_value=[{"id":"v1","title":"Print a label"}]) as search, patch.object(stock,"acquire",return_value=row):
            found,skipped=run([{**spot,"anchor":"made up words"},spot],Path(tmp))
            self.assertEqual((found[0]["start"],found[0]["file"],skipped),(4,"label.mp4",[]))
            self.assertEqual(run([spot],Path(tmp))[0],found)
            search.assert_called_once()
        with tempfile.TemporaryDirectory() as tmp, patch.object(stock,"search",side_effect=ValueError("No key")):
            found,skipped=run([spot],Path(tmp))
            self.assertEqual(found,[])
            self.assertIn("No key",skipped[0]["reason"])
