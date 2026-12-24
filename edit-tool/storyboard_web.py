"""Local Storyboard routes shared by the three planning modes."""
import io
import json
import zipfile
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import storyboard_agent as agent
import scene_review
import storyboard as sb
import storyboard_keys as keys
import storyboard_providers as providers

PREFIX = "/api/ed/storyboard/"
HERE = Path(__file__).resolve().parent


def require_local(h):
    origin = h.headers.get("Origin")
    host = h.headers.get("Host", "")
    if urlsplit("//" + host).hostname not in {"localhost", "127.0.0.1", "::1"} or (origin and urlsplit(origin).netloc != host):
        raise ValueError("Open Storyboard from the local editor.")


def timing_for(d, original, ed, aligned=()):
    if aligned:
        sb.write_json(d/"words.json",aligned)
        return
    if (d/"storyboard-cues.json").is_file() or ed.words(d):
        return
    srt=original.with_suffix(".srt")
    if srt.is_file():
        try:
            sb.write_json(d/"storyboard-cues.json",sb.parse_srt(srt.read_text(encoding="utf-8-sig"),ed.load(d)["duration"]))
            return
        except (ValueError, UnicodeError):
            pass
    ed.start_transcribe(d)


def open_narration(b, ed):
    created = sb.ROOT / "projects" / uuid.uuid4().hex
    created.mkdir(parents=True)
    try:
        aligned = []
        if b.get("speech"):
            source,aligned = providers.speech(b,created)
            original_path=source
        else:
            source = Path(b["path"])
            original_path=source
            if not source.is_file() or source.suffix.lower() not in sb.AUDIO | sb.VIDEO:
                raise ValueError("Choose an existing narration or video.")
            if source.suffix.lower() in sb.VIDEO:
                d = Path(ed.open_video(str(source.resolve())))
                created.rmdir()
                if not (d/"storyboard.json").exists():
                    initial_board(d,b)
                timing_for(d,source,ed)
                return d
            original = created/source.name
            shutil.copyfile(source,original)
            source = original
        width,height = (1080,1920) if b.get("aspect")=="portrait" else (1920,1080)
        dur = ed.clip.probe_len(source)
        out = created/(source.stem+" - storyboard.mp4")
        cmd=["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",f"color=c=0x171920:s={width}x{height}:r=24",
             "-i",str(source),"-map","0:v","-map","1:a:0","-t",str(dur),"-c:v","libx264","-preset","ultrafast",
             "-tune","stillimage","-threads","2","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k",str(out)]
        subprocess.run(cmd,capture_output=True,check=True)
        d = Path(ed.open_video(str(out)))
        initial_board(d,b)
        board = sb.board(d)
        board["narrationName"] = source.name
        sb.store_board(d,board)
        timing_for(d,original_path,ed,aligned)
        return d
    except BaseException:
        shutil.rmtree(created,ignore_errors=True)
        raise


def initial_board(d,b):
    state=sb.initial()
    state.update(scope=sb.collection(b.get("scope")),presenterAllowed=b.get("presenterAllowed") is True,brief=str(b.get("brief",""))[:60000])
    sb.store_board(d,state)


def stamp(d, b):
    board = sb.board(d)
    if b.get("revision")!=board["revision"]:
        raise ValueError("The storyboard changed in another window. Reload it before saving.")
    return board


def attach(d, scope, items):
    with sb.LOCK:
        board=sb.board(d)
        if board["scope"]!=scope:
            raise ValueError("The collection changed. Reload the storyboard.")
        board["active"]=list(dict.fromkeys(board["active"]+[x["id"] for x in items]))
        sb.store_board(d,board)
    return {"added":len(items)}


def graphic(b, ed):
    title = str(b.get("name","")).strip()[:70]
    labels = [s.strip() for s in b.get("labels",[]) if isinstance(s,str) and s.strip()]
    if not title or not 1<=len(labels)<=4 or any(len(t)>100 for t in labels):
        raise ValueError("Name the graphic and enter one to four short lines.")
    anim = b.get("anim","rise-blur")
    if anim not in {"pop","rise-blur","slide","fade"}:
        raise ValueError("Choose a supported entrance.")
    pieces=[]
    for i,label in enumerate(labels):
        pieces.append(dict(type="motion",pieceId="text"+str(i),anim=anim,text=label,x=.5,
            y=.5+(i-(len(labels)-1)/2)*.11,color="#FFFFFF" if i else "#FFD875",size=.07,autoWidth=True,
            d=.6,rt0=i*.14,rt1=3))
    item={"id":"board-"+uuid.uuid4().hex,"kind":"creation","category":"Storyboard",
          "name":title,"doc":{"len":3,"bg":"black","pieces":pieces}}
    ed.save_one_pick(item,None)
    return {"id":item["id"]}


def get(h, action, q, ed):
    static={"ui":("storyboard.html","text/html; charset=utf-8"),"app.js":("storyboard.js","text/javascript"),
            "style.css":("storyboard.css","text/css")}
    if action in static:
        name,kind=static[action]
        return h.send(200,(HERE/name).read_bytes(),kind)
    d=ed.check(q.get("proj",""))
    if action=="state":
        ctx=sb.state(d,ed)
        ctx["suggested"]=sb.suggestions(ctx)
        ctx.pop("choices")
        project=ed.load(d)
        ctx["transcription"]=ed.JOBS.get(str(d),{}).get("transcribe",{}).copy()
        ctx["exportJob"] = ed.status(d)["jobs"].get("export", {})
        ctx["source"]=Path(project["source"]).name
        ctx["orientation"]="portrait" if project["height"]>project["width"] else "landscape"
        return h.send(200,ctx)
    if action == "narration":
        source = Path(ed.load(d)["source"])
        original = sb.board(d).get("narrationName") or "Narration.mp3"
        if (source.parent.parent == sb.ROOT/"projects" and original == Path(original).name
                and Path(original).suffix.lower() in {".mp3",".wav",".m4a",".aac"}
                and (source.parent/original).is_file()):
            import mimetypes
            return ed.serve_file(h, source.parent/original, mimetypes.guess_type(original)[0] or "audio/mpeg")
        if source.suffix.lower() in {".mp4", ".m4v"}:
            return ed.serve_file(h, source, "video/mp4")
        folder = d/"Storyboard"
        folder.mkdir(exist_ok=True)
        audio = folder/"narration-preview.m4a"
        if not audio.exists() or audio.stat().st_mtime < source.stat().st_mtime:
            with tempfile.TemporaryDirectory(dir=folder) as td:
                temp = Path(td)/audio.name
                subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(source),"-vn","-c:a","aac",str(temp)],
                               capture_output=True, check=True)
                temp.replace(audio)
        return ed.serve_file(h, audio, "audio/mp4")
    if action=="layout":
        g=next((g for g in sb.state(d,ed)["graphics"] if g["id"]==q["id"]),None)
        if not g: raise ValueError("Unknown template.")
        return h.send(200,sb.layout_sheet(g),"image/jpeg")
    if action=="sheet":
        asset=sb.assets(sb.board(d)["scope"]).get(q["asset"])
        if not asset:
            raise ValueError("Unknown asset.")
        return h.send(200,sb.contact_sheet(asset),"image/jpeg")
    if action=="packet":
        return h.send(200,sb.packet(sb.state(d,ed)),"application/zip")
    if action=="preview":
        return ed.serve_file(h,d/"Storyboard"/"rough-cut.mp4","video/mp4")
    if action=="plan":
        return h.send(200,(d/"Storyboard"/"plan.json").read_bytes(),"application/json")
    raise ValueError("Unknown storyboard action.")


def current_frame(d,ctx,ed):
    scene,_ = scene_review.selected(ctx,ctx["target"])
    if scene["visual"] != "missing":
        try:
            ctx["current_frame"] = scene_review.frame(d,{"scene":scene,"timing":ctx["timing"]},ed)
        except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
            ctx["instruction"] += " The current frame is unavailable. Use the scene description and available inventory."


def review_packet(b, ed):
    d = ed.check(b["proj"])
    with sb.LOCK:
        stamp(d,b)
        ctx = scene_review.request(sb.state(d,ed),b["scene"],b["intent"],b.get("feedback"))
    current_frame(d,ctx,ed)
    return sb.packet(ctx)


def post(action,b,ed):
    if action == "models":
        return {"models":providers.model_names(b)}
    if action == "codex-setup":
        return {"message": providers.codex_client().local_setup()}
    if action == "test-key":
        if b.get("provider") == "codex":
            client = providers.codex_client()
            if not client.complete("Reply with the single word OK.", cwd=client.storyboard_directory(),
                                   timeout=client.LIVE_TEST_SECONDS).strip():
                raise ValueError("Codex returned no text.")
            return {"message":"Connected. Your local Codex CLI answered a test message."}
        return {"message": providers.test_connection(b)}
    if action == "keys":
        if "provider" not in b:
            return agent.status()
        if b["provider"] == "agent":
            if b.get("remove") is True:
                keys.configure("agent", remove=True)
                if agent.settings()["base"] == agent.LEGACY and keys.saved("mixroute"):
                    keys.configure("mixroute", remove=True)
            else:
                agent.save(agent.config(b), b.get("value"))
            return agent.status()
        keys.configure(b["provider"], b.get("value"), remove=b.get("remove") is True)
        return agent.status()
    if action=="open":
        return {"proj":str(open_narration(b,ed))}
    if action=="polish":
        text=b["brief"].strip()
        if not text:
            raise ValueError("Enter a draft script.")
        return {"text":providers.completion(b,sb.editor_instructions.value("polish")+"\nReturn only the revised script.\n"+text)}
    d=ed.check(b.get("proj",""))
    state=sb.board(d)
    scope=state["scope"]
    if action in {"terminal-packet", "terminal-result"}:
        board = stamp(d,b)
        ctx = sb.state(d,ed)
        root = d/"Storyboard"/"Codex"
        folder = root/f"{board['revision']}-{ctx['timing'][:12]}"
        reply = folder/"draft.json"
        if action == "terminal-packet":
            if not folder.exists():
                data = sb.packet(ctx, terminal=True)
                root.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=root) as temp:
                    stage = Path(temp)/"packet"
                    with zipfile.ZipFile(io.BytesIO(data)) as packet:
                        packet.extractall(stage)
                    with sb.LOCK:
                        if not folder.exists():
                            stage.rename(folder)
            return {"prompt": f"Read editor-prompt.txt, context.json and narration.srt in this folder:\n{folder}\n"
                              f"Inspect the included shot sheets and template layouts. Write the proposed storyboard JSON to this file:\n{reply}\n"
                              "I will review and approve each scene in PT Auto Edit."}
        if not reply.is_file():
            raise ValueError("The current draft.json is not ready. Paste the request into Codex and wait for it to save the file.")
        b = {**b, "plan": json.loads(reply.read_text(encoding="utf-8-sig"))}
        action = "import"
    if action=="asset":
        path=Path(b["path"])
        if path.is_dir():
            files=sorted(f for f in path.rglob("*") if f.suffix.lower() in sb.IMAGE|sb.VIDEO and f.is_file())
        else:
            files=[path]
        if not files:
            raise ValueError("No supported images or videos in this folder.")
        return attach(d,scope,[sb.import_file(p,scope,b.get("note","")) for p in files])
    if action=="ocr":
        if not shutil.which("tesseract"):
            raise ValueError("Install Tesseract OCR and restart the editor, or enter shot notes manually.")
        a=sb.assets(scope).get(b["asset"])
        if not a: raise ValueError("Unknown asset.")
        readings=[]
        with tempfile.TemporaryDirectory() as td:
            frame=Path(td)/"sample.png"
            for t in sb.frame_times(a):
                subprocess.run(["ffmpeg","-nostdin","-loglevel","error","-y","-ss",str(t),"-i",str(sb.ROOT/"assets"/a["id"]),
                    "-vf","scale=1280:-2","-frames:v","1","-threads","1",str(frame)],check=True,capture_output=True)
                text=subprocess.check_output(["tesseract",str(frame),"stdout","--psm","11"],stderr=subprocess.DEVNULL,timeout=60)
                line=" ".join(text.decode(errors="replace").split())[:480]
                if line: readings.append({"second":t,"text":line})
        with sb.storage() as db:
            row=db.execute("SELECT data FROM assets WHERE scope=? AND id=?",(scope,a["id"])).fetchone()
            a=json.loads(row[0])
            a["screen_text"]=readings
            db.execute("UPDATE assets SET data=? WHERE scope=? AND id=?",(sb.encoded(a),scope,a["id"]))
        return {"frames":len(readings)}
    if action=="note":
        with sb.storage() as db:
            a=sb.assets(scope).get(b["asset"])
            if not a:
                raise ValueError("Unknown asset.")
            a["note"]=str(b["note"])[:800]
            db.execute("UPDATE assets SET data=? WHERE id=? AND scope=?",(sb.encoded(a),a["id"],scope))
        return {}
    if action=="graphic":
        return graphic(b,ed)
    if action=="stock":
        result=providers.stock(b,scope)
        if isinstance(result, dict):
            return {**attach(d, scope, [result]), "asset": result["id"]}
        return {"results": result}
    if action=="image":
        return attach(d,scope,[providers.image_asset(b,scope)])
    if action=="link":
        return attach(d,scope,[providers.linked_video(b,scope)])
    if action=="cutout":
        a=sb.assets(scope).get(b["asset"])
        if not a or a["kind"]!="image":
            raise ValueError("Choose a still image for background removal.")
        try:
            from rembg import remove
        except ImportError as e:
            raise ValueError("Install rembg[cpu] into the editor's Python environment to make cutouts.") from e
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/(Path(a["name"]).stem+" cutout.png")
            path.write_bytes(remove((sb.ROOT/"assets"/a["id"]).read_bytes()))
            return attach(d,scope,[sb.import_file(path,scope,a["note"],a["credit"])])
    if action=="transcribe":
        if not ed.words(d):
            ed.start_transcribe(d)
        return {}
    if action=="draft":
        ctx=sb.state(d,ed)
        if not ctx["beats"]:
            raise ValueError("Transcribe the audio or supply its SRT first.")
        target = b.get("scene")
        if target:
            ctx = scene_review.request(ctx,target,b.get("intent","revise"),b.get("feedback"))
            if b.get("mode")=="codex" or agent.config(b).get("previews",True):
                current_frame(d,ctx,ed)
        try:
            response=providers.draft(b,ctx)
        except RecursionError as exc:
            import traceback
            trace = traceback.extract_tb(exc.__traceback__)[-12:]
            location = " > ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in trace)
            (d/"storyboard-draft-error.txt").write_text(location, encoding="utf8")
            raise ValueError("Draft stopped while preparing the scene plan. Diagnostic saved to " +
                             str(d/"storyboard-draft-error.txt")) from exc
        if target:
            def apply_proposal(proposal):
                with sb.LOCK:
                    board=stamp(d,b)
                    return scene_review.apply(d,sb.state(d,ed),board,ctx["scene_review"],proposal)
            try:
                return apply_proposal(response)
            except scene_review.RepeatedIdea:
                ctx["instruction"] += " Your first proposal repeated the same shot. Choose a genuinely different visual."
                return apply_proposal(providers.draft(b,ctx))
        b={**b,"plan":response}
        action="import"
    if action=="preview":
        with sb.LOCK:
            stamp(d,b)
            ctx=sb.state(d,ed)
            if ctx["stale"]:
                raise ValueError("The narration changed. Refresh the storyboard.")
            project=sb.build(d,ed,ctx,ctx["board"]["scenes"],preview=True)
        folder=d/"Storyboard"
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as td:
            temp=Path(td)/"rough-cut.mp4"
            cmd=ed.build_cmd(d,project)+["-c:v","libx264","-threads","2","-preset","ultrafast","-crf","28",
                "-c:a","aac","-pix_fmt","yuv420p","-movflags","+faststart",str(temp)]
            res=subprocess.run(cmd,capture_output=True)
            if res.returncode:
                raise ValueError("Rough cut failed: "+res.stderr.decode(errors="replace")[-400:])
            temp.replace(folder/"rough-cut.mp4")
        return {}
    with sb.LOCK:
        board=stamp(d,b)
        if action=="brief":
            board["brief"]=str(b.get("brief",""))[:60000]
            if "presenterAllowed" in b:
                board["presenterAllowed"] = b["presenterAllowed"] is True
            if sb.collection(b.get("scope"))!=scope:
                if board["scenes"] or board["active"]:
                    raise ValueError("Choose the collection before attaching media or drafting scenes.")
                board["scope"]=sb.collection(b["scope"])
        elif action=="srt":
            rows=sb.parse_srt(b["srt"],ed.load(d)["duration"])
            sb.write_json(d/"storyboard-cues.json",rows)
        else:
            ctx=sb.state(d,ed)
            if action=="seed":
                candidates=sb.suggestions(ctx)
                if not ctx["stale"]:
                    locked={s["id"]:s for s in board["scenes"] if s["locked"]}
                    candidates=[locked.get(s["id"],s) for s in candidates]
                board["scenes"]=sb.checked(ctx,candidates)
            elif action in ("import","save","build","create"):
                plan=b["plan"]
                if action=="import" and isinstance(plan,dict) and "scene_review" in plan:
                    return scene_review.apply(d,ctx,board,plan["scene_review"],plan)
                if not isinstance(plan,dict) or any(plan.get(k)!=v for k,v in sb.signature(ctx).items()):
                    raise ValueError("This plan belongs to a different narration or edit. Export a fresh packet.")
                scenes=sb.checked(ctx,plan["scenes"],imported=action=="import")
                if action == "create":
                    if ed.status(d)["jobs"].get("export", {}).get("state") != "running":
                        sb.build(d,ed,ctx,scenes,replace_edited=b.get("replaceEdited") is True)
                        ed.start_export(d)
                    return {"revision":sb.board(d)["revision"]}
                if action=="build":
                    return sb.build(d,ed,ctx,scenes,replace_edited=b.get("replaceEdited") is True)
                board["scenes"]=scenes
            else:
                raise ValueError("Unknown storyboard action.")
            board["timing"]=ctx["timing"]
        sb.store_board(d,board)
        return {"revision":board["revision"]}
