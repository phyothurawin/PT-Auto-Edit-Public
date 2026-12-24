"""Publish inexpensive, observable milestones for a running livestream edit."""
import hashlib
import json
import logging
import re
import time
from pathlib import Path

from shot_index import store_file


class Watch:
    def __init__(self, work):
        self.work = work
        self.view = {}

    def begin(self, name, title, cuts):
        self.view = {"clip": name, "title": title, "cuts": cuts, "events": []}
        self.event("Opened planned cut")

    def event(self, message, **updates):
        self.view.update(updates)
        events = self.view.setdefault("events", [])
        events.append([int(time.time()), message])
        del events[:-30]
        try:
            store_file(self.work/"live-review.json", json.dumps(self.view, ensure_ascii=False).encode())
        except OSError as exc:
            logging.warning("Live review update unavailable: %s", exc)

    def cover(self, jpeg):
        if not jpeg:
            return
        key = hashlib.sha256(jpeg).hexdigest()
        folder = self.work/".cache"/"live-covers"
        try:
            path = folder/(key+".jpg")
            if not path.exists():
                store_file(path, jpeg)
            self.event("Cover preview ready", cover=key)
        except OSError as exc:
            logging.warning("Live cover unavailable: %s", exc)


def read(path):
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def snapshot(work):
    view = read(work/"live-review.json")
    # The path is published only after verification and the atomic MP4 move.
    results = read(work/"results.json")
    finished = [(row.get("stamp", [0,0])[1], name, row["file"]) for name,row in results.items()
                if row.get("file") and row.get("stamp")]
    if finished:
        _,name,file = max(finished)
        view["finished"] = {"clip": name, "title": Path(file).stem}
    return view


def media(project, run_id, kind, key):
    if not re.fullmatch("[0-9a-f]{32}", run_id or ""):
        raise ValueError("Choose an Editor AI run.")
    root = project/".editor-ai"
    if read(root/"latest.json").get("id") != run_id:
        raise ValueError("The active Editor AI run changed. Reopen the monitor.")
    work = root/run_id
    if kind == "source":
        proxy = work/".cache"/"proxy.mp4"
        return proxy if proxy.is_file() else Path(read(work/"job.json")["source"])
    if kind == "cover" and re.fullmatch("[0-9a-f]{64}", key or ""):
        return work/".cache"/"live-covers"/(key+".jpg")
    if kind == "finished":
        row = read(work/"results.json").get(key,{})
        if row.get("file") and row.get("stamp"):
            path = Path(row["file"])
            dest = Path(read(work/"editor-progress.json")["dest"])
            if path.suffix.lower() == ".mp4" and path.resolve().parent == dest.resolve() and path.is_file():
                stat = path.stat()
                if [stat.st_size,stat.st_mtime_ns] == row["stamp"]:
                    return path
    raise ValueError("This preview is unavailable.")
