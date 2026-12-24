"""TikTok-style title card in the layout of title-short-template.html: a transparent 1080x1920 PNG, drawn locally (no AI, no tokens).
Put it over the Short in Premiere, or leave it out. Title text and icon come from the plan / the review screen; otherwise from the clip name."""
import hashlib, re, sys, threading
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
    return ImageFont.load_default()


def logo_tile(icon, tw, th, title):
    """The icon as a rounded tile tw x th (a square unless you stretch it): an image file (cropped to a square, then scaled to the tile) or an emoji on a colour tile."""
    tile = min(tw, th); logo = Image.new("RGBA", (int(tw), int(th)), (0, 0, 0, 0))
    if Path(icon).is_file():
        im = Image.open(icon).convert("RGBA"); m = min(im.size)
        logo.paste(im.crop(((im.width - m) // 2, (im.height - m) // 2, (im.width + m) // 2, (im.height + m) // 2)).resize(logo.size))
    else:
        ImageDraw.Draw(logo).rectangle((0, 0, *logo.size), fill=TILES[int(hashlib.md5(icon.encode()).hexdigest(), 16) % len(TILES)])
        try:  # colour emoji (Segoe UI Emoji)
            e = Image.new("RGBA", (200, 200), (0, 0, 0, 0)); ImageDraw.Draw(e).text((100, 100), icon, font=ImageFont.truetype(str(EMOJI), 109), embedded_color=True, anchor="mm")
            e = e.resize((int(tile * .8),) * 2); logo.alpha_composite(e, ((logo.width - e.width) // 2, (logo.height - e.height) // 2))
        except Exception:
            ImageDraw.Draw(logo).text((logo.width / 2, logo.height / 2), title[:1].upper(), font=font(POP, 150), fill="white", anchor="mm")
    mask = Image.new("L", logo.size, 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, *logo.size), .22 * tile, fill=255)
    logo.putalpha(Image.composite(logo.getchannel("A"), Image.new("L", logo.size, 0), mask))
    return logo


def shape(rects, rad, S=3):
    """The white background of all lines as ONE connected shape: a box that sticks out past its neighbour has round outer corners, and where a narrower box meets a
    wider one the corner curves smoothly inwards (a concave fillet), like the TikTok caption style. Drawn 3x larger and shrunk, so the curves are smooth."""
    y0, y1 = int(rects[0][1] - rad), int(rects[-1][3] + rad); m = Image.new("L", (W * S, (y1 - y0) * S), 0); g = ImageDraw.Draw(m)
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
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0)); band = Image.new("RGBA", (W, y1 - y0), (255, 255, 255, 255)); band.putalpha(m.resize((W, y1 - y0), Image.LANCZOS)); out.paste(band, (0, y0))
    return out


def _render(title, icon=None, size=.28, dx=0.0, dy=0.0, sx=1.0, sy=1.0):
    """Follows title-short-template.html: one white rounded box per line (stacked, centred, touching), Poppins ExtraBold 66 px on a 1080 frame, the icon tile
    tucked behind the first line, 7% from the top. No icon (empty or "none") = the boxes start at the top and nothing is drawn behind them.
    size = icon width as a fraction of the frame width (template: .28); sx, sy = stretch the icon sideways / up-down (1 = square); dx, dy = move the icon only, as fractions of the frame width / height. The boxes follow the icon's height, not dx/dy."""
    title = re.sub(r"\.mp4$", "", title.strip(), flags=re.I) or "Title"; icon = (icon or "").strip(); icon = "" if icon.lower() == "none" else icon
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    fs = 66; f = font(POP, fs); px, py, rad, lh = .75 * fs, .22 * fs, .42 * fs, 1.15 * fs
    box = lambda t: d.textlength(t, font=f) + 2 * px  # a line box = text plus its side padding, like the template's probe
    lines = []
    for para in [x for x in title.split("\n") if x.strip()] or [title]:  # your own line breaks (Ctrl+Enter) are kept; a line that is too long still wraps
        cur = ""
        for w in para.split():  # greedy wrap to 88% of the frame
            t = (cur + " " + w).strip()
            if box(t) <= W * .88 or not cur: cur = t
            else: lines.append(cur); cur = w
        lines.append(cur)
    tw, th = W * size * sx, W * size * sy; top = H * .07; y = top + th - .015 * th if icon else top  # first box starts just inside the icon's bottom edge
    if icon: img.alpha_composite(logo_tile(icon, tw, th, title), (int((W - tw) / 2 + dx * W), int(top + dy * H)))  # drawn first = behind the boxes
    rects = []  # one box per line, stacked, each 1 px into the one above so no hairline shows
    for l in lines:
        bw, bh = box(l), lh + 2 * py; x0 = (W - bw) / 2; rects.append((x0, y, x0 + bw, y + bh + 1)); y += bh - 1
    img.alpha_composite(shape(rects, rad))
    for l, r in zip(lines, rects): d.text((W / 2, (r[1] + r[3] - 1) / 2 + fs * .04), l, font=f, fill="black", anchor="mm")
    return img


LOCK = threading.Lock()  # the server renders cards on several request threads at once (preview + overlay); FreeType in Pillow crashes the whole process when two do text at the same time


def render(*a, **k):
    with LOCK: return _render(*a, **k)


def save(path, title, icon=None, size=.28, dx=0.0, dy=0.0, sx=1.0, sy=1.0):
    render(title, icon, size, dx, dy, sx, sy).save(path)
    return path
