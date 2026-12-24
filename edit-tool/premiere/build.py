"""Build an edit plan into a new Premiere sequence (through the AutoEdit Bridge).

    python build.py plan.json [--frames 0,1.5,4]   # frames: export check stills after building

Fills in media sizes with ffprobe, checks files exist, then runs AE.build in Premiere.
Plan format: PLAN_FORMAT.md
"""
import argparse, json, subprocess, sys
from pathlib import Path

import premiere

HOST = Path(__file__).resolve().parent / "bridge-panel" / "host"
FRAMES_DIR = Path(__file__).resolve().parent / "work" / "frames"


def media_size(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation",
                          "-of", "json", path], capture_output=True, text=True)
    try:
        st = json.loads(out.stdout)["streams"][0]
    except (ValueError, KeyError, IndexError):
        return None
    w, h = st["width"], st["height"]
    rot = 0
    for sd in st.get("side_data_list", []) or []:
        rot = abs(int(sd.get("rotation", 0) or 0))
    return [h, w] if rot in (90, 270) else [w, h]


def prepare(plan):
    missing = []
    for p in [plan["source"]] + [b["path"] for b in plan.get("broll", [])] + [s["path"] for s in plan.get("sfx", [])] + \
             [t["mogrt"] for t in plan.get("titles", [])] + ([plan["music"]["path"]] if plan.get("music") else []) + \
             ([plan["captions_srt"]] if plan.get("captions_srt") else []):
        if not Path(p).exists():
            missing.append(p)
    if missing:
        raise SystemExit("Missing files:\n  " + "\n  ".join(missing))
    plan.setdefault("source_size", media_size(plan["source"]))
    for b in plan.get("broll", []):
        if "size" not in b and Path(b["path"]).suffix.lower() not in (".png", ".jpg", ".jpeg"):
            b["size"] = media_size(b["path"])
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", type=Path)
    ap.add_argument("--frames", help="comma-separated times (s) to export as stills after building")
    a = ap.parse_args()
    plan = prepare(json.loads(a.plan.read_text(encoding="utf-8")))
    script = f'$.evalFile("{(HOST / "builder.jsx").as_posix()}");\nreturn AE.build(JSON.parse({json.dumps(json.dumps(plan))}));'
    result = premiere.run(script, timeout=900)
    print(json.dumps(result, indent=1))
    if a.frames:
        FRAMES_DIR.mkdir(parents=True, exist_ok=True)
        times = [float(x) for x in a.frames.split(",")]
        name = json.dumps(plan["name"])
        prefix = json.dumps(a.plan.stem + "_")
        files = premiere.run(f'return AE.exportFrames(AE.findSequence({name}), {json.dumps(times)}, {json.dumps(FRAMES_DIR.as_posix())}, {prefix});', 300)
        print("\n".join(files))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
