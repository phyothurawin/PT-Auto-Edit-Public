"""Expose the Edit Tool's library and renderer to its sibling's Python process."""
import json
import re
import sys
from pathlib import Path

import editor


def catalog():
    motions = editor.motion_lib(migrate=False)
    templates = {}
    for item in editor.read_template_file(editor.PICK_FILE if editor.PICK_FILE.exists() else editor.APPDATA / editor.PICK_FILE.name) or []:
        templates["creation/" + item["id"]] = {"name": item["name"], "doc": item["doc"]}
    stacks = editor.read_template_file(editor.STACK_FILE if editor.STACK_FILE.exists() else editor.APPDATA / editor.STACK_FILE.name) or []
    for stack in stacks:
        pieces = [{**layer, "type": "sound" if layer.get("type") == "sound" else "motion"} for layer in stack.get("layers", [])]
        if pieces:
            templates["stack/" + stack["id"]] = {"name": stack["name"], "doc": {
                "len": max(.1, max(layer["rt1"] for layer in pieces)), "pieces": pieces}}
    for item in motions:
        if item.get("hidden"):
            continue
        piece = {"type": "motion", "anim": item["id"], "x": .5, "y": .5, "d": 1,
                 "size": .06, "color": "#ffffff", "autoWidth": True, "rt0": 0, "rt1": 3}
        if item["kind"] == "graphic":
            piece.update(shape="rounded", fill="#ff2d55", sw=.5, sh=.28)
        elif item["kind"] == "scene":
            piece["words"] = re.findall(r'const \w+_text_content = "((?:[^"\\]|\\.)*)";', item["code"])
        piece.update(item.get("defaults") or {})
        templates["motion/" + item["id"]] = {"name": item["name"], "doc": {"len": 3, "pieces": [piece]}}
    return {"templates": templates, "motions": {m["id"]: m for m in motions}, "fonts_dir": editor.settings()["fonts_dir"]}


def frames(job):
    project = job["project"]
    # The caller passes layer parameters, never animation code. Use the installed library.
    library = editor.motion_lib(migrate=False) + [{"id": "", "kind": "text", "code": ""}]
    rendered = editor.motion_clips(project, cache=Path(job["work"]), library=library)
    return [[str(rendered[id(layer)][0]), rendered[id(layer)][1]] for layer in project["layers"]]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    result = catalog() if sys.argv[1] == "catalog" else frames(json.loads(sys.stdin.buffer.read()))
    print(json.dumps(result, ensure_ascii=False))
