"""Moving picture and two different, healthy audio channels."""
import pytest


@pytest.mark.real_coverage
def test_clean_stereo_video(scan):
    scan(audio="0.16*sin(2*PI*330*t)|0.12*sin(2*PI*660*t)", expected=("PASS", []))


@pytest.mark.real_coverage
def test_synchronized_flashes_and_beeps(scan):
    scan(picture="color=blue:s=128x96:r=20:d=6,drawbox=c=white:t=fill:enable='lt(mod(t,1),0.1)'",
         audio="0.2*sin(2*PI*440*t)*lt(mod(t,1),0.1)", expected=("PASS", []))
