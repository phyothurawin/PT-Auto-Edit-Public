from copy import deepcopy

import pytest

import appearance_styles as styles
import clip
import detail_switches as switches
from test_appearance_styles import project


def test_muting_is_per_clip_and_reversible(tmp_path):
    p=project(tmp_path/"edits")
    p["lut"]={"file":"legacy.cube"}
    row=p["decisions"]["first"]
    row.update(grade={"exposure":.3}, shared_fx=[{"kind":"blur"}], layer_grades={"captions":{"vignette":25}},
               source_views=[{"id":"camera","grade":{"tint":10}}], motions=[{"id":"one"}],
               footage=[{"id":"overlay","aiCard":{"version":1}},{"id":"insert","target":"screen"}])
    original=deepcopy(row)
    for key in ("look","motions","aicard"):switches.set_enabled(row,key,False)
    state=switches.render_project(p,["first"])
    muted=state["decisions"]["first"]
    assert clip.clip_grade(state,"first")==muted["lut"]==muted["layer_grades"]=={}
    assert muted["motions"]==muted["shared_fx"]==[]
    assert muted["source_views"]==[{"id":"camera","grade":{}}]
    assert muted["footage"]==[{"id":"insert","target":"screen"}]
    assert state.dir==p.dir and state["decisions"]["next"] is p["decisions"]["next"]
    for key in ("look","motions","aicard"):switches.set_enabled(row,key,True)
    assert switches.render_project(p,["first"]) is p
    assert {k:row[k] for k in original}==original


def test_motion_switch_restores_spoken_captions(tmp_path,monkeypatch):
    p=project(tmp_path/"edits")
    monkeypatch.setattr(clip,"words_of",lambda _:[["Hello",.1,.9]])
    p["decisions"]["first"]["caption"]={"enabled":True}
    m=[{"caption_windows":[[0,1]]}]
    assert not clip.caption_rows(p,"first",m)
    switches.set_enabled(p["decisions"]["first"],"motions",False)
    assert clip.caption_rows(p,"first",m)[0][-1]=="Hello"


def test_native_switches_bulk_and_retained_music(tmp_path):
    p=project(tmp_path/"edits")
    row=p["decisions"]["first"]
    row.update(caption={"font":"Georgia"},cover={"text":"Keep this","frame":1.2},hidden_tracks=["title","graphic"])
    track=tmp_path/"bed.mp3";track.write_bytes(b"fixture")
    row["music_track"]=str(track)
    for key in switches.FEATURES:
        switches.set_enabled(row,key,True)
    for key in ("music","look","motions","cover"):switches.set_enabled(row,key,False)
    assert not row["hidden_tracks"] and row["caption"]=={"enabled":True,"font":"Georgia"}
    assert row["cover"]["text"]=="Keep this" and row["cover"]["frame"]==1.2 and row["cover_switch_set"]
    p["decisions"]["locked"]["appearance_locked"]=True
    # Style-only application preserves the destination's audio and switches.
    styles.apply_request(p,"first",{"all":True})
    assert "detail_switches" not in p["decisions"]["next"]
    assert "music_track" not in p["decisions"]["next"]
    styles.apply_request(p,"first",{"all":True,"include_layout":True})
    dest=p["decisions"]["next"]
    assert dest["detail_switches"]==row["detail_switches"] and dest["music_off"]
    assert dest["music_track"]==str(track) and dest["cover_switch_set"] and not dest["cover"]["enabled"]
    assert "detail_switches" not in p["decisions"]["locked"]
    switches.set_enabled(dest,"music",True)
    assert clip.music.selected(p,"next")==track
    with pytest.raises(ValueError):switches.validate(p,"first",{"feature":"oops","enabled":False})


@pytest.mark.parametrize("count",[1,2,3])
def test_auto_icons_fit_after_group_transform_even_with_inherited_placements(count):
    import math
    from PIL import Image
    import short_covers as covers
    p={"width":1080,"height":1920,"fps":30,"decisions":{},"cover_default":{
        "artwork":{"x":85,"y":-75,"scale":555},"layers":{"icon":{"x":-21,"rotation":56}}}}
    plan=covers.plan(p,"first",[(0,4)],"Test",(1080,1920))
    images={k:Image.new("RGBA",size,"white") for k,size in zip(covers.ICON_SLOTS[:count],[(300,80),(70,300),(150,150)])}
    shapes=covers.geometry(plan,covers.glyphs(plan),images)
    covers.place_artwork(shapes,plan)
    for k in images:
        s=shapes[k];r=math.radians(s["rotation"])
        w=s["w"]*1080*s["scale"]/100;h=s["h"]*1920*s["scale"]/100
        dx=(abs(w*math.cos(r))+abs(h*math.sin(r)))/2+3*s["glow"]
        dy=(abs(w*math.sin(r))+abs(h*math.cos(r)))/2+3*s["glow"]
        assert dx<=s["x"]*10.8<=1080-dx and dy<=s["y"]*19.2<=1920-dy


def test_deliberate_off_edge_icon_survives_render():
    from PIL import Image
    import short_covers as covers
    p={"width":1080,"height":1920,"fps":30,"decisions":{"one":{"cover":{
        "layers":{"icon":{"x":0,"y":50,"scale":135,"rotation":0,"glow":0}}}}}}
    plan=covers.plan(p,"one",[(0,2)],"Title",(1080,1920))
    assert plan["cfg"]["free_icon_placements"]==["icon"]
    ink=covers.compose(plan,[None,None],{"icon":Image.new("RGBA",(80,80),"red")},(180,320),ink_only=True)
    assert ink.getpixel((0,160))==(255,0,0,255)
    assert ink.getpixel((30,160))[3]==0
    assert not covers.settings({"snapshot":"a"*64})["fit_auto_icons"]
