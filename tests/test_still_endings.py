"""Pictures held on purpose are not faults. Synthetic clips only."""
import subprocess

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result

FF = checks.DEFAULT_FFBIN / "ffmpeg.exe"
pytestmark = pytest.mark.real_coverage
MOVE = "testsrc2=s=128x96:r=10:d={}"


@pytest.fixture
def warned(tmp_path):
    if not FF.is_file():
        pytest.skip("needs ffmpeg")

    def run(picture, seconds):
        video = tmp_path / "v.mov"
        subprocess.run([str(FF), "-nostdin", "-v", "error", "-filter_complex", picture + "[v]", "-f", "lavfi",
                        "-i", f"aevalsrc='0.2*sin(2*PI*440*t)':s=48000:d={seconds}", "-map", "[v]", "-map", "0:a",
                        "-c:v", "libx264", "-crf", "0", "-c:a", "pcm_s16le", str(video)], check=True)
        return "possible_frozen_picture" in checks.coverage(video)["warnings"]

    return run


def held(move, hold):
    return f"{MOVE.format(move)},tpad=stop_mode=clone:stop_duration={hold}"


def test_a_still_in_the_middle_is_allowed(warned):
    assert not warned(f"{held(3, 8)}[a];{MOVE.format(3)}[b];[a][b]concat", 14)


def test_a_last_picture_held_while_the_song_ends_is_allowed(warned):
    assert not warned(held(25, 15), 40)


def test_a_picture_that_stops_long_before_the_song_is_named(warned):
    assert warned(held(20, 25), 45)


@pytest.mark.parametrize("extra, verdict", [("", "frame_timing_slip"), ("\n[h264] corrupt decoded frame", "decode_failed")])
def test_two_frames_with_one_time_are_named_but_not_called_broken(monkeypatch, tmp_path, extra, verdict):
    line = ("[null @ 1] Application provided invalid, non monotonically increasing dts to muxer in stream 0: 7 >= 7")
    monkeypatch.setattr(checks, "_run", lambda cmd: subprocess.CompletedProcess(cmd, 0, "", line + extra))
    decode = checks.decode_errors(tmp_path / "v.mp4")
    status, reasons = assess_result({"decode": decode})
    assert verdict in reasons and decode["ok"] is (not extra)
