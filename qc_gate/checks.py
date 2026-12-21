"""ffmpeg/ffprobe checks. All functions take an ffbin dir so tests can inject a fake."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

DEFAULT_FFBIN = Path(r"C:\Users\jason\scoop\apps\ffmpeg-shared\current\bin")
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}


def _run(cmd: list) -> subprocess.CompletedProcess:
    """Single execution seam — tests monkeypatch this instead of faking binaries."""
    return subprocess.run(cmd, capture_output=True, text=True, timeout=600)


def probe_streams(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    r = _run([str(Path(ffbin) / "ffprobe.exe"), "-v", "error", "-show_streams",
              "-show_format", "-of", "json", str(video)])
    if r.returncode != 0:
        return {"ok": False, "error": r.stderr.strip()[:300]}
    data = json.loads(r.stdout or "{}")
    streams = [{"codec_type": s.get("codec_type"), "codec": s.get("codec_name"),
                "resolution": f"{s.get('width')}x{s.get('height')}" if s.get("width") else None,
                "duration": s.get("duration")} for s in data.get("streams", [])]
    return {"ok": True, "streams": streams,
            "duration": float(data.get("format", {}).get("duration") or 0)}


_LUFS = re.compile(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS")
_TP = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS")


def loudness(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    """Integrated loudness (EBU R128) + true peak. Returns numbers, never verdicts."""
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-nostats", "-i", str(video),
              "-filter_complex", "ebur128=peak=true", "-f", "null", "-"])
    text = r.stderr
    m = _LUFS.findall(text)
    p = _TP.findall(text)
    import math as _math
    lu = float(m[-1]) if m else None
    tp = float(p[-1]) if p else None
    # A failed subprocess is never green just because it printed partial numbers.
    ok = r.returncode == 0 and lu is not None and tp is not None \
        and _math.isfinite(lu) and _math.isfinite(tp)
    # On any failure, do not present partial numbers as data.
    return {"ok": ok,
            "integrated_lufs": lu if ok else None,
            "true_peak_dbfs": tp if ok else None,
            "note": "numbers only — judge against your target (e.g. -14 LUFS for web)"}


def decode_errors(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    """Decode the whole file; count errors. -xerror makes ffmpeg stop at the first."""
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-loglevel", "error", "-xerror",
              "-nostdin", "-i", str(video), "-f", "null", "-"])
    errs = [l for l in r.stderr.splitlines() if l.strip()]
    return {"ok": r.returncode == 0, "errors": errs[:10], "error_count": len(errs)}


def check_video(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    return {"file": str(video), "size_mb": round(Path(video).stat().st_size / 2**20, 1),
            "streams": probe_streams(video, ffbin),
            "loudness": loudness(video, ffbin),
            "decode": decode_errors(video, ffbin)}
