"""Exercise the output of Clip Tool with both plan kinds and real portrait media."""
from argparse import Namespace
from pathlib import Path
import subprocess

import numpy as np
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

import clip

CASES = [
    ("landscape", "180x320", False, (1080,1920)),
    ("vertical", "180x320", False, (1080,1920)),
    ("landscape", "150x320", False, (1080,1920)),
    ("landscape", "320x180", True, (1080,1920)),
    ("landscape", "320x180", False, (1920,1080)),
    ("vertical", "320x180", False, (1920,1080)),
    ("landscape", "320x240", False, (1920,1080)),
]
class RecordingCanvasTests(unittest.TestCase):
    def test_rendered_canvas_and_edges(self):
        for mode, geometry, rotate, expected in CASES:
            with self.subTest(mode=mode, geometry=geometry, rotate=rotate), TemporaryDirectory() as tmp:
                with patch.object(clip, "APPDATA", Path(tmp)/"prefs"):
                    self.check_recording(Path(tmp), mode, geometry, rotate, expected)

    @staticmethod
    def check_recording(tmp_path, mode, geometry, rotate, expected):
        w,h=map(int,geometry.split("x"))
        # Uniform green at the outer edges; a red center marker reveals changes in scale.
        gutter=10 if (w,h)==(180,320) else 0
        top=38 if geometry=="320x240" else 0
        vf=f"color=lime:s={w-2*gutter}x{h-2*top}:r=8:d=1,drawbox=x=(iw-24)/2:y=(ih-24)/2:w=24:h=24:c=red:t=fill,pad={w}:{h}:{gutter}:{top}"
        source=tmp_path/"Live.mp4"
        raw=tmp_path/("sensor.mp4" if rotate else source.name)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",vf,"-f","lavfi","-i","sine=d=1",
                        "-threads","1","-c:v","libx264","-c:a","aac",str(raw)],check=True)
        if rotate:
            subprocess.run(["ffmpeg","-v","error","-display_rotation","90","-i",str(raw),"-c","copy",str(source)],check=True)
        a=Namespace(folder=str(tmp_path),source=str(source),out=str(tmp_path/"project"),dest=str(tmp_path/"render"),
                    srt=None,clips="Topic",current=True,threads=2,force=False,no_xml=True,nvenc=False,copy=None)
        clip.cmd_new(a,register=False)
        p=clip.load(a)
        p.update(mode=mode,resolved={"Topic":dict(flags=[],needs_call=[],why="",applied=[],segments=[
            dict(s=0,e=.75,flags=[],first="a",last="b")])},decisions={"Topic":dict(card=False,intro_zoom=False)})
        clip.save(a,p)
        p=clip.load(a)
        assert clip.desktop_size(p)==clip.export_size(p,"Topic")==expected
        assert not clip.copy_ok(p,"Topic")  # the original file has different dimensions
        def render():
            clip.cmd_export(a)
            dst=next(Path(a.dest).glob("*.mp4"))
            meta=clip.probe(dst)
            assert (meta["width"],meta["height"])==expected
            frame=subprocess.check_output(["ffmpeg","-v","error","-i",str(dst),"-frames:v","1","-vf","scale=180:180",
                                          "-threads","1","-pix_fmt","rgb24","-f","rawvideo","-"])
            pixels=np.frombuffer(frame,dtype=np.uint8).reshape(180,180,3)
            for edge in (pixels[:,0],pixels[:,-1],pixels[0],pixels[-1]):
                assert edge[:,1].min()>170, (mode,geometry,edge[:,1].min())
            return (pixels[90,:,0]>180).sum()
        marker=render()
        if mode=="landscape" and geometry=="180x320":
            p["decisions"]["Topic"]["fs"]=1.5
            clip.save(a,p)
            assert render()>marker*1.35
