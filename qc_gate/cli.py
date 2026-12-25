"""QC Gate CLI.

    py -m qc_gate scan --folder C:\\...\\renders [--out NOTE.md] [--json]

Scans a folder for finished videos, runs ffprobe/ebur128/decode checks, and
writes one Notes-Rule QC note (new dated file; sources never modified).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "local-tape-transcriber"))

import transcriber as t  # approved-path rules

from . import __version__
from .checks import DEFAULT_FFBIN, VIDEO_EXTS, check_video

DEFAULT_TRUE_PEAK_CEILING_DBFS = -1.0
EXIT_BY_STATUS = {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2}


def finite_dbfs(text: str) -> float:
    """A ceiling must be a real number. "nan" or "inf" would make every true peak pass."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}")
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(f"the ceiling must be a finite number, not {text!r}")
    return value


def soundtrack(result: dict) -> str:
    """"none" (no audio in the file), "silent" (audio, every sample zero) or "sound"."""
    streams = result.get("streams") or {}
    if streams.get("ok") and streams.get("streams") and \
            not any(s.get("codec_type") == "audio" for s in streams["streams"]):
        return "none"
    return "silent" if (result.get("loudness") or {}).get("silent") else "sound"


def assess_result(result: dict, true_peak_ceiling_dbfs=DEFAULT_TRUE_PEAK_CEILING_DBFS, silent_ok: bool = False):
    """Return (status, reasons) without hiding failed or missing checks.

    A video with no sound is never a quiet PASS: it is INCOMPLETE and says why, unless
    the person running the check said silence is meant (silent_ok)."""
    if not isinstance(true_peak_ceiling_dbfs, (int, float)) or not math.isfinite(true_peak_ceiling_dbfs):
        raise ValueError(f"true-peak ceiling must be a finite number, not {true_peak_ceiling_dbfs!r}")
    failures = []
    incomplete = []
    streams = result.get("streams")
    if streams is None:
        incomplete.append("probe_missing")
    elif not streams.get("ok", False):
        failures.append("probe_failed")
    elif streams.get("streams") and not any(  # a cover picture is not a video
            s.get("codec_type") == "video" and not s.get("cover") for s in streams["streams"]):
        failures.append("no_picture")

    decode = result.get("decode")
    if decode is None:
        incomplete.append("decode_missing")
    elif not decode.get("ok", False):
        failures.append("decode_failed")

    loudness = result.get("loudness") or {}
    integrated = loudness.get("integrated_lufs")
    true_peak = loudness.get("true_peak_dbfs")
    track = soundtrack(result)
    if track != "sound":  # there is nothing to measure
        if not silent_ok:
            incomplete.append("no_soundtrack" if track == "none" else "soundtrack_silent")
    else:
        if integrated is None:
            incomplete.append("integrated_loudness_missing")
        if true_peak is None:
            incomplete.append("true_peak_missing")
        elif silent_ok:
            failures.append("sound_where_silence_was_expected")
        elif true_peak > true_peak_ceiling_dbfs:
            failures.append("true_peak_over_ceiling")
    if loudness.get("ok") is False and integrated is not None and true_peak is not None:
        incomplete.append("loudness_measurement_incomplete")
    if result.get("check_error"):
        incomplete.append("check_error")

    if failures:
        return "FAIL", failures + incomplete
    if incomplete:
        return "INCOMPLETE", incomplete
    return "PASS", []


def overall_status(results: list[dict]) -> str:
    statuses = [r.get("qc_status") for r in results]
    if "FAIL" in statuses:
        return "FAIL"
    if not statuses or "INCOMPLETE" in statuses or any(s != "PASS" for s in statuses):
        return "INCOMPLETE"
    return "PASS"


def note_text(results: list[dict], true_peak_ceiling_dbfs=DEFAULT_TRUE_PEAK_CEILING_DBFS, silent_ok: bool = False) -> str:
    today = dt.date.today().isoformat()
    for r in results:
        if r.get("qc_status") is None:
            r["qc_status"], r["qc_reasons"] = assess_result(r, true_peak_ceiling_dbfs, silent_ok)
    status = overall_status(results)
    lines = [
        f"# NOTES - QC Gate - {today}",
        f"{today} QC Gate (Vibe Computer Code, qc-gate {__version__}): scanned {len(results)} video(s) in this folder.",
        f"Overall: **{status}**. True-peak ceiling: {true_peak_ceiling_dbfs} dBFS. Exit codes: PASS=0, FAIL=1, INCOMPLETE=2.",
        "Read-only check; no video was modified. PASS covers probe/decode/measurements/true peak only; integrated loudness still needs judgment against your target.",
        "",
    ]
    for r in results:
        lu = r.get("loudness") or {}
        lufs = f"{lu['integrated_lufs']} LUFS" if lu.get("integrated_lufs") is not None else "n/a"
        peak = f"{lu['true_peak_dbfs']} dBFS" if lu.get("true_peak_dbfs") is not None else "n/a"
        track = soundtrack(r)
        if track != "sound":
            lufs = peak = "no soundtrack" if track == "none" else "silent"
        decode = r.get("decode") or {}
        if decode.get("ok"):
            dec = "clean"
        elif decode:
            dec = f"FAILED ({decode.get('error_count', 0)} error line(s))"
        else:
            dec = "n/a"
        qc_status = r.get("qc_status")
        reasons = r.get("qc_reasons")
        if qc_status is None:
            qc_status, reasons = assess_result(r, true_peak_ceiling_dbfs, silent_ok)
        reason_text = f"; reasons: {', '.join(reasons)}" if reasons else ""
        lines.append(f"- **{qc_status}** {Path(r['file']).name} ({r.get('size_mb', 'n/a')} MB): "
                     f"integrated {lufs}, true peak {peak}, decode {dec}{reason_text}")
    return "\n".join(lines) + "\n"


def new_file(name) -> Path:
    """A place for the report, settled before the work starts so a wrong name costs nothing."""
    out = t.approved(name, exists=False)
    if out.exists():
        raise FileExistsError(17, "already there", str(out))
    if not out.parent.is_dir():
        raise FileNotFoundError(2, "no such folder", str(out.parent))
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="qc-gate", description=__doc__)
    p.add_argument("--version", action="version", version=f"qc-gate {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--folder", required=True)
    s.add_argument("--match", help="only check videos whose name matches this regex (e.g. 'Final')")
    s.add_argument("--out", help="write the QC note here (default: new NOTES - QC Gate file in the folder)")
    s.add_argument("--json", action="store_true", help="print results as JSON")
    s.add_argument("--true-peak-ceiling-dbfs", type=finite_dbfs,
                   default=DEFAULT_TRUE_PEAK_CEILING_DBFS,
                   help=f"FAIL above this true peak (default {DEFAULT_TRUE_PEAK_CEILING_DBFS} dBFS)")
    s.add_argument("--silent-ok", action="store_true",
                   help="these videos are meant to have no sound: silence passes, and any sound FAILS")
    a = p.parse_args(argv)

    folder = t.approved(a.folder, exists=True, folder=True)
    out = new_file(a.out) if a.out else None
    videos = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS
                    and (not a.match or re.search(a.match, p.name, re.I)))
    results = []
    for video in videos:
        try:
            result = check_video(video)
        except Exception as exc:
            result = {"file": str(video), "size_mb": "n/a",
                      "check_error": f"{type(exc).__name__}: {exc}"}
        result["qc_status"], result["qc_reasons"] = assess_result(
            result, a.true_peak_ceiling_dbfs, a.silent_ok)
        results.append(result)
    status = overall_status(results)
    if a.json:
        print(json.dumps({"folder": str(folder), "status": status,
                          "true_peak_ceiling_dbfs": a.true_peak_ceiling_dbfs,
                          "videos": results}, indent=2))
    if out is None:
        base = folder / f"NOTES - QC Gate - {dt.date.today().isoformat()}"
        out = base.with_suffix(".md") if not base.with_suffix(".md").exists() else \
            folder / f"NOTES - QC Gate - {dt.datetime.now().strftime('%Y-%m-%d-%H%M')}.md"
        out = t.approved(str(out), exists=False)
    out.write_text(note_text(results, a.true_peak_ceiling_dbfs, a.silent_ok), encoding="utf-8")
    if not a.json:
        print(f"{status}: checked {len(results)} video(s); wrote {out}")
    return EXIT_BY_STATUS[status]


def why(exc) -> str:
    """The reason a run could not go on, in one plain line."""
    if isinstance(exc, FileNotFoundError):
        return f"cannot find {exc.filename or exc}. Check the name and that its folder exists."
    if isinstance(exc, FileExistsError):
        return f"{exc.filename or exc} is already there. Nothing was written over it; choose a new name."
    if isinstance(exc, PermissionError):
        return f"Windows will not let this program open {exc.filename or exc}. It may be open in another program."
    if isinstance(exc, re.error):
        return f"--match is not a pattern this program can read: {exc}"
    if isinstance(exc, UnicodeDecodeError):
        return "a file it was given is not plain text (UTF-8)."
    if isinstance(exc, json.JSONDecodeError):
        return f"a file it was given is empty or is not a finished list (JSON): {exc}"
    return str(exc) or type(exc).__name__


def run(argv=None) -> int:
    """What people start: a wrong folder, name or file ends in one plain sentence, not a wall of code."""
    try:
        return main(argv)
    except (ValueError, OSError, re.error) as exc:
        print(f"qc-gate stopped: {why(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run())
