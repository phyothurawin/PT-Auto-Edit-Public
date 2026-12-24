import base64
import io
from unittest.mock import patch

import pytest
from PIL import Image

import clip
import preview_links
import server


def project():
    return {"mode":"vertical","fps":30,"resolved":{"S":{"plan_exact":True,"segments":[{"s":0,"e":2},{"s":0,"e":2}]}},
            "decisions":{"S":{}}}


def test_frame_mark_uses_chosen_occurrence_and_only_one_output_frame():
    p=project()
    at,start,end=preview_links.frame_info(p,"S",{"source":.042,"segment":1})
    assert at==pytest.approx(2.042) and start==pytest.approx(2+1/30) and end-start==pytest.approx(1/30)
    with pytest.raises(ValueError,match="kept"):preview_links.frame_info(p,"S",{"source":4,"segment":0})


def test_single_frame_cut_near_edge_keeps_adjacent_frame():
    p=project()
    p["decisions"]["S"]["frame_link_cut"]=True
    server.apply_link_cuts(p,"S",{0:[(1/30,2/30)]},precise=True)
    spans=clip.eff_segs(p,"S")
    assert spans[0]==pytest.approx((0,1/30),abs=1e-6)
    assert spans[1]==pytest.approx((2/30,2),abs=1e-6)
    assert spans[2]==(0,2)


def test_same_frame_recheck_preserves_full_scan_and_other_frame_marks():
    p=project()
    still={"id":"f","text":"example.com","box":[0,0,.5,.1],"start":1,"end":1.03,"sample":1.01,"single_frame":True}
    full={**still,"id":"tracked","start":0,"end":.8,"single_frame":False}
    p["decisions"]["S"]["link_detection"]={"stamp":["A"],"rows":[full,still]}
    with patch.object(clip,"load",return_value=p),patch.object(clip,"save"),patch.object(preview_links.links,"stamp",return_value=["A"]):
        assert preview_links.publish(None,("S",["A"],[still],1,1.03,True))["rows"]==[full,still]
        assert preview_links.publish(None,("S",["A"],[],1,1.03,False))["rows"]==[full]
        with pytest.raises(ValueError,match="changed"):preview_links.publish(None,("S",["old"],[],1,1.03,False))


def test_shared_preview_uses_cropped_pixels_without_composition_render():
    stream=io.BytesIO()
    Image.new("RGB",(90,160),"red").save(stream,format="JPEG")
    frame=preview_links.picture({},None,0,0,{"picture":base64.b64encode(stream.getvalue()).decode()},None,None)
    assert frame.size==(90,160) and frame.getpixel((30,30))[0]>245
