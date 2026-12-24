"""Offline talking-head recipes. All generated layers and word IDs use the source clock."""
import copy
from functools import lru_cache
import json
import math
import os
import re
import subprocess
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image

HOOKS = {"story": "Story hook", "split": "Split-screen explainer"}
TOOLS = ("claude code", "claude", "chatgpt", "chat gpt", "grok bot", "grok", "codex", "orca", "hermes", "github", "crm")
PAPER, INK, ORANGE = "#E5DCCD", "#24201E", "#AF502D"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def display(word):
    word=word.strip()
    return "".join(c for i,c in enumerate(word) if not unicodedata.category(c).startswith("P")
                   or (c=="%" and i and word[i-1].isdigit())
                   or (c=="." and 0<i<len(word)-1 and word[i-1].isdigit() and word[i+1].isdigit()))


def checked_words(rows, duration):
    if not isinstance(rows, (list, tuple)):
        raise ValueError("Choose a word-timed words.json containing [word, start, end] rows.")
    clean = []
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)!=3 or not isinstance(row[0],str):
            raise ValueError("Choose a word-timed words.json containing [word, start, end] rows.")
        w,s,e=row
        s,e=float(s),float(e)
        if not all(map(math.isfinite,(s,e))) or not 0<=s<=e<=duration+.12 or (clean and s<clean[-1][1]):
            raise ValueError("The transcript times must follow this recording in source order.")
        w=display(w)
        if not w or s>=min(e,duration):continue
        if len(w.split())!=1:raise ValueError("Each timing row must contain one spoken word.")
        clean.append([w,s,min(e,duration)])
    if not clean:raise ValueError("No timed speech was found in this recording.")
    return clean


def source_analysis(p, progress):
    from cover_review import faces
    src,duration=p["source"],p["duration"]
    duration=float(duration)
    # Keep work bounded on a long recording. Inspect both ends individually.
    times=sorted({round(max(0,min(duration-.12,t)),2) for t in
                  [0,1.25,2.5,4.5,duration-4.5,duration-2.5,duration-1.25,duration-.15,
                   *np.linspace(0,duration,num=min(16,max(3,math.ceil(duration/6))))]})
    samples=[]
    for i,t in enumerate(times):
        cmd=["ffmpeg","-nostdin","-v","error","-threads","2","-ss",str(t),"-i",src,"-frames:v","1",
             "-vf","scale=126:224:force_original_aspect_ratio=increase,crop=126:224","-filter_threads","1",
             "-threads","1","-f","rawvideo","-pix_fmt","rgb24","-"]
        r=subprocess.run(cmd,capture_output=True,timeout=25,creationflags=FLAGS)
        if len(r.stdout)==126*224*3:
            pix=np.frombuffer(r.stdout,np.uint8).reshape(224,126,3)
            found=faces(Image.fromarray(pix))
            box=max(found,key=lambda b:b[2]*b[3],default=None)
            samples.append({"at":t,"face":box,"light":float(pix.mean())})
        progress(70+int(18*(i+1)/len(times)),"Checking opening, closing and framing")
    opening=[s for s in samples if s["at"]<=5]
    boxes=[s["face"] for s in opening if s["face"]]
    stable=(len(boxes)>=max(2,len(opening)*.5) and np.ptp([b[0]+b[2]/2 for b in boxes])<.21
            and .045<np.median([b[1] for b in boxes]) and np.median([b[2] for b in boxes])<.78
            and np.ptp([b[1]+b[3]/2 for b in boxes])<.19)
    return {"samples":samples,"stable":bool(stable),"reason":
            "The opening has a consistently framed speaker and room for a card." if stable else
            "The opening has tight, changing or uncertain face framing. A speaker-led opening is safer."}


def quiet_intervals(source,duration):
    cmd=["ffmpeg","-hide_banner","-nostdin","-i",source,"-vn","-af","silencedetect=noise=-42dB:d=0.55","-f","null","-"]
    r=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=max(60,duration*2),creationflags=FLAGS)
    if r.returncode:raise ValueError("Could not read the narration to check pauses.")
    intervals=[];start=None
    for kind,time in re.findall(r"silence_(start|end):\s*([\d.eE+-]+)",r.stderr.decode(errors="replace")):
        if kind=="start":start=max(0,float(time))
        elif start is not None:
            intervals.append([start,min(duration,float(time))]);start=None
    if start is not None:intervals.append([start,duration])
    return intervals


def cuts_for(words,quiet,duration,trim):
    if not trim:return [[0,duration]],[]
    gaps=[(0,words[0][1]),*((a[2],b[1]) for a,b in zip(words,words[1:])),(words[-1][2],duration)]
    removed=[];review=[];qi=0
    for a,b in gaps:
        if b-a<.85:continue
        while qi<len(quiet) and quiet[qi][1]<=a:qi+=1
        hit=False
        for left,right in quiet[qi:]:
            if left>=b:break
            lo=max(a+(.30 if a else 0),left+.07)
            hi=min(b-(.18 if b<duration else 0),right-.07)
            if hi-lo>=.45:
                if a==0 and left<.12:lo=0
                if b==duration and right>=duration-.12:hi=duration
                removed.append((lo,hi));hit=True
        if not hit and b-a>2.5:
            review.append({"at":a,"reason":"Long transcript gap contains audio. Kept it for review."})
    spans=[];pos=0.
    for a,b in removed:
        if a>pos:spans.append([round(pos,3),round(a,3)])
        pos=b
    if pos<duration:spans.append([round(pos,3),duration])
    return spans or [[0,duration]],review


def split_y(layer):
    return min(.85,max(.15,layer.get("y",.28)+layer.get("h",.56)/2))


def split_shift(layer):
    seam=split_y(layer)
    crop_y=min(seam,max(0,layer["autoFaceY"]-(1-seam)*.4))
    return seam-crop_y


def framing_graph(fc,cur,p,segs,windows,visible_during):
    if not p.get("autoCanvas"):return cur
    w,h=p["width"],p["height"]
    fc.append(f"[{cur}]scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h},setsar=1[portraitbase]")
    cur="portraitbase"
    for i,layer in enumerate(p["layers"]):
        if "autoFaceY" not in layer or layer.get("off"):continue
        wins=windows(layer["t0"],layer["t1"],segs)
        if not wins:continue
        ch=max(2,2*round(h*(1-split_y(layer))/2))
        y=min(h-ch,max(0,2*round((split_y(layer)-split_shift(layer))*h/2)))
        tag=f"portrait{i}"
        fc.extend([f"[{cur}]split[{tag}a][{tag}b]",
                   f"[{tag}b]crop={w}:{ch}:0:{y}[{tag}low]",
                   f"[{tag}a][{tag}low]overlay=x=0:y={h-ch}:enable='{visible_during(wins)}'[{tag}]"])
        cur=tag
    return cur


def catalog(folder,base):
    files={};notes={};aliases={}
    for location in dict.fromkeys([base,folder]):
        if not location or not location.is_dir():continue
        path=location/"aliases.json"
        if path.is_file():
            data=json.loads(path.read_text(encoding="utf-8-sig"))
            notes.update(data.get("descriptions",{}));aliases.update(data.get("misspellings",{}))
        files.update({p.name:p for p in sorted(location.iterdir()) if p.is_file() and p.suffix.lower() in
                      {".mp4",".mov",".webm",".mkv",".png",".jpg",".jpeg",".webp"}})
    return files,notes,aliases


def normal(text):
    return re.findall(r"[^\W_]+",text.casefold(),re.UNICODE)


def anchors(words,assets,notes,aliases):
    tokens=[w[0].casefold() for w in words];matches=[]
    names=set(assets)|set(notes)
    keys={}
    for name in sorted(names,key=str.casefold):
        stem=re.sub(r"\s*(?:\(\d+\)|\s+\d+)$","",Path(name).stem.strip())
        key=tuple(normal(stem))
        if key:keys.setdefault(key,[]).append(name)
    terms={k:k for k in keys}
    for tool in TOOLS:terms.setdefault(tuple(tool.split()),tuple(tool.split()))
    for typo,real in aliases.items():
        key=tuple(normal(real))
        if key in terms:terms[tuple(normal(typo))]=key
    by_first={}
    for seq in sorted(terms,key=len,reverse=True):
        if seq:by_first.setdefault(seq[0],[]).append(seq)
    i=0
    while i<len(tokens):
        seq=next((x for x in by_first.get(tokens[i],[]) if tuple(tokens[i:i+len(x)])==x and
                  words[i+len(x)-1][1]-words[i][2]<max(1.0,len(x)*.55)),None)
        count=1
        if seq:
            key=terms[seq]; names=keys.get(key,[])
            matches.append((i,len(seq),next((n for n in names if n in assets),names[0] if names else None)," ".join(key)))
            count=len(seq)
        elif re.fullmatch(r"\d+(?:\.\d+)?%",tokens[i]) or (i+1<len(tokens) and
              (tokens[i]=="step" and tokens[i+1] in {"one","two","three","four","five","1","2","3","4","5"} or tokens[i+1]=="percent")):
            count=1 if "%" in tokens[i] else 2
            matches.append((i,count,None," ".join(tokens[i:i+count])))
        i+=count
    return matches


def contextual_asset(key, default, words, index, assets, notes):
    context={w[0].casefold() for w in words[max(0,index-5):index+7]}
    if key in {"claude","claude code"}:
        if context & {"terminal","command","commands","installed","install","deleted","uninstall","type","typed"}:
            options=("Claude Code Terminal.mp4","Claude in Terminal.mp4")
        elif "desktop" in context:
            options=("Claude Code On Desktop.mp4","Claude Code Desktop.mp4")
        else:return default
    elif key in {"grok bot","grokbot"}:
        if context & {"calling","call","phone","dial","dialing"}:
            options=("Grok Bot Phone call.mp4","Grok Bot Call.mp4")
        elif context & {"analytics","chart","metrics","data"}:
            options=("Grok Bot Data.mp4",)
        else:return default
    else:return default
    return next((n for n in options if n in assets),default or next((n for n in options if n in notes),None))


def timed_template(name,library,words,ids,renderer):
    import motions
    item=next((v for v in library["templates"].values() if v["name"].casefold()==name.casefold()),None)
    if not item:return []
    doc=copy.deepcopy(item["doc"]);slots=motions.text_slots(doc,library["motions"])
    if not slots:return []
    ids=ids[:min(len(slots),motions.word_limit(doc,library["motions"]))]
    if not ids:return []
    start,end=words[ids[0]][1],words[ids[-1]][2];length=end-start
    if length<.08:return []
    pieces=doc["pieces"];mapping={}
    for pos,(n,j) in enumerate(slots):
        word=words[ids[pos]][0] if pos<len(ids) else ""
        if j is None:pieces[n]["text"]=word
        else:pieces[n]["words"][j]=word
        if pos<len(ids):mapping.setdefault(n,[]).append(ids[pos])
    if not renderer:
        return [dict(type="text",text=words[i][0],x=.5,y=.61+(j-(len(ids)-1)/2)*.067,
                     size=.046,color=ORANGE if j==len(ids)-1 else "#FFFFFF",stroke=.002,scolor="#181818",
                     row=6+j,t0=words[i][1],t1=end,storyHideCaptions=True,autoWords=[i],autoRole="hook") for j,i in enumerate(ids)]
    scale=length/max(.1,doc["len"])
    for n,piece in enumerate(pieces):
        a=piece.get("rt0",0);b=piece.get("rt1",doc["len"])
        if piece.get("type")=="sound":
            piece["rt0"]=a*scale;piece["rt1"]=min(length,a*scale+b-a);continue
        piece["rt0"]=words[mapping[n][0]][1]-start if n in mapping else a*scale
        piece["rt1"]=length if n in mapping else min(length,b*scale)
        piece["d"]=max(.04,min(float(piece.get("d",.3))*scale,piece["rt1"]-piece["rt0"]))
        if n not in mapping and any(slot[0]==n for slot in slots):piece["off"]=True
    return [dict(type="template",name=item["name"],pieces=pieces,length=length,x=.5,y=.5,row=6,t0=start,t1=end,
                 autoWords=ids,autoRole="hook",storyHideCaptions=True)]


@lru_cache(maxsize=256)
def illustration_start(path, stamp, duration, length):
    """Pick a legible sample from the available playback range. The cache follows file changes."""
    from shot_index import frame
    room=max(0,duration-length)
    candidates=[]
    for t in sorted({round(min(room, t),3) for t in (0,room*.25,room*.55,room*.85)}):
        try:
            sample=np.asarray(frame(path, min(duration-.04,t+min(.18,length/3))).convert("L").resize((72,48)),dtype=float)
        except (OSError,ValueError,subprocess.SubprocessError):
            continue
        contrast=np.percentile(sample,95)-np.percentile(sample,5)
        edges=np.abs(np.diff(sample,axis=1)).mean()+np.abs(np.diff(sample,axis=0)).mean()
        score=min(100,contrast)+min(30,edges)-max(0,22-sample.mean())-max(0,sample.mean()-240)
        candidates.append((score,-t))
    return -max(candidates)[1] if candidates and max(candidates)[0]>=7 else None


def card(words,i,count,end,face,split,follow=None):
    start=words[i][1]
    height=.56 if split else 1.
    bg=dict(type="screen",row=1,t0=start,t1=end,x=.5,y=height/2,w=1,h=height,color=PAPER,
            autoRole="split card" if split else "full card")
    if split:bg["autoFaceY"]=face
    anchors=[(i,count)]+([follow] if follow else [])
    layers=[bg,dict(type="screen",row=2,t0=start,t1=end,x=.5,y=height*.49,w=.84,
                    h=.34 if follow else .16,color="#FDFBF8",autoRole="card panel")]
    for pos,(idx,nwords) in enumerate(anchors):
        y=height*.49+((pos-.5)*.16 if follow else 0)
        if follow:
            until=words[follow[0]][1] if pos==0 else end
            layers.append(dict(type="screen",row=3,t0=words[idx][1],t1=until,x=.11,y=y,w=.012,h=.12,
                               color=ORANGE,autoRole="active row"))
        for j,n in enumerate(range(idx,idx+nwords)):
            layers.append(dict(type="text",text=words[n][0],autoWords=[n],x=.5,
                               y=y+(j-(nwords-1)/2)*min(.045,.125/nwords),
                               size=min(.041,.42/max(1,len(words[n][0]))),color=ORANGE if j==nwords-1 else INK,
                               row=4+j,t0=words[n][1],t1=end,autoRole="card word",
                               autoCueDuration=words[n][2]-words[n][1]))
    return layers


def plan(p,rows,analysis,inventory,library,hook,trim,renderer,animation="auto",steps=None):
    steps=steps or {}
    words=checked_words(rows,p["duration"])
    assets,notes,aliases=inventory
    segs,review=cuts_for(words,analysis["quiet"],p["duration"],trim)
    first,last=words[0][1],words[-1][2]
    ids=[0]
    for i in range(1,min(len(words),3)):
        if words[i][1]-words[i-1][2]>.38:break
        ids.append(i)
    layers=[];used=set();decisions=[]
    if animation=="auto":
        phrase=" ".join(w[0].lower() for w in words[:8])
        animation=("Thinking Text" if re.match(r"(why|how|what|should|can|do)\b",phrase) else
                   "King with crown" if re.search(r"\b(best|favorite|winner|greatest)\b",phrase) else "Elegant Text")
    if hook=="story" and steps.get("opening",True):
        layers+=timed_template(animation,library,words,ids,renderer)
        if not layers:review.append({"at":first,"reason":f"{animation} is unavailable. Kept ordinary captions."})
    busy_open=busy=layers[0]["t1"] if layers else first
    opening_ids=sorted({n for layer in layers for n in layer.get("autoWords",[])})
    closing=min(5,max(1.2,(last-first)*.12))
    events=anchors(words,assets,notes,aliases)
    if hook=="split" and (not events or words[events[0][0]][1]-first>2):
        events.insert(0,(0,len(ids),None,"opening"))
    for pos,(i,count,file,key) in enumerate(events):
        if not steps.get("inserts",True):break
        start=words[i][1]
        if key in used or start<busy-.015 or start>last-closing:continue
        span=next((b for a,b in segs if a<=start<b),last)
        end=min(last-closing,span,start+steps.get("hold",3.6))
        if end<words[i+count-1][2] or end-start<.65:continue
        nearby=[s for s in analysis["samples"] if s.get("face") and abs(s["at"]-start)<9]
        face=min(nearby,key=lambda s:abs(s["at"]-start))["face"] if nearby else None
        if hook=="story":file=contextual_asset(key,file,words,i,assets,notes)
        chosen_in=None
        word_ids=list(range(i,i+count))
        if hook=="split":
            context={w[0].casefold() for w in words[max(0,i-5):i+count+4]}
            demonstration=bool(context & {"click","open","type","select","shows","watch","enter","choose","see","then","use"})
            split=not decisions or demonstration or key.startswith("step ")
            follow=None
            if pos+1<len(events):
                j,n,_,term=events[pos+1]
                related=(key.startswith("step ") and term.startswith("step ")) or (key in TOOLS and term in TOOLS)
                if related and term!=key and term not in used and words[j+n-1][2]+.18<=end:
                    follow=(j,n)
                    used.add(term)
                    word_ids+=list(range(j,j+n))
            layers+=card(words,i,count,end,face[1]+face[3]/2 if face else .38,split,follow)
            role="Split card" if split else "Full-frame card"
        elif file in assets:
            path=assets[file];photo=path.suffix.lower() in {".png",".jpg",".jpeg",".webp"}
            if not photo:
                import clip
                try:
                    duration=clip.probe_len(path);end=min(end,start+duration)
                except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):end=start
                if end-start<.35:
                    review.append({"at":start,"reason":"Check the unreadable or very short B-roll: "+file});used.add(key);continue
                chosen_in=illustration_start(str(path),path.stat().st_mtime_ns,duration,round(end-start,3))
                if chosen_in is None:
                    review.append({"at":start,"reason":"No readable sample in "+file+". Kept the speaker."})
                    used.add(key);continue
            layers.append(dict(type="image" if photo else "broll",path=str(path),w=1,x=.5,y=.5,row=2,
                               t0=start,t1=end,mute=True,autoRole="illustration",autoWords=list(range(i,i+count)),**{"in":chosen_in or 0}))
            role="Local illustration"
        else:
            if file:
                review.append({"at":start,"reason":"Missing local illustration: "+file,"words":list(range(i,i+count))})
            used.add(key);continue
        decisions.append({"start":start,"end":end,"role":role,"phrase":" ".join(words[n][0] for n in word_ids),
                          "words":word_ids,**({"file":file,"sourceIn":chosen_in or 0,"sourceOut":(chosen_in or 0)+end-start} if role=="Local illustration" else {})})
        used.add(key);busy=end+(1.35 if hook=="story" else .9)
    # A logo or an illustrative shot cannot establish that a specific command ran.
    if steps.get("inserts",True):
        tokens=[w[0].casefold() for w in words]
        for i in range(len(tokens)-2):
            if tokens[i] in {"type","run","paste","enter"} and tokens[i+1] in {"this","the","that"} and tokens[i+2]=="command":
                review.append({"at":words[i][1],"words":[i,i+1,i+2],"reason":"Check the demonstration for this command or add the actual screen recording."})
    if layers and layers[0].get("autoRole")=="hook":
        decisions.insert(0,{"start":first,"end":busy_open,"role":"Opening animation","template":animation,
                            "words":opening_ids,"phrase":" ".join(words[n][0] for n in opening_ids)})
    return dict(layers=layers,segs=segs,review=review,decisions=decisions,words=words,first=first,last=last,hook=hook,animation=animation)
