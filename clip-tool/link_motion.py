"""Link boxes in normalized output coordinates. Times are seconds on the owning clock."""
from bisect import bisect_right
import math

def at(points,t):
    i=bisect_right(points,t,key=lambda p:p[0])
    if i==0:return points[0][1:]
    if i==len(points):return points[-1][1:]
    a,b=points[i-1:i+1]
    f=(t-a[0])/(b[0]-a[0])
    return [x+(y-x)*f for x,y in zip(a[1:],b[1:])]

def slice_points(points,left,right,offset=0):
    return [[left+offset,*at(points,left)],
            *[[t+offset,*v] for t,*v in points if left<t<right],
            [right+offset,*at(points,right)]]

def simplify(points,tol=.001):
    """Keep turning points. Bound the maximum normalized interpolation error."""
    if len(points)<3:return points
    keep={0,len(points)-1};pending=[(0,len(points)-1)]
    while pending:
        first,last=pending.pop();a,b=points[first],points[last]
        if last<=first+1 or b[0]<=a[0]:continue
        error,index=0,first
        for i in range(first+1,last):
            t,*xy=points[i];f=(t-a[0])/(b[0]-a[0])
            distance=max(abs(x-u-(v-u)*f) for x,u,v in zip(xy,a[1:],b[1:]))
            if distance>error:error,index=distance,i
        if error>tol:
            keep.add(index);pending.extend(((first,index),(index,last)))
    return [points[i] for i in sorted(keep)]

def checked(points):
    if not isinstance(points,list) or len(points)>5000:raise ValueError("Invalid mask path.")
    previous=-math.inf
    out=[]
    for row in points:
        if not isinstance(row,list) or len(row)!=3:raise ValueError("Invalid mask position.")
        t,x,y=map(float,row)
        if not (math.isfinite(t) and previous<t and -1<=x<=1 and -1<=y<=1):raise ValueError("Invalid mask keyframe.")
        previous=t;out.append([t,x,y])
    return out

def output_points(mask,flow,scopes):
    points=mask.get("motion",[])
    if not points:return []
    out=[];clock=0
    for (s,e),scope in zip(flow,scopes):
        left=max(mask["t0"],s);right=min(mask["t1"],e)
        if (not mask.get("scope") or scope==mask["scope"]) and left<right:
            piece=slice_points(points,left,right,clock-s)
            # At a hard edit both sides can refer to different source positions.
            if out and abs(out[-1][0]-piece[0][0])<.000001:out[-1][0]-=.000001
            out.extend(piece)
        clock+=e-s
    return out

def position_expr(points,axis,base,limit,extent,dimension):
    """Balanced time expression for FFmpeg crop and overlay, including edge clamping."""
    values=[(r[0],min(1-extent,max(0,base+r[axis]))*dimension) for r in points]
    def interval(i,j):
        if j==i+1:
            t,x=values[i];end,y=values[j]
            if abs(y-x)<.05:return f"{x:.4f}"
            return f"({x:.4f}+({y-x:.5f})*clip((t-{t:.7f})/{end-t:.7f},0,1))"
        mid=(i+j)//2
        return f"if(lt(t,{values[mid][0]:.7f}),{interval(i,mid)},{interval(mid,j)})"
    value=interval(0,len(values)-1) if len(values)>1 else str(values[0][1])
    return f"'2*floor(clip({value},0,{limit})/2)'"
