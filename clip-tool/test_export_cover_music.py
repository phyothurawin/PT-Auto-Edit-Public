"""Check the media delivered to disk, including a second export that reuses the MP4."""
from argparse import Namespace
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

import clip
import short_covers


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="Requires FFmpeg")
def test_exported_music_and_separate_cover(tmp_path, monkeypatch):
    monkeypatch.setattr(clip, "APPDATA", tmp_path/"settings")
    source=tmp_path/"recording.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=160x90:r=24:d=6",
                    "-f","lavfi","-i",r"aevalsrc=if(lt(t\,3)\,0.15*sin(2*PI*900*t)\,0):s=48000:d=6",
                    "-c:v","libx264","-c:a","aac",str(source)],check=True)
    a=Namespace(folder=str(tmp_path),out=str(tmp_path/"project"),dest=str(tmp_path/"output"),
                srt=None,clips=None,threads=2,force=False,no_xml=True,nvenc=False,copy=None)
    clip.write_srt(source.with_suffix(".srt"), [(0.2,1.6,"First subtitle."),(3.1,4.4,"Second subtitle.")])
    clip.cmd_new(a)
    p=clip.load(a)
    p.update(mode="vertical",live_frame="fit",source_master=True)
    c="Test"
    cuts=[[0,2],[2.5,6]]
    p["resolved"]={c:{"title":c,"segments":[dict(s=s,e=e,flags=[],first="start",last="end") for s,e in cuts],
                      "flags":[],"applied":[],"why":"test","needs_call":[],"plan_exact":True,"plan_cuts":cuts}}
    slots={}
    colors=["red","lime","blue"]
    for i,(slot,color) in enumerate(zip(short_covers.ICON_SLOTS,colors)):
        image=tmp_path/(slot+".png")
        Image.new("RGBA",(64,64),color).save(image)
        slots[slot]=short_covers.import_icon(image,p.dir/"cover-icons")
    layers={slot:dict(x=x,y=74,scale=80) for slot,x in zip(slots,(20,50,80))}
    p["decisions"]={c:{"cover":dict(enabled=True,layers=layers,**slots),"card":False,"intro_zoom":False,
                       "local_music":"v1-focus-112233445566"}}
    clip.save(a,p)
    dst=Path(a.dest)/(clip.eff_name(p,c)+".mp4")
    poster=dst.parent/"Covers"/(dst.stem+" cover.png")
    title=dst.parent/"Title cards"/(dst.stem+" title.png")
    subtitles=dst.parent/"SRT"/(dst.stem+".srt")

    def export():
        clip.cmd_export(a)
        return clip.load(a)

    def voice_pause_rms():
        audio=subprocess.check_output(["ffmpeg","-v","error","-i",str(dst),"-vn","-ac","1","-ar","24000","-f","f32le","-"])
        samples=np.frombuffer(audio,"<f4")
        assert abs(len(samples)/24000-5.5)<.08
        return float(np.mean(samples[77000:116000]**2)**.5)

    def check_icons(image):
        rgb=image.convert("RGB")
        for channel,x in enumerate((.2,.5,.8)):
            pixel=rgb.getpixel((int(x*rgb.width),int(.74*rgb.height)))
            assert pixel[channel]>180 and sum(pixel)-pixel[channel]<65, pixel

    p=export()
    assert not any(folder.exists() for folder in (poster.parent,title.parent,subtitles.parent))
    assert voice_pause_rms()>.004
    w,h=clip.desktop_size(p)
    decoded=subprocess.check_output(["ffmpeg","-v","error","-i",str(dst),"-frames:v","4",
                                     "-f","rawvideo","-pix_fmt","rgb24","-"])
    frames=np.frombuffer(decoded,"uint8").reshape(4,h,w,3)
    for frame in frames[:3]:
        check_icons(Image.fromarray(frame))
    assert frames[3,int(.74*h),int(.5*w)].max()<50
    stamp=dst.stat().st_mtime_ns
    p["export_title_card"]=True
    clip.save(a,p)
    p=export()
    assert dst.stat().st_mtime_ns==stamp
    with Image.open(title) as image:
        assert image.mode=="RGBA" and image.getchannel("A").getextrema()==(0,255)
    assert not poster.parent.exists() and not subtitles.parent.exists()
    title.unlink()
    p["export_srt_by_mode"]={"vertical": True}
    p["export_cover"]=True
    clip.save(a,p)
    p=export()
    assert dst.stat().st_mtime_ns==stamp
    with Image.open(poster) as image:
        check_icons(image)
    assert title.is_file() and clip.parse_srt(subtitles)[0][2]=="First subtitle."
    assert not dst.with_suffix(".srt").exists() and not dst.with_name(dst.stem+" cover.png").exists()
    # A checked standalone export also works for a cover kept outside the video.
    p["decisions"][c]["cover"]["enabled"]=False
    p["decisions"][c]["vol"]=0
    clip.save(a,p)
    p=export()
    with Image.open(poster) as image:
        check_icons(image)
    assert voice_pause_rms()>.004
    p["decisions"][c]["music_off"]=True
    clip.save(a,p)
    export()
    assert voice_pause_rms()<.0001
