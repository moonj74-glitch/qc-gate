import pytest

pytestmark = pytest.mark.real_coverage


def test_intact_master(scan):
    song = "(0.12+0.08*sin(7*t))*sin(2*PI*440*t)"
    scan(master=song, audio=song, expected=("PASS", []))
