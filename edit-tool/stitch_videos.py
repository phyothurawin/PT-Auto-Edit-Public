"""Local Auto Edit stitch queue. Originals are input-only. No fallback from copy to encode."""
import atexit, json, os, re, secrets, shutil, subprocess, sys, tempfile, threading
from fractions import Fraction
from pathlib import Path
from urllib.parse import parse_qs
from pt_shared import export_settings

FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)
EXTS={'.mp4','.m4v','.mov','.mkv','.webm','.avi'}
LOCK=threading.RLock()
FILES={}
JOBS={}
CACHE=Path(tempfile.gettempdir())/'PT-Auto-Edit-Stitch'/secrets.token_hex(12)
atexit.register(shutil.rmtree,CACHE,ignore_errors=True)
MAX=100
INPUT_FORMATS='mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi'

def safe_name(name):
    if (not isinstance(name,str) or not name.strip() or name!=name.rstrip(' .') or
        re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or
        re.match(r'(?i)^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³]) *(\.|$)',name)):
        raise ValueError('Choose a valid filename without a path.')
    return name

def run(cmd,timeout=45):
    return subprocess.check_output(cmd,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS,timeout=timeout)

def pick():
    code="""import tkinter as tk, tkinter.filedialog as fd, json
root=tk.Tk()
root.withdraw()
root.attributes('-topmost',True)
print(json.dumps(fd.askopenfilenames(title='Add videos in playback order',filetypes=[('Videos','*.mp4 *.m4v *.mov *.mkv *.webm *.avi')])) )
"""
    return json.loads(run([sys.executable,'-c',code],None))

def number(v,default=0):
    try:return float(Fraction(str(v)))
    except (ValueError,ZeroDivisionError,OverflowError):return default

def stamp(p):
    st=p.stat()
    return st.st_size,st.st_mtime_ns

def probe(p):
    try:
        data=json.loads(run(['ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist',INPUT_FORMATS,'-show_streams','-show_format',
                              '-show_data_hash','sha256','-of','json',str(p)]))
    except (subprocess.SubprocessError,ValueError) as exc:
        raise ValueError('Cannot read '+p.name+'. Check the recording and FFprobe.') from exc
    streams=data.get('streams',[])
    videos=[s for s in streams if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')]
    audios=[s for s in streams if s['codec_type']=='audio']
    if len(videos)!=1 or len(audios)>1 or len(streams)!=1+len(audios):
        raise ValueError(p.name+' needs one video and at most one audio track. Remove extra streams first.')
    v=videos[0]; a=audios[0] if audios else {}
    fmt=data['format']
    dur=number(v.get('duration')) or number(fmt.get('duration'))
    if not 0<dur<864000 or not v.get('width') or not v.get('height'):raise ValueError('Invalid duration or size in '+p.name)
    rot=next((s['rotation'] for s in v.get('side_data_list',[]) if 'rotation' in s),0)%360
    w,h=v['width'],v['height']
    if rot in (90,270):w,h=h,w
    fps=v.get('avg_frame_rate','0')
    if not 1<=number(fps)<=120:fps=v.get('r_frame_rate','30')
    if not 1<=number(fps)<=120:fps='30'
    return dict(path=p,name=p.name,stamp=stamp(p),v=v,a=a,rot=rot,w=w,h=h,fps=fps,
                dur=dur,container=fmt['format_name'],length=number(fmt.get('duration'),dur))

def remember(path,temporary=False):
    p=Path(path).resolve()
    if not p.is_file() or p.suffix.lower() not in EXTS:raise ValueError('Choose a supported video file.')
    item=probe(p)
    item.update(temporary=temporary,id=secrets.token_hex(16))
    with LOCK:FILES[item['id']]=item
    return item

def upload(h,name):
    safe_name(name)
    size=int(h.headers.get('Content-Length',0))
    if not 0<size<=128*1024**3 or Path(name).suffix.lower() not in EXTS:raise ValueError('Drop a supported video.')
    CACHE.mkdir(parents=True,exist_ok=True)
    if size+128*1024**2>shutil.disk_usage(CACHE).free:raise ValueError('Low temporary space. Use Add videos to read originals.')
    d=Path(tempfile.mkdtemp(dir=CACHE))
    try:
        p=d/name
        with p.open('xb') as dest:
            while size:
                block=h.rfile.read(min(size,1024**2))
                if not block:raise ValueError('Transfer interrupted.')
                dest.write(block);size-=len(block)
        return remember(p,True)
    except BaseException:
        shutil.rmtree(d,ignore_errors=True);raise

def get(key):
    with LOCK:item=FILES.get(key)
    if not item:raise ValueError('This list expired. Add your videos again.')
    return item

def context(key):
    x=get(key)
    return export_settings.context(x['name'] if x['temporary'] else str(x['path']),'Auto Edit',
        'Shorts' if x['h']>x['w'] else 'Clips',folder='' if x['temporary'] else None)

def info(x):
    a=x['a'];v=x['v']
    return dict(id=x['id'],name=x['name'],duration=x['dur'],temporary=x['temporary'],
        location='Local temporary copy' if x['temporary'] else str(x['path']),
        detail=f"{x['w']} × {x['h']} · {number(x['fps']):.3f}".rstrip('0').rstrip('.')+
        " fps · "+v['codec_name'].upper()+" · "+(a['codec_name'].upper()+" "+str(a.get('sample_rate',''))+" Hz" if a else "Silent"))

def inspect(items,mode):
    if mode not in ('lossless','smart','standard'):raise ValueError('Choose an export mode.')
    first=items[0];has=any(x['a'] for x in items)
    rows=[];video=audio=False;fatal=False
    for x in items:
        v=x['v'];a=x['a'];bad=[];vr=[];ar=[]
        if v.get('color_transfer') in ('smpte2084','arib-std-b67'):bad.append('HDR')
        if 'mp4' not in x['container']:vr.append('container')
        if v['codec_name'] not in ('h264','hevc') or not v.get('extradata_hash'):vr.append('video codec')
        if x['rot']!=first['rot']:vr.append('rotation')
        if has and not a:ar.append('missing audio')
        if a and (a['codec_name']!='aac' or not a.get('extradata_hash') or 'mp4' not in x['container']):ar.append('audio format')
        if a and not first['a']:ar.append('audio added')
        if abs(number(v.get('start_time')))>0.06 or abs(x['length']-x['dur'])>0.08:vr.append('video timing')
        if a and (abs(number(a.get('duration'),x['dur'])-x['dur'])>0.06 or abs(number(a.get('start_time')))>0.06):
            ar.append('audio timing')
        for kind,fields,issues in [('v',[
            ('resolution','width height'),('video codec','codec_name profile level codec_tag_string'),
            ('frame rate','r_frame_rate'),('time base','time_base'),('pixel format','pix_fmt sample_aspect_ratio field_order'),
            ('color','color_space color_transfer color_range color_primaries'),('video settings','extradata_hash'),
            ('track order','index')],vr),('a',[
            ('audio format','codec_name profile codec_tag_string'),('sample rate','sample_rate time_base'),
            ('channels','channels channel_layout'),('audio settings','extradata_hash'),('track order','index')],ar)]:
            s=x[kind];ref=first[kind]
            if s and ref:
                for label,keys in fields:
                    if any(s.get(k)!=ref.get(k) for k in keys.split()):issues.append(label)
        # Extra/missing tracks in a concat demuxer list can confuse stream matching.
        if bool(a)!=bool(first['a']) and v['index']!=first['v']['index']:vr.append('track order')
        video|=bool(vr);audio|=bool(ar);fatal|=bool(bad)
        rows.append(dict(issues=list(dict.fromkeys(vr+ar)),hdr=bool(bad)))
    compatible=not(video or audio)
    encodeV=mode=='standard' or (mode=='smart' and video)
    encodeA=has and (mode=='standard' or (mode=='smart' and audio))
    block=''
    if mode=='lossless' and not compatible:block='Lossless requires matching streams. Select Smart or Standard to convert.'
    elif fatal and encodeV:block='HDR conversion is unavailable. Use matching HDR videos in Lossless.'
    elif len(items)<2:block='Add another video to stitch.'
    summary=('Encode video' if encodeV else 'Copy video')+' · '+('No audio' if not has else 'Encode audio' if encodeA else 'Copy audio')
    return dict(rows=rows,compatible=compatible,encodeV=encodeV,encodeA=encodeA,has=has,
                blocked=block,seconds=sum(x['dur'] for x in items),summary=summary)

class Cancelled(Exception):pass

def check(job):
    if job['cancel'].is_set():raise Cancelled()

def ff(job,args,work,start,span,seconds):
    check(job)
    with tempfile.TemporaryFile(dir=work) as log:
        cmd=['ffmpeg','-nostdin','-hide_banner','-v','warning','-y','-progress','pipe:1','-nostats']+args
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=log,creationflags=FLAGS) as proc:
            with LOCK:
                job['proc']=proc
                if job['cancel'].is_set():proc.kill()
            try:
                for line in proc.stdout:
                    if line.startswith(b'out_time_us='):
                        job['pct']=min(98,round(start+span*min(1,max(0,number(line.split(b'=')[1].decode().strip())/1e6/seconds))))
                code=proc.wait()
            finally:
                with LOCK:job['proc']=None
            check(job)
            log.seek(max(0,log.tell()-16384))
            msg=log.read().decode('utf8','replace')
            if code:raise ValueError('FFmpeg failed. '+msg[-700:])
            if re.search('corrupt|invalid data|error while decoding|non-monoton.*video',msg,re.I):
                raise ValueError('Damaged data or unreliable timestamps. Check the source. '+msg[-300:])
            if 'non-monoton' in msg.lower():job['note']='FFmpeg adjusted timestamps at a join. Check audio at the cuts.'

def manifest(work,label,paths,items):
    p=work/(label+'.ffconcat')
    def quote(path):
        s='file:'+path.as_posix()
        if '\n' in s or '\r' in s:raise ValueError('Rename the source without line breaks.')
        return "'"+s.replace("'","'\\''")+"'"
    p.write_text('ffconcat version 1.0\n'+''.join('file '+quote(src)+'\nduration %.9f\n'%x['dur'] for src,x in zip(paths,items)),encoding='utf-8')
    return ['-f','concat','-safe','0','-protocol_whitelist','file','-auto_convert','0','-i',str(p)]

def unchanged(items):
    for x in items:
        if stamp(x['path'])!=x['stamp']:raise ValueError(x['name']+' changed. Remove it and add it again.')

def publish(file,folder,stem):
    for n in range(1,10000):
        out=folder/(stem+('' if n==1 else f' ({n})')+'.mp4')
        try:
            if os.name=='nt':file.rename(out)
            else:os.link(file,out)
            return out
        except FileExistsError:continue
    raise ValueError('Choose a different output filename.')

def render(job,items,plan,folder,stem):
    unchanged(items)
    v,a=plan['encodeV'],plan['encodeA']
    first=items[0];seconds=plan['seconds']
    w,h=first['w']//2*2,first['h']//2*2
    rate=str(Fraction(first['fps']).limit_denominator(1001))
    originals=[x['path'] for x in items]
    with tempfile.TemporaryDirectory(prefix='.pt-stitch-',dir=folder) as temp:
        work=Path(temp);final=work/'joined.mp4'
        videos=[];audio=[];elapsed=0
        # Isolate copied tracks if the other stream has a different layout or time base.
        if v or a:
            for i,x in enumerate(items):
                check(job)
                job['message']=f'Preparing {i+1} of {len(items)} · '+x['name']
                stage=84*x['dur']/seconds
                source=['-protocol_whitelist','file','-format_whitelist',INPUT_FORMATS,'-i',str(x['path'])]
                vid=work/f'v{i}.mp4'
                video=['-map','0:v:0','-an','-map_metadata','-1','-map_chapters','-1']
                if v:
                    vf=(f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                        f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={rate},format=yuv420p')
                    video+=['-vf',vf,'-c:v','libx264','-preset','veryfast','-crf','18','-video_track_timescale','90000']
                else:video+=['-c:v','copy']
                audioPart=[]
                if plan['has']:
                    if a:
                        if not x['a']:source+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
                        af='aresample=48000:async=1:first_pts=0,apad,atrim=end_sample='+str(round(x['dur']*48000))
                        path=work/f'a{i}.wav'
                        audioPart=['-map','0:a:0' if x['a'] else '1:a:0','-vn','-af',af,'-ac','2','-ar','48000',
                                   '-c:a','pcm_s16le','-rf64','auto',str(path)]
                    else:
                        path=work/f'a{i}.m4a'
                        audioPart=['-map','0:a:0','-vn','-c:a','copy',str(path)]
                    audio.append(path)
                ff(job,source+video+[str(vid)]+audioPart,work,84*elapsed/seconds,stage,x['dur'])
                elapsed+=x['dur'];videos.append(vid)
        start=84 if videos else 0
        job['message']='Joining videos'
        args=['-copyts']+manifest(work,'video',videos or originals,items)
        if audio:args+=manifest(work,'audio',audio,items)
        args+=['-map','0:v:0','-c:v','copy','-map_metadata','-1','-map_chapters','-1']
        if plan['has']:
            args+=['-map','1:a:0' if audio else '0:a:0']
            args+=['-c:a','aac','-b:a','192k'] if a else ['-c:a','copy']
        ff(job,args+[str(final)],work,start,98-start,seconds)
        job.update(message='Checking the export',pct=99)
        result=probe(final)
        tolerance=max(.12,2/number(rate)+.002*len(items))
        if bool(result['a'])!=plan['has'] or abs(result['dur']-seconds)>tolerance:
            raise ValueError('Output length or tracks failed verification. Check the inputs or try Standard.')
        for k,encoded in [('v',v),('a',a)]:
            s=result[k]
            if not s:continue
            if abs(number(s.get('start_time')))>.10 or abs(number(s.get('duration'),seconds)-seconds)>tolerance:
                raise ValueError('Output timing failed verification. Check the source timestamps.')
            if not encoded:
                if k=='v' and (result['w'],result['h'],result['rot'])!=(first['w'],first['h'],first['rot']):
                    raise ValueError('The video orientation changed. No output was saved.')
                counts=[number(x[k].get('nb_frames')) for x in items]
                if s['codec_name']!=first[k]['codec_name'] or (all(counts) and number(s.get('nb_frames'))!=sum(counts)):
                    raise ValueError('Stream copy failed verification. No output was saved.')
        unchanged(items)
        with LOCK:
            check(job)
            out=publish(final,folder,stem)
            job.update(state='done',pct=100,message='Export finished',path=str(out))

def worker(job,*args):
    try:render(job,*args)
    except Cancelled:job.update(state='canceled',message='Export canceled.')
    except Exception as exc:
        if job['state']!='done':job.update(state='error',message=str(exc))

def status(job):
    return {k:job[k] for k in ('id','state','message','pct','note','path')}

def request(action,b,*,clip_import=False):
    if action=='pick':
        selected=pick()
        if len(selected)>MAX:raise ValueError('Choose up to 100 recordings.')
        rows=[];errors=[]
        for path in selected:
            try:rows.append(info(remember(path)))
            except (OSError,ValueError) as exc:errors.append(str(exc))
        return dict(files=rows,errors=errors)
    with LOCK:
        if action in ('status','cancel'):
            j=JOBS.get(b.get('job'))
            if not j:raise ValueError('Export session ended.')
            if action=='cancel' and j['state']=='running':
                j['cancel'].set()
                if j['proc'] and j['proc'].poll() is None:j['proc'].kill()
            return status(j)
        keys=b.get('ids',[])
        if not isinstance(keys,list) or not 1<=len(keys)<=MAX:raise ValueError('Choose up to 100 videos.')
        items=[get(k) for k in keys]
        if action=='release':
            if any(j['state']=='running' and set(keys).intersection(j['ids']) for j in JOBS.values()):
                raise ValueError('These videos are in use.')
            for x in items:
                FILES.pop(x['id'],None)
                if x['temporary']:shutil.rmtree(x['path'].parent,ignore_errors=True)
            return {}
        plan=inspect(items,b.get('mode','lossless'))
        if action=='inspect':return plan
        if action!='start':raise ValueError('Unknown stitch action.')
        if plan['blocked']:raise ValueError(plan['blocked'])
        if any(j['state']=='running' for j in JOBS.values()):raise ValueError('A stitch export is already running.')
        name=safe_name(str(b.get('name','')).strip())
        stem=safe_name(re.sub(r'(?i)\.mp4$','',name))
        if len(stem)>155:raise ValueError('Shorten the output filename.')
        dest=Path(export_settings.destination(b.get('dest',''))).resolve()
        if dest==CACHE or CACHE in dest.parents:raise ValueError('Choose a permanent export folder.')
        j=dict(id=secrets.token_hex(16),ids=keys,state='running',pct=0,message='Checking source files',path='',note='',cancel=threading.Event(),proc=None)
        # Mirror a distinct, non-project job for desktop lifetime and Windows progress.
        if clip_import:
            if b.get('confirmed') is not True:
                raise ValueError('Confirm stitching the videos before starting.')
            dest=dest/('Stitched '+j['id'][:12])
            dest.mkdir()
            elapsed=0
            j['boundaries']=[]
            for item in items:
                elapsed+=item['dur']
                j['boundaries'].append((item['path'].stem,elapsed))
        else:
            import editor
            key='stitch-'+j['id']
            with editor.LOCK:editor.JOBS[key]={'export':j}
        JOBS[j['id']]=j
        try:threading.Thread(target=worker,args=(j,items,plan,dest,stem),daemon=True).start()
        except Exception:
            if not clip_import:
                with editor.LOCK:editor.JOBS.pop(key,None)
            JOBS.pop(j['id'],None)
            raise
        for token in list(JOBS)[:-32]:
            if JOBS[token]['state']!='running':
                if not clip_import:
                    with editor.LOCK:editor.JOBS.pop('stitch-'+token,None)
                JOBS.pop(token,None)
        return status(j)

def post(h,url,*,clip_import=False):
    host=h.headers.get('Host','')
    if host not in {f'{n}:{h.server.server_port}' for n in ('localhost','127.0.0.1','[::1]')} or h.headers.get('Origin')!='http://'+host:
        return h.send(403,{'error':'Open Stitch Videos in local Auto Edit.'})
    action=url.path.split('/')[-1]
    if action=='upload':
        if h.headers.get('X-PT-Stitch')!='1':raise ValueError('Drop a video in Auto Edit.')
        return h.send(200,info(upload(h,parse_qs(url.query).get('name',[''])[0])))
    if h.headers.get_content_type()!='application/json':raise ValueError('Invalid request.')
    n=int(h.headers.get('Content-Length',0))
    if not 0<n<100000:raise ValueError('Invalid request size.')
    return h.send(200,request(action,json.loads(h.rfile.read(n)),clip_import=clip_import))
