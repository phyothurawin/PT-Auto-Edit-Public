"""Local graphic fonts and an icon catalog shared across editing tools."""
import base64
import hashlib
import io
import json
import os
from functools import lru_cache
from pathlib import Path
import re
import binascii
import sqlite3
from contextlib import closing
from PIL import Image, ImageDraw, ImageFont
from pt_shared import editor_instructions

CONCEPTS = {
    "crm": ("CRM", "Customer relationship management. Show contacts, a sales pipeline or a follow-up when the narration calls for it.", ("crm","customer relationship management")),
    "database": ("Database", "An organized collection of records. Show a table with columns and rows or a record lookup.", ("database","databases","data base","sql")),
    "bot": ("Assistant (generic)", "A neutral chat assistant symbol. For Grok Bot, show the actual task from the narration. Use an imported Grok Bot icon for its product identity.", ("grok bot","grokbot","grock bot","grockbot")),
}

def directory():
    return editor_instructions.database().parent/"graphic-assets"

def imported():
    dbfile=directory()/"icons.sqlite3"
    if not dbfile.exists():return {}
    with closing(sqlite3.connect(dbfile)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='icons'").fetchone():return {}
        return {key:dict(id=key,name=name,meaning=note,file=directory()/(key+".png"),aliases=[name])
                for key,name,note in db.execute("SELECT id,name,note FROM icons ORDER BY name")}

def add_icon(body):
    name=" ".join(str(body.get("name") or "").split())[:80]
    note=" ".join(str(body.get("meaning") or "").split())[:300]
    data=body.get("data")
    if not name or not isinstance(data,str) or len(data)>6_000_000:
        raise ValueError("Name the icon and choose a PNG, JPEG or WebP under 4 MB.")
    try:
        raw=base64.b64decode(data,validate=True)
        if len(raw)>4*1024*1024:raise ValueError("Choose an icon under 4 MB.")
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ("PNG","WEBP","JPEG") or source.width*source.height>16_000_000:
                raise ValueError("Choose a PNG, WebP or JPEG icon under 16 megapixels.")
            source.thumbnail((512,512),Image.Resampling.LANCZOS)
            stream=io.BytesIO();source.convert("RGBA").save(stream,format="PNG")
    except (OSError,binascii.Error,Image.DecompressionBombError) as exc:
        raise ValueError("Unable to read this icon image.") from exc
    png=stream.getvalue()
    key="icon-"+hashlib.sha256(png).hexdigest()
    folder=directory();folder.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/"icons.sqlite3",timeout=8)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS icons(id TEXT PRIMARY KEY,name TEXT,note TEXT)")
        path=folder/(key+".png")
        if not path.exists():
            tmp=path.with_suffix(".tmp")
            tmp.write_bytes(png);tmp.replace(path)
        db.execute("INSERT OR REPLACE INTO icons VALUES(?,?,?)",(key,name,note))
    return {"id":key}

def catalog():
    import icons
    result={key:dict(id=key,name=name,meaning=meaning,aliases=aliases) for key,(name,meaning,aliases) in CONCEPTS.items()}
    for filename,aliases in icons.catalog().items():
        f=Path(filename)
        key="library-"+hashlib.sha256(str(f).encode()).hexdigest()[:32]
        result[key]=dict(id=key,name=f.stem,meaning="Supplied product icon",aliases=aliases,file=f)
    result.update(imported())
    return result

def metadata(icon):
    return {k:icon[k] for k in ("id","name","meaning")}

def normalize(text):
    return " " + " ".join(re.findall(r"\w+",text.casefold())) + " "

def concepts(text):
    words=normalize(text)
    return {name:meaning for _,(name,meaning,aliases) in CONCEPTS.items()
            if any(normalize(a) in words for a in aliases)}

def candidates(catalog, selection, text):
    if selection=="none":return []
    if selection!="auto":
        if selection not in catalog:raise ValueError("This icon is unavailable. Choose another icon.")
        return [catalog[selection]]
    words=normalize(text)
    def score(icon):
        forms={icon["name"],*icon["aliases"]}
        for _,(_,_,synonyms) in CONCEPTS.items():
            if any(normalize(a).replace(" ","")==normalize(icon["name"]).replace(" ","") for a in synonyms):
                forms.update(synonyms)
        hits=sum(words.count(normalize(alias)) for alias in forms if alias)
        return (hits>0, "file" in icon, icon["id"].startswith("icon-"), hits)
    matches=[icon for icon in catalog.values() if score(icon)[0]]
    matches.sort(key=score,reverse=True)
    return matches[:12]

def picture(icon,size,accent):
    if "file" in icon:
        with Image.open(icon["file"]) as source:
            im=source.convert("RGBA");im.thumbnail((size,size),Image.Resampling.LANCZOS)
            return im
    im=Image.new("RGBA",(128,128));d=ImageDraw.Draw(im)
    d.rounded_rectangle((4,4,124,124),radius=26,fill=accent)
    if icon["id"]=="database":
        for top in (65,46,27):
            d.rectangle((26,top+9,102,top+24),fill="white")
            d.ellipse((26,top+12,102,top+32),fill="white")
            d.ellipse((26,top,102,top+22),fill="white",outline=accent,width=3)
    elif icon["id"]=="crm":
        d.ellipse((19,35,47,62),fill="white");d.rounded_rectangle((13,68,53,88),radius=9,fill="white")
        for top in (41,62,80):d.rounded_rectangle((64,top,109,top+6),radius=3,fill="white")
    else:
        d.rounded_rectangle((22,31,106,85),radius=15,fill="white")
        d.polygon([(37,80),(37,100),(63,80)],fill="white")
        for x in (43,63,83):d.ellipse((x-3,54,x+3,60),fill=accent)
    return im.resize((size,size),Image.Resampling.LANCZOS)

def font_paths():
    import clip
    config=clip.APPDATA/"editor.json"
    settings=json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
    folders=[Path(settings.get("fonts_dir") or str(Path.home() / "Pictures" / "PT Auto Edit" / "Fonts")),clip.APPDATA/"fonts",clip.APPDATA/"caption-fonts",Path.home()/".local/share/fonts",
             Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts",Path("/Library/Fonts"),Path("/System/Library/Fonts/Supplemental")]
    if os.environ.get("LOCALAPPDATA"):folders.append(Path(os.environ["LOCALAPPDATA"])/"Microsoft/Windows/Fonts")
    linux=Path("/usr/share/fonts/truetype")
    if linux.is_dir():folders.extend(p for p in linux.iterdir() if p.is_dir())
    return font_cache(tuple((str(p),p.stat().st_mtime_ns) for p in dict.fromkeys(folders) if p.is_dir()))

@lru_cache(maxsize=3)
def font_cache(folders):
    result={}
    for folder,_ in folders:
        for path in sorted(Path(folder).iterdir()):
            if path.suffix.lower() not in (".ttf",".otf",".ttc"):continue
            try:name,weight=ImageFont.truetype(str(path),14).getname()
            except (ValueError,OSError):continue
            if not re.fullmatch(r"[\w .-]{1,80}",name):continue
            variants=result.setdefault(name,{})
            kind="bold" if "bold" in weight.lower() else "regular"
            if kind not in variants or weight.lower() in ("regular","bold","normal","book"):
                variants[kind]=path
    return result

def font_file(family,bold=False):
    variants=font_paths().get(family,{})
    return variants.get("bold" if bold else "regular") or next(iter(variants.values()),None)

def options():
    return dict(fonts=sorted(font_paths(),key=str.casefold),icons=[metadata(i) for i in catalog().values()])
