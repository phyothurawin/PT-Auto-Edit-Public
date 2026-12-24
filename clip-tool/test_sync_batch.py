"""Regression tests for separate scan/render consent, including persisted queues."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
import unittest

from sync_queue import Queue


class ScanBatches(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.queue = Queue(self.root / "state")

    def add(self, *names):
        paths = [self.root / name for name in names]
        for path in paths:
            path.touch(exist_ok=True)
        return self.queue.add(paths)

    def test_pick_scan_and_render_are_independent(self):
        first, second = self.add("First.mkv", "Second.mkv")
        self.assertIsNone(self.queue.next())
        with ThreadPoolExecutor(2) as pool:
            batches = list(pool.map(lambda _: self.queue.start_scan(), range(2)))
        batch, = [b for b in batches if b]
        self.assertEqual(self.queue.get(first)["batch"], batch)
        late, = self.add("Later.mov")
        self.assertEqual(self.queue.get(late)["state"], "added")
        self.assertEqual(self.queue.render_batch(batch), 0)
        fix = dict(decision="fix", start=2, end=8, delay=-.2)
        unknown = dict(decision="review", start=9, end=13, delay=0)
        payload = dict(info='{"duration":20}', freezes="[[1,2],[8,9]]", events=json.dumps([fix,unknown]))
        self.queue.update(first, state="scanned", **payload)
        self.assertEqual(self.queue.render_batch(batch), 0)
        self.queue.update(second, state="scanned", freezes="[[8,9]]", events=json.dumps([unknown]))
        self.assertIsNone(self.queue.next())
        reopened = Queue(self.queue.directory)
        with ThreadPoolExecutor(2) as pool:
            counts = list(pool.map(lambda _: reopened.render_batch(batch), range(2)))
        self.assertEqual(sum(counts), 1)
        self.assertEqual(reopened.next()["id"], first)
        self.assertEqual(reopened.get(second)["state"], "scanned")
        self.assertEqual(reopened.get(first)["uncertain"], 1)
        next_batch = reopened.start_scan()
        self.assertGreater(next_batch, batch)
        self.assertEqual(reopened.get(late)["batch"], next_batch)
        self.assertEqual(reopened.render_batch(batch), 0)

    def test_upgrade_keeps_results_and_waits_for_render(self):
        self.queue.file.unlink()
        with closing(sqlite3.connect(self.queue.file)) as db, db:
            db.execute("""CREATE TABLE jobs(id TEXT PRIMARY KEY, source TEXT, stamp TEXT, state TEXT,
            pct INTEGER DEFAULT 0, message TEXT DEFAULT '', hold TEXT DEFAULT '', cancel INTEGER DEFAULT 0,
            info TEXT, freezes TEXT, events TEXT, target TEXT, seal TEXT, created REAL)""")
            db.execute("CREATE TABLE settings(name TEXT PRIMARY KEY,value INTEGER)")
            db.execute("INSERT INTO settings VALUES('paused',1)")
            for key,state,rows in [('a','queued',None),('b','ready','[{"decision":"fix","manual":true}]'),
                                   ('c','review','[{"decision":"review"}]'),('d','writing','[{"decision":"fix"}]')]:
                db.execute("INSERT INTO jobs(id,state,events,created) VALUES(?,?,?,1)",(key,state,rows))
        store = Queue(self.queue.directory)
        self.assertEqual(store.preferences()['paused'], 1)
        self.assertEqual(store.get('a')['state'], 'added')
        self.assertEqual(store.get('b')['state'], 'scanned')
        self.assertTrue(json.loads(store.get('b')['events'])[0]['manual'])
        self.assertEqual(store.get('c')['uncertain'], 1)
        store.recover()
        self.assertEqual(store.next()['id'], 'd')
        self.assertEqual(store.get('b')['batch'], store.get('c')['batch'])


class DecisionEvidence(unittest.TestCase):
    def test_a_quiet_boundary_must_fit_in_all_channels(self):
        import numpy as np
        import sync_analysis as analysis
        from unittest.mock import patch
        info={"audio":{"index":1,"channels":2}}
        row=dict(start=3.,end=8.,delay=-.2)
        # Simulate 1.2s of stereo. The loud channel has a gap starting at 0.4s.
        data=np.zeros((9600,2),dtype="<f4")
        data[:,0]=.4
        data[3200:4900,0]=0
        with patch.object(analysis,"run",return_value=data.tobytes()):
            self.assertAlmostEqual(analysis.quiet_boundary("test",info,row,lambda:None),.4)
        data[:,1]=.15
        with patch.object(analysis,"run",return_value=data.tobytes()):
            self.assertIsNone(analysis.quiet_boundary("test",info,row,lambda:None))
        data[:]=0
        data[6400:,0]=.4
        with patch.object(analysis,"run",return_value=data.tobytes()):
            self.assertAlmostEqual(analysis.quiet_boundary("test",info,{**row,"delay":.2},lambda:None),-.4)

    def test_retry_only_uses_independent_speech(self):
        import sync_analysis as analysis
        from unittest.mock import patch
        good=dict(t=4.,lag=.32,reliable=True)
        weak=dict(t=16.,reliable=False,reason="The speech signal is too quiet or steady.")
        readings=[good,weak.copy()]
        with patch.object(analysis,"sample",return_value={"signals":"nearby speech"}) as sample:
            with patch.object(analysis,"measure",return_value=dict(lag=.32,reliable=True)):
                analysis.retry_weak_window("test",{},readings,1,4.,29.,lambda:None)
                self.assertTrue(readings[1]["reliable"])
                self.assertGreaterEqual(readings[1]["t"]-4.,analysis.WINDOW)
                sample.reset_mock()
                readings=[good,dict(weak,t=9.6)]
                analysis.retry_weak_window("test",{},readings,1,4.,15.2,lambda:None)
                sample.assert_not_called()
                self.assertFalse(readings[1]["reliable"])


if __name__ == '__main__':
    unittest.main()
