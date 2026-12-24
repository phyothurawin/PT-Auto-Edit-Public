"""B-roll: short official animation videos (a tool's own promo clip) that play as a smaller card in the middle of a Short while speaker talks about that tool.
The files are in the B-Roll folder; what speaker has to say for one is its file name: "Claude Code Desktop.mp4" plays when "claude", "code" and "desktop" are all said in the same line."""
import hashlib, json, math, os, re
from pathlib import Path
from tempfile import NamedTemporaryFile
import clip, icons
from pt_shared import editor_instructions

FOLDER = Path(os.environ.get("CLIP_BROLL", clip.HERE / "B-Roll"))
EXT = (".mp4", ".mov", ".webm", ".mkv", ".png", ".jpg", ".jpeg", ".webp")  # videos, and pictures (a picture stays still for as long as its card shows)
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
SKIP = {"official", "animation", "video", "broll", "roll", "b", "intro", "clip", "promo"}  # file-name words that are not said
LINE = 4.0  # words said within this many seconds of each other are "the same line"
MIN, MAX, TAIL = 2.0, 5.0, 1.2  # the card plays from the first of the words to TAIL seconds after the last, kept between MIN and MAX seconds
LEN = {}  # file -> (modified time, seconds)
ALIASES = FOLDER / "aliases.json"  # {"misspellings": {"cloud code": "claude code", ...}}: what Whisper writes -> what speaker said (whole phrases, so a plain "cloud" is left alone)
NOTE = "What Whisper writes when it mishears a name, and what speaker really said. Whole phrases only, so the ordinary word 'cloud' is not turned into 'claude'. B-roll files are matched on the right-hand side, written as the words in the file name. Edit, save, then reload the page."
DEFAULT_MISSPELLINGS = {"cloud code": "claude code", "clod code": "claude code", "cloud desktop": "claude desktop", "clod desktop": "claude desktop", "cloud in terminal": "claude in terminal",
                        "grokbot": "grok bot", "grokbots": "grok bot", "grock bot": "grok bot", "grog bot": "grok bot", "grok pot": "grok bot", "groc bot": "grok bot"}


def assets():
    """Local media keyed by its exact filename, also used by imported plans."""
    import stock_broll
    files = {row["name"]:row["file"] for row in stock_broll.catalog()}
    if FOLDER.is_dir():
        files.update({f.name:str(f) for f in sorted(FOLDER.iterdir()) if f.is_file() and f.suffix.lower() in EXT})
    return files


def media_file(file):
    """Check supported footage paths, including files picked outside the B-roll library."""
    path = Path(file)
    return path.suffix.lower() in EXT and path.is_file()


VARIANT_SUFFIX = re.compile(r"\s*\(\s*\d+\s*\)$|(?<=[^\W\d_])\s*\d{1,2}$")


def base_name(file):
    stem = Path(file).stem.strip()
    return VARIANT_SUFFIX.sub("", stem).strip() or stem


def family(file):
    return re.sub(r"\s+", "", base_name(file).casefold())


def variant_groups(files):
    groups = {}
    for file in sorted(files, key=lambda f: (base_name(f) != Path(f).stem.strip(), f.casefold(), f)):
        groups.setdefault(family(file), []).append(file)
    return groups


def pick_variant(p, c, choices):
    """Draw a stable variation for this clip so a preview and its export use the same take."""
    seed = f"{p['source']}\0{c}\0"
    return max(choices, key=lambda file: hashlib.sha256((seed + Path(file).name).encode()).digest(), default=None)


def catalog_metadata():
    try: settings = json.loads(ALIASES.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError): return {}
    return settings if isinstance(settings, dict) else {}


def descriptions():
    """Optional descriptions in aliases.json for editorial selection, keyed by filename."""
    out = catalog_metadata().get("descriptions")
    import stock_broll
    notes = {row["name"]:row["source"]["title"] for row in stock_broll.catalog()}
    if isinstance(out,dict):
        notes.update({k:v for k,v in out.items() if isinstance(v,str)})
    return notes


def library_entries(files):
    """One catalog entry per group of interchangeable shots."""
    named_categories = catalog_metadata().get("categories", {})
    categories = {file: label for label, members in named_categories.items() if isinstance(members, list)
                  for file in members if isinstance(file, str)} if isinstance(named_categories, dict) else {}
    rows = [(categories.get(group[0], "Other footage"), group[0], group) for group in variant_groups(files).values()]
    return sorted(rows, key=lambda row: (row[0] == "Other footage", row[0].casefold(), row[1].casefold()))


def chatgpt_rules(files):
    """Copy-ready B-roll instructions and one filename per group."""
    lines = [
        "## B-roll for Shorts",
        'Add a "broll" array to each Short in plan.json. Use [] when no shot adds value.',
        editor_instructions.value("broll"),
        'Use a listed filename exactly as written. Each catalog entry represents one shot or group. The Clip Tool chooses a variation when a group has multiple takes. Use each shot or group at most once per Short. Avoid overlapping placements.',
        'Use original livestream seconds for "start", within a kept section. Set "end" to start plus the intended on-screen duration. The shot can continue across cuts. Optional "anchor" is 4-8 exact SRT words where the shot starts.',
        'Entry format: {"file": "filename from the catalog", "start": 132.4, "end": 135.4, "anchor": "exact words from the SRT"}.',
        '',
    ]
    desc = descriptions()
    previous = None
    for category, name, group in library_entries(files):
        if category != previous:
            lines.extend([f"### {category}"])
            previous = category
        label = json.dumps(name, ensure_ascii=False)
        if len(group) > 1: label += f" ({len(group)} takes)"
        lines.append(f"- {label}" + (f" - {desc[name]}" if name in desc else ""))
    if not files: lines.append('No media in the B-roll folder. Use "broll": [] for each Short.')
    return "\n".join(lines)


def save_descriptions(changes):
    """Update the supplied filenames without touching aliases or other descriptions."""
    if not isinstance(changes, dict) or any(not isinstance(value, str) for value in changes.values()):
        raise ValueError("Each B-roll description must be text.")
    if not changes: return
    if changes.keys() - assets().keys():
        raise ValueError("The B-roll files changed. Refresh the list and try again.")
    try:
        settings = json.loads(ALIASES.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        settings = {"note": NOTE, "misspellings": DEFAULT_MISSPELLINGS}
    except ValueError:
        raise ValueError("The B-Roll aliases.json file could not be read. Correct its JSON before saving descriptions.") from None
    if not isinstance(settings, dict) or not isinstance(settings.get("descriptions", {}), dict):
        raise ValueError("The B-Roll aliases.json file has an invalid descriptions section.")
    saved = settings.setdefault("descriptions", {})
    for file, value in changes.items():
        value = " ".join(value.split())
        if value: saved[file] = value
        else: saved.pop(file, None)
    temp = NamedTemporaryFile(mode="w", dir=ALIASES.parent, encoding="utf-8", delete=False)
    try:
        with temp:
            json.dump(settings, temp, indent=1, ensure_ascii=False)
            temp.write("\n")
        os.replace(temp.name, ALIASES)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def plan_entries(entries, files, mode):
    """Read optional Shorts directions. Blank lists deliberately turn off name matching."""
    if not isinstance(entries, list):
        raise ValueError('"broll" must be a list. Use [] when no shot fits.')
    if entries and mode != "vertical":
        raise ValueError('"broll" directions are supported for vertical Shorts.')
    cards, seen = [], set()
    names = {name.casefold(): name for name in files}
    for i, entry in enumerate(entries, 1):
        label = f"B-roll #{i}"
        if not isinstance(entry, dict):
            raise ValueError(f'{label}: expected an object with "file", "start" and "end".')
        file = entry.get("file")
        if not isinstance(file, str) or file.casefold() not in names:
            raise ValueError(f'{label}: {file!r} is not an exact filename in the B-Roll folder. Use a filename from the ChatGPT instruction.')
        if file not in files: file = names[file.casefold()]
        try:
            start = round(clip.to_sec(entry["start"]), 2)
            end = round(clip.to_sec(entry["end"]), 2)
        except (KeyError, ValueError, OverflowError):
            raise ValueError(f'{label}: "start" and "end" must be livestream times in seconds.') from None
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            raise ValueError(f"{label}: use finite, nonnegative times with the end after the start.")
        anchor = entry.get("anchor", "")
        if not isinstance(anchor, str):
            raise ValueError(f'{label}: "anchor" must be a transcript phrase.')
        key = family(file)
        if key in seen: continue
        seen.add(key)
        cards.append({"file": file, "start": start, "end": end, "anchor": anchor.strip()})
    return cards


def rules():
    """[(spoken tokens, meant tokens)], the longest first, from aliases.json (made with the defaults the first time)."""
    if not ALIASES.exists() and FOLDER.is_dir():
        ALIASES.write_text(json.dumps({"note": NOTE, "misspellings": DEFAULT_MISSPELLINGS}, indent=1, ensure_ascii=False), encoding="utf-8")
    try: m = json.loads(ALIASES.read_text(encoding="utf-8")).get("misspellings", {}) if ALIASES.exists() else {}
    except ValueError: m = {}
    return sorted(((icons.norm(a).split(), icons.norm(b).split()) for a, b in m.items() if icons.norm(a).strip() and icons.norm(b).strip()), key=lambda r: -len(r[0]))


def fix(toks):
    """The word list with the misspelled phrases put right; the words of a replacement share the time of the phrase they replace."""
    rs, out, i = rules(), [], 0
    while i < len(toks):
        x = toks[i]
        r = next((r for r in rs if x and all(i + k < len(toks) and toks[i + k] and toks[i + k][0] == w for k, w in enumerate(r[0]))), None) if x else None
        if not r: out.append(x); i += 1; continue
        last = toks[i + len(r[0]) - 1]; n = len(r[1]); span = last[3] - x[1]
        out += [(w, x[1] + span * k / n, x[2], x[1] + span * (k + 1) / n, x[4]) for k, w in enumerate(r[1])]; i += len(r[0])
    return out


def is_image(f): return Path(f).suffix.lower() in IMAGES


def seconds(f):
    if is_image(f): return 1e9  # a picture lasts as long as it is asked to
    m = os.path.getmtime(f)
    if LEN.get(f, (0, 0))[0] != m: LEN[f] = (m, clip.probe_len(f))
    return LEN[f][1]


SHAPE = {}  # file -> (modified time, width, height)


def shape(f):
    """(width, height) of a B-roll video, as it is shown (turned when the file says so)."""
    m = os.path.getmtime(f)
    if SHAPE.get(f, (0,))[0] != m:
        st = json.loads(clip.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation", "-of", "json", str(f)]))["streams"][0]
        w, h = st["width"], st["height"]
        if any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in st.get("side_data_list", [])): w, h = h, w
        SHAPE[f] = (m, w, h)
    return SHAPE[f][1:]


def find(p, c, words, used=(), skip=()):
    """Where a B-roll card plays in a clip: [{"t": clip second, "src": source second, "dur", "file", "name"}], earliest first. A file plays at most once in a clip, cards never overlap
    (the one with more words wins: "Claude Code Desktop" before "Claude Code"). The shot can continue over cuts in the same Short."""
    files = assets()
    toks = fix(icons.tokens(p, c, words)) if words else []
    if not files or not toks: return []
    skipped = {family(f) for f in skip}
    cat = []
    for key, group in variant_groups(files).items():
        if key in skipped: continue
        tokens = icons.norm(re.sub(r"([a-z])([A-Z])", r"\1 \2", base_name(group[0]))).split()
        ws = list(dict.fromkeys(w for w in tokens if w not in SKIP and not w.isdigit()))
        file = pick_variant(p, c, (files[name] for name in group if files[name] not in used))
        if file and ws: cat.append((file, ws))
    out = []
    length = sum(e - s for s, e in clip.eff_segs(p, c))
    for f, ws in sorted(cat, key=lambda kv: -len(kv[1])):
        for i, x in enumerate(toks):
            if not x or x[0] not in ws: continue
            first = {}
            for y in toks[i:]:
                if not y or y[1] - x[1] > LINE: break
                if y[0] in ws and y[0] not in first: first[y[0]] = y
            if len(first) < len(ws): continue
            t, end = x[1], max(y[3] for y in first.values())
            dur = min(max(MIN, min(MAX, end - t + TAIL)), length - t, seconds(f))
            if dur < 1 or any(t < o["t"] + o["dur"] and o["t"] < t + dur for o in out): continue
            out.append({"t": round(t, 2), "src": round(x[2], 2), "dur": round(dur, 2), "file": f, "name": Path(f).stem}); break
    return sorted(out, key=lambda o: o["t"])
