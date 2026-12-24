import unittest

import numpy as np

from clip import SR, WhisperTranscriber


class FallbackTests(unittest.TestCase):
    def transcriber(self, device="cuda"):
        # Skip __init__: it resolves the model download, which this test never uses.
        t = object.__new__(WhisperTranscriber)
        t.device, t.model, t.fallback = device, None, None
        return t

    def test_transient_gpu_fault_resumes_on_the_gpu(self):
        t = self.transcriber()
        calls = []
        def fake(clip_audio, vad, prompt, progress):
            calls.append(len(clip_audio))
            if len(calls) == 1:
                progress(10.0)
                raise RuntimeError("CUDA error: unspecified launch failure")
            self.assertEqual(len(clip_audio), SR * 10)
            progress(len(clip_audio) / SR)
            return [("after", .5, 1.)]
        t._words = fake
        seen = []
        words = t.words(np.zeros(SR * 20, dtype="float32"), progress=seen.append)
        self.assertEqual(t.device, "cuda")
        self.assertIn("unspecified launch failure", t.fallback)
        self.assertEqual(words, [("after", 10.5, 11.0)])
        self.assertAlmostEqual(seen[-1], 20.0)

    def test_repeated_gpu_fault_finishes_on_the_cpu(self):
        t = self.transcriber()
        def fake(clip_audio, vad, prompt, progress):
            if t.device == "cuda":
                progress(len(clip_audio) / SR / 2)  # half of whatever it was given
                raise RuntimeError("CUDA error: unknown")
            self.assertEqual(len(clip_audio), SR * 5)
            progress(len(clip_audio) / SR)
            return [("after", .5, 1.)]
        t._words = fake
        words = t.words(np.zeros(SR * 20, dtype="float32"))
        self.assertEqual(t.device, "cpu")
        self.assertEqual(words, [("after", 15.5, 16.0)])

    def test_cpu_fault_is_raised_instead_of_restarting(self):
        t = self.transcriber("cpu")
        t._words = lambda *args: (_ for _ in ()).throw(RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            t.words(np.zeros(SR, dtype="float32"))


if __name__ == "__main__":
    unittest.main()
