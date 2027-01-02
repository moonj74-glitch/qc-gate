"""Videos that used to PASS although nobody could watch or hear them to the end (nine reviews, December 29, 2026).
Made-up clips, real FFmpeg. Claude, Opus 5.6 (claude-opus-5-6), 2027-01-01."""
import subprocess

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result, main, note_text

pytestmark = [pytest.mark.real_coverage,
              pytest.mark.skipif(not (checks.DEFAULT_FFBIN / "ffmpeg.exe").exists(), reason="no FFmpeg")]
PICTURE = "testsrc=s=160x120:r=10:d=12"
TONE = "sine=f=440:d={}"
QUIET = "anullsrc=d=12"


def make(path, *inputs, extra=()):
    cmd = [str(checks.DEFAULT_FFBIN / "ffmpeg.exe"), "-v", "error", "-y"]
    for one in inputs:
        cmd += ["-f", "lavfi", "-i", one]
    for n in range(len(inputs)):
        cmd += ["-map", str(n)]
    subprocess.run([*cmd, *extra, str(path)], check=True, stdin=subprocess.DEVNULL)
    return path


def judge(path, **k):
    return assess_result(checks.check_video(path), **k)


def test_a_whole_video_still_passes(tmp_path):
    assert judge(make(tmp_path / "a.mp4", PICTURE, TONE.format(12))) == ("PASS", [])


@pytest.mark.parametrize("ending", ["mp4", "mkv"])
def test_an_all_black_video_fails(tmp_path, ending):
    v = make(tmp_path / f"a.{ending}", "color=black:s=160x120:r=10:d=12", TONE.format(12))
    assert judge(v) == ("FAIL", ["picture_all_black"])
    assert judge(v, black_ok=99)[0] == "FAIL"


@pytest.mark.parametrize("words", ["60:3", "3:9"])  # a line, or the one word "I"; a smaller dot is a speck
def test_words_on_black_are_a_picture(tmp_path, words):
    """A lyric or credit line covers less than 2 percent of the screen (found by Claude Fable, 2027-01-01)."""
    w, h = words.split(":")
    v = make(tmp_path / "a.mp4", f"color=black:s=320x180:r=10:d=12,drawbox=x=100:y=90:w={w}:h={h}:c=white:t=fill", TONE.format(12))
    assert judge(v) == ("PASS", [])


def test_black_with_grain_is_still_black(tmp_path):
    v = make(tmp_path / "a.mp4", "color=black:s=320x180:r=10:d=12,noise=alls=8:allf=t", TONE.format(12))
    assert judge(v) == ("FAIL", ["picture_all_black"])


def test_a_picture_that_goes_black_is_not_a_pass(tmp_path):
    v = make(tmp_path / "a.mp4", PICTURE + ",drawbox=t=fill:c=black:enable='gte(t,4)'", TONE.format(12))
    assert judge(v) == ("INCOMPLETE", ["long_black_picture"])
    assert judge(v, black_ok=10) == ("PASS", [])
    assert "black from 0:04.0 to 0:11.9" in note_text([checks.check_video(v)])  # FFmpeg names the start of the last frame


@pytest.mark.parametrize("ending", ["mp4", "mkv"])
@pytest.mark.parametrize("sound", [TONE.format(4), TONE.format(4) + ",apad=whole_dur=12"])
def test_sound_that_stops_early_is_not_a_pass(tmp_path, ending, sound):
    v = make(tmp_path / f"a.{ending}", PICTURE, sound)  # the track itself ends, or goes on without sound
    assert judge(v) == ("INCOMPLETE", ["sound_ends_early"])
    assert judge(v, quiet_end=9) == ("PASS", [])
    assert "sound stops at 0:04.0, picture ends at 0:12.0" in note_text([checks.check_video(v)])


def test_the_usual_ending_passes_and_the_note_says_where_the_sound_stops():
    ending = {"streams": {"ok": True, "streams": [{"codec_type": "video"}, {"codec_type": "audio"}]}, "decode": {"ok": True},
              "loudness": {"ok": True, "integrated_lufs": -14.0, "true_peak_dbfs": -2.0}, "file": "a.mp4",
              "coverage": {"picture_seconds": 251.04, "black_seconds": 0, "longest_black": [0.0, 0.0], "last_sound": 243.04}}
    assert assess_result(ending) == ("PASS", [])  # eight seconds of held picture, as in the approved videos
    assert "sound stops at 4:03.0, picture ends at 4:11.0" in note_text([ending])
    ending["coverage"]["last_sound"] = 240.0
    assert assess_result(ending) == ("INCOMPLETE", ["sound_ends_early"])


def test_a_pause_inside_the_song_is_not_its_end(tmp_path):
    v = make(tmp_path / "a.mp4", PICTURE, TONE.format(12) + ",volume=0:enable='between(t,3,8)'")
    assert judge(v) == ("PASS", [])


def test_a_picture_that_stops_before_the_song_fails(tmp_path):
    v = make(tmp_path / "a.mp4", "testsrc=s=160x120:r=10:d=6", TONE.format(12))
    assert judge(v) == ("FAIL", ["picture_ends_early"])


def test_a_silent_main_track_fails_although_another_has_sound(tmp_path):
    v = make(tmp_path / "a.mkv", PICTURE, QUIET, TONE.format(12))
    assert judge(v) == ("FAIL", ["main_soundtrack_silent"])
    swapped = make(tmp_path / "b.mkv", PICTURE, QUIET, TONE.format(12),
                   extra=["-disposition:a:0", "0", "-disposition:a:1", "default"])
    assert judge(swapped) == ("PASS", [])


def test_a_video_meant_to_be_silent_still_passes(tmp_path):
    assert judge(make(tmp_path / "a.mp4", PICTURE), silent_ok=True) == ("PASS", [])
    assert judge(make(tmp_path / "b.mp4", PICTURE, QUIET), silent_ok=True) == ("PASS", [])


@pytest.mark.parametrize("value", ["nan", "inf", "-1", "long"])
def test_a_limit_that_would_switch_the_check_off_is_refused(tmp_path, value):
    with pytest.raises(SystemExit):
        main(["scan", "--folder", str(tmp_path), f"--quiet-end-seconds={value}"])
