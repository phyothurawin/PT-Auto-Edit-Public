"""Local interview layout analysis. Persist ordinary, editable source views."""
from pathlib import Path
import subprocess
import numpy as np


def layout(shots, width, height):
    rows = []
    for i, (start, end, split) in enumerate(shots):
        if split:
            w = min(width // 2, round(height * 9 / 8))
            h = min(height, round(w * 8 / 9))
            positions = [("screen", .25, .25), ("camera", .75, .75)]
        else:
            w, h = round(height * 9 / 16), height
            positions = [("screen", .5, .5)]
        for kind, x, y in positions:
            crop = dict(x=x-w/width/2, y=(1-h/height)/2, w=w/width, h=h/height)
            rows.append(dict(id=f"interview_{kind}_{i}", kind=kind, crop=crop,
                             start=start, end=end, x=.5, y=y, scale=1, radius=0,
                             shadow=0, hidden=False, follow_start=False, follow_end=False))
    return rows


def two_faces(frame, detector):
    h, w = frame.shape[:2]
    _, faces = detector.detect(frame)
    if faces is None:
        return False
    centers = [(x+s/2)/w for x,y,s,t,*_ in faces if y+t/2 < .8*h and s > w*.09]
    return any(.09 < x < .43 for x in centers) and any(.57 < x < .91 for x in centers)


def scan(source, cuts, width, height, *, skip_solo=False):
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Install opencv-python in Clip Tool's Python environment for interview framing.") from exc
    shots = []
    w, h = 384, round(384*height/width)
    model = Path(__file__).with_name("face_detection_yunet_2023mar.onnx")
    detector = cv2.FaceDetectorYN.create(str(model), "", (w,h), .7)
    for a,b in cuts:
        cmd = ["ffmpeg","-v","error","-nostdin","-ss",str(a),"-t",str(b-a),"-i",source,
               "-an","-vf",f"fps=4,scale={w}:{h},format=bgr24","-f","rawvideo","-"]
        start, prev, votes = a, None, []
        def finish(end):
            shots.append((start,end,bool(votes) and sum(votes)*2 >= len(votes)))
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
            try:
                i = 0
                while buf := proc.stdout.read(w*h*3):
                    if len(buf)!=w*h*3:
                        raise ValueError("Incomplete interview frame.")
                    frame = np.frombuffer(buf,np.uint8).reshape(h,w,3)
                    t = a+i/4
                    if prev is not None and t-start >= .5 and b-t >= .25 and cv2.absdiff(prev,frame).mean()>27:
                        finish(t)
                        start, votes = t, []
                    if len(votes)<5:
                        votes.append(two_faces(frame,detector))
                    prev = frame
                    i += 1
            finally:
                proc.stdout.close()
            if proc.wait() or not votes:
                raise ValueError("Unable to read interview frames. Check the source video.")
        finish(b)
    merged = []
    for a,b,pair in shots:
        if merged and merged[-1][1:] == (a,pair):
            merged[-1] = (merged[-1][0],b,pair)
        else:
            merged.append((a,b,pair))
    if not any(pair for _,_,pair in merged):
        if skip_solo:
            return []
        raise ValueError("No side-by-side faces detected. Existing framing kept.")
    return layout(merged,width,height)

