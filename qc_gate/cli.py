"""QC Gate CLI.

    py -m qc_gate scan --folder C:\\...\\renders [--out NOTE.md] [--json]

Scans a folder for finished videos, runs ffprobe/ebur128/decode checks, and
writes one Notes-Rule QC note (new dated file; sources never modified).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "local-tape-transcriber"))

import transcriber as t  # approved-path rules

from . import __version__
from .checks import DEFAULT_FFBIN, VIDEO_EXTS, check_video


def _finite_float(text: str) -> float:
    import math
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}")
    if not math.isfinite(v):
        raise argparse.ArgumentTypeError(f"non-finite number rejected: {text!r}")
    return v


def verdict_for(r: dict, target_lufs, max_true_peak) -> str:
    """PASS/FAIL text only; numbers stay numbers. FAIL on decode errors, missing
    loudness, or true peak over the ceiling (default -1.0 dBTP)."""
    import math
    if not r.get("streams", {}).get("ok"):
        return "FAIL (probe)"
    if not r["decode"]["ok"]:
        return "FAIL (decode)"
    lu = r["loudness"]
    lufs_v = lu.get("integrated_lufs")
    tp = lu.get("true_peak_dbfs")
    if not lu.get("ok") or lufs_v is None or not math.isfinite(lufs_v) \
            or tp is None or not math.isfinite(tp):
        return "FAIL (no loudness)"
    if max_true_peak is not None and tp > max_true_peak:
        return f"FAIL (true peak {tp} dBTP > {max_true_peak} dBTP)"
    if target_lufs is not None and abs(lufs_v - target_lufs) > 0.5:
        return f"WARN (loudness {lufs_v} LUFS vs target {target_lufs})"
    return "PASS"


def note_text(results: list[dict], target_lufs=None, max_true_peak=-1.0) -> str:
    today = dt.date.today().isoformat()
    lines = [
        f"# NOTES - QC Gate - {today}",
        f"{today} QC Gate (Vibe, qc-gate {__version__}): scanned {len(results)} video(s) in this folder.",
        "Read-only check; no video was modified. Numbers only — judge against your target loudness.",
        "",
    ]
    for r in results:
        lu = r["loudness"]
        lufs = f"{lu['integrated_lufs']} LUFS" if lu.get("integrated_lufs") is not None else "n/a"
        tp = f"{lu['true_peak_dbfs']} dBTP" if lu.get("true_peak_dbfs") is not None else "n/a"
        dec = "clean" if r["decode"]["ok"] else f"{r['decode']['error_count']} decode error(s)"
        verdict = verdict_for(r, target_lufs, max_true_peak)
        lines.append(f"- {Path(r['file']).name} ({r['size_mb']} MB): integrated {lufs}, true peak {tp}, decode {dec} -> {verdict}")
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
    s.add_argument("--max-true-peak", type=_finite_float, default=-1.0, help="true-peak ceiling in dBTP (default -1.0)")
    s.add_argument("--target-lufs", type=_finite_float, default=None, help="optional loudness target in LUFS (warn only)")
    a = p.parse_args(argv)

    import re as _re
    folder = t.approved(a.folder, exists=True, folder=True)
    videos = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS
                    and (not a.match or _re.search(a.match, p.name, _re.I)))
    if not videos:
        print(f"No matching videos in {folder} (nothing checked).", file=sys.stderr)
    results = [check_video(v) for v in videos]
    if a.json:
        print(json.dumps({"folder": str(folder), "videos": results}, indent=2))
    if a.out:
        out = t.approved(a.out, exists=False)
    else:
        base = folder / f"NOTES - QC Gate - {dt.date.today().isoformat()}"
        out = base.with_suffix(".md") if not base.with_suffix(".md").exists() else \
            folder / f"NOTES - QC Gate - {dt.datetime.now().strftime('%Y-%m-%d-%H%M')}.md"
        out = t.approved(str(out), exists=False)
    out.write_text(note_text(results, target_lufs=a.target_lufs, max_true_peak=a.max_true_peak), encoding="utf-8")
    failed = [r for r in results if verdict_for(r, a.target_lufs, a.max_true_peak).startswith("FAIL")]
    if not a.json:
        print(f"Checked {len(results)} video(s); wrote {out}")
    if not results:
        return 2  # explicit: no matches is not a pass
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
