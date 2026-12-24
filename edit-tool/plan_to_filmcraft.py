#!/usr/bin/env python3
"""plan.json -> FilmCraft timeline.

Cuts a livestream by the clip tool's plan and lays the kept parts on a FilmCraft timeline,
clip after clip, no gaps. Uses the exact cut points from project.json (made by "Cut the clips")
when it sits next to plan.json; otherwise the plain seconds written in plan.json.

  python plan_to_filmcraft.py <plan.json> <video> [--project out.fcproj] [--cli path\\filmcraft-cli.exe]
                              [--only "Clip name"] [--no-project-json] [--dry-run]

--dry-run only prints the commands (JSON lines) and the clip list; nothing is run.
"""
import argparse, json, subprocess, sys
from pathlib import Path


def to_sec(x):
    if isinstance(x, (int, float)) and not isinstance(x, bool): return float(x)
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(str(x).strip().replace(",", ".").split(":"))))


def read_clips(plan_path, use_project=True, only=None):
    """-> [(name, [(start_s, end_s), ...])] in plan order. Unticked clips in project.json are skipped."""
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    C = plan.get("clips", plan)
    proj = {}
    pj = Path(plan_path).with_name("project.json")
    if use_project and pj.exists():
        try: proj = json.loads(pj.read_text(encoding="utf-8"))
        except ValueError: proj = {}
    resolved, decisions = proj.get("resolved", {}), proj.get("decisions", {})
    out = []
    for name, c in C.items():
        if only and name != only: continue
        if not decisions.get(name, {}).get("include", True): continue
        if name in resolved and resolved[name].get("segments"):
            segs = [(float(s["s"]), float(s["e"])) for s in resolved[name]["segments"]]
        else:
            c = c if isinstance(c, dict) else {"segments": c}
            segs = [(to_sec(sh), to_sec(eh)) for _sp, sh, _ep, eh in c["segments"]]
        segs = [(s, e) for s, e in segs if e > s]
        if segs: out.append((name, segs))
    return out


def place_commands(item, clips, gap=0.0):
    """One timeline.place per kept part, back to back. Returns (commands, total seconds)."""
    cmds, t = [], 0.0
    for name, segs in clips:
        for s, e in segs:
            cmds.append({"id": "timeline.place", "params": {"item": item, "seconds": round(t, 3), "sourceIn": {"seconds": round(s, 3)}, "duration": {"seconds": round(e - s, 3)}}})
            t += e - s
        t += gap
    return cmds, t


def cli(a, *args, stdin=None):
    r = subprocess.run([a.cli, *args], input=stdin, capture_output=True, text=True, encoding="utf-8")
    if r.returncode: sys.exit(f"filmcraft-cli failed ({r.returncode}): {' '.join(args)}\n{r.stderr or r.stdout}")
    return r.stdout


def video_format(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate", "-of", "json", path], capture_output=True, text=True)
    st = json.loads(r.stdout)["streams"][0]; n, d = st["r_frame_rate"].split("/")
    return st["width"], st["height"], float(n) / float(d)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan"); ap.add_argument("video")
    ap.add_argument("--project", default="livestream-cuts.fcproj"); ap.add_argument("--cli", default="filmcraft-cli")
    ap.add_argument("--name", default="Livestream cuts"); ap.add_argument("--only"); ap.add_argument("--no-project-json", action="store_true"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    clips = read_clips(a.plan, not a.no_project_json, a.only)
    if not clips: sys.exit("No clips to place (empty plan, or every clip is unticked).")
    video = str(Path(a.video).resolve())
    _, total = place_commands("ITEM", clips)
    for n, segs in clips: print(f"{n}: {len(segs)} part(s), {sum(e - s for s, e in segs):.1f}s")
    print(f"Total {total:.1f}s")
    if a.dry_run:
        for c in place_commands("ITEM", clips)[0]: print(json.dumps(c))
        return
    if not Path(a.project).exists(): cli(a, "exec", "file.saveAs", f"path={a.project}")  # the CLI only opens a project that exists
    item = json.loads(cli(a, "--project", a.project, "--save", "import", video))["items"][0]
    w, h, fps = video_format(video)  # fromItem would also drop the whole video on the timeline, so give the format ourselves
    seq = {"id": "file.newSequence", "params": {"name": a.name, "width": w, "height": h, "fps": fps}}
    cli(a, "--project", a.project, "--save", "run", "-", stdin=json.dumps(seq))
    cmds, _ = place_commands(item, clips)
    cli(a, "--project", a.project, "--save", "run", "-", stdin="\n".join(json.dumps(c) for c in cmds))
    print(f"Done: {a.project}")


if __name__ == "__main__":
    main()
