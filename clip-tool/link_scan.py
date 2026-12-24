"""Decode the finished picture once and reuse identical OCR samples."""
import subprocess
import tempfile
import numpy as np
from PIL import Image

RATE=8
FLAGS={"creationflags":getattr(subprocess,"CREATE_NO_WINDOW",0)}

def frames(media):
    cmd=["ffmpeg","-nostdin","-v","error","-threads","2","-i",str(media),"-map","0:v:0",
         "-vf",f"fps={RATE}:start_time=0:round=up,scale='min(iw,1440)':'min(ih,1920)':force_original_aspect_ratio=decrease",
         "-pix_fmt","gray","-c:v","pgm","-threads","1","-f","image2pipe","-"]
    with tempfile.TemporaryFile() as errors,subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=errors,**FLAGS) as proc:
        try:
            while header:=proc.stdout.readline():
                if header.strip()!=b"P5":raise ValueError("Invalid review frame.")
                width,height=map(int,proc.stdout.readline().split())
                if proc.stdout.readline().strip()!=b"255":raise ValueError("Unsupported review frame.")
                raw=proc.stdout.read(width*height)
                if len(raw)!=width*height:raise ValueError("Incomplete review frame.")
                yield Image.frombytes("L",(width,height),raw)
            if proc.wait():raise ValueError("FFmpeg could not finish decoding the Short.")
        finally:
            proc.stdout.close()
            if proc.poll() is None:proc.kill()

def small(im):
    image=im.copy();image.thumbnail((360,480),Image.Resampling.BILINEAR)
    return np.asarray(image)

def follow(previous,current,box,predicted):
    """Locate the last known text patch near the predicted pose at several scales."""
    h,w=previous.shape
    x,y,r,b=box
    x0,y0,x1,y1=[int(round(v*d)) for v,d in zip(box,(w,h,w,h))]
    if x1-x0<7 or y1-y0<5:return None
    template=previous[y0:y1,x0:x1]
    if not template.size or template.std()<8:return None
    # Limit work on large boxes; sample the visible glyph pattern.
    xs=np.linspace(1,template.shape[1]-2,min(30,template.shape[1]-2)).astype(int)
    ys=np.linspace(1,template.shape[0]-2,min(12,template.shape[0]-2)).astype(int)
    target=template[np.ix_(ys,xs)].astype(np.int16)
    px,py,pr,pb=predicted
    def find(scale):
        tw=max(4,round((pr-px)*w*scale));th=max(4,round((pb-py)*h*scale))
        if tw>w or th>h:return None
        dx=(xs*tw/template.shape[1]).astype(int);dy=(ys*th/template.shape[0]).astype(int)
        cx=round((px+pr)*w/2-tw/2);cy=round((py+pb)*h/2-th/2)
        def score(positions):
            X=positions[:,0,None,None]+dx[None,None,:];Y=positions[:,1,None,None]+dy[None,:,None]
            costs=np.mean(np.abs(current[Y,X].astype(np.int16)-target),axis=(1,2))
            costs+=.013*(np.abs(positions[:,0]-cx)+np.abs(positions[:,1]-cy))
            idx=int(np.argmin(costs));return float(costs[idx]),positions[idx]
        def grid(x,y,rad,stride):
            xx,yy=np.meshgrid(np.arange(max(0,x-rad),min(w-tw,x+rad)+1,stride),
                              np.arange(max(0,y-rad),min(h-th,y+rad)+1,stride))
            return np.column_stack((xx.ravel(),yy.ravel()))
        g=grid(cx,cy,min(26,max(10,round(h*.047))),3)
        if not len(g):return None
        _,(u,v)=score(g);cost,(u,v)=score(grid(u,v,3,1))
        return cost,[u/w,v/h,(u+tw)/w,(v+th)/h]
    candidates=[hit for scale in (1,.94,1.06) if (hit:=find(scale))]
    if not candidates:return None
    cost,pos=min(candidates,key=lambda r:r[0])
    return pos if cost<max(14,min(31,float(target.std())*.39)) else None

def refine(rows,buffer):
    """Anchor the local tracker at confirmed OCR observations. Flag uncertain jumps."""
    for row in rows:
        first_seen=row["observed"][0][0]
        entering=first_seen==buffer[-1][0]
        leaving=row["last"]==buffer[0][0]
        if entering or leaving:
            # Extend out from the nearest confirmed detection while the patch stays recognizable.
            anchor,*box=row["observed"][0 if entering else -1]
            sequence=buffer[::-1] if entering else buffer
            for (prev_t,prev),(t,img) in zip(sequence,sequence[1:]):
                tracked=box if np.array_equal(prev,img) else follow(prev,img,box,box)
                if tracked is None:
                    break
                box=tracked;row["samples"].append([t,*box])
            continue
        if row["last"]!=buffer[-1][0] or len(row["observed"])<2:continue
        t0,*left=row["observed"][-2];t1,*right=row["observed"][-1]
        if abs(t0-buffer[0][0])>1e-5 or t1<=t0:continue
        # At a hard cut, anchor each side independently. Never sweep the mask across
        # the screen to reach the new position in the first frame of the next shot.
        def scene_change(i):
            a=buffer[i-1][1][::4,::4].astype(np.int16)
            b=buffer[i][1][::4,::4]
            return np.mean(np.abs(a-b)>40)>.55
        cut=next((i for i in range(1,len(buffer)) if scene_change(i)),None)
        if cut is not None:
            row["uncertain"]=True
            def trace(sequence,box):
                for (_,prev),(t,img) in zip(sequence,sequence[1:]):
                    box=follow(prev,img,box,box) or box
                    row["samples"].append([t,*box])
                return box
            before=trace(buffer[:cut],left)
            trace(buffer[cut:][::-1],right)
            row["samples"].append([buffer[cut][0]-.00001,*before])
            continue
        # Check intermediate images even when the endpoints are the same (scroll and return).
        box=left
        for i,(t,img) in enumerate(buffer[1:-1],1):
            f=(t-t0)/(t1-t0)
            predicted=[a+(b-a)*f for a,b in zip(left,right)]
            if np.array_equal(buffer[i-1][1],img):tracked=box
            else:tracked=follow(buffer[i-1][1],img,box,predicted)
            if tracked is None:
                row["uncertain"]=True
                box=predicted
            else:box=tracked
            row["samples"].append([t,*box])

def finalize(rows):
    import link_motion
    for row in rows:
        observations=row.pop("observed")
        samples=sorted(row.pop("samples")+observations)
        row.pop("last");row.pop("previous")
        if len(observations)==1:row["uncertain"]=True
        # A common envelope size covers text as it scales; its centre follows the text.
        w=max(r-x for t,x,y,r,b in samples);h=max(b-y for t,x,y,r,b in samples)
        pts=[[t,max(0,min(1-w,(x+r-w)/2)),max(0,min(1-h,(y+b-h)/2))] for t,x,y,r,b in samples]
        x,y=pts[0][1:];row["box"]=[x,y,x+w,y+h]
        rel=link_motion.simplify([[round(t,6),round(u-x,6),round(v-y,6)] for t,u,v in pts])
        if any(abs(dx)>.001 or abs(dy)>.001 for _,dx,dy in rel):row["motion"]=rel
    return rows
