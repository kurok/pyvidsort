"""Pair-specific uncertainty and original audio tests on disposable media."""

import importlib.util
import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from pyvidsort.cli import main
from pyvidsort.resources import Budget
from test_redundancy import clip, frames, redundancy

if redundancy:
    import numpy as np

    from pyvidsort import overlap


@unittest.skipUnless(redundancy, "Requires quality extra")
class OverlapTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.data = frames(120)
        self.codes = [redundancy.fingerprint(f) for f in self.data]

    def compare(self, a, b):
        records = [clip("A", a), clip("B", b)]
        result = {"warnings": []}
        pairs = overlap.intervals(records, result, Budget(self.base))
        return pairs, overlap.describe(records, pairs)

    def test_shared_intro_and_short_excerpt(self):
        c = self.codes
        pairs, gaps = self.compare(c[:20], c[:9] + c[30:48])
        self.assertEqual(pairs[0]["confidence"], "inconclusive")
        self.assertIn("intro", pairs[0]["caution"])
        self.assertEqual(gaps, {"a": [[8, 20]], "b": [[8, 27]]})
        pairs, gaps = self.compare(c, c[73:83])
        self.assertEqual(pairs[0]["offset"], -73)
        self.assertEqual(pairs[0]["confidence"], "inconclusive")
        self.assertEqual(gaps["a"], [[0, 73], [82, 120]])
        pairs, gaps = self.compare(c[:20], c[:6])
        self.assertEqual(pairs, [])
        self.assertEqual(gaps["a"], [[0, 20]])

    def test_slate_and_insert(self):
        c = self.codes
        self.assertEqual(self.compare([c[1]] * 12, [c[1]] * 12)[0], [])
        pairs, gaps = self.compare(c[:20], c[:10] + c[70:74] + c[10:20])
        self.assertEqual([p["offset"] for p in pairs], [0, 4])
        self.assertTrue(all(p["confidence"] == "inconclusive" for p in pairs))
        self.assertIn([9, 14], gaps["b"])

    def test_repeated_slate_competing_offsets(self):
        c = self.codes
        pairs, _ = self.compare(c[:10] * 2, c[:10])
        self.assertTrue(pairs[0]["ambiguous_offset"])
        self.assertEqual(pairs[0]["confidence"], "inconclusive")

    def test_default_limits_are_local_to_compare(self):
        from pyvidsort.cli import parser

        scan = parser().parse_args(["scan", "folder"])
        self.assertIsNone(scan.max_bytes)
        self.assertIsNone(scan.max_seconds)

    def test_prefer_sound_over_bitrate(self):
        a = clip("sound", self.codes[:12], audio=True)
        b = clip("silent", self.codes[:12], size=200000)
        result = redundancy.summarize([a, b], {"warnings": []}, Budget(self.base))
        self.assertEqual(result["matches"][0]["reference"]["path"], "sound")

    def invoke(self, *args, code=0, output="--json"):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            result = main(
                [*args, "--volume", "Test", "--work-dir", str(self.base / "work"), output]
            )
        self.assertEqual(result, code, buf.getvalue())
        return json.loads(buf.getvalue())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_order_boundaries_audio_and_unchanged_media(self):
        src = self.base / "input"
        src.mkdir()
        for name, data, hz in [("wide", self.data[:16], 440), ("edit", self.data[3:13], 880)]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-s",
                    "320x180",
                    "-r",
                    "10",
                    "-i",
                    "pipe:0",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={hz}:duration={len(data)}",
                    "-threads",
                    "1",
                    "-c:v",
                    "mpeg4",
                    "-g",
                    "5",
                    "-c:a",
                    "aac",
                    src / (name + ".mp4"),
                ],
                input=np.repeat(data, 10, axis=0).tobytes(),
                check=True,
            )
        shutil.copyfile(src / "wide.mp4", src / "wide.lrf")
        before = {f: f.read_bytes() for f in src.iterdir()}
        self.invoke("scan", str(src), "--profile", "light")
        command = ["compare", "wide.mp4", "edit.mp4", "--overlap"]
        result = self.invoke(*command)
        self.assertEqual(result["sources"], {"lrf": 1, "original": 1})
        self.assertEqual(result["conclusion"], "approximate visual overlap")
        (p,) = result["matches"]
        self.assertEqual(p["offset"], -3)
        self.assertEqual(p["audio"], "unchecked")
        self.assertNotIn("trim_range", p)
        self.assertNotIn("potential_bytes", result)
        self.assertGreater(p["refined_samples"], 0)
        for key, start in [("a", 3), ("b", 0)]:
            self.assertAlmostEqual(p[key][0], start)
            self.assertLessEqual(abs(p[key][1] - start - 10), 0.11)
        reverse = self.invoke("compare", "edit.mp4", "wide.mp4", "--overlap")
        self.assertEqual(reverse["matches"][0]["offset"], 3)
        redacted = self.invoke(*command, output="--redact")
        self.assertEqual(redacted["matches_count"], 1)
        self.assertNotIn("wide", json.dumps(redacted))
        if importlib.util.find_spec("silero_vad_lite"):
            result = self.invoke(*command, "--audio")
            if shutil.which("ffplay"):
                from unittest.mock import patch

                with patch.dict("os.environ", SDL_AUDIODRIVER="dummy", SDL_VIDEODRIVER="dummy"):
                    played = self.invoke(*command, "--audition")
                self.assertEqual(played["matches"], result["matches"])
            self.assertEqual(result["matches"][0]["audio"], "possible soundtrack conflict")
        limited = self.invoke(*command, "--max-bytes", "0", code=1)
        self.assertFalse(limited["complete"])
        self.assertFalse(limited["matches"])
        self.assertEqual(before, {f: f.read_bytes() for f in src.iterdir()})
        (src / "wide.mp4").write_bytes(b"changed")
        self.assertFalse(self.invoke(*command, code=1)["matches"])
