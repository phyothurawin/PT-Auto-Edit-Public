"""Auto Edit's native timeline. The preview and the export read the same saved project."""
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import threading

import ai_cards
import storyboard as storage

LOCK=threading.RLock()
MONITORS={}

def target(session, name):
    if not isinstance(name,str) or Path(name).name!=name or name in ("",".",".."):
        raise ValueError("Reopen this Auto Edit timeline.")
    path=session/"timelines"/name
    if not (path/"project.json").is_file():raise ValueError("This timeline is unavailable.")
    return path

def revision(p):
    return hashlib.sha256(json.dumps(p,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:20]

def caption_rows(p,words):
    edits=p.get("autoCaptionEdits",{})
    for i,(word,a,b) in enumerate(words):
        value=edits.get(str(i),{})
        yield word,value.get("start",a),value.get("end",b),value.get("off",False)

def state(ed,d,p):
    subs=p["subs"]
    layers=[{"id":"l"+str(i),"kind":l["type"],"name":l.get("name") or l.get("text") or Path(l.get("path","")).name or l.get("autoRole") or l["type"],
             "start":l["t0"],"end":l["t1"],"off":l.get("off",False),"x":l.get("x",.5),"y":l.get("y",.5),
             **{k:l[k] for k in ("color","size","w","font","aiCard","path","in") if k in l}}
            for i,l in enumerate(p["layers"])]
    words=ed.words(d)
    for i,(word,a,b,off) in enumerate(caption_rows(p,words)):
        layers.append({"id":"c"+str(i),"kind":"caption","limitStart":words[i][1],"limitEnd":words[i][2],"name":word,"start":a,"end":b,"off":off,
                       **{k:subs[k] for k in ("x","y","color","font","size") if k in subs}})
    for i,(a,b) in enumerate(p["segs"]):
        layers.append({"id":"v"+str(i),"kind":"video","name":Path(p["source"]).stem,"start":a,"end":b})
    return {"revision":revision(p),"duration":p["duration"],"fps":p["fps"],"width":p["width"],"height":p["height"],
            "captions":subs.get("on",True),"segs":p["segs"],"layers":layers}

def bounded(value,lo,hi):
    n=float(value)
    if not math.isfinite(n) or not lo-1e-7<=n<=hi+1e-7:raise ValueError(f"Enter a value between {lo:g} and {hi:g}.")
    return n

def change(ed,d,p,body):
    ref=re.fullmatch(r"([clv])(\d+)",str(body.get("item","")))
    if not ref:raise ValueError("Select a timeline block.")
    kind,i=ref[1],int(ref[2]);wds=ed.words(d) if kind=="c" else []
    count={"c":len(wds),"l":len(p["layers"]),"v":len(p["segs"])}[kind]
    if i>=count:raise ValueError("Reopen the timeline before editing.")
    if kind=="l": obj=p["layers"][i];a,b=obj["t0"],obj["t1"]
    elif kind=="c":
        obj=p.setdefault("autoCaptionEdits",{}).setdefault(str(i),{})
        _,aa,bb=wds[i];a,b=obj.get("start",aa),obj.get("end",bb)
    else:a,b=p["segs"][i];obj={}
    lo,hi=0,p["duration"]
    if kind=="v":
        lo=p["segs"][i-1][1] if i else 0
        hi=p["segs"][i+1][0] if i+1<count else hi
    if kind=="c":lo,hi=wds[i][1:]
    old_a=a
    a=bounded(body.get("start",a),lo,hi);b=bounded(body.get("end",b),lo,hi)
    if b-a < min(.999/(p.get("fps") or 30),max(.0001,hi-lo)):raise ValueError("Keep at least one frame.")
    if kind=="v":p["segs"][i]=[a,b];return
    if kind=="l":
        if obj.get("aiCard"):
            length=obj.setdefault("aiCardLimit",obj["t1"]-old_a+obj.get("in",0))
            origin=old_a-obj.get("in",0)
            if a<origin-.001 or b>origin+length+.001:raise ValueError("Use Edit Graphic Design to extend the rendered illustration.")
        if obj["type"] in ("broll","sound") and a!=old_a:
            obj["in"]=max(0,obj.get("in",0)+a-old_a)
        obj.update(t0=a,t1=b)
    else:obj.update(start=a,end=b)
    if "off" in body:obj["off"]=body["off"] is True
    style=p["subs"] if kind=="c" else obj
    for key,limits in (("x",(-1,2)),("y",(-1,2)),("w",(.02,4)),("size",(.006,.5))):
        if key in body:style[key]=bounded(body[key],*limits)
    if "color" in body:
        if not re.fullmatch(r"#[0-9a-fA-F]{6}",str(body["color"])):raise ValueError("Choose a color.")
        style["color"]=body["color"]
    if "font" in body:
        if body["font"] not in {f["file"] for f in ed.fonts()}:raise ValueError("Select an installed font.")
        style["font"]=body["font"]
    if obj.get("aiCard") and ("x" in body or "y" in body):
        obj["aiCard"]["style"].update(x=obj["x"],y=obj["y"])

def monitor(ed,d,p):
    ed.validate_media(d,p)
    rev=revision(p);out=d/("monitor-"+rev+".mp4")
    with LOCK:
        if out.is_file():return {"state":"done","revision":rev}
        existing=MONITORS.get(d,{})
        if existing.get("state")=="running":return {**existing,"waiting":existing["revision"]!=rev}
        MONITORS[d]={"state":"running","revision":rev,"pct":0}
    def work():
        try:
            factor=min(1,640/max(p["width"],p["height"]))
            small={**p,**{k:max(2,2*round(p[k]*factor/2)) for k in ("width","height")}}
            duration=sum(b-a for a,b in p["segs"])
            with tempfile.TemporaryDirectory(dir=d) as td:
                temp=Path(td)/"preview.mp4"
                cmd=ed.build_cmd(d,small)+["-c:v","libx264","-threads","2","-preset","ultrafast","-crf","24","-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart","-progress","pipe:1",str(temp)]
                with tempfile.TemporaryFile() as err:
                    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=err,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
                        for line in proc.stdout:
                            if line.startswith(b"out_time_us="):
                                with LOCK:MONITORS[d]["pct"]=min(99,max(0,int(line.split(b"=")[1])/duration/10000))
                        if proc.wait():
                            err.seek(0);raise ValueError(err.read().decode(errors="replace")[-450:])
                temp.replace(out)
            for old in d.glob("monitor-*.mp4"):
                if old!=out:
                    try:old.unlink()
                    except OSError:pass
            with LOCK:MONITORS[d]={"state":"done","revision":rev}
        except Exception as exc:
            with LOCK:MONITORS[d]={"state":"error","revision":rev,"error":str(exc)}
    threading.Thread(target=work,daemon=True).start()
    return {"state":"running","revision":rev,"pct":0}

def get(h,action,q,ed,d):
    if action=="choices":
        from clip_motion_bridge import catalog
        return h.send(200,{"fonts":[f["file"] for f in ed.fonts()],"templates":sorted(v["name"] for v in catalog()["templates"].values())})
    if action=="timeline":return h.send(200,state(ed,d,ed.load(d)))
    if action=="instructions":
        files=sorted(d.glob("director-*.json"))
        return h.send(200,{"requests":[json.loads(f.read_text(encoding="utf-8")) for f in files]})
    if action=="monitor-status":
        with LOCK:return h.send(200,dict(MONITORS.get(d,{})))
    key=q.get("revision","")
    if not re.fullmatch("[a-f0-9]{20}",key):raise ValueError("Invalid preview revision.")
    file=d/("monitor-"+key+".mp4")
    if not file.is_file():return h.send(404,{"error":"Build the current timeline preview."})
    ed.validate_media(d,ed.load(d))
    return ed.serve_file(h,file,"video/mp4")

def post(h,action,b,ed,d):
    with LOCK,storage.LOCK:
        p=ed.load(d)
        if b.get("revision")!=revision(p):raise ValueError("This timeline changed. Reopen it to load the saved edits.")
        if action=="monitor":return h.send(200,monitor(ed,d,p))
        if action=="export":
            from pt_shared.export_settings import destination
            ed.start_export(d,destination(b.get("dest")));return h.send(200,{"started":True})
        if action=="open-output":return ed.post(h,"/api/ed/openfolder",{"proj":str(d)})
        if action=="add-layer":
            import auto_edit as ae
            import auto_edit_web
            from clip_motion_bridge import catalog
            a=bounded(b.get("at",0),0,p["duration"])
            stop=next((y for x,y in p["segs"] if x<=a<y),None)
            if stop is None:raise ValueError("Place the playhead inside a kept video block.")
            kind=b["kind"];end=min(stop,a+3)
            if kind in ("image","broll"):
                path=ed.pick("image" if kind=="image" else "clip")["path"]
                if not path:return h.send(200,state(ed,d,p))
                if not Path(path).is_file():raise ValueError("Choose an available file.")
                if kind=="broll":end=min(end,a+ed.clip.probe_len(path))
                p["layers"].append({"type":kind,"path":path,"row":12,"t0":a,"t1":end,"x":.5,"y":.5,"w":.8,"mute":True})
            elif kind in ("text","template"):
                words=ed.words(d);ids=[i for i,(_,s,e) in enumerate(words) if a<=s<e<=stop][:4]
                if not ids:raise ValueError("Place the playhead before a spoken word.")
                if kind=="template":
                    layers=ae.timed_template(str(b["template"]),catalog(),words,ids,auto_edit_web.renderer_available(ed))
                    if not layers:raise ValueError("Choose a text-compatible template.")
                else:
                    i=ids[0];word,s,e=words[i];layers=[{"type":"text","text":word,"t0":s,"t1":e,"row":12,
                        "x":.5,"y":.5,"size":.06,"color":"#ffffff","storyHideCaptions":True}]
                p["layers"].extend(layers)
            else:raise ValueError("Unknown layer type.")
        elif action=="timeline-card":
            layer_id=b.get("item")
            index=next((i for i,x in enumerate(p["layers"]) if x.get("aiCard") and layer_id=="l"+str(i)),None)
            if layer_id and index is None:raise ValueError("Reopen the selected Graphic Design.")
            if b.get("remove"):
                if index is None:raise ValueError("Select a card.")
                p["layers"].pop(index)
            else:
                card=dict(b["result"]);card["file"]=str(ai_cards.media_file(d,Path(card["file"]).stem))
                new=ai_cards.editor_layer(card)
                if index is None:p["layers"].append(new)
                else:p["layers"][index]=new
        else:change(ed,d,p,b)
        storage.write_json(d/"project.json",p)
        return h.send(200,state(ed,d,p))
