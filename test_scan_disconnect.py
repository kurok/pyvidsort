"""Exercise inventory races with disposable directories and no external media."""

import errno
import io
import json
import os
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import media
from pyvidsort.cli import main


class DisconnectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / "input"
        self.home = self.base / "work"
        for branch in ("a", "b"):
            folder = self.root / branch
            folder.mkdir(parents=True)
            (folder / "take.mp4").write_bytes(b"original")
        self.scan()
        self.uid = self.invoke("find", "--path", "b/take.mp4")["items"][0]["id"]
        self.invoke("tag", "add", self.uid, "--tag", "coast")

    def invoke(self, *args, code=0, text=False):
        out = io.StringIO()
        options = [] if text else ["--json"]
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            status = main([*map(str, args), "--work-dir", str(self.home), *options])
        self.assertEqual(status, code, out.getvalue())
        return out.getvalue() if text else json.loads(out.getvalue())

    def scan(self, *args, code=0):
        return self.invoke("scan", self.root, "-r", "--volume", "Trial", *args, code=code)

    def verify_interruption(self):
        state = self.invoke("catalog", "stats")["roots"][0]
        self.assertEqual(state["state"], "incomplete")
        self.assertEqual(state["catalog_entries"], 2)
        with patch.object(media, "open_checked", side_effect=AssertionError):
            self.assertEqual(self.invoke("find")["files"], 0)
            self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
            (item,) = self.invoke("find", "--tag", "coast", "--include-offline")["items"]
            self.assertFalse(item["online"])
            self.assertFalse(item["complete"])
            self.assertEqual(item["id"], self.uid)
            self.assertIn("scan incomplete", self.invoke("find", "--offline-only", text=True))
            self.invoke("decide", self.uid, "--keep", code=2)
            self.invoke("duplicates", "--volume", "Trial", code=2)
        self.assertTrue(self.scan()["complete"])
        self.assertEqual(self.invoke("find", "--tag", "coast")["items"][0]["id"], self.uid)
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 0)
        self.assertEqual(
            self.invoke("duplicates", "--volume", "Trial")["logical_potential_bytes"], 8
        )

    @contextmanager
    def substitute(self, folder):
        parked = self.base / "parked"
        replacement = self.base / "replacement"
        replacement.mkdir()
        (replacement / "foreign.mp4").write_bytes(b"temporary")
        folder.rename(parked)
        replacement.rename(folder)
        try:
            yield
        finally:
            folder.rename(replacement)
            parked.rename(folder)

    def test_root_replaced_only_while_enumerating(self):
        walk = os.fwalk

        def switched(*args, **kwargs):
            with self.substitute(self.root):
                yield from walk(*args, **kwargs)

        with patch.object(os, "fwalk", switched):
            report = self.scan("--details", code=1)
        self.assertEqual(report["clips"], [])
        self.assertFalse(report["complete"])
        self.verify_interruption()

    def test_subdirectory_replaced_before_descent(self):
        walk = os.fwalk

        def switched(*args, **kwargs):
            stream = walk(*args, **kwargs)
            yield next(stream)
            with self.substitute(self.root / "b"):
                yield from stream

        with patch.object(os, "fwalk", switched):
            report = self.scan("--details", code=1)
        self.assertEqual([i["path"] for i in report["clips"]], ["a/take.mp4"])
        self.verify_interruption()

    def test_missing_walk_is_different_from_empty_directory(self):
        with patch.object(os, "fwalk", return_value=iter([])):
            report = self.scan(code=1)
        self.assertTrue(report["errors"])
        self.verify_interruption()
        self.root.rename(self.base / "old")
        self.root.mkdir()
        report = self.scan("--confirm-root")
        self.assertTrue(report["complete"])
        self.assertEqual(self.invoke("catalog", "stats")["roots"][0]["catalog_entries"], 0)

    def test_silent_early_end_keeps_the_unvisited_branch(self):
        walk = os.fwalk

        def interrupted(*args, **kwargs):
            stream = walk(*args, **kwargs)
            try:
                yield next(stream)
                yield next(stream)
            finally:
                stream.close()

        with patch.object(os, "fwalk", interrupted):
            report = self.scan(code=1)
        self.assertEqual(report["files"], 1)
        self.verify_interruption()

    def test_unreadable_directory_preserves_the_tagged_clip(self):
        folder = self.root / "b"
        mode = folder.stat().st_mode & 0o777
        try:
            folder.chmod(0)
            if os.access(folder, os.R_OK):
                self.skipTest("Current account can bypass directory permissions")
            report = self.scan(code=1)
            self.assertFalse(report["complete"])
            self.assertEqual(report["files"], 1)
        finally:
            folder.chmod(mode)
        self.verify_interruption()

    def test_stable_decoder_failure_is_local_and_only_corruption_is_cached(self):
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(
                media,
                "probe",
                side_effect=[media.UnsupportedMedia("broken"), media.ProbeTimeout("deadline")],
            ),
        ):
            report = self.scan("--profile", "light", code=1)
        self.assertTrue(report["complete"])
        self.assertEqual(
            report["recording_issues"], {"a/take.mp4": "broken", "b/take.mp4": "deadline"}
        )
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(media, "probe", return_value={"duration": 4}) as probe,
        ):
            repeat = self.scan("--profile", "light", code=1)
        self.assertEqual(probe.call_count, 1)
        self.assertTrue(repeat["complete"])
        self.assertEqual(repeat["recording_issues"], {"a/take.mp4": "broken"})

    def test_unplug_while_probing_is_not_a_broken_recording(self):
        for fault in (errno.EIO, errno.ENODEV, errno.ETIMEDOUT):
            with (
                self.subTest(errno=fault),
                patch.object(media, "tool", return_value="test fd"),
                patch.object(
                    media, "probe", side_effect=OSError(fault, "drive unavailable")
                ) as probe,
            ):
                report = self.scan("--profile", "light", code=1)
                self.assertFalse(report["complete"])
                self.assertEqual(probe.call_count, 1)
                self.assertEqual(report["recording_issues"], {})
                self.verify_interruption()

    def test_disappearance_in_decoder_error_still_checks_the_open_file(self):
        first = self.root / "a" / "take.mp4"
        away = self.base / "temporarily-away"

        def failed(*args):
            first.rename(away)
            raise media.UnsupportedMedia("decoder exited")

        try:
            with (
                patch.object(media, "tool", return_value="test fd"),
                patch.object(media, "probe", side_effect=failed) as probe,
            ):
                report = self.scan("--profile", "deep", code=1)
                self.assertFalse(report["complete"])
                self.assertEqual(report["recording_issues"], {})
                self.assertEqual(probe.call_count, 1)
        finally:
            away.rename(first)
        self.verify_interruption()

    def test_disappearing_path_before_open_does_not_drop_prior_rows(self):
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(media, "open_checked", side_effect=FileNotFoundError("lost path")),
        ):
            report = self.scan("--profile", "light", "--exclude", "b", code=1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["recording_issues"], {})
        self.verify_interruption()

    def test_time_limit_requires_a_full_rescan(self):
        self.assertFalse(self.scan("--max-seconds", "0", code=1)["complete"])
        self.verify_interruption()

    def test_recursive_filter_is_intentional(self):
        self.assertTrue(self.scan("--exclude", "b")["complete"])
        self.assertEqual(self.invoke("find", "--include-offline")["files"], 1)
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 0)
        self.assertTrue(self.scan()["complete"])
        self.assertEqual(self.invoke("find", "--tag", "coast")["items"][0]["id"], self.uid)
