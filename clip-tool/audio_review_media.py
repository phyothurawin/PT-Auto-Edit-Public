"""Bounded local FFmpeg review renders. No exports, network services or model downloads."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave

import source_waveform as waveform

RATE = 24000
FPS = 24


def sample(parts, duration, kind, index=0):
    """Source windows include discarded material. Join windows contain only kept speech."""
    spans=[(s,min(e,duration)) for _,s,e in parts]
    if not spans or any(a>=b for a,b in spans):
        raise ValueError("No playable ranges.")
    if kind in ("full","video"):
        return spans
    if type(index) is not int or not 0<=index<2*len(spans):
        raise ValueError("Choose an edge to audition.")
    i,side=divmod(index,2)
    if kind=="source":
        t=spans[i][side]
        return [(max(0,t-5),min(duration,t+5))]
    if kind!="join":
        raise ValueError("Unknown audition.")
    cut=sum(b-a for a,b in spans[:i+side])
    result=[]
    clock=0
    for a,b in spans:
        left,right=max(0,cut-5-clock),min(b-a,cut+5-clock)
        if left<right:
            result.append((a+left,a+right))
        clock+=b-a
    return result


def run(args, progress, pct, label):
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(["ffmpeg","-nostdin","-v","error","-y",*args],
                              creationflags=waveform.FLAGS,stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,stderr=err) as proc:
            try:
                while True:
                    try:
                        proc.wait(timeout=.15)
                        break
                    except subprocess.TimeoutExpired:
                        progress(pct,label)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            if proc.returncode:
                err.seek(max(0,err.seek(0,2)-390))
                raise ValueError("Could not make preview. "+err.read().decode(errors="replace").strip())


def render(p, spans, video, progress):
    source=Path(p["source"])
    media=source
    stream=waveform.audio_stream(source)
    if stream is None and p.get("audio"):
        media=Path(p["audio"])
        stream=waveform.audio_stream(media)
    if stream is None:
        raise ValueError("No audio track found.")
    identity=[3,waveform.identity(source),waveform.identity(media),stream,spans,video]
    key=hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:32]
    cache=p.dir/".cache"/"audio-review"
    cache.mkdir(parents=True,exist_ok=True)
    target=cache/(key+(".mp4" if video else ".wav"))
    if target.is_file() and target.stat().st_size>44:
        return target
    length=sum(b-a for a,b in spans)
    if length<=0 or length>4*3600:
        raise ValueError("Choose a preview up to four hours long.")
    if shutil.disk_usage(cache).free<length*(420000 if video else 220000)+16_000_000:
        raise ValueError("Free some disk space before making a review file.")
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        work=Path(temp)
        sound=work/"review.wav"
        picture=work/"review.h264"
        # One PCM clock for every edit. Encode AAC only once, without priming at each join.
        clock=0.
        with wave.open(str(sound),"wb") as wav, picture.open("wb") as frames:
            wav.setparams((2,2,RATE,0,"NONE","not compressed"))
            for j,(a,b) in enumerate(spans):
                message=f"Rendering part {j+1} of {len(spans)}"
                percent=int(88*clock/length)
                progress(percent,message)
                samples=round((clock+b-a)*RATE)-round(clock*RATE)
                count=round((clock+b-a)*FPS)-round(clock*FPS)
                clock+=b-a
                if samples<=0:continue
                def input_for(name):
                    return ["-ss",f"{a:.6f}","-t",f"{b-a+.12:.6f}","-threads","2","-i",str(name)]
                av=video and count>0
                args=input_for(source if av else media)
                second=av and source!=media
                if second:args+=input_for(media)
                pcm=work/"part.pcm"
                args+=["-map",f"{int(second)}:{stream}","-vn","-af",
                       f"aresample={RATE}:async=1:first_pts=0,apad=whole_len={samples},atrim=end_sample={samples}",
                       "-ac","2","-ar",str(RATE),"-f","s16le",str(pcm)]
                if av:
                    piece=work/"part.h264"
                    args+=["-map","0:v:0","-an","-vf",
                           f"setpts=PTS-STARTPTS,fps={FPS},scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                           "pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=0.2",
                           "-frames:v",str(count),"-c:v","libx264","-threads","2","-preset","veryfast",
                           "-bf","0","-crf","29","-f","h264",str(piece)]
                run(args,progress,percent,message)
                if pcm.stat().st_size!=samples*4:
                    raise ValueError("Unexpected audio duration. Check the recording and its track.")
                with pcm.open("rb") as f:
                    while data:=f.read(262144):
                        wav.writeframesraw(data)
                if av:
                    if piece.stat().st_size==0:
                        raise ValueError("Missing frames. Try the audio preview.")
                    with piece.open("rb") as f:shutil.copyfileobj(f,frames)
        result=sound
        if video:
            result=work/"review.mp4"
            run(["-fflags","+genpts","-r",str(FPS),"-i",str(picture),"-i",str(sound),
                 "-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","96k",
                 "-movflags","+faststart",str(result)],progress,91,"Finishing review MP4")
        progress(99,"Saving preview")
        os.replace(result,target)
    return target
