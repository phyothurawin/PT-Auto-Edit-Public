import argparse
import hashlib
import json
from pathlib import Path

import pytest
import server
import shot_index
import stitch_videos


@pytest.fixture
def append_project(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    a = argparse.Namespace(out=str(root),folder=str(root))
    monkeypatch.setattr(server,"args_for",lambda out:a)
    source = root/"original.mp4"
    source.write_bytes(b"original media")
    row = dict(title="Keep this",segments=[dict(s=.4,e=4.7)],plan_exact=True)
    decision = dict(title="My title",card=True,include=False,approved=True,
                    caption=dict(enabled=True),caption_edits={"1":"Edited"},
                    blurs=[dict(t0=1,t1=2,x=.2,y=.1,w=.3,h=.1,s=95)],
                    zooms=[dict(t0=1,t1=2)],cover=dict(manual_frame=True,frame=2),
                    nudge={"0":{"ds":.1}},log=[{"action":"approve"}])
    p = dict(source=str(source),duration=5,width=360,height=640,mode="vertical",
             resolved={"One":row},decisions={"One":decision},history=[{"id":1}])
    raw = json.dumps(p).encode()
    (root/"project.json").write_bytes(raw)
    (root/"plan.json").write_bytes(b'{"clips":{}}')
    cache = root/".cache"
    cache.mkdir()
    (cache/"words.json").write_bytes(b'[["hello",1,2]]')
    (cache/"proxy.mp4").write_bytes(b"old proxy")
    monkeypatch.setattr(server.clip,"probe",lambda path:dict(width=360,height=640,duration=11))
    job = dict(id="test",path=str(root/"longer.mp4"),
               boundaries=[("original",5),("My title",8),("One",11)],
               append=dict(out=a.out,revision=hashlib.sha256(raw).hexdigest(),stamp=stitch_videos.stamp(source)))
    return root,job,raw


def test_append_preserves_saved_edits_and_words(append_project):
    root,job,raw=append_project
    assert server.finish_append(job)==str(root)
    after=json.loads((root/"project.json").read_bytes())
    before=json.loads(raw)
    for prop in ("decisions","resolved"):
        assert after[prop]["One"]==before[prop]["One"]
    assert after["history"]==before["history"]
    assert after["resolved"]["My title (2)"]["plan_cuts"]==[[5,8]]
    assert after["resolved"]["One (2)"]["plan_cuts"]==[[8,11]]
    backup=Path(job["backup"])
    assert (backup/"project.json").read_bytes()==raw
    for name in ("plan.json",".cache/words.json"):
        assert (backup/name).read_bytes()==(root/name).read_bytes()
    assert not (root/".cache/proxy.mp4").exists()
    assert (backup/".cache/proxy.mp4").read_bytes()==b"old proxy"


def test_stale_append_and_missing_confirmation(append_project):
    root,job,raw=append_project
    with pytest.raises(ValueError,match="Confirm"):
        server.start_append(server.args_for(str(root)),dict(ids=["video"]))
    (root/"project.json").write_bytes(raw+b" ")
    with pytest.raises(ValueError,match="changed"):
        server.finish_append(job)
    assert (root/"project.json").read_bytes()==raw+b" "
    assert (root/".cache/proxy.mp4").exists()


def test_failed_commit_restores_cache(append_project,monkeypatch):
    root,job,raw=append_project
    original=shot_index.store_file
    def fail(path,data):
        if path==root/"project.json":
            raise OSError("disk full")
        original(path,data)
    monkeypatch.setattr(shot_index,"store_file",fail)
    with pytest.raises(OSError,match="disk full"):
        server.finish_append(job)
    assert (root/"project.json").read_bytes()==raw
    assert (root/".cache/proxy.mp4").read_bytes()==b"old proxy"
