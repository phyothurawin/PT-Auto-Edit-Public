#!/usr/bin/env python
"""Change only the titles of the Shorts of a project. The cuts, approvals, icons, blur boxes and positions stay.

  python retitle.py <stream folder> --export          write Clips\\titles_request.json (what to give ChatGPT, with the SRT)
  python retitle.py <stream folder> titles.json       apply ChatGPT's answer
  python retitle.py <stream folder> titles.json --check   only check it, change nothing

titles.json is {"<clip key>": "<new title>", ...}. The clip key is the exact key written by --export.
Close the clip tool's tab (or at least do not edit that stream) while this runs, then reopen the project.
Then Export: clips whose title changed are re-made (the title is burned in and names the file); the others are skipped.
"""
import argparse, json, shutil, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip


def ns(folder):
    return argparse.Namespace(folder=folder, out=str(Path(folder) / "Clips"))


def stamp(sec):
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def export(a):
    p = clip.load(a)
    rows = {}
    for c in p["resolved"]:
        if not p["decisions"].get(c, {}).get("include", True): continue
        segs = clip.eff_segs(p, c)
        if not segs: continue
        rows[c] = {"current_title": clip.raw_name(p, c), "starts_at": stamp(segs[0][0]), "length_seconds": round(sum(e - s for s, e in segs), 1)}
    out = clip.pdir(a) / "titles_request.json"
    out.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(rows)} clips -> {out}")


def apply_titles(a, new, write=True, *, project=None):
    """Set the titles in `new` ({clip key: title}). Returns [(clip key, old title, new title)] for the titles that change, plus warnings.
    Raises ValueError (with a plain message) and changes nothing when the answer cannot be used."""
    p = clip.load(a) if project is None else project
    if not isinstance(new, dict) or not new or not all(isinstance(v, str) and v.strip() for v in new.values()):
        raise ValueError('The file must look like {"clip key": "new title", ...} with a title for each key.')
    unknown = [k for k in new if k not in p["resolved"]]
    if unknown: raise ValueError("These keys are not clips of this project (copy them exactly from titles_request.json): " + "; ".join(unknown[:5]))
    final = {c: clip.raw_name(p, c) for c in p["resolved"]}
    final.update({k: v.strip() for k, v in new.items()})
    seen, filenames, dup = {}, {}, []
    for c, t in final.items():
        if not p["decisions"].get(c, {}).get("include", True): continue
        k = "".join(char for char in t.casefold() if char.isalnum()) or t.casefold()
        if k in seen: dup.append(f"'{t}' is used by '{seen[k]}' and '{c}'")
        filename = clip.safe_name(t).casefold()
        if filename in filenames and k not in seen:
            dup.append(f"'{t}' would export to the same filename as '{final[filenames[filename]]}'")
        seen[k] = filenames[filename] = c
    if dup: raise ValueError("Two clips would have the same title: " + "; ".join(dup[:4]))
    used = {clip.tkey(t) for t in clip.used_titles(a)}
    own = {clip.tkey(clip.raw_name(p, c)) for c in p["resolved"]}
    warn = [f"'{t}' was already used in another project." for t in new.values() if clip.tkey(t) in used and clip.tkey(t) not in own]
    changes = [(k, clip.raw_name(p, k), v.strip()) for k, v in new.items() if v.strip() != clip.raw_name(p, k)]
    if write and changes:
        pj = clip.pdir(a) / "project.json"; (clip.pdir(a) / "backups").mkdir(exist_ok=True)
        shutil.copy(pj, clip.pdir(a) / "backups" / f"project-before-retitle-{time.time_ns()}.json")
        field = "title" if p["mode"] == "vertical" else "name"
        for k, _, t in changes: p["decisions"].setdefault(k, {})[field] = t
        clip.save(a, p)
    return changes, warn


def apply(a, answer, check_only):
    try: changes, warn = apply_titles(a, json.loads(Path(answer).read_text(encoding="utf-8-sig")), write=False)
    except (ValueError, OSError) as e: sys.exit(str(e))
    for w in warn: print("Warning:", w)
    for _, old, new in changes: print(f"  {old!r}  ->  {new!r}")
    if check_only or not changes: return print(f"{len(changes)} title(s) would change." if check_only else "Nothing to change.")
    apply_titles(a, json.loads(Path(answer).read_text(encoding="utf-8-sig")))
    print(f"Changed {len(changes)} title(s). Reopen the project in the tool, then Export.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder"); ap.add_argument("answer", nargs="?"); ap.add_argument("--export", action="store_true"); ap.add_argument("--check", action="store_true")
    x = ap.parse_args(); a = ns(x.folder)
    export(a) if x.export else apply(a, x.answer, x.check) if x.answer else ap.error("give titles.json or --export")
