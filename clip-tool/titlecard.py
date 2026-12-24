"""TikTok-style title card in the layout of title-short-template.html: a transparent 1080x1920 PNG, drawn locally (no AI, no tokens).
Put it over the Short in Premiere, or leave it out. Title text and icon come from the plan / the review screen; otherwise from the clip name."""
import hashlib, math, re, subprocess, sys, threading
from pathlib import Path
_PRIVATE = Path(__file__).resolve().parent / ".pylib"  # a current Pillow kept inside the tool: the Pillow 9.5.0 installed globally crashes Python on Windows (python 3.12) as soon as text is measured
if _PRIVATE.is_dir(): sys.path.insert(0, str(_PRIVATE))
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FONTS = Path("C:/Windows/Fonts")
BOLD = [FONTS / "ariblk.ttf", FONTS / "seguibl.ttf", FONTS / "arialbd.ttf"]
POP = [FONTS / "Poppins-ExtraBold.ttf", Path.home() / "AppData/Local/Microsoft/Windows/Fonts/Poppins-ExtraBold.ttf", *BOLD]  # the template asks for Poppins 800
EMOJI = FONTS / "seguiemj.ttf"
TILES = ["#F0743E", "#3E7BF0", "#8B5CF6", "#22A06B", "#E5484D", "#F5A524"]  # tile colour for an emoji icon


def font(paths, size):
    for p in paths:
        if p.exists(): return ImageFont.truetype(str(p), size)
    try: return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError: return ImageFont.load_default(size=size)


def logo_tile(icon, tw, th, title, *, rounded=True, normalize=False):
    """The icon as a rounded tile tw x th (a square unless you stretch it): an image file (cropped to a square, then scaled to the tile) or an emoji on a colour tile."""
    tile = min(tw, th); logo = Image.new("RGBA", (int(tw), int(th)), (0, 0, 0, 0))
    if Path(icon).is_file():
        with Image.open(icon) as source:
            im = source.convert("RGBA")
        if normalize:
            # Fit the visible artwork and keep its bottom next to the title.
            bounds = im.getchannel("A").point(lambda a: 255 if a >= 12 else 0).getbbox()
            if bounds:
                im = im.crop(bounds)
            side = max(im.size)
            dims = (max(1,round(tw*im.width/side)),max(1,round(th*im.height/side)))
            logo.paste(im.resize(dims,Image.LANCZOS), ((logo.width-dims[0])//2,logo.height-dims[1]))
        else:
            m = min(im.size)
            logo.paste(im.crop(((im.width - m) // 2, (im.height - m) // 2, (im.width + m) // 2, (im.height + m) // 2)).resize(logo.size))
    else:
        ImageDraw.Draw(logo).rectangle((0, 0, *logo.size), fill=TILES[int(hashlib.md5(icon.encode()).hexdigest(), 16) % len(TILES)])
        try:  # colour emoji (Segoe UI Emoji)
            e = Image.new("RGBA", (200, 200), (0, 0, 0, 0)); ImageDraw.Draw(e).text((100, 100), icon, font=ImageFont.truetype(str(EMOJI), 109), embedded_color=True, anchor="mm")
            e = e.resize((int(tile * .8),) * 2); logo.alpha_composite(e, ((logo.width - e.width) // 2, (logo.height - e.height) // 2))
        except Exception:
            ImageDraw.Draw(logo).text((logo.width / 2, logo.height / 2), title[:1].upper(), font=font(POP, 150), fill="white", anchor="mm")
    if not rounded:return logo
    mask = Image.new("L", logo.size, 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, *logo.size), .22 * tile, fill=255)
    logo.putalpha(Image.composite(logo.getchannel("A"), Image.new("L", logo.size, 0), mask))
    return logo


def shape(rects, rad, S=3, color="white", canvas=(W,H)):
    """The white background of all lines as ONE connected shape: a box that sticks out past its neighbour has round outer corners, and where a narrower box meets a
    wider one the corner curves smoothly inwards (a concave fillet), like the TikTok caption style. Drawn 3x larger and shrunk, so the curves are smooth."""
    width,height=canvas
    y0, y1 = int(rects[0][1] - rad), int(rects[-1][3] + rad); m = Image.new("L", (width * S, (y1 - y0) * S), 0); g = ImageDraw.Draw(m)
    sc = lambda *v: [(v[k] - (y0 if k % 2 else 0)) * S for k in range(len(v))]
    gap = lambda a, b: min(abs(a[0] - b[0]), abs(a[2] - b[2]))
    for n, r in enumerate(rects):
        near = [abs(r[0] - o[0]) for o in (rects[n - 1] if n else None, rects[n + 1] if n + 1 < len(rects) else None) if o and abs(r[0] - o[0]) > .5]
        rr = min([rad] + [e / 2 for e in near])  # a small step between two boxes gets a smaller curve
        up, dn = rects[n - 1] if n else None, rects[n + 1] if n + 1 < len(rects) else None
        corners = (up is None or r[0] < up[0] - .5, up is None or r[2] > up[2] + .5, dn is None or r[2] > dn[2] + .5, dn is None or r[0] < dn[0] - .5)  # tl, tr, br, bl: round only where it sticks out
        g.rounded_rectangle(sc(*r), rr * S, fill=255, corners=corners)
    for a, b in zip(rects, rects[1:]):  # the join between two lines: a concave curve on each side where their widths differ
        for side in (0, 2):
            e = abs(a[side] - b[side])
            if e <= .5: continue
            rr = min(rad, e / 2); inset = (b[0] > a[0] + .5) if side == 0 else (b[2] < a[2] - .5); x = (b if inset else a)[side]
            J = a[3] if inset else b[1]  # the line where the two boxes meet: the underside of the upper box, or the top of the lower one
            sq = (x - rr, J, x, J + rr) if (side == 0 and inset) else (x, J, x + rr, J + rr) if inset else (x - rr, J - rr, x, J) if side == 0 else (x, J - rr, x + rr, J)
            cx, cy = (x - rr if side == 0 else x + rr), (J + rr if inset else J - rr)
            g.rectangle(sc(*sq), fill=255); g.ellipse(sc(cx - rr, cy - rr, cx + rr, cy + rr), fill=0)
    out = Image.new("RGBA", (width, height), (0, 0, 0, 0)); band = Image.new("RGBA", (width, y1 - y0), color); band.putalpha(m.resize((width, y1 - y0), Image.LANCZOS)); out.paste(band, (0, y0))
    return out


GOLD = "#F9CC03"


def two_lines(title, face, max_width):
    paragraphs = [" ".join(part.split()) for part in title.splitlines() if part.strip()]
    words = " ".join(paragraphs).split()
    if len(paragraphs) == 2:
        return paragraphs
    if len(words) < 2 or face.getlength(" ".join(words)) <= max_width:
        return [" ".join(words)]
    pairs = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1,len(words))]
    def score(pair):
        a,b = (face.getlength(line) for line in pair)
        return abs(a-b) + (b-a)*2 if b>a else abs(a-b)*.85
    upper_longer=[pair for pair in pairs if face.getlength(pair[0])>=face.getlength(pair[1])]
    return list(min(upper_longer or pairs,key=score))


def _render(title, icon=None, size=.28, dx=0.0, dy=0.0, sx=1.0, sy=1.0, style="classic", canvas=(W,H), inset=0):
    """Anchor text independently. Inset reserves space above it inside the PNG."""
    width,height=canvas
    title = re.sub(r"\.mp4$", "", title.strip(), flags=re.I) or "Title"; icon = (icon or "").strip(); icon = "" if icon.lower() == "none" else icon
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    if style=="gold":title=title.upper()
    fs = 66
    f = font(POP, fs)
    lines = two_lines(title, f, width * .90 - fs*1.5)
    widest = max(f.getlength(line) for line in lines)
    fs = max(1, min(fs, int(fs*width*.92/(widest+fs*1.5))))
    f = font(POP,fs)
    px, py, rad, lh = .75*fs,.22*fs,.42*fs,1.15*fs
    box = lambda t: d.textlength(t,font=f)+2*px
    y = height * (.042 if style=="gold" else .07) + inset
    if icon:
        # Keep the requested proportions when the title is near the frame edge.
        bottom = int(y) - 3
        fit = min(1, (bottom - 2) / (width * size * sy))
        tw, th = max(1, round(width * size * sx * fit)), max(1, round(width * size * sy * fit))
        img.alpha_composite(logo_tile(icon, tw, th, title, normalize=True),
                            (round((width - tw) / 2 + dx * width), bottom - th + round(dy * height)))
    rects = []  # one box per line, stacked, each 1 px into the one above so no hairline shows
    for l in lines:
        bw, bh = box(l), lh + 2 * py; x0 = (width - bw) / 2; rects.append((x0, y, x0 + bw, y + bh + 1)); y += bh - 1
    img.alpha_composite(shape(rects, rad, color="black" if style=="gold" else "white",canvas=canvas))
    for i,(l, r) in enumerate(zip(lines, rects)): d.text((width / 2, (r[1] + r[3] - 1) / 2 + fs * .04), l, font=f, fill=(GOLD if i==len(lines)-1 else "white") if style=="gold" else "black", anchor="mm")
    return img


POP_SECS = 1.1  # a tool icon popping up in the middle of the Short: grows in, shakes, shrinks out
POP_SIZE = .14  # the icon's width as a fraction of the frame width (the title card's icon is .28)


def pop_scale(t):  # 0 -> 1.18 (overshoot) -> 1 while it arrives, 1 while it shakes, 1 -> 0 while it leaves
    if t < .16: return 1.18 * (1 - (1 - t / .16) ** 3)
    if t < .26: return 1.18 - .18 * (t - .16) / .10
    if t < .90: return 1.0
    return max(0.0, 1 - ((t - .90) / (POP_SECS - .90)) ** 2)


def pop_angle(t):  # degrees: a shake that dies down, only while the icon sits there
    return 10 * math.sin(2 * math.pi * 6 * (t - .16)) * (1 - (t - .16) / .74) if .16 <= t < .90 else 0.0


def pop_curve(n=34):  # [[scale, degrees], ...] over the whole pop-up: the review screen plays the same motion as keyframes
    return [[round(pop_scale(i * POP_SECS / (n - 1)), 3), round(pop_angle(i * POP_SECS / (n - 1)), 2)] for i in range(n)]


def save_pop(path, icon, fps, tile=None):
    """The pop-up as a short transparent video (png codec in .mov), made from the same rounded icon tile as the title card. Overlaid in the middle of the frame by the export."""
    tile = int(tile or W * POP_SIZE); S = int(tile * 1.7) // 2 * 2; n = round(POP_SECS * fps)
    with LOCK: base = logo_tile(icon, tile, tile, "")
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{S}x{S}", "-r", f"{fps:.6f}", "-i", "-", "-c:v", "png", "-pix_fmt", "rgba", str(path)], stdin=subprocess.PIPE)
    for i in range(n):
        t = i / fps; s = pop_scale(t); fr = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        if s > .01:
            im = base.resize((max(2, round(tile * s)),) * 2, Image.LANCZOS).rotate(pop_angle(t), resample=Image.BICUBIC, expand=True)
            fr.alpha_composite(im, ((S - im.width) // 2, (S - im.height) // 2))
        p.stdin.write(fr.tobytes())
    p.stdin.close()
    if p.wait(): raise RuntimeError("ffmpeg could not write the pop-up")
    return path


LOCK = threading.Lock()  # the server renders cards on several request threads at once (preview + overlay); FreeType in Pillow crashes the whole process when two do text at the same time


def render(*a, **k):
    with LOCK: return _render(*a, **k)


def save(path, title, icon=None, size=.28, dx=0.0, dy=0.0, sx=1.0, sy=1.0, style="classic", canvas=(W,H), inset=0):
    render(title, icon, size, dx, dy, sx, sy, style, canvas=canvas, inset=inset).save(path)
    return path
