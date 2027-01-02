"""Real FFmpeg, invented media only. Also runnable directly with unittest."""
import hashlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from qc_gate import checks

try:
    import pytest
except ImportError:
    pass
else:
    pytestmark = pytest.mark.real_coverage  # disable the suite's fake coverage

try:
    from qc_gate.cli import assess_result
except ModuleNotFoundError as exc:
    if exc.name != "transcriber":
        raise
    # Only the folder scanner uses this sibling's path approval. Never call it.
    with patch.dict(sys.modules, transcriber=types.ModuleType("transcriber")):
        from qc_gate.cli import assess_result


MOTION = "testsrc2=s=320x180:r=20:d=8"
BLACK = "color=black:s=320x180:r=20:d=8"
TONE = "sine=f=440:r=48000:d=8"
FONT = "fontfile='C\\:/Windows/Fonts/arial.ttf':" if sys.platform == "win32" else ""  # FFmpeg has no default font there


class FinalReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name) / "render.mkv"
        self.bins = checks.DEFAULT_FFBIN
        if not (self.bins / "ffmpeg.exe").is_file():
            self.bins = self.video.parent
            for tool in ("ffmpeg", "ffprobe"):
                (self.bins / (tool + ".exe")).symlink_to(shutil.which(tool))

    def ffmpeg(self, *args):
        return subprocess.check_output([str(self.bins / "ffmpeg.exe"), "-nostdin",
                                        "-v", "error", *args])

    def make(self, picture=MOTION, sound=TONE, delay=0):
        self.ffmpeg("-itsoffset", str(delay), "-f", "lavfi", "-i", picture,
                    "-f", "lavfi", "-i", sound, "-fps_mode", "vfr",
                    "-c:v", "libx264", "-crf", "0", "-c:a", "pcm_s16le", str(self.video))

    def times(self, stream):
        rows = subprocess.check_output([str(self.bins / "ffprobe.exe"), "-v", "error",
            "-select_streams", stream, "-show_entries", "packet=pts_time",
            "-of", "csv=p=0", str(self.video)], text=True)
        return sorted(map(float, rows.splitlines()))

    def verdict(self):
        before = hashlib.sha256(self.video.read_bytes()).digest()
        result = checks.check_video(self.video, self.bins)
        self.assertEqual(before, hashlib.sha256(self.video.read_bytes()).digest())
        self.assertNotIn("check_error", result)
        for key in ("streams", "decode", "loudness"):
            self.assertTrue(result[key]["ok"], result[key])
        return assess_result(result)[0]

    def test_three_seconds_of_missing_audio_packets(self):
        self.make()
        source = self.video
        self.video = source.with_name("gap.mkv")
        self.ffmpeg("-i", str(source), "-c", "copy", "-bsf:a",
                    "noise=drop='between(pts*tb,2,5)'", str(self.video))
        pts = self.times("a")
        self.assertGreater(max(b - a for a, b in zip(pts, pts[1:])), 3)
        self.assertNotEqual(self.verdict(), "PASS")

    def test_no_picture_for_first_half(self):
        self.make(picture=MOTION.replace("d=8", "d=4"), delay=4)
        self.assertEqual((self.times("a")[0], self.times("v")[0]), (0, 4))
        self.assertNotEqual(self.verdict(), "PASS")

    def test_entire_song_cancels_in_mono(self):
        self.make(sound=TONE + ",pan=stereo|c0=c0|c1=-1*c0")
        mono = self.ffmpeg("-i", str(self.video), "-vn", "-ac", "1", "-f", "s16le", "-")
        self.assertEqual(len(mono), 8 * 48000 * 2)
        self.assertFalse(any(mono))
        self.assertNotEqual(self.verdict(), "PASS")

    def test_black_video_with_one_corner_speck(self):
        self.make(picture=BLACK + ",drawbox=x=0:y=0:w=4:h=4:c=white:t=fill")
        frame = self.ffmpeg("-i", str(self.video), "-frames:v", "1",
                            "-pix_fmt", "gray", "-f", "rawvideo", "-")
        self.assertEqual(sum(x > 0 for x in frame), 16)
        self.assertNotEqual(self.verdict(), "PASS")

    def test_visible_blue_standing_credit(self):
        self.make(picture=BLACK + ",drawtext=" + FONT + "text=FINALE:fontcolor=0x0000a0:fontsize=64:x=20:y=45")
        rgb = self.ffmpeg("-i", str(self.video), "-frames:v", "1",
                          "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        self.assertGreater(sum(blue > 120 for blue in rgb[2::3]), 1000)
        self.assertNotEqual(self.verdict(), "FAIL")
