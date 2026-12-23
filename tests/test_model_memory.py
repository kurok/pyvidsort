"""Bound and measure the private runtime without downloading weights."""

import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pyvidsort import local_model as model
from pyvidsort import model_memory
from tools.benchmark_model_memory import trial


class MemoryTests(unittest.TestCase):
    def test_blocking_request_stops_on_aggregate_rss_and_releases_worker(self):
        result = trial(hold_seconds=0.35)
        self.assertTrue(result["limit_exceeded"])
        self.assertLess(result["baseline_rss_bytes"], result["max_mib"] * model.MIB)
        self.assertGreater(result["peak_rss_bytes"], result["max_mib"] * model.MIB)
        self.assertLess(result["request_to_shutdown_seconds"], 6)

    def runtime(self):
        proc = Mock(pid=43123)
        proc.poll.return_value = None
        return model.Runtime(proc, 1234, time.monotonic() + 5)

    def test_equal_is_allowed_then_one_byte_over_stops_before_request(self):
        runtime = self.runtime()
        report = {}
        with (
            patch.object(model, "group_rss", side_effect=[model.MIB, model.MIB + 1]),
            patch.object(model.MemoryWatch, "interval", 30),
            patch.object(os, "killpg") as kill,
            patch("http.client.HTTPConnection") as client,
        ):
            runtime.monitor(1, report)
            try:
                with self.assertRaisesRegex(model.Unavailable, "--max-mib"):
                    runtime.predict("gemma3:4b", b"x")
            finally:
                runtime.memory.close()
            runtime.signal_group(signal.SIGTERM)
            runtime.signal_group(signal.SIGKILL)
            kill.assert_called_once_with(runtime.process.pid, signal.SIGKILL)
            client.assert_not_called()
        self.assertEqual(
            report["runtime_memory"],
            {"peak_rss_bytes": model.MIB + 1, "samples": 2, "limit_exceeded": True},
        )

    def test_unreadable_memory_skips_before_upload_and_redacts_failure(self):
        runtime = self.runtime()
        report = {}
        with (
            patch.object(model, "group_rss", side_effect=PermissionError("private")),
            patch.object(os, "killpg") as kill,
            self.assertRaisesRegex(model.Unavailable, "Cannot measure") as error,
        ):
            runtime.monitor(2, report)
        runtime.memory.close()
        kill.assert_called_once_with(runtime.process.pid, signal.SIGKILL)
        self.assertNotIn("private", str(error.exception))
        self.assertIsNone(report["runtime_memory"]["peak_rss_bytes"])
        self.assertEqual(report["runtime_memory"]["samples"], 0)

    def test_linux_reads_only_members_and_handles_a_vanished_runner(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, data in (("1", "8 3 0"), ("2", "9 4 0"), ("3", "x"), ("4", ""), ("sys", "")):
                (root / name).mkdir()
                (root / name / "statm").write_text(data)

            def group(pid):
                if pid == 4:
                    raise ProcessLookupError
                return 90 if pid == 3 else 40

            with patch.object(os, "getpgid", side_effect=group):
                self.assertEqual(model_memory._linux(40, root), 7 * os.sysconf("SC_PAGE_SIZE"))
                with self.assertRaises(OSError):
                    model_memory._linux(90, root)

    def test_missing_group_never_reports_zero_bytes(self):
        with (
            patch.object(model_memory.sys, "platform", "linux"),
            patch.object(model_memory, "_linux", return_value=0),
            self.assertRaises(OSError),
        ):
            model_memory.group_rss(42)
