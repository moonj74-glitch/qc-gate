from qc_gate import checks, cli
from subprocess import CompletedProcess


def test_missing_second_lufs_is_not_replaced_by_first(monkeypatch):
    def run(cmd):
        if "ffprobe" in cmd[0]:
            return CompletedProcess(cmd, 0, '{"streams":[{"codec_type":"video"},{"codec_type":"audio"},{"codec_type":"audio"}]}', "")
        value = "-inf" if "[0:a:1]" in " ".join(cmd) else "-15"
        return CompletedProcess(cmd, 0, "", f"I: {value} LUFS\nPeak: -3 dBFS")
    monkeypatch.setattr(checks, "_run", run)
    result = dict(streams=checks.probe_streams("x"), decode={"ok": True},
                  loudness=checks.loudness("x"))
    assert cli.assess_result(result)[0] == "INCOMPLETE"
