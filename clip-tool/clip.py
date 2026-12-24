#!/usr/bin/env python
"""Clip tool engine. Local only, no API calls.

  python clip.py new      <folder> [--srt F] [--out DIR]   create the project
  python clip.py prepare  <folder>                         transcript for Claude + review proxy
  python clip.py resolve  <folder>                         plan.json -> exact cut points
  python clip.py sheet    <folder>                         write Cut sheet.md
  python clip.py export   <folder> [--clips A,B] [--force] [--no-xml] [--nvenc]
  python clip.py decide   <folder> <clip> <action> [--reason R] [--scope always|this_stream|exception]
  python clip.py proxy    <folder>                         (used by prepare)
  python clip.py transcribe <folder>                       word-level transcript from the audio (used by prepare)

Exports are ALWAYS cut from the original source in project.json; the proxy is for review only.
"""
import argparse, hashlib, json, math, os, re, statistics, subprocess, sys, time, urllib.parse
import screen_edit
import audio_pcm
from speech_level import speech_fades
import detail_switches
import grading
import footage
import footage_motion
import source_views
import opening_hooks
import short_covers
import captions
import motions
import music
from functools import cached_property
from tempfile import TemporaryDirectory
import context_review
from bisect import bisect_left, bisect_right
from functools import lru_cache
from itertools import accumulate
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent))
from pt_shared import editor_instructions
ED = Path(os.environ["CLIP_EDITORIAL"]) if os.environ.get("CLIP_EDITORIAL") else HERE / "editorial"  # the env var lets tests use a copy
APPDATA = Path(os.environ.get("APPDATA", str(HERE))) / "clip-tool"
SR = 16000
WHISPER_MODEL = os.environ.get("CLIP_WHISPER_MODEL") or "distil-large-v3"
WHISPER_DLLS = {}
LIVESTREAMS = Path(os.environ.get("CLIP_LIVESTREAMS") or (Path.home() / "Videos" / "PT Auto Edit" / "Livestreams"))  # where the livestream folders live (for the "Videos" tracker)
OUTPUT_YT = Path(os.environ.get("CLIP_OUTPUT_YT") or (Path.home() / "Videos" / "PT Auto Edit" / "YouTube Clips"))  # exports of YouTube streams, one folder per date
OUTPUT_TT = Path(os.environ.get("CLIP_OUTPUT_TT") or (Path.home() / "Videos" / "PT Auto Edit" / "TikTok Shorts"))  # exports of TikTok streams, one folder per date


def default_dest(folder, mode=None):
    """Where a livestream's exports go. A folder name with "TikTok" -> TikTok Shorts, with "YouTube" -> Youtube Clips (the folder's own name first, then the date
    folder above it). Neither or both -> by shape: vertical video = TikTok Shorts, else Youtube Clips. The subfolder is named like the date folder (Oct 30, Nov 1...)."""
    f = Path(folder); par = f.parent
    top = par.name.lower() in ("livestreams", "done", "") or par == par.parent or str(par).lower() == str(LIVESTREAMS).lower()
    root = None
    for n in [f.name] + ([] if top else [par.name]):
        t, y = "tiktok" in n.lower(), "youtube" in n.lower()
        if t != y: root = OUTPUT_TT if t else OUTPUT_YT; break
    return (root or (OUTPUT_TT if mode == "vertical" else OUTPUT_YT)) / (f.name if top else par.name)

norm = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())
now = lambda: time.strftime("%Y-%m-%d %H:%M:%S")
mt = lambda t: f"{int(t // 60)}:{t % 60:04.1f}"



def run(args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).decode()


# ---------------------------------------------------------------- project file
def pdir(a):
    return Path(a.out) if getattr(a, "out", None) else Path(a.folder) / "Clips"


class Proj(dict):  # the project.json content, remembering which folder it came from (the word transcript lives beside it); saved as a plain dict
    dir = None

    @cached_property
    def cover_darkness(self):
        return short_covers.read_darkness_default(APPDATA)


def load(a):
    f = pdir(a) / "project.json"
    if not f.exists():
        sys.exit(f"No project at {f}. Run: python clip.py new \"{a.folder}\"")
    p = Proj(json.loads(f.read_text(encoding="utf-8"))); p.dir = pdir(a)
    if not p.get("explicit_clip_effects"):
        defaults = p.get("cover_default") or {}
        factory_cover = defaults.get("enabled") is True and set(defaults) <= {"enabled","artwork"}
        for row in p.get("decisions", {}).values():
            if factory_cover and short_covers.exists(row):
                row.setdefault("cover", {}).setdefault("enabled", True)
            if p.get("mode") == "vertical" and not p.get("live_frame") and any(
                    k in row for k in ("cx","cy","cs","csx","csy","title_style","cardsec","cardstart")):
                row.setdefault("card", True)
        if factory_cover:
            defaults["enabled"] = False
        p["explicit_clip_effects"] = True
    if "rotation" not in p:
        try:
            source = p["source"]
            p.update(source_geometry(source, os.stat(source).st_mtime_ns))
        except (OSError, subprocess.CalledProcessError): pass  # the project can be opened with its saved size while the source is offline
    if (p.get("source") and p.get("width") and p.get("height") and p.get("duration")
            and (not p.get("batch") or portrait_fill(p))):
        import portrait_edges
        edge_x,edge_y = portrait_edges.source_borders(p)
        p["pillar_fraction"] = edge_x/p["width"]
        p["letter_fraction"] = 0 if p.get("batch") else edge_y/p["height"]
    for name, decision in p.get("decisions", {}).items():
        if p.get("mode")=="vertical":
            short_covers.recover_title_link(decision,raw_name(p,name),p["resolved"].get(name,{}).get("title"))
        # Older projects used Picture placement on the composed Screen as well.
        if decision.get("source_views") and "view_frame" not in decision:
            decision["view_frame"] = list(frame_of(p,name))
        for row in decision.get("footage", []):
            file = Path(row["file"])
            original = Path(row.get("originalFile", row["file"]))
            legacy = row.get("still") and file.suffix.lower() == ".webp" and not row.get("originalFile")
            rebuild = original != file and not file.is_file()
            if (legacy or rebuild) and original.is_file():
                row.update(footage.insert_media.prepare(original, p.dir/".cache"/"insert-media",
                           (row["width"],row["height"]),row.get("fitMode","fit")))
    migrate_word_indices(p)
    # Rejoin legacy auto-generated fragments before exposing IDs to the editor.
    for name, decision in p.get("decisions",{}).items():
        views=decision.get("source_views",[])
        if len(views)>1 and not decision.get("appearance_locked") and name in p.get("resolved",{}):
            cuts=eff_segs(p,name)
            for kind in ("camera","screen"):
                source_views.compact_views(views,cuts,kind)
    follow_view_edges(p)
    return p


def follow_view_edges(p):
    for name, decision in p.get("decisions",{}).items():
        if decision.get("source_views") and name in p.get("resolved",{}):
            source_views.follow_edges(decision["source_views"], eff_segs(p,name))


def save(a, p):
    follow_view_edges(p)
    d = pdir(a); d.mkdir(parents=True, exist_ok=True)
    # store_file retries the Windows replace while an editor poll has the file open.
    from shot_index import store_file
    store_file(d / "project.json", json.dumps(p, indent=1, ensure_ascii=False).encode("utf-8"))


def tkey(t):
    return norm(re.sub(r"\s+", "", t or ""))


def used_titles(a):
    """Look up titles from other projects for the single-clip title generator."""
    mine, found = str(pdir(a).resolve()).lower(), {}
    reg = APPDATA / "projects.json"
    for e in (json.loads(reg.read_text(encoding="utf-8")) if reg.exists() else []):
        try:
            d = Path(e["out"])
            if str(d.resolve()).lower() == mine or not d.is_dir(): continue
            names, pj = [], d / "project.json"
            p = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else {}
            if p.get("mode") == "landscape": continue
            names += [v.get("title", "") for v in p.get("resolved", {}).values() if isinstance(v, dict)]
            names += [v.get("title", "") or v.get("name", "") for v in p.get("decisions", {}).values() if isinstance(v, dict)]
            pl = d / "plan.json"
            if pl.exists():
                C = json.loads(pl.read_text(encoding="utf-8")); C = C.get("clips", C)
                names += [c.get("title", "") for c in C.values() if isinstance(c, dict)]
            dests = {d} | {Path(h["dest"]) for h in p.get("history", []) if isinstance(h, dict) and h.get("dest")}
            for x in dests:
                t = x / "Shorts titles.txt"
                if t.exists(): names += [re.sub(r"^\d+\.\s*", "", l).strip() for l in t.read_text(encoding="utf-8", errors="replace").splitlines()]
            for n in names:
                if n and n.strip(): found.setdefault(tkey(n), n.strip())
        except Exception: continue
    return sorted(found.values(), key=str.lower)


def probe(path):
    j = json.loads(run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,color_range,color_space,color_primaries,color_transfer:stream_side_data=rotation:format=duration",
                        "-of", "json", str(path)]))
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    au = next((s for s in j["streams"] if s["codec_type"] == "audio"), {})
    n, d = v["r_frame_rate"].split("/")
    rotation = next((int(d["rotation"]) for d in v.get("side_data_list", []) if "rotation" in d), 0)
    w, h = v["width"], v["height"]
    if rotation % 180 == 90: w, h = h, w
    return {"video_color":{k:v[k] for k in ("color_range","color_space","color_primaries","color_transfer") if k in v},"width": w, "height": h, "rotation": rotation, "fps": int(n) / int(d), "codec": v["codec_name"],
            "has_audio":bool(au), "duration": float(j["format"]["duration"]), "sample_rate": int(au.get("sample_rate", 48000)),
            "channels": int(au.get("channels", 2))}


@lru_cache(maxsize=32)
def source_geometry(path, mtime_ns):
    """Display dimensions for projects saved before rotation was recorded."""
    info = probe(path)
    return {k: info[k] for k in ("width", "height", "rotation")}


@lru_cache(maxsize=32)
def source_color(path,mtime_ns):
    return probe(path).get("video_color",{})


def worker_python():
    executable=Path(sys.executable)
    if os.name=="nt" and executable.name.lower()=="pythonw.exe":
        console=executable.with_name("python.exe")
        if console.is_file():return str(console)
    return sys.executable


def probe_len(path): return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]))


def register_project(a):
    APPDATA.mkdir(parents=True, exist_ok=True)
    reg = APPDATA / "projects.json"
    out = str(pdir(a))
    lst = json.loads(reg.read_text()) if reg.exists() else []
    lst = [x for x in lst if x["out"] != out] + [{"folder": str(Path(a.folder)), "out": out, "opened": now()}]
    reg.write_text(json.dumps(lst, indent=1))


def new_cover_defaults():
    return {"explicit_clip_effects":True,"cover_default":{"enabled":False,"artwork":short_covers.read_artwork_default(APPDATA)},
            "headline_fill":short_covers.read_headline_default(APPDATA)}


def cmd_new(a, *, register=True):
    f = Path(a.folder)
    vids = sorted([x for x in f.iterdir() if x.suffix.lower() in (".mp4", ".mov", ".mkv", ".m4v", ".webm") and x.is_file()], key=lambda x: -x.stat().st_size)
    multiple_sources = len(vids)>1
    if getattr(a,"source",None): vids=[Path(a.source)]
    if not vids: sys.exit("No video file in the folder.")
    sync_info = {}
    if vids[0].parent.parent.name == "PT Sync":
        from livestream_sync import metadata
        sync_info = metadata(vids[0])
        if sync_info:
            f = vids[0].parent
            multiple_sources = True
    srts = ([vids[0].with_suffix(".srt")] if vids[0].with_suffix(".srt").is_file() else []) if sync_info else ([Path(a.srt)] if a.srt else sorted(f.glob("*.srt")))
    if not a.srt and vids[0].with_suffix(".srt") in srts:
        srts = [vids[0].with_suffix(".srt")]
    elif not a.srt and export_srt_path(vids[0]).is_file():
        srts = [export_srt_path(vids[0])]
    elif getattr(a,"source",None) and multiple_sources and not a.srt:srts=[]
    if len(srts) > 1: print("Several SRTs found, using", srts[0].name, "(pass --srt to choose).")
    info = probe(vids[0])
    def same_length(m):  # a stray mp3 (a voice sample, music) must not replace the stream's own audio
        try: return abs(probe_len(m) - info["duration"]) < 3
        except Exception: return False
    mp3 = [] if sync_info else [m for m in sorted(f.glob("*.mp3")) if same_length(m)]
    long_clips = getattr(a, "long_clips", False) or info["width"] >= info["height"]
    p = {"source": str(vids[0]), "srt": str(srts[0]) if srts else None, "audio": str(mp3[0]) if mp3 else None,
         **info, **new_cover_defaults(), "mode": "landscape" if long_clips else "vertical", "created": now(),
         "resolved": {}, "decisions": {}, "history": [], "srt_offset": 0.0}
    p["broll"] = False
    if sync_info:
        p["sync_original"] = sync_info["original"]
        p["sync_report"] = sync_info.get("report", {})
    p["desktop_default"] = screen_edit.DEFAULT_BACKGROUND.copy()
    music_default = APPDATA / "music-folder.json"
    if music_default.is_file():
        try: p["music"] = music.collection(json.loads(music_default.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error: print("Music folder unavailable:", error)
    save(a, p)
    if register: register_project(a)
    print(f"{vids[0].name}: {info['width']}x{info['height']} {info['fps']:g}fps {info['codec']} "
          f"{info['duration'] / 60:.1f} min -> {p['mode']} ({'long clips' if p['mode'] == 'landscape' else 'Shorts'})")
    if not p["srt"]: print("WARNING: no SRT found.")
    elif abs(srt_end(p["srt"]) - info["duration"]) > 120: print("WARNING: SRT length differs from the video by over 2 min.")


# ---------------------------------------------------------------- SRT
def ts(t):
    h, m, s, ms = re.split(r"[:,.]", t)
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000


def fts(t):
    t = max(0, t); ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def parse_srt(path):
    cues = []
    for b in re.split(r"\n\s*\n", Path(path).read_text(encoding="utf-8-sig",errors="replace").replace("\r\n", "\n").strip()):
        L = b.split("\n")
        i = next((k for k, l in enumerate(L) if "-->" in l), None)
        if i is None: continue
        try: s, e = (ts(x.strip().split()[0]) for x in L[i].split("-->")[:2])
        except (IndexError,ValueError): continue
        cues.append((s, e, " ".join(L[i + 1:])))
    return cues


def srt_end(path):
    return max(c[1] for c in parse_srt(path))


clean = lambda t: re.sub(r"\[[^\]]*\]", " ", t.replace(">>", " ")).strip()  # speaker marks, sound tags


def srt_words(cues):
    W = []
    for a, e, t in cues:
        ws = clean(t).split()
        for i, w in enumerate(ws):
            W.append((w, a + (e - a) * i / len(ws), a + (e - a) * (i + 1) / len(ws)))
    return W


def find_anchor(W, phrase, hint, last=False, idx=False):
    p = [norm(x) for x in phrase.split() if norm(x)]
    N = [norm(w[0]) for w in W]
    if not p: return None
    boundary = len(p) - 1 if last else 0
    time_column = 2 if last else 1
    hits = (i + boundary for i in range(len(N) - len(p) + 1) if N[i:i + len(p)] == p)
    best = min(hits, key=lambda i: abs(W[i][time_column] - hint), default=None)
    if best is None or abs(W[best][time_column] - hint) > 30: return None
    return best if idx else W[best][time_column]


def srt_for_clip(cues, segs, idx=None, fix=0.0):
    """Cues for one exported clip, re-timed from 0, in clip order. idx[i] = (first, last) SRT word positions of
    segment i (exact at the edges); a nudged segment has (None, None) and falls back to word times."""
    out, off, base, n = [], 0.0, [], 0
    for a, b, t in cues: base.append(n); n += len(clean(t).split())
    idx = idx or [(None, None)] * len(segs)
    for (s, e), (i0, i1) in zip(segs, idx):
        for ci, (a, b, t) in enumerate(cues):
            a, b = a - fix, b - fix
            ws = clean(t).split()
            if not ws: continue
            dt = (b - a) / len(ws)
            keep = ([k for k in range(len(ws)) if s <= a + (k + .5) * dt <= e] if i0 is None
                    else [k for k in range(len(ws)) if i0 <= base[ci] + k <= i1])
            if not keep: continue
            out.append([min(max(a + keep[0] * dt, s), e) - s + off, max(min(a + (keep[-1] + 1) * dt, e), s) - s + off,
                        " ".join(ws[keep[0]:keep[-1] + 1])])
        off += e - s
    out.sort()
    for i, c in enumerate(out):
        if c[1] - c[0] < .3: c[1] = c[0] + .3
        if i + 1 < len(out) and c[1] > out[i + 1][0]: c[1] = out[i + 1][0]
    out = [c for c in out if c[1] - c[0] >= .05]
    if out: out[-1][1] = min(out[-1][1], off)
    return out, off


def write_srt(path, cues):
    Path(path).write_text("\n".join(f"{i}\n{fts(a)} --> {fts(b)}\n{t}\n" for i, (a, b, t) in enumerate(cues, 1)), encoding="utf-8")


# ---------------------------------------------------------------- prepare
NOISE = [r"\bwhat'?s up,? [A-Z]", r"\bwelcome to the chat\b", r"\bgood to see you\b", r"\bthank you for (the|that) follow",
         r"\btype\b.{0,40}\bin the chat\b", r"\bis following\b", r"\bare you following\b", r"\bfive,? four,? three,? two,? one\b",
         r"\banyone in the (chat|audience)\b", r"\bhold on,? hold on\b", r"\bI see \w+ is following\b"]


def condense(cues):
    blocks, cur = [], None
    for a, e, t in cues:
        t = clean(t)
        if cur is None or a - cur[0] >= 12 or a - cur[1] > 4:
            if cur: blocks.append(cur)
            cur = [a, e, t]
        else:
            cur[1] = e; cur[2] += " " + t
    if cur: blocks.append(cur)
    lines, dropped = [], 0
    for a, e, t in blocks:
        keep = []
        for s in re.split(r"(?<=[.?!])\s+", t):
            if any(re.search(r, s, re.I) for r in NOISE): dropped += 1
            else: keep.append(s)
        if keep: lines.append(f"[{int(a // 60)}:{int(a % 60):02d}|{a:.0f}] " + " ".join(keep))
    return lines, dropped


FORMAT = """{ "clips": { "Topic Name": { "why": "one line", "applied": ["P1"],
  "title": "Shorts only: clear, eye-catching title of up to 8 words, unique within this plan",
  "needs_call": ["borderline items"], "segments": [["start phrase (4-8 words, copied exactly)", start_s, "end phrase", end_s]] } },
  "skipped": [{ "what": "...", "reason": "..." }] }"""


def brief_head(p, *, for_chatgpt=False):
    """Read the editorial rules for the selected format."""
    kinds = ("long", "all") if p["mode"] == "landscape" else ("short", "ai_short", "all")
    prefs = json.loads((ED / "preferences.json").read_text(encoding="utf-8"))["preferences"]
    act = [f"- **{x['id']}** ({x['scope']}): {x['text']}" for x in prefs if x["status"] == "active" and x["scope"] in kinds]
    from pt_shared import editor_brain
    principles = editor_instructions.value("planning") + "\n\n" + context_review.saved_editorial_text()+editor_brain.context()
    if p["mode"]=="vertical" and not p.get("batch"):
        import spoken_links
        principles+="\n\n## Spoken link cues for Shorts\n"+spoken_links.RULE
    if for_chatgpt:
        rules_text = [principles, "", "## Active preferences (cite IDs in applied)", *act, ""]
        return [re.sub(r"\bThura\b", "User", line, flags=re.I) for line in rules_text]
    format_label = "long-form topic clips (over 3 min)" if p["mode"] == "landscape" else "Shorts and AI Shorts (about 60 s)"
    return ["# Clip selection brief", f"Project: {Path(p['source']).name} · {p['duration'] / 60:.1f} min · {p['mode'].upper()} → {format_label}", "",
            "## Layer 1: editorial principles", principles, "",
            "## Layer 2: active preferences (cite ids in applied)", *act, ""]


def chatgpt_text(a):
    """Copy-ready editorial rules and a plan example for the User's SRT."""
    p = load(a)
    short = p["mode"] == "vertical"
    format_label = "vertical Shorts" if short else "long-form clips"
    example = {
        "why": "One sentence explaining the choice.",
        "applied": ["P1" if short else "P7"],
        "segments": [["Exact opening words from the SRT", 130.4, "Exact closing words from the SRT", 158.6 if short else 324.8]],
        "needs_call": [],
    }
    directions = []
    output = [
        "## Output",
        "Return only the plan.json object. Replace the example text and times with selections from the SRT.",
        '- List the kept segments in playback order as ["start phrase", start_seconds, "end phrase", end_seconds]. Copy each phrase word for word (4–8 words). Use original livestream seconds from the SRT for every time.',
        '- Put choices that need the User’s review in "needs_call". List skipped topics as {"what": "topic", "reason": "why it was skipped"}.',
    ]
    if short:
        import broll
        files = broll.assets()
        example["title"] = "The Takeaway in Plain Words"
        example["broll"] = [{"file": next(iter(files)), "start": 132.4, "end": 135.4, "anchor": "Exact words where the shot begins"}] if files else []
        output.append('- Give each Short a distinct "title" of up to 8 words. Make it clear, specific and easy to read.')
        directions = ["## Shorts title instructions", editor_instructions.value("title"), "", broll.chatgpt_rules(files), ""]
    format_text = json.dumps({"clips": {"Topic Name": example}, "skipped": []}, indent=2, ensure_ascii=False)
    return "\n".join([
        "# Livestream clip selection",
        f"Use the User’s attached SRT to select {format_label} from this {p['duration'] / 60:.1f}-minute livestream.",
        "",
        *brief_head(p, for_chatgpt=True),
        *directions,
        *output,
        "",
        "```" + "json", format_text, "```",
    ])


def to_sec(x):
    """Seconds from a number, '75', '1:15', '00:01:15,500': ChatGPT does not always give plain numbers."""
    if isinstance(x, (int, float)) and not isinstance(x, bool): return float(x)
    parts = str(x).strip().replace(",", ".").split(":")
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(parts)))


def plan_mode(plan, default):
    clips = plan.get("clips", plan) if isinstance(plan, dict) else None
    if not isinstance(clips, dict) or not clips: return default
    has_titles = any(isinstance(c, dict) and str(c.get("title") or "").strip() for c in clips.values())
    return "vertical" if has_titles else "landscape"


def parse_plan(text, mode):
    """ChatGPT's answer -> (plan, problems, warnings). Takes the first {...} in the text (it may sit in a ``` fence), accepts times as numbers or m:ss, and checks that every clip has
    segments and, for Shorts, a distinct title within the plan. `problems` stop the save; `warnings` are shown."""
    a, b = text.find("{"), text.rfind("}")
    try: obj = json.loads(text[a:b + 1]) if a >= 0 and b > a else None
    except ValueError as e: return None, [f"That is not valid JSON ({e}). Ask ChatGPT to send only the JSON again."], []
    if not isinstance(obj, dict): return None, ["I found no JSON object in that text."], []
    C = obj.get("clips", obj); bad, warn, out, seen = [], [], {}, set()
    if not isinstance(C, dict) or not C: return None, ["The plan has no clips."], []
    mode = plan_mode(obj, mode)
    import broll
    files = broll.assets()
    for name, c in C.items():
        c = c if isinstance(c, dict) else {"segments": c}; segs = []
        segments = c.get("segments")
        if not isinstance(segments, list) or not segments:
            bad.append(f"\"{name}\" has no usable segments.")
            continue
        for k, sg in enumerate(segments, 1):
            try:
                sp, sh, ep, eh = sg; sh, eh = to_sec(sh), to_sec(eh)
                if eh <= sh: bad.append(f"\"{name}\" segment {k}: the end ({eh:g} s) is not after the start ({sh:g} s)."); continue
                segs.append([str(sp).strip(), round(sh, 2), str(ep).strip(), round(eh, 2)])
            except Exception: bad.append(f"\"{name}\" segment {k} is not [start phrase, start seconds, end phrase, end seconds].")
        if not segs: bad.append(f"\"{name}\" has no usable segments.")
        item = {**{k: v for k, v in c.items() if k != "segments"}, "segments": segs}
        if "broll" in c:
            try: item["broll"] = broll.plan_entries(c["broll"], files, mode)
            except ValueError as exc: bad.append(f'"{name}": {exc}')
        if mode == "vertical":
            t = " ".join(str(c.get("title") or "").split())
            if not t: bad.append(f"\"{name}\" has no title (every Short needs one).")
            elif tkey(t) in seen: bad.append(f"The title \"{t}\" is used by two clips in this plan.")
            elif len(t.split()) > 8: warn.append(f"The title \"{t}\" is longer than 8 words.")
            seen.add(tkey(t)); item["title"] = t
        out[name] = item
    return ({"clips": out, "skipped": obj.get("skipped", [])} if not bad else None), bad, warn


def cmd_prepare(a):
    p = load(a)
    if not p.get("srt"):
        ensure_srt(a)
        p = load(a)
    cues = parse_srt(p["srt"])
    lines, dropped = condense(cues)
    md = [*brief_head(p),
          f"## Write `{pdir(a) / 'plan.json'}` in this format", "```", FORMAT, "```", "",
          f"## Transcript ({dropped} livestream-noise sentences already removed; times are `[m:ss|seconds]`)", *lines]
    out = pdir(a) / "for_claude.md"
    out.write_text("\n".join(md), encoding="utf-8")
    print(f"for_claude.md: {len(lines)} blocks, {dropped} noise sentences dropped, ~{len(' '.join(md)) // 4} tokens")
    if not a.no_proxy and not (pdir(a) / ".cache" / "proxy.mp4").exists():
        subprocess.Popen([sys.executable, str(HERE / "clip.py"), "proxy", a.folder] + (["--out", a.out] if a.out else []),
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("Review proxy is building in the background (GPU).")
    if not a.no_proxy and not (pdir(a) / ".cache" / "words.json").exists():  # word-level transcript for the review screen
        subprocess.Popen([sys.executable, str(HERE / "clip.py"), "transcribe", a.folder] + (["--out", a.out] if a.out else []),
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("Word-level transcript is building in the background (CPU, takes a while).")


def cmd_proxy(a):
    p = load(a); out = pdir(a) / ".cache" / "proxy.mp4"; out.parent.mkdir(parents=True, exist_ok=True)
    w = 540 if p["height"] > p["width"] else 960
    g = str(max(1, round(p["fps"])))
    base = ["ffmpeg", "-v", "error", "-y"]
    if getattr(a,"proxy_progress",None):base.extend(["-nostats","-progress",str(a.proxy_progress)])
    tail = ["-vf", f"scale={w}:-2", "-g", g, "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)]
    try:
        subprocess.run(base + ["-hwaccel", "cuda", "-i", p["source"], "-c:v", "h264_nvenc", "-preset", "p4", "-cq", "30"] + tail, check=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except Exception:
        subprocess.run(base + ["-i", p["source"], "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"] + tail, check=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    p = load(a); p["proxy"] = str(out); save(a, p)  # reload: resolve may have saved while the proxy built


class WhisperTranscriber:
    """Read the shared cached English model, with the same model on GPU and CPU."""
    def __init__(self, device="cuda"):
        from faster_whisper.utils import download_model
        from huggingface_hub.errors import LocalEntryNotFoundError
        try:
            self.path = str(Path(WHISPER_MODEL).resolve()) if Path(WHISPER_MODEL).is_dir() else download_model(WHISPER_MODEL, local_files_only=True)
        except LocalEntryNotFoundError as exc:
            raise RuntimeError(f"The cached {WHISPER_MODEL} model is missing. Check the shared Hugging Face cache.") from exc
        self.device, self.model = device, None
        self.fallback = None

    def _words(self, audio, vad, prompt, progress):
        if self.model is None:
            if self.device == "cuda" and os.name == "nt":
                import site
                for base in site.getsitepackages() + [site.getusersitepackages()]:
                    for dll in Path(base).glob("nvidia/*/bin"):
                        if dll.is_dir() and dll not in WHISPER_DLLS:
                            WHISPER_DLLS[dll] = os.add_dll_directory(str(dll))
                            os.environ["PATH"] = str(dll) + os.pathsep + os.environ["PATH"]
            from faster_whisper import WhisperModel
            compute = "int8_float16" if self.device == "cuda" else "int8"
            print(f"Loading {WHISPER_MODEL} on {self.device} ({compute})", flush=True)
            self.model = WhisperModel(self.path, device=self.device, compute_type=compute)
        segments, _ = self.model.transcribe(audio, word_timestamps=True, language="en", vad_filter=vad,
                                            condition_on_previous_text=False, initial_prompt=prompt)
        words = []
        for segment in segments:
            words.extend((word.word, word.start, word.end) for word in segment.words)
            if progress: progress(segment.end)
        return words

    def words(self, audio, *, vad=False, prompt=None, progress=None):
        """Transcribe, and keep the words already produced when the GPU fails.

        A CUDA fault part-way through a one-hour stream used to throw away the
        whole pass and silently start again from zero on the CPU (about eight
        times slower). A retry now resumes at the last finished segment: once
        more on the GPU, because the fault is often transient, then on the CPU.
        `self.fallback` keeps the reason for the status note.
        """
        reached, done = 0.0, []
        def watch(end, base):
            nonlocal reached
            reached = base + end
            if progress: progress(reached)
        for attempt in range(3):
            start = int(reached * SR) if attempt else 0
            base = start / SR
            try:
                found = self._words(audio[start:], vad, prompt, lambda end, b=base: watch(end, b))
            except (RuntimeError, OSError, ValueError) as exc:
                if attempt == 2 or self.device != "cuda": raise
                self.fallback = f"{type(exc).__name__}: {exc}"
                if attempt == 0:
                    print(f"GPU transcription failed ({exc}); retrying from {base / 60:.1f} min", flush=True)
                    self.model = None
                else:
                    print(f"GPU transcription failed ({exc}); continuing with {WHISPER_MODEL} on CPU", flush=True)
                    self.device, self.model = "cpu", None
                continue
            done.extend((word, first + base, last + base) for word, first, last in found)
            return done


def ensure_srt(a, *, matching_only=False):
    p = load(a)
    if p.get("srt"): return
    source = Path(p["source"])
    target = source.with_suffix(".srt")
    supplied = ([target] if target.is_file() else []) if matching_only else sorted(source.parent.glob("*.srt"))
    if supplied:
        target = target if target.exists() else supplied[0]
    else:
        cmd_transcribe(a)
        rows = words_of(load(a)) or []
        cues, block = [], []
        for word,start,end in rows:
            if block and (start-block[-1][2]>.6 or len(block)>=10):
                cues.append((block[0][1],block[-1][2]," ".join(w[0] for w in block)))
                block = []
            block.append((word,start,end))
            if re.search(r"[.!?]$",word):
                cues.append((block[0][1],end," ".join(w[0] for w in block)))
                block = []
        if block: cues.append((block[0][1],block[-1][2]," ".join(w[0] for w in block)))
        if not cues: raise ValueError("Whisper found no speech in the recording.")
        with NamedTemporaryFile(dir=source.parent,delete=False) as tmp: staged = Path(tmp.name)
        try:
            write_srt(staged,cues)
            try:
                if os.name == "nt": os.rename(staged,target)
                else: os.link(staged,target)
            except FileExistsError: pass
        finally: staged.unlink(missing_ok=True)
    p = load(a)
    p["srt"] = str(target)
    save(a,p)


def cmd_transcribe(a):
    """Whole-stream word timings from the audio (no SRT): .cache/words.json = [[word, start, end], ...]. Slow on CPU, runs in the background."""
    out = pdir(a) / ".cache" / "words.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # Advisory lock released automatically if the worker exits during transcription.
    with (out.parent/"transcribe.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            if not lock.tell(): lock.write(b"0"); lock.flush()
            lock.seek(0)
            while True:
                try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1); break
                except OSError: time.sleep(.5)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX)
        if not out.exists(): _transcribe(a,out)


def _transcribe(a,out):
    p = load(a); au = Audio(a, p)
    started = time.time()
    transcriber = WhisperTranscriber()
    words = transcriber.words(
        au.np.array(au.A), vad=True,
        prompt=editor_instructions.value("vocabulary"),
        progress=getattr(a,"word_progress",None) or (lambda end: print(f"{end / 60:.1f} / {p['duration'] / 60:.1f} min", flush=True)))
    # Keep the device and any GPU fault beside the transcript: a silent CPU
    # rerun is eight times slower and there is no other record of it.
    (out.parent/"transcribe.json").write_text(json.dumps(dict(
        device=str(transcriber.device), model=WHISPER_MODEL,
        seconds=round(time.time()-started, 1), fallback=transcriber.fallback), default=str))
    rows = [[word.strip(), round(start, 2), round(end, 2)] for word, start, end in words]
    if not rows: raise ValueError("Whisper found no speech in the recording.")
    rows, _, _ = join_number_fragments(rows)
    temp = NamedTemporaryFile(mode="w", dir=out.parent, encoding="utf-8", delete=False)
    try:
        with temp: json.dump(rows, temp)
        os.replace(temp.name, out)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(f"words.json: {len(rows)} words")


# ---------------------------------------------------------------- resolve
def detect_silence(input_args, noise, minimum):
    """Run FFmpeg on the first audio track and read its source-time silence intervals."""
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *input_args, "-map", "0:a:0",
                           "-af", f"silencedetect=noise={noise}dB:d={minimum}", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode:
        raise ValueError("FFmpeg could not scan the audio. Check that the source video has a readable audio track.")
    sil, start = [], None
    for kind, value in re.findall(r"silence_(start|end):\s*(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)", proc.stderr, re.I):
        if kind == "start": start = float(value)
        elif start is not None:
            sil.append((start, float(value)))
            start = None
    return sil


def quiet_pauses(p):
    """Cache one conservative scan of the original footage for both trim buttons."""
    source = Path(p["source"])
    st = source.stat()
    noise, minimum = -42, 1.35
    key = [str(source.resolve()), st.st_size, st.st_mtime_ns, noise, minimum]
    cache = p.dir / ".cache" / "quiet-pauses.json"
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data["key"] == key: return data["ranges"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    pauses = detect_silence(["-i", str(source)], noise, minimum)
    current = source.stat()
    if (current.st_size, current.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
        raise ValueError("The source video changed while scanning. Try again.")
    cache.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(mode="w", dir=cache.parent, encoding="utf-8", delete=False)
    try:
        with temp: json.dump({"key": key, "ranges": pauses}, temp)
        os.replace(temp.name, cache)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return pauses


def pause_cuts(p, pauses):
    """Keep a natural beat in each quiet interval and protect timed words when available."""
    words = words_of(p) or []
    timed = sorted((s, e) for word, s, e in words if word.strip() and e > s)
    starts = [s for s, _ in timed]
    ends = list(accumulate((e for _, e in timed), max))
    offset = p.get("srt_offset", 0)
    cues = parse_srt(p["srt"]) if p.get("srt") and Path(p["srt"]).is_file() else []
    endings = [(word, e) for word, _, e in words] + [(text, e - offset) for _, e, text in cues]
    cue_spans = [(s - offset, e - offset) for s, e, text in cues if clean(text)] if not timed else []
    sentence_end = re.compile(r"""(?:[!?]|(?<!\.)\.)["'”’)\]]*$""")
    sentence_ends = sorted(end for text, end in endings if sentence_end.search(clean(text)))
    cuts = []
    for start, end in pauses:
        finished = bisect_left(sentence_ends, start - .35) < bisect_right(sentence_ends, start + .18)
        tail, lead = (.4, .35) if finished else (.55, .45)
        a, b = round(start + tail, 2), round(end - lead, 2)
        i = bisect_left(starts, b)
        if b - a < .25 or (i and ends[i - 1] > a): continue
        if any(start - .08 <= s < b and a < e <= end + .08 for s, e in cue_spans): continue
        cuts.append((start, end, a, b))
    return cuts


class Audio:
    def __init__(s, a, p, *, timed_words=None):
        s.timed_words = timed_words
        c = pdir(a) / ".cache"; c.mkdir(parents=True, exist_ok=True)
        s.dir, s.p = c, p
        f = audio_pcm.ensure(getattr(a, "audio_cache_dir", c), p, SR)
        import numpy as np
        s.np, s.A = np, np.memmap(f, dtype="float32", mode="r")
        sf = c / "silence.json"
        if not sf.exists():
            sil = detect_silence(["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(f)], -32, .12)
            sf.write_text(json.dumps(sil))
        s.sil = json.loads(sf.read_text())
        model_key = WHISPER_MODEL if re.fullmatch(r"[\w.-]+",WHISPER_MODEL) else hashlib.sha256(WHISPER_MODEL.encode()).hexdigest()[:16]
        s.model, s.cache_f = None, c / f"windows-{model_key}.json"
        s.cache = json.loads(s.cache_f.read_text()) if s.cache_f.exists() else {}

    def words(s, t0, t1):
        if s.timed_words is not None:
            words = s.timed_words
            left = bisect_left(words, t0, key=lambda w: w[1])
            right = bisect_right(words, t1, key=lambda w: w[1])
            return words[max(0, left-1):right]
        key = f"{t0:.1f}-{t1:.1f}"
        if key not in s.cache:
            if s.model is None:
                s.model = WhisperTranscriber()
            a, b = max(0, t0), min(len(s.A) / SR, t1)
            words = s.model.words(s.np.array(s.A[int(a * SR):int(b * SR)]))
            s.cache[key] = [[word, start + a, end + a] for word, start, end in words]
            s.cache_f.write_text(json.dumps(s.cache))
        return s.cache[key]


def pick(ws, toks, est, end):
    n, best = len(toks), None
    for i in range(len(ws) - n + 1):
        if sum(norm(ws[i + k][0]) == toks[k] for k in range(n)) >= max(2, n - 1):
            t = ws[i + n - 1][2] if end else ws[i][1]
            if best is None or abs(t - est) < abs(best[1] - est): best = (i + (n - 1 if end else 0), t)
    return best[0] if best else None


def resolve_point(au, phrase, est, end):
    """-> (time, info dict). Falls back to the SRT estimate and says so."""
    toks = [norm(w) for w in phrase.split() if norm(w)]
    # Decode enough context for the full phrase and the neighboring words.
    ws = au.words(est - 8, est + 8)
    spoken = [norm(word) for word, _, _ in ws]
    matches = [i for i in range(len(ws) - len(toks) + 1)
               if toks and spoken[i:i + len(toks)] == toks]
    if len(matches) != 1:
        reason = "ambiguous spoken phrase" if matches else "no full spoken phrase match"
        return est, {"flag": reason + ", used SRT estimate for review"}
    i = matches[0] + (len(toks) - 1 if end else 0)
    info = {}
    if end:
        from speech_ending import ending
        if i + 1 == len(ws):
            t = ws[i][2]
            info["flag"] = "ending has no following word in the audio window to confirm the break"
        else:
            t, issue = ending(au, SR, ws[i][2], ws[i+1][1])
            if issue: info["flag"] = issue
        info["last"] = "".join(w[0] for w in ws[max(0, i - 7):i + 1]).strip()
    else:
        prev = ws[i - 1][2] if i else ws[i][1] - 1
        gap = ws[i][1] - prev
        t = ws[i][1] - min(.12, max(0, gap / 2))
        if i == 0:
            t = ws[i][1]
            info["flag"] = "opening lacks preceding audio words for verification"
        info.update(gap=round(gap, 2), prev2=" ".join(w[0].strip() for w in ws[max(0, i - 2):i]), tight=gap < .2,
                    first="".join(w[0] for w in ws[i:i + 8]).strip())
    return round(t, 2), info


def resolve_broll(cards, audio, duration):
    """Align each optional spoken cue to the audio near its SRT estimate."""
    for card in cards:
        start, anchor = card["start"], card["anchor"]
        if not anchor or start >= duration or not any(norm(word) for word in anchor.split()):
            continue
        words = audio.words(start - 4.5, start + 4.5)
        match = find_anchor(words, anchor, start)
        if match is None:
            tokens = [norm(word) for word in anchor.split() if norm(word)][:4]
            if len(tokens) == 4:
                i = pick(words, tokens, start, False)
                if i is not None: match = words[i][1]
        if match is not None:
            card["end"] = round(match + card["end"] - start, 2)
            card["start"] = round(match, 2)
    return cards


def cmd_resolve(a):
    p = load(a)
    plan = getattr(a,"review_plan",None) or json.loads((pdir(a) / "plan.json").read_text(encoding="utf-8-sig"))
    import broll
    only = getattr(a, "only", None)  # --only "clip": find the cut points of that one clip again and leave the others (and your edits to them) alone
    plan_only = getattr(a, "plan_only", False)
    if not only and (not p["resolved"] or getattr(a,"review_plan",None)): p["mode"] = getattr(a,"review_mode",None) or plan_mode(plan, p["mode"])
    clips = {name: c if isinstance(c, dict) else {"segments": c} for name, c in plan.get("clips", plan).items() if not only or name == only}
    files = broll.assets()
    for name, c in clips.items():
        if "broll" not in c: continue
        try: c["broll"] = broll.plan_entries(c["broll"], files, p["mode"])
        except ValueError as exc: raise ValueError(f'"{name}": {exc}') from None
    print("Preparing recording audio and silence map…", flush=True)
    import live_editorial
    W = srt_words(parse_srt(p["srt"]))
    cached_words = words_of(p)
    direct_words = [(" " + word.strip(), start, end) for word, start, end in (cached_words or W)] if plan_only or (getattr(a,"review_plan",None) and cached_words) else None
    au = getattr(a, "shared_audio", None) or (Audio(a, p, timed_words=direct_words) if direct_words is not None else Audio(a, p))
    aligned_words = getattr(au,"timed_words",None) or cached_words
    res, offs = {}, []
    reviewer_error = ""
    for number, (name, c) in enumerate(clips.items(), 1):
        label = f"Clip {number}/{len(clips)}: {name}"
        segs = []
        for index, (sp, sh, ep, eh) in enumerate(c["segments"], 1):
            print(f"{label} — aligning audio for segment {index}/{len(c['segments'])}", flush=True)
            es, ee = find_anchor(W, sp, sh), find_anchor(W, ep, eh, True)
            flags = [f"anchor not found: '{x}'" for x, v in ((sp, es), (ep, ee)) if v is None]
            es = sh if es is None else es; ee = eh if ee is None else ee
            i0, i1 = find_anchor(W, sp, sh, idx=True), find_anchor(W, ep, eh, True, idx=True)
            if getattr(a,"review_plan",None) and W and (i0 is None or i1 is None):
                if i0 is None: i0 = min(len(W)-1,bisect_right(W,sh,key=lambda w:w[2]))
                if i1 is None: i1 = max(0,bisect_left(W,eh,key=lambda w:w[1])-1)
                if i0 <= i1:
                    sp = " ".join(w[0] for w in W[i0:min(i1+1,i0+5)])
                    ep = " ".join(w[0] for w in W[max(i0,i1-4):i1+1])
                    flags = []
            s, si = resolve_point(au, sp, es, False)
            e, ei = resolve_point(au, ep, ee, True)
            flags += [i["flag"] for i in (si, ei) if "flag" in i]
            if si.get("tight"): flags.append(f"tight start (gap {si['gap']}s after '{si['prev2']}')")
            if "flag" not in si: offs.append(es - s)
            segs.append({"s": s, "e": e, "first": si.get("first", sp), "last": ei.get("last", ep), "flags": flags, "i0": i0, "i1": i1})
        def align(left, right):
            print(f"{label} — checking repaired boundaries against audio", flush=True)
            opening = " ".join(w[0] for w in W[left:min(left + 6, right + 1)])
            closing = " ".join(w[0] for w in W[max(left, right - 5):right + 1])
            start, si = resolve_point(au, opening, W[left][1], False)
            end, ei = resolve_point(au, closing, W[right][2], True)
            flags = [info["flag"] for info in (si, ei) if "flag" in info]
            if si.get("tight"): flags.append("tight start")
            return dict(s=start, e=end, i0=left, i1=right, first=opening, last=closing, flags=flags)

        def review_with_status(payload):
            nonlocal reviewer_error
            if reviewer_error:
                raise ValueError(reviewer_error)
            print(f"{label} — waiting for the AI reviewer", flush=True)
            try:
                live_editorial.alternatives(payload,W,au,aligned_words)
                if isinstance(c.get("evidence"),dict):
                    payload["planned_evidence"] = {k:v for k,v in c["evidence"].items() if k in ("opening","payoff") and isinstance(v,str)}
                return getattr(a, "context_reviewer", context_review.ask)(payload)
            except subprocess.TimeoutExpired as exc:
                reviewer_error = "AI review timed out. Use Cut the clip to open the plan timestamps."
                raise ValueError(reviewer_error) from exc
            except (OSError, ValueError) as exc:
                if not isinstance(exc, json.JSONDecodeError):
                    reviewer_error = str(exc)
                raise
        if plan_only:
            holds = []
            for segment, (_, hint_start, _, hint_end) in zip(segs, c["segments"]):
                if not 0 <= segment["s"] < segment["e"] <= p["duration"]:
                    start, end = max(0, hint_start), min(p["duration"], hint_end)
                    if end <= start:
                        raise ValueError(f"{name}: a plan segment has no footage inside the recording.")
                    segment.update(s=start, e=end, i0=None, i1=None)
                    segment["flags"].append("Used the plan timestamps because aligned boundaries were invalid")
        else:
            segs, holds = context_review.review(W, segs, p["mode"], p["duration"], c.get("needs_call", []), align, review_with_status, minimum_short=getattr(a,"minimum_short",0), on_candidate=getattr(a,"on_candidate",None))
        total = sum(x["e"] - x["s"] for x in segs)
        fl = list(c.get("needs_call", []) if plan_only else holds)
        if p["mode"] == "landscape" and total <= 180: fl.append(f"under 3 min ({total:.0f}s)")
        if p["mode"] == "vertical" and total >= 60: fl.append(f"over 60 s ({total:.0f}s)")
        cuts = [[x["s"], x["e"]] for x in segs]
        res[name] = {"kind": c.get("kind", ""), "why": c.get("why", ""), "applied": c.get("applied", []),
                     "checked_cuts": [] if holds or plan_only else cuts, "needs_call": holds, "title": c.get("title", ""), "icon": c.get("icon", ""), "segments": segs, "flags": fl, "total": round(total, 1)}
        if plan_only:
            res[name]["plan_cuts"] = [list(span) for span in eff_segs({"resolved": res, "decisions": {}}, name)]
        if "broll" in c: res[name]["broll"] = resolve_broll(c["broll"], au, p["duration"])
        elif "visual_spots" in c and not p.get("live_frame") and p["mode"]=="vertical":
            ranges = [(seg["s"],seg["e"]) for seg in segs]
            res[name]["broll"] = [] if c.get("demo") else live_editorial.place_broll(
                c["visual_spots"],aligned_words or [],ranges,files,broll.descriptions(),0)

        print(f"{name}: {total:.1f}s" + (f"  FLAGS {fl}" if fl else "") + "".join(f"\n   ! {f}" for x in segs for f in x["flags"]))
    if not getattr(a,"review_output",None) and p["mode"]=="vertical":
        import spoken_links
        filtered={"skipped":list(plan.get("skipped",[]))}
        for message in spoken_links.protect(p,res,p["mode"],filtered):print(message,flush=True)
        plan["skipped"]=filtered["skipped"]
        if only and only not in res and only in p["resolved"]:
            old=p["resolved"][only]
            res[only]={**old,"segments":[],"total":0,"checked_cuts":[],"needs_call":["Entire Short was inside a spoken link section."]}
    if only:
        p = load(a)  # reload: the slow part is over, and the screen may have saved edits meanwhile
        p["resolved"].update(res); p["resolved_at"] = now(); d = p["decisions"].get(only, {}); d.pop("nudge", None); d.pop("removed", None)  # back to the plan's cut points
        d.pop("broll_plan_edits", None)
        save(a, p); return cmd_sheet(a)
    p["resolved"], p["skipped"], p["resolved_at"] = res, plan.get("skipped", []), now()
    if len(offs) > 5:  # how far the SRT is from the audio: apply a shift only when it is consistent
        m, sd = statistics.median(offs), statistics.pstdev(offs)
        p["srt_offset"] = round(m, 2) if abs(m) > .3 and sd < .35 else 0.0
        print(f"SRT vs audio: median {m:+.2f}s, spread {sd:.2f}s -> shift {p['srt_offset']}")
    if getattr(a,"review_output",None):
        a.review_output.write_text(json.dumps(res,ensure_ascii=False),encoding="utf-8")
        return
    save(a, p)
    cmd_sheet(a)  # the cut sheet is ready as soon as the cuts are


# ---------------------------------------------------------------- decisions
def raw_name(p, c):
    """What a clip is called. A Short is called by its catchy title (yours, else Claude's), so the card, the video and the list always agree; other clips by your rename, else the plan's name."""
    d = p["decisions"].get(c, {})
    return (d.get("title") or p["resolved"].get(c, {}).get("title") or d.get("name") or c) if p["mode"] == "vertical" else d.get("name") or p["resolved"].get(c,{}).get("output_name") or c


def safe_name(n): return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", re.sub(r"\s+", " ", n))).strip(" .")[:120] or "clip"  # what Windows allows in a file name


def eff_name(p, clip): return safe_name(raw_name(p, clip))  # the file name; the card shows raw_name


def flow(p, clip):
    """The kept pieces in play order as (index, start, end). A piece that starts inside the one before it (they overlap) is joined on: it begins where the previous one ended, so that stretch is never played twice; a piece wholly inside the previous one is dropped."""
    exact = p["resolved"][clip].get("plan_exact", False)
    digits = 6 if p["decisions"].get(clip,{}).get("frame_link_cut") else 3 if exact else 2
    d = p["decisions"].get(clip, {}); out = []; ps = None  # ps = where the previous piece started before any trimming
    for i, x in enumerate(p["resolved"][clip]["segments"]):
        if i in d.get("removed", []): continue
        n = d.get("nudge", {}).get(str(i), {}); s, e = round(x["s"] + n.get("ds", 0), digits), round(x["e"] + n.get("de", 0), digits); s0 = s
        if not exact and out and ps <= s < out[-1][2]:
            if e <= out[-1][2]: continue
            s = out[-1][2]
        out.append((i, s, e)); ps = s0
    return out


def eff_segs(p, clip): return [(s, e) for _, s, e in flow(p, clip)]


def approval_stale(decision, cuts):
    return decision.get("approved") is True and cuts != decision.get("approved_cuts")



def eff_idx(p, clip):
    d = p["decisions"].get(clip, {}); R = p["resolved"][clip]["segments"]; out = []
    for i, s, e in flow(p, clip):
        x = R[i]; out.append((None, None) if str(i) in d.get("nudge", {}) or x.get("i0") is None or x.get("i1") is None or round(x["s"], 2) != s else (x["i0"], x["i1"]))
    return out


def log_decision(a, p, clip, action, **kw):
    r = p["resolved"].get(clip, {})
    row = {"time": now(), "project": Path(p["source"]).name, "clip": clip, "kind": r.get("kind"), "action": action,
           "why": r.get("why"), "applied": r.get("applied"), "flags": r.get("flags"), "length": r.get("total"), **kw}
    ED.mkdir(exist_ok=True)
    row["brain_mode"]="Shorts" if p.get("mode")=="vertical" else "Long clips"
    row["brain_project"]=hashlib.sha256(str(p.get("source","")).encode()).hexdigest()[:16]
    with open(ED / "decisions.jsonl", "a", encoding="utf-8") as f: f.write(json.dumps(row, ensure_ascii=False) + "\n")
    p["decisions"].setdefault(clip, {}).setdefault("log", []).append(row)


def cmd_decide(a):
    p = load(a)
    d = p["decisions"].setdefault(a.clip, {})
    if a.action in ("include", "approve"): d["include"] = True
    elif a.action in ("exclude", "reject"): d["include"] = False
    elif a.action == "rename": d["name"] = a.value
    if a.action == "approve": d["approved_cuts"] = eff_segs(p, a.clip)
    log_decision(a, p, a.clip, a.action, reason=a.reason, scope=a.scope, value=a.value)
    save(a, p); print("logged", a.action, a.clip)


# ---------------------------------------------------------------- xml (FCP7 xmeml v4, confirmed importing in Premiere)
def build_xml(a, p, out, xd=None, only=None):
    xd = xd or out  # videos are referenced in `out`; the two XML files are written to `xd`; `only` = names of exported videos that may go into "Cut clips" (None = every one that exists)
    fps = round(p["fps"]); rate = f"<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>"
    source_size, SRATE = (p["width"], p["height"]), p["sample_rate"]
    url = lambda x: "file://localhost/" + urllib.parse.quote(str(x).replace("\\", "/")).replace("%3A", "%3a")
    fr = lambda s: round(s * fps)

    def fdef(fid, path, frames, size=source_size):
        w, h = size
        return (f'<file id="{fid}"><name>{escape(Path(path).name)}</name><pathurl>{url(path)}</pathurl>{rate}<duration>{frames}</duration>'
                f'<media><video><samplecharacteristics>{rate}<width>{w}</width><height>{h}</height><anamorphicflag>FALSE</anamorphicflag><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></video>'
                f'<audio><samplecharacteristics><depth>16</depth><samplerate>{SRATE}</samplerate></samplecharacteristics><channelcount>2</channelcount></audio></media></file>')

    def trio(sid, i, name, fid, fd, total, start, fi, fo, label=""):
        lab = f"<labels><label2>{label}</label2></labels>" if label else ""
        res = []
        for kind, cid, tr in (("v", f"v-{sid}-{i}", None), ("a", f"a1-{sid}-{i}", 1), ("a", f"a2-{sid}-{i}", 2)):
            links = "".join(f'<link><linkclipref>{c}</linkclipref><mediatype>{m}</mediatype><trackindex>{ti}</trackindex><clipindex>{i}</clipindex></link>'
                            for c, m, ti in ((f"v-{sid}-{i}", "video", 1), (f"a1-{sid}-{i}", "audio", 1), (f"a2-{sid}-{i}", "audio", 2)))
            st = "" if tr is None else f'<sourcetrack><mediatype>audio</mediatype><trackindex>{tr}</trackindex></sourcetrack>'
            res.append(f'<clipitem id="{cid}"><name>{escape(name)}</name><enabled>TRUE</enabled><duration>{total}</duration>{rate}'
                       f'<start>{start}</start><end>{start + fo - fi}</end><in>{fi}</in><out>{fo}</out>{lab}'
                       f'{fd if kind == "v" else chr(60) + "file id=" + chr(34) + fid + chr(34) + "/>"}{st}{links}</clipitem>')
        return res

    def seq(sid, name, total, v, a1, a2, mk="", v2="", *, size=source_size):
        w, h = size
        return (f'<sequence id="{sid}"><name>{escape(name)}</name><duration>{total}</duration>{rate}'
                f'<timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>'
                f'<media><video><format><samplecharacteristics>{rate}<width>{w}</width><height>{h}</height><anamorphicflag>FALSE</anamorphicflag><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>'
                f'<track>{v}</track>{"<track>" + v2 + "</track>" if v2 else ""}</video><audio><track>{a1}</track><track>{a2}</track></audio></media>{mk}</sequence>')

    wrap = lambda s: '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">' + s + "</xmeml>"
    names = [c for c in p["resolved"] if p["decisions"].get(c, {}).get("include", True)]
    seqs, spans = [], []
    for n, c in enumerate(names, 1):
        f = out / f"{eff_name(p, c)}.mp4"
        segs = eff_segs(p, c)
        spans += [(fr(s), fr(e), n, eff_name(p, c), i) for i, (s, e) in enumerate(segs, 1)]
        if not f.exists() or (only is not None and eff_name(p, c) not in only): continue
        info = probe(f)
        frames, size = fr(info["duration"]), (info["width"], info["height"])
        v, a1, a2 = trio(f"c{n}", 1, eff_name(p, c), f"file-c{n}", fdef(f"file-c{n}", f, frames, size), frames, 0, 0, frames)
        t, mk = 0, ""
        for i, (s, e) in enumerate(segs, 1):
            if i > 1: mk += f'<marker><comment>source {mt(s)}-{mt(e)}</comment><name>Join {i - 1}-{i}</name><in>{t}</in><out>-1</out></marker>'
            t += fr(e - s)
        seqs.append(seq(f"c{n}", eff_name(p, c), frames, v, a1, a2, mk, size=size))
    if seqs: (xd / "Cut clips.xml").write_text(wrap("".join(seqs)), encoding="utf-8")
    total = fr(p["duration"]); cuts = sorted({0, total} | {x for s in spans for x in s[:2]})
    LABELS = ["Forest", "Cerulean", "Mango", "Violet"]; v, a1, a2 = [], [], []
    fd = fdef("file-src", p["source"], total)
    for k, (x, y) in enumerate(zip(cuts, cuts[1:]), 1):
        hit = [s for s in spans if s[0] <= x and y <= s[1]]
        nm = " + ".join(f"KEPT · {h[3]} #{h[4]}" for h in hit) if hit else "REMOVED"
        t = trio("src", k, nm, "file-src", fd if k == 1 else '<file id="file-src"/>', total, x, x, y, LABELS[hit[0][2] % 4] if hit else "")
        v.append(t[0]); a1.append(t[1]); a2.append(t[2])
    (xd / "Original livestream with cuts.xml").write_text(
        wrap(seq("src", "Original livestream with cuts", total, "".join(v), "".join(a1), "".join(a2))), encoding="utf-8")


def read_premiere_xml(text, source):
    """The cuts in a Premiere "Final Cut Pro XML" export, as clips of the original livestream: [{"name", "segs": [(start, end)], "cutview": bool}], times in seconds of the source file.
    Only video pieces that use the livestream file count. In a sequence made by "Original livestream with cuts" the pieces called "KEPT · <clip> #n" are grouped by clip (REMOVED ones are
    ignored); any other sequence is one clip, named like the sequence."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text); want = Path(source).name.lower()
    fname, ffps = {}, {}
    rate = lambda el: (lambda r: None if r is None or not r.findtext("timebase") else float(r.findtext("timebase")) * (1000 / 1001 if (r.findtext("ntsc") or "").upper() == "TRUE" else 1))(el.find("rate"))
    for f in root.iter("file"):
        u = f.findtext("pathurl"); nm = (urllib.parse.unquote(u).replace("\\", "/").rsplit("/", 1)[-1] if u else f.findtext("name") or "").lower()
        if f.get("id") and nm: fname[f.get("id")] = nm; ffps[f.get("id")] = rate(f) or ffps.get(f.get("id"))
    nested = {id(s) for ci in root.iter("clipitem") for s in ci.iter("sequence")}  # a sequence nested in another is listed on its own anyway
    groups = {}
    for sq in root.iter("sequence"):
        if id(sq) in nested: continue
        sname, sfps = (sq.findtext("name") or "Sequence").strip(), rate(sq) or 30.0; best = []
        for tr in sq.findall("media/video/track"):
            items = []
            for ci in tr.findall("clipitem"):
                f = ci.find("file"); fid = f.get("id") if f is not None else None
                if fid is None or fname.get(fid) != want or (ci.findtext("enabled") or "TRUE").upper() == "FALSE": continue
                try: st, en, i, o = (int(float(ci.findtext(k))) for k in ("start", "end", "in", "out"))
                except (TypeError, ValueError): continue
                cf = rate(ci) or ffps.get(fid) or sfps
                if st < 0 or i < 0 or o <= i: continue  # inside a transition / not a real cut
                if en >= 0 and abs((en - st) / sfps - (o - i) / cf) > .1: continue  # a speed change: the times would not be the livestream's
                items.append((st / sfps, (en if en >= 0 else st + (o - i)) / sfps, i / cf, o / cf, (ci.findtext("name") or "").strip()))
            if len(items) > len(best): best = items
        best.sort()
        cutview = any(x[4].startswith("KEPT · ") or x[4] == "REMOVED" for x in best)
        for ts, te, s, e, nm in best:
            for who in (re.findall(r"KEPT · (.+?) #\d+", nm) if cutview else [sname]):
                g = groups.setdefault(who, {"segs": [], "cutview": cutview, "tend": None})
                if g["segs"] and g["tend"] is not None and abs(ts - g["tend"]) < .05 and abs(s - g["segs"][-1][1]) < .05: g["segs"][-1] = (g["segs"][-1][0], round(e, 2))  # a split with nothing moved is one piece
                else: g["segs"].append((round(s, 2), round(e, 2)))
                g["tend"] = te
    return [{"name": n, "segs": g["segs"], "cutview": g["cutview"]} for n, g in groups.items() if g["cutview"] or n != "Original livestream with cuts"]


def export_xml(a, dest):
    """Writes the Premiere XML for the cuts as they are now, without rendering anything. "Original livestream with cuts" is always complete; "Cut clips" only holds videos already
    in `dest` that still match the current cuts and adjustments (a video rendered before you changed the clip would show the old version)."""
    p = load(a); out = Path(dest); names = [c for c in p["resolved"] if p["decisions"].get(c, {}).get("include", True)]
    if not names: raise ValueError("no clips ticked")
    fresh, stale = set(), []
    for c in names:
        n = eff_name(p, c); last = next((x for h in reversed(p["history"]) for x in h["clips"] if x["name"] == n), None)
        if (out / f"{n}.mp4").exists() and last and last["key"] == clip_key(p, c, last["enc"]): fresh.add(n)
        elif (out / f"{n}.mp4").exists(): stale.append(n)
    xd = out / "XML"; xd.mkdir(parents=True, exist_ok=True)
    build_xml(a, p, out, xd, fresh)  # an older "Cut clips.xml" is left alone when no video matches
    return {"dir": str(xd), "cut_clips": bool(fresh), "clips": len(names), "videos": len(fresh), "stale": stale}


# ---------------------------------------------------------------- export
def card_title(p, c):  # what the title card says (the same text the video file is named after, without the characters Windows does not allow)
    return raw_name(p, c)


def card_icon(p, c, override=None):
    """Use only an explicitly selected title icon, including for older projects."""
    icon = p["decisions"].get(c, {}).get("icon") if override is None else override
    icon = (icon or "").strip()
    return icon if icon.casefold() not in ("", "none", "auto") else None


def card_opts(p, c):  # icon size (fraction of the frame width), and how far it is moved sideways / up-down (fractions of the frame)
    return cdef(p, c, "isize", .28), cdef(p, c, "ix", 0.0), cdef(p, c, "iy", 0.0), cdef(p, c, "isx", 1.0), cdef(p, c, "isy", 1.0)


def write_titles(p, out):
    """Shorts need no SRT; they need the list of titles (the clip names) to paste into the post or the title card."""
    names = [" ".join(card_title(p, c).split()) for c in p["resolved"] if p["decisions"].get(c, {}).get("include", True)]  # one line each, even when the card has two
    (out / "Shorts titles.txt").write_text("\n".join(f"{i}. {n}" for i, n in enumerate(names, 1)) + "\n", encoding="utf-8")


def cover_enabled(p,c):
    row=p["decisions"].get(c,{})
    return (p["mode"]=="vertical" and (p.get("batch") or short_covers.exists(row))
            and row.get("cover",{}).get("enabled",p.get("cover_default",{}).get("enabled",False)))


def one_second_cover(p, c):
    row = p["decisions"].get(c, {})
    if p["mode"] != "vertical" or not row.get("cover", {}).get(
            "at_one_second", p.get("cover_default", {}).get("at_one_second", False)):
        return False
    return ((bool(p.get("batch")) or short_covers.exists(row))
            and sum(end-start for start,end in eff_segs(p,c)) > 1)


def cover_plan(p,c,override=None,*,prepare=False):
    prepare=prepare and bool(p.get("batch"))  # Livestream auto-picking is an explicit gallery action.
    cuts=eff_segs(p,c)
    title=card_title(p,c)
    values={**p.get("cover_default",{}),**p["decisions"].get(c,{}).get("cover",{}),**(override or {})}
    if values.get("snapshot"):
        plan=short_covers.plan(p,c,cuts,title,desktop_size(p),values)
        manifest=p.dir/"cover-snapshots"/(plan["cfg"]["snapshot"]+".json")
        if not manifest.is_file():raise ValueError("The saved cover is missing from this project’s cover-snapshots folder.")
        snapshot=json.loads(manifest.read_text(encoding="utf8"))
        plan.update(snapshot["geometry"])
        plan["saved_sheet"]=snapshot["sheet"]
        return plan
    if cuts and getattr(p,"dir",None) and p.get("source") and Path(p["source"]).is_file():
        import smart_cover
        path=smart_cover.cache_path(p,c,cuts)
        if not values.get("capture") and not values.get("manual_frame") and not values.get("frame"):
            values["frame"]=0.0
        if not values.get("manual_icons") and (values.get("auto_icons") or all(values.get(k,"inherit") in ("inherit","none") for k in short_covers.ICON_SLOTS)):
            icon_path=path.with_suffix(".icons.json")
            if prepare:
                from shot_index import store_file
                picks=smart_cover.auto_icons(p,c,title)
                store_file(icon_path,json.dumps(picks).encode())
            if icon_path.is_file():
                values.update(icon="inherit",icon2="none",icon3="none",auto_icons=True)
                values.update(json.loads(icon_path.read_text()))
    return short_covers.plan(p,c,cuts,title,desktop_size(p),values)


def title_style(p,c):
    return cdef(p,c,"title_style","gold")


def burn(p, c):
    return p["mode"] == "vertical" and p["decisions"].get(c, {}).get("card", False)


def cdef(p, c, k, t, dflt="card_default"):
    """One title card (or picture frame) setting: the clip's own value, else the stream's default (the "Make default" button, stored under `dflt`), else the template value t."""
    v = p["decisions"].get(c, {}).get(k)
    if v is None: v = (p.get(dflt) or {}).get(k)
    return t if v is None else v


def frame_of(p, c):
    """Whole-picture offsets as fractions of the frame, and scale around the center."""
    base = tuple(cdef(p,c,k,t,"frame_default") for k,t in (("fx",0.),("fy",0.),("fs",1.)))
    axes = tuple(cdef(p,c,k,1.,"frame_default") for k in ("fsx","fsy"))
    return base if axes == (1.,1.) else base + axes


def frame_graph(p, c, src, size=None, *, transparent=False, placement=None, prefix="f"):
    """ffmpeg filter (text to append, label of the result) that scales the picture and lays it on a black frame of the original size, like the preview does. Nothing to do when the picture is as recorded."""
    values = placement if placement is not None else frame_of(p,c)
    fx, fy, fs = values[:3]
    sx, sy = values[3:] or (1,1)
    if (fx,fy,fs*sx,fs*sy)==(0.,0.,1.,1.): return "",src
    vw, vh = size or (p["width"], p["height"]); w, h = max(2,round(vw*fs*sx)//2*2), max(2,round(vh*fs*sy)//2*2)
    x, y = round((vw - w) / 2 + fx * vw), round((vh - h) / 2 + fy * vh)
    color,fmt = ("black@0.0","rgba") if transparent else ("black","yuv420p")
    overlay = ":format=auto" if transparent else ""
    return (f";color=c={color}:s={vw}x{vh}:r={p['fps']:.6f},format={fmt}[{prefix}b];[{src}]scale={w}:{h}:flags=lanczos,setsar=1[{prefix}p];[{prefix}b][{prefix}p]overlay=x={x}:y={y}:shortest=1{overlay},format={fmt}[{prefix}r]"), prefix+"r"


def select_picture(screen, main, main_ranges, duration):
    """Switch full pictures on the edited clock, before adding the independent camera."""
    switch = "streamselect@screen_timing"
    commands = []
    for start,end in main_ranges:
        if start > .000001:
            commands.append(f"{start:.6f} {switch} map 1")
        if end < duration-.000001:
            commands.append(f"{end:.6f} {switch} map 0")
    initial = int(main_ranges[0][0] < .000001)
    return (f";[{screen}]sendcmd=c='{';'.join(commands)}'[picture_clock]"
            f";[picture_clock][{main}]{switch}=inputs=2:map={initial}[timed_picture]"), "timed_picture"


def output_fit(p, target):
    if not target:
        return "null"
    w,h=target
    fill = fill_source(p)
    fit = "increase" if fill else "decrease"
    box = f"crop={w}:{h}" if fill else f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
    return f"{portrait_crop(p)}scale={w}:{h}:force_original_aspect_ratio={fit}:force_divisible_by=2,{box},setsar=1"



def finish_picture(p, c, label, size, segs, inputs, project, desktop, *, screen=False):
    """Apply placement, effects and the canvas desktop in this picture's own coordinates."""
    d=p["decisions"].get(c,{})
    tag="screenpic" if screen else "mainpic"
    framed=desktop["mode"] != "off"
    transparent=screen and framed
    filters=""
    grades=d.get("layer_grades",{})
    def asset(path):
        idx=inputs.count("-i")
        inputs.extend(["-i",str(path)])
        return f"{idx}:v"
    for i,call in enumerate(screen_edit.timed_regions(d.get("screen_callouts",[]),segs)):
        art=asset(screen_edit.callout_art(call,size,project/".cache"/"callouts"))
        grade=grading.chain(grades.get("callout/"+call["id"],{}),APPDATA/"color-cache")
        filters,art=grading.transparent_layer(filters,art,grade,f"{tag}_graded{i}")
        dest=f"{tag}_call{i}"
        fmt=":format=auto" if transparent else ""
        filters+=f";[{label}][{art}]overlay=0:0{fmt}:enable='gte(t,{call['start']})*lt(t,{call['end']})'[{dest}]"
        label=dest
    placement=d.get("view_frame") if screen else None
    frame,label=frame_graph(p,c,label,size,transparent=transparent,placement=placement,prefix=tag)
    zoom,label=screen_edit.zoom_graph(label,d.get("screen_zooms",[]),segs,p["fps"] or 30,prefix=tag)
    filters+=frame+zoom
    if framed:
        target=desktop_size(p)
        x,y,w,h=screen_edit.geometry(size,target,desktop)
        ow,oh=target
        plate=asset(screen_edit.cached_matte(desktop,size,target,project/"backgrounds",background_only=screen))
        filters,plate=grading.transparent_layer(filters,plate,grading.chain(grades.get("desktop",{}),APPDATA/"color-cache"),tag+"_wall")
        filters+=f";[{label}]scale={w}:{h}:flags=lanczos,setsar=1"
        if screen:
            filters+=(f",format=rgba,pad={ow}:{oh}:{x}:{y}:color=black@0,split[{tag}_clock][{tag}_front]"
                      f";[{tag}_clock][{plate}]overlay=0:0[{tag}_bg];[{tag}_bg][{tag}_front]overlay=0:0[{tag}_desk]")
        else:
            filters+=f",pad={ow}:{oh}:{x}:{y}[{tag}_base];[{tag}_base][{plate}]overlay=0:0:eof_action=repeat[{tag}_desk]"
        label,size=tag+"_desk",target
    return filters,label,size


def card_move(p, c):  # where the whole card sits: moved from the template position, as fractions of the frame width / height
    return cdef(p, c, "cx", 0.0), cdef(p, c, "cy", 0.0)


def card_scale(p, c): return cdef(p, c, "cs", 1.0)  # size of the whole card, kept at its top centre


def blurs(p, c):  # blur boxes hiding private details: [{x, y, w, h, s}], all as fractions of the frame (x, y = top left), s = strength 1-100
    return p["decisions"].get(c, {}).get("blurs") or []


def blur_windows(p,c,box):
    """Output-time intervals used by the privacy mask. None covers the entire clip."""
    if box.get("t0") is None:return None
    precise=box.get("precise") or box.get("timed")
    windows=[]
    offset=0
    for idx,s,e in flow(p,c):
        a,b=max(s,box["t0"]),min(e,box["t1"])
        if precise:
            if b>a and (not box.get("scope") or p["resolved"][c]["segments"][idx].get("link_scope")==box["scope"]):
                windows.append((offset+a-s,offset+b-s))
        elif b-a>.1:
            windows.append((max(0.,offset-.08),offset+e-s+.08))
        offset+=e-s
    return windows


def blur_graph(p, c, src="v0", *, space="source", size=None):
    """ffmpeg filters that apply the masks belonging to one coordinate space on `src`. Returns (filter text to append, label of the result).
    A box with t0/t1 (source seconds of the segment it was made for) is only blurred while that part plays; without them, the whole clip.
    Strength s is a gaussian sigma of s/100 * 4% of the frame height; feather f (0-100) fades the edge over up to half the box's short side. The preview uses the same rules."""
    vw, vh = size or (p["width"], p["height"]); g, cur = "", src
    segs = eff_segs(p, c)
    for index,b in enumerate(blurs(p, c)):
        if b.get("space","source") != space: continue
        n=f"{space}{index}"
        en = ""
        win=blur_windows(p,c,b)
        if win is not None:
            if not win:continue
            if b.get("precise") or b.get("timed"):
                en = ":enable='" + "+".join(f"gte(t,{x:.6f})*lt(t,{z:.6f})" for x,z in win) + "'"
            else:
                en = ":enable='" + "+".join(f"between(t,{x:.3f},{z:.3f})" for x,z in win) + "'"
        x, y = int(round(b["x"] * vw)) // 2 * 2, int(round(b["y"] * vh)) // 2 * 2
        w, h = max(2, min(int(round(b["w"] * vw)), vw - x) // 2 * 2), max(2, min(int(round(b["h"] * vh)), vh - y) // 2 * 2)
        if b.get("motion"):
            import link_motion
            scopes=[p["resolved"][c]["segments"][i].get("link_scope") for i,_,_ in flow(p,c)]
            points=link_motion.output_points(b,segs,scopes)
            if points:
                x=link_motion.position_expr(points,1,b["x"],vw-w,b["w"],vw)
                y=link_motion.position_expr(points,2,b["y"],vh-h,b["h"],vh)
        sg, fe = max(1.0, b["s"] / 100 * .04 * vh), (b.get("f") or 0) / 100 * min(w, h) / 2
        # the soft edge is a mask drawn ONCE (one frame, then repeated): a per-pixel filter on every frame made exports run at a third of real time
        if fe >= 1:
            mask = (f";color=c=white:s={w}x{h}:r=30,format=gray,trim=end_frame=1,geq=lum='255*min(1,min(X+.5,W-X-.5)/{fe:.2f})*min(1,min(Y+.5,H-Y-.5)/{fe:.2f})',loop=loop=100000:size=1:start=0,setpts=N/30/TB[mk{n}]"
                    f";[kk{n}][mk{n}]alphamerge[bk{n}]")
            g += f";[{cur}]split[bb{n}][bc{n}];[bc{n}]crop={w}:{h}:{x}:{y},gblur=sigma={sg:.1f}:steps=2{en},format=yuv420p[kk{n}]{mask};[bb{n}][bk{n}]overlay={x}:{y}:shortest=1{en}[bl{n}]"
        else:
            g += f";[{cur}]split[bb{n}][bc{n}];[bc{n}]crop={w}:{h}:{x}:{y},gblur=sigma={sg:.1f}:steps=2{en}[bk{n}];[bb{n}][bk{n}]overlay={x}:{y}{en}[bl{n}]"
        cur = f"bl{n}"
    return g, cur


def vol(p, c):
    """Linear voice gain. Old projects have unity project gain."""
    relative = p["decisions"].get(c, {}).get("vol")
    return float(p.get("main_volume", 1.0)) * (1.0 if relative is None else float(relative))



WORDS = {}  # Cached transcript and old-to-new word indexes for the last project.
NUMBER_PREFIX = re.compile(r"[+-]?[$€£]?[0-9]{1,3}(?:,[0-9]{3})*")
NUMBER_TAIL = re.compile(r"(?:,[0-9]{3})+(?:\.[0-9]+)?[.!?,;:%)]?")


def join_number_fragments(words):
    """Join Whisper tokens such as '10' and ',000' while keeping their full time range."""
    rows, index_map, joined = [], [], {}
    for i, (text, start, end) in enumerate(words):
        fragment = text.strip()
        if (rows and NUMBER_TAIL.fullmatch(fragment) and NUMBER_PREFIX.fullmatch(rows[-1][0])
                and start - rows[-1][2] <= .18):
            index = len(rows) - 1
            joined.setdefault(index, [(i - 1, words[i - 1][0])]).append((i, fragment))
            previous = rows[-1]
            rows[-1] = [previous[0] + fragment, previous[1], max(end, previous[2])]
        else:
            index = len(rows)
            rows.append([text, start, end])
        index_map.append(index)
    return rows, index_map, joined


def word_snapshot(p):
    """Return the transcript revision and the normalized data read for that revision."""
    d = getattr(p, "dir", None)
    if not d:
        return None
    f = d / ".cache" / "words.json"
    try:
        stat = f.stat()
        key = (str(f), stat.st_mtime_ns, stat.st_size)
        cached = WORDS.get(key)
        if cached is None:
            cached = join_number_fragments(json.loads(f.read_text(encoding="utf-8")))
            WORDS.clear()
            WORDS[key] = cached
    except (OSError, ValueError, TypeError, IndexError, AttributeError):
        return None
    return key, cached


def read_words(p):
    snapshot = word_snapshot(p)
    return snapshot[1] if snapshot is not None else None


def words_of(p):
    transcript = read_words(p)
    return transcript[0] if transcript is not None else None


def migrate_word_indices(p):
    """Carry old caption edits and animation bindings over when transcript tokens merge."""
    if p.get("word_index_version") == 2:
        return
    transcript = read_words(p)
    if not transcript or not transcript[2]:
        return
    _, index_map, joined = transcript
    edits = p.get("caption_edits", {})
    if edits:
        updated = {str(index_map[int(i)]): text for i, text in edits.items() if 0 <= int(i) < len(index_map)}
        for index, parts in joined.items():
            if any(str(i) in edits for i, _ in parts):
                first, *tail = [edits.get(str(i), text).strip() for i, text in parts]
                updated[str(index)] = first + "".join(text if text.startswith(",") else " " + text for text in tail)
        p["caption_edits"] = updated
    for decision in p.get("decisions", {}).values():
        for motion in decision.get("motions", []):
            if "wordIds" in motion:
                motion["wordIds"] = list(dict.fromkeys(index_map[i] for i in motion["wordIds"] if 0 <= i < len(index_map)))
    p["word_index_version"] = 2


BROLLS = {}  # Last filename-match plan, keyed by transcript revision, clip decisions and available assets.


def clip_time(p, c, src, *, near=None, snap=False):
    """Second of the Short at a second of the source video, or None when that moment is cut out."""
    return motions.edited_at(eff_segs(p,c),src,near=near,snap=snap)


def clip_source_at(segs, elapsed):
    """Map elapsed playback time back to the kept source segment, including a cut boundary."""
    for s, e in segs:
        length = round(e - s, 2)
        if elapsed < length: return round(s + elapsed, 2)
        elapsed = round(elapsed - length, 2)
    return segs[-1][1]


def keyword_broll(p, c):
    """Legacy filename matching, with one use of each asset across the included clips."""
    global BROLLS
    import broll
    inc = [x for x, r in p["resolved"].items() if broll_matches_names(r) and p["decisions"].get(x, {}).get("include", True)]
    skip = p.get("broll_skip", {})
    snapshot = word_snapshot(p)
    if snapshot is None: return []
    revision, (words, _, _) = snapshot
    if not words: return []
    k = json.dumps([revision, inc, [eff_segs(p, x) for x in inc],
                    [(f, os.path.getmtime(f)) for f in broll.assets().values()],
                    broll.ALIASES.exists() and os.path.getmtime(broll.ALIASES), skip, p["source"]])
    plan = BROLLS.get(k)
    if plan is None:
        used, plan = set(), {}
        for x in inc:
            plan[x] = broll.find(p, x, words, used, skip.get(x, []))
            used.update(y["file"] for y in plan[x])
        BROLLS = {k: plan}
    if c in plan: return plan[c]
    used = {y["file"] for v in plan.values() for y in v}
    return broll.find(p, c, words, used, skip.get(c, []))


def broll_card(p, c, file, start, duration, minimum, *, near=None, source_start=0., repeat=False):
    """Map source time to playback time and allow the shot to span cuts in the clip."""
    import broll
    at = clip_time(p, c, start, near=near)
    if at is None: return None
    available = sum(e - s for s, e in eff_segs(p, c)) - at[0]
    if not repeat:
        available = min(available, broll.seconds(file) - source_start)
    dur = round(min(duration, available), 2)
    if dur >= minimum:
        return {"source_start": source_start, "t": round(at[0], 2), "src": start, "dur": dur, "file": file, "name": Path(file).stem}


def broll_matches_names(resolved):
    return "broll" not in resolved or resolved.get("broll_match_names", False)


def manual_broll(p, c):
    import broll
    manual = []
    for i, m in enumerate(p.get("broll_add", {}).get(c, [])):
        if not broll.media_file(m["file"]): continue
        card = broll_card(p, c, m["file"], m["src"], m["dur"], .01, near=m.get("t"), source_start=m.get("source_start",0), repeat=True)
        if card: manual.append({**card, "manual": True, "manual_id": i, "key": f"manual:{m.get('id', f'legacy-{i}')}"})
    return manual


def broll_enabled(p,c):
    return p["decisions"].get(c,{}).get("broll_enabled",p.get("broll",False))


def broll_of(p, c, *, include_hidden=False):
    """Return the same B-roll placement list for Shorts preview, timeline and FFmpeg export."""
    if p["mode"] != "vertical" or (not include_hidden and not broll_enabled(p,c)): return []
    import broll
    files = broll.assets()
    groups = broll.variant_groups(files)
    resolved = p["resolved"][c]
    planned = []
    edits = p["decisions"].get(c, {}).get("broll_plan_edits", {})
    for i, entry in enumerate(resolved.get("broll", [])):
        times = edits.get(str(i), entry)
        group = groups.get(broll.family(entry["file"]), [])
        file = files.get(entry["file"]) if p.get("live_frame") or "why" in entry else broll.pick_variant(p, c, (files[name] for name in group))
        if not times or not file: continue
        card = broll_card(p, c, file, times["start"], times["end"] - times["start"], .01, near=times.get("t"),
                          source_start=times.get("source_start",entry.get("source_start",0)), repeat=bool(times.get("repeat")))
        if card and "why" in entry and not times.get("repeat"):
            ranges = eff_segs(p,c)
            part = next((i for i,(a,b) in enumerate(ranges) if a<=card["src"]<b),None)
            hook = opening_hook(p,c)
            if part is None or card["t"] < max(1.5,hook["duration"] if hook else 0): continue
            limit = ranges[part][1] - card["src"] - (1.5 if part == len(ranges)-1 else 0)
            card["dur"] = min(card["dur"],round(limit,2))
            if card["dur"] < 2: continue
        if card: planned.append({**card, "plan_id": i, "anchor": entry["anchor"]})
    matching = keyword_broll(p, c) if broll_matches_names(resolved) else []
    keep, seen = [], set()
    for x in sorted(manual_broll(p, c), key=lambda x: x["t"]) + sorted(planned, key=lambda x: x["t"]) + matching:
        key = x.get("key") or f"auto:{broll.family(x['file'])}"
        if key in seen or any(x["t"] < round(o["t"] + o["dur"], 2) and o["t"] < round(x["t"] + x["dur"], 2) for o in keep): continue
        shot={**x, "key":key, "position":broll_pos(p,c,key)}
        background=p["decisions"].get(c,{}).get("broll_backgrounds",{}).get(key)
        if background:shot["desktop"]=background
        keep.append(shot)
        seen.add(key)
    return sorted(keep, key=lambda x: x["t"])


LUTS = Path(os.environ.get("CLIP_LUTS", str(Path.home() / "Pictures" / "PT Auto Edit" / "LUTs")))  # .cube colour looks to pick from


def broll_pos(p, c=None, key=None):
    """Use a shot's saved placement, with the project's legacy placement as its default."""
    positions = p.get("decisions", {}).get(c, {}).get("broll_positions", {})
    b = positions.get(key) or p.get("broll_pos") or {}
    base=(b.get("x",0.),b.get("y",0.),b.get("scale",b.get("w",.82)/.82))
    axes=(b.get("stretchX",1),b.get("stretchY",1))
    return base if axes==(1,1) else base+axes


def lut_raw(p, c):  # the look of one clip: its own (d["lut"], {} = no look) or else the default of the stream (p["lut"])
    d = p["decisions"].get(c, {})
    return d["lut"] if "lut" in d else p.get("lut")


def clip_grade(p,c):
    decision = p["decisions"].get(c,{})
    if "grade" in decision:
        return decision["grade"]
    return lut_raw(p,c) if lut_of(p,c) else {}


def lut_of(p, c):  # (file, strength 0-1) of the colour look put over a clip, or None
    L = lut_raw(p, c)
    return (L["file"], max(0.0, min(1.0, float(L.get("mix", 1.0))))) if L and L.get("file") and Path(L["file"]).is_file() and L.get("mix", 1.0) > 0 else None


def lut_graph(p, c, src):
    """ffmpeg filter (text to append, label of the result) that applies the colour look to the picture; a strength below 100% blends it with the original. Nothing to do without a look."""
    L = lut_of(p, c)
    if not L: return "", src
    f, mix = L; f = f.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    if mix >= .995: return f";[{src}]lut3d=file='{f}'[vl]", "vl"
    return f";[{src}]split[lo][ls];[ls]lut3d=file='{f}'[lg];[lg][lo]blend=all_mode=normal:all_opacity={mix:.3f}[vl]", "vl"


BROLL_SFX = HERE / "sfx" / "UI sfx 03.mp3"  # the sound where a B-roll card appears, mixed in the same way
BROLL_SFX_GAIN = 0.25  # (this file is a little louder than pop.mp3, so a little lower)


def opening_hook(p, c):
    return None


def intro_zoom(p, c):
    return p["decisions"].get(c, {}).get("intro_zoom", False)


def clip_key(p, c, enc):  # same key = same cut from the same file made the same way (enc = True/False for GPU/CPU encode, "copy" for no re-encode): nothing to redo
    p = detail_switches.render_project(p, [c])
    d = p["decisions"].get(c, {}); card = [card_title(p, c), card_icon(p, c) or "none", card_opts(p, c), card_move(p, c), card_scale(p, c), d.get("cardsec") or 0, title_style(p,c), "normalized-icon-v3"] if burn(p, c) else None  # a changed title, icon or position means a new burn
    if card:
        extra=[cdef(p,c,"csx",1),cdef(p,c,"csy",1),d.get("cardstart",0)]
        if extra!=[1,1,0]: card.append(extra)
        if d.get("title_gaps"):card.append(d["title_gaps"])
    brs = broll_of(p, c)
    framing = broll_pos(p)
    bkey = ["broll-fullscreen", [(x["t"], x["dur"], x.get("source_start",0), x["file"], os.path.getmtime(x["file"])) for x in brs], framing,
            BROLL_SFX_GAIN, BROLL_SFX.exists() and os.path.getmtime(BROLL_SFX)]
    if any(x.get("desktop") for x in brs): bkey.append([x.get("desktop") for x in brs])
    if any(x["position"] != framing for x in brs): bkey.append([x["position"] for x in brs])
    k = [eff_segs(p, c), p["source"], os.path.getsize(p["source"]), os.stat(p["source"]).st_mtime_ns, enc] + ([card] if card else []) + ([["vol", vol(p, c)]] if vol(p, c) != 1 else []) + ([["blur", blurs(p, c)]] if blurs(p, c) else []) + ([["frame", frame_of(p, c)]] if frame_of(p, c) != (0.0, 0.0, 1.0) else []) + ([bkey] if brs else []) + ([["lut", lut_of(p, c), os.path.getmtime(lut_of(p, c)[0])]] if lut_of(p, c) else [])  # unchanged clips keep their old key
    if d.get("link_covers"):
        scopes = [p["resolved"][c]["segments"][i].get("link_scope") for i,_,_ in flow(p,c)]
        k.append(["visible-link-covers-v1",d["link_covers"],scopes])
    if any(b.get("precise") for b in blurs(p,c)):
        k.append(["timed-privacy-v1",[p["resolved"][c]["segments"][i].get("link_scope") for i,_,_ in flow(p,c)]])
    if blurs(p,c) and cover_enabled(p,c): k.append("privacy-over-cover-v1")
    if d.get("shared_fx"): k.append(["editor-effects",d["shared_fx"]])
    if d.get("level_speech"): k.append("level-speech-v1")
    k.append(["recording-canvas-v1",desktop_size(p),fill_source(p),portrait_crop(p)])
    timed_cover = one_second_cover(p,c)
    if timed_cover:
        k.append("cover-at-one-second-v1")
    if cover_enabled(p,c) or timed_cover:
        plan=cover_plan(p,c)
        icon=card_icon(p,c)
        icon_stamp=Path(icon).stat().st_mtime_ns if icon and Path(icon).is_file() else 0
        render_settings=plan["cfg"].copy()
        render_settings.pop("at_one_second",None)
        render_settings.pop("text_source",None)  # Editing metadata does not change the pixels.
        if render_settings["artwork"]==short_covers.ARTWORK_DEFAULT:
            render_settings.pop("artwork")  # Keep existing exports valid at neutral placement.
        cover_version=short_covers.TITLE_LAYOUT_VERSION
        k.append([cover_version,render_settings,plan["layout"],plan["views"],card_title(p,c),icon,icon_stamp,desktop_size(p)])
    desktop = screen_edit.style(p,c)
    if desktop["mode"] != "off": k.append(["desktop-v1", desktop, desktop_size(p)])
    if "grade" in d or d.get("layer_grades") or any("grade" in v for v in d.get("source_views",[])):
        recipes = [clip_grade(p,c), *d.get("layer_grades",{}).values(),
                   *(v["grade"] for v in d.get("source_views",[]) if "grade" in v)]
        k.append(["grades-v2",d.get("layer_grades",{}),[grading.signature(g) for g in recipes]])
    if d.get("screen_callouts"): k.append(["screen-callouts-v1",d["screen_callouts"]])
    if d.get("source_views"):
        version="source-views-stacked-v5" if source_views.overlapping_tracks(d["source_views"]) else "source-views-timed-v4"
        k.append([version,d["source_views"],desktop_size(p)])
    if d.get("source_views") and "view_frame" in d: k.append(["view_frame",d["view_frame"]])
    if d.get("hidden_tracks"): k.append(["track-visibility-v1",sorted(d["hidden_tracks"])])
    if footage.valid_track_order(d.get("track_order")): k.append(["track-order-v1",d["track_order"]])
    if d.get("footage"): k.append(["footage-v1",footage.signature(d["footage"])])
    if d.get("screen_zooms"): k.append(["screen-zooms-v1", d["screen_zooms"]])
    hook = opening_hook(p,c)
    if hook: k.append(["opening-v1",hook])
    if intro_zoom(p,c): k.append(["composition-zoom", .8, .1, 1])
    track = music.signature(p,c)
    if track: k.append(track)
    style = captions.style(p,c)
    if style["enabled"]: k.extend([captions.RENDER_VERSION, style, caption_rows(p,c,hook=hook)])
    if d.get("motions"):
        k.append(motions.export_signature(clip_motions(p, c)))
    target = long_export_size(p)
    if p.get("live_frame"): k.append(["livestream-review", p["live_frame"], target])
    if p.get("source_master"): k.append(["source-master-v1",target])
    if target == (1080, 1920): k.append(["output_size", target])
    return hashlib.md5(json.dumps(k, sort_keys=True).encode()).hexdigest()[:12]


def output_canvas(p, portrait):
    if p.get("batch") and not portrait and not p.get("canvas_orientation"): return tuple(max(2,2*round(p[k]/2)) for k in ("width","height"))
    if not p.get("source_master"):
        return (1080,1920) if portrait else (1920,1080)
    # Keep the original long edge while preserving the editor's output aspect ratio.
    edge = max(2,2*round(max(p["width"],p["height"])/2))
    short = max(2,2*round(edge*9/32))
    return (short,edge) if portrait else (edge,short)


def portrait_fill(p):
    return p.get("height",0) > p.get("width",0)


def fill_source(p):
    return not p.get("batch") or portrait_fill(p) or p.get("live_frame")=="center"


def portrait_crop(p):
    x=round(p["width"]*p.get("pillar_fraction",0))
    y=round(p["height"]*p.get("letter_fraction",0))
    return f"crop=iw-{2*x}:ih-{2*y}:{x}:{y}," if x or y else ""


def long_export_size(p):
    # Canvas orientation is independent of the plan's clip duration rules.
    if p.get("canvas_orientation") in ("portrait","landscape"):
        return output_canvas(p,p["canvas_orientation"]=="portrait")
    portrait = portrait_fill(p) or (p.get("live_frame")=="center" and p["mode"]=="vertical")
    return output_canvas(p,portrait)


def desktop_size(p):
    return long_export_size(p)


def clip_motions(p, c):
    if not p["decisions"].get(c, {}).get("motions"):
        return []
    return motions.resolve(p, c, eff_segs(p, c), words_of(p))


def motion_caption_windows(placements):
    return [window for item in placements if not item.get("error") for window in item.get("caption_windows", [])]


def caption_rows(p,c,placements=None,*,hook=None):
    words = words_of(p)
    if not words: raise ValueError("Generate the word transcript before exporting captions.")
    placements = clip_motions(p,c) if placements is None else placements
    windows = [] if p["decisions"].get(c, {}).get("detail_switches", {}).get("motions") is False else motion_caption_windows(placements)
    segments = eff_segs(p,c)
    d=p["decisions"].get(c,{})
    windows.extend(d.get("captions_gaps",[]))
    if "caption_span" in d:
        start,end=d["caption_span"]
        windows.extend([(0,start),(end,sum(b-a for a,b in segments))])
    if hook and hook["hide_captions"]:
        windows.append((0, hook["duration"]))
    return captions.groups(words,segments,captions.style(p,c),p.get("caption_edits",{}),windows)


def title_canvas(p):
    width,height = desktop_size(p)
    return (1920,1080) if width>height else (1080,1920)


def title_inset(p, c):
    # A PNG cannot draw at negative coordinates. Move the drawing down inside
    # the texture and subtract that displacement after scaling the overlay.
    if not card_icon(p,c):
        return 0
    scale = card_scale(p,c) * cdef(p,c,"csy",1)
    return round(title_canvas(p)[1] * min(.5, max(0, card_move(p,c)[1] / scale)))


def title_icon_opts(p, c, overrides=None):
    # The entire PNG is transformed later. Keep icon size in canvas units.
    opts = card_opts(p,c)
    if overrides:
        opts = tuple(float(overrides.get(key, value)) for key,value in
                     zip(("size","dx","dy","isx","isy"),opts))
    size,dx,dy,sx,sy = opts
    scale = card_scale(p,c)
    return size,dx,dy,sx/(scale*cdef(p,c,"csx",1)),sy/(scale*cdef(p,c,"csy",1))


def render_title_card(p, c, path):
    import titlecard
    return titlecard.save(path, card_title(p,c), card_icon(p,c), *title_icon_opts(p,c), style=title_style(p,c), canvas=title_canvas(p), inset=title_inset(p,c))


def export_srt_path(video):
    return video.parent / "SRT" / video.with_suffix(".srt").name


def standalone_cover_project(p,c):
    """Render the optional PNG even when this Short has no opening cover."""
    if cover_enabled(p,c):return p
    standalone=Proj(p)
    standalone.dir=p.dir
    d=p["decisions"].get(c,{})
    standalone["decisions"]={**p["decisions"],c:{**d,"cover":{**d.get("cover",{}),"enabled":True}}}
    return standalone


def save_export_cover(a,p,c,video,poster,cover):
    if (p["mode"] != "vertical" or not p.get("export_cover",False)
            or not (p.get("batch") or short_covers.exists(p["decisions"].get(c,{})))):
        return {}
    poster.parent.mkdir(exist_ok=True)
    row=p["decisions"].get(c,{})
    privacy=bool(blurs(p,c) or row.get("link_covers"))
    if privacy and cover and cover["cfg"].get("snapshot") and row.get("generated_cover_snapshot")==cover["cfg"]["snapshot"]:
        # A generated PNG uses the chosen clear exposure. A mask on a different
        # frame (including the opening) still takes effect in the moving video.
        import smart_cover
        at=clip_time(p,c,cover["cfg"]["source_time"],near=cover["frame"])
        if at and any(a<=at[0]<b for a,b in smart_cover.clear_ranges(p,c)):
            privacy=False
    if cover and (not cover.get("saved_sheet") or privacy):
        short_covers.save_poster(video,poster,0)
    else:
        # Save the approved artwork directly for a locked cover or a standalone PNG.
        import shutil
        import still_frame
        standalone=standalone_cover_project(p,c)
        cover=cover_plan(standalone,c,prepare=True)
        with TemporaryDirectory(dir=poster.parent) as tmp:
            staged=Path(tmp)/"cover.png"
            if privacy:
                # A frozen exposure can predate a blur or link mask. Frame zero
                # of a video with the opening disabled is not the chosen cover.
                still_frame.masked_poster(a,standalone,c,cover,staged)
            else:
                shutil.copyfile(still_frame.cover_picture(a,standalone,c,cover),staged)
            os.replace(staged,poster)
    return {"cover_file":str(poster),"cover_frame":cover["frame"],**({"cover_source_time":cover["cfg"]["source_time"]} if cover["cfg"].get("capture") else {})}


def wants_srt(p):
    return p.get("export_srt_by_mode",{}).get(p["mode"],p.get("export_srt",p["mode"]=="landscape"))


def subtitle_cues(p,c,segs,cues):
    style=captions.style(p,c)
    words=words_of(p)
    if words and (not cues or style["enabled"] and not (p.get("live_frame") and p.get("supplied_srt"))):
        return [(s,e,text) for _,_,s,e,text in caption_rows(p,c)]
    if cues:
        rows,_=srt_for_clip(cues,segs,eff_idx(p,c),p.get("srt_offset",0.0))
        hidden=sorted(motion_caption_windows(clip_motions(p,c)))
        return [(a,b,shown) for s,e,text in rows for shown in [captions.display_text(text,style)]
                if shown.strip() for a,b in captions.visible_ranges(s,e,hidden)]
    return []


def save_export_srt(p,c,segs,cues,dst,*,early=0):
    if not wants_srt(p):return {}
    rows=subtitle_cues(p,c,segs,cues)
    if early: rows=[(start+early,end+early,text) for start,end,text in rows]
    if not rows:
        print(f"No timed subtitles available for {c}",flush=True)
        return {}
    path = dst.with_suffix(".srt") if p.get("batch") else export_srt_path(dst)
    path.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as staging:
        temporary = Path(staging)/"subtitles.srt"
        write_srt(temporary, rows)
        os.replace(temporary, path)
    return {"srt":{"file":str(path),"cues":len(rows),"words":sum(len(text.split()) for _,_,text in rows)}}


def save_export_files(a, p, c, dst, cover, segs, cues, card_png=None, *, early=0):
    """Deliver optional assets even when the existing MP4 can be reused."""
    poster_folder = dst.parent if p.get("batch") else dst.parent/"Covers"
    poster = poster_folder / (dst.stem+" cover.png")
    files = save_export_cover(a,p,c,dst,poster,cover)
    files.update(save_export_srt(p,c,segs,cues,dst,early=early))
    if p["mode"] == "vertical" and p.get("export_title_card"):
        import shutil
        path = dst.parent/"Title cards"/(dst.stem+" title.png")
        path.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as staging:
            temporary = Path(staging)/"title.png"
            if card_png is None:
                render_title_card(p,c,temporary)
            else:
                shutil.copyfile(card_png,temporary)
            os.replace(temporary,path)
        files["title_card_file"] = str(path)
    for location in (files.get("title_card_file"), files.get("cover_file"), files.get("srt",{}).get("file")):
        if location:
            print(f"Saved {Path(location).relative_to(dst.parent)}", flush=True)
    return files


def copy_ok(p, c):  # a stream copy is only possible for a clip that is one piece from start to end: no cut in the middle, nothing joined
    p = detail_switches.render_project(p, [c])
    if "main" in p["decisions"].get(c, {}).get("hidden_tracks", []): return False
    if any(p["decisions"].get(c,{}).get(k) for k in ("shared_fx","link_covers")):return False
    if p.get("letter_fraction") or p.get("pillar_fraction") or p["decisions"].get(c,{}).get("level_speech") or p["resolved"][c].get("plan_exact") or cover_enabled(p,c) or one_second_cover(p,c):
        return False  # Stream copy may move the start to a preceding keyframe.
    target = long_export_size(p)
    if target != (p["width"], p["height"]) or p.get("rotation"): return False
    if screen_edit.style(p,c)["mode"] != "off" or any(p["decisions"].get(c,{}).get(k) for k in ("screen_zooms","screen_callouts","source_views","footage")): return False
    return not p["decisions"].get(c,{}).get("grade") and not opening_hook(p,c) and not intro_zoom(p,c) and not music.selected(p,c) and not p["decisions"].get(c, {}).get("motions") and not captions.style(p,c)["enabled"] and len(eff_segs(p, c)) == 1 and not burn(p, c) and vol(p, c) == 1 and not blurs(p, c) and frame_of(p, c) == (0.0, 0.0, 1.0) and not broll_of(p, c) and not lut_of(p, c)  # a burned-in title, a changed volume, a blur box, a moved picture, B-roll or a colour look needs a re-encode


def keyframe_before(src, t):
    """Time of the last video keyframe at or before t. A stream copy can only start on a keyframe, so it starts this much earlier than asked."""
    for back in (12, 40):
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-read_intervals", f"{max(0, t - back)}%{t + .05}", "-of", "csv=p=0", src])
        ks = [float(x[0]) for x in (l.split(",") for l in out.splitlines()) if len(x) > 1 and "K" in x[1] and x[0] not in ("", "N/A") and float(x[0]) <= t + .02]
        if ks: return max(ks)
    return t


def export_ready(p,name):
    cuts = [list(pair) for pair in eff_segs(p,name)]
    record = p["resolved"][name]
    if any(s<b and e>a for a,b in record.get("spoken_link_review",[]) for s,e in cuts):
        approved=p["decisions"].get(name,{}).get("approved_cuts") or []
        return cuts==[list(pair) for pair in approved]
    if record.get("plan_exact") and "plan_cuts" in record:
        return bool(cuts)  # The editor explicitly chose manual timing, including subsequent trims.
    return bool(cuts) and cuts in (record.get("checked_cuts"), record.get("plan_cuts"), p["decisions"].get(name,{}).get("approved_cuts"))


def export_size(p,name):
    if cover_enabled(p,name) or screen_edit.style(p,name)["mode"] != "off" or p["decisions"].get(name,{}).get("source_views"):
        return desktop_size(p)
    return long_export_size(p) or (p["width"],p["height"])


def check_export_names(p, clips):
    seen = {}
    for c in clips:
        name = eff_name(p, c)
        key = name.casefold()
        if key in seen and seen[key] != c:
            raise ValueError(f"{seen[key]} and {c} use the same output filename ({name}.mp4). Rename one before exporting.")
        seen[key] = c


def cmd_export(a):
    p = load(a); proj = pdir(a); out = Path(a.dest) if a.dest else default_dest(a.folder, p.get("mode")); src = p["source"]  # ORIGINAL footage, never the proxy
    out.mkdir(parents=True, exist_ok=True)  # --dest: videos, SRTs and XML go there; project.json stays in the project folder
    want = (json.loads(a.clips) if a.clips.startswith("[") else a.clips.split(",")) if a.clips else None
    still = getattr(a,"still_at",None)
    capture = getattr(a,"cover_capture",None)
    source_at=getattr(a,"cover_source",None)
    if capture=="timeline":
        if source_at is None or not math.isfinite(float(source_at)) or not 0<=float(source_at)<p["duration"]:
            raise ValueError("Choose a frame within this recording.")
        source_at=float(source_at)
    if capture and (still is None or capture not in ("portrait","split","timeline")):raise ValueError("Invalid cover capture.")
    current = getattr(a, "current", False)
    if still is not None and (not current or a.copy or not math.isfinite(float(still)) or float(still) < 0):
        raise ValueError("Render a frame from one current clip at a nonnegative time.")
    if current and (not want or len(want) != 1 or want[0] not in p["resolved"]):
        raise ValueError("Choose exactly one clip to export its current cuts.")
    held = {}
    selected = {}
    for name, record in p["resolved"].items():
        if want is not None and name not in want: continue
        decision = p["decisions"].get(name, {})
        if not current and not decision.get("include", True): continue
        cuts = [list(pair) for pair in eff_segs(p, name)]
        if (current and cuts) or export_ready(p,name):
            selected[name] = record
        else:
            if not cuts:
                held[name] = ["No kept footage in this clip."]
            elif approval_stale(decision, cuts):
                held[name] = ["Cuts changed since approval. Approve the current cuts to include it in this export."]
            else:
                held[name] = record.get("needs_call") or ["Check or approve the current cuts before exporting."]
            print(f"Held: {name} - {held[name]}", flush=True)
    check_export_names(p, selected)
    p = detail_switches.render_project(p, selected)
    handoff_key = getattr(a, "handoff_key", None)
    export_assets = not handoff_key or getattr(a,"with_sidecars",False)
    if handoff_key:
        if len(selected) != 1 or clip_key(p,next(iter(selected)),bool(a.nvenc)) != handoff_key:
            raise ValueError("The clip changed while preparing the export preview. Open it again.")
    elif still is None:
        (proj / "export-review.json").write_text(json.dumps(held, indent=2, ensure_ascii=False), encoding="utf-8")
    if not p.get("batch") and still is None and any(captions.style(p,name)["enabled"] for name in selected):
        if word_snapshot(p) is None:
            print("Preparing caption word timings before export…",flush=True)
            cmd_transcribe(a)
            if word_snapshot(p) is None:
                raise ValueError("Caption word timings could not be read. Check the transcription log.")
    p["resolved"] = selected
    fast = set(json.loads(a.copy) if a.copy else [])  # clips to copy without re-encoding (only those that are one piece)
    xmd = out / "XML"
    cues = parse_srt(p["srt"]) if p.get("srt") and Path(p["srt"]).is_file() else []
    done = []
    for c in p["resolved"]:
        if want and c not in want: continue
        if not current and not p["decisions"].get(c, {}).get("include", True): continue
        name, segs = eff_name(p, c), eff_segs(p, c)
        cover=cover_plan(p,c,prepare=still is None) if cover_enabled(p,c) else None
        second_cover = None
        if not capture and one_second_cover(p,c):
            second_cover = cover or cover_plan(p,c,prepare=still is None)
        elif not capture and still is None and (p["decisions"].get(c,{}).get("cover") or {}).get("at_one_second"):
            why = "the clip ends at or before one second" if sum(e-s for s,e in segs)<=1 else "generate its cover in Preview Covers"
            print(f"One-second cover skipped for {name}: {why}.",flush=True)
        if capture=="timeline":
            at=clip_time(p,c,source_at,near=float(still))
            if at:
                still=at[0]
            else:
                # The editor can also park the playhead on discarded source footage.
                start=max(0.,math.floor(source_at)-.25)
                end=min(p["duration"],source_at+1)
                p["resolved"][c]={**p["resolved"][c],"plan_exact":True,"segments":[dict(s=start,e=end)]}
                d=p["decisions"].get(c,{})
                p["decisions"][c]={k:v for k,v in d.items() if k not in ("nudge","removed")}
                segs=eff_segs(p,c)
                still=source_at-segs[0][0]
            cover={"views":{},"camera":None}
        elif capture:
            cover=short_covers.plan(p,c,segs,card_title(p,c),desktop_size(p),{"layout":capture,"frame":float(still),"enabled":True})
        long_size = desktop_size(p) if cover else long_export_size(p)
        dst = out / f"{name}.mp4"
        if still is None and dst.resolve()==Path(src).resolve():
            raise ValueError("That export would replace the source recording. Choose another export folder or change the clip title.")
        use_copy = c in fast and not p["resolved"][c].get("checked_cuts") and copy_ok(p, c); enc_label = "copy" if use_copy else bool(a.nvenc)
        key = clip_key(p, c, enc_label)
        last = next((x for h in reversed(p["history"]) for x in h["clips"] if x["name"]==name and x.get("file")==str(dst)),None)
        if still is None and dst.exists() and not a.force and last and last["key"]==key and (not use_copy or "early" in last):
            lead = {"early":last["early"]} if use_copy and "early" in last else {}
            files = save_export_files(a,p,c,dst,cover,segs,cues,**lead) if export_assets else {}
            done.append({"name":name,"key":key,"file":str(dst),"secs":last["secs"],"enc":enc_label,**lead,**files})
            print(f"skip (unchanged): {name}",flush=True);continue
        prog = (out if still is not None or handoff_key else proj/".cache") / "ffprog.txt"; prog.parent.mkdir(exist_ok=True); prog.write_text("")
        early = 0.0
        card_png = None
        hook = opening_hook(p,c)
        decision = p["decisions"].get(c,{})
        hidden_tracks = decision.get("hidden_tracks", [])
        tracks = footage.overlay_tracks(decision)
        burn_it = not capture and "title" in tracks and burn(p,c)
        print(f"working: {name}|{sum(e - s for s, e in segs):.1f}", flush=True)  # the review screen reads this for its progress bar
        with NamedTemporaryFile(prefix=".pt-render-", suffix=".mp4", dir=getattr(a,"stage_dir",None) or out, delete=False) as handle:
            tmp = Path(handle.name)
        try:
            if burn_it:
                with NamedTemporaryFile(suffix=".png",delete=False) as temporary:
                    card_png = Path(temporary.name)
                render_title_card(p,c,card_png)
            if use_copy:
                s0, e0 = segs[0]; k = keyframe_before(src, s0); early = s0 - k
                try:  # no re-encode: starts on the keyframe before the start (up to `early` seconds sooner), ends exactly
                    subprocess.run(["ffmpeg", "-v", "error", "-nostats", "-progress", str(prog), "-y", "-ss", f"{k + .01:.3f}", "-i", src, "-t", f"{e0 - k:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
                                    "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(tmp)], check=True)
                except subprocess.CalledProcessError:  # e.g. an audio format mp4 cannot hold: do this clip the normal way
                    print(f"copy failed for {name}, re-encoding", flush=True); use_copy = False; enc_label = bool(a.nvenc); key = clip_key(p, c, enc_label)
            if not use_copy:
                f, ins = [], []
                for i, (s, e) in enumerate(segs):  # one input per part, each opened with -ss: ffmpeg jumps straight to it instead of decoding the file from the start (a part at 20 min took 12x longer)
                    d = e - s; ins += ["-ss", f"{s:.3f}", "-t", f"{d:.3f}", "-i", src]
                    if capture=="timeline" or not p.get("has_audio",True):
                        # The snapshot has no sound. This also accepts silent source recordings.
                        f.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}];anullsrc=r=48000:cl=stereo,atrim=duration={d:.3f}[a{i}]")
                    elif p.get("batch"):
                        f.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}];[{i}:a]aresample=async=1:first_pts=0[a{i}]")
                    else:
                        f.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}];[{i}:a]asetpts=PTS-STARTPTS,"
                                 f"{speech_fades(d)}[a{i}]")
                if burn_it: ins += ["-i", str(card_png)]  # the title card follows the parts
                import broll
                brs = broll_of(p, c)
                sounds = [(BROLL_SFX, x["t"], BROLL_SFX_GAIN) for x in brs] if BROLL_SFX.exists() else []
                placements = clip_motions(p, c)
                sound_base = len(segs) + burn_it
                for sf, _, _ in sounds:
                    ins += ["-i", str(sf)]
                broll_inputs = []
                for x in brs:
                    length = None if broll.is_image(x["file"]) else broll.seconds(x["file"])
                    broll_inputs.append(footage_motion.media_input(ins,x["file"],length,x.get("source_start",0),x["dur"],"broll"))
                am, sg = "a", ""
                if sounds:  # each sound starts with its B-roll shot, under the voice (mixed after the volume setting, so it stays a fixed step below the voice)
                    sg = "".join(f";[{sound_base + k}:a]aformat=channel_layouts=mono,volume={g},adelay={round(t * 1000)}:all=1[sx{k}]" for k, (_, t, g) in enumerate(sounds))
                    sg += f";[a]{''.join(f'[sx{k}]' for k in range(len(sounds)))}amix=inputs={len(sounds) + 1}:normalize=0:duration=first,alimiter=limit=0.97:level=0:latency=1[am]"; am = "am"
                from speech_level import voice_filters
                voice = voice_filters(decision.get("level_speech"), vol(p, c))
                fc = ";".join(f) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=1[v0]"
                fc += "[a0];[a0]"+",".join(voice)+"[a]" if voice else "[a]"
                views = decision.get("source_views", [])
                grade_dir = APPDATA/"color-cache"
                layer_grades = decision.get("layer_grades",{})
                def layer_chain(target):
                    value = grading.chain(layer_grades.get(target,{}), grade_dir)
                    return value + "," if value else ""
                scoped = "grade" in decision or any("grade" in v for v in views)
                vin = "v0"
                if scoped:
                    if not views:
                        grade = grading.chain(clip_grade(p,c),grade_dir)
                        if grade:
                            fc += f";[{vin}]{grade}[graded]"
                            vin = "graded"
                else:
                    lg, vin = lut_graph(p,c,vin)
                    fc += lg
                bg, vin = blur_graph(p,c,vin)
                fc += bg
                base_size = (p["width"],p["height"])
                view_filter = (lambda v: grading.chain(v.get("grade",clip_grade(p,c)),grade_dir)) if scoped else None
                desktop = screen_edit.style(p,c)
                framed = desktop["mode"] != "off"
                if capture: views=[cover["views"].get(v["id"],v) for v in views]
                def on_timeline(v):
                    return not v.get("hidden") and any(v["start"]<end and start<v["end"] for start,end in segs)
                cameras=[v for v in views if v["kind"]=="camera" and on_timeline(v)]
                screens=[v for v in views if v["kind"]=="screen" and on_timeline(v)]
                target=desktop_size(p)
                def add_background(cfg,size):
                    path=screen_edit.cached_matte(cfg,size,size,proj/"backgrounds",background_only=True)
                    idx=ins.count("-i")
                    ins.extend(["-i",str(path)])
                    return idx
                def add_view_asset(rect,radius,strength,shadow):
                    path=source_views.picture_asset(proj/".cache"/"view-style",target,rect,radius,strength,shadow)
                    idx=ins.count("-i")
                    ins.extend(["-i",str(path)])
                    return idx
                if cameras:
                    fc+=f";[{vin}]split[main_source][camera_source]"
                    vin="main_source"
                gaps=source_views.uncovered_ranges(screens,segs) if screens else []
                main_source=vin
                if screens:
                    if gaps:
                        fc+=f";[{vin}]split[ordinary_source][screen_source]"
                        main_source="ordinary_source"
                        vin="screen_source"
                    screen_media=[r for r in decision.get("footage",[]) if r["target"]=="screen"]
                    def insert_media(label,size):
                        return footage.graph(label,screen_media,segs,size,ins,"screenfootage"+label,proj/".cache"/"footage-masks")
                    graph,vin=source_views.graph(vin,screens,segs,base_size,target,blank=True,transparent=framed,
                        desktop=desktop,add_asset=add_view_asset,view_filter=view_filter,add_background=add_background,
                        screen_insert=insert_media if screen_media else None)
                    picture,vin,_=finish_picture(p,c,vin,target,segs,ins,proj,desktop,screen=True)
                    fc+=graph+picture
                if not screens or gaps:
                    if views and scoped:
                        grade=grading.chain(clip_grade(p,c),grade_dir)
                        if grade:
                            fc+=f";[{main_source}]{grade}[graded_main]"
                            main_source="graded_main"
                    if "main" in hidden_tracks:
                        fc+=f";[{main_source}]drawbox=color=black:t=fill[hidden_picture]"
                        main_source="hidden_picture"
                    picture,main_source,main_size=finish_picture(p,c,main_source,base_size,segs,ins,proj,desktop)
                    fc+=picture
                    if not framed:
                        fc+=f";[{main_source}]{output_fit(p,target)}[fitted_main]"
                        main_source="fitted_main"
                    if screens:
                        switch,vin=select_picture(vin,main_source,gaps,sum(b-a for a,b in segs))
                        fc+=switch
                    else:
                        vin=main_source
                vw,vh=target
                fc += sg
                if still is None and music.selected(p,c):
                    print("Preparing background music: " + name, flush=True)
                    music_index = ins.count("-i")
                    ins += ["-i", str(music.bed(p,c,segs))]
                    gain = music.level(p,c)
                    fc += (f";[{music_index}:a]volume={gain:.6f}[bed];[{am}]aformat=channel_layouts=stereo[voice];[voice][bed]amix=inputs=2:"
                           "duration=first:normalize=0,alimiter=limit=0.97:level=0:latency=1[mix]")
                    am = "mix"
                if capture and cover["camera"]:
                    camera=cover["camera"]
                    crop=source_views.placement(camera,(p["width"],p["height"]),desktop_size(p))[0]
                    cx,cy,cw,ch=crop
                    grade=view_filter(camera) if view_filter else ""
                    ow,oh=long_size
                    fc+=(f";[camera_source]crop={cw}:{ch}:{cx}:{cy},"+(grade+"," if grade else "")+
                         f"scale={ow}:{oh},setsar=1[cover_camera]")
                elif cameras:
                    camera_graph, vin = source_views.graph("camera_source",cameras,segs,(p["width"],p["height"]),
                        (vw,vh),base=vin,prefix="camera",desktop=desktop,add_asset=add_view_asset,view_filter=view_filter,add_background=add_background)
                    fc += camera_graph
                for k, x in enumerate(brs):
                    bx, by, size = x["position"][:3]
                    sx,sy=x["position"][3:] or (1,1)
                    sw, sh = broll.shape(x["file"])
                    extra,media = broll_inputs[k]
                    if x.get("desktop"):
                        card,media=screen_edit.media_background(media,x["desktop"],(sw,sh),(vw,vh),ins,proj/"backgrounds")
                        extra+=card
                        sw,sh=vw,vh
                    scale = max(vw / sw, vh / sh) * size
                    cw, ch = (max(2, round(n * scale * factor / 2) * 2) for n,factor in ((sw,sx),(sh,sy)))
                    t, dur = x["t"], x["dur"]
                    px, py = round(bx * vw), round(by * vh)
                    ramp = min(.22, dur / 2)
                    mix = f"clip(min(T,{dur}-T)/{ramp},0,1)"
                    shot_grade = layer_chain("broll/" + x["key"])
                    fc += extra + (f";[{media}]{shot_grade}trim=duration={dur},setpts=PTS-STARTPTS,scale={cw}:{ch},setsar=1,format=yuv420p,split[sharp{k}][soft{k}]"
                           f";[soft{k}]gblur=sigma={max(1,cw*.014):.2f}[blur{k}]"
                           f";[sharp{k}][blur{k}]blend=all_expr='A*({mix})+B*(1-({mix}))',setpts=PTS-STARTPTS+{t:.4f}/TB[br{k}]"
                           f";[{vin}][br{k}]overlay=x=(W-w)/2+{px}:y=(H-h)/2+{py}:"
                           f"enable='gte(t,{t:.4f})*lt(t,{t+dur:.4f})':eof_action=pass[bo{k}]")
                    vin = f"bo{k}"
                fc+=f";[{vin}]null[v]"
                outw,outh=long_size or (vw,vh)
                if cover and not capture and cover["cfg"]["keep_fade"]:
                    fc=fc.removesuffix("[v]")+"[underfade]"
                    fc,label=short_covers.fade(fc,"[underfade]",cover,decision.get("source_views",[]),segs,
                        (p["width"],p["height"]),(outw,outh),ins,proj/".cache"/"cover-mattes")
                    fc+=f";{label}null[v]"
                floating = [r for r in decision.get("footage",[]) if r["target"] == "canvas"
                            and ("graphic" if r.get("aiCard") else "footage") not in hidden_tracks]
                for track in tracks:
                    if track == "title":
                        if not burn_it:
                            continue
                        cx,cy=card_move(p,c);cs=card_scale(p,c);sec=decision.get("cardsec") or 0
                        cardstart=decision.get("cardstart",0)
                        csx,csy=cs*cdef(p,c,"csx",1),cs*cdef(p,c,"csy",1)
                        start=max(cardstart,cover["end"] if cover else 0,hook["duration"] if hook else 0)
                        tests=([f"gte(t,{start})"] if start else [])+([f"lt(t,{cardstart+sec})"] if sec else [])
                        tests.extend(f"(1-gte(t,{a})*lt(t,{b}))" for a,b in decision.get("title_gaps",[]))
                        enable=":enable='"+"*".join(tests)+"'" if tests else ""
                        fc=fc.removesuffix("[v]")+"[titlebase]"
                        fc, card_label=grading.transparent_layer(fc,f"{len(segs)}:v",grading.chain(layer_grades.get("title",{}),grade_dir),"gradedtitle")
                        fc+=(f";[{card_label}]scale={max(2,round(outw*csx))}:{max(2,round(outh*csy))},format=rgba[cd];[titlebase][cd]"
                             f"overlay=x={round((outw-outw*csx)/2+cx*outw)}:y={round(cy*outh - title_inset(p,c)*max(2,round(outh*csy))/title_canvas(p)[1])}{enable}[v]")
                    else:
                        rows = floating if track == "media" else [
                            row for row in floating if bool(row.get("aiCard")) == (track == "graphic")]
                        if rows:
                            base = "base_" + track
                            extra,label = footage.graph(base,rows,segs,(outw,outh),ins,track,proj/".cache"/"footage-masks")
                            if extra:
                                fc = fc.removesuffix("[v]")+f"[{base}]"+extra+f";[{label}]null[v]"
                enc = ["-c:v", "h264_nvenc", "-cq", "14" if p.get("source_master") else "19", "-preset", "p2"] if a.nvenc else ["-c:v", "libx264", "-crf", "14" if p.get("source_master") else "18", "-preset", "fast"]
                thr = ["-threads", str(a.threads), "-filter_complex_threads", str(a.threads)] if a.threads else []  # fewer threads = quieter fans
                with TemporaryDirectory(prefix="clip-caption-") as work:
                    style = captions.style(p,c)
                    video_label = "[v]"
                    if p["decisions"].get(c, {}).get("motions"):
                        print("Rendering PT motion graphics: " + name, flush=True)
                        fc = motions.composite(placements, long_size or (vw, vh), p.get("fps") or 30,
                                               sum(e-s for s,e in segs), Path(work) / "motion", ins, fc, layer_chain=layer_chain)
                        if still is None: fc, am = motions.mix_sounds(placements, ins, fc, am)
                    if style["enabled"] and not capture:
                        rows = caption_rows(p, c, placements, hook=hook)
                        if cover: rows=[[a,b,max(s,cover["end"]),e,text] for a,b,s,e,text in rows if e>cover["end"]]
                        if rows:
                            fc += captions.render_filter(Path(work), rows, style, long_size or (vw, vh), APPDATA/"caption-fonts", grade=grading.chain(layer_grades.get("captions",{}),grade_dir), windows=captions.interview_windows(decision,segs))
                            video_label = "[captioned]"
                        else:
                            print(f"No visible caption text in the retained footage: {name}", flush=True)
                    if hook and not capture:
                        fc, video_label, am = opening_hooks.composite(hook, Path(work), long_size or (vw,vh),
                                                                     p.get("fps") or 30, ins, fc, video_label, am,
                                                                     grade=grading.chain(layer_grades.get("hook", {}), grade_dir),show_after=cover["end"] if cover else 0)
                    strength, span = (hook["zoom_strength"],hook["zoom_seconds"]) if hook else (.1 if intro_zoom(p,c) else 0,.8)
                    if strength and (not capture or capture=="timeline"):
                        # Zoom the finished picture, including titles, motions, B-roll and captions.
                        length = max(1, (p.get("fps") or 30)*span)
                        inset = f"(1-1/(1+{strength}*pow(max(0,1-(on-1)/{length}),3)))/2"
                        fc += (f";{video_label}perspective=x0='W*{inset}':y0='H*{inset}':x1='W*(1-{inset})':y1='H*{inset}':"
                               f"x2='W*{inset}':y2='H*(1-{inset})':x3='W*(1-{inset})':y3='H*(1-{inset})':"
                               f"eval=frame:enable='lt(t,{span})'[intro]")
                        video_label = "[intro]"
                    if decision.get("shared_fx"):
                        import picture_effects
                        fc,label=picture_effects.compose(fc,video_label[1:-1],ins,decision["shared_fx"],segs,
                                                         (outw,outh),p["fps"] or 30,proj/".cache"/"effects")
                        video_label=f"[{label}]"
                    opening_art = cover and not capture and (still is None or float(still)<cover["end"])
                    if opening_art or second_cover:
                        import still_frame
                        index = ins.count("-i")
                        ins += ["-i", str(still_frame.cover_picture(a,p,c,cover or second_cover))]
                        opening_input = second_input = f"[{index}:v]"
                        if opening_art and second_cover:
                            fc += f";{opening_input}split[opening_art][second_image]"
                            opening_input, second_input = "[opening_art]", "[second_image]"
                        if opening_art:
                            fc += f";{video_label}{opening_input}overlay=0:0:enable='lt(n,3)'[with_cover]"
                            video_label = "[with_cover]"
                        if second_cover:
                            fc += short_covers.one_second_overlay(video_label, second_input, (outw,outh))
                            video_label = "[with_second_cover]"
                    # Output masks stay in final canvas coordinates through any transform or overlay.
                    mask_graph, last = blur_graph(p,c,video_label[1:-1],space="canvas",size=long_size or (vw,vh))
                    fc += mask_graph
                    video_label = f"[{last}]"
                    if capture and cover["camera"]:
                        fc+=f";{video_label}[cover_camera]hstack=inputs=2[cover_sheet]"
                        video_label="[cover_sheet]"
                    if decision.get("link_covers"):
                        import link_review
                        scopes = [p["resolved"][c]["segments"][i].get("link_scope") for i,_,_ in flow(p,c)]
                        extra, video_label = link_review.mask_graph(video_label,decision["link_covers"],segs,scopes,size=long_size or (vw,vh))
                        fc += extra
                    for j,arg in enumerate(ins[:-1]):
                        if arg == "-i": ins[j+1] = str(Path(ins[j+1]).resolve())
                    def graph_arg(graph):
                        if len(graph)<16000:return ["-filter_complex",graph]
                        script=Path(work)/"export.ffgraph"
                        script.write_text(graph,encoding="utf-8")
                        return ["-/filter_complex", str(script.resolve())]
                    if still is not None:
                        fps = p.get("fps") or 30
                        last_frame = max(0,math.ceil(sum(e-s for s,e in segs)*fps-1e-7)-1)
                        frame = min(last_frame,math.floor(float(still)*fps+1e-7))/fps
                        subprocess.run(["ffmpeg","-v","error","-y",*thr,*ins,*graph_arg(fc+f";[{am}]anullsink"),
                                        "-map",video_label,"-ss",f"{frame:.6f}","-frames:v","1","-threads","2",str((out/"frame.png").resolve())],
                                       cwd=work if style["enabled"] else None,check=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                        return
                    subprocess.run(["ffmpeg", "-v", "error", "-nostats", "-progress", str(prog.resolve()), "-y", *thr, *ins,*graph_arg(fc), "-map", video_label, "-map", f"[{am}]", *enc, *(["-fps_mode","vfr"] if p.get("batch") or second_cover else []),
                                    "-c:a", "aac", "-b:a", "320k" if p.get("source_master") else "160k", str(tmp.resolve())], cwd=work if style["enabled"] else None,check=True)
            o = probe(tmp)
            want_size = (desktop_size(p) if screen_edit.style(p,c)["mode"] != "off" or p["decisions"].get(c,{}).get("source_views") else long_size if not use_copy else None) or (p["width"], p["height"])
            assert (o["width"], o["height"]) == want_size, "export size differs from the expected size"
            os.replace(tmp, dst)
            files = save_export_files(a,p,c,dst,cover,segs,cues,card_png,early=early if use_copy else 0) if export_assets else {}
        finally:
            tmp.unlink(missing_ok=True)
            if card_png is not None:
                card_png.unlink(missing_ok=True)
        row = {"name": name, "key": key, "file": str(dst), "secs": round(o["duration"], 1), "enc": enc_label}
        if use_copy: row["early"] = early
        row.update(files)
        print(f"exported: {name}  {o['duration']:.1f}s" + (f"  (no re-encode, starts {early:.2f}s early)" if use_copy else "") + ("  (title burned in)" if burn_it else "") + (f"  ({len(blurs(p, c))} blur box{'es' if len(blurs(p, c)) != 1 else ''})" if blurs(p, c) else "") + (f"  srt {row['srt']['cues']} cues" if "srt" in row else ""), flush=True)
        done.append(row)
    if not a.no_xml and done: xmd.mkdir(exist_ok=True); build_xml(a, p, out, xmd); print("xml written")
    if not done: return print("nothing to export")
    if p["mode"] == "vertical" and not p.get("batch"): write_titles(p, out)
    if handoff_key or p.get("batch"): return
    p = load(a)
    p["history"].append({"time": now(), "source": src, "settings": ("nvenc" if a.nvenc else ("libx264 crf14" if p.get("source_master") else "libx264 crf18")) + (f" + {sum(1 for x in done if x.get('enc') == 'copy')} no re-encode" if any(x.get("enc") == "copy" for x in done) else ""), "clips": done, "dest": str(out)})
    save(a, p)


def cmd_sheet(a):
    p = load(a); o = [f"# Cut sheet – {Path(p['source']).name}", "", f"{p['mode']} · {p['duration'] / 60:.1f} min · resolved {p.get('resolved_at', '')}", ""]
    for c, r in p["resolved"].items():
        o += [f"## {eff_name(p, c)}.mp4 – {r['total']:.0f} s", f"_{r['why']}_", "", "| # | Time | Length | Starts with | Ends with |", "|---|---|---|---|---|"]
        o += [f"| {i} | {mt(x['s'])} – {mt(x['e'])} | {x['e'] - x['s']:.0f}s | {x['first']} | {x['last']} |" for i, x in enumerate(r["segments"], 1)]
        o += ["", *[f"- FLAG: {f}" for f in r["flags"] + [f for x in r["segments"] for f in x["flags"]]], *[f"- Needs your call: {n}" for n in r["needs_call"]], ""]
    o += ["## Skipped", *[f"- {s['what']}: {s['reason']}" for s in p.get("skipped", [])]]
    (pdir(a) / "Cut sheet.md").write_text("\n".join(o), encoding="utf-8"); print("Cut sheet.md written")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n, fn, ex in (("new", cmd_new, ["--srt"]), ("prepare", cmd_prepare, ["--no-proxy"]), ("resolve", cmd_resolve, ["--only", "--plan-only"]), ("sheet", cmd_sheet, []),
                      ("export", cmd_export, ["--clips", "--force", "--no-xml", "--nvenc", "--threads", "--dest", "--copy", "--current", "--handoff-key", "--stage-dir", "--with-sidecars", "--still-at", "--cover-capture", "--cover-source"]), ("decide", cmd_decide, []), ("proxy", cmd_proxy, []), ("transcribe", cmd_transcribe, [])):
        s = sp.add_parser(n); s.set_defaults(fn=fn); s.add_argument("folder"); s.add_argument("--out")
        for e in ex: s.add_argument(e, **({"action": "store_true"} if e in ("--force", "--no-xml", "--nvenc", "--no-proxy", "--current", "--plan-only", "--with-sidecars") else {"type": int, "default": 0} if e == "--threads" else {}))
        if n == "decide":
            s.add_argument("clip"); s.add_argument("action"); s.add_argument("--reason"); s.add_argument("--scope"); s.add_argument("--value")
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()


# PT_EDITOR_BRAIN_V1


# PT_LIVE_SYNC_V1


# PT_LINKED_VIEWS_V1
