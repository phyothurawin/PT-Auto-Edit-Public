"""Speech boundaries, clip selection evidence and optional B-roll for Livestream Review."""
from bisect import bisect_left, bisect_right
import math
import re
from pathlib import Path

import broll
import clip
from shot_index import review_footage

GUIDE = """
Choose cuts by comparing plausible openings and endings for the same lesson. Reward the earliest
line that both names the subject and gives a new viewer a reason to listen. Keep the example,
qualification or visible result promised by that opening. Prefer a continuous passage when it
delivers the same idea. Read each join aloud in order; do not splice unrelated claims together.
For each pick add "evidence":{"opening":"short exact quote from its opening","payoff":"short
exact quote from its resolution"}. If two cuts overlap, supply the stronger self-contained cut.
For screen demonstrations mark demo=true. A spoken 'watch this' is setup; preserve the result.
"""

BROLL_GUIDE = """
Provide up to two supported placements in a Short. Use "visual_spots":[] when leaving the original picture in place.
For each spot give {"anchor":"4–8 exact spoken words","at":95.2,"seconds":3,
"purpose":"action","show":"what the viewer should see","file":"exact catalog filename"}.
Allowed purposes are action, comparison and result. Times are original source seconds.
"""


def normalized(text):
    return [token for w in str(text).split() if (token := clip.norm(w))]


def contains(words, phrase):
    size = len(phrase)
    return size >= 2 and any(words[i:i+size] == phrase for i in range(len(words)-size+1))


def rank_pick(row, words):
    _, _, item = row
    segments = item["segments"]
    proof = item.get("evidence")
    proof = proof if isinstance(proof, dict) else {}

    def excerpt(left, right):
        i = bisect_left(words, left, key=lambda w: w[1])
        j = bisect_right(words, right, key=lambda w: w[1])
        return [clip.norm(w[0]) for w in words[i:j]]
    a, b = segments[0][1], segments[0][3]
    c, d = segments[-1][1], segments[-1][3]
    opening = contains(excerpt(max(0, a-.5), min(b, a+8)), normalized(proof.get("opening", "")))
    payoff = contains(excerpt(max(c, d-20), d+.5), normalized(proof.get("payoff", "")))
    return (opening+payoff, payoff, -len(segments))


def alternatives(payload, words, audio, spoken):
    """Return SRT word indices that have a matching phrase and a measured acoustic break."""
    if not payload["issues"] or not spoken:
        return
    from speech_ending import ending
    for window in payload["segments"]:
        left, right = window["keep"]
        window_end = min(len(words), window["base"]+len(window["words"]), right+26)
        options = []
        for i in range(max(left+3, right-25, window["base"]), window_end):
            word_end = words[i][2]
            if i == right or abs(word_end-words[right][2]) > 9:
                continue
            phrase = [clip.norm(w[0]) for w in words[i-2:i+1]]
            start = bisect_left(spoken, word_end-3.5, key=lambda w: w[1])
            stop = bisect_right(spoken, word_end+4., key=lambda w: w[1])
            nearby = spoken[start:stop]
            hits = [j for j in range(2, len(nearby)-1)
                    if [clip.norm(w[0]) for w in nearby[j-2:j+1]] == phrase]
            if len(hits) != 1:
                continue
            j = hits[0]
            edge, following = nearby[j][2], nearby[j+1][1]
            if following-edge < .38:
                continue
            _, issue = ending(audio, clip.SR, edge, following)
            if not issue:
                options.append(i)
        if options:
            window["settled_end_words"] = sorted(options, key=lambda i: abs(i-right))[:4]


NOISE = set("a an and as at be by for from he in into is it its jon livestream of on or the their this to with shows showing screen screenshot video clip footage stock example action result tool".split())


def labels(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - NOISE


def place_broll(spots, words, cuts, files, descriptions, opening, blocked=(), *, visually_verified=False):
    """Anchor to final kept words. Only exact local assets with contextual support can play."""
    if not isinstance(spots, list):
        return []
    kept, families = [], set()
    for spot in spots:
        if len(kept) == 2:
            break
        if not isinstance(spot, dict) or spot.get("purpose") not in ("action", "comparison", "result"):
            continue
        file, show, anchor = (spot.get(k) for k in ("file", "show", "anchor"))
        if not all(isinstance(v, str) and v.strip() for v in (file, show, anchor)):
            continue
        phrase = normalized(anchor)
        if file not in files or not 3 <= len(phrase) <= 10 or broll.family(file) in families:
            continue
        keywords = labels(Path(file).stem + " " + descriptions.get(file, ""))
        if not visually_verified and not keywords & labels(show):
            continue
        try:
            hint, length = float(spot["at"]), float(spot.get("seconds", 3))
        except (TypeError, ValueError, KeyError):
            continue
        if not (math.isfinite(hint) and math.isfinite(length)):
            continue
        i = bisect_left(words, hint-3, key=lambda w: w[1])
        j = bisect_right(words, hint+3, key=lambda w: w[1])
        hits = [idx for idx in range(i, j) if [clip.norm(w[0]) for w in words[idx:idx+len(phrase)]] == phrase]
        if len(hits) != 1:
            continue
        idx = hits[0]
        start, last = words[idx][1], words[idx+len(phrase)-1][2]
        part = next((k for k, (s, e) in enumerate(cuts) if s <= start and last <= e), None)
        if part is None:
            continue
        at = sum(b-a for a, b in cuts[:part])+start-cuts[part][0]
        if at < max(1.5, opening):
            continue
        stop = min(start+min(5, max(2, length)), cuts[part][1]-(1.5 if part == len(cuts)-1 else 0))
        if stop-start < 2 or any(start < b and a < stop for a, b in blocked):
            continue
        if any(start < s["end"] and s["start"] < stop for s in kept):
            continue
        kept.append(dict(file=file, anchor=anchor, start=round(start, 3), end=round(stop, 3), why=show))
        families.add(broll.family(file))
    return kept


def coverr_candidates(spots, words, cuts, files, notes, opening, blocked, cache, progress):
    """Check timing before looking online. Download at most two missing shots for visual review."""
    import json
    import subprocess
    import stock_broll
    from shot_index import digest, store_file

    candidates, queries, skipped = [], {}, []
    available = files.copy()
    for spot in spots if isinstance(spots,list) else ():
        if not isinstance(spot,dict):
            continue
        name = spot.get("file")
        if isinstance(name,str) and name in files:
            candidates.append(spot)
            continue
        query = spot.get("stock_query")
        if not isinstance(query,str) or not query.strip():
            continue
        query = " ".join(query.split()[:12])[:120]
        marker = "stock-query-"+digest(query)
        available[marker] = marker
        queries[marker] = query
        candidates.append({**spot,"file":marker})
    timed = place_broll(candidates,words,cuts,available,notes,opening,blocked,visually_verified=True)
    results = []
    for spot in timed:
        query = queries.get(spot["file"])
        if query:
            path = cache/("coverr-choice-"+digest(query)+".json")
            try:
                if path.is_file():
                    video_id = json.loads(path.read_text(encoding="utf-8"))["id"]
                else:
                    progress("Searching Coverr for "+query)
                    options = stock_broll.search(query)
                    if not options:
                        skipped.append({"file":query,"reason":"No matching free Coverr footage."})
                        continue
                    best = max(options,key=lambda row:len(labels(row["title"]) & labels(query+" "+spot["why"])))
                    video_id = best["id"]
                progress("Preparing Coverr footage for visual review")
                row = stock_broll.acquire(video_id)
                store_file(path,json.dumps({"id":video_id}).encode())
                spot = {**spot,"file":row["name"],"stockSource":row["source"]}
            except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError) as exc:
                skipped.append({"file":query,"reason":"Coverr unavailable. "+str(exc)[:160]})
                continue
        if not any(s["file"]==spot["file"] for s in results):
            results.append(spot)
    return results,skipped
