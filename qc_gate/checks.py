"""ffmpeg/ffprobe checks. All functions take an ffbin dir so tests can inject a fake."""
from __future__ import annotations

import json
import math
import re
import subprocess
from fractions import Fraction
from itertools import accumulate
from operator import mul
from pathlib import Path
from statistics import StatisticsError, correlation, median

DEFAULT_FFBIN = Path(r"C:\Users\jason\scoop\apps\ffmpeg-shared\current\bin")
STILL_END = 20.0  # seconds; the longest still ending in 28 finished videos was 8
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
                "duration": s.get("duration"), "start": _seconds(s.get("start_time")),
                "default": bool((s.get("disposition") or {}).get("default")),
                "cover": bool((s.get("disposition") or {}).get("attached_pic"))} for s in data.get("streams", [])]
    if not streams:
        return {"ok": False, "error": "No streams reported by ffprobe"}
    for stream, raw in zip(streams, data["streams"]):
        if stream["codec_type"] == "video":
            stream["rotation"] = next((d["rotation"] for d in raw.get("side_data_list", [])
                                       if "rotation" in d), 0)
            stream["fps"] = raw.get("avg_frame_rate")
            stream["nominal"] = raw.get("r_frame_rate")
            stream["progressive"] = raw.get("field_order") == "progressive"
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


def _rate_conflict(video, ffbin, index, stream):
    """Compare progressive constant-rate timestamps with the H.264 sequence header."""
    rate = stream.get("fps")
    if (stream.get("codec") != "h264" or not stream.get("progressive")
            or not rate or rate == "0/0" or rate != stream.get("nominal")):
        return False
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-nostdin", "-i", str(video),
              "-map", f"0:v:{index}", "-c:v", "copy", "-frames:v", "1",
              "-bsf:v", "trace_headers", "-f", "null", "-"])
    if r.returncode:
        raise RuntimeError("could not inspect H.264 timing")
    fields = dict(re.findall(r"\b(time_scale|num_units_in_tick)\s+[01]+ = (\d+)", r.stderr))
    if not all(int(fields.get(k, 0)) for k in ("time_scale", "num_units_in_tick")):
        return False
    fps = int(fields["time_scale"]) / (2 * int(fields["num_units_in_tick"]))
    return not math.isclose(fps, float(Fraction(rate)), rel_tol=0.01)


def _channel_warnings(text):
    """Look for a dead stereo side, repeated flat peaks or an exceptional sample jump."""
    warnings = set()
    # Keep the click measurement continuous, but don't let a louder intro hide later flat peaks.
    for channel in re.split(r"\] Channel: \d+", text)[1:]:
        stats = dict(re.findall(r"\] ([A-Za-z ]+): (-inf|[-.\d]+)", channel))
        if float(stats.get("Max difference", 0)) > max(0.25, 50 * float(stats.get("RMS difference", 0))):
            warnings.add("possible_click")
    windows = re.split(r"\] frame:\s*\d+\s+pts:", text)[1:]
    if not windows:
        raise RuntimeError("no channel measurements")
    dead, phases = 0, []
    for window in windows:
        channels = {}
        for n, key, value in re.findall(r"lavfi\.astats\.(\d+)\.(\w+)=(\S+)", window):
            channels.setdefault(n, {})[key] = value
        if not channels:
            raise RuntimeError("missing channel measurements")
        peaks = [c["Peak_level"] for c in channels.values()]
        dead = dead + 1 if len(peaks) == 2 and peaks.count("-inf") == 1 else 0
        if dead >= 3 or dead == len(windows):
            warnings.add("silent_stereo_channel")
        phase = re.search(r"lavfi\.aphasemeter\.phase=(\S+)", window)
        if phase and len(peaks) == 2 and max(map(float, peaks)) > -60:
            phases.append(float(phase[1]))
        for c in channels.values():
            if float(c["Flat_factor"]) > 15 and float(c["Peak_count"]) > 100:
                warnings.add("possible_clipping")
    if phases and median(phases) < -0.5:  # left and right are opposites; a phone with one speaker plays almost nothing
        warnings.add("sound_cancels_in_mono")
    return sorted(warnings)


def _pulse_offsets(cuts, marks):
    """Only judge repeated strong flash/beep edges, not general lip sync."""
    # The last edge may fall too near the end for silencedetect's half-second window.
    if min(len(cuts), len(marks)) < 6 or abs(len(cuts) - len(marks)) > 1:
        return []
    return [float(t) - cut for cut, (_, t) in zip(cuts, marks)]


def coverage(video: Path, ffbin=DEFAULT_FFBIN) -> dict:
    """Where the picture is black, and where the sound a player picks really stops. Numbers, never verdicts."""
    probe = probe_streams(video, ffbin)
    if not probe["ok"]:
        raise RuntimeError(probe["error"])
    streams = probe["streams"]
    warnings, cuts, freezes = [], [], []
    result = {"warnings": warnings}
    pictures = [s for s in streams if s["codec_type"] == "video"]
    shown = next((n for n, s in enumerate(pictures) if not s["cover"] and s["default"]), None)
    if shown is None:
        shown = next((n for n, s in enumerate(pictures) if not s["cover"]), None)
    if shown is not None:
        # Black means dark, and no strong color either: deep blue words have almost no brightness of their own.
        # Color needs 20 steps more than brightness, because grain shows up in color first.
        # pic_th: words on black cover under 2 percent of the screen, and they are a picture; a speck in a corner is not
        length, text = _watch(video, ffbin, f"[0:v:{shown}]scale=320:-2,split[m][k];[k]format=gbrp,split[k][c];[k]format=gray[k];[c]extractplanes=g+b+r[g][b][r];"
                              "[g][b]blend=all_mode=lighten[gb];[gb][r]blend=all_mode=lighten,lut=c0='max(val-20,0)'[c];[k][c]blend=all_mode=lighten,"
                              "blackdetect=d=0.5:pix_th=0.10:pic_th=0.9996,nullsink;"
                              "[m]freezedetect=n=-60dB:d=3,scdet=t=40")
        cuts = [float(x) for x in re.findall(r"lavfi\.scd\.time: ([\d.]+)", text)]
        still = re.findall(r"freeze_(start|end): ([\d.]+)", text)
        # Stills and credits are held on purpose. Only a picture that never moves again can have stopped.
        freezes = [float(still[-1][1])] if still and still[-1][0] == "start" else []
        if pictures[shown].get("rotation", 0) % 180:
            warnings.append("verify_display_rotation")
        if _rate_conflict(video, ffbin, shown, pictures[shown]):
            warnings.append("frame_rate_conflict")
        black = [(float(a), float(b)) for a, b in _BLACK.findall(text)]
        start, end = max(black, key=lambda x: x[1] - x[0], default=(0.0, 0.0))
        result.update(picture_seconds=length, black_seconds=round(sum(b - a for a, b in black), 2),
                      longest_black=[start, end])
    sounds = [s for s in streams if s["codec_type"] == "audio"]
    if sounds:
        begins = sounds[main_track(streams)].get("start")
        if shown is not None and begins is not None and (pictures[shown].get("start") or 0) - begins > 1:
            warnings.append("picture_starts_late")
        if shown is not None and begins is not None and begins - (pictures[shown].get("start") or 0) > 1:
            warnings.append("sound_starts_late")
        # A player is silent where packets are missing, so the measurement is too.
        source = f"[0:a:{main_track(streams)}]aresample=async=1:first_pts=0,"
        length, text = _watch(video, ffbin, source + "aformat=sample_fmts=flt,silencedetect=n=-60dB:d=0.5,"
                              "astats=measure_perchannel=Max_difference+RMS_difference:measure_overall=none,"
                              "asetnsamples=n=24000:p=0,astats=metadata=1:reset=1:measure_overall=none:"
                              "measure_perchannel=Peak_level+Flat_factor+Peak_count,aphasemeter=video=0,ametadata=print")
        warnings.extend(_channel_warnings(text))
        marks = _SILENCE.findall(text)
        last = length
        for n, (kind, at) in enumerate(marks):  # FFmpeg may or may not print an end for a silence that reaches the end
            if kind == "start" and (n + 1 == len(marks) or float(marks[n + 1][1]) >= length - 0.1):
                last = max(0.0, float(at))
                break
        result.update(sound_seconds=length, last_sound=round(last, 2))
        offsets = _pulse_offsets(cuts, marks)
        if offsets:
            steps = [b - a for a, b in zip(offsets, offsets[1:])]
            if max(map(abs, offsets)) > 0.25 and (min(steps) >= -0.02 or max(steps) <= 0.02):
                warnings.append("possible_av_drift")
        elif marks:
            # A hard mute goes from audible to digital silence in a sample or two.
            def gaps(edges):
                return [(float(a), float(b)) for (_, a), (_, b) in zip(edges[::2], edges[1::2])
                        if 0.1 < float(a) < float(b) < length - 0.1]
            pauses = gaps(marks)
            if pauses:
                _, quiet = _watch(video, ffbin, source + "aformat=sample_fmts=flt,silencedetect=n=-100dB:d=0.5")
                digital = gaps(_SILENCE.findall(quiet))
                result["mutes"] = [(a, b) for a, b in pauses if any(
                    abs(a - x) < 0.0001 and abs(b - y) < 0.0001 for x, y in digital)]
            if result.get("mutes"):
                warnings.append("possible_audio_dropout")
    # A static title card is not a moving picture that stopped. Exclude black and silent tails,
    # and a last picture held while the song ends: up to STILL_END seconds, or half of a short clip.
    end = result.get("last_sound", result.get("picture_seconds", 0))
    if any(0.1 < t < end - min(STILL_END, end / 2)
           and not any(a - 0.1 <= t <= b for a, b in black) for t in freezes):
        warnings.append("possible_frozen_picture")
    return result


STEP = 0.1  # seconds between two loudness readings
FLOOR = -60.0
_LEVEL = re.compile(r"RMS_level=(\S+)")
BANDS = ("lowpass=f=200,lowpass=f=200,", "highpass=f=300,highpass=f=300,lowpass=f=1200,lowpass=f=1200,",
         "highpass=f=2000,highpass=f=2000,")  # bass, middle, high


def _levels(path: Path, track: int, ffbin, band: str = "", floor: float = FLOOR) -> list:
    """How loud one sound track (or one band of it) is, ten times a second, in dB. Very quiet counts as the floor."""
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-hide_banner", "-nostats", "-nostdin", "-v", "error", "-i", str(path),
              "-filter_complex", f"[0:a:{track}]{band}aresample=16000,aformat=channel_layouts=mono,asetnsamples=n=1600,"
              "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
              "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-[out]", "-map", "[out]", "-f", "null", "-"])
    levels = [max(floor, _seconds(x) or floor) for x in _LEVEL.findall(r.stdout)]
    if r.returncode != 0 or not levels:
        raise RuntimeError(f"{Path(path).name} could not be measured: {r.stderr.strip()[-200:]}")
    return levels


def _details(levels: list, near: int = 10) -> list:
    """Each loudness minus the average from one second before to one second after: the notes and beats, without the
    verses and fades that different songs can share."""
    total, last = list(accumulate(levels, initial=0.0)), len(levels)
    edges = ((max(0, n - near), min(last, n + near + 1)) for n in range(last))
    return [v - (total[hi] - total[lo]) / (hi - lo) for v, (lo, hi) in zip(levels, edges)]


def _line_up(song: list, heard: list) -> tuple:
    """How alike the two are at their best, and at which step of the video the song starts there."""
    sums = [list(accumulate(v, initial=0.0)) for v in (song, [x * x for x in song], heard, [x * x for x in heard])]

    def alike(shift):  # correlation over the shared part only, so silence or credits around the song do not count
        lo, hi = max(0, -shift), min(len(song), len(heard) - shift)
        n = hi - lo
        x, xx, y, yy = (v[hi + d] - v[lo + d] for v, d in zip(sums, (0, 0, shift, shift)))
        spread = (xx - x * x / n) * (yy - y * y / n)
        return (sum(map(mul, song[lo:hi], heard[lo + shift:hi + shift])) - x * y / n) / math.sqrt(spread) if spread > 1e-6 else 0.0
    half = max(1, min(len(song), len(heard)) // 2)  # a short stretch can look like anything
    return max((alike(n), n) for n in range(half - len(song), len(heard) - half + 1))


def _centroids(path, track, ffbin, trim=""):
    """Brightness in Hz every 100 ms, independent of the volume envelope."""
    r = _run([str(Path(ffbin) / "ffmpeg.exe"), "-nostdin", "-v", "error", "-i", str(path),
              "-map", f"0:a:{track}", "-af", trim + "aresample=16000,aformat=channel_layouts=mono,"
              "aspectralstats=win_size=1600:overlap=0:measure=centroid,"
              "ametadata=print:key=lavfi.aspectralstats.1.centroid:file=-", "-f", "null", "-"])
    values = [_seconds(v) for v in re.findall(r"\.centroid=(\S+)", r.stdout)]
    if r.returncode or not values:
        raise RuntimeError("could not measure spectral shape")
    return values


def compare_master(video: Path, master: Path, ffbin=DEFAULT_FFBIN, mutes=()) -> dict:
    """Is the whole master song in the video? Lines the two up by how loud they are over time.
    Returns where the song starts in the video, how alike they are (1.0 is the same) as a whole and in the details
    of the band that fits worst, how far the balance of bass, middle and high differs in dB, and which parts are missing."""
    song = _levels(master, 0, ffbin)
    track = main_track(probe_streams(video, ffbin).get("streams", []))
    tries = []
    for later in ("", f"atrim=start={STEP / 2},"):  # the song can start between two steps of the video
        heard = _levels(video, track, ffbin, later)
        tries.append((*_line_up(song, heard), later, heard))
    _, shift, later, heard = max(tries)
    lo, hi = max(0, -shift), min(len(song), len(heard) - shift)
    x, y = song[lo:hi], heard[lo + shift:hi + shift]
    louder = sorted(w - v for v, w in zip(x, y))[len(x) // 2]  # the video may be mixed louder or softer
    audible = max(song) - 40  # the last of a fade is not missed
    gone = [v > audible and (not lo <= n < hi or heard[n + shift] < v + louder - 20) for n, v in enumerate(song)]

    def shape(a, b):  # without the missing parts, or a hole would look like another song
        kept = [(a[n], b[n + shift]) for n in range(lo, hi) if not gone[n] and n < len(a) and n + shift < len(b)]
        try:
            return correlation(*zip(*kept)), sorted(y - x for x, y in kept)[len(kept) // 2]
        except (TypeError, StatisticsError):  # nothing left, or one steady level: there is no shape to compare
            return 0.0, None
    same, _ = shape(song, heard)
    bands = []  # two different songs can have one shape, and even one fade; not every beat in bass, middle and high
    for band in BANDS:
        a, b = (_levels(path, n, ffbin, band, -80.0) for path, n, band in
                ((master, 0, band), (video, track, later + band)))
        if max(a) > -70 or max(b) > -70:  # a band that is empty in both says nothing
            bands.append((shape(_details(a), _details(b))[0], shape(a, b)[1]))
    gains = [g for _, g in bands if g is not None]
    ref, mix = _centroids(master, 0, ffbin), _centroids(video, track, ffbin, later)
    pairs = [(ref[i], mix[i + shift]) for i in range(lo, hi) if not gone[i] and song[i] > audible
             and i < len(ref) and i + shift < len(mix) and ref[i] and mix[i + shift]]
    # Reject opposing spectral motion even if the amplitude accents match perfectly.
    spectral_conflict = False
    if len(pairs) >= 10 and median(abs(math.log2(b / a)) for a, b in pairs) > 0.05:
        try:
            spectral_conflict = correlation(*zip(*pairs)) < -0.5
        except StatisticsError:
            pass  # A constant note supplies no motion to compare.
    # Join missing notes across short rests only when the master itself is quiet there.
    missing_steps = [i for i, g in enumerate(gone) if g]
    for left, right in zip(missing_steps, missing_steps[1:]):
        if 1 < right - left <= 5 and max(song[left + 1:right]) <= audible:
            gone[left + 1:right] = [True] * (right - left - 1)
    # A song of short notes and long rests: half a second of notes missing in a row, with none heard between, is one hole.
    row = []
    for n, v in enumerate(song + [0.0]):
        if n < len(song) and gone[n]:
            row.append(n)
        elif v > audible:
            if len(row) >= 5:
                gone[row[0]:row[-1] + 1] = [True] * (row[-1] + 1 - row[0])
            row = []
    missing, start = [], None
    for n, g in enumerate(gone + [False]):
        if g and start is None:
            start = n
        elif not g and start is not None:
            if n - start >= 5:  # half a second
                missing.append([round(start * STEP, 1), round(n * STEP, 1)])
            start = None
    offset = round(shift * STEP + bool(later) * STEP / 2, 2)

    def rest(a, b):
        # Only compare complete 100 ms windows inside the video pause.
        first, end = math.ceil((a - offset) / STEP), math.floor((b - offset) / STEP)
        return 0 <= first < end <= len(song) and max(song[first:end]) <= audible

    return {"master": Path(master).name, "starts_at": offset, "alike": round(same, 3),
            "rests_match": bool(mutes) and all(rest(a, b) for a, b in mutes),
            "worst_band": round(min((x for x, _ in bands), default=0.0), 3),
            "balance_db": round(max(gains, default=0.0) - min(gains, default=0.0), 1), "missing": missing,
            "spectral_conflict": spectral_conflict}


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
    # Two frames with one time: every frame was decoded, so the file plays. Say so, and don't call it broken.
    slips = [l for l in errs if "non monotonically increasing dts to muxer" in l]
    errs = [l for l in errs if l not in slips]
    return {"ok": r.returncode == 0 and not errs, "returncode": r.returncode, "time_slips": len(slips),
            "errors": errs[:10], "error_count": len(errs)}


def check_video(video: Path, ffbin=DEFAULT_FFBIN, master: Path | None = None) -> dict:
    result = {"file": str(video), "size_mb": round(Path(video).stat().st_size / 2**20, 1)}

    def song(v, f):
        return compare_master(v, master, f, result.get("coverage", {}).get("mutes", ()))

    for name, check in (("streams", probe_streams), ("loudness", loudness), ("decode", decode_errors),
                        ("coverage", coverage), *([("song", song)] if master else [])):
        try:
            result[name] = check(video, ffbin)
        except Exception as exc:  # one check that times out does not throw away the others
            result["check_error"] = "; ".join(filter(None, [result.get("check_error"), f"{name}: {type(exc).__name__}: {exc}"]))
    return result
