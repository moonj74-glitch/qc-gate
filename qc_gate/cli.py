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
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "local-tape-transcriber"))

import transcriber as t  # approved-path rules

from . import __version__
from .checks import DEFAULT_FFBIN, VIDEO_EXTS, check_video

DEFAULT_TRUE_PEAK_CEILING_DBFS = -1.0
# Jason's approved videos hold the last picture for 8 seconds after the song (measured 2027-01-01).
# shortcut: a song cut off by less than this still passes, use --master when that matters.
DEFAULT_QUIET_END_SECONDS = 10.0  # or a quarter of the video, whichever is shorter
DEFAULT_BLACK_SECONDS = 5.0
# Measured 2027-01-01. 13 pairs of a finished video and its own song: 0.98 to 1.0 as a whole, details 0.87 or more in the worst
# band, balance within 0.1 dB. 21 pairs with another song: at most 0.90 and 0.06. Made-up even songs with one fade: 1.0 and 0.31.
SAME_SONG, SAME_BAND, SAME_BALANCE_DB = 0.93, 0.5, 10.0  # balance: room for another mastering, not for another instrument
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


def seconds(text: str) -> float:
    """A limit in seconds. "nan" or "inf" would switch the check off without saying so."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}")
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError(f"the limit must be 0 seconds or more, not {text!r}")
    return value


def clock(at: float) -> str:
    return f"{int(at // 60)}:{at % 60:04.1f}"


def same_recording(song: dict) -> bool:
    return (song["alike"] >= SAME_SONG and song["worst_band"] >= SAME_BAND
            and song["balance_db"] <= SAME_BALANCE_DB and not song.get("spectral_conflict"))


def soundtrack(result: dict) -> str:
    """"none" (no audio in the file), "silent" (audio, every sample zero) or "sound"."""
    streams = result.get("streams") or {}
    if streams.get("ok") and streams.get("streams") and \
            not any(s.get("codec_type") == "audio" for s in streams["streams"]):
        return "none"
    return "silent" if (result.get("loudness") or {}).get("silent") else "sound"


def assess_result(result: dict, true_peak_ceiling_dbfs=DEFAULT_TRUE_PEAK_CEILING_DBFS, silent_ok: bool = False,
                  quiet_end: float | None = None, black_ok: float = DEFAULT_BLACK_SECONDS):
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
    elif decode.get("time_slips"):
        incomplete.append("frame_timing_slip")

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
    cover = result.get("coverage") or {}
    song = result.get("song")
    for warning in cover.get("warnings", []):
        if warning == "possible_audio_dropout" and song and song.get("rests_match") and same_recording(song):
            continue
        incomplete.append(warning)
    picture, last_sound = cover.get("picture_seconds"), cover.get("last_sound")
    if picture:
        start, end = cover["longest_black"]
        if cover["black_seconds"] >= 0.95 * picture:
            failures.append("picture_all_black")
        elif end - start > black_ok:
            incomplete.append("long_black_picture")
    if track == "sound" and not silent_ok:
        if loudness.get("main_silent"):  # another track has sound, but a player picks the silent one
            failures.append("main_soundtrack_silent")
        elif picture and last_sound is not None:
            if picture - last_sound > (min(DEFAULT_QUIET_END_SECONDS, picture / 4) if quiet_end is None else quiet_end):
                incomplete.append("sound_ends_early")
            elif last_sound - picture > 1.0:
                failures.append("picture_ends_early")
    if song and track == "sound":
        if not same_recording(song):
            incomplete.append("not_the_same_recording_as_the_master")
        elif song["missing"]:
            failures.append("part_of_the_song_is_missing")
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


def note_text(results: list[dict], true_peak_ceiling_dbfs=DEFAULT_TRUE_PEAK_CEILING_DBFS, silent_ok: bool = False,
              **limits) -> str:
    today = dt.date.today().isoformat()
    for r in results:
        if r.get("qc_status") is None:
            r["qc_status"], r["qc_reasons"] = assess_result(r, true_peak_ceiling_dbfs, silent_ok, **limits)
    status = overall_status(results)
    lines = [
        f"# NOTES - QC Gate - {today}",
        f"{today} QC Gate (Vibe Computer Code, qc-gate {__version__}): scanned {len(results)} video(s) in this folder.",
        f"Overall: **{status}**. True-peak ceiling: {true_peak_ceiling_dbfs} dBFS. Exit codes: PASS=0, FAIL=1, INCOMPLETE=2.",
        "Read-only check; no video was modified. PASS covers probe/decode/measurements/true peak, an all-black or long black picture, and sound that stops before the picture; integrated loudness still needs judgment against your target.",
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
        reason_text = f"; reasons: {', '.join(reasons)}" if reasons else ""
        if r.get("check_error"):
            reason_text += "; " + " ".join(r["check_error"].splitlines())
        cover, where = r.get("coverage") or {}, ""
        if track == "sound" and cover.get("picture_seconds") and cover.get("last_sound") is not None:
            where += f"; sound stops at {clock(cover['last_sound'])}, picture ends at {clock(cover['picture_seconds'])}"
        if "long_black_picture" in (reasons or ()):
            where += "; black from {} to {}".format(*map(clock, cover["longest_black"]))
        song = r.get("song")
        if song and track == "sound":
            where += f"; compared with {song['master']}: "
            if not same_recording(song):
                where += (f"not the same recording, or too different to judge (likeness {song['alike']:.2f}, "
                          f"worst band {song['worst_band']:.2f}, balance {song['balance_db']:.1f} dB apart)")
            elif song["missing"]:
                where += "missing from the song " + ", ".join(f"{clock(x)} to {clock(y)}" for x, y in song["missing"])
            else:
                where += (f"no part of it is missing, it starts at {clock(max(0.0, song['starts_at']))} "
                          "(matched by loudness, which does not prove it is the same recording)")
        lines.append(f"- **{qc_status}** {Path(r['file']).name} ({r.get('size_mb', 'n/a')} MB): "
                     f"integrated {lufs}, true peak {peak}, decode {dec}{reason_text}{where}")
    return "\n".join(lines) + "\n"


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
    s.add_argument("--quiet-end-seconds", type=seconds,
                   help=f"how long the picture may go on after the last sound (default {DEFAULT_QUIET_END_SECONDS}, "
                        "or a quarter of the video if that is shorter)")
    s.add_argument("--black-seconds", type=seconds, default=DEFAULT_BLACK_SECONDS,
                   help=f"how long one black stretch may be (default {DEFAULT_BLACK_SECONDS}); all black always FAILS")
    s.add_argument("--master", help="the finished song (WAV, MP3, M4A): FAIL when part of it is missing from a video")
    a = p.parse_args(argv)
    if a.master and a.silent_ok:
        p.error("--master and --silent-ok do not go together")
    if hasattr(sys.stdout, "reconfigure"):  # a letter this window cannot show must not stop a finished check
        sys.stdout.reconfigure(errors="backslashreplace")

    import re as _re
    try:
        pattern = _re.compile(a.match, _re.I) if a.match else None
    except (_re.error, OverflowError) as exc:
        raise ValueError(f"--match is not a pattern this program can read ({exc}): {a.match}. To find a word, write only the word.")
    folder = t.approved(a.folder, exists=True, folder=True)
    out = t.approved(a.out, exists=False) if a.out else None  # before the work, so a taken name is told at once
    master = t.approved(a.master, exists=True) if a.master else None
    videos = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS
                    and (pattern is None or pattern.search(p.name)))
    results = []
    for video in videos:
        try:
            result = check_video(video, **({"master": master} if master else {}))
        except Exception as exc:
            result = {"file": str(video), "size_mb": "n/a",
                      "check_error": f"{type(exc).__name__}: {exc}"}
        result["qc_status"], result["qc_reasons"] = assess_result(
            result, a.true_peak_ceiling_dbfs, a.silent_ok, a.quiet_end_seconds, a.black_seconds)
        results.append(result)
    status = overall_status(results)
    if not out:
        minute = dt.datetime.now().strftime('%Y-%m-%d-%H%M')
        names = [dt.date.today().isoformat(), minute] + [f"{minute}-{n}" for n in range(2, 1000)]
        out = next(q for q in (folder / f"NOTES - QC Gate - {n}.md" for n in names) if not q.exists())
        out = t.approved(str(out), exists=False)
    with out.open("x", encoding="utf-8") as f:  # "x": never over a file made meanwhile
        f.write(note_text(results, a.true_peak_ceiling_dbfs, a.silent_ok))
    if a.json:
        print(json.dumps({"folder": str(folder), "status": status,
                          "true_peak_ceiling_dbfs": a.true_peak_ceiling_dbfs,
                          "videos": results}, indent=2))
    else:
        print(f"{status}: checked {len(results)} video(s); wrote {out}")
    return EXIT_BY_STATUS[status]


if __name__ == "__main__":
    sys.exit(main())
