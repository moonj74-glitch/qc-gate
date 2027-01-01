import pytest

pytestmark = pytest.mark.real_coverage


def test_middle_dropout_with_master(scan):
    # 520 ms straddles six 100 ms windows, only four of them fully silent.
    song = "(0.12+0.08*sin(7*t))*sin(2*PI*440*t)"
    scan(master=song, audio=f"({song})*not(between(t,2.74,3.26))")
