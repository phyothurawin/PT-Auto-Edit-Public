import json
import tempfile
import unittest
from pathlib import Path

import editor_watch


class WatchTests(unittest.TestCase):
    def test_media_is_scoped_to_registered_run_and_finished_output(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            key = "a"*32
            root = project/".editor-ai"
            work = root/key
            work.mkdir(parents=True)
            (root/"latest.json").write_text(json.dumps({"id":key}))
            def write(name,value):
                (work/name).write_text(json.dumps(value))
            source = project/"recording.mov"
            source.touch()
            write("job.json",{"source":str(source)})
            watch = editor_watch.Watch(work)
            watch.begin("demo","My Demo",[[10,16],[3,5]])
            watch.cover(b"the evaluated cover image")
            before = editor_watch.snapshot(work)
            self.assertEqual(editor_watch.media(project,key,"source",None),source)
            self.assertEqual(editor_watch.media(project,key,"cover",before["cover"]).read_bytes(),b"the evaluated cover image")
            proxy = work/".cache"/"proxy.mp4"
            proxy.touch()
            self.assertEqual(editor_watch.media(project,key,"source",None),proxy)
            dest = project/"finished";dest.mkdir()
            video = dest/"My Demo.mp4";video.write_bytes(b"verified")
            write("editor-progress.json",{"dest":str(dest)})
            write("results.json",{"demo":{"file":str(video),"stamp":[8,video.stat().st_mtime_ns]}})
            self.assertEqual(editor_watch.snapshot(work)["finished"]["clip"], "demo")
            self.assertEqual(editor_watch.media(project,key,"finished","demo"),video)
            for kind,argument in [("cover","../private"),("finished",str(source))]:
                with self.assertRaises(ValueError):
                    editor_watch.media(project,key,kind,argument)
            with self.assertRaises(ValueError):
                editor_watch.media(project,"b"*32,"source",None)
            video.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                editor_watch.media(project,key,"finished","demo")
