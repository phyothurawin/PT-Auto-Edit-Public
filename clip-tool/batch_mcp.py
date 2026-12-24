"""The active Batch window grants access to just its own manifest."""
from pathlib import Path
import hashlib
import appearance_styles
import batch_edit as batch
import clip
from pt_shared.mcp_timeline import revision, require, check, slot, number, interval, pieces, extras, source_check


def version(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:24]


def listing(data):
    items=[]
    for i,row in enumerate(data["items"]):
        path=Path(row["out"])/"project.json"
        items.append(dict(item=i,name=row["name"],revision=version(path),
                          words=row["words"],export=row.get("export"),status=row.get("words_job")))
    return dict(items=items,batch_revision=revision([(r["name"],r["revision"]) for r in items]),
                busy=data["busy"],output=data.get("dest"),linked=data.get("linked_from"))


def call(server,a,project,o=None):
    if o and o.get("action") in ("pauses","frame"):
        with server.LOCK,batch.LOCK:
            row=slot(o["item"],batch.manifest(Path(a.out).parent.name)["items"])
            p=clip.load(batch.item_args(row["out"]))
            stamp=version(p.dir/"project.json")
        return dict(revision=stamp,**source_check(p,o,clip.flow(p,batch.CLIP),lambda:clip.words_of(p),lambda:clip.quiet_pauses(p)))
    with server.LOCK,batch.LOCK:
        bid=Path(a.out).parent.name
        data=batch.state(bid)
        if o is None:
            return dict(tool="Batch",project=project,recording=Path(clip.load(a)["source"]).name,
                        styles=appearance_styles.choices(),**({"composition":data["multi"]} if "multi" in data else {}),**listing(data))
        action=o.get("action","inspect")
        if action=="compose":
            import multi_timeline
            return multi_timeline.command(bid,o["options"])
        if action=="export" and "multi" in data:
            raise ValueError("Use compose with mode together or separate to export the timeline.")
        if action=="export":
            check(o,listing(data)["batch_revision"])
            indices=o["items"]
            require(isinstance(indices,list) and indices)
            for i in indices:
                row=slot(i,data["items"])
                if not row["words"] and batch.captions.style(clip.load(batch.item_args(row["out"])),batch.CLIP)["enabled"]:
                    raise ValueError("Transcribe first or disable captions before exporting.")
            return batch.launch(bid,"export",indices,o["dest"])
        i=o["item"]
        row=slot(i,data["items"])
        a=batch.item_args(row["out"])
        c=batch.CLIP
        p=clip.load(a)
        stamp=version(p.dir/"project.json")
        if action!="inspect":
            check(o,stamp)
            if action=="transcribe":
                if not row["words"]:batch.queue_words(bid,[i])
                return {"queued":not row["words"]}
            if data.get("linked_from") is not None:
                raise ValueError("Turn linked editing off before per-video MCP changes.")
            def apply(act,**fields):
                server.decide(a,dict(action=act,clip=c,**fields))
            if action in ("trim","cut"):
                pieces(clip.flow(p,c),o)
                if action=="trim":apply("set",seg=o["seg"],s=o.get("s"),e=o.get("e"))
                else:apply("cutmany",ranges=o["ranges"])
            elif action=="audio":
                require("gain" in o or "level" in o)
                if "level" in o:require(type(o["level"]) is bool)
                if "gain" in o:apply("vol",value=number(o["gain"],0,5))
                if "level" in o:apply("level-speech",enabled=o["level"])
            elif action=="blur":
                boxes=list(p["decisions"][c].get("blurs",[]))
                require(0<len(o["boxes"])<=50)
                for b in o["boxes"]:
                    x,y=[number(b[k],0,1) for k in ("x","y")]
                    boxes.append(dict(x=x,y=y,w=number(b["w"],.01,1-x),h=number(b["h"],.01,1-y),
                                      s=number(b["s"],1,100),timed=True,**interval(b,p["duration"])))
                apply("blurs",blurs=boxes)
            elif action=="style":
                require(o["name"] and not p["decisions"][c].get("appearance_locked"))
                apply("appearanceapply",name=o["name"],revision=o["style_revision"])
            elif action=="undo":apply("undo")
            else:raise ValueError("Unknown Batch action.")
            p=clip.load(a)
            stamp=version(p.dir/"project.json")
        d=p["decisions"][c]
        return extras(dict(item=i,name=row["name"],revision=stamp,segments=clip.flow(p,c),
                           gain=d.get("vol",1),level=d.get("level_speech",False),blurs=d.get("blurs",[]),
                           words_ready=row["words"],mode=p["mode"]),o,lambda:clip.words_of(p),p["mode"])
