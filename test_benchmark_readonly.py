"""Generated private-trial checks. All inputs and work files are disposable."""

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import benchmark_readonly as trial
from tools.fixtures import generate


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "private"
        self.home.mkdir()

    def test_transient_journal_and_cache_peak_are_distinct(self):
        (self.home / "catalog.sqlite").write_bytes(b"a" * 100)
        (self.home / "review.sqlite").write_bytes(b"b" * 10)
        (self.home / "out").symlink_to(self.root, target_is_directory=True)
        (self.home / "link.tmp").symlink_to(self.home / "catalog.sqlite")
        previews = self.home / "previews"
        previews.mkdir()
        seen = threading.Event()
        ready = threading.Event()
        sizes = trial.storage

        def watching(home):
            row = sizes(home)
            if row["journal"] == 30 and row["other"] == 5:
                seen.set()
                self.assertTrue(ready.wait(5))
            return row

        with patch.object(trial, "storage", watching), trial.observe_storage(self.home) as result:
            journal = self.home / "catalog.sqlite-journal"
            journal.write_bytes(b"j" * 30)
            transient = previews / "part.tmp"
            transient.write_bytes(b"w" * 5)
            self.assertTrue(seen.wait(5))
            journal.unlink()
            transient.unlink()
            (previews / ("reference-" + "a" * 32 + ".preview")).write_bytes(b"c" * 50)
            ready.set()

        self.assertEqual(
            result["peak_bytes"],
            {
                "database": 110,
                "journal": 30,
                "other": 5,
                "temporary": 35,
                "cache": 50,
                "total": 160,
            },
        )
        self.assertGreaterEqual(result["samples"], 3)
        self.assertGreaterEqual(result["monitor_cpu_seconds"], 0)
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_failed_monitor_aborts_reporting(self):
        failed = threading.Event()
        owner = threading.current_thread()
        sizes = trial.storage

        def interrupted(home):
            if threading.current_thread() is not owner:
                failed.set()
                raise PermissionError
            return sizes(home)

        monitor = patch.object(trial, "storage", interrupted)
        with monitor, self.assertRaises(PermissionError), trial.observe_storage(self.home):
            self.assertTrue(failed.wait(5))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_master_only_read_and_optional_sampling(self):
        generate(self.root / "clips")
        source = self.root / "clips/a"
        before = (source / "001.mp4").read_bytes()
        result = trial.measure(source, self.home, 1, sample_storage=True)
        self.assertEqual(result["first_jpeg"]["source"], "master")
        self.assertEqual(result["first_jpeg"]["sampled_frames"], 1)
        self.assertNotIn("device_reads", result)
        self.assertNotIn("device_read_bytes", result["first_jpeg"])
        self.assertNotIn("001.mp4", json.dumps(result))
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertEqual((source / "001.mp4").read_bytes(), before)
        self.assertEqual(result["source_stat_changes"], 0)
        for stage in [*result["scans"].values(), result["exact"], result["analyze_cold"]]:
            observed = stage["storage"]["peak_bytes"]
            self.assertGreaterEqual(observed["database"], stage["catalog_bytes"])
            self.assertEqual(observed["cache"], 0)
        plain = trial.execute(self.home / "plain", "scan", str(source))
        self.assertNotIn("storage", plain)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_each_measured_stage_gets_a_distinct_read_delta(self):
        generate(self.root / "clips")
        # Every stage has two readings. Activity in the gap before it must be excluded.
        counts = [7]
        for i in range(1, 11):
            counts.extend((10000 * i, 10000 * i + 512 * i))
        readings = iter(counts)
        with patch(
            "tools.device_reads.reader",
            return_value=("ioreg", "internal", lambda: ((258, 986), next(readings))),
        ):
            result = trial.measure(
                self.root / "clips/a", self.home, 1, sample_storage=True, device_reads=True
            )
        self.assertEqual(result["device_reads"]["samples"], 21)
        actual = [
            *result["scans"].values(),
            result["exact"],
            result["analyze_cold"],
            result["analyze_warm"],
            result["first_jpeg"],
        ]
        self.assertEqual(
            [stage["device_read_bytes"] for stage in actual], [512 * i for i in range(1, 11)]
        )
        # Sparse keyframes can trigger up to two additional seeks.
        self.assertIn(actual[7]["metrics"]["sampled_frames"], range(3, 6))
        self.assertEqual(actual[8]["metrics"]["sampled_frames"], 0)
        self.assertEqual(actual[-1]["source"], "master")
        self.assertEqual(result["source_stat_changes"], 0)
        self.assertNotIn(str(self.root), json.dumps(result))
