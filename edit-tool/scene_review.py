"""A proposed scene, rendered and reviewed at its actual position on the edit timeline."""
import math
import subprocess
import tempfile
import threading
from pathlib import Path

import storyboard as sb

FRAME_LOCK = threading.Lock()


def selected(ctx, target):
    scene = next((s for s in ctx["board"]["scenes"] if s["id"] == target), None)
    if not scene or ctx["stale"]:
        raise ValueError("Refresh the storyboard for this narration.")
    beat = next(b for b in ctx["beats"] if b["id"] == target)
    return scene, beat


def frame(d, body, editor):
    from PIL import Image
    ctx = sb.state(d,editor)
    incoming = body["scene"]
    _, beat = selected(ctx,incoming["id"])
    if body.get("timing") != ctx["timing"]:
        raise ValueError("The narration changed. Refresh the storyboard.")
    one = {**ctx,"beats":[beat]}
    scene = sb.checked(one,[incoming])[0]
    if scene["visual"] == "missing":
        raise ValueError("Choose footage or a graphic to preview this scene.")
    project = editor.load(d)
    layers = sb.layers_for(one,[scene])
    lo, hi = beat["visual_start"], beat["visual_end"]
    graphic = next((layer for layer in layers if layer["type"]=="template"),None)
    left,right = (graphic["t0"],graphic["t1"]) if graphic else (lo,hi)
    # Review after the entrance, inside the graphic's actual spoken phrase.
    at = left + (right-left)*.55
    project["layers"] = [l for l in project["layers"] if not l.get("storyScene") and l["t0"] < hi and l["t1"] > lo] + layers
    segs = editor.merged(project["segs"])
    exported = editor.to_clip(at,segs)
    if exported is None:
        raise ValueError("This frame was removed from the timeline.")
    fps = project.get("fps") or 30
    first = math.ceil(editor.to_clip(lo,segs)*fps-1e-5)
    last = math.ceil((editor.to_clip(lo,segs)+hi-lo)*fps-1e-5)-1
    if last < first:
        raise ValueError("This scene is shorter than one exported frame.")
    exported = max(first,min(last,round(exported*fps)))/fps
    paths = [Path(project["source"]),d/"words.json"]
    paths.extend(Path(l["path"]) for l in project["layers"] if l.get("path"))
    files = [(str(p),p.stat().st_mtime_ns,p.stat().st_size) for p in paths if p.is_file()]
    key = sb.digest(["scene-frame-2",project,files,exported])
    folder = d/"Storyboard"/"frames"
    folder.mkdir(exist_ok=True,parents=True)
    target = folder/(key+".jpg")
    with FRAME_LOCK:
        if not target.is_file():
            with tempfile.TemporaryDirectory(dir=folder) as td:
                tmp = Path(td)
                # On a continuous source with whole-number FPS, an integer-second seek
                # preserves frame phase. Long narrations can then jump straight to a card.
                origin = math.floor(lo)
                can_seek = (origin > 0 and len(segs)==1 and segs[0][0]==0 and float(fps).is_integer()
                            and not (project["subs"].get("on") and editor.words(d))
                            and all(l.get("storyScene") and l["t0"]>=origin for l in project["layers"]))
                if can_seek:
                    project["duration"] = hi-origin
                    project["segs"] = [[0,hi-origin]]
                    project["layers"] = [{**l,"t0":l["t0"]-origin,"t1":l["t1"]-origin} for l in project["layers"]]
                    exported -= origin
                cmd = editor.build_cmd(d,project,audio=False,source_start=origin if can_seek else 0)
                # Source and inserts use the same compositor, colour and subtitle settings as export.
                cmd += ["-ss",f"{exported:.8f}","-frames:v","1","-threads","1",str(tmp/"frame.png")]
                proc = subprocess.run(cmd,capture_output=True,timeout=180)
                if proc.returncode or not (tmp/"frame.png").exists():
                    raise ValueError("Could not render this scene frame. "+proc.stderr.decode(errors="replace")[-280:])
                with Image.open(tmp/"frame.png") as image:
                    image.thumbnail((720,720))
                    image.convert("RGB").save(tmp/"frame.jpg",quality=90)
                (tmp/"frame.jpg").replace(target)
    return target.read_bytes()


def request(ctx, target, intent, feedback):
    scene,beat = selected(ctx,target)
    if scene["locked"]:
        raise ValueError("Unlock this scene before changing it.")
    if intent not in ("revise","new"):
        raise ValueError("Choose Revise or New idea.")
    note = str(feedback or "").strip()[:1200]
    if intent == "revise" and not note:
        raise ValueError("Describe the change you want for this scene.")
    instruction = ("Revise the existing concept following the editor's note." if intent=="revise" else
                   "Propose a different visual concept: choose different footage, a distinct moment, or a different template. "
                   "If the required shot is unavailable, describe it as missing.")
    instruction += " Only return scene "+target+". Previous choice: "+sb.encoded(scene)+". Editor note: "+note
    marker = dict(id=target, intent=intent, baseline=sb.digest(scene))
    return {**ctx,"target":target,"beats":[beat],"instruction":instruction, "scene_review":marker}


class RepeatedIdea(ValueError):
    """The proposed visual is the one the editor asked to replace."""


def same_idea(current, proposal, beat):
    identity = ("visual","asset","graphic")
    if any(current[k] != proposal[k] for k in identity):
        return False
    if current["visual"] == "missing":
        return current["request"].strip().casefold() == proposal["request"].strip().casefold()
    if current["asset"]:
        # Small trim changes are revisions of the same moment.
        return abs(current["offset"]-proposal["offset"]) < max(.5,(beat["visual_end"]-beat["visual_start"])/2)
    return True


def apply(d, ctx, board, marker, plan):
    if not isinstance(marker,dict) or marker.get("intent") not in ("new","revise"):
        raise ValueError("Invalid scene review file.")
    current,beat = selected(ctx,marker.get("id"))
    if current["locked"] or marker.get("baseline")!=sb.digest(current):
        raise ValueError("This scene changed since the request. Start a fresh revision.")
    if not isinstance(plan,dict) or any(plan.get(k)!=v for k,v in sb.signature(ctx).items()):
        raise ValueError("This proposal belongs to a different narration.")
    matches = [s for s in plan.get("scenes",[]) if isinstance(s,dict) and s.get("id")==current["id"]]
    if len(matches)!=1:
        raise ValueError("Return one matching scene for this request.")
    new = sb.checked({**ctx,"beats":[beat]},matches,imported=True)[0]
    if marker["intent"]=="new" and same_idea(current,new,beat):
        raise RepeatedIdea("The planner repeated the same visual. Your current choice is saved. Try another idea or give it a hint.")
    new["remember"]=current["remember"]
    board["scenes"]=[new if s["id"]==current["id"] else s for s in board["scenes"]]
    sb.store_board(d,board)
    return {"revision":board["revision"]}
