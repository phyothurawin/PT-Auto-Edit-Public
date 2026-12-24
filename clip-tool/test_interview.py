import numpy as np
import pytest
import interview
import source_views


def test_interview_crops_and_timing():
    rows = interview.layout([(1,4,True),(4,7,False)],1920,1080)
    assert [v["kind"] for v in rows] == ["screen","camera","screen"]
    for i,row in enumerate(rows[:2]):
        crop,rect = source_views.placement(row,(1920,1080),(1080,1920))
        assert crop == (960*i,113,960,853)
        assert rect[1] == pytest.approx(i*960,abs=1)
        assert row["end"] == 4
    assert rows[-1]["start"] == 4
    assert rows[-1]["y"] == .5


def test_interview_ignores_small_inset():
    class Detector:
        def detect(self,frame):
            return None, self.faces
    detector=Detector()
    frame=np.zeros((216,384,3),dtype=np.uint8)
    detector.faces=[[145,60,94,94],[310,4,20,20]]
    assert not interview.two_faces(frame,detector)
    detector.faces=[[52,40,80,80],[250,42,78,78]]
    assert interview.two_faces(frame,detector)
