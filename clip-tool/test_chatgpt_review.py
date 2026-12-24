import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import clip
import chatgpt_review as review


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.args = argparse.Namespace(folder=self.tmp.name, out=self.tmp.name)
        self.source = self.root / "source.mp4"
        self.source.touch()
        srt = self.root / "source.srt"
        srt.write_text("1\n00:00:01,000 --> 00:00:04,000\nFirst open the terminal and type this command.\n")
        clip.save(self.args, dict(source=str(self.source), srt=str(srt), rotation=0, duration=8,
                                  mode="vertical", resolved={}, decisions={}, history=[]))
        item = dict(segments=[["open the terminal and",1,"and type this command.",4]])
        self.plan = dict(clips={k:dict(item,title=k) for k in ["Repair","Unresolved","Missing"]},skipped=[])
        review.write(self.root/"plan.json",self.plan)
        self.packet = Path(review.packet(self.args)["folder"])
        self.data = json.loads((self.packet/"review-packet.json").read_text())

    def test_review_and_retry(self):
        self.assertTrue((self.packet/"assembled-001.srt").is_file())
        reply = dict(packet_id=self.data["packet_id"],clips={
            "Repair":dict(status="repair",ranges=[[0,7]]),
            "Unresolved":dict(status="needs_review",reason="Missing setup")})
        words = clip.srt_words([(1,4,"First open the terminal and type this command.")])
        with patch.object(clip,"Audio") as audio:
            import numpy as np
            audio.return_value.A = np.zeros(8*clip.SR)
            audio.return_value.sil = [(4,5)]
            audio.return_value.words.return_value = [("previous",0,.3),*words,("next",5,6)]
            result = review.apply(self.args, reply)
            self.assertEqual(result["ready"],1)
            self.assertEqual(set(result["held"]),{"Missing","Unresolved"})
            final = json.loads((Path(result["folder"])/"plan.json").read_text())
            self.assertEqual(list(final["clips"]),["Repair"])
            self.assertEqual(final["clips"]["Repair"]["segments"][0][0],"First open the terminal and type")
            self.assertEqual(json.loads((self.root/"plan.json").read_text()),self.plan)
            audio.return_value.words.return_value = []
            retry = review.apply(self.args,reply)
            self.assertEqual(retry["ready"],0)
            self.assertTrue((Path(result["folder"])/"project.json").exists())

    def test_stale_reply(self):
        self.source.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"different plan"):
            review.apply(self.args,dict(packet_id=self.data["packet_id"],clips={}))

    def test_invalid_ranges(self):
        reply = dict(packet_id=self.data["packet_id"],clips={"Repair":dict(status="repair",ranges=[[-1,7]])})
        with patch.object(clip,"Audio",side_effect=AssertionError("unexpected audio decode")):
            r = review.apply(self.args,reply)
        self.assertEqual(r["ready"],0)
        self.assertIn("outside",r["held"]["Repair"])


if __name__=="__main__":
    unittest.main()
