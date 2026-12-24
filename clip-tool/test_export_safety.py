from types import SimpleNamespace
from unittest.mock import Mock
import sys
import pytest
import clip
import server

def test_cancel_preserves_other_jobs(tmp_path,monkeypatch):
    other=tmp_path/"unrelated.partial.mp4"
    other.write_bytes(b"keep")
    proc=Mock(pid=123)
    proc.poll.return_value=None
    monkeypatch.setattr(server.subprocess,"run",Mock())
    monkeypatch.setattr(server,"EXPORTS",{"a":dict(proc=proc,dest=str(tmp_path))})
    server.cancel_export(SimpleNamespace(out="a"))
    assert other.read_bytes()==b"keep"

def test_reject_manual_collision(tmp_path):
    p=dict(mode="vertical",resolved={"a":{},"b":{}},decisions={"a":{"title":"Demo?"},"b":{"title":"demo"}})
    with pytest.raises(ValueError, match="same"):
        clip.check_export_names(p,["a","b"])

@pytest.mark.parametrize("gpu",[False,True])
def test_worker_respects_encoder(monkeypatch,gpu):
    run=Mock()
    monkeypatch.setattr(clip,"cmd_export",run)
    monkeypatch.setattr(sys,"argv",["clip","export","folder"]+(["--nvenc"] if gpu else []))
    clip.main()
    assert run.call_args.args[0].nvenc is gpu

def test_copy_subtitle_lead_in(tmp_path,monkeypatch):
    monkeypatch.setattr(clip,"subtitle_cues",lambda *a:[(1,2,"Hello")])
    p={"mode":"landscape","batch":True}
    clip.save_export_srt(p,"Topic",[],[],tmp_path/"demo.mp4",early=2)
    assert "00:00:03,000 --> 00:00:04,000" in (tmp_path/"demo.srt").read_text(encoding="utf-8-sig")
