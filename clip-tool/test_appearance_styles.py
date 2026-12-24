import copy
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

import appearance_styles as styles
import clip
import screen_edit


def project(directory):
    directory.mkdir(parents=True,exist_ok=True)
    p=clip.Proj(mode="vertical",duration=32,decisions={},resolved={})
    p.dir=directory
    for name,times in {"first":[(0,10)],"next":[(12,16),(23,27)],"locked":[(28,32)]}.items():
        p["resolved"][name]={"title":name,"segments":[dict(s=a,e=b) for a,b in times]}
        p["decisions"][name]={}
    return p


class AppearanceStyleTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory=Path(tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(clip,"APPDATA",self.directory/"settings").start()
        self.p=project(self.directory/"one")

    def test_update_reuses_name_and_rejects_stale_revisions(self):
        p=self.p
        p["caption_default"]={"enabled":True,"x":25,"y":19}
        first=styles.publish(p,"first",{"name":"speaker"})["styles"]["speaker"]
        with self.assertRaises(ValueError):styles.publish(p,"first",{"name":"jon"})
        p["decisions"]["first"]["caption"]={"y":81}
        revised=styles.publish(p,"first",{"name":"speaker","revision":first})["styles"]["speaker"]
        self.assertNotEqual(first,revised)
        with self.assertRaises(ValueError):styles.apply_request(p,"next",{"name":"speaker","revision":first})
        self.assertEqual(styles.choices(),{"speaker":revised})
        styles.apply_request(p,"next",{"name":"speaker","revision":revised})
        self.assertEqual(p["decisions"]["next"]["caption"]["y"],81)
        self.assertEqual(p["decisions"]["next"]["caption"]["x"],25)

    def test_match_existing_layers_and_scale_new_camera_to_kept_parts(self):
        p=self.p
        cam={"kind":"camera","id":"source-camera","crop":dict(x=.1,y=.2,w=.2,h=.2),
             "x":.8,"y":.8,"scale":.4,"start":2.5,"end":7.5,"shadow":17}
        p["decisions"]["first"]={"source_views":[cam],"footage":[{"id":"source","name":"original","start":1,"end":5,"x":.8,"radius":10}],
                                 "cover":{"enabled":True,"darkness":188,"text":"SOURCE"}}
        p["decisions"]["next"]={"cover":{"text":"My headline","frame":6,"manual_frame":True},
                                "footage":[{"id":"dest","name":"different","start":12,"end":13,"x":.3}],"title":"Own video"}
        p["decisions"]["locked"]={"appearance_locked":True,"caption":{"x":5}}
        before=copy.deepcopy(p["decisions"]["locked"])
        res=styles.apply_request(p,"first",{"all":True,"include_layout":True})
        self.assertEqual(res,{"applied":1,"locked":1})
        dest=p["decisions"]["next"]
        self.assertEqual(dest["cover"]["darkness"],188)
        self.assertEqual((dest["cover"]["text"],dest["cover"]["frame"],dest["title"]),("My headline",6,"Own video"))
        self.assertEqual(dest["footage"][0],dict(id="dest",name="different",start=12,end=13,x=.8,radius=10))
        self.assertEqual([(v["start"],v["end"]) for v in dest["source_views"]],[(14,25)])
        self.assertTrue(all(v["id"]!=cam["id"] and v["shadow"]==17 for v in dest["source_views"]))
        self.assertEqual(before,p["decisions"]["locked"])

    def test_draft_crop_overwrites_saved_layout_and_keeps_target_edits(self):
        p=self.p
        cam=dict(id="source",kind="camera",crop=dict(x=.1,y=.2,w=.3,h=.3),
                 x=.75,y=.8,scale=.45,radius=8,shadow=24,start=0,end=10,hidden=False)
        screen={**cam,"id":"display","kind":"screen","radius":4,"grade":{"temperature":20}}
        p["decisions"]["first"]["source_views"]=[cam,screen]
        draft={**cam,"crop":dict(x=.5,y=.5,w=.4,h=.4)}
        dest=p["decisions"]["next"]
        dest["source_views"]=[{**cam,"id":"kept","start":14,"end":16,"hidden":True,
                               "desktop":{"mode":"wallpaper"},"stretchX":2},
                              {**screen,"id":"screen","start":23,"end":27,"grade":{}}]
        p["decisions"]["locked"]["appearance_locked"]=True
        rev=styles.publish(p,"first",{"name":"Saved look","crop_draft":draft})["styles"]["Saved look"]
        styles.apply_request(p,"next",{"name":"Saved look","revision":rev})
        camera,display=dest["source_views"]
        self.assertEqual(camera,{**draft,"id":"kept","start":14,"end":16})
        self.assertEqual(display,{**screen,"id":"screen","start":23,"end":27})
        self.assertNotEqual(cam["crop"],draft["crop"])
        self.assertEqual(styles.choices(),{"Saved look":rev})
        result=styles.apply_request(p,"first",{"all":True,"include_layout":True,"crop_draft":{**draft,"crop":cam["crop"]}})
        self.assertEqual(result,{"applied":1,"locked":1})
        self.assertEqual(camera["crop"],cam["crop"])

    def test_preset_can_include_the_first_unlocked_camera(self):
        p=self.p
        view=dict(id="pending",kind="camera",crop=dict(x=0,y=0,w=.3,h=.3),
                  x=.5,y=.5,scale=.4,start=0,end=10)
        rev=styles.publish(p,"first",{"name":"First crop","crop_draft":view})["styles"]["First crop"]
        self.assertNotIn("source_views",p["decisions"]["first"])
        styles.apply_request(p,"next",{"name":"First crop","revision":rev})
        dest=p["decisions"]["next"]
        self.assertEqual(dest["view_frame"],[0,0,1])
        self.assertTrue(all(r["crop"]==view["crop"] for r in dest["source_views"]))
        self.assertEqual([(r["start"],r["end"]) for r in dest["source_views"]],[(12,27)])

    def test_saved_piece_missing_from_existing_track_is_created_once(self):
        p=self.p
        cam=dict(id="lower",kind="camera",crop=dict(x=.1,y=.2,w=.2,h=.2),
                 x=.5,y=.5,scale=.8,start=0,end=10)
        p["decisions"]["first"]["source_views"]=[cam,{**cam,"id":"top","scale":.2,"start":6.25,"end":8.75}]
        p["decisions"]["next"]["source_views"]=[{**cam,"id":"keep","scale":.6,"start":24,"end":26}]
        styles.apply_request(p,"first",{"all":True,"include_layout":True})
        rows=p["decisions"]["next"]["source_views"]
        self.assertEqual([(r["start"],r["end"],r["scale"]) for r in rows],[(12,27,.8),(24,26,.2)])
        before=copy.deepcopy(rows)
        styles.apply_request(p,"first",{"all":True,"include_layout":True})
        self.assertEqual(rows,before)
        self.assertEqual(rows[-1]["id"],"keep")

    def test_bulk_uses_live_settings_even_with_an_old_preset_selected(self):
        p=self.p
        p["decisions"]["first"]={"caption":{"enabled":True,"x":28}}
        rev=styles.publish(p,"first",{"name":"Brand"})["styles"]["Brand"]
        p["decisions"]["first"]["caption"].update(x=77,scale=130)
        p["decisions"]["next"]["caption"]={"enabled":False}
        p["decisions"]["locked"]["appearance_locked"]=True
        styles.apply_request(p,"first",{"all":True,"name":"Brand","revision":rev})
        self.assertEqual(p["decisions"]["next"]["caption"]["x"],77)
        self.assertEqual(p["decisions"]["next"]["caption"]["scale"],130)
        self.assertTrue(p["decisions"]["next"]["caption"]["enabled"])
        self.assertNotIn("caption",p["decisions"]["locked"])

    def test_assets_recover_after_source_job_and_originals_are_removed(self):
        p=self.p
        bitmap=p.dir/"background.png";Image.new("RGB",(24,16),"blue").save(bitmap)
        key=screen_edit.import_image(bitmap,p.dir/"backgrounds")
        music=p.dir/"song.mp3";music.write_bytes(b"portable track fixture")
        cube=p.dir/"grade.cube";cube.write_text("LUT_3D_SIZE 2\n"+"".join(f"{b} {g} {r}\n" for b in (0,1) for g in (0,1) for r in (0,1)))
        p["decisions"]["first"].update(desktop={"mode":"image","image":key},music_track=str(music),grade={"file":str(cube),"mix":.6},icon=str(bitmap))
        rev=styles.publish(p,"first",{"name":"Across projects"})["styles"]["Across projects"]
        shutil.rmtree(p.dir)
        other=project(self.directory/"two")
        styles.apply_request(other,"next",{"name":"Across projects","revision":rev})
        dest=other["decisions"]["next"]
        self.assertTrue((other.dir/"backgrounds"/(key+".png")).is_file())
        self.assertTrue(Path(dest["grade"]["file"]).is_file())
        self.assertTrue(Path(dest["icon"]).is_file())
        self.assertEqual(clip.music.selected(other,"next").read_bytes(),b"portable track fixture")

    def test_smart_bulk_copies_geometry_without_replacing_timeline(self):
        p=self.p
        view=dict(kind="camera",id="camera",crop=dict(x=.1,y=.1,w=.4,h=.4),x=.5,y=.75,scale=1,start=0,end=10,shadow=10)
        p["decisions"]["first"].update(title_style="classic",cx=.8,fx=.12,source_views=[view],
            cover={"layers":{"line1":{"color":"#ffaa00","x":44}}},
            motions=[dict(template="demo",id="a",placement=dict(x=.1,y=.2,scale=2))],
            footage=[dict(aiCard=True,id="source",x=.25,scale=.45,radius=20,entrance="fade",inSeconds=2)])
        target=p["decisions"]["next"]
        target.update(cx=.2,fx=.3,cover={"text":"Own","layers":{"line1":{"x":10}}},
            source_views=[dict(view,id="own",start=12,end=14,y=.3,shadow=0)],
            motions=[dict(template="demo",id="b",timing=[1,3],placement=dict(x=.7,y=.6,scale=1))],
            footage=[dict(aiCard=True,id="art",x=.7,inSeconds=.3)])
        styles.apply_request(p,"first",{"all":True})
        self.assertEqual((target["cx"],target["fx"],target["title_style"]),(.8,.12,"classic"))
        line=target["cover"]["layers"]["line1"]
        self.assertEqual((line["color"],line["x"]),("#ffaa00",44))
        self.assertEqual(target["cover"]["text"],"Own")
        self.assertEqual(target["source_views"],[dict(view,id="own",start=12,end=14,y=.75,radius=0)])
        self.assertNotIn("source_views",p["decisions"]["locked"])
        self.assertEqual(target["motions"][0]["timing"],[1,3])
        self.assertEqual(target["motions"][0]["placement"]["x"],.1)
        self.assertEqual(target["motions"][0]["placement"]["scale"],2)
        self.assertEqual(target["footage"][0],dict(aiCard=True,id="art",x=.25,scale=.45,inSeconds=.3,radius=20,entrance="fade"))

    def test_bulk_controls_preserve_locked_inherited_values(self):
        p=self.p
        p["caption_default"]={"enabled":True,"x":20}
        p["decisions"]["locked"]={"appearance_locked":True}
        pinned=styles.protected_for_bulk(p,"first",{"action":"captiondefault"})
        p["caption_default"]={"enabled":False,"x":80}
        p["decisions"].update(pinned)
        self.assertEqual(clip.captions.style(p,"locked")["x"],20)
        self.assertTrue(clip.captions.style(p,"locked")["enabled"])
        self.assertEqual(clip.captions.style(p,"next")["x"],80)


# PT_LINKED_VIEWS_V1
