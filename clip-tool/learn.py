"""Editorial learning, local and free: counts what Thura decided, proposes changes to Layer 2 (preferences.json), never applies one by itself.
Layer 1 (principles.md) is never read for writing here. Every approved change snapshots preferences.json first (editorial/history/vNNN) so any version can be restored."""
import json, shutil, statistics
from collections import Counter, defaultdict
from pathlib import Path
import clip

MIN = 3  # observations before a pattern is worth proposing
REASON_TEXT = {
    "needs context": "Include more lead-in before the main point so the clip makes sense on its own.",
    "explanation incomplete": "Do not end a clip before the explanation is finished; extend to the closing sentence.",
    "same tool, combine": "Combine clips about the same tool or subject into one.",
    "not useful": "Skip this kind of content; it was judged not useful.",
    "stutter or repeat": "Remove stutters and repeated words inside clips.",
    "filler word (arr, umm)": "Remove filler words (um, uh, arr) inside clips.",
    "starts too late": "Start earlier: include the setup sentence the topic needs.",
    "starts too early": "Start later: skip the lead-in that comes before the point.",
}


def paths():
    ed = clip.ED
    return ed, ed / "proposals", ed / "history", ed / "preferences.json"


def rows():
    f = clip.ED / "decisions.jsonl"
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()] if f.exists() else []


def propose():
    """Recount all decisions and (re)write pending proposals. Approved or rejected ones keep their status."""
    ed, pdir, _, prefs_f = paths(); pdir.mkdir(exist_ok=True)
    R = rows(); notes = {}
    for r in R:
        if r["action"] == "note" and r.get("value"): notes[(r["project"], r["clip"])] = r["value"]
    found = {}

    def add(key, scope, text, hits):
        streams = len({h["project"] for h in hits})
        found[key] = {"id": key, "scope": scope, "text": text, "n": len(hits), "streams": streams,
                      "confidence": "high" if streams >= 3 else "medium" if streams == 2 else "low",
                      "examples": [{"time": h["time"], "clip": h["clip"], "action": h["action"], "reason": h.get("reason"), "scope_chip": h.get("scope"),
                                    "change": f"{h.get('length_before')} → {h.get('length_after')} s"} for h in hits[-6:]],
                      "notes": [{"clip": h["clip"], "text": notes[(h["project"], h["clip"])]} for h in hits[-6:] if (h["project"], h["clip"]) in notes][:4]}

    by_kind = defaultdict(list)
    for r in R: by_kind[r.get("kind") or "all"].append(r)
    for kind, rs in by_kind.items():
        label = "" if kind == "all" else kind.replace("_", " ") + " "
        for edge, field, up, down in (("start", "ds", "later", "earlier"), ("end", "de", "later", "earlier")):
            hits = [r for r in rs if r["action"] in ("extend", "shorten") and r.get(field)]
            vals = [r[field] for r in hits]
            if len(vals) >= MIN:
                pos = sum(v > 0 for v in vals) / len(vals)
                if pos >= .7 or pos <= .3:
                    med = statistics.median(vals)
                    add(f"{edge}-{kind}-{'later' if med > 0 else 'earlier'}", kind, f"Place the {edge} of {label}clips about {abs(med):.1f} s {up if med > 0 else down} than the transcript boundary.", hits)
        for reason, n in Counter(r.get("reason") for r in rs if r.get("reason")).items():
            if n >= MIN and reason in REASON_TEXT: add(f"reason-{kind}-{reason}", kind, REASON_TEXT[reason], [r for r in rs if r.get("reason") == reason])
    for key, pr in found.items():
        f = pdir / f"{key}.json".replace("/", "_")
        old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if old.get("status", "pending") != "pending": continue
        f.write_text(json.dumps({**pr, "status": "pending", "created": old.get("created", clip.now()), "updated": clip.now()}, indent=1, ensure_ascii=False), encoding="utf-8")
    return listing()


def listing():
    ed, pdir, hdir, prefs_f = paths()
    P = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(pdir.glob("*.json"))] if pdir.exists() else []
    V = [json.loads((d / "meta.json").read_text(encoding="utf-8")) | {"v": d.name} for d in sorted(hdir.glob("v*")) if (d / "meta.json").exists()] if hdir.exists() else []
    return {"proposals": [p for p in P if p["status"] == "pending"], "decided": [p for p in P if p["status"] != "pending"],
            "versions": V, "preferences": json.loads(prefs_f.read_text(encoding="utf-8"))["preferences"], "decisions": len(rows())}


def snapshot(label):
    _, _, hdir, prefs_f = paths(); hdir.mkdir(exist_ok=True)
    v = f"v{len(list(hdir.glob('v*'))) + 1:03d}"; d = hdir / v; d.mkdir()
    shutil.copy2(prefs_f, d / "preferences.json"); (d / "meta.json").write_text(json.dumps({"time": clip.now(), "label": label}, ensure_ascii=False), encoding="utf-8")
    return v


def decide_proposal(pid, approve, text=None):
    ed, pdir, _, prefs_f = paths(); f = pdir / f"{pid}.json"
    pr = json.loads(f.read_text(encoding="utf-8"))
    if approve:
        v = snapshot(f"before approving {pid}")  # the state to roll back to
        data = json.loads(prefs_f.read_text(encoding="utf-8")); nid = "P" + str(max(int(p["id"][1:]) for p in data["preferences"]) + 1)
        data["preferences"].append({"id": nid, "scope": pr["scope"], "status": "active", "text": (text or pr["text"]).strip(),
                                    "evidence": [f"proposal {pid}: {pr['n']} decisions in {pr['streams']} stream(s)"]})
        prefs_f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8"); pr["applied_as"] = nid; pr["version_before"] = v
    pr["status"] = "approved" if approve else "rejected"; pr["decided"] = clip.now()
    f.write_text(json.dumps(pr, indent=1, ensure_ascii=False), encoding="utf-8")
    return listing()


def rollback(v):
    _, _, hdir, prefs_f = paths(); src = hdir / v / "preferences.json"
    if not src.exists(): raise ValueError("unknown version")
    snapshot(f"before restoring {v}")  # nothing is lost: the current state becomes a version too
    shutil.copy2(src, prefs_f)
    return listing()
