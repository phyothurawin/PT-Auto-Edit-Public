"""Edit Tool endpoint for the installed PT stdio bridge. No paths accepted from agents."""
from copy import deepcopy
import math
from pathlib import Path
import secrets
import time
import pt_mcp
from pt_shared.mcp_timeline import revision, require, check, slot, number, interval, pieces, extras, source_check

ACTIVE={}
HISTORY={}


def http(h,b,ed):
    host=h.headers.get("Host","")
    browser=h.path=="/api/ed/mcp-window"
    origin=h.headers.get("Origin")
    local=host in {f"{x}:{h.server.server_port}" for x in ("localhost","127.0.0.1")}
    if not local or h.headers.get_content_type()!="application/json" or int(h.headers["Content-Length"])>131072:
        return h.send(403,{"error":"Local MCP only."})
    if browser:
        if origin!="http://"+host:return h.send(403,{"error":"Invalid origin."})
    elif origin or not secrets.compare_digest(h.headers.get("Authorization",""),"Bearer "+pt_mcp.local_key()):
        return h.send(403,{"error":"Connect using the installed MCP bridge."})
    with ed.storyboard_web.sb.LOCK:
        if browser:
            d=ed.check(b["proj"])
            pt_mcp.local_key(create=True)
            if b.get("focus") or not ACTIVE or ACTIVE["d"]==d or time.monotonic()-ACTIVE["seen"]>15:
                ACTIVE.update(d=d,seen=time.monotonic(),dirty=b.get("dirty"))
            result={"revision":ed.load(d).get("storyRevision",0),"remote":d in HISTORY}
        else:
            if not ACTIVE or time.monotonic()-ACTIVE["seen"]>15:raise ValueError("Open a video in Edit Tool.")
            d=ed.check(str(ACTIVE["d"]))
            args=b["args"]
            opts=args.get("options",{})
            if b["name"]=="timeline" and opts.get("action") in ("pauses","frame"):
                require(args["project"]=="ed-"+revision(str(d)))
                p=ed.load(d)
                result=None
            else:result=call(ed,d,b["name"],args)
    if result is None:
        rows=[(i,*v) for i,v in enumerate(p["segs"])]
        result=dict(revision=revision(p),**source_check(p,opts,rows,lambda:ed.words(d),
                    lambda:ed.find_silences(p["source"],-42,1.35)))
    return h.send(200,result)


def change(p,o):
    act=o["action"]
    if act in ("trim","cut"):
        p["segs"]=pieces([(i,*v) for i,v in enumerate(p["segs"])],o)
    elif act=="audio":
        require("gain" in o or "level" in o)
        audio=p.setdefault("audio",{})
        if "gain" in o:
            gain=number(o["gain"],0,5)
            p["mute_video"]=gain==0
            if gain:audio["gain"]=round(20*math.log10(gain),2)
        if "level" in o:
            require(type(o["level"]) is bool)
            audio["level_speech"]=o["level"]
    elif act=="color":
        for k,lo,hi in (("bright",-.5,.5),("contrast",.5,2),("sat",0,2),("warm",-1,1)):
            if k in o:p["color"][k]=number(o[k],lo,hi)
    elif act=="effect":
        require(o["kind"] in ("vignette","blur","chroma","distort"))
        p["layers"].append(dict(type="fx",kind=o["kind"],strength=number(o["strength"],0,1),size=.6,
                                **interval(o,p["duration"])))
    elif act=="layer":
        layer=slot(o["index"],p["layers"])
        if "off" in o:
            require(type(o["off"]) is bool and layer["type"]=="fx")
            layer["off"]=o["off"]
        if "t0" in o or "t1" in o:layer.update(interval(o,p["duration"]))
    else:raise ValueError("Unknown Edit Tool action.")


def call(ed,d,name,args):
    key="ed-"+revision(str(d))
    p=ed.load(d)
    stamp=revision(p)
    status=ed.status(d)
    base=dict(project=key,tool="Edit",recording=Path(p["source"]).name,revision=stamp,
              jobs=status["jobs"],words_ready=status["words"],output=status["out"])
    if name=="edit_project":return base
    require(name=="timeline" and args["project"]==key)
    o=args["options"]
    action=o.get("action","inspect")
    if action!="inspect":
        check(o,stamp)
        if ACTIVE.get("dirty"):raise ValueError("Wait for Edit Tool to finish saving.")
        if status["jobs"].get("export",{}).get("state")=="running":raise ValueError("Export running.")
        if action=="export":
            ed.start_export(d)
            return dict(started=True,output=status["out"])
        if action=="transcribe":
            if not status["words"]:ed.start_transcribe(d)
            return dict(queued=not status["words"])
        history=HISTORY.setdefault(d,[])
        before=deepcopy(p)
        if action=="undo":
            if not history or history[-1][0]!=stamp:raise ValueError("No matching AI edit to undo.")
            p=deepcopy(history[-1][1])
            p.setdefault("audio",{})
            p.setdefault("mute_video",False)
            p["storyRevision"]=before.get("storyRevision",0)
        else:change(p,o)
        require(p!=before)
        p=ed.save(d,p,story_build=True)
        base["revision"]=revision(p)
        if action=="undo":
            history.pop()
            if history:history[-1]=(base["revision"],history[-1][1])
        else:
            if history and history[-1][0]!=stamp:history.clear()
            history.append((base["revision"],before))
            del history[:-20]
    layers=[{k:v for k,v in layer.items() if k in ("type","kind","t0","t1","off","strength")}
            for layer in p["layers"]]
    return extras(dict(**base,segments=[[i,*s] for i,s in enumerate(p["segs"])],audio=p.get("audio"),
                       muted=p.get("mute_video",False),color=p["color"],layers=layers,duration=p["duration"]),
                  o,lambda:ed.words(d),"vertical" if p.get("height",0)>p.get("width",0) else "landscape")
