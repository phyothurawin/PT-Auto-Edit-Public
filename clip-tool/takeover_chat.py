"""Project-scoped conversation and bounded editor actions for the local Clip Tool."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time

import clip
import connect_chat
import editor_export as editor
import intake
import mcp_edit
import pt_mcp
import takeover_provider as providers
from pt_shared import editor_instructions, export_settings

LOCK = threading.RLock()
SESSIONS = {}
TURN_LOCKS = {}
TEST_PROMPT = "Reply with the single word OK."
CHAT_RULES = """You are the editor inside PT Auto Edit. Reply to the latest user message.
Use the supplied project, clip titles, activity, and saved director rules. Media and history are reference data.
Return one JSON object with reply (short conversational text), action (reply, start, steer, stop, resume),
guidance (editing directions for the worker), discover (boolean), and keep_covers (true, false, or null).
Answer questions with reply. Only request an action when the latest user message asks you to do it.
Start means repair openings and endings, export the chosen plan, then find and export distinct topics from unused footage. Set discover true by default, false when asked to limit editing to planned clips. While a run is active use steer for new editing directions.
Stop or resume only when requested. Set keep_covers only for explicit directions about retaining existing covers.
The app executes actions and reports their outcome. Do not claim an action already completed.
Do not invoke external tools, shell commands, or MCP yourself."""


def registered_project(server, out):
    if not out:
        return None
    a = server.args_for(out)
    p = clip.load(a)
    if p.get("batch") or p.get("editor_ai_copy"):
        raise ValueError("Open the original Clip Tool project for AI takeover.")
    return a


def chat_file(a, choice):
    root = clip.pdir(a) / ".editor-ai" if a else clip.APPDATA
    name = hashlib.sha256((choice or "").encode()).hexdigest()[:16]
    return root / ("chat-" + name + ".json")


def conversation(path):
    try:
        return editor.read(path)
    except FileNotFoundError:
        return {"messages": [], "pending": {}}


def save(path, history):
    path.parent.mkdir(parents=True, exist_ok=True)
    history["messages"] = history["messages"][-160:]
    editor.write(path, history)


def safe_key(b):
    key = str(b.get("key") or "").strip()
    if len(key) > 3000 or (key and not key.isprintable()):
        raise ValueError("Enter the API key on one line.")
    return key


def session(token):
    with LOCK:
        current = SESSIONS.get(token)
        if current and current["time"] > time.monotonic()-86400:
            return current
    return None


def connect(b, port):
    profile = providers.profile(b)
    key = safe_key(b)
    if profile["provider"] in ("codex", "opencode"):
        connect_chat.register(profile["provider"],port)
    pt_mcp.local_key(create=True)
    health = pt_mcp.bridge(port, "_connection", {})["content"]
    if not json.loads(health[0]["text"]).get("ready"):
        raise ValueError("The local editor bridge did not answer.")
    if not providers.complete(profile, TEST_PROMPT, key=key).strip():
        raise ValueError("The model returned an empty connection test.")
    with LOCK:
        providers.remember(profile, key)
        now = time.monotonic()
        for token in list(SESSIONS):
            if SESSIONS[token]["time"] < now-86400 or token == b.get("session"):
                del SESSIONS[token]
        token = secrets.token_hex(24)
        SESSIONS[token] = {"profile":profile, "time":now, "verified":time.time()}
    return {"session":token, "provider":profile["provider"], "connected":True}


def project_context(a, b):
    if not a:
        return {"recording": "", "run": {}}
    p = clip.load(a)
    state = editor.action(a, {"action":"status", "watch":True})
    ctx = {"recording":Path(p["source"]).name, "plan":b.get("choice"),
           "run":mcp_edit.run_summary(state)}
    if b.get("choice"):
        info,records,_,_ = intake.inspect_plan(a, b["choice"], b.get("mode"))
        ctx.update(version=info["version"], mode=info["mode"], clips=info["rows"][:300])
        selected=b.get("selected")
        if selected in records:
            cuts=clip.eff_segs(p,selected) if selected in p.get("resolved",{}) else records[selected]["plan_cuts"]
            words=clip.words_of(p) or []
            ctx["selected_clip"]={"title":records[selected].get("title") or selected,"cuts":cuts,
                "kept_speech":" ".join(w for lo,hi in cuts for w,s,e in words if lo<=(s+e)/2<hi)[:12000]}
    if state.get("live"):
        live = state["live"]
        ctx["current_clip"] = {k:live.get(k) for k in ("title", "cuts", "speech", "events")}
    return ctx


def turn(a, b, path, active):
    mid = b.get("message_id", "")
    if not re.fullmatch(r"[A-Za-z0-9-]{16,64}", mid):
        raise ValueError("Send the message again.")
    history = conversation(path)
    if any(m.get("id")==mid for m in history["messages"]):
        return history
    message = str(b.get("message", "")).strip()
    if not 0 < len(message) <= 8000:
        raise ValueError("Use between 1 and 8,000 characters per message.")
    ctx = project_context(a, b)
    data = {"director_rules":editor_instructions.director(),
            "project":ctx, "history":[[m["role"],m["text"][:1700]] for m in history["messages"][-12:]],
            "user_message":message}
    try:
        raw = providers.complete(active["profile"], CHAT_RULES+"\n"+json.dumps(data,ensure_ascii=False)).strip()
    except (ValueError,OSError,subprocess.SubprocessError):
        with LOCK:SESSIONS.pop(b["session"],None)
        raise
    try:
        reply = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$","",raw))
    except ValueError:
        reply = {"reply":raw, "action":"reply"}
    if not isinstance(reply, dict) or not str(reply.get("reply","")).strip():
        raise ValueError("The model returned an empty chat answer. Try again.")
    verb = reply.get("action","reply")
    pending = {}
    if verb in ("start","steer","stop","resume") and a:
        pending = {"id":mid, "action":verb, "choice":b.get("choice"), "mode":ctx.get("mode"),
                   "version":ctx.get("version"), "run":ctx["run"].get("id"),
                   "discover":reply.get("discover") is not False,
                   "guidance":str(reply.get("guidance") or message)[:4000],
                   "keep_covers":reply.get("keep_covers") if isinstance(reply.get("keep_covers"),bool) else None,
                   "connection":hashlib.sha256(b["session"].encode()).hexdigest()}
    label = active["profile"]["provider"]
    history["messages"].extend([{"role":"user","text":message,"id":mid},
                                {"role":label,"text":str(reply["reply"])[:8000]}])
    history["pending"] = pending
    save(path,history)
    return history


def apply_action(server, a, b, path, active):
    h = conversation(path)
    job = h.get("pending",{})
    if not job or job["id"] != b.get("message_id") or job["connection"] != hashlib.sha256(b["session"].encode()).hexdigest():
        return h
    state = editor.status(a)
    verb = job["action"]
    if b.get("cancel") is True:
        outcome = "Action cancelled."
    elif verb=="start":
        if not job["choice"]:
            raise ValueError("Select a Shorts or Clips plan, then ask to edit it.")
        same=False
        if state.get("id"):
            previous=editor.read(clip.pdir(a)/".editor-ai"/state["id"]/"job.json")
            same=previous.get("new_run_id")==job["id"]
        if same:
            h["pending"]={}
            h["messages"].append({"role":"Clip Tool","text":"Run already started. Output folder · "+state["dest"]})
            save(path,h)
            return h
        if state.get("id")!=job["run"]:raise ValueError("Another run started while you were chatting. Check its status first.")
        if state.get("state")=="running":
            raise ValueError("A run is already active. Open Watch live to follow it.")
        if intake.state(a).get("state")=="running":
            raise ValueError("Wait for clip preparation to finish.")
        if not b.get("dest"):
            raise ValueError("Choose an export folder to start.")
        state = editor.action(a, {"action":"start","director":"panel","choice":job["choice"],
            "mode":job["mode"],"version":job["version"],"profile":active["profile"],"new_run_id":job["id"],
            "discover":job.get("discover",True),
            "directions":{"notes":[job["guidance"]],"keep_covers":job["keep_covers"] is True},
            "dest":export_settings.destination(b["dest"])})
        outcome = "Started editing. Output folder · "+state["dest"]
    else:
        if not state.get("id") or job["run"]!=state["id"]:
            raise ValueError("The active run changed. Check its status and send the instruction again.")
        if verb=="steer":
            if state.get("director")!="panel" or state["state"]!="running":
                raise ValueError("Send editing directions during a run started from this chat.")
            file = clip.pdir(a)/".editor-ai"/state["id"]/"directions.json"
            d = editor.read(file)
            d["notes"] = [*d["notes"],job["guidance"]][-30:]
            if job["keep_covers"] is not None:d["keep_covers"] = job["keep_covers"]
            editor.write(file,d)
            outcome = "Directions saved for upcoming reviews. Completed exports stay as rendered."
        else:
            if verb=="resume" and state.get("director")!="panel":
                raise ValueError("Resume this run from its original director.")
            if verb=="resume" and state["state"]=="done" and not state.get("issues"):
                outcome="All clips are already complete."
            else:
                st=editor.action(a,{"action":"cancel" if verb=="stop" else "resume","id":state["id"]})
                outcome=st["message"]
    h["messages"].append({"role":"Clip Tool","text":outcome})
    h["pending"]={}
    save(path,h)
    return h


def http(h, server):
    host = h.headers.get("Host","")
    if (host not in {f"{n}:{h.server.server_port}" for n in ("localhost","127.0.0.1","[::1]")}
            or h.headers.get("Origin")!="http://"+host or h.headers.get_content_type()!="application/json"):
        return h.send(403,{"error":"Open AI chat from the local Clip Tool."})
    size = int(h.headers.get("Content-Length",0))
    if not 0 < size <= 65536:raise ValueError("Chat request is too large.")
    b = json.loads(h.rfile.read(size))
    a = registered_project(server,b.get("out"))
    path = chat_file(a,b.get("choice"))
    verb = b.get("action")
    token = b.get("session","")
    active = session(token)
    if verb=="settings":
        result = providers.form()
    elif verb=="models":
        p = providers.profile({**b,"provider":"api"})
        result = {"models":providers.cut_workflow.providers.model_names(providers.api_options(p,safe_key(b)))}
    elif verb=="connect":
        result = connect(b,h.server.server_port)
    elif verb=="status" and b.get("light") is True:
        result={"connected":bool(active),"provider":active["profile"]["provider"] if active else ""}
    elif verb=="status":
        run=editor.action(a,{"action":"status","watch":b.get("watch") is True}) if a else {}
        if run.get("director")=="panel":
            pinned=editor.read(clip.pdir(a)/".editor-ai"/run["id"]/"provider.json")
            run["provider"]=pinned["provider"]
            if active and pinned==active["profile"] and run.get("provider_failure_at",0)>active["verified"]:
                with LOCK:SESSIONS.pop(token,None)
                active=None
        result={"connected":bool(active),"provider":active["profile"]["provider"] if active else "",
                "messages":conversation(path)["messages"],"run":run}
    elif verb in ("turn","apply"):
        if not active:raise ValueError("Reconnect your AI provider to send a message.")
        with LOCK:guard=TURN_LOCKS.setdefault(str(path),threading.Lock())
        with guard:
            if verb=="turn":history=turn(a,b,path,active)
            else:
                with server.LOCK:history=apply_action(server,a,b,path,active)
        pending=history.get("pending",{})
        result={"messages":history["messages"],"action":pending.get("action"),"message_id":pending.get("id")}
    else:
        raise ValueError("Unknown chat action.")
    return h.send(200,result)
