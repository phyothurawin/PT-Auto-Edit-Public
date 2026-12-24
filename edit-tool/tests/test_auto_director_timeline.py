import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import director_rules as rules
import editor_ai as ai
import auto_timeline as timeline
import auto_edit_web as web


def test_rulebook_revision_and_build_snapshot(tmp_path):
    data=rules.public(tmp_path)
    updated=rules.save(tmp_path,{**data,"text":data["text"]+"\nPrefer the real terminal recording."})
    with pytest.raises(ValueError,match="another window"):
        rules.save(tmp_path,{**data,"text":"An older edit"})
    audit={"rules":updated,"requests":{}}
    prompt=rules.instruction(tmp_path,tmp_path,"assets","Select catalog entries.",audit)
    assert "Prefer the real terminal recording." in prompt
    assert audit["requests"]["assets"]=={"prompt":prompt,"task":"assets","revision":updated["revision"]}
    assert not any(tmp_path.glob("director-assets*"))


def test_fallbacks_skip_disabled_models_and_retry_invalid_json(monkeypatch):
    prefs={"qwen":{"enabled":True},"luna":{"enabled":True}}
    monkeypatch.setattr(ai,"preferences",lambda:prefs)
    monkeypatch.setattr(ai,"glm_options",lambda:{"model":"glm","base":ai.GLM_BASE})
    monkeypatch.setattr(ai,"secret",lambda n,opts:"local-test")
    calls=[]
    def reply(opts,prompt):
        calls.append(opts.get("model",opts["mode"]))
        return "unusable" if len(calls)==1 else '{"ok":true}'
    monkeypatch.setattr(ai.providers,"completion",reply)
    result,name=ai.complete("Choose", "director",ai.object_reply)
    assert result=={"ok":True} and calls==["glm",ai.DEFAULTS["qwen"][2]]
    calls.clear()
    result,name=web.decision("Choose",ai.object_reply,"codex")
    assert calls==["codex",ai.DEFAULTS["qwen"][2]]


def test_clip_caption_trim_and_media_offset_are_persisted_separately():
    source_words=[["Build",.3,.8]]
    ed=SimpleNamespace(words=lambda d:source_words)
    p={"duration":4,"fps":30,"segs":[[0,1.2],[2,4]],"subs":{},"layers":[{"type":"broll","t0":0,"t1":2,"in":.3}]}
    timeline.change(ed,None,p,{"item":"l0","start":.4,"end":1.3})
    assert p["layers"][0]["in"]==pytest.approx(.7)
    timeline.change(ed,None,p,{"item":"c0","start":.4,"end":.7,"color":"#ffd700"})
    assert list(timeline.caption_rows(p,source_words))==[("Build",.4,.7,False)]
    assert source_words==[["Build",.3,.8]] and p["subs"]["color"]=="#ffd700"
    with pytest.raises(ValueError):timeline.change(ed,None,p,{"item":"c0","start":0})
    with pytest.raises(ValueError):timeline.change(ed,None,p,{"item":"v0","end":3})


def test_director_retries_for_unknown_asset_and_ignores_hallucinated_card_text(tmp_path,monkeypatch):
    ed=SimpleNamespace(APPDATA=tmp_path)
    d=tmp_path/"session";d.mkdir();(d/"source.json").write_text('{"duration":3}')
    rows=[["hello",.2,.7],["world",.8,1.4]]
    cfg={"director":"agent","hook":"story"}
    audit={"rules":rules.public(tmp_path),"requests":{}}
    def fake(prompt,parse,mode):return parse(json.dumps({"placements":[{"kind":"footage","first":0,"last":1,"asset":"ghost.mp4"}]})),"test"
    monkeypatch.setattr(web,"decision",fake)
    with pytest.raises(ValueError,match="unavailable asset"):
        web.asset_plan(ed,d,rows,{"duration":3},{"reason":"steady","samples":[]},({},{},{}),{"templates":{}},cfg,audit)
    def card(prompt,parse,mode):return parse(json.dumps({"cards":[{"start_word":0,"end_word":1,"design":{"layout":"prompt","title":"Sale","items":["world"]}}]})),"test"
    monkeypatch.setattr(web,"decision",card)
    with pytest.raises(ValueError,match="outside the spoken"):
        web.suggested_cards(ed,d,rows,cfg,[(0,3)],[],audit)


def test_external_env_binds_manual_keys_to_provider_and_preserves_other_entries(tmp_path,monkeypatch):
    import credential_env as env
    import storyboard_keys as keys
    import storyboard_agent as agent
    path=tmp_path/"outside"/".env";monkeypatch.setenv("PT_AUTO_EDIT_ENV",str(path))
    monkeypatch.setattr(keys,"WINDOWS",False)
    monkeypatch.delenv("AI_AGENT_API_KEY",raising=False)
    path=env.ensure()
    assert (path.parent/".gitignore").read_text().splitlines()[:2]==[".env",".env.*"]
    path.write_text(path.read_text().replace("AI_AGENT_API_KEY=","AI_AGENT_API_KEY=test-manual")+"\n# Keep local notes\nOTHER_VALUE=abc\n")
    assert agent.token({"base":env.BASES["agent"]})=="test-manual"
    assert not agent.token({"base":"https://another.example/v1"})
    keys.configure("coverr",'test-#$="literal"')
    assert keys.resolve("coverr")=='test-#$="literal"'
    public=keys.status()
    assert public["keyFile"]==str(path) and "literal" not in json.dumps(public)
    assert "OTHER_VALUE=abc" in path.read_text() and "# Keep local notes" in path.read_text()
    keys.configure("coverr",remove=True)
    assert not env.read_record("coverr",env.values()) and agent.token({"base":env.BASES["agent"]})=="test-manual"


def test_external_env_concurrent_workers_keep_both_rotations(tmp_path,monkeypatch):
    from pathlib import Path
    import os,subprocess,sys
    import credential_env as env
    monkeypatch.setenv("PT_AUTO_EDIT_ENV",str(tmp_path/"secrets"/".env"))
    args=[sys.executable,"-c","import credential_env as e,sys; e.write(sys.argv[1],sys.argv[2])"]
    processes=[subprocess.Popen([*args,slot,slot+"-test"],cwd=Path(env.__file__).parent,env=os.environ.copy()) for slot in ("coverr","pexels","elevenlabs")]
    assert all(p.wait(15)==0 for p in processes)
    assert [env.read_record(s,env.values()) for s in ("coverr","pexels","elevenlabs")]==["coverr-test","pexels-test","elevenlabs-test"]
