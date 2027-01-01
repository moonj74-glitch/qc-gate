"""A song cut off by a few seconds used to PASS. Compared with the finished song, it does not.
Made-up sounds, real FFmpeg. Claude, Opus 5.6 (claude-opus-5-6), 2027-01-01."""
import math
import random
import struct
import subprocess
import wave

import pytest

from qc_gate import checks
from qc_gate.cli import assess_result, main, note_text

pytestmark = [pytest.mark.real_coverage,
              pytest.mark.skipif(not (checks.DEFAULT_FFBIN / "ffmpeg.exe").exists(), reason="no FFmpeg")]


def song(path, seed=1, seconds=40):
    """Noise that changes loudness every 0.4 seconds, as a song does."""
    r, out = random.Random(seed), bytearray()
    for _ in range(int(seconds / 0.4)):
        top = int(12000 * 10 ** (-r.uniform(0, 24) / 20))
        out += b"".join(struct.pack("<h", r.randint(-top, top)) for _ in range(3200))
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(bytes(out))
    return path


def video(path, master, sound="anull", seconds=40):
    subprocess.run([str(checks.DEFAULT_FFBIN / "ffmpeg.exe"), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=s=160x120:r=5:d={seconds}", "-i", str(master), "-af", sound, "-ar", "44100", str(path)],
                   check=True, stdin=subprocess.DEVNULL)
    return path


def judge(v, m):
    r = checks.check_video(v, master=m)
    return assess_result(r, 0.0), r["song"], note_text([r], 0.0)


@pytest.mark.parametrize("sound, seconds, starts", [
    ("anull", 40, 0), ("volume=-9dB", 40, 0), ("adelay=5000,apad=pad_dur=6", 51, 5)])
def test_the_whole_song_passes(tmp_path, sound, seconds, starts):
    """Also when it is softer, or has an opening and a silent last page around it."""
    m = song(tmp_path / "m.wav")
    verdict, found, note = judge(video(tmp_path / "v.mp4", m, sound, seconds), m)
    assert verdict == ("PASS", []) and abs(found["starts_at"] - starts) <= 0.2
    assert "the whole song is there" in note


@pytest.mark.parametrize("sound, gone", [
    ("atrim=0:37,apad=pad_dur=3", (37, 40)),                 # the end, under the 10 seconds the plain check allows
    ("atrim=3,asetpts=PTS-STARTPTS,apad=pad_dur=3", (0, 3)),  # the beginning
    ("volume=0:enable='between(t,20,22)'", (20, 22))])        # a hole
def test_a_missing_part_fails_and_says_where(tmp_path, sound, gone):
    m = song(tmp_path / "m.wav")
    v = video(tmp_path / "v.mp4", m, sound)
    assert assess_result(checks.check_video(v), 0.0) == ("PASS", [])  # not seen without the master
    verdict, found, note = judge(v, m)
    assert verdict == ("FAIL", ["part_of_the_song_is_missing"])
    assert abs(found["missing"][0][0] - gone[0]) <= 0.5 and abs(found["missing"][-1][1] - gone[1]) <= 0.5
    assert "missing from the song 0:" in note


def test_another_song_is_not_judged(tmp_path):
    v = video(tmp_path / "v.mp4", song(tmp_path / "a.wav", 1))
    verdict, _, note = judge(v, song(tmp_path / "b.wav", 2))
    assert verdict == ("INCOMPLETE", ["not_the_same_recording_as_the_master"])
    assert "not the same recording" in note


def tone(path, hertz, seed=1, rate=16000):
    """One steady note whose loudness changes exactly as the other one's does."""
    r, out = random.Random(seed), bytearray()
    for k in range(60):
        top = 12000 * 10 ** (-r.uniform(0, 24) / 20)
        out += b"".join(struct.pack("<h", int(top * math.sin(2 * math.pi * hertz * n / rate)))
                        for n in range(k * 6400, (k + 1) * 6400))
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(bytes(out))
    return path


@pytest.mark.parametrize("other", [900, 320, 3000])
def test_another_sound_with_the_same_loudness_is_not_the_song(tmp_path, other):
    """Found by GPT, 2027-01-01: 200 Hz and 900 Hz with one loudness pattern came out as the same song."""
    v = video(tmp_path / "v.mp4", tone(tmp_path / "a.wav", 200), seconds=24)
    assert judge(v, tmp_path / "a.wav")[0] == ("PASS", [])
    assert judge(v, tone(tmp_path / "b.wav", other))[0] == ("INCOMPLETE", ["not_the_same_recording_as_the_master"])


def test_a_warmer_master_is_still_the_same_song(tmp_path):
    m = song(tmp_path / "m.wav")
    assert judge(video(tmp_path / "v.mp4", m, "bass=g=5,treble=g=-3,volume=-6dB"), m)[0] == ("PASS", [])


def test_a_master_that_is_no_sound_is_never_a_pass(tmp_path):
    bad = tmp_path / "m.wav"
    bad.write_text("no sound")
    r = checks.check_video(video(tmp_path / "v.mp4", song(tmp_path / "a.wav")), master=bad)
    assert assess_result(r, 0.0) == ("INCOMPLETE", ["check_error"])


def test_the_two_options_that_contradict_each_other(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["scan", "--folder", str(tmp_path), "--master", "x.wav", "--silent-ok"])
    assert "do not go together" in capsys.readouterr().err


def even_song(path, seed):
    """Loud and even for two minutes, then a 10 second fade."""
    r, out = random.Random(seed), bytearray()
    for n in range(1200):
        top = int(9000 * 10 ** ((r.gauss(0, 1) - 5 * max(0, n - 1100) / 10) / 20))
        out += b"".join(struct.pack("<h", r.randint(-top, top)) for _ in range(800))
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(bytes(out))
    return path


def test_two_even_songs_with_the_same_fade_are_not_the_same_song(tmp_path):
    """The fade alone made them look alike: likeness 0.97, and a PASS (found by Claude Fable, 2027-01-01)."""
    a, b = even_song(tmp_path / "a.wav", 1), even_song(tmp_path / "b.wav", 2)
    v = video(tmp_path / "v.mp4", a, "adelay=3050,apad=pad_dur=3", 126)
    assert judge(v, a)[0] == ("PASS", [])
    assert judge(v, b)[0] == ("INCOMPLETE", ["not_the_same_recording_as_the_master"])
