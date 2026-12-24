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
import argparse, hashlib, json, os, re, statistics, subprocess, sys, time, urllib.parse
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
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).decode()


# ---------------------------------------------------------------- project file
def pdir(a):
    return Path(a.out) if getattr(a, "out", None) else Path(a.folder) / "Clips"


def load(a):
    f = pdir(a) / "project.json"
    if not f.exists():
        sys.exit(f"No project at {f}. Run: python clip.py new \"{a.folder}\"")
    return json.loads(f.read_text(encoding="utf-8"))


def save(a, p):
    d = pdir(a); d.mkdir(parents=True, exist_ok=True)
    (d / "project.json").write_text(json.dumps(p, indent=1, ensure_ascii=False), encoding="utf-8")


def tkey(t):
    return norm(re.sub(r"\s+", "", t or ""))


def used_titles(a):
    """Short titles already used by the OTHER projects (plan, edits, exported 'Shorts titles.txt'), so a new plan never repeats one: the same title cannot be uploaded twice."""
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


def title_clashes(a):
    """Titles in this plan.json that were already used in another project."""
    pl, used = pdir(a) / "plan.json", {tkey(t) for t in used_titles(a)}
    if not pl.exists(): return []
    try:
        C = json.loads(pl.read_text(encoding="utf-8")); C = C.get("clips", C)
        return [c["title"] for c in C.values() if isinstance(c, dict) and c.get("title") and tkey(c["title"]) in used]
    except Exception: return []


def probe(path):
    j = json.loads(run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels:format=duration",
                        "-of", "json", str(path)]))
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    au = next((s for s in j["streams"] if s["codec_type"] == "audio"), {})
    n, d = v["r_frame_rate"].split("/")
    return {"width": v["width"], "height": v["height"], "fps": int(n) / int(d), "codec": v["codec_name"],
            "duration": float(j["format"]["duration"]), "sample_rate": int(au.get("sample_rate", 48000)),
            "channels": int(au.get("channels", 2))}


def probe_len(path): return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]))


def cmd_new(a):
    f = Path(a.folder)
    vids = sorted([x for x in f.iterdir() if x.suffix.lower() in (".mp4", ".mov", ".mkv")], key=lambda x: -x.stat().st_size)
    if not vids: sys.exit("No video file in the folder.")
    srts = [Path(a.srt)] if a.srt else sorted(f.glob("*.srt"))
    if len(srts) > 1: print("Several SRTs found, using", srts[0].name, "(pass --srt to choose).")
    info = probe(vids[0])
    def same_length(m):  # a stray mp3 (a voice sample, music) must not replace the stream's own audio
        try: return abs(probe_len(m) - info["duration"]) < 3
        except Exception: return False
    mp3 = [m for m in sorted(f.glob("*.mp3")) if same_length(m)]
    p = {"source": str(vids[0]), "srt": str(srts[0]) if srts else None, "audio": str(mp3[0]) if mp3 else None,
         **info, "mode": "vertical" if info["height"] > info["width"] else "landscape", "created": now(),
         "resolved": {}, "decisions": {}, "history": [], "srt_offset": 0.0}
    save(a, p)
    APPDATA.mkdir(parents=True, exist_ok=True)
    reg = APPDATA / "projects.json"
    lst = json.loads(reg.read_text()) if reg.exists() else []
    lst = [x for x in lst if x["folder"] != str(f)] + [{"folder": str(f), "out": str(pdir(a)), "opened": now()}]
    reg.write_text(json.dumps(lst, indent=1))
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
    for b in re.split(r"\n\s*\n", Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()):
        L = b.split("\n")
        i = next((k for k, l in enumerate(L) if "-->" in l), None)
        if i is None: continue
        s, e = (ts(x.strip()) for x in L[i].split("-->")[:2])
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
    best = None
    for i in range(len(N) - len(p) + 1):
        if N[i:i + len(p)] == p and (best is None or abs(W[i][1] - hint) < abs(W[best][1] - hint)):
            best = i
    if best is None or abs(W[best][1] - hint) > 30: return None
    if idx: return best + len(p) - 1 if last else best
    return W[best + len(p) - 1][2] if last else W[best][1]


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
  "title": "Shorts only: NEW eye-catching title, easy to read, max 8 words, never one already used (see the used-titles list)",
  "needs_call": ["borderline items"], "segments": [["start phrase (4-8 words, copied exactly)", start_s, "end phrase", end_s]] } },
  "skipped": [{ "what": "...", "reason": "..." }] }"""


def brief_head(a, p):
    """The rules part of the brief (project, principles, active preferences, used Short titles): the same for Claude's for_claude.md and for ChatGPT."""
    kinds = ("long", "all") if p["mode"] == "landscape" else ("short", "ai_short", "all")
    prefs = json.loads((ED / "preferences.json").read_text(encoding="utf-8"))["preferences"]
    act = [f"- **{x['id']}** ({x['scope']}): {x['text']}" for x in prefs if x["status"] == "active" and x["scope"] in kinds]
    return [f"# Clip selection brief", f"Project: {Path(p['source']).name} · {p['duration'] / 60:.1f} min · {p['mode'].upper()} "
            f"→ {'long-form topic clips (over 3 min)' if p['mode'] == 'landscape' else 'Shorts and AI Shorts (about 60 s)'}", "",
            "## Layer 1: editorial principles", editor_instructions.value("planning"), "",
            "## Layer 2: active preferences (cite ids in `applied`)", *act, "",
            *(["## Shorts title instructions", editor_instructions.value("title"), "", "## Short titles already used (never reuse or lightly reword any of these; a title can only be uploaded once)", *[f"- {t}" for t in used_titles(a)], ""] if p["mode"] == "vertical" else [])]


def chatgpt_text(a):
    """What to paste into ChatGPT together with the SRT file: the rules, and an answer that is the plan.json itself (Shorts: with a title for every clip)."""
    p = load(a); short = p["mode"] == "vertical"
    return "\n".join(["You choose the clips of one livestream for a video editor's clip tool. The transcript is the attached SRT file (times are hh:mm:ss,mmm: use them as seconds).", "", *brief_head(a, p),
        "## Your answer", "Reply with ONLY the plan.json content: one JSON object in the format below, nothing before or after it (no explanation).",
        "```", FORMAT, "```", "",
        "- Every segment is [\"start phrase\", start_seconds, \"end phrase\", end_seconds]: both phrases copied EXACTLY, word for word, from the SRT (4-8 words), and the seconds are numbers taken from the SRT times of those phrases.",
        "- A clip is one topic; list its segments in the order they should play. Never invent words that are not in the SRT.",
        *(['- Every clip MUST have a \"title\": a NEW eye-catching title, easy to read, max 8 words, never one from the used-titles list above, different from every other title in your answer.'] if short else []),
        "- Put anything you are unsure about in needs_call, and clips you left out (with the reason) in skipped."])


def to_sec(x):
    """Seconds from a number, '75', '1:15', '00:01:15,500': ChatGPT does not always give plain numbers."""
    if isinstance(x, (int, float)) and not isinstance(x, bool): return float(x)
    parts = str(x).strip().replace(",", ".").split(":")
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(parts)))


def parse_plan(text, mode, used=()):
    """ChatGPT's answer -> (plan, problems, warnings). Takes the first {...} in the text (it may sit in a ``` fence), accepts times as numbers or m:ss, and checks that every clip has
    segments and, for Shorts, its own new title. `problems` stop the save; `warnings` are shown."""
    a, b = text.find("{"), text.rfind("}")
    try: obj = json.loads(text[a:b + 1]) if a >= 0 and b > a else None
    except ValueError as e: return None, [f"That is not valid JSON ({e}). Ask ChatGPT to send only the JSON again."], []
    if not isinstance(obj, dict): return None, ["I found no JSON object in that text."], []
    C = obj.get("clips", obj); bad, warn, out, seen = [], [], {}, set()
    if not isinstance(C, dict) or not C: return None, ["The plan has no clips."], []
    for name, c in C.items():
        c = c if isinstance(c, dict) else {"segments": c}; segs = []
        for k, sg in enumerate(c.get("segments") or [], 1):
            try:
                sp, sh, ep, eh = sg; sh, eh = to_sec(sh), to_sec(eh)
                if eh <= sh: bad.append(f"\"{name}\" segment {k}: the end ({eh:g} s) is not after the start ({sh:g} s)."); continue
                segs.append([str(sp).strip(), round(sh, 2), str(ep).strip(), round(eh, 2)])
            except Exception: bad.append(f"\"{name}\" segment {k} is not [start phrase, start seconds, end phrase, end seconds].")
        if not segs: bad.append(f"\"{name}\" has no usable segments.")
        item = {**{k: v for k, v in c.items() if k != "segments"}, "segments": segs}
        if mode == "vertical":
            t = " ".join(str(c.get("title") or "").split())
            if not t: bad.append(f"\"{name}\" has no title (every Short needs one).")
            elif tkey(t) in seen: bad.append(f"The title \"{t}\" is used by two clips in this plan.")
            elif tkey(t) in {tkey(u) for u in used}: warn.append(f"The title \"{t}\" was already used in another project and cannot be uploaded twice.")
            elif len(t.split()) > 8: warn.append(f"The title \"{t}\" is longer than 8 words.")
            seen.add(tkey(t)); item["title"] = t
        out[name] = item
    return ({"clips": out, "skipped": obj.get("skipped", [])} if not bad else None), bad, warn


def cmd_prepare(a):
    p = load(a)
    cues = parse_srt(p["srt"])
    lines, dropped = condense(cues)
    md = [*brief_head(a, p),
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
    w = 540 if p["mode"] == "vertical" else 960
    g = str(max(1, round(p["fps"])))
    base = ["ffmpeg", "-v", "error", "-y"]
    tail = ["-vf", f"scale={w}:-2", "-g", g, "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)]
    try:
        subprocess.run(base + ["-hwaccel", "cuda", "-i", p["source"], "-c:v", "h264_nvenc", "-preset", "p4", "-cq", "30"] + tail, check=True)
    except Exception:
        subprocess.run(base + ["-i", p["source"], "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"] + tail, check=True)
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


def cmd_transcribe(a):
    """Whole-stream word timings from the audio (no SRT): .cache/words.json = [[word, start, end], ...]. Slow on CPU, runs in the background."""
    p = load(a); au = Audio(a, p); out = pdir(a) / ".cache" / "words.json"
    words = WhisperTranscriber().words(
        au.np.array(au.A), vad=True,
        prompt=editor_instructions.value("vocabulary"),
        progress=lambda end: print(f"{end / 60:.1f} / {p['duration'] / 60:.1f} min", flush=True))
    rows = [[word.strip(), round(start, 2), round(end, 2)] for word, start, end in words]
    temp = NamedTemporaryFile(mode="w", dir=out.parent, encoding="utf-8", delete=False)
    try:
        with temp: json.dump(rows, temp)
        os.replace(temp.name, out)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(f"words.json: {len(rows)} words")


# ---------------------------------------------------------------- resolve
class Audio:
    def __init__(s, a, p):
        c = pdir(a) / ".cache"; c.mkdir(parents=True, exist_ok=True)
        s.dir, s.p = c, p
        f = c / "audio.f32"
        if not f.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", p.get("audio") or p["source"], "-vn", "-ac", "1", "-ar", str(SR),
                            "-f", "f32le", str(f)], check=True)
        import numpy as np
        s.np, s.A = np, np.memmap(f, dtype="float32", mode="r")
        sf = c / "silence.json"
        if not sf.exists():
            out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(f),
                                  "-af", "silencedetect=noise=-32dB:d=0.12", "-f", "null", "-"], capture_output=True).stderr.decode()
            sil, cur = [], None
            for l in out.splitlines():
                m = re.search(r"silence_(start|end): ([\d.]+)", l)
                if m and m[1] == "start": cur = float(m[2])
                elif m and cur is not None: sil.append((cur, float(m[2]))); cur = None
            sf.write_text(json.dumps(sil))
        s.sil = json.loads(sf.read_text())
        s.model, s.cache_f = None, c / f"windows-{WHISPER_MODEL}.json"
        s.cache = json.loads(s.cache_f.read_text()) if s.cache_f.exists() else {}

    def words(s, t0, t1):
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
    toks = toks[-4:] if end else toks[:4]
    ws = au.words(est - 4.5, est + 4.5)
    i = pick(ws, toks, est, end)
    if i is None: return est, {"flag": "no word match, used SRT time"}
    info = {}
    if end:
        nxt = ws[i + 1][1] if i + 1 < len(ws) else ws[i][2] + 1
        t = ws[i][2] + min(.25, max(0, (nxt - ws[i][2]) * .6))
        for x, y in au.sil:  # trailing silence inside the last word
            if ws[i][1] < x <= t and y >= t - .05 and t - x > .3: t = min(t, x + .2); break
        info["last"] = "".join(w[0] for w in ws[max(0, i - 7):i + 1]).strip()
    else:
        prev = ws[i - 1][2] if i else ws[i][1] - 1
        gap = ws[i][1] - prev
        t = ws[i][1] - min(.12, max(0, gap / 2))
        for x, y in au.sil:  # start sits inside silence: move to speech onset
            if x <= t <= y and 0 < y - t <= 2.5: t = max(t, y - .12); break
        info.update(gap=round(gap, 2), prev2=" ".join(w[0].strip() for w in ws[max(0, i - 2):i]), tight=gap < .2,
                    first="".join(w[0] for w in ws[i:i + 8]).strip())
        if info["tight"]:  # first-word check: decode ~3 s from the cut and make sure the expected word comes first
            cw = au.words(t, t + 3.0)
            if cw and norm(cw[0][0]) != toks[0]:
                j = next((k for k, w in enumerate(cw[:6]) if norm(w[0]) == toks[0]), None)
                if j is not None: t = cw[j][1] - .05; info["flag"] = f"start moved past '{cw[0][0].strip()}'"
    return round(t, 2), info


def cmd_resolve(a):
    p = load(a)
    plan = json.loads((pdir(a) / "plan.json").read_text(encoding="utf-8"))
    W = srt_words(parse_srt(p["srt"]))
    au, res, offs = Audio(a, p), {}, []
    only = getattr(a, "only", None)  # --only "clip": find the cut points of that one clip again and leave the others (and your edits to them) alone
    for name, c in plan.get("clips", plan).items():  # also accepts a bare {name: segments} plan
        if only and name != only: continue
        c = c if isinstance(c, dict) else {"segments": c}
        segs = []
        for sp, sh, ep, eh in c["segments"]:
            es, ee = find_anchor(W, sp, sh), find_anchor(W, ep, eh, True)
            flags = [f"anchor not found: '{x}'" for x, v in ((sp, es), (ep, ee)) if v is None]
            es = sh if es is None else es; ee = eh if ee is None else ee
            i0, i1 = find_anchor(W, sp, sh, idx=True), find_anchor(W, ep, eh, True, idx=True)
            s, si = resolve_point(au, sp, es, False)
            e, ei = resolve_point(au, ep, ee, True)
            flags += [i["flag"] for i in (si, ei) if "flag" in i]
            if si.get("tight"): flags.append(f"tight start (gap {si['gap']}s after '{si['prev2']}')")
            if "flag" not in si: offs.append(es - s)
            segs.append({"s": s, "e": e, "first": si.get("first", sp), "last": ei.get("last", ep), "flags": flags, "i0": i0, "i1": i1})
        total = sum(x["e"] - x["s"] for x in segs)
        fl = []
        if p["mode"] == "landscape" and total < 180: fl.append(f"under 3 min ({total:.0f}s)")
        if p["mode"] == "vertical" and total > 63: fl.append(f"over 60 s ({total:.0f}s)")
        res[name] = {"kind": c.get("kind", ""), "why": c.get("why", ""), "applied": c.get("applied", []),
                     "needs_call": c.get("needs_call", []), "title": c.get("title", ""), "icon": c.get("icon", ""), "segments": segs, "flags": fl, "total": round(total, 1)}
        print(f"{name}: {total:.1f}s" + (f"  FLAGS {fl}" if fl else "") + "".join(f"\n   ! {f}" for x in segs for f in x["flags"]))
    if only:
        p = load(a)  # reload: the slow part is over, and the screen may have saved edits meanwhile
        p["resolved"].update(res); p["resolved_at"] = now(); d = p["decisions"].get(only, {}); d.pop("nudge", None); d.pop("removed", None)  # back to the plan's cut points
        save(a, p); return cmd_sheet(a)
    p["resolved"], p["skipped"], p["resolved_at"] = res, plan.get("skipped", []), now()
    if len(offs) > 5:  # how far the SRT is from the audio: apply a shift only when it is consistent
        m, sd = statistics.median(offs), statistics.pstdev(offs)
        p["srt_offset"] = round(m, 2) if abs(m) > .3 and sd < .35 else 0.0
        print(f"SRT vs audio: median {m:+.2f}s, spread {sd:.2f}s -> shift {p['srt_offset']}")
    save(a, p)
    cmd_sheet(a)  # the cut sheet is ready as soon as the cuts are


# ---------------------------------------------------------------- decisions
def raw_name(p, c):
    """What a clip is called. A Short is called by its catchy title (yours, else Claude's), so the card, the video and the list always agree; other clips by your rename, else the plan's name."""
    d = p["decisions"].get(c, {})
    return (d.get("title") or p["resolved"].get(c, {}).get("title") or d.get("name") or c) if p["mode"] == "vertical" else d.get("name") or c


def safe_name(n): return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", re.sub(r"\s+", " ", n))).strip(" .")[:120] or "clip"  # what Windows allows in a file name


def eff_name(p, clip): return safe_name(raw_name(p, clip))  # the file name; the card shows raw_name


def flow(p, clip):
    """The kept pieces in play order as (index, start, end). A piece that starts inside the one before it (they overlap) is joined on: it begins where the previous one ended, so that stretch is never played twice; a piece wholly inside the previous one is dropped."""
    d = p["decisions"].get(clip, {}); out = []; ps = None  # ps = where the previous piece started before any trimming
    for i, x in enumerate(p["resolved"][clip]["segments"]):
        if i in d.get("removed", []): continue
        n = d.get("nudge", {}).get(str(i), {}); s, e = round(x["s"] + n.get("ds", 0), 2), round(x["e"] + n.get("de", 0), 2); s0 = s
        if out and ps <= s < out[-1][2]:
            if e <= out[-1][2]: continue
            s = out[-1][2]
        out.append((i, s, e)); ps = s0
    return out


def eff_segs(p, clip): return [(s, e) for _, s, e in flow(p, clip)]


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
    with open(ED / "decisions.jsonl", "a", encoding="utf-8") as f: f.write(json.dumps(row, ensure_ascii=False) + "\n")
    p["decisions"].setdefault(clip, {}).setdefault("log", []).append(row)


def cmd_decide(a):
    p = load(a)
    d = p["decisions"].setdefault(a.clip, {})
    if a.action in ("include", "approve"): d["include"] = True
    elif a.action in ("exclude", "reject"): d["include"] = False
    elif a.action == "rename": d["name"] = a.value
    log_decision(a, p, a.clip, a.action, reason=a.reason, scope=a.scope, value=a.value)
    save(a, p); print("logged", a.action, a.clip)


# ---------------------------------------------------------------- xml (FCP7 xmeml v4, confirmed importing in Premiere)
def build_xml(a, p, out, xd=None):
    xd = xd or out  # videos are referenced in `out`; the two XML files are written to `xd`
    fps = round(p["fps"]); rate = f"<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>"
    W, H, SRATE = p["width"], p["height"], p["sample_rate"]
    url = lambda x: "file://localhost/" + urllib.parse.quote(str(x).replace("\\", "/")).replace("%3A", "%3a")
    fr = lambda s: round(s * fps)

    def fdef(fid, path, frames):
        return (f'<file id="{fid}"><name>{escape(Path(path).name)}</name><pathurl>{url(path)}</pathurl>{rate}<duration>{frames}</duration>'
                f'<media><video><samplecharacteristics>{rate}<width>{W}</width><height>{H}</height><anamorphicflag>FALSE</anamorphicflag><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></video>'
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

    def seq(sid, name, total, v, a1, a2, mk="", v2=""):
        return (f'<sequence id="{sid}"><name>{escape(name)}</name><duration>{total}</duration>{rate}'
                f'<timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>'
                f'<media><video><format><samplecharacteristics>{rate}<width>{W}</width><height>{H}</height><anamorphicflag>FALSE</anamorphicflag><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>'
                f'<track>{v}</track>{"<track>" + v2 + "</track>" if v2 else ""}</video><audio><track>{a1}</track><track>{a2}</track></audio></media>{mk}</sequence>')

    wrap = lambda s: '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">' + s + "</xmeml>"
    names = [c for c in p["resolved"] if p["decisions"].get(c, {}).get("include", True)]
    seqs, spans = [], []
    for n, c in enumerate(names, 1):
        f = out / f"{eff_name(p, c)}.mp4"
        segs = eff_segs(p, c)
        spans += [(fr(s), fr(e), n, eff_name(p, c), i) for i, (s, e) in enumerate(segs, 1)]
        if not f.exists(): continue
        frames = fr(probe(f)["duration"])
        v, a1, a2 = trio(f"c{n}", 1, eff_name(p, c), f"file-c{n}", fdef(f"file-c{n}", f, frames), frames, 0, 0, frames)
        t, mk = 0, ""
        for i, (s, e) in enumerate(segs, 1):
            if i > 1: mk += f'<marker><comment>source {mt(s)}-{mt(e)}</comment><name>Join {i - 1}-{i}</name><in>{t}</in><out>-1</out></marker>'
            t += fr(e - s)
        seqs.append(seq(f"c{n}", eff_name(p, c), frames, v, a1, a2, mk))
    (xd / "Cut clips.xml").write_text(wrap("".join(seqs)), encoding="utf-8")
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


# ---------------------------------------------------------------- export
def card_title(p, c):  # what the title card says (the same text the video file is named after, without the characters Windows does not allow)
    return raw_name(p, c)


def card_icon(p, c, src=None):
    """Your choice ('none' = no icon, an image file); otherwise the tool speaker talks about most that has an icon file in Footages. src = (words, cues)."""
    d = p["decisions"].get(c, {}).get("icon")
    if d: return None if d == "none" else d
    if src is None: return None
    import icons
    return icons.auto(p, c, *src)


def card_opts(p, c):  # icon size (fraction of the frame width), and how far it is moved sideways / up-down (fractions of the frame)
    return cdef(p, c, "isize", .28), cdef(p, c, "ix", 0.0), cdef(p, c, "iy", 0.0), cdef(p, c, "isx", 1.0), cdef(p, c, "isy", 1.0)


def write_titles(p, out):
    """Shorts need no SRT; they need the list of titles (the clip names) to paste into the post or the title card."""
    names = [" ".join(card_title(p, c).split()) for c in p["resolved"] if p["decisions"].get(c, {}).get("include", True)]  # one line each, even when the card has two
    (out / "Shorts titles.txt").write_text("\n".join(f"{i}. {n}" for i, n in enumerate(names, 1)) + "\n", encoding="utf-8")


def burn(p, c):  # a Short's title card is burned into the exported video unless it is switched off in the Title tab
    return p["mode"] == "vertical" and p["decisions"].get(c, {}).get("card", True)


def cdef(p, c, k, t):
    """One title card setting: the clip's own value, else the stream's default (the "Make default" button), else the template value t."""
    v = p["decisions"].get(c, {}).get(k)
    if v is None: v = (p.get("card_default") or {}).get(k)
    return t if v is None else v


def card_move(p, c):  # where the whole card sits: moved from the template position, as fractions of the frame width / height
    return cdef(p, c, "cx", 0.0), cdef(p, c, "cy", 0.0)


def card_scale(p, c): return cdef(p, c, "cs", 1.0)  # size of the whole card, kept at its top centre


def blurs(p, c):  # blur boxes hiding private details: [{x, y, w, h, s}], all as fractions of the frame (x, y = top left), s = strength 1-100
    return p["decisions"].get(c, {}).get("blurs") or []


def blur_graph(p, c, src="v0"):
    """ffmpeg filters that blur this clip's boxes on the video stream `src` (before the title card goes on). Returns (filter text to append, label of the result).
    A box with t0/t1 (source seconds of the segment it was made for) is only blurred while that part plays; without them, the whole clip.
    Strength s is a gaussian sigma of s/100 * 4% of the frame height; feather f (0-100) fades the edge over up to half the box's short side. The preview uses the same rules."""
    vw, vh = p["width"], p["height"]; g, cur, n = "", src, 0
    segs, offs, o = eff_segs(p, c), [], 0.0
    for s, e in segs: offs.append(o); o += e - s  # where each segment starts in the exported clip
    for b in blurs(p, c):
        en = ""
        if b.get("t0") is not None:
            win = [(max(0.0, offs[i] - .08), offs[i] + e - s + .08) for i, (s, e) in enumerate(segs) if min(e, b["t1"]) - max(s, b["t0"]) > .1]  # every segment the box overlaps, whole, plus a safety margin of 2 frames each side, so a trimmed or rounded edge can never show an unblurred frame (the margin may blur a frame of the neighbouring part)
            if not win: continue  # its segment was cut away
            en = ":enable='" + "+".join(f"between(t,{x:.3f},{z:.3f})" for x, z in win) + "'"
        x, y = int(round(b["x"] * vw)) // 2 * 2, int(round(b["y"] * vh)) // 2 * 2
        w, h = max(2, min(int(round(b["w"] * vw)), vw - x) // 2 * 2), max(2, min(int(round(b["h"] * vh)), vh - y) // 2 * 2)
        sg, fe = max(1.0, b["s"] / 100 * .04 * vh), (b.get("f") or 0) / 100 * min(w, h) / 2
        # the soft edge is a mask drawn ONCE (one frame, then repeated): a per-pixel filter on every frame made exports run at a third of real time
        if fe >= 1:
            mask = (f";color=c=white:s={w}x{h}:r=30,format=gray,trim=end_frame=1,geq=lum='255*min(1,min(X+.5,W-X-.5)/{fe:.2f})*min(1,min(Y+.5,H-Y-.5)/{fe:.2f})',loop=loop=100000:size=1:start=0,setpts=N/30/TB[mk{n}]"
                    f";[kk{n}][mk{n}]alphamerge[bk{n}]")
            g += f";[{cur}]split[bb{n}][bc{n}];[bc{n}]crop={w}:{h}:{x}:{y},gblur=sigma={sg:.1f}:steps=2{en},format=yuv420p[kk{n}]{mask};[bb{n}][bk{n}]overlay={x}:{y}:shortest=1{en}[bl{n}]"
        else:
            g += f";[{cur}]split[bb{n}][bc{n}];[bc{n}]crop={w}:{h}:{x}:{y},gblur=sigma={sg:.1f}:steps=2{en}[bk{n}];[bb{n}][bk{n}]overlay={x}:{y}{en}[bl{n}]"
        cur = f"bl{n}"; n += 1
    return g, cur


def vol(p, c):  # loudness of the clip in the export, 1 = as recorded (set with the volume slider under the preview)
    v = p["decisions"].get(c, {}).get("vol"); return 1.0 if v is None or abs(v - 1) < .005 else float(v)


def clip_key(p, c, enc):  # same key = same cut from the same file made the same way (enc = True/False for GPU/CPU encode, "copy" for no re-encode): nothing to redo
    d = p["decisions"].get(c, {}); card = [card_title(p, c), d.get("icon"), card_opts(p, c), card_move(p, c), card_scale(p, c), d.get("cardsec") or 0] if burn(p, c) else None  # a changed title, icon or position means a new burn
    k = [eff_segs(p, c), p["source"], os.path.getsize(p["source"]), enc] + ([card] if card else []) + ([["vol", vol(p, c)]] if vol(p, c) != 1 else []) + ([["blur", blurs(p, c)]] if blurs(p, c) else [])  # unchanged clips keep their old key
    return hashlib.md5(json.dumps(k, sort_keys=True).encode()).hexdigest()[:12]


def copy_ok(p, c):  # a stream copy is only possible for a clip that is one piece from start to end: no cut in the middle, nothing joined
    return len(eff_segs(p, c)) == 1 and not burn(p, c) and vol(p, c) == 1 and not blurs(p, c)  # a burned-in title, a changed volume or a blur box needs a re-encode


def keyframe_before(src, t):
    """Time of the last video keyframe at or before t. A stream copy can only start on a keyframe, so it starts this much earlier than asked."""
    for back in (12, 40):
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-read_intervals", f"{max(0, t - back)}%{t + .05}", "-of", "csv=p=0", src])
        ks = [float(x[0]) for x in (l.split(",") for l in out.splitlines()) if len(x) > 1 and "K" in x[1] and x[0] not in ("", "N/A") and float(x[0]) <= t + .02]
        if ks: return max(ks)
    return t


def cmd_export(a):
    p = load(a); proj = pdir(a); out = Path(a.dest) if a.dest else default_dest(a.folder, p.get("mode")); src = p["source"]  # ORIGINAL footage, never the proxy
    out.mkdir(parents=True, exist_ok=True)  # --dest: videos, SRTs and XML go there; project.json stays in the project folder
    want = (json.loads(a.clips) if a.clips.startswith("[") else a.clips.split(",")) if a.clips else None
    fast = set(json.loads(a.copy) if a.copy else [])  # clips to copy without re-encoding (only those that are one piece)
    tcd, xmd = out / "Title cards", out / "XML"
    cues = parse_srt(p["srt"]) if p.get("srt") else []
    done = []
    for c in p["resolved"]:
        if want and c not in want: continue
        if not p["decisions"].get(c, {}).get("include", True): continue
        name, segs = eff_name(p, c), eff_segs(p, c)
        dst = out / f"{name}.mp4"
        use_copy = c in fast and copy_ok(p, c); enc_label = "copy" if use_copy else bool(a.nvenc)
        key = clip_key(p, c, enc_label)
        last = next((h for h in reversed(p["history"]) for x in h["clips"] if x["name"] == name), None)
        if dst.exists() and not a.force and last and any(x["name"] == name and x["key"] == key for x in last["clips"]):
            print(f"skip (unchanged): {name}", flush=True); done.append({"name": name, "key": key, "file": str(dst), "secs": last["clips"][0]["secs"], "enc": enc_label}); continue
        prog = proj / ".cache" / "ffprog.txt"; prog.parent.mkdir(exist_ok=True); prog.write_text("")
        tmp = out / f"{name}.partial.mp4"; early = 0.0
        card_png = None
        if p["mode"] == "vertical":  # the transparent title card: saved beside the videos, and burned into the video when it is switched on
            try:
                import titlecard; wf = proj / ".cache" / "words.json"
                tcd.mkdir(exist_ok=True); card_png = tcd / f"{name} title.png"
                titlecard.save(card_png, card_title(p, c), card_icon(p, c, (json.loads(wf.read_text()) if wf.exists() else [], cues)), *card_opts(p, c))
            except Exception as ex: print(f"title card skipped: {ex}", flush=True); card_png = None
        burn_it = bool(card_png) and burn(p, c)
        print(f"working: {name}|{sum(e - s for s, e in segs):.1f}", flush=True)  # the review screen reads this for its progress bar
        try:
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
                    f.append(f"[{i}:v]setpts=PTS-STARTPTS[v{i}];[{i}:a]asetpts=PTS-STARTPTS,"
                             f"afade=t=in:d=0.03,afade=t=out:st={d - .03:.3f}:d=0.03[a{i}]")
                if burn_it: ins += ["-i", str(card_png)]  # the card is the last input
                fc = ";".join(f) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=1[v0][" + ("a0];[a0]volume=%.3f[a]" % vol(p, c) if vol(p, c) != 1 else "a]")
                full_hd = p["mode"] == "landscape"  # re-encoded landscape clips are 1920x1080, filled edge to edge (stretched horizontally, no black bars); copied clips keep the original size
                bg, vin = blur_graph(p, c); fc += bg  # blur boxes first, so the title card is drawn on top of them
                if full_hd: fc += f";[{vin}]scale=1920:1080,setsar=1[v]"
                elif burn_it:  # overlay the card, scaled to the video, moved by your drag; for the first `cardsec` seconds if set (0 = the whole clip)
                    cx, cy = card_move(p, c); cs = card_scale(p, c); sec = p["decisions"].get(c, {}).get("cardsec") or 0; vw, vh = p["width"], p["height"]
                    fc += (f";[{len(segs)}:v]scale={round(vw * cs)}:{round(vh * cs)},format=rgba[cd];[{vin}][cd]overlay=x={round((vw - vw * cs) / 2 + cx * vw)}:y={round(cy * vh)}" + (f":enable='lt(t,{sec})'" if sec else "") + "[v]")
                else: fc += f";[{vin}]null[v]"
                enc = ["-c:v", "h264_nvenc", "-cq", "19", "-preset", "p2"] if a.nvenc else ["-c:v", "libx264", "-crf", "18", "-preset", "fast"]
                thr = ["-threads", str(a.threads), "-filter_complex_threads", str(a.threads)] if a.threads else []  # fewer threads = quieter fans
                subprocess.run(["ffmpeg", "-v", "error", "-nostats", "-progress", str(prog), "-y", *thr, *ins, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", *enc,
                                "-c:a", "aac", "-b:a", "160k", str(tmp)], check=True)
            o = probe(tmp)
            want_size = (1920, 1080) if (not use_copy and p["mode"] == "landscape") else (p["width"], p["height"])
            assert (o["width"], o["height"]) == want_size, "export size differs from the expected size"
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
        row = {"name": name, "key": key, "file": str(dst), "secs": round(o["duration"], 1), "enc": enc_label}
        if use_copy: row["early"] = round(early, 2)
        if p["mode"] == "landscape" and o["duration"] >= 180 and cues:  # SRT for long clips only
            sc, total = srt_for_clip(cues, segs, eff_idx(p, c), p.get("srt_offset", 0.0))
            write_srt(out / f"{name}.srt", sc)
            row["srt"] = {"cues": len(sc), "words": sum(len(x[2].split()) for x in sc), "first": round(sc[0][0], 2), "last_end": round(sc[-1][1], 2), "clip_len": round(total, 2)}
        print(f"exported: {name}  {o['duration']:.1f}s" + (f"  (no re-encode, starts {early:.2f}s early)" if use_copy else "") + ("  (title burned in)" if burn_it else "") + (f"  ({len(blurs(p, c))} blur box{'es' if len(blurs(p, c)) != 1 else ''})" if blurs(p, c) else "") + (f"  srt {row['srt']['cues']} cues" if "srt" in row else ""), flush=True)
        done.append(row)
    if not a.no_xml and done: xmd.mkdir(exist_ok=True); build_xml(a, p, out, xmd); print("xml written")
    if not done: return print("nothing to export")
    p = load(a)
    if p["mode"] == "vertical": write_titles(p, out)
    p["history"].append({"time": now(), "source": src, "settings": ("nvenc" if a.nvenc else "libx264 crf18") + (f" + {sum(1 for x in done if x.get('enc') == 'copy')} no re-encode" if any(x.get("enc") == "copy" for x in done) else ""), "clips": done, "dest": str(out)})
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
    for n, fn, ex in (("new", cmd_new, ["--srt"]), ("prepare", cmd_prepare, ["--no-proxy"]), ("resolve", cmd_resolve, ["--only"]), ("sheet", cmd_sheet, []),
                      ("export", cmd_export, ["--clips", "--force", "--no-xml", "--nvenc", "--threads", "--dest", "--copy"]), ("decide", cmd_decide, []), ("proxy", cmd_proxy, []), ("transcribe", cmd_transcribe, [])):
        s = sp.add_parser(n); s.set_defaults(fn=fn); s.add_argument("folder"); s.add_argument("--out")
        for e in ex: s.add_argument(e, **({"action": "store_true"} if e in ("--force", "--no-xml", "--nvenc", "--no-proxy") else {"type": int, "default": 0} if e == "--threads" else {}))
        if n == "decide":
            s.add_argument("clip"); s.add_argument("action"); s.add_argument("--reason"); s.add_argument("--scope"); s.add_argument("--value")
    a = ap.parse_args()
    if a.fn is cmd_export: a.nvenc = True
    a.fn(a)


if __name__ == "__main__":
    main()
