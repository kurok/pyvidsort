"""Synthetic measurement checks and a real FFmpeg integration test."""

import importlib.util
import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from pyvidsort.cli import main
from tools.fixtures import generate

if importlib.util.find_spec("numpy"):
    import numpy as np

    from pyvidsort.quality import measure, score, starts
else:
    np = None


@unittest.skipIf(np is None, "Install the quality extra to run these checks")
class QualityTests(unittest.TestCase):
    def setUp(self):
        self.times = np.arange(8) * 0.08
        self.scene = np.random.default_rng(7).integers(40, 210, size=(180, 320), dtype=np.uint8)

    def shifted(self, positions):
        return np.stack([np.roll(self.scene, shift, axis=1) for shift in positions])

    def test_camera_motion_and_pan(self):
        smooth = measure(self.shifted(range(0, 32, 4)), self.times)
        shake = measure(self.shifted([0, 6, 0, 8, 0, -8, 0, 10]), self.times)
        self.assertEqual(score([smooth])["score"], 100)
        self.assertIn("possible shake", score([shake])["reasons"])
        self.assertGreater(shake["shake"], smooth["shake"])

    def test_lost_tracking_and_dark_scene(self):
        for level, reason in ((0, "underexposure"), (255, "overexposure")):
            win = measure(np.full((8, 180, 320), level, dtype=np.uint8), self.times)
            summary = score([win])
            self.assertIsNone(win["shake"])
            self.assertIn(reason, summary["reasons"])
            self.assertIn("near blank", summary["reasons"])
            self.assertNotIn("possible blur", summary["reasons"])
            self.assertEqual(summary["score"], 0)

    def test_soft_edges(self):
        frames = self.shifted(range(0, 32, 4)).astype(np.float32)
        for _ in range(4):
            for axis in (1, 2):
                frames = (2 * frames + np.roll(frames, 1, axis) + np.roll(frames, -1, axis)) / 4
        win = measure(frames, self.times)
        self.assertIn("possible blur", score([win])["reasons"])

    def test_static_and_short(self):
        win = measure(self.shifted([0] * 8), self.times)
        self.assertIn("static or frozen", score([win])["reasons"])
        self.assertEqual(starts(0.29, 3), [0.0])
        self.assertEqual(len(starts(42, 3)), 3)
        short = measure(self.shifted([0]), self.times[:1])
        self.assertIsNone(short["shake"])
        self.assertNotIn("static or frozen", score([short])["reasons"])
        with self.assertRaises(ValueError):
            score([])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_cli_proxies_cache_and_privacy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "input"
            work = Path(tmp) / "work"
            generate(root)
            shutil.copyfile(root / "a/001.mp4", root / "a/001.LRF")

            def invoke(*args, code=0, redact=False):
                buf = io.StringIO()
                with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                    rc = main(
                        [
                            *args,
                            "--volume",
                            "trial",
                            "--work-dir",
                            str(work),
                            "--redact" if redact else "--json",
                        ]
                    )
                self.assertEqual(rc, code, buf.getvalue())
                return json.loads(buf.getvalue())

            invoke("scan", str(root), "-r", "--profile", "light", code=1)
            selected = ["quality", "--clip", "a/001.mp4"]
            first = invoke(*selected)
            self.assertEqual(first["sources"], {"lrf": 1})
            self.assertLessEqual(first["clips"][0]["motion_windows"], 2)
            self.assertTrue(first["clips"][0]["audio"])
            self.assertGreater(first["metrics"]["sampled_frames"], 0)
            cached = invoke(*selected, redact=True)
            self.assertEqual(cached["reused"], 1)
            self.assertNotIn("001.mp4", json.dumps(cached))
            self.assertNotIn("clips", cached)
            self.assertEqual(cached["metrics"]["sampled_frames"], 0)
            self.assertEqual(invoke(*selected, "--originals")["sources"], {"original": 1})
            self.assertEqual(
                invoke("duplicates", "--similar", "--max-bytes", "0", code=1)["reused"], 0
            )
            self.assertFalse(invoke(*selected, "--force", "--max-bytes", "0", code=1)["complete"])
            broken = invoke("quality", "--clip", "empty.mp4", "--clip", "broken.mov")
            self.assertEqual(broken["scored"], 0)
            self.assertEqual(len(broken["recording_issues"]), 2)
            (root / "a/001.LRF").write_bytes(b"changed")
            self.assertEqual(invoke(*selected)["sources"], {"original": 1})
