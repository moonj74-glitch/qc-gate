"""A file whose sound begins seconds after its picture is not a clean pass (found by GPT)."""
import subprocess

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result

pytestmark = pytest.mark.real_coverage


@pytest.mark.parametrize("late, expected", [(4, ("INCOMPLETE", ["sound_starts_late"])), (0, ("PASS", []))])
def test_sound_that_begins_late_is_named(tmp_path, late, expected):
    video = tmp_path / "opening.mkv"
    subprocess.run([str(checks.DEFAULT_FFBIN / "ffmpeg.exe"), "-nostdin", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=s=320x180:r=20:d=8", "-itsoffset", str(late),
                    "-f", "lavfi", "-i", f"sine=f=440:r=48000:d={8 - late}",
                    "-c:v", "libx264", "-c:a", "pcm_s16le", str(video)], check=True)
    assert assess_result(checks.check_video(video, checks.DEFAULT_FFBIN)) == expected
