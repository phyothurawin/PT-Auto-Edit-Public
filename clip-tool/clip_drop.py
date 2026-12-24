"""Find a dropped recording on disk. Browser fallback copies only on explicit request."""
from pathlib import Path, PureWindowsPath
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from urllib.parse import parse_qs, urlsplit

VIDEO = {'.mov','.mp4','.webm','.m4v','.mkv'}
BLOCK = 65536
COPY_LOCK = threading.Lock()

def validate(name, folder=False):
    if (not isinstance(name,str) or not name or name in ('.','..') or
        name.rstrip(' .')!=name or name!=PureWindowsPath(name).name or
        re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or
        re.match(r'^(?:CON|PRN|AUX|NUL|CONOUT\$|CONIN\$|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)',name,re.I)):
        raise ValueError('Drop a single video or folder with a valid name.')
    if not folder and Path(name).suffix.lower() not in VIDEO:
        raise ValueError('Drop an MP4, MOV, MKV, WebM or M4V recording.')

def fingerprint(path,size):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for offset in (0, max(0,(size-BLOCK)//2), max(0,size-BLOCK)):
            f.seek(offset)
            h.update(f.read(BLOCK))
    return h.hexdigest()

# Read only Explorer locations and selected items. No dropped text is evaluated.
SHELL=r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$s = New-Object -ComObject Shell.Application
$folders = @()
$selected = @()
foreach ($w in $s.Windows()) {
  if ($w.FullName -notmatch '(?i)\\explorer\.exe$') {continue}
  $folders += $w.Document.Folder.Self.Path
  foreach ($item in $w.Document.SelectedItems()) {
    if ($item.IsFileSystem) {$selected += $item.Path}
  }
}
$folders += [Environment]::GetFolderPath('DesktopDirectory')
$folders += $s.NameSpace('shell:Downloads').Self.Path
@{folders=$folders;selected=$selected} | ConvertTo-Json -Compress
"""

def explorer():
    if os.name!='nt':return [],[]
    exe=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        p=subprocess.run([str(exe),'-NoLogo','-NoProfile','-NonInteractive','-STA','-Command',SHELL],
                         capture_output=True,timeout=3,creationflags=subprocess.CREATE_NO_WINDOW)
        result=json.loads(p.stdout.decode('utf-8-sig'))
        def paths(field):
            return [Path(x) for x in result[field] if x and Path(x).is_absolute()]
        return paths('selected'),paths('folders')
    except (OSError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired):
        return [],[]

def locate(drop,registry,streams,cache):
    name=drop.get('name')
    folder=drop.get('kind')=='folder'
    validate(name,folder)
    size=drop.get('size')
    sig=drop.get('signature')
    modified=drop.get('modified')
    selected,opened=explorer()
    def matches(candidates):
        hits=set()
        for path in candidates:
            if path.name.casefold()!=name.casefold():continue
            try:
                if not path.is_absolute() or path.is_relative_to(cache):continue
                if folder:
                    if path.is_dir():hits.add(path.resolve())
                    continue
                if not path.is_file():continue
                info=path.stat()
                if info.st_size!=size:continue
                if modified and abs(info.st_mtime_ns//1000000-modified)>2:continue
                if sig and fingerprint(path,size)!=sig:continue
                if not sig and not modified:continue
                hits.add(path.resolve())
            except (OSError,ValueError,RuntimeError):continue
        return hits
    def result(hits):
        if len(hits)==1:return {'path':str(next(iter(hits)))}
        return {'path':'','choices':sorted(map(str,hits))}
    chosen=matches(selected)
    if chosen:return result(chosen)
    home=Path.home()
    known={Path(r['folder']) for r in registry if r.get('folder')}
    roots=set(opened)|known|{p.parent for p in known}|{streams,home/'Desktop',home/'Downloads',home/'Videos'}
    try:
        if streams.is_dir():roots.update(p for p in streams.iterdir() if p.is_dir())
    except OSError:pass
    candidates={p/name for p in roots}
    if folder:candidates.update(roots)
    return result(matches(candidates))

def import_file(stream,size,name,sig,cache,probe):
    validate(name)
    if not 0<size<=1024**4 or not re.fullmatch('[0-9a-f]{64}',sig):
        raise ValueError('Drop a readable, nonempty video again.')
    cache.mkdir(parents=True,exist_ok=True)
    if not COPY_LOCK.acquire(blocking=False):
        raise ValueError('Another recording is being copied. Try again when it finishes.')
    try:
        if shutil.disk_usage(cache).free < size+128*1024**2:
            raise ValueError('Not enough free space for this copy. Open the source folder in Explorer and drop the video again.')
        with tempfile.TemporaryDirectory(dir=cache) as work:
            path=Path(work)/name
            full=hashlib.sha256()
            with path.open('xb') as dest:
                left=size
                while left:
                    block=stream.read(min(left,1024**2))
                    if not block:raise ValueError('Copy stopped before the video finished.')
                    dest.write(block)
                    full.update(block)
                    left-=len(block)
            if fingerprint(path,size)!=sig:raise ValueError('The recording changed. Drop it again.')
            try:probe(path)
            except (Exception,SystemExit) as exc:
                raise ValueError('This file could not be read as a video. Check it opens normally.') from exc
            target=cache/full.hexdigest()[:24]
            if target.is_symlink():raise ValueError('The local copy folder is linked. Use the original.')
            target.mkdir(exist_ok=True)
            final=target/name
            if final.is_symlink():raise ValueError('The local copy is linked. Use the original.')
            if final.exists():
                if final.stat().st_size!=size or fingerprint(final,size)!=sig:
                    raise ValueError('The saved copy changed. Use the original.')
            else:path.rename(final)
            return {'path':str(final)}
    finally:COPY_LOCK.release()

def handle(server,cache,probe):
    server.close_connection=True
    host=server.headers.get('Host','')
    if host not in {f'{h}:{server.server.server_port}' for h in ('127.0.0.1','localhost','[::1]')} or server.headers.get('Origin')!='http://'+host:
        return server.send(403,{'error':'Open Clip Tool in its local window.'})
    try:
        q=parse_qs(urlsplit(server.path).query)
        if server.headers.get('X-Clip-Drop')!='1':raise ValueError('Use the Clip Tool drop area.')
        result=import_file(server.rfile,int(server.headers.get('Content-Length',0)),
                           q.get('name',[''])[0],q.get('signature',[''])[0],cache,probe)
    except (ValueError,OSError) as exc:return server.send(400,{'error':str(exc)})
    return server.send(200,result)
