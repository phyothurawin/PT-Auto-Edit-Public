import unittest
from types import SimpleNamespace
import numpy as np
from speech_ending import ending


class SpokenEndingTest(unittest.TestCase):
    def check(self, f1, f2, pause):
        sr = 16000
        pitch = np.linspace(f1, f2, sr)
        voice = .1*np.sin(2*np.pi*np.cumsum(pitch)/sr)
        audio = SimpleNamespace(A=np.r_[voice, np.zeros(sr)], sil=[(1.,1.+pause)])
        return ending(audio, sr, 1., 1.+pause)

    def test_rise_and_fall_with_same_word_times(self):
        self.assertIsNotNone(self.check(100, 190, .55)[1])
        cut, issue = self.check(190, 100, .55)
        self.assertIsNone(issue)
        self.assertAlmostEqual(cut, 1.32)

    def test_brief_pause_is_held_even_on_falling_pitch(self):
        self.assertIsNotNone(self.check(190,100,.22)[1])

    def test_level_voice_needs_longer_break(self):
        self.assertIsNotNone(self.check(140,140,.5)[1])
        self.assertIsNone(self.check(140,140,.85)[1])
