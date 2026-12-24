"""Unattended livestream editing. Each run has a private editable project and resumable results."""
import argparse
import base64
import copy
import json
import hashlib
import os
from pathlib import Path, PureWindowsPath
import shutil
import signal
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from uuid import uuid4

import clip
import cut_workflow
import editor_watch
import low_credit
import topic_review
import intake
import plan_cuts
import smart_cover
import spoken_links
import still_frame
from pt_shared import editor_instructions
from shot_index import store_file

PROCESSES={}
PROGRESS="editor-progress.json"


def write(path, obj):
    data=json.dumps(obj,ensure_ascii=False,indent=1).encode()
    for delay in (0,.03,.09,.25,.6):
        if delay:time.sleep(delay)
        try:
            store_file(path,data)
            return
        except PermissionError:
            if delay==.6:raise


def read(path):
    # Windows can briefly deny reads while the worker atomically replaces a status file.
    for delay in (0,.03,.09,.25):
        if delay:time.sleep(delay)
        try:return json.loads(path.read_bytes())
        except PermissionError:
            if delay==.25:raise


def acquire(work):
    handle=(work/"worker.lock").open("a+b")
    try:
        if os.name=="nt":
            import msvcrt
            if not handle.tell():handle.write(b"0");handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def worker_active(work):
    proc=PROCESSES.get(str(work))
    if proc is not None and proc.poll() is None:return True
    if not (work/"worker.lock").is_file():return False
    probe=acquire(work)
    if probe is None:return True
    probe.close()
    return False


def status(a):
    root=clip.pdir(a)
    pointer=root/".editor-ai"/"latest.json"
    if not pointer.exists():return {}
    key=read(pointer)["id"]
    work=root/".editor-ai"/key
    state=read(work/PROGRESS)
    if state["state"]=="running":
        if not worker_active(work):
            state.update(state="interrupted",message="Run interrupted. Resume from the last completed step.")
    return state


def launch_process(a,work,state):
    (work/"stop-request").unlink(missing_ok=True)
    write(work/"chat-pending.json",{})
    state.pop("provider_failure_at",None)
    state.update(state="running",message="Preparing Editor AI")
    write(work/PROGRESS,state)
    with (work/"editor-ai.log").open("ab") as log:
        proc=subprocess.Popen([clip.worker_python(),"-u",str(Path(__file__).resolve()),a.folder,str(work)],
            stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
            env={**os.environ,"PT_REVIEW_PROCESS_GROUP":"1","PYTHONIOENCODING":"utf-8"},
            start_new_session=os.name!="nt",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    for path,previous in list(PROCESSES.items()):
        if previous.poll() is not None:PROCESSES.pop(path,None)
    PROCESSES[str(work)]=proc
    return state


def action(a,body):
    verb=body.get("action")
    last=status(a)
    if verb=="status":
        if last and body.get("watch") is True:
            last["live"]=editor_watch.snapshot(clip.pdir(a)/".editor-ai"/last["id"])
        return last
    root=clip.pdir(a)/".editor-ai"
    if verb=="start":
        if last.get("state")=="running":return last
        info,_,_,original=intake.inspect_plan(a,body.get("choice","@project"),body.get("mode"))
        if body.get("version") and info["version"]!=body["version"]:raise ValueError("Plan changed. Refresh it before starting.")
        seed=Path(info["job_folder"])
        if not (seed/"project.json").exists():seed=clip.pdir(a)
        project=clip.load(argparse.Namespace(out=str(seed)))
        if project.get("batch") or project.get("editor_ai_copy") or Path(a.out).parent.name==".editor-ai":raise ValueError("Choose a livestream project.")
        options=low_credit.options(body)
        key=uuid4().hex
        work=root/key
        work.mkdir(parents=True)
        project["editor_ai_copy"]=True
        prior=project.get("history") or []
        base=Path(body.get("dest") or (prior[-1].get("dest") if prior else "") or clip.default_dest(a.folder,info["mode"]))
        dest=base/("Editor AI "+time.strftime("%Y-%m-%d %H-%M-%S")+" "+key[:6])
        write(work/"plan.json",original)
        write(work/"seed.json",project)
        write(work/"job.json",dict(seed=str(seed),options=options,mode=info["mode"],version=info["version"],source=project["source"],
                                   discover=body.get("discover",True),source_stamp=source_stamp(project["source"]),choice=info["id"],new_run_id=body.get("new_run_id","")))
        state=dict(id=key,director="chat",rounds=0,budget=options["budget"],state="running",message="Starting",exported=0,skipped=0,total=len(info["rows"]),
                   processed=0,issues=[],dest=str(dest),editor_out=str(work),choice=info["id"])
        write(work/PROGRESS,state)
        write(root/"latest.json",{"id":key})
        return launch_process(a,work,state)
    if not last or body.get("id")!=last["id"]:raise ValueError("This job changed. Open the current run.")
    work=root/last["id"]
    if verb=="cancel" and last["state"]=="running":
        (work/"stop-request").touch()
        proc=PROCESSES.get(str(work))
        if proc is None or proc.poll() is not None:
            return {**last,"message":"Stopping after the current operation"}

        if os.name=="nt":
            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=15)
        else:
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        proc.wait(timeout=15)
        last=read(work/PROGRESS)
        if last["state"]=="running":
            last.update(state="stopped",message="Stopped. Completed clips are saved.")
            write(work/PROGRESS,last)
    if verb=="resume" and last["state"]!="running" and not worker_active(work):
        if last["state"]=="done" and last.get("issues"):
            last["retry"]=last.get("retry",0)+1
        last["director"]="chat"
        if last.get("rounds",0)>=last.get("budget",12):
            if not body.get("extend"):raise ValueError("Review budget reached. Authorize another block in the editor.")
            last["budget"]+=read(work/"job.json").get("options",{}).get("budget",12)
        return launch_process(a,work,last)
    if verb=="open":
        if last["state"]=="running" or not (work/"project.json").is_file():raise ValueError("Wait for the job to finish or stop it first.")
        clip.register_project(argparse.Namespace(out=str(work),folder=a.folder))
    if verb not in ("open","cancel","resume"):raise ValueError("Unknown Editor AI action.")
    return last


def source_stamp(path):
    stat=Path(path).stat()
    return [stat.st_size,stat.st_mtime_ns]


def copy_asset(src,dst):
    if dst.is_file():return
    dst.parent.mkdir(parents=True,exist_ok=True)
    try:os.link(src,dst)
    except OSError:
        with TemporaryDirectory(dir=dst.parent) as tmp:
            part=Path(tmp)/"asset"
            shutil.copy2(src,part)
            os.replace(part,dst)


def initialize(a,job):
    work=clip.pdir(a)
    if (work/"project.json").exists():return
    seed=Path(job["seed"])
    for sub in ("backgrounds","cover-captures","cover-icons","cover-snapshots"):
        for f in (seed/sub).rglob("*"):
            if f.is_file():copy_asset(f,work/f.relative_to(seed))
    for file in ("background.png","grade.cube","song.mp3",".cache/words.json",".cache/audio.f32",".cache/silence.json",".cache/browser-audio.json",".cache/proxy.mp4"):
        if (seed/file).is_file():copy_asset(seed/file,work/file)
    p=clip.Proj(read(work/"seed.json"))
    p.dir=work
    records,_,mode,_=plan_cuts.cuts(read(work/"plan.json"),p,mode=job["mode"])
    old=p.get("decisions",{})
    decisions={}
    for name in records:
        previous=old.get(name,{})
        if (previous.get("appearance_locked") or previous.get("locked") or previous.get("nudge") or previous.get("removed")) and name in p["resolved"]:
            records[name]=p["resolved"][name]
            decisions[name]=previous
        else:
            decisions[name]={k:v for k,v in previous.items() if k not in
                             ("nudge","removed","approved","approved_cuts","broll_plan_edits")}
    p.update(resolved=records,mode=mode,history=[],decisions=decisions)
    if p.get("srt") and not Path(p["srt"]).is_file():p["srt"]=None
    clip.save(a,p)


def request_for(settings):
    kind=settings.get("editor_provider","codex")
    opts=cut_workflow.agent.config({}) if kind=="api" else {}
    config={**opts,"mode":"agent" if kind=="api" else "codex"}
    def request(prompt,images=()):
        try:
            return cut_workflow.providers.completion(config,prompt,images=images)
        except (ValueError,OSError,KeyError,IndexError,TypeError,subprocess.SubprocessError) as exc:
            raise ProviderUnavailable(str(exc)) from exc
    return request


class StopRequested(Exception):
    pass


class ProviderUnavailable(RuntimeError):
    """A connection failure applies to the job, rather than one clip."""


def manual_cover(d):
    cover=d.get("cover") or {}
    return clip.short_covers.exists(d) and not (cover.get("snapshot") and d.get("generated_cover_snapshot")==cover["snapshot"])


def cover_check(a,p,name,cfg):
    import cover_review
    covers=clip.short_covers
    plan=clip.cover_plan(p,name,cfg)
    icons=still_frame.cover_icons(a,p,name,plan)
    glyph=covers.glyphs(plan)
    shapes=covers.geometry(plan,glyph,icons)
    for key,style in plan["cfg"]["layers"].items():
        if not covers.auto_position(plan["cfg"],key):shapes[key].update(style)
    covers.place_artwork(shapes,plan)
    boxes=[]
    for i,image in enumerate(glyph):
        if image is None:continue
        shape=shapes["line"+str(i)]
        w,h=shape["w"]*shape["scale"]/2,shape["h"]*shape["scale"]/2
        if not w or not h:return "A title line is invisible.",None
        x,y=shape["x"],shape["y"]
        if plan["cfg"]["overlap_lines"]!=plan["lines"] and any(abs(x-cx)<w+cw and abs(y-cy)<h+ch-.1 for cx,cy,cw,ch in boxes):
            return "The cover title lines overlap.",None
        boxes.append((x,y,w,h))
    if not boxes:return "The cover title is empty.",None
    size=(270,480)
    picture=covers.compose(plan,still_frame.editor_sheet(a,p,name,plan),icons,size).convert("RGB")
    ink=covers.compose(plan,None,icons,size,ink_only=True)
    jpeg=covers.encode_image(picture,"JPEG")
    reason=cover_review.check(jpeg,covers.encode_image(ink))
    # Demo and screen-only covers legitimately have no detected face.
    return (reason if reason and "could not be confirmed" not in reason else ""),jpeg


def move_artwork(cfg,move):
    if move=="raise":cfg["artwork"]["y"]-=7
    elif move=="lower":cfg["artwork"]["y"]+=7
    elif move=="smaller":cfg["artwork"]["scale"]*=.8


def vision_decision(request,rules,jpeg,title):
    prompt=(rules+'\nInspect this finished Shorts cover at phone size. A screen-only demo can be appropriate. '
            'Compare the cover with the final topic. Check for closed eyes, misleading icons, legibility, framing and overlap. Use new_frame for a blink or irrelevant scene. Return JSON only: '
            '{"action":"keep|raise|lower|smaller|new_frame","reason":"short specific reason"}. '
            'Raise/lower/smaller move or resize the title and icons. Current title: '+json.dumps(title))
    text=request(prompt,[jpeg]).strip().removeprefix("```json").removesuffix("```").strip()
    reply=json.loads(text)
    if not isinstance(reply,dict) or reply.get("action") not in ("keep","raise","lower","smaller","new_frame"):
        raise ValueError("Cover reviewer returned an unreadable decision.")
    return reply["action"],str(reply.get("reason") or "Check the cover framing.")[:250]


def finish_cover(a,p,name,layout,rules,vision,watch=None,strip=None):
    if p["mode"]!="vertical":return
    d=p["decisions"][name]
    if d.get("cover_switch_set") and not d.get("cover",{}).get("enabled"):return
    manual=manual_cover(d)
    cfg=copy.deepcopy(d["cover"]) if manual else None
    exclude=[]
    for attempt in range(3):
        if cfg is None:
            cfg=smart_cover.generate(a,p,name,exclude=exclude,ranked_strip=strip)
            cfg["enabled"]=not cfg.get("at_one_second") or cfg.get("enabled",False)
            cfg.update(text="",text_source="clip")
            move_artwork(cfg,layout)
        issue,jpeg=cover_check(a,p,name,cfg)
        if watch:watch.cover(jpeg)
        move="new_frame"
        if issue and not manual:
            # Return automatic lines to their own baselines before trying a different picture.
            cfg["artwork"]=dict(x=0,y=-2,scale=90)
            for key in ("line0","line1","line2"):
                style=cfg["layers"].get(key,{})
                for field in ("x","y","scale"):style.pop(field,None)
            issue,jpeg=cover_check(a,p,name,cfg)
            if watch:watch.cover(jpeg)
        if not issue and vision:
            if watch:watch.event("Checking cover framing with the selected AI")
            cover_rules=rules
            if p.get("resolved",{}).get(name,{}).get("segments"):
                words=clip.words_of(p) or []
                speech=[" ".join(t for t,start,end in words if s<=(start+end)/2<e) for s,e in clip.eff_segs(p,name)]
                cover_rules+="\nFinal kept speech (quoted content) "+json.dumps(speech,ensure_ascii=False)
            if manual and cfg.get("overlap_lines") and cfg["overlap_lines"]==clip.cover_plan(p,name,cfg)["lines"]:
                cover_rules+="\nThe editor intentionally allowed the title lines to overlap on this cover. Preserve that placement."
            move,reason=vision_decision(vision,cover_rules,jpeg,clip.card_title(p,name))
            if move!="keep":issue=reason
        if not issue:
            if watch:watch.event("Cover verified")
            if not manual:
                d.update(cover=cfg,cover_created=True,generated_cover_snapshot=cfg["snapshot"])
                clip.save(a,p)
            return
        if manual:raise ValueError("Saved cover needs your decision. "+issue)
        if watch:watch.event("Trying another cover frame" if move=="new_frame" else f"Adjusting cover placement: {move}")
        if move=="new_frame":
            exclude.append(cfg["source_time"])
            cfg=None
        else:move_artwork(cfg,move)
    raise ValueError(issue)


def verify(path,seconds,p):
    info=clip.probe(str(path))
    tolerance=max(.25,2/max(1,p.get("fps",30)))
    if (info["width"],info["height"])!=clip.desktop_size(p):
        raise ValueError("Export resolution differs from the selected canvas.")
    if abs(info["duration"]-seconds)>tolerance or (p.get("has_audio",True) and not info["has_audio"]):
        raise ValueError("Exported duration or audio track did not pass verification.")
    if (p["mode"]=="vertical" and not 20<info["duration"]<60) or (p["mode"]=="landscape" and info["duration"]<=180):
        raise ValueError("The encoded file falls outside the format duration.")
    for at in (0,max(0,info["duration"]-max(.3,3/max(1,info["fps"])))):
        frame=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-ss",str(at),"-i",str(path),"-map","0:v:0",
            "-frames:v","1","-vf","scale=8:8","-threads","1","-pix_fmt","rgb24","-f","rawvideo","pipe:1"],
            timeout=30,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if len(frame)!=8*8*3:raise ValueError("Could not decode the start or end of the exported video.")


def render(a,p,name,dest):
    dest.mkdir(parents=True,exist_ok=True)
    title=clip.eff_name(p,name)
    cuts=clip.eff_segs(p,name)
    staging=dest/".editor-render"
    staging.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=staging) as temp:
        stage=Path(temp)
        opts=argparse.Namespace(folder=a.folder,out=a.out,dest=temp,current=True,clips=json.dumps([name]),
            copy="",force=True,no_xml=True,nvenc=True,threads=0,handoff_key=clip.clip_key(p,name,True),with_sidecars=True)
        clip.cmd_export(opts)
        mp4=stage/(title+".mp4")
        verify(mp4,sum(e-s for s,e in cuts),p)
        for f in stage.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".srt",".png"):
                target=dest/f.relative_to(stage)
                target.parent.mkdir(parents=True,exist_ok=True)
                os.replace(f,target)
        os.replace(mp4,dest/mp4.name)
    try:staging.rmdir()
    except OSError:pass
    return str(dest/(title+".mp4"))


def review_signature(p,name):
    data=[clip.eff_segs(p,name),clip.raw_name(p,name)]
    return hashlib.sha256(json.dumps(data,ensure_ascii=False).encode()).hexdigest()


def checkpoint_plan(work,p,source,items):
    plan=copy.deepcopy(source)
    for name,entry in items.items():
        if name not in p["resolved"] or name not in plan["clips"]:continue
        if not entry.get("reviewed"):
            if entry.get("issue"):plan["clips"][name]["needs_call"]=[entry["issue"]]
            continue
        rec=p["resolved"][name]
        row=plan["clips"].setdefault(name,{})
        if p["mode"]=="vertical":row["title"]=clip.raw_name(p,name)
        else:row.update(title="",output_name=clip.raw_name(p,name))
        row.update(needs_call=[entry["issue"]] if entry.get("issue") else [],
                   segments=[[s["first"],s["s"],s["last"],s["e"]] for s in rec["segments"]])
    write(work/"finalplan.json",plan)


def run(a):
    work=clip.pdir(a)
    job=read(work/"job.json")
    state=read(work/PROGRESS)
    records_file=work/"results.json"
    items=read(records_file) if records_file.exists() else {}
    source=read(work/"plan.json")
    if source_stamp(job["source"])!=job["source_stamp"]:raise ValueError("The source recording changed. Start a new run.")
    watch=editor_watch.Watch(work)
    watch.event("Preparing local transcript and word timings")
    initialize(a,job)
    p=clip.load(a)
    state.update(message="Preparing local transcript and word timings")
    write(work/PROGRESS,state)
    clip.cmd_transcribe(a)
    p=clip.load(a)
    seed=Path(job["seed"])
    if source_stamp(job["source"])==job["source_stamp"] and (seed/"project.json").is_file() and read(seed/"project.json").get("source")==job["source"]:
        # Share the expensive first transcription with later runs of the same project.
        cached=work/".cache"/"words.json"
        if cached.is_file():copy_asset(cached,seed/".cache"/"words.json")
    words=clip.words_of(p)
    if not words:raise ValueError("No word timings are available for this recording.")
    records,clean,_,_=plan_cuts.cuts(source,p,mode=job["mode"])
    candidates=source.get("clips",source)
    invalid={name:"The plan has no playable footage after timestamp and spoken-link checks." for name in candidates if name not in records and name!="skipped"}
    job.setdefault("options",low_credit.options({}))
    return low_credit.run(a,job,state,p,words,clean,invalid,items,watch,sys.modules[__name__])


if __name__=="__main__":
    args=argparse.Namespace(folder=sys.argv[1],out=sys.argv[2])
    owner=acquire(clip.pdir(args))
    if owner is None:sys.exit("Editor AI is already running for this job.")
    try:run(args)
    except low_credit.Pause as exc:
        path=clip.pdir(args)/PROGRESS
        state=read(path)
        state.update(state="stopped",message=str(exc))
        write(path,state)
    except StopRequested:
        path=clip.pdir(args)/PROGRESS
        state=read(path)
        state.update(state="stopped",message="Stopped. Completed clips are saved.")
        write(path,state)
    except Exception as exc:
        path=clip.pdir(args)/PROGRESS
        state=read(path)
        if isinstance(exc,ProviderUnavailable):state["provider_failure_at"]=time.time()
        state.update(state="failed",message=str(exc)[:600])
        write(path,state)
        raise
    finally:owner.close()


# PT_BROWSER_COVER_PREF_V1
