"""A check that breaks off must not hide what the other checks found. No FFmpeg needed."""
import subprocess

from qc_gate import checks
from qc_gate.cli import assess_result


def slow(*_):
    raise subprocess.TimeoutExpired("ffmpeg", 600)


def run(tmp_path, monkeypatch, **replaced):
    video = tmp_path / "Song - Final.mp4"
    video.write_bytes(b"x")
    good = {"probe_streams": {"ok": True, "streams": [{"codec_type": "audio"}]},
            "loudness": {"ok": True, "integrated_lufs": -14.0, "true_peak_dbfs": -2.0}, "decode_errors": {"ok": True}}
    for name, answer in good.items():
        monkeypatch.setattr(checks, name, replaced.get(name, lambda *_, a=answer: a))
    return checks.check_video(video)


def test_a_failure_already_found_is_still_a_failure(tmp_path, monkeypatch):
    result = run(tmp_path, monkeypatch, probe_streams=lambda *_: {"ok": False}, loudness=slow)
    status, reasons = assess_result(result)
    assert status == "FAIL" and "probe_failed" in reasons and "check_error" in reasons
    assert result["decode"] == {"ok": True} and "loudness: TimeoutExpired" in result["check_error"]


def test_a_check_that_broke_off_is_never_a_pass(tmp_path, monkeypatch):
    for name in ("probe_streams", "loudness", "decode_errors"):
        assert assess_result(run(tmp_path, monkeypatch, **{name: slow}))[0] == "INCOMPLETE"
