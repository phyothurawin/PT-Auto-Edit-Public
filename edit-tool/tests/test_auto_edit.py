"""Offline Talking Head planning, without media files, network or model weights."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import editor
import auto_edit as ae
import auto_edit_web as web
import clip_motion_bridge

ANALYSIS = {"samples": [], "quiet": []}


def timed(text, offset=0):
    return [[w, offset+i*.38, offset+i*.38+.3] for i,w in enumerate(text.split())]


def build(rows, hook="story", **kwargs):
    p = {"duration": rows[-1][2]+.25}
    return ae.plan(p, rows, ANALYSIS, ({},{},{}), clip_motion_bridge.catalog(), hook, False, True, **kwargs)


def test_spoken_tokens_keep_numeric_meaning_and_reject_phrase_timestamps():
    assert [w[0] for w in ae.checked_words(timed("What, if... 4.5%?"), 5)] == ["What","if","4.5%"]
    with pytest.raises(ValueError):
        ae.checked_words([["two words",0,1]], 5)
    with pytest.raises(ValueError):
        ae.checked_words([["one",1,2],["two",.8,2.1]], 5)


def test_audio_gaps_need_both_silence_and_word_clearance():
    words=[["first",.5,1.0],["second",4.2,5],["last",8.5,9]]
    kept,issues=ae.cuts_for(words,[[1.12,4.1]],9.4,True)
    assert kept==[[0,1.3],[4.02,9.4]]
    assert [i["at"] for i in issues]==[5]
    for _,a,b in words:
        assert any(left<=a and b<=right for left,right in kept)
    assert ae.cuts_for(words,[[1,4]],9.4,False)==([[0,9.4]],[])


@pytest.mark.parametrize("name",["Elegant Text","King with crown","Thinking Text"])
def test_actual_saved_template_word_capacity_and_internal_entrances(name):
    rows=timed("What if Claude made this easier today")
    library=clip_motion_bridge.catalog()
    layer,=ae.timed_template(name, library, rows, list(range(5)), True)
    assert layer["autoWords"]==[0,1,2]
    pieces=[p for p in layer["pieces"] if p.get("text") in {"What","if","Claude"} and not p.get("shape")]
    assert sorted((p["rt0"],p["text"]) for p in pieces)==[(w[1],w[0]) for w in rows[:3]]
    assert layer["t1"]==rows[2][2]
    fallback=ae.timed_template(name,library,rows,[0,1],False)
    assert [(l["t0"],l["text"]) for l in fallback]==[(w[1],w[0]) for w in rows[:2]]


def test_split_card_retains_first_tool_and_advances_highlight():
    rows=timed("Claude and Codex can help me with the same type of project today")
    plan=build(rows,"split")
    assert len([l for l in plan["layers"] if l.get("autoRole")=="split card"])==1
    marks=[l for l in plan["layers"] if l.get("autoRole")=="active row"]
    assert marks[0]["t1"]==marks[1]["t0"]==rows[2][1]
    for l in plan["layers"]:
        if l.get("type")=="text":
            w=rows[l["autoWords"][0]]
            assert (l["text"],l["t0"])==(w[0],w[1])
            assert l["autoCueDuration"]==pytest.approx(w[2]-w[1])
        assert l["t1"]<=rows[-1][2]-1.2


def test_alias_matches_whole_spoken_phrase_and_leaves_spoken_text_intact():
    rows=timed("cloud cloud code clouded")
    matches=ae.anchors(rows,{},{"Claude Code.mp4":"title"}, {"cloud code":"claude code"})
    assert matches==[(1,2,"Claude Code.mp4","claude code")]
    assert rows[1][0]=="cloud"


def test_missing_illustration_and_command_proof_have_exposed_anchors():
    rows=timed("I almost deleted Claude Code then type this command and see the output appear right away")
    plan=ae.plan({"duration":7},rows,ANALYSIS,({},{"Claude Code.mp4":"branding"},{}),
                 clip_motion_bridge.catalog(),"story",False,False)
    assert [issue["words"] for issue in plan["review"]]==[[3,4],[6,7,8]]
    assert all(l.get("type")!="broll" for l in plan["layers"])


def test_all_editorial_steps_can_be_disabled_and_preset_saved():
    opts=web.options({"opening":False,"inserts":False,"trim":False,"hold":2.5})
    cut=build(timed("How do we use Claude Code to get this done"),steps=opts)
    assert not cut["layers"] and not cut["review"]
    assert opts["hold"]==2.5
    with pytest.raises(ValueError):
        web.options({"hold":float("nan")})


def test_single_word_captions_follow_original_audio_and_retained_clock():
    rows=[["a",.5,.75],["tool",3.5,4]]
    opts={**editor.new_subs(),"words":1,"speechTimed":True,"upper":True}
    events=editor.sub_events(rows,opts,[(0,1),(3,5)])
    assert [(e["s"],e["e"],e["parts"][0]["t"]) for e in events]==[(.5,.75,"A"),(1.5,2,"TOOL")]


def test_context_prioritizes_matching_local_demonstration():
    rows=timed("I installed Claude Code in my terminal")
    names={"Claude Code.mp4":"logo","Claude Code Terminal.mp4":"software"}
    assert ae.contextual_asset("claude code","Claude Code.mp4",rows,2,names,names)=="Claude Code Terminal.mp4"
    assert ae.contextual_asset("claude code","Claude Code.mp4",rows,2,{"Claude Code.mp4":"logo"},names)=="Claude Code.mp4"


def test_local_transcription_runs_once_per_source_and_reuses_the_analysis(tmp_path,monkeypatch):
    import time
    import threading
    from types import SimpleNamespace
    import numpy as np

    source=tmp_path/"source.mp4"
    source.write_bytes(b"fixture")
    session=tmp_path/"session"
    session.mkdir()
    web.storage.write_json(session/"source.json",{"source":str(source),"duration":5,"stamp":web.fingerprint(source)})
    jobs={}
    finished=threading.Event()
    calls=[]
    class Model:
        def words(self,audio,*,vad,progress):
            assert vad and len(audio)==16000
            progress(3)
            calls.append("transcribed")
            return timed("one two three")
    def record(_,__,**changes):
        jobs.update(changes)
        if jobs.get("state") in ("done","error"):finished.set()
    monkeypatch.setattr(web.subprocess,"run",lambda *a,**k:SimpleNamespace(stdout=np.zeros(16000,np.float32).tobytes()))
    monkeypatch.setattr(ae,"source_analysis",lambda *_:{"samples":[]})
    monkeypatch.setattr(ae,"quiet_intervals",lambda *_:[])
    ed=SimpleNamespace(clip=SimpleNamespace(WhisperTranscriber=Model),job=record)
    web.prepare(ed,session)
    assert finished.wait(3) and jobs["state"]=="done"
    until=time.monotonic()+1
    while str(session) in web.ACTIVE and time.monotonic()<until:time.sleep(.001)
    web.prepare(ed,session)
    assert calls==["transcribed"] and web.read(session/"words.json")==timed("one two three")


def test_two_recipe_exports_in_shared_folder_have_distinct_transfer_paths(tmp_path,monkeypatch):
    monkeypatch.setattr(editor,"out_folder",lambda _:tmp_path/"shared")
    ordinary={"source":"Recording.mp4"}
    auto={**ordinary,"autoSession":"recording"}
    story=tmp_path/"Story hook 0123"
    split=tmp_path/"Split-screen explainer 1234"
    assert editor.export_path(story,auto)!=editor.export_path(split,auto)
    assert editor.export_path(story,ordinary)==tmp_path/"shared"/"Recording - edited.mp4"
