"""Active Clip Tool windows and the external director's per-run decision mailbox."""
import hashlib
from itertools import count
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from uuid import uuid4

import clip
import editor_export as editor
import intake
import pt_mcp
import mcp_jobs
from pt_shared import editor_instructions,export_settings

LOCK=threading.RLock()
WINDOWS={}
FOCUS_ORDER=count(1)
NOTICES={}
LIVE_SECONDS=155


def handle(out):
    return hashlib.sha256(os.fsencode(os.path.normcase(str(Path(out).resolve())))).hexdigest()[:32]


def presence(body,lookup):
    key=body.get("window")
    if not isinstance(key,str) or not re.fullmatch("[a-zA-Z0-9-]{16,64}",key):raise ValueError("Invalid window.")
    with LOCK:
        now=time.monotonic()
        for name in list(WINDOWS):
            if now-WINDOWS[name]["seen"]>LIVE_SECONDS:del WINDOWS[name]
        prev=WINDOWS.get(key,{})
        seq=body.get("sequence")
        if type(seq) is not int or seq<=prev.get("sequence",-1):return {}
        if body.get("closed"):
            WINDOWS[key]={"seen":now,"out":None,"sequence":seq}
            return {}
        out=body.get("out")
        if not prev or prev["out"]!=out:
            a=lookup(out)
            data=json.loads((clip.pdir(a)/"project.json").read_bytes())
            graphics_only=bool(Path(a.out).parent.name==".editor-ai" or data.get("batch") or data.get("editor_ai_copy"))
            pt_mcp.local_key(create=True)
        else:graphics_only=prev.get("graphics_only",False)
        WINDOWS[key]={"batch_update":prev.get("batch_update") if prev.get("out")==out else None,"graphics_only":graphics_only,"out":out,"seen":now,"focus":next(FOCUS_ORDER) if body.get("focus") is True else prev.get("focus",0),
                      "plan":body.get("plan"),"mode":body.get("mode"),"sequence":seq}
        watch=NOTICES.get(out,"")
        if watch and body.get("watched")==watch:
            NOTICES.pop(out,None)
        return {"watch":watch,"connection":mcp_jobs.connection_status(out),"batch_update":WINDOWS[key]["batch_update"]}


def current():
    with LOCK:
        rows=[w for w in WINDOWS.values() if w["out"] and time.monotonic()-w["seen"]<=LIVE_SECONDS]
    if not rows:raise ValueError("Open or focus the livestream in Clip Tool, then try again.")
    focused=[w for w in rows if w["focus"]]
    if not focused and len({w["out"] for w in rows})>1:raise ValueError("Focus the intended Clip Tool window to select a project.")
    return max(focused or rows,key=lambda w:(w["focus"],w["seen"]))


def checked_project(key,registry,lookup):
    for row in registry():
        if handle(row["out"])==key:return lookup(row["out"])
    raise ValueError("The project is unavailable. Call current_project again.")


def active_run(a,rid):
    state=editor.status(a)
    if not state or state["id"]!=rid or state.get("director")!="chat":
        raise ValueError("This chat run is no longer current for that project.")
    return state,clip.pdir(a)/".editor-ai"/rid


def run_summary(state):
    summary={k:state[k] for k in ("id","state","message","total","processed","exported","additional","rounds","budget","cached","characters","reply_chars","sections","skipped","issues","dest","director") if k in state}
    if state.get("id"):summary["run"]=state["id"]
    return summary


def next_review(a,rid,wait=15):
    deadline=time.monotonic()+wait
    while True:
        state,work=active_run(a,rid)
        with mcp_jobs.LOCK:mcp_jobs.SEEN[a.out]=time.monotonic()
        result=run_summary(state)
        if state["state"]!="running":return result
        try:packet=editor.read(work/"chat-pending.json")
        except FileNotFoundError:packet=None
        if packet and not (work/("chat-answer-"+packet["request"]+".json")).exists():
            return {**result,**packet}
        if time.monotonic()>=deadline:return result
        time.sleep(.25)


def submit(a,rid,key,decision):
    state,work=active_run(a,rid)
    if not re.fullmatch("[0-9a-f]{32}",key) or not isinstance(decision,dict) or len(json.dumps(decision))>32000:
        raise ValueError("Invalid review decision.")
    answer=work/("chat-answer-"+key+".json")
    if answer.exists():
        if editor.read(answer)!=decision:raise ValueError("A different answer was already accepted.")
        return {"accepted":True,"request":key}
    if state["state"]!="running":raise ValueError("The run is no longer waiting.")
    try:pending=editor.read(work/"chat-pending.json")
    except FileNotFoundError:pending={}
    if key!=pending.get("request"):raise ValueError("That request expired. Call next_review.")
    if pending["kind"] in ("clips","repair","discover"):
        import low_credit
        low_credit.validate_answer(pending,decision)
    elif pending["kind"]=="topics":
        editor.topic_review.validate(decision,*pending["span"])
    elif pending["kind"]=="cover":
        if decision.get("action") not in ("keep","raise","lower","smaller","new_frame"):raise ValueError("Choose a valid cover action.")
    else:
        status=decision.get("status")
        if status not in ("pass","repair","hold"):raise ValueError("Choose pass, repair or hold.")
        if status=="pass" and not str(decision.get("title") or "").strip():raise ValueError("A pass needs a title.")
        if status=="hold" and not str(decision.get("reason") or "").strip():raise ValueError("Give the unresolved issue.")
        if status=="repair":
            ranges=decision.get("ranges")
            if not isinstance(ranges,list) or not ranges or not all(isinstance(p,list) and len(p)==2 and all(type(i) is int for i in p) and 0<=p[0]<=p[1] for p in ranges):
                raise ValueError("Use inclusive source-word index pairs.")
    editor.write(answer,decision)
    return {"accepted":True,"request":key}


def call(name,args,server):
    if name not in pt_mcp.TOOLS:raise ValueError("Unknown MCP tool.")
    if name in ("timeline","current_project"):
        with LOCK:active=current().copy()
        item=server.args_for(active["out"])
        if getattr(server,"batch_edit",None) and server.batch_edit.item_args(item.out):
            import batch_mcp
            key=handle(Path(item.out).parent)
            if name=="current_project":return batch_mcp.call(server,item,key)
            if args["project"]!=key:raise ValueError("The active batch changed.")
            result=batch_mcp.call(server,item,key,args["options"])
            if "item" in result and "revision" in result and args["options"].get("action","inspect")!="inspect":
                target=server.batch_edit.manifest(Path(item.out).parent.name)["items"][result["item"]]["out"]
                with LOCK:
                    for window in WINDOWS.values():
                        if window.get("out")==target:window["batch_update"]=result["revision"]
            return result
        if name=="timeline":raise ValueError("Focus Batch Tool or call edit_project.")
    if name in ("current_project","inspect_plan","start_edit","motion_requests","submit_motion","review_rules"):
        with LOCK:
            win=current().copy()
        a=server.args_for(win["out"]);project=handle(a.out)
        with mcp_jobs.LOCK:mcp_jobs.SEEN[a.out]=time.monotonic()
        if win.get("graphics_only"):
            if name=="current_project":return dict(project=project,recording=Path(a.out).name,graphics_only=True,plans=[],selected_plan=None,latest={})
            if name not in ("motion_requests","submit_motion"):raise ValueError("Open the original livestream for editing.")
        if name=="current_project":
            listing=intake.choices(a)
            options=[p for p in listing["options"] if not p.get("error")]
            chosen=next((p["id"] for p in options if p["id"]==win["plan"]),None)
            return {"project":project,"recording":listing["source"],"selected_plan":chosen,"plans":options,
                    "latest":run_summary(editor.status(a))}
        if name in ("motion_requests","submit_motion") and getattr(server,"batch_edit",None) and server.batch_edit.item_args(a.out):
            project=handle(Path(a.out).parent)
        if args["project"]!=project:raise ValueError("The active livestream changed. Call current_project again.")
        if name=="review_rules":
            state,work=active_run(a,args["run"])
            return {key:editor.read(work/(key+"-rules.json")) for key in ("review","discovery") if (work/(key+"-rules.json")).is_file()}
        if name in ("motion_requests","submit_motion"):return mcp_jobs.motions(a.out,args)
        plan=args["plan"]
        info=intake.inspect_plan(a,plan,win["mode"] if plan==win["plan"] else None)[0]
        routing=export_settings.resolve(export_settings.prefs("Clip Tool"),server.export_context({"out":a.out,"choice":plan,"mode":info["mode"]}))
        version=info["mode"]+"-"+info["version"]
        if name=="inspect_plan":
            return {"project":project,"plan":plan,"version":version,"mode":info["mode"],
                    "clips":info["rows"],"warnings":info["warnings"],"output_folder":routing["folder"],
                    "output_rule":routing["reason"],"director_rules":mcp_jobs.compact("editing",info["mode"])}
        if args["version"]!=version:raise ValueError("The plan changed. Inspect it again before starting.")
        dest=args.get("output_folder") or routing["folder"]
        if not dest:raise ValueError("Choose a folder in Clip Tool Export Settings or give the chat an output folder.")
        fresh_run=args.get("new_run_id","")
        if args.get("scope","full") not in ("full","plan_only"):raise ValueError("Choose full or plan_only.")
        discover=args.get("scope","full")!="plan_only"
        import low_credit
        options=low_credit.options(args)
        if len(fresh_run)>100:raise ValueError("Use a short unique ID for a fresh edit.")
        with server.LOCK,LOCK:
            fresh=current()
            if any(fresh[k]!=win[k] for k in ("out","plan","mode")):raise ValueError("The active project or plan changed. Inspect it again.")
            last=editor.status(a)
            if last and last.get("director")=="chat" and last.get("choice")==plan:
                job=editor.read(clip.pdir(a)/".editor-ai"/last["id"]/"job.json")
                if (not fresh_run or fresh_run==job.get("new_run_id")) and ("options" not in args or job.get("options")==options) and job.get("discover",False)==discover and job["version"]==info["version"] and job["mode"]==info["mode"] and Path(last["dest"]).parent==Path(dest):
                    return {"project":project,**run_summary(last)}
            if last.get("state")=="running":raise ValueError("Another run is active. Finish or stop it in Clip Tool first.")
            if intake.state(a).get("state")=="running":
                raise ValueError("Wait for the current Clip Tool setup job to finish before editing.")
            result=editor.action(a,{"action":"start","choice":plan,"mode":info["mode"],"version":info["version"],
                                    "dest":export_settings.destination(dest),"director":"chat","new_run_id":fresh_run,"discover":discover,"options":options})
            NOTICES[a.out]=result["id"]
            return {"project":project,**run_summary(result)}
    a=checked_project(args["project"],server.registry,server.args_for)
    if name=="next_review":return next_review(a,args["run"])
    with server.LOCK:
        state,work=active_run(a,args["run"])
        if name=="submit_review":return submit(a,args["run"],args["request"],args["decision"])
        if name=="resume_edit" and state["state"]=="done" and not state.get("issues"):return run_summary(state)
        result=editor.action(a,{"id":state["id"],"action":"cancel" if name=="stop_edit" else "resume"})
        if name=="resume_edit":
            with LOCK:NOTICES[a.out]=result["id"]
        return run_summary(result)


def http(h,server):
    host=h.headers.get("Host","")
    local=host in {f"{v}:{h.server.server_port}" for v in ("localhost","127.0.0.1","[::1]")}
    browser=h.path=="/api/mcp-window"
    if browser:authorized=h.headers.get("Origin")=="http://"+host
    else:
        try:authorized=not h.headers.get("Origin") and secrets.compare_digest(h.headers.get("Authorization",""),"Bearer "+pt_mcp.local_key())
        except OSError:authorized=False
    if not local or not authorized or h.headers.get_content_type()!="application/json":
        return h.send(403,{"error":"Open a Clip Tool project and connect from the installed local MCP bridge."})
    size=int(h.headers.get("Content-Length",0))
    if not 0<size<=128*1024:raise ValueError("Invalid MCP message size.")
    body=json.loads(h.rfile.read(size))
    if not browser and body.get("name")=="_connection":
        mcp_jobs.heartbeat(body.get("args"))
        return h.send(200,{"ready":True})
    result=presence(body,server.args_for) if browser else call(body["name"],body["args"],server)
    return h.send(200,result)
