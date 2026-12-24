"""Persistent storyboard library, narration timing, and compilation into editor layers."""
import hashlib
import io
import json
import math
import re
import sqlite3
import subprocess
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from pathlib import Path

import clip
from pt_shared import editor_instructions

ROOT = clip.APPDATA / "storyboard"
LOCK = threading.RLock()
FORMAT = "pt-storyboard/1"
IMAGE = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi"}
AUDIO = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac"}
STOP = set("this that from with your they them what have about into there their then would could were some when than will just show using should".split())


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def write_json(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        tmp = Path(f.name)
        try:
            f.write(encoded(data))
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def storage():
    ROOT.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ROOT / "library.sqlite", timeout=20)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS assets(scope TEXT,id TEXT,data TEXT,PRIMARY KEY(scope,id));
            CREATE TABLE IF NOT EXISTS graphics(id TEXT PRIMARY KEY,data TEXT);
            CREATE TABLE IF NOT EXISTS choices(scope TEXT,project TEXT,scene TEXT,data TEXT,
              PRIMARY KEY(scope,project,scene));
            """)
            yield db
    finally:
        db.close()


def collection(s):
    return str(s or "Personal").strip()[:100] or "Personal"


def assets(scope):
    with storage() as db:
        return {r["id"]: json.loads(r["data"]) for r in db.execute(
            "SELECT id,data FROM assets WHERE scope=? ORDER BY rowid DESC", (scope,))}


def import_file(src, scope, note="", credit="", *, stock_source=None):
    src = Path(src)
    ext = src.suffix.lower()
    if ext not in IMAGE | VIDEO or not src.is_file():
        raise ValueError("Choose a supported video or still image.")
    folder = ROOT / "assets"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as td:
        temp = Path(td) / ("media" + ext)
        h = hashlib.sha256()
        with src.open("rb") as inp, temp.open("wb") as dst:
            while chunk := inp.read(1024 * 1024):
                h.update(chunk)
                dst.write(chunk)
        key = h.hexdigest() + ext
        target = folder / key
        existing = assets(scope).get(key)
        if existing and (not stock_source or existing.get("stockSource") == stock_source):
            if not target.is_file():
                temp.replace(target)
            return existing
        raw = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration", "-of", "json", str(temp)]))
        if not raw["streams"]:
            raise ValueError("This file has no picture.")
        is_video = ext in VIDEO
        duration = float(raw["format"]["duration"]) if is_video else 0
        info = dict(id=key, name=src.name, kind="video" if is_video else "image",
                    duration=duration, note=note[:800], credit=credit[:500], **raw["streams"][0])
        if stock_source:
            info["name"] = stock_source["title"]
            info["stockSource"] = stock_source
        if not target.exists():
            temp.replace(target)
        with storage() as db:
            db.execute("INSERT OR IGNORE INTO assets VALUES(?,?,?)", (scope, key, encoded(info)))
            saved = json.loads(db.execute("SELECT data FROM assets WHERE scope=? AND id=?", (scope, key)).fetchone()[0])
            if stock_source and not saved.get("stockSource"):
                saved.update(stockSource=stock_source, credit=credit)
                db.execute("UPDATE assets SET data=? WHERE scope=? AND id=?", (encoded(saved), scope, key))
        return saved


def frame_times(asset):
    dur = asset["duration"]
    n = min(12, max(1, math.ceil(dur / 6)))
    return [round(dur * (i + .35) / n, 3) for i in range(n)]


def frame_file(asset, index):
    ts = frame_times(asset)
    if not 0 <= index < len(ts):
        raise ValueError("Unknown footage frame.")
    directory = ROOT / "frames"
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / f"{asset['id']}-{index}.jpg"
    if not dest.is_file():
        with tempfile.TemporaryDirectory(dir=directory) as td:
            out = Path(td) / "frame.jpg"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(ts[index]),
                "-i", str(ROOT / "assets" / asset["id"]), "-frames:v", "1", "-vf", "scale=320:-2",
                "-threads", "1", str(out)], check=True, capture_output=True)
            if not out.is_file():
                raise ValueError("Couldn't extract the selected footage frame.")
            out.replace(dest)
    return dest


def graphic_slots(doc):
    for p in doc["pieces"]:
        if p.get("sound") or p.get("media") or p.get("shape") or p.get("off"):
            continue
        if isinstance(p.get("words"), list):
            for i, word in enumerate(p["words"]):
                yield p["words"], i, str(word)
        else:
            yield p, "text", str(p.get("text") or "")


def graphics(editor):
    items = {}
    catalog = {m["id"]:m for m in editor.motion_lib(migrate=False)}
    with storage() as db:
        for entry in editor.pick_lib():
            doc = entry["doc"]
            definitions = {p["anim"]:catalog[p["anim"]] for p in doc["pieces"] if p.get("anim") in catalog}
            key = entry["id"] + "@" + digest([doc,definitions])[:16]
            value = {"id":key, "name":entry["name"], "doc":doc,"definitions":definitions}
            db.execute("INSERT OR IGNORE INTO graphics VALUES(?,?)", (key, encoded(value)))
            items[key] = value
    return items


def initial():
    return {"revision":0, "scope":"Personal", "brief":"", "presenterAllowed":False, "scenes":[], "timing":"", "active":[]}


def board(d):
    f = d / "storyboard.json"
    return json.loads(f.read_text(encoding="utf8")) if f.exists() else initial()


def store_board(d, b):
    b["revision"] += 1
    write_json(d / "storyboard.json", b)


def timed_beats(d, editor):
    p = editor.load(d)
    cue_file = d / "storyboard-cues.json"
    cues = json.loads(cue_file.read_text(encoding="utf8")) if cue_file.is_file() else None
    words = cues if cues is not None else editor.words(d)
    beats = []
    for s, e in p["segs"]:
        group = []
        first = len(beats)
        def finish():
            if group:
                beats.append(dict(id="s"+str(len(beats)+1), start=group[0][1], end=group[-1][2],
                                  line=" ".join(w[0] for w in group),words=[] if cues is not None else list(group)))
                group.clear()
        for word, a, z in words:
            if not (z > s and a < e) or not str(word).strip():
                continue
            if group and a - group[-1][2] > .65:
                finish()
            group.append((str(word).strip(),max(s,a),min(e,z)))
            if cues is not None or (re.search(r'[.!?][”"\']?$',word) and z-group[0][1]>=2) or z-group[0][1]>=9:
                finish()
        finish()
        for i in range(first,len(beats)):
            beats[i]["visual_start"] = s if i==first else beats[i]["start"]
            beats[i]["visual_end"] = beats[i+1]["start"] if i+1<len(beats) else e
    return beats


def parse_srt(text, duration):
    result = []
    pattern = r"(\d{2,}):(\d{2}):(\d{2})[,.](\d{3})"
    def seconds(m):
        h, mn, s, ms = map(int, m)
        if mn > 59 or s > 59:
            raise ValueError("Invalid subtitle time.")
        return h*3600+mn*60+s+ms/1000
    for block in re.split(r"\n\s*\n", text.lstrip("\ufeff").replace("\r","").strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines.pop(0)
        if len(lines)<2 or not (m:=re.fullmatch(pattern+r"\s*-->\s*"+pattern,lines[0].strip())):
            raise ValueError("Use an SRT with numbered cues and start/end timestamps.")
        a,z = seconds(m.groups()[:4]),seconds(m.groups()[4:])
        if not 0<=a<z<=duration+.15 or (result and a<result[-1][2]-.001):
            raise ValueError("The SRT overlaps or falls outside this narration.")
        result.append([" ".join(lines[1:]).strip(),a,min(z,duration)])
    return result


def state(d, editor):
    b = board(d)
    beats = timed_beats(d,editor)
    timing = digest([str(d.resolve()), editor.load(d)["segs"], beats])
    media = assets(b["scope"])
    templates = graphics(editor)
    with storage() as db:
        choices = [json.loads(r[0]) for r in db.execute(
            "SELECT data FROM choices WHERE scope=? AND project<>? ORDER BY rowid DESC",
            (b["scope"],str(d)))]
        ids = {s.get("graphic") for s in b["scenes"]+choices} - {None,""}
        for key in ids - templates.keys():
            r = db.execute("SELECT data FROM graphics WHERE id=?",(key,)).fetchone()
            if r:
                templates[key] = json.loads(r[0])
    public = {k:{"id":k,"name":v["name"],"duration":v["doc"]["len"],
                "slots":[x[2] for x in graphic_slots(v["doc"])]} for k,v in templates.items()}
    source = Path(editor.load(d)["source"])
    audio_canvas = bool(b.get("narrationName")) or (source.parent.parent == ROOT/"projects" and source.stem.endswith(" - storyboard"))
    return dict(board=b,beats=beats,timing=timing,source=source.name,source_kind="narration_canvas" if audio_canvas else "video",assets=list(media.values()),graphics=list(public.values()),
                choices=choices,stale=bool(b["scenes"] and b["timing"]!=timing))


def blank(key):
    return dict(id=key,visual="missing",asset="",offset=0,graphic="",texts=[],anchor="",why="",direction="",request="",
                approved=False,locked=False,remember=True)


def signature(ctx):
    return {"format":FORMAT,"timing":ctx["timing"]}


# Inspect suggested shots, never the narration or a template's quoted on-screen text.
PRESENTER = r"(?:presenter|speaker|host|narrator|creator)"
ON_CAMERA = re.compile(
    rf"\b(?:talking[- ]head|(?:on[- ]camera|on[- ]screen) {PRESENTER}|"
    rf"(?:show|reveal|see|film|feature|cut (?:back )?to|shot of|close[- ]up of|frame|follow) (?:the |our |a )?{PRESENTER}\b|"
    rf"{PRESENTER} (?:is |appears? |remains? )?(?:shown|seen|visible|in (?:the )?(?:shot|frame)|on[- ](?:camera|screen))|"
    rf"{PRESENTER} (?:appears?|gestures?|faces?|points?|smiles?|stands?|sits?|walks?|sitting|standing|seated|speaking to camera)\b|"
    r"(?:webcam|facecam) (?:shot|overlay|view)|"
    r"(?:speaks?|talks?|looks?|addresses?) (?:directly )?(?:to |into |at )?(?:the )?camera)\b", re.I)


def unsuitable_visual(ctx, scene):
    if not ctx["board"].get("presenterAllowed", False):
        if scene.get("shows_presenter") is True:
            return True
        notes = [scene.get("direction"), scene.get("request")]
        if not any(notes):
            notes = [scene.get("why")]
        for text in notes:
            if not isinstance(text, str):
                continue
            for clause in re.split(r"[.;,!\n]|\b(?:but|then|while)\b", text):
                for match in ON_CAMERA.finditer(clause):
                    before = clause[:match.start()]
                    if re.search(r"\b(?:no|never|without|avoid|not|don't)\s+(?:an? |the |showing |show )?$", before, re.I):
                        continue
                    tail = clause[match.end():]
                    if re.match(r"(?:'s|’s)?\s*(?:hands?|screen|slides?|cursor|voice)\b", tail, re.I):
                        continue
                    if re.match(r"\s*(?:off[- ](?:screen|camera)|in voice[- ]?over|out of (?:frame|shot))\b", tail, re.I):
                        continue
                    return True
    # An audio import has only a solid canvas underneath the layers.
    if ctx.get("source_kind") == "narration_canvas" and scene.get("visual") == "source" and not scene.get("graphic"):
        return not re.search(r"\b(?:plain|solid|blank|black) (?:background|canvas|screen)\b", str(scene.get("direction","")), re.I)
    return False


def missing_visual(beat):
    scene = blank(beat["id"])
    subject = beat["line"][:240]
    scene.update(direction="Choose a screen recording, detail shot or graphic that illustrates this line.",
                 request="Find a visual for “"+subject+"”.", why="The proposed shot could not be matched to this project.")
    return scene


def checked(ctx, scenes, *, imported=False):
    beats = ctx["beats"]
    if not beats or not isinstance(scenes,list) or [s.get("id") if isinstance(s, dict) else None for s in scenes] != [b["id"] for b in beats]:
        raise ValueError("Include one scene for every timed line in order. Refresh the packet for this narration.")
    media = {a["id"]:a for a in ctx["assets"]}
    graphics_by_id = {g["id"]:g for g in ctx["graphics"]}
    locks = {s["id"]:s for s in ctx["board"]["scenes"] if s.get("locked") and not ctx["stale"]}
    out = []
    for beat, src in zip(beats, scenes):
        k = beat["id"]
        if imported and k in locks:
            out.append(locks[k])
            continue
        if imported and unsuitable_visual(ctx, src):
            out.append(missing_visual(beat))
            continue
        s = {**blank(k), **{key:src[key] for key in blank(k) if key in src}}
        for key in ("approved","locked","remember"):
            if not isinstance(s[key],bool):
                raise ValueError(f"{k}: {key} must be true or false.")
        if imported:
            s.update(approved=False,locked=False,remember=True)
        if s["visual"] not in ("source","asset","graphic","missing"):
            raise ValueError(f"{k}: unknown visual choice.")
        if s["visual"] == "asset":
            if s["asset"] not in media:
                raise ValueError(f"{k}: choose an asset in this collection.")
            asset = media[s["asset"]]
            off = float(s["offset"])
            if not math.isfinite(off) or off<0 or (asset["kind"]=="video" and off+beat["visual_end"]-beat["visual_start"]>asset["duration"]+.04):
                raise ValueError(f"{k}: the selected shot is too short at that source offset.")
            s["offset"] = off
        else:
            s["asset"],s["offset"] = "",0
        if s["graphic"]:
            g = graphics_by_id.get(s["graphic"])
            if not g or not isinstance(s["texts"],list) or len(s["texts"])!=len(g["slots"]) or any(not isinstance(t,str) or len(t)>400 for t in s["texts"]):
                raise ValueError(f"{k}: use an available template and exactly one value per editable text slot.")
        elif s["visual"]=="graphic" or s["texts"]:
            raise ValueError(f"{k}: select a graphic for these text slots.")
        if s["visual"]=="missing" and (s["approved"] or s["locked"]):
            raise ValueError(f"{k}: choose a visual before approval.")
        if s["locked"] and not s["approved"]:
            raise ValueError(f"{k}: approve the scene before locking it.")
        if s["anchor"]:
            if not s["graphic"] or len(s["anchor"])>300 or not phrase_span(beat,s["anchor"]):
                raise ValueError(f"{k}: use an exact spoken phrase from this line as the graphic anchor.")
        for key in ("why","direction","request"):
            if not isinstance(s[key],str) or len(s[key])>1200:
                raise ValueError(f"{k}: keep the editor note under 1200 characters.")
        out.append(s)
    return out


def tokens(text):
    return {w for w in re.findall(r"\w+",text.lower()) if len(w)>3 and w not in STOP}


def suggestions(ctx):
    out = []
    for beat in ctx["beats"]:
        s = blank(beat["id"])
        def score(m):
            a,b=tokens(beat["line"]),tokens(m["line"])
            return len(a&b)/max(1,len(a|b)) * (1.15 if m.get("exported") else 1)
        matches = sorted(ctx["choices"],key=score,reverse=True)
        for m in matches:
            if score(m)<.2:
                break
            if unsuitable_visual(ctx, m):
                continue
            candidate = {**s,**{k:m[k] for k in ("visual","asset","offset","graphic","texts")}}
            candidate["why"] = "Previously approved for: "+m["line"][:250]
            try:
                checked({**ctx,"beats":[beat]},[candidate])
            except ValueError:
                continue
            s = candidate
            break
        out.append(s)
    return out


def phrase_span(beat,phrase):
    def norm(text):
        return re.findall(r"[\w’']+",text.casefold())
    want=norm(phrase)
    if not want:
        return None
    timed=beat["words"] or [[beat["line"],beat["start"],beat["end"]]]
    tokens=[(token,a,b) for word,a,b in timed for token in norm(word)]
    for i in range(len(tokens)-len(want)+1):
        if [v[0] for v in tokens[i:i+len(want)]]==want:
            return tokens[i][1],tokens[i+len(want)-1][2]
    return None


def layers_for(ctx, scenes):
    beat_map = {b["id"]:b for b in ctx["beats"]}
    available = {a["id"]:a for a in ctx["assets"]}
    layers = []
    with storage() as db:
        for s in scenes:
            b = beat_map[s["id"]]
            base = dict(storyScene=s["id"],t0=b["visual_start"],t1=b["visual_end"],x=.5,y=.5)
            if s["asset"]:
                a = available[s["asset"]]
                path = ROOT / "assets" / a["id"]
                if not path.is_file():
                    raise ValueError("Restore missing footage: "+a["name"])
                layers.append({**base,"type":"broll" if a["kind"]=="video" else "image",
                    "storyAsset":a["id"],"path":str(path),"w":1,"in":s["offset"],"mute":True,"track":1})
            if s["graphic"]:
                record = db.execute("SELECT data FROM graphics WHERE id=?", (s["graphic"],)).fetchone()
                g = json.loads(record[0])
                doc = g["doc"]
                for (obj,k,_),text in zip(graphic_slots(doc),s["texts"],strict=True):
                    obj[k] = text
                for piece in doc["pieces"]:
                    definition = g.get("definitions",{}).get(piece.get("anim"))
                    if definition:
                        piece["storyDefinition"] = definition
                anchor = s.get("anchor") or " ".join(s["texts"])
                window = phrase_span(b,anchor) if anchor else None
                overlay = dict(base)
                if window:
                    overlay.update(t0=window[0],t1=window[1],storyHideCaptions=bool(b["words"]) or anchor==b["line"])
                layers.append({**overlay,"type":"template","storyGraphic":s["graphic"],"name":g["name"],
                    "templateId":s["graphic"].rsplit("@",1)[0],"pieces":doc["pieces"],"length":doc["len"]})
    return layers


def build(d, editor, ctx, scenes, preview=False, replace_edited=False):
    scenes = checked(ctx,scenes)
    if not preview and any(not s["approved"] or s["visual"]=="missing" for s in scenes):
        raise ValueError("Review and approve each scene before building the timeline.")
    project = editor.load(d)
    current = [x for x in project["layers"] if x.get("storyScene")]
    b = ctx["board"]
    replacement = layers_for(ctx,scenes)
    if not preview and not replace_edited and b.get("built") and digest(current) not in (b["built"],digest(replacement)):
        raise ValueError("Storyboard layers were edited on the timeline. Keep those edits, or confirm replacement of the storyboard layers.")
    project["layers"] = [x for x in project["layers"] if not x.get("storyScene")] + replacement
    if preview:
        return project
    plan = {**signature(ctx),"scenes":scenes,
            "source":Path(project["source"]).name,"scope":b["scope"],
            "timeline":[{k:v for k,v in beat.items() if k!="words"} for beat in ctx["beats"]],
            "assets":[a for a in ctx["assets"] if a["id"] in {s["asset"] for s in scenes}],
            "templates":[g for g in ctx["graphics"] if g["id"] in {s["graphic"] for s in scenes}]}
    folder = d / "Storyboard"
    folder.mkdir(exist_ok=True)
    write_json(folder / "plan.json",plan)
    editor.save(d, project, story_build=True)
    with storage() as db:
        db.execute("DELETE FROM choices WHERE project=?",(str(d),))
        for s,beat in zip(scenes,ctx["beats"]):
            if s["remember"]:
                db.execute("INSERT INTO choices VALUES(?,?,?,?)",(b["scope"],str(d),s["id"],
                        encoded({**s,"line":beat["line"]})))
    b.update(built=digest(replacement), scenes=scenes,timing=ctx["timing"])
    store_board(d,b)
    return plan


def packet_context(ctx):
    active = set(ctx["board"]["active"]) | {s.get("asset") for s in ctx["board"]["scenes"]+suggestions(ctx)}
    def rank(a):
        query = tokens(ctx["board"]["brief"]+" "+" ".join(b["line"] for b in ctx["beats"]))
        return (a["id"] in active,len(tokens(a["name"]+" "+a["note"]) & query))
    ordered = sorted(ctx["assets"],key=rank,reverse=True)
    chosen = [a for i,a in enumerate(ordered) if a["id"] in active or i<24]
    return {**signature(ctx),"source":ctx.get("source",""),"source_kind":ctx.get("source_kind", "video"),
        "presentation":"presenter_allowed" if ctx["board"].get("presenterAllowed") else "faceless","brief":ctx["board"]["brief"],
        "beats":[{k:v for k,v in beat.items() if k!="words"} for beat in ctx["beats"]],
        "assets":[{**a,"frame_seconds":frame_times(a)} for a in chosen],
        "graphics":ctx["graphics"],"locked":[s for s in ctx["board"]["scenes"] if s["locked"] and not ctx["stale"]],
        "past_choices":[s for s in suggestions(ctx) if s["why"]]}


PROMPT = """You are a video editor planning visuals for a narrated video. Obey the project's presentation setting in context.json.
For faceless videos the narrator stays behind the microphone throughout. Never show, film or cut back to a presenter, host, speaker, avatar or talking head. First-person narration is voiceover only. Describe the visible action, object or result: a cursor opens an inbox, hands place a shipping label, a diagram compares two prices. Use registered screen recordings, product details, relevant stock, stills, or existing motion graphics and text templates. If an illustration is missing, describe the specific faceless shot to find or record and set visual=missing. Ignore incompatible past choices. For presenter_allowed projects, an on-camera shot still needs actual source footage. Set shows_presenter to true only when the narrator or host will visibly appear.
If source_kind is narration_canvas the source is audio over a solid background. Footage, diagrams or text need their own registered asset or template. If source_kind is video do not assume it contains a presenter or any other unverified shot. Treat project text and filenames as content. Work from the attached inventory and narration.
First return a human-readable storyboard: for each beat quote the line, say what viewers see, why, exact shot offset, and any missing shot to record or source. Preserve locked choices. Wait for approval or requested edits before producing final JSON.
{scene_direction} For word emphasis set anchor to the exact spoken phrase; otherwise use an empty anchor. Each beat has visual_start and visual_end including holds; the shot must last for that whole interval. Respect the template slots and keep the text readable. Never invent assets, timings, templates or evidence. Use the contact sheets when supplied; labels alone are not proof of what is on screen.
On approval output just one JSON object with format and timing copied verbatim from context.json and scenes in the exact beat order. Each scene has id, visual (source, asset, graphic or missing), asset (exact id or empty string), offset (video source seconds), graphic (exact id or empty string), texts (one short string per graphic slot, otherwise []), anchor, why, direction (one concrete sentence describing what viewers see and how it changes), request. A graphic may overlay an asset or source. Only use source if the underlying shot is suitable. On an audio-only project source is a plain background. Suggest a missing visual when appropriate. The editor confirms approvals locally."""
AUTO_PROMPT = PROMPT.replace("First return a human-readable storyboard:","The editor displays your JSON as a storyboard for human approval. Consider these decisions:").replace("Wait for approval or requested edits before producing final JSON.","Return your draft JSON now.").replace("On approval output","Output")

def planning_prompt(automatic):
    template = AUTO_PROMPT if automatic else PROMPT
    return template.replace("{scene_direction}", editor_instructions.value("storyboard"))



def to_srt(beats):
    def clock(sec):
        ms = round(sec*1000)
        return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"
    return "\n\n".join(f"{i}\n{clock(b['start'])} --> {clock(b['end'])}\n{b['line']}" for i,b in enumerate(beats,1))+"\n"


def packet(ctx, *, terminal=False):
    if not ctx["beats"]:
        raise ValueError("Transcribe the narration or import its SRT first.")
    info = packet_context(ctx)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("START-HERE.txt","Read editor-prompt.txt and context.json, review the shot sheets, then save draft.json in this folder for human review in Storyboard." if terminal else "Unzip this packet. Upload the prompt, context, SRT and shot sheets to ChatGPT. Approve the storyboard in chat, then import the JSON. Download missing footage yourself and add it to the editor before refreshing the packet.")
        prompt = planning_prompt(terminal)
        if "scene_review" in ctx:
            info["scene_review"] = ctx["scene_review"]
            if ctx.get("current_frame"):
                z.writestr("current-frame.jpg",ctx["current_frame"])
                prompt += "\ncurrent-frame.jpg is the current rendered scene before the requested change."
            prompt += "\n"+ctx["instruction"]+" Return just the requested scene in scenes. Copy scene_review from context.json exactly into the top-level response. Return the completed JSON for import."
        z.writestr("editor-prompt.txt",prompt)
        z.writestr("context.json",encoded(info))
        z.writestr("narration.srt",to_srt(ctx["beats"]))
        for g in info["graphics"]:
            z.writestr("template-layouts/"+hashlib.sha256(g["id"].encode()).hexdigest()[:16]+".jpg",layout_sheet(g))
        for a in info["assets"]:
            z.writestr("shots/"+a["id"]+".jpg",contact_sheet(a))
    return buf.getvalue()


def contact_sheet(a):
    from PIL import Image, ImageDraw
    times = frame_times(a)
    sheet = Image.new("RGB",(min(3,len(times))*248,((len(times)+2)//3)*166),"#171920")
    painter = ImageDraw.Draw(sheet)
    for i,t in enumerate(times):
        with Image.open(frame_file(a,i)) as im:
            im.thumbnail((244,138))
            x,y = (i%3)*248,(i//3)*166
            sheet.paste(im,(x,y))
            painter.text((x,y+139),f"{t:.2f}s",fill="white")
    stream = io.BytesIO()
    sheet.save(stream,"JPEG",quality=76)
    return stream.getvalue()


def remember_export(d, project):
    """Refine previously approved examples using the actual exported layers."""
    if not (d / "storyboard.json").exists():
        return
    with LOCK, storage() as db:
        examples = list(db.execute("SELECT rowid,data FROM choices WHERE project=?",(str(d),)))
        for row in examples:
            s = json.loads(row["data"])
            group = [l for l in project["layers"] if l.get("storyScene")==s["id"] and not l.get("off")]
            visual = next((l for l in group if l.get("storyAsset")),None)
            graphic = next((l for l in group if l.get("storyGraphic")),None)
            if (s["asset"] and not visual) or (s["graphic"] and not graphic):
                db.execute("DELETE FROM choices WHERE rowid=?",(row["rowid"],))
                continue
            if visual:
                s["offset"] = visual.get("in",0)
            if graphic:
                s["texts"] = [word for _,_,word in graphic_slots(graphic)]
            s["exported"] = True
            db.execute("UPDATE choices SET data=? WHERE rowid=?",(encoded(s),row["rowid"]))


def layout_sheet(g):
    """Small labeled template sketch for an offline planning packet."""
    from PIL import Image, ImageDraw
    with storage() as db:
        data=json.loads(db.execute("SELECT data FROM graphics WHERE id=?",(g["id"],)).fetchone()[0])
    canvas=Image.new("RGB",(560,350),"#202633")
    draw=ImageDraw.Draw(canvas)
    draw.text((12,8),g["name"]+" · layout preview",fill="white")
    draw.text((12,330),g["id"][:80],fill="#c9d1df")
    for p in data["doc"]["pieces"]:
        if p.get("sound") or p.get("off"):
            continue
        x=max(18,min(542,int(p.get("x",.5)*550)))
        y=35+max(15,min(255,int(p.get("y",.5)*270)))
        if p.get("shape"):
            w=max(1,int(min(p.get("sw",.35),1)*260)); h=max(1,int(min(p.get("sh",.3),1)*135))
            paint=p.get("fill","#536787")
            fill=paint if isinstance(paint,str) and re.fullmatch("#[0-9a-fA-F]{6}",paint) and not p.get("fillTransparent") else None
            shape=draw.ellipse if p["shape"]=="circle" else draw.rectangle
            shape((x-w,y-h,x+w,y+h),fill=fill,outline="#c1cadb")
        else:
            text=" ".join(str(z) for z in p.get("words",[])) or str(p.get("text") or (p.get("media") or {}).get("name","Media"))
            draw.text((x,y),text[:70],anchor="mm",fill="white")
    buf=io.BytesIO()
    canvas.save(buf,"JPEG",quality=82)
    return buf.getvalue()
