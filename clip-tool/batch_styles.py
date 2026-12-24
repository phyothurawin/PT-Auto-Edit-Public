"""Named, local batch styles. Published revisions also serve batches already in progress."""
import copy
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

import captions
import clip
import grading
import layer_styles
import screen_edit
import short_covers
from shot_index import store_file

CLIP = "Video"


SECTIONS = ("captions", "title", "cover", "look", "picture", "audio")


def selected_sections(value):
    if value is None:
        return SECTIONS
    if not isinstance(value, list) or not value or any(k not in SECTIONS for k in value):
        raise ValueError("Choose at least one available style setting.")
    return tuple(dict.fromkeys(value))


def copy_keys(src, dest, keys):
    for key in keys:
        if key in src:
            dest[key] = copy.deepcopy(src[key])
        else:
            dest.pop(key,None)


TITLE = dict(isize=.28, ix=0, iy=0, isx=1, isy=1, cx=0, cy=0, cs=1, csx=1, csy=1, title_style="gold")
TITLE_KEYS=("card","cardsec","icon",*TITLE)


def title_style(p,name):
    return {k:clip.cdef(p,name,k,v) for k,v in TITLE.items()}


PICTURE_KEYS=("fx","fy","fs","fsx","fsy","intro_zoom")
AUDIO_KEYS=("vol","level_speech","local_music","music_next","music_level","music_off","music_track")
LOCAL_COVER=("overlap_lines","text","text_source","emphasis","frame","capture","snapshot","source_time","manual_frame","subject","fit_auto_icons","free_icon_placements")


def style_values(p):
    row=p["decisions"][CLIP]
    grades=row.get("layer_grades",{})
    def values(keys):return tuple(row.get(k) for k in keys)
    cover=short_covers.for_clip(p,CLIP)
    return {
        "title":(values(TITLE_KEYS),p.get("card_default"),grades.get("title")),
        "picture":(values(PICTURE_KEYS),p.get("frame_default"),screen_edit.style(p,CLIP),grades.get("desktop")),
        "audio":(values(AUDIO_KEYS),p.get("music")),
        "look":(clip.clip_grade(p,CLIP),clip.lut_raw(p,CLIP),row.get("detail_switches",{}).get("look")),
        "captions":(captions.style(p,CLIP),grades.get("captions")),
        "cover":({k:v for k,v in cover.items() if k not in LOCAL_COVER},p.get("headline_fill")),
    }


def transfer(src,dest,sections=SECTIONS,*,smart=False):
    a,b=src["decisions"][CLIP],dest["decisions"][CLIP]
    # Wording, transcript corrections and timed media belong to the destination video.
    if "title" in sections and smart:
        b.update(title_style(src,CLIP))
        if src.get("mode")==dest.get("mode")=="vertical":
            b["card"]=clip.burn(src,CLIP)
    elif "title" in sections:
        copy_keys(a,b,TITLE_KEYS)
        copy_keys(src,dest,("card_default",))
    if "picture" in sections:
        copy_keys(a,b,PICTURE_KEYS)
        copy_keys(src,dest,("frame_default",))
        b["desktop"]=screen_edit.style(src,CLIP)
        layer_styles.transfer_image(b["desktop"],src.dir/"backgrounds",dest.dir/"backgrounds")
    if "audio" in sections:
        copy_keys(a,b,AUDIO_KEYS)
        copy_keys(src,dest,("music",))
        track=clip.music.selected(src,CLIP)
        if track and not a.get("local_music"):b["music_track"]=track.name
    if "look" in sections:
        if "look" in a.get("detail_switches",{}):
            b.setdefault("detail_switches",{})["look"]=a["detail_switches"]["look"]
        else:
            b.get("detail_switches",{}).pop("look",None)
        b["grade"]=copy.deepcopy(clip.clip_grade(src,CLIP))
        b["lut"]=copy.deepcopy(clip.lut_raw(src,CLIP))
    if "captions" in sections:
        b["caption"]=copy.deepcopy(captions.style(src,CLIP))
    for section,target in (("title","title"),("captions","captions"),("picture","desktop")):
        if section in sections:
            incoming=a.get("layer_grades",{})
            if target in incoming:
                b.setdefault("layer_grades",{})[target]=copy.deepcopy(incoming[target])
            else:
                b.get("layer_grades",{}).pop(target,None)
    if "cover" not in sections or (src.get("mode")=="landscape" and dest.get("mode")=="vertical"):
        return
    copy_keys(src,dest,("headline_fill",))
    style=short_covers.for_clip(src,CLIP)
    own=short_covers.for_clip(dest,CLIP)
    if smart:
        b["cover"]=short_covers.copy_style(style,own)
        b["cover"]["enabled"]=style["enabled"]
        return
    for k in LOCAL_COVER:style[k]=own[k]
    style["overlap_lines"]=[]
    if a.get("cover_switch_set") or a.get("cover",{}).get("enabled") is False:
        b["cover_switch_set"]=True
    if style.get("auto_icons") and not style.get("manual_icons"):
        for key in (*short_covers.ICON_SLOTS,"manual_icons","auto_icons"):style[key]=own[key]
        assets=("image",)
    else:
        assets=short_covers.ART_SLOTS
    for slot in assets:
        if style[slot] not in ("none","inherit"):
            name=style[slot]+".png"
            (dest.dir/"cover-icons").mkdir(parents=True,exist_ok=True)
            target=dest.dir/"cover-icons"/name
            if not target.is_file():
                store_file(target,(src.dir/"cover-icons"/name).read_bytes())
    b["cover"]=style


def root():
    return clip.APPDATA/"batch-styles"


def catalog():
    try:
        return json.loads((root()/"catalog.json").read_text(encoding="utf8"))
    except FileNotFoundError:
        return {"styles":{}, "default":None}


def write_json(path,data):
    store_file(path,json.dumps(data,ensure_ascii=False,indent=1).encode("utf8"))


def entry(data,style_id):
    if style_id not in data["styles"]:raise ValueError("Choose an available batch style.")
    return dict(data["styles"][style_id],id=style_id)


def retain_file(source, directory=None):
    """Keep one durable copy of the selected track or title icon, shared across revisions."""
    source=Path(source)
    assets=directory if directory is not None else root()/"media"
    assets.mkdir(parents=True,exist_ok=True)
    fingerprint=hashlib.sha256()
    with NamedTemporaryFile(dir=assets,delete=False) as f:
        temp=Path(f.name)
    try:
        with source.open("rb") as src,temp.open("wb") as out:
            while block:=src.read(1024*1024):
                out.write(block)
                fingerprint.update(block)
        target=assets/fingerprint.hexdigest()/source.name
        target.parent.mkdir(exist_ok=True)
        if not target.is_file():temp.replace(target)
        return str(target)
    finally:
        temp.unlink(missing_ok=True)


def source_for(ref):
    rev=ref["revision"]
    if not re.fullmatch("[0-9a-f]{32}",rev):raise ValueError("Invalid batch style revision.")
    snapshot=clip.Proj(json.loads((root()/"revisions"/(rev+".json")).read_text(encoding="utf8")))
    snapshot.dir=root()
    return snapshot


def publish(src,name,expected_revision,make_default,export_options):
    name=" ".join(name.split())
    if not 1<=len(name)<=80:raise ValueError("Enter a style name of 1 to 80 characters.")
    data=catalog()
    key=next((k for k,v in data["styles"].items() if v["name"].casefold()==name.casefold()),None)
    if (data["styles"][key]["revision"] if key else None)!=expected_revision:
        raise ValueError("This style name already exists or changed in another window. Reopen Save batch style to update it.")
    snapshot=clip.Proj(decisions={CLIP:{}})
    snapshot.dir=root()
    transfer(src,snapshot)
    decision=snapshot["decisions"][CLIP]
    icon=clip.card_icon(snapshot,CLIP)
    if icon and Path(icon).is_file():decision["icon"]=retain_file(icon)
    elif icon and ("/" in icon or "\\" in icon):raise ValueError("Choose an available title icon before saving.")
    for recipe in (decision["grade"],decision["lut"],*decision.get("layer_grades",{}).values()):
        if recipe and recipe.get("file"):
            recipe["file"]=str(grading.import_lut(recipe["file"],clip.APPDATA/"color-luts"))
    track=clip.music.selected(src,CLIP)
    if track and not decision.get("local_music"):
        if not track.is_file():raise ValueError("Choose an available music track before saving.")
        snapshot["music"]["saved_file"]=retain_file(track)
    rev=uuid4().hex
    key=key or uuid4().hex
    opts={k:export_options.get(k) is True for k in ("cover","srt","title_card")}
    data["styles"][key]={"name":name,"revision":rev,"export_options":opts,
                         "captions":decision["caption"]["enabled"]}
    write_json(root()/"revisions"/(rev+".json"),snapshot)
    if make_default:data["default"]=key
    elif data["default"]==key:data["default"]=None
    write_json(root()/"catalog.json",data)
    return entry(data,key)


def set_default(style_id):
    data=catalog()
    if style_id is not None:entry(data,style_id)
    data["default"]=style_id
    write_json(root()/"catalog.json",data)
    return data
