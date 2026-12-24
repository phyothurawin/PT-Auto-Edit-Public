"""Measure changes in speech timing around a freeze. Uncertain sections keep their original sound."""
import math
import statistics

import numpy as np
from PIL import Image
from cover_review import faces
from sync_media import ffmpeg, run, unrestricted

FPS, RATE, W, H = 25, 16000, 200, 300
WINDOW = 5.6
MAX_LAG = 25   # ±1 second; leave larger slips to review
STEP = 18.0


def smooth(x, n):
    half = n//2
    return np.convolve(np.pad(x, (half, half), mode="edge"), np.ones(n)/n, mode="valid")


def band(x):
    x = np.asarray(x, dtype=float)
    return smooth(x, 3) - smooth(x, 27)


def norm(x):
    x = x - np.mean(x)
    return x / max(.000001, np.linalg.norm(x))


def observation(features,envelope):
    v=np.stack([band(col) for col in np.asarray(features).T],axis=1)
    velocity=np.roll(v,-1,axis=0)-np.roll(v,1,axis=0)
    return np.column_stack((v,velocity)),band(envelope)


def learn(windows):
    """Fit this speaker's mouth-to-speech relationship using only pre-freeze speech."""
    v=np.vstack([x[4:-4] for x,y in windows])
    y=np.concatenate([y[4:-4]/max(.1,y.std()) for x,y in windows])
    scale=np.maximum(v.std(axis=0),.0001)
    v=v/scale
    weights=np.linalg.solve(v.T@v/len(v)+3*np.eye(v.shape[1]),v.T@y/len(v))
    return weights/scale


def measure(window,weights):
    v,a=window
    prediction=v@weights
    margin=MAX_LAG+1
    n=len(a)
    speech=norm(a[margin:n-margin])
    table=[float(norm(prediction[margin-i:n-margin-i])@speech) for i in range(-MAX_LAG,MAX_LAG+1)]
    best=int(np.argmax(table))
    gap=table[best]-max(val for j,val in enumerate(table) if abs(j-best)>3)
    ok=0<best<2*MAX_LAG and table[best]>=.40 and gap>=.085
    return dict(lag=round((best-MAX_LAG)/FPS,3),score=round(table[best],3),margin=round(gap,3),
                reliable=ok,curve=table,reason="" if ok else "Mouth and speech timing give no clear match.")


def lip_features(frames, gate):
    marks = list(range(0,len(frames),max(1,round(1.4*FPS))))
    if len(frames)-1 != marks[-1]:
        marks.append(len(frames)-1)
    hits = []
    for i in marks:
        gate()
        candidates = faces(Image.fromarray(frames[i]))
        if len(candidates) > 1:
            return None, "More than one face is visible."
        if candidates:
            x,y,w,h = candidates[0]
            if w*W >= 25 and h*H >= 25:
                hits.append((i, np.array([x*W,y*H,w*W,h*H])))
    if len(hits)<3 or hits[0][0]>FPS or hits[-1][0]<len(frames)-1-FPS:
        return None, "A single visible speaker could not be tracked."
    indices, boxes = zip(*hits)
    for (i,p),(j,q) in zip(hits,hits[1:]):
        if j-i>2.9*FPS or np.linalg.norm((p[:2]+p[2:]/2)-(q[:2]+q[2:]/2))>min(p[2],q[2])*.55:
            return None, "The speaker moved out of view or the shot changed."
    boxes = np.asarray(boxes)
    track = np.array([np.interp(np.arange(len(frames)),indices,col) for col in boxes.T]).T
    last = None
    anchor = None
    features = []
    for i,(frame,(x,y,w,h)) in enumerate(zip(frames,track)):
        if i%15==0:
            gate()
        box = (round(x),round(y),round(x+w),round(y+h))
        crop = np.asarray(Image.fromarray(frame).crop(box).resize((48,48),Image.Resampling.BILINEAR),dtype=float)
        lum = crop @ np.array([.299,.587,.114])
        # Register the eyes and nose to a common reference so camera shake does not mimic speech.
        ref = lum[14:29,13:35]
        if anchor is None:
            anchor=ref-ref.mean()
        search=np.lib.stride_tricks.sliding_window_view(lum[10:33,9:39], ref.shape)
        distance=np.mean((search-search.mean(axis=(-1,-2),keepdims=True)-anchor)**2,axis=(-1,-2))
        iy,ix=np.unravel_index(distance.argmin(),distance.shape)
        anchor=.90*anchor+.10*(search[iy,ix]-search[iy,ix].mean())
        lum=np.roll(lum,(4-int(iy),4-int(ix)),axis=(0,1))
        crop=np.roll(crop,(4-int(iy),4-int(ix)),axis=(0,1))
        mouth = lum[33:46,13:36]
        lips = crop[33:46,13:36]
        cheek = (lum[24:34,7:15].mean()+lum[24:34,34:42].mean())/2
        red = lips[:,:,0]-(lips[:,:,1]+lips[:,:,2])/2
        # A tight dark interior, exposed teeth and lower-jaw motion provide complementary evidence.
        dy = 0.
        if last is not None:
            # Compensate common small head translations using the upper face.
            shifts = [(abs(lum[13:29,12:36]-last[13+j:29+j,12+k:36+k]).mean(),j,k)
                      for j in (-2,0,2) for k in (-2,0,2)]
            _,j,k=min(shifts)
            dy = abs(lum[33:45,14:35]-last[33+j:45+j,14+k:35+k]).mean()
        # Let the pre-freeze reference learn which parts of this speaker's mouth track speech.
        patch=lum[30:46,12:36]
        chroma=(crop[:,:,0]-crop[:,:,1])[30:46,12:36]
        def cells(arr):
            return arr.reshape(4,4,6,4).mean(axis=(1,3)).ravel().tolist()
        movement=abs(patch-last[30:46,12:36]) if last is not None else patch*0
        last=lum
        features.append([np.percentile(mouth,15)-cheek, np.percentile(mouth,85)-cheek,
                         mouth.std(), np.mean(mouth<cheek*.5), np.mean(red),
                         np.mean((lips[:,:,1] > cheek*.91) & (red < 30)), dy]+cells(patch-cheek)+cells(chroma)+cells(movement))
    return features, ""


def sample(path, info, t, gate=unrestricted):
    video = info["video"]["index"]
    audio = info["audio"]["index"]
    vf = f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=decrease:flags=bilinear,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    args = ffmpeg()+["-ss",f"{t:.4f}","-i",path,"-t",str(WINDOW)]
    vid = run(args+["-map",f"0:{video}","-vf",vf,"-an","-threads","1","-pix_fmt","rgb24","-f","rawvideo","-"],gate)
    frames=np.frombuffer(vid,dtype=np.uint8).reshape(-1,H,W,3)
    no = lambda reason: dict(t=round(t,3), reliable=False, reason=reason)
    if len(frames) < 5*FPS:
        return no("The speech sample is too short.")
    aud = run(args+["-map",f"0:{audio}","-af",f"aresample={RATE}:async=1:first_pts=0,highpass=f=160,lowpass=f=3800",
                    "-ac","1","-ar",str(RATE),"-f","f32le","-"],gate)
    data = np.frombuffer(aud,dtype="<f4")
    n = min(len(frames),len(data)//(RATE//FPS))
    if n < 5*FPS:
        return no("There is too little audio at this point.")
    rms=np.sqrt(np.mean(data[:n*(RATE//FPS)].reshape(n,-1)**2,axis=1))
    if np.percentile(rms,80)<.0015 or np.percentile(rms,85)<1.45*max(.0001,np.percentile(rms,20)):
        return no("The speech signal is too quiet or steady.")
    features,reason=lip_features(frames[:n],gate)
    if features is None:
        return no(reason)
    return dict(t=round(t,3), signals=observation(features,np.log(rms+.002)))


def positions(start, end):
    """Cover both ends and sample throughout. Two adjacent independent windows are required."""
    available = end-start-WINDOW
    if available < WINDOW:
        return []
    anchors = [start,start+WINDOW,max(start,end-WINDOW)]
    count = math.ceil(available/STEP)
    anchors.extend(start+available*i/count for i in range(1,count))
    selected=[]
    for t in sorted(set(round(x,3) for x in anchors)):
        if not selected or t-selected[-1] >= WINDOW-.001:
            selected.append(t)
        elif end-WINDOW-t < .002 and len(selected)>1 and t-selected[-2]>=WINDOW:
            selected[-1]=t
    return selected


def baseline(readings):
    good=[r for r in readings if r.get("reliable")]
    if len(good)<2:
        return None
    best=[]
    for center in good:
        if abs(center["lag"])>.16:
            continue
        members=[r for r in good if abs(r["lag"]-center["lag"])<=.081 and abs(r["lag"])<=.16]
        if len(members)>len(best):
            best=members
    if len(best)<2 or len(best)<.6*len(good):
        return None
    if all("t" in r for r in best) and max(r["t"] for r in best)-min(r["t"] for r in best)<WINDOW-.005:
        return None
    return statistics.median(r["lag"] for r in best)


def corroborate(readings):
    # Two disjoint speech samples can support the same lag even when one alone has a second peak.
    for a,b in zip(readings,readings[1:]):
        if "curve" not in a or "curve" not in b or a["reliable"] and b["reliable"]:
            continue
        joint=(np.array(a["curve"])+b["curve"])/2
        i=int(np.argmax(joint))
        if not 1<=i<len(joint)-1 or joint[i]<.40 or joint[i]-max(x for j,x in enumerate(joint) if abs(j-i)>3)<.10:
            continue
        if any(r["curve"][i]<.30 or max(r["curve"])-r["curve"][i]>.085 or
               r["reliable"] and abs(round(r["lag"]*FPS)+MAX_LAG-i)>2 for r in (a,b)):
            continue
        for r in (a,b):
            if not r["reliable"]:
                r.update(lag=(i-MAX_LAG)/FPS,reliable=True,reason="")
    for r in readings:
        r.pop("curve",None)


def decide(event, end, reference, readings):
    start, resume = event
    row=dict(freeze=round(start,3),resume=round(resume,3),start=round(resume,3),end=round(end,3),
             delay=0.,decision="review",samples=readings)
    if end-resume < .15:
        row.update(start=round(start,3),reason="Recording or next freeze begins before lip sync can be checked.")
        return row
    if reference is None:
        row["reason"]="A reliable in-sync reference before the freeze could not be established."
        return row
    if len(readings)<2:
        row["reason"]="The gap between freezes is too short for two independent speech checks."
        return row
    lags = [r["lag"]-reference for r in readings if r.get("reliable")]
    if lags:
        guess = round(-statistics.median(lags),3)
        row["delay"]=guess if abs(guess)>=.1 else 0.
    if len(lags)!=len(readings):
        row["reason"]=next(r["reason"] for r in readings if not r.get("reliable"))
        return row
    if max(lags)-min(lags)>.081:
        if abs(lags[0])>=.16 and abs(lags[0]-lags[1])<=.08:
            row["delay"]=round(-statistics.mean(lags[:2]),3)
            for idx,v in enumerate(lags[2:],2):
                if abs(v)<=.081:
                    row["end"]=round((readings[idx-1]["t"]+WINDOW+readings[idx]["t"])/2,3)
                    break
        row["reason"]="Sync changes within this section. Check the suggested range and set the end where speech lines up again."
        return row
    if max(map(abs,lags))<=.081:
        row.update(decision="keep", delay=0., reason="Independent speech checks stayed in sync.")
    elif min(map(abs,lags))>=.159 and all(abs(v+row["delay"])<=.081 for v in lags):
        row.update(decision="fix",reason="Independent checks agree on the change in speech timing.")
    else:
        row["reason"]="The measured change is too small or inconsistent for automatic repair."
    return row


def reference_model(path,info,earliest,first,gate,progress):
    limit=first-.1-WINDOW
    left=max(earliest+.08,first-42)
    times=[round(limit-k*WINDOW,3) for k in range(7) if limit-k*WINDOW>=left]
    for k in range(7):
        t=round(left+k*WINDOW,3)
        if t<=limit and all(abs(t-u)>1 for u in times):
            times.append(t)
    before=[]
    for index,t in enumerate(sorted(times)):
        progress(index/max(1,len(times)))
        item=sample(path,info,t,gate)
        if "signals" in item:
            before.append((t,item["signals"]))
    checks=[]
    for t,window in before:
        # Hold out every training window that shares any frame with this reference.
        others=[v for u,v in before if abs(u-t)>=WINDOW-.001]
        if len(others)>=2:
            checks.append(dict(t=t,**measure(window,learn(others))))
    reference=baseline(checks)
    return reference,learn([v for _,v in before]) if reference is not None else None


def retry_weak_window(path, info, readings, weights, start, end, gate):
    """Try nearby speech when a single weak sample is holding up an otherwise consistent section."""
    weak = [i for i,r in enumerate(readings) if not r.get("reliable")]
    good = [r["lag"] for r in readings if r.get("reliable")]
    if len(weak) != 1 or not good or max(good)-min(good) > .081:
        return
    i = weak[0]
    original = readings[i]
    if original.get("reason") not in ("The speech signal is too quiet or steady.",
                                      "Mouth and speech timing give no clear match."):
        return
    left = max(start, readings[i-1]["t"]+WINDOW) if i else start
    right = min(end, readings[i+1]["t"])-WINDOW if i+1 < len(readings) else end-WINDOW
    for shift in (1.4,-1.4):
        t = round(original["t"]+shift,3)
        if t < left-.001 or t > right+.001:
            continue
        sample_row = sample(path, info, t, gate)
        signals = sample_row.pop("signals",None)
        if signals is not None:
            result = measure(signals,weights)
            if result["reliable"]:
                result.pop("curve",None)
                readings[i] = dict(t=t, **result)
                return


def analyze(path,info,ranges,gate=unrestricted,update=lambda x:None):
    reference,weights=None,None
    events=[]
    for i,(a,b) in enumerate(ranges):
        gate()
        end=ranges[i+1][0] if i+1<len(ranges) else info["duration"]
        if reference is None:
            earliest=ranges[i-1][1] if i else 0.
            reference,weights=reference_model(path,info,earliest,a,gate,lambda f:update((i+.3*f)/len(ranges)))
        times=positions(b+.08,end-.08) if weights is not None else []
        readings=[]
        for j,t in enumerate(times):
            update((i+.3+.7*j/max(1,len(times)))/len(ranges))
            item=sample(path,info,t,gate)
            signals=item.pop("signals",None)
            if signals is not None:
                item.update(measure(signals,weights))
            readings.append(item)
        corroborate(readings)
        retry_weak_window(path,info,readings,weights,b+.08,end-.08,gate)
        row=decide((a,b),end,reference,readings)
        row["reference"]=reference
        if row["decision"] == "fix":
            offset = quiet_boundary(path, info, row, gate)
            if offset is None:
                row.update(decision="review", reason="The timing shift is consistent, but the repair would trim audible sound. Original audio kept.")
            elif offset:
                edge = "start" if row["delay"] < 0 else "end"
                row[edge] = round(row[edge] + offset, 3)
                row["reason"] += " The correction starts or ends in a nearby quiet gap."
        events.append(row)
        update((i+1)/len(ranges))
    return events


def quiet_boundary(path, info, row, gate):
    """Find the nearest quiet edit inside the verified range; never discard a word to shift a track."""
    rate = 8000
    duration = abs(row["delay"])
    # Move at most one second inward, leaving any preceding/following region as recorded.
    search = min(1., max(0., row["end"]-row["start"]-duration-.02))
    advance = row["delay"] < 0
    start = row["start"] if advance else row["end"]-duration-search
    cmd = ffmpeg()+["-ss", f"{start:.6f}", "-i", path, "-map", f"0:{info['audio']['index']}",
                    "-af", "aresample=8000:async=1:first_pts=0", "-t", f"{duration+search:.6f}",
                    "-ar", str(rate), "-f", "f32le", "-"]
    channels = int(info["audio"]["channels"])
    data = np.frombuffer(run(cmd,gate), dtype="<f4").reshape(-1,channels)
    length = round(duration*rate)
    for step in range(1+int(search/.02+.00001)):
        distance = step*.02
        pos = round((distance if advance else search-distance)*rate)
        chunk = data[pos:pos+length]
        if len(chunk) == length and np.max(np.sqrt(np.mean(chunk**2,axis=0))) < .012 and np.max(np.percentile(abs(chunk),99,axis=0)) < .05:
            return distance if advance else -distance
    return None
