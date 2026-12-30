"""Generate the interruption states entirely inside temporary test directories."""

import io
import os
import shutil
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import purge
from pyvidsort.review import Stale
from tools import prepare_usb_purge as trial
from tools.benchmark_macos import simulated


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.drive = Path("/Volumes/Synthetic USB")
        create = patch.object(trial.tempfile, "mkdtemp", side_effect=AssertionError("created work"))
        self.addCleanup(create.stop)
        create.start()

    def test_check_reports_preflight_without_a_terminal(self):
        with (
            patch("sys.argv", ["prepare_usb_purge", str(self.drive), "--check"]),
            patch("sys.platform", "darwin"),
            patch("sys.stdin.isatty", return_value=False),
            redirect_stdout(io.StringIO()) as output,
            patch.object(trial, "check_drive", return_value=nullcontext()) as check,
        ):
            trial.main()
        check.assert_called_once_with(self.drive)
        self.assertIn("preflight passed", output.getvalue())
        self.assertNotIn(str(self.drive), output.getvalue())

    def test_check_reports_exclusive_rename_refusal(self):
        fd = 42
        info = SimpleNamespace(st_dev=15, st_ino=2)
        with (
            patch("sys.argv", ["prepare_usb_purge", str(self.drive), "--check"]),
            patch("sys.platform", "darwin"),
            patch.object(Path, "resolve", return_value=self.drive),
            patch.object(Path, "is_mount", return_value=True),
            patch.object(Path, "lstat", return_value=info),
            patch.object(os, "open", return_value=fd) as open_drive,
            patch.object(os, "fstat", return_value=info),
            patch.object(os, "close") as close_drive,
            patch.object(trial.device_reads, "mac_reader", return_value=("ioreg", "usb", None)),
            patch.object(
                trial.quarantine, "require_moves", side_effect=Stale("No exclusive rename support.")
            ) as require_moves,
            redirect_stderr(io.StringIO()) as output,
            self.assertRaises(SystemExit) as stopped,
        ):
            trial.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn("No exclusive rename support", output.getvalue())
        open_drive.assert_called_once_with(self.drive, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        require_moves.assert_called_once_with(fd)
        close_drive.assert_called_once_with(fd)

    def test_check_reports_symlink_loop_without_opening_the_path(self):
        with (
            patch("sys.argv", ["prepare_usb_purge", str(self.drive), "--check"]),
            patch("sys.platform", "darwin"),
            patch.object(Path, "resolve", side_effect=RuntimeError("Symlink loop from 'drive'")),
            patch.object(os, "open", side_effect=AssertionError("opened a symlink loop")),
            redirect_stderr(io.StringIO()) as output,
            self.assertRaises(SystemExit) as stopped,
        ):
            trial.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn("symlink loop", output.getvalue())

    def test_modes_cannot_be_combined(self):
        with (
            patch(
                "sys.argv", ["prepare_usb_purge", str(self.drive), "--check", "--prepare", "trash"]
            ),
            redirect_stderr(io.StringIO()) as output,
            self.assertRaises(SystemExit) as stopped,
        ):
            trial.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("not allowed with argument", output.getvalue())


class PreparationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "trial"
        self.local = self.base / "local"
        self.local.mkdir()
        self.neighbor = self.base / "other.mp4"
        self.neighbor.write_bytes(b"do not touch")

    def prepare(self, case):
        session, record = simulated(
            lambda: trial.prepare(self.root, self.local, case, self.base.stat())
        )
        self.assertEqual(record["state"], "purging")
        self.assertEqual(self.neighbor.read_bytes(), b"do not touch")
        self.assertEqual(
            (self.root / "keeper.mp4").read_bytes(), (self.local / "sample/a/001.mp4").read_bytes()
        )
        staged = self.root / record["archive"] / record["purge"]["staged"]
        return session, record, staged

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_after_removal_verifies_the_survivor_without_closing(self):
        session, record, staged = self.prepare("missing")
        self.assertFalse(staged.exists())
        self.assertEqual(purge.inspect_missing(session, record)["survivors"], ["keeper.mp4"])
        self.assertNotIn("delta_bytes", record["purge"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_staged_file_survives_and_moving_it_blocks_closure(self):
        session, record, staged = self.prepare("trash")
        self.assertEqual(staged.read_bytes(), (self.root / "keeper.mp4").read_bytes())
        staged.rename(self.base / "outside-trial.mp4")
        with (
            patch.object(purge, "known_id", return_value=True),
            self.assertRaisesRegex(Stale, "Trash"),
        ):
            purge.inspect_missing(session, record)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_cancel_preserves_both_files(self):
        with (
            redirect_stdout(io.StringIO()),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value=""),
            self.assertRaisesRegex(ValueError, "did not reach"),
        ):
            trial.prepare(self.root, self.local, "missing", self.base.stat())
        (archived,) = (self.root / ".pyvidsort-quarantine").glob("*/original.mp4")
        self.assertEqual(archived.read_bytes(), (self.root / "keeper.mp4").read_bytes())

    def test_symlink_is_refused_before_device_lookup(self):
        link = self.base / "redirect"
        link.symlink_to(self.local, target_is_directory=True)
        with (
            patch.object(trial.device_reads, "mac_reader") as reader,
            self.assertRaisesRegex(ValueError, "direct"),
            trial.check_drive(link),
        ):
            self.fail("A symlink is not a mount point")
        reader.assert_not_called()

    def test_existing_directory_is_never_reused(self):
        self.root.mkdir()
        with self.assertRaises(FileExistsError):
            trial.make_pair(self.root, self.neighbor, self.base.stat())
        self.assertFalse(list(self.root.iterdir()))

    def test_changed_mount_never_creates_a_trial(self):
        with self.assertRaisesRegex(ValueError, "drive changed"):
            trial.make_pair(self.root, self.neighbor, self.local.stat())
        self.assertFalse(self.root.exists())

    def test_non_usb_is_refused_before_creating_anything(self):
        with (
            patch.object(
                trial.device_reads, "mac_reader", return_value=("ioreg", "internal", None)
            ),
            self.assertRaisesRegex(ValueError, "USB"),
            trial.check_drive(self.base),
        ):
            self.fail("Unexpected drive approval")
        self.assertFalse(self.root.exists())
        self.assertEqual(self.neighbor.read_bytes(), b"do not touch")
