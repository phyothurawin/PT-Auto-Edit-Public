"""Optional provider calls. Credentials are supplied per request or via the environment."""
import base64
import importlib.util
import json
import shutil
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import coverr_client as coverr
from coverr_client import api as _coverr_api
import storyboard_agent as agent
import storyboard as sb
import storyboard_keys as keys


def key(body, provider):
    value = body.get("key") or keys.resolve(provider)
    if not value:
        raise ValueError(f"Open Storyboard → API settings to add your {provider} key, or set {keys.PROVIDERS[provider]} and restart the editor.")
    return value


def request(url, headers, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url,data=data,headers={"Content-Type":"application/json"})
    for name, value in headers.items():
        req.add_unredirected_header(name, value)
    try:
        with urllib.request.urlopen(req,timeout=180) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        hints = {
            401: "The service rejected the key. Check the saved credential for this endpoint.",
            402: "Check this account’s credits or billing plan.",
            403: "The service denied access. Check the key permissions and model or voice access.",
            404: "Check the Base URL, API format and selected model or voice.",
            429: "The service reached a rate or usage limit. Check its quota before retrying.",
        }
        hint = hints.get(exc.code, "Check the provider’s API format and service status.")
        raise ValueError(f"Provider returned HTTP {exc.code}. {hint}") from exc
    except urllib.error.URLError as exc:
        raise ValueError("Could not reach the provider. Check the Base URL and network connection.") from exc


def codex_client():
    path = Path(__file__).resolve().parents[1] / "clip-tool" / "codex_client.py"
    spec = importlib.util.spec_from_file_location("story_codex_client", path)
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    return client


def completion(b, prompt, images=()):
    if b.get("mode")=="codex":
        client = codex_client()
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for i,image in enumerate(images):
                p = Path(folder)/f"sheet-{i+1}.jpg"
                p.write_bytes(image)
                paths.append(p)
            return client.complete(prompt, images=paths, cwd=client.storyboard_directory())
    if b.get("mode") not in ("agent", "mixroute"):
        raise ValueError("Choose Codex or AI Agent API, or export a No API packet.")
    opts = agent.config(b)
    secret = b.get("key") if b.get("explicit_key") else b.get("key") or agent.token(opts)
    if not opts["model"]:
        raise ValueError("Open API settings and enter the model name from your provider.")
    if not secret and urllib.parse.urlsplit(opts["base"]).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Save an API key for this Base URL in API settings.")
    pictures = [base64.b64encode(im).decode() for im in images]
    if opts["protocol"] == "anthropic":
        parts = [{"type":"image", "source":{"type":"base64", "media_type":"image/jpeg", "data":im}} for im in pictures]
        parts.append({"type":"text","text":prompt})
        result = request(opts["base"]+"/messages", {"x-api-key":secret or "", "anthropic-version":"2023-06-01"},
                         {"model":opts["model"], "max_tokens":4096, "messages":[{"role":"user","content":parts}]})
        return "".join(block["text"] for block in result["content"] if block.get("type")=="text")
    if opts["protocol"] == "responses":
        parts = [{"type":"input_text", "text":prompt}]
        parts.extend({"type":"input_image","image_url":"data:image/jpeg;base64,"+im} for im in pictures)
        result = request(opts["base"]+"/responses", {"Authorization":"Bearer "+secret} if secret else {},
                         {"model":opts["model"], "input":[{"role":"user","content":parts}], "store":False})
        return "".join(part["text"] for item in result["output"] if item.get("type")=="message"
                       for part in item["content"] if part.get("type")=="output_text")
    parts = [{"type":"text","text":prompt}]
    parts.extend({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+im}} for im in pictures)
    result = request(opts["base"]+"/chat/completions", {"Authorization":"Bearer "+secret} if secret else {},
                     {"model":opts["model"],"messages":[{"role":"user","content":parts if pictures else prompt}]})
    return result["choices"][0]["message"]["content"]


def model_names(b):
    opts = agent.config(b)
    secret = b.get("key") if b.get("explicit_key") else b.get("key") or agent.token(opts)
    headers = {"Authorization":"Bearer "+secret} if secret else {}
    if opts["protocol"] == "anthropic":
        headers = {"x-api-key":secret or "", "anthropic-version":"2023-06-01"}
    data = request(opts["base"]+"/models", headers)
    rows = data.get("data", []) if isinstance(data, dict) else []
    names = sorted({row["id"] for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)})
    if not names:
        raise ValueError("This endpoint did not list models. Copy the model name from the provider’s dashboard.")
    return names


def test_connection(b):
    provider = b.get("provider")
    if provider == "agent":
        if not completion({**b, "mode":"agent"}, "Reply with the single word OK.").strip():
            raise ValueError("The model returned an empty test response.")
        return "Connected. The model answered a test message."
    if provider == "coverr":
        result = _coverr_api("?page_size=1", key(b, provider))
        field = "hits"
    elif provider == "pexels":
        result = request("https://api.pexels.com/v1/videos/search?query=city&per_page=1", {"Authorization":key(b, provider)})
        field = "videos"
    elif provider == "elevenlabs":
        result = request("https://api.elevenlabs.io/v1/user", {"xi-api-key":key(b, provider)})
        field = "subscription"
    else:
        raise ValueError("Choose a provider to test.")
    if not isinstance(result, dict) or field not in result:
        raise ValueError("The provider returned an unexpected response. Check the key and permissions.")
    return "Connected. The provider accepted this key."


def draft(b, ctx):
    info = sb.packet_context(ctx)
    previews = b.get("mode") == "codex" or agent.config(b).get("previews", True)
    sheets = info["assets"][:8] if previews else []
    info["attached_sheet_order"] = [a["id"] for a in sheets]
    sheet_note = "The attached sheets appear in attached_sheet_order." if previews else "Use the inventory and shot notes. No footage previews are attached."
    prompt = "\n".join((sb.planning_prompt(True), ctx.get("instruction", ""), sheet_note, sb.encoded(info)))
    images = [sb.contact_sheet(a) for a in sheets]
    if previews and ctx.get("current_frame"):
        images.append(ctx["current_frame"])
        prompt += "\nThe last attached image is the actual current frame of the scene you are changing."
    original = None
    needs_repair = set()
    locked = {s["id"] for s in info["locked"]}
    for attempt in range(2):
        try:
            raw = completion(b, prompt, images)
        except ValueError:
            if original is not None:
                break  # The local importer will mark the outstanding shots as missing.
            raise
        try:
            obj = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw.strip(), flags=re.I))
            if not isinstance(obj, dict) or not isinstance(obj.get("scenes"), list) or not all(isinstance(s, dict) for s in obj["scenes"]):
                raise ValueError("Unexpected scene format.")
        except (RecursionError, ValueError):
            prompt += "\nReturn one flat plan object with format, timing and a scenes array of objects."
            continue
        if original is not None:
            if all(obj.get(k) == v for k,v in sb.signature(ctx).items()):
                fixed = {s["id"]:s for s in obj["scenes"] if isinstance(s.get("id"),str) and s["id"] in needs_repair}
                original["scenes"] = [fixed.get(s["id"], s) if isinstance(s.get("id"),str) else s for s in original["scenes"]]
            return original
        if attempt or any(obj.get(k) != v for k,v in sb.signature(ctx).items()):
            return obj
        needs_repair = {s["id"] for s in obj["scenes"] if isinstance(s.get("id"), str) and s["id"] not in locked
                        and (not ctx.get("target") or s["id"] == ctx["target"]) and sb.unsuitable_visual(ctx, s)}
        if not needs_repair:
            return obj
        original = obj
        prompt += ("\nRevise only these scenes: " + ", ".join(sorted(needs_repair)) +
                   ". Their proposed visuals conflict with the presentation or source. Choose concrete action from available footage "
                   "or templates. If none fits, request a specific missing shot. Return the same format and timing and these scene IDs.")
    if original is not None:
        return original
    raise ValueError("The agent returned an unreadable scene plan twice. Try a different model or import a No API packet.")


def speech(b, folder):
    voice = str(b.get("voice",""))
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",voice):
        raise ValueError("Enter the ElevenLabs voice ID for your selected voice.")
    text = b.get("brief","").strip()
    if not text:
        raise ValueError("Enter the approved script first.")
    response = request("https://api.elevenlabs.io/v1/text-to-speech/"+voice+"/with-timestamps",
        {"xi-api-key":key(b,"elevenlabs")},{"text":text,"model_id":"eleven_multilingual_v2"})
    path = folder / "Narration.mp3"
    path.write_bytes(base64.b64decode(response["audio_base64"],validate=True))
    a = response.get("normalized_alignment") or response.get("alignment") or {}
    words,word = [],[]
    for ch,t,z in zip(a.get("characters",[]),a.get("character_start_times_seconds",[]),a.get("character_end_times_seconds",[])):
        if ch.isspace():
            if word:
                words.append(["".join(x[0] for x in word),word[0][1],word[-1][2]])
                word = []
        else:
            word.append((ch,t,z))
    if word:
        words.append(["".join(x[0] for x in word),word[0][1],word[-1][2]])
    return path,words


def image_asset(b, scope):
    prompt = b["prompt"].strip()
    if not prompt:
        raise ValueError("Describe the image to generate.")
    opts = agent.config({})
    if opts["protocol"] == "anthropic":
        raise ValueError("Image generation requires an API with an images/generations endpoint.")
    secret = b.get("key") or agent.token(opts)
    result = request(opts["base"]+"/images/generations", {"Authorization":"Bearer "+secret} if secret else {},
        {"model":b.get("imageModel") or "gpt-image-1","prompt":sb.editor_instructions.value("image")+"\n\n"+prompt,"n":1,"size":"1024x1024"})
    item = result["data"][0]
    with tempfile.TemporaryDirectory() as temp:
        file = Path(temp)/"Generated illustration.png"
        if item.get("b64_json"):
            file.write_bytes(base64.b64decode(item["b64_json"],validate=True))
        else:
            raise ValueError("Choose an image model that returns base64 image data.")
        return sb.import_file(file,scope,prompt,"Generated via AI Agent API")


def stock(b, scope):
    provider = b.get("provider", "pexels")  # older clients only supported Pexels
    if provider == "coverr":
        return coverr_stock(b, scope)
    if provider != "pexels":
        raise ValueError("Choose Coverr or Pexels.")

    headers={"Authorization":key(b,"pexels")}
    if not b.get("videoId"):
        q=urllib.parse.urlencode({"query":b["query"],"orientation":b.get("orientation","landscape"),"per_page":3})
        data=request("https://api.pexels.com/v1/videos/search?"+q,headers)
        return [{"id":v["id"],"image":v["image"],"author":v["user"]["name"],"page":v["url"]} for v in data["videos"]]
    v=request("https://api.pexels.com/v1/videos/videos/"+str(int(b["videoId"])),headers)
    files=[f for f in v["video_files"] if f["file_type"]=="video/mp4" and f.get("width")]
    if not files:
        raise ValueError("This shot has no downloadable MP4.")
    f=min(files,key=lambda f:abs(max(f["width"],f["height"])-1920))
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)/f"Pexels-{v['id']}.mp4"
        with urllib.request.urlopen(f["link"],timeout=90) as r,path.open("wb") as w:
            shutil.copyfileobj(r,w)
        return sb.import_file(path,scope,b.get("query",""),v["user"]["name"]+" · "+v["url"])


def linked_video(b, scope):
    url=b["url"].strip()
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or u.hostname not in {"www.youtube.com","youtube.com","youtu.be","vimeo.com","www.vimeo.com"}:
        raise ValueError("Enter an HTTPS YouTube or Vimeo video link you may reuse.")
    with tempfile.TemporaryDirectory() as td:
        dest=Path(td)/"Source.%(ext)s"
        import sys
        subprocess.run([sys.executable,"-m","yt_dlp","--ignore-config","--no-playlist","--max-downloads","1",
            "--merge-output-format","mp4","-f","bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b","-o",str(dest),"--",url],
            check=True,capture_output=True,timeout=600)
        path=next((f for f in Path(td).iterdir() if f.suffix in sb.VIDEO),None)
        if not path:
            raise ValueError("Could not download that video. Import a local copy instead.")
        return sb.import_file(path,scope,b.get("note",""),url)


def coverr_stock(b, scope):
    token = key(b, "coverr")
    query = str(b.get("query", "")).strip()[:500]
    if "videoId" not in b:
        return coverr.search(query,b.get("orientation","landscape"),token,get=_coverr_api)
    video_id = b["videoId"]
    coverr.validate_id(video_id)
    for asset in sb.assets(scope).values():
        saved = asset.get("stockSource", {})
        if saved.get("provider") == "coverr" and saved.get("id") == video_id and (sb.ROOT / "assets" / asset["id"]).is_file():
            return asset
    with tempfile.TemporaryDirectory() as td:
        file = Path(td) / f"Coverr-{video_id}.mp4"
        source = coverr.download(video_id,token,file,get=_coverr_api)
        credit = (source["author"] + " on Coverr") if source["author"] else "Coverr"
        return sb.import_file(file,scope,query or source["title"],credit,stock_source=source)
