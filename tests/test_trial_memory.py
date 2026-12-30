"""Bounded trial measurements use a fresh peak and never retain process identities."""

import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools import trial_memory


class Gone(Exception):
    pass


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.parent = Mock()
        self.parent.memory_info.return_value.rss = 40
        self.child = Mock()
        self.child.memory_info.return_value.rss = 60
        self.parent.children.return_value = [self.child]
        self.backend = SimpleNamespace(Process=lambda: self.parent, NoSuchProcess=Gone, Error=Gone)
        injected = patch.dict("sys.modules", psutil=self.backend)
        injected.start()
        self.addCleanup(injected.stop)

    def test_each_pass_starts_fresh_and_totals_live_descendants(self):
        with trial_memory.observe_memory(True) as first:
            self.child.memory_info.return_value.rss = 10
        with trial_memory.observe_memory(True) as second:
            pass
        self.assertEqual(first["peak_rss_bytes"], 100)
        self.assertEqual(second["peak_rss_bytes"], 50)
        self.assertGreaterEqual(second["samples"], 2)
        self.assertEqual(second["missed_samples"], 0)
        self.parent.children.assert_called_with(recursive=True)
        self.assertEqual(
            set(first), {"scope", "peak_rss_bytes", "interval_ms", "samples", "missed_samples"}
        )

    def test_exited_child_and_unavailable_snapshot_are_distinct(self):
        self.child.memory_info.side_effect = Gone
        with trial_memory.observe_memory(True) as observed:
            pass
        self.assertEqual(observed["peak_rss_bytes"], 40)
        self.assertEqual(observed["missed_samples"], 0)
        self.parent.children.side_effect = PermissionError("private-process")
        with trial_memory.observe_memory(True) as missing:
            pass
        self.assertIsNone(missing["peak_rss_bytes"])
        self.assertEqual(missing["samples"], 0)
        self.assertGreaterEqual(missing["missed_samples"], 2)
        self.assertNotIn("private-process", json.dumps(missing))

    def test_disabled_and_missing_dependency(self):
        with patch.dict("sys.modules", psutil=None):
            with trial_memory.observe_memory(False) as result:
                self.assertIsNone(result)
            with self.assertRaisesRegex(SystemExit, "psutil"):
                trial_memory.require_sampler()

    def test_worker_recovers_and_captures_an_interior_peak(self):
        sampled = threading.Event()
        readings = iter([10, None, 90])

        def read(_):
            value = next(readings, 20)
            if value is None:
                raise RuntimeError("private backend error")
            if value == 90:
                sampled.set()
            return value

        with (
            patch.object(trial_memory, "INTERVAL_MS", 1),
            patch.object(trial_memory, "resident_bytes", read),
            trial_memory.observe_memory(True) as result,
        ):
            self.assertTrue(sampled.wait(2))
        self.assertEqual(result["missed_samples"], 1)
        self.assertEqual(result["peak_rss_bytes"], 90)
        self.assertGreaterEqual(result["samples"], 3)

    def test_stage_error_survives_monitor_shutdown(self):
        with (
            self.assertRaisesRegex(RuntimeError, "measurement stopped"),
            trial_memory.observe_memory(True),
        ):
            self.parent.children.side_effect = ValueError("private backend error")
            raise RuntimeError("measurement stopped")
