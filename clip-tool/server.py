#!/usr/bin/env python
"""Review server: JSON API + byte-range video + ui.html, on localhost only. Reuses clip.py for every rule.
   python server.py [port]   (run.bat also opens the Edge app window)"""
import argparse, contextlib, copy, io, json, math, subprocess, time, os, re, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from uuid import uuid4
from tempfile import NamedTemporaryFile, TemporaryDirectory
import grading
import layer_styles
import lut_styles
import footage
import screen_edit
import opening_hooks
import plan_cuts
import captions
import motions
import codex_client
import broll, clip, icons, learn, titlecard
import local_music
import still_frame
import short_covers
import batch_edit
import batch_styles
import appearance_styles
import picture_effects
import frame_times

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent))
sys.path.append(str(HERE.parent/"edit-tool"))
import ai_cards
import editor_ai
from pt_shared import export_settings
from pt_shared import colors as saved_colors
REDO = {}  # project out -> states that Undo stepped back over; any new change empties it
UNDO = {}  # project out -> [(clip, decisions of that clip before the change)]
LOCK = threading.Lock()  # project.json is read-modify-written per request; export saves it too


def export_context(body):
    if body.get("out"):
        a=args_for(body["out"])
        p=clip.load(a)
        mode=body.get("mode") or p["mode"]
        choice=body.get("choice")
        plan=choice if choice and choice!="@project" else p.get("intake_plan") or p.get("saved_plan_name")
        if not plan and (clip.pdir(a)/"plan.json").is_file():plan="plan.json"
        return export_settings.context(p.get("sync_original") or p["source"],"Clip Tool","Shorts" if mode=="vertical" else "Clips",plan)
    if body.get("batch"):
        batch=body["batch"]
        rows=batch_edit.manifest(batch)["items"]
        index=body.get("index",0)
        if type(index)!=int or index<0 or index>=len(rows):return export_settings.context(tool="Batch Edit")
        row=rows[index]
        p=clip.load(batch_edit.item_args(row["out"]))
        return export_settings.context(row["source"],"Batch Edit","Shorts" if p["mode"]=="vertical" else "Clips",
                                      folder=batch_edit.original_folder(batch,row) or "")
    return export_settings.context(tool=body.get("tool","Clip Tool"))


def registry():
    f = clip.APPDATA / "projects.json"
    return json.loads(f.read_text()) if f.exists() else []


VID, SUB, OUT_VID = (".mp4", ".mov", ".mkv"), (".srt", ".vtt"), (".mp4", ".mov", ".m4v", ".mkv")


def has_videos(d):
    try: return any(i.is_file() and i.suffix.lower() in VID for i in d.iterdir())
    except OSError: return False


def stream_done(folder):
    """A stream is done when its video sits in a Done folder: the one inside it (made by the Done button) or any Done folder above it under Livestreams."""
    f = Path(folder)
    try: parts = [x.lower() for x in f.resolve().relative_to(clip.LIVESTREAMS.resolve()).parts]
    except Exception: parts = []
    return "done" in parts or (f.is_dir() and not has_videos(f) and has_videos(f / "Done"))


def project_info(x):
    """Where one project stands, read from its own project.json (found by folder location, never by name): moved / not cut / cut / partly exported / exported / done."""
    info = {"missing": True, "state": "moved", "label": "Folder moved", "mark": "?", "uploaded": None, "clips": 0, "exported": 0, "dest": None}
    try:
        p = json.loads((Path(x["out"]) / "project.json").read_text(encoding="utf-8"))
        info.update(recording=Path(p["source"]).name+(" · Sync copy" if p.get("sync_original") else ""), uncut=bool(p.get("manual_full_video") or p.get("source_master")))
        if not Path(p["source"]).exists(): return info
        todo = [c for c in p["resolved"] if p["decisions"].get(c, {}).get("include") is not False]
        done = {r["name"] for h in p.get("history", []) for r in h.get("clips", [])}
        n, m = sum(1 for c in todo if clip.eff_name(p, c) in done), len(todo)
        last = next((h.get("dest") for h in reversed(p.get("history", [])) if h.get("dest")), None)
        plan = (Path(x["out"]) / "plan.json").exists()
        state, label, mark = (("done", "Done", "✓") if stream_done(x["folder"]) else ("exported", f"Exported ({n} clips)", "●") if m and n >= m else ("partial", f"Partly exported ({n} of {m})", "◐") if n else
                              ("cut", f"Cut, not exported ({m} clips)", "○") if m else ("planned", "Plan ready, not cut", "○") if plan else ("setup", "Set up, no plan yet", "○"))
        return {**info, "missing": False, "state": state, "label": label, "mark": mark, "uploaded": p.get("uploaded"), "clips": m, "exported": n,
                "dest": last or str(clip.default_dest(x["folder"], p.get("mode"))), "mode": p.get("mode")}
    except Exception: return info


def project_last_opened(row):
    try:
        return (Path(row["out"]) / ".last-opened").stat().st_mtime
    except OSError:
        try:
            return time.mktime(time.strptime(row.get("opened", ""), "%Y-%m-%d %H:%M:%S"))
        except (ValueError, TypeError, OverflowError, OSError):
            return 0


def project_missing(x): return project_info(x)["missing"]


def scan_streams():
    """Folders under Livestreams that hold a video (or whose video was moved into their own Done folder), so streams that never became a project are listed too."""
    found, skip = [], {"clips", "shorts", "long clips", ".cache", "title cards", "xml", "backups"}
    def walk(d, depth):
        try: items = list(d.iterdir())
        except OSError: return
        if any(i.is_file() and i.suffix.lower() in VID for i in items) or (depth > 0 and has_videos(d / "Done")): return found.append(d)
        if depth < 4:
            for i in sorted(items):
                if i.is_dir() and i.name.lower() not in skip: walk(i, depth + 1)
    if clip.LIVESTREAMS.is_dir(): walk(clip.LIVESTREAMS, 0)
    return found


def where(folder):
    """Folder location shown to the user: relative to the Livestreams folder when it is inside it (Done / Oct 28 / TikTok Live), else the full path."""
    try: return " / ".join(Path(folder).resolve().relative_to(clip.LIVESTREAMS.resolve()).parts)
    except Exception: return str(folder)


def clip_folders():
    """The output folders (one per date) under Youtube Clips and TikTok Shorts, and whether each was uploaded: a .uploaded file inside it (older marks: the project's own)."""
    legacy = {}
    for x in registry():
        try:
            p = json.loads((Path(x["out"]) / "project.json").read_text(encoding="utf-8"))
            if p.get("uploaded"):
                for h in p.get("history", []):
                    if h.get("dest"): legacy[str(Path(h["dest"]).resolve()).lower()] = p["uploaded"]
        except Exception: pass
    rows = []
    for root, kind in ((clip.OUTPUT_YT, "YouTube clips"), (clip.OUTPUT_TT, "TikTok Shorts")):
        if not root.is_dir(): continue
        for d in root.iterdir():
            if not d.is_dir(): continue
            mk = d / ".uploaded"
            up = (mk.read_text(errors="replace").strip() or "yes") if mk.exists() else legacy.get(str(d.resolve()).lower())
            rows.append({"path": str(d), "name": d.name, "kind": kind, "videos": sum(1 for i in d.iterdir() if i.is_file() and i.suffix.lower() in OUT_VID), "uploaded": up or None, "mtime": d.stat().st_mtime})
    return sorted(rows, key=lambda r: -r["mtime"])


def tracker():
    """Upper part: every livestream folder and what was done with it, keyed by folder location. Lower part: the output folders (Clips and Shorts) and whether they were uploaded."""
    rows, seen = [], set()
    for x in registry():
        seen.add(str(Path(x["folder"]).resolve()).lower())
        rows.append({"folder": x["folder"], "out": x["out"], "name": Path(x["folder"]).name, "where": where(x["folder"]), **project_info(x)})
    for d in scan_streams():
        if str(d.resolve()).lower() in seen: continue
        dn = stream_done(d)
        rows.append({"folder": str(d), "out": None, "name": d.name, "where": where(d), "missing": False, "state": "done" if dn else "none", "label": "Done" if dn else "Not started", "mark": "✓" if dn else "○",
                     "uploaded": None, "clips": 0, "exported": 0, "dest": str(clip.default_dest(d))})
    for r in rows:
        f = Path(r["folder"])
        r["can_done"] = not r["missing"] and r["state"] != "done" and has_videos(f)
        try: r["mtime"] = f.stat().st_mtime if f.exists() else 0
        except OSError: r["mtime"] = 0
    return {"streams": sorted(rows, key=lambda r: -r["mtime"]), "clips": clip_folders()}


def output_child(path):
    """The folder as a Path, only when it is a date folder directly inside Youtube Clips or TikTok Shorts."""
    f = Path(path).resolve()
    if not f.is_dir() or f.parent not in (clip.OUTPUT_YT.resolve(), clip.OUTPUT_TT.resolve()): raise ValueError("Only the date folders inside Youtube Clips and TikTok Shorts can be marked.")
    return f


def set_uploaded(path, value):
    f = output_child(path); mk = f / ".uploaded"
    if value: mk.write_text(clip.now())
    else:
        mk.unlink(missing_ok=True)
        for x in registry():  # an older mark kept in the project
            try:
                a = argparse.Namespace(folder=x["folder"], out=x["out"]); p = clip.load(a)
                if p.get("uploaded") and any(h.get("dest") and Path(h["dest"]).resolve() == f for h in p.get("history", [])): p.pop("uploaded"); clip.save(a, p)
            except Exception: pass
    return {}


def open_folder(path):
    f = Path(path).resolve()
    roots = [clip.OUTPUT_YT, clip.OUTPUT_TT, clip.LIVESTREAMS] + [Path(x[k]) for x in registry() for k in ("folder", "out")]
    if not f.is_dir() or not any(r.resolve() in f.parents or r.resolve() == f for r in roots): raise ValueError("That folder does not exist yet.")
    subprocess.Popen(["explorer", str(f)])


def done_stream(folder):
    """The Done button: the stream's videos and subtitle files go into a Done folder inside the stream folder; a project there keeps working (its saved paths are updated). Never overwrites; undone again if a move fails."""
    import shutil
    f = Path(folder).resolve()
    projects = [x for x in registry() if Path(x["folder"]).resolve() == f]
    if not f.is_dir() or not (projects or clip.LIVESTREAMS.resolve() in f.parents): raise ValueError("That is not a livestream folder.")
    files = [i for i in f.iterdir() if i.is_file() and i.suffix.lower() in VID + SUB]
    if not any(i.suffix.lower() in VID for i in files): raise ValueError("No video in that folder (already done?).")
    dd = f / "Done"
    clash = [i.name for i in files if (dd / i.name).exists()]
    if clash: raise ValueError("The Done folder already has: " + ", ".join(clash))
    dd.mkdir(exist_ok=True); moved = []
    try:
        for i in files: shutil.move(str(i), str(dd / i.name)); moved.append(i)
    except Exception as e:
        for i in reversed(moved): shutil.move(str(dd / i.name), str(i))
        raise ValueError(f"Could not move {i.name} ({e}). Is it open in another program? Nothing was moved.")
    for reg in projects:
        if not (Path(reg["out"]) / "project.json").exists(): continue
        a = argparse.Namespace(folder=reg["folder"], out=reg["out"]); p = clip.load(a); names = {i.name for i in moved}
        for k in ("source", "srt", "audio"):
            if p.get(k) and Path(p[k]).parent.resolve() == f and Path(p[k]).name in names: p[k] = str(dd / Path(p[k]).name)
        clip.save(a, p)
    return {"moved": [i.name for i in moved], "to": str(dd)}


def relink(out, new_folder):
    """Reconnect a project whose files were moved: the livestream folder is chosen again, the saved paths are corrected, and the project list is updated.
    If that folder has no project of its own (no Clips folder) a new project is started there. Nothing is deleted or copied."""
    r = next((x for x in registry() if x["out"] == out), None)
    if not r: raise KeyError("unknown project")
    F = Path(new_folder.strip().strip('"'))
    if not F.is_dir(): raise ValueError("That folder does not exist.")
    old = r["folder"]
    keep = (Path(r["out"]) / "project.json").exists()  # project data stayed, only the video moved
    long_folder = Path(r["out"]).name == "Long Clips"
    new_out = Path(r["out"]) if keep else F / Path(r["out"]).name
    reg = [x for x in registry() if x["out"] != r["out"] and Path(x["out"]) != new_out]
    if not (new_out / "project.json").exists():
        r2 = new_project(str(F), long_clips=long_folder)  # raises (and the old entry stays) when that folder has no video or .srt
        (clip.APPDATA / "projects.json").write_text(json.dumps([x for x in registry() if x["out"] != r["out"]], indent=1))
        return {**r2, "started": True}
    a = argparse.Namespace(folder=str(F), out=str(new_out)); p = clip.load(a)
    def swap(s):
        if not s or Path(s).exists(): return s
        if s.lower().startswith(old.lower()) and Path(str(F) + s[len(old):]).exists(): return str(F) + s[len(old):]
        return next((str(c) for c in (F / Path(s).name, F / "Done" / Path(s).name) if c.exists()), s)
    for k in ("source", "srt", "audio"): p[k] = swap(p.get(k))
    if not Path(p["source"]).exists(): raise ValueError(f"The video {Path(p['source']).name} is not in that folder.")
    for h in p.get("history", []):
        if h.get("dest") and h["dest"].lower().startswith(old.lower()): h["dest"] = str(F) + h["dest"][len(old):]
        for c in h.get("clips", []):
            if c.get("file") and c["file"].lower().startswith(old.lower()): c["file"] = str(F) + c["file"][len(old):]
    clip.save(a, p)
    reg.append({"folder": str(F), "out": str(new_out), "opened": clip.now()})
    (clip.APPDATA / "projects.json").write_text(json.dumps(reg, indent=1))
    return {"out": str(new_out), "started": False}


def args_for(out):
    r = next((x for x in registry() if x["out"] == out), None)  # only registered projects are reachable
    if not r:
        batch = batch_edit.item_args(out) if out else None
        if batch:return batch
        raise KeyError("unknown project")
    return argparse.Namespace(folder=r["folder"], out=r["out"], clips=None, force=False, no_xml=False, nvenc=False)


def payload(a):
    p, d = clip.load(a), clip.pdir(a)
    sf = d / ".cache" / "silence.json"
    try:
        silence = json.loads(sf.read_text())
        if not isinstance(silence, list):
            silence = []
    except (OSError, ValueError):
        silence = []
    font_info = {k:captions.font_info(f,f.stat().st_mtime_ns) for k,f in captions.imported(clip.APPDATA/"caption-fonts").items()}
    fonts = {k:v["family"] for k,v in font_info.items()}
    placements = {c: clip.clip_motions(p, c) for c in p["resolved"] if p["decisions"].get(c, {}).get("motions")}
    hooks = {c:clip.opening_hook(p,c) for c in p["resolved"] if p["decisions"].get(c,{}).get("opening_hook")}
    words = clip.words_of(p) or []
    rows = {c:clip.caption_rows(p,c,placements.get(c, []),hook=hooks.get(c)) for c in p["resolved"] if captions.style(p,c)["enabled"] and words}
    if p.get("batch"):
        if "video_color" not in p:
            source=Path(p["source"])
            p["video_color"]=clip.source_color(str(source),source.stat().st_mtime_ns) if source.is_file() else {}
        p["review_sdr"]=batch_edit.preview_color(p)
    inbox=clip.APPDATA/"edit-footage.json"
    shared=[f for f in json.loads(inbox.read_text(encoding="utf8")) if Path(f).is_file()] if inbox.is_file() else []
    import link_review
    current_scans={c:scan.get("stamp")==link_review.stamp(p,c) for c, d0 in p["decisions"].items()
                   if c in p["resolved"] and (scan:=d0.get("link_detection"))}
    return {"clip_order":list(p["resolved"]), "saved_covers":{c:short_covers.exists(p["decisions"].get(c,{})) for c in p["resolved"]},
            "appearance_styles":appearance_styles.choices(), "current_link_scans":current_scans,"effect_presets":picture_effects.presets(clip.APPDATA),"shared_footage":shared,"export_srt":clip.wants_srt(p),"cover_revision":f"{(d/'project.json').stat().st_mtime_ns}-{p.cover_darkness}", "export_choices":{c:{"ready":clip.export_ready(p,c),"size":clip.export_size(p,c)} for c in p["resolved"]}, "visual_styles":{**{g:list(v) for g,v in layer_styles.catalog(clip.APPDATA).items()}, "look":sorted(lut_styles.catalog(clip.APPDATA),key=str.casefold)}, "screen_defaults":screen_edit.DEFAULT, "screen_presets":screen_edit.PRESETS, "screen_output":clip.desktop_size(p), "source_fill":clip.fill_source(p), "opening_hooks":hooks,
            "music": {c:clip.music.signature(p,c) for c in p["resolved"]}, "motions": placements, "motion_defs": motion_defs([item for items in placements.values() for item in items]), "words_ready":clip.word_snapshot(p) is not None,"transcribing":word_job_running(a),"caption_font_info":font_info,"caption_fonts":fonts,"caption_windows":{c:captions.interview_windows(p["decisions"].get(c,{}),clip.eff_segs(p,c)) for c in rows},"caption_rows":rows,"p": p, "cues": [[s, e, clip.clean(t)] for s, e, t in clip.parse_srt(p["srt"])] if p.get("srt") and Path(p["srt"]).is_file() else [],
            "sil": silence, "proxy": (d / ".cache" / ("preview-sdr.mp4" if p.get("review_sdr") else "proxy.mp4")).exists(),
            "names": {c: clip.eff_name(p, c) for c in p["resolved"]}, "hist": history(p, d), "plan_newer": plan_newer(p, d), "default_dest": str(clip.default_dest(a.folder, p.get("mode"))),
            "words": words}


def hidden_output(cmd, **kwargs):
    if cmd[0]==sys.executable:cmd=[clip.worker_python(),*cmd[1:]]
    return subprocess.check_output(cmd,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),**kwargs)


def pick_folder(file=False, kind=None, start=None):
    """Native Windows folder / file dialog. Runs in its own process so Tk never touches the server threads. kind "any" = a timestamp file of any type."""
    if kind=="workspace":
        code="import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askdirectory(title='Choose a local parent folder for AI project workspaces',mustexist=True))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf-8").strip()}
    if kind=="project":
        code="import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askdirectory(title='Open a saved Clip Tool project or recording folder',mustexist=True))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf-8").strip()}
    if kind=="ocr":
        code="import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askdirectory(title='Select Tesseract OCR installation folder'))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf-8").strip()}
    if kind=="gguf":
        code="import tkinter as t,tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askopenfilename(title='Choose local AI model',filetypes=[('GGUF model','*.gguf')]))"
        return {"folder":hidden_output([sys.executable,"-c",code]).decode().strip()}
    if kind == "footage":
        code = "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askopenfilename(title='Add footage',filetypes=[('Video and images','*.mp4 *.m4v *.mov *.mkv *.webm *.jpg *.jpeg *.png *.webp')]))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf8").strip()}
    if kind == "lut":
        code = "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); print(f.askopenfilename(title='Import color LUT',filetypes=[('3D color LUT','*.cube')]))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf-8").strip()}
    if kind == "cover-icon":
        code = "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askopenfilename(title='Add cover icon',filetypes=[('Images','*.png *.webp *.jpg *.jpeg')]))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf8").strip()}
    if kind == "wallpaper":
        code = "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askopenfilename(title='Choose a desktop wallpaper',filetypes=[('Images','*.jpg *.jpeg *.png *.webp')]))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf8").strip()}
    if kind == "music":
        code = "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askdirectory(title='Choose background music folder'))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf-8").strip()}
    if kind == "any":
        code = "import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\nprint(f.askopenfilename(title='Choose the timestamp file from the other AI'))"
        return {"folder": hidden_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}
    if kind == "json":
        st = start if start and Path(start).is_dir() else ""
        code = "import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\nprint(f.askopenfilename(title='Choose the plan.json file', initialdir=%r or None, filetypes=[('JSON file', '*.json'), ('All files', '*.*')]))" % st
        return {"folder": hidden_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}
    if kind == "font":
        code = "import tkinter as t, tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(f.askopenfilename(filetypes=[('Font files','*.ttf *.otf')]))"
        return {"folder":hidden_output([sys.executable,"-X","utf8","-c",code],encoding="utf-8").strip()}
    if kind == "video":
        code = "import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\nprint(f.askopenfilename(title='Choose the livestream video', filetypes=[('Video', '*.mp4 *.mov *.mkv *.m4v *.webm')]))"
        return {"folder": hidden_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}
    if kind == "broll":
        st = start if start and Path(start).is_dir() else None
        patterns = " ".join(f"*{ext}" for ext in broll.EXT)
        code = ("import sys, tkinter as t, tkinter.filedialog as f\nsys.stdout.reconfigure(encoding='utf-8')\n"
                "r = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
                f"print(f.askopenfilename(title='Choose B-roll footage', initialdir={st!r}, filetypes=[('B-roll media', {patterns!r})]))")
        return {"folder": hidden_output([sys.executable, "-c", code], encoding="utf-8").strip().replace("/", "\\")}
    st = Path(start) if start else None  # the dialog opens here (or in the nearest folder above it that exists), not in Documents
    while st and not st.is_dir() and st != st.parent: st = st.parent
    code = ("import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
            "print(f.askopenfilename(title='Choose the logo image', filetypes=[('Images', '*.png *.jpg *.jpeg *.webp')]) if " + repr(file) + " else f.askdirectory(title='Choose the folder for the exported videos' if " + repr(bool(start)) + " else 'Choose the folder containing the livestream video', initialdir=" + repr(str(st) if st and st.is_dir() else "") + " or None))")
    return {"folder": hidden_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}


def plan_of(a):
    f = clip.pdir(a) / "plan.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


EXPORT_LOCK = threading.RLock()
EXPORTS = {}  # project out -> {"proc", "log", "at", "clips", "timer"}


def start_export(a, clips, nvenc=True, at=None, dest=None, copy=None, *, current=False):
    """Export in a background process; `at` = "HH:MM" waits until then."""
    if not clips: raise ValueError("no clips ticked")
    p = clip.load(a)
    if current and (len(clips) != 1 or clips[0] not in p["resolved"] or not clip.eff_segs(p, clips[0])):
        raise ValueError("Choose one clip with kept footage.")
    dest = dest or str(clip.default_dest(a.folder, p.get("mode")))  # never the original folder unless it is chosen on purpose
    if any((Path(dest)/(clip.eff_name(p,c)+".mp4")).resolve()==Path(p["source"]).resolve() for c in clips if c in p["resolved"]):
        raise ValueError("That export would replace the source recording. Choose another export folder or change the clip title.")
    clip.check_export_names(p, (c for c in clips if c in p["resolved"]))
    old = EXPORTS.get(a.out)
    if old and ((old["proc"] and old["proc"].poll() is None) or old.get("timer")): raise ValueError("an export is already running or scheduled")
    log = clip.pdir(a) / "export.log"
    cmd = [sys.executable, str(HERE / "clip.py"), "export", a.folder, "--out", a.out, "--clips", json.dumps(clips)] + (["--copy", json.dumps(copy)] if copy else []) + (["--nvenc"] if nvenc else []) + (["--dest", dest] if dest else [])
    if current: cmd.append("--current")
    def go():
        flags = 0x08000000 if os.name == "nt" else 0
        # The parent owns staging so even a killed worker only leaves its own files.
        with EXPORT_LOCK:
            if e.get("cancelled") or EXPORTS.get(a.out) is not e:
                return
            stage = None
            try:
                Path(dest).mkdir(parents=True, exist_ok=True)
                stage = TemporaryDirectory(dir=dest, prefix=".pt-job-", ignore_cleanup_errors=True)
                with log.open("w") as stream:
                    proc = subprocess.Popen([*cmd, "--stage-dir", stage.name], stdout=stream, stderr=subprocess.STDOUT, creationflags=flags)
                e.update(timer=None, proc=proc)
            except Exception:
                if stage: stage.cleanup()
                e.update(timer=None)
                raise
        def cleanup():
            proc.wait()
            stage.cleanup()
        threading.Thread(target=cleanup, daemon=True).start()
    e = EXPORTS[a.out] = {"proc": None, "log": log, "at": at, "clips": clips, "timer": None, "copy": copy or [], "dest": dest or str(clip.pdir(a))}
    if at:
        import datetime
        h, m = map(int, at.split(":")); now = datetime.datetime.now(); t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if t <= now: t += datetime.timedelta(days=1)
        e["timer"] = threading.Timer((t - now).total_seconds(), go); e["timer"].daemon = True; e["timer"].start()
    else: go()


def export_status(a):
    e = EXPORTS.get(a.out)
    if not e: return {"state": "none"}
    st = "cancelled" if e.get("cancelled") else "scheduled" if e.get("timer") else "running" if e["proc"] and e["proc"].poll() is None else "done" if e["proc"] and e["proc"].returncode == 0 else "failed"
    txt = e["log"].read_text(errors="replace") if e["log"].exists() else ""; L = txt.splitlines()
    finished = ("exported:", "skip (unchanged)")
    done = sum(1 for line in L if line.startswith(finished))
    stage = next((line for line in reversed(L) if line.startswith(("working: ", *finished))), "")
    cur = stage[9:].rsplit("|", 1) if stage.startswith("working: ") else None
    if st == "done" and done < len(e["clips"]):
        st = "partial" if done else "blocked"
    pct = 0.0
    pf = clip.pdir(a) / ".cache" / "ffprog.txt"
    if st == "running" and cur and pf.exists():  # ffmpeg's own progress: out_time_us of the clip being cut
        us = [l.split("=")[1] for l in pf.read_text(errors="replace").splitlines() if l.startswith("out_time_us=")]
        if us and us[-1].lstrip("-").isdigit() and float(cur[1]): pct = max(0.0, min(1.0, int(us[-1]) / 1e6 / float(cur[1])))
    return {"state": st, "at": e["at"], "clips": e["clips"], "log": txt[-600:], "total": len(e["clips"]), "done": done,
            "current": cur[0] if cur and st == "running" else "", "pct": pct, "copy": len(e.get("copy", [])), "dest": e["dest"], "id": e["proc"].pid if e["proc"] else 0}


def cancel_export(a):
    """Stops a scheduled export, or kills a running one (the export process and the ffmpeg under it) and removes the half-written video."""
    e = EXPORTS.get(a.out)
    if not e: return
    if e.get("timer"): e["timer"].cancel(); e["timer"] = None; e["cancelled"] = True
    elif e["proc"] and e["proc"].poll() is None:
        e["cancelled"] = True; subprocess.run(["taskkill", "/F", "/T", "/PID", str(e["proc"].pid)], capture_output=True); e["proc"].wait(timeout=10)


KF = {}  # (source, start) -> keyframe time


def export_info(a):
    """Per ticked clip: can it be copied without re-encoding (one piece, no cut or join), and how much earlier would the copy start (keyframe)?"""
    p = clip.load(a); rows = []
    for c in p["resolved"]:
        if not p["decisions"].get(c, {}).get("include", True): continue
        segs = clip.eff_segs(p, c); r = {"clip": c, "title": clip.raw_name(p, c), "secs": round(sum(e - s for s, e in segs), 1), "fast": clip.copy_ok(p, c), "burn": clip.burn(p, c), "vol": clip.vol(p, c) != 1, "blur": bool(clip.blurs(p, c))}
        if r["fast"]:
            k = (p["source"], round(segs[0][0], 2)); KF[k] = KF.get(k) or clip.keyframe_before(p["source"], segs[0][0]); r["early"] = round(segs[0][0] - KF[k], 2)
        rows.append(r)
    return rows


JOBS = {}  # project out -> running resolve process


def extract_audio(video):
    """Audio of one livestream file, written beside it as <name>.mp3 (mono, small enough to upload to a transcription site). An mp3 already there is kept, never overwritten."""
    v = Path(video.strip().strip('"'))
    if not v.is_file(): raise ValueError("That video file does not exist.")
    mp3 = v.with_suffix(".mp3")
    if mp3.exists(): return {"audio": str(mp3), "folder": str(v.parent), "existed": True}
    tmp = v.with_name(v.stem + ".partial.mp3")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(v), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "64k", str(tmp)], capture_output=True, text=True)
    if r.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True); raise ValueError("Could not extract the audio: " + (r.stderr.strip()[-300:] or "ffmpeg failed"))
    tmp.replace(mp3)
    return {"audio": str(mp3), "folder": str(v.parent), "existed": False, "mb": round(mp3.stat().st_size / 1e6, 1)}


def reveal_audio(path):
    f = Path(path)
    if f.suffix.lower() != ".mp3" or not f.is_file(): raise ValueError("No such audio file.")
    subprocess.Popen(f'explorer /select,"{f.resolve()}"')


SETUP_JOBS = {}
WORD_JOBS = {}


def word_progress(log):
    """A bounded, best-effort read of the latest flushed Whisper progress line."""
    try:
        with log.open("rb") as file:
            file.seek(max(0, file.seek(0, os.SEEK_END)-4096))
            pairs = re.findall(rb"([0-9]+(?:[.][0-9]+)?) */ *([0-9]+(?:[.][0-9]+)?) +min",file.read())
        if pairs:
            done, total = map(float,pairs[-1])
            if total>0 and done>0:
                return min(99, max(1, round(100*done/total)))
    except (OSError, ValueError, OverflowError):
        pass
    return None


def word_job_running(a):
    job = WORD_JOBS.get(a.out)
    return job is not None and job.poll() is None


def start_setup(a):
    d = clip.pdir(a)
    job = SETUP_JOBS.get(str(d))
    if job and job.poll() is None: return
    with (d/"transcription.log").open("w",encoding="utf-8") as log:
        SETUP_JOBS[str(d)] = subprocess.Popen([sys.executable,"-u",str(HERE/"clip.py"),"prepare",a.folder,"--out",str(d)],
            stdout=log,stderr=subprocess.STDOUT,env={**os.environ,"PYTHONIOENCODING":"utf-8"})


def locate_drop(drop):
    import clip_drop
    return clip_drop.locate(drop,registry(),clip.LIVESTREAMS,clip.APPDATA/"drop-imports")


def stitched_clips(source, boundaries):
    """Index the rendered working copy using the same timestamps as its video frames."""
    info = clip.probe(source)
    folder = source.parent
    out = folder/("Shorts" if info["height"]>info["width"] else "Clips")
    args = argparse.Namespace(folder=str(folder),out=str(out),source=str(source),srt=None)
    clip.cmd_new(args,register=False)
    project = clip.load(args)
    plan = add_stitched_rows(project, boundaries, 0)
    project["cover_default"].update(enabled=False,at_one_second=False)
    project["live_frame"] = "fit"
    clip.save(args,project)
    batch_styles.write_json(out/"plan.json",plan)
    clip.register_project(args)
    return str(out)


def add_stitched_rows(project, boundaries, start):
    names = set(project["resolved"]) | set(project["decisions"])
    used = {name.casefold() for name in names}
    used.update(clip.eff_name(project,c).casefold() for c in project["resolved"])
    rows = {}
    for i,(name,end) in enumerate(boundaries):
        if i == len(boundaries)-1:
            end = project["duration"]
        base = clip.safe_name(name)[:100] or "Video"
        key = base
        suffix = 2
        while key.casefold() in used:
            key = f"{base} ({suffix})"
            suffix += 1
        used.add(key.casefold())
        rows[key] = dict(title=key,segments=[[start,end]])
        start = end
    plan = {"clips":rows}
    records = plan_cuts.cuts(plan,project,mode=project["mode"])[0]
    if not rows or len(records)!=len(rows):
        raise ValueError("Could not match every clip to the joined recording.")
    project["resolved"].update(records)
    for key in records:
        project["decisions"][key]=dict(include=True,card=False,intro_zoom=False,music_off=True)
    return plan


def append_ready(a):
    import intake
    export=EXPORTS.get(a.out,{})
    jobs=(JOBS.get(a.out),SETUP_JOBS.get(a.out),export.get("proc"))
    if (any(job and job.poll() is None for job in jobs) or word_job_running(a)
            or export.get("timer") or intake.JOBS.get(a.out,{}).get("state")=="running"):
        raise ValueError("Wait for preparation, transcription or export to finish.")
    if Path(a.out).parent.name==".editor-ai":
        import editor_export
        if editor_export.worker_active(Path(a.out)):
            raise ValueError("Wait for the AI edit to finish.")


def start_append(a,body):
    import hashlib,stitch_videos
    append_ready(a)
    ids=body.get("ids")
    if body.get("confirmed") is not True or not isinstance(ids,list) or not 1<=len(ids)<stitch_videos.MAX:
        raise ValueError("Confirm adding 1 to 99 videos.")
    root=clip.pdir(a)
    raw=(root/"project.json").read_bytes()
    p=json.loads(raw)
    if p.get("batch") or not p.get("resolved"):
        raise ValueError("Open a Clips project first.")
    original=stitch_videos.remember(p["source"])
    try:
        if abs(original["dur"]-p["duration"])>.1:
            raise ValueError("The recording length has changed. Check the project source first.")
        result=stitch_videos.request("start",dict(ids=[original["id"],*ids],mode="smart",
            name="Extended recording",dest=str(root/"media"),confirmed=True),clip_import=True)
        job=stitch_videos.JOBS[result["id"]]
        job["append"]=dict(out=a.out,revision=hashlib.sha256(raw).hexdigest(),stamp=original["stamp"])
        return result
    finally:
        with stitch_videos.LOCK:
            stitch_videos.FILES.pop(original["id"],None)


def finish_append(job):
    import hashlib,shutil,stitch_videos
    from shot_index import store_file
    ref=job["append"]
    a=args_for(ref["out"])
    append_ready(a)
    root=clip.pdir(a)
    file=root/"project.json"
    raw=file.read_bytes()
    p=json.loads(raw)
    if hashlib.sha256(raw).hexdigest()!=ref["revision"] or stitch_videos.stamp(Path(p["source"]))!=ref["stamp"]:
        raise ValueError("The project changed during stitching. Your newer edits are saved. Reload before adding videos again.")
    info=clip.probe(Path(job["path"]))
    if (info["width"],info["height"])!=(p["width"],p["height"]):
        raise ValueError("Stitching changed the original canvas. Project update cancelled.")
    p.update(info,source=job["path"],audio=None)
    first=job["boundaries"][0][1]
    added=add_stitched_rows(p,job["boundaries"][1:],first)["clips"]
    backup=root/"backups"/("before-add-"+job["id"])
    backup.mkdir(parents=True,exist_ok=True)
    store_file(backup/"project.json",raw)
    for name in ("plan.json",".cache/words.json"):
        if (root/name).is_file():
            (backup/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(root/name,backup/name)
    # Keep transcript word IDs and all time-bound decisions. Only retire derived
    # media tied to the previous source length.
    moved=[]
    try:
        for name in ("proxy.mp4","preview-sdr.mp4","audio.f32","silence.json","browser-audio.json"):
            path=root/".cache"/name
            if path.is_file():
                target=backup/".cache"/name
                target.parent.mkdir(parents=True,exist_ok=True)
                path.rename(target)
                moved.append((path,target))
        if file.read_bytes()!=raw:
            raise ValueError("Project changed during backup. Reload and try again.")
        store_file(file,json.dumps(p,ensure_ascii=False,indent=1).encode())
    except BaseException:
        for path,target in reversed(moved):
            target.rename(path)
        raise
    # Old undo snapshots describe a different set of clips.
    UNDO.pop(a.out,None)
    REDO.pop(a.out,None)
    job["first_clip"]=next(iter(added))
    job["backup"]=str(backup)
    return a.out


def manual_project(a):
    import hashlib
    p=clip.load(a)
    key=hashlib.sha256(os.path.normcase(p["source"]).encode()).hexdigest()[:20]
    target=clip.APPDATA/"manual"/key
    job=argparse.Namespace(out=str(target),folder=a.folder)
    if not (target/"project.json").is_file():
        job.source=p["source"];job.srt=p.get("srt")
        clip.cmd_new(job,register=False)
        full=clip.load(job)
        name=Path(full["source"]).stem
        full["resolved"]=plan_cuts.cuts({"clips":{name:{"title":name,"segments":[[0,full["duration"]]]}}},full,mode=full["mode"])[0]
        full["decisions"]={name:{"card":False,"intro_zoom":False,"music_off":True}}
        full["cover_default"]["enabled"]=False
        full["manual_full_video"]=True
        clip.save(job,full)
    clip.register_project(job)
    return {"out":str(target)}


def open_saved_project(folder):
    root=Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Choose a saved project folder or the folder containing its recording.")
    registered={Path(row["out"]).resolve():row for row in registry()}
    if (root/"project.json").is_file():
        paths=[root]
    else:
        paths=[out for out,row in registered.items() if Path(row["folder"]).resolve()==root]
        paths.extend(file.parent for file in sorted(root.glob("*/project.json")))
    choices=[]
    for path in dict.fromkeys(paths):
        try:
            p=json.loads((path/"project.json").read_text(encoding="utf-8-sig"))
        except (OSError,ValueError):
            continue
        if not isinstance(p,dict) or p.get("batch") or not isinstance(p.get("source"),str) or not p["source"]:
            continue
        if not isinstance(p.get("resolved"),dict) or not isinstance(p.get("decisions"),dict):
            continue
        source=Path(p["source"])
        kind=("Full video" if p.get("manual_full_video") or p.get("source_master") else "Setup" if not p["resolved"] else
              "Shorts" if p.get("mode")=="vertical" else "Clips")
        label=f"{kind} · {source.name}" + (" · Sync copy" if p.get("sync_original") else "")
        if path.parent not in (clip.APPDATA/"intake", clip.APPDATA/"manual"):
            label+=f" · {path.name}"
        row=registered.get(path)
        choices.append({"out":row["out"] if row else str(path),"folder":row["folder"] if row else str(source.parent),
                        "label":label})
    if not choices:
        raise ValueError("No saved Clip Tool project found. Choose its project or recording folder, or use Choose folder to start a new project.")
    if len(choices)>1:
        return {"choices":choices}
    row=choices[0]
    if Path(row["out"]).resolve() not in registered:
        clip.register_project(argparse.Namespace(out=row["out"],folder=row["folder"]))
    return {"out":row["out"]}


def new_project(folder, long_clips=False, video=None,choose_source=False):
    """Register the recording and read its metadata. Setup work starts from the user's cut button."""
    source=Path(video).expanduser().resolve() if video else None
    if source and (not source.is_file() or source.suffix.lower() not in (".mp4",".mov",".mkv",".webm",".m4v")):
        raise ValueError("Choose a livestream recording.")
    root=source.parent if source else Path(folder.strip().strip('"')).expanduser().resolve()
    if not root.is_dir():raise ValueError("That folder does not exist.")
    if source is None:
        videos=[f for f in root.iterdir() if f.is_file() and f.suffix.lower() in (".mp4",".mov",".mkv",".webm",".m4v")]
        if not videos:raise ValueError("No video file in the folder.")
        if choose_source and len(videos)>1:
            return {"sources":[{"name":f.name,"path":str(f)} for f in sorted(videos,key=lambda f:f.name.casefold())]}
        source=max(videos,key=lambda f:f.stat().st_size)
    # Keep the recording folder free of delivery markers until a plan is cut successfully.
    import hashlib
    key=hashlib.sha256((os.path.normcase(str(source)) + ("|long" if long_clips else "")).encode()).hexdigest()[:20]
    dest=clip.APPDATA/"intake"/key
    # A previous release may have kept the only copy of a plan inside its job folder.
    if not (dest/"plan.json").is_file() and not any(root.glob("*.[jJ][sS][oO][nN]")):
        registered=[Path(row["out"]) for row in reversed(registry()) if Path(row["folder"]) == root]
        legacy=[root/"Long Clips", root/"Clips", root/"Shorts"] if long_clips else [root/"Clips", root/"Shorts", root/"Long Clips"]
        for old in dict.fromkeys(registered+legacy):
            if not (old/"plan.json").is_file():continue
            try:
                saved=json.loads((old/"project.json").read_text(encoding="utf-8"))
                if Path(saved["source"]).resolve()==source and (not long_clips or saved["mode"]=="landscape"):
                    dest=old
                    break
            except (OSError, ValueError, KeyError, TypeError):continue
    a=argparse.Namespace(folder=str(root),source=str(source),srt=None,out=str(dest),long_clips=long_clips)
    if (clip.pdir(a)/"project.json").is_file():clip.register_project(a)
    else:
        try:clip.cmd_new(a)
        except SystemExit as exc:raise ValueError(str(exc))
    return {"out":a.out}


def status(a):
    d, p = clip.pdir(a), clip.load(a)
    job = JOBS.get(a.out)
    log = d / ("recut.log" if getattr(job,"recut_snapshot",None) else "resolve.log")
    err, bf, txt = None, d / "for_claude.md", ""
    if log.exists():
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 1500))
            txt = stream.read().decode("utf-8", errors="replace")
    exit_code = job.poll() if job else None
    if (d / "plan.json").exists():  # a half-written or empty plan usually means Claude Code stopped early
        try:
            C = plan_cuts.read((d / "plan.json").read_text(encoding="utf-8-sig")); C = C.get("clips", C)
            bad = [n for n, c in (C or {}).items() if not (c.get("segments") if isinstance(c, dict) else c)]
            err = "plan.json has no clips" if not C else ("clips without segments: " + ", ".join(bad[:3])) if bad else None
        except Exception as e: err = f"plan.json cannot be read ({e})"
    import cut_workflow
    review=cut_workflow.state(a)
    setup_job = SETUP_JOBS.get(str(d))
    setup_log = d/"transcription.log"
    setup_wait = not p.get("srt") or bool(setup_job and setup_job.poll() is None)
    setup_tail = ""
    if setup_wait and setup_log.exists():
        with setup_log.open("rb") as stream:
            stream.seek(max(0,setup_log.stat().st_size-450))
            setup_tail = stream.read().decode("utf-8",errors="replace")
    return {"cut_job":review, "setup_wait":setup_wait, "setup_running":bool(setup_job and setup_job.poll() is None),
            "setup_log":setup_tail,
            "srt_path":p.get("srt"), "prompt": claude_prompt(a), "plan_error": err, "brief_age": int(time.time() - bf.stat().st_mtime) if bf.exists() and not (d / "plan.json").exists() else 0,
            "resolve_failed": bool(exit_code not in (None, 0) or (not job and "Traceback" in txt)),
            **plan_file_info(a, d),
            "folder": a.folder, "out": a.out, "brief": (d / "for_claude.md").exists(), "plan": (d / "plan.json").exists(), "resolved": len(p["resolved"]),
            "proxy": (d / ".cache" / ("preview-sdr.mp4" if p.get("review_sdr") else "proxy.mp4")).exists(), "words": (d / ".cache" / "words.json").exists(), "mode": p["mode"],
            "running": bool(job and job.poll() is None) or review.get("state")=="running", "log": txt, "exit_code": exit_code, "quiet_seconds": int(max(0,time.time()-log.stat().st_mtime)) if log.exists() else 0}


def plan_candidates(a):
    """.json files in the livestream folder that are ChatGPT's plan: [(file, plan or None, problems)], newest first. A file counts when it passes the plan check, or its name says plan (so a broken one is reported)."""
    rows = []
    for f in sorted(Path(a.folder).glob("*.json"), key=lambda x: -x.stat().st_mtime):
        try:
            plan,_,_,_=plan_cuts.editor_plan(a,f.read_text(encoding="utf-8-sig"))
            bad=[]
        except ValueError as error:
            plan,bad=None,[str(error)]
        except OSError: continue
        if plan or "plan" in f.stem.lower(): rows.append((f, plan, bad))
    return rows


def adopt_plan(a, filename=None):
    """Use a plan next to the video, asking for a selection when several are valid."""
    if (clip.pdir(a) / "plan.json").exists(): raise ValueError("This project already has a plan.")
    ok = [r for r in plan_candidates(a) if r[1]]
    if not ok: raise ValueError("No plan.json file was found next to the video.")
    if filename is None and len(ok) > 1: raise ValueError("Choose which plan to use for this project.")
    chosen = next((f for f, _, _ in ok if filename is None or f.name == filename), None)
    if chosen is None: raise ValueError("That plan is no longer available next to the video.")
    return {**save_plan(a, chosen.read_text(encoding="utf-8-sig"), chosen.name), "file": chosen.name}


def save_plan(a, text, filename=None):
    """Pasted ChatGPT answer -> plan.json in the project folder (the old plan.json is kept in backups first)."""
    import shutil
    p = clip.load(a); d = clip.pdir(a)
    import intake
    plan=plan_cuts.read(text)
    _, clean, mode, warn=plan_cuts.cuts(plan,p,mode=intake.named_mode(filename) if filename else None)
    if (d / "plan.json").exists():
        (d / "backups").mkdir(exist_ok=True); shutil.copy(d / "plan.json", d / "backups" / f"plan-{time.strftime('%Y%m%d-%H%M%S')}.json")
    from shot_index import store_file
    store_file(d/"plan.json",json.dumps(plan,indent=1,ensure_ascii=False).encode("utf-8"))
    p["saved_plan_name"] = filename
    if not p["resolved"]: p["mode"] = mode
    clip.save(a, p)
    return {"clips": len(clean["clips"]), "titles": [c.get("title") for c in clean["clips"].values() if c.get("title")], "mode": mode, "warnings": warn}


def plan_file_info(a, d):
    if (d / "plan.json").exists(): return {}
    rows = plan_candidates(a)
    options = [{"name": f.name, "mode": clip.plan_mode(plan, None)} for f, plan, _ in rows if plan]
    bad = next((r for r in rows if not r[1]), None)
    return {"plan_file": options[0]["name"] if len(options) == 1 else None, "plan_files": options,
            "plan_file_error": f"{bad[0].name}: " + " ".join(bad[2][:2]) if bad and not options else None}


def claude_prompt(a, ts=None, fix=None):
    d = clip.pdir(a)
    mode = clip.load(a)["mode"]
    ttl = (" Give each Short a distinct title within this plan. Use up to 8 plain words and make it a clear claim, number or opinion."
           if mode == "vertical" else "")
    if ttl:
        ttl += "\nFor the title field of each Short, use this style:\n" + clip.editor_instructions.value("title")
    ln = ""
    if mode == "landscape":  # length is set by the topic, 3 min is only the floor
        ln = (" Clip length: 3 minutes is the MINIMUM for a long clip, not the target. Do not aim for or round clips toward about 3 minutes. "
                "Let each topic run as long as it needs to be covered completely, from its setup to its conclusion: 4, 5, 6 minutes or more is fine. "
                "Never cut a topic short to reach a neat length, and never pad it with unrelated material to make it longer.")
    ttl_only = ttl; ttl += ln
    if ts:  # another AI already chose the clips: Claude only converts them, and polishes just the clips the user picked (cheap: no reading of the whole transcript)
        fix = [x.strip() for x in (fix or []) if x and x.strip()]
        fixtxt = ("ALL clips" if len(fix) == 1 and fix[0].lower() == "all" else "only these clips: " + "; ".join(fix)) if fix else "none"
        return (f"Convert another AI's clip file into plan.json. Do NOT choose clips: you are not the director here. Read '{ts}' (where to cut and what to keep). "
                f"The clips are exactly the ones in that file: same names, same order, same cut points. Never add, drop, merge, split or replace a clip. "
                f"From '{d / 'for_claude.md'}' read ONLY the section 'Write plan.json in this format' (the exact plan.json format) and, for each clip, the few transcript lines around its start and end times. Do not read the whole transcript and skip the rules and principles. "
                f"For each segment write the start phrase and end phrase copied exactly from those transcript lines (4-8 words) with their seconds; if the file already gives the phrases, just check them against the transcript. "
                f"Clips you may polish: {fixtxt}. For those only, you may move a start or end a few seconds so it begins on a meaningful line and ends on a finished sentence, add a missing setup sentence, or cut obvious padding; read just the transcript around that clip, and for a long clip never shorten the topic or pad it. "
                f"Every other clip is copied exactly as in the file, with no judging. Write '{d / 'plan.json'}': for each clip a one-line why (from the file), a title for Shorts if it is a Short, and needs_call listing in plain words what you changed in a polished clip or any phrase you could not find (empty for the rest). "
                f"If the file is unclear, ask me." + ttl_only)
    return f"Select clips following the editorial and format rules. Read {d / 'for_claude.md'} and write {d / 'plan.json'}." + ttl


def start_claude(a, dry=False, ts=None, fix=None):
    # Preserve the endpoint used by existing editor tabs.
    prompt = claude_prompt(a, ts, fix)
    if not dry:
        subprocess.Popen([codex_client.executable(), prompt], cwd=a.folder,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    return {"cmd": "codex", "prompt": prompt}


def open_terminal(a):
    subprocess.Popen(["powershell.exe", "-NoExit"], cwd=a.folder,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


def start_resolve(a, *, plan_only=False):
    d = clip.pdir(a)
    if not (d / "plan.json").exists(): raise ValueError("plan.json not found yet.")
    if JOBS.get(a.out) and JOBS[a.out].poll() is None:
        raise ValueError("A cut job is already running.")
    cmd = [sys.executable, "-u", str(HERE / "clip.py"), "resolve", a.folder, "--out", a.out]
    if plan_only:
        cmd.append("--plan-only")
    with (d / "resolve.log").open("w", encoding="utf-8") as log:
        JOBS[a.out] = subprocess.Popen(cmd,
                                      stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING":"utf-8"})



def history(p, d):
    """Export runs, newest first; each clip says whether the file on disk still matches the cuts as they are now."""
    cur = {clip.eff_name(p, c): c for c in p["resolved"]}
    out = []
    for h in reversed(p["history"]):
        rows = []
        for r in h["clips"]:
            c = cur.get(r["name"]); f = Path(r.get("file", ""))
            st = "gone" if c is None else "missing" if not f.exists() else "current" if clip_key_now(p, c, r.get("enc", h["settings"].startswith("nvenc"))) == r["key"] else "changed"
            rows.append({**r, "state": st, "clip": c})
        out.append({"time": h["time"], "settings": h["settings"], "clips": rows, "dest": h.get("dest") or str(d)})
    last = Path(out[0]["dest"]) if out else d
    pick = lambda n: next((str(f) for f in (last / "XML" / n, last / n) if f.exists()), None)  # XML files live in the XML folder (older exports: next to the videos)
    return {"runs": out, "xml": [x for x in (pick("Cut clips.xml"), pick("Original livestream with cuts.xml"), pick("Shorts titles.txt")) if x]}


def clip_key_now(p, c, nvenc):
    try: return clip.clip_key(p, c, nvenc)
    except OSError: return None  # source video not reachable


def open_dest(path):
    """Opens the export folder in Windows, creating it first when nothing was exported there yet (Explorer would otherwise open Documents)."""
    f = Path(path)
    if not f.is_absolute() or f.is_file(): raise ValueError("Not a folder.")
    f.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["explorer", str(f.resolve())])


def show_in_folder(a, path):
    f, p = Path(path).resolve(), clip.load(a)
    roots = [clip.pdir(a).resolve(), clip.default_dest(a.folder, p.get("mode")).resolve()] + [Path(h["dest"]).resolve() for h in p["history"] if h.get("dest")] + [Path(r["file"]).resolve().parent for h in p["history"] for r in h["clips"] if r.get("file")]
    if not any(r in f.parents or f == r for r in roots): raise ValueError("Only the project folder and your export folders can be shown.")
    subprocess.Popen(f'explorer /select,"{f}"' if f.is_file() else ["explorer", str(f)])


def wave(a, t0, t1, n):
    import source_waveform
    envelope = source_waveform.project_envelope(clip.pdir(a))
    return source_waveform.visible(envelope, t0, t1, n)


def clip_src(a):
    """(word transcript, subtitle cues) of a project, for finding what is said in a clip."""
    p = clip.load(a)
    return (clip.words_of(p) or []), (clip.parse_srt(p["srt"]) if p.get("srt") and Path(p["srt"]).is_file() else [])


def gen_title(a, c, engine="codex"):
    p = clip.load(a); text = icons.clip_text(p, c, *clip_src(a)).strip()
    if not text: raise ValueError("this clip has no transcript to read")
    taken = sorted({*clip.used_titles(a), *(re.sub(r"\s+", " ", clip.raw_name(p, o)) for o in p["resolved"] if o != c)}, key=str.lower)
    prompt = clip.editor_instructions.title_prompt(text, taken)
    if engine in ("glm","api"):
        title,_=editor_ai.complete(prompt,"title",lambda text:text.strip().strip('"'),mode=engine)
    elif engine in ("local","opencode"):
        import clip_ai_cli, cut_workflow
        title=clip_ai_cli.complete(engine,prompt,cut_workflow.cli_options(),title=True).strip().strip('"')
    elif engine == "codex":
        title=codex_client.complete(prompt).strip().strip('"')
    else:raise ValueError("Choose API, Codex, OpenCode or Local AI.")
    if not title or len(title.split()) > 8 or "\n" in title:
        raise ValueError("The model returned an invalid Short title. Try again.")
    return {"title": title}


def seg_times(p, c, i):  # effective (start, end) of segment i of clip c
    x, n = p["resolved"][c]["segments"][i], p["decisions"].get(c, {}).get("nudge", {}).get(str(i), {})
    return x["s"] + n.get("ds", 0), x["e"] + n.get("de", 0)


def insert_seg(p, c, pos, s, e, digits=2):
    """New segment at list position pos; removed/nudge indices at or after pos shift up so they keep pointing at the same segments."""
    d = p["decisions"].setdefault(c, {})
    sh = lambda i: i + 1 if i >= pos else i
    d["removed"] = [sh(i) for i in d.get("removed", [])]
    d["nudge"] = {str(sh(int(k))): v for k, v in d.get("nudge", {}).items()}
    p["resolved"][c]["segments"].insert(pos, {"s": round(s, digits), "e": round(e, digits), "first": "(added)", "last": "(added)", "flags": [], "i0": None, "i1": None})


def do_cut(p, c, i, a, b, *, margin=.05, digits=2):
    """Take [a, b] out of segment i: it now ends at a, and a new segment b..old end follows it."""
    s0, e0 = seg_times(p, c, i)
    if not s0 + margin < a < b < e0 - margin: raise ValueError("the part to cut must lie inside one kept part")
    x = p["resolved"][c]["segments"][i]; d = p["decisions"].setdefault(c, {}); n0 = d.get("nudge", {}).get(str(i), {"ds": 0, "de": 0})
    insert_seg(p, c, i + 1, b, e0, digits)
    if "link_scope" in x:p["resolved"][c]["segments"][i+1]["link_scope"]=x["link_scope"]
    d.setdefault("nudge", {})[str(i)] = {"ds": n0["ds"], "de": round(a - x["e"], digits)}


def cut_clip_pauses(p, c, pauses):
    """Split kept segments at quiet gaps without reviving footage hidden by an overlap."""
    flow = clip.flow(p, c)
    cuts = [(i, a, b) for i, s, e in flow for start, end, a, b in pauses if s + .05 < start < end < e - .05]
    if not cuts: return 0, 0
    segments = p["resolved"][c]["segments"]
    d = p["decisions"].setdefault(c, {})
    # Materialize the existing overlap trims before splitting so play order stays the same.
    kept_indices = {i for i, _, _ in flow}
    d["removed"] = [i for i in range(len(segments)) if i not in kept_indices]
    for i, s, _ in flow:
        if s > round(seg_times(p, c, i)[0], 2):
            d.setdefault("nudge", {}).setdefault(str(i), {"ds": 0, "de": 0})["ds"] = round(s - segments[i]["s"], 2)
    for i, a, b in sorted(cuts, reverse=True):
        do_cut(p, c, i, a, b)
    return len(cuts), sum(b - a for _, a, b in cuts)


def trim_silence(a, c):
    """Scan outside the edit lock, then apply to the latest kept segments in one undo step."""
    with LOCK:
        project = clip.load(a)
        if not project["resolved"] or (c is not None and c not in project["resolved"]):
            raise ValueError("Select a resolved clip first.")
    pauses = clip.quiet_pauses(project)
    with LOCK:
        p = clip.load(a)
        if p["source"] != project["source"] or not p["resolved"] or (c is not None and c not in p["resolved"]):
            raise ValueError("The project changed while scanning. Try again.")
        cuts = clip.pause_cuts(p, pauses)
        ref = c if c is not None else next(iter(p["resolved"]))
        snapshot = (ref, copy.deepcopy(p["resolved"]), strip_dec(p["decisions"]))
        count = clips_changed = 0
        seconds = 0.0
        for name in [c] if c is not None else p["resolved"]:
            n, duration = cut_clip_pauses(p, name, cuts)
            count += n
            seconds += duration
            clips_changed += bool(n)
        result = {"pauses": count, "seconds": round(seconds, 2), "clips": clips_changed}
        if count:
            clip.log_decision(a, p, ref, "trim_silence", **result)
            clip.save(a, p)
            UNDO.setdefault(a.out, []).append(snapshot)
            REDO.setdefault(a.out, []).clear()
        return {**payload(a), "trim": result}


def new_name(p, base):
    n, k = base, 2
    while n in p["resolved"]: n, k = f"{base} ({k})", k + 1
    return n


def swap_segs(p, c, i, j):
    sg, d = p["resolved"][c]["segments"], p["decisions"].setdefault(c, {})
    sg[i], sg[j] = sg[j], sg[i]
    sw = lambda k: j if k == i else i if k == j else k
    d["removed"] = [sw(k) for k in d.get("removed", [])]
    d["nudge"] = {str(sw(int(k))): v for k, v in d.get("nudge", {}).items()}


def copy_segment_broll(p, src, dst, idx):
    """Carry planned shots with the source footage that holds their start."""
    original, target = p["resolved"][src], p["resolved"][dst]
    if not original.get("broll"): return
    ranges = [seg_times(p, src, i) for i in idx]
    decision = p["decisions"].get(src, {})
    edits = decision.get("broll_plan_edits", {})
    for i, entry in enumerate(original["broll"]):
        key = str(i)
        times = edits.get(key) or entry
        if not any(s <= times["start"] < e for s, e in ranges): continue
        if "broll" not in target:
            target["broll"], target["broll_match_names"] = [], True
        target_edits = p["decisions"].setdefault(dst, {}).setdefault("broll_plan_edits", {})
        if any(e == entry and target_edits.get(str(j), e) == edits.get(key, entry) for j, e in enumerate(target["broll"])): continue
        if key in edits: target_edits[str(len(target["broll"]))] = copy.deepcopy(edits[key])
        target["broll"].append(dict(entry))
        key = f"auto:{broll.family(entry['file'])}"
        background = decision.get("broll_backgrounds", {}).get(key)
        if background:p["decisions"][dst].setdefault("broll_backgrounds",{}).setdefault(key,dict(background))
        position = decision.get("broll_positions", {}).get(key)
        if position:
            p["decisions"][dst].setdefault("broll_positions", {}).setdefault(key, dict(position))


def move_segs(p, src, dst, idx):
    """Move segments idx of clip src to the end of clip dst, with their nudges and removed marks."""
    ds, dd = p["decisions"].setdefault(src, {}), p["decisions"].setdefault(dst, {}); base = len(p["resolved"][dst]["segments"])
    copy_segment_broll(p, src, dst, idx)
    for n, k in enumerate(idx):
        p["resolved"][dst]["segments"].append(p["resolved"][src]["segments"][k])
        if str(k) in ds.get("nudge", {}): dd.setdefault("nudge", {})[str(base + n)] = ds["nudge"][str(k)]
        if k in ds.get("removed", []): dd.setdefault("removed", []).append(base + n)
    keep = [k for k in range(len(p["resolved"][src]["segments"])) if k not in idx]
    p["resolved"][src]["segments"] = [p["resolved"][src]["segments"][k] for k in keep]
    ds["removed"] = [keep.index(k) for k in ds.get("removed", []) if k in keep]
    ds["nudge"] = {str(keep.index(int(k))): v for k, v in ds.get("nudge", {}).items() if int(k) in keep}


def text_cut(p, c, a, b):
    """Delete the words between a and b: every kept part that overlaps loses that stretch (whole part gone, an edge trimmed, or a hole cut)."""
    d = p["decisions"].setdefault(c, {})
    for i in range(len(p["resolved"][c]["segments"]) - 1, -1, -1):  # latest first: inserting a piece shifts only later indices
        if i in d.get("removed", []): continue
        s, e = seg_times(p, c, i); lo, hi = max(a, s), min(b, e); x = p["resolved"][c]["segments"][i]
        if hi - lo < .02: continue
        n = dict(d.get("nudge", {}).get(str(i), {"ds": 0, "de": 0}))
        if lo <= s + .02 and hi >= e - .02: d["removed"] = sorted(set(d.get("removed", [])) | {i})
        elif lo <= s + .02 and e - hi >= .2: n["ds"] = round(hi - x["s"], 2); d.setdefault("nudge", {})[str(i)] = n
        elif hi >= e - .02 and lo - s >= .2: n["de"] = round(lo - x["e"], 2); d.setdefault("nudge", {})[str(i)] = n
        elif s + .2 < lo and hi < e - .2: do_cut(p, c, i, lo, hi)
        else: d["removed"] = sorted(set(d.get("removed", [])) | {i})  # what is left would be under 0.2 s


def apply_link_cuts(p,c,cuts, precise=False):
    """Edit the particular occurrence the reviewer saw, even when source time repeats."""
    flow=clip.flow(p,c);segments=p["resolved"][c]["segments"];d=p["decisions"].setdefault(c,{})
    margin=1e-7 if precise else .05
    parents=list(range(len(segments)))
    kept={i for i,_,_ in flow}
    d["removed"]=[i for i in range(len(segments)) if i not in kept]
    for i,s,_ in flow:
        if s>seg_times(p,c,i)[0]:
            d.setdefault("nudge",{}).setdefault(str(i),{"ds":0,"de":0})["ds"]=round(s-segments[i]["s"],3)
    for i,ranges in sorted(cuts.items(),reverse=True):
        merged=[]
        for start,end in sorted(ranges):
            if merged and start<=merged[-1][1]+margin:
                merged[-1]=(merged[-1][0],max(merged[-1][1],end))
            else:merged.append((start,end))
        for start,end in reversed(merged):
            lo,hi=seg_times(p,c,i)
            if start<=lo+margin and end>=hi-margin:
                d["removed"].append(i)
            elif start<=lo+margin:
                d.setdefault("nudge",{}).setdefault(str(i),{"ds":0,"de":0})["ds"]=round(end-segments[i]["s"],6 if precise else 3)
            elif end>=hi-margin:
                d.setdefault("nudge",{}).setdefault(str(i),{"ds":0,"de":0})["de"]=round(start-segments[i]["e"],6 if precise else 3)
            else:
                do_cut(p,c,i,start,end,margin=margin,digits=6 if precise else 2)
                parents.insert(i+1,parents[i])
    return parents


def text_keep(p, c, a, b):
    """Put the words between a and b back: restore removed parts they overlap, then fill what is still missing by extending a neighbour or adding a piece."""
    d = p["decisions"].setdefault(c, {}); segs = p["resolved"][c]["segments"]
    d["removed"] = [i for i in d.get("removed", []) if not (min(b, seg_times(p, c, i)[1]) - max(a, seg_times(p, c, i)[0]) > .05)]
    cover = sorted((seg_times(p, c, i) for i in range(len(segs)) if i not in d.get("removed", [])))
    gaps, t = [], a
    for s, e in cover:
        if e <= t or s >= b: continue
        if s > t + .05: gaps.append((t, s))
        t = max(t, e)
    if b > t + .05: gaps.append((t, b))
    for g0, g1 in gaps:
        live = [i for i in range(len(segs)) if i not in d.get("removed", [])]
        left = next((i for i in live if abs(seg_times(p, c, i)[1] - g0) <= 1.5), None); right = next((i for i in live if abs(seg_times(p, c, i)[0] - g1) <= 1.5), None)
        if left is not None: d.setdefault("nudge", {}).setdefault(str(left), {"ds": 0, "de": 0})["de"] = round(g1 - segs[left]["e"], 2)
        elif right is not None: d.setdefault("nudge", {}).setdefault(str(right), {"ds": 0, "de": 0})["ds"] = round(g0 - segs[right]["s"], 2)
        else: insert_seg(p, c, next((i for i, x in enumerate(segs) if x["s"] > g0), len(segs)), g0, g1)


def strip_dec(D):  # decisions without their log lists, for undo snapshots
    return copy.deepcopy({k: {kk: vv for kk, vv in v.items() if kk != "log"} for k, v in D.items()})


def finish_recut(a):
    job = JOBS.get(a.out)
    if not job or not getattr(job, "recut_snapshot", None):
        return
    result = job.poll()
    if result is None:
        raise ValueError("Wait for the recut to finish before editing.")
    if result == 0:
        UNDO.setdefault(a.out, []).append(job.recut_snapshot)
        REDO.setdefault(a.out, []).clear()
    job.recut_snapshot = None


def start_recut(a, c):
    """Reset one clip to the plan: its cut points are found again in the background and its manual edits are dropped. Undo brings them back."""
    d = clip.pdir(a)
    if not (d / "plan.json").exists(): raise ValueError("plan.json not found.")
    plan = json.loads((d / "plan.json").read_text(encoding="utf-8")); names = plan.get("clips", plan)
    if c not in names: raise ValueError("This clip was made by hand, so it is not in the plan. Use Undo to step back instead.")
    if JOBS.get(a.out) and JOBS[a.out].poll() is None: raise ValueError("The tool is still busy finding cut points. Try again in a moment.")
    finish_recut(a)
    p = clip.load(a)
    with (d / "recut.log").open("w") as log:
        job = subprocess.Popen([sys.executable, str(HERE / "clip.py"), "resolve", a.folder, "--out", a.out, "--only", c],
                               stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    job.recut_snapshot = (c, p["resolved"], strip_dec(p["decisions"]))
    JOBS[a.out] = job


def plan_newer(p, d):
    """True when plan.json was written after the clips were last cut: a new plan is waiting (e.g. written by Claude Code from another AI's picks)."""
    f = d / "plan.json"
    try: return f.exists() and bool(p.get("resolved_at")) and f.stat().st_mtime > time.mktime(time.strptime(p["resolved_at"], "%Y-%m-%d %H:%M:%S")) + 2
    except ValueError: return False


def load_plan(a):
    """Use the plan.json that is already in the folder: the project and the old plan are backed up, the clips are cleared, plan.json stays, and 'Cut the clips' is next."""
    import shutil
    d = clip.pdir(a)
    if not (d / "plan.json").exists(): raise ValueError("There is no plan.json in the Clips folder.")
    if JOBS.get(a.out) and JOBS[a.out].poll() is None: raise ValueError("A cut job is already running.")
    bk = d / "backups"; bk.mkdir(exist_ok=True); t = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(d / "project.json", bk / f"project-{t}.json"); shutil.copy2(d / "plan.json", bk / f"plan-{t}.json")
    p = clip.load(a); p["resolved"], p["decisions"], p["skipped"] = {}, {}, []; p.pop("resolved_at", None)
    p["mode"] = clip.plan_mode(plan_of(a), p["mode"])
    clip.save(a, p)
    JOBS.pop(a.out, None)
    UNDO.pop(a.out, None); REDO.pop(a.out, None)
    return {"backup": str(bk)}


def replan(a):
    """Back to 'let Claude choose the clips': the current plan and the project (clips, edits, notes) are saved in Clips/backups first."""
    import shutil
    d = clip.pdir(a); bk = d / "backups"; bk.mkdir(exist_ok=True); t = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(d / "project.json", bk / f"project-{t}.json")
    if (d / "plan.json").exists(): shutil.move(str(d / "plan.json"), str(bk / f"plan-{t}.json"))
    p = clip.load(a); p["resolved"], p["decisions"], p["skipped"] = {}, {}, []; p.pop("resolved_at", None); clip.save(a, p)  # exports in the history stay
    JOBS.pop(a.out, None)
    UNDO.pop(a.out, None); REDO.pop(a.out, None)
    return {"backup": str(bk)}


def premiere_plan(a, text):
    """What a Premiere XML would change here: per clip found in it, 'same', 'changed' (an existing clip gets new cut points) or 'new' (becomes a new clip)."""
    p = clip.load(a); items, skipped = [], []
    try: found = clip.read_premiere_xml(text, p["source"])
    except Exception as ex: raise ValueError(f"this is not a Premiere XML I can read ({ex})")
    names = {}
    for c in p["resolved"]:
        for n in (c, clip.eff_name(p, c), clip.raw_name(p, c)): names.setdefault(n, c)
    for x in found:
        segs = [(max(0, s), min(e, p["duration"])) for s, e in x["segs"] if e > 0 and s < p["duration"]]
        if not segs or any(e - s < .2 for s, e in segs): skipped.append(x["name"]); continue
        c = names.get(x["name"]); old = clip.eff_segs(p, c) if c else None
        same = old is not None and len(old) == len(segs) and all(abs(o[0] - n[0]) < .06 and abs(o[1] - n[1]) < .06 for o, n in zip(old, segs))
        items.append({"name": x["name"], "clip": c, "status": "same" if same else "changed" if c else "new", "old": old, "segs": segs, "secs": round(sum(e - s for s, e in segs), 1)})
    return {"items": items, "skipped": skipped, "source": Path(p["source"]).name}


def split_audio(p, source):
    """Carry the source clip's voice mix into a new piece of the same cut."""
    row = p["decisions"].get(source, {})
    return {key:row[key] for key in ("vol", "level_speech") if key in row}


def edit_broll(p, c, shot, timing=None):
    """Retime or remove a shot, including a legacy transcript match."""
    d = p["decisions"][c]
    positions = d.get("broll_positions", {})
    backgrounds=d.get("broll_backgrounds",{})
    if "plan_id" in shot:
        edited = None if timing is None else {"start": timing["src"], "end": timing["src"] + timing["dur"], "t": timing["t"]}
        if edited is not None:
            edited.update(repeat=True, source_start=timing.get("source_start",shot.get("source_start",0)))
        d.setdefault("broll_plan_edits", {})[str(shot["plan_id"])] = edited
    elif shot.get("manual"):
        items = p["broll_add"][c]
        index = shot["manual_id"]
        if timing is None: items.pop(index)
        else: items[index].update(timing)
    else:
        p.setdefault("broll_skip", {}).setdefault(c, []).append(shot["file"])
        if timing is not None:
            item = {"id": uuid4().hex, "file": shot["file"], **timing}
            p.setdefault("broll_add", {}).setdefault(c, []).append(item)
            if shot["key"] in backgrounds:backgrounds[f"manual:{item['id']}"]=backgrounds.pop(shot["key"])
            if shot["key"] in positions: positions[f"manual:{item['id']}"] = positions.pop(shot["key"])
    if timing is None:
        positions.pop(shot["key"],None)
        backgrounds.pop(shot["key"],None)


def broll_at_playhead(p, c, b):
    if p["mode"] != "vertical" or c not in p["resolved"]:
        raise ValueError("Select a Short first.")
    path = Path(b["file"])
    if b.get("library"):
        files = broll.assets()
        if str(path) not in files.values(): raise ValueError("Choose footage from the B-roll library.")
        group = broll.variant_groups(files)[broll.family(path)]
        path = Path(broll.pick_variant(p, c, (files[name] for name in group)))
    if not broll.media_file(path): raise ValueError("Choose an existing B-roll video or image.")
    file = str(path.resolve())
    src, duration = float(b["src"]), float(b.get("dur", 3))
    near = float(b["near"]) if b.get("near") is not None else src
    if not all(math.isfinite(v) for v in (src, duration, near)):
        raise ValueError("Use a valid playhead time and duration.")
    segs = clip.eff_segs(p, c)
    length = round(sum(e - s for s, e in segs), 2)
    if length < .01: raise ValueError("The clip has no room for B-roll.")
    target = clip.clip_time(p, c, src, near=near, snap=True)[0]
    t = round(max(0, min(target, length - .01)), 2)
    shots = clip.broll_of(p, c, include_hidden=True)
    old = next((x for x in shots if x["t"] <= t < round(x["t"] + x["dur"], 2)), None)
    end = min((x["t"] for x in shots if x["t"] > t), default=length)
    try:
        broll.shape(file)  # confirm that FFmpeg can read a video or image stream
        broll.seconds(file)
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        raise ValueError("FFmpeg could not read the selected footage.") from None
    dur = round(min(max(.1, duration), end - t), 2)
    if dur < .01: raise ValueError("There is no room for B-roll at the playhead.")
    return {"id": uuid4().hex, "file": file, "src": clip.clip_source_at(segs, t), "t": t, "dur": dur}, old


def motion_defs(items):
    keys = {layer.get("anim") for item in items for layer in item["layers"] if layer.get("anim")}
    keys.update(link["parent"]["anim"] for item in items for layer in item["layers"] for link in layer.get("stickChain", []) if link["parent"].get("anim"))
    if not keys:
        return {}
    library = motions.catalog(motions.catalog_stamp())
    definitions = library["motions"]
    selected = {k: definitions[k] for k in keys if k in definitions}
    if any(m.get("kind") == "scene" for m in selected.values()):
        files = [f.name for f in Path(library["fonts_dir"]).glob("*") if f.suffix.lower() in {".ttf", ".otf"}]
        return {k: ({**m, "sceneFonts": files} if m.get("kind") == "scene" else m) for k,m in selected.items()}
    return selected


def selected_motion(p, b):
    c = b["clip"]
    if c not in p["resolved"]:
        raise ValueError("Choose a clip first.")
    library = motions.catalog(motions.catalog_stamp())
    template = library["templates"].get(b["template"])
    if not template:
        raise ValueError("Refresh the template library and choose a template.")
    words = clip.words_of(p) or []
    if "playhead" in b:
        first, last = motions.playhead_phrase(words, clip.eff_segs(p, c), float(b["playhead"]), template["doc"], library["motions"])
    else:
        first, last = sorted((int(b["first"]), int(b["last"])))
    if not 0 <= first <= last < len(words):
        raise ValueError("Select transcript words in this clip.")
    entry = {"id": uuid4().hex, "template": b["template"], "name": template["name"],
             "source": [words[first][1], words[last][2]]}
    if "playhead" in b: entry["playhead"] = float(b["playhead"])
    preview, = motions.resolve(p, c, clip.eff_segs(p,c), words, [entry])
    if not preview["layers"]:
        raise ValueError(preview.get("error") or "Select words inside a retained segment.")
    return entry, preview


def edit_motion(p, c, b):
    old = next((m for m in p["decisions"].get(c,{}).get("motions",[]) if m["id"] == b["id"]), None)
    if not old:
        raise ValueError("This animation has been removed.")
    if b["action"] in ("motionplacement", "motionplacementdefault"):
        return {**old, "placement": motions.validate_placement(b["placement"])}
    if b["action"] == "motionmove":
        new, resolved = selected_motion(p, {**b, "template":old["template"]})
        entry = {**new, "id":old["id"], "overrides":old.get("overrides",{})}
        for key in ("placement", "wordPlacements"):
            if key in old:
                entry[key] = old[key]
        if "timing" in old:
            start = resolved["span"][0]
            total = sum(e-s for s,e in clip.eff_segs(p,c))
            entry.update(timing=[start,min(total,start+old["timing"][1]-old["timing"][0])],
                         atSource=resolved["ranges"][0][0], wordIds=resolved["boundIds"])
        return entry
    segments = clip.eff_segs(p,c)
    words = clip.words_of(p) or []
    item, = motions.resolve(p,c,segments,words,[old])
    if not item["layers"]:
        raise ValueError(item.get("error") or "Move this animation onto a kept phrase first.")
    if b["action"]=="motionreplace":
        library=motions.catalog(motions.catalog_stamp())
        replacement=library["templates"].get(b["template"])
        if not replacement: raise ValueError("Choose an available motion template.")
        entry={**old,"template":b["template"],"name":replacement["name"],"timing":item["span"]}
        for key in ("wordPlacements","overrides"): entry.pop(key,None)
        check,=motions.resolve(p,c,segments,words,[entry])
        if not check.get("layers"): raise ValueError(check.get("error") or "This template cannot use the current phrase.")
        return entry
    if b["action"] == "motiontext":
        overrides = dict(old.get("overrides",{}))
        valid = {f["key"] for f in item["fields"]}
        for key, value in b["changes"].items():
            if (key not in valid and not (key in overrides and value is None)) or (value is not None and not isinstance(value,str)):
                raise ValueError("The template fields changed. Refresh the animation and try again.")
            if value is None:
                overrides.pop(key,None)
            else:
                overrides[key] = value
        return {**old, "overrides":overrides}
    if b["action"] == "motionwordplacement":
        key = b["key"]
        if key not in {word["key"] for word in item["wordControls"]}:
            raise ValueError("That word is no longer in the animation.")
        placements = dict(old.get("wordPlacements", {}))
        if b["placement"] is None:
            placements.pop(key, None)
        else:
            placements[key] = {**placements.get(key, {}), **motions.validate_word_placement(b["placement"])}
        return {**old, "wordPlacements": placements}
    start, duration = float(b["t"]), float(b["dur"])
    total = sum(e-s for s,e in segments)
    end = start + duration
    if not all(map(math.isfinite,(start,end))) or not 0 <= start < total or duration <= 0 or end > total + .001:
        raise ValueError("Keep both animation edges inside the assembled clip.")
    if b["edge"] not in ("move","start","end"):
        raise ValueError("Choose a valid animation edge.")
    entry = {**old,"timing":[start,min(total,end)],"wordIds":list(dict.fromkeys(item["boundIds"]))}
    parts = motions.timeline_parts(segments,start,min(end,total))
    source, first_end = parts[0]
    entry["atSource"] = source
    if b["edge"] == "move":
        # Rebind automatic fields to speech at the new position. A move into silence
        # keeps the existing wording. User overrides always travel with the block.
        try:
            new, resolved = selected_motion(p, {"clip":c,"template":old["template"],"playhead":source})
        except motions.NoSpeechAtPlayhead:
            pass
        else:
            ids = [i for i in resolved["boundIds"] if words[i][1] < first_end]
            if ids:
                entry.update(source=new["source"],playhead=source,wordIds=ids)
    return entry


def generate_missing_cover(a,c):
    import smart_cover
    def project():
        p=clip.load(a)
        if p.get("mode")!="vertical" or c not in p["resolved"]:
            raise ValueError("Choose a Short.")
        if not p["decisions"].get(c,{}).get("include",True) or not clip.eff_segs(p,c):
            raise ValueError("This clip is no longer selected or has no kept footage.")
        return p
    def stamp(p):
        return (clip.clip_key(p,c,False),clip.card_title(p,c),clip.card_icon(p,c),
                short_covers.for_clip(p,c),p.get("headline_fill"),p["source"],Path(p["source"]).stat().st_mtime_ns)
    with LOCK:
        p=project()
        if short_covers.exists(p["decisions"].get(c,{})):return {"created":False}
        before=stamp(p)
    cover=smart_cover.generate(a,p,c)
    with LOCK:
        latest=project()
        if short_covers.exists(latest["decisions"].get(c,{})):return {"created":False}
        if stamp(latest)!=before:raise ValueError("The clip changed during capture. Click Generate Cover to retry.")
        decide(a,{"action":"cover","clip":c,"value":cover,"generated":True})
        return {"created":True}


def apply_cover_changes(a,c,b):
    original=clip.load(a)
    if original["mode"]!="vertical" or c not in original["resolved"]:raise ValueError("Choose a Short first.")
    batch=original.get("batch")
    timing = b["action"] == "coversecond"
    report = {"clips":0, "locked":0, "missing":0, "short":0}
    if timing and (type(b.get("value")) is not bool or type(b.get("all",False)) is not bool):
        raise ValueError("Choose an on/off value for the one-second cover.")
    with batch_edit.LOCK if batch else contextlib.nullcontext():
        data = batch_edit.editable_batch(batch) if batch else None
        bulk = not timing or b.get("all") or (data and data.get("linked_from") is not None)
        sources = [args_for(r["out"]) for r in data["items"]] if data and bulk else [a]
        staged=[]
        for other in sources:
            before=clip.load(other)
            if before["mode"]!="vertical":continue
            after=copy.deepcopy(before)
            for name in (after["resolved"] if bulk else [c]):
                decision=after["decisions"].setdefault(name,{})
                if decision.get("appearance_locked") and (other.out!=a.out or name!=c):
                    report["locked"] += 1
                    continue
                if b["action"] == "coverpaint":
                    short_covers.apply_title_paint({"resolved": {name: after["resolved"][name]},
                                                   "decisions": after["decisions"],
                                                   "cover_default": after.get("cover_default", {})}, b["layers"])
                elif timing:
                    report["clips"] += 1
                    if b["value"]:
                        if sum(end-start for start,end in clip.eff_segs(after,name)) <= 1:
                            report["short"] += 1
                        elif not batch and not short_covers.exists(decision):
                            report["missing"] += 1
                    decision.setdefault("cover",{})["at_one_second"] = b["value"]
                    decision.pop("muted_cover_timing",None)
                else:
                    plan=clip.cover_plan(after,name)
                    short_covers.apply_placement(decision,plan,b["artwork"],b["layers"])
            if after!=before:staged.append((other,before,after))
        batch_edit.save_batch_projects(staged)
        for other,before,_ in staged:
            name=c if other.out==a.out else next(iter(before["resolved"]))
            UNDO.setdefault(other.out,[]).append((name,before["resolved"],strip_dec(before["decisions"])))
            REDO.setdefault(other.out,[]).clear()
    if timing:return report


def restyle_graphics(a,p,c,uid=None):
    sources=[v for v in p["decisions"].get(c,{}).get("footage",[]) if v.get("aiCard") and (uid is None or v["id"]==uid)]
    if not sources:
        if uid is not None:
            raise ValueError("Select a motion graphic first.")
        return
    rows=None
    def local_only(prompt):
        raise ValueError("This graphic needs its saved design before applying styles.")
    for name,decision in p["decisions"].items():
        if name==c and uid is None:continue
        if decision.get("appearance_locked") and name!=c:continue
        targets=[v for v in decision.get("footage",[]) if v.get("aiCard")]
        for i,target in enumerate(targets):
            source=sources[min(i,len(sources)-1)]
            if target is source:continue
            visual=ai_cards.style(source["aiCard"]["style"])
            recipe=target["aiCard"]
            style=dict(recipe["style"])
            for key in ("zoom","artFont","font","color","shadow","captionX","captionY","captionScale"):
                style[key]=visual[key]
            if style!=recipe["style"]:
                if not recipe.get("design"): raise ValueError("Missing saved motion graphic design.")
                if style.get("captions") and rows is None:
                    words,cues=clip_src(a)
                    edits=p.get("caption_edits",{})
                    rows=[[edits.get(str(i),word),s,e] for i,(word,s,e) in enumerate(words)] or [[t,s,e] for s,e,t in cues]
                start=target["start"]-target.get("offset",0)
                end=min(p["duration"],start+target["duration"])
                result=ai_cards.make(clip.pdir(a),clip.export_size(p,name),p["duration"],clip.eff_segs(p,name),
                                     rows or [],dict(recipe,style=style,start=start,end=end,action="render"),designer=local_only)
                if result["recipe"]["design"]!=recipe["design"]:
                    raise ValueError("Graphic design changed during styling. Check its original assets.")
                target.update(file=result["file"],aiCard=result["recipe"])
            appearance_styles.copy_graphic_style(source,target)


def interview_input(p, b):
    name = b.get("clip")
    if name not in p["resolved"]:
        raise ValueError("Select a clip first.")
    if clip.desktop_size(p)[0] >= clip.desktop_size(p)[1] or p["width"] <= p["height"]:
        raise ValueError("Use a landscape recording with the portrait canvas.")
    bulk = b.get("value") == "all"
    inputs = {}
    for key in p["resolved"] if bulk else [name]:
        cuts = clip.eff_segs(p,key)
        if not cuts:
            continue
        decision = p["decisions"].get(key,{})
        if decision.get("source_views") and not bulk and b.get("value") is not True:
            raise ValueError("Confirm replacing the existing layout.")
        inputs[key] = ((p["source"], cuts, p["width"], p["height"]), decision)
    if not inputs:
        raise ValueError("Select a clip containing video.")
    return inputs


def decide(a, b, *, interview_result=None):
    finish_recut(a)
    p, c = clip.load(a), b.get("clip")
    act, st = b["action"], UNDO.setdefault(a.out, [])
    if act in ("coverplacementall","coversecond") or (act == "coverpaint" and p.get("batch")):
        return apply_cover_changes(a,c,b)
    strip = strip_dec
    if p.get("batch"):
        if (p["batch"],"export") in batch_edit.RUNNING:raise ValueError("Wait for the batch export to finish.")
        if act in {"newclip","fromxml","segclip","segto","combine","add","split","textkeep","textcut","extend","shorten","reject","exclude","excludeall"}:
            raise ValueError("Batch keeps one output per input. Trim or cut within this video.")
        if act=="remove" and len(clip.flow(p,c))<=1:raise ValueError("Keep at least one segment.")
    if act in ("undo", "redo"):  # whole-project snapshot: combine / split / new clip change more than one clip
        src, dst = (st, REDO.setdefault(a.out, [])) if act == "undo" else (REDO.setdefault(a.out, []), st)
        if not src: raise ValueError(f"nothing to {act}")
        c, res, dec, *extra = copy.deepcopy(src[-1])
        current = (c, copy.deepcopy(p["resolved"]), strip(p["decisions"]))
        if extra:
            current += ({key: copy.deepcopy(p.get(key, {})) for key in extra[0]},)
            p.update(extra[0])
        logs = {k: v.get("log", []) for k, v in p["decisions"].items()}
        p["resolved"], p["decisions"] = res, dec
        for k, v in p["decisions"].items(): v["log"] = logs.get(k, [])
        c = c if c in res else next(iter(res), None)
        clip.log_decision(a, p, c, act)
        batch_edit.save_editor_change(a, p)
        src.pop()
        dst.append(current)
        return c
    if act in ("desktop","desktopdefault","screenzoom","screenzoomremove","screencallout","screencalloutremove") and c not in p["resolved"]:
        raise ValueError("Select a clip first.")
    if act in ("vol","main-volume","level-speech"):
        if c not in p["resolved"]:raise ValueError("Select a clip to adjust its audio.")
        if act in ("vol", "main-volume"):
            try:
                gain=float(b["value"])
            except (KeyError,TypeError,ValueError,OverflowError):
                raise ValueError("Enter a volume between 0 and 500 percent.") from None
            if not math.isfinite(gain):
                raise ValueError("Enter a volume between 0 and 500 percent.")
            gain=max(0.,min(5.,gain))
        elif type(b.get("enabled")) is not bool:
            raise ValueError("Choose whether to level speech for this clip.")
    if act=="linkreview":
        import link_review
        link_cuts,link_masks=link_review.decisions(a,p,c,b)
        if not link_cuts and not link_masks:raise ValueError("Choose a detection to cut or cover.")
        edited = {"resolved":{c:copy.deepcopy(p["resolved"][c])},
                  "decisions":{c:copy.deepcopy(p["decisions"].get(c,{}))}}
        for mask in link_masks:
            segment = edited["resolved"][c]["segments"][mask.pop("segment")]
            if "link_scope" not in segment:segment["link_scope"] = uuid4().hex
            mask["scope"] = segment["link_scope"]
        if link_cuts:
            review=p["decisions"].get(c,{}).get("link_detection",{})
            frame_ids={r["id"] for r in review.get("rows",[]) if r.get("single_frame")}
            precise=bool(b.get("editor") and any(item["id"] in frame_ids for item in b["choices"]))
            if precise:edited["decisions"][c]["frame_link_cut"]=True
            parents=apply_link_cuts(edited,c,link_cuts,precise=precise)
            if not clip.eff_segs(edited,c):
                raise ValueError("These cuts remove the entire Short. Cover the link or shorten the range.")
            if clip.export_ready(p,c):
                edited["decisions"][c]["approved_cuts"] = [list(r) for r in clip.eff_segs(edited,c)]
        scan = edited["decisions"][c].get("link_detection")
        update_marks = bool(scan and scan.get("stamp") == link_review.stamp(p,c) and scan.get("id") == b["id"])
        if update_marks:
            handled = {v["id"] for v in b["choices"]} if b.get("editor") else {
                v["id"] for v in b["choices"] if any(r["id"]==v["id"] and v["start"]<=r["start"] and v["end"]>=r["end"] for r in scan["rows"])}
            pending = [r for r in scan["rows"] if r["id"] not in handled]
            scan["rows"] = link_review.rebase_rows(pending,clip.flow(p,c),clip.flow(edited,c),parents) if link_cuts else pending
            scan["length"] = sum(end-start for _,start,end in clip.flow(edited,c))
            scan["id"] = uuid4().hex
    if act=="aicard":
        result=b["value"]
        if c not in p["resolved"]:raise ValueError("Choose a clip.")
        row=ai_cards.clip_footage(clip.pdir(a),result,clip.export_size(p,c))
        if not 0<=row["start"]<row["end"]<=p["duration"]+.001:raise ValueError("Invalid illustration range.")
        media=list(p["decisions"].get(c,{}).get("footage",[]))
        old=b.get("id")
        if old:
            i=next((i for i,x in enumerate(media) if x["id"]==old and x.get("aiCard")),None)
            if i is None:raise ValueError("The original card was removed.")
            media[i]={**{k:media[i][k] for k in ("stretchX","stretchY") if k in media[i]},**row,"id":old}
        else:media.append({**row,"id":uuid4().hex})
    if act in ("footageadd","footagereplace","footageedit","footageremove"):
        if c not in p["resolved"]:
            raise ValueError("Select a clip first.")
        decision = p["decisions"].get(c,{})
        media = footage.edit(decision.get("footage",[]),act,b["value"],clip.eff_segs(p,c),decision.get("source_views",[]),p["duration"],clip.pdir(a)/".cache"/"insert-media")
    if act=="graphicstyleall":
        staged=copy.copy(p)
        staged["decisions"]=copy.deepcopy(p["decisions"])
        restyle_graphics(a,staged,c,b["id"])
    if act=="clearviews" and c not in p["resolved"]:
        raise ValueError("Select a clip first.")
    if act == "interview":
        if not interview_result or interview_input(p,b) != interview_result[0]:
            raise ValueError("The clip changed during analysis. Try again.")
        combined_views = interview_result[1]
    if act == "viewfit":
        if c not in p["resolved"]:
            raise ValueError("Select a clip first.")
        combined_views=clip.source_views.fit_views(p["decisions"].get(c,{}).get("source_views",[]),
                                                  b["value"],clip.eff_segs(p,c))
    if act == "viewpair":
        if c not in p["resolved"]:
            raise ValueError("Select a clip.")
        preset = layer_styles.preset(clip.APPDATA, p.dir, {"group":"views","name":b["name"]})
        combined_views = appearance_styles.apply_view_pair(p, c, preset)
    if act in ("viewset", "viewsplit", "viewremove"):
        if c not in p["resolved"]:
            raise ValueError("Select a clip first.")
        views = clip.source_views.edit(p["decisions"].get(c, {}).get("source_views", []),
                                       act, b["value"], p["duration"])
    if act in ("grade","viewcopy","viewstyle","viewdesktop") and c not in p["resolved"]:
        raise ValueError("Select a clip first.")
    if act == "grade":
        grade = grading.clean(b["value"])
        target = b.get("target","clip")
        view = next((v for v in p["decisions"].get(c,{}).get("source_views",[]) if target=="view/"+v["id"]),None)
        if target not in ("clip","title","desktop","captions","hook") and not view and target not in {
            *("broll/"+x["key"] for x in clip.broll_of(p,c,include_hidden=True)),
            *("motion/"+x["id"] for x in p["decisions"].get(c,{}).get("motions",[])),
            *("callout/"+x["id"] for x in p["decisions"].get(c,{}).get("screen_callouts",[]))}:
            raise ValueError("Select an available layer.")
    copying_layout = act=="viewcopy" and b.get("both") is True
    if act == "viewcopy":
        destinations = b.get("destinations")
        if destinations is not None and (not isinstance(destinations,list) or not destinations or
                any(not isinstance(n,str) or n==c or n not in p["resolved"] for n in destinations)):
            raise ValueError("Choose destination clips in this project.")
    if copying_layout:
        at = float(b["at"])
        sources = [v for v in p["decisions"].get(c,{}).get("source_views",[]) if v["start"]<=at<v["end"] and not v.get("hidden")]
        if not sources: raise ValueError("Move the playhead inside a visible camera or screen piece.")
    if not copying_layout and act in ("viewcopy","viewstyle","viewdesktop"):
        selected = next((v for v in p["decisions"].get(c,{}).get("source_views",[]) if v["id"]==b["id"]),None)
        if not selected: raise ValueError("Select a locked camera or screen first.")
        if act=="viewdesktop":
            cfg = screen_edit.settings(b["value"])
            if cfg["mode"]=="image" and not screen_edit.image_path(cfg,clip.pdir(a)/"backgrounds").exists():
                raise ValueError("Import the background first.")
        if act=="viewstyle":
            value = layer_styles.layout(b["value"])
            checked = clip.source_views.edit([selected],"viewset",{**selected,**value},p["duration"])[0]
            if "grade" in value: checked["grade"] = grading.clean(value["grade"])
            else: checked.pop("grade",None)
            if "desktop" in value: checked["desktop"] = screen_edit.settings(value["desktop"])
            else: checked.pop("desktop",None)
    if act == "desktop":
        style = screen_edit.settings(b["value"])
        if style["mode"] == "image" and not screen_edit.image_path(style,clip.pdir(a)/"backgrounds").is_file():
            raise ValueError("Import the background image first.")
    if act == "screencallout":
        call = screen_edit.callout(b["value"])
        if not any(s-.001<=call["start"] and call["end"]<=e+.001 for s,e in clip.eff_segs(p,c)):
            raise ValueError("Put the callout inside a kept segment.")
    if act in ("motionrange","motionrangeremove"):
        import explainer
        if c not in p["resolved"]:
            raise ValueError("Choose a clip.")
        previous = p["decisions"].get(c,{}).get("motion_ranges",[])
        key = b.get("id")
        ranges = [r for r in previous if r["id"] != key]
        if (key or act=="motionrangeremove") and len(ranges)==len(previous):
            raise ValueError("This motion placeholder is no longer available.")
        if act=="motionrange":
            start,end = explainer.motion_range(p,c,b)
            if any((r["start"],r["end"])==(start,end) for r in ranges):
                raise ValueError("That motion is already marked.")
            ranges.append(dict(id=key or uuid4().hex,start=start,end=end))
            ranges.sort(key=lambda r:r["start"])
    if act == "screenzoom":
        zoom = screen_edit.zoom(b["value"])
        if not any(start-.001 <= zoom["start"] and zoom["end"] <= end+.001 for start,end in clip.eff_segs(p,c)):
            raise ValueError("Place the whole zoom inside one kept segment.")
        previous = p["decisions"].get(c,{}).get("screen_zooms",[])
        if any(z["id"] != zoom["id"] and z["start"] < zoom["end"] and zoom["start"] < z["end"] for z in previous):
            raise ValueError("Screen zooms cannot overlap.")
    if act == "localmusic":
        if c not in p["resolved"]: raise ValueError("Select a clip first.")
        local_music.parts(b["track"])
    if act == "musicfolder": pool = clip.music.collection(b["folder"])
    if act == "musiclevel" and not 0 <= float(b["value"]) <= .4: raise ValueError("Choose a level from 0 to 40%.")
    if act == "motionadd":
        entry, _ = selected_motion(p,b)
    elif act in ("motionmove", "motiontext", "motionreplace", "motiontiming", "motionplacement", "motionwordplacement", "motionplacementdefault"):
        entry = edit_motion(p,c,b)
    if act in ("brolladd", "brolltrim", "brollcut", "brollpos"):
        for i, item in enumerate(p.get("broll_add", {}).get(c, [])):
            item.setdefault("id", f"legacy-{i}")
    if act in ("cover","coverdefault"):
        if p["mode"]!="vertical" or c not in p["resolved"]:raise ValueError("Choose a Short.")
        cover_value=short_covers.for_clip(p,c,b.get("value"))
        if act=="cover" and b.get("manual") is True:
            cover_value=still_frame.freeze_cover(a,p,c,cover_value)
        capture=cover_value["capture"]
        if capture:still_frame.capture_path(a,capture,keep=True)
        for slot in short_covers.ART_SLOTS:
            asset=cover_value[slot]
            if asset not in ("inherit","none") and not (clip.pdir(a)/"cover-icons"/(asset+".png")).is_file():
                raise ValueError(f"Choose {slot} again. Its project copy is missing.")
    if act == "brolladd":
        placement, old = broll_at_playhead(p, c, b)
    if act == "brollpos":
        key = b.get("key")
        if not any(x["key"] == key for x in clip.broll_of(p,c,include_hidden=True)):
            raise ValueError("Select an available B-roll shot.")
        x, y, size = (float(b[k]) for k in ("x", "y", "scale"))
        if not all(math.isfinite(v) for v in (x, y, size)): raise ValueError("Use a valid B-roll size and position.")
        position = {**p["decisions"].get(c,{}).get("broll_positions",{}).get(key,{}),
                    "x": round(x,4), "y": round(y,4), "scale": round(max(.01,size),4)}
        for axis in ("stretchX","stretchY"):
            if axis in b: position[axis]=screen_edit.number(b[axis],.25,3)
    if act == "shotbackground":
        if c not in p["resolved"]:raise ValueError("Select a clip first.")
        target=b.get("target")
        uid=b.get("id")
        if target=="footage":
            row=next((r for r in p["decisions"].get(c,{}).get("footage",[]) if r["id"]==uid),None)
        elif target=="broll":
            row=next((r for r in clip.broll_of(p,c,include_hidden=True) if r["key"]==uid),None)
        else:row=None
        if row is None:raise ValueError("Select an existing footage or B-roll shot.")
        cfg=screen_edit.settings(b["value"])
        if cfg["mode"]=="image" and not screen_edit.image_path(cfg,clip.pdir(a)/"backgrounds").is_file():
            raise ValueError("Import the background image again.")
    if act == "trackvisibility":
        if c not in p["resolved"] or b.get("track") not in clip.footage.TRACKS or type(b.get("visible")) is not bool:
            raise ValueError("Choose a visual track in the current clip.")
    if act == "trackorder":
        if c not in p["resolved"] or not clip.footage.valid_track_order(b.get("order")):
            raise ValueError("Select a clip and a valid track order.")
    if act=="layeredit":
        import timeline_edits
        if c not in p["resolved"]:raise ValueError("Select a clip first.")
        # Stage all changes before touching disk, history or the redo chain.
        staged=copy.copy(p)
        for k in ("decisions","broll_add","broll_skip"):staged[k]=copy.deepcopy(p.get(k,{}))
        result_refs=timeline_edits.apply(staged,c,b,edit_broll)
    if act=="detailtoggle":clip.detail_switches.validate(p,c,b)
    if act in ("appearancelock","appearanceapply"):
        appearance_styles.require_clip(p,c)
        if act=="appearancelock" and type(b.get("locked"))!=bool:raise ValueError("Choose lock or unlock.")
        if act=="appearanceapply":
            staged=copy.copy(p);staged["decisions"]=copy.deepcopy(p["decisions"])
            appearance_result=appearance_styles.apply_request(staged,c,b)
            if b.get("all") is True and not b.get("include_layout"):
                restyle_graphics(a,staged,c)
            if not appearance_result["applied"]:return appearance_result
    if act=="audio-review":
        import audio_review
        audio_changes=audio_review.authorize(p,b)
    protected=appearance_styles.protected_for_bulk(p,c,b)
    if act not in ("newclip", "fromxml"): p["decisions"].setdefault(c, {})
    d = p["decisions"].get(c, {})
    snapshot = (c, copy.deepcopy(p["resolved"]), strip(p["decisions"]))
    if act in ("brolltrim", "brolladd", "brollcut", "brollreset","brollreplace","layeredit"):
        snapshot += ({key: copy.deepcopy(p.get(key, {})) for key in ("broll_add", "broll_skip")},)
    elif act in ("captiondefault","captionword"):
        key = "caption_default" if act=="captiondefault" else "caption_edits"
        snapshot += ({key:copy.deepcopy(p.get(key,{}))},)
    elif act in ("musicfolder","broll"):
        key = "music" if act == "musicfolder" else "broll"
        snapshot += ({key: copy.deepcopy(p.get(key, {} if key == "music" else False))},)
    elif act=="carddefault":
        snapshot+=({"card_default":copy.deepcopy(p.get("card_default",{}))},)
    elif act=="coverdefault":
        snapshot+=({"cover_default":copy.deepcopy(p.get("cover_default",{}))},)
    elif act=="exporttitlecard":
        snapshot+=({"export_title_card":bool(p.get("export_title_card"))},)
    elif act=="exportcover":
        snapshot+=({"export_cover":bool(p.get("export_cover"))},)
    elif act=="exportsrt":
        snapshot+=({"export_srt_by_mode":copy.deepcopy(p.get("export_srt_by_mode",{}))},)
    elif act=="main-volume":
        snapshot += ({"main_volume": p.get("main_volume", 1.0)},)
    elif act=="canvas":
        if b.get("value") not in ("portrait","landscape"):
            raise ValueError("Choose landscape or portrait.")
        snapshot += ({"canvas_orientation":p.get("canvas_orientation"),"source_master":bool(p.get("source_master"))},)
    elif act=="masterquality":
        snapshot += ({"source_master":bool(p.get("source_master"))},)
    elif act == "blurdefault":
        snapshot += ({"blur_default":copy.deepcopy(p.get("blur_default"))},)
    elif act == "desktopdefault":
        snapshot += ({"desktop_default":copy.deepcopy(p.get("desktop_default"))},)
    elif act == "framedefault":
        snapshot += ({"frame_default": copy.deepcopy(p.get("frame_default"))},)
    before = round(sum(e - s for s, e in clip.eff_segs(p, c)), 1) if c in p["resolved"] else 0
    if act == "set":  # absolute times from the playhead -> the same cumulative nudge
        x = p["resolved"][c]["segments"][b["seg"]]; n0 = d.get("nudge", {}).get(str(b["seg"]), {})
        b = {**b, "ds": round(b["s"] - x["s"] - n0.get("ds", 0), 2) if b.get("s") is not None else 0,
             "de": round(b["e"] - x["e"] - n0.get("de", 0), 2) if b.get("e") is not None else 0}; act = "nudge"
    segs = p["resolved"][c]["segments"] if c in p["resolved"] else []
    kw0, ret = {}, None
    if act in ("meta","rename") and c in p["resolved"]:
        brain_before=len(clip.raw_name(p,c).split())
    if act=="cover" and b.get("manual") and not b.get("generated") and d.get("generated_cover_snapshot") and d.get("generated_cover_snapshot")!=cover_value.get("snapshot"):
        kw0["brain_replaced_auto"]=True
    if act=="appearanceapply":
        p["decisions"]=staged["decisions"]
        ret=appearance_result
        kw0={"style":b.get("name") or "Current clip",**appearance_result}
    elif act=="detailtoggle":
        if b["feature"] == "cover" and not b["enabled"]:
            cfg = short_covers.for_clip(p,c)
            if cfg["at_one_second"]:
                d["muted_cover_timing"] = {"enabled":cfg["enabled"], "at_one_second":True}
                d.setdefault("cover",{})["at_one_second"] = False
        clip.detail_switches.set_enabled(d,b["feature"],b["enabled"])
        if b["feature"] == "cover" and b["enabled"] and d.get("muted_cover_timing"):
            d["cover"].update(d.pop("muted_cover_timing"))
        kw0={"feature":b["feature"],"enabled":b["enabled"]}
    elif act=="appearancelock":
        d["appearance_locked"]=b["locked"]
    elif act=="layeredit":
        for k in ("decisions","broll_add","broll_skip"):p[k]=staged[k]
        ret=result_refs
    elif act == "shotbackground":
        mapping,key=(row,"desktop") if target=="footage" else (d.setdefault("broll_backgrounds",{}),uid)
        if cfg["mode"]=="off":mapping.pop(key,None)
        else:mapping[key]=cfg
        kw0={"target":target,"mode":cfg["mode"]}
    elif act == "trackvisibility":
        hidden = set(d.get("hidden_tracks", []))
        if b["visible"]:
            hidden.discard(b["track"])
        else:
            hidden.add(b["track"])
        if hidden:
            d["hidden_tracks"] = sorted(hidden)
        else:
            d.pop("hidden_tracks", None)
    elif act == "trackorder":
        d["track_order"] = b["order"]
    elif act == "viewcopy":
        visuals=[]
        for source in sources if copying_layout else [selected]:
            radius,shadow=clip.source_views.style_of(source,screen_edit.style(p,c))
            visuals.append({**source,"radius":radius,"shadow":shadow,"grade":source.get("grade",clip.clip_grade(p,c))})
        layer_styles.apply_layout(p,c,visuals,clip.eff_segs,destinations,copy_visibility=True,style_only=b.get("include_layout") is not True)
    elif act == "interview":
        for name, rows in combined_views.items():
            p["decisions"].setdefault(name,{}).update(view_frame=[0,0,1],source_views=rows)
    elif act in ("viewpair","viewfit"):
        if not d.get("source_views"):
            d["view_frame"] = [0,0,1]
        d["source_views"] = combined_views
    elif act == "viewstyle":
        selected.update(checked)
        for k in ("desktop","grade","radius","shadow"):
            if k not in checked: selected.pop(k,None)
    elif act == "viewdesktop": selected["desktop"] = cfg
    elif act == "grade":
        targets = list(p["resolved"]) if b.get("all") else [c]
        for name in targets:
            row = p["decisions"].setdefault(name,{})
            if b.get("all") and not p.get("batch"):
                row.setdefault("detail_switches",{})["look"]=d.get("detail_switches",{}).get("look",True)
            if view:
                for item in row.get("source_views",[]):
                    if (b.get("all") and item["kind"]==view["kind"]) or (name==c and item["id"]==view["id"]):
                        item["grade"] = grade
            elif target=="clip": row["grade"] = grade
            else:
                keys = [target]
                if b.get("all") and target.startswith("motion/"):
                    keys = ["motion/"+m["id"] for m in row.get("motions",[])]
                if b.get("all") and target.startswith("callout/"):
                    keys = ["callout/"+item["id"] for item in row.get("screen_callouts",[])]
                if b.get("all") and target.startswith("broll/"):
                    keys = ["broll/"+x["key"] for x in clip.broll_of(p,name,include_hidden=True)]
                for k in keys: row.setdefault("layer_grades",{})[k] = grade
    elif act == "motionadd":
        d.setdefault("motions", []).append(entry)
    elif act in ("motionmove", "motiontext", "motionreplace", "motiontiming", "motionplacement", "motionwordplacement"):
        d["motions"] = [entry if m["id"] == entry["id"] else m for m in d["motions"]]
    elif act == "motionplacementdefault":
        for name,decision in p["decisions"].items():
            if name in protected:
                continue
            for motion in decision.get("motions", []):
                if motion["template"] == entry["template"]:
                    motion["placement"]=dict(entry["placement"])
    elif act == "motionremove":
        d["motions"] = [x for x in d.get("motions", []) if x["id"] != b["id"]]
    elif act=="graphicstyleall":
        p["decisions"]=staged["decisions"]
    elif act=="coverpaint":
        short_covers.apply_title_paint(p,b["layers"])
    elif act=="cover":
        d["cover_created"]=bool(short_covers.exists(d) or cover_value.get("snapshot") or cover_value.get("capture")
                                or set(b["value"])-{"enabled"})
        d["cover"]=cover_value
        if b.get("generated") is True:d["generated_cover_snapshot"]=cover_value["snapshot"]
        elif b.get("manual") is True:d.pop("generated_cover_snapshot",None)
        if "enabled" in b["value"]:
            d["cover_switch_set"]=True
            d.pop("muted_cover_timing",None)
    elif act=="coverdefault":
        for name in p["resolved"]:
            if name==c or name in protected: continue
            dec=p["decisions"].setdefault(name,{})
            dec.setdefault("cover_created",short_covers.exists(dec))
            dec["cover"]=short_covers.copy_style(cover_value,short_covers.for_clip(p,name))
        p["cover_default"]=short_covers.copy_style(cover_value,p.get("cover_default") or {})
    elif act=="exporttitlecard":p["export_title_card"]=b.get("value") is True
    elif act=="exportcover":p["export_cover"]=b.get("value") is True
    elif act=="exportsrt":p.setdefault("export_srt_by_mode",{})[p["mode"]]=b.get("value") is True
    elif act == "openinghook":
        if p["mode"] != "vertical": raise ValueError("Opening hooks are for Shorts.")
        d["opening_hook"] = opening_hooks.settings(b["config"])
    elif act == "canvas":
        p.update(canvas_orientation=b["value"],source_master=False)
        kw0={"orientation":b["value"]}
    elif act == "masterquality": p["source_master"] = b.get("value") is True
    elif act == "introzoom": d["intro_zoom"] = bool(b["value"])
    elif act == "localmusic":
        targets = p["resolved"] if b.get("all") is True else [c]
        for dest in targets:
            p["decisions"].setdefault(dest, {}).update(local_music=b["track"], music_off=False)
    elif act == "musicall":
        track = clip.music.selected(p,c)
        if not track: raise ValueError("Add music to this clip first.")
        recipe = d.get("local_music")
        level = clip.music.level(p,c)
        for dest in p["resolved"]:
            decision = p["decisions"].setdefault(dest,{})
            decision.update(music_off=False, music_level=level)
            if recipe:
                decision["local_music"] = recipe
                decision.pop("music_track",None)
            else:
                decision.pop("local_music",None)
                decision["music_track"] = d.get("music_track") if Path(d.get("music_track") or "").is_absolute() else track.name
    elif act == "musicfolder":
        p["music"] = pool
        for decision in p["decisions"].values():
            decision.pop("music_track",None)
        d["music_off"] = False
        d.pop("local_music", None)
    elif act == "musicfromfolder":
        if Path(d.get("music_track") or "").is_absolute():d.pop("music_track",None)
        d.pop("local_music", None)
        d["music_off"] = False
    elif act == "musicshuffle":
        previous = clip.music.selected(p,c)
        d.pop("music_track",None)
        d["music_next"] = d.get("music_next",0) + 1
        if len(p["music"]["tracks"]) > 1 and clip.music.selected(p,c) == previous:
            d["music_next"] += 1
        d["music_off"] = False
    elif act == "musicon": d["music_off"] = not b["value"]
    elif act == "musiclevel": d["music_level"] = float(b["value"])
    elif act == "captionstyle":
        current=captions.style(p,c)
        if b["style"].get("font",current["font"])!=current["font"]:
            current["axes"]={}
        d["caption"] = captions.validate({**current, **b["style"]}, clip.APPDATA/"caption-fonts")
    elif act == "captiondefault":
        captions.apply_all(p,c,protected)
    elif act == "captionword":
        idx = int(b["index"])
        word = " ".join(str(b["word"]).split())
        words = clip.words_of(p) or []
        if not (0 <= idx < len(words) and 0 < len(word) <= 120): raise ValueError("Enter a caption word or short correction.")
        p.setdefault("caption_edits",{})[str(idx)] = word
    elif act == "add":  # a new piece of the stream, placed by time among the segments
        if not b["s"] < b["e"]: raise ValueError("end must be after start")
        insert_seg(p, c, next((i for i, x in enumerate(segs) if x["s"] > b["s"]), len(segs)), b["s"], b["e"]); kw0 = {"s": b["s"], "e": b["e"]}
    elif act == "cut": do_cut(p, c, b["seg"], b["a"], b["b"]); kw0 = {"seg": b["seg"], "cut_from": b["a"], "cut_to": b["b"]}
    elif act == "cutmany":  # e.g. filler words: latest first, so earlier times stay valid
        for x, y in sorted(b["ranges"], reverse=True):
            i = next((i for i in range(len(p["resolved"][c]["segments"])) if i not in d.get("removed", []) and seg_times(p, c, i)[0] <= x and y <= seg_times(p, c, i)[1]), None)
            if i is not None: do_cut(p, c, i, x, y)
        kw0 = {"ranges": len(b["ranges"])}
    elif act=="linkreview":
        p["resolved"][c] = edited["resolved"][c]
        d.update(edited["decisions"][c])
        for mask in link_masks:
            if mask.pop("mode") == "cover":
                d.setdefault("link_covers",[]).append(mask)
            else:
                x,y,right,bottom = mask["box"]
                d.setdefault("blurs",[]).append(dict(space="canvas", scope=mask["scope"], precise=True,
                    x=x, y=y, w=right-x, h=bottom-y, t0=mask["start"], t1=mask["end"], s=85, f=0, **({"motion":mask["motion"]} if mask.get("motion") else {})))
        if update_marks:
            clip.follow_view_edges(p)
            scan["stamp"] = link_review.stamp(p,c)
        kw0={"cuts":len(link_cuts),"covers":len(link_masks)}
    elif act == "textcut": [text_cut(p, c, x, y) for x, y in sorted(b["ranges"], reverse=True)]; kw0 = {"ranges": b["ranges"]}
    elif act == "textkeep": text_keep(p, c, b["a"], b["b"]); kw0 = {"keep_from": b["a"], "keep_to": b["b"]}
    elif act == "note": d["note"] = b["value"]
    elif act == "meta":  # title card text, manual icon, and layout
        if "title" in b: d["title"] = b["title"].strip()
        if "icon" in b: d["icon"] = clip.card_icon(p, c, b["icon"] or "") or "none"
        for k in ("isize", "ix", "iy", "isx", "isy", "cx", "cy", "cs"):  # isx / isy: the icon stretched sideways / up-down, 1 = square;  # cs: size of the whole card (title + icon), 1 = the template size  # cx / cy: where the whole card sits on the video (dragged in the preview)
            if k in b: d[k] = float(b[k]) if b[k] not in (None, "") else None
        for axis in ("csx","csy"):
            if axis in b: d[axis]=screen_edit.number(b[axis],.25,3)
        if "cardstart" in b: d["cardstart"]=screen_edit.number(b["cardstart"],0,p["duration"])
        if "title_style" in b:
            if b["title_style"] not in ("classic","gold"):raise ValueError("Unknown title style.")
            d["title_style"]=b["title_style"]
        if "card" in b: d["card"] = bool(b["card"])  # put the title card on the timeline (Premiere XML)
        if "cardsec" in b: d["cardsec"] = max(0.0, float(b["cardsec"] or 0))  # seconds it shows from the start of the clip, 0 = the whole clip
        kw0 = {"title": d.get("title"), "icon": d.get("icon")}
    elif act == "carddefault":
        style=batch_styles.title_style(p,c)
        p["card_default"]={**(p.get("card_default") or {}),**style}
        for name in p["resolved"]:
            if name not in protected:
                target=p["decisions"].setdefault(name,{})
                target.update(style)
                appearance_styles.use_look(target.setdefault("layer_grades",{}),"title",d.get("layer_grades",{}).get("title"))
        kw0 = {"clips": len(p["resolved"])}
    elif act=="clearviews":
        # Clear the entire composite in one undoable edit, even with overlapping views.
        d.pop("source_views",None)
        d.pop("view_frame",None)
        if "footage" in d:
            d["footage"]=[r for r in d["footage"] if r.get("target")!="screen"]
        for key in list(d.get("layer_grades",{})):
            if key.startswith("view/"):
                del d["layer_grades"][key]
    elif act in ("viewset", "viewsplit", "viewremove"):
        if not d.get("source_views") and views:
            d["view_frame"] = [0,0,1]
        d["source_views"] = views
    elif act in ("aicard","footageadd","footagereplace","footageedit","footageremove"):
        d["footage"] = media
        if act=="footageadd" and b["value"].get("explainer"):
            row = media[-1]
            row["explainer"] = True
            d["motion_ranges"] = [r for r in d.get("motion_ranges",[])
                                  if (r["start"],r["end"]) != (row["start"],row["end"])]
    elif act in ("motionrange","motionrangeremove"):
        d["motion_ranges"] = ranges
    elif act == "desktop":
        d["desktop"] = style
    elif act == "desktopdefault":
        p["desktop_default"] = screen_edit.style(p,c)
        for decision in p["decisions"].values():
            decision.pop("desktop",None)
    elif act == "screenzoom":
        d["screen_zooms"] = sorted([z for z in d.get("screen_zooms",[]) if z["id"] != zoom["id"]]+[zoom],key=lambda z:z["start"])
    elif act == "screencallout":
        d["screen_callouts"]=[v for v in d.get("screen_callouts",[]) if v["id"]!=call["id"]]+[call]
    elif act == "screencalloutremove":
        d["screen_callouts"]=[v for v in d.get("screen_callouts",[]) if v["id"]!=b["id"]]
    elif act == "screenzoomremove":
        d["screen_zooms"] = [z for z in d.get("screen_zooms",[]) if z["id"] != b["id"]]
    elif act == "frame":  # whole-picture offset and scale relative to the clip frame
        for k, lo, hi in (("fx", -.5, .5), ("fy", -.5, .5), ("fs", .3, 2.0), ("fsx",.25,3), ("fsy",.25,3)):
            if k in b: d[k] = round(max(lo, min(hi, float(b[k]))), 4)
        kw0 = {k: d.get(k) for k in ("fx", "fy", "fs")}
    elif act == "pops":  # tool pop-ups on / off for every Short of the stream
        p["pops"] = bool(b["value"]); kw0 = {"pops": p["pops"]}
    elif act == "broll":  # B-roll cards on / off for every Short of the stream
        for row in p["decisions"].values():row.pop("broll_enabled",None)
        p["broll"] = bool(b["value"]); kw0 = {"broll": p["broll"]}
    elif act == "brolladd":
        if old:
            dur = round(placement["t"] - old["t"], 2)
            edit_broll(p, c, old, {"src": old["src"], "t": old["t"], "dur": dur} if dur > 0 else None)
        p.setdefault("broll_add", {}).setdefault(c, []).append(placement)
        kw0 = {"file": Path(placement["file"]).stem, "src": placement["src"], "dur": placement["dur"]}
    elif act in ("brolltrim", "brollmove"):
        cards = clip.broll_of(p, c)
        if act == "brollmove":
            old = next((x for x in cards if x.get("plan_id") == b["plan_id"]), None)
        else:
            old = next((x for x in cards if x["key"] == b["key"]), None)
        if old is None: raise ValueError("This B-roll changed. Refresh the timeline.")
        segs = clip.eff_segs(p, c)
        lo = max([0] + [round(x["t"] + x["dur"], 2) for x in cards if x["t"] < old["t"]])
        hi = min([round(sum(e - s for s, e in segs), 2)] + [x["t"] for x in cards if x["t"] > old["t"]])
        original = b.get("edge") == "original"
        if original:
            target = old["t"]
        else:
            target = float(b["t"]) if "t" in b else clip.clip_time(p, c, float(b["src"]), near=old["t"], snap=True)[0]
        if original and broll.is_image(old["file"]):
            raise ValueError("Only video footage has an original length.")
        duration = broll.seconds(old["file"]) if original else float(b.get("dur", old["dur"]))
        if not all(math.isfinite(v) for v in (target, duration)): raise ValueError("Use a valid B-roll time.")
        minimum = min(.1, old["dur"])
        dur = min(max(minimum, round(duration, 2)), round(hi - lo, 2))
        moving = act == "brollmove" or b.get("edge") == "move"
        latest = hi - (dur if moving else minimum)
        t = round(max(lo, min(latest, target)), 2)
        dur = round(min(dur, hi - t), 2)
        start = clip.clip_source_at(segs, t)
        edit_broll(p, c, old, {"src": start, "dur": dur, "t": t,
                              "source_start": 0 if original else old.get("source_start",0)})
        kw0 = {"src": start, "dur": dur}
    elif act=="brollreplace":
        old=next((row for row in clip.broll_of(p,c,include_hidden=True) if row["key"]==b["key"]),None)
        if old is None or not broll.media_file(b["file"]): raise ValueError("Select a B-roll shot and an existing image or video.")
        file=str(Path(b["file"]).resolve())
        if old.get("manual"):
            p["broll_add"][c][old["manual_id"]].update(file=file,source_start=0)
        else:
            bg=d.get("broll_backgrounds",{}).get(old["key"])
            pos=d.get("broll_positions",{}).get(old["key"])
            edit_broll(p,c,old)
            key=uuid4().hex
            p.setdefault("broll_add",{}).setdefault(c,[]).append(dict(id=key,file=file,src=old["src"],t=old["t"],dur=old["dur"],source_start=0))
            if bg:d.setdefault("broll_backgrounds",{})["manual:"+key]=bg
            if pos: d.setdefault("broll_positions",{})["manual:"+key]=pos
            grades=d.get("layer_grades",{})
            if "broll/"+old["key"] in grades: grades["broll/manual:"+key]=grades.pop("broll/"+old["key"])
        kw0={"file":Path(file).name}
    elif act == "brollcut":
        old = next((x for x in clip.broll_of(p,c,include_hidden=True) if x["key"] == b["key"]), None)
        if old is None: raise ValueError("This B-roll changed. Refresh the timeline.")
        edit_broll(p, c, old)
        kw0 = {"file": Path(old["file"]).stem}
    elif act == "brollreset":  # forget the changes made by hand in this clip
        (p.get("broll_add") or {}).pop(c, None); (p.get("broll_skip") or {}).pop(c, None); d.pop("broll_plan_edits", None)
        d.pop("broll_positions", None)
        d.pop("broll_backgrounds",None)
    elif act == "brollpos":
        d.setdefault("broll_positions", {})[key] = position
        kw0 = {"shot": key, **position}
    elif act == "lut":  # the colour look of THIS clip: a .cube file from the LUT folder ("" = none) and how strongly (0-1); "inherit" goes back to the default of the stream
        if b.get("inherit"): d.pop("lut", None); kw0 = {"lut": "default"}
        else:
            f = b.get("file", ""); L = {"file": f, "mix": max(0.0, min(1.0, float(b.get("mix", 1.0))))} if f else {}
            if f and not (Path(f).is_file() and Path(f).suffix.lower() == ".cube"): raise ValueError("that is not a .cube file")
            d["lut"] = L; kw0 = {"lut": Path(f).stem if f else None}
    elif act == "lutdefault":  # this clip's look becomes the stream's default: every clip uses it, and new clips start with it
        p["lut"] = clip.lut_raw(p, c) or None
        for o in p["decisions"].values(): o.pop("lut", None)
        kw0 = {"clips": len(p["resolved"])}
    elif act == "framedefault":  # this clip's picture placement becomes the stream's default and is copied to every clip; new clips start with it
        vals = dict(zip(("fx", "fy", "fs"), clip.frame_of(p, c)))
        vals.update({k:clip.cdef(p,c,k,1,"frame_default") for k in ("fsx","fsy")})
        p["frame_default"] = vals
        for o in p["resolved"]: p["decisions"].setdefault(o, {}).update(vals)
        kw0 = {"clips": len(p["resolved"])}
    elif act == "fromxml":  # cut points (and new clips) read from a Premiere XML; the plan is made again here from the same text, never trusted from the page
        todo = [x for x in premiere_plan(a, b["xml"])["items"] if x["status"] != "same" and x["name"] in b["take"]]
        if not todo: raise ValueError("nothing to take over")
        for x in todo:
            segs = [{"s": round(s, 2), "e": round(e, 2), "first": "(from Premiere)", "last": "(from Premiere)", "flags": [], "i0": None, "i1": None} for s, e in x["segs"]]
            if x["clip"]:
                p["resolved"][x["clip"]].update(segments=segs, total=x["secs"]); dd = p["decisions"].setdefault(x["clip"], {}); dd.pop("nudge", None); dd.pop("removed", None)  # the new pieces are exact
                c = ret = ret or x["clip"]
            else:
                nn = new_name(p, x["name"]); p["resolved"][nn] = {"kind": "", "why": "from Premiere", "applied": [], "needs_call": [], "flags": [], "total": x["secs"], "title": x["name"], "segments": segs}
                p["decisions"][nn] = {"include": True}; c = ret = ret or nn
        d = p["decisions"][c]; kw0 = {"changed": sum(1 for x in todo if x["clip"]), "new": sum(1 for x in todo if not x["clip"])}
    elif act=="shared-fx":
        rows=list(d.get("shared_fx",[]))
        if "remove" in b:
            rows.pop(int(b["remove"]))
        else:
            preset=picture_effects.presets(clip.APPDATA).get(b.get("name"))
            if not preset:raise ValueError("Select a shared effect.")
            start=float(b["at"])
            end=min(p["duration"],start+preset["duration"])
            if not 0<=start<end or not any(a<=start<b for a,b in clip.eff_segs(p,c)):
                raise ValueError("Place the playhead inside the clip.")
            rows.append({**preset,"start":start,"end":end})
        d["shared_fx"]=rows
    elif act == "main-volume":
        p["main_volume"] = gain
    elif act == "level-speech":
        d["level_speech"] = b["enabled"]
    elif act == "vol":
        d["vol"] = gain
        kw0 = {"vol": gain}
    elif act == "blurdefault":  # the look (position, size, strength, feather) of one blur box becomes the stream's default: every existing box gets it (keeping its segment) and new boxes start with it
        x = d["blurs"][int(b["index"])]; vals = {k: x[k] for k in ("x", "y", "w", "h", "s", "f")}
        p["blur_default"] = vals
        matching = [] if b.get("futureOnly") is True else [mask for clip_name in p["resolved"] for mask in p["decisions"].get(clip_name, {}).get("blurs", [])
                    if mask.get("space", "source") == x.get("space", "source")]
        for mask in matching:
            mask.update(vals)
        kw0 = {"boxes": len(matching)}
    elif act == "blurs":  # the whole list of blur boxes of this clip (fractions of the frame, strength 1-100); an empty list removes them all
        L = []
        for x in b.get("blurs") or []:
            w, h = max(.01, min(1.0, float(x["w"]))), max(.01, min(1.0, float(x["h"])))
            t0, t1 = x.get("t0"), x.get("t1")  # source seconds of the segment the box belongs to; none = the whole clip
            r = {"x": round(max(0.0, min(1 - w, float(x["x"]))), 4), "y": round(max(0.0, min(1 - h, float(x["y"]))), 4), "w": round(w, 4), "h": round(h, 4), "s": int(max(1, min(100, round(float(x["s"]))))), "f": int(max(0, min(100, round(float(x.get("f") or 0)))))}
            if x.get("space") == "canvas": r["space"]="canvas"
            if x.get("timed") and t0 is not None and t1 is not None: r["timed"]=True
            if t0 is not None and t1 is not None and float(t1) > float(t0): r["t0"], r["t1"] = round(float(t0), 2), round(float(t1), 2)
            if x.get("precise") is True and r.get("space")=="canvas" and t0 is not None and float(t1)>float(t0):
                r.update(precise=True, scope=str(x["scope"]), t0=float(t0), t1=float(t1))
            if x.get("motion") and r.get("space")=="canvas" and "t0" in r:
                import link_motion
                r["motion"]=link_motion.checked(x["motion"])
            L.append(r)
        if L: d["blurs"] = L
        else: d.pop("blurs", None)
        kw0 = {"blurs": len(L)}
    elif act == "move":
        i, j = b["seg"], b["seg"] + b["dir"]
        if not 0 <= j < len(segs) or i == j: raise ValueError("already at the end")
        for k in range(i, j, 1 if j > i else -1): swap_segs(p, c, k, k + (1 if j > i else -1))  # the segment moves to place j, the ones in between shift by one
        kw0 = {"seg": i, "dir": b["dir"]}
    elif act == "combine":
        o = b["other"]
        if o == c or o not in p["resolved"]: raise ValueError("pick a different clip")
        move_segs(p, o, c, list(range(len(p["resolved"][o]["segments"])))); del p["resolved"][o]; p["decisions"].pop(o, None); kw0 = {"other": o}
    elif act == "split":  # at time t: the segment holding t is cut in two and everything from the second half on moves to a new clip
        t = b["t"]; i = next((i for i in range(len(segs)) if i not in d.get("removed", []) and seg_times(p, c, i)[0] + .3 < t < seg_times(p, c, i)[1] - .3), None)
        if i is None: raise ValueError("put the playhead inside a kept part, away from its edges")
        nn = new_name(p, c); r = p["resolved"][c]
        p["resolved"][nn] = {**{k: v for k, v in r.items() if k not in ("segments", "flags", "broll", "broll_match_names")}, "segments": [], "flags": [], "total": 0}; p["decisions"][nn] = {"include": True, **split_audio(p, c)}
        if not clip.broll_matches_names(r): p["resolved"][nn]["broll"] = []
        do_cut(p, c, i, t, t + .01)  # splits at t; the sliver t..t+.01 is dropped below by moving [i+1:] after fixing its start
        p["resolved"][c]["segments"][i + 1]["s"] = round(t, 2) - 0  # second half starts exactly at t
        n = d.get("nudge", {}); n.pop(str(i + 1), None)
        move_segs(p, c, nn, list(range(i + 1, len(p["resolved"][c]["segments"])))); kw0 = {"at": t, "new_clip": nn}; ret = nn
    elif act == "segclip":  # this segment leaves the clip and becomes a clip of its own, named by you
        if len([k for k in range(len(segs)) if k not in d.get("removed", [])]) < 2: raise ValueError("a clip needs at least one segment left")
        nn = new_name(p, b["name"].strip() or "New clip"); r = p["resolved"][c]
        p["resolved"][nn] = {**{k: v for k, v in r.items() if k not in ("segments", "flags", "title", "broll", "broll_match_names")}, "segments": [], "flags": [], "applied": [], "needs_call": [], "total": 0, "why": f"made from a segment of {c}"}
        if not clip.broll_matches_names(r): p["resolved"][nn]["broll"] = []
        p["decisions"][nn] = {"include": True, **split_audio(p, c)}; move_segs(p, c, nn, [b["seg"]]); kw0 = {"new_clip": nn}; ret = nn
    elif act == "segto":  # this segment moves (or, with copy, is copied) to the end of another clip
        o = b["other"]
        if o == c or o not in p["resolved"]: raise ValueError("pick a different clip")
        if b.get("copy"):
            copy_segment_broll(p, c, o, [b["seg"]])
            n = len(p["resolved"][o]["segments"]); p["resolved"][o]["segments"].append(copy.deepcopy(segs[b["seg"]]))
            if str(b["seg"]) in d.get("nudge", {}): p["decisions"].setdefault(o, {}).setdefault("nudge", {})[str(n)] = dict(d["nudge"][str(b["seg"])])
        else:
            if len([k for k in range(len(segs)) if k not in d.get("removed", [])]) < 2: raise ValueError("a clip needs at least one segment left")
            move_segs(p, c, o, [b["seg"]])
        kw0 = {"other": o, "copy": bool(b.get("copy"))}
    elif act == "newclip":
        nn = new_name(p, b["name"].strip() or "New clip"); p["resolved"][nn] = {"kind": b.get("kind", ""), "why": "added by hand", "applied": [], "needs_call": [], "flags": [], "total": round(b["e"] - b["s"], 1),
                                                                                   "segments": [{"s": round(b["s"], 2), "e": round(b["e"], 2), "first": "(added)", "last": "(added)", "flags": [], "i0": None, "i1": None}]}
        p["decisions"][nn] = {"include": True}; c = ret = nn; d = p["decisions"][nn]; kw0 = {"s": b["s"], "e": b["e"]}
    kw = {k: b[k] for k in ("reason", "scope", "seg", "value") if b.get(k) is not None} | kw0
    if act=="audio-review":
        p["decisions"][c]=audio_changes
        kw["edges"]=b["edges"]
    elif act in ("include", "exclude"): d["include"] = act == "include"
    elif act in ("includeall", "excludeall"):  # one click ticks / unticks every clip; one undo step, one log row
        val = act == "includeall"
        changed = [o for o in p["resolved"] if p["decisions"].get(o, {}).get("include", True) != val]
        for o in changed: p["decisions"].setdefault(o, {})["include"] = val
        kw["clips"] = len(changed)
    elif act == "rename": d["name"] = b["value"].strip() or c
    elif act == "nudge":  # exactly the shape eff_segs reads: nudge[str(i)] = {"ds": s, "de": s}, seconds, cumulative
        views = d.get("source_views",[])
        def bounds():
            return next(((s,e) for i,s,e in clip.flow(p,c) if i == b["seg"]), None)
        old_bounds = bounds() if views else None
        n = d.setdefault("nudge", {}).setdefault(str(b["seg"]), {"ds": 0, "de": 0})
        n["ds"], n["de"] = round(n["ds"] + b.get("ds", 0), 2), round(n["de"] + b.get("de", 0), 2)
        x = p["resolved"][c]["segments"][b["seg"]]
        if not n["ds"] and not n["de"]: del d["nudge"][str(b["seg"])]  # back to exact: eff_idx may use SRT word positions again
        if x["e"] + n["de"] - x["s"] - n["ds"] < .2: raise ValueError("segment would be shorter than 0.2 s")
        if views:
            clip.source_views.follow_segment(views,old_bounds,bounds())
        kw.update(ds=b.get("ds", 0), de=b.get("de", 0))
    elif act == "remove": d["removed"] = sorted(set(d.get("removed", [])) | {b["seg"]})
    elif act == "restore": d["removed"] = [i for i in d.get("removed", []) if i != b["seg"]]
    elif act == "reject": d["include"], d["approved"] = False, False
    elif act == "approve":
        d["include"], d["approved"] = True, True
        d["approved_cuts"] = clip.eff_segs(p, c)
    p["decisions"].update(protected)
    after = round(sum(e - s for s, e in clip.eff_segs(p, c)), 1) if c in p["resolved"] else 0
    kw.update(length_before=before, length_after=after)
    if act == "nudge": act = "extend" if after > before else "shorten" if after < before else "nudge"
    if act in ("meta","rename") and c in p["resolved"]:
        kw["brain_title_delta"]=len(clip.raw_name(p,c).split())-brain_before
    clip.log_decision(a, p, c, act, **kw)
    batch_edit.save_editor_change(a,p)
    st.append(snapshot)
    REDO.setdefault(a.out, []).clear()
    return ret


def resume_live():
    if (clip.APPDATA/"livestream-review"/"live.sqlite").exists():
        from livestream_review import service
        service()


class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass

    def send(self, code, body, ctype="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path=="/explainer.js":
                return self.send(200,(HERE/u.path[1:]).read_bytes(),"text/javascript")
            if u.path == "/api/explainer":
                import explainer
                if "sample" in q:
                    return self.file(explainer.sample(q["sample"]))
                if "id" in q:
                    return self.file(explainer.output(args_for(q["out"]),q["id"]))
                return self.send(200,explainer.STYLES)
            if u.path=="/api/web-recorder-take":
                import web_recorder
                return self.file(web_recorder.take(q.get("id","")))
            if u.path=="/api/link-review-video":
                import link_review
                a=args_for(q["out"])
                with LOCK:
                    info=link_review.state(a,q["id"])
                    if info["state"]!="ready":raise ValueError("Finish the scan before previewing it.")
                    media=link_review.JOBS[a.out]["folder"]/"review.mp4"
                return self.file(media)
            if u.path=="/api/appearance-styles":return self.send(200,{"styles":appearance_styles.choices()})
            if u.path in ("/export-settings.js","/export-settings.css"):
                return self.send(200,(saved_colors.HERE/u.path[1:]).read_bytes(),"text/css" if u.path.endswith(".css") else "text/javascript")
            if u.path=="/pt-help.js":return self.send(200,(HERE.parent/"pt_shared"/"page-help.js").read_bytes(),"text/javascript")
            if u.path=="/popup-size.js":return self.send(200,(HERE.parent/"pt_shared"/"popup-size.js").read_bytes(),"text/javascript")
            if u.path in ("/batch","/multi"): return self.send(200,(HERE/"batch.html").read_bytes(),"text/html; charset=utf-8")
            if u.path == "/api/batch-state": return self.send(200,batch_edit.state(q["id"]))
            if u.path.startswith("/wallpaper-swatch/"):
                name = u.path.rsplit("/", 1)[-1]
                if name in screen_edit.PRESETS:
                    return self.file(screen_edit.WALLPAPERS/screen_edit.WALLPAPER_FILES[name])
                return self.send(404, {"error":"Unknown wallpaper"})
            if u.path in ("/ai-broll.js","/ai-broll.css"):return self.file(HERE.parent/"pt_shared"/u.path[1:])
            if u.path=="/api/ai-card-media":return self.file(ai_cards.media_file(clip.pdir(args_for(q["out"])),q["key"]))
            if u.path=="/api/audio-review-file":
                import audio_review
                return self.file(audio_review.media_path(sys.modules[__name__],q))
            if u.path in ("/multi-timeline.js","/multi-timeline.css","/audio-review.js","/audio-review.css","/browser-ai.js","/browser-ai.css","/editor-layout.js","/voice-preview.js","/appearance-styles.js","/source-ruler.js","/timeline-playback.js","/shot-background.js","/adjustment.js","/layer-timing.js","/layer-selection.js","/track-stack.js","/adjustment.css","/tab-recorder.js","/web-recorder.js","/web-recorder.css","/link-review.js","/preview-capture.js","/cover-preview-frame.js","/clip-intake.js","/clip-start.js","/editor-export.js","/mcp-workspace.js","/takeover-chat.js","/takeover-chat.css","/title-batch.js","/local-music.js","/short-covers.js","/short-covers.css","/grade-preview.js","/color-preview.js","/layer-styles.js","/source-views.js", "/footage.js", "/workspace-controls.js", "/stock-broll.js", "/cut-controls.js", "/stock-broll.css", "/source-views.css"):
                return self.send(200,(HERE/u.path[1:]).read_bytes(),"text/javascript" if u.path.endswith(".js") else "text/css")
            if u.path == "/screen-edit.js":
                return self.send(200,(HERE/"screen-edit.js").read_bytes(),"text/javascript")
            if u.path == "/opening-hooks.js":
                return self.send(200,(HERE/"opening-hooks.js").read_bytes(),"text/javascript")
            if u.path == "/api/hook-art":
                return self.send(200,opening_hooks.artwork(q["style"],q["text"],q["accent"]),"image/png")
            if u.path == "/api/hook-sound":
                return self.file(opening_hooks.SOUND)
            if u.path == "/livestream-review":
                return self.send(200,(HERE/"livestream-review.html").read_bytes(),"text/html; charset=utf-8")
            if u.path.startswith("/api/livestream/"):
                from livestream_review import service
                live = service()
                if u.path == "/api/livestream/state":
                    return self.send(200,live.state(q.get("q","") if "archive" in q else None))
                if u.path == "/api/livestream/preview":
                    return self.file(live.preview(int(q["id"]),float(q["at"])))
                if u.path == "/api/livestream/source":
                    return self.file(Path(live.recording(int(q["id"]))["source"]))
                if u.path == "/api/livestream/packet" and q.get("file") in ("Transcript.srt","Planning prompt.txt"):
                    return self.file(Path(live.recording(int(q["id"]))["root"])/q["file"])
                if u.path == "/api/livestream/output":
                    with live.db() as db:
                        row = db.execute("SELECT file FROM clips WHERE id=? AND stage='ready'",(int(q["id"]),)).fetchone()
                    if row:
                        video = Path(row[0])
                        if q.get("srt"):
                            archive=video.parents[2]/"work"/q["id"]/".cache"/"archive.srt"
                            grouped = clip.export_srt_path(video)
                            return self.file(next((file for file in (archive,grouped) if file.is_file()),video.with_suffix(".srt")))
                        return self.file(video)
                return self.send(404,{"error":"Item unavailable."})
            if u.path == "/effect-preview.js":return self.send(200,(saved_colors.HERE/"effect-preview.js").read_bytes(),"text/javascript")
            if u.path == "/panes.js":return self.send(200,(saved_colors.HERE/"panes.js").read_bytes(),"text/javascript")
            if u.path == "/color-palette.js":
                return self.send(200,(saved_colors.HERE/"color-palette.js").read_bytes(),"text/javascript")
            if u.path == "/api/color-palette":return self.send(200,saved_colors.palette())
            if u.path == "/": return self.send(200, (HERE / "ui.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/pt-motions.js":
                return self.send(200, (HERE / "pt-motions.js").read_bytes(), "text/javascript")
            if u.path.startswith("/pt-vendor/") and u.path[11:] in motions.VENDOR:
                return self.send(200, (motions.EDIT / "vendor" / u.path[11:]).read_bytes(), "text/javascript")
            if u.path == "/api/ed/sfx-asset":
                return self.file(motions.creation_sound.asset_path(q.get("id")))
            if u.path == "/api/ed/media":
                return self.file(motions.creation_media.asset_path(q.get("id")))
            if u.path == "/api/motions":
                catalog = motions.catalog(motions.catalog_stamp())
                return self.send(200, [{"id": k, "name": t["name"], "wordLimit":motions.word_limit(t["doc"],catalog["motions"])} for k,t in catalog["templates"].items() if k.startswith("creation/")])
            if u.path == "/api/template-tile":
                catalog = motions.catalog(motions.catalog_stamp())
                key = q.get("id","")
                if not key.startswith("creation/") or key not in catalog["templates"]:
                    raise ValueError("Choose a saved template.")
                doc = catalog["templates"][key]["doc"]
                pieces = [dict(v,t0=v["rt0"],t1=v["rt1"]) for v in doc["pieces"] if not v.get("off")]
                for piece in pieces:
                    if piece.get("stickTo"): piece["stickChain"]=motions.parent_chain(piece,pieces,"t0","t1")
                return self.send(200,{"duration":doc["len"],"pieces":pieces,"defs":motion_defs([{"layers":pieces}])})
            if u.path == "/api/motionfont":
                filename = q["font"]
                folder = Path(motions.catalog(motions.catalog_stamp())["fonts_dir"]).resolve()
                font = (folder / filename).resolve()
                if font.parent != folder or font.suffix.lower() not in {".ttf",".otf",".ttc",".otc"} or not font.is_file():
                    return self.send(404, {"error": "Font unavailable"})
                return self.send(200, font.read_bytes(), "application/octet-stream")
            if u.path == "/api/editor-watch-media":
                import editor_watch
                project=clip.pdir(args_for(q["out"]))
                return self.file(editor_watch.media(project,q.get("id"),q.get("kind"),q.get("key")))
            if u.path == "/api/projects": return self.send(200, [{**x, "last_opened": project_last_opened(x), "name": Path(x["folder"]).name, "where": where(x["folder"]), **project_info(x)} for x in registry()])
            if u.path == "/api/tracker": return self.send(200, tracker())
            if u.path == "/api/learn": return self.send(200, learn.listing())
            if u.path == "/api/lutfile":  # the text of one colour look of the LUT folder: the review screen applies it to the preview itself
                f = Path(q.get("file", ""))
                if not (f.suffix.lower() == ".cube" and f.is_file() and f.parent == clip.LUTS): return self.send(404, {"error": "not a look"})
                return self.send(200, f.read_bytes(), "text/plain; charset=utf-8")
            if u.path == "/api/grade-table":
                raw = grading.clean(json.loads(q["recipe"]))
                if raw.get("file") and Path(raw["file"]).resolve().parent not in (clip.LUTS.resolve(),(clip.APPDATA/"color-luts").resolve()):
                    raise ValueError("Choose a LUT from the configured LUT folder.")
                return self.send(200,grading.table(*grading.signature(raw)).tobytes(),"application/octet-stream")
            if u.path == "/api/luts":
                files = sorted(set(clip.LUTS.glob("*.cube")) | set((clip.APPDATA/"color-luts").glob("*.cube")))
                return self.send(200,{"files":[{"file":str(f),"name":f.stem} for f in files],
                                      "styles":sorted(lut_styles.catalog(clip.APPDATA),key=str.casefold)})
            if u.path == "/api/brollcatalog":
                files = broll.assets()
                descriptions = broll.descriptions()
                return self.send(200, [{"file": f, "description": descriptions.get(f, ""), "category": category}
                                       for category, _, group in broll.library_entries(files) for f in group])
            a = args_for(q.get("out", ""))
            if u.path == "/api/batch-preview-status":
                cache=clip.pdir(a)/".cache"
                return self.send(200,{"ready":(cache/"proxy.mp4").is_file() or (cache/"preview-sdr.mp4").is_file(),"failed":(cache/"preview-error.txt").is_file()})
            if u.path == "/api/voice-preview":
                from speech_level import preview
                p = clip.load(a)
                c = q["clip"]
                if c not in p["resolved"]:
                    raise ValueError("Select a clip to preview its voice.")
                result = preview(p, c, clip.eff_segs(p, c), clip.vol(p, c))
                return self.send(200, result)
            if u.path == "/api/voice-audio":
                key = q.get("key", "")
                if not re.fullmatch(r"[0-9a-f]{64}", key):
                    raise ValueError("Invalid voice preview.")
                return self.file(clip.pdir(a)/".cache"/"voice-preview"/(key+".m4a"))
            if u.path == "/api/frame-times":return self.send(200,frame_times.nearby(a,q.get("v","orig"),float(q["time"]),max(-5,min(5,int(q.get("step",0))))))
            if u.path == "/api/shot-matte":
                cfg=screen_edit.settings(json.loads(q["style"]))
                size=tuple(max(2,min(1200,int(q[k]))) for k in ("w","h"))
                source=tuple(max(1,min(65536,int(q[k]))) for k in ("sw","sh"))
                buf=io.BytesIO()
                screen_edit.matte(cfg,source,size,clip.pdir(a)/"backgrounds").save(buf,"PNG",compress_level=2)
                return self.send(200,buf.getvalue(),"image/png")
            if u.path == "/api/view-background":
                cfg = screen_edit.settings(json.loads(q["style"]))
                size = tuple(max(2,min(1200,int(q[k]))) for k in ("w","h"))
                buf = io.BytesIO()
                screen_edit.background(cfg,size,clip.pdir(a)/"backgrounds").save(buf,"PNG")
                return self.send(200,buf.getvalue(),"image/png")
            if u.path == "/api/screen-callout":
                p=clip.load(a)
                item=next(v for v in p["decisions"].get(q["clip"],{}).get("screen_callouts",[]) if v["id"]==q["id"])
                size = clip.desktop_size(p) if q.get("views") == "true" else (p["width"],p["height"])
                return self.file(screen_edit.callout_art(item,size,clip.pdir(a)/".cache"/"callouts"))
            if u.path == "/api/desktop-matte":
                p = clip.load(a)
                cfg = screen_edit.settings(json.loads(q["style"]))
                target = clip.desktop_size(p)
                factor = min(1, 960/max(target))
                size = tuple(max(2,2*round(n*factor/2)) for n in target)
                base_size = target if q.get("views") == "true" else (p["width"],p["height"])
                directory=clip.pdir(a)/"backgrounds"
                plate = (screen_edit.background(cfg,size,directory) if q.get("views") == "true"
                         else screen_edit.matte(cfg,base_size,size,directory))
                buf = io.BytesIO()
                plate.save(buf,"PNG",compress_level=2)
                return self.send(200,buf.getvalue(),"image/png")
            if u.path == "/api/local-music-audio":
                return self.file(local_music.audition_path(clip.pdir(a), q["track"], int(q["frames"])))
            if u.path == "/api/music":
                p = clip.load(a); c = q["clip"]
                if c not in p["resolved"]: raise ValueError("Unknown clip")
                return self.file(clip.music.bed(p,c,clip.eff_segs(p,c)))
            if u.path == "/api/wordstatus":
                job = WORD_JOBS.get(a.out)
                log = clip.pdir(a)/"words.log"
                code = job.poll() if job else None
                error = ""
                if code not in (None,0):
                    if log.is_file():
                        with log.open("rb") as reader:
                            reader.seek(max(0,log.stat().st_size-700))
                            lines=reader.read().decode("utf-8", errors="replace").strip().splitlines()
                            error=lines[-1] if lines else ""
                    error=error or f"The worker exited with code {code}."
                return self.send(200,{"ready":(clip.pdir(a)/".cache"/"words.json").exists(),
                                      "running":job is not None and code is None,"failed":error,
                                      "percent":word_progress(log) if job is not None and code is None else None})
            if u.path == "/api/captionfont":
                path = captions.imported(clip.APPDATA/"caption-fonts")[q["font"]]
                return self.send(200,path.read_bytes(),"font/otf" if path.suffix==".otf" else "font/ttf")
            if u.path in ("/api/intake","/api/intake-preview","/api/intake-status"):
                import intake
                import intake_review
                if u.path=="/api/intake":return self.send(200,{**intake.choices(a),"job":intake_review.view(a)})
                if u.path=="/api/intake-status":return self.send(200,intake_review.view(a))
                return self.send(200,intake.inspect_plan(a,q["choice"],q.get("mode"))[0])
            if u.path == "/api/cover-plan":
                p=clip.load(a)
                if p["mode"]!="vertical" or q["clip"] not in p["resolved"]:raise ValueError("Choose a Short.")
                return self.send(200,clip.cover_plan(p,q["clip"],prepare=True))
            if u.path == "/api/status": return self.send(200, status(a))
            if u.path == "/api/exportstatus": return self.send(200, export_status(a))
            if u.path == "/api/exportinfo": return self.send(200, export_info(a))
            if u.path == "/api/last-cut-request":
                target = clip.pdir(a)/".cache"/"last-cut-request.txt"
                return self.send(200, {"prompt":target.read_text(encoding="utf-8") if target.is_file() else ""})
            if u.path == "/api/plan-source":
                path=clip.pdir(a)/"plan.json"
                return self.send(200,{"text":path.read_text(encoding="utf-8-sig") if path.is_file() else ""})
            if u.path == "/api/plan":
                path=clip.pdir(a)/"plan.json"
                if not path.is_file():return self.send(200,{})
                try: _,plan,_,_=plan_cuts.editor_plan(a,path.read_text(encoding="utf-8-sig"))
                except ValueError:return self.send(200,{})
                return self.send(200,plan)
            if u.path == "/api/chatgpt": return self.send(200, {"text": clip.chatgpt_text(a)})
            if u.path == "/api/project":
                with LOCK: data=payload(a)
                if q.get("open")=="1" and not data["p"].get("batch"):
                    with contextlib.suppress(OSError):
                        (clip.pdir(a)/".last-opened").touch()
                return self.send(200,data)
            if u.path == "/api/wave": return self.send(200, wave(a, float(q["t0"]), float(q["t1"]), min(int(q.get("n", 800)), 3000)))
            if u.path == "/video": return self.video(a, q.get("v"))
            if u.path in ("/api/cover-thumb","/api/cover-review"):
                p=clip.load(a);c=q["clip"]
                if p["mode"]!="vertical" or c not in p["resolved"]:raise ValueError("Choose a Short.")
                preview=u.path=="/api/cover-review" and q.get("preview")=="1"
                if not short_covers.exists(p["decisions"].get(c,{})) and not p.get("batch") and not (preview and q.get("draft")=="1"):
                    raise ValueError("No saved cover. Click Generate Cover or adjust this cover manually.")
                # A saved inspector thumbnail is available even with both playback
                # switches off. Render from a copy without changing the project.
                if preview or u.path=="/api/cover-thumb":p=clip.standalone_cover_project(p,c)
                plan=clip.cover_plan(p,c,prepare=preview)
                if preview:return self.send(200,still_frame.preview_cover(a,p,c,plan))
                thumb=still_frame.cover_thumbnail(a,p,c,plan)
                if u.path.endswith("-review"):
                    import cover_review
                    icon=still_frame.cover_icons(a,p,c,plan)
                    from PIL import Image
                    with Image.open(io.BytesIO(thumb)) as preview_image:
                        ink=short_covers.compose(plan,None,icon,preview_image.size,ink_only=True)
                    reason=cover_review.check(thumb,short_covers.encode_image(ink))
                    result={"notes":plan["notes"]+([reason] if reason else [])}
                    return self.send(200,result)
                return self.send(200,thumb,"image/jpeg")
            if u.path == "/api/titlecard":  # live preview of the card for one clip; the query can override what is saved (unsaved slider moves)
                p = clip.load(a); c = q["clip"]
                icon = clip.card_icon(p, c, q.get("icon"))
                buf = io.BytesIO()
                im = titlecard.render(q.get("title", clip.card_title(p, c)), icon, *clip.title_icon_opts(p,c,q),style=clip.title_style(p,c),canvas=clip.title_canvas(p),inset=max(0,min(clip.title_canvas(p)[1]//2,int(q.get("inset",clip.title_inset(p,c))))))
                if q.get("crop"):  # only the top part, where the icon and the title are: full width, down to the last box
                    bb = im.getchannel("A").getbbox(); im = im.crop((0, 0, im.width, min(im.height, (bb[3] if bb else 280) + 24)))
                im.save(buf, "PNG")
                return self.send(200, buf.getvalue(), "image/png")
            if u.path == "/api/icon":  # the icon this clip's card will use, as a small rounded image (empty = none)
                p = clip.load(a); ic = clip.card_icon(p, q["clip"])
                if not ic: return self.send(204, b"")
                buf = io.BytesIO(); titlecard.logo_tile(ic, 96, 96, "").save(buf, "PNG"); return self.send(200, buf.getvalue(), "image/png")
            if u.path == "/api/footage-file":
                rows = clip.load(a)["decisions"].get(q["clip"],{}).get("footage",[])
                row = next((r for r in rows if r["id"] == q["id"]),None)
                if not row or not Path(row["file"]).is_file():
                    return self.send(404,{"error":"Footage file unavailable."})
                path = Path(row["file"])
                if q.get("proxy") == "1" and not row["still"]:
                    path = footage.preview_proxy(path,clip.pdir(a)/".cache"/"footage-preview")
                return self.file(path)
            if u.path == "/api/brollfile":
                file = q.get("file", "")
                p = clip.load(a)
                added = any(shot["file"] == file for shots in p.get("broll_add", {}).values() for shot in shots)
                if not ((added or file in broll.assets().values()) and broll.media_file(file)):
                    return self.send(404, {"error": "not a B-roll"})
                return self.file(Path(file))
            if u.path == "/api/cliptext": return self.send(200, {"text": icons.clip_text(clip.load(a), q["clip"], *clip_src(a))})
            if u.path == "/api/brolls":  # every B-roll card of the stream (ticked clips), for the timeline: where each one sits in the source video
                p = clip.load(a)
                return self.send(200, [{"clip": c, "key": x["key"], "t": x["t"], "file": x["file"], "limit": broll.seconds(x["file"]), "src": x["src"], "dur": x["dur"], "name": x["name"], "manual": bool(x.get("manual")), "planned": "plan_id" in x} for c in p["resolved"] if p["decisions"].get(c, {}).get("include", True) for x in clip.broll_of(p, c)])
            if u.path == "/api/broll":
                p, c = clip.load(a), q["clip"]
                cards = []
                for x in clip.broll_of(p, c):
                    w, h = broll.shape(x["file"])
                    cards.append({**x, "image": broll.is_image(x["file"]), "ar": w / h})
                files = broll.assets()
                return self.send(200, {"broll": cards, "broll_on": clip.broll_enabled(p,c), "broll_planned": not clip.broll_matches_names(p["resolved"][c]),
                                       "words": bool(clip.words_of(p)), "broll_folder": str(broll.FOLDER), "broll_files": len(files),
                                       "broll_list": [{"file": files[name], "name": broll.base_name(name), "category": category, "takes": len(group)}
                                                      for category, name, group in broll.library_entries(files)]})
            if u.path == "/api/icons":
                p = clip.load(a); det = icons.detect(icons.clip_text(p, q["clip"], *clip_src(a)))
                return self.send(200, {"detected": [d for d in det if d["file"]], "missing": [d for d in det if not d["file"]],
                                       "folder": str(icons.FOLDER), "folder_ok": icons.FOLDER.is_dir(), "count": len(icons.catalog())})
            self.send(404, {"error": "not found"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError): return
        except Exception as e: self.send(400, {"error": str(e)})

    def do_POST(self):
        try:
            if self.path in ("/api/open-stitched","/api/append-videos"):
                import stitch_videos
                if self.headers.get("Origin")!=f"http://{self.headers.get('Host')}" or self.headers.get("Host") not in (f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}"):
                    return self.send(403,{"error":"Open Clip Tool locally."})
                size=int(self.headers.get("Content-Length",0))
                if not 0<size<16384:raise ValueError("Invalid stitch request.")
                body=json.loads(self.rfile.read(size))
                with LOCK:
                    if self.path=="/api/append-videos":
                        return self.send(200,start_append(args_for(body["out"]),body))
                    key=body["job"]
                    job=stitch_videos.JOBS.get(key)
                    if not job or job["state"]!="done" or "boundaries" not in job:
                        raise ValueError("Wait for Stitch Videos to finish.")
                    if "out" not in job:
                        job["out"]=finish_append(job) if "append" in job else stitched_clips(Path(job["path"]),job["boundaries"])
                    return self.send(200,{"out":job["out"],"first_clip":job.get("first_clip"),"backup":job.get("backup")})
            if self.path.startswith("/api/clip-stitch/"):
                import stitch_videos
                return stitch_videos.post(self,urlparse(self.path),clip_import=True)
            if self.path == "/api/explainer":
                import explainer
                return explainer.generate(self,args_for)
            if self.path.startswith("/api/clip-drop-copy?"):
                import clip_drop
                return clip_drop.handle(self,clip.APPDATA/"drop-imports",clip.probe)
            if self.path=="/api/mcp-control":
                import mcp_jobs
                return mcp_jobs.panel(self)
            if self.path in ("/api/mcp-window","/api/mcp-tool"):
                import mcp_edit
                return mcp_edit.http(self,sys.modules[__name__])
            if self.path.split("?",1)[0] in ("/api/web-recorder","/api/web-recorder-upload","/api/batch","/api/batch-upload","/api/cover-icon-upload","/api/cover-preview-frame"):
                host=self.headers.get("Host","")
                if host not in {f"{h}:{self.server.server_port}" for h in ("localhost","127.0.0.1","[::1]")} or self.headers.get("Origin")!="http://"+host:
                    return self.send(403,{"error":"Open this tool in its local window."})
                if self.path.split("?",1)[0]=="/api/cover-preview-frame":
                    q=parse_qs(urlparse(self.path).query)
                    a=args_for(q["out"][0])
                    size=int(self.headers.get("Content-Length",0))
                    if not 0<size<=4*1024*1024:raise ValueError("The cover capture must be under 4 MB.")
                    return self.send(200,still_frame.store_preview(a,q["clip"][0],q["source"][0],self.rfile.read(size)))
                if self.path.split("?",1)[0]=="/api/cover-icon-upload":
                    q=parse_qs(urlparse(self.path).query)
                    a=args_for(q["out"][0])
                    size=int(self.headers.get("Content-Length",0))
                    if not 0<size<=48*1024*1024:raise ValueError("Choose an icon under 48 MB.")
                    image=io.BytesIO(self.rfile.read(size))
                    key=short_covers.import_icon(image,clip.pdir(a)/"cover-icons")
                    return self.send(200,{"icon":key})
                if self.path=="/api/web-recorder-upload":
                    import web_recorder
                    return self.send(200,web_recorder.save_tab(self.rfile,int(self.headers.get("Content-Length",0))))
                if self.path.startswith("/api/batch-upload?"):
                    q=parse_qs(urlparse(self.path).query)
                    return self.send(200,batch_edit.upload(q["id"][0],q["name"][0],self.rfile,int(self.headers["Content-Length"]),
                        q["captions"][0]=="1" if "captions" in q else None))
                b=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/web-recorder":
                    import web_recorder
                    return self.send(200,web_recorder.request(b,pick_folder))
                act=b["action"]
                if act=="cover-list":
                    with LOCK:return self.send(200,batch_edit.cover_list(b["id"],b.get("keys")))
                if act=="create":return self.send(200,batch_edit.create(multi=b.get("multi") is True))
                if act=="compose":
                    import multi_timeline
                    with LOCK:return self.send(200,multi_timeline.command(b["id"],b["options"]))
                if act=="styles":return self.send(200,batch_styles.catalog())
                if act=="save-style":
                    with LOCK:return self.send(200,batch_edit.save_style(b["id"],b["index"],b["name"],b.get("revision"),b.get("default") is True,b.get("options",{})))
                if act=="choose-style":
                    with LOCK:return self.send(200,{"style":batch_edit.choose_style(b["id"],b.get("style"))})
                if act=="default-style":
                    with batch_edit.LOCK:return self.send(200,batch_styles.set_default(b.get("style")))
                if act=="pick":
                    code="import json,tkinter as t,tkinter.filedialog as f; r=t.Tk(); r.withdraw(); r.attributes('-topmost',True); print(json.dumps(f.askopenfilenames(title='Choose finished videos', filetypes=[('Videos','*.mp4 *.mov *.m4v *.mkv *.webm')])) )"
                    paths=json.loads(hidden_output([sys.executable,"-c",code]))
                    return self.send(200,batch_edit.add(b["id"],paths,b.get("captions")))
                if act=="finished":return self.send(200,{"ready":bool(batch_edit.finished_file(b["id"],b["index"]))})
                if act=="preview":
                    a=batch_edit.item_args(b["out"])
                    if not a:raise ValueError("Choose a batch video.")
                    return self.send(200,batch_edit.compat_preview(a))
                if act=="locate-original":
                    folder=pick_folder(start=str(Path.home()))["folder"]
                    return self.send(200,batch_edit.locate_originals(b["id"],b["index"],folder) if folder else {"count":0})
                if act=="destination":
                    picked=pick_folder(start=batch_edit.output_root() or str(Path.home()))
                    if picked["folder"]:batch_styles.write_json(clip.APPDATA/"batch-output.json",picked)
                    return self.send(200,picked)
                if act=="open-destination":
                    folder=batch_edit.manifest(b["id"]).get("dest")
                    if not folder or not Path(folder).is_dir():raise ValueError("Export a batch first.")
                    return self.send(200,open_dest(folder) or {})
                if act=="apply":
                    with LOCK:return self.send(200,batch_edit.apply(b["id"],b["index"],b.get("sections")))
                if act=="link-style":
                    with LOCK:return self.send(200,batch_edit.set_linked(b["id"],b["index"],b["enabled"]))
                if act=="batch-covers":
                    with LOCK:return self.send(200,batch_edit.apply_covers(b["id"],b["index"]))
                if act=="apply-appearance":
                    with LOCK:return self.send(200,batch_edit.apply_appearance(b["id"],b["index"],b.get("include_layout") is True,b.get("crop_draft")))
                if act=="batch-captions":
                    with LOCK:return self.send(200,batch_edit.batch_captions(b["id"],b["index"],b["mode"]))
                if act=="captions":
                    with LOCK:batch_edit.request_captions(b["id"],b["indices"])
                    return self.send(200,{"started":True})
                if act=="export":
                    b["dest"]=export_settings.destination(b.get("dest"))
                    with LOCK:return self.send(200,batch_edit.launch(b["id"],act,b["indices"],b.get("dest"),srt=b.get("srt") is True,cover=b.get("cover") is True,title_card=b.get("title_card") is True))
                raise ValueError("Unknown batch action.")
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            # An unfinished run owns only its private working copy. The original remains editable.
            if isinstance(b,dict) and isinstance(b.get("out"),str) and Path(b["out"]).parent.name==".editor-ai":
                import editor_export
                if editor_export.worker_active(Path(b["out"])):
                    raise ValueError("Editor AI is working on this copy. Stop it before making edits.")
            if self.path == "/api/export-settings":
                return export_settings.handle(self,b,export_context(b),lambda start: pick_folder(start=start)["folder"])
            if self.path == "/api/color-palette":return saved_colors.save(self,b)
            if self.path in ("/api/srt-only","/api/audio-review","/api/browser-ai","/api/editor-export","/api/link-review","/api/ai-studio","/api/stock-broll","/api/cut-settings","/api/cuts","/api/local-music","/api/intake-action","/api/headline-default","/api/cover-placement-default","/api/cover-darkness-default"):
                host = self.headers.get("Host","")
                origin = self.headers.get("Origin","")
                allowed = {f"{name}:{self.server.server_port}" for name in ("localhost","127.0.0.1","[::1]")}
                if host not in allowed or origin != "http://"+host or self.headers.get_content_type() != "application/json":
                    return self.send(403,{"error":"Open this control from the local Clip Tool."})
                if self.path == "/api/srt-only":
                    import srt_only
                    return self.send(200,srt_only.request(sys.modules[__name__],b))
                if self.path == "/api/audio-review":
                    import audio_review
                    return self.send(200,audio_review.request(sys.modules[__name__],b))
                if self.path == "/api/browser-ai":
                    import browser_edit
                    if b.get("action")=="ring-bell":
                        return self.send(200,browser_edit.ring_bell())
                    if b.get("action") in ("mp3-status","mp3-extract","mp3-open"):
                        import browser_mp3
                        return self.send(200,browser_mp3.request(sys.modules[__name__],b))
                    b["_port"] = self.server.server_port
                    if b.get("action")=="workspace-choose":
                        b["_picked"]=pick_folder(kind="workspace").get("folder")
                    with LOCK:
                        result = browser_edit.request(sys.modules[__name__],b)
                    return self.send(200,result)
                if self.path == "/api/link-review":
                    import link_review
                    if b.get("action") in ("ocr-save","ocr-test"):
                        if b["action"]=="ocr-test":return self.send(200,link_review.cloud_settings(b))
                        with LOCK:result=link_review.cloud_settings(b)
                        return self.send(200,result)
                    if b.get("action") in ("ocr-status","ocr-folder","ocr-auto"):
                        if b["action"]=="ocr-folder":
                            folder=pick_folder(kind="ocr")["folder"]
                            if folder:link_review.choose_folder(folder)
                        elif b["action"]=="ocr-auto":
                            link_review.set_preferences(folder="")
                        return self.send(200,link_review.ocr_status())
                    a=args_for(b["out"])
                    if b["action"]=="frame":
                        import preview_links
                        scan=preview_links.scan(a,b)
                        with LOCK:data=preview_links.publish(a,scan)
                        return self.send(200,data)
                    with LOCK:
                        if b["action"]=="start":data=link_review.start(a,b["clip"],b.get("fine") is True)
                        elif b["action"]=="stop":data=link_review.stop(a,b["id"])
                        elif b["action"]=="status":data=link_review.state(a,b["id"])
                        else:raise ValueError("Choose a link review action.")
                        data=link_review.remember(a,data)
                    return self.send(200,data)
                if self.path == "/api/ai-studio":
                    import mcp_jobs
                    if b.get("action") not in ("render","generate-brief"):return self.send(200,editor_ai.settings(b))
                    a=args_for(b["out"]);p=clip.load(a);c=b["clip"]
                    if c not in p["resolved"]:raise ValueError("Choose a clip.")
                    words,cues=clip_src(a)
                    edits=p.get("caption_edits",{})
                    rows=[[edits.get(str(i),word),s,e] for i,(word,s,e) in enumerate(words)] or [[t,s,e] for s,e,t in cues]
                    result=ai_cards.make(clip.pdir(a),clip.export_size(p,c),p["duration"],clip.eff_segs(p,c),rows,b,
                                         designer=lambda prompt:mcp_jobs.graphic(a,c,"brief" if b["action"]=="generate-brief" else "design",prompt))
                    return self.send(200,result)
                if self.path == "/api/cover-darkness-default":
                    return self.send(200,short_covers.save_darkness_default(clip.APPDATA,b["darkness"]))
                if self.path == "/api/cover-placement-default":
                    return self.send(200,short_covers.save_artwork_default(clip.APPDATA,b.get("placement")))
                if self.path == "/api/headline-default":
                    return self.send(200,short_covers.save_headline_default(clip.APPDATA,b.get("fill")))
                if self.path == "/api/editor-export":
                    b["director"]="chat"
                    import editor_export
                    a=args_for(b["out"])
                    if b.get("action")=="start" and clip.load(a).get("batch"):raise ValueError("Choose a livestream project.")
                    if b.get("action")=="start":
                        import intake
                        if intake.state(a).get("state")=="running":raise ValueError("Wait for transcript preparation to finish.")
                        b["dest"]=export_settings.destination(b.get("dest"))
                    with LOCK:result=editor_export.action(a,b)
                    return self.send(200,result)
                if self.path == "/api/intake-action":
                    import intake_review
                    a=args_for(b["out"])
                    if b.get("action") in ("sync-start","sync-status","sync-cancel"):
                        import livestream_sync
                        return self.send(200,livestream_sync.request(a,b,LOCK))
                    with LOCK:
                        if b.get("action")=="manual":return self.send(200,manual_project(a))
                        if b.get("action")=="cancel":return self.send(200,intake_review.cancel(a,b["id"]))
                        if b.get("action") not in ("cut","improve","transcript"):raise ValueError("Choose a setup action.")
                        for group in (JOBS,SETUP_JOBS,WORD_JOBS):
                            proc=group.get(a.out)
                            if proc and proc.poll() is None:raise ValueError("Another task is using this project.")
                        import cut_workflow
                        if cut_workflow.state(a).get("state")=="running":raise ValueError("An AI cut review is still running.")
                        return self.send(200,intake_review.start(a,b,LOCK))
                if self.path == "/api/local-music":
                    a = args_for(b.get("out", ""))
                    p, c = clip.load(a), b.get("clip")
                    if c not in p["resolved"]: raise ValueError("Select a clip first.")
                    frames = local_music.frame_count(sum(e-s for s,e in clip.eff_segs(p,c)))
                    track = b.get("track") or local_music.new_track(b.get("style", "focus"))
                    local_music.audition(p.dir, track, frames)
                    return self.send(200, {"track":track, "frames":frames})
                if self.path == "/api/cut-settings":
                    import cut_workflow
                    return self.send(200,cut_workflow.settings(b))
                if self.path == "/api/cuts":
                    import cut_workflow
                    a=args_for(b.get("out",""))
                    with LOCK:
                        local=JOBS.get(a.out)
                        if local and local.poll() is None:
                            if b.get("method")!="direct":raise ValueError("A cut job is already running.")
                            if os.name=="nt":
                                subprocess.run(["taskkill","/PID",str(local.pid),"/T","/F"],capture_output=True,timeout=8)
                            else:local.terminate()
                            local.wait(timeout=8)
                        data=cut_workflow.start(a,b.get("method"),LOCK)
                        if b.get("method")=="direct":
                            UNDO.pop(a.out,None);REDO.pop(a.out,None)
                    if b.get("method")=="direct":
                        import source_waveform
                        source_waveform.prepare_cut(clip.pdir(a),None,data["warnings"])
                    return self.send(200,data)
                import stock_broll
                return self.send(200,stock_broll.local_action(b))
            if self.path == "/api/livestream/action":
                origin = self.headers.get("Origin")
                if (origin and urlparse(origin).netloc != self.headers.get("Host")) or self.headers.get_content_type() != "application/json":
                    return self.send(403,{"error":"Open Livestream Review in the local Clip Tool."})
                from livestream_review import service
                if b.get("action") in ("project-style","project-desktop"):
                    project = next((e for e in registry() if e["out"]==b.get("project")),None)
                    if not project: raise ValueError("Open Livestream Review from a saved Clip Tool project.")
                    p = clip.load(argparse.Namespace(**project))
                    if b["action"]=="project-desktop":
                        config=screen_edit.style(p,b.get("clip") or "")
                        if config["mode"]=="image":
                            import shutil
                            directory=clip.APPDATA/"backgrounds"
                            directory.mkdir(parents=True,exist_ok=True)
                            src=screen_edit.image_path(config,Path(project["out"])/"backgrounds")
                            target=screen_edit.image_path(config,directory)
                            if not target.exists():
                                with NamedTemporaryFile(dir=directory,delete=False) as f:
                                    temp=Path(f.name)
                                try:
                                    shutil.copyfile(src,temp);os.replace(temp,target)
                                finally:
                                    temp.unlink(missing_ok=True)
                        return self.send(200,config)
                    style = clip.captions.style(p,"")
                    return self.send(200,style)
                return self.send(200,service().action(b))
            if self.path == "/api/learn": return self.send(200, learn.propose())
            if self.path == "/api/proposal": return self.send(200, learn.decide_proposal(b["id"], b["approve"], b.get("text")))
            if self.path == "/api/rollback": return self.send(200, learn.rollback(b["v"]))
            if self.path == "/api/pick": return self.send(200, pick_folder(bool(b.get("file")), b.get("kind"), b.get("start")))
            if self.path == "/api/extractaudio": return self.send(200, extract_audio(b["video"]))
            if self.path == "/api/revealaudio": return self.send(200, reveal_audio(b["path"]) or {})
            if self.path == "/api/uploaded": return self.send(200, set_uploaded(b["path"], bool(b["value"])))
            if self.path == "/api/opendest": return self.send(200, open_dest(b["path"]) or {})
            if self.path == "/api/openfolder": return self.send(200, open_folder(b["path"]) or {})
            if self.path == "/api/donestream":
                with LOCK: return self.send(200, done_stream(b["folder"]))
            if self.path == "/api/relink":
                with LOCK: return self.send(200, relink(b["out"], b["folder"]))
            if self.path == "/api/locate-drop":
                host=self.headers.get("Host","")
                if host not in {f"{h}:{self.server.server_port}" for h in ("localhost","127.0.0.1","[::1]")} or self.headers.get("Origin")!="http://"+host:
                    return self.send(403,{"error":"Open Clip Tool in its local window."})
                return self.send(200,locate_drop(b["drop"]))
            if self.path == "/api/open-existing":
                with LOCK: result=open_saved_project(b["folder"])
                return self.send(200,result)
            if self.path == "/api/new":
                if b.get("video") and b.get("size") is not None and Path(b["video"]).stat().st_size!=b["size"]:
                    raise ValueError("That file is a different size from the dropped video.")
                with LOCK: return self.send(200, new_project(b.get("folder",""), long_clips=b.get("long_clips", False),video=b.get("video"),choose_source=b.get("choose_source") is True))
            if self.path == "/api/brollcatalog":
                with LOCK: broll.save_descriptions(b.get("descriptions"))
                return self.send(200, {})
            a = args_for(b.get("out", ""))
            if self.path == "/api/generate-cover":
                return self.send(200,generate_missing_cover(a,b["clip"]))
            if self.path == "/api/cover-capture":
                return self.send(200,still_frame.capture_timeline(a,b))
            if self.path == "/api/cover-import-icon":
                picked=pick_folder(True,"cover-icon")["folder"]
                key=short_covers.import_icon(picked,clip.pdir(a)/"cover-icons") if picked else None
                return self.send(200,{"icon":key})
            if self.path == "/api/cover-layers":
                p=clip.load(a);c=b["clip"]
                if p["mode"]!="vertical" or c not in p["resolved"]:raise ValueError("Choose a Short.")
                plan=clip.cover_plan(p,c,b.get("value",{}))
                if not plan["end"]:raise ValueError("This clip has no kept footage.")
                return self.send(200,still_frame.editor_layers(a,p,c,plan,b.get("sheet",True)))
            if self.path == "/api/full-quality-still":
                return self.send(200,still_frame.render(a,b),"image/png")
            if self.path == "/api/still-cancel":
                still_frame.cancel((a.out,b["id"]))
                return self.send(200,{})
            if self.path == "/api/desktop-import":
                return self.send(200,{"image":screen_edit.import_image(b["file"],clip.pdir(a)/"backgrounds")})
            if self.path == "/api/import-lut":
                target=grading.import_lut(b["file"],clip.APPDATA/"color-luts")
                return self.send(200,{"file":str(target)})
            if self.path == "/api/appearance-style":
                with LOCK: result=appearance_styles.publish(clip.load(a),b.get("clip"),b)
                return self.send(200,result)
            if self.path == "/api/style-preset":
                with LOCK:
                    if b.get("group") == "views":
                        p = clip.load(a)
                        if b.get("clip") not in p["resolved"]:
                            raise ValueError("Select a clip.")
                        b = {"group":"views","name":b["name"],"value":appearance_styles.capture_view_pair(p,b["clip"])}
                    result = layer_styles.preset(clip.APPDATA,clip.pdir(a),b)
                return self.send(200,result)
            if self.path == "/api/musicdefault":
                pool = clip.load(a).get("music") or {}
                if not pool.get("folder"): raise ValueError("Choose a music folder first.")
                (clip.APPDATA / "music-folder.json").write_text(json.dumps(pool["folder"]),encoding="utf-8")
                return self.send(200,{})
            if self.path == "/api/motionpreview":
                p = clip.load(a); c = b["clip"]
                _, item = selected_motion(p, b)
                rows = clip.caption_rows(p,c,[*clip.clip_motions(p,c),item],hook=clip.opening_hook(p,c)) if captions.style(p,c)["enabled"] else []
                return self.send(200, {"item": item, "defs": motion_defs([item]), "caption_rows": rows})
            if self.path == "/api/importfont":
                return self.send(200,{"font":captions.import_font(b["file"],clip.APPDATA/"caption-fonts")})
            if self.path == "/api/retrysetup":
                with LOCK: start_setup(a)
                return self.send(200,{})
            if self.path == "/api/trimsilence": return self.send(200, trim_silence(a, b["clip"]))
            if self.path == "/api/export":
                b["dest"]=export_settings.destination(b.get("dest"))
                with EXPORT_LOCK:
                    start_export(a, b["clips"], b.get("nvenc", True), b.get("at"), b.get("dest"), b.get("copy"), current=b.get("current") is True)
                return self.send(200, {})
            if self.path == "/api/exportxml":
                with LOCK: return self.send(200, clip.export_xml(a, export_settings.destination(b.get("dest"))))
            if self.path == "/api/xmlinfo":
                with LOCK: return self.send(200, premiere_plan(a, b["xml"]))
            if self.path == "/api/exportcancel":
                with EXPORT_LOCK: cancel_export(a)
                return self.send(200, {})
            if self.path == "/api/open": return self.send(200, show_in_folder(a, b["path"]) or {})
            if self.path == "/api/transcribe":
                with LOCK:
                    if not word_job_running(a) and not (clip.pdir(a)/".cache"/"words.json").is_file():
                        with (clip.pdir(a)/"words.log").open("w") as log:
                            WORD_JOBS[a.out] = subprocess.Popen([clip.worker_python(),"-u",str(HERE/"clip.py"),"transcribe",a.folder,"--out",a.out],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                return self.send(200, {})
            if self.path == "/api/footages": return self.send(200, subprocess.Popen(["explorer", str(icons.FOLDER)]) and {})
            if self.path == "/api/editbroll": return self.send(200, (broll.rules(), os.startfile(broll.ALIASES))[1] or {})  # (the rules call makes the file the first time)
            if self.path == "/api/brollfolder": return self.send(200, subprocess.Popen(["explorer", str(broll.FOLDER)]) and {})
            if self.path == "/api/editaliases": return self.send(200, os.startfile(icons.CFG) or {})
            if self.path == "/api/terminal": return self.send(200, open_terminal(a) or {})
            if self.path == "/api/recut":
                with LOCK: start_recut(a, b["clip"])
                return self.send(200, {})
            if self.path == "/api/replan": return self.send(200, replan(a))
            if self.path == "/api/loadplan":
                with LOCK: return self.send(200, load_plan(a))
            if self.path == "/api/claude": return self.send(200, start_claude(a, bool(b.get("dry")), b.get("ts") if b.get("ts") and Path(b["ts"]).is_file() else None, b.get("fix")))
            if self.path == "/api/saveplan":
                f = Path(b["file"]) if b.get("file") else None
                if f and (f.suffix.lower() != ".json" or not f.is_file()): raise ValueError("That is not a .json file.")
                with LOCK: return self.send(200, save_plan(a, f.read_text(encoding="utf-8-sig") if f else b["text"], f.name if f else None))
            if self.path == "/api/title-batch":
                import title_batch
                with LOCK:
                    p = clip.load(a)
                    if p.get("batch"):
                        return self.send(200,title_batch.batch_request(p["batch"],b))
                    if b.get("action") == "apply":
                        before = (b.get("clip"), copy.deepcopy(p["resolved"]), strip_dec(p["decisions"]))
                    result = title_batch.request(a, p, b)
                    if result.get("count"):
                        UNDO.setdefault(a.out, []).append(before)
                        REDO.setdefault(a.out, []).clear()
                return self.send(200, result)
            if self.path == "/api/settitles":  # only the titles change (dry = just report what would change)
                f = Path(b["file"]) if b.get("file") else None
                if f and (f.suffix.lower() != ".json" or not f.is_file()): raise ValueError("That is not a .json file.")
                import retitle
                with LOCK:
                    ch, warn = retitle.apply_titles(a, json.loads(f.read_text(encoding="utf-8-sig")), write=not b.get("dry"))
                    return self.send(200, {"changes": [{"clip": k, "old": o, "new": n} for k, o, n in ch], "warnings": warn})
            if self.path == "/api/adoptplan":
                with LOCK: return self.send(200, adopt_plan(a, b.get("file")))
            if self.path == "/api/resolve":
                with LOCK: return self.send(200, start_resolve(a, plan_only=b.get("plan_only") is True) or {})
            analysis = None
            if self.path == "/api/decide" and b.get("action") == "interview":
                import interview
                with LOCK:
                    snapshot = interview_input(clip.load(a), b)
                layouts = {}
                for name, (inputs, _) in snapshot.items():
                    rows = interview.scan(*inputs, skip_solo=b.get("value")=="all")
                    if rows:
                        layouts[name] = rows
                if not layouts:
                    raise ValueError("No side-by-side faces detected. Existing layouts kept.")
                analysis = snapshot, layouts
            with LOCK:
                if self.path == "/api/decide": u = decide(a, b, interview_result=analysis)
                else: return self.send(404, {"error": "not found"})
                result = payload(a)
                if analysis:
                    result["framed"] = len(layouts)
                    result["scanned"] = len(snapshot)
                if self.path == "/api/decide":
                    result["cover_timing" if b.get("action") == "coversecond" else "undone"] = u
                self.send(200, result)
        except Exception as e: self.send(400, {"error": f"{type(e).__name__}: {e}"})

    def video(self, a, which):
        p = clip.load(a)
        cache=clip.pdir(a)/".cache"
        proxy=cache/"preview-sdr.mp4" if p.get("batch") and (cache/"preview-sdr.mp4").is_file() else cache/"proxy.mp4"
        return self.file(Path(p["source"]) if which=="orig" else proxy)

    def file(self, f):  # a video file, with the range requests the browser's player makes
        if not f.exists(): return self.send(404, {"error": "no such video"})
        size = f.stat().st_size
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        s = int(m[1]) if m and m[1] else 0
        e = min(int(m[2]), size - 1) if m and m[2] else size - 1
        if m and not m[1] and m[2]: s, e = max(0, size - int(m[2])), size - 1  # suffix range
        if s > e or s >= size:
            self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.end_headers(); return
        self.send_response(206 if m else 200)
        import mimetypes; self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "video/mp4"); self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(e - s + 1))
        if m: self.send_header("Content-Range", f"bytes {s}-{e}/{size}")
        self.end_headers()
        try:
            with open(f, "rb") as fh:
                fh.seek(s); left = e - s + 1
                while left > 0:
                    buf = fh.read(min(1 << 20, left))
                    if not buf: break
                    self.wfile.write(buf); left -= len(buf)
        except (ConnectionError, OSError): pass  # the player closes the connection on every seek


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    if (HERE / "desktop.py").is_file():
        from desktop import serve
        serve("clip",port)
        sys.exit(0)
    print(f"clip tool review: http://localhost:{port}/")
    ThreadingHTTPServer.allow_reuse_address = False  # on Windows SO_REUSEADDR lets a second copy share the port
    with ThreadingHTTPServer(("127.0.0.1", port), H) as http:
        resume_live()
        http.serve_forever()


# PT_EDITOR_BRAIN_V1


# PT_LIVE_SYNC_V1


# PT_BROWSER_MP3_V1


# PT_SUBTITLE_TOOLS_V1


# PT_LINKED_VIEWS_V1


# PT_CLIP_DROP_V1
