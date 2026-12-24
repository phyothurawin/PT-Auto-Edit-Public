"""Regressions for source isolation and styles that cross project boundaries."""
from pathlib import Path

import batch_edit as batch
import clip
import short_covers


def test_batch_style_leaves_transcripts_frames_and_wording_local(tmp_path, monkeypatch):
    monkeypatch.setattr(clip, "APPDATA", tmp_path/"state")
    monkeypatch.setattr(clip,"probe",lambda _:dict(width=180,height=320,duration=4.5,fps=24,
                        codec="h264",rotation=0,has_audio=True,sample_rate=48000,channels=2))
    files=[tmp_path/n for n in ("one.mp4","two.mp4")]
    for f in files:f.touch()
    (tmp_path/"unrelated.mp3").touch()
    (tmp_path/"unrelated.srt").touch()
    bid=batch.create()["id"]
    assert not batch.add(bid,files)["errors"]
    a,b=[batch.item_args(r["out"]) for r in batch.state(bid)["items"]]
    first,second=clip.load(a),clip.load(b)
    assert first.dir!=second.dir and [first["source"],second["source"]]==list(map(str,files))
    assert all(p["audio"] is None and p["srt"] is None for p in (first,second))
    for p,text in ((first,"one"),(second,"two")):
        (p.dir/".cache").mkdir(exist_ok=True)
        (p.dir/".cache/words.json").write_text('[["'+text+'",0.2,0.8]]')
    first["decisions"]["Video"].update(cx=.15,iy=.3,cardsec=2,caption={"enabled":True,"caps":True,"x":41,"y":82,"splitY":52},
        cover={"text":"First title","layers":{"line1":{"color":"#abcdef","shadow":13}}})
    second["decisions"]["Video"].update(cx=.7,iy=.5,cardsec=4)
    second["decisions"]["Video"]["cover"]={"text":"My own cover","frame":.2}
    clip.save(a,first);clip.save(b,second)
    assert batch.apply(bid,0)=={"count":1}
    second=clip.load(b);d=second["decisions"]["Video"]
    assert (d["cx"],d["iy"],d["cardsec"])==(.15,.3,4)
    assert d["cover"]["text"]=="My own cover" and d["cover"]["frame"]==.2
    assert d["cover"]["layers"]["line1"]["shadow"]==13 and d["caption"]["caps"]
    assert [d["caption"][k] for k in ("x","y","splitY")]==[41,82,52]
    assert clip.words_of(second)[0][0]=="two" and clip.eff_segs(second,"Video")==[(0,4.5)]


def test_neutral_import_and_shared_appearance(tmp_path,monkeypatch):
    import appearance_styles as styles
    monkeypatch.setattr(clip,"APPDATA",tmp_path/"state")
    monkeypatch.setattr(clip,"probe",lambda _:dict(width=180,height=320,duration=5,fps=24,rotation=0))
    calls=[]
    monkeypatch.setattr(batch,"queue_words",lambda bid,indices:calls.extend(indices))
    files=[tmp_path/f"{i}.mp4" for i in range(4)]
    for path in files:path.touch()
    bid=batch.create()["id"]
    assert not batch.add(bid,files[:3])["errors"]
    args=[batch.item_args(r["out"]) for r in batch.state(bid)["items"]]
    a,b,c=map(clip.load,args)
    for p in (a,b,c):
        assert not clip.burn(p,"Video") and not clip.cover_enabled(p,"Video")
        assert not batch.captions.style(p,"Video")["enabled"]
        assert p["decisions"]["Video"]["music_off"]
    a["decisions"]["Video"]["grade"]={"vibrance":21}
    c["decisions"]["Video"]["appearance_locked"]=True
    clip.save(args[0],a);clip.save(args[2],c)
    ref=styles.publish(a,"Video",{"name":"Shared"})
    assert "Shared" in styles.choices()
    assert batch.apply_appearance(bid,0)=={"applied":1,"locked":1}
    assert clip.load(args[1])["decisions"]["Video"]["grade"]=={"vibrance":21}
    assert not clip.load(args[2])["decisions"]["Video"].get("grade")
    assert calls==[]
    assert not batch.add(bid,files[3:],True)["errors"]
    assert calls==[3]


def test_cover_paint_changes_only_fill_and_effects():
    p={"resolved":{"a":{},"b":{}},"decisions":{"b":{"cover":{"text":"Keep this",
       "capture":"c"*64,"emphasis":2,"layers":{"line1":{"x":72},"icon":{"rotation":45}}}}}}
    short_covers.apply_title_paint(p,{"line1":{"color":"#aceace","gradient":True,"shadow":12,"x":4}})
    b=p["decisions"]["b"]["cover"]
    assert (b["text"],b["capture"],b["emphasis"])==("Keep this","c"*64,2)
    assert b["layers"]["line1"]=={"color":"#aceace","gradient":True,"shadow":12,"x":72}
    assert b["layers"]["icon"]=={"rotation":45}


def test_named_style_keeps_assets_and_pins_versions(tmp_path, monkeypatch):
    import batch_styles
    import pytest
    import shutil
    from PIL import Image

    monkeypatch.setattr(clip, "APPDATA", tmp_path/"app")
    monkeypatch.setattr(clip, "probe", lambda path:dict(width=180,height=320,duration=2,fps=24,rotation=0))
    first,second,third=[tmp_path/(s+".mp4") for s in ("First","Second","Third")]
    for source in (first,second,third):source.touch()
    old=batch.create()["id"]
    assert not batch.add(old,[first])["errors"]
    args=batch.item_args(batch.state(old)["items"][0]["out"])
    p=clip.load(args)
    art=tmp_path/"logo.png";Image.new("RGB",(8,8),"gold").save(art)
    key=short_covers.import_icon(art,p.dir/"cover-icons")
    song=tmp_path/"theme.wav";song.write_bytes(b"my music")
    p["music"]={"tracks":[song.name],"folder":str(tmp_path),"seed":"1"}
    p["decisions"]["Video"].update(grade={"vibrance":18},music_off=False,icon=str(art),
        title="Only first",title_style="gold",cover={"enabled":True,"icon2":key,"text":"First"},
        caption={"caps":True,"enabled":False},layer_grades={"title":{"temperature":5}})
    clip.save(args,p)
    ref=batch.save_style(old,0,"Weekly Shorts",None,True,{"cover":True})
    later=batch.create()
    assert not later.get("style") and not later.get("export_options")
    # Old styles remain available for explicit use, never auto-applied.
    assert not batch.add(later["id"],[second])["errors"]
    untouched=clip.load(batch.item_args(batch.state(later["id"])["items"][0]["out"]))
    assert not untouched["decisions"]["Video"].get("grade")
    assert not untouched["decisions"]["Video"]["caption"]["enabled"]
    assert batch.choose_style(later["id"],ref["id"])==ref
    with pytest.raises(ValueError,match="already exists"):
        batch.save_style(old,0,"weekly shorts",None,False,{})
    p["decisions"]["Video"]["grade"]={"detail":5}
    clip.save(args,p)
    newer=batch.save_style(old,0,"Weekly Shorts",ref["revision"],True,{})
    assert newer["id"]==ref["id"] and newer["revision"]!=ref["revision"]
    art.unlink();song.unlink();shutil.rmtree(batch.directory(old))
    current=clip.load(batch.item_args(batch.state(later["id"])["items"][0]["out"]))
    d=current["decisions"]["Video"]
    assert current["source"]==str(second) and d.get("title") is None and d["cover"]["text"]==""
    assert d["cover"]["enabled"] and (current.dir/"cover-icons"/(key+".png")).is_file()
    assert Path(d["icon"]).is_file() and clip.music.selected(current,"Video").read_bytes()==b"my music"
    assert d["grade"]=={"vibrance":18} and d["layer_grades"]["title"]=={"temperature":5} and d["caption"]["caps"]
    assert batch.choose_style(later["id"],ref["id"])==newer
    assert clip.load(batch.item_args(str(current.dir)))["decisions"]["Video"]["grade"]=={"detail":5}
    batch_styles.set_default(None)
    assert batch.create().get("style") is None
    batch.choose_style(later["id"],None)
    assert not batch.add(later["id"],[third])["errors"]
    other=clip.load(batch.item_args(batch.state(later["id"])["items"][1]["out"]))
    assert clip.clip_grade(other,"Video")=={}


def test_linked_style_captions_covers_and_new_imports(tmp_path,monkeypatch):
    import json
    import captions
    import server
    import pytest

    monkeypatch.setattr(clip,"APPDATA",tmp_path/"state")
    monkeypatch.setattr(clip,"probe",lambda path:dict(width=180,height=320,duration=3,fps=24,rotation=0))
    sources=[tmp_path/name/(name+".mp4") for name in ("First","Second","Third")]
    for f in sources:
        f.parent.mkdir()
        f.touch()
    bid=batch.create()["id"]
    batch.add(bid,sources[:2],False)
    def projects():
        return [batch.item_args(r["out"]) for r in batch.state(bid)["items"]]
    first,second=projects()
    for i,a in enumerate(projects()):
        p=clip.load(a)
        (p.dir/".cache").mkdir(exist_ok=True)
        (p.dir/".cache/words.json").write_text(json.dumps([[sources[i].stem,0.2+i,1+i]]))
        p["caption_edits"]={"0":sources[i].stem+"!"}
        p["decisions"]["Video"].update(title=sources[i].stem,grade={"vibrance":i+1},
                                      cover={"frame":i+.1,"text":sources[i].stem})
        clip.save(a,p)
    def style(a):return captions.style(clip.load(a),"Video")
    def cover(a):return short_covers.for_clip(clip.load(a),"Video")
    def edit(a,action,**kwargs):server.decide(a,dict(action=action,clip="Video",**kwargs))
    edit(second,"captionstyle",style={"font":"Georgia","group":1,"scale":125,"caps":True})
    batch.batch_captions(bid,1,"style")
    assert style(first)==style(second) and style(first)["enabled"]
    assert clip.load(first)["decisions"]["Video"]["grade"]=={"vibrance":1}
    assert batch.apply(bid,1,["look"])=={"count":1}
    assert clip.load(first)["decisions"]["Video"]["grade"]=={"vibrance":2}
    with pytest.raises(ValueError):batch.apply(bid,0,[])
    batch.set_linked(bid,0,True)
    assert batch.manifest(bid)["linked_from"]==0
    edit(second,"captionstyle",style={"font":"Verdana","scale":143})
    assert style(first)["font"]=="Verdana" and style(first)["scale"]==143
    edit(first,"cover",value={"enabled":True,"darkness":230})
    assert (cover(second)["enabled"],cover(second)["darkness"])==(True,230)
    assert cover(second)["text"]=="Second" and cover(second)["frame"]==1.1
    edit(second,"cover",value={"text":"Only the second cover"})
    assert cover(first)["text"]=="First"
    assert clip.load(second)["caption_edits"]=={"0":"Second!"}
    assert clip.words_of(clip.load(first))!=clip.words_of(clip.load(second))
    batch.batch_captions(bid,0,"remove")
    assert not any(style(a)["enabled"] for a in projects())
    assert all(clip.words_of(clip.load(a)) for a in projects())
    assert not batch.add(bid,[sources[2]],True)["errors"]
    third=projects()[2]
    assert cover(third)["enabled"] and cover(third)["text"]=="" and cover(third)["darkness"]==230
    assert not style(third)["enabled"] and style(third)["font"]=="Verdana"
    batch.set_linked(bid,1,False)
    edit(second,"captionstyle",style={"font":"Arial"})
    assert style(first)["font"]==style(third)["font"]=="Verdana" and style(second)["font"]=="Arial"
    edit(first,"cover",value={"enabled":False,"darkness":205})
    assert cover(second)["darkness"]==230
    assert batch.apply_covers(bid,0)=={"count":3}
    assert all(cover(a)["enabled"] and cover(a)["darkness"]==205 for a in projects())
    assert cover(second)["text"]=="Only the second cover"


def test_batch_original_folders_and_browser_drop(tmp_path,monkeypatch):
    import io
    import pytest
    monkeypatch.setattr(clip,"APPDATA",tmp_path/"state")
    monkeypatch.setattr(clip,"probe",lambda _:dict(width=180,height=320,duration=2,fps=24,rotation=0))
    bid=batch.create()["id"]
    original=tmp_path/"Dec 5 Live"
    original.mkdir()
    for name in ("one.mp4","two.mp4","three.mp4"):
        (original/name).write_bytes(name.encode())
    batch.add(bid,[original/"one.mp4"],False)
    for name in ("two.mp4","three.mp4"):
        batch.upload(bid,name,io.BytesIO(name.encode()),len(name),False)
    items=batch.state(bid)["items"]
    assert (items[0]["folder_name"],items[0]["folder_path"])==(original.name,str(original))
    assert not items[1]["folder_path"]
    wrong=tmp_path/"wrong";wrong.mkdir();(wrong/"two.mp4").write_bytes(b"bad.mp4")
    with pytest.raises(ValueError,match="original"):batch.locate_originals(bid,1,wrong)
    assert batch.locate_originals(bid,1,original)=={"count":2}
    assert all(r["folder_path"]==str(original) for r in batch.state(bid)["items"])


def test_batch_style_rolls_back_if_a_video_cannot_be_saved(tmp_path,monkeypatch):
    import pytest
    monkeypatch.setattr(clip,"APPDATA",tmp_path/"app")
    monkeypatch.setattr(clip,"probe",lambda _:dict(width=180,height=320,duration=2,fps=24,rotation=0))
    bid=batch.create()["id"]
    for name in ("a.mp4","b.mp4","c.mp4"):
        p=tmp_path/name;p.touch();batch.add(bid,[p],False)
    a,b,c=[batch.item_args(r["out"]) for r in batch.state(bid)["items"]]
    source=clip.load(a);source["decisions"]["Video"]["grade"]={"vibrance":22};clip.save(a,source)
    initial=clip.load(b)
    save=clip.save
    def fail_third(args,data):
        if args.out==c.out:raise PermissionError("busy")
        save(args,data)
    monkeypatch.setattr(clip,"save",fail_third)
    with pytest.raises(PermissionError):batch.set_linked(bid,0,True)
    assert clip.load(b)==initial and batch.state(bid).get("linked_from") is None


def test_batch_export_includes_requested_sidecar_files(tmp_path,monkeypatch):
    import json
    import shutil
    import subprocess
    import time
    import pytest

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Batch render needs FFmpeg and FFprobe")
    monkeypatch.setattr(clip,"APPDATA",tmp_path/"app")
    monkeypatch.setenv("APPDATA",str(tmp_path/"app"))
    video=tmp_path/"Monday.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=90x160:r=15:d=1",
                    "-f","lavfi","-i","sine=d=1","-threads","1","-c:v","libx264","-c:a","aac",str(video)],check=True)
    bid=batch.create()["id"]
    assert not batch.add(bid,[video],False)["errors"]
    args=batch.item_args(batch.state(bid)["items"][0]["out"])
    project=clip.load(args)
    project["decisions"]["Video"]["title"]="Why AI Memory Needs a Cleanup"
    clip.save(args,project)
    path=Path(args.out)/".cache";path.mkdir(exist_ok=True)
    (path/"words.json").write_text(json.dumps([["Monday",0.2,0.8]]))
    batch.apply_covers(bid,0)
    batch.launch(bid,"export",[0],str(tmp_path),cover=True,srt=True)
    deadline=time.monotonic()+60
    while "export" in batch.state(bid)["busy"] and time.monotonic()<deadline:
        time.sleep(.1)
    row=batch.state(bid)["items"][0]
    assert row.get("export")=="Done",row
    output=Path(row["export_file"])
    assert output.name=="Why AI Memory Needs a Cleanup.mp4"
    assert batch.finished_file(bid,0)==str(output)
    assert output.is_file() and output.with_name(output.stem+" cover.png").is_file()
    assert "Monday" in output.with_suffix(".srt").read_text(encoding="utf-8")


def test_batch_export_preserves_titles_and_handles_windows_filename_collisions():
    titles=["Agents","agents","Agents (2)","3 AI Tools","Agents?","Monday"]
    safe={i:clip.safe_name(title) for i,title in enumerate(titles)}
    assert list(batch.export_stems(safe).values())==[
        "Agents","agents (3)","Agents (2)","3 AI Tools","Agents (4)","Monday"]


def test_batch_cover_keeps_title_rows_at_both_canvas_edges(tmp_path):
    from copy import deepcopy
    import batch_styles
    from PIL import Image

    src=clip.Proj(batch="batch",mode="vertical",width=1080,height=1920,decisions={"Video":{
        "cover":{"artwork":{"x":0,"y":-19,"scale":155},"layers":{"line1":{"gradient":True}}}}})
    src.dir=tmp_path
    dest=clip.Proj(batch="batch",mode="vertical",width=1080,height=1920,decisions={"Video":{}})
    dest.dir=tmp_path
    batch_styles.transfer(src,dest,("cover",))
    title="Why AI Memory Needs a Cleanup"
    def shapes(y):
        plan=short_covers.plan(dest,"Video",[(0,2)],title,(1080,1920),
            {"artwork":{"x":0,"y":y,"scale":155}})
        assert plan["lines"]==["WHY AI","MEMORY","NEEDS A CLEANUP"]
        glyphs=short_covers.glyphs(plan)
        result=short_covers.geometry(plan,glyphs,{"icon":Image.new("RGBA",(10,10))})
        for name,props in plan["cfg"]["layers"].items():
            result[name].update(props)
        before=deepcopy(result)
        short_covers.place_artwork(result,plan)
        assert result["speaker"]==before["speaker"] and result["line1"]["gradient"]
        return [result["line"+str(i)] for i in range(3)]
    for matched in (False,True):
        neutral=shapes(0)
        if matched:
            layers=dest["decisions"]["Video"]["cover"]["layers"]
            width=max(row["w"] for row in neutral)
            for i,row in enumerate(neutral):
                layers.setdefault("line"+str(i),{})["scale"]=100*width/row["w"]
            neutral=shapes(0)
        for y in (-19,85):
            rows=shapes(y)
            intervals=[(r["y"]-r["h"]*r["scale"]/2,r["y"]+r["h"]*r["scale"]/2) for r in rows]
            assert intervals[0][0]>=3-1e-6 and intervals[-1][1]<=97+1e-6
            assert all(b<c for (_,b),(c,_) in zip(intervals,intervals[1:])),intervals
            shifts=[r["y"]-base["y"] for r,base in zip(rows,neutral)]
            assert max(shifts)-min(shifts)<1e-6
