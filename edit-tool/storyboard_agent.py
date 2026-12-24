"""Account-level AI connection. Bind each saved secret to its configured endpoint."""
import json
import os
from urllib.parse import urlsplit

import storyboard as sb
import storyboard_keys as keys

LEGACY = "https://api.mixroute.ai/v1"
DEFAULT = "https://api.openai.com/v1"


def endpoint(value):
    base = str(value).strip().rstrip("/")
    u = urlsplit(base)
    if (not u.hostname or u.username or u.password or u.query or u.fragment or
            any(ch.isspace() for ch in base) or
            not (u.scheme == "https" or (u.scheme == "http" and u.hostname in {"localhost", "127.0.0.1", "::1"}))):
        raise ValueError("Enter an HTTPS Base URL, or an HTTP localhost address for a local model.")
    return base


def settings():
    path = sb.ROOT / "agent-connection.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf8"))
    record=keys.saved("agent")
    bound=json.loads(record)["base"] if record else None
    base=os.environ.get("AI_AGENT_BASE_URL") or bound or (LEGACY if keys.resolve("mixroute") else DEFAULT)
    return {"base":base,"protocol":"openai","model":os.environ.get("AI_AGENT_MODEL") or
            ("glm-4.7-flash" if base==keys.env.BASES["agent"] else "")}


def config(values):
    opts = {**settings(), **{k: values[k] for k in ("base", "model", "protocol", "previews") if k in values}}
    opts["base"] = endpoint(opts["base"])
    opts["model"] = str(opts["model"]).strip()
    if opts["protocol"] not in ("openai", "responses", "anthropic"):
        raise ValueError("Select a supported API format.")
    if not isinstance(opts.get("previews", True), bool):
        raise ValueError("Select whether your model accepts footage previews.")
    return opts


def token(opts):
    saved = keys.saved("agent")
    if saved:
        record = json.loads(saved)
        if record["base"] == opts["base"]:
            return record["token"]
    if opts["base"] == endpoint(os.environ.get("AI_AGENT_BASE_URL") or DEFAULT):
        if value := os.environ.get("AI_AGENT_API_KEY"):
            return value
    if opts["base"] == LEGACY:
        return keys.resolve("mixroute")
    return None


def save(opts, value):
    with keys.LOCK:
        if value:
            if not isinstance(value, str) or not value.strip().isprintable():
                raise ValueError("Enter the API key on one line.")
            keys.configure("agent", json.dumps({"base": opts["base"], "token": value.strip()}))
        sb.ROOT.mkdir(parents=True, exist_ok=True)
        sb.write_json(sb.ROOT / "agent-connection.json", opts)


def status():
    with keys.LOCK:
        state = keys.status()
        opts = settings()
        state["agent"] = opts
        state["sources"]["agent"] = "No key configured"
        if token(opts):
            raw = keys.saved("agent")
            local = (raw and json.loads(raw)["base"] == opts["base"]) or (opts["base"] == LEGACY and keys.saved("mixroute"))
            state["sources"]["agent"] = "Saved on this PC" if local else "Set in environment"
        return state
