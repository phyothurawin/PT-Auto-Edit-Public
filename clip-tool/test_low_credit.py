import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import low_credit as lc
import mcp_jobs
import editor_export as editor


class BudgetTests(unittest.TestCase):
    def test_budget_pause_and_free_cached_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            state={"rounds":0,"budget":1}
            def save(path,value):
                editor.write(path,value)
                if value.get("request"):
                    editor.write(work/("chat-answer-"+value["request"]+".json"),{"rows":[{"id":"a"}]})
            def request(name):
                return lc.ask(work,state,"clips","guide",[{"id":name}],save,editor.read)
            self.assertEqual(request("a"),request("a"))
            with self.assertRaises(lc.Pause):request("b")
            self.assertEqual((state["rounds"],state["cached"]),(1,1))

    def test_limits_and_shape(self):
        self.assertEqual(lc.options({})["budget"],12)
        for limit in [True,0,51]:
            with self.assertRaises(ValueError):lc.options({"options":{"budget":limit}})
        self.assertEqual([len(b) for b in lc.batches([{}]*17)],[8,8,1])
        with self.assertRaises(ValueError):
            lc.validate_answer({"kind":"clips","rows":[{"id":"a"}]},{"rows":[{"id":"b"}]})

    def test_motion_inbox_is_scoped_and_reuses_matching_design(self):
        with patch.object(mcp_jobs.clip,"load",return_value={"mode":"vertical"}),patch.object(mcp_jobs,"compact",return_value="rules"),patch.dict(mcp_jobs.CACHE,{},clear=True):
            a=SimpleNamespace(out="test")
            output=[]
            def generate():
                output.append(mcp_jobs.graphic(a,"clip","design","create a card"))
            t=threading.Thread(target=generate,daemon=True)
            t.start()
            for _ in range(100):
                requests=mcp_jobs.motions("test",{})["requests"]
                if requests:break
                time.sleep(.01)
            self.assertEqual(mcp_jobs.motions("other",{})["requests"],[])
            answer={"request":requests[0]["request"],"decision":{"result":{"title":"Example"}}}
            with self.assertRaises(ValueError):mcp_jobs.motions("other",answer)
            mcp_jobs.motions("test",answer)
            t.join(2)
            self.assertEqual(json.loads(output[0]),{"title":"Example"})
            self.assertEqual(mcp_jobs.graphic(a,"clip","design","create a card"),output[0])
            with self.assertRaises(ValueError):mcp_jobs.motions("test",answer)

def test_auto_frame_only_unframed_portrait_clips():
    p=dict(width=1920,height=1080,source="local.mp4",canvas_orientation="portrait",
           decisions={"clip":{}},resolved={"clip":{"segments":[dict(s=5,e=20)]}})
    assert lc.options({})["autoFrame"]
    assert not lc.options({"options":{"autoFrame":False}})["autoFrame"]
    with patch("interview.scan",return_value=[]) as scan:
        assert lc.auto_frame(p,"clip")=="solo"
        assert not p["decisions"]["clip"]
        scan.assert_called_once_with("local.mp4",[(5,20)],1920,1080,skip_solo=True)
        scan.return_value=[{"kind":"camera"}]
        assert lc.auto_frame(p,"clip")=="stacked"
        assert lc.auto_frame(p,"clip")=="preserved"
        for d in ({"fx":.1},{"appearance_locked":True},{"source_views":[{"kind":"screen"}]}):
            p["decisions"]["clip"]=d
            assert lc.auto_frame(p,"clip")=="preserved"
        p.update(canvas_orientation="landscape",decisions={"clip":{}})
        assert lc.auto_frame(p,"clip")=="preserved"
        assert scan.call_count==2
