"""App-owned dotenv file outside the installation. Never evaluate values as shell code."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time

VARIABLES={"ocr-space":"OCR_SPACE_API_KEY","coverr":"COVERR_API_KEY","pexels":"PEXELS_API_KEY","elevenlabs":"ELEVENLABS_API_KEY",
           "takeover":"PT_TAKEOVER_API_KEY","mixroute":"MIXROUTE_API_KEY","agent":"AI_AGENT_API_KEY",
           **{"studio-"+s:"PT_AI_"+s.upper()+"_KEY" for s in ("card","flashx","qwen","luna")}}
BASES={"takeover":"https://api.openai.com/v1","agent":"https://api.z.ai/api/paas/v4","studio-card":"https://api.z.ai/api/paas/v4",
       "studio-flashx":"https://api.z.ai/api/paas/v4","studio-qwen":"https://openrouter.ai/api/v1",
       "studio-luna":"https://api.openai.com/v1"}
LINE=re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
MUTEX=threading.RLock()

def location(app=None):
    if override:=os.environ.get("PT_AUTO_EDIT_ENV"):return Path(override).expanduser().resolve()
    app=Path(app or Path(__file__).resolve().parents[1]).resolve()
    return app.parent/(app.name+"-Config")/".env"

def template():
    lines=["# PT Auto Edit provider keys. Keep this file on your computer.",
           "# Settings can update this file. A key is used only with its matching provider URL."]
    for name,var in VARIABLES.items():
        lines.append(var+"=")
        if name in BASES:lines.append(var+"_BASE="+BASES[name])
    return "\n".join(lines)+"\n"

def atomic(path,text):
    temp=None
    try:
        with tempfile.NamedTemporaryFile(prefix=".env.",dir=path.parent,mode="w",encoding="utf-8",delete=False) as f:
            temp=Path(f.name);f.write(text);f.flush();os.fsync(f.fileno())
        for attempt in range(10):
            try:os.replace(temp,path);break
            except PermissionError:
                if attempt==9:raise
                time.sleep(.025*(attempt+1))
    finally:
        if temp is not None:temp.unlink(missing_ok=True)

@contextmanager
def locked(path):
    path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    with MUTEX,(path.parent/(path.name+".lock")).open("a+b") as f:
        if os.name=="nt":
            import msvcrt
            if f.seek(0,2)==0:f.write(b"0");f.flush()
            f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX)
        try:yield
        finally:
            if os.name=="nt":
                f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(f.fileno(),fcntl.LOCK_UN)

def ensure(app=None):
    path=location(app);ignore=path.parent/".gitignore"
    # Including the sibling folder in a parent backup repository must also ignore live secrets.
    if path.is_file() and ignore.is_file():return path
    with locked(path):
        if not ignore.exists():
            atomic(ignore,".env\n.env.*\n"+(path.name+"\n"+path.name+".lock\n" if path.name!=".env" else ""))
        if not path.exists():atomic(path,template())
    return path

def parse(text):
    values={}
    for line in text.splitlines():
        m=LINE.match(line)
        if not m:continue
        value=m[2].strip()
        if value.startswith('"'):
            try:value=json.JSONDecoder().raw_decode(value)[0]
            except ValueError:raise ValueError("Check the quoted value for "+m[1]+" in the external .env.") from None
        elif value.startswith("'") and value.endswith("'"):value=value[1:-1]
        else:value=re.split(r"\s+#",value,1)[0]
        values[m[1]]=value
    return values

def values():
    return parse(ensure().read_text(encoding="utf-8-sig"))

def read_record(name,entries):
    var=VARIABLES[name];token=entries.get(var)
    if not token:return None
    if name in BASES:
        return json.dumps({"base":entries.get(var+"_BASE") or BASES[name],"token":token})
    return token

def write(name,value,only_missing=False):
    path=ensure()
    var=VARIABLES[name]
    with locked(path):
        current=path.read_text(encoding="utf-8-sig")
        if only_missing and parse(current).get(var):return
        changes={var:value or ""}
        if name in BASES and value:
            record=json.loads(value);changes={var:record["token"],var+"_BASE":record["base"]}
        rows=[];seen=set()
        for line in current.splitlines():
            match=LINE.match(line)
            if match and match[1] in changes:
                k=match[1]
                if k not in seen:rows.append(k+"="+json.dumps(changes[k],ensure_ascii=False))
                seen.add(k)
            else:rows.append(line)
        rows.extend(k+"="+json.dumps(v,ensure_ascii=False) for k,v in changes.items() if k not in seen)
        atomic(path,"\n".join(rows)+"\n")
