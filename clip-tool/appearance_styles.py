"""Save portable livestream appearance presets. Timeline content belongs to its clip."""
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

import batch_styles
import captions
import clip
import grading
import layer_styles
import music
import screen_edit
import short_covers
from shot_index import store_file

TITLE = batch_styles.TITLE
FRAME = dict(fx=0, fy=0, fs=1, fsx=1, fsy=1)
STATIC_GRADES = ("title","captions","desktop","hook")
COVER_CONTENT = (*batch_styles.LOCAL_COVER, "auto_icons", "manual_icons", *short_covers.ICON_SLOTS)
LAYER_KEYS = {
    "screen_zooms": ("x","y","scale","stretchX","stretchY"),
    "screen_callouts": ("x","y","size","stretchX","stretchY"),
    "blurs": ("s","f"),
    "footage": ("x","y","scale","stretchX","stretchY","radius","screenX","screenY","screenScale",
                "fit","entrance","exit","inSeconds","outSeconds","desktop"),
    "motions": ("placement","wordPlacements"),
    "source_views": (*layer_styles.VIEW_KEYS,"hidden"),
    "shared_fx": ("strength","size","name","duration"),
}


def root():
    return clip.APPDATA/"appearance-styles"


def catalog():
    try:
        return json.loads((root()/"styles.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def choices(styles=None):
    return {name:v["revision"] for name,v in (catalog() if styles is None else styles).items()}


def picked(row, keys):
    return {k:deepcopy(row[k]) for k in keys if k in row}


def family(group, row):
    if group=="footage":
        return "graphic" if row.get("aiCard") else row.get("target","canvas")
    if group=="motions": return str(row.get("template",""))
    if group=="blurs": return row.get("space","source")
    return row.get("kind","")


def look_key(group,row):
    prefix={"screen_callouts":"callout","motions":"motion"}.get(group)
    return prefix+"/"+row["id"] if prefix and row.get("id") else None


def relative_ranges(row, cuts):
    length=sum(b-a for a,b in cuts)
    ranges=[]
    cursor=0
    for a,b in cuts:
        lo,hi=max(a,row["start"]),min(b,row["end"])
        if hi>lo:ranges.append([(cursor+lo-a)/length,(cursor+hi-a)/length])
        cursor+=b-a
    return ranges


def view_times(ranges,cuts):
    length=sum(b-a for a,b in cuts)
    cursor=0
    for a,b in cuts:
        for left,right in ranges:
            start=max(a,a+left*length-cursor)
            end=min(b,a+right*length-cursor)
            if end-start>=.04:yield start,end
        cursor+=b-a


def capture(p,c,crop_draft=None):
    row=p["decisions"].get(c,{})
    views=row.get("source_views",[])
    if crop_draft is not None:
        # An unlocked crop is a browser draft. Validate it as the Lock action
        # would, on a copy so saving a preset never edits the source timeline.
        original=next((v for v in views if v["id"]==crop_draft["id"]),None)
        draft={**original,"crop":crop_draft["crop"]} if original else crop_draft
        views=clip.source_views.edit(views,"viewset",draft,p["duration"])
    grades=row.get("layer_grades",{})
    base={k:clip.cdef(p,c,k,v,"frame_default") for k,v in FRAME.items()}
    base.update(intro_zoom=clip.intro_zoom(p,c),desktop=screen_edit.style(p,c),
                caption=captions.style(p,c),grade=deepcopy(clip.clip_grade(p,c)),lut=deepcopy(clip.lut_raw(p,c) or {}),
                vol=row.get("vol",1),level_speech=row.get("level_speech",False),music_level=music.level(p,c),
                motion_placement_default=row.get("motion_placement_default",p.get("motion_placement_default")))
    base.update(picked(row,("track_order","hidden_tracks","view_frame")))
    if crop_draft is not None and not row.get("source_views"):
        base["view_frame"]=[0,0,1]
    base["detail_switches"]=deepcopy(row.get("detail_switches",{}))
    if p["mode"]=="vertical":base["cover_switch_set"]=bool(row.get("cover_switch_set",False))
    track=music.selected(p,c,include_off=True)
    base["music_off"]=row.get("music_off",not bool(track))
    if track:
        if row.get("local_music"):base["local_music"]=deepcopy(row["local_music"])
        else:base["music_track"]=str(track.resolve())
    result={"base":base,"grade_layers":picked(grades,STATIC_GRADES),"layers":{}}
    cuts=clip.eff_segs(p,c)
    if p["mode"]=="vertical":
        title=batch_styles.title_style(p,c)
        title.update(card=clip.burn(p,c),icon=clip.card_icon(p,c) or "none")
        cfg=short_covers.for_clip(p,c)
        cfg["layers"]["line1"]={**short_covers.HEADLINE_FILL,**(p.get("headline_fill") or {}),**cfg["layers"].get("line1",{})}
        result.update(title=title,cover={k:v for k,v in cfg.items() if k not in COVER_CONTENT},
                      broll_enabled=clip.broll_enabled(p,c))
        if cfg["manual_icons"]:
            result["cover_icons"]=picked(cfg,short_covers.ICON_SLOTS)
        result["shots"]=[]
        for shot in clip.broll_of(p,c,include_hidden=True):
            pos=shot["position"]
            result["shots"].append({"position":dict(zip(("x","y","scale","stretchX","stretchY"),pos)),
                                    "desktop":shot.get("desktop"),"grade":grades.get("broll/"+shot["key"])})
    for group,keys in LAYER_KEYS.items():
        families={}
        for layer in (views if group=="source_views" else row.get(group,[])):
            style=picked(layer,keys)
            if group=="source_views":
                style["radius"],style["shadow"]=clip.source_views.style_of(layer,base["desktop"])
            entry={"style":style,"grade":grades.get(look_key(group,layer))}
            if group=="source_views":
                entry["paired"]=layer_styles.paired(layer,views)
            if group in ("source_views","shared_fx"):entry["ranges"]=relative_ranges(layer,cuts)
            families.setdefault(family(group,layer),[]).append(entry)
        result["layers"][group]=families
    return result


def transfer_assets(value,src,dst,archive=False):
    """Project images use content hashes. Named presets keep their own durable copies."""
    base=value["base"]
    desktops=[base["desktop"]]
    looks=[base["grade"],base["lut"],*value["grade_layers"].values()]
    for groups in value["layers"].values():
        for rows in groups.values():
            for entry in rows:
                desktops.append(entry["style"].get("desktop"))
                looks.extend([entry.get("grade"),entry["style"].get("grade")])
    for shot in value.get("shots",[]):
        desktops.append(shot["desktop"]);looks.append(shot["grade"])
    for cfg in desktops:layer_styles.transfer_image(cfg,src/"backgrounds",dst/"backgrounds")
    artwork=set(value.get("cover_icons",{}).values())
    artwork.add(value.get("cover",{}).get("image","none"))
    for key in artwork-{"none","inherit"}:
        target=dst/"cover-icons"/(key+".png")
        if not target.exists():store_file(target,(src/"cover-icons"/target.name).read_bytes())
    if archive:
        for recipe in looks:
            if recipe and recipe.get("file"):
                recipe["file"]=str(grading.import_lut(recipe["file"],clip.APPDATA/"color-luts"))
        for row,key in ((base,"music_track"),(value.get("title",{}),"icon")):
            file=row.get(key)
            if file and file!="none" and (key=="music_track" or Path(file).is_absolute()):
                if not Path(file).is_file():raise ValueError("Missing style asset: "+Path(file).name)
                row[key]=batch_styles.retain_file(file,directory=root()/"media")


def require_clip(p,c):
    if c not in p["resolved"]:raise ValueError("Select a clip first.")


def publish(p,c,request):
    require_clip(p,c)
    name=" ".join(str(request.get("name","")).split())
    if not 1<=len(name)<=80:raise ValueError("Enter a style name of 1 to 80 characters.")
    styles=catalog()
    existing=next((n for n in styles if n.casefold()==name.casefold()),name)
    revision=styles.get(existing,{}).get("revision")
    if revision!=request.get("revision"):
        raise ValueError("That name already exists or this style changed. Refresh the styles and use Update saved style.")
    value=capture(p,c,request.get("crop_draft"));transfer_assets(value,p.dir,root(),archive=True)
    styles[existing]={"revision":uuid4().hex,"value":value}
    batch_styles.write_json(root()/"styles.json",styles)
    return {"name":existing,"styles":choices(styles)}


def use_look(grades,key,value):
    if key:
        if value is None:grades.pop(key,None)
        else:grades[key]=deepcopy(value)


def joined_ranges(ranges):
    result=[]
    for start,end in sorted(ranges):
        if end<=start:continue
        if result and start<=result[-1][1]+1e-9:
            result[-1][1]=max(end,result[-1][1])
        else:
            result.append([start,end])
    return result


def view_entries(entries):
    # Old presets can contain a separate style record per source segment.
    # Only fold a complete, non-stacked set of identical records.
    spans=[span for entry in entries for span in entry["ranges"]]
    joined=joined_ranges(spans)
    if (len(joined)==1 and joined[0][0]<=1e-9 and joined[0][1]>=1-1e-9
            and abs(sum(b-a for a,b in spans)-1)<1e-8
            and all(e["style"]==entries[0]["style"] for e in entries)):
        return [dict(entries[0],ranges=[[0,1]])]
    return [dict(e,ranges=joined_ranges(e["ranges"])) for e in entries]


def linked_view_times(ranges,cuts):
    # A view uses source time. Only the kept parts are composited, so the
    # space between two adjacent kept parts needs no cut in this layer.
    if not cuts:return
    length=sum(b-a for a,b in cuts)
    for left,right in ranges:
        if left<=1e-9 and right>=1-1e-9:
            yield min(a for a,b in cuts),max(b for a,b in cuts)
            continue
        spans=[]
        cursor=0
        for a,b in cuts:
            lo=max(a,a+left*length-cursor)
            hi=min(b,a+right*length-cursor)
            if hi-lo>1e-8:spans.append((lo,hi))
            cursor+=b-a
        merged=[]
        for lo,hi in sorted(spans):
            if merged and not any(min(lo,b)-max(merged[-1][1],a)>1e-8 for a,b in cuts):
                merged[-1][1]=max(merged[-1][1],hi)
            else:merged.append([lo,hi])
        for lo,hi in merged:
            if hi-lo>=.04:yield lo,hi


def apply_view_styles(rows,kind,entries,cuts):
    """Keep destination edits in source time. Materialize missing preset pieces on kept footage."""
    if not entries:
        return
    entries=view_entries(entries)
    clip.source_views.compact_views(rows,cuts,kind)
    targets=[view for view in rows if view["kind"]==kind]
    spans=[relative_ranges(view,cuts) for view in targets]
    pairs=[]
    for i,entry in enumerate(entries):
        duration=sum(r-l for l,r in entry["ranges"])
        for j,ranges in enumerate(spans):
            if ranges:
                overlap=sum(max(0,min(b,r)-max(a,l)) for a,b in ranges for l,r in entry["ranges"])
                union=duration+sum(b-a for a,b in ranges)-overlap
                pairs.append((overlap/union if union>0 else 0,i,j))
    # Match by kept time, then by stack order for simultaneous views.
    # Split destination pieces can reuse the same saved appearance.
    pairs.sort(key=lambda match:(-match[0],match[1],match[2]))
    matched={}
    used=set()
    for _,i,j in pairs:
        if i not in used and j not in matched:
            matched[j]=i
            used.add(i)
    for _,i,j in pairs:
        matched.setdefault(j,i)
    for j,view in enumerate(targets):
        index=matched.get(j,min(j,len(entries)-1))
        batch_styles.copy_keys(entries[index]["style"],view,LAYER_KEYS["source_views"])
    for i,entry in enumerate(entries):
        if i in used:
            continue
        # A missing lower layer belongs underneath its existing upper layers.
        above=next((v for j,v in enumerate(targets) if matched.get(j,-1)>i),None)
        at=rows.index(above) if above is not None else len(rows)
        rows[at:at]=[dict(deepcopy(entry["style"]),kind=kind,id=uuid4().hex,start=start,end=end)
                     for start,end in linked_view_times(entry["ranges"],cuts)]
    clip.source_views.compact_views(rows,cuts,kind)


def apply(p,c,value):
    row=p["decisions"].setdefault(c,{})
    base=value["base"]
    batch_styles.copy_keys(base,row,("track_order","hidden_tracks","view_frame","music_track","local_music"))
    row.update(deepcopy(base))
    row["detail_switches"]=deepcopy(base.get("detail_switches",{}))
    grades=row.setdefault("layer_grades",{})
    for key in STATIC_GRADES:use_look(grades,key,value["grade_layers"].get(key))
    if "title" in value and p["mode"]=="vertical":
        row.update(deepcopy(value["title"]))
        row.setdefault("cover_created",short_covers.exists(row))
        own=short_covers.for_clip(p,c)
        cfg={**picked(own,COVER_CONTENT),**deepcopy(value["cover"]),"overlap_lines":[]}
        if "cover_icons" in value:cfg.update(value["cover_icons"],manual_icons=True,auto_icons=False)
        row.update(cover=cfg,broll_enabled=value["broll_enabled"])
        if value["shots"]:
            for i,shot in enumerate(clip.broll_of(p,c,include_hidden=True)):
                style=value["shots"][min(i,len(value["shots"])-1)]
                key=shot["key"];row.setdefault("broll_positions",{})[key]=deepcopy(style["position"])
                backgrounds=row.setdefault("broll_backgrounds",{})
                if style["desktop"]:backgrounds[key]=deepcopy(style["desktop"])
                else:backgrounds.pop(key,None)
                use_look(grades,"broll/"+key,style["grade"])
    for group,families in value["layers"].items():
        if not families:continue
        rows=row.setdefault(group,[])
        for kind,entries in families.items():
            if group=="source_views":
                apply_view_styles(rows,kind,entries,clip.eff_segs(p,c))
                continue
            matches=[item for item in rows if family(group,item)==kind]
            if group=="shared_fx" and not matches:
                cuts=clip.eff_segs(p,c)
                for entry in entries:
                    for start,end in view_times(entry["ranges"],cuts):
                        layer=dict(deepcopy(entry["style"]),kind=kind,start=start,end=end)
                        rows.append(layer)
                continue
            for i,item in enumerate(matches):
                entry=entries[min(i,len(entries)-1)]
                batch_styles.copy_keys(entry["style"],item,LAYER_KEYS[group])
                use_look(grades,look_key(group,item),entry["grade"])


def copy_graphic_style(source, target):
    # Copy the canvas transform without replacing media or transition timing.
    target.update(picked(source,("x","y","scale","screenX","screenY","screenScale")))
    batch_styles.copy_keys(source,target,("stretchX","stretchY","radius","entrance","exit"))


def apply_style(p,c,value):
    """Apply visual properties only to layers already present on this timeline."""
    row=p["decisions"].setdefault(c,{})
    base=value["base"]
    row["caption"]=deepcopy(base["caption"])
    row.update(picked(base,(*FRAME,"desktop","grade","lut","intro_zoom")))
    if row.get("source_views") and "view_frame" in base:
        row["view_frame"]=deepcopy(base["view_frame"])
    for i,shot in enumerate(clip.broll_of(p,c,include_hidden=True) if value.get("shots") else []):
        position=value["shots"][min(i,len(value["shots"])-1)]["position"]
        row.setdefault("broll_positions",{})[shot["key"]]=deepcopy(position)
    grades=row.setdefault("layer_grades",{})
    for key in STATIC_GRADES:
        use_look(grades,key,value["grade_layers"].get(key))
    if "title" in value and p["mode"]=="vertical":
        row.update(picked(value["title"],TITLE))
        row.setdefault("cover_created",short_covers.exists(row))
        row["cover"]=short_covers.copy_style(value["cover"],short_covers.for_clip(p,c))
    for group,families in value["layers"].items():
        for kind,entries in families.items():
            matches=[v for v in row.get(group,[]) if family(group,v)==kind]
            if group=="source_views":
                for paired in (False,True):
                    candidates=[e for e in entries if e["paired"]==paired]
                    if not candidates:continue
                    targets=[v for v in matches if layer_styles.paired(v,row[group])==paired]
                    for i,item in enumerate(targets):
                        layer_styles.apply_view_finish(item,candidates[min(i,len(candidates)-1)]["style"])
                continue
            for i,item in enumerate(matches):
                entry=entries[min(i,len(entries)-1)]
                style=entry["style"]
                if group=="footage":
                    copy_graphic_style(style,item)
                elif group=="motions":
                    placement=style.get("placement") or base.get("motion_placement_default")
                    if placement:
                        item["placement"]=dict(placement)
                elif group in ("screen_callouts","screen_zooms"):
                    batch_styles.copy_keys(style,item,LAYER_KEYS[group])
                elif group=="shared_fx":
                    item.update(picked(style,("strength","size")))
                use_look(grades,look_key(group,item),entry["grade"])


def apply_request(p,c,b):
    require_clip(p,c)
    bulk=b.get("all") is True
    name=None if bulk else b.get("name")
    if name:
        preset=catalog().get(name)
        if not preset or preset["revision"]!=b.get("revision"):
            raise ValueError("This saved style changed. Refresh styles and choose it again.")
        value=preset["value"]
    else:value=capture(p,c,b.get("crop_draft"))
    candidates=[n for n in p["resolved"] if n!=c] if bulk else [c]
    targets=[n for n in candidates if not (bulk and p["decisions"].get(n,{}).get("appearance_locked"))]
    if name and targets:transfer_assets(value,root(),p.dir)
    transfer=apply_style if bulk and not b.get("include_layout") else apply
    if transfer is apply_style and "cover" in value:
        cfg=short_covers.for_clip(p,c)
        value["cover"].update(picked(cfg,("fit_auto_icons","free_icon_placements")))
    for target in targets:transfer(p,target,value)
    return {"applied":len(targets),"locked":len(candidates)-len(targets)}


def protected_for_bulk(p,c,b):
    """Pin an inherited value before an existing tool changes that project default."""
    act=b["action"]
    if act in ("grade","localmusic") and not b.get("all"):return {}
    if act not in {"grade","localmusic","musicall","musicfolder","viewcopy","coverpaint",
                   "coverdefault","carddefault","framedefault","desktopdefault","captiondefault",
                   "lutdefault","motionplacementdefault","blurdefault","broll"}:return {}
    saved={}
    for name,decision in p["decisions"].items():
        if name==c or not decision.get("appearance_locked"):continue
        row=deepcopy(decision)
        if act=="coverdefault":row["cover"]=short_covers.for_clip(p,name)
        elif act=="captiondefault":row["caption"]=captions.style(p,name)
        elif act=="desktopdefault":row["desktop"]=screen_edit.style(p,name)
        elif act=="lutdefault":row["lut"]=clip.lut_raw(p,name) or {}
        elif act=="carddefault":row.update({k:clip.cdef(p,name,k,v) for k,v in TITLE.items()})
        elif act=="framedefault":row.update({k:clip.cdef(p,name,k,v,"frame_default") for k,v in FRAME.items()})
        elif act=="broll":row["broll_enabled"]=clip.broll_enabled(p,name)
        elif act=="musicfolder" and not row.get("local_music"):
            track=music.selected(p,name)
            if track:row["music_track"]=str(track.resolve())
            else:row["music_off"]=True
        saved[name]=row
    return saved


def capture_view_pair(p, name):
    """Archive both view tracks in kept-time coordinates, independent of the main appearance."""
    cuts = clip.eff_segs(p, name)
    desktop = screen_edit.style(p, name)
    tracks = {"camera": [], "screen": []}
    for view in p["decisions"].get(name, {}).get("source_views", []):
        ranges = relative_ranges(view, cuts)
        if not ranges:
            continue
        style = picked(view, LAYER_KEYS["source_views"])
        style["radius"], style["shadow"] = clip.source_views.style_of(view, desktop)
        style["grade"] = deepcopy(view.get("grade", clip.clip_grade(p, name)))
        tracks[view["kind"]].append({"style": style, "ranges": ranges})
    if not all(tracks.values()):
        raise ValueError("Place a Camera and a Screen on the kept footage before saving their style.")
    return {"tracks": tracks}


def apply_view_pair(p, name, preset):
    cuts = clip.eff_segs(p, name)
    if not cuts:
        raise ValueError("Choose a clip with kept footage.")
    row = p["decisions"].get(name, {})
    views = deepcopy(row.get("source_views", []))
    for kind in ("camera", "screen"):
        apply_view_styles(views, kind, preset["tracks"][kind], cuts)
    return views


# PT_LINKED_VIEWS_V1
