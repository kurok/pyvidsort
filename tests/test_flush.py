"""A command may report success only after it asked the drive to store the files."""

import errno
import fcntl
import io
import json
import os
import shutil
import sqlite3
import stat
import sys
import unittest
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import archive, flush, purge, quarantine, wording
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import Session
from tests.test_purge import confirmation
from tests.test_pyvidsort import CopyCase, Trigger
from tests.test_web import ReviewFixture

organizer = sys.modules["pyvidsort.organize"]


def drive(answer=None):
    """Act as a macOS drive that stores everything, or that answers with this error."""

    def control(fd, command, *args):
        if command != 51:
            return real(fd, command, *args)
        if answer:
            raise OSError(answer, os.strerror(answer))
        return 0

    real = fcntl.fcntl
    return patch.multiple(fcntl, create=True, F_FULLFSYNC=51, fcntl=control)


@contextmanager
def linux(answer=None, names=()):
    """Act as a system that has only os.fsync. It gives this error for files with these names."""

    def fsync(fd):
        if os.fstat(fd).st_ino in {os.stat(name).st_ino for name in names if os.path.exists(name)}:
            refused.append(fd)
            raise OSError(answer, os.strerror(answer))
        real(fd)

    real, refused = os.fsync, []
    with patch.object(flush, "fcntl", SimpleNamespace()), patch.object(os, "fsync", fsync):
        yield refused


@contextmanager
def recorded():
    """List the inodes of each file and folder that is synced."""

    def fsync(fd):
        synced.append(os.fstat(fd).st_ino)
        real(fd)

    real, synced = os.fsync, []
    with patch.object(os, "fsync", fsync):
        yield synced


def inodes(*paths):
    return {path.stat().st_ino for path in paths}


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.fd = os.open(Path(__file__).parent, os.O_RDONLY)
        self.addCleanup(os.close, self.fd)

    def test_only_the_drive_can_confirm(self):
        with drive():
            self.assertTrue(flush.store(self.fd))
        for name in ("EACCES", "EINVAL", "ENOSYS", "ENOTSUP", "ENOTTY", "EOPNOTSUPP", "EROFS"):
            with self.subTest(name), drive(getattr(errno, name)):
                self.assertFalse(flush.store(self.fd))

    def test_linux_confirms_what_it_could_sync(self):
        with linux() as refused:
            self.assertEqual((flush.sync(self.fd), flush.store(self.fd)), (True, True))
        for name in ("EACCES", "EBADF", "EINVAL", "ENOSYS", "ENOTSUP", "ENOTTY", "EOPNOTSUPP"):
            with (
                self.subTest(name),
                linux(getattr(errno, name), [Path(__file__).parent]) as refused,
            ):
                self.assertEqual((flush.sync(self.fd), flush.store(self.fd)), (False, False))
                self.assertEqual(len(refused), 2)

    def test_failed_linux_drive_is_not_a_refusal(self):
        # ext4 makes a drive read-only after a failure. os.fsync then reports EROFS.
        for name in ("EROFS", "EIO", "ENOSPC", "ENXIO"):
            for call in (flush.sync, flush.store):
                with (
                    self.subTest(name, call=call.__name__),
                    linux(getattr(errno, name), [Path(__file__).parent]),
                    self.assertRaises(OSError),
                ):
                    call(self.fd)

    def test_only_the_full_flush_counts_on_macos(self):
        for name in ("EINVAL", "ENOTSUP", "EROFS"):
            error = OSError(getattr(errno, name), name)
            with self.subTest(name), drive(), patch.object(os, "fsync", side_effect=error):
                self.assertTrue(flush.sync(self.fd))

    def test_other_errors_are_never_passed_over(self):
        for name in ("EIO", "ENXIO", "ENODEV", "ENOENT", "ENOSPC"):
            error = OSError(getattr(errno, name), name)
            with self.subTest(name), drive(error.errno), self.assertRaises(OSError):
                flush.store(self.fd)
            with (
                self.subTest(name, call="fsync"),
                patch.object(os, "fsync", side_effect=error),
                self.assertRaises(OSError),
            ):
                flush.sync(self.fd)

    @unittest.skipUnless(sys.platform == "darwin", "F_FULLFSYNC exists only on macOS")
    def test_lost_drive_on_macos_is_not_a_refusal(self):
        # On disk images that were detached by force, os.fsync worked and only this call failed.
        with drive(errno.EBADF), self.assertRaises(OSError):
            flush.store(self.fd)

    @unittest.skipUnless(sys.platform == "darwin", "F_FULLFSYNC exists only on macOS")
    def test_this_mac_confirms(self):
        self.assertTrue(flush.store(self.fd))


class OrganizeTests(CopyCase):
    def setUp(self):
        super().setUp()
        self.second = self.clip("card1/second.mov", b"second")
        self.months = [self.first, self.second]
        os.utime(self.second, (1.7e9, 1.7e9))

    def watch(self, answer=True, action=None):
        """Note what the command had printed and what was in place at each full flush."""
        self.calls = []

        def store(fd):
            self.calls.append(
                {
                    "device": os.fstat(fd).st_dev,
                    "out": sys.stdout.getvalue(),
                    "err": sys.stderr.getvalue(),
                    "files": sorted(p.name for p in self.dest.rglob("*") if p.is_file()),
                }
            )
            if action:
                action()
            if isinstance(answer, BaseException):
                raise answer
            return answer

        return patch.object(organizer, "store", store)

    def test_drive_is_asked_once_before_the_count(self):
        with self.watch():
            status, out, err = self.run_main("card1", "--apply", by="date")
        self.assertEqual(status, 0)
        self.assertEqual(len({p.parent for p in self.dest.rglob("*.mov")}), 2)
        (call,) = self.calls
        self.assertEqual(call["files"], ["clip.mov", "second.mov"])
        self.assertEqual((call["out"], call["err"]), (out, ""))
        self.assertEqual(err, self.counts(2))

    def test_every_file_and_folder_is_synced_first(self):
        real, synced, before = os.fsync, set(), []

        def fsync(fd):
            info = os.fstat(fd)
            synced.add(info.st_ino)
            real(fd)

        def store(fd):
            before.append(set(synced))
            return True

        def numbers(path):
            return {item.stat().st_ino for item in (path, *path.rglob("*"))}

        # The nearest folder that exists gets a new name too.
        self.dest = self.base / "new" / "sorted"
        for run in ("copy", "rerun over files of another program"):
            with self.subTest(run):
                with patch.object(os, "fsync", fsync), patch.object(organizer, "store", store):
                    self.assertEqual(self.run_main("card1", "--apply", by="date")[0], 0)
                self.assertLessEqual(numbers(self.dest), before[-1])
                if run == "copy":
                    self.assertLessEqual(numbers(self.base / "new"), before[-1])
                    self.assertIn(self.base.stat().st_ino, before[-1])
                synced.clear()

    def test_linux_syncs_folders_that_an_earlier_run_created(self):
        # That run was killed in the first clip, before it synced any folder.
        self.dest = self.base / "new" / "tree" / "sorted"
        self.dest.mkdir(parents=True)
        above = (self.base, self.base / "new", self.base / "new" / "tree")
        for run in ("copy", "rerun"):
            with self.subTest(run), linux(), recorded() as synced:
                self.assertEqual(self.run_main("card1", "--apply")[0], 0)
                self.assertLessEqual(inodes(self.dest, *above), set(synced))
        real = os.access

        def access(path, mode):
            return path != above[1] and real(path, mode)

        # Below a folder that is read-only for this account, no run can have created one.
        with linux(), recorded() as synced, patch.object(os, "access", access):
            self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        self.assertEqual(inodes(*above) & set(synced), inodes(above[2]))
        # A folder on another drive is not synced either.
        place = inodes(above[1])
        stats = os.stat

        def other_drive(path, *args, **kw):
            info = stats(path, *args, **kw)
            if info.st_ino in place:
                info = os.stat_result([*info[:2], info.st_dev + 1, *info[3:]])
            return info

        with linux(), recorded() as synced, patch.object(os, "stat", other_drive):
            self.assertEqual(self.run_main("card1", "--apply")[0], 0)
        self.assertFalse(inodes(*above[:2]) & set(synced))

    def test_linked_folder_on_another_drive_is_asked_too(self):
        other = self.base / "other"
        other.mkdir()
        self.dest.mkdir()
        (self.dest / "2026").symlink_to(other)
        real = os.fstat

        def fstat(fd):
            info = real(fd)
            if stat.S_ISDIR(info.st_mode) and info.st_ino in numbers:
                values = list(info)
                values[2] += 1
                return os.stat_result(values)
            return info

        (other / "05").mkdir()
        numbers = inodes(other, other / "05")
        with self.watch(), patch.object(os, "fstat", fstat):
            self.assertEqual(self.run_main("card1", "--apply", by="date")[0], 0)
        self.assertEqual(len({call["device"] for call in self.calls}), 2)
        self.assertEqual(len(self.calls), 2)

    def test_refusal_changes_the_text_but_not_the_status(self):
        for answer in (errno.ENOTSUP, errno.EROFS):
            for run, count in (("copy", self.counts(2)), ("rerun", self.counts(0, same=2))):
                with self.subTest(run, answer=errno.errorcode[answer]), drive(answer):
                    status, _, err = self.run_main("card1", "--apply")
                    self.assertEqual(status, 0)
                    self.assertTrue(err.endswith(count + flush.UNCONFIRMED + "\n"), err)
                    self.assertIn("Eject an external drive before you unplug it.", err)
            shutil.rmtree(self.dest)
        with drive():
            self.assertEqual(self.run_main("card1", "--apply")[2], self.counts(2))

    def test_unsupported_sync_of_a_folder_does_not_stop_the_copy(self):
        real = os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, "Invalid argument")
            real(fd)

        with patch.object(os, "fsync", fsync), drive(errno.ENOTSUP):
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual((status, err), (0, self.counts(2) + flush.UNCONFIRMED + "\n"))

    def test_linux_has_no_message_after_a_normal_copy(self):
        with linux():
            for count in (self.counts(2), self.counts(0, same=2)):
                status, _, err = self.run_main("card1", "--apply", by="date")
                self.assertEqual(status, 0)
                self.assertTrue(err.endswith(count), err)

    def test_one_refusal_on_linux_is_enough_for_the_message(self):
        months = [self.dest / "2023/11", self.dest / "2026/05"]
        folders = [self.base, self.dest, *(p.parent for p in months), *months]
        copies = [self.dest / "2023/11/second.mov", self.dest / "2026/05/clip.mov"]
        for run, places in (("copy", folders), ("rerun", [*folders[1:], *copies])):
            for place in places:
                with self.subTest(run, place=str(place.relative_to(self.base))):
                    if run == "rerun":
                        self.assertEqual(self.run_main("card1", "--apply", by="date")[0], 0)
                        self.assertTrue(place.exists())
                    with linux(errno.EINVAL, [place]) as refused:
                        status, _, err = self.run_main("card1", "--apply", by="date")
                    self.assertTrue(refused)
                    self.assertEqual(status, 0)
                    count = self.counts(2) if run == "copy" else self.counts(0, same=2)
                    self.assertTrue(err.endswith(count + flush.UNCONFIRMED + "\n"), err)
                shutil.rmtree(self.dest)

    def test_failed_linux_drive_stops_the_run_without_a_count(self):
        for code in (errno.EROFS, errno.EIO):
            for run in ("copy", "rerun"):
                with self.subTest(run, code=errno.errorcode[code]), linux(code, [self.dest]):
                    status, _, err = self.run_main("card1", "--apply")
                    self.assertEqual(status, 2)
                    self.assertIn("The destination drive did not store all clips", err)
                    self.assertNotIn("Clips:", err)
            shutil.rmtree(self.dest)

    def test_stopped_run_on_linux_names_a_refusal(self):
        card, away = self.first.parent, self.base / "away"
        for places in ([], [self.dest]):
            with self.subTest(places=len(places)):
                with linux(errno.EINVAL, places):
                    status, _, err = self.stop(lambda: card.rename(away))
                self.assertEqual((status, flush.UNCONFIRMED in err), (2, bool(places)))
                away.rename(card)
                shutil.rmtree(self.dest)

    def test_nothing_is_asked_without_a_copy(self):
        with self.watch(answer=False):
            status, _, err = self.run_main("card1")
            self.assertEqual((status, err, self.calls), (0, "", []))
            self.target().parent.mkdir(parents=True)
            for clip in self.months:
                self.target(name=clip.name).write_bytes(b"another clip")
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual((status, self.calls), (1, []))
        self.assertNotIn(flush.UNCONFIRMED, err)

    def test_error_of_the_drive_stops_the_run_without_a_count(self):
        for code in (errno.EIO, errno.ENXIO, errno.ENOSPC):
            error = OSError(code, os.strerror(code))
            with self.subTest(errno.errorcode[code]):
                with self.watch(error):
                    status, _, err = self.run_main("card1", "--apply")
                self.assertEqual((status, len(self.calls)), (2, 1))
                self.assertIn("The destination drive did not store all clips", err)
                self.assertTrue(err.endswith(f"Error: {wording.plain(error)}\n"), err)
                self.assertNotIn("Clips:", err)
                shutil.rmtree(self.dest)

    def test_drive_lost_during_the_flush(self):
        away = self.base / "away"

        def gone():
            self.dest.rename(away)

        def another_drive():
            gone()
            shutil.copytree(away, self.dest)

        for change in (gone, another_drive):
            # The call itself can succeed. The folder shows that the drive is another one.
            for answer in (True, OSError(errno.EBADF, "Bad file descriptor")):
                with self.subTest(change.__name__, answer=answer):
                    with self.watch(answer, change):
                        status, _, err = self.run_main("card1", "--apply")
                    self.assertEqual(status, 2)
                    self.assertIn("The copy is not complete.", err)
                    self.assertIn(f"Error: The destination folder {self.dest} was disc", err)
                    self.assertNotIn("Clips:", err)
                    shutil.rmtree(self.dest, ignore_errors=True)
                    shutil.rmtree(away)

    def test_source_can_be_removed_during_the_flush(self):
        card, away = self.first.parent, self.base / "away"
        with self.watch(action=lambda: card.rename(away)):
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual((status, err), (0, self.counts(2)))

    def stop(self, action, *extra):
        """Act after the first clip was reported."""
        out, err = Trigger("\n", action), io.StringIO()
        args = ["organize", str(self.first.parent), str(self.dest), "--by", "format", "--apply"]
        with redirect_stdout(out), redirect_stderr(err):
            status = main([*args, *extra])
        return status, out.getvalue(), err.getvalue()

    def test_stopped_run_stores_the_clips_that_it_reported(self):
        card, away = self.first.parent, self.base / "away"

        def cancel():
            raise KeyboardInterrupt

        for name, action, expected in (
            ("lost source", lambda: card.rename(away), 2),
            ("cancel", cancel, 130),
        ):
            for answer in (True, False, OSError(errno.EIO, "Input/output error")):
                with self.subTest(name, answer=answer):
                    with self.watch(answer):
                        status, _, err = self.stop(action)
                    self.assertEqual((status, len(self.calls)), (expected, 1))
                    self.assertEqual(self.calls[0]["files"], ["clip.mov"])
                    self.assertEqual(flush.UNCONFIRMED in err, answer is False)
                    lost = isinstance(answer, OSError)
                    self.assertEqual(err.count(organizer.NOT_STORED + "\n"), int(lost))
                    # The first problem stays the reported one.
                    self.assertNotIn("Input/output error", err)
                    if away.exists():
                        away.rename(card)
                    shutil.rmtree(self.dest)

    def test_cancel_during_the_flush_asks_again(self):
        def cancel():
            if len(self.calls) == 1:
                raise KeyboardInterrupt

        for answer, line in (
            (True, ""),
            (False, flush.UNCONFIRMED + "\n"),
            (OSError(errno.EIO, "Input/output error"), organizer.NOT_STORED + "\n"),
            (KeyboardInterrupt(), organizer.NOT_STORED + "\n"),
        ):
            with self.subTest(answer=answer), self.watch(answer, cancel):
                status, _, err = self.run_main("card1", "--apply")
                self.assertEqual((status, len(self.calls)), (130, 2))
                self.assertEqual(err, line + "Canceled. Rerun to copy the remaining files.\n")
            shutil.rmtree(self.dest)

    def test_second_cancel_during_the_flush_of_a_canceled_run(self):
        def cancel():
            raise KeyboardInterrupt

        with self.watch(action=cancel):
            status, _, err = self.stop(cancel)
        self.assertEqual((status, len(self.calls)), (130, 1))
        self.assertEqual(err.count(organizer.NOT_STORED + "\n"), 1)

    def test_both_drives_lost_keeps_the_first_problem(self):
        card, away = self.first.parent, self.base / "away"
        with self.watch(action=lambda: self.dest.rename(self.base / "gone")):
            status, _, err = self.stop(lambda: card.rename(away))
        self.assertEqual(status, 2)
        self.assertEqual(err.count(organizer.NOT_STORED + "\n"), 1)
        self.assertIn(f"Error: The source folder {card} was disconnected", err.splitlines()[-1])
        self.assertNotIn("destination folder", err)

    def test_incomplete_run_stores_its_clips_before_it_says_so(self):
        self.target(name="second.mov").parent.mkdir(parents=True)
        self.target(name="second.mov").write_bytes(b"other!")
        with self.watch():
            status, _, err = self.run_main("card1", "--apply")
        self.assertEqual((status, len(self.calls)), (1, 1))
        self.assertNotIn("The copy is not complete.", self.calls[0]["err"])
        self.assertIn("The copy is not complete.", err)

    def test_another_drive_at_the_same_path_is_not_asked(self):
        away = self.base / "away"

        def swap():
            self.dest.rename(away)
            shutil.copytree(away, self.dest)

        with self.watch():
            status, _, err = self.stop(swap)
        self.assertEqual((status, self.calls), (2, []))
        self.assertIn(f"Error: The destination folder {self.dest} was disconnected", err)

    def test_many_folders_need_few_open_files(self):
        for number in range(300):
            clip = self.clip(f"card1/{number}.mov", b"x")
            os.utime(clip, (number * 31 * 86400 + 1e8,) * 2)
        import resource

        limits = resource.getrlimit(resource.RLIMIT_NOFILE)
        used = len(os.listdir("/dev/fd"))
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, limits)
        resource.setrlimit(resource.RLIMIT_NOFILE, (used + 40, limits[1]))
        status, _, err = self.run_main("card1", "--apply", by="date")
        self.assertEqual(status, 0, err)
        self.assertEqual(len(os.listdir("/dev/fd")), used)


class ArchiveTests(ReviewFixture):
    """The transfer log and the manifest never say more than the drive has stored."""

    def setUp(self):
        super().setUp()
        self.dest = self.home.parent / "archive"
        self.dest.mkdir()
        uid = self.run_main("find", "--json")[1]["items"][0]["id"]
        self.run_main("decide", uid, "--keep", "--json")
        self.args = ["archive", "--clip", uid, "--dest", self.dest, "--apply", "--json"]
        self.names = [self.target.name, self.proxy.name]
        self.events = []

    def run_main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            status = main([*map(str, args), "--work-dir", str(self.home)])
        text = out.getvalue()
        return status, json.loads(text) if "--json" in args else text

    def watch(self, answer=True):
        """List every full flush, record and manifest line, with the files on the drive."""
        save, note = archive.save, archive.note

        def files():
            names = [p.name for p in self.dest.rglob("*") if p.is_file()]
            return sorted("part" if name.endswith(".part") else name for name in names)

        def store(fd):
            own = os.path.samestat(os.fstat(fd), self.home.stat())
            self.events.append(("store", "log" if own else files()))
            if isinstance(answer, OSError) and len(self.events) == answer.filename:
                raise answer
            return answer is not False

        def saved(db, dest, entry, record):
            self.events.append(
                ("save", [key for key in ("verified", "published") if key in record])
            )
            save(db, dest, entry, record)

        def noted(out, dest, member, errors):
            self.events.append(("note", member["status"]))
            note(out, dest, member, errors)

        return patch.multiple(archive, save=saved, note=noted), patch.object(flush, "store", store)

    def test_failed_full_store_leaves_verified_bytes_under_the_temporary_name(self):
        """A power loss must not expose a final name before the drive gets the contents."""

        def fail_for_file(fd):
            if stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(errno.EIO, "staging flush failed")
            return True

        with drive(), patch.object(flush, "store", fail_for_file):
            status, data = self.run_main(*self.args)
        self.assertEqual((status, data["verified"]), (1, 0))
        self.assertIn("staging flush failed", data["errors"][0]["error"])
        self.assertFalse((self.dest / data["members"][0]["output"]).exists())
        (part,) = self.dest.rglob("*.part")
        self.assertEqual(part.read_bytes(), self.target.read_bytes())
        status, resumed = self.run_main(*self.args, "--resume")
        self.assertEqual((status, resumed["verified"]), (0, 2))

    def test_refused_content_store_cannot_be_hidden_by_a_confirmed_rename(self):
        def refuse_file(fd):
            return not stat.S_ISREG(os.fstat(fd).st_mode)

        with drive(), patch.object(flush, "store", refuse_file):
            status, data = self.run_main(*self.args)
        self.assertEqual((status, data["verified"]), (0, 2))
        self.assertEqual(data.get("unconfirmed"), flush.UNCONFIRMED)
        self.assertFalse(any(m["drive_confirmed"] for m in data["members"]))

    def test_drive_is_asked_before_each_record(self):
        records, stores = self.watch()
        with drive(), records, stores:
            status, data = self.run_main(*self.args)
        self.assertEqual((status, data["verified"]), (0, 2))
        first, second = self.names
        self.assertEqual(
            self.events,
            [
                ("store", ["part"]),
                ("save", []),
                ("store", ["part"]),
                ("save", ["verified"]),
                ("store", "log"),
                ("store", [first]),
                ("note", "verified"),
                ("store", sorted([first, "part"])),
                ("save", []),
                ("store", sorted([first, "part"])),
                ("save", ["verified"]),
                ("store", "log"),
                ("store", sorted([first, second])),
                ("note", "verified"),
            ],
        )
        self.assertEqual([m["drive_confirmed"] for m in data["members"]], [True, True])
        # A run that finds earlier copies cannot know if the drive stored them.
        self.events.clear()
        records, stores = self.watch()
        with drive(), records, stores:
            status, data = self.run_main(*self.args, "--resume")
        self.assertEqual([m["status"] for m in data["members"]], ["reverified"] * 2)
        self.assertEqual([name for name, _ in self.events], ["store", "note"] * 2)

    def test_every_file_and_folder_is_synced_first(self):
        for run in ("copy", "resume"):
            self.events.clear()
            records, stores = self.watch()
            real, places = os.fsync, {}

            def fsync(fd, real=real, places=places):
                places.setdefault(len(self.events), set()).add(os.fstat(fd).st_ino)
                real(fd)

            with self.subTest(run), drive(), records, stores, patch.object(os, "fsync", fsync):
                status, data = self.run_main(*self.args, "--resume")
                self.assertEqual((status, data["verified"]), (0, 2))
                copy = self.dest / data["members"][0]["output"]
                # The number is the count of the events before it.
                self.assertLessEqual(inodes(self.dest, copy.parent), places[0])
                if run == "copy":
                    self.assertEqual(self.events[3], ("save", ["verified"]))
                    self.assertLessEqual(inodes(copy), places[2])
                    self.assertLessEqual(inodes(self.home), places[4])
                    self.assertLessEqual(inodes(copy.parent), places[5])

    def test_log_writes_keep_their_order(self):
        with closing(archive.journal(self.home)) as db:
            values = [
                db.execute(f"PRAGMA {name}").fetchone()[0]
                for name in ("synchronous", "fullfsync", "journal_mode")
            ]
        self.assertEqual(values, [2, 1, "delete"])

    def test_locked_folder_is_not_called_a_lost_drive(self):
        denied = PermissionError(errno.EACCES, "Permission denied")
        with patch.object(quarantine, "directory", side_effect=denied):
            text = archive.problem(SimpleNamespace(directory=self.dest), denied)
        self.assertEqual(text, wording.plain(denied))

    def test_lost_drive_is_named(self):
        away = self.dest.with_name("away")
        for gone in (True, False):

            def store(fd, gone=gone):
                if gone:
                    self.dest.rename(away)
                raise OSError(errno.EBADF, "Bad file descriptor")

            with self.subTest(destination=gone):
                with patch.object(flush, "store", store):
                    status, data = self.run_main(*self.args)
                self.assertEqual((status, data["verified"]), (1, 0))
                (problem,) = data["errors"]
                self.assertNotIn("Bad file descriptor", problem["error"])
                self.assertIn(f"destination drive at {str(self.dest)!r} was", problem["error"])
                self.assertIn("with --resume", problem["error"])
                self.assertEqual("source drive" in problem["error"], not gone)
                if gone:
                    away.rename(self.dest)
                self.assertEqual(self.run_main(*self.args, "--resume")[1]["verified"], 2)
                shutil.rmtree(self.dest)
                self.dest.mkdir()
                (self.home / "archive.sqlite").unlink()

    def test_refusal_changes_the_text_but_not_the_status(self):
        with drive(errno.ENOTSUP):
            status, data = self.run_main(*self.args)
        self.assertEqual((status, data["status"], data["warnings"]), (0, "ok", []))
        lines = [json.loads(line) for line in Path(data["manifest"]).read_text().splitlines()]
        for rows in (data["members"], lines):
            self.assertEqual(
                [(m["status"], m["drive_confirmed"]) for m in rows], [("verified", False)] * 2
            )
        args = [arg for arg in self.args if arg != "--json"] + ["--resume"]
        with drive(errno.ENOTSUP):
            status, text = self.run_main(*args)
        self.assertEqual((status, text.count("reverified")), (0, 2))
        self.assertTrue(text.endswith(flush.UNCONFIRMED + "\n"), text)
        with drive():
            status, text = self.run_main(*args)
        self.assertEqual((status, flush.UNCONFIRMED in text), (0, False))
        # A preview copied nothing, so there is nothing to confirm.
        preview = ["--preview" if arg == "--apply" else arg for arg in args]
        self.assertNotIn(flush.UNCONFIRMED, self.run_main(*preview)[1])

    def test_linux_names_only_a_refusal(self):
        text = [arg for arg in self.args if arg != "--json"] + ["--resume"]
        with linux():
            for state in ("verified", "reverified"):
                status, data = self.run_main(*self.args, "--resume")
                self.assertEqual((status, "unconfirmed" in data), (0, False))
                self.assertEqual(
                    [(m["status"], m["drive_confirmed"]) for m in data["members"]],
                    [(state, True)] * 2,
                )
            self.assertNotIn(flush.UNCONFIRMED, self.run_main(*text)[1])
        (folder,) = {(self.dest / m["output"]).parent for m in data["members"]}
        with linux(errno.EINVAL, [folder]) as refused:
            status, out = self.run_main(*text)
        self.assertTrue(refused)
        self.assertEqual(status, 0)
        self.assertTrue(out.endswith(flush.UNCONFIRMED + "\n"), out)
        with linux(errno.EROFS, [folder]):
            status, data = self.run_main(*self.args, "--resume")
        self.assertEqual((status, data["members"][0]["status"]), (1, "failed"))
        self.assertNotIn("unconfirmed", data)

    def test_new_copy_below_an_unconfirmed_folder_is_not_confirmed(self):
        # An earlier run created this folder. Only the folder that holds its name is refused.
        (self.dest / "Test").mkdir(0o700)
        with linux(errno.EINVAL, [self.dest]) as refused:
            status, data = self.run_main(*self.args)
        self.assertTrue(refused)
        self.assertEqual((status, data.get("unconfirmed")), (0, flush.UNCONFIRMED))
        self.assertEqual(
            [(m["status"], m["drive_confirmed"]) for m in data["members"]],
            [("verified", False)] * 2,
        )

    def test_linux_counts_each_sync_of_an_earlier_copy(self):
        self.assertEqual(self.run_main(*self.args)[0], 0)
        real = flush.sync
        # The folder above, the folder of the copy, and the call of store().
        for place in range(3):
            answers = []

            def sync(fd, place=place, answers=answers):
                answers.append(len(answers) % 3 != place and real(fd))
                return answers[-1]

            with self.subTest(place), linux(), patch.object(flush, "sync", sync):
                status, data = self.run_main(*self.args, "--resume")
                self.assertEqual((status, data["unconfirmed"]), (0, flush.UNCONFIRMED))
                self.assertEqual(len(answers), 6)

    def test_error_of_the_drive_is_not_verified_and_can_be_resumed(self):
        # The part name, its contents, the transfer log and the final name.
        for number in (1, 3, 5, 6):
            with self.subTest(event=number):
                self.events.clear()
                records, stores = self.watch(OSError(errno.EIO, "drive lost", number))
                with drive(), records, stores:
                    status, data = self.run_main(*self.args, "--resume")
                self.assertEqual((status, data["verified"]), (1, 0))
                self.assertIn("drive lost", data["errors"][0]["error"])
                self.assertEqual(data["members"][0]["status"], "failed")
                self.assertNotIn(("note", "verified"), self.events)
                self.assertEqual(self.events[-1], ("note", "failed"))
                self.assertEqual(self.run_main(*self.args, "--resume")[1]["verified"], 2)
                shutil.rmtree(self.dest)
                self.dest.mkdir()
                (self.home / "archive.sqlite").unlink()


STORE = flush.store
HERE = ["edit.m", "master", "recove"]
MOVED = ["master", "origin", "recove"]


def journaled(state):
    """The next step may start only after the computer's own drive has stored the state."""
    return [("save", state), "journal stored"]


class CleanupTests(ReviewFixture):
    """The recovery journal is never ahead of the drive."""

    def setUp(self):
        super().setUp()
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        self.session = Session(self.db, self.home, self.result)
        self.vault = self.root / quarantine.VAULT
        self.events = []

    def own(self, fd):
        return os.path.samestat(os.fstat(fd), self.home.stat())

    @contextmanager
    def watch(self):
        """List every full flush and journal state, with the names on the drive.

        synced has the files and folders that were synced after each number of events.
        """
        save, fsync = quarantine.Journal.save_all, os.fsync
        self.events.clear()
        self.synced = {}

        def store(fd):
            if self.own(fd):
                self.events.append("journal stored")
                return True
            names = [p.name for p in self.root.rglob("*") if p.is_file()]
            self.events.append(("store", sorted(n[:6] for n in names if n != "edit.LRF")))
            return True

        def saved(journal, records, state):
            self.events.append(("save", state))
            save(journal, records, state)

        def sync(fd):
            self.synced.setdefault(len(self.events), set()).add(os.fstat(fd).st_ino)
            fsync(fd)

        with (
            patch.object(quarantine.Journal, "save_all", saved),
            patch.object(flush, "store", store),
            patch.object(os, "fsync", sync),
        ):
            yield

    def answer(self, *answers):
        """Let the drive of the clips give these answers. The drive of the journal works."""
        answers = iter(answers)

        def store(fd):
            if self.own(fd):
                return True
            result = next(answers)
            if isinstance(result, OSError):
                raise result
            return result

        return patch.object(flush, "store", store)

    @contextmanager
    def killed(self, number=1):
        """End a command directly after a rename, before anything stores it."""
        real, calls = quarantine.store_names, []

        def store_names(*folders):
            calls.append(folders)
            if len(calls) == number:
                raise KeyboardInterrupt
            return real(*folders)

        with (
            patch.object(quarantine, "store_names", store_names),
            self.assertRaises(KeyboardInterrupt),
        ):
            yield

    def undo(self, cleanup):
        ticket = cleanup.preview()["history"][0]["ticket"]
        cleanup.commit({"ticket": ticket, "confirm": "RESTORE"})

    def states(self):
        return [r["state"] for r in quarantine.Journal(self.session).records()]

    def run_all(self, interval=(0, 7)):
        self.row["interval"] = list(interval)
        self.session = Session(self.db, self.home, self.result)
        key = next(iter(self.session.items))
        revision = self.session.snapshot()["items"][0]["decision"]["revision"]
        # The mark is stored too, but these tests are about the journal and the clips.
        with patch.object(flush, "store", STORE):
            self.session.mark(dict(self.body, key=key, revision=revision, choice="delete"))
        cleanup = Cleanup(self.session, True)
        row = cleanup.preview()["files"][0]
        cleanup.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        return cleanup, row["id"]

    def test_quarantine_and_restore(self):
        # An earlier run can have been killed after it created this folder.
        self.vault.mkdir(0o700)
        with self.watch():
            cleanup, run = self.run_all()
        folder = self.vault / run
        self.assertEqual(
            self.events,
            [("store", HERE), *journaled("prepared"), ("store", MOVED), *journaled("applied")],
        )
        manifest = folder / "recovery.json"
        self.assertLessEqual(inodes(self.root, self.vault, folder, manifest), self.synced[0])
        self.assertLessEqual(inodes(self.home), self.synced[2])
        self.assertLessEqual(inodes(self.root, folder), self.synced[3])
        with self.watch():
            self.undo(cleanup)
        self.assertEqual(
            self.events, [*journaled("restoring"), ("store", HERE), *journaled("restored")]
        )
        self.assertLessEqual(inodes(self.root, folder), self.synced[2])

    def test_repeated_restore_stores_what_an_earlier_run_moved(self):
        cleanup, run = self.run_all()
        with self.killed():
            self.undo(cleanup)
        self.assertEqual((self.target.exists(), self.states()), (True, ["restoring"]))
        with self.watch():
            self.undo(cleanup)
        self.assertEqual(
            self.events, [*journaled("restoring"), ("store", HERE), *journaled("restored")]
        )
        self.assertLessEqual(inodes(self.root, self.vault / run), self.synced[2])

    def test_repeated_restore_of_an_edit_stores_both_files(self):
        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        with patch.object(quarantine, "render", render):
            cleanup, run = self.run_all([1, 3])
        for number in (1, 2):
            # The first run moves only the original, the second only the edit.
            with self.killed():
                self.undo(cleanup)
            self.assertEqual((self.vault / run / "edit.mp4").exists(), number == 2)
            self.assertEqual(self.states(), ["restoring"])
        with self.watch():
            self.undo(cleanup)
        self.assertEqual([e[0] for e in self.events], ["save", "j", "store", "save", "j"])
        self.assertLessEqual(inodes(self.root, self.vault / run), self.synced[2])

    def test_canceled_purge_stores_what_an_earlier_run_moved(self):
        cleanup, run = self.run_all()
        service = Purge(self.session)
        body = confirmation(service.preview({"ids": [run], "goal_bytes": 0}))
        # The purge ends after its rename, before it asks the drive.
        with (
            patch.object(quarantine, "sync_file", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            service.commit(body)
        with self.killed():
            self.undo(cleanup)
        self.assertEqual(self.states(), ["purging"])
        self.assertTrue((self.vault / run / "original.mp4").exists())
        with self.watch():
            self.undo(cleanup)
        self.assertEqual(
            self.events,
            [
                ("store", MOVED),
                *journaled("applied"),
                *journaled("restoring"),
                ("store", HERE),
                *journaled("restored"),
            ],
        )
        self.assertLessEqual(inodes(self.vault / run), self.synced[0])

    def test_no_file_moves_before_the_journal_is_stored(self):
        store = flush.store

        def failed(fd):
            if self.own(fd):
                raise OSError(errno.EIO, "Input/output error")
            return store(fd)

        with patch.object(flush, "store", failed), self.assertRaises(OSError):
            self.run_all()
        self.assertEqual((self.target.exists(), self.states()), (True, ["prepared"]))
        self.undo(Cleanup(self.session, True))
        cleanup, run = self.run_all()
        original = self.vault / run / "original.mp4"
        with patch.object(flush, "store", failed), self.assertRaises(OSError):
            self.undo(cleanup)
        self.assertTrue(original.exists())
        self.undo(cleanup)
        self.assertEqual(self.states(), ["restored"] * 2)

    def test_journal_writes_keep_their_order(self):
        self.run_all()
        with closing(quarantine.Journal(self.session).connect()) as db:
            values = [
                db.execute(f"PRAGMA {name}").fetchone()[0]
                for name in ("synchronous", "fullfsync", "journal_mode")
            ]
        # 2 is FULL. fullfsync covers every sync of SQLite.
        self.assertEqual(values, [2, 1, "delete"])

    def test_every_journal_write_keeps_its_order(self):
        connections, real = [], sqlite3.connect

        def connect(*args, **kw):
            db = real(*args, **kw)
            connections.append([])
            db.set_trace_callback(connections[-1].append)
            return db

        with patch.object(sqlite3, "connect", connect):
            _, run = self.run_all()
            quarantine.Journal(self.session).failure(run, "stopped", "restore")
        writes = [
            sql for sql in connections if any("INTO events" in statement for statement in sql)
        ]
        self.assertEqual(len(writes), 3)
        for sql in writes:
            first = next(i for i, text in enumerate(sql) if text.startswith(("CREATE", "INSERT")))
            self.assertIn("PRAGMA fullfsync=ON", sql[:first])

    def test_interrupted_journal_write_is_undone(self):
        _, run = self.run_all()
        journal = quarantine.Journal(self.session)
        records, events = journal.records(), journal.events()
        files = [journal.path, journal.path.with_name("cleanup.sqlite-journal")]
        with closing(sqlite3.connect(journal.path)) as db:
            # A small cache makes SQLite write pages before the commit.
            db.execute("PRAGMA cache_size=1")
            db.execute("UPDATE operations SET data=data || ?", ("x" * 100_000,))
            db.execute("UPDATE events SET state='lost'")
            data = [path.read_bytes() for path in files]
            db.rollback()
        for path, content in zip(files, data):
            path.write_bytes(content)
        self.assertEqual(journal.events(), events)
        for path, content in zip(files, data):
            path.write_bytes(content)
        self.assertEqual(journal.records(), records)
        self.assertEqual(self.states(), ["applied"])
        for path, content in zip(files, data):
            path.write_bytes(content)
        # A failed step is noted before anything reads the journal.
        journal.failure(run, "stopped", "restore")
        self.assertEqual(journal.records(), records)
        states = [event["state"] for event in journal.events()[run]]
        self.assertEqual(states, ["prepared", "applied", "restore failed · stopped"])

    def test_purge_stores_the_survivor_before_and_the_removal_after(self):
        _, run = self.run_all()
        service = Purge(self.session)
        with self.watch():
            body = confirmation(service.preview({"ids": [run], "goal_bytes": 0}))
            self.assertEqual(service.commit(body)["errors"], [])
        staged = [".purge", "master", "recove"]
        self.assertEqual(
            self.events,
            [
                *journaled("purging"),
                ("store", staged),
                ("store", ["master", "recove"]),
                *journaled("purged"),
            ],
        )
        # The one request before the removal covers the hidden name and the survivor.
        places = inodes(self.reference, self.root, self.vault / run)
        self.assertLessEqual(places, self.synced[2])
        self.assertLessEqual(inodes(self.vault / run), self.synced[3])

    def test_lost_drive_never_ends_an_operation(self):
        lost = OSError(errno.EBADF, "Bad file descriptor")
        for number, state in ((1, None), (2, "prepared")):
            with self.subTest(number):
                answers = [True] * (number - 1) + [lost]
                with self.answer(*answers), self.assertRaises(OSError):
                    self.run_all()
                records = quarantine.Journal(self.session).records()
                self.assertEqual([r["state"] for r in records], [state] if state else [])
        self.assertEqual(self.reference.read_bytes(), b"0123456789")

    def test_purge_keeps_its_intent_if_the_removal_is_not_stored(self):
        _, run = self.run_all()
        for before, left in (([], True), ([True], False)):
            with self.subTest(left=left):
                service = Purge(self.session)
                body = confirmation(service.preview({"ids": [run], "goal_bytes": 0}))
                lost = OSError(errno.EBADF, "Bad file descriptor")
                with self.answer(*before, lost):
                    outcome = service.commit(body)
                self.assertTrue(outcome["errors"])
                self.assertEqual(outcome["removed"], [])
                (record,) = service.journal.records()
                self.assertEqual(record["state"], "purging")
                staged = self.root / record["archive"] / record["purge"]["staged"]
                self.assertEqual(staged.exists(), left)
        self.assertEqual(self.reference.read_bytes(), b"0123456789")

    def test_closing_a_missing_purge_stores_the_folder_first(self):
        _, run = self.run_all()
        service = Purge(self.session)
        body = confirmation(service.preview({"ids": [run], "goal_bytes": 0}))
        lost = OSError(errno.EBADF, "Bad file descriptor")
        with self.answer(True, lost):
            service.commit(body)
        (record,) = service.journal.records()
        with patch.object(flush, "store", side_effect=lost) as store, self.assertRaises(OSError):
            purge.inspect_missing(self.session, record)
        store.assert_called_once()
        with self.watch():
            self.assertEqual(purge.inspect_missing(self.session, record)["id"], run)
        # The drive must hold the survivor too, with its name.
        places = inodes(self.reference, self.root, self.vault / run)
        self.assertLessEqual(places, self.synced[0])


if __name__ == "__main__":
    unittest.main()
