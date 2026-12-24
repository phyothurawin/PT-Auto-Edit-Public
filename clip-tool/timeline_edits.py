"""Apply a timeline selection to an in-memory project. The caller commits one undo step."""
from copy import deepcopy
from uuid import uuid4

import clip
import motions
from screen_edit import number

GROUPS={"footage":"footage","view":"source_views","blur":"blurs","zoom":"screen_zooms","callout":"screen_callouts","motion":"motions"}
ASSEMBLED={"title","icon","captions","motion","broll"}


def apply(p,c,request,edit_broll):
    targets=request["targets"]
    if not isinstance(targets,list) or not targets:raise ValueError("Select a timeline layer first.")
    refs=list(dict.fromkeys((kind,str(uid)) for kind,uid in targets))
    if any(k not in GROUPS and k not in ASSEMBLED for k,_ in refs):raise ValueError("Choose editable layers from the current clip.")
    op=request["op"]
    if op not in ("start","end","remove","move","snapstart","snapend","range","cut"):raise ValueError("Unknown timeline edit.")
    parts=clip.eff_segs(p,c)
    if not parts:raise ValueError("Keep a segment first.")
    total=sum(b-a for a,b in parts)
    edited=request.get("clock")=="edited"
    if edited and any(k not in ASSEMBLED for k,_ in refs):raise ValueError("This layer uses source time.")
    limit=total if edited else p["duration"]
    t=number(request["time"],0,limit)
    t2=number(request.get("other",t),0,limit)
    frame=1/max(1,p["fps"])
    d=p["decisions"].setdefault(c,{})
    resolved_broll={r["key"]:r for r in clip.broll_of(p,c,include_hidden=True)} if any(k=="broll" for k,_ in refs) else {}
    resolved_motion={r["id"]:r for r in clip.clip_motions(p,c)} if any(k=="motion" for k,_ in refs) else {}
    words=(clip.words_of(p) or []) if op.startswith("snap") else []
    if op.startswith("snap") and not words:raise ValueError("Prepare the word transcript first.")
    # Positional blur indices are interpreted against the pre-edit collection.
    blurrows=list(d.get("blurs",[]))
    manual_rows=list(p.get("broll_add",{}).get(c,[]))
    chosen=[]
    for kind,uid in refs:
        if kind=="icon" and op=="remove":
            d["icon"]="none";continue
        if kind=="icon":
            if ("title","") in refs:continue
            kind="title"
        group=GROUPS.get(kind)
        rows=d.get(group,[]) if group else []
        row=None
        if kind=="blur":
            row=blurrows[int(uid)] if uid.isdigit() and int(uid)<len(blurrows) else None
        elif group:row=next((r for r in rows if r["id"]==uid),None)
        if group and row is None:raise ValueError("A selected layer changed. Select it again.")
        if kind=="broll":
            shot=resolved_broll.get(uid)
            if not shot:raise ValueError("The selected B-roll is unavailable.")
            # Resolve a fresh manual index after another selected shot was removed.
            if shot.get("manual"):
                shot={**shot,"manual_id":next(i for i,r in enumerate(p["broll_add"][c]) if r is manual_rows[shot["manual_id"]])}
        if op=="remove":
            if group:rows.pop(next(i for i,existing in enumerate(rows) if existing is row))
            elif kind=="title":d["card"]=False
            elif kind=="captions":d.setdefault("caption",{})["enabled"]=False
            else:edit_broll(p,c,shot)
            continue
        if kind in ASSEMBLED:
            lower,upper=0,total
        else:lower,upper=min(a for a,_ in parts),max(b for _,b in parts)
        if kind=="broll": start,end=shot["t"],shot["t"]+shot["dur"]
        elif kind=="motion":
            item=resolved_motion.get(uid,{})
            if not item.get("span"):raise ValueError("This motion has no editable time range.")
            start,end=item["span"]
        elif kind=="title":
            start=d.get("cardstart",0);end=min(total,start+(d.get("cardsec") or total))
        elif kind=="captions":start,end=d.get("caption_span",[0,total])
        elif kind=="blur":start,end=row.get("t0",lower),row.get("t1",upper)
        else:start,end=row["start"],row["end"]
        def clock(v):
            return motions.edited_at(parts,v,near=start,snap=True)[0] if kind in ASSEMBLED and not edited else v
        if kind in ASSEMBLED and not edited and op in ("start","end","cut","range") and any(
                not any(a-1e-7<=v<=b+1e-7 for a,b in parts) for v in (t,t2)):
            raise ValueError("Place the playhead inside a kept section of the clip.")
        at,other=clock(t),clock(t2)
        minimum=min(end-start,.12 if kind in ("zoom","callout") else max(.04,frame) if kind in ("footage","view") else frame)
        if op in ("start","end","range"):
            spans=[(at,end) if op=="start" else (start,at) if op=="end" else tuple(sorted((at,other)))]
        elif op.startswith("snap"):
            edge=0 if op=="snapstart" else 1
            candidates=[clock(word[1+edge]) for word in words if any(a<=word[1+edge]<=b for a,b in parts)]
            if not candidates:raise ValueError("No word boundary in this clip.")
            point=min(candidates,key=lambda v:abs(v-(start,end)[edge]))
            spans=[(point,end) if edge==0 else (start,point)]
        elif op=="move":
            delta=other-at
            spans=[(start+delta,end+delta)]
        else:
            cut_from,cut_to=sorted((at,other))
            if cut_to<=start or cut_from>=end or cut_from==cut_to:raise ValueError("Mark a range inside the selected layers.")
            spans=[(a,b) for a,b in [(start,min(end,cut_from)),(max(start,cut_to),end)] if b-a>=minimum-1e-6]
        spans=[(round(a,6),round(b,6)) for a,b in spans]
        if any(a<lower-.0001 or b>upper+.0001 or b-a<minimum-.0001 for a,b in spans):
            raise ValueError("This edit would put a selected layer outside the clip or past its opposite edge.")
        if kind in ("title","captions"):
            gapkey=kind+"_gaps"
            if not spans:
                if kind=="title":d["card"]=False
                else:d.setdefault("caption",{})["enabled"]=False
                continue
            a,b=spans[0][0],spans[-1][1]
            gaps=d.get(gapkey,[])
            if op=="move":gaps=[[s+a-start,e+a-start] for s,e in gaps]
            if len(spans)>1:gaps=[*gaps,[spans[0][1],spans[1][0]]]
            d[gapkey]=[[max(s,a),min(e,b)] for s,e in gaps if max(s,a)<min(e,b)]
            if kind=="title":d.update(cardstart=a,cardsec=b-a)
            else:d["caption_span"]=[a,b]
            chosen.append([kind,""]);continue
        if kind=="broll":
            bg=d.get("broll_backgrounds",{}).get(uid)
            pos=d.get("broll_positions",{}).get(uid)
            grade=d.get("layer_grades",{}).get("broll/"+uid)
            edit_broll(p,c,shot)
            for i,(a,b) in enumerate(spans):
                key=uid[7:] if uid.startswith("manual:") and not i else uuid4().hex
                source=clip.clip_source_at(parts,a)
                offset=shot.get("source_start",0)+(0 if op=="move" else a-start)
                from broll import seconds
                offset=offset%max(.01,seconds(shot["file"]))
                p.setdefault("broll_add",{}).setdefault(c,[]).append(dict(id=key,file=shot["file"],src=source,t=a,dur=b-a,source_start=offset))
                key="manual:"+key
                if bg:d.setdefault("broll_backgrounds",{})[key]=bg
                if pos:d.setdefault("broll_positions",{})[key]=pos
                if grade:d.setdefault("layer_grades",{})["broll/"+key]=grade
                chosen.append([kind,key])
            continue
        index=next(i for i,existing in enumerate(rows) if existing is row);new=[]
        for i,(a,b) in enumerate(spans):
            value=deepcopy(row)
            if i and kind!="blur":value["id"]=uuid4().hex
            if kind=="motion":
                value.update(timing=[a,b],atSource=motions.timeline_parts(parts,a,b)[0][0],wordIds=item["boundIds"])
            elif kind=="blur":
                value.update(timed=True,t0=a,t1=b)
                if op=="move" and value.get("motion"):value["motion"]=[[v+a-start,x,y] for v,x,y in value["motion"]]
            else:
                value.update(start=a,end=b)
                if kind=="footage" and value.get("duration") and op!="move":
                    value["offset"]=(row["offset"]+a-start)%row["duration"]
                if kind=="view":
                    if start!=a:value["follow_start"]=False
                    if end!=b:value["follow_end"]=False
            if i and kind in ("callout","motion"):
                grades=d.get("layer_grades",{})
                if kind+"/"+uid in grades:grades[kind+"/"+value["id"]]=deepcopy(grades[kind+"/"+uid])
            new.append(value)
            if kind!="blur":chosen.append([kind,value["id"]])
            else:chosen.append([kind,value])
        rows[index:index+1]=new

    if any(k=="zoom" for k,_ in refs):
        last_end=-1
        for row in sorted(d.get("screen_zooms",[]),key=lambda r:r["start"]):
            if row["start"]<last_end-.0001:raise ValueError("Screen zooms cannot overlap.")
            last_end=row["end"]
    if op == "move":
        for kind,uid in chosen:
            if kind != "footage":continue
            insert=next(r for r in d["footage"] if r["id"]==uid)
            visible=[(a,b) for a,b in parts if a<insert["end"] and b>insert["start"]]
            if insert.get("target")=="screen":
                visible=[(max(a,v["start"]),min(b,v["end"])) for a,b in visible
                         for v in d.get("source_views",[]) if v["kind"]=="screen" and not v.get("hidden")]
            if not any(max(a,insert["start"])<min(b,insert["end"]) for a,b in visible):
                raise ValueError("Drop the footage inside a visible part of its track.")
    if any(k=="broll" for k,_ in chosen):
        visible={r["key"] for r in clip.broll_of(p,c,include_hidden=True)}
        if (set(resolved_broll)-{uid for k,uid in refs if k=="broll"} | {uid for k,uid in chosen if k=="broll"})-visible:
            raise ValueError("This edit would overlap another B-roll shot.")
    return [[k,str(next(i for i,v in enumerate(d["blurs"]) if v is uid)) if k=="blur" else uid] for k,uid in chosen]
