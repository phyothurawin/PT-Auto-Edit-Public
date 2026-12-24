#!/usr/bin/env python
"""Review server: JSON API + byte-range video + ui.html, on localhost only. Reuses clip.py for every rule.
   python server.py [port]   (run.bat also opens the Edge app window)"""
import argparse, contextlib, copy, io, json, subprocess, time, os, re, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import clip, editor, icons, learn, titlecard

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent))
from pt_shared import export_settings
from pt_shared import colors as saved_colors
REDO = {}  # project out -> states that Undo stepped back over; any new change empties it
UNDO = {}  # project out -> [(clip, decisions of that clip before the change)]
LOCK = threading.Lock()  # project.json is read-modify-written per request; export saves it too


def export_context(body):
    if body.get("stitchSource"):
        import stitch_videos
        return stitch_videos.context(body["stitchSource"])
    if body.get("proj"):
        p=editor.load(editor.check(body["proj"]))
        auto=body.get("tool")=="Auto Edit" if body.get("tool") in ("Edit Tool","Auto Edit") else bool(p.get("autoSession"))
        return export_settings.context(p["source"],"Auto Edit" if auto else "Edit Tool",
                                      "Shorts" if auto or p["height"]>p["width"] else "Clips")
    return export_settings.context(tool=body.get("tool","Edit Tool"))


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


def project_missing(x): return project_info(x)["missing"]


def scan_streams():
    """Folders under Livestreams that hold a video (or whose video was moved into their own Done folder), so streams that never became a project are listed too."""
    found, skip = [], {"clips", ".cache", "title cards", "xml", "backups"}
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
    roots = [clip.OUTPUT_YT, clip.OUTPUT_TT, clip.LIVESTREAMS] + [Path(x["folder"]) for x in registry()]
    if not f.is_dir() or not any(r.resolve() in f.parents or r.resolve() == f for r in roots): raise ValueError("That folder does not exist yet.")
    subprocess.Popen(["explorer", str(f)])


def done_stream(folder):
    """The Done button: the stream's videos and subtitle files go into a Done folder inside the stream folder; a project there keeps working (its saved paths are updated). Never overwrites; undone again if a move fails."""
    import shutil
    f = Path(folder).resolve()
    reg = next((x for x in registry() if Path(x["folder"]).resolve() == f), None)
    if not f.is_dir() or not (reg or clip.LIVESTREAMS.resolve() in f.parents): raise ValueError("That is not a livestream folder.")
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
    if reg and (Path(reg["out"]) / "project.json").exists():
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
    new_out = Path(r["out"]) if keep else F / "Clips"
    reg = [x for x in registry() if x["out"] != r["out"] and x["folder"] != str(F)]
    if not (new_out / "project.json").exists():
        r2 = new_project(str(F))  # raises (and the old entry stays) when that folder has no video or .srt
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
    if not r: raise KeyError("unknown project")
    return argparse.Namespace(folder=r["folder"], out=r["out"], clips=None, force=False, no_xml=False, nvenc=False)


def payload(a):
    p, d = clip.load(a), clip.pdir(a)
    sf = d / ".cache" / "silence.json"
    return {"p": p, "cues": [[s, e, clip.clean(t)] for s, e, t in clip.parse_srt(p["srt"])] if p.get("srt") else [],
            "sil": json.loads(sf.read_text()) if sf.exists() else [], "proxy": (d / ".cache" / "proxy.mp4").exists(),
            "names": {c: clip.eff_name(p, c) for c in p["resolved"]}, "hist": history(p, d), "plan_newer": plan_newer(p, d), "default_dest": str(clip.default_dest(a.folder, p.get("mode"))),
            "words": json.loads((d / ".cache" / "words.json").read_text()) if (d / ".cache" / "words.json").exists() else []}


def pick_folder(file=False, kind=None, start=None):
    """Native Windows folder / file dialog. Runs in its own process so Tk never touches the server threads. kind "any" = a timestamp file of any type."""
    if kind == "any":
        code = "import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\nprint(f.askopenfilename(title='Choose the timestamp file from the other AI'))"
        return {"folder": subprocess.check_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}
    if kind == "json":
        st = start if start and Path(start).is_dir() else ""
        code = "import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\nprint(f.askopenfilename(title='Choose the plan.json file', initialdir=%r or None, filetypes=[('JSON file', '*.json'), ('All files', '*.*')]))" % st
        return {"folder": subprocess.check_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}
    if kind == "video":
        code = "import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\nprint(f.askopenfilename(title='Choose the livestream video', filetypes=[('Video', '*.mp4 *.mov *.mkv *.m4v *.webm')]))"
        return {"folder": subprocess.check_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}
    st = Path(start) if start else None  # the dialog opens here (or in the nearest folder above it that exists), not in Documents
    while st and not st.is_dir() and st != st.parent: st = st.parent
    code = ("import tkinter as t, tkinter.filedialog as f\nr = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
            "print(f.askopenfilename(title='Choose the logo image', filetypes=[('Images', '*.png *.jpg *.jpeg *.webp')]) if " + repr(file) + " else f.askdirectory(title='Choose the folder for the exported videos' if " + repr(bool(start)) + " else 'Choose the livestream folder (the video and the .srt)', initialdir=" + repr(str(st) if st and st.is_dir() else "") + " or None))")
    return {"folder": subprocess.check_output([sys.executable, "-c", code]).decode().strip().replace("/", "\\")}


def plan_of(a):
    f = clip.pdir(a) / "plan.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


EXPORTS = {}  # project out -> {"proc", "log", "at", "clips", "timer"}


def start_export(a, clips, nvenc=False, quiet=True, at=None, dest=None, copy=None):
    """Export in its own low-priority process so the screen stays usable and the PC stays quiet; `at` = "HH:MM" waits until then."""
    if not clips: raise ValueError("no clips ticked")
    dest = dest or str(clip.default_dest(a.folder, clip.load(a).get("mode")))  # never the original folder unless it is chosen on purpose
    old = EXPORTS.get(a.out)
    if old and ((old["proc"] and old["proc"].poll() is None) or old.get("timer")): raise ValueError("an export is already running or scheduled")
    log = clip.pdir(a) / "export.log"
    cmd = [sys.executable, str(HERE / "clip.py"), "export", a.folder, "--out", a.out, "--clips", json.dumps(clips)] + (["--copy", json.dumps(copy)] if copy else []) + ["--nvenc"] + (["--threads", "2"] if quiet else []) + (["--dest", dest] if dest else [])
    def go():
        EXPORTS[a.out].update(timer=None, proc=subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT, creationflags=0x4000 | 0x08000000))  # below normal priority, no console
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
    done = sum(1 for l in L if l.startswith(("exported:", "skip (unchanged)"))); cur = next((l[9:].rsplit("|", 1) for l in reversed(L) if l.startswith("working: ")), None)
    pct = 0.0
    pf = clip.pdir(a) / ".cache" / "ffprog.txt"
    if st == "running" and cur and pf.exists():  # ffmpeg's own progress: out_time_us of the clip being cut
        us = [l.split("=")[1] for l in pf.read_text(errors="replace").splitlines() if l.startswith("out_time_us=")]
        if us and us[-1].lstrip("-").isdigit() and float(cur[1]): pct = max(0.0, min(1.0, int(us[-1]) / 1e6 / float(cur[1])))
    return {"state": st, "at": e["at"], "clips": e["clips"], "log": txt[-600:], "total": len(e["clips"]), "done": done if st != "done" else len(e["clips"]),
            "current": cur[0] if cur and st == "running" else "", "pct": pct, "copy": len(e.get("copy", [])), "dest": e["dest"], "id": e["proc"].pid if e["proc"] else 0}


def cancel_export(a):
    """Stops a scheduled export, or kills a running one (the export process and the ffmpeg under it) and removes the half-written video."""
    e = EXPORTS.get(a.out)
    if not e: return
    if e.get("timer"): e["timer"].cancel(); e["timer"] = None; e["cancelled"] = True
    elif e["proc"] and e["proc"].poll() is None:
        e["cancelled"] = True; subprocess.run(["taskkill", "/F", "/T", "/PID", str(e["proc"].pid)], capture_output=True); e["proc"].wait(timeout=10)
        for f in Path(e["dest"]).glob("*.partial.mp4"):
            for _ in range(10):  # ffmpeg may need a moment to let go of the file
                try: f.unlink(missing_ok=True); break
                except PermissionError: time.sleep(.3)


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


def new_project(folder):
    """What `clip.py new` + `prepare` do; prepare starts the proxy and the word transcript in the background."""
    folder = folder.strip().strip('"')
    if not Path(folder).is_dir(): raise ValueError("That folder does not exist.")
    a, buf = argparse.Namespace(folder=folder, srt=None, out=None, no_proxy=False), io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            clip.cmd_new(a)
            if not clip.load(a)["srt"]: raise ValueError("No .srt file in that folder. Put the subtitle file next to the video.")
            clip.cmd_prepare(a)
    except SystemExit as e: raise ValueError(str(e))
    r = {"out": str(clip.pdir(a)), "log": buf.getvalue()}
    try:
        if not (clip.pdir(a) / "plan.json").exists(): r["plan"] = adopt_plan(a)  # a plan.json next to the video is picked up straight away
    except ValueError: pass
    return r


def status(a):
    d, p = clip.pdir(a), clip.load(a)
    job, log = JOBS.get(a.out), d / "resolve.log"
    err, bf, txt = None, d / "for_claude.md", log.read_text(errors="replace") if log.exists() else ""
    if (d / "plan.json").exists():  # a half-written or empty plan usually means Claude Code stopped early
        try:
            C = json.loads((d / "plan.json").read_text(encoding="utf-8")); C = C.get("clips", C) if isinstance(C, dict) else None
            bad = [n for n, c in (C or {}).items() if not (c.get("segments") if isinstance(c, dict) else c)]
            err = "plan.json has no clips" if not C else ("clips without segments: " + ", ".join(bad[:3])) if bad else None
        except Exception as e: err = f"plan.json cannot be read ({e})"
    return {"prompt": claude_prompt(a), "plan_error": err, "title_clashes": clip.title_clashes(a), "brief_age": int(time.time() - bf.stat().st_mtime) if bf.exists() and not (d / "plan.json").exists() else 0,
            "resolve_failed": bool(not (job and job.poll() is None) and "Traceback" in txt),
            **plan_file_info(a, d),
            "folder": a.folder, "out": a.out, "brief": (d / "for_claude.md").exists(), "plan": (d / "plan.json").exists(), "resolved": len(p["resolved"]),
            "proxy": (d / ".cache" / "proxy.mp4").exists(), "words": (d / ".cache" / "words.json").exists(), "mode": p["mode"],
            "running": bool(job and job.poll() is None), "log": log.read_text(errors="replace")[-500:] if log.exists() else ""}


def plan_candidates(a):
    """.json files in the livestream folder that are ChatGPT's plan: [(file, plan or None, problems)], newest first. A file counts when it passes the plan check, or its name says plan (so a broken one is reported)."""
    p, rows = clip.load(a), []
    for f in sorted(Path(a.folder).glob("*.json"), key=lambda x: -x.stat().st_mtime):
        try: plan, bad, _ = clip.parse_plan(f.read_text(encoding="utf-8-sig"), p["mode"], clip.used_titles(a))
        except OSError: continue
        if plan or "plan" in f.stem.lower(): rows.append((f, plan, bad))
    return rows


def adopt_plan(a):
    """Use the plan.json that already sits next to the video (the newest valid one) as this project's plan."""
    ok = [r for r in plan_candidates(a) if r[1]]
    if not ok: raise ValueError("No plan.json file was found next to the video.")
    return {**save_plan(a, ok[0][0].read_text(encoding="utf-8-sig")), "file": ok[0][0].name}


def save_plan(a, text):
    """Pasted ChatGPT answer -> plan.json in the project folder (the old plan.json is kept in backups first)."""
    import shutil
    p = clip.load(a); d = clip.pdir(a)
    plan, bad, warn = clip.parse_plan(text, p["mode"], clip.used_titles(a))
    if bad: raise ValueError(" ".join(bad[:4]))
    if (d / "plan.json").exists():
        (d / "backups").mkdir(exist_ok=True); shutil.copy(d / "plan.json", d / "backups" / f"plan-{time.strftime('%Y%m%d-%H%M%S')}.json")
    (d / "plan.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"clips": len(plan["clips"]), "titles": [c.get("title") for c in plan["clips"].values() if c.get("title")], "warnings": warn}


def plan_file_info(a, d):
    if (d / "plan.json").exists(): return {}
    rows = plan_candidates(a); ok = next((r for r in rows if r[1]), None); bad = next((r for r in rows if not r[1]), None)
    return {"plan_file": ok[0].name if ok else None, "plan_file_error": f"{bad[0].name}: " + " ".join(bad[2][:2]) if bad and not ok else None}


def claude_prompt(a, ts=None, fix=None):
    d = clip.pdir(a)
    used = clip.used_titles(a) if clip.load(a)["mode"] == "vertical" else []
    ttl = (f" Short titles: write a NEW title for every Short, eye-catching and easy to read (max 8 words, plain words, a claim, a number or a strong opinion). "
           f"Never reuse, copy or lightly reword a title that was already used: the same title cannot be uploaded twice. Check each title against this list before you write plan.json. Already used: "
           + (" | ".join(used) if used else "(none yet)") + ".") if used or clip.load(a)["mode"] == "vertical" else ""
    if ttl:
        ttl += "\nFor the title field of each Short, use this style:\n" + clip.editor_instructions.value("title")
    ln = ""
    if clip.load(a)["mode"] == "landscape":  # length is set by the topic, 3 min is only the floor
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
    return f"Run the cut-livestream-reviewstream skill on this livestream. Read {d / 'for_claude.md'} and write {d / 'plan.json'}." + ttl


LAUNCH = HERE / "claude-launch.bat"  # checks the Hiddify proxy and sets it first, then the rest (see the file)


def start_claude(a, dry=False, ts=None, fix=None):
    """Opens Claude Code in its own console window, in the livestream folder, with the instruction already typed (via the launcher, so the proxy is set first)."""
    cmd = f'start "Claude Code" /D "{a.folder}" "{LAUNCH}"'
    if not dry: subprocess.Popen(cmd, shell=True, env={**os.environ, "CLIP_PROMPT": claude_prompt(a, ts, fix)})
    return {"cmd": cmd, "prompt": claude_prompt(a, ts, fix)}


def open_terminal(a):
    """A PowerShell window in the livestream folder, for running claude by hand; the launcher sets the proxy first."""
    subprocess.Popen(f'start "PowerShell" /D "{a.folder}" "{LAUNCH}" shell', shell=True)


def start_resolve(a):
    d = clip.pdir(a)
    if not (d / "plan.json").exists(): raise ValueError("plan.json not found yet.")
    if JOBS.get(a.out) and JOBS[a.out].poll() is None: return
    JOBS[a.out] = subprocess.Popen([sys.executable, str(HERE / "clip.py"), "resolve", a.folder, "--out", a.out], stdout=open(d / "resolve.log", "w"), stderr=subprocess.STDOUT)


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


PEAK = {}  # project out -> loudness that maps to full height


def wave(a, t0, t1, n):
    """n peak values (0..1) of the audio between t0 and t1 seconds, from the audio cached by resolve/transcribe."""
    import numpy as np
    f = clip.pdir(a) / ".cache" / "audio.f32"
    if not f.exists(): return []
    A = np.memmap(f, dtype="float32", mode="r")
    if a.out not in PEAK: PEAK[a.out] = float(np.percentile(np.abs(A[::97]), 99.5)) or 1.0
    x = np.array(A[max(0, int(t0 * clip.SR)):max(0, int(t1 * clip.SR))])
    m = len(x) // n * n
    if m == 0: return []
    rms = np.sqrt((x[:m].reshape(n, -1) ** 2).mean(1))  # loudness per bucket; max-peak saturates when zoomed out
    return np.round(np.minimum(rms / (PEAK[a.out] * .35), 1), 3).tolist()


def clip_src(a):
    """(word transcript, subtitle cues) of a project, for finding what is said in a clip."""
    wf, p = clip.pdir(a) / ".cache" / "words.json", clip.load(a)
    return (json.loads(wf.read_text()) if wf.exists() else []), (clip.parse_srt(p["srt"]) if p.get("srt") else [])


def gen_title(a, c, engine="claude"):
    """One short TikTok-style title for ONE clip, written by Claude Code (the `claude` command, headless, through the Hiddify proxy when it is running) or, with engine="opencode", by OpenCode with Haiku 5.5 from MixRoute (no proxy needed). Only this clip's transcript is sent."""
    import socket, tempfile
    p = clip.load(a); text = icons.clip_text(p, c, *clip_src(a)).strip()
    if not text: raise ValueError("this clip has no transcript to read")
    taken = sorted({*clip.used_titles(a), *(re.sub(r"\s+", " ", clip.raw_name(p, o)) for o in p["resolved"] if o != c)}, key=str.lower)
    prompt = clip.editor_instructions.title_prompt(text, taken)
    env = dict(os.environ); oc = engine == "opencode"; who = "OpenCode" if oc else "Claude"
    if not oc:
        with contextlib.suppress(OSError):
            socket.create_connection(("127.0.0.1", 12334), timeout=.4).close()
            env.update(HTTP_PROXY="http://127.0.0.1:12334", HTTPS_PROXY="http://127.0.0.1:12334")
    cmd = "opencode run -m mixroute/claude-haiku-5-5 \"Follow the instructions in the input.\"" if oc else "claude -p --model sonnet"
    try: r = subprocess.run(cmd, input=prompt, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, env=env, cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired: raise ValueError(f"{who} took too long (over 4 minutes). Try again.")
    out = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", r.stdout)
    lines = [re.sub(r"^(title\s*[:：-]\s*)", "", l.strip().strip("*#>").strip(), flags=re.I).strip(" \"'“”").rstrip(".") for l in out.splitlines() if l.strip()]
    if r.returncode or not lines: raise ValueError(f"{who} did not answer: " + ((r.stderr or r.stdout).strip()[-300:] or ("is the opencode command installed, and is the MixRoute provider set up?" if oc else "is the claude command installed and signed in? Is the VPN (Hiddify) on?")))
    return {"title": lines[-1]}


def seg_times(p, c, i):  # effective (start, end) of segment i of clip c
    x, n = p["resolved"][c]["segments"][i], p["decisions"].get(c, {}).get("nudge", {}).get(str(i), {})
    return x["s"] + n.get("ds", 0), x["e"] + n.get("de", 0)


def insert_seg(p, c, pos, s, e):
    """New segment at list position pos; removed/nudge indices at or after pos shift up so they keep pointing at the same segments."""
    d = p["decisions"].setdefault(c, {})
    sh = lambda i: i + 1 if i >= pos else i
    d["removed"] = [sh(i) for i in d.get("removed", [])]
    d["nudge"] = {str(sh(int(k))): v for k, v in d.get("nudge", {}).items()}
    p["resolved"][c]["segments"].insert(pos, {"s": round(s, 2), "e": round(e, 2), "first": "(added)", "last": "(added)", "flags": [], "i0": None, "i1": None})


def do_cut(p, c, i, a, b):
    """Take [a, b] out of segment i: it now ends at a, and a new segment b..old end follows it."""
    s0, e0 = seg_times(p, c, i)
    if not s0 + .05 < a < b < e0 - .05: raise ValueError("the part to cut must lie inside one kept part")
    x = p["resolved"][c]["segments"][i]; d = p["decisions"].setdefault(c, {}); n0 = d.get("nudge", {}).get(str(i), {"ds": 0, "de": 0})
    insert_seg(p, c, i + 1, b, e0)
    d.setdefault("nudge", {})[str(i)] = {"ds": n0["ds"], "de": round(a - x["e"], 2)}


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


def move_segs(p, src, dst, idx):
    """Move segments idx of clip src to the end of clip dst, with their nudges and removed marks."""
    ds, dd = p["decisions"].setdefault(src, {}), p["decisions"].setdefault(dst, {}); base = len(p["resolved"][dst]["segments"])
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


def start_recut(a, c):
    """Reset one clip to the plan: its cut points are found again in the background and its manual edits are dropped. Undo brings them back."""
    d = clip.pdir(a)
    if not (d / "plan.json").exists(): raise ValueError("plan.json not found.")
    plan = json.loads((d / "plan.json").read_text(encoding="utf-8")); names = plan.get("clips", plan)
    if c not in names: raise ValueError("This clip was made by hand, so it is not in the plan. Use Undo to step back instead.")
    if JOBS.get(a.out) and JOBS[a.out].poll() is None: raise ValueError("The tool is still busy finding cut points. Try again in a moment.")
    p = clip.load(a); UNDO.setdefault(a.out, []).append((c, copy.deepcopy(p["resolved"]), strip_dec(p["decisions"]))); REDO.setdefault(a.out, []).clear()
    JOBS[a.out] = subprocess.Popen([sys.executable, str(HERE / "clip.py"), "resolve", a.folder, "--out", a.out, "--only", c], stdout=open(d / "recut.log", "w"), stderr=subprocess.STDOUT, creationflags=0x08000000)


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
    bk = d / "backups"; bk.mkdir(exist_ok=True); t = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(d / "project.json", bk / f"project-{t}.json"); shutil.copy2(d / "plan.json", bk / f"plan-{t}.json")
    p = clip.load(a); p["resolved"], p["decisions"], p["skipped"] = {}, {}, []; p.pop("resolved_at", None); clip.save(a, p)
    UNDO.pop(a.out, None); REDO.pop(a.out, None)
    return {"backup": str(bk)}


def replan(a):
    """Back to 'let Claude choose the clips': the current plan and the project (clips, edits, notes) are saved in Clips/backups first."""
    import shutil
    d = clip.pdir(a); bk = d / "backups"; bk.mkdir(exist_ok=True); t = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(d / "project.json", bk / f"project-{t}.json")
    if (d / "plan.json").exists(): shutil.move(str(d / "plan.json"), str(bk / f"plan-{t}.json"))
    p = clip.load(a); p["resolved"], p["decisions"], p["skipped"] = {}, {}, []; p.pop("resolved_at", None); clip.save(a, p)  # exports in the history stay
    UNDO.pop(a.out, None); REDO.pop(a.out, None)
    return {"backup": str(bk)}


def decide(a, b):
    p, c = clip.load(a), b.get("clip")
    act, st = b["action"], UNDO.setdefault(a.out, [])
    strip = strip_dec
    if act in ("undo", "redo"):  # whole-project snapshot: combine / split / new clip change more than one clip
        src, dst = (st, REDO.setdefault(a.out, [])) if act == "undo" else (REDO.setdefault(a.out, []), st)
        if not src: raise ValueError(f"nothing to {act}")
        c, res, dec = src.pop(); dst.append((c, copy.deepcopy(p["resolved"]), strip(p["decisions"])))  # the state we leave, so the other direction can come back
        logs = {k: v.get("log", []) for k, v in p["decisions"].items()}
        p["resolved"], p["decisions"] = res, dec
        for k, v in p["decisions"].items(): v["log"] = logs.get(k, [])
        clip.log_decision(a, p, c if c in res else next(iter(res)), act); clip.save(a, p); return c if c in res else next(iter(res))
    REDO.setdefault(a.out, []).clear()  # a new change ends the redo chain
    if act != "newclip": p["decisions"].setdefault(c, {})
    d = p["decisions"].get(c, {})
    st.append((c, copy.deepcopy(p["resolved"]), strip(p["decisions"])))
    before = round(sum(e - s for s, e in clip.eff_segs(p, c)), 1) if c in p["resolved"] else 0
    if act == "set":  # absolute times from the playhead -> the same cumulative nudge
        x = p["resolved"][c]["segments"][b["seg"]]; n0 = d.get("nudge", {}).get(str(b["seg"]), {})
        b = {**b, "ds": round(b["s"] - x["s"] - n0.get("ds", 0), 2) if b.get("s") is not None else 0,
             "de": round(b["e"] - x["e"] - n0.get("de", 0), 2) if b.get("e") is not None else 0}; act = "nudge"
    segs = p["resolved"][c]["segments"] if c in p["resolved"] else []
    kw0, ret = {}, None
    if act == "add":  # a new piece of the stream, placed by time among the segments
        if not b["s"] < b["e"]: raise ValueError("end must be after start")
        insert_seg(p, c, next((i for i, x in enumerate(segs) if x["s"] > b["s"]), len(segs)), b["s"], b["e"]); kw0 = {"s": b["s"], "e": b["e"]}
    elif act == "cut": do_cut(p, c, b["seg"], b["a"], b["b"]); kw0 = {"seg": b["seg"], "cut_from": b["a"], "cut_to": b["b"]}
    elif act == "cutmany":  # e.g. filler words: latest first, so earlier times stay valid
        for x, y in sorted(b["ranges"], reverse=True):
            i = next((i for i in range(len(p["resolved"][c]["segments"])) if i not in d.get("removed", []) and seg_times(p, c, i)[0] <= x and y <= seg_times(p, c, i)[1]), None)
            if i is not None: do_cut(p, c, i, x, y)
        kw0 = {"ranges": len(b["ranges"])}
    elif act == "textcut": [text_cut(p, c, x, y) for x, y in sorted(b["ranges"], reverse=True)]; kw0 = {"ranges": b["ranges"]}
    elif act == "textkeep": text_keep(p, c, b["a"], b["b"]); kw0 = {"keep_from": b["a"], "keep_to": b["b"]}
    elif act == "note": d["note"] = b["value"]
    elif act == "meta":  # title card: title, icon ("" = auto, "none", or an image file), icon size / position
        for k in ("title", "icon"):
            if k in b: d[k] = b[k].strip()
        for k in ("isize", "ix", "iy", "isx", "isy", "cx", "cy", "cs"):  # isx / isy: the icon stretched sideways / up-down, 1 = square;  # cs: size of the whole card (title + icon), 1 = the template size  # cx / cy: where the whole card sits on the video (dragged in the preview)
            if k in b: d[k] = float(b[k]) if b[k] not in (None, "") else None
        if "card" in b: d["card"] = bool(b["card"])  # put the title card on the timeline (Premiere XML)
        if "cardsec" in b: d["cardsec"] = max(0.0, float(b["cardsec"] or 0))  # seconds it shows from the start of the clip, 0 = the whole clip
        kw0 = {"title": d.get("title"), "icon": d.get("icon")}
    elif act == "carddefault":  # this clip's icon and layout become the stream's default and are copied to every other clip
        vals = {k: clip.cdef(p, c, k, t) for k, t in (("isize", .28), ("ix", 0.0), ("iy", 0.0), ("isx", 1.0), ("isy", 1.0), ("cs", 1.0), ("cx", 0.0), ("cy", 0.0))}
        p["card_default"] = vals
        for o in p["resolved"]: p["decisions"].setdefault(o, {}).update(vals)
        kw0 = {"clips": len(p["resolved"])}
    elif act == "vol":  # loudness of this clip in the export, 1 = as recorded
        d["vol"] = max(0.0, min(3.0, float(b["value"]))); kw0 = {"vol": d["vol"]}
    elif act == "blurdefault":  # the look (position, size, strength, feather) of one blur box becomes the stream's default: every existing box gets it (keeping its segment) and new boxes start with it
        x = d["blurs"][int(b["index"])]; vals = {k: x[k] for k in ("x", "y", "w", "h", "s", "f")}
        p["blur_default"] = vals
        for o in p["resolved"]:
            for y in p["decisions"].get(o, {}).get("blurs") or []: y.update(vals)
        kw0 = {"boxes": sum(len(p["decisions"].get(o, {}).get("blurs") or []) for o in p["resolved"])}
    elif act == "blurs":  # the whole list of blur boxes of this clip (fractions of the frame, strength 1-100); an empty list removes them all
        L = []
        for x in b.get("blurs") or []:
            w, h = max(.01, min(1.0, float(x["w"]))), max(.01, min(1.0, float(x["h"])))
            t0, t1 = x.get("t0"), x.get("t1")  # source seconds of the segment the box belongs to; none = the whole clip
            r = {"x": round(max(0.0, min(1 - w, float(x["x"]))), 4), "y": round(max(0.0, min(1 - h, float(x["y"]))), 4), "w": round(w, 4), "h": round(h, 4), "s": int(max(1, min(100, round(float(x["s"]))))), "f": int(max(0, min(100, round(float(x.get("f") or 0)))))}
            if t0 is not None and t1 is not None and float(t1) > float(t0): r["t0"], r["t1"] = round(float(t0), 2), round(float(t1), 2)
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
        p["resolved"][nn] = {**{k: v for k, v in r.items() if k not in ("segments", "flags")}, "segments": [], "flags": [], "total": 0}; p["decisions"][nn] = {"include": True}
        do_cut(p, c, i, t, t + .01)  # splits at t; the sliver t..t+.01 is dropped below by moving [i+1:] after fixing its start
        p["resolved"][c]["segments"][i + 1]["s"] = round(t, 2) - 0  # second half starts exactly at t
        n = d.get("nudge", {}); n.pop(str(i + 1), None)
        move_segs(p, c, nn, list(range(i + 1, len(p["resolved"][c]["segments"])))); kw0 = {"at": t, "new_clip": nn}; ret = nn
    elif act == "segclip":  # this segment leaves the clip and becomes a clip of its own, named by you
        if len([k for k in range(len(segs)) if k not in d.get("removed", [])]) < 2: raise ValueError("a clip needs at least one segment left")
        nn = new_name(p, b["name"].strip() or "New clip"); r = p["resolved"][c]
        p["resolved"][nn] = {**{k: v for k, v in r.items() if k not in ("segments", "flags", "title")}, "segments": [], "flags": [], "applied": [], "needs_call": [], "total": 0, "why": f"made from a segment of {c}"}
        p["decisions"][nn] = {"include": True}; move_segs(p, c, nn, [b["seg"]]); kw0 = {"new_clip": nn}; ret = nn
    elif act == "segto":  # this segment moves (or, with copy, is copied) to the end of another clip
        o = b["other"]
        if o == c or o not in p["resolved"]: raise ValueError("pick a different clip")
        if b.get("copy"):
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
    if act in ("include", "exclude"): d["include"] = act == "include"
    elif act in ("includeall", "excludeall"):  # one click ticks / unticks every clip; one undo step, one log row
        val = act == "includeall"
        changed = [o for o in p["resolved"] if p["decisions"].get(o, {}).get("include", True) != val]
        for o in changed: p["decisions"].setdefault(o, {})["include"] = val
        kw["clips"] = len(changed)
    elif act == "rename": d["name"] = b["value"].strip() or c
    elif act == "nudge":  # exactly the shape eff_segs reads: nudge[str(i)] = {"ds": s, "de": s}, seconds, cumulative
        n = d.setdefault("nudge", {}).setdefault(str(b["seg"]), {"ds": 0, "de": 0})
        n["ds"], n["de"] = round(n["ds"] + b.get("ds", 0), 2), round(n["de"] + b.get("de", 0), 2)
        x = p["resolved"][c]["segments"][b["seg"]]
        if not n["ds"] and not n["de"]: del d["nudge"][str(b["seg"])]  # back to exact: eff_idx may use SRT word positions again
        if x["e"] + n["de"] - x["s"] - n["ds"] < .2: raise ValueError("segment would be shorter than 0.2 s")
        kw.update(ds=b.get("ds", 0), de=b.get("de", 0))
    elif act == "remove": d["removed"] = sorted(set(d.get("removed", [])) | {b["seg"]})
    elif act == "restore": d["removed"] = [i for i in d.get("removed", []) if i != b["seg"]]
    elif act == "reject": d["include"], d["approved"] = False, False
    elif act == "approve": d["include"], d["approved"] = True, True
    after = round(sum(e - s for s, e in clip.eff_segs(p, c)), 1)
    kw.update(length_before=before, length_after=after)
    if act == "nudge": act = "extend" if after > before else "shorten" if after < before else "nudge"
    clip.log_decision(a, p, c, act, **kw)
    clip.save(a, p)
    return ret


class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass

    def send(self, code, body, ctype="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/api/ed/auto/stitch.js","/api/ed/auto/stitch.css"):
                return self.send(200,(HERE/u.path.rsplit("/",1)[1]).read_bytes(),"text/javascript" if u.path.endswith(".js") else "text/css")
            if u.path in ("/export-settings.js","/export-settings.css"):
                return self.send(200,(saved_colors.HERE/u.path[1:]).read_bytes(),"text/css" if u.path.endswith(".css") else "text/javascript")
            if u.path=="/pt-help.js":return self.send(200,(HERE.parent/"pt_shared"/"page-help.js").read_bytes(),"text/javascript")
            if u.path=="/popup-size.js":return self.send(200,(HERE.parent/"pt_shared"/"popup-size.js").read_bytes(),"text/javascript")
            if u.path == "/effect-preview.js":return self.send(200,(saved_colors.HERE/"effect-preview.js").read_bytes(),"text/javascript")
            if u.path == "/panes.js":return self.send(200,(saved_colors.HERE/"panes.js").read_bytes(),"text/javascript")
            if u.path == "/color-palette.js":
                return self.send(200,(saved_colors.HERE/"color-palette.js").read_bytes(),"text/javascript")
            if u.path == "/api/color-palette":return self.send(200,saved_colors.palette())
            if u.path == "/": return self.send(200, (HERE / "ui.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/projects": return self.send(200, [{**x, "name": Path(x["folder"]).name, "where": where(x["folder"]), **project_info(x)} for x in registry()])
            if u.path == "/api/tracker": return self.send(200, tracker())
            if u.path == "/api/learn": return self.send(200, learn.listing())
            if u.path == "/editor" or u.path.startswith("/api/ed/"): return editor.get(self, u.path, q)
            a = args_for(q.get("out", ""))
            if u.path == "/api/status": return self.send(200, status(a))
            if u.path == "/api/exportstatus": return self.send(200, export_status(a))
            if u.path == "/api/exportinfo": return self.send(200, export_info(a))
            if u.path == "/api/plan": return self.send(200, plan_of(a))
            if u.path == "/api/chatgpt": return self.send(200, {"text": clip.chatgpt_text(a)})
            if u.path == "/api/project":
                with LOCK: return self.send(200, payload(a))
            if u.path == "/api/editclip":  # one clip's final cut points (after trims, removed parts, joined overlaps) for "Edit in FilmCraft"
                with LOCK:
                    p = clip.load(a); c = q["clip"]
                    if c not in p["resolved"]: return self.send(404, {"error": "no such clip"})
                    return self.send(200, {"video": p["source"], "name": clip.eff_name(p, c), "segments": [[s, e] for s, e in clip.eff_segs(p, c)]})
            if u.path == "/api/wave": return self.send(200, wave(a, float(q["t0"]), float(q["t1"]), min(int(q.get("n", 800)), 3000)))
            if u.path == "/video": return self.video(a, q.get("v"))
            if u.path == "/api/titlecard":  # live preview of the card for one clip; the query can override what is saved (unsaved slider moves)
                import io; p = clip.load(a); c = q["clip"]; src = clip_src(a); ic = q.get("icon")
                icon = clip.card_icon(p, c, src) if ic is None else icons.auto(p, c, *src) if ic == "auto" else (None if ic == "none" else ic)
                o = clip.card_opts(p, c); buf = io.BytesIO()
                im = titlecard.render(q.get("title", clip.card_title(p, c)), icon, float(q.get("size", o[0])), float(q.get("dx", o[1])), float(q.get("dy", o[2])), float(q.get("isx", o[3])), float(q.get("isy", o[4])))
                if q.get("crop"):  # only the top part, where the icon and the title are: full width, down to the last box
                    bb = im.getchannel("A").getbbox(); im = im.crop((0, 0, titlecard.W, min(titlecard.H, (bb[3] if bb else 280) + 24)))
                im.save(buf, "PNG")
                return self.send(200, buf.getvalue(), "image/png")
            if u.path == "/api/icon":  # the icon this clip's card will use, as a small rounded image (empty = none)
                p = clip.load(a); ic = clip.card_icon(p, q["clip"], clip_src(a))
                if not ic: return self.send(204, b"")
                import io; buf = io.BytesIO(); titlecard.logo_tile(ic, 96, "").save(buf, "PNG"); return self.send(200, buf.getvalue(), "image/png")
            if u.path == "/api/cliptext": return self.send(200, {"text": icons.clip_text(clip.load(a), q["clip"], *clip_src(a))})
            if u.path == "/api/icons":  # tools heard in this clip, with their icon files (or none)
                p = clip.load(a); det = icons.detect(icons.clip_text(p, q["clip"], *clip_src(a)))
                return self.send(200, {"detected": [d for d in det if d["file"]], "missing": [d for d in det if not d["file"]], "auto": next((d["file"] for d in det if d["file"]), None),
                                       "folder": str(icons.FOLDER), "folder_ok": icons.FOLDER.is_dir(), "count": len(icons.catalog())})
            self.send(404, {"error": "not found"})
        except Exception as e: self.send(400, {"error": str(e)})

    def do_POST(self):
        try:
            url = urlparse(self.path)
            if url.path.startswith("/api/ed/auto/stitch/"):
                import stitch_videos
                return stitch_videos.post(self,url)
            if url.path == "/api/ed/auto/upload":
                import auto_edit_web
                editor.storyboard_web.require_local(self)
                name=parse_qs(url.query).get("name",[""])[0]
                return self.send(200,auto_edit_web.upload(editor,name,self.rfile,int(self.headers.get("Content-Length",0))))
            if url.path == "/api/ed/importmedia":
                name = parse_qs(url.query).get("name", [""])[0]
                return self.send(200, editor.creation_media.import_stream(name, self.rfile, int(self.headers.get("Content-Length", 0))))
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/export-settings":
                return export_settings.handle(self,b,export_context(b),lambda start: editor.pick("folder",start)["path"])
            if self.path == "/api/color-palette":return saved_colors.save(self,b)
            if self.path in ("/api/mcp-tool","/api/ed/mcp-window"):
                import edit_mcp
                return edit_mcp.http(self,b,editor)
            if self.path.startswith("/api/ed/"): return editor.post(self, self.path, b)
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
            if self.path == "/api/new":
                with LOCK: return self.send(200, new_project(b["folder"]))
            a = args_for(b.get("out", ""))
            if self.path == "/api/export":
                return self.send(200, start_export(a, b["clips"], b.get("nvenc", False), b.get("quiet", True), b.get("at"), b.get("dest"), b.get("copy")) or {})
            if self.path == "/api/exportcancel": return self.send(200, cancel_export(a) or {})
            if self.path == "/api/open": return self.send(200, show_in_folder(a, b["path"]) or {})
            if self.path == "/api/transcribe":
                subprocess.Popen([sys.executable, str(HERE / "clip.py"), "transcribe", a.folder, "--out", a.out], stdout=open(clip.pdir(a) / "transcribe.log", "w"), stderr=subprocess.STDOUT, creationflags=0x4000 | 0x08000000)
                return self.send(200, {})
            if self.path == "/api/footages": return self.send(200, subprocess.Popen(["explorer", str(icons.FOLDER)]) and {})
            if self.path == "/api/editaliases": return self.send(200, os.startfile(icons.CFG) or {})
            if self.path == "/api/terminal": return self.send(200, open_terminal(a) or {})
            if self.path == "/api/fcmark":  # a clip sent to FilmCraft is marked in the list (so the tool's export can skip it); not an undo step
                with LOCK:
                    p = clip.load(a); p["decisions"].setdefault(b["clip"], {})["in_fc"] = bool(b["value"]); clip.save(a, p); return self.send(200, payload(a))
            if self.path == "/api/recut": return self.send(200, start_recut(a, b["clip"]) or {})
            if self.path == "/api/gentitle": return self.send(200, gen_title(a, b["clip"], b.get("engine", "claude")))
            if self.path == "/api/replan": return self.send(200, replan(a))
            if self.path == "/api/loadplan": return self.send(200, load_plan(a))
            if self.path == "/api/claude": return self.send(200, start_claude(a, bool(b.get("dry")), b.get("ts") if b.get("ts") and Path(b["ts"]).is_file() else None, b.get("fix")))
            if self.path == "/api/saveplan":
                f = Path(b["file"]) if b.get("file") else None
                if f and (f.suffix.lower() != ".json" or not f.is_file()): raise ValueError("That is not a .json file.")
                with LOCK: return self.send(200, save_plan(a, f.read_text(encoding="utf-8-sig") if f else b["text"]))
            if self.path == "/api/settitles":  # only the titles change (dry = just report what would change)
                f = Path(b["file"]) if b.get("file") else None
                if f and (f.suffix.lower() != ".json" or not f.is_file()): raise ValueError("That is not a .json file.")
                import retitle
                with LOCK:
                    ch, warn = retitle.apply_titles(a, json.loads(f.read_text(encoding="utf-8-sig")), write=not b.get("dry"))
                    return self.send(200, {"changes": [{"clip": k, "old": o, "new": n} for k, o, n in ch], "warnings": warn})
            if self.path == "/api/adoptplan":
                with LOCK: return self.send(200, adopt_plan(a))
            if self.path == "/api/resolve": return self.send(200, start_resolve(a) or {})
            with LOCK:
                if self.path == "/api/decide": u = decide(a, b)
                else: return self.send(404, {"error": "not found"})
                self.send(200, {**payload(a), "undone": u} if self.path == "/api/decide" else payload(a))
        except Exception as e: self.send(400, {"error": f"{type(e).__name__}: {e}"})

    def video(self, a, which):
        p = clip.load(a)
        f = Path(p["source"] if which == "orig" else clip.pdir(a) / ".cache" / "proxy.mp4")
        if not f.exists(): return self.send(404, {"error": "no such video"})
        size = f.stat().st_size
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        s = int(m[1]) if m and m[1] else 0
        e = min(int(m[2]), size - 1) if m and m[2] else size - 1
        if m and not m[1] and m[2]: s, e = max(0, size - int(m[2])), size - 1  # suffix range
        if s > e or s >= size:
            self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.end_headers(); return
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", "video/mp4"); self.send_header("Accept-Ranges", "bytes")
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
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8770
    desktop_entry = HERE.parent / "clip-tool" / "desktop.py"
    if desktop_entry.is_file():
        import runpy
        runpy.run_path(str(desktop_entry))["serve"]("edit",port)
        sys.exit(0)
    print(f"clip tool review: http://localhost:{port}/")
    ThreadingHTTPServer.allow_reuse_address = False  # on Windows SO_REUSEADDR lets a second copy share the port
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


# PT_STITCH_V1
