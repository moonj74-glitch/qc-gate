import pytest

pytestmark = pytest.mark.real_coverage


def test_hard_clipped_then_attenuated(scan):
    scan(audio="0.2*clip(5*sin(2*PI*440*t),-1,1)")
