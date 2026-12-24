"""Keep art direction off screen, including replies from older text-only model prompts."""
import json

import pytest
from PIL import Image, ImageDraw

import ai_cards
import visual_graphic


BRIEF = ("Create a chat/prompt card featuring the Grok Bot icon, a sleek, modern robot figure. "
         "One arm extends to a CRM interface with contacts and a sales pipeline, the other to a "
         "secure database with a table layout. The composition highlights seamless CRM and database "
         "integration, with a futuristic aesthetic.")
PARAGRAPH = {"layout": "prompt", "title": "Seamless CRM Integration with Grok Bot",
             "items": ["Grok Bot icon on the left One arm extends to a CRM interface with contacts"], "accent": "#7bbabc"}


def test_old_paragraph_reply_draws_three_objects_and_only_names(monkeypatch):
    spec = visual_graphic.scene(PARAGRAPH, BRIEF, "")
    assert spec["composition"] == "hub" and spec["secure"]
    assert [e["kind"] for e in spec["elements"]] == ["assistant", "crm", "database"]
    printed = []
    original = ImageDraw.ImageDraw.text
    def record(self, xy, text, *a, **kw):
        printed.append(text)
        return original(self, xy, text, *a, **kw)
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    for size in [(248, 300), (600, 220)]:
        image = ai_cards.artwork(spec, size)
        assert image.size == size and printed == ["Grok Bot", "CRM", "Database"]
        printed.clear()
        unlabeled = ai_cards.artwork(spec, size, labels=False)
        assert not printed and image.tobytes() != unlabeled.tobytes()


def test_generic_schema_supports_a_different_subject_and_rejects_direction():
    obj = {"layout":"illustration","composition":"flow","theme":"light","elements":[
        {"kind":"email","label":"Show the email"},{"kind":"calendar","label":"Launch offer"}]}
    spec = visual_graphic.scene(obj, "Show the email beside a calendar.", "")
    assert [n["label"].lower() for n in spec["elements"]] == ["email", "calendar"]
    assert spec["composition"] == "flow" and not spec["secure"]
    assert visual_graphic.checked(spec) == spec
    with pytest.raises(ValueError, match="subject"):
        visual_graphic.scene(PARAGRAPH, "Unspecified", "")


def test_exact_copy_and_saved_recipes_never_call_the_model(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_cards.graphic_assets, "catalog", lambda: {})
    monkeypatch.setattr(ai_cards.ai, "complete", lambda *a, **kw: pytest.fail("Unexpected model call"))
    request = dict(start=0, end=.15, brief=BRIEF, textMode="exact", copy="Update my CRM", icon="none")
    def render(body):
        return ai_cards.make(tmp_path,(160,256),.15,[(0,.15)],[],body)
    literal = render(request)
    assert literal["recipe"]["design"]["copy"] == "Update my CRM"
    assert BRIEF not in json.dumps(literal["recipe"]["design"])
    assert render({**request,"design":literal["recipe"]["design"]})["file"] == literal["file"]
    saved = render(dict(start=0,end=.15,design=PARAGRAPH))
    assert saved["recipe"]["textMode"] == "legacy" and saved["recipe"]["design"]["items"] == PARAGRAPH["items"]
    with pytest.raises(ValueError, match="exact words"):
        render({**request,"copy":""})


def test_prose_reply_recovers_to_visual_and_reuses_it_on_style_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_cards.graphic_assets,"catalog",lambda: {})
    calls = []
    def simulate(prompt, task, parse, mode):
        calls.append(prompt)
        return parse("One arm extends to a CRM interface, the other to a database."),"fixture"
    monkeypatch.setattr(ai_cards.ai, "complete", simulate)
    request = dict(start=0,end=.1,brief=BRIEF,icon="none")
    def render(body):
        return ai_cards.make(tmp_path,(200,244),.1,[(0,.1)],[],body)
    labels = render(request)
    muted = render({**request,"textMode":"none","design":labels["recipe"]["design"]})
    assert len(calls)==1 and "Return JSON only" in calls[0]
    assert muted["file"] != labels["file"]
    assert muted["recipe"]["design"] == labels["recipe"]["design"]
