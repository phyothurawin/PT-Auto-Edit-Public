import time
import subprocess
from pathlib import Path
from unittest.mock import patch
import pytest
import batch_edit as batch
import clip
import multi_timeline as multi


def test_composition():
    media = [dict(duration=10,cuts=[[0,3],[4,10]])]*3
    groups = [[dict(item=i,s=0,e=10)] for i in range(3)]
    def edit(action, group=0, **kwargs):
        multi.change(groups, dict(action=action,group=group,**kwargs), media)
    edit("move", to=2)
    edit("trim",s=1,e=8)
    edit("split",at=5)
    edit("join",last=2)
    assert [p["item"] for p in groups[0]]==[1,1,2]
    assert list(multi.spans(groups[0][1],media))==[dict(item=1,s=5,e=8,offset=4)]
    edit("separate")
    assert len(groups)==4
    with pytest.raises(ValueError):
        edit("split",at=11)
    edit("remove")
    assert len(groups)==3


def test_composition_mcp(tmp_path,monkeypatch):
    import server
    import mcp_edit
    monkeypatch.setattr(clip,"APPDATA",tmp_path.resolve())
    monkeypatch.setattr(clip,"probe",lambda _:dict(width=320,height=180,duration=6,fps=30,rotation=0))
    bid=batch.create(multi=True)["id"]
    files=[tmp_path/f"{n}.mp4" for n in range(3)]
    for path in files:path.touch()
    assert not batch.add(bid,files[:2])["errors"]
    out=batch.state(bid)["items"][0]["out"]
    monkeypatch.setattr(mcp_edit,"current",lambda:dict(out=out,graphics_only=True))
    current=mcp_edit.call("current_project",{},server)
    def call(action,**kwargs):
        options=dict(action="compose",options=dict(action=action,**kwargs))
        return mcp_edit.call("timeline",dict(project=current["project"],options=options),server)
    state=call("join",group=0,revision=current["composition"]["revision"])
    assert len(state["groups"])==1
    assert not batch.add(bid,files[2:])["errors"]
    with pytest.raises(ValueError):
        call("undo",revision=state["revision"])
    restored=call("undo",revision=call("inspect")["revision"])
    assert [g[0]["item"] for g in restored["groups"]]==[0,1,2]
    with pytest.raises(ValueError):
        call("move",group=0,to=4,revision=restored["revision"])
    assert call("inspect")==restored


def test_render_mixed_timeline(tmp_path):
    with patch.object(clip,"APPDATA",tmp_path.resolve()):
        bid=batch.create(multi=True)["id"]
        def command(action="inspect",**kw):
            return multi.command(bid,dict(action=action,**kw))
        for i,(size,rate,color) in enumerate([("320x180",24,"red"),("180x320",30,"blue")]):
            path=tmp_path/f"sample{i}.mp4"
            audio=[] if i else ["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"]
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",f"color={color}:s={size}:r={rate}",*audio,
                            "-t","1.4","-c:v","libx264",str(path)],check=True)
            assert not batch.add(bid,[str(path)])["errors"]
        original=command()
        def apply(action,**kw):
            return command(action,revision=command()["revision"],**kw)
        apply("trim",group=0,s=.2,e=1.2)
        with pytest.raises(ValueError):
            command("remove",group=0,revision=original["revision"])
        apply("split",group=0,at=.6)
        apply("join",group=0)
        assert len(apply("undo")["groups"])==3
        assert len(apply("redo")["groups"])==2
        for mode in ("together","separate"):
            result=apply("export",mode=mode,dest=str(tmp_path))
            deadline=time.time()+90
            while (bid,"export") in batch.RUNNING and time.time()<deadline:
                time.sleep(.1)
            assert command()["status"].startswith("Saved"),command()["status"]
            files=sorted(Path(result["folder"]).glob("*.mp4"))
            assert len(files)==(1 if mode=="together" else 2)
            info=clip.probe(files[0])
            assert abs(info["duration"]-(2.4 if mode=="together" else 1))<.15
            if mode=="separate":
                assert clip.probe(files[1])["height"]==1920
            else:
                # Verify source order and actual image content across the join.
                for at,channel in [("0.4",0),("1.5",2)]:
                    pixel=subprocess.check_output([
                        "ffmpeg","-v","error","-ss",at,"-i",str(files[0]),"-vf","crop=4:4,scale=1:1",
                        "-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-"])
                    assert len(pixel)==3 and pixel[channel]>180 and pixel[2-channel]<60
