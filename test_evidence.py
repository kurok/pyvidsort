"""Isolated technical concern review on generated media."""

import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from pyvidsort.cli import main


@unittest.skipUnless(
    importlib.util.find_spec("numpy") and shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "Requires the quality extra and FFmpeg",
)
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name) / "media"
        self.home = Path(d.name) / "work"
        self.root.mkdir()

    def cli(self, *args, code=0, redacted=False):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            rc = main(
                [
                    *map(str, args),
                    "--work-dir",
                    str(self.home),
                    "--redact" if redacted else "--json",
                ]
            )
        self.assertEqual(rc, code, buf.getvalue())
        if buf.getvalue():
            return json.loads(buf.getvalue())

    def generate(self, video, audio):
        self.file = self.root / "sample.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                video,
                "-f",
                "lavfi",
                "-i",
                audio,
                "-threads",
                "1",
                "-c:v",
                "mpeg4",
                "-g",
                "5",
                "-c:a",
                "aac",
                "-shortest",
                self.file,
            ],
            check=True,
        )
        shutil.copyfile(self.file, self.root / "sample.LRF")
        self.cli("scan", self.root, "--volume", "Trial", "--profile", "light")
        self.uid = self.cli("find")["items"][0]["id"]
        self.inspect = ["inspect", self.uid, "--evidence"]
        self.before = self.file.read_bytes()

    def test_dark_intro_and_useful_ending(self):
        self.generate(
            "color=black:s=320x180:d=4:r=12[a];testsrc2=s=320x180:d=4:r=12[b];[a][b]concat=n=2:v=1:a=0",
            "sine=duration=8",
        )
        data = self.cli(*self.inspect)
        self.assertEqual(data["sources"], {"lrf": 1})
        self.assertEqual(data["coverage"]["windows"], 2)
        dark = next(f for f in data["flags"] if f["signal"] == "near blank")
        self.assertEqual(len(dark["observations"]), 1)
        self.assertLess(dark["observations"][0]["start"], 4)
        self.assertGreater(data["clips"][0]["windows"][-1]["start"], 4)
        self.assertIn("Listen", dark["advice"])
        if importlib.util.find_spec("silero_vad_lite"):
            result = self.cli(*self.inspect, "--audio")
            self.assertEqual(
                [s["status"] for s in result["sound"]["samples"]], ["sound present"] * 2
            )
        self.assertEqual(self.file.read_bytes(), self.before)
        summary = self.cli(*self.inspect, redacted=True)
        for private in (self.file.name, dark["id"], self.uid, "Trial"):
            self.assertNotIn(private, json.dumps(summary))

    def test_dismiss_all_restore_and_changed_media(self):
        self.generate("color=black:s=320x180:d=4:r=12", "anullsrc=d=4")
        data = self.cli(*self.inspect)
        self.assertGreater(len(data["flags"]), 1)
        if importlib.util.find_spec("silero_vad_lite"):
            result = self.cli(*self.inspect, "--audio")
            self.assertEqual(
                [s["status"] for s in result["sound"]["samples"]], ["near silence"] * 2
            )
        queue = ["review", "--list", "--volume", "Trial", "--evidence", "all"]
        self.assertTrue(self.cli(*queue)["queue"])
        for f in data["flags"]:
            after = self.cli(*self.inspect, "--dismiss", f["id"])
            self.assertEqual(after["score"], data["score"])
            self.assertEqual(after["metrics"]["sampled_frames"], 0)
        self.assertFalse(self.cli(*queue)["queue"])
        self.assertEqual(self.cli("find")["items"][0]["data"]["choice"], "undecided")
        self.cli(*self.inspect, "--dismiss", f["id"], code=2)
        self.cli(*self.inspect, "--restore", f["id"])
        self.assertTrue(self.cli(*queue)["queue"])
        self.cli(*self.inspect, "--originals", "--dismiss", f["id"], code=2)
        self.assertEqual(self.file.read_bytes(), self.before)
        self.file.write_bytes(b"changed")
        self.cli(*self.inspect, "--dismiss", f["id"], code=2)

    def test_damaged_file_has_no_score(self):
        (self.root / "damaged.mp4").write_bytes(b"truncated")
        self.cli("scan", self.root, "--volume", "Trial", "--profile", "light", code=1)
        uid = self.cli("find")["items"][0]["id"]
        result = self.cli("inspect", uid, "--evidence")
        self.assertIsNone(result["score"])
        self.assertFalse(result["flags"])
