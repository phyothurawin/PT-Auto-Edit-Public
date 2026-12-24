"""Independent Clip Tool model choices. Credentials stay with the existing providers."""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
import tomllib

import clip
import clip_ai_cli
import codex_client
import editor_ai
from shot_index import store_file

DEFAULTS = {"card": "api", "explainer": "codex"}
LOCK = threading.Lock()
CHECKS = {}


def codex_model():
    home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
    try:
        config = tomllib.loads((home/"config.toml").read_text(encoding="utf-8-sig"))
        profile = config.get("profiles", {}).get(config.get("profile"), {})
        return profile.get("model") or config.get("model") or "CLI default"
    except (OSError, ValueError):
        return "CLI default"


def config(feature, values):
    provider = values.get("provider", DEFAULTS[feature])
    if provider not in ("api","codex","opencode","local"):
        raise ValueError("Choose a supported AI provider.")
    model = str(values.get("model") or "").strip()
    data = dict(feature=feature, provider=provider, model=model)
    if provider == "api":
        prefs = editor_ai.preferences()
        slot = "card" if feature=="card" and prefs.get("own") else "main"
        opts = editor_ai.profile(slot,prefs)
        data.update(slot=slot,base=opts["base"],protocol=opts["protocol"],default=opts["model"])
    elif provider == "local":
        data["default"] = clip_ai_cli.options({})["gguf"]
        if model and (not Path(model).is_absolute() or Path(model).suffix.lower()!=".gguf"):
            raise ValueError("Enter the full path to a GGUF model.")
    else:
        data["default"] = codex_model() if provider=="codex" else "CLI default"
    if provider!="local" and model and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:+@-]{0,159}",model):
        raise ValueError("Enter a model ID, without command flags or spaces.")
    if provider=="opencode" and model and "/" not in model:
        raise ValueError("Use provider/model for OpenCode.")
    return data


def pref_path(feature):
    if feature not in DEFAULTS:
        raise ValueError("Unknown graphic tool.")
    return clip.APPDATA / f"graphic-{feature}-connection.json"


def saved(feature):
    path = pref_path(feature)
    return config(feature,json.loads(path.read_bytes()) if path.is_file() else {})


def identity(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def describe(data):
    key = identity(data)
    return {**data,"connection":key,"check":CHECKS.get(key)}


def complete(data, prompt):
    provider = data["provider"]
    model = data["model"]
    key = identity(data)
    try:
        if provider=="codex":
            text = codex_client.complete(prompt,panel=True,model=model or None)
        elif provider=="api":
            token = editor_ai.secret(data["slot"],data)
            if not token and editor_ai.urlsplit(data["base"]).hostname not in {"localhost","127.0.0.1","::1"}:
                raise ValueError("Configure a key in API settings first.")
            opts = dict(mode="agent",base=data["base"],protocol=data["protocol"],
                        model=model or data["default"],key=token,explicit_key=True)
            text = editor_ai.providers.completion(opts,prompt)
        elif provider=="opencode":
            text = clip_ai_cli.complete(provider,prompt,{"opencode_model":model})
        else:
            text = clip_ai_cli.complete(provider,prompt,clip_ai_cli.options({"gguf":model or data["default"]}))
        if not text.strip():
            raise ValueError("Empty response from the selected model.")
    except Exception:
        CHECKS[key] = dict(ok=False,time=time.time())
        raise
    CHECKS[key] = dict(ok=True,time=time.time())
    return text


def designer(prompt):
    return complete(saved("card"),prompt)


def settings(body):
    feature = body["feature"]
    path = pref_path(feature)
    action = body["operation"]
    if action=="status":
        return describe(saved(feature))
    data = config(feature,body)
    if action=="inspect":
        return describe(data)
    if action=="test":
        answer = complete(data,'Return only this JSON object: {"ok":true}')
        try:
            if editor_ai.object_reply(answer).get("ok") is not True:
                raise ValueError
        except (ValueError,AttributeError):
            CHECKS[identity(data)] = dict(ok=False,time=time.time())
            raise ValueError("The provider replied but failed the JSON test. Try a different model.") from None
    elif action=="save":
        with LOCK:
            if body.get("previous")!=identity(saved(feature)):
                raise ValueError("Settings changed elsewhere. Reopen settings.")
            store_file(path,json.dumps({k:data[k] for k in ("provider","model")}).encode())
    else:
        raise ValueError("Unknown settings action.")
    return describe(data)
