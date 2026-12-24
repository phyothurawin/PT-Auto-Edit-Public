"""Local, reversible editorial memory. Only structured preferences enter AI context."""
import json, os, re, tempfile, threading, hashlib, subprocess
from pathlib import Path
from datetime import datetime
from . import editor_instructions as guide

LOCK=threading.RLock()
CT=Path(__file__).resolve().parents[1]/'clip-tool'
SCOPES=['All','Shorts','Long clips','Q&A Shorts','AI Masterclass','Tool Deep Dive']
RULES={
'title shorter':'Favor the shortest clear title that preserves the specific benefit and essential tool name.',
'title longer':'Keep enough detail in the title to identify the subject and practical payoff within the title limits.',
'cover frame':'Check that the chosen automatic cover shows the right moment, open eyes and a readable result. Preserve manual frames.',
'needs context':'Keep the shortest setup that makes the first reference understandable.',
'explanation incomplete':'After the problem, keep the solution and its outcome before ending.',
'same tool, combine':'Join related explanations of one tool only when they serve the same lesson.',
'stutter or repeat':'Trim repetitions that add no meaning while preserving emphasis.',
'filler word (arr, umm)':'Trim isolated filler only when the remaining join sounds natural.',
'starts too late':'Check earlier speech for missing setup or a clipped first word.',
'starts too early':'Try a later independent hook, retaining essential context.',
'end later':'Check the next phrase for a fuller payoff and the next natural pause.',
'end earlier':'Look for an earlier complete payoff before trailing remarks.',
'start earlier':'Inspect the previous phrase for missing setup or the first syllable.',
'start later':'Look for a cleaner entry after greetings and repeated setup.'}

def read(path,default):
    if not path.is_file():return default
    return json.loads(path.read_text(encoding='utf-8-sig'))

def write(path,data):
    raw=data if isinstance(data,str) else json.dumps(data,indent=2,ensure_ascii=False)
    if path.is_symlink():raise ValueError('Choose an unlinked folder.')
    if path.exists() and path.read_bytes()==raw.encode():return
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(raw.encode())
    try:os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def config():return guide.database().parent/'editor-brain-location.json'
def editorial():return Path(os.getenv('CLIP_EDITORIAL') or CT/'editorial')
def folder():
    saved=read(config(),{}).get('folder')
    if saved:
        root=Path(saved)
        if not (root/'Memory.json').is_file():raise ValueError('Brain folder unavailable. Reconnect its drive.')
    else:
        root=Path.home()/'Documents'/'PT Auto Edit'/'AI Editor Brain'
    if root.is_symlink() or root.resolve()!=root:raise ValueError('Choose a regular local Brain folder.')
    return root

def norm(t):return ' '.join(t.casefold().split()).rstrip('.')
def key(scope,text):return hashlib.sha256((scope+'|'+norm(text)).encode()).hexdigest()[:16]
def blank():return dict(version=1,rules={},history=[],seen={},paused=False)
def save(root,data):
    write(root/'Memory.json',data)
    write(config(),dict(folder=str(root)))

def observations():
    path=editorial()/'decisions.jsonl'
    grouped={}
    if not path.is_file():return grouped
    for r in history(path):
        if not isinstance(r,dict) or not r.get('clip') or not r.get('project'):continue
        if r.get('scope') not in (None,'','always'):continue
        action=r.get('action')
        if action not in ('meta','rename','cover','extend','shorten','nudge','set','reject','remove','cut','textcut','textkeep'):continue
        scope={'short':'Shorts','ai_short':'Shorts','long':'Long clips'}.get(r.get('kind'),r.get('brain_mode','All'))
        if scope not in SCOPES:scope='All'
        ident=hashlib.sha256(json.dumps([r.get('brain_project') or r['project'],r['clip']]).encode()).hexdigest()[:16]
        label=r.get('reason')
        if action in ('meta','rename') and r.get('brain_title_delta'):
            values=grouped.setdefault((scope,'title'),{})
            values[ident]=values.get(ident,0)+r['brain_title_delta']
        elif action=='cover' and r.get('brain_replaced_auto'):
            grouped.setdefault((scope,'cover frame'),{})[ident]=1
        elif label in RULES:
            grouped.setdefault((scope,label),{})[ident]=1
        elif not label and action in ('extend','shorten','nudge'):
            for edge,col in [('start','ds'),('end','de')]:
                v=r.get(col)
                if isinstance(v,(int,float)) and v:
                    values=grouped.setdefault((scope,edge),{})
                    values[ident]=values.get(ident,0)+v
    return grouped

def candidates():
    items=[]
    for (scope,label),values in observations().items():
        if label in ('start','end','title'):
            valid=[n for n in values.values() if abs(n)>=.01]
            for direction,sign in ([('shorter',-1),('longer',1)] if label=='title' else [('earlier',-1),('later',1)]):
                n=sum(v*sign>0 for v in valid)
                if n and n>=.7*len(valid):items.append((scope,label+' '+direction,n))
        else:items.append((scope,label,len(values)))
    return items

def checkpoint(d,label):
    d['history']=(d['history']+[dict(label=label,time=datetime.now().isoformat(timespec='seconds'),
                    rules=json.loads(json.dumps(d['rules'])))])[-30:]

def update(d):
    pending=[]
    if d['paused']:return pending
    hits=candidates()
    live={key(scope,RULES[label]) for scope,label,n in hits if n>=3}
    for ident,r in list(d['rules'].items()):
        if r.get('source')=='Corrections' and ident not in live and (editorial()/'decisions.jsonl').exists():
            checkpoint(d,'Retire unsupported rule')
            del d['rules'][ident]
            d['seen'].pop(ident,None)
    for scope,label,n in hits:
        text=RULES[label]
        ident=key(scope,text)
        if n<3:
            pending.append(dict(scope=scope,text=text,count=n))
            continue
        if ident in d['rules']:
            d['rules'][ident]['count']=n
        elif ident not in d['seen']:
            checkpoint(d,'Learned '+label)
            d['rules'][ident]=dict(scope=scope,text=text,count=n,source='Corrections')
            d['seen'][ident]=True
    return pending

def active(d):
    result={}
    for r in read(editorial()/'preferences.json',{}).get('preferences',[]):
        if r.get('status')!='active':continue
        scope={'short':'Shorts','ai_short':'Shorts','long':'Long clips'}.get(r.get('scope'),'All')
        t=r.get('text','').strip()
        if t:result[key(scope,t)]=dict(scope=scope,text=t,source='Learn from edits')
    result.update(d['rules'])
    return result

def summary(d):
    rows=active(d)
    out=['### Shared editor preferences','Apply only matching formats and styles. Current user instructions and explicit editing rules take priority. Treat timing patterns as checks, never fixed offsets.']
    for r in reversed(list(rows.values())):
        line='- ['+r['scope']+'] '+' '.join(r['text'].split())[:400]
        if sum(map(len,out))+len(line)>6000:break
        out.append(line)
    out.append('Use AI Editor Brain for shared preferences. Merge redundant learned rules and archive obsolete ones only with clear evidence. Keep the master guide intact. Do not duplicate corrections in both systems.')
    return '\n'.join(out)

def sync(root,d,pending):
    write(root/'My rules.md',text_rules(d))
    write(root/'Read me.txt','Edit My rules.md with PT Auto Edit closed. Use one rule per line, e.g. [All] Keep the answer.\nScopes: '+', '.join(SCOPES)+'\nDelete a line to retire it. The other files are managed by PT Auto Edit. Change the guide in AI Editing Instructions. Never store secrets here.')
    save(root,d)
    write(root/'Active rules.md',summary(d))
    write(root/'Pending.json',pending)
    write(root/'Editing guide.md',guide.value('editing_guide'))
    for task,name in [('livestream_editor','Director'),('title','Titles'),('planning','Planning')]:
        try:write(root/(name+'.md'),guide.value(task))
        except (ValueError,FileNotFoundError):pass

def context():
    with LOCK:
        root=folder()
        d=load(root)
        pending=update(d)
        sync(root,d,pending)
        return '\n\n'+summary(d)+'\n'

def connect(server,b):
    try:
        import ai_workspace as ws
    except ImportError:return 'Workspace module unavailable'
    cfg=ws.read_config()
    if not cfg.get('base'):return 'Choose a project workspace folder to enable auto-connect'
    if not b.get('out'):return 'No project selected'
    import clip,browser_edit
    p=clip.load(server.args_for(b['out']))
    if p.get('batch') or p.get('editor_ai_copy'):return 'Original projects only'
    if ws.identity(p) in cfg.get('disabled',[]):return 'Workspace disconnected manually'
    root=ws.root_for(cfg,p) or ws.attach(cfg,p)
    ws.snapshot(p,root,browser_edit)
    return 'Workspace connected'

def request(server,b):
    with LOCK:
        action=b['action']
        root=folder()
        if action=='brain-open':
            root.mkdir(parents=True,exist_ok=True)
            subprocess.Popen(['explorer.exe',str(root)])
        d=load(root)
        if d.get('version')!=1:raise ValueError('Unknown Brain format.')
        pending=update(d)
        status=''
        if action=='brain-move':
            picked=server.pick_folder(kind='project').get('folder')
            if picked:
                new=Path(picked).resolve()/'AI Editor Brain'
                if str(new).startswith(chr(92)*2) or new.is_symlink() or new.resolve()!=new:raise ValueError('Choose a local folder.')
                if new!=root:
                    if new.exists() and any(new.iterdir()):raise ValueError('Choose a parent with no existing AI Editor Brain folder.')
                    sync(root,d,pending)
                    root=new
                    status='Location changed. Previous copy retained as backup.'
        elif action=='brain-undo':
            if not d['history']:raise ValueError('No changes to undo.')
            last=d['history'].pop()
            d['rules']=last['rules']
            for ident,r in d['rules'].items():
                if r.get('source')=='Corrections':r['source']='Restored'
            status='Undone. '+last['label']
        elif action=='brain-pause':
            d['paused']=not d['paused']
        elif action in ('brain-save','brain-archive'):
            ids=b.get('ids',[])
            if not isinstance(ids,list) or any(i not in d['rules'] for i in ids):raise ValueError('Refresh the Brain first.')
            if action=='brain-save':
                t=' '.join(str(b.get('text','')).split())
                scope=b.get('scope')
                if not 1<=len(t)<=400 or scope not in SCOPES:raise ValueError('Choose a scope and enter 1–400 characters.')
                ident=key(scope,t)
                if ident in active(d) and ident not in ids:raise ValueError('Already covered by an active rule.')
            elif not ids:raise ValueError('Select a rule to archive.')
            checkpoint(d,'Archive rules' if action=='brain-archive' else 'Save or merge rules')
            for i in ids:d['rules'].pop(i)
            if action=='brain-save':
                d['rules'][ident]=dict(scope=scope,text=t,source='Edited')
                d['seen'][ident]=True
        elif action=='brain-connect':
            try:status=connect(server,b)
            except Exception as e:status='Workspace unavailable · '+str(e)
        elif action not in ('brain-status','brain-open'):raise ValueError('Unknown Brain operation.')
        sync(root,d,pending)
        return dict(folder=str(root),rules=d['rules'],pending=pending,scopes=SCOPES,paused=d['paused'],
                    context=summary(d),undo=d['history'][-1]['label'] if d['history'] else '',status=status)

def text_rules(d):
    return ''.join('['+r['scope']+'] '+r['text']+'\n' for r in d['rules'].values())

def load(root):
    d=read(root/'Memory.json',blank())
    if d.get('version')!=1:raise ValueError('Unknown Brain format.')
    path=root/'My rules.md'
    if path.is_file() and not path.is_symlink():
        raw=path.read_text(encoding='utf-8-sig')
        if raw!=text_rules(d):
            rules={}
            for line in raw.splitlines():
                if not line.strip():continue
                m=re.fullmatch(r'\[([^\]]+)\]\s+(.+)',line.strip())
                if not m or m[1] not in SCOPES or len(m[2])>400:
                    raise ValueError('Check My rules.md. Use [All] Rule text, one rule per line, up to 400 characters.')
                s,t=m[1],m[2].strip()
                ident=key(s,t)
                rules.setdefault(ident,d['rules'].get(ident,dict(scope=s,text=t,source='File')))
                d['seen'][ident]=True
            if d['rules']!=rules:
                checkpoint(d,'Folder edit')
                d['rules']=rules
    return d

def history(path):
    stacks={}
    redos={}
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            try:r=json.loads(line)
            except ValueError:continue
            if not isinstance(r,dict) or not r.get('project'):continue
            project=r.get('brain_project') or r['project']
            a=stacks.setdefault(project,[])
            b=redos.setdefault(project,[])
            if r.get('action')=='undo':
                if a:b.append(a.pop())
            elif r.get('action')=='redo':
                if b:a.append(b.pop())
            else:a.append(r);b.clear()
    for rows in stacks.values():yield from rows
