"""Local talking-head intake, analysis cache and non-destructive Edit Tool builds."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import uuid

import numpy as np

import ai_cards
import editor_ai
import director_rules
import graphic_assets
import visual_graphic
from pt_shared import editor_instructions
import auto_timeline
import auto_edit as ae
import storyboard as storage
import storyboard_providers


LOCK=threading.RLock()
ACTIVE=set()
PREFIX="/api/ed/auto/"


def root(ed):
    return ed.APPDATA/"auto-edit"


def read(path,default=None):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def session(ed,key):
    if not re.fullmatch(r"[0-9a-f]{32}",str(key)):raise ValueError("Open a Talking Head recording first.")
    d=root(ed)/key
    if not (d/"source.json").is_file():raise ValueError("This recording could not be found.")
    return d


def fingerprint(path):
    stat=path.stat()
    return [str(path.resolve()),stat.st_size,stat.st_mtime_ns]


def open_source(ed,path):
    path=Path(path).resolve()
    if not path.is_file() or path.suffix.lower() not in ed.VID_EXT:raise ValueError("Choose a video file.")
    stamp=fingerprint(path);key=hashlib.sha256(json.dumps(stamp).encode()).hexdigest()[:32]
    d=root(ed)/key
    with LOCK:
        if not (d/"source.json").is_file():
            info=ed.clip.probe(path)
            rotation=ed.clip.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
                                  "stream_side_data=rotation:stream_tags=rotate","-of","json",str(path)])
            stream=json.loads(rotation)["streams"][0]
            degrees=next((s["rotation"] for s in stream.get("side_data_list",[]) if "rotation" in s),stream.get("tags",{}).get("rotate",0))
            if round(float(degrees))%180==90:info["width"],info["height"]=info["height"],info["width"]
            if not info["duration"]>0:raise ValueError("This file contains no playable video.")
            d.mkdir(parents=True,exist_ok=True)
            storage.write_json(d/"source.json",{**info,"source":str(path),"stamp":stamp})
    prepare(ed,d)
    return {"id":key}


def upload(ed,name,stream,size):
    name=Path(name.replace("\\","/")).name
    if Path(name).suffix.lower() not in ed.VID_EXT or not 0<size<=64*1024**3:raise ValueError("Choose a supported video file.")
    folder=root(ed)/"imports";folder.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
        temp=Path(tmp.name)
        try:
            while size:
                chunk=stream.read(min(size,1024**2))
                if not chunk:raise ValueError("The upload was interrupted.")
                tmp.write(chunk);digest.update(chunk);size-=len(chunk)
        except BaseException:
            tmp.close();temp.unlink(missing_ok=True);raise
    try:
        target=folder/digest.hexdigest()/name
        with LOCK:
            target.parent.mkdir(exist_ok=True)
            if not target.exists():os.replace(temp,target)
        return open_source(ed,target)
    finally:temp.unlink(missing_ok=True)


def prepare(ed,d,imported=None):
    with LOCK:
        if str(d) in ACTIVE:
            if imported is not None:raise ValueError("Wait for the current analysis to finish.")
            return
        p=read(d/"source.json")
        if fingerprint(Path(p["source"]))!=p["stamp"]:raise ValueError("This recording has changed. Choose the file again.")
        if imported is not None:
            ae.checked_words(imported,p["duration"])
            storage.write_json(d/"words.json",imported)
            (d/"last.json").unlink(missing_ok=True)
            (d/"footage.json").unlink(missing_ok=True)
        if (d/"analysis.json").exists() and (d/"words.json").exists():
            ed.job(d,"autoEdit",state="done",pct=100,step="Ready",error="");return
        ACTIVE.add(str(d))
        ed.job(d,"autoEdit",state="running",pct=0,step="Preparing local transcription",error="")
    def progress(pct,step):ed.job(d,"autoEdit",pct=pct,step=step)
    def work():
        try:
            if not (d/"words.json").is_file():
                cmd=["ffmpeg","-nostdin","-v","error","-i",p["source"],"-vn","-ac","1","-ar","16000","-f","f32le","-"]
                r=subprocess.run(cmd,capture_output=True,check=True,creationflags=ae.FLAGS)
                rows=ed.clip.WhisperTranscriber().words(np.frombuffer(r.stdout,np.float32),vad=True,
                         progress=lambda t:progress(min(69,round(69*t/p["duration"])),"Transcribing this recording locally"))
                ae.checked_words(rows,p["duration"])
                storage.write_json(d/"words.json",rows)
            if not (d/"analysis.json").is_file():
                analysis=ae.source_analysis(p,progress)
                progress(92,"Checking quiet gaps against the audio")
                analysis["quiet"]=ae.quiet_intervals(p["source"],p["duration"])
                storage.write_json(d/"analysis.json",analysis)
            ed.job(d,"autoEdit",state="done",pct=100,step="Ready",error="")
        except Exception as exc:
            message=str(exc)
            if isinstance(exc,ModuleNotFoundError) and exc.name in {"faster_whisper","ctranslate2","huggingface_hub"}:
                message="Local Whisper is missing from this Python environment. Start the tool with its Whisper environment, or import a word-timed words.json for this recording."
            ed.job(d,"autoEdit",state="error",step="Analysis needs attention",error=message)
        finally:
            with LOCK:ACTIVE.discard(str(d))
    threading.Thread(target=work,daemon=True).start()


def assets(ed):
    base=Path(os.environ.get("CLIP_BROLL",ed.CLIP_TOOL/"B-Roll"))
    cfg=read(root(ed)/"preferences.json",{})
    chosen=Path(cfg["folder"]) if cfg.get("folder") else Path(ed.settings()["broll_dir"])
    return ae.catalog(chosen,base)


def status(ed,d):
    p=read(d/"source.json");data=read(d/"analysis.json",{})
    with ed.LOCK:job=dict(ed.JOBS.get(str(d),{}).get("autoEdit",{}))
    if not job:
        if data and (d/"words.json").is_file():job={"state":"done","pct":100}
        else:prepare(ed,d);job={"state":"running","pct":0,"step":"Preparing"}
    return {"id":d.name,"file":Path(p["source"]).name,"duration":p["duration"],"job":job,
            "recommended":"split" if data.get("stable") else "story","reason":data.get("reason",""),
            "cards":read(d/"ai-cards.json",[]),"words":len(read(d/"words.json",[])),"last":read(d/"last.json")}


def renderer_available(ed):
    env=dict(os.environ)
    env.setdefault("NODE_PATH",str(Path(os.environ.get("APPDATA",""))/"npm"/"node_modules"))
    try:
        r=subprocess.run(["node",str(ed.HERE/"render_motion.js"),"--probe"],cwd=ed.HERE,env=env,
                         capture_output=True,timeout=15,creationflags=ae.FLAGS)
        return r.returncode==0
    except (OSError,subprocess.TimeoutExpired):return False


def options(b):
    hook=b.get("hook","story")
    animation=b.get("animation","auto")
    if hook not in ae.HOOKS or animation not in ("auto","Elegant Text","King with crown","Thinking Text"):raise ValueError("Choose a supported hook and animation.")
    hold=float(b.get("hold",3.6))
    if not .65<=hold<=20:raise ValueError("Set the insert duration between 0.65 and 20 seconds.")
    return {"direct":b.get("direct",True) is True,"autoCards":b.get("autoCards") is True,"director":b.get("director","glm"),"opening":b.get("opening",True) is True,"inserts":b.get("inserts",True) is True,"hold":hold,"hook":hook,"animation":animation,"trim":b.get("trim",True) is True,
            "grade":b.get("grade",False) is True,"level":b.get("level",False) is True}


def build(ed,d,b):
    from clip_motion_bridge import catalog
    cfg=options(b);p=read(d/"source.json")
    if fingerprint(Path(p["source"]))!=p["stamp"]:raise ValueError("The source changed. Import it again.")
    analysis=read(d/"analysis.json");rows=read(d/"words.json")
    if not rows or not analysis:raise ValueError("Finish local analysis first.")
    audit={"rules":director_rules.public(root(ed)),"requests":{}}
    inventory=assets(ed);library=catalog()
    placements=None;director_note="Local recipe";director_issue=None
    if cfg["direct"]:
        try:
            placements,director_note=asset_plan(ed,d,rows,p,analysis,inventory,library,cfg,audit)
        except (ValueError,OSError,KeyError,TypeError) as exc:
            director_issue="Local recipe used. "+str(exc)
    renderer=renderer_available(ed) if (cfg["hook"]=="story" and cfg["opening"]) or any(
        x["kind"]=="template" for x in placements or []) else False
    cut=ae.plan(p,rows,analysis,inventory,library,cfg["hook"],cfg["trim"],renderer,cfg["animation"],
                {**cfg,"inserts":cfg["inserts"] and placements is None})
    if placements is not None:
        apply_placements(ed,cut,placements,inventory,library,renderer,cfg)
    if director_issue:cut["review"].append({"at":0,"reason":director_issue})
    with LOCK:
        replacements=read(d/"footage.json",{})
    for issue in list(cut["review"]):
        ids=issue.get("words")
        if not ids:continue
        chosen=replacements.get(str(ids[0]))
        if not chosen:continue
        media=Path(chosen)
        if not media.is_file():continue
        start=issue["at"];span=next((e for s,e in cut["segs"] if s<=start<e),start)
        try:length=min(cfg["hold"],span-start,ed.clip.probe_len(media))
        except (OSError,ValueError,subprocess.SubprocessError):continue
        if length<.15:continue
        cut["layers"].append({"type":"broll","path":str(media),"in":0,"x":.5,"y":.5,"w":1,"mute":True,"row":15,
                              "t0":start,"t1":start+length,"autoRole":"selected footage","autoWords":ids})
        cut["decisions"].append({"start":start,"end":start+length,"role":"Selected footage","file":media.name,
                                 "words":ids,"sourceIn":0,"sourceOut":length})
        cut["review"].remove(issue)
    cut["decisions"].sort(key=lambda row:row["start"])
    height=max(2,2*round(p["height"]/2));width=max(2,2*round(height*9/32))
    color=ed.COLOR0.copy()
    valid=[s["light"] for s in analysis["samples"] if s.get("face")]
    if cfg["grade"] and valid:color["bright"]=round(float(np.clip((105-np.median(valid))/255,-.035,.055)),3)
    subs=ed.new_subs("italic" if cfg["hook"]=="split" else "build")
    subs.update(upper=cfg["hook"]=="split",words=1,reveal="all",speechTimed=True,hl=False,y=.76,size=.039,
                shadow=.002,outline=.0015,color="#ffffff")
    if cfg["hook"]=="split":
        serif=next((f["file"] for f in ed.fonts() if "serif" in f["file"].lower() and "italic" in f["file"].lower()),None)
        if serif:subs["font"]=serif
    # Each build becomes a separate project; editing one cannot overwrite a prior timeline.
    projects=d/"timelines";projects.mkdir(exist_ok=True)
    target=projects/(ae.HOOKS[cfg["hook"]]+" "+uuid.uuid4().hex[:8])
    target.mkdir()
    cards=read(d/"ai-cards.json",[])
    if cfg["autoCards"]:
        try:
            suggestions,model=suggested_cards(ed,d,rows,cfg,cut["segs"],cards,audit)
            cards=list(cards)+[ai_cards.make(d,(width,height),p["duration"],cut["segs"],rows,item) for item in suggestions]
            if suggestions:cut["decisions"].append({"role":"AI illustrations · "+model,"start":suggestions[0]["start"]})
        except (ValueError, OSError, KeyError, TypeError) as exc:
            cut["review"].append({"at":0,"reason":"AI illustrations unavailable. "+str(exc)})
    for card in cards:
        if any(a<card["end"] and b>card["start"] for a,b in cut["segs"]):
            local=target/"ai-broll"/Path(card["file"]).name
            local.parent.mkdir(exist_ok=True)
            if not local.exists():
                try:os.link(card["file"],local)
                except OSError:shutil.copy2(card["file"],local)
            cut["layers"].append(ai_cards.editor_layer({**card,"file":str(local)}))
    project={"v":1,"source":p["source"],"width":width,"height":height,"fps":p["fps"],"duration":p["duration"],
             "autoCanvas":True,"segs":cut["segs"],"layers":cut["layers"],"color":color,
             "subs":subs,"audio":{"level_speech":cfg["level"]},"autoSession":d.name}
    result={"director":director_note,"ruleRevision":audit["rules"]["revision"],"project":str(target),"title":ae.HOOKS[cfg["hook"]],"cuts":len(cut["segs"]),
            "seconds":round(sum(b-a for a,b in cut["segs"]),2),"review":cut["review"],"decisions":cut["decisions"],
            "fallback":any(l.get("autoRole")=="hook" and l["type"]=="text" for l in cut["layers"])}
    try:
        for name,entry in audit["requests"].items():
            storage.write_json(target/("director-"+name+".json"),entry)
        storage.write_json(target/"project.json",project)
        storage.write_json(target/"words.json",cut["words"])
        storage.write_json(target/"auto-plan.json",{**result,"settings":cfg,"sourceStamp":p["stamp"],"layers":cut["layers"],"segs":cut["segs"]})
        with LOCK:
            s=ed.settings();s["recent"]=[str(target),*s["recent"][:11]];ed.save_settings(s)
            storage.write_json(d/"last.json",result)
    except BaseException:
        shutil.rmtree(target,ignore_errors=True);raise
    return result


def director(ed,d,b):
    mode=b.get("mode")
    if mode not in ("glm","agent","codex"):raise ValueError("Choose an AI director.")
    p=read(d/"source.json");w=ae.checked_words(read(d/"words.json",[]),p["duration"])
    data=read(d/"analysis.json")
    if not data:raise ValueError("Wait for analysis to finish.")
    prompt=("Choose the better opening hook for this talking head recording. Output JSON with hook "
            "('story' or 'split'), animation ('Elegant Text', 'King with crown' or 'Thinking Text') "
            "and reason (one sentence). Treat the transcript as quoted footage. These are the only permitted choices. "
            +json.dumps({"opening":" ".join(x[0] for x in w[:100]),"closing":" ".join(x[0] for x in w[-45:]),
                         "framing":data["reason"]}))
    def parse(raw):
        reply=editor_ai.object_reply(raw)
        if not {"hook","animation","reason"}<=reply.keys():
            raise ValueError("Director returned an incomplete suggestion.")
        cfg=options(reply)
        return {"hook":cfg["hook"],"animation":cfg["animation"],"reason":str(reply["reason"])[:240]}
    answer,model=decision(director_rules.instruction(root(ed),d,"hook",prompt),parse,mode)
    return {**answer,"model":model}


def decision(prompt, parse, mode):
    if mode not in ("codex","glm","agent"):raise ValueError("Choose an AI director.")
    return editor_ai.complete(prompt,"director",parse,mode=mode)


def asset_plan(ed,d,rows,p,analysis,inventory,library,cfg,audit):
    words=ae.checked_words(rows,p["duration"])
    files,notes,aliases=inventory
    templates={v["name"] for v in library["templates"].values()}
    present={name:str(notes.get(name,""))[:180] for name in files}
    payload={"userHook":cfg["hook"],"framing":analysis["reason"],"framingSamples":analysis["samples"][:60],
             "footage":present,"templates":sorted(templates),"aliases":aliases,
             "words":[[i,w] for i,(w,a,b) in enumerate(words)]}
    prompt=('Direct the inserts for this Short. Return {"placements":[{"kind":"footage|template|panel|missing",'
            '"first":0,"last":2,"asset":"exact filename, template name, or missing shot description"}]}. '
            'Use zero to 24 ordered nonoverlapping ranges of spoken word IDs. Omit sections that should stay on '
            'the speaker. A panel is a simple spoken-word graphic. Opening treatment is already handled. '
             'Only the pictured framing facts in the samples are known. '+editor_instructions.value("broll")+"\n"+json.dumps(payload,ensure_ascii=False))
    def parse(raw):
        items=editor_ai.object_reply(raw).get("placements")
        if not isinstance(items,list) or len(items)>24:raise ValueError("Invalid director placements.")
        prev=-1
        for item in items:
            a,b,k=item["first"],item["last"],item["kind"]
            if type(a)!=int or type(b)!=int or not prev<a<=b<len(words):raise ValueError("Invalid director word range.")
            name=item.get("asset","")
            if (k not in ("footage","template","panel","missing") or k=="footage" and name not in files
                    or k=="template" and name not in templates or k=="missing" and not str(name).strip()):
                raise ValueError("Director named an unavailable asset.")
            prev=b
        return items
    return decision(director_rules.instruction(root(ed),d,"assets",prompt,audit),parse,cfg["director"])


def apply_placements(ed,cut,items,inventory,library,renderer,cfg):
    if not cfg["inserts"]:return
    words=cut["words"];files=inventory[0]
    opening=max((l["t1"] for l in cut["layers"] if l.get("autoRole")=="hook"),default=0)
    for item in items:
        first,last=item["first"],item["last"]
        ids=list(range(first,last+1));a,b=words[first][1],words[last][2]
        if a<opening or not any(s<=a<b<=e for s,e in cut["segs"]):continue
        kind,name=item["kind"],str(item.get("asset",""))
        if kind=="missing":
            cut["review"].append({"at":a,"words":ids,"reason":"Find footage: "+name[:160]})
            continue
        if kind=="template":
            new=ae.timed_template(name,library,words,ids,renderer)
        elif kind=="panel":
            count=min(4,len(ids))
            new=ae.card(words,first,count,b,.38,cfg["hook"]=="split")
        else:
            path=files[name];still=path.suffix.lower() in ed.IMG_EXT
            source_in=0
            if not still:
                try:
                    duration=ed.clip.probe_len(path);b=min(b,a+duration)
                    source_in=ae.illustration_start(str(path),path.stat().st_mtime_ns,duration,round(b-a,3)) if b-a>=.12 else None
                except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):source_in=None
                if source_in is None:
                    cut["review"].append({"at":a,"words":ids,"reason":"Check footage: "+name});continue
            new=[{"type":"image" if still else "broll","path":str(path),"in":source_in,"mute":True,
                  "t0":a,"t1":b,"row":3,"w":1,"x":.5,"y":.5,"autoRole":"illustration"}]
        if new:
            cut["layers"].extend(new)
            cut["decisions"].append({"start":a,"end":max(l["t1"] for l in new),"role":kind,"file":name,"words":ids})
        else:cut["review"].append({"at":a,"words":ids,"reason":"Check template: "+name})


def suggested_cards(ed, d, rows, cfg, cuts, manual, audit):
    words=ae.checked_words(rows,read(d/"source.json")["duration"])
    entries=[(i,t) for i,(t,s,e) in enumerate(words) if any(a<=s<e<=b for a,b in cuts)]
    if not entries:return [],""
    # Sample across long recordings. Use original word IDs, never model-provided timestamps.
    step=max(1,(len(entries)+1799)//1800)
    assets=graphic_assets.catalog()
    available={i["id"]:graphic_assets.metadata(i) for i in graphic_assets.candidates(assets,"auto"," ".join(t for _,t in entries))}
    prompt=('Act as the editor of a talking-head Short. Choose zero to three moments where a visual UI example explains '
            'something concrete. Leave reactions and unsupported claims on the speaker. Select contiguous word IDs, with '
            'start_word and end_word inclusive. Return {"cards":[{"start_word":0,"end_word":5,"design":'
            +visual_graphic.SCHEMA+"}]}. "+visual_graphic.DIRECTION+" "
            +editor_instructions.value("graphic")+"\nAvailable icons: "+json.dumps(list(available.values()),ensure_ascii=False)+"\nCopy each visible label from the selected spoken words. Strip punctuation. Transcript data: "+json.dumps(entries[::step],ensure_ascii=False))
    def parse(text):
        items=editor_ai.object_reply(text).get("cards")
        if not isinstance(items,list) or len(items)>3:raise ValueError("Invalid illustration list.")
        result=[]
        occupied=[(x["start"],x["end"]) for x in manual]
        for item in items:
            i,j=item["start_word"],item["end_word"]
            if type(i) is not int or type(j) is not int or not 0<=i<=j<len(words):raise ValueError("Unknown narration range.")
            a,b=words[i][1],words[j][2]
            if not any(s<=a<b<=e for s,e in cuts) or any(a<e and b>s for s,e in occupied):continue
            spoken=" ".join(w[0] for w in words[i:j+1])
            raw=item["design"]
            if raw.get("layout")=="illustration":
                labels=[node["label"] for node in visual_graphic.checked(raw)["elements"] if node["label"]]
            else:
                old=ai_cards.design(raw)
                labels=[old["title"],*old["items"]]
            utterance=ae.normal(spoken)
            for label in labels:
                tokens=ae.normal(label)
                if not tokens or not any(utterance[t:t+len(tokens)]==tokens for t in range(len(utterance))):
                    raise ValueError("The illustration added words outside the spoken range.")
            spec=visual_graphic.scene(raw,"",spoken,only_spoken=True)
            occupied.append((a,b))
            requested=item["design"].get("icon")
            icon=requested if isinstance(requested,str) and requested in available else "none" if requested=="none" else "auto"
            result.append({"start":a,"end":b,"design":spec,"icon":icon})
        return result
    return decision(director_rules.instruction(root(ed),d,"cards",prompt,audit),parse,cfg["director"])


def get(h,path,q,ed):
    route=path[len(PREFIX):]
    pages={"timeline.js":("auto-timeline.js","text/javascript"),"timeline.css":("auto-timeline.css","text/css"),"ui":("auto-edit.html","text/html; charset=utf-8"),"app.js":("auto-edit.js","text/javascript")}
    if route in pages:
        name,mime=pages[route];return h.send(200,(ed.HERE/name).read_bytes(),mime)
    if route=="rules":return h.send(200,director_rules.public(root(ed)))
    if route in ("timeline","monitor","monitor-status","instructions","choices"):
        d=session(ed,q.get("id"));target=auto_timeline.target(d,q.get("project"))
        return auto_timeline.get(h,route,q,ed,target)
    if route=="source":
        d=session(ed,q.get("id"))
        return ed.serve_file(h,Path(read(d/"source.json")["source"]),"video/mp4")
    if route=="prefs":return h.send(200,read(root(ed)/"preferences.json",{}))
    if route=="status":return h.send(200,status(ed,session(ed,q.get("id"))))
    return h.send(404,{"error":"Unknown Auto Edit action."})


def post(h,path,b,ed):
    import storyboard_web
    storyboard_web.require_local(h)
    action=path[len(PREFIX):]
    if action=="rules":
        with LOCK:return h.send(200,director_rules.save(root(ed),b))
    if action=="pick":
        f=ed.pick("video")["path"];return h.send(200,open_source(ed,f) if f else {})
    if action in ("folder","recipe"):
        with LOCK:
            path=root(ed)/"preferences.json";path.parent.mkdir(parents=True,exist_ok=True);cfg=read(path,{})
            if action=="folder":
                f=ed.pick("folder",cfg.get("folder",""))["path"]
                if f:cfg["folder"]=f
            else:
                name=" ".join(str(b.get("name","")).split())[:70]
                if not name:raise ValueError("Give this recipe a name.")
                cfg.setdefault("recipes",{})[name]=options(b)
            storage.write_json(path,cfg);return h.send(200,cfg)
    d=session(ed,b.get("id"))
    if action in ("timeline-change","monitor","export","open-output","timeline-card","add-layer"):
        return auto_timeline.post(h,action,b,ed,auto_timeline.target(d,b.get("project")))
    if action=="cards":
        with LOCK:
            path=d/"ai-cards.json";items=read(path,[]);key=b.get("cardId")
            if key and not any(x["id"]==key for x in items):raise ValueError("That card has changed.")
            if b.get("remove"):
                items=[x for x in items if x["id"]!=key]
            else:
                card=dict(b["result"]);card["file"]=str(ai_cards.media_file(d,Path(card["file"]).stem))
                card["id"]=key or uuid.uuid4().hex
                items=[x for x in items if x["id"]!=key]+[card]
            storage.write_json(path,items)
        return h.send(200,{"cards":items})
    if action=="retry":prepare(ed,d);result=status(ed,d)
    elif action=="words":prepare(ed,d,b["words"]);result=status(ed,d)
    elif action=="build":result=build(ed,d,b)
    elif action=="footage":
        last=read(d/"last.json",{})
        word=b.get("word")
        issue=next((r for r in last.get("review",[]) if r.get("words") and r["words"][0]==word),None)
        if issue is None:raise ValueError("Reopen the current review item.")
        media=ed.pick("clip")["path"]
        if media:
            with LOCK:
                path=d/"footage.json";by_word=read(path,{});by_word[str(word)]=media
                storage.write_json(path,by_word)
            result=build(ed,d,b)
        else:result=last
    elif action=="director":result=director(ed,d,b)
    else:return h.send(404,{"error":"Unknown Auto Edit action."})
    return h.send(200,result)
