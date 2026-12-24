"""Look for headline overlap on a small rendered cover, outside the playback loop."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import struct
import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def cascade():
    data=(Path(__file__).parent/"vendor"/"pico"/"facefinder").read_bytes()
    depth,count=struct.unpack_from("<ii",data,8)
    leaves=2**depth
    dtype=np.dtype([("tests","i1",(leaves-1,4)),("scores","<f4",(leaves,)),("minimum","<f4")])
    return depth,np.frombuffer(data,dtype=dtype,count=count,offset=16)


def faces(image):
    gray=image.convert("L")
    gray.thumbnail((200,340))
    pixels=np.asarray(gray)
    h,w=pixels.shape
    # Evaluate surviving windows together. Every feature is a pair of pixel samples.
    candidates=[]
    size=22
    while size<=min(w,h):
        margin=(size+1)//2
        yy,xx=np.mgrid[margin:h-margin:max(2,size//9),margin:w-margin:max(2,size//9)]
        if xx.size:candidates.extend(zip(yy.ravel(),xx.ravel(),np.repeat(size,xx.size)))
        size=round(size*1.19)
    if not candidates:return []
    yy,xx,sizes=np.asarray(candidates,dtype=np.int32).T
    scores=np.zeros(len(yy),dtype=np.float32)
    depth,trees=cascade()
    for tree in trees:
        node=np.ones(len(yy),dtype=np.int32)
        for _ in range(depth):
            a,b,c,d=tree["tests"][node-1].T
            left=pixels[yy+a*sizes//256,xx+b*sizes//256]
            right=pixels[yy+c*sizes//256,xx+d*sizes//256]
            node=node*2+(left<=right)
        scores+=tree["scores"][node-2**depth]
        keep=scores>tree["minimum"]
        if not keep.any():return []
        yy,xx,sizes,scores=yy[keep],xx[keep],sizes[keep],scores[keep]
    # Isolated weak detections are common on text or icons. Group nearby windows.
    detections=[]
    while len(scores):
        i=int(scores.argmax());s=sizes[i]
        neighbors=((xx-xx[i])**2+(yy-yy[i])**2 < (.38*s)**2) & (sizes>s*.55) & (sizes<s*1.8)
        if scores[neighbors].sum()>13:
            x,y,length=(float(v[neighbors].mean()) for v in (xx,yy,sizes))
            detections.append(((x-length/2)/w,(y-length/2)/h,length/w,length/h))
        xx,yy,sizes,scores=(v[~neighbors] for v in (xx,yy,sizes,scores))
    return detections


@lru_cache(maxsize=96)
def check(jpeg,ink,zoom=1):
    with Image.open(BytesIO(jpeg)) as picture: boxes=faces(picture)
    if not boxes:return "Check framing. A face could not be confirmed in this frame."
    with Image.open(BytesIO(ink)) as art:
        w,h=art.size
        dx,dy=(w-w/zoom)/2,(h-h/zoom)/2
        mask=art.getchannel("A").resize((180,320),Image.Resampling.BILINEAR,box=(dx,dy,w-dx,h-dy))
    for x,y,w,h in boxes:
        region=mask.crop((int(180*x),int(320*y),int(180*(x+w)),int(320*(y+h))))
        if np.count_nonzero(np.asarray(region)>72)>max(5,region.width*region.height*.025):
            return "The headline or icon may cover a face. Lower the speaker or pick a nearby frame."
    return ""
