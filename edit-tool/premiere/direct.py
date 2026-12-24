"""Director: transcript + creative notes -> edit plan for build.py, using Thura's rules (style/STYLE_DNA.md).

    python direct.py words.json creative.json out_dir [--kit kit.json]

words.json    word timings (the transcribe tool's JSON: words with start/end in ticks)
creative.json the choices that need taste, written by Claude or by hand (see PLAN_FORMAT.md):
              hook text, list cards, B-roll picks, punch-in words
Writes out_dir/plan.json and out_dir/captions.srt.

Mechanical rules applied here:
- pauses longer than 0.30 s are cut, keeping 0.10 s before and 0.12 s after speech (jump cuts)
- zooms: his intro zoom-out at 0 s; his section zoom-out right after every list card; punch-ins on chosen words
- sound: drum hit on every card, shutter click on every B-roll start, whoosh into every section zoom
- captions: one UPPERCASE word per caption, hidden while the hook title or a card is on screen
"""
import argparse, json
from pathlib import Path

TPS = 254_016_000_000
GAP, PAD_IN, PAD_OUT = 0.30, 0.10, 0.12


def load_words(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return [{"text": w["text"], "s": w["start"] / TPS, "e": w["end"] / TPS} for w in d["words"]]


def segments(words, total=None):
    segs = []
    cur = [max(0.0, words[0]["s"] - PAD_IN), words[0]["e"] + PAD_OUT]
    for prev, w in zip(words, words[1:]):
        if w["s"] - prev["e"] > GAP:
            segs.append(cur)
            cur = [max(cur[1], w["s"] - PAD_IN), w["e"] + PAD_OUT]
        else:
            cur[1] = w["e"] + PAD_OUT
    segs.append(cur)
    if total:
        segs[-1][1] = min(segs[-1][1], total)
    return [{"in": round(a, 3), "out": round(b, 3)} for a, b in segs if b - a > 0.05]


class Timeline:
    def __init__(self, segs):
        self.segs, self.starts, t = segs, [], 0.0
        for s in segs:
            self.starts.append(t)
            t += s["out"] - s["in"]
        self.length = t

    def at(self, src):
        """Timeline time of a source time (a time inside a cut gap snaps to the next segment)."""
        for s, t0 in zip(self.segs, self.starts):
            if src < s["in"]:
                return t0
            if src <= s["out"]:
                return t0 + src - s["in"]
        return self.length


def find_word(words, text, n=1):
    k = 0
    for i, w in enumerate(words):
        if w["text"].strip(".,!?;:").lower() == text.lower():
            k += 1
            if k == n:
                return i
    raise SystemExit(f"word '{text}' (occurrence {n}) not in the transcript")


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("words"); ap.add_argument("creative"); ap.add_argument("out_dir", type=Path)
    ap.add_argument("--kit", default=str(Path(__file__).with_name("kit.json")))
    a = ap.parse_args()
    kit = json.loads(Path(a.kit).read_text(encoding="utf-8"))
    cr = json.loads(Path(a.creative).read_text(encoding="utf-8"))
    words = load_words(a.words)
    segs = segments(words)
    tl = Timeline(segs)
    fam = cr.get("family", "founder")

    plan = {"name": cr["name"], "template": kit["template_sequence"], "source": cr["source"], "segments": segs,
            "adj_stretch": kit.get("adj_stretch"), "voice_db": kit.get("voice_db", 0), "footage_scale": kit.get("footage_scale"), "zooms": [], "broll": [], "titles": [], "sfx": []}
    hidden = []  # timeline windows where captions are hidden

    def sfx(kind, t):
        s = kit["sfx"][kind]
        plan["sfx"].append({"at": round(max(0.0, t - s["lead"]), 3), "path": s["path"], "in": s["in"], "dur": s["dur"], "db": s.get("db", 0), "kind": kind})

    def zoom(kind, t):
        z = dict(kit["zoom"][kind]); z["at"] = round(t, 3); z["kind"] = kind
        plan["zooms"].append(z)

    # hook title over the first sentence, intro zoom-out under it
    zoom("intro", 0.0)
    if cr.get("hook"):
        h = cr["hook"]
        end_i = find_word(words, h["until_word"], h.get("n", 1)) if h.get("until_word") else None
        dur = (tl.at(words[end_i]["e"]) if end_i is not None else h.get("dur", 2.5))
        plan["titles"].append({"at": 0.0, "dur": round(dur, 3), "mogrt": kit["titles"]["hook"], "texts": h["texts"], "kind": "hook"})
        hidden.append((0.0, dur))
        sfx("pop", 0.0)

    # list cards: full-screen card, drum hit, then the section zoom-out back to the speaker
    for c in cr.get("cards", []):
        i = find_word(words, c["word"], c.get("n", 1))
        t = tl.at(words[i]["s"])
        dur = c.get("dur", 1.3)
        plan["titles"].append({"at": round(t, 3), "dur": dur, "mogrt": kit["titles"]["card"], "texts": c["texts"], "kind": "card", "track": 1})
        hidden.append((t, t + dur))
        sfx("hit", t)
        sfx("whoosh", t + dur)
        zoom("section", t + dur)

    # B-roll picks
    for b in cr.get("broll", []):
        i = find_word(words, b["word"], b.get("n", 1))
        t = tl.at(words[i]["s"]) + b.get("offset", 0.0)
        plan["broll"].append({"at": round(t, 3), "dur": b.get("dur", 1.5), "path": b["path"], "in": b.get("in", 0.0)})
        sfx("shutter", t)

    # punch-ins on chosen words: skipped under B-roll or near another zoom; they hold the zoomed frame
    # until the next jump cut (like his 10 s CamMove clips cut short by the next edit), at most 4 s
    cuts = sorted(set(round(t, 3) for t in tl.starts[1:]))
    for p in cr.get("punch", []):
        i = find_word(words, p["word"], p.get("n", 1))
        t = tl.at(words[i]["s"])
        if any(b["at"] - 0.1 <= t < b["at"] + b["dur"] for b in plan["broll"]):
            continue
        if any(abs(z["at"] - t) < 1.5 for z in plan["zooms"]):
            continue
        nxt = [c for c in cuts if c > t + kit["zoom"]["punch"]["dur"]] + \
              [z["at"] for z in plan["zooms"] if z["at"] > t] + [x["at"] for x in plan["titles"] if x["at"] > t]
        zoom("punch", t)
        plan["zooms"][-1]["until"] = round(min(nxt + [t + 4.0]), 3)

    # music bed
    m = kit["music"].get(fam)
    if m and cr.get("music", True):
        plan["music"] = {"path": m["path"], "in": m.get("in", 0.0), "db": m.get("db", -14)}

    # captions: one word each, upper case, not while a title/card is up
    a.out_dir.mkdir(parents=True, exist_ok=True)
    lines, n = [], 0
    for k, w in enumerate(words):
        t0 = tl.at(w["s"])
        t1 = tl.at(words[k + 1]["s"]) if k + 1 < len(words) else tl.at(w["e"])
        t1 = min(t1, t0 + 1.2)
        if any(h0 - 0.01 <= t0 < h1 for h0, h1 in hidden) or t1 - t0 < 0.03:
            continue
        n += 1
        lines += [str(n), f"{srt_time(t0)} --> {srt_time(t1)}", w["text"].strip(",.!?;:").upper(), ""]
    srt = a.out_dir / "captions.srt"
    srt.write_text("\n".join(lines), encoding="utf-8")
    plan["captions_srt"] = str(srt.resolve())
    (a.out_dir / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    print(f"plan: {len(segs)} segments, {tl.length:.1f} s, {len(plan['zooms'])} zooms, {len(plan['titles'])} titles, "
          f"{len(plan['broll'])} B-roll, {len(plan['sfx'])} SFX, {n} captions -> {a.out_dir / 'plan.json'}")


if __name__ == "__main__":
    main()
