"""Three-frame still covers. Measurements use the final portrait canvas."""
from functools import lru_cache
from io import BytesIO
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
import titlecard
import source_views

HEADLINE_FILL=dict(color="#ffd700", gradient=False, end_color="#ffffff", angle=0)
ARTWORK_DEFAULT = {"x": 0., "y": 0., "scale": 100.}
ICON_SLOTS = ("icon", "icon2", "icon3")
ART_SLOTS = (*ICON_SLOTS, "image")
TITLE_LAYOUT_VERSION = "cover-title-spacing-v2"
DEFAULT = dict(enabled=False, at_one_second=False, layout="auto", text="", emphasis=-1, frame=0, subject=0, darkness=170, overlap_lines=[],
               capture=None, snapshot=None, source_time=None, manual_frame=False, manual_icons=False, auto_icons=False, fit_auto_icons=True, free_icon_placements=[], artwork=ARTWORK_DEFAULT, reach=55, scope="auto", keep_fade=False, layers={}, icon="inherit", icon2="none", icon3="none", image="none")
PHRASES = ("with ai","claude code","api costs","open source","vibe coding","chat gpt","ai agents",
           "google sheets","ai tools","vibe code","open ai","social media","ai avatar")
SKIP = set("a an the this that my your how to for with of in on from into by it is are i you and or why what if do does did as at be am we so no by was were a an".split())


def one_second_overlay(base, artwork, size):
    """Replace the frame whose display interval contains 1s, on the composed output clock."""
    width, height = size
    # The first PTS after one second tells us exactly which preceding frame was on screen.
    # The auxiliary branch supplies one timestamp even when the target is the final frame.
    return (f";{base}split[second_base][second_clock]"
            ";[second_clock]tpad=stop_mode=clone:stop=1,"
            "setpts='if(gt(PTS*TB,1.000000001)*lte(PREV_INPTS*TB,1.000000001),PREV_INPTS,NAN)',"
            "select='not(isnan(pts))',trim=end_frame=1[cover_tick]"
            f";{artwork}scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1[second_art]"
            ";[cover_tick][second_art]overlay[stamped_cover]"
            ";[second_base][stamped_cover]overlay=enable='lte(t,1.000000001)'[with_second_cover]")


def finite(value):
    value=float(value)
    if not math.isfinite(value): raise ValueError("Enter a finite cover adjustment.")
    return value


def artwork_placement(value):
    if not isinstance(value,dict):raise ValueError("Choose a title and icon placement.")
    result={key:finite(value.get(key,default)) for key,default in ARTWORK_DEFAULT.items()}
    if result["scale"]<0:raise ValueError("Group scale must be zero or greater.")
    return result


def save_artwork_default(directory,value):
    from shot_index import store_file
    placement=artwork_placement(value)
    store_file(directory/"cover-artwork-placement.json",json.dumps(placement).encode("utf-8"))
    return placement


def read_artwork_default(directory):
    try:return artwork_placement(json.loads((directory/"cover-artwork-placement.json").read_text(encoding="utf-8")))
    except (OSError,TypeError,ValueError):return ARTWORK_DEFAULT.copy()


def read_darkness_default(directory):
    try:
        return finite(json.loads((directory/"cover-darkness.json").read_text(encoding="utf-8")))
    except (OSError,TypeError,ValueError,OverflowError):
        return DEFAULT["darkness"]


def save_darkness_default(directory,value):
    from shot_index import store_file
    amount=finite(value)
    store_file(directory/"cover-darkness.json",json.dumps(amount).encode("utf-8"))
    return {"darkness":amount}


def recover_title_link(decision,current_title,initial_title):
    """Older approvals copied inherited wording into the editable text field."""
    cover=decision.get("cover") or {}
    if not cover.get("snapshot") or "text_source" in cover:
        return
    text=cover.get("text","").strip()
    title=initial_title or current_title
    titles={title,current_title}
    saved=None
    inherited=False
    for entry in decision.get("log",[]):
        if entry.get("action")=="meta" and entry.get("title"):
            title=entry["title"].strip()
            titles.add(title)
        elif entry.get("action")=="cover":
            value=entry.get("value")
            if isinstance(value,dict) and "text" in value:
                wording=value["text"].strip()
                if not wording:
                    saved,inherited=title,True
                elif wording!=saved:
                    saved,inherited=wording,wording==title
    # An explicit wording edit is stronger evidence than a historical title match.
    linked=inherited if text==saved else text in titles
    if linked:
        cover["text"]=""
    cover["text_source"]="custom" if cover.get("text","").strip() else "clip"


def exists(decision):
    """A shared appearance or the opening-cover preference is not a saved cover."""
    cover=decision.get("cover",{})
    if cover.get("snapshot") or cover.get("capture") or cover.get("manual_frame"):
        return True
    if "cover_created" in decision:
        return decision["cover_created"]
    # Legacy projects can contain hand-edited artwork without a pinned exposure.
    return bool(cover.get("text") or cover.get("frame") or cover.get("manual_icons")
                or cover.get("emphasis",-1)>=0 or cover.get("layers")
                or any(k in cover and cover[k]!=DEFAULT[k] for k in
                       ("layout","subject","darkness","reach","scope","keep_fade","artwork"))
                or any(cover.get(slot) not in (None,"none","inherit") for slot in ART_SLOTS)
                or any(e.get("action")=="cover" and set(e.get("value") or {})-{"enabled"}
                       for e in decision.get("log",[]) if isinstance(e.get("value"),dict)))


def for_clip(p,c,override=None):
    values={**p.get("cover_default",{}),**p["decisions"].get(c,{}).get("cover",{}),**(override or {})}
    if "free_icon_placements" not in values:
        local=p["decisions"].get(c,{}).get("cover",{}).get("layers",{})
        values["free_icon_placements"]=[k for k in ICON_SLOTS if {"x","y","scale","rotation"}.intersection(local.get(k,{}))]
    if "darkness" not in values:
        values["darkness"]=getattr(p,"cover_darkness",DEFAULT["darkness"])
    return settings(values)


def settings(value):
    cfg = {**DEFAULT, **{k:v for k,v in (value or {}).items() if k in DEFAULT}}
    # Older approved snapshots predate automatic fitting. Preserve their original composition.
    if cfg["snapshot"] and "fit_auto_icons" not in (value or {}):
        cfg["fit_auto_icons"]=False
    cfg["text_source"]="custom" if cfg["text"].strip() else "clip"
    cfg["artwork"]=artwork_placement(cfg["artwork"])
    if cfg["layout"] not in ("auto","portrait","split") or cfg["scope"] not in ("auto","canvas","camera"):
        raise ValueError("Choose a valid cover layout and fade area.")
    for k in ("emphasis","frame","subject","darkness","reach"):
        n = finite(cfg[k])
        cfg[k] = int(n) if k=="emphasis" else n
    if cfg["frame"]<0: raise ValueError("Choose a frame within the clip.")
    if cfg["snapshot"] is not None and not re.fullmatch(r"[a-f0-9]{64}",str(cfg["snapshot"])):
        raise ValueError("Choose a saved cover.")
    if cfg["capture"] is not None:
        if not re.fullmatch(r"[a-f0-9]{64}", str(cfg["capture"])):
            raise ValueError("Choose a saved timeline frame.")
        if cfg["source_time"] is None or finite(cfg["source_time"]) < 0:
            raise ValueError("The saved frame needs a valid source time.")
        cfg["source_time"]=float(cfg["source_time"])
    for slot in ICON_SLOTS:
        if cfg[slot] not in ("none","inherit") and not re.fullmatch(r"[a-f0-9]{64}",str(cfg[slot])):
            raise ValueError("Choose a cover icon.")
    if cfg["image"]!="none" and not re.fullmatch(r"[a-f0-9]{64}",str(cfg["image"])):
        raise ValueError("Choose a cover image.")
    consent=cfg["overlap_lines"]
    if not isinstance(consent,list) or len(consent) not in (0,3) or not all(isinstance(line,str) for line in consent):
        raise ValueError("Choose Allow manual title overlap in the cover editor.")
    cfg["overlap_lines"]=list(consent)
    slots=cfg["free_icon_placements"]
    if not isinstance(slots,list) or any(k not in ICON_SLOTS for k in slots):
        raise ValueError("Invalid manual cover icon placement.")
    cfg["free_icon_placements"]=list(dict.fromkeys(slots))
    layers = {}
    for name, row in cfg["layers"].items():
        if name not in ("speaker","line0","line1","line2",*ART_SLOTS):raise ValueError("Unknown cover layer.")
        allowed = {"x","y","scale"}
        if name.startswith("line"): allowed.update(("color","shadow"))
        if name=="line1":allowed.update(("gradient","end_color","angle"))
        if name in ART_SLOTS: allowed.update(("rotation","shadow","glow","glow_color","roundness"))
        layers[name]={}
        for k,v in row.items():
            if k not in allowed:continue
            if k=="gradient":
                if not isinstance(v,bool):raise ValueError("Invalid headline gradient switch.")
            elif k in ("color","glow_color","end_color"):
                if not re.fullmatch(r"#[a-fA-F0-9]{6}",str(v)):raise ValueError("Choose a valid color.")
            else:
                v=finite(v)
                if k=="roundness" and not 0 <= v <= 50:raise ValueError("Choose icon corner roundness between 0 and 50%.")
                if k in ("scale","shadow","glow") and v<0:raise ValueError("Scale and effect sizes must be nonnegative.")
            layers[name][k]=v
    cfg["layers"]=layers
    for k in ("enabled","at_one_second","keep_fade","fit_auto_icons"):
        if not isinstance(cfg[k],bool): raise ValueError("Invalid cover switch.")
    return cfg


def headline_fill(value):
    if not isinstance(value,dict):raise ValueError("Choose a headline color.")
    fill={key:value.get(key,default) for key,default in HEADLINE_FILL.items()}
    return settings({"layers":{"line1":fill}})["layers"]["line1"]


def save_headline_default(directory,value):
    from shot_index import store_file
    fill=headline_fill(value)
    store_file(directory/"headline-fill.json",json.dumps(fill).encode("utf-8"))
    return fill


def read_headline_default(directory):
    try:return headline_fill(json.loads((directory/"headline-fill.json").read_text(encoding="utf-8")))
    except (OSError,TypeError,ValueError):return HEADLINE_FILL.copy()


def words_and_focus(title, selected):
    words = title.upper().split() or ["UNTITLED"]
    cleaned = [re.sub(r"[^\w]+","",w).lower() for w in words]
    pairs = [(i,i+2) for i in range(len(words)-1) if " ".join(cleaned[i:i+2]) in PHRASES]
    if 0<=selected<len(words):
        start,end = next(((i,j) for i,j in pairs if i<=selected<j),(selected,selected+1))
    else:
        middle=(len(words)-1)/2
        candidates=[i for i,w in enumerate(cleaned) if w not in SKIP and len(w)>=3]
        if not candidates: candidates=[i for i,w in enumerate(cleaned) if w and w not in SKIP]
        if not candidates: return [" ".join(words),"",""], []
        start=min(candidates,key=lambda i:(abs(i-middle),-len(cleaned[i]),i))
        end=start+1
    return [" ".join(words[:start])," ".join(words[start:end])," ".join(words[end:])], list(range(start,end))


def rect(view, source, output):
    _, (x,y,w,h) = source_views.placement(view,source,output)
    return [x/output[0], y/output[1], w/output[0], h/output[1]]


def reframe(view, source, output, kind):
    v = {**view, "crop":dict(view["crop"]), "desktop":{"mode":"off"}, "shadow":0}
    sw,sh = source
    ow,oh = output
    crop = v["crop"]
    if v["kind"]=="camera":
        y,h=(.345,.70) if kind=="split" else (.26,.80)
        aspect=ow/(oh*h)
        cw,ch=crop["w"]*sw,crop["h"]*sh
        nw,nh=min(cw,ch*aspect),min(ch,cw/aspect)
        crop["x"]+=(cw-nw)/2/sw
        crop["y"]+=(ch-nh)*.38/sh
        crop.update(w=nw/sw,h=nh/sh)
        target=(.5,y+h/2,1.,h)
        v["radius"]=0
    else:
        target=(.5,.18,.88,.27)
        v["radius"]=5
        if kind=="portrait": v["hidden"]=True
    x,y,w,h=target
    cw,ch=crop["w"]*sw,crop["h"]*sh
    v.update(x=x,y=y,scale=min(ow*w/cw,oh*h/ch)/min(ow/cw,oh/ch))
    return v


def plan(p,c,segments,title,output,override=None):
    data=p["decisions"].get(c,{})
    cfg=for_clip(p,c,override)
    if p.get("headline_fill"):
        cfg["layers"]["line1"]={**p["headline_fill"],**cfg["layers"].get("line1",{})}
    views=data.get("source_views",[])
    start=segments[0][0] if segments else 0
    end=sum(b-a for a,b in segments)
    fps=p.get("fps") or 30
    frame=min(int(cfg["frame"]*fps+1e-7),max(0,math.ceil(end*fps-1e-7)-1))/fps
    offset=frame
    for a,b in segments:
        if offset < b-a:
            start=a+offset
            break
        offset-=b-a
    if cfg["capture"]:start=cfg["source_time"]
    active=[v["kind"] for v in views if not v.get("hidden", False) and v["start"]<=start<v["end"]]
    visible=set(active)
    both=visible=={"camera","screen"}
    layout="split" if cfg["layout"]!="portrait" and both else "portrait"
    locked=bool(data.get("link_covers")) or any(b.get("space")=="canvas" for b in data.get("blurs",[]))
    source=(p["width"],p["height"])
    replacements={}
    # Overlapping pieces need their original placements on the cover sheet.
    if "camera" in visible and not locked and len(active)==len(visible):
        replacements={v["id"]:reframe(v,source,output,layout) for v in views}
    camera=next((v for v in replacements.values() if v["kind"]=="camera" and not v.get("hidden", False) and v["start"]<=start<v["end"]),None)
    camera_box=rect(camera,source,output) if camera else None
    shift=0 if views or locked else .12
    if cfg["capture"]:
        camera_box=None
        shift=0
    lines,focus=words_and_focus(cfg["text"].strip() or title,cfg["emphasis"])
    notes=[]
    if cfg["layout"]=="split" and not both:notes.append("Lock a camera and screen at the opening for Split.")
    if locked:notes.append("This clip uses canvas privacy masks.")
    if cfg["enabled"] or cfg["at_one_second"]:
        sizes=type_sizes(tuple(lines),layout)
        if any(line and size<(56 if i==1 else 34) for i,(line,size) in enumerate(zip(lines,sizes))):
            notes.append("Check the headline at phone size.")
    if layout=="split" and cfg["subject"]<-12:notes.append("Check the headline against the raised camera.")
    # A fixed layout anchor keeps titles stationary when an icon is added or removed.
    anchor=[50.,40. if layout=="split" else 20.]
    return dict(cfg=cfg,layout=layout,artwork_anchor=anchor,artwork_aspect=output[0]/output[1],lines=lines,focus=focus,notes=notes,views=replacements,shift=shift,
                scope=("camera" if layout=="split" and not cfg["capture"] and len(visible)==len(active) else "canvas") if cfg["scope"]=="auto" else cfg["scope"],
                end=min(end,3/fps), pick_end=end,frame=frame,camera=camera,camera_box=camera_box)


@lru_cache(maxsize=256)
def type_sizes(lines,layout):
    limits=(60,114,57) if layout=="portrait" else (45,83,43)
    with titlecard.LOCK:
        return tuple(max(1,min(size,int(size*938/max(1,titlecard.font(titlecard.POP,size).getlength(line)))))
                     for line,size in zip(lines,limits))


def encode_image(image, fmt="PNG", **opts):
    out=BytesIO()
    image.save(out,fmt,**opts)
    return out.getvalue()


def glyphs(plan):
    result=[]
    sizes=type_sizes(tuple(plan["lines"]),plan["layout"])
    for line,size in zip(plan["lines"],sizes):
        if not line:
            result.append(None)
            continue
        with titlecard.LOCK:
            font=titlecard.font(titlecard.POP,size)
            box=font.getbbox(line,stroke_width=1)
            img=Image.new("L",(box[2]-box[0],box[3]-box[1]))
            ImageDraw.Draw(img).text((-box[0],-box[1]),line,font=font,fill=255,stroke_width=1,stroke_fill=255)
        result.append(img)
    return result


def icon_image(plan, inherited, directory, slot="icon"):
    choice=plan["cfg"][slot]
    if choice=="none":return None
    if choice=="inherit":
        if not inherited:return None
        with titlecard.LOCK:return titlecard.logo_tile(inherited,384,384," ".join(plan["lines"]),rounded=False)
    with Image.open(directory/(choice+".png")) as image:return image.convert("RGBA")


def image_image(plan,directory):
    return icon_image(plan,None,directory,"image")


def import_icon(source,directory):
    with Image.open(source) as original:
        if original.format not in ("PNG","WEBP","JPEG") or original.width*original.height>48_000_000:
            raise ValueError("Choose a PNG, WebP or JPEG up to 48 megapixels.")
        image=ImageOps.exif_transpose(original).convert("RGBA")
        image.thumbnail((2048,2048),Image.Resampling.LANCZOS)
    data=encode_image(image)
    key=hashlib.sha256(data).hexdigest()
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/(key+".png")
    if not path.is_file():
        with NamedTemporaryFile(dir=directory,delete=False) as out:
            tmp=Path(out.name);out.write(data)
        try:os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)
    return key


def auto_position(cfg,key):
    return key in ICON_SLOTS and cfg.get("fit_auto_icons",True) and key not in cfg.get("free_icon_placements",[])


def fit_icon_group(shapes, visible, plan):
    """Fit the automatic row as one unit, before explicit layer coordinates are applied."""
    cfg=plan["cfg"]
    visible=[k for k in visible if auto_position(cfg,k)]
    if not visible:
        return
    group=cfg["artwork"]
    zoom=group["scale"]/100
    if zoom<=0:
        return
    # Compute rotated extents in one physical coordinate system, including soft effects.
    width=1080.
    height=width/plan.get("artwork_aspect",1080/1920)
    ax,ay=plan["artwork_anchor"]
    points=[]
    for key in visible:
        s=shapes[key]
        s.update(cfg.get("layers",{}).get(key,{}))
        x=(ax+(s["x"]-ax)*zoom+group["x"])*width/100
        y=(ay+(s["y"]-ay)*zoom+group["y"])*height/100
        angle=math.radians(s["rotation"])
        cs,sn=abs(math.cos(angle)),abs(math.sin(angle))
        w,h=s["w"]*width*s["scale"]*zoom/100,s["h"]*height*s["scale"]*zoom/100
        pad=3*max(s["glow"],s["shadow"])*zoom
        rx,ry=(cs*w+sn*h)/2+pad,(sn*w+cs*h)/2+pad
        points.append((x,y,x-rx,y-ry,x+rx,y+ry+s["shadow"]*zoom/2))
    left=min(p[2] for p in points);top=min(p[3] for p in points)
    right=max(p[4] for p in points);bottom=max(p[5] for p in points)
    factor=min(1,.96*width/max(1,right-left),.96*height/max(1,bottom-top))
    # Translate by the least amount that keeps the entire group inside a 2% inset.
    dx=max(.02*width-left*factor,min((left+right)*(1-factor)/2,.98*width-right*factor))
    dy=max(.02*height-top*factor,min((top+bottom)*(1-factor)/2,.98*height-bottom*factor))
    if factor==1 and dx==0 and dy==0:
        return
    for key,(x,y,*_) in zip(visible,points):
        s=shapes[key]
        s["x"]=ax+((x*factor+dx)*100/width-ax-group["x"])/zoom
        s["y"]=ay+((y*factor+dy)*100/height-ay-group["y"])/zoom
        for field in ("scale","glow","shadow"):
            s[field]*=factor


def geometry(plan,glyph,icon,image=None):
    # All positions are layer centers, in percent of the output. Sizes are relative to the canvas.
    cfg=plan["cfg"]; split=plan["layout"]=="split"
    x,y,w,h=plan["camera_box"] or (0,plan["shift"],1,1)
    shapes={"speaker":dict(x=(x+w/2)*100,y=(y+h/2)*100+cfg["subject"],w=w,h=h,scale=100)}
    y=1920*(.285 if split else .055)
    side=118 if split else 176
    icons=icon if isinstance(icon,dict) else {"icon":icon}
    art=image if image is not None else icons.get("image")
    iw,ih=art.size if art else (1,1)
    shapes["image"]=dict(x=50,y=50,w=420*iw/max(iw,ih)/1080,h=420*ih/max(iw,ih)/1920,
                         scale=100,rotation=0,roundness=0,shadow=0,glow=0,glow_color="#ffffff")
    for slot, center in zip(ICON_SLOTS,(50,28,72)):
        image=icons.get(slot)
        iw,ih=image.size if image else (1,1)
        shapes[slot]=dict(x=center,y=(y+side/2)/19.2,w=side*iw/max(iw,ih)/1080,h=side*ih/max(iw,ih)/1920,
                          scale=100,rotation=0,roundness=18,shadow=0,glow=0,glow_color="#ffffff")
    visible=[slot for slot in ICON_SLOTS if icons.get(slot)]
    positions={1:[(50,8)],2:[(26,-12),(74,12)],3:[(17,8),(50,-12),(83,12)]}
    for slot,(cx,tilt) in zip(visible,positions.get(len(visible),[])):
        shapes[slot].update(x=cx,rotation=tilt,glow=12)
    fit_icon_group(shapes,visible,plan)
    # Reserve the same title baseline regardless of the icon's existence or transform.
    y+=side+14
    for i,(img,size) in enumerate(zip(glyph,type_sizes(tuple(plan["lines"]),plan["layout"]))):
        w,h=img.size if img else (1,1)
        shapes["line"+str(i)]=dict(x=50,y=(y+h/2)/19.2,w=w/1080,h=h/1920,scale=100,color="#ffffff",shadow=0)
        if i==1:shapes["line1"].update(HEADLINE_FILL)
        if img:y+=round(size*1.08)+10
    return shapes


def fit_title_rows(rows, allow_overlap):
    """Keep the visible title as a block inside the 3% vertical safe margins."""
    if not rows:
        return
    gap=0. if allow_overlap else .5
    bottom=None
    for row in rows:
        half=row["h"]*row["scale"]/2
        if gap and bottom is not None:
            # Match line widths can enlarge a short word beyond its default row.
            row["y"]=max(row["y"],bottom+gap+half)
        bottom=row["y"]+half
    top=min(row["y"]-row["h"]*row["scale"]/2 for row in rows)
    bottom=max(row["y"]+row["h"]*row["scale"]/2 for row in rows)
    height=bottom-top
    reserved=gap*(len(rows)-1)
    fit=(94-reserved)/(height-reserved) if height>94 else 1.
    target_top=max(3.,min(top,97.-min(height,94.)))
    for index,row in enumerate(rows):
        spacing=index*gap
        row["y"]=target_top+(row["y"]-top-spacing)*fit+spacing
        row["scale"]*=fit
        row["shadow"]*=fit


def place_artwork(shapes, plan):
    placement=plan["cfg"]["artwork"]
    zoom=placement["scale"]/100
    ax,ay=plan["artwork_anchor"]
    for name in (*ICON_SLOTS,"line0","line1","line2"):
        shape=shapes[name]
        shape["x"]=ax+(shape["x"]-ax)*zoom+placement["x"]
        shape["y"]=ay+(shape["y"]-ay)*zoom+placement["y"]
        shape["scale"]*=zoom
        shape["shadow"]*=zoom
        if name in ICON_SLOTS:
            shape["glow"]*=zoom
        else:
            shape["scale"]=min(shape["scale"],90/max(shape["w"],.000001),94/max(shape["h"],.000001))
            dx=shape["w"]*shape["scale"]/2
            shape["x"]=min(95-dx,max(5+dx,shape["x"]))
    rows=[shapes["line"+str(i)] for i,line in enumerate(plan["lines"]) if line and shapes["line"+str(i)]["scale"]>0]
    fit_title_rows(rows,plan["cfg"]["overlap_lines"]==plan["lines"])


def rounded_icon(image, percent):
    if percent <= 0:
        return image
    w,h=image.size
    scale=3 if max(w,h)<=512 else 1
    mask=Image.new("L",(w*scale,h*scale))
    ImageDraw.Draw(mask).rounded_rectangle((0,0,mask.width-1,mask.height-1),
        radius=min(w,h)*scale*percent/100,fill=255)
    if scale!=1:
        mask=mask.resize((w,h),Image.Resampling.LANCZOS)
    tile=image.convert("RGBA")
    tile.putalpha(ImageChops.multiply(tile.getchannel("A"),mask))
    return tile


def transformed(image,shape,size):
    # Inverse sampling bounds memory even when the layer is enlarged well beyond the canvas.
    w,h=size
    sx=shape["w"]*shape["scale"]/100*w/image.width
    sy=shape["h"]*shape["scale"]/100*h/image.height
    if not sx or not sy:return Image.new("RGBA",size)
    cx,cy=shape["x"]/100*w,shape["y"]/100*h
    r=math.radians(shape.get("rotation",0)%360)
    a,b=math.cos(r)/sx, math.sin(r)/sx
    d,e=-math.sin(r)/sy, math.cos(r)/sy
    return image.transform(size,Image.Transform.AFFINE,(a,b,image.width/2-a*cx-b*cy,d,e,image.height/2-d*cx-e*cy),Image.Resampling.BICUBIC)


def effects(canvas,layer,s):
    alpha=layer.getchannel("A")
    for key,color in (("shadow","black"),("glow",s.get("glow_color","white"))):
        radius=s.get(key,0)*canvas.width/1080
        if radius<=0:continue
        mask=alpha.filter(ImageFilter.GaussianBlur(min(radius,2*max(canvas.size))))
        shade=Image.new("RGBA",canvas.size,color);shade.putalpha(mask)
        canvas.alpha_composite(shade,(0,min(canvas.height,round(radius/2)) if key=="shadow" else 0))


def gradient(cfg):
    img=Image.new("RGBA",(1,1024))
    for y in range(1024):
        t=min(1,y/(1023*cfg["reach"]/100)) if cfg["reach"]>0 else 1
        alpha=round(255*max(0,min(1,cfg["darkness"]/100*(1-t*t*(3-2*t)))))
        img.putpixel((0,y),(0,0,0,alpha))
    return img


def painted_text(mask, style):
    if style.get("gradient"):
        w,h=mask.size
        angle=math.radians(style["angle"]%360)
        dx,dy=math.cos(angle),math.sin(angle)
        extent=abs(dx)*w+abs(dy)*h
        factor=254/extent
        ramp=Image.linear_gradient("L").transform((w,h),Image.Transform.AFFINE,
            (0,0,128,dx*factor,dy*factor,128-(dx*w+dy*h)*factor/2),Image.Resampling.BILINEAR)
        tile=ImageOps.colorize(ramp,style["color"],style["end_color"]).convert("RGBA")
    else:
        tile=Image.new("RGBA",mask.size,style["color"])
    tile.putalpha(mask)
    return tile


def compose(plan, sheet, icon, size, *, ink_only=False, image=None):
    glyph=glyphs(plan)
    shapes=geometry(plan,glyph,icon,image)
    for k,v in plan["cfg"]["layers"].items():
        if not auto_position(plan["cfg"],k):shapes[k].update(v)
    place_artwork(shapes,plan)
    canvas=Image.new("RGBA",size,(0,0,0,0) if ink_only else "black")
    if not ink_only:
        base,speaker=sheet
        if base:canvas.alpha_composite(base.convert("RGBA").resize(size,Image.Resampling.LANCZOS))
        s=shapes["speaker"]
        canvas.alpha_composite(transformed(speaker.convert("RGBA"),s,size))
        area=dict(x=50,y=50,w=1,h=1,scale=100)
        if plan["scope"]=="camera" and plan["camera_box"]:area=s
        if plan["scope"]!="camera" or plan["camera_box"]:
            canvas.alpha_composite(transformed(gradient(plan["cfg"]).resize((4,1024)),area,size))
    icons=icon if isinstance(icon,dict) else {"icon":icon}
    if image is not None:icons={**icons,"image":image}
    for slot in ("image",*ICON_SLOTS):
        art=icons.get(slot)
        if art:
            s=shapes[slot]
            layer=transformed(rounded_icon(art,s["roundness"]),s,size)
            effects(canvas,layer,s);canvas.alpha_composite(layer)
    for i,g in enumerate(glyph):
        if g:
            s=shapes["line"+str(i)]
            layer=painted_text(g,s)
            tile=transformed(layer,s,size)
            if s["shadow"]>0:effects(canvas,tile,s)
            canvas.alpha_composite(tile)
    return canvas


def intervals(views,segments,plan,source,output):
    """One set of time windows per fade rectangle, including repeated source segments."""
    end=plan["end"];cfg=plan["cfg"]
    total=sum(b-a for a,b in segments)
    limit=total if cfg["keep_fade"] else end
    if plan["scope"]=="canvas":return [([0,0,1,1],0,limit)]
    result=[];offset=0.
    for a,b in segments:
        for v in views:
            if v["kind"]!="camera" or v.get("hidden", False):continue
            s=max(offset,offset+v["start"]-a);e=min(limit,offset+b-a,offset+v["end"]-a)
            for left,right,view in [(s,min(e,end),plan["views"].get(v["id"],v)),(max(s,end),e,v)]:
                if right>left:result.append((rect(view,source,output),left,right))
        offset+=b-a
        if offset>=limit:break
    return result


def fade(graph,video,plan,views,segments,source,output,inputs,directory):
    w,h=output
    def add(path):
        index=inputs.count("-i");inputs.extend(["-i",str(path)]);return index
    if plan["cfg"]["darkness"]:
        # Clip the mask to the visible output before scaling, even for oversized views.
        by_rect={}
        for region,s,e in intervals(views,segments,plan,source,output):
            by_rect.setdefault(tuple(region),[]).append(f"gte(t,{s:.6f})*lt(t,{e:.6f})")
        directory.mkdir(parents=True,exist_ok=True)
        for i,((x,y,rw,rh),times) in enumerate(by_rect.items()):
            l,t,r,b=max(0,round(x*w)),max(0,round(y*h)),min(w,round((x+rw)*w)),min(h,round((y+rh)*h))
            if r<=l or b<=t:continue
            cfg=plan["cfg"]
            token=hashlib.sha256(repr((output,x,y,rw,rh,cfg["reach"],cfg["darkness"])).encode()).hexdigest()
            path=directory/(token+".png")
            if not path.is_file():
                strip=gradient(cfg).getchannel("A")
                top=max(0,min(1023,(t/h-y)/rh*1024))
                bottom=min(1024,max(top+.001,(b/h-y)/rh*1024))
                alpha=strip.resize((1,b-t),Image.Resampling.BILINEAR,box=(0,top,1,bottom))
                mask=Image.new("RGBA",(r-l,b-t));mask.putalpha(alpha.resize(mask.size))
                with NamedTemporaryFile(dir=directory,suffix=".png",delete=False) as f:temp=Path(f.name)
                try:
                    mask.save(temp);os.replace(temp,path)
                finally:temp.unlink(missing_ok=True)
            idx=add(path);label=f"[coverfade{i}]"
            graph+=f";{video}[{idx}:v]overlay={l}:{t}:enable='{'+'.join(times)}'{label}";video=label
    return graph,video


def save_poster(video,path,at):
    path=Path(path)
    with NamedTemporaryFile(dir=path.parent,suffix=".png",delete=False) as f:tmp=Path(f.name)
    try:
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(video),"-ss",f"{at:.7f}",
                        "-frames:v","1","-threads","1",str(tmp)],check=True)
        if not tmp.stat().st_size:raise ValueError("Could not read the selected cover frame.")
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def apply_placement(decision,plan,artwork,layers):
    """Transfer the displayed title and icon geometry into this cover's own anchor space."""
    group=artwork_placement(artwork)
    checked=settings({"layers":layers})["layers"]
    for key,row in checked.items():
        if key not in (*ICON_SLOTS,"line0","line1","line2") or not {"x","y","scale"}<=row.keys():
            raise ValueError("Choose a title or icon placement.")
    decision.setdefault("cover_created",exists(decision))
    own=decision.setdefault("cover",{})
    cfg=plan["cfg"]
    dest={key:dict(row) for key,row in cfg["layers"].items()}
    free=list(cfg["free_icon_placements"])
    ax,ay=plan["artwork_anchor"]
    zoom=group["scale"]/100
    if zoom:
        for key,row in checked.items():
            style=dest.setdefault(key,{})
            style.update(x=ax+(row["x"]-ax-group["x"])/zoom,y=ay+(row["y"]-ay-group["y"])/zoom,scale=row["scale"]/zoom)
            if key in ICON_SLOTS:
                if "rotation" in row:style["rotation"]=row["rotation"]
                if key not in free:free.append(key)
    own.update(artwork=group,layers=dest,free_icon_placements=free)


def copy_style(source, target):
    """Copy the visual layout while keeping the clip's media, text and timing."""
    from copy import deepcopy
    result = dict(target)
    for key in ("darkness","reach","scope","keep_fade","artwork","layers","layout",
                "fit_auto_icons","free_icon_placements"):
        if key in source:
            result[key] = deepcopy(source[key])
    return result


def apply_title_paint(project, layers):
    """Apply text paint independently of a cover's photograph, layout and wording."""
    checked=settings({"layers":layers})["layers"]
    for c in project["resolved"]:
        decision=project["decisions"].setdefault(c,{})
        decision.setdefault("cover_created",exists(decision))
        own=decision.setdefault("cover",{})
        effective={**project.get("cover_default",{}),**own}
        dest=own.setdefault("layers",{k:dict(v) for k,v in effective.get("layers",{}).items()})
        for line in ("line0","line1","line2"):
            row=dest.setdefault(line,{})
            for k in ("color","gradient","end_color","angle","shadow"):
                if k in checked.get(line,{}):row[k]=checked[line][k]
