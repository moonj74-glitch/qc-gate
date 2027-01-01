import pytest

from qc_gate import checks


@pytest.fixture(autouse=True)
def usual_coverage(request, monkeypatch):
    """Tests with an imitation FFmpeg are about something else, so picture and sound cover the whole video there.
    Tests marked real_coverage measure it."""
    if "real_coverage" not in request.keywords:
        monkeypatch.setattr(checks, "coverage", lambda *_: {
            "picture_seconds": 12.5, "black_seconds": 0, "longest_black": [0.0, 0.0], "sound_seconds": 12.5, "last_sound": 12.5})


def pytest_configure(config):
    config.addinivalue_line("markers", "real_coverage: use the real picture and sound check")
