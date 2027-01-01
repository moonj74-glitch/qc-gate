"""Four findings of the December 26, 2026 deep check, first as they were reported. Claude, Opus 5.6 (claude-opus-5-6)."""
import datetime as dt
import io
import json
import shutil
import subprocess
import sys

import pytest

from qc_gate import checks, cli


def answer(monkeypatch, tracks):
    """tracks: (LUFS, peak) for each sound track; an unlabelled measurement hears only the first, as FFmpeg does."""
    probe = json.dumps({"streams": [{"codec_type": "video", "width": 2, "height": 2}] + [{"codec_type": "audio"}] * len(tracks), "format": {}})

    def run(cmd):
        text = " ".join(cmd)
        if "ffprobe" in text:
            return subprocess.CompletedProcess(cmd, 0, probe, "")
        if "ebur128" not in text:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        n = next((i for i in range(len(tracks)) if f"0:a:{i}]" in text), 0)
        return subprocess.CompletedProcess(cmd, *tracks[n][2:] or [0], "", f"    I: {tracks[n][0]} LUFS\n  Peak: {tracks[n][1]} dBFS\n")
    monkeypatch.setattr(checks, "_run", run)


def judge(tmp_path, **k):
    (tmp_path / "a.mkv").write_bytes(b"x")
    return cli.assess_result(checks.check_video(tmp_path / "a.mkv"), **k)


def test_sound_on_the_second_track_is_heard(tmp_path, monkeypatch):
    answer(monkeypatch, [("-70.0", "-inf"), ("-14.0", "-3.0")])
    assert judge(tmp_path, silent_ok=True) == ("FAIL", ["sound_where_silence_was_expected"])
    assert judge(tmp_path) == ("FAIL", ["main_soundtrack_silent"])  # heard, but not by someone who presses play
    answer(monkeypatch, [("-16.0", "-3.0"), ("-9.0", "-0.2")])
    assert judge(tmp_path) == ("FAIL", ["true_peak_over_ceiling"])
    answer(monkeypatch, [("-70.0", "-inf")] * 2)
    assert judge(tmp_path, silent_ok=True)[0] == "PASS" and judge(tmp_path) == ("INCOMPLETE", ["soundtrack_silent"])


def test_a_second_track_that_cannot_be_measured_is_never_a_pass(tmp_path, monkeypatch):
    answer(monkeypatch, [("-16.0", "-3.0"), ("nothing", "nothing")])
    assert judge(tmp_path)[0] == "INCOMPLETE"
    answer(monkeypatch, [("-70.0", "-inf"), ("nothing", "nothing")])
    assert judge(tmp_path, silent_ok=True)[0] != "PASS"
    answer(monkeypatch, [("-70.0", "-inf"), ("-70.0", "-inf", 1)])  # it failed, and still printed an empty summary
    assert judge(tmp_path, silent_ok=True)[0] == "INCOMPLETE"


def test_one_track_whose_measurement_failed_is_never_silent(tmp_path, monkeypatch):
    answer(monkeypatch, [("-70.0", "-inf", 1)])
    assert judge(tmp_path, silent_ok=True)[0] == "INCOMPLETE"


def test_loudness_is_still_measured_when_the_streams_cannot_be_read(tmp_path, monkeypatch):
    answer(monkeypatch, [("-9.0", "-0.2")])
    real = checks._run
    monkeypatch.setattr(checks, "_run", lambda cmd: subprocess.CompletedProcess(cmd, 0, "{cut", "") if "ffprobe" in cmd[0] else real(cmd))
    assert judge(tmp_path)[0] == "FAIL"


def test_a_track_that_cannot_be_measured_does_not_hide_a_fault_in_the_other(tmp_path, monkeypatch):
    answer(monkeypatch, [("-9.0", "-0.2"), ("nothing", "nothing")])
    assert judge(tmp_path) == ("FAIL", ["true_peak_over_ceiling", "loudness_measurement_incomplete"])
    answer(monkeypatch, [("nothing", "nothing"), ("-16.0", "-3.0")])
    assert judge(tmp_path, silent_ok=True) == ("FAIL", ["sound_where_silence_was_expected", "loudness_measurement_incomplete"])


def test_silence_is_not_believed_when_the_tracks_cannot_be_counted(tmp_path, monkeypatch):
    answer(monkeypatch, [("-70.0", "-inf")])
    real, asked = checks._run, []

    def run(cmd):  # the first look at the streams works, the one before the measuring does not
        if "ffprobe" in cmd[0]:
            asked.append(cmd)
            if len(asked) > 1:
                return subprocess.CompletedProcess(cmd, 1, "", "in use")
        return real(cmd)
    monkeypatch.setattr(checks, "_run", run)
    assert judge(tmp_path, silent_ok=True)[0] == "INCOMPLETE"


def test_a_track_that_takes_too_long_does_not_hide_a_fault_in_the_other(tmp_path, monkeypatch):
    answer(monkeypatch, [("-9.0", "-0.2"), ("-16.0", "-3.0")])
    real = checks._run

    def run(cmd):
        if "[0:a:1]" in " ".join(cmd):
            raise subprocess.TimeoutExpired(cmd, 5)
        return real(cmd)
    monkeypatch.setattr(checks, "_run", run)
    assert judge(tmp_path) == ("FAIL", ["true_peak_over_ceiling", "loudness_measurement_incomplete"])


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg is not on this machine's path")
def test_real_ffmpeg_two_tracks(tmp_path, monkeypatch):
    video, real = tmp_path / "two.mkv", checks._run
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x64:d=2", "-f", "lavfi", "-i", "anullsrc=d=2", "-f", "lavfi", "-i", "sine=d=2",
                    "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:a", "pcm_s16le", str(video)], check=True, stdin=subprocess.DEVNULL)
    monkeypatch.setattr(checks, "_run", lambda cmd: real([shutil.which("ffprobe" if "ffprobe" in cmd[0] else "ffmpeg"), *cmd[1:]]))
    seen = checks.loudness(video)
    assert seen["ok"] and not seen["silent"] and seen["true_peak_dbfs"] < 0 and seen["tracks"] == 2


def test_the_keyboard_cannot_cut_a_measurement_short(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(checks.subprocess, "run", lambda cmd, **k: seen.append((cmd, k)) or subprocess.CompletedProcess(cmd, 0, "{}", ""))
    (tmp_path / "a.mp4").write_bytes(b"x")
    checks.check_video(tmp_path / "a.mp4")
    assert seen and all(k.get("stdin") is subprocess.DEVNULL for _, k in seen)
    assert all("-nostdin" in cmd for cmd, _ in seen if "ffmpeg.exe" in cmd[0])


def test_a_wrong_pattern_is_told_before_the_work(tmp_path, monkeypatch):
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.setattr(cli, "check_video", lambda *a, **k: pytest.fail("it started"))
    for bad in ("*Final*", "(", "[a"):
        with pytest.raises(ValueError, match="--match"):
            cli.main(["scan", "--folder", str(tmp_path), "--match", bad])
    assert [p.name for p in tmp_path.iterdir()] == ["a.mp4"]


def test_every_scan_in_the_same_minute_gets_its_own_note(tmp_path, monkeypatch):
    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 3, 1, 9, 30)
    monkeypatch.setattr(cli.dt, "datetime", Clock)
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.setattr(cli, "check_video", lambda v: {"file": str(v)})
    for n in range(1, 6):
        assert cli.main(["scan", "--folder", str(tmp_path)]) == 2
        assert len(list(tmp_path.glob("NOTES*.md"))) == n


def test_a_folder_name_windows_cannot_print_does_not_stop_a_finished_check(tmp_path, monkeypatch):
    folder, page = tmp_path / "Miłość", io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    folder.mkdir()
    monkeypatch.setattr(sys, "stdout", page)
    assert cli.main(["scan", "--folder", str(folder)]) == 2
    page.flush()
    assert b"Mi\\u0142o" in page.buffer.getvalue()
