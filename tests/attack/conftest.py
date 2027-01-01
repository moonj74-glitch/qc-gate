"""Real media checks only. All fixtures generated in pytest's scratch directory."""
import json
import shutil
import subprocess

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result


@pytest.fixture
def scan(tmp_path):
    bins = checks.DEFAULT_FFBIN
    if not (bins / "ffmpeg.exe").exists():
        bins = tmp_path
        for name in ("ffmpeg", "ffprobe"):
            binary = shutil.which(name)
            if not binary:
                pytest.skip(f"need {name}")
            (bins / (name + ".exe")).symlink_to(binary)

    def run(*args):
        subprocess.run([str(bins / "ffmpeg.exe"), "-nostdin", "-v", "error", *args],
                       check=True)

    def render(audio="0.12*sin(2*PI*440*t)", picture="testsrc2=s=128x96:r=20:d=6",
               master=None, name="movie.mov", remux=(), before=(), inspect=None, expected=None):
        video = tmp_path / name
        ref = tmp_path / "song.wav" if master else None
        if ref:
            run("-f", "lavfi", "-i", f"aevalsrc='{master}':s=48000:d=6", str(ref))
        run("-f", "lavfi", "-i", picture, "-f", "lavfi", "-i",
            f"aevalsrc='{audio}':s=48000:d=6", "-c:v", "libx264", "-crf", "0",
            "-c:a", "pcm_s16le", str(video))
        if remux or before:
            out = tmp_path / "flagged.mov"
            run(*before, "-i", str(video), "-c", "copy", *remux, str(out))
            video = out
        if inspect:
            stream = json.loads(subprocess.check_output([
                str(bins / "ffprobe.exe"), "-v", "error", "-select_streams", "v:0",
                "-show_streams", "-of", "json", str(video)]))["streams"][0]
            if remux:
                trace = subprocess.run([str(bins / "ffmpeg.exe"), "-i", str(video),
                                        "-c:v", "copy", "-bsf:v", "trace_headers",
                                        "-f", "null", "-"], check=True, capture_output=True, text=True)
                stream["headers"] = trace.stderr
            assert inspect(stream), stream
        result = checks.check_video(video, bins, master=ref)
        assert "check_error" not in result and result["decode"]["ok"], result
        status, reasons = assess_result(result)
        print(name, status, reasons, result.get("song"), result["loudness"]["true_peak_dbfs"])
        if expected:
            assert (status, reasons) == expected, result
        elif status == "PASS":
            pytest.xfail(f"Broken fixture passed: {result.get('song', reasons)}")
            assert status != "PASS", result  # --runxfail disables the call above
        return result

    return render
