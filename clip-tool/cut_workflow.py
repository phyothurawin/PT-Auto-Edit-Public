"""Direct plan cuts and an optional isolated AI review. Only the server commits results."""
import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from uuid import uuid4

import clip
import clip_ai_cli
import codex_client
import plan_cuts
import spoken_links

shared = str(Path(__file__).resolve().parents[1]/"edit-tool")
if shared not in sys.path:
    sys.path.append(shared)
import editor_ai
from shot_index import store_file
import storyboard_agent as agent
import storyboard_providers as providers

reviews = {}


def config():
    path=clip.APPDATA/"cut-reviewer.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def provider():
    return config().get("provider","codex")


def cli_options():
    return clip_ai_cli.options(config())


SETTINGS_LOCK=threading.Lock()

def settings(data):
    if data.get("action") in ("save", "save_rules"):
        with SETTINGS_LOCK:return _settings(data)
    return _settings(data)


def review_rules(saved):
    return clip.context_review.saved_rules(saved)


def _settings(data):
    action=data.get("action","status")
    saved=config()
    if action in ("rules", "save_rules"):
        local_format = clip_ai_cli.LOCAL_REPLY_FORMAT if saved.get("provider")=="local" else ""
        review = clip.context_review
        if action == "save_rules":
            rules = data.get("rules")
            guidance = data.get("instructions", "")
            if not isinstance(rules, str) or not 1 <= len(rules.strip()) <= 8000:
                raise ValueError("Enter cut instructions between 1 and 8,000 characters.")
            if not isinstance(guidance, str) or len(guidance.strip()) > 2000:
                raise ValueError("Keep the additional guidance within 2,000 characters.")
            saved.update(rules=rules.strip(), instructions=guidance.strip())
            store_file(clip.APPDATA/"cut-reviewer.json", json.dumps(saved).encode())
        return dict(**review_rules(saved), default_rules=review.RULE,
                    guidance_prefix=review.GUIDANCE_PREFIX, response_rules=review.RESPONSE_RULES, reply_format=local_format)
    title=data.get("task")=="title"
    editor=data.get("task")=="editor_export"
    active=editor_ai.preferences().get("title","codex") if title else provider()
    if editor:active=saved.get("editor_provider","codex")
    if active=="glm":active="api"
    kind=data.get("provider",active)
    if editor and kind not in ("codex","api"):raise ValueError("Choose Codex CLI or AI API for Editor AI.")
    if kind not in (("codex","api","local","opencode") if title else ("codex","api","local")):
        raise ValueError("Choose an available AI provider.")
    cli=clip_ai_cli.options({**saved,**data})
    instructions=str(data.get("instructions",saved.get("instructions",""))).strip()
    if len(instructions)>2000:raise ValueError("Keep the additional guidance under 2,000 characters.")
    if action=="status":
        opts=agent.config({})
        return dict(editor_vision=saved.get("editor_vision",active=="codex"),provider=active,base=opts["base"],model=opts["model"],protocol=opts["protocol"],
                    configured=bool(agent.token(opts)),instructions=instructions,**cli)
    if action not in ("test","save"):raise ValueError("Unknown settings action.")
    opts=agent.config(data) if kind=="api" else {}
    if kind=="api" and not opts["model"]:raise ValueError("Enter the model name supplied by your API provider.")
    if action=="test":
        if kind=="codex":
            if not editor:return {"message":codex_client.local_setup()}
            reply=codex_client.complete("Reply only with OK.",cwd=codex_client.storyboard_directory(),timeout=25)
        elif kind=="api":
            reply=providers.completion({**opts,"mode":"agent","key":data.get("key","")},"Reply with OK.")
        else:
            reply=clip_ai_cli.complete(kind,"Reply only with OK.",cli,title=True)
        if reply.strip().strip('".').upper()!="OK":raise ValueError("The model replied, but did not return the expected OK.")
        return {"message":"Connected. The model answered the test."}
    if kind=="api":agent.save(opts,data.get("key"))
    if kind=="local":
        path=Path(cli["gguf"])
        if not path.is_file() or path.suffix.lower()!=".gguf":raise ValueError("Choose an existing GGUF model.")
        saved.update(cli)
    if editor:
        saved.update(editor_provider=kind,editor_vision=data.get("editor_vision",kind=="codex") is True)
    elif title:
        editor_ai.settings({"action":"preferences","title":kind})
    else:
        saved.update(provider=kind,instructions=instructions)
    store_file(clip.APPDATA/"cut-reviewer.json",json.dumps(saved).encode())
    return {"message":"Editor AI settings saved." if editor else "Title AI settings saved." if title else "AI cut settings saved.","provider":kind}


def adjusted_plan(plan,records):
    result={**plan,"clips":{}}
    for name,original in plan["clips"].items():
        record=records[name]
        row={**original,"needs_call":record.get("needs_call",[])}
        if record.get("checked_cuts"):
            row["segments"]=[[s["first"],s["s"],s["last"],s["e"]] for s in record["segments"]]
        result["clips"][name]=row
    return result


def snapshot(p):
    return hashlib.sha256(json.dumps([p["resolved"],p["decisions"],p["source"]],sort_keys=True).encode()).digest()


def install(a,p,records,plan,mode):
    d=clip.pdir(a)
    if p["resolved"]:
        folder=d/"backups"
        folder.mkdir(exist_ok=True)
        shutil.copy2(d/"project.json",folder/("project-before-cuts-"+uuid4().hex+".json"))
    # Timing overrides refer to the previous segments. Keep each surviving clip's visual and audio settings.
    decisions={}
    for name in records:
        old=p["decisions"].get(name,{})
        decisions[name]={k:v for k,v in old.items() if k not in ("nudge","removed","approved","approved_cuts","broll_plan_edits")}
    p.update(resolved=records,decisions=decisions,mode=mode,skipped=plan["skipped"],resolved_at=clip.now())
    clip.save(a,p)


def stop(a):
    job=reviews.get(a.out)
    if not job or job["state"]!="running":
        return
    job["state"]="cancelled"
    proc=job["proc"]
    if proc.poll() is None:
        if os.name=="nt":
            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True,timeout=8)
        else:
            try: os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError: pass


def state(a):
    job=reviews.get(a.out,{})
    return {k:job[k] for k in ("id","state","message","warnings") if k in job}


def start(a,method,lock,*,mode=None,rules=None):
    if method not in ("direct","improve"):
        raise ValueError("Choose a cut method.")
    p=clip.load(a)
    path=clip.pdir(a)/"plan.json"
    raw=path.read_bytes()
    records,plan,mode,warnings=plan_cuts.cuts(plan_cuts.read(raw.decode("utf-8-sig")),p,mode=mode)
    if method=="direct":
        stop(a)
        install(a,p,records,plan,mode)
        return dict(state="done",warnings=warnings,message=f"{len(records)} clips opened from plan timestamps.")
    if state(a).get("state")=="running":
        return state(a)
    if not p.get("srt") or not Path(p["srt"]).is_file():
        raise ValueError("AI review needs the transcript. Cut the clip opens the timestamps now.")
    saved=config()
    kind=saved.get("provider","codex")
    opts=agent.config({}) if kind=="api" else {}
    env={**os.environ,"PYTHONIOENCODING":"utf-8","PT_REVIEW_PROCESS_GROUP":"1"}
    if kind=="api":
        if not opts["model"]: raise ValueError("Open AI settings and choose the API model.")
        env["PT_CUT_REQUEST_KEY"]=agent.token(opts) or ""
    uid=uuid4().hex
    tmp=tempfile.TemporaryDirectory(prefix="pt-cut-review-")
    work=Path(tmp.name)
    (work/"review.json").write_text(json.dumps(dict(plan=plan,provider=kind,options=opts,cli=clip_ai_cli.options(saved),**(rules or review_rules(saved)))),encoding="utf-8")
    before=snapshot(p)
    try:
        with (clip.pdir(a)/"resolve.log").open("w",encoding="utf-8") as log:
            proc=subprocess.Popen([sys.executable,"-u",str(Path(__file__).resolve()),a.folder,a.out,str(work)],
                stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=os.name!="nt",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
    except BaseException:
        tmp.cleanup()
        raise
    job=reviews[a.out]=dict(id=uid,proc=proc,state="running",message="Checking the clips against the transcript and audio.")
    def finish():
        try:
            code=proc.wait()
            with lock:
                if reviews.get(a.out) is not job or job["state"]!="running":return
                example = work/"last-request.txt"
                if example.is_file():
                    try:
                        store_file(clip.pdir(a)/".cache"/"last-cut-request.txt", example.read_bytes())
                    except OSError as exc:
                        print(f"Could not save the AI request for inspection: {exc}", flush=True)
                if code:
                    raise ValueError("AI review stopped. See the review log or use Cut the clip.")
                current=clip.load(a)
                if path.read_bytes()!=raw or snapshot(current)!=before:
                    raise ValueError("The plan or your edits changed during review. Your current edits were kept.")
                result=json.loads((work/"result.json").read_text(encoding="utf-8"))
                provider_failures = [
                    reason for record in result.values()
                    for reason in record.get("needs_call", [])[:1]
                    if reason.startswith("Context review unavailable or invalid:")
                ]
                if result and len(provider_failures) == len(result):
                    raise ValueError(provider_failures[0])
                for name,record in records.items():
                    improved=result[name]
                    if improved["checked_cuts"]:
                        if record.get("output_name"): improved["output_name"]=record["output_name"]
                        records[name]=improved
                    else:
                        record.pop("plan_cuts",None)
                        record["needs_call"]=improved.get("needs_call") or ["Review these timestamps."]
                final=adjusted_plan(plan,records)
                # AI boundary repair can extend a previously clean segment into a link cue.
                link_notes=spoken_links.protect(current,records,mode,final)
                if not records:raise ValueError("Every reviewed Short is inside a spoken link section.")
                held=[name+": "+" · ".join(r["needs_call"]) for name,r in records.items() if r.get("needs_call")]
                target=clip.pdir(a)/"finalplan.json"
                previous=target.read_bytes() if target.exists() else None
                store_file(target,json.dumps(final,ensure_ascii=False,indent=2).encode("utf-8"))
                try:install(a,current,records,final,mode)
                except Exception:
                    if previous is None:target.unlink(missing_ok=True)
                    else:store_file(target,previous)
                    raise
                job.update(state="done",message=f"Saved finalplan.json. {len(records)-len(held)} verified. {len(held)} need a manual check.",warnings=list(dict.fromkeys(warnings+link_notes+held)))
        except Exception as exc:
            with lock:
                if job["state"]=="running":job.update(state="failed",message=str(exc))
        finally: tmp.cleanup()
    threading.Thread(target=finish,daemon=True).start()
    return state(a)


def worker(folder,out,work):
    cfg=json.loads((work/"review.json").read_text(encoding="utf-8"))
    token=os.environ.pop("PT_CUT_REQUEST_KEY","")
    if cfg["provider"]=="api":
        request=lambda prompt:providers.completion({**cfg["options"],"mode":"agent","key":token},prompt)
    elif cfg["provider"]=="local":
        request=lambda prompt:clip_ai_cli.complete("local",prompt,cfg["cli"])
    else:
        request=lambda prompt:codex_client.complete(prompt,cwd=codex_client.storyboard_directory())
    def capture_request(prompt):
        try:
            text = prompt + (clip_ai_cli.LOCAL_REPLY_FORMAT if cfg["provider"]=="local" else "")
            (work/"last-request.txt").write_text(text, encoding="utf-8")
        except OSError:
            pass
        return request(prompt)

    a=argparse.Namespace(folder=folder,out=out,review_plan=cfg["plan"],review_output=work/"result.json",
                         context_reviewer=lambda payload:clip.context_review.ask(payload,request=capture_request,**review_rules(cfg)))
    clip.cmd_resolve(a)


if __name__=="__main__":
    worker(sys.argv[1],sys.argv[2],Path(sys.argv[3]))
