"""Use the recording times in a plan independently of its transcript or AI review."""
import json
import math

import clip
import spoken_links


def read(text):
    first,last = text.find("{"), text.rfind("}")
    try:
        plan = json.loads(text[first:last+1])
    except ValueError as exc:
        raise ValueError(f"Edit plan.json: {exc}") from None
    rows = plan.get("clips",plan) if isinstance(plan,dict) else None
    if not isinstance(rows,dict) or not rows:
        raise ValueError('Edit plan.json: provide a "clips" object containing timestamped segments.')
    return plan


def cuts(plan, project, *, mode=None):
    import broll
    source = plan.get("clips",plan)
    mode = mode or clip.plan_mode(plan,project["mode"])
    end = float(project["duration"])
    names, records, clean, issues = set(), {}, {}, []
    files = None
    skipped = [s for s in plan.get("skipped",[]) if isinstance(s,dict) and "what" in s and "reason" in s] if isinstance(plan.get("skipped"),list) else []
    for name,row in source.items():
        if name=="skipped" and "clips" not in plan:
            continue
        row = row if isinstance(row,dict) else {"segments":row}
        segments, normalized, flags = [], [], []
        raw = row.get("segments")
        for i,segment in enumerate(raw if isinstance(raw,list) else [],1):
            try:
                if not isinstance(segment,list):
                    raise ValueError()
                if len(segment)==2:
                    start,stop = segment
                    first=last=""
                else:
                    first,start,last,stop = segment
                start,stop = clip.to_sec(start),clip.to_sec(stop)
                if not (math.isfinite(start) and math.isfinite(stop)):
                    raise ValueError()
                s,e = round(max(0,start),3),round(min(end,stop),3)
                if s>=e:
                    raise ValueError()
            except (ValueError,TypeError,OverflowError):
                flags.append(f"Segment {i} has no playable time range.")
                continue
            if start<0 or stop>end:
                flags.append(f"Segment {i} was limited to the recording.")
            first,last = str(first or ""),str(last or "")
            segments.append(dict(s=s,e=e,first=first,last=last,i0=None,i1=None,flags=[]))
            normalized.append([first,s,last,e])
        if not segments:
            issues.append(f"{name}: no playable timestamp pairs.")
            skipped.append(dict(what=name,reason="No playable timestamp pairs."))
            continue
        title = str(row.get("title") or "")
        base = clip.safe_name(str((row.get("output_name") if mode=="landscape" else "") or title or name))
        unique=base
        n=1
        while unique.casefold() in names:
            n+=1
            unique=f"{base[:110]} ({n})"
        names.add(unique.casefold())
        if unique!=base:
            flags.append(f"Duplicate output name saved as {unique}.")
        tags = row.get("applied")
        record=dict(kind=str(row.get("kind") or ""),why=str(row.get("why") or ""),applied=tags if isinstance(tags,list) else [],
                    title=unique if mode=="vertical" else "", icon=str(row.get("icon") or ""),segments=segments,flags=flags,
                    needs_call=[],checked_cuts=[],plan_exact=True,plan_cuts=[[x["s"],x["e"]] for x in segments],
                    total=round(sum(x["e"]-x["s"] for x in segments),3))
        if "broll" in row:
            cards=[]
            entries=row["broll"]
            if isinstance(entries,list):
                if entries and files is None:
                    files = broll.assets()
                for j,card in enumerate(entries,1):
                    try: cards.extend(broll.plan_entries([card],files,mode))
                    except ValueError as exc: flags.append(f"B-roll {j} skipped. {exc}")
            else: flags.append("Skipped unreadable B-roll directions.")
            record["broll"]=cards
        clean[name]={**row,"segments":normalized,"title":record["title"],"applied":record["applied"],
                     "why":record["why"],"icon":record["icon"],"kind":record["kind"],
                     "needs_call":row.get("needs_call") if isinstance(row.get("needs_call"),list) else []}
        if "broll" in record: clean[name]["broll"]=record["broll"]
        records[name]=record
        if mode=="landscape" and unique!=name: record["output_name"]=unique
        issues.extend(f"{name}: {message}" for message in flags)
    if not records:
        raise ValueError("No playable timestamps in plan.json. "+(" ".join(issues[:3]) or "Enter a start and a later end within the recording."))
    normalized_plan={"clips":clean,"skipped":skipped}
    issues.extend(spoken_links.protect(project,records,mode,normalized_plan))
    if not records:raise ValueError("Every planned Short is inside a spoken link section. Choose other footage.")
    return records,normalized_plan,mode,issues


def editor_plan(a,text):
    p=clip.load(a)
    plan=read(text)
    records,clean,mode,warnings=cuts(plan,p)
    return plan,clean,mode,warnings
