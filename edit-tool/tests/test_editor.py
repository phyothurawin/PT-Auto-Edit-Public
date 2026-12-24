"""Fast tests for the layered editor (no video needed): time mapping, subtitle words, the ASS file and the ffmpeg command."""
import subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import pytest
import editor

WORDS = [["Hello", 0.0, 0.4], ["brave", 0.4, 0.8], ["new", 0.8, 1.1], ["world.", 1.1, 1.6], ["Next", 3.0, 3.4], ["line", 3.4, 3.8]]
P = {"width": 1080, "height": 1920, "fps": 30, "duration": 5.0, "source": "x.mp4", "segs": [[0.0, 5.0]], "layers": [], "color": dict(editor.COLOR0)}
needs_fonts = pytest.mark.skipif(not editor.fonts(), reason="no fonts folder on this machine")


def sb(preset="build", **kw):
    s = editor.new_subs(preset); s.update(kw); return s


def test_to_clip_and_windows_with_a_cut():
    segs = [(0.0, 2.0), (4.0, 6.0)]
    assert editor.to_clip(1.0, segs) == 1.0
    assert editor.to_clip(3.0, segs) is None
    assert editor.to_clip(5.0, segs) == 3.0
    assert editor.windows(1.0, 5.0, segs) == [(1.0, 2.0), (2.0, 3.0)]
    assert editor.windows(2.5, 3.5, segs) == []


def test_all_at_once_makes_one_event_per_line():
    ev = editor.sub_events(WORDS, sb("chunky", words=2), [(0.0, 5.0)])
    assert [" ".join(p["t"] for p in e["parts"]) for e in ev] == ["HELLO BRAVE", "NEW WORLD.", "NEXT LINE"]
    assert all(p["st"] == "on" for e in ev for p in e["parts"])


def test_build_up_reveals_one_more_word_each_step():
    ev = editor.sub_events(WORDS, sb("build", words=4, upper=False), [(0.0, 5.0)])
    first = [e for e in ev if e["parts"][0]["t"] == "Hello"]
    assert len(first) == 4
    assert [sum(p["st"] != "off" for p in e["parts"]) for e in first] == [1, 2, 3, 4]
    assert all(a["e"] <= b["s"] + 1e-6 for a, b in zip(ev, ev[1:]))


def test_line_breaks_at_sentence_end_and_pause():
    ev = editor.sub_events(WORDS, sb("chunky", words=8), [(0.0, 5.0)])
    assert len(ev) == 2


def test_cut_out_words_are_dropped():
    ev = editor.sub_events(WORDS, sb("chunky", words=8), [(0.0, 2.0)])
    assert all("NEXT" not in p["t"] for e in ev for p in e["parts"])


@needs_fonts
def test_font_ratio_is_line_height_over_em():
    assert 1.0 <= editor.font_ratio("Poppins-Bold.ttf") <= 2.0


@needs_fonts
def test_ass_file_has_script_style_and_dialogue():
    a = editor.build_ass(P, sb("pop"), [(0.0, 5.0)], WORDS)
    assert "PlayResX: 1080" in a and "PlayResY: 1920" in a and a.count("Dialogue:") >= 3
    assert "\\an5\\pos(540,1382)" in a
    assert "{" not in editor.build_ass(P, sb("pop"), [(0.0, 5.0)], [["a{b}", 0, 1]]).split("Dialogue:")[1].split("}")[-1]


@needs_fonts
def test_text_png_is_cached_and_sized(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "CACHE", tmp_path)
    spec = {"text": "Hi there", "font": "Poppins-Bold.ttf", "size": .06, "color": "#FFFFFF", "stroke": .003, "scolor": "#000000", "maxw": .8}
    f1, w, h = editor.render_text(spec, 1080, 1920); f2, w2, h2 = editor.render_text(spec, 1080, 1920)
    assert f1 == f2 and f1.exists() and (w, h) == (w2, h2) and 0 < w < 1080 and h > 60
    f3, *_ = editor.render_text({**spec, "color": "#FF0000"}, 1080, 1920)
    assert f3 != f1


@needs_fonts
def test_ffmpeg_command_lays_layers_in_order(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "CACHE", tmp_path)
    logo = tmp_path / "logo.png"; logo.write_bytes(b"x")
    p = {**P, "subs": sb("build"), "layers": [
        {"type": "text", "text": "Hello", "font": "Poppins-Bold.ttf", "size": .06, "color": "#FFFFFF", "x": .5, "y": .2, "t0": 1, "t1": 3},
        {"type": "image", "path": str(logo), "x": .8, "y": .1, "w": .2, "t0": 0, "t1": 2}]}
    d = tmp_path / "proj"; d.mkdir(); (d / "words.json").write_text('[["Hi",0,0.4]]')
    c = editor.build_cmd(d, p); g = c[c.index("-filter_complex") + 1]
    assert g.index("overlay") < g.rindex("overlay") < g.index("ass=")
    assert "gte(round(t*1e6),1000000)*lt(round(t*1e6),3000000)" in g and "gte(round(t*1e6),0)*lt(round(t*1e6),2000000)" in g
    assert c.count("-i") == 3
    assert "0:a?" in c and "0:a?" not in editor.build_cmd(d, p, audio=False)


def test_empty_project_still_makes_a_valid_graph(tmp_path):
    d = tmp_path; p = {**P, "subs": {**sb(), "on": False}}
    g = editor.build_cmd(d, p); assert "null" in g[g.index("-filter_complex") + 1]


def test_clean_segs_sorts_clips_and_never_goes_empty():
    assert editor.clean_segs([[3, 9], [0, 1]], 5) == [[0.0, 1.0], [3.0, 5.0]]
    assert editor.clean_segs([[2, 2.01]], 5) == [[0.0, 5.0]]
    assert editor.merged([[0, 1], [1, 2], [3, 4]]) == [(0, 2), (3, 4)]


def test_color_filter_is_empty_until_a_slider_moves():
    assert editor.color_filter(dict(editor.COLOR0)) == ""
    f = editor.color_filter({**editor.COLOR0, "contrast": 1.2, "warm": .5})
    assert "eq=brightness=0.000:contrast=1.200" in f and "colorbalance" in f


def test_output_folder_follows_the_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "settings", lambda: {"out_dir": ""})
    assert editor.out_folder(tmp_path) == tmp_path / "export"
    monkeypatch.setattr(editor, "settings", lambda: {"out_dir": str(tmp_path / "mine")})
    assert editor.out_folder(tmp_path) == tmp_path / "mine"


def test_cuts_become_trim_and_concat_and_broll_sits_under_text(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "CACHE", tmp_path); monkeypatch.setattr(editor, "has_audio", lambda p: True)
    clipf = tmp_path / "b.mp4"; clipf.write_bytes(b"x")
    p = {**P, "subs": {**sb(), "on": False}, "segs": [[0.0, 1.0], [2.0, 5.0]], "color": {**editor.COLOR0, "sat": 1.3}, "layers": [
        {"type": "text", "text": "Hi", "font": editor.fonts()[0]["file"] if editor.fonts() else "x", "size": .05, "color": "#FFFFFF", "x": .5, "y": .2, "t0": 0, "t1": 1},
        {"type": "broll", "path": str(clipf), "track": 1, "in": 1.5, "x": .5, "y": .5, "w": 1, "t0": 2.5, "t1": 4}]}
    if not editor.fonts(): p["layers"].pop(0)
    c = editor.build_cmd(tmp_path, p); g = c[c.index("-filter_complex") + 1]
    assert g.count("trim=start=") >= 3 and "concat=n=2:v=1:a=1" in g and "[am]" in c
    assert "saturation=1.300" in g and "trim=start=1.500" in g
    assert "gte(round(t*1e6),1500000)*lt(round(t*1e6),3000000)" in g  # 2.5..4 in source = 1.5..3.0 after the cut
    if editor.fonts(): assert g.index("trim=start=1.500") < g.index("format=rgba")
    assert "[1:a]" in g and "amix" in g  # B-roll's own sound is mixed in (its track is not muted)




def fx_layer(kind, **kw): return {"type": "fx", "kind": kind, "strength": .7, "size": .5, "t0": 0, "t1": 2, **kw}


def test_effects_sit_above_broll_and_below_text(tmp_path):
    d = tmp_path; p = {**P, "subs": {**sb(), "on": False}, "layers": [
        {"type": "text", "text": "Hi", "font": "Poppins-Bold.ttf", "size": .06, "color": "#FFFFFF", "x": .5, "y": .2, "t0": 0, "t1": 2}, fx_layer("vignette")]}
    g = editor.build_cmd(d, p); g = g[g.index("-filter_complex") + 1]
    assert g.index("vignette") < g.index("overlay")


@pytest.mark.parametrize("kind", list(editor.FX_KINDS))
@pytest.mark.parametrize("part", [False, True])
def test_every_effect_really_runs_in_ffmpeg(tmp_path, kind, part):
    src = tmp_path / "t.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x568:r=25:d=2", "-pix_fmt", "yuv420p", str(src)], check=True)
    p = {**P, "source": str(src), "width": 320, "height": 568, "duration": 2.0, "segs": [[0.0, 2.0]], "subs": {**sb(), "on": False},
         "layers": [fx_layer(kind, t0=.5, t1=1.5) if part else fx_layer(kind)]}
    out = tmp_path / "o.png"
    r = subprocess.run(editor.build_cmd(tmp_path, p, audio=False) + ["-ss", "1", "-frames:v", "1", str(out)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-400:]
    assert out.exists() and out.stat().st_size > 1000


def test_blend_screen_only_changes_inside_the_layer(tmp_path):
    import numpy as np
    from PIL import Image
    src, pic = tmp_path / "grey.mp4", tmp_path / "white.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x404040:s=320x568:r=25:d=2", "-pix_fmt", "yuv420p", str(src)], check=True)
    im = Image.new("RGBA", (40, 40), (0, 0, 0, 0)); im.paste((255, 255, 255, 255), (0, 0, 40, 40)); im.save(pic)
    out = tmp_path / "b.png"
    p = {**P, "source": str(src), "width": 320, "height": 568, "duration": 2.0, "segs": [[0.0, 2.0]], "subs": {**sb(), "on": False},
         "layers": [{"type": "image", "path": str(pic), "x": .5, "y": .5, "w": .2, "t0": 0, "t1": 2, "blend": "screen"}]}
    r = subprocess.run(editor.build_cmd(tmp_path, p, audio=False) + ["-ss", "1", "-frames:v", "1", str(out)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-400:]
    a = np.asarray(Image.open(out).convert("RGB"), dtype=int)
    assert a[284, 160].min() > 200 and abs(int(a[20, 20, 0]) - 0x40) < 8


def test_transition_and_sound_layers_export_with_sound(tmp_path):
    src, tr, snd, out = tmp_path / "t.mp4", tmp_path / "tr.mp4", tmp_path / "s.wav", tmp_path / "o.mp4"
    ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
    ff("-f", "lavfi", "-i", "testsrc2=s=320x568:r=25:d=2", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src))
    ff("-f", "lavfi", "-i", "color=c=black:s=320x568:r=25:d=1", "-f", "lavfi", "-i", "sine=f=660:d=1", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(tr))
    ff("-f", "lavfi", "-i", "sine=f=440:d=1", str(snd))
    p = {**P, "source": str(src), "width": 320, "height": 568, "duration": 2.0, "segs": [[0.0, 2.0]], "subs": {**sb(), "on": False},
         "layers": [{"type": "transition", "path": str(tr), "x": .5, "y": .5, "w": 1, "blend": "screen", "t0": .5, "t1": 1.5},
                    {"type": "sound", "path": str(snd), "vol": 1, "t0": .5, "t1": 1.2}]}
    r = subprocess.run(editor.build_cmd(tmp_path, p) + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-400:]
    kinds = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
    assert "audio" in kinds


def test_transition_keeps_its_attached_sound_without_a_sound_layer(tmp_path):
    src, tr, snd, out = tmp_path / "t.mp4", tmp_path / "tr.mp4", tmp_path / "s.wav", tmp_path / "o.mp4"
    ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
    ff("-f", "lavfi", "-i", "testsrc2=s=320x568:r=25:d=2", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src))
    ff("-f", "lavfi", "-i", "color=c=black:s=320x568:r=25:d=1", "-pix_fmt", "yuv420p", str(tr))
    ff("-f", "lavfi", "-i", "sine=f=440:d=1", str(snd))
    p = {**P, "source": str(src), "width": 320, "height": 568, "duration": 2.0, "segs": [[0.0, 2.0]], "subs": {**sb(), "on": False},
         "layers": [{"type": "transition", "path": str(tr), "x": .5, "y": .5, "w": 1, "blend": "screen", "t0": .5, "t1": 1.5,
                     "sfx": str(snd), "sfx_vol": 1, "sfx_at": .2, "sfx_len": .5}]}
    r = subprocess.run(editor.build_cmd(tmp_path, p) + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-400:]
    kinds = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
    assert "audio" in kinds


def test_switched_off_effect_changes_nothing(tmp_path):
    p = {**P, "subs": {**sb(), "on": False}, "layers": [fx_layer("blur", off=True)]}
    g = editor.build_cmd(tmp_path, p); assert "gblur" not in g[g.index("-filter_complex") + 1]

REF = Path(__file__).parent / "ref"


def frame_of(tmp_path, layers, at=1):
    src = tmp_path / "t.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x568:r=25:d=2", "-pix_fmt", "yuv420p", str(src)], check=True)
    p = {**P, "source": str(src), "width": 320, "height": 568, "duration": 2.0, "segs": [[0.0, 2.0]], "subs": {**sb(), "on": False}, "layers": layers}
    out = tmp_path / "f.png"
    r = subprocess.run(editor.build_cmd(tmp_path, p, audio=False) + ["-ss", str(at), "-frames:v", "1", str(out)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-400:]
    return out


@pytest.mark.parametrize("kind", list(editor.FX_KINDS) + ["none"])
def test_exported_frame_matches_the_saved_reference(tmp_path, kind):
    """Visual check: a frame of a fixed test picture with the effect must look like the picture saved in tests/ref.
    Delete a reference file (after checking the new look by eye) to make a new one."""
    import numpy as np
    from PIL import Image
    got = frame_of(tmp_path, [fx_layer(kind)] if kind != "none" else [])
    if kind in ("zoomin", "zoomout"):
        # Compare against static centered crops at known points in the smoothstep.
        # The old snapshots captured a drifting crop instead of a centered zoom.
        for at, progress in [(1, .5), (.4, .104), (1.6, .896)]:
            if at != 1:
                got = frame_of(tmp_path, [fx_layer(kind)], at)
            scale = 1 + .245 * (progress if kind == "zoomin" else 1-progress)
            w,h = int(640*scale), int(1136*scale)
            target = tmp_path / "center.png"
            subprocess.run(["ffmpeg","-v","error","-y","-i",str(tmp_path/"t.mp4"),
                            "-ss",str(at),"-vf",f"format=yuv444p,scale={w}:{h}:flags=bicubic,crop=640:1136,scale=320:568:flags=bicubic,format=yuv420p",
                            "-frames:v","1",str(target)],check=True)
            with Image.open(got) as image, Image.open(target) as expected:
                assert np.abs(np.asarray(image,dtype=float)-np.asarray(expected,dtype=float)).mean()<2
        return
    ref = REF / f"{kind}.png"
    if not ref.exists():
        REF.mkdir(exist_ok=True); Image.open(got).convert("RGB").save(ref)
    a = np.asarray(Image.open(got).convert("RGB"), dtype=float); b = np.asarray(Image.open(ref).convert("RGB"), dtype=float)
    assert a.shape == b.shape and np.abs(a - b).mean() < 2.0


def test_every_effect_really_changes_the_picture(tmp_path):
    import numpy as np
    from PIL import Image
    base = np.asarray(Image.open(frame_of(tmp_path, [])).convert("RGB"), dtype=float)
    for kind in editor.FX_KINDS:
        d = np.abs(np.asarray(Image.open(frame_of(tmp_path, [fx_layer(kind)])).convert("RGB"), dtype=float) - base).mean()
        assert d > 1.0, kind


def test_motion_layer_exports_as_plain_text_for_now(tmp_path):
    m = {"type": "motion", "anim": "pop", "d": 1, "text": "Hello", "font": "Poppins-Bold.ttf", "size": .06, "color": "#FFFFFF", "x": .5, "y": .3, "t0": 0, "t1": 2}
    t = {**m, "type": "text"}; del t["anim"], t["d"]
    mk = lambda L: editor.build_cmd(tmp_path, {**P, "subs": {**sb(), "on": False}, "layers": [L]})
    assert mk(m)[mk(m).index("-filter_complex") + 1].count("overlay") == mk(t)[mk(t).index("-filter_complex") + 1].count("overlay") == 1


def test_motion_library_saves_cleans_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "MOTION_FILE", tmp_path / "lib.json"); monkeypatch.setattr(editor, "APPDATA", tmp_path)
    monkeypatch.setattr(editor, "HERE", tmp_path)
    defaults = editor.MOTION_DEFAULT + editor.GFX_PRESETS + editor.PFX_PRESETS
    assert [m["id"] for m in editor.motion_lib()] == [m["id"] for m in defaults]
    out = editor.save_motion_lib([{"name": "My Pop!", "code": "tl.to(T.el,{x:1})"}, {"name": "My Pop!", "code": "x"}, {"name": "empty", "code": "  "}, "junk"])
    assert [m["id"] for m in out] == ["my-pop", "my-pop-2"] + [m["id"] for m in editor.GFX_PRESETS + editor.PFX_PRESETS]
    assert editor.motion_lib() == out


def test_reload_folder_templates_without_losing_edits_or_hidden_state(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "HERE", tmp_path)
    monkeypatch.setattr(editor, "APPDATA", tmp_path)
    monkeypatch.setattr(editor, "MOTION_FILE", tmp_path / "library" / "motions.json")
    folder = tmp_path / "templates"
    folder.mkdir()
    scene = folder / "ui-panel.js"
    scene.write_text("// Name: Panel\nexport function initMotion(host) {}", encoding="utf8")
    old = {"id": "ui-panel", "name": "Panel", "kind": "scene", "code": scene.read_text(), "defaults": {"sc": .8}}
    editor.write_template_file(editor.MOTION_FILE, [old])
    assert editor.motion_lib()[0]["sourcePath"] == str(scene)
    scene.write_text(scene.read_text().replace("Panel", "Card"), encoding="utf8")
    graphic = folder / "New shape.js"
    graphic.write_text("// Kind: graphic\ntl.from(T.el, {x: 50});", encoding="utf8")
    items = editor.motion_lib()
    assert next(m for m in items if m["id"] == "ui-panel")["name"] == "Card"
    shape = next(m for m in items if m["sourcePath"] == str(graphic))
    assert shape["kind"] == "graphic"
    shape["hidden"] = True
    graphic.write_text("// Kind: graphic\ntl.from(T.el, {x: 20});", encoding="utf8")
    editor.save_motion_lib(items)
    shape = next(m for m in editor.motion_lib() if m["id"] == shape["id"])
    assert shape["hidden"] and "x: 20" in shape["code"]
    editor.write_template_file(editor.MOTION_FILE, [{**old, "name": "My customised panel"}])
    assert editor.motion_lib()[0]["sourcePath"] == str(editor.MOTION_FILE)


@needs_fonts
@pytest.mark.skipif(not (Path.home() / "AppData/Roaming/npm/node_modules/puppeteer").exists(), reason="Puppeteer is not installed")
def test_moving_text_is_rendered_frame_by_frame_and_cached(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    monkeypatch.setattr(editor, "CACHE", tmp_path / "cache")
    src = tmp_path / "t.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x568:r=25:d=3", "-pix_fmt", "yuv420p", str(src)], check=True)
    L = {"type": "motion", "anim": "pop", "d": 1, "text": "Hello", "font": editor.fonts()[0]["file"], "size": .1, "color": "#FFFFFF", "stroke": 0, "shadow": 0, "bg": "", "upper": False, "maxw": .8, "align": "center", "x": .5, "y": .5, "t0": 0, "t1": 3}
    p = {**P, "source": str(src), "width": 320, "height": 568, "duration": 3.0, "segs": [[0.0, 3.0]], "subs": {**sb(), "on": False}, "layers": [L]}
    mc = editor.motion_clips(p); folder, meta = mc[id(L)]
    assert meta["frames"] > 20 and (folder / "0001.png").exists() and Image.open(folder / "0001.png").mode == "RGBA"
    assert editor.motion_clips(p)[id(L)][0] == folder  # second call reuses the frames
    def grab(t):
        out = tmp_path / f"f{t}.png"; r = subprocess.run(editor.build_cmd(tmp_path, p, audio=False) + ["-ss", str(t), "-frames:v", "1", str(out)], capture_output=True); assert r.returncode == 0, r.stderr.decode()[-400:]
        return np.asarray(Image.open(out).convert("L"), dtype=int).sum()
    early, late, end = grab(.1), grab(1.5), grab(2.8)
    assert early < late * .6 and late == end  # the text grows in, then the last frame stays
    L["placeScale"] = 1.5
    assert editor.motion_clips(p)[id(L)][0] != folder
    assert grab(1.6) == pytest.approx(late * 1.5**2, rel=.08)


def test_editor_page_has_no_garbled_characters():
    s = (Path(editor.HERE) / 'editor.html').read_bytes()
    assert not s.startswith(b'\xef\xbb\xbf') and b'\xc3\xa2\xe2\x82\xac' not in s  # a double-encoded save turns arrows and dots into letters like 'a-hat'



def test_audio_filter_and_silence_cut(monkeypatch, tmp_path):
    assert editor.audio_filter(None) == ""
    f = editor.audio_filter({"clean": True, "gain": 6})
    assert "afftdn" in f and "volume=6.0dB" in f and "alimiter" in f
    monkeypatch.setattr(editor, "has_audio", lambda p: True)
    c = editor.build_cmd(tmp_path, {**P, "subs": {**sb(), "on": False}, "audio": {"clean": True, "gain": -3}})
    assert "[0:a]highpass" in c[c.index("-filter_complex") + 1] and "[mx]" in c
    monkeypatch.setattr(editor, "find_silences", lambda s, db, m: [(1.0, 2.0), (4.9, 5.0)])
    assert editor.cut_silences({**P}) == [[0.0, 1.12], [1.88, 5.0]]


def test_alpha_broll_uses_vp9_decoder(monkeypatch, tmp_path):
    monkeypatch.setattr(editor, "has_audio", lambda p: False)
    f = tmp_path / "c.webm"; f.write_bytes(b"x")
    p = {**P, "subs": {**sb(), "on": False}, "layers": [{"type": "broll", "path": str(f), "alpha": True, "in": 0, "w": 1, "t0": 1, "t1": 3}]}
    c = editor.build_cmd(tmp_path, p)
    assert c[c.index(str(f)) - 3:c.index(str(f))] == ["-c:v", "libvpx-vp9", "-i"] and "yuva420p" in c[c.index("-filter_complex") + 1]


def test_broll_scale_and_position(monkeypatch, tmp_path):
    monkeypatch.setattr(editor, "has_audio", lambda p: False)
    f = tmp_path / "c.mp4"; f.write_bytes(b"x")
    def fc(**kw):
        p = {**P, "subs": {**sb(), "on": False}, "layers": [{"type": "broll", "path": str(f), "in": 0, "w": 1, "t0": 1, "t1": 3, **kw}]}
        c = editor.build_cmd(tmp_path, p); return c[c.index("-filter_complex") + 1]
    assert "overlay=x=0:y=0" in fc()
    z = fc(w=1.5, x=.6, y=.4)
    assert "scale=1620:2880" in z and "x=W*0.6000-w/2:y=H*0.4000-h/2" in z


def test_motion_library_keeps_text_scenes_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "MOTION_FILE", tmp_path / "lib.json"); monkeypatch.setattr(editor, "APPDATA", tmp_path)
    big = "export function initMotion(root){}\n" + "// x\n" * 50000
    out = editor.save_motion_lib([{"name": "Scene", "kind": "scene", "code": big}])
    assert out[0]["kind"] == "scene" and out[0]["code"] == big


def test_current_template_save_preserves_other_entries_and_rejects_stale_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "PICK_FILE", tmp_path / "picks.json")
    monkeypatch.setattr(editor, "APPDATA", tmp_path)
    piece = {"type": "motion", "text": "hello", "rt0": 0, "rt1": 1}
    item = {"id": "a", "kind": "creation", "name": "A", "doc": {"len": 1, "bg": "gray", "pieces": [piece]}}
    original, = editor.save_one_pick(item, None)
    editor.save_one_pick({**item, "id": "b", "name": "B"}, None)
    edited = {**item, "doc": {**item["doc"], "pieces": [{**piece, "text": "updated"}]}}
    updated, other = editor.save_one_pick(edited, original["doc"])
    assert updated["doc"]["pieces"][0]["text"] == "updated" and other["id"] == "b"
    with pytest.raises(ValueError, match="changed"):
        editor.save_one_pick(item, original["doc"])
    assert editor.pick_lib() == [updated, other]


def require_motion_renderer():
    import os
    import shutil
    if not shutil.which("node") or not (os.environ.get("PUPPETEER_EXECUTABLE_PATH") or
            (Path.home() / "AppData/Roaming/npm/node_modules/puppeteer").exists()):
        pytest.skip("Puppeteer and Chrome are needed for the rendered-frame check")


def test_shape_morph_export_has_four_round_corners(tmp_path):
    from PIL import Image
    require_motion_renderer()
    layer = {"type": "motion", "anim": "", "shape": "rect", "sw": .5, "sh": .2,
             "fill": "#ffffff", "t0": 0, "t1": 1,
             "kf": [{"t": 0, "geom": {"sw": .5, "sh": .2, "rx": 0, "ry": 0}},
                    {"t": 1, "e": "elastic", "strength": .5,
                     "geom": {"shape": "circle", "sw": .5, "sh": .5, "rx": .25, "ry": .25}}]}
    project = {"width": 160, "height": 240, "fps": 4, "segs": [[0, 1]], "layers": [layer]}
    folder, _ = editor.motion_clips(project, cache=tmp_path, library=[{"id": "", "code": ""}])[id(layer)]
    def mask(n):
        with Image.open(folder / f"{n:04}.png") as image:
            alpha = image.getchannel("A").point(lambda x: 255 if x > 150 else 0)
            return alpha.crop(alpha.getbbox())
    first, mid, last = mask(1), mask(3), mask(5)
    assert first.size == (80, 32) and last.size == (80, 80) and first.height < mid.height < last.height
    assert all(last.getpixel((x,y)) == 0 for x in (2,77) for y in (2,77))
    assert last.getpixel((40,40)) == 255


def test_rendered_shape_has_independent_fill_and_outline_alpha(tmp_path):
    from PIL import Image
    require_motion_renderer()
    base = {"type":"motion", "anim":"", "shape":"rect", "sw":.6, "sh":.4,
            "fill":"#00ff00", "bdc":"#ff0000", "bd":.04, "t0":0, "t1":1}
    hollow = {**base, "fillTransparent":True, "fillOpacity":.25, "outlineOpacity":.6}
    filled = {**hollow, "fillTransparent":False, "outlineOpacity":0}
    legacy = {**base, "op":.5}
    layers = [hollow, filled, legacy]
    job = {"width":200, "height":200, "fps":2, "segs":[[0,1]], "layers":layers}
    rendered = editor.motion_clips(job, cache=tmp_path, library=[])
    def pixel(layer, dx):
        folder, meta = rendered[id(layer)]
        with Image.open(folder / "0001.png") as img:
            return img.getpixel((round(dx-meta["dx"]), round(-meta["dy"])))
    assert pixel(hollow,0)[3] == 0
    assert pixel(hollow,-56) == pytest.approx((255,0,0,153), abs=1)
    assert pixel(filled,0) == pytest.approx((0,255,0,64), abs=1)
    assert pixel(filled,-56)[3] == 0
    assert pixel(legacy,0)[3] == pixel(legacy,-56)[3] == pytest.approx(127.5, abs=.5)


@pytest.mark.parametrize("kind", ["text", "scene"])
def test_all_text_renders_like_matching_per_word_settings(tmp_path, kind):
    from PIL import Image
    require_motion_renderer()
    scene = """// Size: 200x200
    function initMotion(host) {
      const left_text_content = "One";
      const right_text_content = "Two";
      const root = host.querySelector(".main-group");
      UI.text(root, left_text_content, 30, 80, {size: 24});
      UI.text(root, right_text_content, 110, 80, {size: 24});
      return gsap.timeline();
    }"""
    base = {"type": "motion", "anim": "test", "text": "One Two", "words": ["One", "Two"],
            "x": .5, "y": .5, "size": .1, "color": "white", "t0": 0, "t1": 1}
    shared = {**base, "allWordStyle": {"scale": 140}, "wordStyles": [None, {"y": 10}]}
    per_word = {**base, "wordStyles": [{"scale": 140}, {"scale": 140, "y": 10}]}
    project = {"width": 200, "height": 200, "fps": 2, "segs": [[0, 1]], "layers": [base, shared, per_word]}
    rendered = editor.motion_clips(project, cache=tmp_path, library=[
        {"id": "test", "kind": kind, "code": scene if kind == "scene" else ""}])

    def pixels(layer):
        folder, meta = rendered[id(layer)]
        with Image.open(folder / "0001.png") as image:
            return meta["dx"], meta["dy"], image.size, image.tobytes()

    assert pixels(shared) == pixels(per_word)
    assert pixels(shared) != pixels(base)


def test_template_is_one_saved_layer_with_independent_timing_and_stacking():
    from copy import deepcopy
    group = {"type": "template", "name": "Lower third", "length": 2, "x": .6, "y": .4, "row": 3,
             "t0": .5, "t1": 4, "pieces": [
                 {"type": "motion", "text": "Name", "rt0": 0, "rt1": 1, "x": .2, "y": .5},
                 {"type": "motion", "shape": "rect", "rt0": 1, "rt1": 2}]}
    project = {"layers": [group], "segs": [[0, 1.5], [2, 5]]}
    snapshot = deepcopy(project)
    first, last = editor.render_layers(project)
    assert (first["t0"], first["t1"], first["row"]) == (.5, 1.5, 3)
    assert (first["x"], first["y"]) == pytest.approx((.3, .4))
    assert (last["t0"], last["t1"], last["shape"]) == (2, 4, "rect")
    assert project == snapshot
    group["t1"] = 1
    trimmed, = editor.render_layers(project)
    assert (trimmed["t0"], trimmed["t1"]) == (.5, 1)
    group["off"] = True
    assert not editor.render_layers(project)
    group.update(off=False, t0=1.5, t1=2)
    assert not editor.render_layers(project)


def test_parent_chain_keeps_ancestor_order_and_tracks_an_extended_group():
    pieces = [{"type": "motion", "pieceId": "root", "shape": "rect", "rt0": 0, "rt1": 2},
              {"type": "motion", "pieceId": "mid", "stickTo": "root", "rt0": .25, "rt1": 2},
              {"type": "motion", "stickTo": "mid", "rt0": .5, "rt1": 2}]
    group = {"type": "template", "pieces": pieces, "length": 2, "t0": 3, "t1": 7}
    child = editor.render_layers({"layers": [group], "segs": [[0, 8]]})[-1]
    chain = child["stickChain"]
    assert [(x["parent"]["pieceId"], x["offset"], x["duration"]) for x in chain] == [
        ("mid", .25, 3.75), ("root", .5, 4)]


def test_stuck_child_moves_and_resizes_with_morphing_parent_on_export(tmp_path):
    from PIL import Image
    require_motion_renderer()
    parent = {"type": "motion", "anim": "", "pieceId": "parent", "shape": "rect", "sw": .5, "sh": .2,
              "fill": "#ffffff", "x": .5, "y": .5, "rt0": 0, "rt1": 1,
              "kf": [{"t": 0, "geom": {"sw": .5, "sh": .2}},
                     {"t": 1, "e": "linear", "dx": .15, "dy": .1, "geom": {"sw": .75, "sh": .4}}]}
    child = {"type": "motion", "anim": "", "shape": "rect", "sw": .1, "sh": .08, "fill": "#ffffff",
             "x": .6, "y": .5, "rt0": 0, "rt1": 1, "stickTo": "parent", "stickBind": [2, 0, 0, 5, -.5, -2]}
    group = {"type": "template", "pieces": [parent, child], "length": 1, "t0": 0, "t1": 1}
    project = {"layers": [group], "segs": [[0, 1]], "width": 200, "height": 200, "fps": 4}
    project["layers"] = editor.render_layers(project)
    target = project["layers"][-1]
    folder, meta = editor.motion_clips(project, cache=tmp_path, library=[{"id": "", "code": ""}])[id(target)]
    for frame, expected in [(1, (120, 100, 20, 16)), (5, (160, 120, 30, 32))]:
        with Image.open(folder / f"{frame:04}.png") as im:
            x0, y0, x1, y1 = im.getchannel("A").point(lambda a: 255 if a > 127 else 0).getbbox()
        result = (target["x"] * 200 + meta["dx"] + (x0+x1)/2,
                  target["y"] * 200 + meta["dy"] + (y0+y1)/2, x1-x0, y1-y0)
        assert result == pytest.approx(expected, abs=1)


def test_creation_media_mask_morph_and_video_frames(tmp_path, monkeypatch):
    from PIL import Image
    require_motion_renderer()
    monkeypatch.setattr(editor.creation_media, "FOLDER", tmp_path / "media")
    source = tmp_path / "signal.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=80x80:r=4:d=0.5",
                    "-f", "lavfi", "-i", "color=lime:s=80x80:r=4:d=0.5", "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(source)], check=True)
    with source.open("rb") as stream:
        media = editor.creation_media.import_stream(source.name, stream, source.stat().st_size)
    source.unlink()
    parent = {"type":"motion", "pieceId":"matte", "anim":"", "shape":"circle", "x":.5, "y":.5,
              "sw":.5, "sh":.5, "fillTransparent":True, "rt0":0, "rt1":1,
              "kf":[{"t":0, "geom":{"rx":.25, "ry":.25}},
                    {"t":.75, "dx":.18, "geom":{"rx":0, "ry":0}, "e":"linear"}]}
    child = {"type":"motion", "anim":"", "media":media, "maskParent":True, "x":.5, "y":.5,
             "rt0":0, "rt1":1, "stickTo":"matte", "stickBind":[2,0,0,2,-.5,-.5]}
    group = {"type":"template", "pieces":[parent, child], "length":1, "t0":0, "t1":1}
    project = {"width":160, "height":160, "fps":4, "segs":[[0,1]], "layers":[group]}
    target = editor.render_layers(project)[-1]
    project["layers"] = [target]
    folder, meta = editor.motion_clips(project, cache=tmp_path/"cache", library=[])[id(target)]
    for frame, center, corner_alpha, channel in [(1,80,0,0), (4,109,255,1)]:
        with Image.open(folder / f"{frame:04}.png") as image:
            x = round(center - (80 + meta["dx"]))
            y = round(-meta["dy"])
            assert image.getpixel((x,y))[channel] > 235
            assert image.getpixel((x-36,y-36))[3] == corner_alpha
            assert image.getpixel((x-43,y))[3] == 0


def test_template_sound_import_trim_and_folder_delete(tmp_path, monkeypatch):
    import wave
    import creation_sound

    root = tmp_path / "sounds"
    root.mkdir()
    source = root / "hit.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setparams((1, 2, 48000, 0, "NONE", ""))
        audio.writeframes(b"\x00\x20" * 48000)
    monkeypatch.setattr(creation_sound, "FOLDER", tmp_path / "assets")
    assert creation_sound.list_folder(root)["files"] == ["hit.wav"]
    sound = creation_sound.import_sound(root, "hit.wav")
    assert sound["duration"] == 1 and sound["peaks"]
    source.unlink()
    assert creation_sound.asset_path(sound["asset"]).is_file()
    piece = {"type":"sound", "sound":sound, "in":.25, "rt0":1, "rt1":1.75, "vol":.4, "fadeIn":.2, "fadeOut":.3}
    item = {"id":"hit", "name":"Hit", "category":"Hits", "kind":"creation", "doc":{"len":1.75,"pieces":[piece]}}
    monkeypatch.setattr(editor, "APPDATA", tmp_path / "legacy")
    monkeypatch.setattr(editor, "PICK_FILE", tmp_path / "my-library.json")
    saved = editor.save_one_pick(item, None)[0]
    assert saved["doc"]["pieces"][0] == piece
    group = {"type":"template", "t0":0, "t1":5, "length":1.75, "pieces":[piece]}
    layer, = editor.render_layers({"segs":[[0,1.5],[3,5]], "layers":[group]})
    assert (layer["t0"], layer["t1"]) == (1,3.25)
    with pytest.raises(ValueError, match="changed"):
        editor.delete_template_folder("category", "Hits", [])
    editor.delete_template_folder("category", "Hits", ["hit"])
    assert editor.pick_lib() == [] and creation_sound.asset_path(sound["asset"]).is_file()


def test_lut_style_matches_shared_preview_and_export(tmp_path,monkeypatch):
    import numpy as np
    monkeypatch.setattr(editor,"CACHE",tmp_path/"cache")
    monkeypatch.setattr(editor,"APPDATA",tmp_path)
    original=tmp_path/"warm.cube"
    original.write_text("LUT_3D_SIZE 2\n"+"".join(f"{b} {g} {r}\n" for b in (0,1) for g in (0,1) for r in (0,1)))
    imported=editor.grading.import_lut(original,tmp_path/"color-luts")
    color={**editor.COLOR0,"bright":.14,"sat":.8,"look":{"mix":.4,"file":str(imported),"vibrance":12}}
    recipe=editor.editor_recipe(color)
    editor.lut_styles.preset(tmp_path,{"name":"Weekly look","value":recipe})
    original.unlink()
    loaded=editor.lut_styles.preset(tmp_path,{"name":"Weekly look"})
    assert loaded==recipe
    assert loaded["ed_bright"]==.14 and loaded["ed_sat"]==-.2
    chain=editor.color_filter(color)
    assert chain==editor.grading.chain(loaded,editor.CACHE/"grade-tables") and chain.startswith("lut3d=")
    export=next((editor.CACHE/"grade-tables").glob("*.cube"))
    cube=editor.grading.read_cube(str(export),export.stat().st_mtime_ns)[0]
    np.testing.assert_allclose(cube*255,editor.grading.table(*editor.grading.signature(recipe)),atol=.0001)
    assert not editor.color_filter(dict(editor.COLOR0))
