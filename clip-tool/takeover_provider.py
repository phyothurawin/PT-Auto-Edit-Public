"""The floating chat and its export worker use the same selected provider."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import clip
import clip_ai_cli
import codex_client
import cut_workflow
import storyboard_agent as agent
import storyboard_keys as keys
from shot_index import store_file

PREFS = "takeover-provider.json"


def saved():
    try:
        return json.loads((clip.APPDATA / PREFS).read_bytes())
    except FileNotFoundError:
        return {"provider": "codex", "reuse": True}


def profile(values):
    kind = values.get("provider")
    if kind not in ("codex", "opencode", "api"):
        raise ValueError("Choose Codex, OpenCode or API.")
    if kind != "api":
        return {"provider": kind}
    reuse = values.get("reuse", True) is True
    opts = agent.config({} if reuse else values)
    return {"provider": kind, "reuse": reuse, **{k: opts[k] for k in ("base", "model", "protocol")}}


def separate_key(base):
    record = keys.saved("takeover")
    if record:
        data = json.loads(record)
        if data["base"] == base:
            return data["token"]
    return ""


def form():
    prefs = saved()
    opts = agent.config({})
    custom = prefs.get("custom", {})
    return {"provider": prefs["provider"], "reuse": prefs.get("reuse", True),
            "main": {k: opts[k] for k in ("base", "model", "protocol")},
            "custom": custom, "hasKey": bool(separate_key(custom.get("base", "")))}


def remember(p, key=""):
    prefs = saved()
    prefs["provider"] = p["provider"]
    if p["provider"] == "api":
        prefs["reuse"] = p["reuse"]
        if not p["reuse"]:
            if key:
                keys.configure("takeover", json.dumps({"base": p["base"], "token": key}))
            prefs["custom"] = {k: p[k] for k in ("base", "model", "protocol")}
    clip.APPDATA.mkdir(parents=True, exist_ok=True)
    store_file(clip.APPDATA / PREFS, json.dumps(prefs).encode())


def api_options(p, temporary_key=""):
    token = agent.token(p) if p["reuse"] else (temporary_key or separate_key(p["base"]))
    return {**p, "mode": "agent", "key": token or "", "explicit_key": True}


def complete(p, prompt, images=(), key=""):
    if p["provider"] == "api":
        return cut_workflow.providers.completion(api_options(p, key), prompt, images=images)
    if p["provider"] == "opencode":
        return clip_ai_cli.complete("opencode", prompt, {}, images=images)
    with TemporaryDirectory(prefix="pt-chat-") as temp:
        paths = []
        for i, image in enumerate(images):
            path = Path(temp) / f"cover-{i}.jpg"
            path.write_bytes(image)
            paths.append(path)
        return codex_client.complete(prompt, images=paths, cwd=temp, panel=True)
