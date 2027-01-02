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
    ("anull", 40, 0), ("volume=-9dB", 40, 0), ("adelay=5000,apad=pad_dur=6", 51, 5), ("adelay=2050", 43, 2)])
def test_the_whole_song_passes(tmp_path, sound, seconds, starts):
    """Also when it is softer, or has an opening and a silent last page around it."""
    m = song(tmp_path / "m.wav")
    verdict, found, note = judge(video(tmp_path / "v.mp4", m, sound, seconds), m)
    assert verdict == ("PASS", []) and abs(found["starts_at"] - starts) <= 0.2
    assert "no part of it is missing" in note and "does not prove" in note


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


def even(path, seed, rate=8000, seconds=40):
    """A song that stays evenly loud and fades out over the last ten seconds."""
    r, out = random.Random(seed), bytearray()
    for k in range(seconds * 3):
        tones = [(r.choice(c), r.uniform(0.7, 1)) for c in ((70, 90, 110), (330, 440, 700), (2500, 3200))]
        for n in range(k * rate // 3, (k + 1) * rate // 3):
            fade = min(1, (seconds - n / rate) / 10)
            out += struct.pack("<h", int(8000 * fade * sum(v * math.sin(2 * math.pi * h * n / rate) for h, v in tones)))
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(bytes(out))
    return path


def test_another_even_song_with_the_same_fade_is_not_the_song(tmp_path):
    """Found by Claude Fable, 2027-01-01: only the fade counted, so the wrong song came out as the same."""
    a, b = even(tmp_path / "a.wav", 1), even(tmp_path / "b.wav", 2)
    v = video(tmp_path / "v.mp4", a)
    assert judge(v, a)[0] == ("PASS", [])
    verdict, found, _ = judge(v, b)
    assert found["alike"] > 0.93 and verdict == ("INCOMPLETE", ["not_the_same_recording_as_the_master"])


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


def pips(path, seconds=10, every=1.25):
    """Short notes with long rests between them, each as loud as it likes."""
    r, out, rate = random.Random(3), bytearray(), 8000
    loud = [r.uniform(3000, 12000) for _ in range(99)]
    high = [r.choice((150, 500, 900, 2600)) for _ in range(99)]
    late = [r.uniform(0, 0.5) for _ in range(99)]  # an even beat would fit in more than one place
    late[0] = late[2] = late[3] = late[4] = 0
    for n in range(int(seconds * rate)):
        k, at = divmod(n / rate, every)
        at -= late[int(k)]
        out += struct.pack("<h", int(loud[int(k)] * math.sin(2 * math.pi * high[int(k)] * n / rate)) if 0 <= at < 0.3 else 0)
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(bytes(out))
    return path


@pytest.mark.parametrize("sound, seconds, gone", [
    ("atrim=0:5", 5, (5, 9.3)), ("atrim=5,asetpts=PTS-STARTPTS", 5, (0, 4.1)), ("volume=0:enable='between(t,2.4,6.2)'", 10, (2.5, 5.3))])
def test_half_of_a_song_of_short_notes_is_missed(tmp_path, sound, seconds, gone):
    """Found by Vibe Computer Code, 2027-01-02: half the song was gone and the note said no part of it was missing."""
    m = pips(tmp_path / "m.wav")
    assert judge(video(tmp_path / "whole.mp4", m, seconds=10), m)[1]["missing"] == []
    (status, reasons), found, note = judge(video(tmp_path / "v.mp4", m, sound, seconds), m)
    assert status == "FAIL" and "part_of_the_song_is_missing" in reasons and "no part of it is missing" not in note
    assert abs(found["missing"][0][0] - gone[0]) <= 0.2 and abs(found["missing"][-1][1] - gone[1]) <= 0.2
