"""Local editorial settings survive provider switches, app restarts and concurrent editors."""
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import clip
import server
import broll
from pt_shared import editor_instructions as rules


def test_durable_settings_are_shared_and_check_revision(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    state = server.editor_ai.settings({"action": "instructions", "task": "title"})
    assert state["text"] == state["default"]
    assert not rules.database().exists()
    def save(task, text, revision):
        return server.editor_ai.settings(dict(action="save-instructions", task=task, text=text, revision=revision))
    saved = save("title", "Lead with the tool name.", state["revision"])
    with pytest.raises(ValueError, match="another window"):
        save("title", "Discard the tool name.", state["revision"])
    with pytest.raises(ValueError):
        save("title", "   ", saved["revision"])
    env = dict(os.environ, PYTHONPATH=str(clip.HERE.parent))
    read = subprocess.check_output([sys.executable, "-c",
        "from pt_shared.editor_instructions import value; print(value('title'))"], env=env, cwd=tmp_path, text=True)
    assert read.strip() == saved["text"]
    assert rules.value("graphic") == rules.GRAPHIC
    assert save("title", state["default"], saved["revision"])["text"] == state["default"]


@pytest.mark.parametrize("provider", ["api", "glm", "codex", "opencode", "local"])
def test_title_request_uses_saved_instructions_for_each_provider(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rules.save("title", "Mention an actual product.", rules.describe("title")["revision"])
    monkeypatch.setattr(clip, "load", lambda a: {"resolved": {"clip": {}}})
    monkeypatch.setattr(server, "clip_src", lambda a: ([], []))
    monkeypatch.setattr(server.icons, "clip_text", lambda *args: "Here is my recorder.")
    monkeypatch.setattr(clip, "used_titles", lambda a: ["An Existing Title"])
    calls = []
    def capture(prompt):
        calls.append(prompt)
        return "Your New Recorder"
    with patch.object(server.editor_ai, "complete", side_effect=lambda p,*a,**k:(capture(p),provider)), \
         patch.object(server.codex_client, "complete", side_effect=capture), \
         patch("clip_ai_cli.complete", side_effect=lambda e,p,*a,**k:capture(p)):
        assert server.gen_title(SimpleNamespace(), "clip", provider)["title"] == "Your New Recorder"
    assert len(calls) == 1
    assert all(text in calls[0] for text in ["Mention an actual product.", "Here is my recorder.", "An Existing Title", "only the title"])


def test_broll_packet_and_graphic_generation_use_separate_instructions(tmp_path, monkeypatch):
    import ai_cards
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rules.save("broll", "Prefer an actual browser demo.", rules.describe("broll")["revision"])
    rules.save("graphic", "Use a two-step comparison.", rules.describe("graphic")["revision"])
    out = broll.chatgpt_rules({})
    assert "Prefer an actual browser demo." in out and "Use a two-step comparison." not in out
    class Captured(Exception):
        pass
    def inspect(prompt, task, parse, mode):
        assert task == "card" and "Use a two-step comparison." in prompt
        assert "Prefer an actual browser demo." not in prompt
        assert "Return JSON only" in prompt and "Open the file" in prompt
        raise Captured
    monkeypatch.setattr(ai_cards.ai, "complete", inspect)
    with pytest.raises(Captured):
        ai_cards.make(tmp_path, (320,568), 1, [[0,1]], [["Open",0,.4],["the",.4,.6],["file",.6,.9]], {"start":0,"end":1})


def test_graphic_prompt_reads_only_kept_context_and_uses_no_design_call(tmp_path, monkeypatch):
    import ai_cards
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rows = [["Before",0,1], ["Database",2,3], ["Discarded",4,5], ["After",6,7]]
    prompts = []
    monkeypatch.setattr(ai_cards.ai, "write_brief", lambda p:(prompts.append(p) or "Illustrate the record lookup.", "Main API"))
    def no_designer(*a, **k):
        pytest.fail("Generating a brief called the designer.")
    monkeypatch.setattr(ai_cards.ai, "complete", no_designer)
    result = ai_cards.make(tmp_path,(320,568),8,[(0,3),(6,8)],rows,dict(action="generate-brief",start=2,end=3))
    assert result["brief"] == "Illustrate the record lookup."
    assert all(s in prompts[0] for s in ["Before Database After","organized collection of records","selected_narration"])
    assert "Discarded" not in prompts[0] and not (tmp_path/"ai-broll").exists()
    with pytest.raises(ValueError,match="select a range containing speech"):
        ai_cards.make(tmp_path,(320,568),8,[(0,8)],rows,dict(action="generate-brief",start=7,end=8))


def test_named_icon_reuse_and_explicit_none(tmp_path, monkeypatch):
    import base64
    from io import BytesIO
    import graphic_assets
    from PIL import Image
    monkeypatch.setenv("APPDATA",str(tmp_path))
    image=BytesIO()
    Image.new("RGBA",(20,18),"#28f830").save(image,format="PNG")
    payload=dict(data=base64.b64encode(image.getvalue()).decode(),name="GrokBot",meaning="the creator's own workflow assistant")
    key=graphic_assets.add_icon(payload)["id"]
    assert graphic_assets.add_icon(payload)["id"]==key
    catalog=graphic_assets.catalog()
    pick=graphic_assets.candidates(catalog,"auto","Here is how Grok Bot updates my database.")
    assert pick[0]["id"]==key and "database" in {i["id"] for i in pick}
    assert graphic_assets.candidates(catalog,"none","Grok Bot")==[]
    assert graphic_assets.candidates(catalog,key,"Unrelated speech")[0]["meaning"]==payload["meaning"]
    with pytest.raises(ValueError,match="unavailable"):
        graphic_assets.candidates(catalog,"missing","Grok Bot")
    with pytest.raises(ValueError):
        graphic_assets.add_icon(dict(payload,data="<!not an image!>"))
