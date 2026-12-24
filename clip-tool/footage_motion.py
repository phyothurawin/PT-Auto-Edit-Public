"""Composite an animated insert inside its Screen crop or onto the finished canvas."""
import math
import source_views
import screen_edit

EFFECTS=("none","fade","blur","zoom-in","zoom-out")

def media_input(inputs, file, media_length, offset, span, prefix):
    """Seek into the first pass, then loop from frame zero using at most one extra input."""
    idx = inputs.count("-i")
    def add(options, length):
        decoder = ["-c:v", "libvpx-vp9"] if str(file).endswith(".pt-alpha.webm") else []
        inputs.extend([*options, *decoder, "-t", f"{length:.8f}", "-i", file])
    if media_length is None:
        add(["-loop", "1", "-framerate", "30"],span)
        return "", f"{idx}:v"
    start = offset % media_length
    remaining = media_length-start
    if span <= remaining+.000001:
        add(["-an", "-ss", f"{start:.8f}"],span)
        return "", f"{idx}:v"
    if start < .000001:
        add(["-stream_loop", "-1", "-an"],span)
        return "", f"{idx}:v"
    # Combining a nonzero input seek and -stream_loop can restart at the seek's GOP.
    add(["-an", "-ss", f"{start:.8f}"],remaining)
    add(["-stream_loop", "-1", "-an"],span-remaining)
    tag = f"{prefix}_cycle{idx}"
    graph = (f";[{idx}:v]setpts=PTS-STARTPTS[{tag}head];[{idx+1}:v]setpts=PTS-STARTPTS[{tag}tail]"
             f";[{tag}head][{tag}tail]concat=n=2:v=1:a=0[{tag}]")
    return graph, tag


def timing(row):
    length=row["end"]-row["start"]
    entrance=row.get("entrance","none");exit_=row.get("exit","none")
    a=row.get("inSeconds",.35) if entrance!="none" else 0
    b=row.get("outSeconds",.35) if exit_!="none" else 0
    k=min(1,length/(a+b)) if a+b else 1
    return entrance,exit_,a*k,b*k,length

def phases(time,settings):
    entrance,exit_,a,b,length=settings
    first=f"clip(1-({time})/{a:.8f},0,1)" if a else "0"
    last=f"clip((({time})-{length-b:.8f})/{b:.8f},0,1)" if b else "0"
    def ease(v):return f"((1-cos(PI*({v})))/2)"
    fz={"zoom-in":-.18,"zoom-out":.18}.get(entrance,0)
    lz={"zoom-in":.18,"zoom-out":-.18}.get(exit_,0)
    zoom="1"+(f"+({fz}*{ease(first)})" if fz else "")+(f"+({lz}*{ease(last)})" if lz else "")
    blur=(first if entrance=="blur" else "0")+"+"+(last if exit_=="blur" else "0")
    return zoom,blur

def composite(src,row,size,inputs,prefix,spans,cache):
    w,h=size;sw,sh=row["width"],row["height"]
    screen=row["target"]=="screen"
    cfg=row.get("desktop")
    styled=bool(cfg and cfg.get("mode")!="off")
    original=(sw,sh)
    if styled:
        if screen:
            sw,sh=size
        else:
            factor=min(1,max(size)/max(sw,sh))
            sw,sh=(max(2,2*round(n*factor/2)) for n in original)
    x,y=(row.get("screenX",.5)*w,row.get("screenY",.5)*h) if screen else (row["x"]*w,row["y"]*h)
    base=max(w/sw,h/sh)*row.get("screenScale",1) if screen else min(w/sw,h/sh)*row["scale"]
    kx,ky=base*row.get("stretchX",1),base*row.get("stretchY",1)
    settings=timing(row);entrance,exit_,a,b,length=settings
    # Decode just the part of the insert that can intersect the screen during either transition.
    bounds=(.82,1.18) if "zoom" in entrance+exit_ else (1,)
    left=max(0,math.floor(min(sw/2-x/(kx*z) for z in bounds)))
    top=max(0,math.floor(min(sh/2-y/(ky*z) for z in bounds)))
    right=min(sw,math.ceil(max(sw/2+(w-x)/(kx*z) for z in bounds)))
    bottom=min(sh,math.ceil(max(sh/2+(h-y)/(ky*z) for z in bounds)))
    if right<=left or bottom<=top:return "",src
    graph=""
    for at,span,offset in spans:
        elapsed=offset-row["offset"]
        idx=inputs.count("-i");t=f"{prefix}_{idx}"
        extra,media=media_input(inputs,row["file"],row["duration"],offset,span,prefix)
        graph+=extra
        if styled:
            card,media=screen_edit.media_background(media,cfg,original,(sw,sh),inputs,cache.parent.parent/"backgrounds")
            graph+=card
        graph+=f";[{media}]crop={right-left}:{bottom-top}:{left}:{top}:exact=1,setsar=1,format=rgba,setpts=PTS-STARTPTS"
        if not screen and row.get("radius",0)>0:
            mask=source_views.picture_asset(cache,(right-left,bottom-top),(-left,-top,sw,sh),row["radius"],0,False)
            mi=inputs.count("-i");inputs.extend(["-i",str(mask)])
            graph+=(f",split[{t}rgb][{t}alpha];[{t}alpha]alphaextract[{t}a];"
                    f"[{mi}:v]format=gray[{t}mask];[{t}a][{t}mask]blend=all_mode=multiply[{t}rounded];"
                    f"[{t}rgb][{t}rounded]alphamerge")
        if "blur" in (entrance,exit_):
            # Blend a sharp and a blurred copy only during an active blur transition.
            _,amount=phases(f"T+{elapsed:.8f}",settings)
            gate="+".join(([f"lt(t+{elapsed:.8f},{a:.8f})"] if entrance=="blur" and a else [])+
                          ([f"gt(t+{elapsed:.8f},{length-b:.8f})"] if exit_=="blur" and b else [])) or "0"
            sigma=min(80,max(.4,min(w,h)*.022/base))
            graph+=(f",split[{t}sharp][{t}soft];[{t}soft]gblur=sigma={sigma:.4f}:enable='{gate}'[{t}blur];"
                    f"[{t}sharp][{t}blur]blend=all_expr='A+(B-A)*({amount})':enable='{gate}'")
        if a or b:
            graph+=f",setpts=PTS+{elapsed:.8f}/TB"
            if a:graph+=f",fade=t=in:st=0:d={a:.8f}:alpha=1"
            if b:graph+=f",fade=t=out:st={length-b:.8f}:d={b:.8f}:alpha=1"
            graph+=f",setpts=PTS-{elapsed:.8f}/TB"
        z,_=phases(f"t+{elapsed:.8f}",settings)
        rw,rh=(right-left)*kx,(bottom-top)*ky
        graph+=(f",scale=w='max(2,2*round({rw:.7f}*({z})/2))':h='max(2,2*round({rh:.7f}*({z})/2))'"
                f":eval=frame:flags=bicubic,setsar=1,setpts=PTS-STARTPTS+{at:.8f}/TB[{t}insert]")
        # overlay_w/overlay_h reflect the actual rounded dimensions of each scaled frame.
        posx=f"{x:.7f}+overlay_w*{(left-sw/2)/(right-left):.9f}"
        posy=f"{y:.7f}+overlay_h*{(top-sh/2)/(bottom-top):.9f}"
        graph+=f";[{src}][{t}insert]overlay=x='{posx}':y='{posy}':eval=frame:enable='gte(t,{at:.8f})*lt(t,{at+span:.8f})'[{t}out]"
        src=t+"out"
    return graph,src
