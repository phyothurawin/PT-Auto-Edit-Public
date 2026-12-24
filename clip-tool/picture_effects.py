"""Picture effects shared by Edit Tool and the Clip and Batch compositors."""
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

def visible_during(wins):
    # Compare in microseconds so a frame on a fractional-FPS end boundary is excluded.
    return "+".join(f"gte(round(t*1e6),{round(a*1e6)})*lt(round(t*1e6),{round(b*1e6)})" for a, b in wins)


FX_KINDS = {"vignette": "Vignette", "blur": "Edge blur", "chroma": "Edge color fringe", "distort": "Edge distortion"}


def edge_mask(W, H, size, cache):
    """A grey picture: black in the middle, white at the edges (size = how far in the white reaches). Made once, then reused."""
    f = cache / f"edge-{W}x{H}-{round(size * 100)}.png"
    if not f.exists():
        import numpy as np; from PIL import Image
        cache.mkdir(parents=True, exist_ok=True)
        y, x = np.mgrid[0:H, 0:W]; x = (x + .5) / W * 2 - 1; y = (y + .5) / H * 2 - 1
        t = np.clip((np.sqrt(x * x + y * y) / 1.41421 - (1 - size)) / max(1e-3, size), 0, 1); t = t * t * (3 - 2 * t)
        with NamedTemporaryFile(suffix=".png",dir=cache,delete=False) as tmp:temp=Path(tmp.name)
        try:
            Image.fromarray((t*255).astype("uint8")).save(temp)
            os.replace(temp,f)
        finally:temp.unlink(missing_ok=True)
    return f


def fx_filters(L, src, out, W, H, ins, n, cache):
    """Filter text turning picture [src] into [out] with one edge effect. Adds the edge mask as an extra input when needed (n = last input number)."""
    kind, s = L.get("kind"), min(1.0, max(0.0, float(L.get("strength", .6)))); size = min(1.0, max(.1, float(L.get("size", .6)))); o = out
    if kind == "vignette": return f"[{src}]vignette=angle={math.pi / 2 - s * (math.pi / 2 - math.pi / 10):.4f}[{o}]", n
    if kind == "distort": return f"[{src}]lenscorrection=k1={-.12 * s:.4f}:k2={-.25 * s:.4f}:i=bilinear[{o}]", n
    if kind == "chroma":
        k = .05 * s  # red is pulled outward twice as far as green, blue stays: coloured fringes that grow toward the edges
        return (f"[{src}]format=gbrp,extractplanes=r+g+b[{o}r][{o}g][{o}b];[{o}g]lenscorrection=k2={-k:.4f}:i=bilinear[{o}g2];[{o}r]lenscorrection=k2={-2 * k:.4f}:i=bilinear[{o}r2];"
                f"[{o}g2][{o}b][{o}r2]mergeplanes=0x001020:gbrp,format=yuv420p[{o}]"), n
    if kind == "blur":
        ins += ["-loop", "1", "-i", str(edge_mask(W, H, size, cache))]; n += 1
        return (f"[{src}]format=gbrp,split[{o}a][{o}b];[{o}b]gblur=sigma={max(1.0, s * .02 * H):.1f}:steps=2[{o}c];[{n}:v]format=gbrp[{o}m];"
                f"[{o}a][{o}c][{o}m]maskedmerge,format=yuv420p[{o}]"), n
    return f"[{src}]null[{o}]", n


TIMED_FX = {"flash": "Flash", "lensblur": "Lens blur", "burn": "Film burn", "shake": "Shake", "zoomin": "Smooth zoom in", "zoomout": "Smooth zoom out"}
FX_KINDS.update(TIMED_FX)
FX_LEN = {"flash": .4, "lensblur": 1.0, "burn": 1.2, "shake": 1.0, "zoomin": 2.0, "zoomout": 2.0}  # default length in seconds when added


def fx_timed(L, src, out, wins, W, H, fps):
    """Effects that play over a stretch of time (transitions, shake, zoom). Filter text turning [src] into [out].
    Times are exported seconds: the effect runs from A to B (the layer's first and last visible moment)."""
    kind, s = L.get("kind"), min(1.0, max(0.0, float(L.get("strength", .6))))
    A, B = wins[0][0], wins[-1][1]; D = max(.05, B - A); en = visible_during(wins); o = out
    pe = f"min(1,max(0,(t-{A:.3f})/{D:.3f}))"; ease = f"({pe}*{pe}*(3-2*{pe}))"
    mid = f"[{src}]split[{o}k][{o}s];[{o}s]trim=start={A:.3f}:end={B:.3f},setpts=PTS-STARTPTS+{A:.3f}/TB"
    back = f"[{o}k][{o}z]overlay=eof_action=pass:enable='{en}'[{o}]"

    def fade(tv, quick_in):  # opacity of the effect: eases out over the second half (slow at the end), optionally a quick fade in
        q = f"min(1,max(0,({tv}-{A:.3f})/{D:.3f}))"; x = f"min(1,max(0,({q}-.5)*2))"
        return f"{'min(1,2*' + q + ')*' if quick_in else ''}(1-{x})*(1-{x})"
    geq = lambda a: f"format=yuva444p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='255*{a}'"
    if kind == "flash":  # a white sheet that pops in fast and fades out slowly
        return (f"color=c=white:s={W}x{H}:r={fps:g}:d={D + .2:.3f},format=yuva420p,colorchannelmixer=aa={max(.05, s):.2f},fade=t=in:st=0:d={D * .15:.3f}:alpha=1,"
                f"fade=t=out:st={D * .15:.3f}:d={D * .85:.3f}:alpha=1,setpts=PTS+{A:.3f}/TB[{o}f];[{src}][{o}f]overlay=eof_action=pass:enable='{en}'[{o}]")
    if kind == "lensblur":  # blur builds to the middle of the layer, then clears
        return f"{mid},gblur=sigma={max(2.0, s * .03 * H):.1f}:steps=2,{geq(fade('T', True))}[{o}z];{back}"
    if kind == "burn":  # orange-yellow light leak, mixed in with 'screen' so black adds nothing
        return (f"gradients=s={max(2, W // 4)}x{max(2, H // 4)}:r={fps:g}:d={D + .2:.3f}:c0=0xff2200:c1=0xff9a1a:c2=0xffe38a:c3=0x1a0000:nb_colors=4:type=spiral:speed=.35:seed=7,scale={W}:{H}:flags=bilinear,"
                f"noise=alls=22:allf=t,format=yuv420p,fade=t=in:st=0:d={D * .35:.3f},fade=t=out:st={D * .4:.3f}:d={D * .6:.3f},colorlevels=rimax={.5 + .5 * s:.2f}:gimax={.5 + .5 * s:.2f}:bimax={.5 + .5 * s:.2f}[{o}b];"
                f"[{src}]split[{o}k][{o}s];[{o}s]trim=start={A:.3f}:end={B:.3f},setpts=PTS-STARTPTS[{o}w];[{o}b][{o}w]blend=all_mode=screen:shortest=1,setpts=PTS+{A:.3f}/TB[{o}z];{back}")
    if kind == "shake":  # the picture is a little bigger and jitters around inside the frame
        am = .03 * max(.05, s); k = 1 + 2 * am * 2.0; sw, sh = int(W * k) // 2 * 2, int(H * k) // 2 * 2
        dx = f"{am * W:.1f}*(sin(47*t)+.6*sin(91*t+1))"; dy = f"{am * W:.1f}*(cos(53*t)+.5*sin(83*t+2))"
        return f"{mid},scale={sw}:{sh},crop={W}:{H}:x='(iw-ow)/2+{dx}':y='(ih-oh)/2+{dy}',{geq(fade('T', False))}[{o}z];{back}"
    if kind in ("zoomin", "zoomout"):
        m = .35 * max(.05, s); z = f"(1+{m:.3f}*{ease})" if kind == "zoomin" else f"(1+{m:.3f}*(1-{ease}))"
        # scale() only takes whole pixels, so the zoom used to move in 2 px steps that stall and jump (the shaking).
        # Work at 2x in 4:4:4 (steps become 0.5 px, chroma doesn't snap) and shrink back.
        # crop's own (iw-ow)/2 uses the size the picture had at the first frame, not the current one, so the view drifted off centre and
        # back (the zig-zag). Give crop the centre offsets from the same size formula the scale uses.
        zw, zh = f"trunc({2 * W}*{z})", f"trunc({2 * H}*{z})"
        return (f"{mid},format=yuv444p,scale=w='{zw}':h='{zh}':eval=frame:flags=bicubic,"
                f"crop={2 * W}:{2 * H}:x='({zw}-{2 * W})/2':y='({zh}-{2 * H})/2',scale={W}:{H}:flags=bicubic,format=yuv420p[{o}z];{back}")
    return f"[{src}]null[{o}]"



def presets(directory):
    import json
    folder=directory/"shared-effects"
    return {row["name"]:row for path in sorted(folder.glob("*.json"))
            if isinstance(row:=json.loads(path.read_text(encoding="utf8")),dict)}


def save_effect(directory,body):
    import hashlib,json
    name=str(body["name"]).strip()[:80]
    kind=body["kind"]
    if not name or kind not in FX_KINDS:raise ValueError("Choose a named picture effect.")
    row={"name":name,"kind":kind}
    for key,lo,hi in (("strength",0,1),("duration",.04,86400),("size",.1,1)):
        value=float(body[key])
        if not math.isfinite(value) or not lo<=value<=hi:raise ValueError("Invalid effect "+key)
        row[key]=value
    path=directory/"shared-effects"/(hashlib.sha256(name.encode()).hexdigest()+".json")
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as tmp:
        json.dump(row,tmp);temp=Path(tmp.name)
    try:os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)
    return row


def compose(graph,label,inputs,items,cuts,size,fps,cache):
    from screen_edit import timed_regions
    for i,item in enumerate(timed_regions(items,cuts)):
        tag="sharedfx"+str(i)
        wins=[(item["start"],item["end"])]
        if item["kind"] in TIMED_FX:
            graph+=";"+fx_timed(item,label,tag,wins,*size,fps)
        else:
            name=tag+"fx"
            chain,_=fx_filters(item,tag+"src",name,*size,inputs,inputs.count("-i")-1,cache)
            graph+=f";[{label}]split[{tag}base][{tag}src];"+chain+f";[{tag}base][{name}]overlay=enable='{visible_during(wins)}':eof_action=pass[{tag}]"
        label=tag
    return graph,label
