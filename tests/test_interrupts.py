"""Ctrl-C while a folder is opened stops the command, and closes each folder once.

The tests raise the interrupt from a trace function, at one chosen place after the other.
"""

import errno
import io
import linecache
import os
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import catalog, library, media, quarantine
from pyvidsort.cli import main
from pyvidsort.review import Stale

OPEN_CHECKED = media.open_checked.__wrapped__.__code__
DIRECTORY = quarantine.directory.__wrapped__.__code__


@contextmanager
def interrupt(code, number, event="line", skip=0):
    """Raise KeyboardInterrupt in one call of this function, at the event with this number.

    This is the first call, or a later one after the calls to skip. Yield a list that then has
    the text of the line. It stays empty if there is no such event.
    """
    hit, seen, calls = [], [], []

    def local(frame, kind, value):
        if frame is calls[-1] and kind == event and len(calls) == skip + 1 and not hit:
            seen.append(frame.f_lineno)
            if len(seen) == number:
                hit.append(linecache.getline(code.co_filename, frame.f_lineno).strip())
                raise KeyboardInterrupt
        return local

    def trace(frame, kind, value):
        if frame.f_code is not code or hit:
            return None
        if frame not in calls and len(calls) <= skip:
            calls.append(frame)
        frame.f_trace_opcodes = event == "opcode"
        return local

    before = sys.gettrace()
    sys.settrace(trace)
    try:
        yield hit
    finally:
        sys.settrace(before)


@contextmanager
def descriptors(test, failing=()):
    """Follow each descriptor. Closing one that is not open is an error of the test."""
    opened, real_open, real_close = {}, os.open, os.close

    def follow(path, *args, **options):
        fd = real_open(path, *args, **options)
        opened[fd] = path
        return fd

    def close(fd):
        test.assertIn(fd, opened, "closed twice")
        path = opened.pop(fd)
        real_close(fd)
        if path in failing:
            raise OSError(errno.ENXIO, "Device not configured")

    with patch.object(os, "open", follow), patch.object(os, "close", close):
        try:
            yield opened
        finally:
            for fd in opened:
                real_close(fd)


class InterruptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / "media"
        self.clip = Path("a", "b", "c", "clip.mp4")
        (self.root / self.clip).parent.mkdir(parents=True)
        (self.root / self.clip).write_bytes(b"0123456789" * 100)
        # Two equal clips in another folder.
        for name in ("one.mp4", "two.mp4"):
            (self.root / "x" / "y").mkdir(parents=True, exist_ok=True)
            (self.root / "x" / "y" / name).write_bytes(b"0123456789" * 200)
        info = self.root.stat()
        root = {"device": info.st_dev, "inode": str(info.st_ino)}
        self.session = SimpleNamespace(root=root, directory=self.root)

    def openers(self):
        """The two functions that open a folder below another one, with a way to use each."""
        stamp = catalog.stamp((self.root / self.clip).stat())
        return {
            "open_checked": (
                OPEN_CHECKED,
                lambda: media.open_checked(self.root, self.clip, stamp),
            ),
            "directory": (DIRECTORY, lambda: quarantine.directory(self.session, "a/b/c")),
        }

    def every(self, check, event="line"):
        """Interrupt both functions at each place in turn. Check what is open afterwards."""
        for name, (code, use) in self.openers().items():
            hits = 0
            for number in range(1, 2000):
                with descriptors(self) as opened:
                    error = None
                    # Newer Python versions show each instruction only from the second call on.
                    skip = int(event == "opcode")
                    with interrupt(code, number, event, skip) as hit:
                        try:
                            for _ in range(skip + 1):
                                with use():
                                    pass
                        except (KeyboardInterrupt, OSError) as exc:
                            error = exc
                    if not hit:
                        self.assertIsNone(error)
                        self.assertEqual(opened, {})
                        break
                    hits += 1
                    with self.subTest(function=name, number=number, line=hit[0]):
                        self.assertIsInstance(error, KeyboardInterrupt)
                        check(opened, hit[0])
            self.assertGreater(hits, 100 if event == "opcode" else 20, name)

    def test_interrupt_at_each_line(self):
        def check(opened, line):
            # Nothing can protect the last line, which closes what is open. A line with only
            # "try:" calls nothing, so Python does not look for Ctrl-C there.
            if "close_all(opened)" not in line and line != "try:":
                self.assertEqual(opened, {})

        self.every(check)

    def test_no_place_in_a_line_closes_a_descriptor_twice(self):
        self.every(lambda opened, line: self.assertLessEqual(len(opened), 2), "opcode")

    def test_interrupt_in_the_body(self):
        for name, (_, use) in self.openers().items():
            for failing in ((), ("c", "clip.mp4")):
                with (
                    self.subTest(function=name, failing=failing),
                    descriptors(self, failing) as opened,
                ):
                    # The error of a lost drive must not hide the interrupt.
                    with self.assertRaises(KeyboardInterrupt), use():
                        failing or self.assertEqual(len(opened), 1 + (name == "open_checked"))
                        raise KeyboardInterrupt
                    self.assertEqual(opened, {})

    def test_error_while_closing_is_reported_and_closes_the_rest(self):
        for name, (_, use) in self.openers().items():
            for part in ("a", "c", self.root):
                with (
                    self.subTest(function=name, part=part),
                    descriptors(self, [part]) as opened,
                ):
                    with self.assertRaisesRegex(OSError, "Device not configured"), use():
                        pass
                    self.assertEqual(opened, {})

    def test_refusals_leave_nothing_open(self):
        stamp = catalog.stamp((self.root / self.clip).stat())
        other = SimpleNamespace(root={"device": -1, "inode": "1"}, directory=self.root)
        cases = (
            (OSError, lambda: media.open_checked(self.root, "a/x/clip.mp4", stamp)),
            (OSError, lambda: media.open_checked(self.root, self.clip, "null")),
            (OSError, lambda: quarantine.directory(self.session, "a/x")),
            (Stale, lambda: quarantine.directory(other, "a/b")),
            (Stale, lambda: quarantine.directory(self.session, "a/b", create=True)),
        )
        for number, (kind, use) in enumerate(cases):
            with self.subTest(number), descriptors(self) as opened:
                with self.assertRaises(kind), use():
                    pass
                self.assertEqual(opened, {})

    def test_commands_end_with_the_status_of_ctrl_c(self):
        home, dest = self.base / "work", self.base / "archive"
        dest.mkdir()

        def run(*args):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(out):
                code = main([*map(str, args), "--work-dir", str(home)])
            return code, out.getvalue()

        self.assertEqual(run("scan", self.root, "-r", "--volume", "T")[0], 0)
        with closing(catalog.connect(home)) as db:
            uid = self.uid(db)
        self.assertEqual(run("decide", uid, "--keep")[0], 0)
        commands = {
            "duplicates": (OPEN_CHECKED, ("duplicates", "--volume", "T")),
            "tag": (OPEN_CHECKED, ("tag", "add", uid, "--tag", "sunset")),
            "archive": (DIRECTORY, ("archive", "--clip", uid, "--dest", dest, "--apply")),
        }
        for name, (code, args) in commands.items():
            hits = 0
            for number in range(1, 200):
                with interrupt(code, number) as hit:
                    status, text = run(*args)
                if not hit:
                    break
                hits += 1
                with self.subTest(command=name, number=number, line=hit[0]):
                    self.assertEqual(status, 130, text)
                    self.assertNotIn("Bad file descriptor", text)
            self.assertGreater(hits, 5, name)

    def uid(self, db):
        root = db.execute("SELECT * FROM roots").fetchone()
        sql = "SELECT stamp FROM clips WHERE path=?"
        (stamp,) = db.execute(sql, (str(self.clip),)).fetchone()
        return library.clip_id(root, str(self.clip), stamp)

    def test_new_destination_folder_is_closed_once(self):
        """`organize` holds the nearest folder first, and then the new one."""
        module = sys.modules["pyvidsort.organize"]
        code = module.HeldFolder.make.__code__
        for number in range(1, 100):
            with descriptors(self) as opened:
                held = module.HeldFolder(self.base / f"new{number}", "destination", create=True)
                error = None
                with interrupt(code, number) as hit:
                    try:
                        held.make(held.path / "mov")
                    except KeyboardInterrupt as exc:
                        error = exc
                with self.subTest(number=number, line=hit):
                    self.assertEqual(bool(hit), error is not None)
                    self.assertIn(held.fd, opened)
                    held.close()
            if not hit:
                break
        self.assertGreater(number, 5)
        self.assertEqual(opened, {})


if __name__ == "__main__":
    unittest.main()
