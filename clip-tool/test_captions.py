import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import captions
import clip


class CaptionTest(unittest.TestCase):
    def test_group_edits_caps_and_reordered_segments(self):
        words = [(f"w{i}",i,i+.4) for i in range(8)]
        # Adjacent timestamps within each retained section.
        words = [(w,s/2,e/2) for w,s,e in words]
        ranges = [(2,4),(0,1.5)]
        settings = dict(captions.DEFAULT, caps=True)
        rows = captions.groups(words,ranges,settings,{"5":"corrected"})
        self.assertEqual([r[-1] for r in rows],["W4 CORRECTED W6 W7","W0 W1 W2"])
        self.assertEqual(rows[1][2],2)
        settings["group"]=1
        self.assertEqual(len(captions.groups(words,ranges,settings,{})),7)

    def test_animation_hides_all_captions_across_cuts_and_repeated_footage(self):
        words = [("before",0,.4),("first",.45,.8),("different",2,2.4),
                 ("still covered",2.5,2.75),("after",2.8,3)]
        ranges = [(0,1),(2,3),(0,1)]
        windows = [(1.2,1.8),(.4,1.3)]
        for group in (1,4):
            rows = captions.groups(words,ranges,dict(captions.DEFAULT,group=group),{},windows)
            self.assertEqual(" ".join(row[-1] for row in rows), "before after before first")
            self.assertTrue(all(end <= .4 or start >= 1.8 for _,_,start,end,_ in rows))

    def test_split_number_is_one_word_and_keeps_existing_edits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            args = argparse.Namespace(folder=temp, out=str(root / "Clips"))
            project = {"rotation": 0, "caption_edits": {"1": "20", "4": "today"},
                       "decisions": {"short": {"motions": [{"wordIds": [1, 2, 3, 4]}]}}}
            clip.save(args, project)
            cache = clip.pdir(args) / ".cache"
            cache.mkdir()
            raw = [["about", 0, .4], ["10", .4, .5], [",000", .51, .6],
                   [",000.50", .61, .75], ["now", .8, 1], ["10", 1, 1.1], [",000", 2, 2.1]]
            (cache / "words.json").write_text(json.dumps(raw), encoding="utf-8")

            loaded = clip.load(args)
            words = clip.words_of(loaded)
            self.assertEqual(words[1], ["10,000,000.50", .4, .75])
            self.assertEqual(words[-2:], raw[-2:])
            self.assertEqual(loaded["caption_edits"], {"1": "20,000,000.50", "2": "today"})
            self.assertEqual(loaded["decisions"]["short"]["motions"][0]["wordIds"], [1, 2])
            settings = dict(captions.DEFAULT, group=1)
            rows = captions.groups(words, [(0, 1)], settings, loaded["caption_edits"])
            self.assertEqual([row[-1] for row in rows], ["about", "20,000,000.50", "today"])
            clip.save(args, loaded)
            self.assertEqual(clip.load(args)["caption_edits"], loaded["caption_edits"])

    def test_generate_once_preserve_existing(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            a=argparse.Namespace(folder=temp,out=str(root/"Clips"))
            source=root/"my recording.mp4"
            clip.save(a,{"source":str(source),"srt":None,"duration":4,"rotation":0})
            transcriber=Mock()
            transcriber.return_value.words.return_value=[(" First",.1,.5),(" word.",.55,1.2),(" Next.",2.1,3)]
            with patch.object(clip,"Audio"), patch.object(clip,"WhisperTranscriber",transcriber):
                clip.ensure_srt(a)
                clip.cmd_transcribe(a)
                self.assertEqual(transcriber.return_value.words.call_count,1)
                self.assertEqual(clip.parse_srt(clip.load(a)["srt"]),[(.1,1.2,"First word."),(2.1,3,"Next.")])
                self.assertEqual(len(json.loads((clip.pdir(a)/".cache/words.json").read_text())),3)
                source.with_suffix(".srt").write_text("my supplied text")
                clip.ensure_srt(a)
                self.assertEqual(source.with_suffix(".srt").read_text(),"my supplied text")

def test_interview_cut_and_caption_effects(tmp_path):
    import interview
    import subprocess
    import numpy as np
    views = interview.layout([(10,11,True),(11,12,False)],1920,1080)
    windows = captions.interview_windows({"source_views":views},[(10,12)])
    assert windows == [(0,1)]
    rows = [(0,1,0,2,"Test words")]
    style = dict(captions.DEFAULT,shadowOn=True,backgroundOn=True,backgroundColor="#ff0000",
                 backgroundOpacity=100,backgroundRadius=20)
    assert [r[-1] for r in captions.positioned(rows,style,windows)] == [50,74]
    for mode in ("normal","difference"):
        style["blend"]=mode
        graph = captions.render_filter(tmp_path,rows,style,(540,960),tmp_path,windows=windows)
        raw = subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=gray:s=540x960:d=2:r=1",
            "-filter_complex","[0:v]null[v]"+graph,"-map","[captioned]","-f","rawvideo","-pix_fmt","rgb24","-"],cwd=tmp_path)
        for frame,y in zip(np.frombuffer(raw,np.uint8).reshape(2,960,540,3),[480,710]):
            red = (frame[:,:,0]>180)&(frame[:,:,1]<80)
            assert red.sum()>500 and abs(np.where(red)[0].mean()-y)<6
    style["followInterview"]=False
    captions.render_filter(tmp_path,rows,style,(540,960),tmp_path,windows=windows)
    assert r"\pos(270,480)" not in (tmp_path/"captions.ass").read_text(encoding="utf8")


def test_apply_all_copies_position_but_keeps_timeline():
    source=dict(enabled=True,scale=85,x=41,y=82,splitY=54,followInterview=True,axes={"wght":700})
    dest=dict(caption={"y":30,"followInterview":False},caption_span=[1,6],captions_gaps=[[2,3]])
    p=dict(resolved=dict.fromkeys(["a","b","locked"]),decisions={"a":{"caption":source},"b":dest})
    captions.apply_all(p,"a",{"locked"})
    assert "locked" not in p["decisions"]
    assert dest["caption"]==p["caption_default"]==captions.style(p,"a")
    assert dest["caption_span"]==[1,6] and dest["captions_gaps"]==[[2,3]]
    assert [r[-1] for r in captions.positioned([(0,1,3,6,"words")],dest["caption"],[(3,4)])]==[54,82]
    dest["caption"]["axes"]["wght"]=400
    assert source["axes"]["wght"]==700


def test_variable_weight_export(tmp_path):
    import subprocess
    import pytest
    source=Path("C:/Windows/Fonts/SegUIVar.ttf")
    if not source.exists():
        pytest.skip("Requires a variable Windows font")
    font=captions.import_font(source,tmp_path)
    info=captions.font_info(source,source.stat().st_mtime_ns)
    assert "wght" in info["axes"]
    def render(weight):
        style=dict(captions.DEFAULT,font=font,axes={"wght":weight,"opsz":16},y=50)
        captions.validate(style,tmp_path)
        work=tmp_path/str(weight)
        work.mkdir()
        graph=captions.render_filter(work,[(0,0,0,1,"Weight test")],style,(640,360),tmp_path)
        return subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=640x360:d=1",
            "-filter_complex","[0:v]null[v]"+graph,"-map","[captioned]","-frames:v","1","-f","rawvideo","-pix_fmt","gray","-"],cwd=work)
    with pytest.raises(ValueError):
        render(950)
    light=render(300)
    heavy=render(700)
    assert sum(heavy)>sum(light)*1.2
    # The visible text should match the preview em size even for tall font cells.
    from PIL import Image, ImageFont
    face=ImageFont.truetype(str(next((tmp_path/"700"/"caption-fonts").glob("*.ttf"))),42)
    left,_,right,_=Image.frombytes("L",(640,360),heavy).point(lambda v: 255 if v>127 else 0).getbbox()
    assert right-left == pytest.approx(face.getlength("Weight test"), rel=.06)
