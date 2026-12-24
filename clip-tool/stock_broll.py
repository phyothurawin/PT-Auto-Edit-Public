"""Find Coverr footage, then publish a complete local asset for preview and export."""
import hashlib
import json
import re
import subprocess
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

import clip

# Only these two dependency-free provider modules come from the sibling app.
_provider_folder = str(Path(__file__).resolve().parents[1] / "edit-tool")
if _provider_folder not in sys.path:
    sys.path.append(_provider_folder)
import coverr_client
import storyboard_keys

_import_lock = threading.Lock()


def credential():
    token = storyboard_keys.resolve("coverr")
    if not token:
        raise ValueError("Open Coverr connection and enter your API key.")
    return token


def connection():
    return {"status": storyboard_keys.status()["sources"]["coverr"]}


def search(query, orientation="any"):
    return coverr_client.search(query,orientation,credential())


def _entry(folder):
    try:
        row = json.loads((folder/"source.json").read_text(encoding="utf-8"))
        name = row["name"]
        if Path(name).name == name and name.endswith(".mp4") and (folder/name).is_file():
            return {**row,"file":str(folder/name)}
    except (OSError,ValueError,KeyError,TypeError):
        pass


def catalog():
    root = clip.APPDATA/"coverr-broll"
    return [row for p in root.glob("shot-*") if (row := _entry(p))]


def acquire(video_id):
    coverr_client.validate_id(video_id)
    tag = hashlib.sha256(video_id.encode()).hexdigest()[:16]
    root = clip.APPDATA/"coverr-broll"
    final = root/("shot-"+tag)
    with _import_lock:
        old = _entry(final)
        if old:
            return old
        root.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp)/"asset"
            stage.mkdir()
            file = stage/"download.mp4"
            source = coverr_client.download(video_id,credential(),file)
            import broll
            try:
                w,h = broll.shape(str(file))
                if min(w,h) <= 0 or broll.seconds(str(file)) <= 0:
                    raise ValueError()
            except (OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError):
                raise ValueError("Coverr returned a video that FFmpeg could not open.") from None
            title = re.sub(r'[^\w -]', ' ', source["title"])
            title = " ".join(title.split())[:52] or "Stock footage"
            name = f"Coverr {title} - {tag}.mp4"
            file.rename(stage/name)
            row = {"name":name,"source":source}
            (stage/"source.json").write_text(json.dumps(row,ensure_ascii=False),encoding="utf-8")
            try:
                stage.rename(final)
            except OSError:
                other = _entry(final)
                if other:
                    return other
                raise
        return {**row,"file":str(final/name)}


def local_action(body):
    action = body.get("action")
    if action == "status":
        return connection()
    if action == "connect":
        supplied = body.get("key")
        if supplied and (not isinstance(supplied,str) or len(supplied)>4096 or not supplied.strip().isprintable()):
            raise ValueError("Enter a one-line Coverr API key.")
        token = supplied.strip() if supplied else credential()
        result = coverr_client.api("?page_size=1",token)
        if not isinstance(result,dict) or not isinstance(result.get("hits"),list):
            raise ValueError("Coverr returned an unexpected response.")
        if supplied:
            storyboard_keys.configure("coverr",token)
        return connection()
    if action == "search":
        return {"shots":search(body.get("query",""),body.get("orientation","any"))}
    if action == "save":
        return acquire(body.get("id"))
    raise ValueError("Choose a stock footage action.")
