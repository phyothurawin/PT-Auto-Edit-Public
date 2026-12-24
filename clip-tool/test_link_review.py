import clip
import link_review
import server


def test_ocr_joins_domain_and_keeps_its_own_bounds():
    header="level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\ttext\n"
    data=header+"5\t1\t1\t1\t10\t20\t30\t20\tVisit\n"
    for x,w,word in [(100,75,"example"),(175,5,"."),(181,40,"com"),(250,75,"today")]:
        data+=f"5\t1\t1\t1\t{x}\t20\t{w}\t20\t{word}\n"
    hits=link_review.read_links(data,(500,200))
    assert len(hits)==1 and hits[0][0]=="example.com"
    assert .17<hits[0][1][0]<.20 and .44<hits[0][1][2]<.47
    assert not link_review.URL.search("Version 4.7.2 in script.js")


def test_detected_intervals_preserve_multiple_places_and_missing_samples():
    rows=[];hit=("example.com",[.1,.2,.4,.3])
    link_review.collect(rows,[hit],1,.5,4)
    link_review.collect(rows,[hit,("example.com",[.5,.7,.8,.8])],1.5,.5,4)
    link_review.collect(rows,[hit],3,.5,4)
    assert [(r["start"],r["end"]) for r in rows]==[(.5,2),(1,2),(2.5,3.5)]


def test_cut_near_boundary_and_cut_from_repeated_source():
    p={"resolved":{"S":{"plan_exact":True,"segments":[{"s":4,"e":7},{"s":0,"e":2},{"s":4,"e":7}]}},
       "decisions":{"S":{}}}
    ranges=list(link_review.intervals(p,"S",5.02,5.55))
    assert len(ranges)==1 and ranges[0][0]==2
    server.apply_link_cuts(p,"S",{2:[(4.02,4.55),(6,6.25)]})
    assert clip.eff_segs(p,"S")==[(4,7),(0,2),(4.55,6),(6.25,7)]


def test_cover_only_the_selected_occurrence_after_an_edit():
    graph,_=link_review.mask_graph("[v]",[dict(start=4,end=5,box=[.1,.2,.3,.4],scope="second")],
                                  [(4,6),(4,6)],["first","second"])
    assert "gte(t,2.000000)*lt(t,3.000000)" in graph
    assert "gte(t,0.000000)" not in graph


def test_rebase_remaining_detection_after_split_and_duplicate_source():
    p={"resolved":{"S":{"plan_exact":True,"segments":[{"s":10,"e":15},{"s":10,"e":15}]}},
       "decisions":{"S":{}}}
    before=clip.flow(p,"S")
    parents=server.apply_link_cuts(p,"S",{0:[(11,13)]})
    rows=[{"id":"a","start":1,"end":2,"sample":1.5},{"id":"b","start":5.4,"end":6.6,"sample":5.8}]
    remapped=link_review.rebase_rows(rows,before,clip.flow(p,"S"),parents)
    assert len(remapped)==1 and remapped[0]["id"]=="b"
    assert abs(remapped[0]["start"]-3.4)<.001 and abs(remapped[0]["sample"]-3.8)<.001


def test_precise_native_blur_in_one_occurrence_only():
    p={"width":360,"height":640,"resolved":{"S":{"plan_exact":True,"segments":[{"s":1,"e":5},{"s":1,"e":5,"link_scope":"second"}]}},
       "decisions":{"S":{"blurs":[{"x":.2,"y":.3,"w":.3,"h":.1,"s":85,"f":0,"space":"canvas",
                                  "t0":2,"t1":2.06,"scope":"second","precise":True}]}}}
    filters,_=clip.blur_graph(p,"S",space="canvas")
    assert "gblur=" in filters and "gte(t,5.000000)*lt(t,5.060000)" in filters
    assert "gte(t,1.000000)" not in filters


def test_choose_ocr_folder_validates_and_keeps_previous_on_failure(tmp_path,monkeypatch):
    import os
    from types import SimpleNamespace
    import pytest
    monkeypatch.setattr(clip,"APPDATA",tmp_path/"prefs")
    app=tmp_path/"Tesseract OCR"
    app.mkdir()
    exe=app/("tesseract.exe" if os.name=="nt" else "tesseract")
    exe.touch()
    monkeypatch.setattr(link_review.subprocess,"run",lambda *a,**k:SimpleNamespace(returncode=0,stdout="languages:\neng\nosd\n"))
    link_review.choose_folder(app)
    assert link_review.ocr_status()["manual"] and link_review.executable()==str(exe)
    with pytest.raises(ValueError):
        link_review.choose_folder(tmp_path)
    assert link_review.executable()==str(exe)
