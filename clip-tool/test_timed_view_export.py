"""Exercise the normal export path, including Camera laid over a center-filled Short."""
from argparse import Namespace
from pathlib import Path
import subprocess

import numpy as np
import clip


def test_camera_uses_the_main_picture_outside_the_screen_block(tmp_path, monkeypatch):
    monkeypatch.setattr(clip, "APPDATA", tmp_path / "settings")
    source = tmp_path / "Live.mp4"
    # The red stripe is outside the center crop. Both selected views sample the stripe.
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                    "color=c=0x168030:s=160x90:r=10:d=3,drawbox=x=0:y=0:w=32:h=90:c=red:t=fill",
                    "-f","lavfi","-i","sine=d=3","-c:v","libx264","-threads","1","-c:a","aac",str(source)],check=True)
    clip.write_srt(source.with_suffix(".srt"),[(0,3,"One test clip.")])
    a=Namespace(folder=str(tmp_path),out=str(tmp_path/"Project"),dest=str(tmp_path/"Export"),srt=None,
                threads=1,force=True,no_xml=True,nvenc=False,copy=None,clips="Topic")
    clip.cmd_new(a,register=False)
    p=clip.load(a)
    p.update(mode="vertical",live_frame="center",source_master=True)
    p["resolved"]["Topic"]=dict(title="Topic",segments=[dict(s=0,e=3,flags=[],first="One",last="clip.")],
                                flags=[],why="",applied=[],needs_call=[],plan_exact=True,plan_cuts=[[0,3]])
    screen=dict(id="screen",kind="screen",start=1,end=2,x=.4,y=.5,scale=.6,
                crop=dict(x=0,y=0,w=.18,h=1),hidden=False)
    camera=dict(id="camera",kind="camera",start=.5,end=1.5,x=.78,y=.78,scale=.22,
                crop=dict(x=0,y=0,w=.18,h=.4),hidden=False)
    p["decisions"]["Topic"]=dict(card=False,intro_zoom=False,cover={"enabled":False},
                                 source_views=[screen,camera],view_frame=[0,.1,1])
    clip.save(a,p)
    clip.cmd_export(a)
    output=Path(a.dest)/(clip.eff_name(p,"Topic")+".mp4")
    def decoded():
        raw=subprocess.check_output(["ffmpeg","-v","error","-i",str(output),
                                     "-vf","scale=90:160","-pix_fmt","rgb24","-f","rawvideo","-"])
        return np.frombuffer(raw,np.uint8).reshape(-1,160,90,3)
    frames=decoded()
    p["decisions"]["Topic"]["source_views"]=[]
    clip.save(a,p)
    clip.cmd_export(a)
    baseline=decoded()
    assert len(frames)==len(baseline) and len(frames)>25
    np.testing.assert_allclose(frames[:5],baseline[:5],atol=5)
    np.testing.assert_allclose(frames[20:],baseline[20:],atol=5)
    red=(frames[:,:,:,0]>145) & (frames[:,:,:,1]<80)
    green=(frames[:,:,:,1]>80) & (frames[:,:,:,0]<80)
    assert green[:5].mean()>.96 and green[20:].mean()>.96
    assert green[5:10].mean()>.88 and red[5:10].mean()>.015
    assert green[10:20].mean()<.02
    assert red[10:15].mean()>red[15:20].mean()+.015
