from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import clip
import server
import timeline_edits


def fixture():
    return {"duration":30,"fps":30,"mode":"vertical","resolved":{"S":{"plan_exact":True,"segments":[{"s":10,"e":15},{"s":20,"e":25}]}},
            "decisions":{"S":{"card":True,"caption":{"enabled":True},"footage":[
                {"id":"video","start":10,"end":14,"offset":.2,"duration":1.5},
                {"id":"graphic","start":11,"end":13,"offset":0,"duration":0}],
                "source_views":[{"id":"screen","start":10,"end":14,"kind":"screen","follow_end":True}]}}}


def apply(p,targets,op,t,t2=None):
    return timeline_edits.apply(p,"S",{"targets":targets,"op":op,"time":t,"other":t if t2 is None else t2},server.edit_broll)


def test_mixed_layer_cut_uses_each_clock_and_preserves_source():
    p=fixture()
    source=deepcopy(p["resolved"])
    refs=[["footage","video"],["view","screen"],["title",""],["captions",""]]
    assert apply(p,refs,"end",12.5)==refs
    d=p["decisions"]["S"]
    assert d["footage"][0]["end"]==d["source_views"][0]["end"]==12.5
    assert d["source_views"][0]["follow_end"] is False
    assert d["cardsec"]==2.5 and d["caption_span"]==[0,2.5]
    assert p["resolved"]==source


def test_split_looping_media_and_keep_narration_locked():
    p=fixture()
    refs=apply(p,[["footage","video"],["captions",""]],"cut",11,12)
    left,right=p["decisions"]["S"]["footage"][:2]
    assert left["id"]=="video" and left["end"]==11
    assert right["id"]!="video" and right["start"]==12 and right["end"]==14 and right["offset"]==pytest.approx(.7)
    assert len(refs)==3 and p["decisions"]["S"]["captions_gaps"]==[[1,2]]


def test_failed_multi_trim_preserves_undo_redo_and_all_layers(tmp_path,monkeypatch):
    p=fixture()
    a=SimpleNamespace(out=str(tmp_path),folder=str(tmp_path))
    original=deepcopy(p)
    monkeypatch.setattr(clip,"load",lambda a:p)
    monkeypatch.setitem(server.UNDO,a.out,[])
    monkeypatch.setitem(server.REDO,a.out,["saved redo"])
    with pytest.raises(ValueError,match="opposite edge"):
        server.decide(a,dict(clip="S",action="layeredit",op="end",time=10.5,targets=[["view","screen"],["footage","graphic"]]))
    assert p==original and server.UNDO[a.out]==[] and server.REDO[a.out]==["saved redo"]


def test_main_source_is_never_a_layer_target():
    with pytest.raises(ValueError,match="editable"):
        apply(fixture(),[["main",""]],"remove",12)


def test_legacy_manual_broll_indices_survive_group_delete():
    p=fixture()
    p["broll_add"]={"S":[{"file":"a"},{"file":"b"}]}
    shots=[dict(key=f"manual:legacy-{i}",manual=True,manual_id=i) for i in range(2)]
    with patch.object(clip,"broll_of",return_value=shots):
        assert apply(p,[["broll",r["key"]] for r in shots],"remove",12)==[]
    assert not p["broll_add"]["S"]

def test_trim_across_an_existing_screen_piece_with_camera_selected():
    p=fixture()
    rows=p["decisions"]["S"]["source_views"]
    rows.append(dict(id="inset",kind="screen",start=13,end=15))
    rows.append(dict(id="camera",kind="camera",start=11,end=13))
    refs=[["view","screen"],["view","camera"]]
    assert apply(p,refs,"end",14.5)==refs
    assert [(r["id"],r["start"],r["end"]) for r in rows]==[
        ("screen",10,14.5),("inset",13,15),("camera",11,14.5)]
