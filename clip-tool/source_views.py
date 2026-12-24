"""Source-locked camera and screen crops on a shared recording clock."""
import hashlib
import json
import math
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageFilter

import grading
from screen_edit import number, settings as desktop_settings


def compact_views(rows, cuts, kind):
    """Repair old per-cut copies only if they tile the clip with the same look."""
    parts = sorted((a,b) for a,b in cuts if b>a)
    pieces = sorted((v for v in rows if v["kind"]==kind), key=lambda v:v["start"])
    if not parts or len(pieces)<2:
        return
    # Interior follow flags are set to False by an explicit Split command.
    if any(v.get("follow_start") is False or v.get("follow_end") is False for v in pieces):
        return
    def appearance(v):
        return {k:x for k,x in v.items() if k not in ("id","start","end","follow_start","follow_end")}
    expected = appearance(pieces[0])
    if any(appearance(v)!=expected for v in pieces[1:]):
        return
    eps = 1e-6
    if abs(pieces[0]["start"]-parts[0][0])>eps or abs(pieces[-1]["end"]-max(b for _,b in parts))>eps:
        return
    # Never flatten stacked views or erase an intentional break in kept footage.
    for left,right in zip(pieces,pieces[1:]):
        a,b=left["end"],right["start"]
        if b<a-eps or any(min(b,end)-max(a,start)>eps for start,end in parts):
            return
    first=pieces[0]
    first.update(start=parts[0][0],end=pieces[-1]["end"],follow_start=True,follow_end=True)
    rows[:]=[v for v in rows if v["kind"]!=kind or v is first]


def fit_views(rows, chosen, cuts):
    """Explicitly replace a clip's custom pieces with the chosen layout."""
    kinds={v["kind"] for v in rows}
    if not cuts or not kinds or set(chosen)!=kinds:
        raise ValueError("Choose the current layout again.")
    result=[]
    for row in rows:
        if row["id"]==chosen[row["kind"]]:
            result.append(dict(row,start=min(a for a,b in cuts),end=max(b for a,b in cuts),
                               follow_start=True,follow_end=True))
    if len(result)!=len(kinds):
        raise ValueError("That layout has changed. Choose it again.")
    return result


def edit(existing, action, data, duration):
    """Validate one edit before the caller takes an undo snapshot."""
    items = [dict(row) for row in existing]
    uid = data.get("id")
    if not isinstance(uid, str) or not re.fullmatch(r"[\w-]{1,64}", uid):
        raise ValueError("Invalid view ID.")
    old = next((v for v in items if v["id"] == uid), None)
    if action=="viewsplit" and data.get("linked_id"):
        peer=next((v for v in items if v["id"]==data["linked_id"]),None)
        if not old or not peer or peer["kind"]==old["kind"] or any(abs(peer[k]-old[k])>=1e-6 for k in ("start","end")):
            raise ValueError("The layout changed. Select it again.")
        first=edit(items,action,dict(id=uid,at=data["at"],new_id=data["new_id"]),duration)
        return edit(first,action,dict(id=peer["id"],at=data["at"],new_id=data["linked_new_id"]),duration)
    if action == "viewremove":
        if old is None:
            raise ValueError("This view has already been removed.")
        return [v for v in items if v["id"] != uid]
    if action == "viewsplit":
        if old is None:
            raise ValueError("Select a view to split.")
        at = number(data["at"], old["start"], old["end"])
        if min(at - old["start"], old["end"] - at) < .04 - 1e-8:
            raise ValueError("Move the playhead farther inside the view.")
        new_id = data["new_id"]
        if not isinstance(new_id, str) or not re.fullmatch(r"[\w-]{1,64}", new_id) or any(v["id"] == new_id for v in items):
            raise ValueError("Invalid new view ID.")
        items.insert(items.index(old)+1, {**old, "id": new_id, "start": at, "follow_start": False})
        old["follow_end"] = False
        old["end"] = at
        return items
    kind = data["kind"]
    if kind not in ("screen", "camera") or (old and old["kind"] != kind):
        raise ValueError("Choose Camera or Screen.")
    crop = {k: number(data["crop"][k], 0, 1) for k in ("x", "y", "w", "h")}
    if min(crop["w"], crop["h"]) < .005 or crop["x"] + crop["w"] > 1.00001 or crop["y"] + crop["h"] > 1.00001:
        raise ValueError("Draw the crop inside the source picture.")
    start, end = (number(data[k], 0, duration) for k in ("start", "end"))
    if round(end - start, 4) < .04:
        raise ValueError("A view needs at least 0.04 seconds.")
    # Array order is the layer order within each kind. Editing a lower piece
    # must never bring it in front of another overlapping piece.
    row=dict(id=uid, kind=kind, crop=crop, start=start, end=end,
             x=number(data["x"], -100, 100), y=number(data["y"], -100, 100),
             scale=number(data["scale"], .001, 100), hidden=data.get("hidden") is True)
    for key in ("stretchX","stretchY"):
        if key in data or (old and key in old):
            row[key]=number(data.get(key,(old or {}).get(key,1)),.25,3)
    for edge in ("start","end"):
        key = "follow_"+edge
        if old and key in old and old[edge] == row[edge]:
            row[key] = old[key]
    # Older projects inherit the desktop window style on Screen. Camera starts square.
    for key, limit in (("radius", 50), ("shadow", 100)):
        if key in data or (old and key in old):
            row[key] = number(data[key] if key in data else old[key], 0, limit)
    for key in ("grade","desktop"):
        if key in data or old and key in old:
            raw = data[key] if key in data else old[key]
            row[key] = grading.clean(raw) if key=="grade" else desktop_settings(raw)
    if old is None:
        items.append(row)
    else:
        items[items.index(old)]=row
        if data.get("linked_id"):
            peer=next((v for v in items if v["id"]==data["linked_id"] and v["kind"]!=kind),None)
            if not peer or any(abs(peer[k]-old[k])>=1e-6 for k in ("start","end")):
                raise ValueError("The other view has changed. Select the layout again.")
            for edge in ("start","end"):
                if old[edge]!=row[edge]:
                    peer[edge]=row[edge]
                    peer.pop("follow_"+edge,None)
    return items


def follow_edges(rows, cuts):
    """Keep only the outside edge linked. Saved splits and deliberate gaps survive trims."""
    if not cuts:
        return
    first, last = min(a for a,b in cuts), max(b for a,b in cuts)
    for kind in ("camera","screen"):
        pieces = sorted((v for v in rows if v["kind"] == kind), key=lambda v:v["start"])
        if not pieces:
            continue
        outside_start=pieces[0]["start"]
        outside_end=max(v["end"] for v in pieces)
        for v in pieces:
            if v["start"]==outside_start and v.setdefault("follow_start",v["start"]<=first+.005):
                if first<=v["end"]-.04:
                    v["start"]=first
            if v["end"]==outside_end and v.setdefault("follow_end",v["end"]>=last-.005):
                if last>=v["start"]+.04:
                    v["end"]=last


def follow_segment(rows, old, new):
    """Follow a trim when a piece ends at a kept segment boundary inside the clip."""
    if old is None or new is None:
        return
    for kind in ("camera","screen"):
        pieces = sorted((v for v in rows if v["kind"] == kind), key=lambda v:v["start"])
        for i, row in enumerate(pieces):
            previous = pieces[i-1]["end"] if i else -math.inf
            following = pieces[i+1]["start"] if i+1<len(pieces) else math.inf
            if old[0] != new[0] and abs(row["start"]-old[0]) < .005 and previous < old[0]-.005:
                start = max(new[0], previous)
                if start <= row["end"]-.04:
                    row["start"] = start
            if old[1] != new[1] and abs(row["end"]-old[1]) < .005 and following > old[1]+.005:
                end = min(new[1], following)
                if end >= row["start"]+.04:
                    row["end"] = end


def placement(view, source, output):
    sw, sh = source
    ow, oh = output
    crop = view["crop"]
    sx, sy = (min(size - 2, round(crop[k] * size)) for k, size in (("x", sw), ("y", sh)))
    cw, ch = (max(2, min(size - start, round(crop[k] * size))) for k, size, start in (("w", sw, sx), ("h", sh, sy)))
    scale = min(ow / cw, oh / ch) * view["scale"]
    w,h=cw*scale*view.get("stretchX",1),ch*scale*view.get("stretchY",1)
    return (sx,sy,cw,ch),(view["x"]*ow-w/2,view["y"]*oh-h/2,w,h)


def visible_geometry(view, source, output):
    """Crop to visible source pixels before scaling, including for large off-canvas views."""
    ow, oh = output
    (sx, sy, cw, ch), (left, top, width, height) = placement(view, source, output)
    kx,ky = width/cw,height/ch
    if left >= ow or top >= oh or left + width <= 0 or top + height <= 0:
        return None
    x, y = max(0, math.floor(-left / kx)), max(0, math.floor(-top / ky))
    right, bottom = min(cw, math.ceil((ow-left)/kx)), min(ch, math.ceil((oh-top)/ky))
    width, height = max(1, right-x), max(1, bottom-y)
    return (sx+x, sy+y, width, height, max(2, 2*round(width*kx/2)),
            max(2, 2*round(height*ky/2)), round(left+x*kx), round(top+y*ky))


def style_of(view, desktop):
    inherit = desktop if desktop and desktop["mode"] != "off" and view["kind"] == "screen" else {}
    return tuple(view.get(k, inherit.get(k, 0)) for k in ("radius", "shadow"))


def style_mask(output, rect, radius, strength, shadow):
    """Rasterize in canvas coordinates so offscreen edges retain their actual curvature."""
    import numpy as np
    ow, oh = output
    x, y, w, h = rect
    radius = min(w, h) * radius / 100
    sigma = min(min(ow, oh)*.03, min(w, h)*.055)
    pad = math.ceil(4*sigma)+2 if shadow else 0
    shift = sigma*.7 if shadow else 0
    xx = np.arange(-pad, ow+pad, dtype=np.float32) + .5
    yy = np.arange(-pad, oh+pad, dtype=np.float32)[:, None] + .5
    dx = np.abs(xx-x-w/2) - (w/2-radius)
    dy = np.abs(yy-y-h/2-shift) - (h/2-radius)
    dist = np.hypot(np.maximum(dx,0),np.maximum(dy,0)) + np.minimum(np.maximum(dx,dy),0) - radius
    mask = Image.fromarray(np.uint8(np.clip(.5-dist,0,1) * 255))
    if shadow:
        mask = mask.filter(ImageFilter.GaussianBlur(sigma)).crop((pad,pad,pad+ow,pad+oh))
        rgba = Image.new("RGBA",output)
        rgba.putalpha(mask.point(lambda a: round(a*strength/100)))
        return rgba
    return mask


def picture_asset(directory, output, rect, radius, strength, shadow):
    directory.mkdir(parents=True, exist_ok=True)
    token = hashlib.sha256(json.dumps([1,output,rect,radius,strength,shadow]).encode()).hexdigest()
    path = directory/(token+".png")
    if not path.exists():
        with NamedTemporaryFile(dir=directory,suffix=".png",delete=False) as temp:
            tmp = Path(temp.name)
        try:
            style_mask(output,rect,radius,strength,shadow).save(tmp)
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def uncovered_ranges(views, segments):
    """Return gaps in the union of visible Screen and Camera ranges, on the output clock."""
    active = sorted((v["start"], v["end"]) for v in views if not v.get("hidden"))
    gaps = []
    clock = 0
    for start, end in segments:
        cursor = start
        for left, right in active:
            if right <= cursor:
                continue
            if left >= end:
                break
            if left > cursor:
                gaps.append((clock + cursor-start, clock + left-start))
            cursor = max(cursor, right)
        if cursor < end:
            gaps.append((clock + cursor-start, clock + end-start))
        clock += end-start
    merged = []
    for start,end in gaps:
        if merged and abs(merged[-1][1]-start)<.000001:
            merged[-1] = (merged[-1][0],end)
        else:
            merged.append((start,end))
    return merged


def time_windows(ranges):
    return "+".join(f"gte(t,{a:.6f})*lt(t,{b:.6f})" for a,b in ranges)


def overlapping_tracks(views):
    """Find visible pieces whose source intervals overlap within their own track."""
    overlapping = set()
    last_end = {}
    for v in sorted((v for v in views if not v.get("hidden")),key=lambda v:v["start"]):
        kind=v["kind"]
        if v["start"]<last_end.get(kind,-1):
            overlapping.add(kind)
        last_end[kind]=max(v["end"],last_end.get(kind,-1))
    return overlapping


def graph(src, views, segments, source, output, *, base=None, prefix="view", blank=False,
          transparent=False, desktop=None, add_asset=None, view_filter=None, add_background=None, screen_insert=None,
          gaps=(), gap_grade=""):
    """Paint views over an existing composition, or create a timed screen canvas."""
    if not views and not blank and base is None:
        return "", src
    overlapping = overlapping_tracks(views)
    windows_by_placement = {}
    ow, oh = output
    for index,v in enumerate(sorted(views, key=lambda item: item["kind"] == "camera")):
        if v.get("hidden"):
            continue
        geom = visible_geometry(v, source, output)
        crop, rect = placement(v, source, output)
        desktop_key = json.dumps(v["desktop"], sort_keys=True) if v.get("desktop",{}).get("mode","off") != "off" else ""
        radius, shadow = style_of(v, desktop)
        if geom is None:
            margin = min(ow,oh)*.15 if shadow else 0
            x,y,w,h=rect
            if not margin or x>ow+margin or y>oh+margin or x+w < -margin or y+h < -margin:
                continue
        offset, windows = 0, []
        for a, b in segments:
            s, e = max(v["start"], a), min(v["end"], b)
            if s < e:
                left=max(offset+s-a,v.get("_cover_after",0))
                right=min(offset+e-a,v.get("_cover_before",math.inf))
                if left<right: windows.append(f"gte(t,{left:.6f})*lt(t,{right:.6f})")
            offset += b-a
        if windows:
            placement_key=(geom,rect,radius,shadow,view_filter(v) if view_filter else "",desktop_key,crop)
            # A repeated crop may straddle another layer in the stack.
            group=(v["kind"],index if v["kind"] in overlapping else None,placement_key)
            windows_by_placement.setdefault(group, []).extend(windows)
    layers = [(key,windows) for (_,_,key),windows in windows_by_placement.items()]
    filters = []
    source_labels = [f"{prefix}_src{i}" for i,((geom,*_),_) in enumerate(layers) if geom]
    clock = prefix+"_clock"
    if base is None:
        source_labels.insert(0,clock)
    if len(source_labels)>1:
        filters.append(f"[{src}]split={len(source_labels)}"+"".join(f"[{label}]" for label in source_labels))
    elif source_labels:
        filters.append(f"[{src}]null[{source_labels[0]}]")
    else:
        filters.append(f"[{src}]nullsink")
    if base is None:
        fill = "format=rgba,colorchannelmixer=aa=0" if transparent else "drawbox=c=black:t=fill"
        base = prefix+"_base"
        if gaps:
            total = sum(b-a for a,b in segments)
            always = abs(sum(b-a for a,b in gaps)-total) < .000001
            factor = min(ow/source[0], oh/source[1])
            w,h = [max(2,2*round(dim*factor/2)) for dim in source]
            chain = []
            if gap_grade:
                chain.append(gap_grade)
            if (w,h) != tuple(source):
                chain.append(f"scale={w}:{h}")
            if transparent:
                chain.append("format=rgba")
            if (w,h) != (ow,oh):
                color = "black@0" if transparent else "black"
                chain.append(f"pad={ow}:{oh}:(ow-iw)/2:(oh-ih)/2:color={color}")
            chain.append("setsar=1")
            if always:
                filters.append(f"[{clock}]"+",".join(chain)+f"[{base}]")
            else:
                # Switch frame references at boundaries; painting an HD black rectangle every
                # frame is expensive. Both inputs keep the source PTS, including VFR footage.
                switch = "streamselect@"+prefix+"_switch"
                changes = []
                for start,end in gaps:
                    if start > 0:
                        changes.append(f"{start:.6f} {switch} map 1")
                    if end < total-.000001:
                        changes.append(f"{end:.6f} {switch} map 0")
                commands = ";".join(changes)
                start_map = int(gaps[0][0] < .000001)
                filters.append(f"[{clock}]"+",".join(chain)+f",split[{prefix}_blankclock][{prefix}_fit]")
                color = "black@0,format=rgba" if transparent else "black"
                filters.append(f"color=s={ow}x{oh}:d=0.04:r=25:c={color}[{prefix}_pixel]")
                filters.append(f"[{prefix}_blankclock][{prefix}_pixel]freezeframes=first=0:last=2147483647:replace=0,"
                               f"sendcmd=c='{commands}'[{prefix}_blank]")
                filters.append(f"[{prefix}_blank][{prefix}_fit]{switch}=inputs=2:map={start_map}[{base}]")
        else:
            filters.append(f"[{clock}]scale=2:2,{fill},scale={ow}:{oh},setsar=1[{base}]")
    fmt = ":format=auto" if transparent else ""
    for i,((geom,rect,radius,shadow,grade,desktop_key,crop),windows) in enumerate(layers):
        active = "+".join(windows)
        if shadow:
            idx=add_asset(rect,radius,shadow,True)
            label=f"{prefix}_shade{i}"
            filters.append(f"[{base}][{idx}:v]overlay=0:0{fmt}:enable='{active}'[{label}]")
            base=label
        if geom is None:
            continue
        sx,sy,cw,ch,dw,dh,x,y=geom
        # A source view only contributes pixels within its timeline windows.
        # Skip the expensive per-frame LUT on inactive crops.
        if grade.startswith("lut3d=file=") and grade.endswith(":interp=trilinear"):
            grade += f":enable='{active}'"
        source_label = f"{prefix}_src{i}"
        if screen_insert:
            cx,cy,fullw,fullh = crop
            styled = ","+grade if grade else ""
            label = f"{prefix}_insertbase{i}"
            filters.append(f"[{source_label}]crop={fullw}:{fullh}:{cx}:{cy}:exact=1{styled}[{label}]")
            extra,source_label = screen_insert(label,(fullw,fullh))
            if extra:
                filters.append(extra.lstrip(";"))
            sx,sy = sx-cx,sy-cy
            crop = (0,0,fullw,fullh)
            grade = ""
        if desktop_key:
            cfg = desktop_settings(json.loads(desktop_key))
            cx,cy,fullw,fullh = crop
            iw,ih = (max(2,round(v*(1-2*cfg["padding"]/100))) for v in (fullw,fullh))
            idx = add_background(cfg,(fullw,fullh))
            styled = (grade + ",") if grade else ""
            filters.append(f"[{source_label}]crop={fullw}:{fullh}:{cx}:{cy}:exact=1,{styled}scale={iw}:{ih},format=rgba,pad={fullw}:{fullh}:(ow-iw)/2:(oh-ih)/2:color=black@0,split[{prefix}_pad{i}][{prefix}_clock{i}]")
            filters.append(f"[{prefix}_clock{i}][{idx}:v]overlay=0:0[{prefix}_bg{i}]")
            source_label = f"{prefix}_card{i}"
            filters.append(f"[{prefix}_bg{i}][{prefix}_pad{i}]overlay=0:0[{source_label}]")
            sx,sy=sx-cx,sy-cy
        filters_for_view = [f"crop={cw}:{ch}:{sx}:{sy}:exact=1"]
        if grade and not desktop_key: filters_for_view.append(grade)
        # At extreme magnification even a single source pixel can exceed the output.
        # Resample only the visible portion, keeping intermediate frames canvas-sized.
        oversize = max(dw / ow, dh / oh)
        if oversize > 2:
            mw, mh = max(2, 2*round(dw/oversize/2)), max(2, 2*round(dh/oversize/2))
            left, top = max(0, math.floor(-x*mw/dw)), max(0, math.floor(-y*mh/dh))
            right = min(mw, math.ceil((ow-x)*mw/dw))
            bottom = min(mh, math.ceil((oh-y)*mh/dh))
            wc, hc = max(1, right-left), max(1, bottom-top)
            filters_for_view.extend([f"scale={mw}:{mh}:flags=lanczos", f"crop={wc}:{hc}:{left}:{top}:exact=1"])
            x, y = round(x+left*dw/mw), round(y+top*dh/mh)
            dw, dh = max(2, 2*round(wc*dw/mw/2)), max(2, 2*round(hc*dh/mh/2))
        filters_for_view.extend([f"scale={dw}:{dh}:flags=lanczos", "setsar=1"])
        # Mask only the visible picture; its radius still comes from the full view.
        if radius:
            left,top=max(0,x),max(0,y)
            width,height=min(ow,x+dw)-left,min(oh,y+dh)-top
            if width<=0 or height<=0:
                filters.append(f"[{source_label}]nullsink")
                continue
            filters_for_view.append(f"crop={width}:{height}:{left-x}:{top-y}:exact=1")
            x,y=left,top
        img=f"{prefix}_img{i}"
        filters.append(f"[{source_label}]" + ",".join(filters_for_view) + f"[{img}]")
        if radius:
            idx=add_asset(rect,radius,0,False)
            filters.append(f"[{idx}:v]format=gray,crop={width}:{height}:{x}:{y}:exact=1[{prefix}_mask{i}]")
            filters.append(f"[{img}][{prefix}_mask{i}]alphamerge[{prefix}_round{i}]")
            img=f"{prefix}_round{i}"
        label=f"{prefix}_mix{i}"
        filters.append(f"[{base}][{img}]overlay={x}:{y}{fmt}:eof_action=pass:enable='{active}'[{label}]")
        base=label
    return ";" + ";".join(filters), base


# PT_LINKED_VIEWS_V1
