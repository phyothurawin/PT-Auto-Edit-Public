"""Finds the tool icons a clip's speech calls for. Icons are the image files in the Footages folder; what speaker says for each is derived from the file name
(FireCrawl.png -> "firecrawl", "fire crawl") plus anything listed in icon-aliases.json. A tool he mentions that has no icon file is reported, never guessed."""
import json, os, re
from pathlib import Path
import clip

FOLDER = Path(os.environ.get("CLIP_ICONS", str(Path.home() / "Pictures" / "PT Auto Edit" / "Icons")))
CFG = clip.HERE / "icon-aliases.json"
norm = lambda t: " " + re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() + " "


def config():
    return json.loads(CFG.read_text(encoding="utf-8")) if CFG.exists() else {"aliases": {}, "ignore": [], "known": []}


def auto_forms(stem):
    """File name -> spoken forms: camelCase and separators split, 'icon'/'logo'/digits dropped; both 'firecrawl' and 'fire crawl'."""
    parts = [p for p in re.split(r"[\s_\-.]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", stem)) if p and p.lower() not in ("icon", "logo", "image") and not p.isdigit()]
    return {" ".join(parts).lower(), "".join(parts).lower()} - {""}


def catalog():
    """{file path: [spoken forms]} for every image in the Footages folder that is not ignored."""
    cfg, out = config(), {}
    if not FOLDER.is_dir(): return out
    for f in sorted(FOLDER.iterdir()):
        if f.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp") or f.stem.lower() in {i.lower() for i in cfg["ignore"]}: continue
        al = next((v for k, v in cfg["aliases"].items() if k.lower() == f.stem.lower()), None)
        out[str(f)] = sorted({norm(x).strip() for x in (al if al is not None else auto_forms(f.stem))})
    return out


def clip_text(p, c, words, cues):
    """What is said inside the kept parts of a clip."""
    segs = clip.eff_segs(p, c); inside = lambda m: any(s <= m <= e for s, e in segs)
    if words: return " ".join(w[0] for w in words if inside((w[1] + w[2]) / 2))
    return " ".join(clip.clean(t) for a, b, t in cues if inside((a + b) / 2))


def detect(text):
    """-> [{tool, file|None, count}] most mentioned first. Tools without an icon file come from the 'known' list in icon-aliases.json."""
    t, found = norm(text), []
    for f, forms in catalog().items():
        n = sum(t.count(" " + x + " ") for x in forms if x)
        if n: found.append({"tool": Path(f).stem, "file": f, "count": n})
    have = {x for fs in catalog().values() for x in fs}
    for k in config()["known"]:  # "label|spoken|spoken": what Whisper writes can differ from the tool's name (n8n is often written "nan")
        label, *forms = k.split("|"); forms = {norm(x).strip() for x in (forms or [label])}
        n = sum(t.count(" " + x + " ") for x in forms)
        if n and not forms & have: found.append({"tool": label, "file": None, "count": n})
    return sorted(found, key=lambda x: -x["count"])


POP_GAP = 6.0  # the same tool pops up at most this often (seconds of the clip): speaker may say a name five times in one sentence


def tokens(p, c, words):
    """What is said inside the kept parts of a clip, word by word: [(token, clip second it starts, source second it starts, clip second it ends, clip second its kept part ends)], with None between kept parts
    so that a name never spans a cut. Needs the word transcript (a subtitle file has no word times)."""
    toks, o = [], 0.0
    for s, e in clip.eff_segs(p, c):
        toks += [(tk, w[1] - s + o, w[1], w[2] - s + o, o + e - s) for w in words if s <= (w[1] + w[2]) / 2 <= e for tk in norm(w[0]).split()] + [None]; o += e - s
    return toks


def mentions(p, c, words, pop_secs):
    """Where speaker says the name of a tool that has an icon file, inside the kept parts of a clip: [{"t": clip second, "src": source second, "file"}].
    The longest name wins ("claude code" before "claude"); a pop-up never starts while another is still showing."""
    cat = catalog(); forms = sorted(((x.split(), f) for f, fs in cat.items() for x in fs if x), key=lambda y: -len(y[0]))
    toks = tokens(p, c, words) if words else []
    if not forms or not toks: return []
    out, last, i = [], {}, 0
    while i < len(toks):
        m = next((y for y in forms if all(i + k < len(toks) and toks[i + k] and toks[i + k][0] == tk for k, tk in enumerate(y[0]))), None)
        if not m: i += 1; continue
        t, src = toks[i][1], toks[i][2]; f = m[1]; i += len(m[0])
        if t - last.get(f, -1e9) < POP_GAP or (out and t < out[-1]["t"] + pop_secs): continue
        last[f] = t; out.append({"t": round(t, 2), "src": round(src, 2), "file": f})
    return out
