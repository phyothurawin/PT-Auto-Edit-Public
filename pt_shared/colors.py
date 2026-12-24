"""User swatches shared by the two local desktop servers."""
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3

HERE = Path(__file__).resolve().parent


def palette(value=None):
    if value is not None and (not isinstance(value,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",value)):
        raise ValueError("Choose a six-digit hex color.")
    root = Path(os.environ.get("APPDATA") or Path.home()/".config")/"PT-Auto-Edit"
    root.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(root/"colors.sqlite3",timeout=5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS colors (hex TEXT UNIQUE NOT NULL)")
        if value is not None:
            db.execute("INSERT OR IGNORE INTO colors(hex) VALUES (?)",(value.lower(),))
        return {"colors":[row[0] for row in db.execute("SELECT hex FROM colors ORDER BY rowid DESC")]}


def save(handler, body):
    host=handler.headers.get("Host","")
    allowed={f"{name}:{handler.server.server_port}" for name in ("localhost","127.0.0.1","[::1]")}
    if host not in allowed or handler.headers.get("Origin")!="http://"+host or handler.headers.get_content_type()!="application/json":
        return handler.send(403,{"error":"Open saved colors from the local editor."})
    return handler.send(200,palette(body["color"]))
