"""Exercise the shared Title and Cover controls against independent batch projects."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batch_edit
import clip
import detail_switches
import title_batch


class BatchSharedControlsTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(clip,"APPDATA",self.root/"settings"))
        self.enterContext(patch.object(clip,"probe",return_value=dict(width=180,height=320,duration=2.,fps=24,
                    codec="h264",rotation=0,has_audio=True,sample_rate=48000,channels=2)))
        self.bid=batch_edit.create()["id"]
        paths=[self.root/(name+".mp4") for name in ("One","Two","Three")]
        for path in paths:path.touch()
        self.assertFalse(batch_edit.add(self.bid,paths,False)["errors"])
        self.keys=[row["out"] for row in batch_edit.state(self.bid)["items"]]
        for index,key in enumerate(self.keys):
            cache=Path(key)/".cache";cache.mkdir(exist_ok=True)
            (cache/"words.json").write_text(json.dumps([[f"Speech{index}",.1,.9]]))

    def send(self, action, **data):
        return title_batch.batch_request(self.bid,{"action":action,**data})

    def test_order_subset_and_no_partial_title_changes(self):
        keys=[self.keys[2],self.keys[0]]
        packet=self.send("prepare",keys=keys)
        self.assertIn("Video 1\nSpeech2\n\nVideo 2\nSpeech0",packet["text"])
        self.send("remember",keys=keys,stamp=packet["stamp"])
        targets=self.send("targets")
        self.assertEqual(targets["titles"],["Three","One"])
        reply={"originals":targets["titles"],"stamp":targets["stamp"]}
        with self.assertRaises(ValueError):self.send("apply",titles=["First", ""],**reply)
        self.assertEqual(self.send("targets"),targets)
        self.assertEqual(self.send("apply",titles=["Updated Third","Updated First"],**reply)["count"],2)
        self.assertEqual([r["title"] for r in batch_edit.cover_list(self.bid,self.keys)],
                         ["Updated First","Two","Updated Third"])
        with self.assertRaises(ValueError):self.send("apply",titles=["Stale","Reply"],**reply)
        with self.assertRaises(ValueError):batch_edit.cover_list(self.bid,["unknown"])

    def test_switches_and_linked_title_style(self):
        src=clip.load(batch_edit.item_args(self.keys[0]))
        for name in ("title","cover","look","captions"):
            detail_switches.validate(src,"Video",{"feature":name,"enabled":True})
        batch_edit.set_linked(self.bid,0,True)
        src["decisions"]["Video"].update(csx=1.4,csy=.9,card=True)
        batch_edit.save_editor_change(batch_edit.item_args(self.keys[0]),src)
        for out in self.keys:
            row=clip.load(batch_edit.item_args(out))["decisions"]["Video"]
            self.assertEqual((row["csx"],row["csy"],row["card"]),(1.4,.9,True))
