"""Clip Tool composition. Each group contains slices of independently edited sources."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import copy
import json
import subprocess
import threading
import time

import batch_edit as batch
import clip
from pt_shared.mcp_timeline import revision, number, slot, check, require


def append_source(data, duration):
    track = data["multi"]
    track["groups"].append([dict(item=len(data["items"])-1, s=0, e=duration)])
    # Reopening history must never drop a later import.
    for snapshot in track["undo"]:
        snapshot.append(copy.deepcopy(track["groups"][-1]))
    track["redo"].clear()


def sources(data):
    rows = []
    for item in data["items"]:
        folder = Path(item["out"])
        project = json.loads((folder/"project.json").read_bytes())
        rows.append(dict(duration=project["duration"], cuts=clip.eff_segs(project, batch.CLIP),
                         version=revision(project)))
    return rows


def spans(piece, media):
    offset = 0
    for start, end in media[piece["item"]]["cuts"]:
        a, b = max(start, piece["s"]), min(end, piece["e"])
        if b > a:
            yield dict(item=piece["item"], s=a, e=b, offset=offset+a-start)
        offset += end-start


def describe(data, media):
    track = data["multi"]
    groups = track["groups"]
    status = track.get("status", "")
    if status.startswith("Rendering") and (data["id"], "export") not in batch.RUNNING:
        status = "Interrupted. Retry export."
    return dict(groups=groups, sources=media, revision=revision([groups, media]),
                undo=bool(track["undo"]), redo=bool(track["redo"]), status=status,
                folder=track.get("folder", ""))


def change(groups, o, media):
    action = o["action"]
    index = o["group"]
    group = slot(index, groups)
    if action == "move":
        slot(o["to"], groups)
        groups.insert(o["to"], groups.pop(index))
    elif action == "join":
        last = o.get("last", index+1)
        slot(last, groups)
        require(last > index)
        groups[index:last+1] = [sum(groups[index:last+1], [])]
    elif action == "separate":
        require(len(group) > 1)
        groups[index:index+1] = [[p] for p in group]
    elif action == "remove":
        require(len(groups) > 1)
        groups.pop(index)
    elif action == "trim":
        first, last = group[0], group[-1]
        first["s"] = number(o.get("s", first["s"]), 0, media[first["item"]]["duration"])
        last["e"] = number(o.get("e", last["e"]), 0, media[last["item"]]["duration"])
    elif action == "split":
        pos = o.get("piece", 0)
        piece = slot(pos, group)
        t = number(o["at"], piece["s"], piece["e"])
        if t == piece["s"]:
            parts = group[:pos], group[pos:]
        elif t == piece["e"]:
            parts = group[:pos+1], group[pos+1:]
        else:
            parts = group[:pos]+[dict(piece,e=t)], [dict(piece,s=t)]+group[pos+1:]
        require(all(parts))
        groups[index:index+1] = parts
    else:
        raise ValueError("Unknown timeline action.")
    if action in ("split", "trim"):
        for g in groups[index:index+(2 if action=="split" else 1)]:
            for part in g:
                if sum(v["e"]-v["s"] for v in spans(part, media)) < .05:
                    raise ValueError("Keep at least 0.05 seconds of visible footage per piece.")


def command(bid, o):
    with batch.LOCK:
        data = batch.manifest(bid)
        track = data.get("multi")
        if not track:
            raise ValueError("Open a Multi-Video Timeline.")
        media = sources(data)
        state = describe(data, media)
        action = o.get("action", "inspect")
        if action == "inspect":
            return state
        check(o, state["revision"])
        if (bid,"export") in batch.RUNNING:
            raise ValueError("Wait for the timeline export to finish.")
        if action == "export":
            start_export(data, media, o)
            return describe(data, media)
        elif action in ("undo","redo"):
            require(bool(track[action]))
            track["redo" if action=="undo" else "undo"].append(track["groups"])
            track["groups"] = track[action].pop()
        else:
            groups = copy.deepcopy(track["groups"])
            change(groups, o, media)
            track["undo"] = (track["undo"]+[track["groups"]])[-60:]
            track.update(groups=groups, redo=[])
        batch.save(data)
        return describe(data, media)


def render_group(parts, files, size, output):
    # Bound simultaneous decoders and Windows command length on long timelines.
    if len(parts) > 12:
        with TemporaryDirectory(dir=output.parent) as tmp:
            listing = Path(tmp)/"clips.txt"
            entries = []
            for start in range(0,len(parts),12):
                path = listing.with_name(f"part-{start}.mp4")
                render_group(parts[start:start+12], files, size, path)
                entries.append("file "+path.name)
            listing.write_text("\n".join(entries),encoding="ascii")
            encode(["ffmpeg","-nostdin","-v","error","-f","concat","-safe","1",
                    "-i",str(listing),"-c","copy","-movflags","+faststart",str(output)],parts,output)
        return
    width, height = size
    cmd = ["ffmpeg","-nostdin","-v","error","-filter_complex_threads","2"]
    filters, streams = [], []
    for i, part in enumerate(parts):
        seconds = part["e"]-part["s"]
        cmd.extend(["-threads","2","-ss",str(part["offset"]),"-t",str(seconds),"-i",str(files[part["item"]])])
        filters.extend([
            f"[{i}:v]setpts=PTS-STARTPTS,scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,"
            f"tpad=stop_mode=clone:stop_duration=1,trim=duration={seconds}[v{i}]",
            f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
            f"apad,atrim=duration={seconds}[a{i}]"])
        streams.append(f"[v{i}][a{i}]")
    filters.append("".join(streams)+f"concat=n={len(parts)}:v=1:a=1[v][a]")
    cmd.extend(["-filter_complex",";".join(filters),"-map","[v]","-map","[a]","-c:v","libx264",
                "-preset","veryfast","-crf","17","-c:a","aac","-b:a","192k","-movflags","+faststart",str(output)])
    encode(cmd,parts,output)


def encode(cmd,parts,output):
    job = subprocess.run(cmd, stderr=subprocess.PIPE, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if job.returncode:
        raise ValueError(job.stderr.decode(errors="replace")[-500:])
    info = clip.probe(output)
    expected = sum(p["e"]-p["s"] for p in parts)
    if not info["has_audio"] or abs(info["duration"]-expected) > .2+len(parts)/30:
        raise ValueError("Output duration or audio check failed.")


def start_export(data, media, o):
    bid = data["id"]
    require(o["mode"] in ("together","separate") and bool(data["items"]))
    dest = Path(o["dest"])
    require(dest.is_absolute() and dest.is_dir())
    groups = []
    for group in data["multi"]["groups"]:
        parts = []
        for piece in group:
            kept = list(spans(piece, media))
            if not kept:
                raise ValueError("A piece is empty. Restore its source trim or remove it.")
            # Source edits already run back-to-back in the Clip Tool render.
            for span in kept:
                if parts and parts[-1]["item"] == span["item"]:
                    prev = parts[-1]
                    offset = prev["offset"] + prev["e"] - prev["s"]
                    if abs(offset - span["offset"]) < .00001:
                        prev["e"] += span["e"] - span["s"]
                        continue
                parts.append(span)
        groups.append(parts)
    if o["mode"] == "together":
        groups = [sum(groups, [])]
    indices = list(dict.fromkeys(part["item"] for g in groups for part in g))
    for i in indices:
        p = clip.load(batch.item_args(data["items"][i]["out"]))
        if batch.captions.style(p,batch.CLIP)["enabled"] and not (p.dir/".cache/words.json").is_file():
            raise ValueError("Prepare captions or turn them off before export.")
    folder = dest/("Timeline "+time.strftime("%Y-%m-%d %H-%M-%S")+" "+uuid4().hex[:6])
    folder.mkdir()
    data["multi"].update(status="Rendering sources",folder=str(folder))
    data["dest"] = str(folder)

    def progress(message):
        with batch.LOCK:
            saved = batch.manifest(bid)
            saved["multi"]["status"] = message
            batch.save(saved)

    def work():
        try:
            with TemporaryDirectory(dir=folder) as tmp:
                files = {}
                for i in indices:
                    progress(f"Rendering source {len(files)+1} of {len(indices)}")
                    a = batch.item_args(data["items"][i]["out"])
                    p = clip.load(a)
                    target = Path(tmp)/str(i)
                    target.mkdir()
                    batch.run_worker(a,"export","--current","--clips",batch.CLIP,"--dest",str(target),
                                     "--no-xml","--threads","2","--handoff-key",clip.clip_key(p,batch.CLIP,False))
                    files[i] = target/(clip.eff_name(p,batch.CLIP)+".mp4")
                staged = []
                for i, parts in enumerate(groups):
                    progress(f"Rendering output {i+1} of {len(groups)}")
                    info = clip.probe(files[parts[0]["item"]])
                    size = (1080,1920) if info["height"]>info["width"] else (1920,1080)
                    name = "Timeline" if o["mode"]=="together" else f"{i+1:02} "+clip.safe_name(Path(data["items"][parts[0]["item"]]["name"]).stem)[:90]
                    path = Path(tmp)/(name+".mp4")
                    render_group(parts, files, size, path)
                    staged.append(path)
                for path in staged:
                    path.rename(folder/path.name)
            progress(f"Saved {len(groups)} video(s)")
        except Exception as exc:
            progress("Export failed: "+str(exc))
        finally:
            with batch.LOCK:
                batch.RUNNING.discard((bid,"export"))
    batch.save(data)
    batch.RUNNING.add((bid,"export"))
    try:
        threading.Thread(target=work,daemon=True).start()
    except Exception:
        batch.RUNNING.discard((bid,"export"))
        raise
