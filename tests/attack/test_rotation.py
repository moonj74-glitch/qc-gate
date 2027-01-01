import pytest

pytestmark = pytest.mark.real_coverage


def test_sideways_display_matrix(scan):
    scan(before=("-display_rotation", "90"),
         inspect=lambda s: any(abs(d.get("rotation", 0)) == 90 for d in s["side_data_list"]))
