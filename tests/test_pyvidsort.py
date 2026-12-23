import errno
import io
import os
import shutil
import signal
import stat
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import organize
from pyvidsort.cli import main


class SortTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name)
        self.dest = self.source / "sorted"
        self.video = self.source / "clip.MOV"
        self.video.write_bytes(b"video")

    def test_preview_writes_nothing(self):
        organize(self.source, self.dest)
        self.assertFalse(self.dest.exists())

    def test_date_preserves_original(self):
        organize(self.source, self.dest, apply=True)
        date = datetime.fromtimestamp(self.video.stat().st_mtime)
        target = self.dest / date.strftime("%Y/%m") / self.video.name
        self.assertEqual(target.read_bytes(), self.video.read_bytes())

    def test_format_filters_and_skips_existing(self):
        (self.source / "notes.txt").touch()
        organize(self.source, self.dest, "format", True)
        self.assertEqual(list(self.dest.iterdir()), [self.dest / "mov"])
        self.video.write_bytes(b"changed")
        organize(self.source, self.dest, "format", True)
        self.assertEqual((self.dest / "mov/clip.MOV").read_bytes(), b"video")

    def files(self):
        return sorted(p.name for p in (self.dest / "mov").iterdir())

    def test_interrupted_copy_is_removed_and_rerun_completes(self):
        def stop(original, copy):
            copy.write(original.read(2))
            raise KeyboardInterrupt

        output = io.StringIO()
        args = ["organize", str(self.source), str(self.dest), "--by", "format", "--apply"]
        with (
            patch.object(shutil, "copyfileobj", side_effect=stop),
            redirect_stderr(output),
        ):
            self.assertEqual(main(args), 130)
        self.assertIn("Rerun to copy the remaining files", output.getvalue())
        self.assertEqual(self.files(), [])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 0)
        self.assertEqual(self.files(), ["clip.MOV"])
        self.assertEqual((self.dest / "mov/clip.MOV").read_bytes(), b"video")

    def test_killed_copy_never_uses_the_final_name(self):
        script = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "from pyvidsort import organize as run\n"
            "import pyvidsort.organize\n"
            "module = sys.modules['pyvidsort.organize']\n"
            "def stall(original, copy):\n"
            "    copy.write(original.read(2)); copy.flush()\n"
            "    print('copying', flush=True); time.sleep(60)\n"
            "module.shutil.copyfileobj = stall\n"
            "run(Path(sys.argv[1]), Path(sys.argv[2]), 'format', True)\n"
        )
        child = subprocess.Popen(
            [sys.executable, "-c", script, str(self.source), str(self.dest)],
            stdout=subprocess.PIPE,
            cwd=Path(__file__).parents[1],
        )
        try:
            self.assertEqual(child.stdout.readline().strip(), b"copying")
        finally:
            child.send_signal(signal.SIGKILL)
            child.communicate()
        (left,) = self.files()
        self.assertTrue(left.startswith(".pyvidsort-") and left.endswith(".part"))
        self.assertEqual(organize(self.source, self.dest, "format", True), 0)
        self.assertEqual((self.dest / "mov/clip.MOV").read_bytes(), b"video")

    def test_existing_target_with_another_size_is_reported(self):
        target = self.dest / "mov/clip.MOV"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"vi")
        (self.source / "other.mov").write_bytes(b"other")
        args = ["organize", str(self.source), str(self.dest), "--by", "format"]
        for extra in ([], ["--apply"]):
            output = io.StringIO()
            with self.subTest(extra=extra), redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(main([*args, *extra]), 1)
            self.assertIn("different size", output.getvalue())
        self.assertEqual(target.read_bytes(), b"vi")
        self.assertEqual((target.parent / "other.mov").read_bytes(), b"other")

    def test_source_changed_during_copy_is_not_published(self):
        def grow(original, copy):
            copy.write(original.read())
            with self.video.open("ab") as f:
                f.write(b"more")

        with (
            patch.object(shutil, "copyfileobj", side_effect=grow),
            self.assertRaisesRegex(OSError, "changed"),
        ):
            organize(self.source, self.dest, "format", True)
        self.assertEqual(self.files(), [])

    @unittest.skipUnless(hasattr(os, "chflags"), "Requires file flags")
    def test_locked_source_is_copied(self):
        target = self.dest / "mov/clip.MOV"
        os.chflags(self.video, stat.UF_IMMUTABLE)
        try:
            self.assertEqual(organize(self.source, self.dest, "format", True), 0)
            self.assertEqual(self.files(), ["clip.MOV"])
            self.assertEqual(target.read_bytes(), b"video")
            self.assertTrue(target.stat().st_flags & stat.UF_IMMUTABLE)
        finally:
            for path in (self.video, target, *self.dest.glob("mov/.pyvidsort-*")):
                if path.exists():
                    os.chflags(path, 0)

    def test_volume_without_hard_links_and_late_target(self):
        def unsupported(*args, **kwargs):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        with patch.object(os, "link", side_effect=unsupported):
            organize(self.source, self.dest, "format", True)
        self.assertEqual(self.files(), ["clip.MOV"])
        self.assertEqual(
            (self.dest / "mov/clip.MOV").stat().st_mtime_ns, self.video.stat().st_mtime_ns
        )
        for link in (os.link, unsupported):
            target = self.dest / "mov/clip.MOV"
            target.unlink()

            def late(original, copy, target=target):
                copy.write(original.read())
                target.write_bytes(b"mine")

            with (
                self.subTest(link=link),
                patch.object(shutil, "copyfileobj", side_effect=late),
                patch.object(os, "link", side_effect=link),
                self.assertRaises(FileExistsError),
            ):
                organize(self.source, self.dest, "format", True)
            self.assertEqual(target.read_bytes(), b"mine")
            self.assertEqual(self.files(), ["clip.MOV"])
