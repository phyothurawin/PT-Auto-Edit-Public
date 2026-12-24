"""Source-time spoken cues for keeping link demonstrations out of livestream Shorts."""
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from html import unescape
import json
import math
from pathlib import Path
import re

LIMIT = 20.0
RULE = ('For livestream Shorts, scan the entire transcript for “Take a screenshot” (also “take a screen shot”), '
        'including phrases split across subtitles. Exclude from the start of “Take” through the end of the '
        'standalone closing cue “Follow” when the entire interval is at most 20 seconds. Anything may be said '
        'in between. “Follow me”, “follow along” and ordinary uses of follow are not closing cues. Remove the '
        'overlap from every Short, including Shorts starting inside it. Use separate kept segments on the original '
        'source clock. Check that the remaining speech makes sense. If the close is missing, ambiguous or late, '
        'or a subtitle mixes the boundary with useful speech and precise word times are unavailable, flag the '
        'affected Short in needs_call with its source time. Never assume a 20-second cut. Skip a candidate '
        'with no usable standalone material.')


@dataclass(frozen=True)
class Word:
    text: str
    key: str
    start: float
    end: float
    first: bool
    last: bool


def tokens(rows):
    words=[]
    for start,end,text in rows:
        try:start,end=float(start),float(end)
        except (TypeError,ValueError):continue
        if not (math.isfinite(start) and math.isfinite(end) and 0<=start<end):continue
        text=unescape(re.sub(r'<[^>]*>|\[[^\]]*\]', ' ',str(text)))
        parts=re.findall(r"[\w]+(?:['’][\w]+)*[.!?,;:]*",text)
        for i,part in enumerate(parts):
            words.append(Word(part,part.rstrip(".!?,;:").casefold(),start,end,i==0,i==len(parts)-1))
    return sorted(words,key=lambda w:w.start)


def opening(words,i):
    if words[i].key!="take":return False
    for phrase in (("take","a","screenshot"),("take","a","screen","shot")):
        run=words[i:i+len(phrase)]
        if tuple(w.key for w in run)==phrase and all(b.start-a.end<=1.25 for a,b in zip(run,run[1:])):
            return True
    return False


def standalone(words,i,coarse):
    w=words[i]
    before,after=words[i-1] if i else None,words[i+1] if i+1<len(words) else None
    # Whisper words carry their own timestamps. An SRT row boundary alone can
    # split an ordinary sentence, e.g. "follow / the steps".
    left=not before or before.text.endswith((".","?","!")) or w.start-before.end>=.25
    right=not after or w.text.endswith((".","?","!")) or after.start-w.end>=.25
    if (after and after.key in ("me","us","the","along","up","through","these","that","this","my")
            and not w.text.endswith((".","?","!")) and after.start-w.end<.7):
        return False
    return (coarse and w.first and w.last) or (left and right)


def detect(words,coarse):
    confirmed,uncertain=[],[]
    starts=[i for i in range(len(words)) if opening(words,i)]
    for k,i in enumerate(starts):
        first=words[i]
        deadline=first.start+LIMIT
        next_open=starts[k+1] if k+1<len(starts) else len(words)
        close=None
        for j in range(i+3,next_open):
            if words[j].start>deadline:break
            if words[j].key=="follow" and standalone(words,j,coarse):
                close=words[j]
                break
        if close and close.end<=deadline+.000001 and (not coarse or first.first and close.last):
            confirmed.append((first.start,close.end))
        else:
            until=min(deadline,words[next_open].start) if next_open<len(words) else deadline
            uncertain.append((first.start,until))
    return confirmed,uncertain


def stamp(path):
    if path:
        path=Path(path)
        try:
            stat=path.stat()
            return str(path),stat.st_mtime_ns,stat.st_size
        except OSError:pass
    return None


@lru_cache(maxsize=4)
def index(word_file,srt_file):
    import clip
    words=[]
    if word_file:
        try:
            data=json.loads(Path(word_file[0]).read_bytes())
            words=tokens((w[1],w[2],w[0]) for w in data if isinstance(w,list) and len(w)==3)
        except (ValueError,OSError,TypeError):pass
    subs=[]
    if srt_file:
        try:subs=tokens(clip.parse_srt(srt_file[0]))
        except (ValueError,OSError):pass
    primary=words or subs
    matched,pending=detect(primary,coarse=not words)
    if words and subs:
        # A second transcript can reveal a missed opener. Disagreement cannot
        # establish an exact word boundary, so send only affected clips to review.
        word_starts=[a for a,_ in matched+pending]
        for i,w in enumerate(subs):
            if opening(subs,i) and not any(abs(w.start-a)<=2 or w.start<=a<w.end for a in word_starts):
                pending.append((w.start,w.start+LIMIT))
    return primary,[w.start for w in primary],matched,sorted(set(pending))


def retain(segment,blocked,words,times,frame):
    s,e=segment["s"],segment["e"]
    hits=[(a,b) for a,b in blocked if a<e and b>s]
    if not hits:return [segment]
    spans=[]
    cursor=s
    for a,b in hits:
        if cursor<a:spans.append((cursor,a))
        cursor=max(cursor,b)
    if cursor<e:spans.append((cursor,e))
    result=[]
    for a,b in spans:
        if b-a+1e-7<frame:continue
        row={**segment,"s":a,"e":b,"i0":None,"i1":None}
        kept=[w.text for w in words[bisect_left(times,a):bisect_left(times,b)] if w.end<=b+.000001]
        row.update(first=" ".join(kept[:6]),last=" ".join(kept[-6:]))
        result.append(row)
    return result


def protect(p,records,mode,plan):
    if mode!="vertical" or p.get("batch"):return []
    folder=getattr(p,"dir",None)
    words,times,matched,pending=index(stamp(folder/".cache"/"words.json") if folder else None,stamp(p.get("srt")))
    if not words:return ["Spoken link check unavailable. No readable word timings or SRT."] if folder else []
    if not matched and not pending:return []
    messages=[]
    removed=set()
    frame=1/(p.get("fps") or 30)
    for name,record in list(records.items()):
        source=record["segments"]
        touched={(a,b) for a,b in matched if any(s["s"]<b and s["e"]>a for s in source)}
        kept=[piece for s in source for piece in retain(s,matched,words,times,frame)] if touched else source
        removed.update(touched)
        if touched and not kept:
            plan.setdefault("skipped",[]).append({"what":name,"reason":"Entire Short was inside a spoken link section."})
            del records[name]
            plan.get("clips",{}).pop(name,None)
            continue
        if touched:
            cuts=[[s["s"],s["e"]] for s in kept]
            record.update(segments=kept,plan_exact=True,total=round(sum(b-a for a,b in cuts),3))
            if "plan_cuts" in record:record["plan_cuts"]=cuts
            if record.get("checked_cuts"):record["checked_cuts"]=cuts
        review=[(a,min(b,p["duration"])) for a,b in pending if any(s["s"]<b and s["e"]>a for s in kept)]
        if review:
            record["spoken_link_review"]=[list(pair) for pair in review]
            for a,b in review:
                note=f'Spoken link cue at {a:.2f}s: check through {b:.2f}s. The transcript could not confirm both cue boundaries within 20 seconds.'
                if note not in record["needs_call"]:record["needs_call"].append(note)
                messages.append(f"{name}: {note}")
        row=plan.get("clips",{}).get(name)
        if isinstance(row,dict):
            if touched:row["segments"]=[[s["first"],s["s"],s["last"],s["e"]] for s in kept]
            if review:
                notes=row.setdefault("needs_call",[])
                notes.extend(note for note in record["needs_call"] if note not in notes)
    if removed:messages.insert(0,f"Skipped {len(removed)} spoken link section(s) in the Shorts plan.")
    return messages
