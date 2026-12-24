import json
from argparse import Namespace

import pytest

import clip
import cut_workflow
import plan_cuts
import spoken_links


def word(project,text,a,b):
    path=project.dir/".cache"/"words.json"
    path.parent.mkdir(exist_ok=True)
    with path.open("w") as f:json.dump([[t,s,e] for t,s,e in zip(text,a,b)],f)


def project(tmp_path):
    p=clip.Proj(source=str(tmp_path/"Live.mp4"),mode="vertical",duration=80,resolved={},decisions={},srt=None)
    p.dir=tmp_path
    return p


def plan(rows):
    return {"clips":{key:{"segments":spans,"title":key} for key,spans in rows.items()}}


def spans(r):return [[s["s"],s["e"]] for s in r["segments"]]


def test_direct_cut_splits_every_overlap_in_source_order_and_respects_timeout(tmp_path):
    p=project(tmp_path)
    word(p,["Hello.","Take","a","screen","shot.","Please","follow","the","steps.","Follow.","Next.",
            "Take","a","screenshot.","Follow."],
         [1,10,10.3,10.6,10.8,12,12.5,12.8,13,29.4,31,40,40.2,40.5,60],
         [1.4,10.2,10.5,10.8,11,12.45,12.75,12.98,13.4,30,31.4,40.2,40.4,40.8,60.4])
    original=plan({"across":[[0,33],[9,30]],"starts inside":[[22,34]],"fully inside":[[13,20]],
                   "needs review":[[45,54]],"later":[[62,70]]})
    records,clean,mode,notes=plan_cuts.cuts(original,p)
    assert spans(records["across"])==[[0,10],[30,33],[9,10]]
    assert spans(records["starts inside"])==[[30,34]]
    assert [x["what"] for x in clean["skipped"]]==["fully inside"]
    assert clean["clips"]["across"]["segments"][1][0]=="Next."
    assert records["across"]["total"]==14
    assert original["clips"]["across"]["segments"]==[[0,33],[9,30]]
    assert len(records["needs review"]["needs_call"])==1
    assert records["later"]["needs_call"]==[]
    p["resolved"]=records
    assert clip.export_ready(p,"across") and not clip.export_ready(p,"needs review")
    p["decisions"]["needs review"]={"approved_cuts":[[45,54]]}
    assert clip.export_ready(p,"needs review")
    r,_,_,_=plan_cuts.cuts(original,p,mode="landscape")
    assert spans(r["across"])==[[0,33],[9,30]] and "fully inside" in r
    p["batch"]="batch"
    r,_,_,_=plan_cuts.cuts(original,p)
    assert spans(r["across"])==[[0,33],[9,30]]


def test_srt_boundary_missing_close_and_ai_reexpanded_interval(tmp_path):
    p=project(tmp_path)
    srt=tmp_path/"source.srt";p["srt"]=str(srt)
    clip.write_srt(srt,[(0,2,"Intro."),(5,5.7,"TAKE a"),(5.8,6.3,"screen shot."),
        (7,8,"You can follow me for more."),(10,10.5,"Follow!"),(11,13,"Now back to the demo."),
        (21,22,"Take a screenshot."),(24,25,"follow along")])
    original=plan({"example":[[1,20]],"unresolved":[[22,29]]})
    records,clean,mode,_=plan_cuts.cuts(original,p)
    assert spans(records["example"])==[[1,5],[10.5,20]]
    before=dict(records["example"]["segments"][0],e=20)
    records["example"].update(segments=[before],checked_cuts=[[1,20]])
    spoken_links.protect(p,records,mode,clean)
    assert records["example"]["checked_cuts"]==[[1,5],[10.5,20]]
    assert len(records["unresolved"]["needs_call"])==1
    assert clean["clips"]["example"]["segments"][1][1]==10.5
    clip.write_srt(srt,[(3,5,"That's useful. Take a screenshot."),(6,7,"Follow.")])
    records,_,_,_=plan_cuts.cuts(original,p)
    assert records["example"]["needs_call"] and spans(records["example"])==[[1,20]]


def test_existing_plan_and_no_transcript(tmp_path):
    import threading
    p=project(tmp_path);p.update(width=180,height=320,rotation=0,word_index_version=2)
    a=Namespace(out=str(tmp_path),folder=str(tmp_path))
    clip.save(a,p)
    raw=json.dumps(plan({"Short":[[0,60]]}))
    path=tmp_path/"plan.json";path.write_text(raw)
    status=cut_workflow.start(a,"direct",threading.Lock())
    assert "No readable" in status["warnings"][0]
    word(p,["Take","a","screenshot.","Follow."],[20,20.2,20.4,24],[20.2,20.4,21,24.5])
    cut_workflow.start(a,"direct",threading.Lock())
    assert clip.eff_segs(clip.load(a),"Short")==[(0,20),(24.5,60)]
    assert path.read_text()==raw
    with pytest.raises(ValueError,match="Every planned Short"):
        plan_cuts.cuts(plan({"Link only":[[21,23]]}),p)


def test_ai_finalplan_cannot_restore_link(tmp_path,monkeypatch):
    import threading
    import time
    p=project(tmp_path);p.update(width=180,height=320,rotation=0,word_index_version=2)
    srt=tmp_path/"stream.srt";p["srt"]=str(srt)
    clip.write_srt(srt,[(0,9,"Start of the lesson."),(10,11,"Take a screenshot."),(12,13,"Follow."),(14,19,"Next part of the lesson.")])
    a=Namespace(folder=str(tmp_path),out=str(tmp_path));clip.save(a,p)
    (tmp_path/"plan.json").write_text(json.dumps(plan({"Lesson":[[0,20]]})))
    def simulated_reviewer(cmd,**kwargs):
        from pathlib import Path
        target=Path(cmd[-1])
        row={"kind":"","why":"","title":"Lesson","applied":[],"flags":[],"total":20,"needs_call":[],
             "checked_cuts":[[0,20]],"segments":[dict(s=0,e=20,first="Start",last="lesson",flags=[],i0=None,i1=None)]}
        (target/"result.json").write_text(json.dumps({"Lesson":row}))
        return Namespace(wait=lambda:0,poll=lambda:0)
    monkeypatch.setattr(cut_workflow,"config",lambda:{})
    monkeypatch.setattr(cut_workflow.subprocess,"Popen",simulated_reviewer)
    cut_workflow.start(a,"improve",threading.Lock())
    for _ in range(100):
        status=cut_workflow.state(a)
        if status["state"]!="running":break
        time.sleep(.02)
    assert status["state"]=="done",status
    assert clip.eff_segs(clip.load(a),"Lesson")==[(0,10),(13,20)]
    final=json.loads((tmp_path/"finalplan.json").read_text())
    assert [(r[1],r[3]) for r in final["clips"]["Lesson"]["segments"]]==[(0,10),(13,20)]


def test_srt_only_marker_missed_by_whisper_and_repeated_opener(tmp_path):
    p=project(tmp_path);srt=tmp_path/"source.srt";p["srt"]=str(srt)
    clip.write_srt(srt,[(3,4,"Take a screenshot."),(5,6,"Follow.")])
    word(p,["Something","else."],[3,5],[4,6])
    records,_,_,_=plan_cuts.cuts(plan({"S":[[0,8]]}),p)
    assert records["S"]["spoken_link_review"]==[[3,23]]
    w=spoken_links.tokens([(2,3,"Take a screenshot"),(4,5,"Take a screenshot"),(6,7,"Follow.")])
    assert spoken_links.detect(w,True)==([(4,7)],[(2,4)])
