from pathlib import Path
import subprocess

import numpy as np
from PIL import Image
import pytest

import footage


@pytest.mark.parametrize("target",["canvas","screen"])
@pytest.mark.parametrize("entrance,exit_",[("fade","blur"),("zoom-out","zoom-in"),("blur","zoom-out")])
def test_animated_insert_respects_range_placement_and_scale(tmp_path,target,entrance,exit_):
    picture=tmp_path/"insert.png"
    pixels=np.full((64,80,3),[235,52,38],np.uint8);pixels[:,::4]=[255,190,90]
    Image.fromarray(pixels).save(picture)
    row=dict(target=target,file=str(picture),id="media",still=True,width=80,height=64,duration=None,start=.2,end=1.8,
             offset=0,x=.7,y=.5,scale=.45,radius=8,screenX=.7,screenY=.5,screenScale=.45,
             entrance=entrance,exit=exit_,inSeconds=.4,outSeconds=.4)
    inputs=["-f","lavfi","-i","color=c=black:s=120x100:r=20:d=2"]
    graph,label=footage.graph("0:v",[row],[(0,2)],(120,100),inputs,"insert",tmp_path)
    cmd=["ffmpeg","-v","error","-filter_complex_threads","1",*inputs,"-filter_complex",graph.lstrip(";"),
         "-map","["+label+"]","-pix_fmt","rgb24","-f","rawvideo","-"]
    proc=subprocess.run(cmd,capture_output=True,timeout=15);assert proc.returncode==0,proc.stderr.decode()
    frames=np.frombuffer(proc.stdout,np.uint8).reshape(-1,100,120,3)
    assert len(frames)==40
    center=frames[:,44:54,78:88,0].mean(axis=(1,2))
    assert center[0]<8 and center[19]>200 and center[38]<8
    assert 15<center[6]<center[19]-30 and 10<center[34]<center[19]-20
    assert frames[:,:,0:10,:].mean()<2


def test_short_layer_balances_overlong_entrance_and_exit():
    import footage_motion as fx
    assert fx.timing(dict(start=3,end=4,entrance="fade",exit="blur",inSeconds=2,outSeconds=2))[2:4]==(.5,.5)


@pytest.mark.parametrize(("target","effect"),[("canvas","none"),("canvas","fade"),("screen","fade")])
def test_real_video_repeats_from_first_frame_across_cuts(tmp_path,target,effect):
    video = tmp_path/"two_colors.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=red:s=32x32:r=20:d=0.5",
                    "-f","lavfi","-i","color=blue:s=32x32:r=20:d=0.5",
                    "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0","-c:v","libx264",str(video)],check=True)
    cuts = [(0,1.85),(2.25,3.4)]
    view = dict(kind="screen",start=0,end=3.4,hidden=False)
    rows = footage.edit([],"footageadd",dict(target=target,start=0,file=str(video)),cuts,[view],3.4)
    key = dict(id=rows[0]["id"])
    rows = footage.edit(rows,"footageedit",{**key,"end":3.4,"offset":.25,"entrance":effect,"inSeconds":.2},cuts,[view],3.4)
    inputs = ["-f","lavfi","-i","color=black:s=64x64:r=20:d=3"]
    graph,label = footage.graph("0:v",rows,cuts,(64,64),inputs,"repeat",tmp_path)
    out = subprocess.check_output(["ffmpeg","-v","error","-filter_complex_threads","1",*inputs,
                                  "-filter_complex",graph.lstrip(";"),"-map",f"[{label}]","-pix_fmt","rgb24","-f","rawvideo","-"])
    pixels = np.frombuffer(out,np.uint8).reshape(-1,64,64,3)[:,32,32]
    assert len(pixels)==60
    # At 1.85 edited seconds the recording jumps to 2.25, in the blue half.
    for i in [6,12,17,22,30,36,39,45,51,57]:
        time = i/20 + (.4 if i>=37 else 0)
        color = 0 if (time+.25)%1 < .5 else 2
        assert pixels[i,color]>215,(i,time,pixels[i])
    restored=footage.edit(rows,"footageedit",{**key,"resetLength":True},cuts,[view],3.4)[0]
    assert (restored["start"],restored["end"],restored["offset"],restored["entrance"])==(0,1,0,effect)


def test_seek_past_first_keyframe_loops_to_frame_zero(tmp_path):
    import footage_motion
    source=tmp_path/"keyframes.mkv"
    frames=np.stack([np.full((16,16,3),i*8,np.uint8) for i in range(30)])
    subprocess.run(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s","16x16","-r","10",
                    "-i","-","-c:v","ffv1",str(source)],input=frames.tobytes(),check=True)
    inputs=[]
    graph,label=footage_motion.media_input(inputs,str(source),3,1.7,3,"test")
    raw=subprocess.check_output(["ffmpeg","-v","error",*inputs,"-filter_complex",graph.lstrip(";"),
                                 "-map",f"[{label}]","-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","-"])
    numbers=np.frombuffer(raw,np.uint8).reshape(-1,16,16,3)[:,1,1,0]//8
    assert numbers.tolist()==[(i+17)%30 for i in range(30)]


@pytest.mark.parametrize("target",["screen","canvas"])
def test_shot_background_follows_the_insert_across_a_cut(tmp_path,target):
    import screen_edit
    image=tmp_path/"shot.png"
    Image.new("RGB",(48,24),"red").save(image)
    row=dict(target=target,file=str(image),still=True,width=48,height=24,duration=None,start=.25,end=1.75,
             offset=0,x=.5,y=.5,scale=.8,radius=0,screenScale=.8,desktop=screen_edit.settings(
                 dict(mode="color",color="#0000ff",padding=20,radius=5,shadow=35)))
    inputs=["-f","lavfi","-i","color=c=black:s=80x80:r=8:d=1.5"]
    graph,label=footage.graph("0:v",[row],[(0,.75),(1.25,2)],(80,80),inputs,"insert",tmp_path/".cache"/"footage-masks")
    raw=subprocess.check_output(["ffmpeg","-v","error","-filter_complex_threads","1",*inputs,
                                 "-filter_complex",graph.lstrip(";"),"-map",f"[{label}]","-pix_fmt","rgb24","-f","rawvideo","-"])
    frames=np.frombuffer(raw,np.uint8).reshape(-1,80,80,3)
    assert len(frames)==12
    assert frames[:2].max()<8 and frames[10:].max()<8
    assert (frames[2:10,:,:,2]>160).mean()>.08
    assert frames[2:10,40,40,0].min()>180
