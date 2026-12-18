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


def note_text(results: list[dict]) -> str:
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
        dec = "clean" if r["decode"]["ok"] else f"{r['decode']['error_count']} decode error(s)"
        lines.append(f"- {Path(r['file']).name} ({r['size_mb']} MB): integrated {lufs}, decode {dec}")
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
    a = p.parse_args(argv)

    import re as _re
    folder = t.approved(a.folder, exists=True, folder=True)
    videos = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS
                    and (not a.match or _re.search(a.match, p.name, _re.I)))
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
    out.write_text(note_text(results), encoding="utf-8")
    if not a.json:
        print(f"Checked {len(results)} video(s); wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
