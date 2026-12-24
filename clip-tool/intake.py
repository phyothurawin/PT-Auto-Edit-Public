"""Explicit plan preview and cancellable, project-scoped setup for the Clip Tool."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from uuid import uuid4

import clip
import plan_cuts
from shot_index import store_file

JOBS = {}
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def write(path, value):
    store_file(path, json.dumps(value, ensure_ascii=False).encode("utf-8"))


def plan_folders(a, project=None):
    root=Path(a.folder)
    folders=[root]
    if root.name.casefold()=="sync fixed":
        saved=project if project is not None else clip.load(a)
        if saved.get("sync_plan_folder") and Path(saved["sync_plan_folder"]).resolve()==root.resolve().parent:
            folders.append(root.parent)
    return folders


def plan_path(a, choice):
    if choice == "@project":
        return clip.pdir(a)/"plan.json"
    if not isinstance(choice, str) or Path(choice).name != choice or Path(choice).suffix.lower() != ".json":
        raise ValueError("Choose a JSON plan beside this video.")
    return next((root/choice for root in plan_folders(a) if (root/choice).is_file()),Path(a.folder)/choice)


def named_mode(filename):
    stem = re.sub(r"[^a-z0-9]", "", Path(filename).stem.casefold())
    if "short" in stem and "long" not in stem:
        return "vertical"
    if "long" in stem or re.search(r"planclips?|clips?plan", stem) or stem in ("clip", "clips"):
        return "landscape"
    return None


def job_folder(a, project, info):
    """Reuse the same cut, or reserve a distinct job when a folder already has an owner."""
    mode = info["mode"]
    identity = info["plan_name"]
    root = Path(a.folder)
    preferred = root / ("Shorts" if mode == "vertical" else "Clips")

    def matches(path, saved):
        if Path(saved["source"]) != Path(project["source"]):
            return False
        if not saved["resolved"] and not (path/"plan.json").exists() and not saved.get("history"):
            return True
        if saved["mode"] != mode:
            return False
        if identity and saved.get("intake_plan"):
            return identity.casefold() == saved["intake_plan"].casefold()
        if info["id"] == "@project" and path == clip.pdir(a) and saved.get("resolved"):
            return True
        plan = path / "plan.json"
        return saved.get("intake_version") == info["version"] or (
            plan.is_file() and json.loads(plan.read_text(encoding="utf-8-sig")) == info["plan"]
        )

    if project["resolved"] and matches(clip.pdir(a), project):
        return clip.pdir(a)
    label = clip.safe_name(Path(identity or project["source"]).stem)[:48]
    tag = hashlib.sha256((project["source"] + "\n" + (identity or info["version"])).encode()).hexdigest()[:8]
    alternate = f"{preferred.name} - {label}-{tag}"
    path = preferred
    number = 1
    while path.exists():
        try:
            saved = json.loads((path/"project.json").read_text(encoding="utf-8"))
            if matches(path, saved):
                return path
        except (OSError, ValueError, TypeError, KeyError):
            pass
        path = root / (alternate if number == 1 else f"{alternate}-{number}")
        number += 1
    return path


def inspect_plan(a, choice, mode=None):
    path=plan_path(a,choice)
    data=path.read_bytes()
    plan=plan_cuts.read(data.decode("utf-8-sig"))
    p=clip.load(a)
    name = p.get("saved_plan_name", p.get("intake_plan")) if choice == "@project" else choice
    if mode is None:
        mode = named_mode(name) if name else None
        if choice == "@project" and p.get("resolved") and name == p.get("intake_plan"):
            mode = p["mode"]
    if mode not in (None,"vertical","landscape"): raise ValueError("Choose Shorts or Long clips.")
    records,clean,mode,warnings=plan_cuts.cuts(plan,p,mode=mode)
    rows=[dict(title=r.get("title") or r.get("output_name") or name,seconds=r["total"]) for name,r in records.items()]
    info = dict(id=choice, mode=mode, rows=rows, seconds=round(sum(r["seconds"] for r in rows),3),
                version=hashlib.sha256(data).hexdigest(), warnings=warnings, plan_name=name)
    info["job_folder"] = str(job_folder(a, p, {**info, "plan":plan}))
    return info, records, clean, plan


def choices(a):
    p=clip.load(a)
    options=[]
    paths=sorted({f.name for root in plan_folders(a,p) for f in root.iterdir() if f.is_file() and f.suffix.lower()==".json"},key=str.casefold)
    if (clip.pdir(a)/"plan.json").is_file():paths.insert(0,"@project")
    for name in paths:
        label="Saved project plan" if name=="@project" else name
        try:
            info,*_=inspect_plan(a,name)
            options.append(dict(id=name,label=label,count=len(info["rows"]),mode=info["mode"]))
        except (OSError,ValueError,TypeError) as exc:
            if name=="@project" or "plan" in name.casefold():options.append(dict(id=name,label=label,error=str(exc)))
    return dict(source=p["source"],sync_original=p.get("sync_original"),sync_report=p.get("sync_report"),srt=p.get("srt"),existing=bool(p["resolved"]),options=options,
                brief=(clip.pdir(a)/"for_claude.md").is_file(),job=state(a))


def worker(work):
    config=json.loads((work/"request.json").read_text(encoding="utf-8"))
    dest=Path(config["dest"])
    a=argparse.Namespace(folder=config["folder"],out=str(work),no_proxy=True,proxy_progress=work/"proxy-progress")
    cache=dest/".cache"
    a.audio_cache_dir = cache
    local=work/".cache"
    local.mkdir(exist_ok=True)
    warnings=[]
    def progress(message,value,span=0,kind=None):
        try:
            write(work/"stage.json",dict(message=message,percent=value,span=span,kind=kind))
        except PermissionError:
            # A Windows reader can briefly hold the status file during replacement.
            # Publishing the result below remains mandatory.
            pass
    def publish(name):
        file=local/name
        if file.is_file(): os.replace(file,cache/name)
    if config.get("seed_cache"):
        progress("Reusing prepared media", 2)
        seed_cache(Path(config["seed_cache"]), cache)
    if config["proxy"]:
        progress("Building playback proxy",5,45,"proxy")
        if not (cache/"proxy.mp4").is_file():
            try:
                clip.cmd_proxy(a)
                publish("proxy.mp4")
            except (OSError,subprocess.CalledProcessError) as exc:
                warnings.append("Proxy unavailable. The editor can use the original recording. "+str(exc)[:200])
    if config["words"]:
        start=52 if config["proxy"] else 5
        progress("Preparing transcript and word timings",start)
        a.word_progress=lambda end:progress("Transcribing with local Whisper",min(94,start+(94-start)*end/config["duration"]))
        try:
            if (cache/"words.json").is_file():
                shutil.copyfile(cache/"words.json",local/"words.json")
            project=clip.load(a)
            if project.get("srt") and not Path(project["srt"]).is_file():project["srt"]=None;clip.save(a,project)
            clip.ensure_srt(a,matching_only=True)
            try:
                clip.cmd_transcribe(a)
            except Exception as exc:
                # A supplied transcript still produces the ChatGPT brief if Whisper is unavailable.
                warnings.append("Word timings unavailable. "+str(exc)[:200])
            clip.cmd_prepare(a)
            publish("words.json")
            publish("silence.json")
        except Exception as exc:
            if not config["cut"]:raise
            warnings.append("Transcript preparation stopped. Plan timestamps are available. "+str(exc)[:300])
    if config["cut"]:
        import source_waveform
        progress("Extracting audio waveform from the recording", 95)
        source_waveform.prepare_cut(work, cache, warnings)
    progress("Finishing clip setup",97)
    write(work/"result.json",dict(srt=clip.load(a).get("srt"),warnings=warnings))


def state(a):
    job=JOBS.get(a.out)
    if not job:return {}
    result={k:job[k] for k in ("id","state","choice","cut","message","percent","warnings","mode","proxy","words","editor_out") if k in job}
    if job["state"]=="running":
        try:
            stage=json.loads((job["work"]/"stage.json").read_bytes())
            result.update(message=stage["message"],percent=stage["percent"])
            if stage.get("kind")=="proxy":
                meter=job["work"]/"proxy-progress"
                with meter.open("rb") as src:
                    src.seek(max(0,meter.stat().st_size-2048))
                    times=re.findall(rb"out_time_us=(\d+)",src.read())
                if times:result["percent"]+=stage["span"]*min(1,int(times[-1])/1e6/job["duration"])
        except (OSError, ValueError):pass
    return result


def cancel(a, job_id):
    job=JOBS.get(a.out)
    if not job or job["id"]!=job_id:raise ValueError("This job has changed. Refresh the progress panel.")
    if job["state"]!="running":return state(a)
    proc=job["proc"]
    if proc.poll() is None:
        if os.name=="nt":
            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True,creationflags=HIDDEN,timeout=12)
        else:
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        proc.wait(timeout=12)
    job.update(state="cancelled",message="Cancelled. Completed media caches can be reused.")
    return state(a)


def seed_cache(source, dest):
    for name in ("proxy.mp4", "words.json", "silence.json"):
        file = source / name
        if file.is_file():
            try:
                os.link(file, dest / name)
            except OSError:
                shutil.copy2(file, dest / name)


def start(a, body, lock):
    import cut_workflow
    if state(a).get("state") == "running":
        raise ValueError("A setup job is already running.")
    origin = a
    p = clip.load(a)
    cut = body["action"] == "cut"
    info, records, clean, original = {}, None, None, None
    target = clip.pdir(a)
    if cut:
        info, records, clean, original = inspect_plan(a, body.get("choice"), body.get("mode"))
        if info["version"] != body.get("version"):
            raise ValueError("The plan changed. Refresh the preview before cutting.")
        target = Path(info["job_folder"])
    final = argparse.Namespace(folder=a.folder, out=str(target))
    if state(final).get("state") == "running" or cut_workflow.state(final).get("state") == "running":
        raise ValueError("This project already has a running setup or review job.")
    new_job = not target.exists()
    work_parent = clip.pdir(origin)/".cache"
    work_parent.mkdir(exist_ok=True)
    # The staged project and the named job folder must be on the same volume for publication.
    tmp = TemporaryDirectory(prefix=".clip-job-", dir=a.folder if new_job else work_parent)
    work = Path(tmp.name)
    try:
        if new_job:
            proj = work/"project"
            a = argparse.Namespace(folder=origin.folder, out=str(proj), source=p["source"], srt=p.get("srt"))
            if p["resolved"]:
                clip.cmd_new(a, register=False)
            else:
                clip.save(a, p)
        else:
            a = final
            proj = target
        p = clip.load(a)
        cache = proj/".cache"
        cache.mkdir(exist_ok=True)
    except BaseException:
        tmp.cleanup()
        raise
    change=cut_workflow.snapshot(p)
    cfg=dict(folder=a.folder,dest=a.out,seed_cache=str(work_parent) if new_job else None,duration=max(.001,p["duration"]),cut=cut,
             words=not cut or body.get("words") is True,proxy=cut and body.get("proxy",True) is True)
    try:
        write(work/"project.json",p);write(work/"request.json",cfg)
        with (work/"worker.log").open("wb") as log:
            proc=subprocess.Popen([clip.worker_python(),"-u",str(Path(__file__).resolve()),str(work)],stdin=subprocess.DEVNULL,
                                  stdout=log,stderr=subprocess.STDOUT,creationflags=HIDDEN,start_new_session=os.name!="nt")
    except BaseException:
        tmp.cleanup();raise
    job=JOBS[origin.out]=JOBS[final.out]=dict(id=uuid4().hex,state="running",message="Reading plan timestamps" if cut else "Preparing transcript",
                          percent=1,choice=info.get("id"),mode=info.get("mode"),proc=proc,work=work,**cfg)
    def finish():
        try:
            code=proc.wait()
            with lock:
                if JOBS.get(origin.out) is not job or job["state"]!="running":return
                if code:
                    tail=(work/"worker.log").read_text(encoding="utf-8",errors="replace").splitlines()
                    raise ValueError(tail[-1] if tail else "The setup worker stopped.")
                res=json.loads((work/"result.json").read_bytes())
                current=clip.load(a)
                if cut and cut_workflow.snapshot(current)!=change:raise ValueError("The edit changed during setup. Your edits were kept.")
                if res["srt"]:current["srt"]=res["srt"]
                if (cache/"proxy.mp4").is_file():current["proxy"]=str(target/".cache"/"proxy.mp4")
                if (work/"for_claude.md").exists():
                    brief=(work/"for_claude.md").read_text(encoding="utf-8").replace(str(work/"plan.json"),str(target/"plan.json"))
                    store_file(proj/"for_claude.md",brief.encode())
                if cut:
                    # Word timings or an SRT may have arrived after the initial plan preview.
                    records,clean,_,info["warnings"]=plan_cuts.cuts(original,current,mode=info["mode"])
                    current["intake_plan"]=info["plan_name"]
                    current["saved_plan_name"]=info["plan_name"]
                    current["intake_version"]=info["version"]
                    saved=proj/"plan.json"
                    previous=saved.read_bytes() if saved.exists() else None
                    if previous is not None:store_file(proj/"backups"/("plan-before-cuts-"+job["id"]+".json"),previous)
                    write(saved,original)
                    try:
                        cut_workflow.install(a,current,records,clean,info["mode"])
                    except Exception:
                        if previous is None:saved.unlink(missing_ok=True)
                        else:store_file(saved,previous)
                        raise
                    if new_job:
                        if target.exists():
                            raise ValueError(f"The job folder was created during setup. Restart to choose an available folder: {target}")
                        proj.rename(target)
                    clip.register_project(final)
                    job["editor_out"] = final.out
                else:clip.save(a,current)
                job.update(state="done",message=f"{len(records)} clips ready to edit." if cut else "Transcript ready for ChatGPT.",
                           percent=100,warnings=info.get("warnings",[])+res["warnings"])
        except Exception as exc:
            with lock:
                if job["state"]=="running":job.update(state="failed",message=str(exc))
        finally:tmp.cleanup()
    threading.Thread(target=finish,daemon=True).start()
    return {"out":origin.out,"job":state(origin)}


if __name__=="__main__":
    worker(Path(sys.argv[1]))


# PT_LIVE_SYNC_V1
