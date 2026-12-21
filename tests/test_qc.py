import json
import subprocess
import wave
from pathlib import Path

import pytest

from qc_gate import checks
from qc_gate.cli import note_text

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


def test_gate_exit_code_and_true_peak_default(tmp_path, monkeypatch):
    import sys, types, pathlib
    if "transcriber" not in sys.modules:
        fake = types.ModuleType("transcriber"); fake.approved = lambda p, exists=True, folder=False: pathlib.Path(p)
        sys.modules["transcriber"] = fake
    from qc_gate import checks, cli
    def fake_run(cmd):
        class R: pass
        r = R()
        if "ffprobe" in cmd[0]:
            r.returncode = 0; r.stdout = '{"streams":[],"format":{"duration":"1.0"}}'; r.stderr = ""
        elif "ebur128" in " ".join(cmd):
            r.returncode = 0; r.stderr = "I: -23.0 LUFS\nPeak: -0.5 dBFS\n"; r.stdout = ""
        else:
            r.returncode = 1; r.stderr = "boom\n"; r.stdout = ""
        return r
    monkeypatch.setattr(checks, "_run", fake_run)
    v = tmp_path / "song.mp4"; v.write_bytes(b"x" * 100)
    rc = cli.main(["scan", "--folder", str(tmp_path), "--json"])
    assert rc == 1, "decode failure + TP over -1.0 dBTP default must exit 1"
    txt = cli.note_text([checks.check_video(v)], max_true_peak=-1.0)
    assert "-0.5 dBTP" in txt and "FAIL" in txt, "note must include true peak and verdict"


def test_nonfinite_cli_settings_rejected_and_fail_closed(tmp_path, monkeypatch):
    import sys, types, pathlib, math, json
    if "transcriber" not in sys.modules:
        fake = types.ModuleType("transcriber"); fake.approved = lambda p, exists=True, folder=False: pathlib.Path(p)
        sys.modules["transcriber"] = fake
    from qc_gate import checks, cli
    # nan CLI arg must be rejected (argparse error -> SystemExit)
    try:
        cli.main(["scan", "--folder", str(tmp_path), "--max-true-peak", "nan"])
        raise AssertionError("nan accepted")
    except SystemExit:
        pass
    # verdict_for fails closed on probe failure / None / NaN loudness
    bad = {"file": "x", "streams": {"ok": False}, "decode": {"ok": True},
           "loudness": {"ok": True, "integrated_lufs": -14.0, "true_peak_dbfs": -2.0}}
    assert cli.verdict_for(bad, None, -1.0).startswith("FAIL")
    for lu in ({"ok": True, "integrated_lufs": None, "true_peak_dbfs": -2.0},
               {"ok": True, "integrated_lufs": float("nan"), "true_peak_dbfs": -2.0},
               {"ok": False, "integrated_lufs": -14.0, "true_peak_dbfs": -2.0}):
        r = {"file": "x", "streams": {"ok": True}, "decode": {"ok": True}, "loudness": lu}
        assert cli.verdict_for(r, None, -1.0) == "FAIL (no loudness)"
    # empty scan exits 2 with a clear message
    rc = cli.main(["scan", "--folder", str(tmp_path), "--json"])
    assert rc == 2
    # loudness(): failed subprocess with partial numbers is not ok
    def fake_run_fail(cmd):
        class R: pass
        r = R(); r.returncode = 1; r.stderr = "I: -14.0 LUFS\nPeak: -0.5 dBFS\n"; r.stdout = ""
        return r
    monkeypatch.setattr(checks, "_run", fake_run_fail)
    out = checks.loudness(tmp_path / "a.mp4")
    assert out["ok"] is False and out["integrated_lufs"] is None
    json.dumps(out, allow_nan=False)
