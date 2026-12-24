from types import SimpleNamespace
import threading
import time
import intake_review as chain


def test_ai_review_uses_prepared_selected_plan_and_keeps_original_cuts_on_failure(monkeypatch):
    origin=SimpleNamespace(folder="recording",out="intake")
    state={}
    prefs={"rules":"Keep the opening question."}
    monkeypatch.setattr(chain.cut_workflow,"config",lambda:dict(prefs))
    monkeypatch.setattr(chain.intake,"state",lambda a:dict(state))
    def prepare(a,b,lock):
        assert b["choice"]=="shortplan.json" and b["words"] and b["action"]=="cut"
        state.update(state="running",id="selected-shorts",cut=True)
        return {"job":dict(state),"out":a.out}
    monkeypatch.setattr(chain.intake,"start",prepare)
    touched=threading.Event()
    def review(a,method,lock,*,mode,rules):
        assert rules["rules"]=="Keep the opening question."
        assert a.out=="project/Shorts" and method=="improve" and mode=="vertical"
        touched.set()
        raise ValueError("Provider unavailable")
    monkeypatch.setattr(chain.cut_workflow,"start",review)
    chain.start(origin,{"action":"improve","choice":"shortplan.json","words":False},threading.Lock())
    prefs["rules"]="Changed while preparing the recording."
    state.update(state="done",mode="vertical",editor_out="project/Shorts")
    assert touched.wait(3)
    for _ in range(50):
        if chain.view(origin)["state"]=="failed":break
        time.sleep(.01)
    assert "Provider unavailable" in chain.view(origin)["message"] and chain.view(origin)["editor_out"]=="project/Shorts"
