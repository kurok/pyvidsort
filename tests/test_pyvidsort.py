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

from pyvidsort import organize, wording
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


class CopyCase(unittest.TestCase):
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

    def counts(self, copied, same=0, dates=0):
        """The last line of a complete run."""
        return (
            f"Clips: {copied + same}. Copied: {copied}. "
            f"Already there with the same content: {same}."
            + (f" With another file date: {dates}." if dates else "")
            + "\n"
        )

    def target(self, by="format", name="clip.mov"):
        return self.dest / ("2026/05" if by == "date" else "mov") / name


class ExistingTargetTests(CopyCase):
    """A target counts as copied only if every byte is the same."""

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
        self.assertIn(f"Error: The source folder {self.first.parent} was disconnected", err)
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


class HelperFileTests(CopyCase):
    """macOS adds small files such as ._clip.mov on drives like exFAT. They are not clips."""

    NOTE = "Helper files of macOS left out: {}. Their names start with "

    def setUp(self):
        super().setUp()
        # What macOS 27 wrote beside a clip with an extended attribute on an exFAT image.
        header = bytes.fromhex("0005160700020000") + b"Mac OS X        " + bytes.fromhex("0002")
        self.helper = header.ljust(4096, b"\0")

    def test_helper_file_beside_a_clip_is_left_out_and_counted(self):
        self.clip("card1/._clip.mov", self.helper)
        self.clip("card1/._lost.MOV", self.helper)
        self.clip("card1/._notes.txt", self.helper)
        for by in ("date", "format"):
            for extra, line in (([], "Would copy"), (["--apply"], "Copied")):
                with self.subTest(by=by, extra=extra):
                    status, out, err = self.run_main("card1", *extra, by=by)
                    self.assertEqual(status, 0)
                    self.assertEqual(out, f"{line} {self.first} -> {self.target(by)}\n")
                    self.assertIn(self.NOTE.format(2), err)
                    self.assertEqual(err.endswith(self.counts(1)), bool(extra))
        self.assertEqual(sorted(p.name for p in self.dest.rglob("*.*")), ["clip.mov"] * 2)

    def test_real_clip_with_such_a_name_is_copied(self):
        # A helper file is known by its content and its name. Neither is enough alone.
        clips = {
            "._real.mov": bytes.fromhex("00000014") + b"ftypqt  " + bytes(20),
            "._empty.mov": b"",
            "._short.mov": self.helper[:7],
            "._older.mov": self.helper[:4] + bytes.fromhex("00010000") + self.helper[8:],
            "named.mov": self.helper,
        }
        for name, data in clips.items():
            self.clip(f"card1/{name}", data)
        for extra in ([], ["--apply"]):
            status, out, err = self.run_main("card1", *extra)
            self.assertEqual((status, len(out.splitlines())), (0, 6))
            self.assertNotIn("Helper files", err)
            for name in clips:
                self.assertIn(f"{self.first.with_name(name)} -> ", out)
        for name, data in clips.items():
            self.assertEqual(self.target(name=name).read_bytes(), data)

    def test_folder_with_only_helper_files_has_nothing_to_copy(self):
        self.first.unlink()
        self.clip("card1/._clip.mov", self.helper)
        for extra in ([], ["--apply"]):
            status, out, err = self.run_main("card1", *extra)
            self.assertEqual((status, out), (0, ""))
            self.assertIn("Nothing to copy.", err)
            self.assertIn("Subfolders that were not read: 0.", err)
            self.assertIn(self.NOTE.format(1), err)
            self.assertFalse(self.dest.exists())

    @unittest.skipIf(os.geteuid() == 0, "Root can read every file")
    def test_file_that_cannot_be_read_is_not_called_a_helper(self):
        locked = self.clip("card1/._lost.mov", self.helper)
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o600)
        status, out, err = self.run_main("card1")
        self.assertEqual((status, err), (0, ""))
        self.assertIn(f"Would copy {locked} ", out)
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 2)
        self.assertIn(f"This account has no access to '{locked}'.", err)

    def test_video_that_macos_could_replace_with_a_helper_file(self):
        # On an exFAT image, macOS replaced ._clip.mov when clip.mov got its final name.
        real = self.clip("card1/._clip.mov", b"real")
        for extra, line in (([], "Would copy"), (["--apply"], "Copied")):
            status, out, err = self.run_main("card1", *extra)
            self.assertEqual((status, out), (1, f"{line} {self.first} -> {self.target()}\n"))
            self.assertIn(f"Not copied. {real} is not safe to copy.", err)
            self.assertIn(f"replace or delete {real} together with {self.first}.", err)
            self.assertIn("The copy is not complete.", err)
        # On such a drive, the copy of clip.mov has a helper file with the name of the video.
        # A rerun must still give the advice that helps, and not ask for a comparison.
        copy = self.clip(f"sorted/mov/{real.name}", self.helper)
        for data in (b"real", bytes(len(self.helper))):
            real.write_bytes(data)
            for extra in ([], ["--apply"]):
                status, _, err = self.run_main("card1", *extra)
                self.assertEqual(status, 1)
                self.assertIn(f"Give {real} another name.", err)
                self.assertNotIn("Compare it", err)
        self.assertEqual(copy.read_bytes(), self.helper)
        # Without clip.mov, only the names are the same.
        self.first.rename(self.base / "clip.mov")
        self.target().rename(self.base / "copy.mov")
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 1)
        self.assertIn(f"{copy} exists with the same size but different content.", err)
        self.assertEqual(copy.read_bytes(), self.helper)
        (self.base / "clip.mov").rename(self.first)
        (self.base / "copy.mov").rename(self.target())
        real.write_bytes(b"real")
        # The advice in the message works.
        real.rename(real.with_name("clip-2.mov"))
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 0)
        self.assertTrue(err.endswith(self.counts(1, same=1)))
        self.assertEqual(self.target(name="clip-2.mov").read_bytes(), b"real")

    def test_video_with_such_a_name_at_the_destination_is_not_replaced(self):
        real = self.clip("card2/._clip.mov", b"real")
        self.assertEqual(self.run_main("card2", "--apply")[0], 0)
        copy = self.target(name=real.name)
        for extra in ([], ["--apply"]):
            status, out, err = self.run_main("card1", *extra)
            self.assertEqual((status, out), (1, ""))
            self.assertIn(f"Not copied. {self.first} is not safe to copy.", err)
            self.assertIn(f"replace or delete {copy} together with {self.target()}.", err)
        self.assertEqual(copy.read_bytes(), b"real")
        # A helper file at the destination is no reason to stop.
        copy.write_bytes(self.helper)
        self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        # The other order: the clip is there and has no helper file.
        copy.unlink()
        status, out, err = self.run_main("card2", "--apply")
        self.assertEqual((status, out), (1, ""))
        self.assertIn(f"replace or delete {real} together with {self.target()}.", err)
        # Two finished copies on a drive that keeps them apart need no other name.
        copy.write_bytes(b"real")
        status, out, _ = self.run_main("card2", "--apply")
        self.assertEqual((status, out), (0, f"Skipping existing {copy} (same content)\n"))

    @unittest.skipIf(os.geteuid() == 0, "Root can read every file")
    def test_unreadable_file_with_such_a_name_affects_only_its_clip(self):
        second = self.clip("card1/second.mov", b"second")
        locked = self.clip("sorted/mov/._clip.mov", self.helper)
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o600)
        for extra, line in (([], "Would copy"), (["--apply"], "Copied")):
            status, out, err = self.run_main("card1", *extra)
            target = self.target(name=second.name)
            self.assertEqual((status, out), (1, f"{line} {second} -> {target}\n"))
            self.assertIn(f"{locked} could not be read (Permission denied).\n", err)
            self.assertIn(f"Not copied. {self.first} is not safe to copy.", err)
        # The video itself is on the card, and its name is taken by the unreadable file.
        self.first.rename(self.first.with_name(locked.name))
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 1)
        self.assertIn(f"Not copied. {locked} exists with a different size or type.", err)
        # A lost drive can fail in the same way. That stops the run, also at the last clip.
        self.clip("card2/clip.mov", self.data)
        module = sys.modules["pyvidsort.organize"]
        real, away = module.is_helper, self.base / "away"

        def lost(path, *args):
            if Path(path) == locked:
                self.dest.rename(away)
                raise OSError(errno.EIO, "Input/output error")
            return real(path, *args)

        with patch.object(module, "is_helper", lost):
            status, _, err = self.run_main("card2", "--apply")
        away.rename(self.dest)
        self.assertEqual(status, 2)
        self.assertIn(f"Error: The destination folder {self.dest} was disconnected", err)

    def test_counts_at_the_end(self):
        self.clip("card1/a.mov", b"a")
        self.clip("card1/b.mov", b"b")
        self.assertEqual(self.run_main("card1", "--apply")[2], self.counts(3))
        self.clip("card1/c.mov", b"c")
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 0)
        self.assertTrue(err.endswith(self.counts(1, same=3)))
        # The how-to page tells people to look for these words.
        self.assertNotIn("Not copied", err)
        # A preview and an incomplete copy do not look like a finished one.
        self.assertNotIn("Clips:", self.run_main("card1")[2])
        self.clip("card1/b.mov", b"other")
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 1)
        self.assertNotIn("Clips:", err)


class FileDateTests(CopyCase):
    """A copy has the file date of its source, or the command says that it differs."""

    def setUp(self):
        super().setUp()
        # The access date is another one, so that the two cannot be mixed up unnoticed.
        os.utime(self.first, (1000, self.date(self.first)))

    def date(self, path):
        return path.stat().st_mtime

    def test_source_lost_around_the_final_name(self):
        module = sys.modules["pyvidsort.organize"]
        real = module.publish
        card, away = self.first.parent, self.base / "away"

        def publish(partial, target, moment):
            if moment == "before":
                card.rename(away)
            real(partial, target)
            if moment == "after":
                card.rename(away)

        for by in ("date", "format"):
            for moment in ("before", "after"):
                with self.subTest(by=by, moment=moment):
                    with patch.object(
                        module, "publish", lambda *args, moment=moment: publish(*args, moment)
                    ):
                        status, out, err = self.run_main("card1", "--apply", by=by)
                    self.assertEqual((status, out), (2, ""))
                    self.assertIn(f"Error: The source folder {card} was disconnected", err)
                    away.rename(card)
                    target = self.target(by)
                    self.assertEqual(target.read_bytes(), self.data)
                    self.assertEqual(self.date(target), self.date(self.first))
                    status, out, err = self.run_main("card1", "--apply", by=by)
                    self.assertEqual((status, out.count("(same content)")), (0, 1))
                    self.assertTrue(err.endswith(self.counts(0, same=1)))
                    self.assertNotIn("file date", err)
                shutil.rmtree(self.dest)

    def test_drive_that_cannot_store_dates_or_attributes(self):
        def refuse(*args, **kwargs):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        second = self.clip("card1/second.mov", b"second")
        with patch.object(os, "utime", refuse):
            status, out, err = self.run_main("card1", "--apply")
        self.assertEqual((status, len(out.splitlines())), (0, 2))
        for clip in (self.first, second):
            self.assertIn(f"The file date of {self.target(name=clip.name)} is ", err)
            self.assertIn(f"but {clip} has 2026-05-15 12:00:00.", err)
        self.assertNotIn("other attributes", err)
        self.assertTrue(err.endswith(self.counts(2, dates=2)))
        shutil.rmtree(self.dest)
        with patch.object(shutil, "copystat", refuse):
            status, out, err = self.run_main("card1", "--apply")
        self.assertEqual((status, len(out.splitlines())), (0, 2))
        self.assertNotIn("The file date of", err)
        self.assertEqual(err.count("not all of its other attributes (Operation not supported)"), 2)
        self.assertEqual(self.date(self.target()), self.date(self.first))
        self.assertTrue(err.endswith(self.counts(2)))
        shutil.rmtree(self.dest)
        # Any other error can mean a lost, failing or read-only drive, so it still stops the run.
        for code in (errno.EIO, errno.ENOENT, errno.ENXIO, errno.ENODEV, errno.EROFS):
            with self.subTest(code=errno.errorcode[code]):
                error = OSError(code, os.strerror(code))
                with patch.object(shutil, "copystat", side_effect=error):
                    status, out, err = self.run_main("card1", "--apply")
                self.assertEqual((status, out), (2, ""))
                self.assertIn("It stopped at clip 1 of 2", err)
                self.assertTrue(err.endswith(f"Error: {wording.plain(error)}\n"))
                shutil.rmtree(self.dest)

    def test_every_refusal_of_attributes_lets_the_copy_go_on(self):
        for name in ("EACCES", "EINVAL", "ENOSYS", "ENOTSUP", "EOPNOTSUPP", "EPERM"):
            with self.subTest(code=name):
                error = OSError(getattr(errno, name), "refused")
                with patch.object(shutil, "copystat", side_effect=error):
                    status, _, err = self.run_main("card1", "--apply")
                self.assertEqual(status, 0)
                self.assertIn("not all of its other attributes (refused)", err)
                self.assertTrue(err.endswith(self.counts(1)))
                shutil.rmtree(self.dest)

    def test_source_date_changed_just_before_the_attributes(self):
        real = shutil.copystat

        def changed(source, target):
            os.utime(source, (1000, 1000))
            real(source, target)

        with patch.object(shutil, "copystat", changed):
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual((status, err), (0, self.counts(1)))
        self.assertEqual(self.date(self.target()), 1000)

    def test_rerun_reports_another_date_and_never_changes_it(self):
        self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        target, day = self.target(), self.date(self.first)
        # FAT32 rounds down to two seconds, and some systems round up.
        for offset, differs in ((0, False), (-1.99, False), (2, False), (2.1, True), (-3600, True)):
            os.utime(target, (day + offset,) * 2)
            before = target.stat()
            for extra in ([], ["--apply"]):
                with self.subTest(offset=offset, extra=extra):
                    status, out, err = self.run_main("card1", *extra)
                    self.assertEqual((status, len(out.splitlines())), (0, 1))
                    said = differs and bool(extra)
                    self.assertEqual(f"The file date of {target} is " in err, said)
                    self.assertEqual("With another file date: 1." in err, said)
                    self.assertEqual(target.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertIn(f"{target} is 2026-05-15 11:00:00, but {self.first} has 2026-05-15 12:", err)

    def test_other_content_says_nothing_about_the_date(self):
        self.run_main("card1", "--apply")
        self.target().write_bytes(self.other)
        os.utime(self.target(), (1000, 1000))
        status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 1)
        self.assertNotIn("file date", err)
        self.assertEqual(self.date(self.target()), 1000)


class Trigger(io.StringIO):
    """Run an action once, as soon as the command has printed a text."""

    def __init__(self, text, action):
        super().__init__()
        self.text, self.action = text, action

    def write(self, text):
        count = super().write(text)
        if self.action and self.text in self.getvalue():
            action, self.action = self.action, None
            action()
        return count


class LostFolderTests(CopyCase):
    """No clip is passed over in silence when a drive, a card or a file disappears."""

    def setUp(self):
        super().setUp()
        self.first.unlink()
        self.card = self.first.parent
        self.away = self.base / "away"
        # The destination is a folder on a drive. Only the drive exists at the start.
        self.drive = self.base / "drive"
        self.drive.mkdir()
        self.dest = self.drive / "sorted"
        self.names = ("a.mov", "b.mov", "c.mov")
        self.clips = [self.clip(f"card1/{name}", name.encode()) for name in self.names]

    def run_with(self, action, moment, *extra):
        """Act during the listing, before the first clip or between the first two."""
        module = sys.modules["pyvidsort.organize"]
        real = module.find_clips

        def listed(source):
            if moment == "during the listing":
                action()
            clips = real(source)
            if moment == "before the first clip":
                action()
            return clips

        between = moment == "between two clips"
        out, err = Trigger("\n", action if between else None), io.StringIO()
        args = ["organize", str(self.card), str(self.dest), "--by", "format", *extra]
        with (
            patch.object(module, "find_clips", listed),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            status = main(args)
        self.assertIsNone(out.action)
        return status, out.getvalue(), err.getvalue()

    def copied(self, folder=None):
        folder = folder or self.dest
        return sorted(p.name for p in folder.rglob("*") if p.is_file())

    def assert_stopped(self, result, name, folder, number, extra):
        status, out, err = result
        self.assertEqual(status, 2)
        self.assertEqual(len(out.splitlines()), number - 1)
        state, error = err.splitlines()
        self.assertIn(f"The {'copy' if extra else 'preview'} is not complete.", state)
        self.assertIn(f"at clip {number} of 3, {self.clips[number - 1]}.", state)
        self.assertIn("run the same command again", state)
        self.assertEqual("the last copied clips can be missing too" in state, bool(extra))
        self.assertEqual("It copies what is missing." in state, bool(extra))
        self.assertTrue(
            error.startswith(f"Error: The {name} folder {folder} was disconnected, moved or"), error
        )

    def cases(self):
        for number, moment in enumerate(("before the first clip", "between two clips"), 1):
            for extra in ([], ["--apply"]):
                yield number, moment, extra

    def test_lost_source_stops_with_one_message(self):
        def gone():
            self.card.rename(self.away)

        def empty():
            gone()
            self.card.mkdir()

        def another_card():
            gone()
            for name in self.names:
                self.clip(f"card1/{name}", b"other")

        for change in (gone, empty, another_card):
            for number, moment, extra in self.cases():
                with self.subTest(change=change.__name__, moment=moment, extra=extra):
                    result = self.run_with(change, moment, *extra)
                    self.assert_stopped(result, "source", self.card, number, extra)
                    done = list(self.names[: number - 1]) if extra else []
                    self.assertEqual(self.copied(), done)
                    shutil.rmtree(self.card, ignore_errors=True)
                    self.away.rename(self.card)
                    # The same command completes the copy.
                    self.assertEqual(self.run_main("card1", "--apply")[0], 0)
                    for clip in self.clips:
                        self.assertEqual(
                            self.target(name=clip.name).read_bytes(), clip.read_bytes()
                        )
                    shutil.rmtree(self.dest)

    def test_reconnected_drive_with_the_same_numbers(self):
        # Two cards at one path had equal device and folder numbers on exFAT, FAT32 and
        # APFS images. Only the folder that was open before failed, with this error.
        real, card = os.fstat, self.card.stat()

        def disconnected(fd):
            info = real(fd)
            if os.path.samestat(info, card):
                raise OSError(errno.EBADF, "Bad file descriptor")
            return info

        for number, moment, extra in self.cases():
            with self.subTest(moment=moment, extra=extra):
                change = patch.object(os, "fstat", disconnected)
                try:
                    result = self.run_with(change.start, moment, *extra)
                finally:
                    change.stop()
                self.assert_stopped(result, "source", self.card, number, extra)
                shutil.rmtree(self.dest, ignore_errors=True)

    def test_one_lost_or_replaced_file_is_named(self):
        lost = self.clips[1]

        def folder():
            lost.unlink()
            lost.mkdir()

        def link():
            lost.unlink()
            lost.symlink_to(self.clips[0])

        cases = {
            "disappeared during the run": lost.unlink,
            "is no longer a file": folder,
            "is no longer a file.": link,
        }
        for problem, change in cases.items():
            for _, moment, extra in self.cases():
                with self.subTest(problem=problem, moment=moment, extra=extra):
                    status, out, err = self.run_with(change, moment, *extra)
                    self.assertEqual(status, 1)
                    line, closing = err.splitlines()
                    self.assertIn(f"Not copied. {lost} {problem}", line)
                    self.assertIn("The copy is not complete.", closing)
                    self.assertIn("run the same command again", closing)
                    self.assertEqual(len(out.splitlines()), 2)
                    self.assertEqual(self.copied(), ["a.mov", "c.mov"] if extra else [])
                if lost.is_dir() and not lost.is_symlink():
                    lost.rmdir()
                lost.unlink(missing_ok=True)
                self.clip("card1/b.mov", b"b.mov")
                shutil.rmtree(self.dest, ignore_errors=True)

    @unittest.skipIf(os.geteuid() == 0, "Root can check every file")
    def test_files_that_cannot_be_checked_are_named(self):
        self.card.chmod(0o444)
        try:
            for extra in ([], ["--apply"]):
                with self.subTest(extra=extra):
                    status, out, err = self.run_main("card1", *extra)
                    self.assertEqual((status, out), (1, ""))
                    *lines, closing = err.splitlines()
                    self.assertEqual(
                        lines,
                        [
                            f"Not copied. {clip} could not be checked (Permission denied)."
                            for clip in self.clips
                        ],
                    )
                    self.assertIn("The copy is not complete.", closing)
        finally:
            self.card.chmod(0o700)

    def test_lost_destination_stops_the_run(self):
        def gone():
            self.drive.rename(self.away)

        def empty_mount_point():
            gone()
            self.drive.mkdir()

        def another_drive():
            gone()
            self.dest.mkdir(parents=True)

        listing = [(1, "during the listing", extra) for extra in ([], ["--apply"])]
        for existed in (True, False):
            for change in (gone, empty_mount_point, another_drive):
                for number, moment, extra in [*listing, *self.cases()]:
                    case = {"existed": existed, "change": change.__name__, "extra": extra}
                    with self.subTest(moment=moment, **case):
                        if existed:
                            self.dest.mkdir()
                        result = self.run_with(change, moment, *extra)
                        self.assert_stopped(result, "destination", self.dest, number, extra)
                        # Nothing went to the place where the drive was, not even a folder.
                        left = [self.dest] if change is another_drive else []
                        self.assertEqual(list(self.drive.rglob("*")), left)
                        done = ["a.mov"] if extra and number == 2 else []
                        self.assertEqual(self.copied(self.away), done)
                    shutil.rmtree(self.away)
                    shutil.rmtree(self.drive, ignore_errors=True)
                    self.drive.mkdir()

    def test_rerun_notices_another_drive_with_the_same_files(self):
        self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        cases = (("source", self.card, self.card), ("destination", self.drive, self.dest))
        for name, drive, folder in cases:

            def swap(drive=drive):
                drive.rename(self.away)
                shutil.copytree(self.away, drive)

            for number, moment, extra in self.cases():
                with self.subTest(lost=name, moment=moment, extra=extra):
                    status, out, err = self.run_with(swap, moment, *extra)
                    lines = err.splitlines(keepends=True)
                    if extra and number == 2:
                        self.assertIn("Comparing existing files", lines.pop(0))
                    result = status, out, "".join(lines)
                    self.assert_stopped(result, name, folder, number, extra)
                shutil.rmtree(self.away)

    def test_drive_lost_just_before_a_folder_is_created(self):
        module = sys.modules["pyvidsort.organize"]
        real = module.HeldFolder.make

        def make(held, folder):
            self.drive.rename(self.away)
            self.drive.mkdir()
            return real(held, folder)

        for existed in (True, False):
            with self.subTest(existed=existed):
                if existed:
                    self.dest.mkdir()
                with patch.object(module.HeldFolder, "make", make):
                    result = self.run_main("card1", "--apply")
                self.assert_stopped(result, "destination", self.dest, 1, ["--apply"])
                self.assertEqual(list(self.drive.iterdir()), [])
                self.assertEqual(self.copied(self.away), [])
            shutil.rmtree(self.away)

    def test_another_drive_with_the_same_folders_is_not_written_to(self):
        module = sys.modules["pyvidsort.organize"]

        def swap():
            self.drive.rename(self.away)
            (self.dest / "mov").mkdir(parents=True)

        for method in ("make", "_make"):
            real = getattr(module.HeldFolder, method)

            def make(held, folder, method=method, real=real):
                # Lose the drive before a folder is created, or right after the destination was.
                if method == "make":
                    swap()
                real(held, folder)
                if method == "_make" and folder == self.dest:
                    swap()

            for existed in (True, False) if method == "make" else (False,):
                with self.subTest(method=method, existed=existed):
                    if existed:
                        self.dest.mkdir()
                    with (
                        patch.object(module.HeldFolder, method, make),
                        patch.object(shutil, "copyfileobj") as copy,
                    ):
                        result = self.run_main("card1", "--apply")
                    self.assert_stopped(result, "destination", self.dest, 1, ["--apply"])
                    copy.assert_not_called()
                    self.assertEqual(self.copied(), [])
                shutil.rmtree(self.away)
                shutil.rmtree(self.dest)

    def test_drive_lost_while_the_destination_is_opened(self):
        module = sys.modules["pyvidsort.organize"]
        real = {"search": os.stat, "open": module.open_folder}
        owners = {"search": (os, "stat"), "open": (module, "open_folder")}
        # The moment, the folder that is looked at, and what another drive has at this path.
        cases = (
            ("search", self.dest, self.drive),
            ("open", self.drive, self.drive),
            ("open", self.dest, self.dest),
        )
        for moment, at, other in cases:
            for extra in ([], ["--apply"]):
                with self.subTest(moment=moment, at=at.name, extra=extra):
                    at.mkdir(exist_ok=True)

                    def lose(path, *args, moment=moment, at=at, other=other, **options):
                        if path == at and not os.path.lexists(self.away):
                            self.drive.rename(self.away)
                            other.mkdir(parents=True)
                        return real[moment](path, *args, **options)

                    before = len(os.listdir("/dev/fd"))
                    with patch.object(*owners[moment], lose):
                        status, out, err = self.run_main("card1", *extra)
                    self.assertEqual(len(os.listdir("/dev/fd")), before)
                    self.assertTrue(self.away.exists())
                    self.assertEqual((status, out), (2, ""))
                    self.assertIn(f"Error: The destination folder {self.dest} was disc", err)
                    self.assertEqual(self.copied(self.drive), [])
                shutil.rmtree(self.away)
                shutil.rmtree(self.dest, ignore_errors=True)

    def test_folder_with_the_name_of_a_clip_on_another_card(self):
        def swap():
            self.card.rename(self.away)
            for name in self.names:
                (self.card / name).mkdir(parents=True)

        for number, moment, extra in self.cases():
            with self.subTest(moment=moment, extra=extra):
                result = self.run_with(swap, moment, *extra)
                self.assert_stopped(result, "source", self.card, number, extra)
            shutil.rmtree(self.card)
            self.away.rename(self.card)
            shutil.rmtree(self.dest, ignore_errors=True)

    def test_drive_lost_after_the_last_rename(self):
        module = sys.modules["pyvidsort.organize"]
        real = module.publish
        when = datetime(2020, 1, 1).timestamp()

        def publish(partial, target):
            real(partial, target)
            if target.name == "c.mov":
                self.drive.rename(self.away)
                target.parent.mkdir(parents=True)
                target.write_bytes(b"clip of another drive")
                os.utime(target, (when, when))

        with patch.object(module, "publish", publish):
            result = self.run_main("card1", "--apply")
        self.assert_stopped(result, "destination", self.dest, 3, ["--apply"])
        self.assertEqual(self.copied(self.away), list(self.names))
        other = self.target(name="c.mov")
        self.assertEqual(other.read_bytes(), b"clip of another drive")
        self.assertEqual(other.stat().st_mtime, when)

    def test_error_on_closing_a_folder_does_not_hide_the_lost_drive(self):
        # On exFAT and FAT32, closing a folder of a lost drive fails with this error.
        real = os.close
        failed = []

        def close(fd):
            folder = stat.S_ISDIR(os.fstat(fd).st_mode)
            real(fd)
            if folder:
                failed.append(fd)
                raise OSError(errno.ENXIO, "Device not configured")

        cases = (("source", self.card, self.card), ("destination", self.drive, self.dest))
        for name, drive, folder in cases:
            for number, moment, extra in self.cases():
                with self.subTest(lost=name, moment=moment, extra=extra):
                    failed.clear()
                    with patch.object(os, "close", close):
                        result = self.run_with(lambda d=drive: d.rename(self.away), moment, *extra)
                    self.assert_stopped(result, name, folder, number, extra)
                    self.assertGreaterEqual(len(failed), 2)
                self.away.rename(drive)
                shutil.rmtree(self.dest, ignore_errors=True)
        # Every clip is in place, so the error changes nothing.
        with patch.object(os, "close", close):
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual((status, err), (0, self.counts(3)))
        self.assertEqual(self.copied(), list(self.names))

    def test_device_error_during_the_listing_names_the_card(self):
        module = sys.modules["pyvidsort.organize"]
        error = OSError(errno.ENXIO, "Device not configured")

        def lost(source):
            self.card.rename(self.away)
            raise error

        with patch.object(module, "find_clips", lost):
            status, out, err = self.run_main("card1", "--apply")
        self.assertEqual((status, out), (2, ""))
        self.assertIn(f"Error: The source folder {self.card} was disconnected", err)
        self.away.rename(self.card)
        with patch.object(module, "find_clips", side_effect=error):
            self.assertEqual(
                self.run_main("card1", "--apply"), (2, "", f"Error: {wording.plain(error)}\n")
            )

    @unittest.skipIf(os.geteuid() == 0, "Root can read every folder")
    def test_destination_that_can_be_written_but_not_read(self):
        for folder in (self.dest, self.drive):
            shutil.rmtree(self.dest, ignore_errors=True)
            folder.mkdir(exist_ok=True)
            folder.chmod(0o300)
            try:
                for extra in ([], ["--apply"], [], ["--apply"]):
                    with self.subTest(folder=folder.name, extra=extra):
                        status, out, err = self.run_main("card1", *extra)
                        self.assertEqual((status, len(out.splitlines())), (0, 3), err)
                for clip in self.clips:
                    copy = self.target(name=clip.name)
                    self.assertEqual(copy.read_bytes(), clip.read_bytes())
            finally:
                folder.chmod(0o700)

    def test_destination_that_is_a_file_is_refused(self):
        self.dest.write_bytes(b"file")
        cases = ((self.dest, "Not a directory"), (self.dest / "below", "Not a directory"))
        for path, reason in cases:
            for extra in ([], ["--apply"]):
                with self.subTest(path=path.name, extra=extra):
                    with patch.object(self, "dest", path):
                        status, out, err = self.run_main("card1", *extra)
                    self.assertEqual((status, out), (2, ""))
                    self.assertIn(reason, err)
        self.assertEqual(self.dest.read_bytes(), b"file")
        self.dest.unlink()
        self.dest.mkdir()
        (self.dest / "mov").write_bytes(b"file")
        status, out, err = self.run_main("card1", "--apply")
        self.assertEqual((status, out), (2, ""))
        self.assertIn(f"The copies need the folder '{self.dest / 'mov'}', but a file has", err)

    @unittest.skipIf(os.geteuid() == 0, "Root can write to every folder")
    def test_folder_that_cannot_be_created_is_named(self):
        self.dest.mkdir()
        self.dest.chmod(0o500)
        try:
            status, out, err = self.run_main("card1", "--apply")
        finally:
            self.dest.chmod(0o700)
        self.assertEqual((status, out), (2, ""))
        self.assertIn(f"This account has no access to '{self.dest / 'mov'}'.", err)

    def test_no_folder_stays_open(self):
        def opened():
            return len(os.listdir("/dev/fd"))

        empty = self.base / "empty"
        empty.mkdir()
        before = opened()
        self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        self.assertEqual(self.run_main("empty")[0], 0)
        self.assertEqual(self.run_main("missing")[0], 2)
        with patch.object(self, "dest", self.clips[0]):
            self.assertEqual(self.run_main("card1")[0], 2)
        self.run_with(lambda: self.card.rename(self.away), "between two clips")
        self.assertEqual(opened(), before)

    def test_folder_lost_during_a_copy_or_comparison(self):
        from pyvidsort import duplicates

        def swap(folder):
            folder.rename(self.away)
            folder.mkdir()

        real = shutil.copyfileobj
        for name, folder in (("source", self.card), ("destination", self.dest)):

            def copy(original, partial, folder=folder):
                real(original, partial)
                swap(folder)

            def fail(*args, folder=folder):
                swap(folder)
                raise OSError(errno.ENXIO, "Device not configured")

            for how, action in (("noticed at the end", copy), ("device error", fail)):
                with self.subTest(lost=name, during="copy", how=how):
                    with patch.object(shutil, "copyfileobj", action):
                        result = self.run_main("card1", "--apply")
                    self.assert_stopped(result, name, folder, 1, ["--apply"])
                    self.assertEqual(list(folder.iterdir()), [])
                    kept = self.copied(self.away if name == "destination" else None)
                    self.assertFalse([n for n in kept if not n.endswith(".part")])
                    folder.rmdir()
                    self.away.rename(folder)
                shutil.rmtree(self.dest)
            self.assertEqual(self.run_main("card1", "--apply")[0], 0)
            with self.subTest(lost=name, during="comparison"):
                with patch.object(duplicates, "read", side_effect=fail):
                    status, out, err = self.run_main("card1", "--apply")
                self.assertEqual((status, out), (2, ""))
                self.assertNotIn("Not copied", err)
                self.assertIn(f"Error: The {name} folder {folder} was disconnected", err)
                self.assertEqual(list(folder.iterdir()), [])
                folder.rmdir()
                self.away.rename(folder)
            shutil.rmtree(self.dest)

    def test_destination_lost_while_looking_for_an_existing_file(self):
        real = os.path.lexists

        def lexists(path):
            if self.dest in Path(path).parents and not self.away.exists():
                self.dest.rename(self.away)
                self.dest.mkdir()
            return real(path)

        for extra in ([], ["--apply"]):
            with self.subTest(extra=extra):
                self.assertEqual(self.run_main("card1", "--apply")[0], 0)
                with patch.object(os.path, "lexists", lexists):
                    result = self.run_main("card1", *extra)
                self.assert_stopped(result, "destination", self.dest, 1, extra)
                self.assertEqual(list(self.dest.iterdir()), [])
            shutil.rmtree(self.away)
            shutil.rmtree(self.dest)

    def test_other_errors_say_that_the_copy_is_not_complete(self):
        real = shutil.copyfileobj

        def full(original, partial):
            if original.name == str(self.clips[1]):
                raise OSError(errno.ENOSPC, "No space left on device")
            real(original, partial)

        with patch.object(shutil, "copyfileobj", full):
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual(status, 2)
        state, error = err.splitlines()
        self.assertIn(f"It stopped at clip 2 of 3, {self.clips[1]}.", state)
        self.assertTrue(error.startswith("Error: The drive is full. Free some space on it"), error)
        self.assertTrue(error.endswith("(No space left on device)"), error)
        self.assertEqual(self.copied(), ["a.mov"])

    def test_folder_without_clips_says_so(self):
        for clip in self.clips:
            clip.unlink()
        self.clip("card1/100MEDIA/clip.mov", b"video")
        self.clip("card1/notes.txt", b"text")
        for extra in ([], ["--apply"]):
            with self.subTest(extra=extra):
                status, out, err = self.run_main("card1", *extra)
                self.assertEqual((status, out), (0, ""))
                self.assertIn(f"Nothing to copy. {self.card} holds no video file", err)
                self.assertIn("Only this folder was read. Subfolders that were not read: 1.", err)
                self.assertFalse(self.dest.exists())
        # A link is not a subfolder.
        (self.card / "link").symlink_to(self.base)
        (self.card / "200MEDIA").mkdir()
        (self.card / ".hidden").mkdir()
        self.assertIn("Subfolders that were not read: 3.", self.run_main("card1")[2])
        # Without a clip, a lost destination changes nothing.
        status, out, err = self.run_with(
            lambda: self.drive.rename(self.away), "during the listing", "--apply"
        )
        self.assertEqual((status, out), (0, ""))
        self.assertIn("Nothing to copy.", err)

    def test_source_lost_during_the_listing_is_not_an_empty_folder(self):
        def gone():
            self.card.rename(self.away)

        def empty():
            gone()
            self.card.mkdir()

        def another_card():
            gone()
            self.clip("card1/d.mov", b"other")

        for change in (gone, empty, another_card):
            for extra in ([], ["--apply"]):
                with self.subTest(change=change.__name__, extra=extra):
                    status, out, err = self.run_with(change, "during the listing", *extra)
                    self.assertEqual((status, out), (2, ""))
                    self.assertNotIn("Nothing to copy", err)
                    self.assertIn(f"Error: The source folder {self.card} was disconnected", err)
                    self.assertFalse(self.dest.exists())
                shutil.rmtree(self.card, ignore_errors=True)
                self.away.rename(self.card)

    def test_folders_links_and_other_formats_are_passed_over(self):
        (self.card / "folder.mov").mkdir()
        (self.card / "link.mov").symlink_to(self.clips[0])
        self.clip("card1/raw.braw", b"raw")
        status, out, err = self.run_main("card1", "--apply")
        self.assertEqual((status, err), (0, self.counts(3)))
        self.assertEqual(self.copied(), list(self.names))
        self.assertEqual(len(out.splitlines()), 3)
