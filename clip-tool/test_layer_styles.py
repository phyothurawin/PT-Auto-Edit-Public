import copy
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

import clip
import grading
import layer_styles
import screen_edit
import source_views


class LayerStylesTests(unittest.TestCase):
    def setUp(self):
        self.camera = dict(id="camera-1", kind="camera", start=2, end=6, hidden=False,
                           x=.8, y=.7, scale=.4, crop=dict(x=.6, y=.2, w=.3, h=.3),
                           radius=12, shadow=25, grade={"temperature":20},
                           desktop={"mode":"color","color":"#556677","padding":8})

    def test_stack_position_only_moves_matching_shots(self):
        screen=dict(self.camera,id="top",kind="screen",x=.42,y=.23)
        solo=dict(screen,id="solo",start=10,end=12,x=.5,y=.5)
        top=dict(screen,id="top2",start=12,end=16,x=.5,y=.25,crop=dict(x=0,y=0,w=.5,h=1))
        bottom=dict(self.camera,id="bottom",start=12,end=16,x=.5,y=.75)
        dest=[solo,top,bottom]
        p={"resolved":{"a":{},"b":{}},"decisions":{"a":{"source_views":[screen,self.camera]},"b":{"source_views":dest}}}
        layer_styles.apply_layout(p,"a",[screen,self.camera],lambda p,n:[(10,16)],style_only=True)
        self.assertEqual([(v["x"],v["y"]) for v in dest],[(.5,.5),(.42,.23),(.8,.7)])
        self.assertEqual([(v["start"],v["end"]) for v in dest],[(10,12),(12,16),(12,16)])
        self.assertEqual(top["crop"],dict(x=0,y=0,w=.5,h=1))

    def test_selected_destinations_keep_intervals_ids_visibility_and_other_tracks(self):
        camera = self.camera
        second = [{**camera,"id":"cam-a","start":12,"end":14,"hidden":True,"x":.2},
                  {**camera,"id":"cam-b","start":17,"end":20,"x":.1},
                  {**camera,"kind":"screen","id":"screen","x":.66}]
        project = {"decisions":{"first":{"source_views":[camera]}, "second":{"source_views":second}},
                   "resolved":dict.fromkeys(["first","second","third","fourth"])}
        layer_styles.apply_layout(project,"first",[camera],lambda p,n:[(10,14),(17,20)],["second","fourth"])
        self.assertEqual([r["x"] for r in second],[.8,.8,.66])
        self.assertEqual([(r["id"],r["start"],r["end"],r["hidden"]) for r in second[:2]],
                         [("cam-a",12,14,True),("cam-b",17,20,False)])
        new, = project["decisions"]["fourth"]["source_views"]
        self.assertEqual((new["start"],new["end"]),(10,20))
        self.assertNotEqual(new["id"],camera["id"])
        self.assertNotIn("third",project["decisions"])
        new["desktop"]["padding"]=0
        self.assertEqual(camera["desktop"]["padding"],8)

    def test_unlock_relock_and_split_keep_visual_settings(self):
        camera = self.camera
        request=copy.deepcopy(camera)
        del request["desktop"],request["grade"]
        request["crop"]["x"]=.4
        rows=source_views.edit([camera],"viewset",request,9)
        pieces=source_views.edit(rows,"viewsplit",{"id":camera["id"],"new_id":"tail","at":4},9)
        self.assertEqual([(v["start"],v["end"]) for v in pieces],[(2,4),(4,6)])
        for view in pieces:
            self.assertEqual(view["crop"]["x"],.4)
            self.assertEqual(view["grade"],camera["grade"])
            self.assertEqual(view["desktop"]["color"],"#556677")

    def test_style_recovers_background_in_another_project(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);project=root/"first";dest=root/"second";library=root/"styles"
            image=root/"photo.png"; Image.new("RGB",(32,16),"red").save(image)
            key=screen_edit.import_image(image,project/"backgrounds")
            value={**self.camera, "desktop":{"mode":"image","image":key}}
            request={"group":"camera","name":"Speaker card"}
            layer_styles.preset(library,project,{**request,"value":value})
            shutil.rmtree(project);image.unlink()
            reloaded=layer_styles.preset(library,dest,request)
            self.assertEqual(reloaded,value)
            with Image.open(dest/"backgrounds"/(key+".png")) as recovered:
                self.assertEqual(recovered.size,(32,16))

    def test_saved_look_includes_the_imported_lut_after_the_original_moves(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); cube=root/"client.cube"; store=root/"app"
            cube.write_text("LUT_3D_SIZE 2\n"+"".join(f"{b} {g} {r}\n" for b in (0,1) for g in (0,1) for r in (0,1)))
            request={"group":"look","name":"Client colors"}
            layer_styles.preset(store,root/"one",{**request,"value":{"file":str(cube),"mix":.5}})
            cube.unlink()
            value=layer_styles.preset(store,root/"two",request)
            self.assertEqual(Path(value["file"]).parent,store/"color-luts")
            self.assertEqual(grading.table(*grading.signature(value))[0,0,32].tolist(),[128,0,128])

    def test_shared_cube_order_lut_strength_and_master_dimensions(self):
        with TemporaryDirectory() as tmp:
            cube=Path(tmp)/"swap.cube"
            cube.write_text("LUT_3D_SIZE 2\n"+"".join(f"{b} {g} {r}\n" for b in (0,1) for g in (0,1) for r in (0,1)))
            cfg=grading.clean({"file":str(cube),"mix":.5})
            rgb=grading.table(*grading.signature(cfg))
            np.testing.assert_allclose(rgb[0,0,32],[128,0,128],atol=1)
            zero=grading.clean({"file":str(cube),"mix":0})
            self.assertEqual(zero["file"],str(cube))
            self.assertEqual(grading.chain(zero,Path(tmp)),"")
            self.assertEqual(clip.long_export_size({"width":3840,"height":2160,"mode":"vertical"}),(1920,1080))
            for mode,expected in (("landscape",(3840,2160)),("vertical",(3840,2160))):
                project=dict(width=3840,height=2160,mode=mode,source_master=True,live_frame="fit")
                self.assertEqual(clip.desktop_size(project),expected)
        with self.assertRaises(ValueError):grading.clean({"exposure":float("nan")})

    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg is required")
    def test_transparent_graphics_keep_exact_alpha_after_lut_and_sharpen(self):
        with TemporaryDirectory() as tmp:
            directory=Path(tmp)
            picture=np.empty((8,8,4),dtype=np.uint8);picture[:]=[105,90,60,255]
            picture[:,:,3]=np.arange(8)*32
            path=directory/"ink.png";Image.fromarray(picture).save(path)
            chain=grading.chain({"exposure":30,"sharpen":50},directory)
            graph,label=grading.transparent_layer("","0:v",chain,"graded")
            raw=subprocess.check_output(["ffmpeg","-loglevel","error","-i",str(path),"-filter_complex_threads","1",
                                         "-filter_complex",graph[1:],"-map",f"[{label}]","-frames:v","1","-threads","1",
                                         "-f","rawvideo","-pix_fmt","rgba","-"])
            result=np.frombuffer(raw,np.uint8).reshape(8,8,4)
            np.testing.assert_array_equal(result[:,:,3],picture[:,:,3])
            self.assertGreater(result[4,4,0],picture[4,4,0])


if __name__ == "__main__":
    unittest.main()
