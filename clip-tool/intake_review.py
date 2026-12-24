"""Chain the selected guided plan to the existing AI reviewer after its project is published."""
import argparse
import threading
import time
import cut_workflow
import intake

CHAINS={}

def status(a):
    base=intake.state(a)
    job=CHAINS.get(base.get("id"))
    if not job:return base
    return {**base,**job["display"],"improve":True}

def cancel(a,uid):
    job=CHAINS.get(uid)
    if job and intake.state(a).get("id")==uid:
        job["stop"]=True
        if job.get("final"):cut_workflow.stop(job["final"])
        job["display"]={"state":"cancelled","message":"AI adjustment cancelled. Completed plan cuts remain available."}
    intake.cancel(a,uid)
    return status(a)

def start(a,b,lock):
    if view(a).get("state")=="running":raise ValueError("A preparation or AI review is already running.")
    improve=b.get("action")=="improve"
    rules=cut_workflow.review_rules(cut_workflow.config()) if improve else None
    result=intake.start(a,{**b,**({"action":"cut","words":True} if improve else {})},lock)
    if not improve:return result
    uid=result["job"]["id"];job=CHAINS[uid]={"display":{},"stop":False}
    def watch():
        final=None
        try:
            while True:
                with lock:
                    base=intake.state(a)
                    if job["stop"] or base.get("id")!=uid:return
                    if final is None:
                        if base.get("state")=="done":
                            final=argparse.Namespace(folder=a.folder,out=base["editor_out"]);job["final"]=final
                            review=cut_workflow.start(final,"improve",lock,mode=base.get("mode"),rules=rules)
                        elif base.get("state")!="running":return
                    else:review=cut_workflow.state(final)
                    if final is not None:
                        job["display"]={"state":review["state"],"message":review["message"],
                                        "percent":100 if review["state"]=="done" else 97,
                                        "warnings":base.get("warnings",[])+review.get("warnings",[])}
                        if review["state"]!="running":return
                time.sleep(.25)
        except Exception as exc:
            with lock:job["display"]={"state":"failed","message":"AI adjustment stopped. "+str(exc),"warnings":["Open the editor to use the plan cuts."]}
    threading.Thread(target=watch,daemon=True).start()
    return result

def view(a):
    result=status(a);job=CHAINS.get(result.get("id"))
    if job and not job["display"] and result.get("state")=="done":
        return {**result,"state":"running","message":"Starting AI cut review","percent":96}
    return result
