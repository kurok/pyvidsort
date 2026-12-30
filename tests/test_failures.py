"""A clip that no scan could read stays out of cleanup until a light or deep scan reads it."""

import errno
import json
import os
import shutil
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from pyvidsort import catalog, failures, media
from tests.test_damaged_state import DAMAGED, META
from tests.test_holds import Helpers

FAILED = [failures.REASON]
UNREADABLE = "Unreadable or unsupported video"


class FailureTests(Helpers, unittest.TestCase):
    """The clips a.mp4 and b.mp4 are identical. A probe refuses the contents in self.broken."""

    def setUp(self):
        super().setUp()
        self.clip, self.copy = self.root / "a.mp4", self.root / "b.mp4"
        self.copy.write_bytes(self.clip.read_bytes())
        self.broken = {self.clip.read_bytes()}
        self.plan = self.base / "plan.json"
        self.probed = []

    def probe(self, file, *args, **kwargs):
        self.probed.append(os.fstat(file.fileno()).st_ino)
        file.seek(0)
        if file.read() in self.broken:
            raise media.UnsupportedMedia(UNREADABLE)
        return META

    def read(self, *args, code=0, probe=None):
        """Scan with a light profile."""
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", side_effect=probe or self.probe),
        ):
            return self.scan("--profile", "light", *args, code=code)

    def protected(self, *args):
        """Scan without a profile. Return the clips that count as not readable."""
        return self.unreadable(self.scan(*args))

    def unreadable(self, report):
        self.assertTrue(report["complete"])
        return {path for path, reasons in report["protected"].items() if FAILED[0] in reasons}

    def refused(self, path="a.mp4"):
        args = "decide", self.item(path)["id"], "--reject", "--acknowledge-unique"
        (error,) = self.report(*args, code=2)["errors"]
        self.assertIn("A protected or retained recording cannot be rejected.", error["error"])
        self.assertIn("--profile light", error["error"])

    def later(self, path):
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_234_567_891))

    def test_changed_file_details_keep_the_protection(self):
        def grow():
            self.clip.write_bytes(b"another recording")

        def same_size():
            self.clip.write_bytes(b"x" * self.clip.stat().st_size)

        def swap():
            other = self.root / "other"
            other.write_bytes(b"a new file")
            other.replace(self.clip)

        for change in (
            lambda: self.clip.chmod(0o600),
            lambda: self.later(self.clip),
            same_size,
            grow,
            swap,
        ):
            with self.subTest(change=change):
                self.clip.write_bytes(self.copy.read_bytes())
                self.assertEqual(self.unreadable(self.read(code=1)), {"a.mp4", "b.mp4"})
                change()
                # A second scan sees an unchanged file, and it must know the reason too.
                for _ in range(2):
                    report = self.scan()
                    self.assertEqual(report["protected"], {"a.mp4": FAILED, "b.mp4": FAILED})
                    self.assertEqual(
                        report["recording_issues"],
                        {"a.mp4": failures.NOT_CHECKED, "b.mp4": UNREADABLE},
                    )
                    self.refused()

    def test_nothing_reaches_quarantine(self):
        order = "plan", "--volume", "SHOOT", "--out", self.plan
        self.scan()
        self.decide("a.mp4", "--reject")
        self.read(code=1)
        # A Reject from before the failure does not help.
        self.scan()
        error = self.report(*order, code=2)["errors"][0]["error"]
        self.assertIn(f"protected: {failures.REASON}", error)
        self.assertIn(failures.advice(FAILED), error)
        self.clip.chmod(0o600)
        self.scan()
        self.refused()
        self.report(*order, code=2)
        self.assertFalse(self.plan.exists())
        self.broken.clear()
        self.read("--force")
        self.decide("a.mp4", "--reject")
        self.report(*order)
        self.approve("quarantine", "--plan", self.plan, "--apply")
        self.assertFalse(self.clip.exists())

    def test_advice_names_the_profile_only_for_this_reason(self):
        self.scan()
        self.decide("a.mp4", "--reject")
        (self.root / "a.keep").touch()
        self.read(code=1)
        self.broken.clear()
        self.read("--force")
        order = "plan", "--volume", "SHOOT", "--out", self.plan
        self.assertNotIn("--profile", self.report(*order, code=2)["errors"][0]["error"])
        self.decide("a.mp4", "--undecided")
        args = "decide", self.item("a.mp4")["id"], "--reject"
        error = self.report(*args, code=2)["errors"][0]["error"]
        self.assertNotIn("--profile", error)

    def test_light_scan_ends_the_protection(self):
        for change in (lambda: None, lambda: self.clip.chmod(0o600), lambda: self.later(self.clip)):
            with self.subTest(change=change):
                self.broken = {self.clip.read_bytes()}
                self.read("--force", code=1)
                change()
                self.scan()
                self.broken.clear()
                report = self.read("--force")
                self.assertEqual((report["protected"], report["recording_issues"]), ({}, {}))
                # No trace is left for the next change.
                self.later(self.clip)
                self.clip.chmod(0o640)
                self.assertEqual(self.protected(), set())
                # A state that the file no longer has can stay. No other file has it.
                sql = "SELECT * FROM failures WHERE kind<>'file'"
                self.assertEqual(self.sql(sql, name="catalog.sqlite"), [])
        self.decide("a.mp4", "--reject")

    def test_changed_clip_that_still_fails(self):
        self.read(code=1)
        self.clip.chmod(0o600)
        self.scan()
        # The second scan uses the saved result.
        for probed in (1, 0):
            self.probed.clear()
            report = self.read(code=1)
            self.assertEqual(report["recording_issues"]["a.mp4"], UNREADABLE)
            self.assertEqual(report["protected"]["a.mp4"], FAILED)
            self.assertEqual(self.probed.count(self.clip.stat().st_ino), probed)

    def test_clip_of_a_plain_scan_is_not_protected(self):
        for _ in range(2):
            self.assertEqual(self.protected(), set())
            self.later(self.clip)
        self.broken.clear()
        self.read()
        self.clip.chmod(0o600)
        self.copy.write_bytes(b"another recording")
        self.assertEqual(self.protected(), set())
        self.assertEqual(self.protected("--force"), set())
        self.copy.write_bytes(self.clip.read_bytes())
        self.scan()
        self.decide("a.mp4", "--reject")

    def test_empty_clip_that_gets_content_is_not_protected(self):
        content = self.clip.read_bytes()
        self.clip.write_bytes(b"")
        self.assertEqual(self.scan()["protected"], {"a.mp4": ["empty"]})
        self.clip.write_bytes(content)
        self.assertEqual(self.scan()["protected"], {})

    def test_every_error_of_a_probe_counts(self):
        for error in (
            media.ProbeTimeout("Probe timed out"),
            media.UnsupportedMedia("Thumbnail only"),
            ValueError("no JSON"),
        ):
            with self.subTest(error=error):
                self.read("--force", code=1, probe=error)
                self.later(self.clip)
                self.assertEqual(self.protected(), {"a.mp4", "b.mp4", "c.mp4"})
        opened = media.open_checked

        def denied(root, path, stamp):
            if path == "a.mp4":
                raise media.Unreadable(errno.EACCES, "Permission denied", path)
            return opened(root, path, stamp)

        self.broken.clear()
        self.read()
        with patch.object(media, "open_checked", denied):
            self.read("--force", code=1)
        self.clip.chmod(0o600)
        report = self.scan()
        self.assertEqual(report["recording_issues"], {"a.mp4": failures.NOT_CHECKED})

    def test_empty_file_between_two_scans(self):
        self.read(code=1)
        content = self.clip.read_bytes()
        self.clip.write_bytes(b"")
        report = self.scan()
        self.assertEqual(report["protected"]["a.mp4"], ["empty"])
        self.assertEqual(report["recording_issues"]["a.mp4"], "Empty")
        self.clip.write_bytes(content)
        self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})

    def test_clip_that_leaves_the_list_and_comes_back(self):
        folder = self.root / "sub"
        folder.mkdir()
        self.clip.rename(folder / "a.mp4")
        for args in (("-r", "--exclude", "sub"), ("--no-recursive",)):
            with self.subTest(args=args):
                self.assertEqual(self.unreadable(self.read("-r", code=1)), {"sub/a.mp4", "b.mp4"})
                self.assertEqual(self.protected(*args), {"b.mp4"})
                self.assertEqual(self.protected(*args), {"b.mp4"})
                self.assertEqual(self.protected("-r"), {"sub/a.mp4", "b.mp4"})
        (folder / "a.mp4").rename(self.base / "away.mp4")
        self.assertEqual(self.protected("-r"), {"b.mp4"})
        shutil.copy(self.base / "away.mp4", folder / "a.mp4")
        self.assertEqual(self.protected("-r"), {"sub/a.mp4", "b.mp4"})

    def test_new_name(self):
        self.read(code=1)
        self.clip.rename(self.root / "d.mp4")
        self.assertEqual(self.protected(), {"d.mp4", "b.mp4"})
        (self.root / "d.mp4").rename(self.root / "e.mp4")
        # Another recording takes the first name. Nobody has checked it.
        self.clip.write_bytes(b"another recording")
        self.assertEqual(self.protected(), {"a.mp4", "b.mp4", "e.mp4"})
        self.broken.clear()
        self.read("--force")
        (self.root / "e.mp4").chmod(0o600)
        self.assertEqual(self.protected(), set())

    def test_read_of_another_file_at_the_old_path(self):
        """The renamed clip is not in the part of the drive that the light scan reads."""
        folder = self.root / "broken"
        folder.mkdir()
        content = self.clip.read_bytes()
        for args, name in (
            (("--no-recursive",), "broken/a.mp4"),
            (("--exclude", "old.mp4"), "old.mp4"),
        ):
            with self.subTest(args=args):
                self.clip.write_bytes(content)
                self.copy.write_bytes(b"readable")
                self.assertEqual(self.unreadable(self.read("-r", code=1)), {"a.mp4"})
                self.clip.rename(self.root / name)
                self.clip.write_bytes(b"also readable")
                self.assertEqual(self.unreadable(self.read(*args)), set())
                self.assertEqual(self.protected("-r"), {name})
                self.refused(name)
                self.broken, broken = set(), self.broken
                self.assertEqual(self.unreadable(self.read("-r", "--force")), set())
                self.broken = broken
                (self.root / name).unlink()

    def test_two_failed_files_that_swap_names(self):
        self.copy.write_bytes(b"also broken")
        self.broken.add(b"also broken")
        self.read(code=1)
        for one, two in (("a.mp4", "x"), ("b.mp4", "a.mp4"), ("x", "b.mp4")):
            (self.root / one).rename(self.root / two)
        # Only the file that is b.mp4 now can be read.
        self.broken = {b"also broken"}
        self.assertEqual(self.unreadable(self.read("--exclude", "a.mp4")), set())
        self.clip.rename(self.root / "d.mp4")
        self.assertEqual(self.protected(), {"d.mp4"})

    def test_three_files_at_one_path_one_after_another(self):
        folder = self.root / "sub"
        folder.mkdir()
        self.copy.unlink()
        self.clip.unlink()
        for number in range(3):
            content = bytes([number]) * 100
            self.broken.add(content)
            self.clip.write_bytes(content)
            self.read("--no-recursive", code=1)
            self.clip.rename(folder / f"{number}.mp4")
        self.clip.write_bytes(b"readable")
        self.read("--no-recursive")
        self.assertEqual(self.protected("-r"), {f"sub/{n}.mp4" for n in range(3)})
        # A read of one file says nothing about the others.
        self.broken.remove(bytes([1]) * 100)
        self.read("-r", "--exclude", "sub/0.mp4", "--exclude", "sub/2.mp4")
        self.assertEqual(self.protected("-r"), {"sub/0.mp4", "sub/2.mp4"})

    def test_first_read_under_a_new_name(self):
        """No scan has listed the new name before, so only the file itself is known."""
        self.copy.unlink()
        self.read(code=1)
        self.clip.rename(self.root / "d.mp4")
        self.broken.clear()
        self.read()
        (self.root / "d.mp4").rename(self.root / "e.mp4")
        self.assertEqual(self.protected(), set())
        # Nobody has read the first path since the failure. One light scan ends this.
        self.clip.write_bytes(b"new at the first path")
        self.assertEqual(self.protected(), {"a.mp4"})
        self.assertEqual(self.unreadable(self.read()), set())
        self.assertEqual(self.sql("SELECT * FROM failures", name="catalog.sqlite"), [])

    def test_other_file_with_the_same_number_size_and_time(self):
        """Some drives give the number of one file to another. A read of it ends only its own row."""
        with closing(catalog.connect(self.home)) as db:
            known = failures.Failures(db, "SHOOT")
            known.add("a.mp4", "[1, 2, 3, 4, 5, 1]")
            known.clear("b.mp4", "[1, 2, 3, 4, 9, 1]")
            again = failures.Failures(db, "SHOOT")
            self.assertTrue(again.holds("a.mp4", "[1, 2, 3, 4, 5, 1]"))
            self.assertFalse(again.holds("b.mp4", "[1, 2, 3, 4, 9, 1]"))
            again.clear("a.mp4", "[1, 2, 3, 4, 5, 1]")
            self.assertFalse(failures.Failures(db, "SHOOT").paths)

    def test_table_stays_small(self):
        self.read(code=1)
        rows = self.sql("SELECT * FROM failures", name="catalog.sqlite")
        self.assertEqual(len(rows), 4)
        for _ in range(3):
            self.scan()
            self.read("--force", code=1)
        self.assertEqual(self.sql("SELECT * FROM failures", name="catalog.sqlite"), rows)

    def test_name_with_accents_in_another_form(self):
        with closing(catalog.connect(self.home)) as db:
            known = failures.Failures(db, "SHOOT")
            known.add("Cafe\u0301.mp4", "[1, 2, 3, 4, 5, 1]")
            for again in (known, failures.Failures(db, "SHOOT")):
                self.assertTrue(again.holds("Caf\u00e9.mp4", "[1, 9, 9, 9, 9, 1]"))
                self.assertFalse(again.holds("Cafe.mp4", "[1, 9, 9, 9, 9, 1]"))
            known.clear("Caf\u00e9.mp4", "[1, 9, 9, 9, 9, 1]")
            self.assertFalse(failures.Failures(db, "SHOOT").paths)

    def test_other_volume_is_not_affected(self):
        self.read(code=1)
        self.scan()
        with closing(catalog.connect(self.home)) as db:
            self.assertFalse(failures.Failures(db, "OTHER").paths)

    def test_empty_files_do_not_stand_for_each_other(self):
        with closing(catalog.connect(self.home)) as db:
            known = failures.Failures(db, "SHOOT")
            known.add("a.mp4", "[1, 2, 0, 4, 5, 1]")
            known.add("b.mp4", "damaged")
            self.assertFalse(known.holds("c.mp4", "[1, 2, 0, 4, 5, 1]"))
            known.clear("c.mp4", "[1, 2, 0, 4, 5, 1]")
            self.assertEqual(failures.Failures(db, "SHOOT").paths, {"a.mp4", "b.mp4"})
            known.clear("a.mp4", "[1, 2, 0, 4, 5, 1]")
            self.assertEqual(failures.Failures(db, "SHOOT").paths, {"b.mp4"})

    def test_new_name_after_a_new_device_number(self):
        with closing(catalog.connect(self.home)) as db:
            known = failures.Failures(db, "SHOOT")
            known.add("a.mp4", "[1, 2, 3, 4, 5, 1]")
            self.assertTrue(known.holds("b.mp4", "[9, 2, 3, 4, 6, 2]"))
            for other in ("[1, 9, 3, 4, 5, 1]", "[1, 2, 9, 4, 5, 1]", "[1, 2, 3, 9, 5, 1]"):
                self.assertFalse(known.holds("b.mp4", other))

    def test_new_mount_path_and_device_number(self):
        self.read(code=1)
        self.tag("c.mp4")
        self.later(self.clip)
        moved = self.base / "MOUNTED"
        self.root.rename(moved)
        self.root = moved
        # The first scan of the new place stops before its list replaces the earlier one.
        self.assertFalse(self.scan("--confirm-root", "--max-seconds", "0", code=1)["complete"])
        self.assertEqual(self.protected("--confirm-root"), {"a.mp4", "b.mp4"})
        self.other_number()
        self.assertEqual(self.protected("--confirm-root"), {"a.mp4", "b.mp4"})
        self.broken.clear()
        self.assertEqual(self.unreadable(self.read()), set())

    def stop(self, path):
        """Return a probe that works until it reaches this clip. Then the drive is gone."""
        number = path.stat().st_ino

        def probe(file, *args, **kwargs):
            if os.fstat(file.fileno()).st_ino == number:
                raise OSError(errno.EIO, "drive unavailable")
            return self.probe(file, *args, **kwargs)

        return probe

    def test_interrupted_scan_keeps_what_it_found(self):
        """The clip was readable before, or the drive has a new place, so its new row is lost."""
        self.broken.clear()
        self.read()
        for new_place in (False, True):
            with self.subTest(new_place=new_place):
                if new_place:
                    moved = self.base / "MOUNTED"
                    self.root.rename(moved)
                    self.root, self.clip = moved, moved / "0.mp4"
                content = self.clip.name.encode()
                self.clip.write_bytes(content)
                self.broken = {content}
                args = ["--confirm-root"] * new_place
                self.later(self.root / "c.mp4")
                report = self.read(*args, code=1, probe=self.stop(self.root / "c.mp4"))
                self.assertFalse(report["complete"])
                # An error of the drive says nothing about c.mp4, also after a change.
                self.later(self.root / "c.mp4")
                self.assertEqual(self.protected(*args), {self.clip.name})
                self.broken.clear()
                self.assertEqual(self.unreadable(self.read()), set())

    def test_interrupted_scan_that_read_the_clip(self):
        self.read(code=1)
        self.later(self.clip)
        self.broken.clear()
        self.later(self.root / "c.mp4")
        self.read(code=1, probe=self.stop(self.root / "c.mp4"))
        # The list still has the earlier failure, so this is a doubt.
        self.assertIn("a.mp4", self.protected())
        self.assertEqual(self.unreadable(self.read("--force")), set())
        self.later(self.clip)
        self.assertEqual(self.protected(), set())

    def test_clip_that_changes_while_it_is_read(self):
        self.broken.clear()
        self.read()
        self.later(self.clip)

        def grow(file, *args, **kwargs):
            if os.fstat(file.fileno()).st_ino == self.clip.stat().st_ino:
                with self.clip.open("ab") as clip:
                    clip.write(b"more")
            return META

        report = self.read(code=1, probe=grow)
        self.assertFalse(report["complete"])
        self.assertEqual(self.protected(), {"a.mp4"})
        self.refused()
        self.assertEqual(self.unreadable(self.read()), set())
        self.later(self.clip)
        self.assertEqual(self.protected(), set())

    def during(self, change, fails):
        """Scan while something changes a.mp4 during its probe."""
        number = self.clip.stat().st_ino

        def probe(file, *args, **kwargs):
            if os.fstat(file.fileno()).st_ino == number:
                change()
                if fails:
                    raise media.UnsupportedMedia(UNREADABLE)
            return META

        report = self.read("--force", code=1, probe=probe)
        self.assertFalse(report["complete"])
        self.assertIn("File changed during read", json.dumps(report["errors"]))

    def test_details_that_change_during_the_probe(self):
        self.broken.clear()
        link = self.base / "link.mp4"

        def hard_link():
            os.link(self.clip, link)

        for change in (lambda: self.clip.chmod(self.clip.stat().st_mode ^ 0o040), hard_link):
            for fails in (True, False):
                with self.subTest(change=change, fails=fails):
                    self.during(change, fails)
                    link.unlink(missing_ok=True)
                    # Only the details changed, so a finished probe read the same content.
                    self.assertEqual(self.protected(), {"a.mp4"} if fails else set())
                    if fails:
                        self.refused()
                    self.assertEqual(self.unreadable(self.read()), set())

    def test_another_file_takes_the_path_during_a_failed_probe(self):
        self.broken.clear()

        def swap():
            self.clip.rename(self.root / "d.mp4")
            self.clip.write_bytes(b"another recording")

        self.during(swap, True)
        # The failed file is d.mp4 now, and nobody has checked the new one.
        self.assertEqual(self.protected(), {"a.mp4", "d.mp4"})
        self.assertEqual(self.unreadable(self.read("--exclude", "d.mp4")), set())
        self.assertEqual(self.protected(), {"d.mp4"})

    def test_changed_clip_that_the_next_scan_reads(self):
        with closing(catalog.connect(self.home)) as db:
            known = failures.Failures(db, "SHOOT")
            known.add("a.mp4", "[1, 2, 3, 4, 5, 1]", replaced=True)
            known.clear("a.mp4", "[1, 2, 9, 9, 9, 1]")
            self.assertFalse(failures.Failures(db, "SHOOT").holds("a.mp4", "[1, 2, 8, 8, 8, 1]"))
            # A read of the earlier file says nothing about the one that took its place.
            known.add("a.mp4", "[1, 2, 3, 4, 5, 1]", replaced=True)
            known.add("b.mp4", "[1, 2, 3, 4, 5, 1]")
            known.clear("b.mp4", "[1, 2, 3, 4, 5, 1]")
            self.assertTrue(failures.Failures(db, "SHOOT").holds("a.mp4", "[1, 2, 8, 8, 8, 1]"))

    def test_killed_process_keeps_each_failure(self):
        """Another connection sees only what a killed process leaves behind."""
        self.scan()
        seen = []

        def probe(file, *args, **kwargs):
            with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db:
                kept = db.execute("SELECT path FROM failures WHERE kind='path' ORDER BY path")
                listed = db.execute("SELECT path FROM clips WHERE failure NOT NULL ORDER BY path")
                seen.append(([path for (path,) in kept], [path for (path,) in listed]))
            return self.probe(file, *args, **kwargs)

        self.read(code=1, probe=probe)
        self.assertEqual(seen, [(names, names) for names in ([], ["a.mp4"], ["a.mp4", "b.mp4"])])

    def test_message_names_what_keeps_a_scan_from_reading_the_clip(self):
        lock = self.root / "a.lock"
        self.copy.unlink()
        self.read(code=1)
        self.clip.chmod(0o600)
        lock.touch()
        self.broken.clear()
        # The light scan cannot read it, so no text may promise that.
        for report in (self.scan(), self.read()):
            self.assertIn(failures.REASON, report["protected"]["a.mp4"])
            self.assertEqual(report["recording_issues"], {"a.mp4": failures.IN_USE})
        args = "decide", self.item("a.mp4")["id"], "--reject"
        error = self.report(*args, code=2)["errors"][0]["error"]
        self.assertIn("no scan reads it while a .lock, .tmp or .part file is beside it", error)
        lock.unlink()
        self.assertEqual(self.scan()["recording_issues"], {"a.mp4": failures.NOT_CHECKED})
        with patch.object(media, "tool", return_value=""):
            report = self.scan("--profile", "light", code=1)
        self.assertEqual(report["recording_issues"], {"a.mp4": failures.NO_TOOL})
        self.assertEqual(self.scan()["recording_issues"], {"a.mp4": failures.NOT_CHECKED})
        self.assertIn("This needs ffprobe.", failures.advice(FAILED))
        self.assertEqual(self.read()["protected"], {})

    def test_other_folder_for_a_moment(self):
        """The same file is back, so there is no sign that the clip has a problem."""
        self.broken.clear()
        opened = media.open_checked

        def replaced(root, path, stamp):
            if path == "a.mp4":
                raise OSError("File changed since inventory")
            return opened(root, path, stamp)

        with patch.object(media, "open_checked", replaced):
            self.assertFalse(self.read(code=1)["complete"])
        self.assertEqual(self.protected(), set())

    def test_failure_counts_more_than_a_change_during_the_read(self):
        stamp = "[1, 2, 3, 4, 5, 1]"
        for order in ((True, False), (False, True)):
            with self.subTest(order=order), closing(catalog.connect(self.home)) as db:
                known = failures.Failures(db, "SHOOT")
                for replaced in order:
                    known.add("a.mp4", stamp, replaced=replaced)
                self.assertTrue(failures.Failures(db, "SHOOT").holds("a.mp4", stamp))
                known.clear("a.mp4", stamp)

    def test_preview_file_that_disappears(self):
        preview = self.root / "a.lrf"
        preview.write_bytes(b"preview")
        self.read(code=1)
        preview.unlink()
        self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
        preview.write_bytes(b"another preview")
        self.clip.chmod(0o600)
        self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})

    def test_damaged_entry_of_a_changed_clip(self):
        self.read(code=1)
        self.clip.chmod(0o600)
        ready = (self.home / "catalog.sqlite").read_bytes()
        for column in ("stamp", "protections", "metadata"):
            for value in DAMAGED[column]:
                with self.subTest(column=column, value=repr(value)[:60]):
                    (self.home / "catalog.sqlite").write_bytes(ready)
                    # An earlier pyvidsort has no other record.
                    self.sql("DELETE FROM failures", name="catalog.sqlite")
                    sql = f"UPDATE clips SET {column}=? WHERE path='a.mp4'"
                    self.sql(sql, value, name="catalog.sqlite")
                    self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})

    def test_result_and_failure_of_one_file(self):
        """Damage can leave both. A plain scan takes the failure, and a light scan reads again."""
        self.read(code=1)
        sql = "UPDATE clips SET metadata=? WHERE path='a.mp4'"
        self.sql(sql, json.dumps(META), name="catalog.sqlite")
        self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
        self.probed.clear()
        self.assertEqual(self.unreadable(self.read(code=1)), {"a.mp4", "b.mp4"})
        self.assertEqual(self.probed, [self.clip.stat().st_ino])

    def test_damaged_size_does_not_hide_a_failed_probe(self):
        self.read(code=1)
        sql = "UPDATE clips SET size=0, protections='[]', metadata=? WHERE path='a.mp4'"
        self.sql(sql, json.dumps(META), name="catalog.sqlite")
        self.probed.clear()
        report = self.read(code=1)
        self.assertEqual(self.unreadable(report), {"a.mp4", "b.mp4"})
        self.assertEqual(report["recording_issues"]["a.mp4"], UNREADABLE)
        self.assertEqual(self.probed, [self.clip.stat().st_ino])
        self.refused()
        self.broken.clear()
        self.assertEqual(self.unreadable(self.read("--force")), set())
        self.decide("a.mp4", "--reject")

    def test_damaged_result_without_a_video_stream_is_no_proof(self):
        self.read(code=1)
        ready = (self.home / "catalog.sqlite").read_bytes()
        broken = self.broken
        audio = {"streams": [{"codec_type": "audio"}]}
        for saved in ({}, {"duration": "1"}, {"streams": []}, audio):
            with self.subTest(saved=saved):
                self.broken = broken
                (self.home / "catalog.sqlite").write_bytes(ready)
                sql = (
                    "UPDATE clips SET metadata=?, failure=NULL, protections='[]' WHERE path='a.mp4'"
                )
                self.sql(sql, json.dumps(saved), name="catalog.sqlite")
                self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
                self.refused()
                # The scan that the message names must read the clip, not take the damaged result.
                self.probed.clear()
                self.assertEqual(self.unreadable(self.read(code=1)), {"a.mp4", "b.mp4"})
                self.assertIn(self.clip.stat().st_ino, self.probed)
                self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
                self.sql(sql, json.dumps(saved), name="catalog.sqlite")
                self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
                self.broken = set()
                self.read("--force")
                self.assertEqual(self.protected(), set())

    def test_light_scan_reads_a_clip_with_a_damaged_result_again(self):
        self.read(code=1)
        ready = (self.home / "catalog.sqlite").read_bytes()
        broken = self.broken
        audio = {"streams": [{"codec_type": "audio"}]}
        for saved in ({}, {"duration": "1"}, {"streams": []}, audio):
            with self.subTest(saved=saved):
                self.broken = broken
                (self.home / "catalog.sqlite").write_bytes(ready)
                sql = (
                    "UPDATE clips SET metadata=?, failure=NULL, protections='[]' "
                    "WHERE path IN ('a.mp4', 'b.mp4')"
                )
                self.sql(sql, json.dumps(saved), name="catalog.sqlite")
                self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
                self.broken = set()
                self.probed.clear()
                self.assertEqual(self.unreadable(self.read()), set())
                inodes = {self.clip.stat().st_ino, self.copy.stat().st_ino}
                self.assertEqual(set(self.probed), inodes)
                self.assertEqual(self.protected(), set())

    def test_catalog_of_an_earlier_version(self):
        self.read(code=1)
        self.clip.chmod(0o600)
        ready = (self.home / "catalog.sqlite").read_bytes()
        for sql in (
            "SELECT 1",
            # The first versions could drop the reason, but not the error.
            "UPDATE clips SET protections='[]'",
            "UPDATE clips SET protections='[]',probe_key=NULL",
            "UPDATE clips SET protections='[]',failure=NULL WHERE failure IS NOT NULL",
        ):
            with self.subTest(sql=sql):
                (self.home / "catalog.sqlite").write_bytes(ready)
                self.sql("DROP TABLE failures", name="catalog.sqlite")
                self.sql(sql, name="catalog.sqlite")
                self.assertEqual(self.protected(), {"a.mp4", "b.mp4"})
                self.broken.clear()
                self.assertEqual(self.unreadable(self.read("--force")), set())
                self.broken = {self.clip.read_bytes()}

    def test_first_catalog_schema(self):
        self.home.mkdir()
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db:
            db.executescript(catalog.SCHEMA)
            place = self.root.stat()
            row = "SHOOT", str(self.root), place.st_dev, str(place.st_ino)
            db.execute("INSERT INTO roots VALUES(?,?,?,?,1,1)", row)
            for name, reasons in (("a.mp4", FAILED), ("b.mp4", []), ("c.mp4", [])):
                info = (self.root / name).stat()
                values = name, info.st_size, catalog.stamp(info), json.dumps(reasons)
                sql = "INSERT INTO clips VALUES('SHOOT',?,1,?,?,?,'[]','1:light',NULL)"
                db.execute(sql, values)
            db.commit()
        self.clip.chmod(0o600)
        self.assertEqual(self.protected(), {"a.mp4"})

    def test_result_of_an_earlier_version_ends_the_protection(self):
        """An earlier pyvidsort can read the clip without a change in the new table."""
        self.read(code=1)
        ready = self.sql("SELECT * FROM failures", name="catalog.sqlite")
        self.broken.clear()
        self.read("--force")
        for row in ready:
            self.sql("INSERT INTO failures VALUES(?,?,?,?)", *row, name="catalog.sqlite")
        self.assertEqual(self.protected(), set())
        self.assertEqual(self.sql("SELECT * FROM failures", name="catalog.sqlite"), [])


if __name__ == "__main__":
    unittest.main()
