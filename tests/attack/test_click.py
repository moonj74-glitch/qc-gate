import pytest

pytestmark = pytest.mark.real_coverage


def test_single_sample_click(scan):
    scan(audio="0.05*sin(2*PI*440*t)+0.6*eq(n,144000)")
