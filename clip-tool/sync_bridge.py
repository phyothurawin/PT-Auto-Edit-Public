"""Small integration points between the independent repair queue and PT Auto Edit."""
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler, Request


def export_active(app):
    for job in getattr(app,"EXPORTS",{}).copy().values():
        proc=job.get("proc")
        if proc is not None and proc.poll() is None:
            return True
    batch=getattr(app,"batch_edit",None)
    if batch:
        with batch.LOCK:
            if any(kind=="export" for _,kind in batch.RUNNING):
                return True
    ed=getattr(app,"editor",None)
    if ed:
        with ed.LOCK:
            if any(jobs.get("export",{}).get("state")=="running" for jobs in ed.JOBS.values()):
                return True
    ai=sys.modules.get("editor_export")
    if ai:
        for work,proc in ai.PROCESSES.copy().items():
            if proc.poll() is None:
                try:
                    state=ai.read(Path(work)/ai.PROGRESS)
                    if str(state.get("message","")).startswith("Exporting"):
                        return True
                except (OSError,ValueError):
                    continue
    return False


def project(app,key):
    from sync_queue import Queue
    from sync_media import fingerprint
    job=Queue().get(key)
    original_ok = job and job["state"] == "scanned" and not job["fixes"]
    if not job or (job["state"] not in ("done","clean") and not original_ok):
        raise ValueError("Choose a finished Sync Repair recording.")
    original=Path(job["source"])
    if job["state"]=="done":
        video=Path(job["target"])
        if not video.is_file():
            raise ValueError("The repaired file has moved. Choose its new location in Clip Tool.")
    else:
        video=original
        if not video.is_file() or fingerprint(video)!=job["stamp"]:
            raise ValueError("The original recording has moved or changed.")
    result=app.new_project("",video=str(video))
    if job["state"]=="done":
        args=app.args_for(result["out"])
        saved=app.clip.load(args)
        if not saved.get("sync_plan_folder"):
            saved["sync_plan_folder"]=str(original.parent)
            saved["audio"]=None  # Use the corrected embedded audio on first opening.
            app.clip.save(args,saved)
    return result


def open_clip(key):
    import desktop
    desktop.ensure_tool("clip")
    host=desktop.origin("clip")
    req=Request(host+"/desktop/sync-project",data=json.dumps({"id":key}).encode(),
                headers={"Content-Type":"application/json","Origin":host})
    try:
        with build_opener(ProxyHandler({})).open(req,timeout=50) as response:
            out=json.load(response)["out"]
    except OSError as exc:
        if hasattr(exc,"read"):
            try:
                raise ValueError(json.loads(exc.read())["error"]) from exc
            except (KeyError,json.JSONDecodeError):
                pass
        raise
    subprocess.Popen([desktop.browser(),"--app="+host+"/?"+urlencode({"out":out,"setup":1})])
