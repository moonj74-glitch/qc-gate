"""Round two. Six-second synthetic clips; no xfail and no external media."""
import shutil
import subprocess
import sys
import types

import pytest

from qc_gate import checks

pytestmark = pytest.mark.real_coverage
MOTION = "testsrc2=s=128x96:r=20:d=6"
SONG = "(0.12+0.08*sin(7*t))*sin(2*PI*440*t)"


@pytest.fixture
def judge(tmp_path, monkeypatch):
    # Only the folder CLI uses this sibling project's path approval function.
    # An empty module cannot approve paths. Exercise the real verdict, not main().
    try:
        import transcriber  # noqa: F401
    except ModuleNotFoundError as exc:
        if exc.name != "transcriber":
            raise
        monkeypatch.setitem(sys.modules, "transcriber", types.ModuleType("transcriber"))
    from qc_gate.cli import assess_result

    bins = checks.DEFAULT_FFBIN
    if not (bins / "ffmpeg.exe").is_file():
        bins = tmp_path
        for tool in ("ffmpeg", "ffprobe"):
            binary = shutil.which(tool)
            if not binary:
                pytest.skip(f"needs {tool}")
            (bins / (tool + ".exe")).symlink_to(binary)

    def make(*args):
        subprocess.run([str(bins / "ffmpeg.exe"), "-nostdin", "-v", "error", *args], check=True)

    def tone(expr):
        return ["-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d=6"]

    def run(audio=SONG, picture=MOTION, master=None, black_default=False):
        video = tmp_path / ("two.mkv" if black_default else "one.mov")
        ref = None
        if master:
            ref = tmp_path / "master.wav"
            make(*tone(master), str(ref))
        extra = []
        if black_default:
            extra = ["-f", "lavfi", "-i", "color=black:s=128x96:r=20:d=6",
                     "-map", "0:v", "-map", "2:v", "-map", "1:a",
                     "-disposition:v:0", "0", "-disposition:v:1", "default"]
        make("-f", "lavfi", "-i", picture, *tone(audio), *extra,
             "-c:v", "libx264", "-crf", "0", "-c:a", "pcm_s16le", str(video))
        result = checks.check_video(video, bins, master=ref)
        assert result["streams"]["ok"] and result["decode"]["ok"] and result["loudness"]["ok"], result
        if black_default:
            streams = result["streams"]["streams"]
            assert [s["default"] for s in streams if s["codec_type"] == "video"] == [False, True]
        if master:
            assert result.get("song"), result
        status, reasons = assess_result(result)
        print(status, reasons, result.get("coverage"), result.get("song"))
        return status, reasons

    return run


def test_default_picture_black(judge):
    assert judge(black_default=True)[0] != "PASS"


def test_failed_coverage_probe_is_reported(judge, monkeypatch):
    # Initial probe and loudness succeed. The separate coverage probe fails.
    probe = checks.probe_streams
    calls = []

    def intermittent(*args):
        calls.append(1)
        if len(calls) == 3:
            return {"ok": False, "error": "simulated coverage probe failure"}
        return probe(*args)

    monkeypatch.setattr(checks, "probe_streams", intermittent)
    status, reasons = judge(picture="color=black:s=128x96:r=20:d=6")
    assert len(calls) == 3
    assert status != "PASS" and reasons


def test_cut_final_two_notes(judge):
    # Last second: two audible 300 ms notes separated by a 400 ms rest.
    master = SONG + "*not(between(t,5.3,5.7))"
    assert judge(audio=SONG + "*lt(t,5)", master=master)[0] != "PASS"


def test_opposite_melody_same_register(judge):
    def tune(hz):
        return ("(0.08+0.05*sin(2*PI*1.25*t)+0.02*cos(2*PI*3*t))*"
                f"(sin(2*PI*({hz})*t)+0.5*sin(2*PI*100*t)+0.5*sin(2*PI*3000*t))")

    assert judge(master=tune("400+60*floor(t)"), audio=tune("700-60*floor(t)"))[0] != "PASS"


def test_drift_with_initial_delay(judge):
    # Flash each second. Beeps arrive 150, 200, ... 400 ms late.
    picture = "color=blue:s=128x96:r=20:d=6,drawbox=c=white:t=fill:enable='lt(mod(t,1),0.1)'"
    audio = "0.2*sin(2*PI*440*t)*lt(mod(t+0.9,1.05),0.1)"
    assert judge(audio=audio, picture=picture)[0] != "PASS"


def test_clipped_after_clean_intro(judge):
    audio = "if(lt(t,1),0.4*sin(2*PI*440*t),0.2*clip(5*sin(2*PI*440*t),-1,1))"
    assert judge(audio=audio)[0] != "PASS"


def test_freeze_before_quiet_tail(judge):
    # Picture freezes at 2 s, audio continues to 4.8 s, file ends at 6 s.
    picture = "testsrc2=s=128x96:r=20:d=2,tpad=stop_mode=clone:stop_duration=4"
    assert judge(picture=picture, audio=SONG + "*lt(t,4.8)")[0] != "PASS"


def test_two_hard_mutes(judge):
    assert judge(audio=SONG + "*not(between(t,1,2)+between(t,3,4))")[0] != "PASS"


def test_right_channel_dies(judge):
    assert judge(audio=SONG + "|" + SONG + "*lt(t,1)")[0] != "PASS"


def test_intentional_rest_matches_master(judge):
    song = SONG + "*not(between(t,2,3))"
    assert judge(audio=song, master=song) == ("PASS", [])
