"""Bind PT templates to retained speech and composite the same layers shown in preview."""
from bisect import bisect_left
import grading
from copy import deepcopy
from functools import lru_cache
import json
import math
import re
import os
from pathlib import Path
import subprocess
import sys

EDIT = Path(__file__).resolve().parents[1] / "edit-tool"
sys.path.append(str(EDIT))
from motion_links import parent_chain
import creation_media
import creation_sound

VENDOR = ("gsap.min.js", "CustomEase.min.js", "ui-kit.js", "ffx-presets.js", "motion-core.js", "scene-core.js", "motion-player.js")


def bridge(action, job=None):
    result = subprocess.run([sys.executable, str(EDIT / "clip_motion_bridge.py"), action],
                            input=json.dumps(job).encode(), capture_output=True, cwd=EDIT)
    if result.returncode:
        raise ValueError("PT motion " + action + " failed: " + result.stderr.decode(errors="replace")[-600:])
    return json.loads(result.stdout)


def catalog_stamp():
    settings_dir = Path(os.environ.get("APPDATA", EDIT)) / "clip-tool"
    files = [settings_dir / name for name in ("editor.json", "my-library.json", "text-stacks.json", "motion-library.json")]
    files += [EDIT / "editor.py", EDIT / "clip_motion_bridge.py",
             *sorted((EDIT / "template-library").glob("*.json")), *sorted((EDIT / "templates").glob("*.js"))]
    return tuple((str(f), f.stat().st_mtime_ns) for f in files if f.is_file())


@lru_cache(maxsize=1)
def catalog(stamp):
    return bridge("catalog")


def text_slots(doc, definitions):
    """Return editable positions in reading order, with stable piece indexes for local overrides."""
    slots = []
    pieces = doc.get("pieces", [])
    for index, layer in sorted(enumerate(pieces), key=lambda pair: pair[1]["rt0"]):
        if layer.get("type") == "sound" or layer.get("shape") or layer.get("media") or layer.get("off") or layer["rt1"] <= layer["rt0"]:
            continue
        if isinstance(layer.get("words"), list) or definitions.get(layer.get("anim"), {}).get("kind") == "scene":
            slots.extend((index, j) for j in range(len(layer.get("words", []))))
        else:
            slots.append((index, None))
    return slots


def word_limit(doc, definitions=None):
    slots = text_slots(doc, definitions or {})
    if not slots:
        return 4  # An unlabelled graphic gets the existing narration layer.
    if len(slots) > 1 or slots[0][1] is not None:
        return len(slots)
    sample = doc["pieces"][slots[0][0]].get("text") or ""
    return len(sample.split()) or 4


class NoSpeechAtPlayhead(ValueError):
    pass


def playhead_phrase(words, segments, at, doc, definitions=None):
    """Use at most the template's word capacity within the current utterance."""
    if not math.isfinite(at):
        raise ValueError("Choose a valid playhead position.")
    segment = next(((s, e) for s, e in segments if s <= at < e), None)
    if not segment:
        raise ValueError("Move the playhead inside a kept part of the clip.")
    s, e = segment
    keep = [(i, w) for i, w in enumerate(words) if s <= (w[1]+w[2])/2 < e and w[2] > at]
    if not keep or keep[0][1][1] > at + .65:
        raise NoSpeechAtPlayhead("No speech here. Move the playhead to the phrase you want.")
    first, word = keep[0]
    last = first
    limit = at + max(.25, float(doc["len"]))
    for i, nxt in keep[1:word_limit(doc, definitions)]:
        if (word[0].rstrip('”"’').endswith((".", "!", "?")) or nxt[1]-word[2] > .5
                or nxt[2] > limit):
            break
        last, word = i, nxt
    return first, last


def edited_at(segments, src, *, near=None, snap=False):
    """Locate a source instant in the assembled Short, including repeated segments."""
    o, candidates = 0.0, []
    for s, e in segments:
        at = min(e, max(s, src))
        if snap or s <= src < e:
            t = o + at - s
            candidates.append((abs(src - at), abs(t - near) if near is not None else t, t, o + e - s))
        o += e - s
    if candidates: return min(candidates)[2:]


def timeline_parts(segments, start, end):
    """Project an assembled-time interval onto the source-time review strip."""
    parts = []
    offset = 0
    for a, b in segments:
        x, y = max(start,offset), min(end,offset+b-a)
        if y > x:
            parts.append([a+x-offset, a+y-offset])
        offset += b-a
    return parts


def speech_runs(entry, segments, words):
    lo, hi = entry["source"]
    runs = []
    offset = 0
    covered_until = None
    midpoint = lambda w: (w[1]+w[2])/2
    first_selected = bisect_left(words, lo, key=midpoint)
    for start, end in segments:
        a, b = max(lo, start), min(hi, end)
        first = bisect_left(words, a, key=midpoint)
        last = bisect_left(words, b, key=midpoint)
        if first < last:
            x, y = max(a,words[first][1]), min(b,words[last-1][2])
            if first == first_selected and "playhead" in entry:
                x = max(start, min(y,entry["playhead"]))
            if x < y:
                # Each word carries its end in assembled time, including after reordered cuts.
                timed = [(i, offset+min(y,words[i][2])-start) for i in range(first,last)]
                if runs and abs(covered_until - (offset+a-start)) < .001:
                    runs[-1][1].extend(timed)
                else:
                    runs.append((offset+x-start, timed))
                covered_until = offset+b-start
        offset += end-start
    return runs


def placement_for(project, entry, doc):
    pieces = [layer for layer in doc["pieces"] if not layer.get("sound") and not layer.get("off") and layer["rt1"] > layer["rt0"]]
    anchor = {}
    for axis in ("x", "y"):
        positions = [layer.get(axis, .5) for layer in pieces] or [.5]
        anchor[axis] = (min(positions) + max(positions)) / 2
    placement = entry.get("placement") or project.get("motion_placement_default") or {**anchor, "scale": 1}
    return anchor, {**anchor, **placement}


def validate_placement(value):
    limits = {"x": (0, 1), "y": (0, 1), "scale": (.1, 3)}
    limits.update({axis:(.25,3) for axis in ("stretchX","stretchY") if axis in value})
    try:
        placement = {key: float(value[key]) for key in limits}
        if all(low <= placement[key] <= high for key, (low, high) in limits.items()):
            return {key: round(number, 4) for key, number in placement.items()}
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("Set X and Y between 0% and 100%, and Scale between 10% and 300%.")


WORD_PLACEMENT_DEFAULT = {"x": 0, "y": 0, "scale": 100}


def validate_word_placement(value):
    limits = {"x": (-100, 100), "y": (-100, 100), "scale": (10, 300)}
    if not isinstance(value, dict) or not value or value.keys() - {*limits, "color", "blend"}:
        raise ValueError("Choose a valid word adjustment.")
    try:
        placement = {key: float(value[key]) for key in limits if key in value}
    except (TypeError, ValueError):
        raise ValueError("Choose a valid position and scale.") from None
    if any(not limits[key][0] <= number <= limits[key][1] for key, number in placement.items()):
        raise ValueError("Word position must be between -100% and 100%, and scale between 10% and 300%.")
    if "color" in value:
        color = value["color"]
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError("Choose a valid word color.")
        placement["color"] = color
    if "blend" in value:
        if value["blend"] not in ("normal", "difference"):
            raise ValueError("Choose Normal or Difference.")
        placement["blend"] = value["blend"]
    return placement


def place_words(layer, piece, words, overrides, controls):
    styles = layer.get("wordStyles") or []
    for index, word in enumerate(words):
        if not word.strip():
            continue
        key = f"{piece}.{index}"
        style = (styles[index] or {}) if index < len(styles) else {}
        if key in overrides:
            if index >= len(styles):
                styles.extend([None] * (index + 1 - len(styles)))
            style = styles[index] = {**style, **overrides[key]}
        if controls is not None:
            base = {**WORD_PLACEMENT_DEFAULT, **(layer.get("allWordStyle") or {}), **style}
            controls.append({"key": key, "text": word, "placement": {k: base[k] for k in WORD_PLACEMENT_DEFAULT},
                             "color": base.get("color") or layer.get("color") or "#ffffff",
                             "blend": base.get("blend") or "normal"})
    layer["clipWordPiece"] = piece
    if styles:
        layer["wordStyles"] = styles


def resolve(p, c, segments, words, assignments=None):
    assignments = p["decisions"].get(c, {}).get("motions", []) if assignments is None else assignments
    if not assignments:
        return []
    library = catalog(catalog_stamp())
    definitions = library["motions"]
    edits = p.get("caption_edits", {})
    duration = sum(b-a for a,b in segments)
    result = []
    for entry in assignments:
        template = library["templates"].get(entry["template"])
        item = {**entry, "layers": [], "ranges": [], "caption_windows": [], "fields": [], "wordControls": [], "boundIds": [], "blocks": [],
                "name": template["name"] if template else entry["name"]}
        result.append(item)
        if template:
            item["anchor"], item["placement"] = placement_for({"motion_placement_default":p.get("decisions",{}).get(c,{}).get("motion_placement_default",p.get("motion_placement_default"))}, entry, template["doc"])
        if not template or not words:
            item["error"] = "Template is missing." if not template else "Word timings are missing."
            continue
        doc = template["doc"]
        capacity = item["wordLimit"] = word_limit(doc, definitions)
        runs = []
        if "timing" in entry:
            t, end = entry["timing"]
            if "atSource" in entry:
                anchor = edited_at(segments,entry["atSource"],near=t)
                if anchor is None:
                    continue
                t, end = anchor[0], anchor[0]+end-t
            ids = [i for i in entry["wordIds"] if 0 <= i < len(words)]
            if min(end,duration) > t:
                runs.append((t,min(end,duration),ids))
        else:
            remaining = capacity
            for t, timed in speech_runs(entry, segments, words):
                if remaining <= 0:
                    break
                ids = []
                for i, end in timed:
                    ids.append(i)
                    remaining -= len(edits.get(str(i), words[i][0]).split())
                    if remaining <= 0:
                        break
                runs.append((t,end,ids))
        try:
            for t, end, ids in runs:
                if end <= t:
                    continue
                tokens, token_ids = [], []
                for i in ids:
                    for token in edits.get(str(i),words[i][0]).split():
                        if len(tokens) < capacity:
                            tokens.append(token)
                            token_ids.append(i)
                fields, word_controls = [], []
                layers = bind(doc,tokens,t,end,definitions,token_ids,entry.get("overrides", {}),fields,
                              word_placements=entry.get("wordPlacements", {}), word_controls=word_controls)
                item["layers"].extend(layers)
                cursor = t
                for a,b in timeline_parts(segments,t,end):
                    item["ranges"].append([a,b])
                    item["blocks"].append([a,b,cursor,cursor+(b-a)])
                    cursor += b-a
                item["boundIds"].extend(dict.fromkeys(token_ids))
                if not item["fields"]:
                    item["fields"] = fields
                    item["wordControls"] = word_controls
                if "span" not in item:
                    item["span"] = [t,end]
                item["span"][1] = end
                text_layers = [layer for layer in layers if "clipWordPiece" in layer and
                               any(word.strip() for word in (layer.get("words") or [layer.get("text", "") or ""]))]
                intervals = []
                for a,b in sorted((layer["t0"],layer["t1"]) for layer in text_layers):
                    if intervals and a <= intervals[-1][1]:
                        intervals[-1][1] = max(intervals[-1][1],b)
                    else:
                        intervals.append([a,b])
                item["caption_windows"].extend(intervals)
        except ValueError as error:
            item["layers"].clear()
            item["error"] = str(error)
    return result


def bind(doc, words, start, end, definitions, ids=(), overrides=None, fields=None, *,
         word_placements=None, word_controls=None):
    pieces = deepcopy(doc["pieces"])
    for layer in pieces:
        anim = layer.get("anim", "")
        if anim and anim not in definitions:
            raise ValueError("Missing component in PT template: " + anim)
    slots = text_slots(doc, definitions)
    if not slots and any(not piece.get("sound") for piece in pieces):
        label = {"type":"motion", "anim":"", "autoWidth":True, "size":.05, "color":"#ffffff",
                 "x":.5, "y":.5, "rt0":0, "rt1":doc["len"]}
        slots = [(len(pieces),None)]
        pieces.append(label)
    capacity = word_limit(doc, definitions)
    for i, (index, slot) in enumerate(slots):
        layer = pieces[index]
        first, stop = (0,capacity) if len(slots) == 1 else (i,i+1)
        key = str(index) if slot is None else f"{index}.{slot}"
        automatic = " ".join(words[first:stop])
        text = (overrides or {}).get(key,automatic)
        if text.strip():
            layer.setdefault("captionIds", []).extend(ids[first:stop])
        if fields is not None:
            fields.append({"key":key,"text":text,"auto":automatic})
        if slot is None:
            layer["text"] = text
        else:
            layer["words"][slot] = text
    for index in dict.fromkeys(piece for piece, _ in slots):
        layer = pieces[index]
        words = layer["words"] if "words" in layer else layer.get("text", "").split()
        if word_controls is not None or word_placements:
            place_words(layer, index, words, word_placements or {}, word_controls)
    scale = (end - start) / doc["len"]
    layers = []
    for layer in pieces:
        layer["t0"] = start + max(0, layer["rt0"]) * scale
        layer["t1"] = min(end, start + layer["rt1"] * scale)
        if layer.get("type") == "sound":
            layer["in"] = layer.get("in", layer.get("sourceOffset", 0))
            layer["t1"] = min(end, layer["t0"] + layer["rt1"] - layer["rt0"],
                              layer["t0"] + layer["sound"]["duration"] - layer["in"])
            continue
        layer["d"] = max(.001, layer.get("d", 1) * scale)
        definition = definitions.get(layer.get("anim"), {})
        if layer.get("media") or definition.get("fixed") or definition.get("kind") == "scene":
            layer["templateRate"] = 1 / scale
        if layer.get("od") is not None:
            layer["od"] *= scale
        for key in layer.get("kf", []):
            key["t"] *= scale
    for layer in pieces:
        if layer["t1"] <= layer["t0"] or layer.get("off"):
            continue
        if layer.get("stickTo"):
            layer["stickChain"] = parent_chain(layer, pieces, "t0", "t1")
        layers.append(layer)
    return layers


def export_signature(items):
    library = catalog(catalog_stamp())
    ids = {layer["anim"] for item in items for layer in item["layers"] if layer.get("anim")}
    ids.update(link["parent"]["anim"] for item in items for layer in item["layers"] for link in layer.get("stickChain", []) if link["parent"].get("anim"))
    for item in items:
        for layer in item["layers"]:
            if layer.get("type") == "sound":
                creation_sound.asset_path(layer["sound"]["asset"])
            if layer.get("media"):
                creation_media.asset_path(layer["media"]["asset"])
    font_dir = Path(library["fonts_dir"])
    font_stamp = [(f.name, f.stat().st_mtime_ns) for f in sorted(font_dir.glob("*")) if f.is_file()]
    files = [EDIT / "render_motion.js", *(EDIT / "vendor" / f for f in VENDOR)]
    return [items, [library["motions"].get(k) for k in sorted(ids)], font_stamp, [f.stat().st_mtime_ns for f in files]]


def mix_sounds(items, inputs, graph, audio):
    labels = []
    for item in items:
        for layer in item["layers"]:
            if layer.get("type") != "sound" or layer.get("mute") or layer.get("off"):
                continue
            n = inputs.count("-i")
            inputs.extend(["-i", str(creation_sound.asset_path(layer["sound"]["asset"]))])
            label = f"ptsfx{n}"
            graph += ";" + creation_sound.filter_audio(n, layer.get("in", 0), layer["t1"] - layer["t0"],
                                                       layer["t0"], layer.get("vol", 1), label,
                                                       layer.get("fadeIn", 0), layer.get("fadeOut", 0))
            labels.append(f"[{label}]")
    if not labels:
        return graph, audio
    graph += f";[{audio}]{''.join(labels)}amix=inputs={len(labels)+1}:normalize=0:duration=first,alimiter=limit=0.97:level=0:latency=1[ptaudio]"
    return graph, "ptaudio"


def word_render_layers(layer):
    """Keep word layout and animation intact when isolating text for compositing."""
    indices = []
    for i, style in enumerate(layer.get("wordStyles") or []):
        if style and (style.get("blend") not in (None, layer.get("blend") or "normal")
                      or (layer.get("grad") and style.get("color"))):
            indices.append(i)
    if not indices:
        return [layer]
    return [{**layer, "wordPass": "base"}, *[
        {**layer, "wordPass": i, "blend": layer["wordStyles"][i].get("blend") or layer.get("blend")}
        for i in indices
    ]]


def composite(items, size, fps, duration, work, inputs, graph, *, layer_chain=None):
    layers = []
    grades = []
    for item in items:
        if item.get("error"):
            raise ValueError(item["name"] + ": " + item["error"])
        visuals = [layer for layer in item["layers"] if layer.get("type") != "sound"]
        anchor, placement = item.get("anchor"), item.get("placement")
        if anchor and placement:
            moved = placement != {**anchor, "scale": 1}
            # Styled words use the same stage renderer and crop bounds as the preview.
            visuals = [{**layer, "clipTransform": {"anchor": anchor, "placement": placement}}
                       if moved or layer.get("wordStyles") or layer.get("allWordStyle") else layer
                       for layer in visuals]
        passes = [part for layer in visuals for part in word_render_layers(layer)]
        layers.extend(passes)
        grades.extend([layer_chain("motion/"+item["id"]) if layer_chain else ""] * len(passes))
    if not layers:
        return graph
    w, h = size
    project = {"width": w, "height": h, "fps": fps, "segs": [[0, duration]], "layers": layers}
    frames = bridge("frames", {"project": project, "work": str(work)})
    graph = graph.removesuffix("[v]") + "[premotion]"
    current = "premotion"
    idx = inputs.count("-i")
    for i, (layer, (folder, meta)) in enumerate(zip(layers, frames, strict=True)):
        inputs += ["-framerate", str(meta["fps"]), "-start_number", "1", "-i", str(Path(folder) / "%04d.png")]
        x, y = layer.get("x", .5) * w + meta["dx"], layer.get("y", .5) * h + meta["dy"]
        a, b = layer["t0"], layer["t1"]
        label = "v" if i == len(layers) - 1 else f"motion{i}"
        graph, picture = grading.transparent_layer(graph, f"{idx+i}:v", grades[i].rstrip(","), f"gradedmotion{i}")
        graph += f";[{picture}]format=rgba,settb=AVTB,setpts=PTS-STARTPTS+{a:.6f}/TB[pt{i}]"
        position = f"x={x:.2f}:y={y:.2f}:enable='gte(t,{a:.6f})*lt(t,{b:.6f})'"
        mode = {"screen": "screen", "add": "addition", "lighten": "lighten",
                "multiply": "multiply", "darken": "darken"}.get(layer.get("blend"))
        if layer.get("blend") == "difference":
            # Difference needs both the word's straight RGB and its independent opacity.
            graph += (f";color=c=black@0:s={w}x{h}:r={fps}:d={duration:.6f},format=rgba[clear{i}];"
                      f"[clear{i}][pt{i}]overlay={position}:format=rgb,format=gbrap,split[rgba{i}][alpha{i}];"
                      f"[alpha{i}]alphaextract,format=gbrp[mask{i}];[rgba{i}]format=gbrp[ink{i}];"
                      f"[{current}]format=gbrp,split[back{i}][source{i}];"
                      f"[source{i}][ink{i}]blend=all_mode=difference[diff{i}];"
                      f"[back{i}][diff{i}][mask{i}]maskedmerge,format=yuv420p[{label}]")
        elif mode:
            neutral = "white" if mode in ("multiply", "darken") else "black"
            graph += (f";color=c={neutral}:s={w}x{h}:r={fps}:d={duration:.6f},format=rgba[neutral{i}];"
                      f"[neutral{i}][pt{i}]overlay={position},format=gbrp[paint{i}];"
                      f"[{current}]format=gbrp[under{i}];[under{i}][paint{i}]blend=all_mode={mode},format=yuv420p[{label}]")
        else:
            graph += f";[{current}][pt{i}]overlay={position}[{label}]"
        current = label
    return graph
