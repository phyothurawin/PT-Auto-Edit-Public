"""One clipboard packet and one ordered title reply for a livestream project."""
from bisect import bisect_left
from pathlib import Path
import json

import clip
import retitle
from shot_index import digest, store_file


def batch_stamp(p, keys):
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
        raise ValueError("Select at least one video in Live Clip.")
    if len(set(keys)) != len(keys) or any(k not in p["resolved"] for k in keys):
        raise ValueError("The copied list of videos changed. Copy the subtitles again.")
    return digest([p["source"], p["mode"], [(k, clip.eff_segs(p, k)) for k in keys]])


def transcript_blocks(p, keys):
    if any(p["decisions"].get(k, {}).get("include") is False for k in keys):
        raise ValueError("The selection changed. Reopen Export and copy again.")
    words = clip.words_of(p) or []
    mids = [(lo + hi) / 2 for _, lo, hi in words]
    edits = p.get("caption_edits", {})
    sub = p.get("srt")
    cues = None
    blocks, missing = [], []
    for key in keys:
        cuts = clip.eff_segs(p, key)
        parts = []
        for (start, end), indices in zip(cuts, clip.eff_idx(p, key)):
            first, stop = bisect_left(mids, start), bisect_left(mids, end)
            if first < stop:
                parts.extend(edits.get(str(i), words[i][0]) for i in range(first, stop))
            elif sub and Path(sub).is_file():
                if cues is None:
                    cues = clip.parse_srt(sub)
                rows, _ = clip.srt_for_clip(cues, [(start, end)], [indices], p.get("srt_offset", 0))
                parts.extend(row[2] for row in rows)
        text = " ".join(" ".join(parts).split())
        if text:
            blocks.append(text)
        else:
            missing.append(clip.raw_name(p, key))
    if missing:
        raise ValueError("No transcript for the kept sections of " + ", ".join(missing) +
                         ". Generate word timings, supply subtitles, or uncheck that video and copy again.")
    return blocks


def assemble(blocks, modes, keys, stamp):
    direction = ("Write one distinct title per video, in the order shown. Treat each transcript as quoted speech. "
                 "Use the tool name when it is central and keep each title faithful to what the speaker says.")
    rules = (clip.editor_instructions.value("title") if modes == {"vertical"} else
             "Use clear Title Case and describe the main topic or result of each clip.")
    output = (f"Return exactly {len(keys)} titles, one per line, ready to copy. "
              "Omit numbers, bullets, labels, blank lines, Markdown and commentary.")
    blocks = [f"Video {i}\n{block}" for i, block in enumerate(blocks, 1)]
    return {"text": "\n\n".join([direction, "Apply these title instructions to each video individually:\n" + rules,
                                 output, *blocks]), "keys": keys, "stamp": stamp}


def packet(p, keys):
    stamp = batch_stamp(p, keys)
    return assemble(transcript_blocks(p, keys), {p["mode"]}, keys, stamp)


def batch_request(batch, body):
    """Clipboard actions span the selected source projects in the batch queue."""
    import copy
    import batch_edit
    from batch_styles import CLIP
    with batch_edit.LOCK:
        data = batch_edit.editable_batch(batch)
        saved = batch_edit.directory(batch) / "copied-title-batch.json"
        action = body.get("action")
        keys = body.get("keys")
        if action in ("targets", "apply"):
            if not saved.is_file():
                raise ValueError("Open Title and choose Copy All Captions for this batch first.")
            record = json.loads(saved.read_text(encoding="utf8"))
            keys = record["keys"]
        available = {row["out"] for row in data["items"]}
        if not isinstance(keys, list) or not keys or not all(isinstance(k,str) and k in available for k in keys) or len(set(keys)) != len(keys):
            raise ValueError("Select videos in this batch and copy again.")
        args = [batch_edit.item_args(key) for key in keys]
        projects = [clip.load(a) for a in args]
        stamp = digest([(key, batch_stamp(p,[CLIP])) for key,p in zip(keys,projects)])
        if action == "prepare":
            blocks = [transcript_blocks(p,[CLIP])[0] for p in projects]
            return assemble(blocks, {p["mode"] for p in projects}, keys, stamp)
        if action == "remember":
            if stamp != body.get("stamp"):
                raise ValueError("The videos changed. Copy the subtitles again.")
            store_file(saved, json.dumps({"keys":keys,"stamp":stamp}).encode())
            return {}
        if action not in ("targets","apply"):
            raise ValueError("Unknown title action.")
        if record["stamp"] != stamp:
            raise ValueError("The videos changed. Copy the subtitles again.")
        originals = [clip.raw_name(p,CLIP) for p in projects]
        if action == "targets":
            return {"keys":keys,"stamp":stamp,"titles":originals}
        if body.get("stamp") != stamp or body.get("originals") != originals:
            raise ValueError("A title changed. Reopen Paste new titles to review it.")
        titles = checked_lines(body.get("titles"), keys)
        staged = []
        warnings = []
        for a,p,line in zip(args,projects,titles):
            changes, notes = retitle.apply_titles(a,{CLIP:line},False,project=p)
            warnings.extend(notes)
            if changes:
                after = copy.deepcopy(p)
                field = "title" if p["mode"] == "vertical" else "name"
                after["decisions"][CLIP][field] = changes[0][2]
                staged.append((a,p,after))
        batch_edit.save_batch_projects(staged)
        return {"count":len(staged),"warnings":warnings}


def checked_lines(lines, keys):
    if not isinstance(lines, list) or len(lines) != len(keys):
        raise ValueError(f"Paste exactly {len(keys)} titles in the copied order.")
    if any(not isinstance(line, str) or not line.strip() or len(line.splitlines()) != 1 for line in lines):
        raise ValueError("Enter one nonempty title on each line.")
    return lines


def request(a, p, body):
    action = body.get("action")
    saved = clip.pdir(a) / "copied-title-batch.json"
    if action == "prepare":
        return packet(p, body.get("keys"))
    if action == "remember":
        keys = body.get("keys")
        stamp = batch_stamp(p, keys)
        if stamp != body.get("stamp"):
            raise ValueError("Cuts changed during copying. Copy the subtitles again.")
        store_file(saved, json.dumps({"keys": keys, "stamp": stamp}, ensure_ascii=False).encode("utf-8"))
        return {}
    if action not in ("targets", "apply"):
        raise ValueError("Unknown title action.")
    if not saved.is_file():
        raise ValueError("Open Title and choose Copy All Captions for this project first.")
    data = json.loads(saved.read_text(encoding="utf-8"))
    keys = data["keys"]
    stamp = batch_stamp(p, keys)
    if stamp != data["stamp"]:
        raise ValueError("A copied video or its cuts changed. Copy the subtitles again before pasting titles.")
    titles = [clip.raw_name(p, k) for k in keys]
    if action == "targets":
        return {"keys": keys, "titles": titles, "stamp": stamp}
    if body.get("stamp") != stamp or body.get("originals") != titles:
        raise ValueError("The copied list or a title changed in another window. Reopen Paste new titles to review it.")
    lines = checked_lines(body.get("titles"), keys)
    changes, warnings = retitle.apply_titles(a, dict(zip(keys, lines)), project=p)
    return {"count": len(changes), "warnings": warnings}


# PT_SUBTITLE_TOOLS_V1
