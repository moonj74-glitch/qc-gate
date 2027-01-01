import re

import pytest

pytestmark = pytest.mark.real_coverage


def test_conflicting_frame_rates(scan):
    # H.264 timing says 30 fps, container timestamps still play at 20 fps.
    scan(remux=("-bsf:v", "h264_metadata=tick_rate=60/1"),
         inspect=lambda s: s["avg_frame_rate"] == "20/1"
         and re.search(r"num_units_in_tick .* = 1\b", s["headers"])
         and re.search(r"time_scale .* = 60\b", s["headers"]))
