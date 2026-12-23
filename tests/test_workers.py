"""Check the shared worker across terminals and browser requests."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import resources
from pyvidsort.cli import parser, run
from tests.test_web import ReviewFixture


class WorkerTests(unittest.TestCase):
    def test_separate_process_and_directory_cannot_overlap(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            root = base / "media"
            root.mkdir()
            source = root / "sample.mp4"
            source.write_bytes(b"never decode")
            other = base / "other"
            command = ["scan", str(root), "--volume", "Test", "--work-dir", str(other), "--json"]

            def contender():
                return subprocess.run(
                    [sys.executable, "-B", "-m", "pyvidsort", *command],
                    text=True,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )

            def hold(*args, **kwargs):
                result = contender()
                self.assertEqual(result.returncode, 2, result)
                self.assertIn("media job", result.stdout)
                self.assertFalse((other / "catalog.sqlite").exists())
                # Metadata queries in an independent catalog do not consume the slot.
                run(parser().parse_args(["find", "--work-dir", str(base / "metadata")]))
                raise KeyboardInterrupt

            with patch("pyvidsort.cli.scan", hold), self.assertRaises(KeyboardInterrupt):
                run(parser().parse_args(["scan", str(root), "--work-dir", str(base / "first")]))
            result = contender()
            self.assertEqual(result.returncode, 0, result)
            self.assertEqual(json.loads(result.stdout)["files"], 1)
            self.assertEqual(source.read_bytes(), b"never decode")

    def test_lock_released_after_process_termination(self):
        code = (
            "from pyvidsort.resources import media_job\n"
            "with media_job():\n"
            " print('ready',flush=True)\n"
            " input()\n"
        )
        with subprocess.Popen(
            [sys.executable, "-B", "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as child:
            try:
                self.assertEqual(child.stdout.readline(), b"ready\n")
                with self.assertRaises(resources.MediaBusy), resources.media_job():
                    self.fail("unexpected concurrent job")
            finally:
                child.terminate()
                child.wait(timeout=5)
        with resources.media_job():
            pass

    def test_untrusted_slot_rejected_without_modifying_file(self):
        with tempfile.TemporaryDirectory() as temp:
            slot = Path(temp) / "worker"
            secret = Path(temp) / "private"
            secret.write_bytes(b"unchanged")
            with patch.object(resources, "WORKER", slot):
                for link in (slot.symlink_to, lambda path: os.link(path, slot)):
                    link(secret)
                    with self.assertRaises((OSError, ValueError)), resources.media_job():
                        self.fail("untrusted slot")
                    slot.unlink()
                self.assertEqual(secret.read_bytes(), b"unchanged")
                with resources.media_job():
                    self.assertEqual(slot.stat().st_size, 0)
                    self.assertFalse(slot.stat().st_mode & 0o077)


class BrowserWorkerTests(ReviewFixture):
    def test_preview_queue_is_bounded_and_releases_on_disconnect(self):
        self.launch()
        slots = self.server.preview_slots
        a, b = socket.socketpair()
        with a, b:
            b.close()
            with self.assertRaises(BrokenPipeError), self.server.preview_slot(a):
                self.fail("disconnected preview admitted")
        try:
            for _ in range(8):
                self.assertTrue(slots.acquire(blocking=False))
            with patch.object(self.server, "run_decoder") as decoder:
                self.assertEqual(self.request(self.media + "poster")[0], 409)
                decoder.assert_not_called()
                self.assertEqual(self.request(self.media + "original", method="HEAD")[0], 200)
        finally:
            for _ in range(8):
                slots.release()

    def test_cached_frames_and_direct_ranges_survive_busy_worker(self):
        self.launch()

        def render(args, *unused):
            args[-1].write_bytes(b"generated")

        with patch.object(self.server, "run_decoder", side_effect=render) as decoder:
            self.assertEqual(self.request(self.media + "poster")[2], b"generated")
            with resources.media_job():
                self.assertEqual(self.request(self.media + "poster")[2], b"generated")
                self.assertEqual(
                    self.request(self.media + "original", {"Range": "bytes=0-1"})[2], b"01"
                )
                self.assertEqual(self.request(self.media + "clip/0")[0], 409)
                self.assertEqual(decoder.call_count, 1)
            self.assertEqual(self.request(self.media + "clip/0")[2], b"generated")
            self.assertEqual(decoder.call_count, 2)
