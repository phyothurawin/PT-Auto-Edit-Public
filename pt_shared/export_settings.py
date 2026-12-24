"""Export routing used by both local servers. Preview never creates output folders."""
from contextlib import closing
from datetime import date
import calendar
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3

FIELDS = ("Source folder", "Parent folder", "Video name", "Recording date", "Export date", "Platform", "Output type", "Plan name", "Tool")
OPS = ("contains", "equals", "starts with", "ends with", "has a value")
FORMATS = ("Dec 9", "2026-12-09", "2026/12/09")
MONTHS = {name.lower(): i for i in range(1, 13) for name in (calendar.month_name[i], calendar.month_abbr[i])}


def defaults():
    rules = []
    for platform, folder in (("TikTok", "TikTok Shorts"), ("YouTube", "Youtube Clips")):
        rules.append({"name": platform, "conditions": [{"field": "Platform", "op": "equals", "value": platform}],
                      "root": str(Path(os.environ.get("PT_AUTO_EDIT_EXPORT_ROOT") or Path.home() / "Videos" / "PT Auto Edit") / folder), "sub": "[Recording date]"})
    return {"mode": "manual", "folder": "", "rules": rules, "otherwise": "", "format": FORMATS[0]}


TOOLS = ("Clip Tool", "Edit Tool", "Auto Edit", "Batch Edit")


def prefs(tool,changes=None):
    if tool not in TOOLS:raise ValueError("Choose a PT Auto Edit tool.")
    root = Path(os.environ.get("APPDATA") or Path.home()/".config") / "PT-Auto-Edit"
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root/(tool.lower().replace(" ","-")+"-export.sqlite3"), timeout=8)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        if changes:
            db.executemany("INSERT OR REPLACE INTO prefs VALUES (?,?)", [(k,json.dumps(v)) for k,v in changes.items()])
        data={k:json.loads(v) for k,v in db.execute("SELECT key,value FROM prefs")}
        if "folder" not in data:
            # Only migrate an explicit folder preference belonging to this tool.
            old=Path(os.environ.get("APPDATA") or root.parent)/"clip-tool"
            file=old/("batch-output.json" if tool=="Batch Edit" else "editor.json")
            if tool in ("Batch Edit","Edit Tool") and file.is_file():
                try:data["folder"]=json.loads(file.read_bytes()).get("folder" if tool=="Batch Edit" else "out_dir","")
                except (OSError,ValueError):pass
                if data.get("folder"):
                    db.execute("INSERT OR IGNORE INTO prefs VALUES (?,?)",("folder",json.dumps(data["folder"])))
        return {**defaults(), **data}


def valid_config(raw):
    if raw.get("mode") not in ("manual","auto") or raw.get("format") not in FORMATS:
        raise ValueError("Choose an export mode and date format.")
    rules = raw.get("rules")
    if not isinstance(rules,list) or len(rules)>100:
        raise ValueError("Use up to 100 export rules.")
    for r in rules:
        if not r.get("conditions") or not r.get("root","").strip():
            raise ValueError("Give each rule a condition and an output folder.")
        for c in r["conditions"]:
            if c.get("field") not in FIELDS or c.get("op") not in OPS or (c["op"]!="has a value" and not c.get("value","").strip()):
                raise ValueError("Complete each condition.")
        check_root(r["root"])
        for part in re.split(r"[\\/]", r["sub"]):
            if part in (".","..") or any(t not in FIELDS for t in re.findall(r"\[([^\]]+)\]",part)):
                raise ValueError("Use a named subfolder or insert a variable from the list.")
    if raw.get("otherwise"):check_root(raw["otherwise"])
    return {k:raw[k] for k in ("mode","format","rules","otherwise")}


def check_root(value):
    if not value or not (Path(value).is_absolute() or PureWindowsPath(value).is_absolute()):
        raise ValueError("Choose an absolute export folder.")


def recording(text):
    months="|".join(MONTHS)
    patterns=(r"(?<!\d)(?P<y>20\d\d)[-_ .](?P<m>\d{1,2})[-_ .](?P<d>\d{1,2})(?!\d)",
              rf"\b(?P<name>{months})[ _.-]+(?P<d>\d{{1,2}})(?!\d)(?:[, _.-]+(?P<y>20\d\d))?\b")
    for pattern in patterns:
        m=re.search(pattern,text.replace("_"," "),re.I)
        if m:
            g=m.groupdict(); y=int(g["y"]) if g.get("y") else None
            month=MONTHS[g["name"].lower()] if g.get("name") else int(g["m"])
            try:return (date(y or 2000,month,int(g["d"])),bool(y))
            except ValueError:pass
    return None


def fmt(value, style):
    if not value:return ""
    day,year=value
    if style=="Dec 9":return f"{calendar.month_abbr[day.month]} {day.day}"
    if not year:return ""
    return day.isoformat().replace("-","/") if style==FORMATS[2] else day.isoformat()


def context(source="",tool="",mode="",plan="",folder=None):
    source=str(source or "")
    cls=PureWindowsPath if "\\" in source or "\\" in str(folder or "") else Path
    video=cls(source)
    directory=video.parent if folder is None else cls(folder)
    names=[directory.name,directory.parent.name,video.stem]
    platform=next((p for n in names for p in ("TikTok","YouTube") if p.lower() in n.lower()),"")
    dates=[d for name in names if (d:=recording(name))]
    chosen=next((d for d in dates if d[1]),dates[0] if dates else None)
    if chosen and any(d[0].timetuple()[1:3]!=chosen[0].timetuple()[1:3] or (d[1] and d[0]!=chosen[0]) for d in dates):chosen=None
    return {"Source folder":names[0],"Parent folder":names[1],"Video name":video.stem,"Tool":tool,"Platform":platform,
            "Output type":mode,"Plan name":cls(plan).stem if plan else "No plan","date":chosen,"source":source}


def component(s):
    s=re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip().rstrip(". ")
    if not s or s in (".",".."): raise ValueError("A subfolder is empty.")
    return "_"+s if re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?",s,re.I) else s


def usable_folder(folder,existing=False):
    if not folder:return False
    path=Path(folder)
    if not path.is_absolute():return False
    if not existing:
        while not path.exists() and path!=path.parent:path=path.parent
    return path.is_dir() and os.access(path,os.W_OK)


def resolve(cfg, ctx):
    source=ctx.get("source","")
    override=cfg.get("meta:"+source,cfg.get("metadata",{}).get(source,{}))
    rawdate=recording(override["date"]) if override.get("date") else ctx.get("date")
    fields={**ctx,"Recording date":fmt(rawdate,cfg["format"]),"Export date":fmt((date.today(),True),cfg["format"])}
    if override.get("platform"):fields["Platform"]=override["platform"]
    checks=[]
    def result(state,reason,folder="",missing=()):
        return {"state":state,"folder":folder,"reason":reason,"checks":checks,"missing":list(missing),
                "exists":bool(folder and Path(folder).is_dir()),"usable":usable_folder(folder,state=="manual"),
                "fields":{k:fields.get(k,"") for k in FIELDS},"override":override}
    if cfg["mode"]=="manual":
        return result("manual","Saved export location" if cfg["folder"] else "Choose an export folder",cfg["folder"])
    if not source and not fields.get("Source folder"):
        return result("no_project","Open a recording to test these rules")
    for idx,r in enumerate(cfg["rules"],1):
        conditions=[]
        for c in r["conditions"]:
            actual=fields.get(c["field"],"")
            a=actual.casefold()
            b=c.get("value","").strip().casefold()
            matched={"contains":b in a,"equals":a==b,"starts with":a.startswith(b),
                     "ends with":a.endswith(b),"has a value":bool(a)}[c["op"]]
            conditions.append({**c,"actual":actual,"matched":matched})
        label=f"Rule {idx} · {r['name']}"
        matched=all(c["matched"] for c in conditions)
        checks.append({"rule":label,"matched":matched,"conditions":conditions})
        if not matched:continue
        # Preserve Windows path syntax when previewed from another operating system.
        dest=PureWindowsPath(r["root"]) if PureWindowsPath(r["root"]).drive else Path(r["root"])
        missing=list(dict.fromkeys(k for k in re.findall(r"\[([^\]]+)\]",r["sub"]) if not fields.get(k)))
        if missing:return result("missing",label+" needs "+", ".join(missing),missing=missing)
        for pattern in filter(None,re.split(r"[\\/]",r["sub"].strip())):
            value=re.sub(r"\[([^\]]+)\]",lambda m:fields[m[1]] if m[1] in ("Recording date","Export date") else component(fields[m[1]]),pattern)
            for part in value.split("/"):dest=dest/component(part)
        return result("matched",label,str(dest))
    return result("fallback" if cfg["otherwise"] else "unmatched",
                  "Otherwise" if cfg["otherwise"] else "No rule matched · choose an export folder",cfg["otherwise"])


def destination(value):
    check_root(value)
    path=Path(value)
    if not path.is_absolute():raise ValueError("Choose a folder on this computer.")
    path.mkdir(parents=True,exist_ok=True)
    return str(path)


def handle(h,b,ctx,picker):
    host=h.headers.get("Host","")
    if host not in {f"{n}:{h.server.server_port}" for n in ("localhost","127.0.0.1","[::1]")} or h.headers.get("Origin")!="http://"+host or h.headers.get_content_type()!="application/json":
        return h.send(403,{"error":"Open Export Settings in the local tool."})
    tool=ctx["Tool"]; cfg=prefs(tool); action=b.get("action","preview")
    if action=="check":
        return h.send(200,{"usable":usable_folder(b.get("folder"),b.get("manual") is True)})
    if action in ("browse","choose"):
        pick=picker(b.get("start") or cfg["folder"] or str(Path.home()))
        if pick and action=="choose":cfg=prefs(tool,{"folder":pick})
        return h.send(200,{"picked":pick or ""})
    if action in ("save","test"):
        if action=="test" and b.get("sample"):
            sample=b["sample"]
            ctx=context(str(sample["source"])[:1500],tool,str(sample.get("mode",""))[:40],str(sample.get("plan",""))[:300])
        raw=b["config"]
        if raw.get("mode")=="manual":
            # An unfinished rule in the editor must never block switching to a manual folder.
            try:changes=valid_config(raw)
            except ValueError:changes={"mode":"manual"}
        else:changes=valid_config(raw)
        cfg=prefs(tool,changes) if action=="save" else {**cfg,**changes}
    elif action=="metadata":
        if not ctx["source"]:raise ValueError("Open a video first.")
        if b["date"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}",b["date"]):raise ValueError("Choose a recording date.")
        if b["date"]:date.fromisoformat(b["date"])
        # Store per-source keys separately so simultaneous changes in other tools are preserved.
        cfg=prefs(tool,{"meta:"+ctx["source"]:{"date":b["date"],"platform":str(b["platform"])}})
    elif action!="preview":raise ValueError("Unknown export setting.")
    cfg["metadata"]={ctx["source"]:cfg.get("meta:"+ctx["source"],{})}
    result=resolve(cfg,ctx)
    return h.send(200,{**result,"config":{k:cfg[k] for k in defaults()},"variables":FIELDS,"operators":OPS,"formats":FORMATS})
