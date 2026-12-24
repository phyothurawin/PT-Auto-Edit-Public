"""The timeline must work with a timestamp plan and both preparation boxes off."""
import json
import math
from array import array
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import clip
import intake
import server


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class PlanWaveformTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.addCleanup(patch.stopall)
        patch.object(clip, "APPDATA", self.folder / "settings").start()
        self.video = self.folder / "recording.mov"
        tone = self.folder / "fixture.pcm"
        tone.write_bytes(array("h",(round(8192*math.sin(700*i/16000)) if 16000<=i<48000 else 0
                                    for i in range(64000))).tobytes())
        self.ffmpeg("-f", "lavfi", "-i", "color=black:s=64x96:r=10:d=4",
                    "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", tone,
                    "-c:v", "mpeg4", "-c:a", "pcm_s16le", self.video)
        opened = server.new_project(str(self.folder), video=str(self.video))
        self.args = server.args_for(opened["out"])

    @staticmethod
    def ffmpeg(*args):
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], check=True, timeout=20)

    def test_real_plan_opens_without_words_and_waveform_survives_reopen(self):
        name = "planShorts.json"
        (self.folder / name).write_text(json.dumps({"clips": {"Topic": {
            "title": "One Topic", "segments": [[.25, 3.75]]}}}))
        info = intake.inspect_plan(self.args, name)[0]
        lock = threading.Lock()
        with lock:
            intake.start(self.args, dict(action="cut", choice=name, version=info["version"],
                                         proxy=False), lock)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with lock:
                job = intake.state(self.args)
            if job["state"] != "running":
                break
            time.sleep(.025)
        self.assertEqual(job["state"], "done", job)
        a = server.args_for(job["editor_out"])
        self.assertEqual(clip.eff_segs(clip.load(a), "Topic"), [(.25, 3.75)])
        cache = Path(a.out) / ".cache"
        self.assertTrue(list((cache / "waveforms").glob("*.bin")), "Cut must finish the waveform before the editor opens")
        self.assertFalse((cache / "audio.f32").exists())
        with patch.object(clip, "WhisperTranscriber", side_effect=AssertionError("Whisper started")):
            with patch.object(subprocess, "run", wraps=subprocess.run) as decoder, ThreadPoolExecutor(max_workers=2) as pool:
                left = pool.submit(server.wave, a, 0, .85, 40)
                right = pool.submit(server.wave, a, 1.5, 2.5, 40)
                self.assertEqual(len(left.result()), 40)
                self.assertLess(max(left.result()), .1)
                self.assertGreater(min(right.result()), .9)
                self.assertEqual(decoder.call_count, 0)
            with patch.object(subprocess, "run", side_effect=AssertionError("Decoded twice")):
                again = server.args_for(a.out)
                self.assertGreater(max(server.wave(again, 0, 4, 100)), .9)
        self.assertFalse((cache / "words.json").exists())
        self.assertFalse((cache / "silence.json").exists())
        self.assertFalse(list(self.folder.glob("*.srt")))

    def test_transcription_worker_publishes_reusable_pcm(self):
        dest = Path(self.args.out)
        work = self.folder / "work"
        work.mkdir()
        (dest / ".cache").mkdir(exist_ok=True)
        shutil.copyfile(dest / "project.json", work / "project.json")
        (work / "request.json").write_text(json.dumps({
            "dest": str(dest), "folder": str(self.folder), "duration": 4,
            "cut": True, "proxy": False, "words": True}))
        with patch.object(clip, "WhisperTranscriber") as transcriber:
            transcriber.return_value.words.return_value = [("Test.", 1.2, 1.8)]
            intake.worker(work)
        self.assertTrue((dest / ".cache" / "words.json").is_file())
        self.assertTrue((dest / ".cache" / "audio.f32").is_file())
        with patch.object(subprocess, "run", side_effect=AssertionError("Decoded again")):
            self.assertGreater(min(server.wave(self.args, 1.5, 2.5, 40)), .9)

    def test_video_only_and_external_audio(self):
        mute = self.folder / "silent.mp4"
        self.ffmpeg("-i", self.video, "-an", "-c:v", "copy", mute)
        a = server.args_for(server.new_project(str(self.folder), video=str(mute))["out"])
        self.assertEqual(server.wave(a, 0, 4, 30), {"status": "no_audio"})
        alternate = self.folder / "external.wav"
        self.ffmpeg("-i", self.video, "-vn", alternate)
        p = clip.load(a)
        p["audio"] = str(alternate)
        clip.save(a, p)
        self.assertGreater(max(server.wave(a, 1, 3, 30)), .9)

    def test_delayed_embedded_audio_beats_sidecar_and_keeps_early_end(self):
        delayed = self.folder / "delayed.mkv"
        self.ffmpeg("-f", "lavfi", "-i", "color=s=64x96:r=25:d=6",
                    "-itsoffset", "1.5", "-f", "lavfi", "-i", "sine=f=440:d=1.0",
                    "-map", "0:v", "-map", "1:a", "-c:v", "mpeg4", "-c:a", "pcm_s16le", delayed)
        a = server.args_for(server.new_project(str(self.folder), video=str(delayed))["out"])
        other = self.folder / "sidecar.wav"
        self.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=16000", "-t", "6", other)
        p = clip.load(a)
        p["audio"] = str(other)
        clip.save(a, p)
        cache = Path(a.out) / ".cache"
        cache.mkdir(exist_ok=True)
        (cache / "audio.f32").write_bytes(bytes(16000 * 4))
        peaks = server.wave(a, 0, 6, 60)
        self.assertEqual(len(peaks), 60)
        self.assertEqual(peaks[:15], [0]*15)
        self.assertGreater(min(peaks[15:25]), .9)
        self.assertEqual(peaks[25:], [0]*35)
        zoom = server.wave(a, 2, 3, 20)
        self.assertGreater(min(zoom[:10]), .9)
        self.assertEqual(zoom[10:], [0]*10)

    def test_pts_gap_and_nonzero_container_origin(self):
        video = self.folder / "gap.mkv"
        self.ffmpeg("-f", "lavfi", "-i", "color=s=64x96:r=25:d=5",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:d=5",
                    "-af", "asetnsamples=n=160:p=0,aselect='lt(t,1)+gte(t,3)'",
                    "-output_ts_offset", "12", "-c:v", "mpeg4", "-c:a", "pcm_s16le", video)
        a = server.args_for(server.new_project(str(self.folder), video=str(video))["out"])
        peaks = server.wave(a, 0, 5, 50)
        self.assertGreater(min(peaks[:9]), .9)
        self.assertEqual(peaks[11:29], [0]*18)
        self.assertGreater(min(peaks[31:49]), .9)

    def test_failed_decode_can_be_retried_after_relink(self):
        a = self.args
        moved = self.video.with_suffix(".moved")
        self.video.rename(moved)
        with self.assertRaises((OSError, ValueError, subprocess.CalledProcessError)):
            server.wave(a, 1, 3, 40)
        self.assertFalse((Path(a.out) / ".cache" / "audio.f32").is_file())
        moved.rename(self.video)
        self.assertGreater(min(server.wave(a, 1.5, 2.5, 40)), .9)


if __name__ == "__main__":
    unittest.main()
