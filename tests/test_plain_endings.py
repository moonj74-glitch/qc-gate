"""A wrong name, folder or file must end in one plain sentence, never a traceback.
Vibe Computer Code found the walls of code by hand on Windows (VCC-SUITE-03, 2026-12-25).

Written by Claude (claude-opus-5-6)."""
from pathlib import Path

import pytest

from qc_gate import cli


def strict(p, exists=False, folder=False, **_):
    """The shared path rule, as it behaves on Jason's computer."""
    q = Path(p).resolve(strict=exists)
    if not exists and q.exists() and not folder:
        raise ValueError("Output already exists; use --resume only for an existing job.")
    return q


@pytest.fixture(autouse=True)
def rules(monkeypatch):
    monkeypatch.setattr(cli.t, "approved", strict)


def stopped(capsys, args):
    code = cli.run([str(a) for a in args])
    said = capsys.readouterr().err.strip()
    assert code == 2 and said.startswith("qc-gate stopped: ") and "\n" not in said and "Traceback" not in said, said
    return said


def test_a_missing_folder(tmp_path, capsys):
    assert "cannot find" in stopped(capsys, ["scan", "--folder", tmp_path / "none"])


def test_a_report_already_there_or_nowhere_to_go_stops_before_any_video_is_checked(tmp_path, capsys, monkeypatch):
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.setattr(cli, "check_video", lambda v: pytest.fail("the slow check ran first"))
    old = tmp_path / "old.md"
    old.write_text("keep me")
    assert "already exists" in stopped(capsys, ["scan", "--folder", tmp_path, "--out", old])
    assert old.read_text() == "keep me"
    assert "cannot find" in stopped(capsys, ["scan", "--folder", tmp_path, "--out", tmp_path / "none" / "n.md"])


def test_a_match_that_is_not_a_pattern(tmp_path, capsys):
    (tmp_path / "a.mp4").write_bytes(b"x")
    assert "not a pattern" in stopped(capsys, ["scan", "--folder", tmp_path, "--match", "("])
