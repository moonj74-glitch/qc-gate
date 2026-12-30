from qc_gate import checks
from subprocess import CompletedProcess


def test_empty_probe_is_not_success(monkeypatch):
    monkeypatch.setattr(checks, "_run", lambda cmd: CompletedProcess(cmd, 0, "", ""))
    assert not checks.probe_streams("empty.mp4")["ok"]
