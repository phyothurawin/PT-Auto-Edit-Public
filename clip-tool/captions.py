"""Clip captions drawn from immutable source-word times and editable display text."""
from functools import lru_cache
import hashlib
import math
import re
import unicodedata
from pathlib import Path
from shutil import copyfile
from PIL import ImageFont

RENDER_VERSION = 6
DEFAULT = dict(enabled=False, group=4, font="Arial", axes={}, x=50, y=74, scale=100,
               followInterview=True, splitY=50, shadowOn=False, shadowOpacity=65,
               shadowBlur=6, shadowDistance=5, backgroundOn=False, backgroundColor="#000000",
               backgroundOpacity=70, backgroundRadius=12, stretchX=1., stretchY=1., blend="normal", caps=False, remove_punctuation=False)
BUILTINS = ("Arial", "Georgia", "Verdana", "Courier New")


def style(p, c):
    decision = p["decisions"].get(c,{})
    interview = any(v["id"].startswith("interview_") for v in decision.get("source_views",[]))
    placement = {"y":83,"splitY":53} if interview else {}
    return {**DEFAULT, **placement, **(p.get("caption_default") or {}),
            **decision.get("caption", {})}


def apply_all(p, source, protected):
    """Copy on-screen formatting. Caption spans and gaps live outside this style."""
    from copy import deepcopy
    settings = style(p, source)
    p["caption_default"] = deepcopy(settings)
    for name in p["resolved"]:
        if name not in protected:
            p["decisions"].setdefault(name,{})["caption"] = deepcopy(settings)


def imported(directory):
    return {p.stem:p for p in directory.glob("*") if p.suffix.lower() in (".ttf",".otf")}


def family(path):
    return ImageFont.truetype(str(path), 18).getname()[0].replace(",", " ")


@lru_cache(maxsize=256)
def font_info(path, stamp):
    from fontTools.ttLib import TTFont
    with TTFont(path, lazy=True) as font:
        names=font["name"]
        axes={}
        for a in font["fvar"].axes if "fvar" in font else ():
            if re.fullmatch("[A-Za-z0-9 ]{4}",a.axisTag):
                axes[a.axisTag]=dict(label=names.getDebugName(a.axisNameID) or a.axisTag,
                                    min=a.minValue,max=a.maxValue,default=a.defaultValue)
        return dict(family=family(path),weight=font["OS/2"].usWeightClass if "OS/2" in font else 400,
                    face=names.getDebugName(17) or names.getDebugName(2) or "Regular",axes=axes)


def checked_axes(settings, directory):
    values=settings.get("axes",{})
    if not isinstance(values,dict):
        raise ValueError("Invalid font axes.")
    if not values:
        return {}
    if settings["font"] in BUILTINS:
        if set(values)!={"wght"} or values["wght"] not in (400,700):
            raise ValueError("Choose Regular or Bold.")
        return values
    file=imported(directory)[settings["font"]]
    axes=font_info(file,file.stat().st_mtime_ns)["axes"]
    for tag,value in values.items():
        if tag not in axes or type(value) not in (float,int) or not axes[tag]["min"]<=value<=axes[tag]["max"]:
            raise ValueError("Unsupported caption font variation.")
    return dict(values)


def export_face(path):
    # Pillow exposes the typographic family. That name can cover several weights
    # and may not be recognized by the Windows libass font provider.
    from fontTools.ttLib import TTFont
    with TTFont(path, lazy=True) as font:
        name = font["name"].getDebugName(6) or font["name"].getDebugName(1)
    if not name or any(char in name for char in ",\r\n"):
        raise ValueError("This caption font has no usable export face name.")
    return name


def import_font(source, directory):
    source = Path(source)
    if source.suffix.lower() not in (".ttf", ".otf"): raise ValueError("Choose a TTF or OTF font.")
    family(source)
    export_face(source)
    directory.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(source.read_bytes()).hexdigest()
    target = directory / (key + source.suffix.lower())
    if not target.exists(): copyfile(source, target)
    return key


def validate(s, directory):
    if s.get("font") not in (*BUILTINS, *imported(directory)): raise ValueError("Choose an available font.")
    if s.get("group") not in (1,4) or s.get("blend") not in ("normal","difference"):
        raise ValueError("Invalid caption mode.")
    for key,lo,hi in (("x",0,100),("y",0,100),("scale",25,250)):
        if not lo <= float(s[key]) <= hi: raise ValueError("Caption position or scale outside range.")
    result={k:s.get(k,default) for k,default in DEFAULT.items()}
    result["axes"]=checked_axes(s,directory)
    for key,limit in (("splitY",100),("shadowOpacity",100),("shadowBlur",50),
                      ("shadowDistance",80),("backgroundOpacity",100),("backgroundRadius",100)):
        result[key]=float(result[key])
        if not 0 <= result[key] <= limit:
            raise ValueError("Invalid caption effect value.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}",str(result["backgroundColor"])):
        raise ValueError("Choose a valid caption background color.")
    for key in ("shadowOn","backgroundOn","followInterview"):
        if type(result[key]) is not bool:
            raise ValueError("Invalid caption toggle.")
    for axis in ("stretchX","stretchY"):
        result[axis]=float(result[axis])
        if not .25<=result[axis]<=3: raise ValueError("Caption axis scale must be between 25% and 300%.")
    return result


def visible_ranges(start, end, hidden):
    """Subtract time intervals from a span, in playback order."""
    for a, b in hidden:
        if b <= start:
            continue
        if a >= end:
            break
        if a > start:
            yield start, a
        start = max(start, b)
        if start >= end:
            return
    if start < end:
        yield start, end


def display_text(text, settings):
    if settings.get("remove_punctuation"):
        text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("P"))
    return text.upper() if settings["caps"] else text


def groups(words, ranges, settings, edits, windows=()):
    """Group caption words in visible spans of each retained segment."""
    from bisect import bisect_left
    result = []
    elapsed = 0
    hidden = sorted(windows)
    mids = [(s+e)/2 for _,s,e in words]
    for start, end in ranges:
        first, stop = bisect_left(mids, start), bisect_left(mids, end)
        for left, right in visible_ranges(elapsed, elapsed + end - start, hidden):
            source_left, source_right = start + left - elapsed, start + right - elapsed
            run = []
            def flush():
                while run:
                    count = 1 if settings["group"] == 1 else (3 if len(run) in (5,6,9) else 4)
                    chunk = run[:count]
                    del run[:count]
                    a, b = chunk[0][1], chunk[-1][2]
                    text = " ".join(word for word, _, _ in chunk)
                    result.append([a, b, max(left, elapsed + (a - start)), min(right, elapsed + (b - start)),
                                   text])
            for i in range(first, stop):
                word, a, b = words[i]
                at_animation_edge = (left > elapsed and a < source_left or
                                     right < elapsed + end - start and b > source_right)
                a, b = max(a, source_left), min(b, source_right)
                if b <= a:
                    continue
                if run and (at_animation_edge or a - run[-1][2] > .5):
                    flush()
                shown = display_text(edits.get(str(i), word),settings)
                if shown.strip(): run.append((shown, a, b))
                if at_animation_edge:
                    flush()
            flush()
        elapsed += end - start
    return result


def stamp(n):
    return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"


def interview_windows(decision, cuts):
    """Map visible stacked interview tracks onto the edited playback clock."""
    views = [v for v in decision.get("source_views",[]) if not v.get("hidden")
             and v["id"].startswith("interview_")]
    windows = []
    offset = 0
    for a,b in cuts:
        for upper in views:
            if upper["kind"] != "screen":
                continue
            for lower in views:
                if lower["kind"] != "camera" or lower["y"]-upper["y"] < .2:
                    continue
                start = max(a,upper["start"],lower["start"])
                end = min(b,upper["end"],lower["end"])
                if end > start:
                    windows.append((offset+start-a,offset+end-a))
        offset += b-a
    return windows


def positioned(rows, settings, windows):
    for _,_,s,e,text in rows:
        edges = sorted({s,e,*(t for span in windows for t in span if s<t<e)})
        for a,b in zip(edges,edges[1:]):
            split = any(u <= a < v for u,v in windows)
            yield a,b,text,settings["splitY" if split else "y"]


def rounded_box(w,h,r):
    r = min(r,w//2,h//2)
    k = round(.448*r)
    return (f"m {r} 0 l {w-r} 0 b {w-k} 0 {w} {k} {w} {r} l {w} {h-r} "
            f"b {w} {h-k} {w-k} {h} {w-r} {h} l {r} {h} "
            f"b {k} {h} 0 {h-k} 0 {h-r} l 0 {r} b 0 {k} {k} 0 {r} 0")


def render_filter(work, rows, settings, size, font_dir, grade="", windows=()):
    """Inputs use gbrp for channel-wise Difference; black preserves every background pixel."""
    width,height = size
    font = settings["font"]
    axes = checked_axes(settings,font_dir)
    bold = font in BUILTINS and axes.get("wght")==700
    if font not in BUILTINS:
        file = imported(font_dir)[font]
        from fontTools.ttLib import TTFont
        directory = work / "caption-fonts"
        directory.mkdir(exist_ok=True)
        with TTFont(file) as variable:
            fixed=variable
            limits={}
            if "fvar" in variable:
                from fontTools.varLib.instancer import instantiateVariableFont
                limits={a.axisTag:axes.get(a.axisTag,a.defaultValue) for a in variable["fvar"].axes}
                # Some Windows fonts reference missing variation deltas. Keep
                # their default kerning instead of discarding the positioning table.
                store=getattr(variable["GDEF"].table,"VarStore",None) if "GDEF" in variable else None
                if store and "GPOS" in variable:
                    positions=variable["GPOS"].table
                    refs=set()
                    positions.collect_device_varidxes(refs)
                    data=store.VarData
                    positions.remap_device_varidxes({
                        i:i if i>>16<len(data) and i%65536<len(data[i>>16].Item) else 0xffffffff
                        for i in refs})
                fixed=instantiateVariableFont(variable,limits,inplace=True)
            # Give the temporary face its own family: DirectWrite can silently
            # substitute Arial when only a PostScript weight name is provided.
            token=hashlib.sha256(repr((file.name,limits)).encode()).hexdigest()[:16]
            font="PTCaption"+token
            names=fixed["name"]
            for record in list(names.names):
                if record.nameID in (1,4,6,16):
                    names.setName(font,record.nameID,record.platformID,record.platEncID,record.langID)
            file=directory/(font+file.suffix)
            fixed.save(file)
    fs = max(8, width*.065*settings["scale"]/100)
    if font in BUILTINS:
        stem = {"Arial":"arial","Georgia":"georgia","Verdana":"verdana","Courier New":"cour"}[font]
        file = stem + (("bd" if font in ("Arial","Courier New") else "b") if bold else "") + ".ttf"
    face = ImageFont.truetype(str(file), round(fs))
    # Browser sizes use em units. libass normalizes to the Windows cell height.
    from fontTools.ttLib import TTFont
    with TTFont(face.path, lazy=True) as metrics:
        os2 = metrics.get("OS/2")
        cell = (os2.usWinAscent + os2.usWinDescent) if os2 else 0
        ass_size = fs * cell / metrics["head"].unitsPerEm if cell else sum(face.getmetrics())
        # Align the Windows cell baseline to the browser's centered line box.
        offset = 0
        if cell and "hhea" in metrics:
            hhea = metrics["hhea"]
            center = hhea.ascent + hhea.descent
            if os2.fsSelection & (1 << 7):  # USE_TYPO_METRICS
                center = os2.sTypoAscender + os2.sTypoDescender
            offset = fs * (center - (os2.usWinAscent - os2.usWinDescent)) / (2 * metrics["head"].unitsPerEm)
    line_height = fs * 1.15
    x,y = round(width*settings["x"]/100), round(height*settings["y"]/100)
    diff = settings["blend"]=="difference"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{ass_size:g},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{-1 if bold else 0},0,0,0,{100*settings.get("stretchX",1):g},{100*settings.get("stretchY",1):g},0,0,1,{0 if diff else fs*.0025/.065/2:g},0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    settings = {**DEFAULT, **settings}
    unit = width / 1080
    under = []
    if not settings["followInterview"]:
        windows = ()
    for s,e,text,pos in positioned(rows, settings, windows):
        y = round(height*pos/100)
        # ASS has centisecond timestamps. Keep each event inside its visible span.
        s, e = math.ceil(s * 100 - 1e-8), math.floor(e * 100 + 1e-8)
        if e <= s:
            continue
        text = re.sub(r"[\r\n]+"," ",text).translate(str.maketrans({"\\":"＼","{":"｛","}":"｝"}))
        def event(layer, tags, content):
            return f"Dialogue: {layer},{stamp(s)},{stamp(e)},Default,,0,0,0,,{{{tags}}}{content}"
        sx,sy = settings["stretchX"],settings["stretchY"]
        pad = 14*unit if settings["backgroundOn"] else 0
        chunks = []
        line = ""
        for word in text.split():
            trial = (line+" "+word).strip()
            if line and (face.getlength(trial)+2*pad) > width:
                chunks.append(line)
                line = word
            else:
                line = trial
        chunks.append(line)
        if settings["backgroundOn"]:
            color = settings["backgroundColor"]
            bgr = color[5:7]+color[3:5]+color[1:3]
            alpha = round(255*(1-settings["backgroundOpacity"]/100))
            w = round((max(face.getlength(part) for part in chunks)+2*pad)*sx)
            h = round((line_height*len(chunks)+pad)*sy)
            box = rounded_box(w,h,round(settings["backgroundRadius"]*unit))
            tags = rf"\an7\pos({x-w//2},{y-h//2})\fscx100\fscy100\bord0\shad0\1c&H{bgr}&\1a&H{alpha:02X}&\p1"
            under.append(event(0,tags,box))
        for index, part in enumerate(chunks):
            baseline = round(y + (offset + (index - (len(chunks)-1)/2)*line_height)*sy)
            if settings["shadowOn"]:
                alpha = round(255*(1-settings["shadowOpacity"]/100))
                dy = round(settings["shadowDistance"]*unit)
                blur = settings["shadowBlur"]*unit
                under.append(event(1,rf"\q2\pos({x},{baseline+dy})\bord0\1c&H000000&\1a&H{alpha:02X}&\blur{blur:g}",part))
            lines.append(event(2,rf"\q2\pos({x},{baseline})",part))
    if diff and under:
        (work/"caption-under.ass").write_text(header+"\n".join(under)+"\n",encoding="utf-8")
    else:
        lines = under + lines
    (work/"captions.ass").write_text(header+"\n".join(lines)+"\n",encoding="utf-8")
    draw = "ass=filename=captions.ass"
    if settings["font"] not in BUILTINS:
        draw += ":fontsdir=caption-fonts"
    base = "[v]"
    if diff and under:
        base += draw.replace("captions.ass","caption-under.ass")+","
    if grade:
        filters = (f";{base}split[cap_base][cap_clock];[cap_clock]format=rgba,colorchannelmixer=rr=0:gg=0:bb=0:aa=0,"
                   f"{draw}:alpha=1,split[cap_rgb][cap_m];[cap_m]alphaextract[cap_a];"
                   f"[cap_rgb]{grade},format=rgb24[cap_color];[cap_color][cap_a]alphamerge[cap_ink]")
        if not diff:
            return filters + ";[cap_base][cap_ink]overlay=0:0[captioned]"
        return (filters + ";[cap_base]split[cap_under][cap_black];[cap_black]lutrgb=r=0:g=0:b=0[cap_neutral];"
                "[cap_neutral][cap_ink]overlay,format=gbrp[cap_overlay];[cap_under]format=gbrp[cap_bg];"
                "[cap_bg][cap_overlay]blend=all_mode=difference,format=yuv420p[captioned]")
    if not diff: return f";[v]{draw}[captioned]"
    return f";{base}format=gbrp,split[base][canvas];[canvas]lutrgb=r=0:g=0:b=0,{draw},format=gbrp[ink];[base][ink]blend=all_mode=difference,format=yuv420p[captioned]"
