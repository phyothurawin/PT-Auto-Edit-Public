"""Local MCP inbox for the editor panel and interactive motion requests."""
import hashlib
import json
import threading
import time
from uuid import uuid4
import clip
from pt_shared import editor_brain as brain

LOCK=threading.RLock()
PENDING={}
SEEN={}
SESSIONS={}


def connection_status(out):
    with LOCK:
        now=time.monotonic()
        for key,(stamp,_) in list(SESSIONS.items()):
            if now-stamp>15:del SESSIONS[key]
        return dict(clients=sorted({name for _,name in SESSIONS.values()}),
                    recent=now-SEEN.get(out,-1000)<90,
                    pending=sum(x["out"]==out for x in PENDING.values()))


def heartbeat(args):
    if not args:return
    key=args.get("session")
    name=args.get("client")
    if not isinstance(key,str) or len(key)!=32 or not isinstance(name,str) or not 1<=len(name)<=64:
        raise ValueError("Invalid MCP session.")
    with LOCK:
        if args.get("closed") is True:SESSIONS.pop(key,None)
        else:SESSIONS[key]=(time.monotonic(),name)
CACHE={}


def compact(task,mode,style="Auto"):
    with brain.LOCK:
        data=brain.load(brain.folder())
        brain.update(data)
        rules=brain.active(data)
    scope="Shorts" if mode=="vertical" else "Long clips"
    guide=brain.guide.value("editing_guide").split("\n## Browser AI workflow")[0]
    sections=guide.split("\n## ")
    relevant=["Universal rules","Titles","Audio and endings"] if task=="editing" else ["Universal rules"]
    if task=="motion":relevant=["Motion","Graphic"]
    lines=[]
    if task!="motion":
        lines.append(brain.guide.value("livestream_editor"))
        if task=="editing":lines.append(brain.guide.value("title"))
        if style!="Auto":
            for section in sections:
                if section.lstrip("# ").partition("\n")[0] in (style,"Style · "+style):
                    lines.extend(section.splitlines()[1:])
    for rule in reversed(list(rules.values())):
        if rule["scope"] not in ("All",scope,style) and style!="Auto":continue
        if rule["scope"] in ("Shorts","Long clips") and rule["scope"]!=scope:continue
        text=rule["text"]
        if task=="motion" and not any(w in text.lower() for w in ("graphic","motion","animation","color","brand","font","layout")):continue
        if task=="topics" and any(w in text.lower() for w in ("cover","font","frame","title")):continue
        lines.append("["+rule["scope"]+"] "+text)
    for section in sections:
        if section.lstrip("# ").startswith(tuple(relevant)):
            lines.extend(section.splitlines()[1:])
    result=[]
    seen=set()
    for line in lines:
        line=" ".join(line.split())
        key=brain.norm(line)
        if key and key not in seen and sum(map(len,result))+len(line)<3200:
            seen.add(key)
            result.append(line)
    return "\n".join(result)


def graphic(a,c,kind,prompt):
    p=clip.load(a)
    instructions=compact("motion",p["mode"])+"\n"+prompt
    key=hashlib.sha256(json.dumps([a.out,c,kind,instructions]).encode()).hexdigest()
    token=uuid4().hex
    event=threading.Event()
    with LOCK:
        if key in CACHE:return CACHE[key]
        if len(PENDING)>=8:raise ValueError("Finish the pending MCP graphics first.")
        PENDING[token]=dict(event=event,out=a.out,clip=c,kind=kind,instructions=instructions)
    try:
        if not event.wait(300):raise ValueError("Motion request expired. Ask your MCP agent to call motion_requests.")
        with LOCK:
            answer=PENDING[token]["answer"]
            if not answer:raise ValueError("Motion request cancelled.")
            if len(CACHE)>=64:CACHE.pop(next(iter(CACHE)))
            CACHE[key]=answer
            return answer
    finally:
        with LOCK:PENDING.pop(token,None)


def motions(out,args):
    with LOCK:
        if "request" not in args:
            return {"requests":[dict(request=k,clip=v["clip"],kind=v["kind"],instructions=v["instructions"])
                     for k,v in PENDING.items() if v["out"]==out and not v["event"].is_set()]}
        item=PENDING.get(args["request"])
        if not item or item["out"]!=out or item["event"].is_set():raise ValueError("Expired motion request.")
        answer=args["decision"].get("result")
        kind=item["kind"]
        if not isinstance(answer,{"brief":str,"beats":list,"design":dict}[kind]) or not answer:
            raise ValueError("Return result as brief text, beats array or design object.")
        item["answer"]=answer if kind=="brief" else json.dumps(answer,ensure_ascii=False)
        item["event"].set()
        return {"accepted":True}


def panel(h):
    import connect_chat
    host=h.headers.get("Host","")
    if (host not in {f"{x}:{h.server.server_port}" for x in ("localhost","127.0.0.1","[::1]")}
        or h.headers.get("Origin")!="http://"+host or h.headers.get_content_type()!="application/json"):
        return h.send(403,{"error":"Open the local editor."})
    size=int(h.headers.get("Content-Length",0))
    if not 0<size<=4096:raise ValueError("Invalid connection request.")
    body=json.loads(h.rfile.read(size))
    agent=body.get("agent")
    if body.get("action")=="connect":
        if agent not in ("codex","opencode","claude"):raise ValueError("Use manual MCP setup.")
        connect_chat.register(agent,h.server.server_port)
    cmd=connect_chat.COMMAND+([] if h.server.server_port==8765 else ["--port",str(h.server.server_port)])
    return h.send(200,dict(**connection_status(body.get("out")),
                           config={"mcpServers":{"pt-auto-edit":{"command":cmd[0],"args":cmd[1:]}}}))
