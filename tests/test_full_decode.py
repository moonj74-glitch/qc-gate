from qc_gate import checks
from subprocess import CompletedProcess


def test_bad_secondary_stream_fails_decode(monkeypatch):
    def run(cmd):
        maps = [cmd[i+1] for i, arg in enumerate(cmd) if arg == "-map"]
        errors = "bad secondary stream" if {"0:v?", "0:a?"} <= set(maps) else ""
        return CompletedProcess(cmd, 0, "", errors)
    monkeypatch.setattr(checks, "_run", run)
    assert not checks.decode_errors("two.mkv")["ok"]
