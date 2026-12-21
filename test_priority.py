import csv
import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import priority
from pyvidsort.cli import main
from test_inventory import snapshot


class PriorityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "work"
        self.root = self.base / "clips"
        self.root.mkdir()
        self.q = ["review", "--volume", "Demo", "--list"]

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([*map(str, args), "--json", "--work-dir", str(self.home)])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue())

    def inventory(self):
        for name, size in (
            ("a.mp4", 100),
            ("b.mp4", 100),
            ("backup.mp4", 100),
            ("locked.mp4", 400),
            ("locked.lock", 0),
            ("=sum.mov", 32),
            ("y.mov", 32),
        ):
            (self.root / name).write_bytes(b"x" * size)
        self.invoke("scan", self.root, "--volume", "Demo")
        self.q.extend(["--backup", "backup.*", "--prefer", "b*", "--goal", "101B"])

    def test_verified_first_backups_and_budget(self):
        self.inventory()
        before = snapshot(self.root)
        with patch.object(priority.visual, "similar", side_effect=AssertionError):
            data = self.invoke(*self.q)
        self.assertEqual(data["verified_bytes"], 132)
        self.assertEqual(data["review_bytes"], 0)
        self.assertEqual(data["queue"][0]["survivor"]["path"], "b.mp4")
        self.assertEqual(data["queue"][0]["remaining_bytes"], 1)
        self.assertEqual(data["remaining_bytes"], 0)
        self.assertIn("locked.mp4", data["excluded"])
        self.assertIn("retained backup", data["excluded"]["backup.mp4"])
        self.assertEqual(self.invoke(*self.q, "--max-bytes", "0", code=1)["verified_bytes"], 0)
        self.assertEqual(snapshot(self.root), before)

    def test_export_equivalence_and_shortfall(self):
        self.inventory()
        dst = self.base / "queue.csv"
        a = self.invoke(*self.q, "--limit", "1", "--output", dst)
        self.assertTrue(a["shortfall"])
        self.assertEqual(a["remaining_bytes"], 1)
        with dst.open() as f:
            row = next(iter(csv.DictReader(f)))
        self.assertEqual(json.loads(row["reasons"]), a["queue"][0]["reasons"])
        self.assertEqual(json.loads(row["clip"]), a["queue"][0]["clip"])
        self.assertEqual(row["rank"], "1")
        path = self.base / "queue.json"
        self.invoke(*self.q, "--limit", "1", "--output", path)
        self.assertEqual(
            json.loads(path.read_text())["queue"][0]["reasons"], a["queue"][0]["reasons"]
        )
        self.invoke(*self.q, "--output", dst, code=2)
        self.invoke(*self.q, "--output", self.root / "bad.csv", code=2)
        self.assertFalse((self.root / "bad.csv").exists())

    def test_conflicts_overlap_and_technical_order(self):
        def asset(path):
            return {
                "path": path,
                "bytes": 100,
                "choice": "undecided",
                "rating": 0,
                "camera_original": False,
                "preferred": False,
                "valuable_audio": False,
                "audio_tracks": 1,
                "audio_channels": [2],
                "width": 1920,
                "height": 1080,
                "fps": "24/1",
                "duration": 10,
            }

        assets = {p: asset(p) for p in "abcde"}
        assets["c"].update(valuable_audio=True, width=640, audio_tracks=2, audio_channels=[2, 2])
        assets["d"].update(camera_original=True, audio_tracks=0, audio_channels=[])
        exact = [{"keeper": "a", "copies": ["b"]}]
        pairs = [
            {"paths": list(pair), "mean_similarity": 0.9, "matched": 3, "evidence": [[1, 2, 0.9]]}
            for pair in ("ab", "cd", "ce")
        ]
        technical = [
            {"path": p, "score": 18, "reasons": ["dark"], "source": "original", "worst_at": 3.1}
            for p in "bcde"
        ]
        rows = priority.arrange(
            assets, set("abde"), exact, pairs, technical, {"c": [priority.AUDIO_HOLD]}
        )
        self.assertEqual([r["kind"] for r in rows], ["exact", "version", "technical"])
        self.assertTrue(rows[1]["conflict"])
        self.assertEqual(rows[1]["survivor"]["path"], "c")
        self.assertIn("higher resolution", str(rows[1]["reasons"]))
        self.assertIn("Soundtrack", str(rows[1]["reasons"]))
        self.assertEqual(rows[2]["seek"], 3.1)
        self.assertEqual(sum(r["verified_bytes"] for r in rows), 100)

    def test_preference_is_not_permission(self):
        self.inventory()
        self.assertEqual(
            self.invoke(*self.q, "--camera-original", "a.mp4")["queue"][0]["survivor"]["path"],
            "a.mp4",
        )
        self.assertEqual(
            self.invoke(*self.q, "--valuable-audio", "a.mp4")["queue"][0]["clip"]["path"], "b.mp4"
        )
        self.assertTrue(
            all(i["data"]["choice"] == "undecided" for i in self.invoke("find")["items"])
        )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_generated_audio_difference(self):
        for name, hz in (("vid.mp4", 880), ("sound.mp4", 440)):
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=160x96:r=10:d=4",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={hz}:duration=4",
                    "-c:v",
                    "libx264",
                    "-g",
                    "100",
                    "-threads",
                    "1",
                    "-c:a",
                    "aac",
                    str(self.root / name),
                ],
                check=True,
            )
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        before = snapshot(self.root)
        data = self.invoke(
            *self.q, "--goal", "20GiB", "--valuable-audio", "sound.mp4", "--evidence", "all"
        )
        self.assertEqual(data["queue"][0]["kind"], "version")
        self.assertEqual(data["queue"][0]["survivor"]["path"], "sound.mp4")
        self.assertEqual(data["verified_bytes"], 0)
        self.assertTrue(data["review_bytes"])
        self.assertEqual(data["remaining_bytes"], 20 << 30)
        cached = self.invoke(
            "analyze", "--volume", "Demo", "--profile", "light", "--max-bytes", "0"
        )
        self.assertEqual(cached["metrics"]["sampled_frames"], 0)
        self.assertEqual(cached["reused"], 2)
        for record in cached["coverage"].values():
            self.assertEqual(record["usable"], 3)
            self.assertEqual(sum(bool(a.get("accurate")) for a in record["samples"]), 2)
            self.assertEqual(len({a["time"] for a in record["samples"]}), 3)
        self.assertEqual(snapshot(self.root), before)

    def test_nonoverlapping_changes_are_weak(self):
        from pyvidsort.visual import match_pairs

        def frames(shift):
            return [[i, format(bits << shift, "064x")] for i, bits in enumerate([0, 255, 0xFF00])]

        pairs, _, _ = match_pairs(
            [(3, "a", frames(0), 1, "original"), (3, "b", frames(16), 1, "original")], 3
        )
        self.assertTrue(pairs[0]["disjoint_changes"])
        self.assertEqual(pairs[0]["shared_edge_changes"], [0, 0])

    def test_partial_samples_and_timeout(self):
        from pyvidsort import catalog, visual
        from pyvidsort.resources import Budget

        path = self.root / "clip.mp4"
        path.write_bytes(b"sample")
        budget = Budget(self.home)
        with patch.object(
            visual, "sample", side_effect=[(0, "1"), (0, "1"), OSError("timed out"), (4, "1")]
        ):
            data = visual.extract(
                self.root, path.name, catalog.stamp(path.stat()), 6, 3, budget, False
            )
        self.assertEqual(data["coverage"][1]["state"], "repeated timestamp")
        self.assertEqual(data["coverage"][1]["retry_error"], "timed out")
        self.assertEqual(data["coverage"][2]["state"], "repeated fingerprint")
        self.assertEqual(len(data["usable"]), 1)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_vfr_orientation_hdr_and_short_dark_leader(self):
        def encode(*args):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *args], check=True)

        encode(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x96:r=12:d=4",
            "-vf",
            r"drawbox=color=black:t=fill:enable=lt(t\,1),select=not(mod(n\,2))+not(mod(n\,3))",
            "-fps_mode",
            "vfr",
            "-g",
            "5",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-x264-params",
            "transfer=smpte2084:colorprim=bt2020",
            str(self.base / "base.mp4"),
        )
        encode(
            "-display_rotation:v:0",
            "90",
            "-i",
            str(self.base / "base.mp4"),
            "-c",
            "copy",
            str(self.root / "phone.mp4"),
        )
        encode(
            "-f",
            "lavfi",
            "-i",
            "color=black:s=160x96:r=5:d=0.4",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            str(self.root / "short.mp4"),
        )
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        report = self.invoke("analyze", "--volume", "Demo", "--samples", "3")
        self.assertIn("short.mp4", report["insufficient"])
        phone = report["coverage"]["phone.mp4"]
        self.assertEqual(phone["color_transfer"], "smpte2084")
        self.assertEqual(abs(float(phone["rotation"])), 90)
        self.assertEqual(phone["samples"][0]["state"], "low detail")
        self.assertGreater(phone["usable"], 0)
