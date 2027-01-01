import pytest

pytestmark = pytest.mark.real_coverage


def test_last_second_removed_with_master(scan):
    # Two audible final notes separated by a 200 ms rest. Both are removed.
    song = "(0.12+0.08*sin(7*t))*sin(2*PI*440*t)*not(between(t,5.4,5.6))"
    scan(master=song, audio=f"({song})*lt(t,5)")
