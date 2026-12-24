import pytest
import clip, batch_edit as batch, mcp_edit, server


def test_batch_mcp(tmp_path,monkeypatch):
    monkeypatch.setattr(clip,"APPDATA",tmp_path/"state")
    monkeypatch.setattr(clip,"probe",lambda _:dict(width=180,height=320,duration=5,fps=24,rotation=0))
    files=[tmp_path/f"{i}.mp4" for i in range(2)]
    for path in files:path.touch()
    bid=batch.create()["id"]
    assert not batch.add(bid,files)["errors"]
    out=batch.state(bid)["items"][0]["out"]
    monkeypatch.setattr(mcp_edit,"current",lambda:dict(out=out,graphics_only=True))
    current=mcp_edit.call("current_project",{},server)
    assert current["tool"]=="Batch" and len(current["items"])==2
    def go(action="inspect",**kw):
        return mcp_edit.call("timeline",dict(project=current["project"],options=dict(item=1,action=action,**kw)),server)
    initial=go()["revision"]
    r=go("trim",revision=initial,seg=0,s=.5,e=4.5)
    assert r["segments"]==[(0,.5,4.5)]
    with pytest.raises(ValueError):go("cut",revision=initial,ranges=[[2,3]])
    r=go("cut",revision=r["revision"],ranges=[[2,3]])
    assert r["segments"]==[(0,.5,2),(1,3,4.5)]
    r=go("audio",revision=r["revision"],gain=.7,level=True)
    assert r["gain"]==.7 and r["level"]
    r=go("blur",revision=r["revision"],boxes=[dict(x=.1,y=.2,w=.3,h=.4,s=55,t0=1,t1=2)])
    assert r["blurs"][0]["timed"]
    assert not go("undo",revision=r["revision"])["blurs"]
    assert clip.eff_segs(clip.load(batch.item_args(out)),"Video")==[(0,5)]
    assert not batch.state(bid)["busy"]
