"""Color looks shared by the Windows editors. Independent files avoid cross-tool catalog races."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import grading


def legacy(directory):
    path = directory / "visual-styles.json"
    return json.loads(path.read_text(encoding="utf-8")).get("look", {}) if path.exists() else {}


def catalog(directory):
    entries = dict(legacy(directory))
    for path in (directory / "lut-styles").glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        entries[record["name"]] = record["value"]
    return entries


def preset(directory, request):
    name = str(request["name"]).strip()
    if not 1 <= len(name) <= 100:
        raise ValueError("Enter a LUT style name of 1 to 100 characters.")
    entries = catalog(directory)
    if "value" not in request:
        if name not in entries: raise ValueError("This LUT style is unavailable.")
        return grading.clean(entries[name])
    value = grading.clean(request["value"])
    if value.get("file"):
        value["file"] = str(grading.import_lut(value["file"], directory / "color-luts"))
    folder = directory / "lut-styles"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (hashlib.sha256(name.encode("utf-8")).hexdigest() + ".json")
    with NamedTemporaryFile(dir=folder, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_text(json.dumps({"name": name, "value": value}, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return {"saved": name}
