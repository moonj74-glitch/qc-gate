import pytest

pytestmark = pytest.mark.real_coverage


def test_odd_filename_does_not_hide_black_picture(scan):
    scan(name="- Moon’s [mix] #1 & 50% (é).MOV", picture="color=black:s=128x96:r=20:d=6",
         expected=("FAIL", ["picture_all_black"]))
