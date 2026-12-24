"""Silent videos and odd lengths (Claude and Muse, Round 6 review). Claude, Opus 5.6 (claude-opus-5-6), 2026-12-23.

The outputs below are what ffmpeg and ffprobe really print for a silent track."""
import json
import subprocess

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result, main, note_text


def fake(peak="-inf", lufs="-70.0", audio=True, duration="12.5"):
    streams = [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080}] + \
        ([{"codec_type": "audio", "codec_name": "aac"}] if audio else [])

    def run(cmd):
        line = " ".join(cmd)
        if "ffprobe" in line:
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"streams": streams, "format": {"duration": duration}}), stderr="")
        if "ebur128" in line:
            if not audio:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Cannot find a matching stream for unlabeled input pad")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=f"    I:  {lufs} LUFS\n    Peak:  {peak} dBFS\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    return run


def check(tmp_path, monkeypatch, **kw):
    monkeypatch.setattr(checks, "_run", fake(**kw))
    v = tmp_path / "a.mp4"
    v.write_bytes(b"made up")
    return checks.check_video(v)


@pytest.mark.parametrize("kw,reason", [({}, "soundtrack_silent"), ({"audio": False}, "no_soundtrack")])
def test_no_sound_is_named_and_is_not_a_pass(tmp_path, monkeypatch, kw, reason):
    r = check(tmp_path, monkeypatch, **kw)
    assert assess_result(r) == ("INCOMPLETE", [reason])
    assert assess_result(r, silent_ok=True) == ("PASS", [])
    assert ("silent" if not kw else "no soundtrack") in note_text([r])


def test_sound_fails_when_silence_was_expected(tmp_path, monkeypatch):
    r = check(tmp_path, monkeypatch, peak="-9.0", lufs="-14.0")
    assert assess_result(r) == ("PASS", [])
    assert assess_result(r, silent_ok=True) == ("FAIL", ["sound_where_silence_was_expected"])


def test_a_missing_measurement_is_not_taken_for_silence(tmp_path, monkeypatch):
    r = check(tmp_path, monkeypatch, peak="?", lufs="-14.0")
    assert assess_result(r, silent_ok=True) == ("INCOMPLETE", ["true_peak_missing", "loudness_measurement_incomplete"][:1])


def test_silent_ok_does_not_hide_a_broken_file(tmp_path, monkeypatch):
    r = check(tmp_path, monkeypatch)
    r["decode"] = {"ok": False, "error_count": 3}
    assert assess_result(r, silent_ok=True) == ("FAIL", ["decode_failed"])


@pytest.mark.parametrize("value", ["N/A", None, "", "nan", "inf"])
def test_an_unknown_length_does_not_stop_the_check(tmp_path, monkeypatch, value):
    r = check(tmp_path, monkeypatch, peak="-9.0", lufs="-14.0", duration=value)
    assert r["streams"]["duration"] is None and assess_result(r) == ("PASS", [])


def test_the_results_are_plain_json(tmp_path, monkeypatch):
    json.dumps(check(tmp_path, monkeypatch), allow_nan=False)


@pytest.mark.parametrize("extra,code", [([], 2), (["--silent-ok"], 0)])
def test_command_line(tmp_path, monkeypatch, extra, code):
    check(tmp_path, monkeypatch)
    monkeypatch.setattr("qc_gate.cli.t.approved", lambda p, **k: __import__("pathlib").Path(p))
    assert main(["scan", "--folder", str(tmp_path), *extra]) == code
