import json
from pathlib import Path

import clip_ai_cli
import cut_workflow


def test_llama_launcher_detection_and_single_response(tmp_path,monkeypatch):
    model=tmp_path/"my Qwen.gguf"
    model.touch()
    batch=tmp_path/"ai.bat";batch.write_text(f'@echo off\nllama cli --model "{model}"\n')
    monkeypatch.setattr(clip_ai_cli.shutil,"which",lambda name:str(batch) if name=="ai" else "llama")
    assert clip_ai_cli.default_model()==str(model)
    text='A transcript with quotes, %PATH%, and &.'
    def invoke(argv,folder,env,stdin,timeout):
        assert argv[1]=="cli" and "--single-turn" in argv and "-ngl" in argv
        assert env["LLAMA_ARG_MODEL"]==str(model.resolve())
        assert text in Path(folder,"prompt.txt").read_text(encoding="utf-8") and text not in argv
        assert not stdin
        return "loading\n<pt_reply>Build Your Tool</pt_reply>\nexiting"
    monkeypatch.setattr(clip_ai_cli,"invoke",invoke)
    assert clip_ai_cli.complete("local",text,{"gguf":str(model),"reserve_gpu":True},title=True)=="Build Your Tool"


def test_opencode_uses_only_final_text_events(tmp_path,monkeypatch):
    monkeypatch.setattr(clip_ai_cli.shutil,"which",lambda _: "opencode")
    def invoke(argv,folder,env,stdin,timeout):
        assert Path(folder,"prompt.txt").read_text()=="title request"
        assert "--file" in argv and "--format" in argv and "title request" not in argv
        return '\n'.join(json.dumps(e) for e in [
            {"type":"step_start"},{"type":"reasoning","part":{"text":"working"}},
            {"type":"text","part":{"text":"The "}},{"type":"text","part":{"text":"Next Step"}}])
    monkeypatch.setattr(clip_ai_cli,"invoke",invoke)
    assert clip_ai_cli.complete("opencode","title request",{})=="The Next Step"


def test_verified_plan_keeps_local_metadata_and_marks_holds():
    old={"clips":{"A":{"title":"One","segments":[["old",1,"words",4]]},"B":{"segments":[["keep",5,"original",9]]}},"skipped":[]}
    records={"A":{"checked_cuts":[[.9,4.1]],"segments":[{"first":"first phrase","last":"last phrase","s":.9,"e":4.1}]},
             "B":{"checked_cuts":[],"needs_call":["Check the ending"]}}
    new=cut_workflow.adjusted_plan(old,records)
    assert new["clips"]["A"]=={"title":"One","segments":[["first phrase",.9,"last phrase",4.1]],"needs_call":[]}
    assert new["clips"]["B"]["needs_call"]==["Check the ending"] and new["clips"]["B"]["segments"]==old["clips"]["B"]["segments"]
    assert old["clips"]["A"]["segments"][0][1]==1


def test_cut_rules_persist_and_match_actual_review_prompt(tmp_path, monkeypatch):
    import context_review
    import pytest
    monkeypatch.setattr(cut_workflow.clip, "APPDATA", tmp_path)
    config = tmp_path/"cut-reviewer.json"
    config.write_text(json.dumps({"provider": "api", "instructions": "Use the pause."}))
    initial = cut_workflow.settings({"action": "rules"})
    assert initial["rules"] == initial["default_rules"] == context_review.RULE
    custom = "Keep the question when the answer starts with a pronoun."
    saved = cut_workflow.settings({"action":"save_rules", "rules":custom, "instructions":"Use the pause."})
    new = cut_workflow.settings({"action":"rules"})
    assert saved == new and new["rules"] == custom
    assert cut_workflow.config()["provider"] == "api"
    payload = {"segments":[{"base":13, "keep":[14, 19], "words":["Why", "now?"]}]}
    calls = []
    def reply(prompt):
        calls.append(prompt)
        return '{"status":"pass"}'
    assert context_review.ask(payload, request=reply, **cut_workflow.review_rules(cut_workflow.config())) == {"status":"pass"}
    expected = custom + new["guidance_prefix"] + new["instructions"] + new["response_rules"] + json.dumps(payload, ensure_ascii=False)
    assert calls == [expected]
    assert '"status":"repair"' in calls[0]
    with pytest.raises(ValueError):
        cut_workflow.settings({"action":"save_rules", "rules":" "})
    assert cut_workflow.settings({"action":"rules"}) == new
