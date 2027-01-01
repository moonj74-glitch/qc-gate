import pytest

pytestmark = pytest.mark.real_coverage


def test_dead_right_channel(scan):
    scan(audio="0.12*sin(2*PI*440*t)|0")
