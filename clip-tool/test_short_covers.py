import unittest
from io import BytesIO
from unittest.mock import patch
from PIL import Image, ImageDraw

import captions
import clip
import cover_review
import short_covers as covers
import titlecard


class ShortCoverTests(unittest.TestCase):
    def test_title_icon_normalization(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            file = Path(tmp)/"icon.png"
            for border in (0,30):
                src = Image.new("RGBA",(100+2*border,50+2*border))
                src.paste("red",(border,border,border+100,border+50))
                src.save(file)
                tile = titlecard.logo_tile(str(file),120,120,"",normalize=True)
                self.assertEqual(tile.getbbox(),(0,60,120,120))

    def test_icon_scale_is_independent_of_title_scale(self):
        d = dict(cs=.8,csx=1.5,csy=1.25,isize=.25,isx=.9,isy=1.1)
        p = {"decisions":{"sample":d}}
        for overrides in (None,{"size":".25","isx":".9","isy":"1.1"}):
            size,_,_,sx,sy = clip.title_icon_opts(p,"sample",overrides)
            self.assertAlmostEqual(size*sx*d["cs"]*d["csx"],.25*.9)
            self.assertAlmostEqual(size*sy*d["cs"]*d["csy"],.25*1.1)

    def test_icon_stays_above_fixed_title(self):
        for style in ("gold","classic"):
            for canvas in ((1080,1920),(1920,1080)):
                w,h=canvas
                plain=titlecard.render("Build Apps With This Repo",style=style,canvas=canvas)
                top=plain.getbbox()[1]
                for inset in (0,round(h*.18)):
                    with patch.object(titlecard,"logo_tile",side_effect=lambda icon,w,h,title,**kwargs: Image.new("RGBA",(w,h),"red")):
                        card=titlecard.render("Build Apps With This Repo","test",style=style,canvas=canvas,inset=inset)
                    # Undo the internal offset just as preview and export do.
                    self.assertEqual(card.crop((0,top+inset,w,h)).tobytes(),plain.crop((0,top,w,h-inset)).tobytes())
                    icon=card.crop((0,0,w,top+inset)).getbbox()
                    self.assertGreater(icon[1],0)
                    self.assertLessEqual(abs(icon[0]+icon[2]-w),1)
                    self.assertLessEqual(abs(top+inset-icon[3]),4)

    def test_connected_two_line_title_and_reference_gold(self):
        text="Vibe Code With AI In 30 Steps"
        face=titlecard.font(titlecard.POP,66)
        self.assertEqual(titlecard.two_lines(text.upper(),face,873),["VIBE CODE WITH","AI IN 30 STEPS"])
        for style in ("classic","gold"):
            img=titlecard.render(text,style=style)
            colors=img.getcolors(img.width*img.height)
            self.assertTrue(any(rgb[:3]==(249,204,3) for _,rgb in colors)==(style=="gold"))
            self.assertLessEqual(len(titlecard.two_lines("a long line\nwith loads more words\nand more",face,400)),2)

    def test_opening_keeps_product_phrases_and_frame_inside_cut(self):
        title="Vibe Code With AI In 30 Steps"
        self.assertEqual(covers.words_and_focus(title,-1)[0],["VIBE","CODE","WITH AI IN 30 STEPS"])
        self.assertEqual(covers.words_and_focus("Learn Claude Code Today",2)[0][1],"CLAUDE CODE")
        p=dict(mode="vertical",width=1920,height=1080,fps=25,decisions={"a":{"cover":{"frame":.99,"layout":"split"}}})
        plan=covers.plan(p,"a",[(53,53.07)],title,(1080,1920))
        self.assertEqual(plan["frame"],.04)
        self.assertEqual(plan["layout"],"portrait")
        self.assertTrue(plan["notes"])

    def test_optional_sidecars_and_caption_text(self):
        self.assertFalse(clip.wants_srt({"mode":"vertical"}))
        self.assertTrue(clip.wants_srt({"mode":"landscape"}))
        self.assertTrue(clip.wants_srt({"mode":"vertical","export_srt_by_mode":{"vertical":True}}))
        original=[("Hello,",.1,.4),("world!",.4,.8)]
        rows=captions.groups(original,[(0,1)],{**captions.DEFAULT,"remove_punctuation":True},{})
        self.assertEqual(rows[0],[.1,.8,.1,.8,"Hello world"])
        self.assertEqual(original[0][0],"Hello,")

    def test_face_overlap_review_uses_actual_opaque_art(self):
        buf=BytesIO();Image.new("RGB",(90,160)).save(buf,"JPEG")
        art=Image.new("RGBA",(180,320));ImageDraw.Draw(art).rectangle((30,20,100,53),fill="white")
        ink=BytesIO();art.save(ink,"PNG")
        for box,expected in [((.2,.1,.4,.25),"cover a face"),((.2,.55,.4,.25),"")]:
            cover_review.check.cache_clear()
            with patch.object(cover_review,"faces",return_value=[box]):
                actual=cover_review.check(buf.getvalue(),ink.getvalue())
                if expected:self.assertIn(expected,actual)
                else:self.assertEqual(actual,"")

    def test_editable_layers_do_not_reflow_when_icon_is_removed(self):
        p=dict(width=1920,height=1080,fps=30,decisions={})
        plan=covers.plan(p,"clip",[(10,11)],"Learn With AI Today",(1080,1920))
        self.assertAlmostEqual(plan["end"],3/30)
        plan["cfg"]=covers.settings(dict(frame=.7,darkness=175,reach=300,
            layers={"line1":{"x":12,"y":-15,"scale":310,"color":"#112233"},
                    "icon":{"rotation":28,"glow":6,"shadow":8}}))
        icon=Image.new("RGBA",(70,25),"red")
        glyph=covers.glyphs(plan)
        with_icon=covers.geometry(plan,glyph,icon)
        without=covers.geometry(plan,glyph,None)
        for name in ("line0","line1","line2","speaker"):
            self.assertEqual(with_icon[name],without[name])
        self.assertEqual(covers.gradient(plan["cfg"]).getpixel((0,0))[-1],255)
        self.assertEqual(covers.gradient({"reach":0,"darkness":175}).getbbox(),None)
        # The title art keeps identical positions and color when only the icon toggles.
        clean=covers.compose(plan,None,None,(270,480),ink_only=True)
        decorated=covers.compose(plan,None,icon,(270,480),ink_only=True)
        self.assertEqual(clean.crop((0,90,270,480)).tobytes(),decorated.crop((0,90,270,480)).tobytes())

    def test_image_layer_uses_icon_controls_and_composes(self):
        import tempfile
        from pathlib import Path
        p=dict(width=1920,height=1080,fps=30,decisions={})
        plan=covers.plan(p,"clip",[(0,1)],"Learn With AI Today",(1080,1920))
        plan["cfg"]=covers.settings({"image":"a"*64,
            "layers":{"image":{"rotation":15,"shadow":2,"glow":3,"glow_color":"#112233"}}})
        self.assertEqual(plan["cfg"]["image"],"a"*64)
        self.assertEqual(plan["cfg"]["layers"]["image"]["glow_color"],"#112233")
        art=Image.new("RGBA",(200,100),(255,0,0,255))
        with_image=covers.geometry(plan,covers.glyphs(plan),None,art)
        without=covers.geometry(plan,covers.glyphs(plan),None)
        self.assertEqual(with_image["image"]["x"],50)
        self.assertEqual(with_image["image"]["y"],50)
        for name in ("line0","line1","line2","icon","speaker"):
            self.assertEqual(with_image[name],without[name])
        ink=covers.compose(plan,None,None,(270,480),ink_only=True,image=art)
        self.assertEqual(ink.getpixel((135,240))[:3],(255,0,0))
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"logo.png";art.save(source)
            folder=Path(tmp)/"cover-icons"
            key=covers.import_icon(str(source),folder)
            plan["cfg"]["image"]=key
            loaded=covers.image_image(plan,folder)
            self.assertEqual(loaded.size,(200,100))
            import still_frame
            from argparse import Namespace
            layers=still_frame.editor_layers(Namespace(out=tmp,folder=tmp),p,"clip",plan,False)
            self.assertTrue(layers["sprites"]["image"].startswith("data:image/png;base64,"))
            self.assertEqual(layers["shapes"]["image"]["x"],50)
        with self.assertRaises(ValueError):
            covers.settings({"image":"../logo.png"})
        with self.assertRaises(ValueError):
            covers.settings({"layers":{"sticker":{}}})

    def test_artwork_moves_and_scales_all_title_and_icon_layers_only(self):
        import copy
        p=dict(width=180,height=320,fps=24,decisions={})
        plan=covers.plan(p,"clip",[(0,2)],"Learn With AI Today",(180,320),
                         {"artwork":{"x":8,"y":-4,"scale":150}})
        shapes=covers.geometry(plan,covers.glyphs(plan),None)
        shapes["icon3"].update(x=27,y=12,rotation=40,shadow=4,glow=8)
        before=copy.deepcopy(shapes)
        covers.place_artwork(shapes,plan)
        self.assertEqual(shapes["speaker"],before["speaker"])
        ax,ay=plan["artwork_anchor"]
        for k in (*covers.ICON_SLOTS,"line0","line1","line2"):
            self.assertAlmostEqual(shapes[k]["x"],ax+8+1.5*(before[k]["x"]-ax))
            self.assertAlmostEqual(shapes[k]["y"],ay-4+1.5*(before[k]["y"]-ay))
            self.assertEqual(shapes[k]["scale"],150)
        self.assertEqual([shapes["icon3"][k] for k in ("rotation","glow","shadow")],[40,12,6])
        with self.assertRaises(ValueError):covers.artwork_placement({"scale":-5})

    def test_editing_the_capture_does_not_decode_again(self):
        import tempfile
        from argparse import Namespace
        from pathlib import Path
        import still_frame
        with tempfile.TemporaryDirectory() as tmp:
            args=Namespace(out=tmp,folder=tmp)
            p=clip.Proj(mode="vertical",width=180,height=320,fps=24,decisions={},resolved={"one":{}})
            plan=covers.plan(p,"one",[(0,1)],"One title",(180,320))
            data=covers.encode_image(Image.new("RGB",(180,320)))
            with patch.object(clip,"clip_key",return_value="source"),patch.object(still_frame,"render",return_value=data) as capture:
                still_frame.editor_sheet(args,p,"one",plan)
                plan["cfg"].update(darkness=160,layers={"speaker":{"x":-42,"scale":190}})
                still_frame.editor_sheet(args,p,"one",plan)
                self.assertEqual(capture.call_count,1)
                plan["frame"]=.5
                still_frame.editor_sheet(args,p,"one",plan)
                self.assertEqual(capture.call_count,2)
                self.assertEqual(len(list((Path(tmp)/".cache"/"cover-frames").glob("*.png"))),2)


def test_persistent_shared_cover_darkness_and_precedence(tmp_path,monkeypatch):
    import clip
    import short_covers
    import pytest
    monkeypatch.setattr(clip,"APPDATA",tmp_path)
    def project():
        return clip.Proj(decisions={"a":{}},**clip.new_cover_defaults())
    assert short_covers.for_clip(project(),"a")["darkness"]==170
    for amount in (0,235.5):
        short_covers.save_darkness_default(tmp_path,amount)
        assert short_covers.for_clip(project(),"a")["darkness"]==amount
    with pytest.raises(ValueError):short_covers.save_darkness_default(tmp_path,float("nan"))
    p=project()
    assert short_covers.for_clip(p,"a")["darkness"]==235.5
    p["cover_default"]["darkness"]=140
    p["decisions"]["a"]["cover"]={"darkness":90}
    assert short_covers.for_clip(p,"a")["darkness"]==90
    assert short_covers.for_clip(p,"b")["darkness"]==140
    assert short_covers.for_clip(p,"a",{"darkness":0})["darkness"]==0


def test_export_preview_for_png_only_cover_preserves_opening(tmp_path):
    import clip
    p=clip.Proj(mode="vertical",cover_default={"enabled":True},
                decisions={"one":{"cover":{"enabled":False,"darkness":222}},"two":{}})
    p.dir=tmp_path
    projected=clip.standalone_cover_project(p,"one")
    assert projected.dir==p.dir
    assert clip.cover_enabled(projected,"one") and not clip.cover_enabled(p,"one")
    assert projected["decisions"]["one"]["cover"]["darkness"]==222
    assert not clip.cover_enabled(p,"two")  # The project preference alone creates no cover.


def test_rounded_icon_defaults_and_alpha(tmp_path):
    import pytest
    p=dict(width=1080,height=1920,fps=30,decisions={})
    plan=covers.plan(p,"clip",[(0,2)],"Test",(1080,1920))
    tile=Image.new("RGBA",(80,40),"white")
    tile.putpixel((40,20),(255,255,255,0))
    shapes=covers.geometry(plan,covers.glyphs(plan),dict.fromkeys(covers.ICON_SLOTS,tile))
    assert [shapes[k]["roundness"] for k in covers.ICON_SLOTS]==[18]*3
    rounded=covers.rounded_icon(tile,50)
    assert rounded.getpixel((0,0))[3]==rounded.getpixel((40,20))[3]==0
    assert rounded.getpixel((40,0))[3]==255 and tile.getpixel((0,0))[3]==255
    assert covers.rounded_icon(tile,0) is tile
    assert covers.settings({"layers":{"icon":{"roundness":0},"icon2":{"roundness":25},"icon3":{"roundness":50}}})["layers"]["icon2"]["roundness"]==25
    with pytest.raises(ValueError):covers.settings({"layers":{"icon":{"roundness":60}}})
    source=tmp_path/"Square.png";tile.save(source)
    inherited=covers.icon_image(plan,str(source),tmp_path)
    assert inherited.getpixel((0,0))[3]==255
    assert titlecard.logo_tile(str(source),384,384,"Test").getpixel((0,0))[3]==0


def test_scrubbing_saved_frame_uses_source_timestamps_and_reuses_picture(tmp_path,monkeypatch):
    from argparse import Namespace
    import frame_times,still_frame
    a=Namespace(out=str(tmp_path),folder=str(tmp_path))
    src=tmp_path/"v.mp4";src.touch()
    p=clip.Proj(source=str(src),duration=2,width=90,height=160,mode="vertical",resolved={"c":{}},decisions={})
    monkeypatch.setattr(clip,"load",lambda _:p)
    monkeypatch.setattr(clip,"eff_segs",lambda *_:[(.5,1)])
    monkeypatch.setattr(clip,"blurs",lambda *_:[])
    times=[0,.032,.142,.35,.47,.78,1.44]
    monkeypatch.setattr(frame_times,"nearby",lambda *args:times)
    seen=[]
    def picture(project,t):
        seen.append(t)
        return covers.encode_image(Image.new("RGB",(10,10),(round(t*100),0,0)))
    monkeypatch.setattr(still_frame,"raw_still",picture)
    def step(t,n):return still_frame.capture_timeline(a,dict(clip="c",source=t,step=n))
    start=step(.142,0)
    next_frame=step(.142,1)
    assert next_frame["source_time"]==.35
    assert step(.35,-1)["capture"]==start["capture"]
    assert seen==[.142,.35]
    assert step(.142,-5)["at_start"] and step(.35,5)["at_end"]
    assert still_frame.capture_path(a,next_frame["capture"],keep=True).parent.name=="cover-captures"


def test_saved_cover_follows_main_title(tmp_path,monkeypatch):
    check_approved_cover(tmp_path,monkeypatch,"")


def test_custom_cover_keeps_its_own_title(tmp_path,monkeypatch):
    check_approved_cover(tmp_path,monkeypatch,"Cover only")


def check_approved_cover(tmp_path,monkeypatch,custom):
    from argparse import Namespace
    import smart_cover,still_frame
    project=clip.Proj(mode="vertical",width=90,height=160,fps=25,resolved={"c":{}},decisions={"c":{}})
    project.dir=tmp_path
    args=Namespace(out=str(tmp_path),folder=str(tmp_path))
    monkeypatch.setattr(clip,"eff_segs",lambda *_:[(1.,3.)])
    monkeypatch.setattr(clip,"card_title",lambda *_:"Original title")
    icon=tmp_path/"title.png";Image.new("RGBA",(20,20),"orange").save(icon)
    monkeypatch.setattr(clip,"card_icon",lambda *_:str(icon))
    clean=Image.new("RGB",(90,160),"plum")
    with patch.object(still_frame,"editor_sheet",return_value=(None,clean)):
        cfg=still_frame.freeze_cover(args,project,"c",covers.settings({"enabled":True,"frame":.64,"text":custom}))
    project["decisions"]["c"]["cover"]=cfg
    plan=clip.cover_plan(project,"c",prepare=True)
    def appearance():
        plan=clip.cover_plan(project,"c",prepare=True)
        return covers.compose(plan,still_frame.editor_sheet(args,project,"c",plan),
            still_frame.cover_icons(args,project,"c",plan),(90,160)).tobytes()
    before=appearance()
    monkeypatch.setattr(clip,"eff_segs",lambda *_:[(12.,13.)])
    monkeypatch.setattr(clip,"card_title",lambda *_:"Changed title")
    monkeypatch.setattr(smart_cover,"frame",lambda *_: (_ for _ in ()).throw(AssertionError("auto frame ran")))
    monkeypatch.setattr(smart_cover,"auto_icons",lambda *_: (_ for _ in ()).throw(AssertionError("auto icons ran")))
    icon.unlink()
    source=tmp_path/"new.mp4";source.touch();project["source"]=str(source)
    project["headline_fill"]={**covers.HEADLINE_FILL,"color":"#ffffff"}
    assert (appearance()==before)==bool(custom)
    updated=clip.cover_plan(project,"c",prepare=True)
    assert " ".join(filter(None,updated["lines"]))==(custom or "Changed title").upper()
    assert updated["saved_sheet"]==plan["saved_sheet"] and updated["cfg"]["snapshot"]==cfg["snapshot"]
    assert plan["cfg"]["manual_icons"] and plan["cfg"]["manual_frame"]
    assert plan["cfg"]["text"]==custom and plan["cfg"]["icon"]!="inherit"


def test_legacy_saved_wording_follows_known_titles_and_keeps_custom_copy():
    for text,linked in [("Original",True),("Previous edit",True),("Cover-only wording",False)]:
        decision={"cover":{"snapshot":"f"*64,"text":text},"log":[{"action":"meta","title":"Previous edit"}]}
        covers.recover_title_link(decision,"Current","Original")
        assert decision["cover"]["text"]==("" if linked else text)
        assert decision["cover"]["text_source"]==("clip" if linked else "custom")
        covers.recover_title_link(decision,text,text)
        assert decision["cover"]["text"]==("" if linked else text)


def test_legacy_explicit_cover_copy_can_match_a_former_title():
    row={"cover":{"snapshot":"d"*64,"text":"Planned title"},"log":[
        {"action":"meta","title":"New title"},
        {"action":"cover","value":{"text":"Planned title"}}]}
    covers.recover_title_link(row,"New title","Planned title")
    assert row["cover"]["text_source"]=="custom" and row["cover"]["text"]=="Planned title"


def test_preview_picture_stored_once_and_promoted_on_save(tmp_path,monkeypatch):
    from argparse import Namespace
    import pytest
    import still_frame
    from PIL.PngImagePlugin import PngInfo
    a=Namespace(out=str(tmp_path),folder=str(tmp_path))
    project=clip.Proj(mode="vertical",duration=2,resolved={"clip":{}},decisions={})
    monkeypatch.setattr(clip,"load",lambda _:project)
    monkeypatch.setattr(clip,"eff_segs",lambda *_:[(.4,1)])
    buf=BytesIO()
    meta=PngInfo()
    meta.add_text("ignored","private editor metadata")
    Image.new("RGB",(90,160),"navy").save(buf,"PNG",pnginfo=meta)
    data=buf.getvalue()
    first=still_frame.store_preview(a,"clip",.5,data)
    assert still_frame.store_preview(a,"clip",1.75,data)["capture"]==first["capture"]
    path=still_frame.capture_path(a,first["capture"])
    assert path.parent.name=="cover-scrub"
    with Image.open(path) as picture:
        assert picture.getpixel((0,0))==(0,0,128) and "ignored" not in picture.info
    assert still_frame.capture_path(a,first["capture"],keep=True).parent.name=="cover-captures"
    for name,t in [("missing",.5),("clip",float("nan")),("clip",2.5)]:
        with pytest.raises(ValueError):still_frame.store_preview(a,name,t,data)
    with pytest.raises(OSError):still_frame.store_preview(a,"clip",0,b"not a PNG")
    large=covers.encode_image(Image.new("RGB",(541,1)))
    with pytest.raises(ValueError):still_frame.store_preview(a,"clip",0,large)


def test_clear_cover_frames_obey_masks_across_kept_segments():
    import pytest, smart_cover
    row={"blurs":[{"t0":11,"t1":12,"timed":True}],
         "link_covers":[{"start":30,"end":31,"scope":"second"},{"start":31,"end":33,"scope":"elsewhere"}],
         "shared_fx":[{"kind":"lensblur","start":32,"end":33}],
         "footage":[{"start":33,"end":34,"exit":"blur","outSeconds":.4}]}
    p=clip.Proj(fps=25,decisions={"c":row},resolved={"c":{"segments":[
        {"s":10,"e":13},{"s":30,"e":34,"link_scope":"second"}]}})
    clear=smart_cover.clear_ranges(p,"c")
    assert len(clear)==4
    for actual,expected in zip(clear,[(0,.96),(2.04,2.96),(4.04,4.96),(6.04,6.56)]):
        assert actual==pytest.approx(expected)
    samples=smart_cover.clear_samples(p,"c")
    assert len(samples)==6
    for elapsed,source in samples:
        assert any(lo<=elapsed<hi for lo,hi in clear)
        assert source==pytest.approx((10 if elapsed<3 else 27)+elapsed)
    row["blurs"]=[{"t0":10.5,"t1":11.5}]
    assert smart_cover.clear_ranges(p,"c")[0][0]>3
    row["blurs"]=[{"space":"canvas"}]
    assert smart_cover.clear_samples(p,"c")==[]


def test_concurrent_manual_cover_save_wins_over_generation(tmp_path,monkeypatch):
    import server, smart_cover
    source=tmp_path/"source.mp4";source.touch()
    p=clip.Proj(source=str(source),mode="vertical",decisions={"c":{}},
                resolved={"c":{"segments":[{"s":3,"e":4}]}})
    p.dir=tmp_path
    monkeypatch.setattr(clip,"load",lambda _:p)
    monkeypatch.setattr(clip,"clip_key",lambda *_:"version")
    monkeypatch.setattr(clip,"card_icon",lambda *_:None)
    calls=[]
    def generated(*_):
        calls.append(True)
        p["decisions"]["c"]["cover"]={"snapshot":"f"*64}
        return {"snapshot":"b"*64}
    monkeypatch.setattr(smart_cover,"generate",generated)
    monkeypatch.setattr(server,"decide",lambda *_: (_ for _ in ()).throw(AssertionError("overwrote manual cover")))
    assert server.generate_missing_cover(None,"c")=={"created":False}
    assert server.generate_missing_cover(None,"c")=={"created":False}
    assert len(calls)==1
    assert p["decisions"]["c"]["cover"]=={"snapshot":"f"*64}
