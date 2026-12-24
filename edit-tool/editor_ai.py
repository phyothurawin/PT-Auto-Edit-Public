"""Endpoint-bound AI connections shared by titles, the director and rendered UI cards."""
import json
import re
from urllib.parse import urlsplit
import os
import sys
from pathlib import Path

import storyboard_agent as agent
import storyboard_keys as keys
import storyboard_providers as providers
import storyboard as store

clip_tool_dir = str(Path(__file__).resolve().parents[1]/"clip-tool")
if clip_tool_dir not in sys.path:
    sys.path.append(clip_tool_dir)

DEFAULTS = {
    "flashx": ("GLM-4.7-FlashX", "https://api.z.ai/api/paas/v4", "glm-4.7-flashx"),
    "qwen": ("Qwen3.5-Flash", "https://openrouter.ai/api/v1", "qwen/qwen3.5-flash-02-23"),
    "luna": ("GPT-6 Luna", "https://api.openai.com/v1", "gpt-6-luna"),
    "card": ("Graphic Design", "https://api.z.ai/api/paas/v4", "glm-4.7-flash"),
}
GLM_BASE = DEFAULTS["card"][1]
def preferences():
    path = store.ROOT / "editor-ai.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

def profile(name, prefs):
    if name == "main":
        return agent.config({})
    title, base, model = DEFAULTS[name]
    return {"base":base, "model":model, "protocol":"openai", "enabled":False, **prefs.get(name, {})}

def secret(name, opts):
    if name != "main":
        raw = keys.saved("studio-"+name)
        if raw:
            record = json.loads(raw)
            if record["base"] == opts["base"]:
                return record["token"]
    if name in DEFAULTS and opts["base"]==DEFAULTS[name][1] and (token:=os.environ.get(keys.PROVIDERS["studio-"+name])):
        return token
    return None if name=="card" else agent.token(opts)

def writer_options(prefs):
    import clip_ai_cli
    path = store.ROOT.parent / "cut-reviewer.json"
    shared = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {"provider":"api", **clip_ai_cli.options(shared), **prefs.get("writer",{})}

def checked_writer(data):
    import clip_ai_cli
    kind = data.get("provider", "api")
    if kind not in ("api","codex","opencode","local"):
        raise ValueError("Choose an available prompt writer.")
    return {"provider":kind, **clip_ai_cli.options(data)}

def write_brief(prompt, options=None):
    import clip_ai_cli
    opts = options or writer_options(preferences())
    kind = opts["provider"]
    if kind == "api":
        return complete(prompt,"writer",lambda text:text.strip(),mode="configured")
    if kind == "codex":
        return providers.completion({"mode":"codex"},prompt),"Codex"
    return clip_ai_cli.complete(kind,prompt,opts),("Local AI" if kind=="local" else "OpenCode")

def status():
    prefs = preferences()
    result = {}
    for name in ("main", *DEFAULTS):
        opts = profile(name, prefs)
        result[name] = {**opts, "configured":bool(secret(name, opts))}
    return {"profiles":result, "keyFile":str(keys.env.location()), "own":prefs.get("own",False), "title":prefs.get("title","codex"),"writer":writer_options(prefs)}

def settings(b):
    action = b["action"]
    if action in ("graphic-options","import-graphic-icon"):
        import graphic_assets
        return graphic_assets.options() if action=="graphic-options" else graphic_assets.add_icon(b)
    if action == "test-writer":
        text, who = write_brief("Reply only with OK.", checked_writer(b))
        if not text.strip():raise ValueError("The prompt writer returned an empty response.")
        return {"message":"Prompt writer connected · "+who}
    if action in ("instructions", "save-instructions"):
        from pt_shared import editor_instructions
        task = b.get("task")
        if task == "director":
            import director_rules
            folder = (store.ROOT.parent if os.environ.get("APPDATA") else editor_instructions.ROOT/"edit-tool"/"clip-tool") / "auto-edit"
            state = director_rules.save(folder, b) if action == "save-instructions" else director_rules.public(folder)
            return dict(**state, task=task, name="Auto Edit director", context="The recording, timing, available assets and your current Auto Edit choices.")
        if action == "save-instructions":
            return editor_instructions.save(task, b.get("text"), b.get("revision"))
        return editor_instructions.describe(task)
    if action == "status":
        return status()
    with keys.LOCK:
        prefs = preferences()
        store.ROOT.mkdir(parents=True,exist_ok=True)
        if action == "preferences":
            if "writer" in b:
                prefs["writer"] = checked_writer(b["writer"])
            if "title" in b:
                if b["title"] not in ("glm","api","codex","opencode","local"): raise ValueError("Choose a supported title provider.")
                prefs["title"] = b["title"]
            if "own" in b: prefs["own"] = b["own"] is True
        else:
            name = b.get("slot","main")
            if name not in ("main", *DEFAULTS): raise ValueError("Unknown AI connection.")
            opts = agent.config({k:b[k] for k in ("base","protocol","model")})
            if not opts["model"].strip(): raise ValueError("Enter a model ID.")
            value = str(b.get("key") or "").strip()
            if action == "test":
                token = value or secret(name, opts)
                if not token and urlsplit(opts["base"]).hostname not in {"localhost","127.0.0.1","::1"}: raise ValueError("Enter a key for this endpoint.")
                if not providers.completion({**opts,"mode":"agent","key":token},"Reply with OK.").strip():
                    raise ValueError("The model returned an empty response.")
                return {"message":"Connected to "+opts["model"]}
            if action != "save": raise ValueError("Unknown settings action.")
            if name == "main":
                agent.save(opts, value)
            else:
                if value: keys.configure("studio-"+name,json.dumps({"base":opts["base"],"token":value}))
                prefs[name] = {**opts,"enabled":b.get("enabled") is True}
        store.write_json(store.ROOT/"editor-ai.json",prefs)
    return status()

def glm_options():
    opts = agent.config({})
    if re.search(r"(?:^|/)glm-[a-z0-9.-]*flash(?::free)?$",opts["model"].lower()):
        return opts
    if opts["base"].rstrip("/") == GLM_BASE:
        return {**opts,"model":"glm-4.7-flash"}
    raise ValueError("Choose a GLM Flash model and its Base URL in Main AI settings.")

def complete(prompt, task, parse, mode="glm"):
    prefs = preferences()
    slots = ["card"] if task=="card" and prefs.get("own") else ["main"]
    if task=="director":
        slots.extend(n for n in ("flashx","qwen","luna") if profile(n,prefs)["enabled"])
    errors = []
    if mode=="codex" and task=="director":
        try:return parse(providers.completion({"mode":"codex"},prompt)),"Codex"
        except (ValueError,OSError,KeyError,TypeError,IndexError) as err:
            errors.append(f"Codex: {err}")
            slots=slots[1:]
    for slot in slots:
        try:
            opts = glm_options() if slot=="main" and mode=="glm" else profile(slot,prefs)
            token = secret(slot,opts)
            if not token and urlsplit(opts["base"]).hostname not in {"localhost","127.0.0.1","::1"}:
                raise ValueError("No key for this endpoint.")
            answer=providers.completion({**opts,"mode":"agent","key":token},prompt)
            return parse(answer),opts["model"]
        except (ValueError, OSError, KeyError, TypeError, IndexError) as err:
            errors.append(f"{slot}: {err}")
    raise ValueError(" · ".join(errors))

def object_reply(text):
    match = re.fullmatch(r"\s*(?:```(?:json)?\s*)?(\{.*\})(?:\s*```)?\s*", text, re.S|re.I)
    if not match: raise ValueError("Expected one design or decision in JSON.")
    return json.loads(match[1])
