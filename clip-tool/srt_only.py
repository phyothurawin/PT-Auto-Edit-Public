"""Write only timed text, using the standard exporter's subtitle logic."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import threading

import batch_edit
import clip
import detail_switches
from pt_shared import export_settings

WRITE = threading.Lock()


def selection(server, body):
    keys=body.get("keys")
    if not isinstance(keys,list) or not keys or not all(isinstance(k,str) and k for k in keys) or len(set(keys))!=len(keys):
        raise ValueError("Select videos to export first.")
    if body.get("batch"):
        batch=body["batch"]
        with batch_edit.LOCK:
            data=batch_edit.editable_batch(batch)
            available={item["out"] for item in data["items"]}
            if not set(keys)<=available:
                raise ValueError("Reopen the batch and check the selected videos.")
            return [(clip.load(batch_edit.item_args(k)),batch_edit.CLIP) for k in keys]
    a=server.args_for(body["out"])
    if server.export_status(a).get("state") in ("running","scheduled"):
        raise ValueError("Wait for the video export to finish.")
    p=clip.load(a)
    if p.get("batch") or any(k not in p["resolved"] or not p["decisions"].get(k,{}).get("include",True)
                            or not clip.export_ready(p,k) for k in keys):
        raise ValueError("The selection changed. Reopen Export and check Ready to export.")
    return [(p,k) for k in keys]


def request(server, body):
    with server.LOCK:
        rows=selection(server,body)
    root=Path(export_settings.destination(body.get("dest")))
    folder=root if body.get("batch") else root/"SRT"
    stems=batch_edit.export_stems({i:clip.eff_name(p,c) for i,(p,c) in enumerate(rows)})
    reserved={v.casefold() for v in stems.values()}
    source_srt={Path(p["srt"]).resolve() for p,c in rows if p.get("srt")}
    parsed={}
    done=[]
    missing=[]
    with WRITE, TemporaryDirectory(dir=root,prefix=".pt-srt-") as scratch:
        for i,(p,c) in enumerate(rows):
            src=p.get("srt")
            if src and src not in parsed:
                parsed[src]=clip.parse_srt(src) if Path(src).is_file() else []
            effective=detail_switches.render_project(p,[c])
            cues=clip.subtitle_cues(effective,c,clip.eff_segs(p,c),parsed.get(src,[]))
            if not cues:
                missing.append(stems[i])
                continue
            temporary=Path(scratch)/f"{i}.srt"
            clip.write_srt(temporary,cues)
            folder.mkdir(exist_ok=True)
            stem=stems[i]
            target=folder/(stem+".srt")
            n=1
            while True:
                if target.resolve() not in source_srt and not target.is_symlink():
                    if target.is_file() and target.read_bytes()==temporary.read_bytes():
                        break
                    if not target.exists():
                        try:
                            if os.name=="nt":os.rename(temporary,target)
                            else:os.link(temporary,target)
                            break
                        except FileExistsError:
                            pass
                n+=1
                while (stem+f" ({n})").casefold() in reserved:n+=1
                target=folder/(stem+f" ({n}).srt")
            done.append(target.name)
    return {"files":done,"missing":missing,"folder":str(folder)}
