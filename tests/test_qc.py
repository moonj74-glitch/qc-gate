import copy
import json
import subprocess
import wave
from pathlib import Path

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result, main, note_text

FFBIN = checks.DEFAULT_FFBIN
HAS_FFMPEG = (FFBIN / "ffmpeg.exe").exists() and (FFBIN / "ffprobe.exe").exists()


def _fake_run(probe_json="{}", lufs="-23.0", peak="-1.5", decode_rc=0, decode_err="boom\n"):
    """A replacement for checks._run returning canned ffprobe/ffmpeg output."""
    def run(cmd):
        joined = " ".join(cmd)
        if "ffprobe" in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout=probe_json, stderr="")
        if "ebur128" in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout="",
                                              stderr=f"    I: {lufs} LUFS\n  Peak: {peak} dBFS\n")
        return subprocess.CompletedProcess(cmd, decode_rc, stdout="", stderr=decode_err if decode_rc else "")
    return run


def test_probe_and_loudness_parsing(tmp_path, monkeypatch):
    probe = json.dumps({"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080}],
                        "format": {"duration": "12.5"}})
    monkeypatch.setattr(checks, "_run", _fake_run(probe_json=probe))
    v = tmp_path / "a.mp4"
    v.write_bytes(b"fake")
    r = checks.check_video(v)
    assert r["streams"]["ok"] and r["streams"]["streams"][0]["resolution"] == "1920x1080"
    assert r["loudness"]["integrated_lufs"] == -23.0 and r["loudness"]["true_peak_dbfs"] == -1.5
    assert r["decode"]["ok"]


def test_decode_error_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "_run", _fake_run(decode_rc=1))
    v = tmp_path / "b.mp4"
    v.write_bytes(b"fake")
    r = checks.check_video(v)
    assert r["decode"]["ok"] is False and r["decode"]["error_count"] == 1


def test_note_text_is_notes_rule_format():
    text = note_text([{"file": "C:/x/song.mp4", "size_mb": 12.0,
                       "loudness": {"integrated_lufs": -14.0}, "decode": {"ok": True}}])
    assert text.startswith("# NOTES - QC Gate - ") and "QC Gate (Vibe" in text
    assert "song.mp4" in text and "-14.0 LUFS" in text and "clean" in text


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_real_ffmpeg_on_synthetic_tone(tmp_path):
    wav = tmp_path / "tone.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x10" * 8000)  # 1s of quiet tone
    mp4 = tmp_path / "tone.mp4"
    r = subprocess.run([str(FFBIN / "ffmpeg.exe"), "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(wav), "-c:a", "aac", str(mp4)], capture_output=True)
    assert r.returncode == 0 and mp4.exists()
    res = checks.check_video(mp4)
    assert res["streams"]["ok"] and res["decode"]["ok"]
    assert res["loudness"]["integrated_lufs"] is not None


def clean_result():
    return {"file": "C:/x/song.mp4", "size_mb": 12.0,
            "streams": {"ok": True, "streams": []},
            "loudness": {"ok": True, "integrated_lufs": -14.0, "true_peak_dbfs": -1.5},
            "decode": {"ok": True, "error_count": 0}}


def test_assessment_pass_fail_and_incomplete():
    assert assess_result(clean_result()) == ("PASS", [])

    peak = clean_result()
    peak["loudness"]["true_peak_dbfs"] = -0.5
    assert assess_result(peak)[0] == "FAIL"
    assert "true_peak_over_ceiling" in assess_result(peak)[1]

    decode = clean_result()
    decode["decode"] = {"ok": False, "error_count": 1}
    assert assess_result(decode)[0] == "FAIL"

    probe = clean_result()
    probe["streams"] = {"ok": False, "error": "bad probe"}
    assert assess_result(probe)[0] == "FAIL"

    missing = clean_result()
    missing["loudness"]["true_peak_dbfs"] = None
    missing["loudness"]["ok"] = False
    assert assess_result(missing)[0] == "INCOMPLETE"
    assert "true_peak_missing" in assess_result(missing)[1]


def test_note_carries_status_true_peak_and_reasons():
    result = clean_result()
    result["loudness"]["true_peak_dbfs"] = -0.25
    text = note_text([result])
    assert "Overall: **FAIL**" in text
    assert "**FAIL** song.mp4" in text
    assert "true peak -0.25 dBFS" in text
    assert "true_peak_over_ceiling" in text


def test_cli_exit_status_and_note_for_pass_fail_incomplete(tmp_path, monkeypatch):
    folder = tmp_path / "videos"
    folder.mkdir()
    (folder / "song.mp4").write_bytes(b"synthetic")
    monkeypatch.setattr("qc_gate.cli.t.approved",
                        lambda value, exists=False, folder=False: Path(value))
    current = clean_result()
    monkeypatch.setattr("qc_gate.cli.check_video", lambda video: copy.deepcopy(current))

    pass_out = tmp_path / "pass.md"
    assert main(["scan", "--folder", str(folder), "--out", str(pass_out)]) == 0
    assert "Overall: **PASS**" in pass_out.read_text(encoding="utf-8")

    current["decode"] = {"ok": False, "error_count": 1, "errors": ["boom"]}
    fail_out = tmp_path / "fail.md"
    assert main(["scan", "--folder", str(folder), "--out", str(fail_out)]) == 1
    assert "Overall: **FAIL**" in fail_out.read_text(encoding="utf-8")

    current = clean_result()
    current["loudness"]["true_peak_dbfs"] = None
    current["loudness"]["ok"] = False
    incomplete_out = tmp_path / "incomplete.md"
    assert main(["scan", "--folder", str(folder), "--out", str(incomplete_out)]) == 2
    assert "Overall: **INCOMPLETE**" in incomplete_out.read_text(encoding="utf-8")


def test_cli_empty_scan_is_incomplete(tmp_path, monkeypatch):
    folder = tmp_path / "empty"
    folder.mkdir()
    monkeypatch.setattr("qc_gate.cli.t.approved",
                        lambda value, exists=False, folder=False: Path(value))
    out = tmp_path / "empty.md"
    assert main(["scan", "--folder", str(folder), "--out", str(out)]) == 2
    assert "Overall: **INCOMPLETE**" in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("ceiling", ["nan", "NaN", "inf", "-inf", "Infinity"])
def test_cli_refuses_a_ceiling_that_would_pass_everything(tmp_path, monkeypatch, ceiling):
    # With a "nan" ceiling, "true peak > ceiling" is always false, so a clipped video would PASS.
    folder = tmp_path / "renders"
    folder.mkdir()
    (folder / "clipped.mp4").write_bytes(b"x")
    monkeypatch.setattr("qc_gate.cli.t.approved",
                        lambda path, exists=False, folder=False: Path(path))
    hot = {"file": "clipped.mp4", "size_mb": 1.0, "streams": {"ok": True},
           "decode": {"ok": True, "error_count": 0},
           "loudness": {"ok": True, "integrated_lufs": -14.0, "true_peak_dbfs": 2.5}}
    monkeypatch.setattr("qc_gate.cli.check_video", lambda video: copy.deepcopy(hot))
    out = tmp_path / "note.md"
    with pytest.raises(SystemExit) as stop:
        main(["scan", "--folder", str(folder), "--out", str(out),
              "--true-peak-ceiling-dbfs", ceiling])
    assert stop.value.code == 2
    assert not out.exists()


@pytest.mark.parametrize("ceiling", [float("nan"), float("inf"), "-1.0"])
def test_assessment_refuses_a_ceiling_that_is_not_a_finite_number(ceiling):
    hot = {"streams": {"ok": True}, "decode": {"ok": True},
           "loudness": {"ok": True, "integrated_lufs": -14.0, "true_peak_dbfs": 2.5}}
    with pytest.raises(ValueError):
        assess_result(hot, ceiling)


def test_cli_still_takes_a_normal_ceiling(tmp_path, monkeypatch):
    folder = tmp_path / "renders"
    folder.mkdir()
    (folder / "quiet.mp4").write_bytes(b"x")
    monkeypatch.setattr("qc_gate.cli.t.approved",
                        lambda path, exists=False, folder=False: Path(path))
    quiet = {"file": "quiet.mp4", "size_mb": 1.0, "streams": {"ok": True},
             "decode": {"ok": True, "error_count": 0},
             "loudness": {"ok": True, "integrated_lufs": -16.0, "true_peak_dbfs": -2.0}}
    monkeypatch.setattr("qc_gate.cli.check_video", lambda video: copy.deepcopy(quiet))
    assert main(["scan", "--folder", str(folder), "--out", str(tmp_path / "a.md"),
                 "--true-peak-ceiling-dbfs", "-3"]) == 1
    assert main(["scan", "--folder", str(folder), "--out", str(tmp_path / "b.md"),
                 "--true-peak-ceiling-dbfs", "-1.5"]) == 0


def test_decode_error_lines_fail_even_when_ffmpeg_exits_zero(tmp_path, monkeypatch):
    """Real ffmpeg 6.1 decodes a corrupted H.264 stream with exit code 0 while
    printing "error while decoding MB" / "corrupt decoded frame" lines. That file
    used to PASS with "decode clean"; it must FAIL."""
    corrupt = ("[h264 @ 0x1] error while decoding MB 32 18, bytestream 2069\n"
               "[vist#0:0/h264 @ 0x2] corrupt decoded frame\n")

    def run(cmd):
        joined = " ".join(cmd)
        if "ffprobe" in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout='{"streams": [], "format": {"duration": "4"}}', stderr="")
        if "ebur128" in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="    I: -21.8 LUFS\n  Peak: -17.7 dBFS\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=corrupt)

    monkeypatch.setattr(checks, "_run", run)
    v = tmp_path / "corrupt.mp4"
    v.write_bytes(b"fake")
    r = checks.check_video(v)
    assert r["decode"]["ok"] is False and r["decode"]["error_count"] == 2
    status, reasons = assess_result(r)
    assert status == "FAIL" and "decode_failed" in reasons
    assert "decode clean" not in note_text([r])
