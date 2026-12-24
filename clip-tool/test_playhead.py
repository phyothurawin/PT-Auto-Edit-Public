from pathlib import Path
import tempfile
from unittest.mock import patch

import pytest

import captions
import motions
import music


def test_playhead_inside_word_assigns_exact_phrase_and_preserves_neighbouring_captions():
    words = [(w,i/4,(i+1)/4) for i,w in enumerate("Before. Companies were hiring us for. Next.".split())]
    doc = {"len":3, "pieces":[{"rt0":0,"rt1":3,"type":"motion","anim":"","text":"This design fits five words"}]}
    sections = [(0,1.75)]
    at = .37
    first,last = motions.playhead_phrase(words,sections,at,doc)
    assert (first,last) == (1,5)
    entry = {"template":"text","name":"Text","id":"one","playhead":at,
             "source":[words[first][1],words[last][2]]}
    project = {"decisions":{"a":{"motions":[entry]}},"caption_edits":{"1":"Companies"}}
    with patch.object(motions,"catalog",return_value={"templates":{"text":{"doc":doc,"name":"Text"}},"motions":{}}):
        item, = motions.resolve(project,"a",sections,words)
    layer, = item["layers"]
    assert layer["t0"] == at and layer["t1"] == 1.5
    assert layer["text"] == "Companies were hiring us for."
    rows = captions.groups(words,sections,captions.DEFAULT,{},item["caption_windows"])
    assert [(r[0],r[1],r[-1]) for r in rows] == [(0,.25,"Before."),(.25,.37,"Companies"),(1.5,1.75,"Next.")]


def test_playhead_does_not_reach_across_a_cut_or_a_long_pause():
    doc = {"len":4}
    words = [("Here",0,.4),("cut",.6,1),("later",2,2.4)]
    assert motions.playhead_phrase(words,[(0,.5),(2,3)],.3,doc) == (0,0)
    with pytest.raises(ValueError,match="kept part"):
        motions.playhead_phrase(words,[(0,.5),(2,3)],1,doc)
    with pytest.raises(ValueError,match="No speech"):
        motions.playhead_phrase(words,[(0,3)],1.1,doc)


def test_music_assignment_survives_reload_and_changes_only_for_selected_clip():
    with tempfile.TemporaryDirectory() as temp:
        for name in ["A.mp3","B.WAV","readme.txt"]:
            (Path(temp)/name).touch()
        pool = music.collection(temp)
        project = {"music":pool, "decisions":{"first":{},"second":{}}}
        first,second = [music.selected(project,c) for c in project["decisions"]]
        assert len(pool["tracks"]) == 2
        project["decisions"]["first"]["music_next"] = 1
        assert music.selected(project,"first") != first
        assert music.selected(project,"second") == second
        project["decisions"]["first"]["music_off"] = True
        assert music.selected(project,"first") is None
