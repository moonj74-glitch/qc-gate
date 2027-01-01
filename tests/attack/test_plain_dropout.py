import pytest

pytestmark = pytest.mark.real_coverage


def test_middle_dropout_without_master(scan):
    scan(audio="0.12*sin(2*PI*440*t)*not(between(t,2,4))")
