"""On-device cut audit. All times are source seconds, never SRT cue numbers."""
import bisect
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import threading
import uuid

import numpy as np
import source_waveform as waveform

VERSION = 1
GUARD = threading.RLock()
JOBS = {}
REPORTS = {}
PENDING = "Timeline, words or recording changed. Scan again."
DANGLING = set("a an the and or but so because if unless when until while which that with your my their to of for from then into".split())


def fingerprint(p):
    files = [Path(p["source"]), p.dir/"project.json", p.dir/".cache"/"words.json",
             p.dir/".cache"/"browser-audio.json"]
    if p.get("audio"):
        files.append(Path(p["audio"]))
    stamps = [waveform.identity(f) if f.is_file() else None for f in files]
    return hashlib.sha256(json.dumps([VERSION, stamps]).encode()).hexdigest()


def guard(p, key):
    d = p.get("decisions", {}).get(key, {})
    if d.get("appearance_locked") or d.get("locked"):
        return "Locked"
    if d.get("approved") is True or d.get("approved_cuts"):
        return "Approved"
    if d.get("approved") is False:
        return "Rejected"
    if not d.get("include", True):
        return "Excluded"
    if p["resolved"][key].get("spoken_link_review"):
        return "Spoken link review"
    if d.get("frame_link_cut"):
        return "Frame-accurate edit"
    return ""


def snapshot(p, current, scope):
    import clip
    if p.get("batch") or p.get("editor_ai_copy"):
        raise ValueError("Open a Clip Tool project.")
    names = list(p["resolved"])
    if current not in names or scope not in ("current", "selected"):
        raise ValueError("Choose a clip first.")
    changes = p.get("caption_edits", {})
    words = [(str(changes.get(str(i), w)).strip(), float(a), float(b))
             for i,(w,a,b) in enumerate(clip.words_of(p) or [])]
    result = []
    for n,key in enumerate(names,1):
        included = p["decisions"].get(key,{}).get("include",True)
        result.append(dict(key=key, number=n, title=clip.raw_name(p,key),
                           protected=guard(p,key), flow=clip.flow(p,key), included=included,
                           scan=key==current if scope=="current" else included))
    if not any(row["scan"] for row in result):
        raise ValueError("Tick at least one clip or choose Current clip.")
    return result, words


def quiet_intervals(levels, duration, progress):
    """Detect local energy valleys on 10 ms frames, keeping stereo channel energy."""
    db = np.frombuffer(levels, dtype=np.uint8).astype(np.float32)*.5-96
    if not len(db) or float(db.max()) < -73:
        raise ValueError("No clear audio track. Check the source and its audio stream.")
    quiet = np.zeros(len(db), dtype=bool)
    # Estimate the floor locally. A room with continuous noise must not count as silence.
    for i in range(0,len(db),1200):
        progress(30+int(24*i/len(db)), "Finding speech boundaries")
        window = db[max(0,i-600):i+1800]
        floor,loud = np.percentile(window,[10,92])
        threshold = min(-30., loud-13, max(-59., floor+5, loud-29))
        piece = db[i:i+1200]
        quiet[i:i+1200] = (piece < threshold) | (piece < -69.)
    edges = np.flatnonzero(np.diff(np.r_[False,quiet,False])).reshape(-1,2)
    return [(int(i)/100,min(duration,int(j)/100)) for i,j in edges
            if j-i>=8 and i/100<duration and min(duration,j/100)-i/100>=.0799]


def token(w):
    return re.sub("[^a-z]", "", w.lower())


def context(words, index, end):
    def phrase(a,b):
        return " ".join(w[0] for w in words[max(0,a):max(0,b)])
    j = index+int(end)
    return phrase(j-10,j), phrase(j,j+10)


class Alignment:
    """Refine boundary word onsets/offsets, without rewriting transcript IDs."""
    def __init__(self, words, gaps, seconds, pitch=()):
        self.words, self.gaps, self.seconds = words,gaps,seconds
        self.mid = [(a+b)/2 for _,a,b in words]
        if any(b<a for a,b in zip(self.mid,self.mid[1:])) or any(
                not (math.isfinite(a) and math.isfinite(b) and b>=a) for _,a,b in words):
            raise ValueError("Check the order and times in the transcript.")
        self.starts = [g[0] for g in gaps]
        self.pitch = {round(g[0],2):g[3] for g in pitch if len(g)>3 and g[3] is not None}

    def nearby(self, t, reach):
        i = max(0,bisect.bisect_left(self.starts,t-reach)-1)
        j = bisect.bisect_right(self.starts,t+reach)
        return [(a,b) for a,b in self.gaps[i:j] if b>=t-reach]

    def inspect(self, t, end, part, index, outer):
        issues, word, left, right = [],None,"",""
        safe, proposal, refined, warning = None,None,None,False
        gaps = self.nearby(t,2.5)
        quiet = next(((a,b) for a,b in gaps if a-.0001<=t<=b+.0001),None)
        natural = (not end and t<=.015) or (end and t>=self.seconds-.015)
        if not quiet and not natural:
            issues.append("Audio is active at the cut")
        elif quiet and not natural and (quiet[1]-quiet[0]<.1199 or
                (t-quiet[0] if end else quiet[1]-t)<.045):
            issues.append("Very little breathing room")
        if index is None:
            issues.append("No timed speech here")
        else:
            word,s,e = self.words[index]
            left,right = context(self.words,index,end)
            if end:
                bound = self.words[index+1][1] if index+1<len(self.words) else self.seconds
                safe = (e, min(bound,self.seconds))
                if t<e-.015:
                    issues.append("May clip the last word")
                if token(word) in DANGLING:
                    issues.append("Possibly unfinished phrase")
                    warning=True
                elif outer and index+1<len(self.words) and not re.search(r'[.!?…][”"\)]*$',word) and bound-e<.26:
                    issues.append("Check the next phrase")
            else:
                bound = self.words[index-1][2] if index else 0.
                safe = (max(bound,0.),s)
                if t>s+.015:
                    issues.append("May clip the first word")
                if outer and token(word) in {"and","but","then","because","which","it","they","this","that","these","those"}:
                    issues.append("May need the preceding setup")
            if abs(t-(e if end else s))>2.5 and not quiet:
                issues.append("Check transcript sync")
                warning=True
            if not natural and not warning and (issues or not quiet):
                # Only extend. Do not cross the next/previous word, or another kept range.
                for a,b in (gaps if end else reversed(gaps)):
                    lo,hi = max(a,safe[0]),min(b,safe[1])
                    if hi-lo<.1199:
                        continue
                    at = lo+min(.17,(hi-lo)*.5) if end else hi-min(.11,(hi-lo)*.5)
                    delta = at-t if end else t-at
                    if not .018<=delta<=2.50:
                        continue
                    if quiet and (a,b)!=quiet:
                        continue
                    if any(x>=min(t,at) and y<=max(t,at) and y-x>=.12 for x,y in gaps):
                        continue
                    refined = max(a,e) if end else min(b,s)
                    proposal=round(at,2)
                    break
        if end:
            x = quiet[0] if quiet else refined
            if x is not None and any(self.pitch.get(round(x+off,2),0)>1.5 for off in (-.02,-.01,0,.01,.02)):
                issues.append("Pitch rises into the break")
        gap = round(1000*(quiet[1]-quiet[0])) if quiet else 0
        return dict(part=part, side="end" if end else "start", at=t, gap=gap,
                    word=word, word_id=index, before=left, after=right, issues=issues,
                    suggested=proposal, aligned=refined)

    def inspect_clip(self, row):
        flow=row['flow']
        checks=[]
        for j,(_,s,e) in enumerate(flow):
            if not 0<=s<e<=self.seconds+.05:
                raise ValueError(f"Clip {row['number']} has a range outside the recording.")
            lo,stop=bisect.bisect_left(self.mid,s),bisect.bisect_left(self.mid,e)
            for end in (False,True):
                idx=(stop-1 if end else lo) if lo<stop else None
                edge=self.inspect(e if end else s,end,j,idx,j==len(flow)-1 if end else j==0)
                checks.append(edge)
        return checks


def scan(rows, words, levels, seconds, short, pitch, progress):
    gaps=quiet_intervals(levels,seconds,progress)
    engine=Alignment(words,gaps,seconds,pitch)
    clips=[r for r in rows if r["scan"]]
    occupied=[(r["key"],i,s,e) for r in rows if r["included"] for i,s,e in r["flow"]]
    reserved=[]
    for j,row in enumerate(clips):
        progress(55+int(43*j/len(clips)),f"Checking clip {row['number']}")
        row["checks"]=engine.inspect_clip(row)
        total=round(sum(e-s for _,s,e in row["flow"]),3)
        row["duration"]=total
        extra=0.
        for x in row["checks"]:
            at=x['suggested']
            if at is not None:
                a,b=sorted([at,x['at']])
                seg=row["flow"][x["part"]][0]
                if any(a<e-.0001 and b>s+.0001 and (name,i)!=(row["key"],seg)
                       for name,i,s,e in occupied+reserved):
                    x["issues"].append("Another selected segment occupies this space")
                    x["suggested"]=None
                elif short and total+extra+b-a>=59.999:
                    x["issues"].append("Would reach 60 seconds")
                    x["suggested"]=None
                else:
                    extra+=b-a
                    reserved.append((row['key'],seg,a,b))
        row["flagged"]=sum(bool(x["issues"]) for x in row["checks"])
        row["moves"]=sum(x["suggested"] is not None for x in row["checks"])
        # Compare the same local checks before and after a dry run. This does
        # not score the topic or assert that the sentence is complete.
        row["preview_flags"]=row["flagged"]
        if row["moves"]:
            reviewed=engine.inspect_clip(dict(row,flow=proposed(row)))
            row["preview_flags"]=sum(bool(x["issues"]) for x in reviewed)
    return dict(clips=clips,words=len(words),seconds=seconds,pauses=len(gaps),pitch=bool(pitch))


def proposed(row, chosen=None):
    parts=[list(seg) for seg in row['flow']]
    for j,x in enumerate(row["checks"]):
        if (chosen is None or j in chosen) and x["suggested"] is not None:
            parts[x["part"]][2 if x["side"]=="end" else 1]=x["suggested"]
    return parts


def stage(p, row, chosen):
    """Stage an atomic set of outward moves. Preserve segment indices and view bindings."""
    import clip
    key=row["key"]
    if guard(p,key) or p.get("batch") or p.get("editor_ai_copy"):
        raise ValueError("This clip is protected. No changes made.")
    if clip.flow(p,key)!=row["flow"]:
        raise ValueError(PENDING)
    if not isinstance(chosen,list) or not chosen or not all(
            type(i) is int and 0<=i<len(row["checks"]) and row["checks"][i]["suggested"] is not None for i in chosen):
        raise ValueError("Choose a proposed boundary.")
    updated=copy.deepcopy(p["decisions"].get(key,{}))
    staged=copy.copy(p)
    staged["decisions"]=dict(p["decisions"])
    staged["decisions"][key]=updated
    wanted=proposed(row,chosen)
    for (i,s,e),(_,left,right) in zip(row["flow"],wanted):
        if (s,e)==(left,right):
            continue
        if not 0<=left<=s<e<=right<=p["duration"]:
            raise ValueError(PENDING)
        base=p["resolved"][key]['segments'][i]
        n=updated.setdefault("nudge",{}).setdefault(str(i),dict(ds=0,de=0))
        if left!=s:n["ds"]=round(left-base["s"],6)
        if right!=e:n["de"]=round(right-base["e"],6)
        if updated.get("source_views"):
            clip.source_views.follow_segment(updated["source_views"],(s,e),(left,right))
    if [list(x) for x in clip.flow(staged,key)]!=wanted:
        raise ValueError("These edges interact with another segment. Use manual trim.")
    return updated


def require_report(p, token):
    with GUARD:
        report=REPORTS.get(str(p.dir))
    if not report or report["id"]!=token or report["revision"]!=fingerprint(p):
        raise ValueError(PENDING)
    return report


def get_row(report, key):
    for row in report["clips"]:
        if row['key']==key:
            return row
    raise ValueError("Select a scanned clip.")


def authorize(p,b):
    report=require_report(p,b["review"])
    row=get_row(report,b["clip"])
    return stage(p,row,b["edges"])


def worker(p, task, data, revision):
    def progress(percent,label):
        if task["cancel"].is_set():
            raise InterruptedError()
        task.update(percent=percent,label=label)
    try:
        if task["kind"]=="scan":
            rows,words=data
            progress(3,"Reading the local waveform")
            envelope=waveform.prepare(p.dir/".cache",p,task["cancel"])
            progress(29,"Measuring room tone")
            pitch=[]
            try:
                import local_audio_analysis
                cached=local_audio_analysis.result(p)
                if cached:pitch=cached["gaps"]
            except ImportError:
                pass
            report=scan(rows,words,envelope[1],p["duration"],p["mode"]=="vertical",pitch,progress)
            report.update(id=task["id"],revision=revision)
            result={"report":report}
        elif task["kind"]=="reel":
            import audio_review_reel
            result=audio_review_reel.render(p,data,progress)
        else:
            import audio_review_media as media
            spans,video,marker=data
            path=media.render(p,spans,video,progress)
            result=dict(file=path.name,marker=marker,seconds=round(sum(b-a for a,b in spans),3))
        progress(99,"Checking source and timeline")
        if fingerprint(p)!=revision:
            raise ValueError(PENDING)
        with GUARD:
            if task["cancel"].is_set():raise InterruptedError()
            if "report" in result:
                REPORTS[str(p.dir)]=report
            task.update(state="ready",percent=100,result=result)
    except InterruptedError:
        task.update(state="stopped",message="Review stopped.")
    except Exception as e:
        task.update(state="error",message=str(e) or type(e).__name__)


def request(server,b):
    key=b["out"]
    a=server.args_for(key)
    action=b["action"]
    with GUARD:
        job=JOBS.get(key)
        if action in ("status","stop"):
            if not job or job["id"]!=b["id"]:raise ValueError("This review has ended. Scan again.")
            if action=="stop" and job["state"]=="running":
                job["cancel"].set()
                job["label"]="Stopping"
            return {k:v for k,v in job.items() if k!="cancel"}
        if job and job["state"]=="running":
            raise ValueError("An audio job is running. Wait for it to finish.")
    with server.LOCK:
        import clip
        p=clip.load(a)
        revision=fingerprint(p)
        if action=="scan":
            data=snapshot(p,b["clip"],b["scope"])
        elif action=="reel":
            data=require_report(p,b["review"])["clips"]
        elif action=="preview":
            import audio_review_media as media
            report=require_report(p,b["review"])
            row=get_row(report,b["clip"])
            kind=b["kind"]
            idx=b.get("index",0)
            parts=proposed(row,[idx] if kind=="join" else None) if b.get("proposed") else row["flow"]
            spans=media.sample(parts,p["duration"],kind,idx)
            marker=None
            if kind=="source":
                marker=round(parts[idx//2][1+idx%2]-spans[0][0],3)
            if kind=="join":
                marker=round(min(5,sum(e-s for _,s,e in parts[:(idx+1)//2])),3)
            data=(spans,kind=="video",marker)
        else:
            raise ValueError("Unknown audio review action.")
    job=dict(id=uuid.uuid4().hex,kind=action,state="running",percent=0,label="Starting",
             cancel=threading.Event())
    with GUARD:
        if JOBS.get(key,{}).get("state")=="running":
            raise ValueError("Another audio review is running.")
        JOBS[key]=job
        threading.Thread(target=worker,args=(p,job,data,revision),daemon=True,name="Audio review").start()
    return dict(id=job["id"])


def media_path(server,q):
    import clip
    if not re.fullmatch(r"[0-9a-f]{32}\.(wav|mp4)",q.get("file","")):
        raise ValueError("Unknown preview file.")
    root=clip.pdir(server.args_for(q["out"])) / ".cache" / "audio-review"
    path=root/q["file"]
    if path.is_symlink() or path.resolve().parent!=root.resolve():
        raise ValueError("Invalid preview path.")
    return path
