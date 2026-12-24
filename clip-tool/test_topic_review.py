import json
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from argparse import Namespace

import editor_export as editor
import topic_review as topics


class TopicTests(unittest.TestCase):
    def test_gaps_before_between_and_after_overlapping_cuts(self):
        words=[(str(i),i,i+1) for i in range(160)]
        used=[(95,125),(25,48),(35,60),(41,43)]
        self.assertEqual(topics.windows(words,used,160,"vertical"),[[0,24],[60,94],[125,159]])
        self.assertFalse(topics.windows(words,used,160,"landscape"))
        self.assertFalse(topics.windows(words,[(0,160)],160,"vertical"))

    def test_window_overlap_and_format(self):
        words=[("ok",i,i+1) for i in range(4200)]
        parts=topics.windows(words,[],4200,"landscape")
        self.assertGreater(len(parts),1)
        self.assertLess(parts[1][0],parts[0][1])
        self.assertEqual(parts[-1][1],4199)

    def test_reject_invalid_topic_replies(self):
        for pair in [[False,20],[5,3],[0,62],[1,"30"]]:
            with self.assertRaises(ValueError):
                topics.validate({"topics":[{"title":"Example","start":pair[0],"end":pair[1]}]},0,60)
        self.assertEqual(topics.validate({"topics":[]},0,60),[])

    def test_takeover_finishes_plan_then_reviews_new_topic_once(self):
        self.run_takeover(False)

    def test_extra_repaired_into_original_plan_is_blocked(self):
        self.run_takeover(True)

    def test_panel_and_external_use_one_engine(self):
        self.run_takeover(False,panel=True)

    def run_takeover(self,overlap,panel=False):
        with TemporaryDirectory() as tmp:
            work=Path(tmp)
            src=work/"source.mp4"
            src.write_bytes(b"video")
            args=Namespace(out=tmp,folder=tmp)
            source={"clips":{"planned":{"segments":[[0,30]]}}}
            editor.write(work/"plan.json",source)
            editor.write(work/"job.json",dict(source=str(src),source_stamp=editor.source_stamp(src),
                                             mode="vertical",seed=tmp,discover=True,options=dict(budget=12,titles=True,export=True,covers=False,motions=False)))
            editor.write(work/editor.PROGRESS,dict(dest=tmp,state="running",director="panel" if panel else "chat"))
            if panel:
                editor.write(work/"provider.json",{"provider":"api"})
                editor.write(work/"directions.json",{"notes":["Focus on useful demos."]})
            srt=work/"source.srt"
            (work/".cache").mkdir()
            editor.write(work/"seed.json",dict(source=str(src),srt=str(srt),mode="vertical",duration=100,resolved={},decisions={}))
            words=[("word"+str(i),i,i+.6) for i in range(100)]
            editor.clip.write_srt(srt,[(s,e,text) for text,s,e in words])
            calls=[]
            def review(work,state,kind,prompt,rows,*args):
                calls.append(kind)
                if kind=="discover":
                    self.assertIn("word40",str(rows))
                    self.assertNotIn("word25",str(rows))
                    return [dict(id="0",title="Useful demo",start=40,end=68),
                            dict(id="0",title="Duplicate",start=44,end=72),
                            dict(id="0",title="Tiny",start=80,end=83)]
                return [dict(id=x["id"],title=x["title"],payoff="Complete demo",
                    ranges=[[2,26]] if x["id"]=="planned" else [[28 if overlap else 40,68]]) for x in rows]
            def render(a,p,name,dest):
                path=dest/(name+".mp4")
                path.write_bytes(b"finished")
                return str(path)
            for key in ("ensure_srt","cmd_transcribe","Audio"):
                self.enterContext(patch.object(editor.clip,key))
            self.enterContext(patch.object(editor.clip,"words_of",return_value=words))
            engine=editor.low_credit
            self.enterContext(patch.object(engine,"ask",side_effect=review))
            self.enterContext(patch.object(engine.mcp_jobs,"compact",return_value="Rules"))
            self.enterContext(patch.object(engine.audio,"status",return_value={"state":"ready"}))
            self.enterContext(patch.object(engine.audio,"result",return_value=dict(seconds=100,gaps=[[i+.6,i+1,-55,0] for i in range(100)])))
            self.enterContext(patch.object(editor,"render",side_effect=render))
            self.enterContext(patch.object(editor.smart_cover,"auto_enabled",return_value=False))
            self.enterContext(patch.object(editor.clip,"clip_key",return_value="key"))
            self.enterContext(patch.object(editor.cut_workflow,"config",return_value={}))
            editor.run(args)
            if not overlap:editor.run(args)
            self.assertEqual(calls,["clips","discover","clips"]+(["repair"] if overlap else []))
            self.assertEqual(editor.read(work/"plan.json"),source)
            final=editor.read(work/"finalplan.json")["clips"]
            self.assertEqual(final["planned"]["segments"][0][1::2],[1.92,26.8])
            extra=final["Extra 40-68"]
            if overlap:self.assertIn("overlaps",extra["needs_call"][0].lower())
            else:self.assertEqual(extra["segments"][0][1::2],[39.92,68.8])
            self.assertEqual(editor.read(work/editor.PROGRESS)["exported"],1 if overlap else 2)
