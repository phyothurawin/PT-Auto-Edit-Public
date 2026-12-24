"""Make a compact, chaptered listening copy of the scanned cuts, entirely on device."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
import textwrap

from PIL import Image, ImageDraw, ImageFont

from audio_review_media import RATE, run, waveform

FPS = 2
FRAME = RATE // FPS


def stamp(sample):
    ms = round(sample * 1000 / RATE)
    return "%02d:%02d:%02d.%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def timeline(rows, duration):
    cursor = 0
    chapters = []
    for row in rows:
        if not row["flow"]:
            continue
        if chapters:
            # A deliberate separator and a frame-aligned start. Never pad a join.
            cursor += RATE + (-cursor) % FRAME
        entry = dict(number=row["number"], title=str(row["title"]), start=cursor, parts=[])
        for _, a, b in row["flow"]:
            if not (0 <= a < b <= duration + .2 and math.isfinite(b)):
                raise ValueError(f"Check the source times for clip {row['number']}.")
            first, last = round(a * RATE), round(min(b, duration) * RATE)
            if last <= first:
                raise ValueError(f"Empty segment in clip {row['number']}.")
            entry["parts"].append((cursor, first, last))
            cursor += last - first
        entry["end"] = cursor
        chapters.append(entry)
    if not chapters:
        raise ValueError("No kept audio in this selection.")
    if cursor > RATE * 4 * 3600:
        raise ValueError("Over four hours of audio. Tick fewer clips and scan again.")
    return chapters


def font(px):
    for name in ("C:/Windows/Fonts/segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            pass
    return ImageFont.load_default()


def card(c, path, fonts):
    image = Image.new("RGB", (720, 336), "#16191e")
    d = ImageDraw.Draw(image)
    small, medium, large = fonts
    d.rounded_rectangle((28, 25, 43, 40), 4, fill="#b5ee66")
    d.text((55, 20), "PT AUTO EDIT    /    AUDIO REVIEW", font=small, fill="#b4c0cc")
    d.text((28, 60), f"Clip {c['number']}", font=medium, fill="#b5ee66")
    for i, line in enumerate(textwrap.wrap(c["title"][:180], 34, max_lines=2, placeholder="...")):
        while len(line) > 4 and d.textlength(line, font=large) > 656:
            line = line[:-4] + "..."
        d.text((28, 103 + i * 44), line, font=large, fill="white")
    d.line((28, 211, 690, 211), fill="#414853")
    d.text((28, 229), "Review    " + stamp(c["start"]) + "   /   " + stamp(c["end"]), font=small, fill="#dbe1e8")
    d.text((28, 269), "Source start    " + stamp(c["parts"][0][1]) +
           "     |     Kept segments    " + str(len(c["parts"])), font=small, fill="#b4c0cc")
    image.save(path)


def render(p, rows, progress):
    chapters = timeline(rows, p["duration"])
    length = chapters[-1]["end"]
    source = Path(p["source"])
    stream = waveform.audio_stream(source)
    if stream is None and p.get("audio"):
        source = Path(p["audio"])
        stream = waveform.audio_stream(source)
    if stream is None:
        raise ValueError("No audio track available for review.")
    key = [1, waveform.identity(source), stream, chapters]
    digest = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:32]
    cache = p.dir / ".cache" / "audio-review"
    cache.mkdir(exist_ok=True, parents=True)
    output = cache / (digest + ".mp4")
    result = dict(file=output.name, seconds=length / RATE, clips=[
        dict(number=c["number"], start=stamp(c["start"]), end=stamp(c["end"]),
             parts=[dict(reel=stamp(pos), source=stamp(a), until=stamp(b)) for pos, a, b in c["parts"]])
        for c in chapters])
    if output.is_symlink():
        raise ValueError("Invalid cache path.")
    if output.is_file() and output.stat().st_size > 44:
        return dict(result, size=output.stat().st_size, cached=True)
    # Limit PCM decoding to the region containing the selected clips.
    start = min(a for c in chapters for _, a, _ in c["parts"])
    end = max(b for c in chapters for _, _, b in c["parts"])
    if shutil.disk_usage(cache).free < 2*(end-start) + 3*length + 32_000_000:
        raise ValueError("Free some disk space or choose a smaller range of clips.")
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        work = Path(tmp)
        raw, mix, video = work/"source.pcm", work/"mix.pcm", work/"review.mp4"
        label = "Reading source audio for " + str(len(chapters)) + " clips"
        progress(3, label)
        run(["-ss", f"{start/RATE:.8f}", "-t", f"{(end-start)/RATE+.15:.8f}",
             "-i", str(source), "-map", f"0:{stream}", "-vn", "-ac", "1",
             "-af", f"aresample={RATE}:async=1:first_pts=0", "-ar", str(RATE),
             "-f", "s16le", str(raw)], progress, 8, label)
        concat = ["ffconcat version 1.0"]
        metadata = [";FFMETADATA1"]
        fonts = [font(size) for size in (19, 25, 34)]
        with raw.open("rb") as inp, mix.open("wb") as out:
            for i, c in enumerate(chapters):
                pct = 25 + int(45 * i / len(chapters))
                label = f"Assembling clip {c['number']} ({i+1}/{len(chapters)})"
                progress(pct, label)
                out.write(bytes(c["start"]*2 - out.tell()))
                for _, a, b in c["parts"]:
                    inp.seek((a-start)*2)
                    remain = (b-a)*2
                    while remain:
                        progress(pct, label)
                        block = inp.read(min(remain, 1048576))
                        if not block and b == round(p["duration"] * RATE) and remain <= RATE // 5 and remain < (b-a)*2:
                            # A video container may outlast the last audio packet by a few frames.
                            block = bytes(remain)
                        if not block:
                            raise ValueError(f"Audio ends early in clip {c['number']}. Check its end time.")
                        out.write(block)
                        remain -= len(block)
                picture = f"slide{i}.png"
                card(c, work/picture, fonts)
                nxt = chapters[i+1]["start"] if i+1 < len(chapters) else length
                frames = math.ceil((nxt-c["start"])/FRAME)
                concat.extend([f"file {picture}", f"option framerate {FPS}", f"duration {frames/FPS}"])
                title = " ".join(c["title"].split())[:150].replace("\0","")
                for char in ("\\", "#", ";", "="):
                    title = title.replace(char, "\\"+char)
                metadata.extend(["[CHAPTER]", f"TIMEBASE=1/{RATE}", f"START={c['start']}",
                                 f"END={nxt}", f"title=Clip {c['number']} | {title}"])
        concat.extend([f"file {picture}", f"option framerate {FPS}"])
        (work/"slides.txt").write_text("\n".join(concat)+"\n", encoding="utf8")
        (work/"chapters.txt").write_text("\n".join(metadata)+"\n", encoding="utf8")
        label = "Encoding one review MP4"
        progress(75, label)
        run(["-f","concat","-safe","0","-i",str(work/"slides.txt"),
             "-f","s16le","-ar",str(RATE),"-ac","1","-i",str(mix),
             "-f","ffmetadata","-i",str(work/"chapters.txt"),
             "-map","0:v:0","-map","1:a:0","-map_chapters","2",
             "-vf",f"fps={FPS},format=yuv420p","-t",str(math.ceil(length/FRAME)/FPS),
             "-c:v","libx264","-threads","2","-preset","veryfast","-crf","22",
             "-c:a","aac","-b:a","64k","-movflags","+faststart",str(video)],
            progress, 80, label)
        size = video.stat().st_size
        if not 44 < size <= 512_000_000:
            raise ValueError("Cannot make a single upload under 512 MB. Tick fewer clips.")
        progress(98, "Saving the review")
        os.replace(video, output)
    return dict(result, size=size, cached=False)
