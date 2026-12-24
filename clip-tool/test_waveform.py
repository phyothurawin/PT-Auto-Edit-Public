import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import waveform


class WaveformTests(unittest.TestCase):
    def test_pan_is_exact_and_reuses_index_until_audio_changes(self):
        rng = np.random.default_rng(6)
        samples = rng.normal(0, .14, 71731).astype("float32")
        samples[200:24000] *= .05
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "audio.f32"
            samples.tofile(path)
            with patch.object(waveform, "_build_index", wraps=waveform._build_index) as build:
                for start, end, n in [(0, 71731, 17), (117, 70000, 93), (113, 19187, 500), (26, 28, 1)]:
                    source = samples[start:start + (end-start)//n*n].reshape(n, -1)
                    rms = np.sqrt((source**2).mean(1))
                    scale = np.percentile(abs(samples[::97]), 99.5) * .35
                    expected = np.round(np.minimum(rms / scale, 1), 3)
                    np.testing.assert_allclose(waveform.peaks(path, start, end, n), expected, atol=.00101)
                self.assertEqual(build.call_count, 1)
                with path.open("ab") as f:
                    f.write(bytes(1024))
                waveform.peaks(path, 5, 65537, 72)
                self.assertEqual(build.call_count, 2)

    def test_missing_empty_and_narrow_ranges(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "audio.f32"
            self.assertEqual(waveform.peaks(path, 0, 10, 3), [])
            path.touch()
            self.assertEqual(waveform.peaks(path, 0, 10, 3), [])
            np.zeros(1000, dtype="float32").tofile(path)
            self.assertEqual(waveform.peaks(path, 0, 6, 8), [])
            self.assertEqual(waveform.peaks(path, 0, 6, 0), [])
            self.assertEqual(waveform.peaks(path, 0, 10000, 4), [0.0]*4)
