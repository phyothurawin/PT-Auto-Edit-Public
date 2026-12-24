"""Bounded, source-time operations shared by the two local editors."""
import hashlib
import json


def revision(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]


def require(test):
    if not test:
        raise ValueError("Invalid timeline request. Inspect the current project and check bounds.")


def number(x,lo,hi):
    require(type(x) in (int,float) and lo<=x<=hi)
    return x


def slot(i,rows):
    require(type(i) is int and 0<=i<len(rows))
    return rows[i]


def check(o,stamp):
    if o.get("revision")!=stamp:
        raise ValueError("Timeline changed. Inspect again before editing.")


def interval(o,duration):
    s=number(o["t0"],0,duration)
    e=number(o["t1"],s+.05,duration)
    return dict(t0=s,t1=e)


def pieces(rows,o):
    # Validate the entire operation before either editor writes a change.
    kept={i:[s,e] for i,s,e in rows}
    if o["action"]=="trim":
        i=o["seg"]
        require(type(i) is int and i in kept)
        a,b=kept[i]
        s=number(o.get("s",a),a,b)
        kept[i]=[s,number(o.get("e",b),s+.05,b)]
        return list(kept.values())
    ranges=o["ranges"]
    require(isinstance(ranges,list) and 1<=len(ranges)<=100)
    out=list(kept.values())
    for x,y in sorted(ranges,reverse=True):
        number(x,0,1e8)
        number(y,x+.01,1e8)
        for n,(a,b) in enumerate(out):
            if a+.05<x<y<b-.05:
                out[n:n+1]=[[a,x],[y,b]]
                break
        else:raise ValueError("Cut inside a kept segment, or trim its edge.")
    return out


def extras(result,o,words,mode):
    if o.get("rules") is True:
        import mcp_jobs
        result["rules"]=mcp_jobs.compact("editing",mode)
    if "words_from" in o:
        start=number(o["words_from"],0,1e8)
        result["words"]=[w for w in words() or [] if start<=w[1]<start+60][:400]
    return result


def source_check(p,o,rows,words,scan):
    """One explicit source preview or conservative cut suggestions, never a write."""
    if o["action"]=="frame":
        import base64,subprocess
        t=number(o["at"],0,p["duration"])
        proc=subprocess.run(["ffmpeg","-v","error","-nostdin","-ss",str(t),"-i",p["source"],
                             "-frames:v","1","-vf","scale=640:640:force_original_aspect_ratio=decrease",
                             "-f","image2pipe","-c:v","mjpeg","-"],capture_output=True,timeout=20)
        if proc.returncode or not proc.stdout:raise ValueError("No source frame here.")
        return dict(at=t,cover_image=base64.b64encode(proc.stdout).decode())
    quiet=scan()
    spoken=words() or []
    ranges=[]
    for _,s,e in rows:
        for start,end in quiet:
            a,b=round(start+.55,2),round(end-.45,2)
            if s+.05<start<end<e-.05 and b-a>=.25 and not any(x<b and y>a for _,x,y in spoken):
                ranges.append([a,b])
                if len(ranges)==100:return {"ranges":ranges,"limit":100}
    return {"ranges":ranges}
