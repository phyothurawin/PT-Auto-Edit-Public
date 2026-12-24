"""Exercise the editor's real project files and publish step with a stand-in for NVENC."""
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import editor
import auto_edit_web
import auto_timeline


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "APPDATA", tmp_path)
    monkeypatch.setattr(editor, "SETTINGS", tmp_path / "editor.json")
    monkeypatch.setattr(editor, "JOBS", {})
    monkeypatch.setattr(editor.clip, "probe", lambda path: dict(width=320, height=568, fps=25, duration=2))

    def create(filename):
        src = tmp_path / filename
        src.parent.mkdir(exist_ok=True)
        src.write_bytes(filename.encode())
        return Path(editor.open_video(str(src)))
    return create


def test_same_stem_different_extensions_reopen_their_own_projects(project):
    a = project("record.mov")
    b = project("record.mp4")
    assert a != b
    for folder, name in [(a, "record.mov"), (b, "record.mp4")]:
        source = folder.parent / name
        assert Path(editor.load(folder)["source"]) == source
        assert Path(editor.open_video(str(source))) == folder


@pytest.fixture
def render(monkeypatch, tmp_path):
    class Encoder:
        stdout = ()

        def __init__(self, cmd, **kwargs):
            Path(cmd[-1]).write_bytes(Path(cmd[0]).read_bytes())

        def wait(self):
            return 0

    monkeypatch.setattr(editor, "motion_clips", lambda *args: {})
    monkeypatch.setattr(editor, "build_cmd", lambda d, p: [p["source"]])
    monkeypatch.setattr(editor.subprocess, "Popen", Encoder)
    monkeypatch.setattr(editor.storyboard_web.sb, "remember_export", lambda *args: None)
    threads = []

    def start(**kwargs):
        thread = threading.Thread(**kwargs)
        threads.append(thread)
        return thread

    monkeypatch.setattr(editor, "threading", SimpleNamespace(Thread=start))

    def export(d):
        editor.start_export(d, tmp_path / "shared")
        threads[-1].join(timeout=5)
        assert not threads[-1].is_alive()
        return editor.status(d)["jobs"]["export"]
    return export


def test_shared_exports_preserve_each_video_and_transfer_path(project, render, tmp_path):
    a, b = project("one/record.mp4"), project("two/record.mp4")
    assert render(a)["state"] == render(b)["state"] == "done"
    for folder, content in [(a, b"one/record.mp4"), (b, b"two/record.mp4")]:
        saved = Path(json.loads((folder / "last-export.json").read_text())["file"])
        assert saved.read_bytes() == content
        assert editor.export_path(folder, editor.load(folder)) == saved
    for folder in (a, b):
        assert editor.finished_export(folder) == editor.export_path(folder, editor.load(folder))
    c = project("three/record.mp4")
    editor.save_settings({**editor.settings(), "out_dir":str(tmp_path / "shared")})
    with pytest.raises(ValueError, match="Export"):
        editor.finished_export(c)


def test_cancel_during_motion_render_prevents_publish(project, render, monkeypatch, tmp_path):
    d = project("record.mp4")
    def cancel(*args):
        editor.post(SimpleNamespace(send=lambda *a: None), "/api/ed/exportcancel", {"proj": str(d)})
    monkeypatch.setattr(editor, "motion_clips", cancel)
    job = render(d)
    assert not list((tmp_path / "shared").glob("*.mp4"))
    assert not (d / "last-export.json").exists()
    assert job["state"] == "canceled"


@pytest.mark.parametrize("stage", ["preview", "export"])
def test_changed_auto_recording_invalidates_preview_and_export(project, render, stage):
    d = project("record.mp4")
    p = editor.load(d)
    p["autoSession"] = "session"
    src = Path(p["source"])
    (d / "project.json").write_text(json.dumps(p))
    (d / "auto-plan.json").write_text(json.dumps({"sourceStamp":auto_edit_web.fingerprint(src)}))
    (d / f"monitor-{auto_timeline.revision(p)}.mp4").write_bytes(b"old preview")
    src.write_bytes(b"replacement recording")
    with pytest.raises(ValueError, match="changed"):
        if stage == "preview":
            auto_timeline.monitor(editor, d, p)
        else:
            render(d)
