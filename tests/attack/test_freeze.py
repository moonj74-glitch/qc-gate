import pytest

pytestmark = pytest.mark.real_coverage


def test_five_second_freeze(scan):
    scan(picture="testsrc2=s=128x96:r=20:d=1,tpad=stop_mode=clone:stop_duration=5")
