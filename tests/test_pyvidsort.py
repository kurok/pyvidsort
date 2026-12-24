import errno
import io
import os
import shutil
import signal
import stat
import subprocess
import sys
import unicodedata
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


class ExistingTargetTests(unittest.TestCase):
    """A target counts as copied only if every byte is the same."""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.dest = self.base / "sorted"
        # Larger than two blocks, so a difference can hide between equal ends.
        self.data = bytes(range(256)) * 9000
        self.other = bytearray(self.data)
        self.other[len(self.data) // 2] ^= 1
        self.first = self.clip("card1/clip.mov", self.data)

    def clip(self, name, data):
        path = self.base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        when = datetime(2026, 5, 15, 12).timestamp()
        os.utime(path, (when, when))
        return path

    def run_main(self, folder, *extra, by="format"):
        out, err = io.StringIO(), io.StringIO()
        args = ["organize", str(self.base / folder), str(self.dest), "--by", by, *extra]
        with redirect_stdout(out), redirect_stderr(err):
            status = main(args)
        return status, out.getvalue(), err.getvalue()

    def target(self, by="format", name="clip.mov"):
        return self.dest / ("2026/05" if by == "date" else "mov") / name

    def assert_conflict(self, result, reason, source, target):
        status, out, err = result
        self.assertEqual(status, 1)
        (line,) = [text for text in err.splitlines() if text.startswith("Not copied.")]
        for part in (reason, str(source), str(target)):
            self.assertIn(part, line)
        self.assertIn("Check them before you erase the source.", err)
        self.assertIn("another name if both clips are in the source folder", err)
        self.assertNotIn(f"Skipping existing {target} ", out)
        self.assertNotIn(f"Copied {source} ", out)

    def test_other_content_with_the_same_name_month_and_size(self):
        last = bytearray(self.data)
        last[-1] ^= 1
        for by in ("date", "format"):
            for label, data in (("middle", self.other), ("last byte", last)):
                with self.subTest(by=by, difference=label):
                    shutil.rmtree(self.dest, ignore_errors=True)
                    target = self.target(by)
                    self.assertEqual(self.run_main("card1", "--apply", by=by)[0], 0)
                    second = self.clip("card2/clip.mov", data)
                    extra = self.clip("card2/new.mov", b"new")
                    before = target.stat()
                    result = self.run_main("card2", "--apply", by=by)
                    self.assert_conflict(result, "different content", second, target)
                    self.assertIn(f"Copied {extra} ", result[1])
                    self.assertEqual(target.with_name("new.mov").read_bytes(), b"new")
                    self.assertEqual(target.read_bytes(), self.data)
                    self.assertEqual(target.stat().st_mtime_ns, before.st_mtime_ns)
                    self.assertEqual(second.read_bytes(), data)
                    self.assertEqual(len(list(target.parent.iterdir())), 2)

    def test_same_content_is_skipped(self):
        for by in ("date", "format"):
            with self.subTest(by=by):
                self.assertEqual(self.run_main("card1", "--apply", by=by)[0], 0)
                self.clip("card2/clip.mov", self.data)
                for folder in ("card1", "card2"):
                    status, out, err = self.run_main(folder, "--apply", by=by)
                    self.assertEqual(status, 0)
                    self.assertEqual(out, f"Skipping existing {self.target(by)} (same content)\n")
                    self.assertIn("Equal files are read in full", err)
                    self.assertNotIn("Not copied", err)

    def test_preview_compares_only_the_size_and_says_so(self):
        self.run_main("card1", "--apply")
        second = self.clip("card2/clip.mov", self.other)
        with patch("pyvidsort.duplicates.identical", side_effect=AssertionError):
            status, out, err = self.run_main("card2")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(
            out,
            f"Would compare {second} with {self.target()} (same size, content not compared)\n",
        )

    def test_folder_or_link_is_never_a_copy(self):
        target = self.target()
        target.parent.mkdir(parents=True)

        def folder():
            target.mkdir()
            # A folder can report the size of the clip.
            self.clip("card1/clip.mov", bytes(target.lstat().st_size))

        def link(to):
            target.symlink_to(to)
            # Give the clip the size of the link itself, then of the file behind it.
            self.clip("card1/clip.mov", bytes(target.lstat().st_size))

        def link_to_copy():
            target.symlink_to(self.clip("elsewhere/clip.mov", self.data))
            self.clip("card1/clip.mov", self.data)

        cases = {
            "folder": folder,
            "link": lambda: link(self.first),
            "broken link": lambda: link(self.base / "missing.mov"),
            "link to the same content": link_to_copy,
        }
        for label, make in cases.items():
            make()
            for extra in ([], ["--apply"]):
                with self.subTest(target=label, extra=extra):
                    result = self.run_main("card1", *extra)
                    self.assert_conflict(result, "different size or type", self.first, target)
            if target.is_symlink():
                target.unlink()
            else:
                target.rmdir()

    @unittest.skipIf(os.geteuid() == 0, "Root can read every file")
    def test_unreadable_file_is_not_a_copy(self):
        self.run_main("card1", "--apply")
        target = self.target()
        self.clip("card1/new.mov", b"new")
        for locked in (target, self.first):
            with self.subTest(locked=locked.parent.name):
                locked.chmod(0)
                try:
                    result = self.run_main("card1", "--apply")
                finally:
                    locked.chmod(0o600)
                self.assert_conflict(result, f"({locked}: Permission denied)", self.first, target)
                self.assertEqual(self.target(name="new.mov").read_bytes(), b"new")
        self.assertEqual(target.read_bytes(), self.data)

    def during_comparison(self, action):
        """Run an action after the first block of the comparison."""
        from pyvidsort import duplicates

        real, calls = duplicates.read, []

        def read(*args):
            data = real(*args)
            calls.append(len(data))
            if len(calls) == 1:
                action()
            return data

        with patch.object(duplicates, "read", side_effect=read):
            result = self.run_main("card1", "--apply")
        self.assertTrue(calls)
        return result

    def test_file_changed_during_the_comparison_is_not_a_copy(self):
        self.run_main("card1", "--apply")
        target = self.target()

        def grow(path):
            with path.open("ab") as f:
                f.write(b"more")

        def replace(path):
            # The open file stays intact. Only its name now leads to another clip.
            self.clip("new/clip.mov", self.other).replace(path)

        for change in (grow, replace):
            for changed in (self.first, target):
                with self.subTest(change=change.__name__, changed=changed.parent.name):
                    result = self.during_comparison(
                        lambda change=change, changed=changed: change(changed)
                    )
                    self.assert_conflict(
                        result, f"({changed}: File changed during read)", self.first, target
                    )
                changed.write_bytes(self.data)

    def test_every_existing_file_is_compared(self):
        self.clip("card1/a.mov", b"same")
        self.clip("card1/z.mov", b"same")
        self.run_main("card1", "--apply")
        self.first.write_bytes(self.other)
        result = self.run_main("card1", "--apply")
        self.assert_conflict(result, "different content", self.first, self.target())
        for name in ("a.mov", "z.mov"):
            self.assertIn(f"Skipping existing {self.target(name=name)} (same content)", result[1])
        self.assertEqual(result[2].count("Comparing existing files"), 1)

    def test_same_file_is_not_a_second_copy(self):
        def source_is_target(folder):
            folder.mkdir()
            shutil.copy2(self.first, folder)
            return folder

        def linked_folder(folder):
            folder.symlink_to(self.first.parent)
            return self.first.parent

        def hard_link(folder):
            folder.mkdir()
            os.link(self.first, folder / self.first.name)
            return self.first.parent

        for by in ("date", "format"):
            for make in (source_is_target, linked_folder, hard_link):
                shutil.rmtree(self.dest, ignore_errors=True)
                target = self.target(by)
                target.parent.parent.mkdir(parents=True)
                folder = make(target.parent)
                for extra in ([], ["--apply"]):
                    with (
                        self.subTest(by=by, case=make.__name__, extra=extra),
                        patch("pyvidsort.duplicates.identical", side_effect=AssertionError),
                    ):
                        result = self.run_main(folder, *extra, by=by)
                        source = folder / self.first.name
                        self.assert_conflict(result, "the source file itself", source, target)
                        self.assertIn("can delete both", result[2])
                        self.assertNotIn("Compare it with", result[2])
                        self.assertEqual(result[1], "")
                self.assertEqual(self.first.read_bytes(), self.data)

    def test_error_without_a_file_is_reported(self):
        self.run_main("card1", "--apply")
        error = OSError(errno.EIO, "Input/output error", "somewhere")
        with patch("pyvidsort.duplicates.identical", side_effect=error):
            result = self.run_main("card1", "--apply")
        self.assert_conflict(result, f"compared ({error})", self.first, self.target())

    def test_pause_file_is_ignored(self):
        self.run_main("card1", "--apply")
        home = self.base / "home"
        home.mkdir()
        for folder in (home, self.first.parent, self.dest, self.target().parent):
            (folder / "pause").touch()
        with patch.dict(os.environ, PYVIDSORT_HOME=str(home)):
            status, out, _ = self.run_main("card1", "--apply")
        self.assertEqual(status, 0)
        self.assertIn("(same content)", out)

    def test_read_error_and_lost_source(self):
        self.clip("card1/later.mov", b"later")
        self.run_main("card1", "--apply")

        def fail():
            raise OSError(errno.EIO, "Input/output error")

        def disconnect():
            self.first.parent.rename(self.base / "away")
            fail()

        # One damaged clip does not stop the others.
        result = self.during_comparison(fail)
        self.assert_conflict(
            result, f"({self.first}: Input/output error)", self.first, self.target()
        )
        self.assertIn("later.mov (same content)", result[1])
        status, out, err = self.during_comparison(disconnect)
        self.assertEqual((status, out), (2, ""))
        self.assertIn(f"No such file or directory: '{self.first}'", err)
        self.assertEqual(self.target().read_bytes(), self.data)

    def test_rerun_after_an_interruption(self):
        second = self.clip("card1/second.mov", b"second")
        real = shutil.copyfileobj

        def stop(original, copy):
            if original.name == str(second):
                copy.write(original.read(2))
                raise KeyboardInterrupt
            real(original, copy)

        with patch.object(shutil, "copyfileobj", side_effect=stop):
            self.assertEqual(self.run_main("card1", "--apply")[0], 130)
        self.assertEqual(list(self.target().parent.iterdir()), [self.target()])
        # What a killed copy leaves behind.
        partial = self.target(name=".pyvidsort-0123.part")
        partial.write_bytes(b"se")

        def interrupt():
            raise KeyboardInterrupt

        status, _, err = self.during_comparison(interrupt)
        self.assertEqual(status, 130)
        self.assertIn("Rerun to copy the remaining files", err)
        status, out, _ = self.run_main("card1", "--apply")
        self.assertEqual(status, 0)
        self.assertIn(f"Skipping existing {self.target()} (same content)", out)
        self.assertEqual(self.target(name="second.mov").read_bytes(), b"second")
        self.assertEqual(partial.read_bytes(), b"se")

    def test_other_spelling_of_the_same_name(self):
        # macOS finds a file under another case or accent form. Linux keeps two files.
        for number, (name, other) in enumerate(
            (
                ("clip.mov", "CLIP.MOV"),
                ("caf\u00e9.mov", unicodedata.normalize("NFD", "caf\u00e9.mov")),
            )
        ):
            with self.subTest(name=ascii(name)):
                self.clip(f"a{number}/{name}", self.data)
                second = self.clip(f"b{number}/{other}", self.other)
                self.assertEqual(self.run_main(f"a{number}", "--apply")[0], 0)
                target = self.target(name=other)
                shared = target.exists()
                result = self.run_main(f"b{number}", "--apply")
                if shared:
                    self.assert_conflict(result, "different content", second, target)
                else:
                    self.assertEqual(result[0], 0)
                    self.assertEqual(target.read_bytes(), self.other)
                self.assertEqual(self.target(name=name).read_bytes(), self.data)

    def test_linked_folders_are_compared(self):
        self.run_main("card1", "--apply")
        (self.base / "link").symlink_to(self.first.parent)
        real = self.dest.rename(self.base / "real")
        self.dest.symlink_to(real)
        status, out, _ = self.run_main("link", "--apply")
        self.assertEqual(status, 0)
        self.assertIn("(same content)", out)
