"""Regression checks for batch finishing on media with embedded borders and variable speech."""
import shutil
import subprocess

import numpy as np
import pytest

import portrait_edges
import short_covers
from speech_level import SPEECH_LEVEL


def test_headline_finds_nearest_content_word_and_keeps_word_order():
    assert short_covers.words_and_focus("Why Companies Build Their Own Agents",-1)[0][1]=="BUILD"
    assert short_covers.words_and_focus("Faster systems or automation workflows",-1)[0][1]=="AUTOMATION"
    assert short_covers.words_and_focus("if or to",-1)[1]==[]
    assert short_covers.words_and_focus("Build AI Agents Today",1)[0][1]=="AI AGENTS"


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="FFmpeg required")
@pytest.mark.parametrize("gutter",[0,10])
def test_detects_persistent_portrait_borders(tmp_path,gutter):
    src=tmp_path/"portrait.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                    f"color=white:s={180-2*gutter}x320:r=10:d=1","-vf",f"pad=180:320:{gutter}:0",
                    "-threads","1","-c:v","libx264",str(src)],check=True)
    fraction=portrait_edges.measure(str(src),src.stat().st_mtime_ns,src.stat().st_size,1,str(tmp_path))
    assert fraction==pytest.approx(gutter/180,abs=.007)


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="FFmpeg required")
def test_level_speech_reduces_within_clip_dynamics_and_keeps_sync():
    rate=48000
    quiet=np.sin(2*np.pi*220*np.arange(4*rate)/rate)*.02
    audio=np.concatenate((quiet,quiet*25)).astype("<f4")
    pcm=subprocess.run(["ffmpeg","-v","error","-f","f32le","-ar",str(rate),"-ac","1","-i","pipe:0",
                        "-af",SPEECH_LEVEL,"-f","f32le","pipe:1"],input=audio.tobytes(),capture_output=True,check=True)
    result=np.frombuffer(pcm.stdout,"<f4")
    assert len(result)==len(audio)
    def difference(samples):
        return 10*np.log10(np.mean(samples[5*rate:7*rate]**2)/np.mean(samples[rate:3*rate]**2))
    assert difference(audio)>27
    assert abs(difference(result))<5
    assert np.abs(result).max()<.96

