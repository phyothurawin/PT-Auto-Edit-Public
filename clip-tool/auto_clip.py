"""Render a supplied livestream plan into a fresh, isolated job folder."""
import argparse
import json
import math
from pathlib import Path

import clip


def partition(project):
    held, names = {}, {}
    for key, item in project["resolved"].items():
        names.setdefault(clip.eff_name(project, key).casefold(), []).append(key)
        reasons = list(item["needs_call"]) + list(item["flags"])
        if project["mode"] == "vertical" and project["width"] >= project["height"]:
            reasons.append("Landscape or square source needs vertical reframing for Shorts")
        for segment in item["segments"]:
            reasons.extend(segment["flags"])
            if not 0 <= segment["s"] < segment["e"] <= project["duration"]:
                reasons.append("Resolved segment outside recording or reversed")
        duration = round(sum(e - s for s, e in clip.eff_segs(project, key)), 2)
        if project["mode"] == "vertical" and duration >= 60:
            reasons.append("Short must be under 60 seconds")
        if project["mode"] == "landscape" and duration <= 180:
            reasons.append("Long clip must exceed 180 seconds")
        if reasons:
            held[key] = reasons
    for keys in names.values():
        if len(keys) > 1:
            for key in keys:
                held.setdefault(key, []).append("Duplicate Windows output filename")
    ready = [key for key in project["resolved"] if key not in held]
    return ready, held


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("job", type=Path, help="new folder for project, review report and renders")
    parser.add_argument("--nvenc", action="store_true", default=True)
    args = parser.parse_args()
    args.folder = args.folder.resolve()
    videos = [p for p in args.folder.iterdir() if p.is_file() and p.suffix.lower() in {".mp4", ".mov", ".mkv"}]
    srts = list(args.folder.glob("*.srt"))
    if len(videos) != 1 or len(srts) > 1:
        parser.error("Use a folder containing one recording and at most one matching SRT.")
    plan, problems, warnings = clip.parse_plan(args.plan.read_text(encoding="utf-8-sig"), "landscape")
    if problems:
        parser.error("\n".join(problems))
    for warning in warnings:
        print(warning)
    limit = clip.probe(videos[0])["duration"]
    for key, item in plan["clips"].items():
        for start_words, start, end_words, end in item["segments"]:
            if not (start_words and end_words and math.isfinite(end) and 0 <= start < end <= limit):
                parser.error(f"Invalid anchors or time range in {key}")
    job = args.job.resolve()
    job.mkdir(parents=True, exist_ok=False)
    args.out, args.srt = job, srts[0] if srts else None
    clip.cmd_new(args)
    if not srts: clip.ensure_srt(args)
    (job / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    clip.cmd_resolve(args)
    ready, held = partition(clip.load(args))
    report = {"selected_for_export": ready, "held_for_review": held}
    (job / "review.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if ready:
        args.clips = json.dumps(ready)
        args.dest = job / "renders"
        args.no_xml, args.force, args.copy, args.threads = True, False, None, 0
        clip.cmd_export(args)
    print(f"{len(ready)} rendered, {len(held)} held. See {job / 'review.json'}")
    return 2 if held else 0


if __name__ == "__main__":
    raise SystemExit(main())
