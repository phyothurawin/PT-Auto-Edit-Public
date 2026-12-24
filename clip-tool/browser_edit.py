"""Clip Tool's visible Browser AI workspace. Requests run inside the project write lock."""
import copy
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
import time
from urllib.parse import urlencode

import clip
import browser_covers
import ai_workspace
import smart_cover
import local_audio_analysis as audio
import spoken_links
from pt_shared import editor_instructions as instructions

TASK = "editing_guide"
STYLES = ["Q&A Shorts","AI Masterclass","Tool Deep Dive"]


def styles(markdown):
    return STYLES + [s.strip() for s in re.findall(r"^## Style · (.+)$",markdown,re.M) if s.strip()]


def suggestion(text):
    text = text.casefold()
    if re.search(r"hot seat|tell (?:me|us) about your business|my question (?:is|for)|what (?:do|would) you recommend", text):
        return STYLES[0]
    if (len(re.findall(r"\b(?:grok ?bot|orca)\b", text)) >= 2 or
            len(re.findall(r"\b(?:click|sidebar|button|settings|dashboard)\b",text)) >= 3):
        return STYLES[2]
    return STYLES[1]


def guide(b):
    if b["action"] == "save-guide":
        draft = b.get("text")
        if not isinstance(draft,str) or not all("\n## "+label+"\n" in draft for label in
                ["Universal rules",*STYLES,"Titles","Audio and endings","Browser AI workflow","Audit history"]):
            raise ValueError("Keep all built-in headings. Use Restore defaults to see the original sections.")
        if len(set(styles(draft))) != len(styles(draft)):
            raise ValueError("Give each custom style a unique name.")
        return instructions.save(TASK,draft,b.get("revision"))
    return instructions.describe(TASK)


def blocked(p,c):
    d = p["decisions"].get(c,{})
    if d.get("appearance_locked") or d.get("locked"):
        return "Locked"
    if not d.get("include",True):
        return "Excluded"
    return ""


def digest(p):
    h = hashlib.sha256((p.dir/"project.json").read_bytes())
    for path in (p.dir/".cache"/"words.json",audio.location(p),p.dir/"plan.json"):
        h.update(str(spoken_links.stamp(path)).encode())
    h.update(audio.stamp(p).encode())
    return h.hexdigest()


def text(words, lo, hi):
    return " ".join(w[0].strip() for w in words[max(0,lo):hi+1])


def nearby(words, lo, hi):
    return dict(before=text(words,lo-18,lo-1), kept=text(words,lo,hi), after=text(words,hi+1,hi+18))


def transcript(p):
    edits = p.get("caption_edits",{})
    return [(edits.get(str(i),w),s,e) for i,(w,s,e) in enumerate(clip.words_of(p) or [])]


def word_page(words, evidence, first, last):
    # Keep speech first. Show audio detail on the available cut points.
    rows = []
    for i in range(max(first,0),min(last+1,len(words))):
        w,s,e = words[i]
        line = f"{i} {s:.3f}–{e:.3f} {w.strip()}"
        gap = evidence.after(i)
        if gap:
            line += f" | gap {gap['gap_ms']} ms · out {gap['out']}"
            if gap["rising"]:
                line += " · rising"
        rows.append(line)
    return "\n".join(rows)


def packet(p,n,words,evidence):
    c = list(p["resolved"])[n-1]
    record = p["resolved"][c]
    parts,kept = [],[]
    cuts = clip.eff_segs(p,c)
    for start,end in cuts:
        selected = [i for i,(_,s,e) in enumerate(words) if start <= (s+e)/2 < end]
        if not selected:
            parts.append(dict(source=[start,end],issue="No timed words in this part"))
            continue
        lo,hi = selected[0],selected[-1]
        kept.append(text(words,lo,hi))
        pause = evidence.after(hi)
        parts.append(dict(source=[start,end],ids=[lo,hi],before=text(words,lo-18,lo-1),
                          after=text(words,hi+1,hi+18),pause=pause,
                          in_gap=bool(pause and pause["quiet"][0] <= end <= pause["quiet"][1]),
                          options=[(i,words[i][0],gap["gap_ms"]) for i in range(max(lo,hi-25),min(hi+51,len(words)))
                                   if (gap:=evidence.after(i)) and gap["gap_ms"]>=120]))
    sec = round(sum(e-s for s,e in cuts),3)
    return dict(number=n,title=clip.raw_name(p,c),state=blocked(p,c),seconds=sec,
                room=round(60-sec,3) if p["mode"]=="vertical" else None,
                speech=" / ".join(kept),suggestion=suggestion(" ".join(kept)),parts=parts,
                notes=record.get("needs_call",[]),why=record.get("why",""))


def validate_cut(p,n,row,words,evidence):
    key = list(p["resolved"])[n-1]
    ranges = row.get("ranges")
    title = row.get("title")
    if not isinstance(title,str) or not any(ch.isalnum() for ch in title):
        raise ValueError("Supply a title.")
    title = " ".join(title.split())
    short = p["mode"]=="vertical"
    if len(title)>120 or (short and len(title.split())>8) or PureWindowsPath(clip.safe_name(title)).is_reserved():
        raise ValueError("Use a usable title of up to eight words for Shorts and 120 characters overall.")
    if not isinstance(ranges,list) or not 1<=len(ranges)<=100:
        raise ValueError("Give the kept inclusive word pairs in playback order.")
    if not isinstance(row.get("payoff"),str) or not row["payoff"].strip():
        raise ValueError("Identify the answer or demonstrated result.")
    parts,report,warnings = [],[],[]
    for k,pair in enumerate(ranges):
        if (not isinstance(pair,list) or len(pair)!=2 or any(type(i)!=int for i in pair)
                or not 0<=pair[0]<=pair[1]<len(words)):
            raise ValueError("Unknown source word IDs. Read the numbered words first.")
        lo,hi = pair
        pause = evidence.after(hi)
        last = k==len(ranges)-1
        if last and (not pause or pause["gap_ms"] < 120):
            raise ValueError(f"No measured pause of 120 ms or longer after word {hi}. Inspect nearby full endings.")
        if last and re.sub(r"[^a-z]","",words[hi][0].lower()) in {"and","because","but","or","the","a","an","if","then","until","unless","which"}:
            raise ValueError("The last phrase appears unfinished. Read the next sentence.")
        if pause and (pause["rising"] or pause["gap_ms"]<200):
            warnings.append(f"Check the next phrase after word {hi}. Pitch rose or the pause was brief.")
        if not pause:
            warnings.append(f"Tight join after word {hi}. Listen for clipped syllables.")
        start = evidence.start(lo)
        if (pause and pause.get("realigned")) or start<words[lo][1]-.22:
            warnings.append(f"Audio differs from word timing at {lo}–{hi}. Listen in Audio Review before saving.")
        end = pause["out"] if pause else round(words[hi][2],3)
        if (not 0<=start<end<=evidence.duration or (lo and words[lo-1][2]>start+.001)
                or (hi+1<len(words) and words[hi+1][1]<end-.001)):
            raise ValueError(f"Word boundary {lo}–{hi} falls outside the audio or overlaps speech. Adjust it.")
        if any(start<x["e"] and end>x["s"] for x in parts):
            raise ValueError("Overlapping cuts would repeat speech.")
        # i0 and i1 are SRT indices, never Whisper IDs.
        parts.append(dict(s=start,e=end,i0=None,i1=None,flags=[],first=text(words,lo,min(lo+5,hi)),
                          last=text(words,max(lo,hi-5),hi)))
        report.append(dict(ids=pair,seconds=[start,end],pause=pause,**nearby(words,lo,hi)))
    total = round(sum(x["e"]-x["s"] for x in parts),3)
    if (short and not 15<total<60) or (not short and total<=180):
        raise ValueError(f"{total:g}s after snapping. Shorts must be over 15 and under 60 seconds. Long clips must exceed 180.")
    cuts = [[s["s"],s["e"]] for s in parts]
    record = dict(segments=parts,total=total,checked_cuts=cuts,plan_exact=True,flags=[],needs_call=[])
    if short:
        checked = {key:copy.deepcopy(record)}
        spoken_links.protect(p,checked,p["mode"],{"clips":{},"skipped":[]})
        if key not in checked or checked[key]["needs_call"] or checked[key]["checked_cuts"]!=cuts:
            raise ValueError("Spoken link cue inside the proposed cut. Inspect the source and exclude it.")
    return record,dict(number=n,title=title,seconds=total,payoff=row["payoff"][:600],
                       speech=" / ".join(x["kept"] for x in report),parts=report,warnings=warnings)


def check_group(p,rows,scope,words,evidence,style,options):
    if not isinstance(rows,list) or not rows:
        raise ValueError("Enter a JSON array of decisions.")
    results,changes,errors = [],{},[]
    names = list(p["resolved"])
    for row in rows:
        n = row.get("number") if isinstance(row,dict) else None
        if type(n)!=int or n not in scope or n in changes:
            raise ValueError("Use each selected clip number at most once.")
        c = names[n-1]
        if blocked(p,c):
            raise ValueError(f"Clip {n} is locked or excluded.")
        if row.get("style",style) not in options:
            raise ValueError("Select a listed style for each clip.")
        try:
            record,report = validate_cut(p,n,row,words,evidence)
        except ValueError as exc:
            errors.append(f"Clip {n} · {exc}")
            continue
        changes[n] = (record,report)
        results.append(report)
    if errors:
        raise ValueError("\n".join(errors))
    for n,(record,report) in changes.items():
        for i,c in enumerate(names,1):
            if i==n or blocked(p,c)=="Excluded":
                continue
            title = changes[i][1]["title"] if i in changes else clip.raw_name(p,c)
            if clip.safe_name(report["title"]).casefold()==clip.safe_name(title).casefold() or clip.tkey(report["title"])==clip.tkey(title):
                raise ValueError(f"Clips {i} and {n} have the same title or output name.")
            other = changes[i][0]["checked_cuts"] if i in changes else clip.eff_segs(p,c)
            shared = sum(max(0,min(b,d)-max(a,h)) for a,b in record["checked_cuts"] for h,d in other)
            if shared >= .98*report["seconds"]:
                raise ValueError(f"Clip {n} repeats the same footage already used in clip {i}.")
            if shared>=1:
                report["warnings"].append(f"Shares {shared:.1f}s with clip {i}. Check for a repeated lesson.")
    return changes,results


def apply(p,changes):
    keys = list(p["resolved"])
    for n,(record,report) in changes.items():
        key = keys[n-1]
        current = p["resolved"][key]
        old = clip.raw_name(p,key)
        decision = p["decisions"].setdefault(key,{})
        title = report["title"]
        if old!=title:
            cover = decision.get("cover",{})
            automatic = cover.get("snapshot") and decision.get("generated_cover_snapshot")==cover["snapshot"]
            if clip.short_covers.exists(decision) and not automatic and not cover.get("text"):
                decision["cover"] = dict(cover,text=old,text_source="custom")
            decision["title" if p["mode"]=="vertical" else "name"] = title
        for prop in ("nudge","removed","approved","approved_cuts","frame_link_cut"):
            decision.pop(prop,None)
        current.pop("spoken_link_review",None)
        current.update(record)
        current["browser_review"] = dict(payoff=report["payoff"],warnings=report["warnings"])


def history(server,a,p,clip_name):
    return clip_name,copy.deepcopy(p["resolved"]),server.strip_dec(p["decisions"])


def occupied(p):
    # Reserve excluded and locked clips as well, so discovery cannot reintroduce them.
    spans=[]
    for a,b in sorted(pair for c in p["resolved"] for pair in clip.eff_segs(p,c)):
        if spans and a<=spans[-1][1]:
            spans[-1][1]=max(b,spans[-1][1])
        else:spans.append([a,b])
    return spans


def unused(p,words):
    spans=occupied(p)
    blocks=[]
    j=0
    for i,(_,a,b) in enumerate(words):
        while j<len(spans) and spans[j][1]<=a:j+=1
        if j<len(spans) and spans[j][0]<b:continue
        if not blocks or blocks[-1][1]!=i-1 or blocks[-1][2]!=j or i-blocks[-1][0]>=250:
            blocks.append([i,i,j])
        else:blocks[-1][1]=i
    return [dict(first=i,last=k,start=words[i][1],end=words[k][2],speech=text(words,i,k))
            for i,k,_ in blocks]


def new_group(server,p,rows,words,evidence,style,options):
    if not isinstance(rows,list) or not 1<=len(rows)<=5:
        raise ValueError("Propose one to five new clips.")
    draft=copy.deepcopy(p)
    numbered=[]
    additions={}
    for row in rows:
        if not isinstance(row,dict) or set(row)-{"title","ranges","payoff","style"}:
            raise ValueError("New clips use title, ranges, payoff and optional style. Omit existing clip numbers.")
        key=server.new_name(draft,"AI clip "+str(len(draft["resolved"])+1))
        record=dict(kind="short" if p["mode"]=="vertical" else "long",applied=[],segments=[],
                    why="Created by Browser AI",title=key,output_name=key)
        draft["resolved"][key]=record
        draft["decisions"][key]={"include":True}
        additions[key]=record
        numbered.append(dict(row,number=len(draft["resolved"])))
    changes,reports=check_group(draft,numbered,[r["number"] for r in numbered],words,evidence,style,options)
    reserved=occupied(p)
    titles=[(i,clip.raw_name(p,c)) for i,c in enumerate(p["resolved"],1)]
    for n,(record,report) in changes.items():
        parts=record["checked_cuts"]
        reused=sum(max(0,min(b,y)-max(a,x)) for a,b in parts for x,y in reserved)
        if reused>=report["seconds"]*.98:
            raise ValueError(f"Clip {n} repeats footage already covered. Find a distinct unused passage.")
        if reused>=.1:
            report["warnings"].append(f"Review {reused:.1f}s of reused footage. Keep only necessary context.")
        draft["resolved"][list(draft["resolved"])[n-1]].update(record)
        reserved=occupied(draft)
        title=report["title"]
        terms=set(re.findall(r"\w+",title.lower()))
        for i,old in titles:
            if clip.tkey(title)==clip.tkey(old) or clip.safe_name(title).casefold()==clip.safe_name(old).casefold():
                raise ValueError(f"Clip {n} duplicates the title of clip {i}.")
            other=set(re.findall(r"\w+",old.lower()))
            if len(terms&other)>=2 and len(terms&other)>=.6*len(terms|other):
                report["warnings"].append(f"Similar title to clip {i}. Verify a distinct takeaway.")
        titles.append((n,title))
        additions[list(draft["resolved"])[n-1]].update(title=title,output_name=clip.safe_name(title),why=report["payoff"])
    return draft,additions,changes,reports


def commit(server,a,p,b,changes,rev,additions=None):
    running = server.EXPORTS.get(a.out,{})
    if running.get("timer") or (running.get("proc") and running["proc"].poll() is None):
        raise ValueError("Wait for the current export to finish.")
    session = b.get("session")
    if not isinstance(session,str) or not re.fullmatch("[a-f0-9-]{32,36}",session):
        raise ValueError("Open Browser AI again.")
    backup = p.dir/"backups"/("browser-"+session+".json")
    previous = json.loads(backup.read_bytes()) if backup.is_file() else None
    if previous and previous["latest"]!=rev:
        raise ValueError("Another edit was saved. Start a new session to protect that edit.")
    undo = b["action"]=="undo"
    old = history(server,a,p,next(iter(p["resolved"])))
    if undo:
        if not previous:
            raise ValueError("No Browser AI session to undo.")
        p.update(previous["before"])
    else:
        if previous is None:
            previous = dict(before=copy.deepcopy({k:p[k] for k in ("resolved","decisions")}),latest=rev)
            backup.parent.mkdir(exist_ok=True)
            with backup.open("x",encoding="utf-8") as f:
                json.dump(previous,f)
        for key,record in (additions or {}).items():
            p["resolved"][key]=record
            p["decisions"][key]={"include":True}
        apply(p,changes)
        browser_covers.record(previous,p,changes,b["check"])
    if digest(p)!=rev:
        raise ValueError("The project changed. Refresh and check again.")
    clip.save(a,p)
    if undo:
        backup.rename(backup.with_suffix(".undone.json"))
    else:
        previous["latest"] = digest(p)
        tmp = backup.with_suffix(".tmp")
        tmp.write_text(json.dumps(previous),encoding="utf-8")
        tmp.replace(backup)
        browser_covers.schedule(server,a,session,previous)
    server.UNDO.setdefault(a.out,[]).append(old)
    server.REDO.setdefault(a.out,[]).clear()


def ring_bell():
    """Run on the local HTTP request thread, outside the project lock."""
    if sys.platform!="win32":return {"played":False}
    try:
        import winsound
        sound = Path(__file__).with_name("Microwave.wav")
        winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
        return {"played":True}
    except (ImportError,RuntimeError,OSError):
        return {"played":False}


def request(server,b):
    from pt_shared import editor_brain
    action = b["action"]
    if action.startswith("brain-"):return editor_brain.request(server,b)
    if action.startswith("workspace-"):
        return ai_workspace.request(server,b)
    if action in ("cover-setting","save-cover-setting"):
        if action=="save-cover-setting":smart_cover.set_auto(b.get("enabled"))
        return {"enabled":smart_cover.auto_enabled()}
    if action in ("guide","save-guide"):
        return guide(b)
    a = server.args_for(b["out"])
    if not (clip.pdir(a)/"project.json").is_file():
        raise ValueError("Open a project first.")
    p = clip.load(a)
    if p.get("batch") or p.get("editor_ai_copy"):
        raise ValueError("Choose an original Clip Tool project.")
    if action in ("final-checks","final-check","stop-covers"):
        return browser_covers.handle(server,a,p,b)
    if action=="open":
        if not p.get("resolved"):
            raise ValueError("Use Cut the clip to load your plan into the timeline first.")
        query = urlencode(dict(out=a.out,browserAI=1,editorClip=b.get("clip","")))
        url = "http://localhost:"+str(b["_port"])+"/?"+query
        if sys.platform=="win32":
            import desktop
            try:
                subprocess.Popen([desktop.browser(),"--new-tab",url])
                return {"opened":True}
            except (OSError,RuntimeError):
                pass
        return {"path":"/?"+query}
    state = audio.status(p,action)
    words = transcript(p)
    if action in ("analyze","cancel","status"):
        return dict(audio=state,words=len(words),running=server.word_job_running(a),
                    styles=styles(instructions.value(TASK)) if action=="status" else None)
    if not p.get("resolved"):
        raise ValueError("Load clips into the timeline first.")
    if action=="undo":
        commit(server,a,p,b,None,digest(p))
        return {"saved":True}
    if not words or state["state"]!="ready" or server.word_job_running(a):
        raise ValueError("Ask the user to prepare the missing Transcript or Audio Analysis first.")
    evidence = audio.Evidence(audio.result(p),words,p["duration"])
    guide_text = instructions.value(TASK)
    front,sep,audit=guide_text.partition("\n## Audit history")
    guide_text=front+editor_brain.context()+sep+audit
    rev = digest(p)
    packet_id = hashlib.sha256((browser_covers.packet_revision(a,rev)+guide_text).encode()).hexdigest()
    if action not in ("read","discover") and b.get("revision")!=packet_id:
        raise ValueError("The timeline, guide or source changed. Read the clips again.")
    if action=="search":
        query = str(b.get("query","")).strip().casefold()
        if not query:
            raise ValueError("Enter a word, phrase or #word ID.")
        if re.fullmatch(r"#\d+",query):
            i = int(query[1:])
            if i>=len(words):
                raise ValueError("Word ID is outside this recording.")
            return {"results":word_page(words,evidence,i-40,i+79)}
        spans = []
        for i,w in enumerate(words):
            if query.split()[0] in w[0].casefold() and query in text(words,i,i+len(query.split())-1).casefold():
                spans.append(f"#{i} · {w[1]:.2f}s · "+text(words,i-9,i+17))
        return {"results":"\n".join(spans) or "No matching words."}
    if action=="gap-words":
        first,last=b.get("first"),b.get("last")
        if type(first)!=int or type(last)!=int or not 0<=first<=last<len(words) or last-first>=250:
            raise ValueError("Choose a visible passage.")
        return {"results":word_page(words,evidence,first,last)}
    if action=="discover":
        return dict(revision=packet_id,mode=p["mode"],styles=styles(guide_text),gaps=unused(p,words),
                    rules=guide_text.split("\n## Audit history")[0],
                    list=[f"{i}. {clip.raw_name(p,c)} {blocked(p,c)}".strip() for i,c in enumerate(p["resolved"],1)])
    if action in ("check-new","apply-new"):
        style=b.get("style","Auto")
        draft,additions,changes,reports=new_group(server,p,b.get("rows"),words,evidence,style,styles(guide_text)+["Auto"])
        proof=hashlib.sha256(json.dumps(["create",packet_id,style,b["rows"]],sort_keys=True).encode()).hexdigest()
        if action=="check-new":
            browser_covers.warm(server,a,draft,changes,proof)
        else:
            if b.get("check")!=proof:raise ValueError("Check these exact new clips before adding them.")
            commit(server,a,p,b,changes,rev,additions)
        return dict(check=proof,reports=reports,saved=action=="apply-new",**(ai_workspace.after_check(p,b,proof) if action=="check-new" else {}))
    scope = b.get("scope")
    if (not isinstance(scope,list) or not 1<=len(scope)<=5 or
            any(type(n)!=int or not 1<=n<=len(p["resolved"]) for n in scope) or len(set(scope))!=len(scope)):
        raise ValueError("Choose one to five distinct clip numbers.")
    if action=="words":
        row = packet(p,scope[0],words,evidence)
        return {"results":"\n\n".join(word_page(words,evidence,x["ids"][0]-16,x["ids"][1]+20)
                          for x in row["parts"] if "ids" in x)}
    options = styles(guide_text)
    if action=="read":
        return dict(revision=packet_id,mode=p["mode"],styles=options,words=len(words),
                    list=[f"{i}. {clip.raw_name(p,c)} {blocked(p,c)}".strip() for i,c in enumerate(p["resolved"],1)],
                    suggested=suggestion(text(words,0,len(words)-1)),
                    rules=guide_text.split("\n## Audit history")[0],
                    rows=[packet(p,n,words,evidence) for n in scope])
    if action not in ("check","apply"):
        raise ValueError("Unknown workspace action.")
    style = b.get("style","Auto")
    changes,reports = check_group(p,b.get("rows"),scope,words,evidence,style,options+["Auto"])
    proof = hashlib.sha256(json.dumps([packet_id,style,scope,b["rows"]],sort_keys=True).encode()).hexdigest()
    if action=="check":
        browser_covers.warm(server,a,p,changes,proof)
    if action=="apply":
        if b.get("check")!=proof:
            raise ValueError("Check this exact group before applying.")
        commit(server,a,p,b,changes,rev)
    return dict(check=proof,reports=reports,saved=action=="apply",**(ai_workspace.after_check(p,b,proof) if action=="check" else {}))


# PT_EDITOR_BRAIN_V1


# PT_BROWSER_MP3_V1
