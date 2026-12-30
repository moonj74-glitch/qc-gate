import pytest
from pathlib import Path
from qc_gate import cli


def test_no_pass_before_note_saved(tmp_path, monkeypatch, capsys):
    (tmp_path / "x.mp4").touch()
    monkeypatch.setattr(cli.t, "approved", lambda p, **kw: Path(p))
    monkeypatch.setattr(cli, "check_video", lambda p: dict(file=str(p),
        streams={"ok": True, "streams": [{"codec_type": "video"}]}, decode={"ok": True}))
    with pytest.raises(OSError):
        cli.main(["scan", "--folder", str(tmp_path), "--silent-ok", "--json",
                  "--out", str(tmp_path / "missing" / "note.md")])
    assert "PASS" not in capsys.readouterr().out
