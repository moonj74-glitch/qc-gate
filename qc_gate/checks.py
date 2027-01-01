"""ffmpeg/ffprobe checks. All functions take an ffbin dir so tests can inject a fake."""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

DEFAULT_FFBIN = Path(r"C:\Users\jason\scoop\apps\ffmpeg-shared\current\bin")
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}


def _run(cmd: list) -> subprocess.CompletedProcess:
    """Single execution seam — tests monkeypatch this instead of faking binaries.
    FFmpeg prints the video's own title, so a character Windows can't read (a curly quote) must not stop the check."""
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=600,
                          stdin=subprocess.DEVNULL)  # a key pressed in the window must not end a measurement early


def _seconds(value):
    """ffprobe writes "N/A" when a file does not say how long it is. That is not a fault in the check."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def probe_streams(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    r = _run([str(Path(ffbin) / "ffprobe.exe"), "-v", "error", "-show_streams",
              "-show_format", "-of", "json", str(video)])
    if r.returncode != 0:
        return {"ok": False, "error": r.stderr.strip()[:300]}
    data = json.loads(r.stdout or "{}")
    streams = [{"codec_type": s.get("codec_type"), "codec": s.get("codec_name"),
                "resolution": f"{s.get('width')}x{s.get('height')}" if s.get("width") else None,
                "duration": s.get("duration"),
                "default": bool((s.get("disposition") or {}).get("default")),
                "cover": bool((s.get("disposition") or {}).get("attached_pic"))} for s in data.get("streams", [])]
    if not streams:
        return {"ok": False, "error": "No streams reported by ffprobe"}
    return {"ok": True, "streams": streams,
            "duration": _seconds(data.get("format", {}).get("duration"))}


_LUFS = re.compile(r"I:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*LUFS")
_TP = re.compile(r"Peak:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*dBFS")  # "-inf" is digital silence


def loudness(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    """Integrated loudness (EBU R128) + true peak of every sound track. Returns numbers, never verdicts.

    FFmpeg alone would measure only the first track. The file counts as silent only when all are silent,
    and the loudest numbers are the file's numbers. A track that cannot be measured is never silent, and keeps `ok` false."""
    try:
        seen = probe_streams(video, ffbin)
    except Exception:  # the stream check reports it; what can be measured still is
        seen = {}
    count = sum(s["codec_type"] == "audio" for s in seen.get("streams", []))
    if count < 2:
        one = _loudness_of(video, ffbin, "ebur128=peak=true")
        if not seen.get("ok"):  # how many tracks there are is not known, so this one is not the whole answer
            one.update(ok=False, silent=False)
        return {**one, "tracks": count}
    tracks = [_loudness_of(video, ffbin, f"[0:a:{n}]ebur128=peak=true") for n in range(count)]
    sounding = [one for one in tracks if not (one["silent"] and one["ok"])]
    main = tracks[main_track(seen["streams"])]
    if not sounding:
        return {**tracks[0], "ok": all(one["ok"] for one in tracks), "tracks": count}

    def loudest(key):
        return max((one[key] for one in sounding if one[key] is not None), default=None)
    broken = next((one for one in tracks if one["returncode"] != 0), None)
    return {**(broken or tracks[0]), "ok": all(one["ok"] for one in tracks), "silent": False, "tracks": count,
            "main_silent": main["silent"] and main["ok"],
            "integrated_lufs": loudest("integrated_lufs"), "true_peak_dbfs": loudest("true_peak_dbfs")}


def main_track(streams: list) -> int:
    """Which sound track a player picks by itself: the first one marked default, else the first."""
    sound = [s for s in streams if s["codec_type"] == "audio"]
    return next((n for n, s in enumerate(sound) if s.get("default")), 0)


_BLACK = re.compile(r"black_start:\s*(-?[\d.]+)\s+black_end:\s*(-?[\d.]+)")
_SILENCE = re.compile(r"silence_(start|end):\s*(-?[\d.]+)")
_LENGTH = re.compile(r"^out_time_us=(\d+)", re.M)


def _watch(video: Path, ffbin, graph: str):
    """Play one track through a detector. Returns (real length in seconds, what the detector printed).
    The length is counted while decoding, because the one written in the file can be wrong or missing."""
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-nostats", "-nostdin", "-progress", "pipe:1",
              "-i", str(video), "-filter_complex", graph + "[out]", "-map", "[out]", "-f", "null", "-"])  # only this track
    seen = _LENGTH.findall(r.stdout)
    if r.returncode != 0 or not seen:
        raise RuntimeError(f"could not be measured: {r.stderr.strip()[-200:]}")
    return int(seen[-1]) / 1e6, r.stderr


def coverage(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    """Where the picture is black, and where the sound a player picks really stops. Numbers, never verdicts."""
    streams = probe_streams(video, ffbin).get("streams", [])
    result = {}
    pictures = [s for s in streams if s["codec_type"] == "video"]
    shown = next((n for n, s in enumerate(pictures) if not s["cover"]), None)
    if shown is not None:
        # pic_th: words on black cover under 2 percent of the screen, and they are a picture; a stray pixel of grain is not
        length, text = _watch(video, ffbin, f"[0:v:{shown}]scale=320:-2,blackdetect=d=0.5:pix_th=0.10:pic_th=0.9999")
        black = [(float(a), float(b)) for a, b in _BLACK.findall(text)]
        start, end = max(black, key=lambda x: x[1] - x[0], default=(0.0, 0.0))
        result.update(picture_seconds=length, black_seconds=round(sum(b - a for a, b in black), 2),
                      longest_black=[start, end])
    if any(s["codec_type"] == "audio" for s in streams):
        length, text = _watch(video, ffbin, f"[0:a:{main_track(streams)}]silencedetect=n=-60dB:d=0.5")
        marks = _SILENCE.findall(text)
        last = length
        for n, (kind, at) in enumerate(marks):  # FFmpeg may or may not print an end for a silence that reaches the end
            if kind == "start" and (n + 1 == len(marks) or float(marks[n + 1][1]) >= length - 0.1):
                last = max(0.0, float(at))
                break
        result.update(sound_seconds=length, last_sound=round(last, 2))
    return result


def _loudness_of(video: Path, ffbin, graph: str) -> dict:
    try:
        r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-nostats", "-nostdin", "-i", str(video),
                  "-filter_complex", graph, "-f", "null", "-"])
    except subprocess.TimeoutExpired as exc:  # the other tracks still count
        r = subprocess.CompletedProcess(exc.cmd, -1, "", f"stopped after {exc.timeout} seconds")
    text = r.stderr
    m = _LUFS.findall(text)
    p = _TP.findall(text)
    ok = r.returncode == 0 and bool(m) and bool(p)
    silent = ok and p[-1] == "-inf"  # measured: every sample is zero
    lufs = float(m[-1]) if m and "inf" not in m[-1] else None
    if ok and not silent and (lufs is None or "inf" in p[-1]):
        ok = False
    return {"ok": ok,
            "returncode": r.returncode,
            "silent": silent,
            "integrated_lufs": lufs,
            "true_peak_dbfs": float(p[-1]) if p and "inf" not in p[-1] else None,
            "error": r.stderr.strip()[:300] if r.returncode != 0 else None,
            "note": "numbers only — judge integrated loudness against your target (e.g. -14 LUFS for web)"}


def decode_errors(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    """Decode the whole file; count errors. -xerror stops ffmpeg on some errors, but
    ffmpeg still exits 0 after concealing corrupt frames ("error while decoding MB",
    "corrupt decoded frame"), so any error-level line also fails the decode."""
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-loglevel", "error", "-xerror",
              "-nostdin", "-i", str(video), "-map", "0:v?", "-map", "0:a?", "-f", "null", "-"])
    errs = [l for l in r.stderr.splitlines() if l.strip()]
    return {"ok": r.returncode == 0 and not errs, "returncode": r.returncode,
            "errors": errs[:10], "error_count": len(errs)}


def check_video(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    result = {"file": str(video), "size_mb": round(Path(video).stat().st_size / 2**20, 1)}
    for name, check in (("streams", probe_streams), ("loudness", loudness), ("decode", decode_errors),
                        ("coverage", coverage)):
        try:
            result[name] = check(video, ffbin)
        except Exception as exc:  # one check that times out does not throw away the others
            result["check_error"] = "; ".join(filter(None, [result.get("check_error"), f"{name}: {type(exc).__name__}: {exc}"]))
    return result
