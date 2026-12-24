import subprocess

import numpy as np
from PIL import Image, ImageDraw
import pytest

import footage


@pytest.mark.parametrize("target", ["canvas","screen"])
def test_fit_replacement_preserves_slot_and_exports_timed_transparency(tmp_path, target):
    source = tmp_path/"old.png"
    Image.new("RGBA",(40,40),"white").save(source)
    animation = tmp_path/"colors.webp"
    frames = []
    for color in ("red","green","blue"):
        im = Image.new("RGBA",(48,24))
        ImageDraw.Draw(im).rectangle((12,2,35,21),fill=color)
        frames.append(im)
    frames[0].save(animation,save_all=True,append_images=frames[1:],duration=[120,280,200],lossless=True)
    cuts=[(0,1.5)]
    views=[dict(kind="screen",hidden=False,start=0,end=1.5)]
    cache=tmp_path/"cache"
    original=footage.edit([],"footageadd",dict(file=str(source),target=target,start=.1),cuts,views,1.5,cache)
    old=original[0]
    old.update(scale=1,radius=3,entrance="fade",inSeconds=.04)
    rows=footage.edit(original,"footagereplace",dict(file=str(animation),id=old["id"],fit="fit"),cuts,views,1.5,cache)
    row=rows[0]
    assert not row["still"] and row["duration"] == pytest.approx(.6,abs=.003)
    assert all(row[k]==old[k] for k in ("id","start","end","target","scale","radius","entrance","inSeconds","width","height"))
    assert old["file"] == str(source) and not original[0].get("duration")
    args=["-f","lavfi","-i","color=white:s=40x40:r=50:d=1.5"]
    graph,label=footage.graph("0:v",rows,cuts,(40,40),args,"insert",cache)
    data=subprocess.check_output(["ffmpeg","-v","error","-filter_complex_threads","1",*args,"-filter_complex",graph.lstrip(";"),
                                  "-map",f"[{label}]","-pix_fmt","rgb24","-f","rawvideo","-"])
    pictures=np.frombuffer(data,np.uint8).reshape(-1,40,40,3)
    for t,index in [(.18,0),(.36,1),(.62,2),(.78,0),(1.02,1),(1.20,2)]:
        frame=pictures[round(50*t)]
        assert frame[3,19].min()>235
        assert frame[20,20].argmax()==index,(t,frame[20,20])
    trimmed=footage.edit(rows,"footageedit",dict(id=old["id"],end=.8),cuts,views,1.5,cache)[0]
    assert trimmed["start"]==.1 and trimmed["end"]==.8 and rows[0]["end"]==1.5
