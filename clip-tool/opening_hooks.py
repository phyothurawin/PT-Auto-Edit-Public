"""Original, local opening graphics shared by preview and export."""
from bisect import bisect_left
import io
import math
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import grading

STYLES = ("off", "studio", "punch", "margin")
DEFAULT = dict(style="off", wording="opening", text="", seconds=2.5, accent="#A9EFCD",
               position="upper", hide_captions=True, sound=False, zoom=True)
SOUND = Path(__file__).resolve().parent / "sfx" / "pop.mp3"


def settings(data=None):
    if data is not None and not isinstance(data, dict):
        raise ValueError("Choose an opening hook style.")
    h = {k: (data or {}).get(k, v) for k, v in DEFAULT.items()}
    if h["style"] not in STYLES or h["position"] not in ("upper", "middle", "lower"):
        raise ValueError("Unknown hook style or placement.")
    if h["wording"] not in ("opening", "headline", "custom"):
        raise ValueError("Choose opening words, headline or custom text.")
    if not isinstance(h["text"], str) or len(h["text"]) > 120:
        raise ValueError("Hook text can contain up to 120 characters.")
    h["text"] = " ".join(h["text"].split())
    if h["style"] != "off" and h["wording"] == "custom" and not h["text"]:
        raise ValueError("Enter the custom hook text.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(h["accent"])):
        raise ValueError("Choose a hook accent color.")
    if not isinstance(h["seconds"], (float, int)) or not 1 <= h["seconds"] <= 5:
        raise ValueError("Choose a duration between 1 and 5 seconds.")
    if any(type(h[k]) is not bool for k in ("sound", "hide_captions", "zoom")):
        raise ValueError("Invalid hook switch.")
    return h


def resolve(config, cuts, words, headline, edits=None):
    if not config or config.get("style") == "off" or not cuts:
        return None
    h = settings(config)
    start, stop = cuts[0]
    duration = min(h["seconds"], stop-start)
    if duration < .5:
        return None
    if h["wording"] == "opening":
        tokens, previous = [], None
        words = words or []
        first = bisect_left(words, start, key=lambda w: w[2])
        for i in range(first, len(words)):
            word, a, b = words[i]
            if a >= start+duration:
                break
            if not start <= (a+b)/2 < start+duration:
                continue
            if previous is not None and a-previous > .55:
                break
            tokens.extend((edits or {}).get(str(i), word).split()[:8-len(tokens)])
            previous = b
            if len(tokens) >= 8 or re.search(r"[.!?][”’\"]?$", word):
                break
        text = " ".join(tokens)
    else:
        text = h["text"] if h["wording"] == "custom" else headline
    text = " ".join(str(text or "").split())[:120].strip()
    if not text:
        return None
    strength, span = {"studio": (.035, .52), "punch": (.10, .42), "margin": (.025, .68)}[h["style"]]
    return {**h, "display": text, "duration": round(duration, 3),
            "zoom_strength": strength if h["zoom"] else 0, "zoom_seconds": min(duration, span)}


@lru_cache(maxsize=64)
def font(size, serif=False):
    names = ("georgiab.ttf", "DejaVuSerif-Bold.ttf") if serif else ("arialbd.ttf", "DejaVuSans-Bold.ttf")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def lines_for(text, face, max_width):
    lines, line = [], ""
    for word in text.split():
        joined = f"{line} {word}".strip()
        if line and face.getlength(joined) > max_width:
            lines.append(line)
            line = word
        else:
            line = joined
    return lines + [line]


@lru_cache(maxsize=48)
def artwork(style, text, accent):
    if style not in STYLES[1:] or not re.fullmatch(r"#[0-9A-Fa-f]{6}", accent) or not 1 <= len(text) <= 120:
        raise ValueError("Invalid opening graphic.")
    width = 960
    if style == "punch":
        text = text.upper()
    for size in range(90, 11, -2):
        face = font(size, style == "margin")
        lines = lines_for(text, face, 826)
        if len(lines) <= 4 and all(face.getlength(line) <= 826 for line in lines):
            break
    step = round(size*1.2)
    height = step*len(lines)+54
    im = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(im)
    if style == "studio":
        draw.rounded_rectangle((0, 0, width-1, height-1), radius=24, fill=(20, 32, 37, 242))
        draw.rounded_rectangle((24, 22, 32, height-23), radius=4, fill=accent)
    elif style == "margin":
        draw.rectangle((0, 0, width, height), fill=(247, 243, 233, 245))
        draw.rectangle((0, 0, 16, height), fill=accent)
    for i, line in enumerate(lines):
        y = 24 + i*step
        if style == "punch":
            half = math.ceil(face.getlength(line)/2)+24
            draw.rounded_rectangle((480-half, y-5, 480+half, y+step-5), radius=9,
                                   fill=accent if i == 0 else "#172026")
            draw.text((480, y+step/2-4), line, font=face, anchor="mm", fill="#162129" if i == 0 else "white")
        else:
            draw.text((58, y+step/2), line, font=face, anchor="lm",
                      fill="white" if style == "studio" else "#20282E")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def composite(h, work, size, fps, inputs, graph, video, audio, *, grade="", show_after=0):
    w, _ = size
    path = work/"opening.png"
    path.write_bytes(artwork(h["style"], h["display"], h["accent"]))
    index = inputs.count("-i")
    end = h["duration"]
    # Duration and entry are in assembled time, including on re-ordered source segments.
    inputs.extend(["-loop", "1", "-framerate", str(fps), "-t", f"{end+.2:.4f}", "-i", str(path)])
    width = max(2, round(w*.84/2)*2)
    pos = {"upper": .20, "middle": .50, "lower": .75}[h["position"]]
    offset = round(w * (.05 if h["style"] == "punch" else .021))
    x, y = "(W-w)/2", f"H*{pos}-h/2"
    if h["style"] == "margin":
        x += f"-{offset}*pow(max(0,1-t/.20),2)"
    else:
        y += f"+{offset}*pow(max(0,1-t/.20),2)"
    graph, picture = grading.transparent_layer(graph, f"{index}:v", grade, "hookcolor")
    graph += (f";[{picture}]scale={width}:-1,format=rgba,fade=t=in:d=0.13:alpha=1,"
              f"fade=t=out:st={end-.16:.4f}:d=0.16:alpha=1[opening];{video}[opening]"
              f"overlay=x='{x}':y='{y}':enable='gte(t,{show_after:.4f})*lt(t,{end:.4f})':eof_action=pass[hooked]")
    if h["sound"] and SOUND.is_file():
        ix = inputs.count("-i")
        inputs.extend(["-i", str(SOUND)])
        graph += (f";[{ix}:a]atrim=duration={min(.45, end):.4f},asetpts=PTS-STARTPTS,volume=0.12[hookfx];"
                  f"[{audio}][hookfx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.97:level=0:latency=1[hookmix]")
        audio = "hookmix"
    return graph, "[hooked]", audio
