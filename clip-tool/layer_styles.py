"""Copy a locked view's visual settings without importing another clip's times or IDs."""
from copy import deepcopy
import json
import os
from pathlib import Path
from uuid import uuid4
import shutil
import lut_styles
import grading
import screen_edit

VIEW_KEYS = ("crop","x","y","scale","radius","shadow","grade","desktop","stretchX","stretchY")


def layout(view):
    return {k: deepcopy(view[k]) for k in VIEW_KEYS if k in view}


def paired(view, rows):
    return any(other["kind"]!=view["kind"] and not other.get("hidden")
               and max(other["start"],view["start"])<min(other["end"],view["end"])
               for other in rows)


def apply_view_finish(target, source):
    for key in VIEW_KEYS:
        if key=="crop":
            continue
        if key in source:
            target[key] = deepcopy(source[key])
        else:
            target.pop(key,None)


def apply_layout(p, source_name, views, segments, destinations=None, *, copy_visibility=False, style_only=False):
    for name in p["resolved"] if destinations is None else destinations:
        if name == source_name: continue
        parts = segments(p,name)
        if not parts: continue
        if style_only:
            original = p["decisions"][source_name].get("source_views",[])
            rows = p["decisions"].get(name,{}).get("source_views",[])
            for target in rows:
                source = next((s for s in views if s["kind"]==target["kind"]
                               and paired(s,original)==paired(target,rows)),None)
                if source:
                    apply_view_finish(target,source)
            continue
        rows = p["decisions"].setdefault(name,{}).setdefault("source_views",[])
        for source in views:
            targets = [v for v in rows if v["kind"] == source["kind"]]
            if not targets:
                target = dict(kind=source["kind"],id=uuid4().hex,start=min(a for a,b in parts),
                              end=max(b for a,b in parts),hidden=False)
                rows.append(target)
                targets.append(target)
            for target in targets:
                for key in VIEW_KEYS: target.pop(key,None)
                target.update(layout(source))
                if copy_visibility:target["hidden"]=bool(source.get("hidden"))
            from source_views import compact_views
            compact_views(rows,parts,source["kind"])


def store_path(directory):
    return directory/"visual-styles.json"


def catalog(directory):
    path = store_path(directory)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def transfer_image(style, source, dest):
    if isinstance(style,dict) and style.get("mode") == "image":
        cfg = screen_edit.settings(style)
        original = screen_edit.image_path(cfg,source)
        dest.mkdir(parents=True,exist_ok=True)
        target = dest/original.name
        if not target.exists():
            temp = dest/(uuid4().hex+".tmp")
            try:
                shutil.copyfile(original,temp)
                os.replace(temp,target)
            finally: temp.unlink(missing_ok=True)


def preset(directory, project, request):
    if request["group"] == "look":return lut_styles.preset(directory,request)
    styles = catalog(directory)
    group, name = request["group"], str(request["name"]).strip()
    if group not in ("views","camera","screen","look","desktop","picture","caption","title","blur","zoom","broll","motion","music","callout","hook") or not 1 <= len(name) <= 100:
        raise ValueError("Choose a style group and a name of 1–100 characters.")
    entries = styles.setdefault(group,{})
    assets = directory/"style-backgrounds"
    saving = "value" in request
    value = deepcopy(request["value"] if saving else entries[name])
    if not isinstance(value, dict) or len(json.dumps(value)) > (2_000_000 if group == "views" else 20000):
        raise ValueError("Invalid style.")
    members = [entry["style"] for track in value["tracks"].values() for entry in track] if group == "views" else [value]
    for member in members:
        source, dest = (project/"backgrounds", assets) if saving else (assets, project/"backgrounds")
        transfer_image(member.get("desktop"), source, dest)
        recipe = member.get("grade") or {}
        if saving and recipe.get("file"):
            recipe["file"] = str(grading.import_lut(recipe["file"],directory/"color-luts"))
    if not saving:
        return value
    entries[name] = value
    directory.mkdir(parents=True,exist_ok=True)
    temp = directory/(uuid4().hex+".tmp")
    try:
        temp.write_text(json.dumps(styles,ensure_ascii=False),encoding="utf-8")
        os.replace(temp,store_path(directory))
    finally: temp.unlink(missing_ok=True)
    return {"saved":name}


# PT_LINKED_VIEWS_V1
