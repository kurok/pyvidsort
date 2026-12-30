"""A person can retire a volume whose drive is gone. No protection ends by that without a word."""

import errno
import fcntl
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, flush, library, mounts, quarantine, retire_volume
from pyvidsort.cli import main
from pyvidsort.library_web import Library
from pyvidsort.review import CleanupGuards, Session, Stale
from tests import test_second_mount, test_silent_volumes
from tests.test_inventory import snapshot
from tests.test_other_volumes import SHARE
from tests.test_plan_refusals import Commands


class RetireVolumeTests(Commands, unittest.TestCase):
    """OLD was scanned at old/card. The folder is at new/card now, and NEW is its name there."""

    volume = "NEW"
    mark = test_second_mount.SecondMountTests.mark

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "work"
        self.old, self.root = self.base / "old" / "card", self.base / "new" / "card"
        (self.old / "x").mkdir(parents=True)
        self.root.parent.mkdir()
        for name in ("a.mp4", "b.mp4"):
            for place in (self.old, self.old / "x"):
                (place / name).write_bytes(f"recording {name}".encode())
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        self.register("OLD", self.old)

    def register(self, volume, folder, *options):
        self.terminal("scan", folder, "-r", "--volume", volume, *options)

    def move(self, *, scan=True):
        """The drive comes back at another path and gets a second name."""
        self.old.rename(self.root)
        if scan:
            self.register("NEW", self.root)

    def uid(self, volume, path):
        items = self.report("find", "--volume", volume, "--include-offline")["items"]
        return next(item["id"] for item in items if item["path"] == path)

    def choose(self, volume, path, *choice):
        uid = self.uid(volume, path)
        self.terminal("decide", uid, *choice)
        return uid

    def dump(self, *names):
        found = []
        for name in names or ("catalog.sqlite", "review.sqlite", "cleanup.sqlite"):
            if (self.home / name).exists():
                with closing(sqlite3.connect(self.home / name)) as db:
                    found += db.iterdump()
        return found

    def retire(self, volume="OLD", *args, answer=None, code=0):
        """Type the phrase that the prompt names, or another answer."""
        out = io.StringIO()

        def typed(text):
            if callable(answer):
                answer()
            elif answer is not None:
                return answer
            return re.search("type (.+) > $", text)[1]

        with (
            redirect_stdout(out),
            redirect_stderr(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch("builtins.input", side_effect=typed),
        ):
            words = ["catalog", "retire", f"--volume={volume}", *(args or ["--apply"])]
            result = main([*words, "--work-dir", str(self.home)])
        self.assertEqual(result, code, out.getvalue())
        return out.getvalue()

    def preview(self, volume="OLD", code=0):
        return self.report("catalog", "retire", "--volume", volume, code=code)

    def names(self):
        return [row[0] for row in self.db.execute("SELECT name FROM roots ORDER BY name")]

    def untouched(self, reason, volume="OLD", code=1):
        """The preview and --apply both refuse, and nothing changes."""
        self.retire(volume, "--preview", code=code)  # It can create empty tables.
        before = self.dump(), snapshot(self.base / "new")
        self.assertIn(reason, self.retire(volume, "--preview", code=code))
        self.assertIn(reason, self.retire(volume, code=code))
        self.assertEqual((self.dump(), snapshot(self.base / "new")), before)

    def refusals(self):
        return {item["cause"]: item for item in self.preview(code=1)["blocked"]}

    def error(self):
        """Ask for a plan that must be refused."""
        (error,) = self.plan(code=2)["errors"]
        return error

    # The way of the issue

    def test_retired_volume_no_longer_blocks_cleanup(self):
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        refused = self.error()["error"]
        self.assertIn("ambiguous volume roots. Volume 'OLD'", refused)
        self.assertIn("  pyvidsort catalog retire --volume OLD --preview", refused)
        files = snapshot(self.root)
        shown = self.retire("OLD", "--preview")
        self.assertIn("catalog retire --volume OLD --apply", shown)
        self.assertEqual(self.names(), ["NEW", "OLD"])
        self.assertIn("Retired.", self.retire())
        self.assertEqual(self.names(), ["NEW"])
        self.assertEqual(snapshot(self.root), files)
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])
        self.terminal("quarantine", "--plan", self.file, "--apply")
        self.assertFalse((self.root / "x/a.mp4").exists())

    def test_no_media_file_is_opened(self):
        self.move()
        self.choose("NEW", "a.mp4", "--keep")
        opened, real = [], os.open

        def record(path, *args, **options):
            opened.append(os.fspath(path))
            return real(path, *args, **options)

        with patch("os.open", record), patch("pyvidsort.media.open_checked", side_effect=OSError):
            self.retire()
        self.assertEqual([p for p in opened if str(p).endswith((".mp4", "original.mp4"))], [])

    def test_preview_counts(self):
        self.choose("OLD", "a.mp4", "--keep")
        self.choose("OLD", "x/a.mp4", "--protect")
        self.choose("OLD", "b.mp4", "--later")
        self.terminal("tag", "add", self.uid("OLD", "b.mp4"), "--favorite", "--project-hold")
        (self.old / "x" / "only.mp4").write_bytes(b"the only clip of this size")
        self.register("OLD", self.old)
        self.move()
        (self.root / "x" / "only.mp4").unlink()
        self.scan()
        data = self.preview()
        expected = {
            "volume": "OLD",
            "folder": str(self.old),
            "folder_state": "missing",
            "clips": 5,
            "protected_clips": 3,
            "keep": 1,
            "protect": 1,
            "later": 1,
            "favorite": 1,
            "project_hold": 1,
            "saved_ranges": 0,
            "labeled": 3,
            "possible_last_copy": 1,
            "same_folder_as": "NEW",
            "blocked": [],
        }
        self.assertEqual({key: data[key] for key in expected}, expected)
        self.assertRegex(data["last_scan_utc"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertEqual({i["path"] for i in data["still_protects"]}, {"a.mp4", "x/a.mp4", "b.mp4"})
        self.assertIn("offline search", " ".join(data["stops_working"]))
        text = self.retire("OLD", "--preview")
        for part in (
            f"{str(self.old)!r}, not there now",
            data["last_scan_utc"],
            "Clips: 5,",
            "Protected from cleanup: 3",
            "Keep 1 · Protect 1 · Later 1 · favorite 1 · project hold 1",
            "Possibly the last known copy: 1.",
            "offline search",
        ):
            self.assertIn(part, text)

    def test_preview_names_protections_that_end(self):
        (self.old / "x/a.keep").touch()
        self.register("OLD", self.old)
        self.move()
        self.assertEqual(self.preview()["protected_by_scan"], 1)
        shown = self.retire("OLD", "--preview")
        self.assertIn("camera card folder, end with the list. Clips with them: 1.", shown)

    def test_volume_of_an_earlier_version_has_no_scan_time(self):
        with self.db:
            self.db.execute("DROP TABLE last_scans")
        self.move(scan=False)
        self.assertIsNone(self.preview()["last_scan_utc"])
        self.assertIn("Last complete scan: time unknown", self.retire("OLD", "--preview"))
        self.retire()

    def test_marks_are_counted(self):
        self.mark("delete", "x/a.mp4", "a.mp4", volume="OLD")
        self.mark("keep", "b.mp4", volume="OLD")
        self.move(scan=False)
        data = self.preview()
        self.assertEqual((data["keep_marks"], data["reference_marks"]), (1, 1))
        self.assertEqual(data["protected_clips"], 2)

    # Protections of other volumes

    def test_every_hold_still_protects_the_same_file(self):
        def tag(*options):
            return lambda uid: self.terminal("tag", "add", uid, *options)

        def decide(choice):
            return lambda uid: self.terminal("decide", uid, choice)

        for name, protect in {
            "protect": decide("--protect"),
            "keep": decide("--keep"),
            "later": decide("--later"),
            "favorite": tag("--favorite"),
            "project": tag("--project-hold"),
        }.items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                uid = self.uid("OLD", "x/a.mp4")
                protect(uid)
                self.move()
                self.choose("NEW", "x/a.mp4", "--reject")
                self.retire()
                error = self.error()
                self.assertEqual((error["cause"], error["volume"]), ("retired_volume", "OLD"))
                self.assertIn("on 'x/a.mp4' there still protects this file", error["error"])
                command = f"pyvidsort tag release {uid} --earlier"
                self.assertIn(command, error["error"])
                # The text names the way to end it. This works without the drive.
                shown = self.terminal(*command.split()[1:])
                self.assertIn("This hold protects 'x/a.mp4' of volume 'NEW'.", shown)
                self.terminal(*command.split()[1:], "--apply")
                self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    def test_saved_range_still_protects_the_same_file(self):
        self.save_labels("x/a.mp4", range_hold=True)
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")

    def test_hold_counts_under_another_name_and_folder(self):
        """Only the number, the size and the time of the file show that it is the same one."""
        self.choose("OLD", "x/a.mp4", "--protect")
        self.old.rename(self.root)
        (self.root / "y").mkdir()
        (self.root / "x/a.mp4").rename(self.root / "y/renamed.mp4")
        self.scan()
        self.choose("NEW", "y/renamed.mp4", "--reject")
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")

    def test_keep_mark_and_reference_still_protect(self):
        for choice, path, reference in (
            ("keep", "x/a.mp4", None),
            ("delete", "a.mp4", "x/a.mp4"),
        ):
            with self.subTest(choice):
                self.doCleanups()
                self.setUp()
                self.mark(choice, path, reference, volume="OLD")
                self.move()
                self.choose("NEW", "x/a.mp4", "--reject")
                self.retire()
                error = self.error()
                self.assertEqual(error["cause"], "retired_volume")
                self.assertIn("a saved Keep or reference mark", error["error"])
                command = re.search("pyvidsort (tag release mark-[0-9a-f]+)", error["error"])[1]
                shown = self.report(*command.split())["mark"]
                self.assertEqual(
                    shown["protects_elsewhere"], [{"volume": "NEW", "path": "x/a.mp4"}]
                )
                self.terminal(*command.split(), "--apply")
                self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    def test_hold_of_the_clip_protects_its_lrf(self):
        (self.old / "x/a.LRF").write_bytes(b"preview")
        self.register("OLD", self.old)
        self.choose("OLD", "x/a.mp4", "--protect")
        self.move()
        self.retire()
        guards = CleanupGuards(Session.recovery(self.db, self.home, "NEW"))
        state = json.loads(catalog.stamp((self.root / "x/a.LRF").stat()))
        with self.assertRaisesRegex(Stale, "was retired"):
            guards.check("x/a.LRF", state, [])

    def test_hold_of_a_clip_that_left_the_list_counts(self):
        """The person moved the held clip to another folder, and then the old drive broke."""
        self.choose("OLD", "x/a.mp4", "--protect")
        (self.root / "x").mkdir(parents=True)
        (self.old / "x/a.mp4").rename(self.root / "x/a.mp4")
        (self.root / "a.mp4").write_bytes(b"recording a.mp4")
        self.register("OLD", self.old)
        self.scan()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.old.rename(self.base / "gone")
        self.assertEqual(self.preview()["earlier_holds"], 1)
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")

    def test_hold_without_a_saved_state_counts_by_its_id(self):
        """An earlier version saved only the clip ID, and the last scan did not list the clip."""
        uid = self.choose("OLD", "x/a.mp4", "--protect")
        self.old.rename(self.root)
        self.root = self.root / "x"
        (self.root / "copy.mp4").write_bytes((self.root / "a.mp4").read_bytes())
        self.scan()
        self.choose("NEW", "a.mp4", "--reject")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM versions WHERE id=?", (uid,))
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='OLD' AND path='x/a.mp4'")
        self.assertIsNone(self.preview()["same_folder_as"])
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")

    def save_labels(self, path, **labels):
        """Save labels for a clip of OLD, as if its drive was still connected."""
        uid = self.uid("OLD", path)
        with library.connect(self.home) as db, db:
            data = {**library.EMPTY, **labels}
            library.write(db, uid, "OLD", path, 1, library.EMPTY, data, "b" * 24, "decision")

    def test_quarantined_clip_of_another_volume_keeps_its_protection(self):
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        with patch.object(CleanupGuards, "check"):
            runs = self.quarantine()
        self.save_labels("x/a.mp4", choice="keep")
        self.assertIn(
            {"volume": "NEW", "path": "x/a.mp4", "id": None}, self.preview()["still_protects"]
        )
        self.retire()
        shown = self.terminal("purge", "--volume", "NEW", runs["x/a.mp4"], "--preview", code=1)
        self.assertIn("Volume 'OLD' was retired", shown)
        self.assertIn("Restore it first.", shown)
        self.terminal("restore", "--volume", "NEW", runs["x/a.mp4"], "--apply")
        self.assertTrue((self.root / "x/a.mp4").exists())

    def test_mark_names_the_quarantined_clip_without_a_look_at_the_folder(self):
        self.mark("keep", "x/a.mp4", volume="OLD")
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        with patch.object(CleanupGuards, "check"):
            runs = self.quarantine()
        self.retire()
        (mark,) = self.report("history", "--marks")["marks"]
        looked = AssertionError("a look at the folder of a retired volume")
        with patch.object(CleanupGuards, "overlaps", side_effect=looked):
            shown = self.report("tag", "release", mark["id"])["mark"]
        self.assertEqual(shown["quarantine"], [runs["x/a.mp4"]])

    def test_edited_clip_must_be_protected_first(self):
        """NEW starts one folder deeper, so only the other clips show that it is the same folder."""
        self.choose("OLD", "x/a.mp4", "--protect")
        self.old.rename(self.root)
        (self.root / "x/a.mp4").write_bytes(b"edited in place")
        self.root = self.root / "x"
        self.scan()
        item = self.refusals()["protection"]
        self.assertIn("'x/a.mp4'", item["reason"])
        self.assertIn("'a.mp4' of volume 'NEW'", item["reason"])
        self.untouched("The files differ, so this would end.")
        for online, advice in ((None, "That volume did not answer."), (False, "Connect the drive")):
            with patch.object(mounts.Drives, "connected", return_value={"NEW": online}):
                self.assertTrue(self.refusals()["protection"]["next"].startswith(advice))
        command = re.search("pyvidsort (decide .+ --protect.*)", item["next"])[1]
        self.terminal(*command.split(), printed=True)
        self.assertEqual(self.preview()["blocked"], [])
        self.retire()
        self.assertEqual(self.names(), ["NEW"])

    def test_second_name_also_counts_by_path(self):
        """Both names are the same top folder. An edited clip stays protected at its path."""
        self.choose("OLD", "x/a.mp4", "--protect")
        self.old.rename(self.root)
        for path in ("a.mp4", "x/a.mp4"):
            (self.root / path).write_bytes(b"edited in place")
        self.scan()
        self.choose("NEW", "x/a.mp4", "--reject")
        data = self.preview()
        self.assertEqual(data["same_folder_as"], "NEW")
        self.assertIn("x/a.mp4", [item["path"] for item in data["still_protects"]])
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")

    def test_equal_card_is_only_named(self):
        """Another card can get the same numbers and names. Nothing shows a shared recording."""
        self.choose("OLD", "x/a.mp4", "--protect")
        _, inode = catalog.identity(self.old)
        (self.root / "x").mkdir(parents=True)
        for name in ("a.mp4", "x/a.mp4"):
            (self.root / name).write_bytes(b"another recording")
        self.scan()
        with self.db:
            self.db.execute("UPDATE roots SET inode=? WHERE name='NEW'", (str(inode),))
        self.old.rename(self.base / "gone")
        data = self.preview()
        self.assertEqual((data["blocked"], data["same_folder_as"]), ([], None))
        # The folder numbers fit too, so nobody can tell. In doubt the hold counts.
        self.assertEqual([item["path"] for item in data["still_protects"]], ["x/a.mp4"])
        with self.db:
            self.db.execute("UPDATE roots SET inode='7' WHERE name='NEW'")
        self.assertEqual(self.preview()["still_protects"], [])

    def test_renamed_and_edited_clip_is_named(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        self.old.rename(self.root)
        (self.root / "x/a.mp4").rename(self.root / "x/new.mp4")
        (self.root / "x/new.mp4").write_bytes(b"edited after a new name")
        self.scan()
        item = self.refusals()["protection"]
        self.assertIn("'x/a.mp4'", item["reason"])
        self.assertIn("'x/new.mp4' of volume 'NEW'", item["reason"])
        self.terminal("decide", self.uid("NEW", "x/new.mp4"), "--protect")
        self.retire()

    # More than one retirement

    def third_name(self, *path):
        """The first review: a later name of a folder loses what an earlier one held by path."""
        self.choose("OLD", "x/a.mp4", "--protect")
        self.root = self.old
        self.scan()
        self.retire()
        for name in ("a.mp4", "x/a.mp4"):
            (self.root / name).write_bytes(b"the same edit of both copies")
        self.scan()

    def quarantined_paths(self):
        plan = self.plan()
        self.terminal("quarantine", "--plan", self.file, "--apply")
        return [row["path"] for row in plan["recordings"]]

    def test_third_name_of_the_folder_keeps_the_protection(self):
        self.third_name()
        for name in ("THIRD", "FOURTH"):
            last, self.volume = self.volume, name
            self.scan()
            text = self.retire(last, "--preview")
            self.assertIn("this stays: 'x/a.mp4' (by 'OLD')", text)
            self.retire(last)
            uid = self.choose(name, "x/a.mp4", "--reject")
            error = self.error()
            self.assertEqual((error["cause"], error["volume"]), ("retired_volume", "OLD"))
            self.terminal("decide", uid, "--undecided")
            for path in ("a.mp4", "x/a.mp4"):
                (self.root / path).write_bytes(f"edit for {name}".encode())
            self.scan()
        self.choose("FOURTH", "a.mp4", "--reject")
        self.assertEqual(self.quarantined_paths(), ["a.mp4"])
        self.assertTrue((self.root / "x/a.mp4").exists())

    def replace(self, path, text):
        """Put another file at this path. The old one stays, so its number is not used again."""
        self.serial = getattr(self, "serial", 0) + 1
        path.rename(self.base / f"old {self.serial}")
        path.write_bytes(text.encode())

    def forget_numbers(self):
        """The drive had other device and folder numbers before."""
        with self.db:
            self.db.execute("UPDATE retired_volumes SET device=7,inode='7'")

    def assert_blocked(self, path):
        """No other clip is a copy of it, so ask the check itself."""
        guards = CleanupGuards(Session.recovery(self.db, self.home, self.volume))
        state = json.loads(catalog.stamp((self.root / path).stat()))
        with self.assertRaisesRegex(Stale, "Volume 'OLD' was retired"):
            guards.check(path, state, [])

    def test_present_state_is_handed_on(self):
        """Only the list of NEW has the present state, and it goes. Then the clip gets a new name."""
        self.third_name()
        self.replace(self.old / "x/a.mp4", "saved by an editor")
        self.scan()
        away = self.base / "away"
        self.old.rename(away)
        (item,) = self.preview("NEW")["protected_by_retired"]
        self.assertEqual((item["volume"], item["path"]), ("OLD", "x/a.mp4"))
        self.retire("NEW")
        self.forget_numbers()
        away.rename(self.old)
        (self.root / "x/a.mp4").rename(self.root / "z.mp4")
        self.volume = "THIRD"
        self.scan()
        self.assert_blocked("z.mp4")

    def test_link_between_folders_is_handed_on(self):
        """Only the list of NEW shows that a later folder is the one of OLD."""
        self.third_name()
        for path in sorted(self.old.rglob("*.mp4")):
            self.replace(path, f"another {path.relative_to(self.old)}")
        self.scan()
        away = self.base / "away"
        self.old.rename(away)
        self.retire("NEW")
        away.rename(self.old)
        self.forget_numbers()
        self.replace(self.old / "x/a.mp4", "one more edit")
        self.volume = "THIRD"
        self.scan()
        self.assert_blocked("x/a.mp4")

    def test_unknown_folder_above_counts_as_the_same(self):
        """NEW is a folder inside OLD, but no clip and no drive shows it at the second end."""
        self.choose("OLD", "x/a.mp4", "--protect")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        away.rename(self.old)
        for path in sorted((self.old / "x").glob("*.mp4")):
            self.replace(path, f"another {path.name}")
        self.register("NEW", self.old / "x")
        self.old.rename(away)
        items = self.preview("NEW")["protected_by_retired"]
        self.assertEqual([(i["path"], i["held"]) for i in items], [("a.mp4", ["x/a.mp4"])])

    def test_hold_from_an_earlier_folder_of_the_volume_counts(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        later = self.base / "later"
        later.mkdir()
        (later / "other.mp4").write_bytes(b"on another drive")
        self.register("OLD", later, "--confirm-root")
        later.rename(self.base / "away")
        self.retire()
        for path in sorted(self.old.rglob("*.mp4")):
            self.replace(path, f"another {path.relative_to(self.old)}")
        self.root, self.volume = self.old, "NEW"
        self.scan()
        self.assert_blocked("x/a.mp4")

    def test_folder_of_the_volume_counts_for_a_hold_without_a_folder(self):
        """An earlier version did not save the folder of a hold, and the last scan missed the clip."""
        uid = self.choose("OLD", "x/a.mp4", "--protect")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM versions WHERE id=?", (uid,))
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='OLD' AND path='x/a.mp4'")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        away.rename(self.old)
        for path in sorted(self.old.rglob("*.mp4")):
            self.replace(path, f"another {path.relative_to(self.old)}")
        self.root, self.volume = self.old, "NEW"
        self.scan()
        self.assert_blocked("x/a.mp4")

    def test_equal_file_number_counts_only_below_the_old_folder(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        away.rename(self.old)
        for path in sorted(self.old.rglob("*.mp4")):
            if path != self.old / "x/a.mp4":
                self.replace(path, f"another {path.relative_to(self.old)}")
        (self.old / "x/a.mp4").rename(self.old / "z.mp4")
        (self.old / "z.mp4").write_bytes(b"edited after a new name")
        self.root, self.volume = self.old, "NEW"
        self.scan()
        self.assert_blocked("z.mp4")
        # Outside of it, the number alone shows nothing. The drive can use it again.
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='NEW'")
            self.db.execute("DELETE FROM roots WHERE name='NEW'")
        other = self.base / "other"
        other.mkdir()
        (self.old / "z.mp4").rename(other / "z.mp4")
        self.root, self.volume = other, "OTHER"
        self.scan()
        guards = CleanupGuards(Session.recovery(self.db, self.home, "OTHER"))
        guards.check("z.mp4", json.loads(catalog.stamp((other / "z.mp4").stat())), [])

    def test_old_name_on_another_folder_keeps_the_protection(self):
        """The second review: the hold has the old path, so the volume did not find it."""
        self.choose("OLD", "x/a.mp4", "--protect")
        away = self.base / "away"
        for folder in ("x", ".", ".."):
            with self.subTest(folder):
                self.old.rename(away)
                self.retire()
                away.rename(self.old)
                self.root = (self.old / folder).resolve()
                refused = self.terminal(
                    "scan", self.root, "-r", "--volume", "OLD", code=2 * (folder != ".")
                )
                if folder != ".":
                    self.assertIn("--confirm-root", refused)
                    shown = self.terminal("scan", self.root, "-r", "--volume=OLD", "--confirm-root")
                    self.assertIn("still protect the same files", shown)
                path = (self.old / "x/a.mp4").relative_to(self.root).as_posix()
                guards = CleanupGuards(Session.recovery(self.db, self.home, "OLD"))
                state = json.loads(catalog.stamp((self.old / "x/a.mp4").stat()))
                if folder != ".":
                    with self.assertRaisesRegex(Stale, "was retired"):
                        guards.check(path, state, [])
                else:
                    self.assertTrue(library.held_paths(self.home, "OLD", path))

    def test_old_name_on_a_subfolder_is_not_cleaned_up(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        (self.old / "x/copy.mp4").write_bytes((self.old / "x/a.mp4").read_bytes())
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        away.rename(self.old)
        self.root, self.volume = self.old / "x", "OLD"
        self.register("OLD", self.root, "--confirm-root")
        uid = self.choose("OLD", "a.mp4", "--reject")
        error = self.error()
        self.assertEqual((error["cause"], error["volume"]), ("retired_volume", "OLD"))
        # The message ends the hold, and then the clip is free.
        command = re.search("pyvidsort (tag release [0-9a-f]+ --earlier)", error["error"])[1]
        self.terminal(*command.split(), "--apply")
        self.assertTrue(uid)
        self.assertEqual(self.quarantined_paths(), ["a.mp4"])

    # The drive comes back

    def test_labels_are_found_again_under_the_old_name(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        uid = self.uid("OLD", "a.mp4")
        self.terminal("tag", "add", uid, "--tag", "sunset")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        shown = self.report("history", "--volume", "OLD")
        self.assertEqual({row["path"] for row in shown["earlier"]}, {"a.mp4", "x/a.mp4"})
        for place in (self.old, self.root):
            with self.subTest(place=place.parent.name):
                away.rename(place)
                self.register("OLD", place, *(["--confirm-root"] if place == self.root else []))
                items = {
                    item["path"]: item for item in self.report("find", "--volume", "OLD")["items"]
                }
                self.assertEqual(items["x/a.mp4"]["data"]["choice"], "protected")
                self.assertEqual(items["a.mp4"]["data"]["keywords"], ["sunset"])
                place.rename(away)

    def test_labels_are_found_at_another_place(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        self.old.rename(self.root)
        self.retire()
        self.register("OLD", self.root, "--confirm-root")
        (item,) = self.report("find", "--volume", "OLD", "--path", "x/a.mp4")["items"]
        self.assertEqual(item["data"]["choice"], "protected")

    def test_labels_of_an_earlier_version_are_found_at_another_place(self):
        """They have no saved file state. The list has it, and it goes with the volume."""
        uid = self.choose("OLD", "x/a.mp4", "--protect")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM versions WHERE id=?", (uid,))
        self.old.rename(self.root)
        self.retire()
        self.register("OLD", self.root, "--confirm-root")
        (item,) = self.report("find", "--volume", "OLD", "--path", "x/a.mp4")["items"]
        self.assertEqual(item["data"]["choice"], "protected")

    def test_new_list_continues_the_old_numbers(self):
        """An open page of the old list must not fit a new one with the same name."""
        session = Session.recovery(self.db, self.home, "OLD")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        with self.assertRaises(Stale):
            session.check_generation()
        away.rename(self.old)
        self.register("OLD", self.old)
        with self.assertRaisesRegex(Stale, "rescanned"):
            session.check_generation()

    def test_new_drive_with_the_old_name_ends_no_protection(self):
        uid = self.choose("OLD", "x/a.mp4", "--protect")
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.retire()
        self.old.mkdir()
        (self.old / "other.mp4").write_bytes(b"another drive")
        refused = self.terminal("scan", self.old, "--volume", "OLD", code=2)
        self.assertIn("Volume 'OLD' was retired, and its labels stay", refused)
        self.register("OLD", self.old, "--confirm-root")
        self.assertEqual(self.error()["cause"], "retired_volume")
        # The name has a new list, but the preview still names what loses its protection.
        shown = self.terminal("tag", "release", uid, "--earlier")
        self.assertIn("This hold protects 'x/a.mp4' of volume 'NEW'.", shown)
        shown = self.terminal("tag", "release", uid, "--earlier", "--apply")
        self.assertIn("This hold no longer protects 'x/a.mp4' of volume 'NEW'.", shown)
        self.assertEqual([row["path"] for row in self.plan()["recordings"]], ["x/a.mp4"])

    def test_same_file_on_the_same_drive_is_no_copy(self):
        """The folder of OLD is back. A file with this number on its drive is the held one."""
        self.choose("OLD", "x/a.mp4", "--protect")
        away = self.base / "away"
        self.old.rename(away)
        (self.root / "x").mkdir(parents=True)
        for name in ("a.mp4", "x/a.mp4"):
            (self.root / name).write_bytes(b"recording a.mp4")
        self.scan()
        self.retire()
        away.rename(self.old)
        self.register("OLD", self.old)
        guards = CleanupGuards(Session.recovery(self.db, self.home, "NEW"))
        guards.refresh()
        held = json.loads(catalog.stamp((self.old / "x/a.mp4").stat()))
        with self.assertRaisesRegex(Stale, "was retired"):
            guards.check_retired("x/a.mp4", [("x/a.mp4", held)], False, {})

    def name_used_again(self, protect=None, *, returned=False, lrf=False):
        """Retire OLD, then scan a folder on another drive under this name.

        NEW has the held file. The other folder has equal names, content, numbers and times, as an
        image clone has. It is the retired folder itself only if it has returned. No test has two
        drives, so the catalog and shown() give the other one its own device number.
        """
        if lrf:
            for name in ("a.LRF", "x/a.LRF"):
                (self.old / name).write_bytes(b"small copy")
            self.register("OLD", self.old)
        (protect or (lambda: self.choose("OLD", "x/a.mp4", "--protect")))()
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")
        shutil.copytree(self.root, self.old)
        self.register("OLD", self.old, "--confirm-root")
        self.states = {}
        for path in self.root.rglob("*.*"):
            stamp = json.loads(catalog.stamp(path.stat()))
            self.states[path.relative_to(self.root).as_posix()] = stamp[1:]
        with self.db:
            sql = "SELECT path,lrf FROM clips WHERE root='OLD'"
            for path, saved in self.db.execute(sql).fetchall():
                if saved:
                    saved = json.loads(saved)
                    saved["stamp"] = json.dumps([SHARE, *self.states[saved["path"]]])
                    saved = json.dumps(saved)
                self.db.execute(
                    "UPDATE clips SET stamp=?,lrf=? WHERE root='OLD' AND path=?",
                    (json.dumps([SHARE, *self.states[path]]), saved, path),
                )
            self.number = self.root.stat().st_ino
            self.db.execute(
                "UPDATE roots SET device=?,inode=? WHERE name='OLD'", (SHARE, str(self.number))
            )
            if returned:
                self.db.execute("UPDATE retired_volumes SET device=?", (SHARE,))

    @contextmanager
    def shown(self, silent=None, linked=None):
        """Show the folder of name_used_again() as one on another drive."""
        numbers, state = catalog.numbers, mounts.Drives.state

        def below(path):
            path = Path(path)
            return path.relative_to(self.old).as_posix() if path.is_relative_to(self.old) else None

        def other_numbers(path):
            found, name = numbers(path), below(path)
            if name is None or found is None:
                return found
            if name == silent:
                raise mounts.Unanswered("no answer")
            if name == linked:
                return numbers(self.root / name)
            return SHARE, self.number if name == "." else self.states.get(name, found[1:])[0]

        def other_state(drives, path, tell=lambda: None):
            found, saved = state(drives, path, tell), self.states.get(below(path))
            # A file that was written again has its real state.
            return saved[:4] if found and saved and found[1:3] == saved[1:3] else found

        with (
            patch.object(catalog, "numbers", other_numbers),
            patch.object(mounts.Drives, "state", other_state),
        ):
            yield

    def assert_still_held(self, *options, cause="retired_volume"):
        (error,) = self.plan(*options, code=2)["errors"]
        self.assertEqual((error["cause"], error["volume"]), (cause, "OLD"))
        return error["error"]

    def test_copy_of_a_volume_that_came_back(self):
        """The retired folder is there again and has the clip, so an equal file is a copy."""
        for name, protect in {
            "hold": None,
            "mark": lambda: self.mark("keep", "x/a.mp4", volume="OLD"),
        }.items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.name_used_again(protect, returned=True, lrf=True)
                with self.shown():
                    plan = self.plan("--with-lrf")
                self.assertEqual([row["path"] for row in plan["recordings"]], ["x/a.mp4"])
                self.old.rename(self.base / "away again")
                self.assertTrue(self.plan("--with-lrf", code=2)["errors"])

    def test_clone_with_the_old_name_ends_no_protection(self):
        self.name_used_again()
        with self.shown():
            self.assert_still_held()

    def test_clone_without_the_clip_ends_no_protection(self):
        """Then the held file would be at its place on neither drive."""
        self.name_used_again()
        (self.old / "x/a.mp4").unlink()
        with self.shown():
            self.assert_still_held()

    def test_clone_with_the_old_name_ends_no_mark(self):
        self.name_used_again(lambda: self.mark("keep", "x/a.mp4", volume="OLD"))
        with self.shown():
            self.assert_still_held()

    def test_equal_lrf_file_ends_no_protection(self):
        """The clip was edited, so the other drive has only its LRF file."""
        for returned in (False, True):
            with self.subTest(returned=returned):
                self.doCleanups()
                self.setUp()
                self.name_used_again(returned=returned, lrf=True)
                for name in ("a.mp4", "x/a.mp4"):
                    (self.root / name).write_bytes(b"edited after the retirement")
                self.scan()
                self.choose("NEW", "x/a.mp4", "--reject")
                with self.shown():
                    self.assert_still_held("--with-lrf")

    def test_missing_held_lrf_file_keeps_the_protection(self):
        self.name_used_again(returned=True, lrf=True)
        (self.old / "x/a.LRF").unlink()
        with self.shown():
            self.assert_still_held("--with-lrf")

    def test_listed_clip_must_be_on_the_returned_drive(self):
        for name, change in {
            "deleted": lambda clip: clip.unlink(),
            "edited": lambda clip: clip.write_bytes(b"edited after the scan"),
            "renamed": lambda clip: clip.rename(clip.with_name("other.mp4")),
        }.items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.name_used_again(returned=True)
                change(self.old / "x/a.mp4")
                with self.shown():
                    self.assert_still_held()

    def test_listed_clip_must_be_held_itself(self):
        """The edited clip is on the returned drive too, but at a path that no hold names."""
        self.name_used_again(returned=True)
        clip, equal = self.root / "x/a.mp4", self.old / "x/z.mp4"
        for name in ("a.mp4", "x/a.mp4"):
            (self.root / name).write_bytes(b"edited after the retirement")
        (self.old / "x/a.mp4").unlink()
        shutil.copy2(clip, equal)
        self.scan()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.states["x/z.mp4"] = json.loads(catalog.stamp(clip.stat()))[1:]
        for path, held in (("x/z.mp4", True), ("x/a.mp4", False)):
            with self.subTest(path), self.shown():
                with self.db:
                    self.db.execute(
                        "UPDATE clips SET path=?,stamp=? WHERE root='OLD' AND path LIKE 'x/%'"
                        " AND path NOT LIKE '%b.mp4'",
                        (path, json.dumps([SHARE, *self.states["x/z.mp4"]])),
                    )
                if held:
                    self.assert_still_held()
                    equal.rename(self.old / "x/a.mp4")
                    self.states["x/a.mp4"] = self.states["x/z.mp4"]
                else:
                    self.assertEqual(self.plan()["status"], "ok")

    def test_link_to_the_held_file_is_no_copy(self):
        self.name_used_again(returned=True)
        with self.shown(linked="x/a.mp4"):
            self.assert_still_held()

    def test_clip_that_does_not_answer_keeps_the_protection(self):
        self.name_used_again(returned=True)
        with self.shown(silent="x/a.mp4"):
            self.assertIn("no answer", self.assert_still_held(cause="unreachable"))

    def test_equal_numbers_of_another_folder_end_no_protection(self):
        """The next drive can get the same numbers. Its copied files have new change times."""
        self.name_used_again(returned=True)
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='OLD' AND path LIKE '%b.mp4'")
            for path, state in self.states.items():
                state[3] += 1
                self.db.execute(
                    "UPDATE clips SET stamp=? WHERE root='OLD' AND path=?",
                    (json.dumps([SHARE, *state]), path),
                )
        with self.shown():
            self.assert_still_held()

    # What a hold protects after an edit

    def moved_out(self, name):
        """Move the held file out of the old folder under this name, and edit it."""
        self.choose("OLD", "x/a.mp4", "--protect")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        self.root = self.base / "other"
        self.root.mkdir()
        (away / "x/a.mp4").rename(self.root / name)
        (self.root / name).write_bytes(b"edited")
        return away

    def test_equal_name_and_number_on_the_drive_count(self):
        self.moved_out("a.mp4")
        self.scan()
        self.assert_blocked("a.mp4")

    def test_equal_number_counts_beside_an_unchanged_clip(self):
        away = self.moved_out("z.mp4")
        self.scan()
        guards = CleanupGuards(Session.recovery(self.db, self.home, "NEW"))
        guards.check("z.mp4", json.loads(catalog.stamp((self.root / "z.mp4").stat())), [])
        (away / "x/b.mp4").rename(self.root / "b.mp4")
        self.scan()
        self.assert_blocked("z.mp4")

    def test_damaged_state_of_a_hold_stops_every_cleanup(self):
        """Nobody can tell which file this hold names, so it can be any one."""
        held = self.choose("OLD", "x/a.mp4", "--protect")
        self.move()
        self.retire()
        self.choose("NEW", "b.mp4", "--reject")
        self.assertEqual([row["path"] for row in self.plan()["recordings"]], ["b.mp4"])
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("UPDATE versions SET stamp='[1]' WHERE id=?", (held,))
        self.assertIn("saved state of the hold on 'x/a.mp4'", self.error()["error"])

    def test_unreadable_clip_stays_protected_after_the_return(self):
        stamp = catalog.stamp((self.old / "a.mp4").stat())
        with self.db:
            self.db.execute("UPDATE clips SET failure='x' WHERE root='OLD' AND path='a.mp4'")
        self.old.rename(self.base / "away")
        self.retire()
        rows = self.db.execute("SELECT kind,path FROM failures WHERE root='OLD'").fetchall()
        self.assertIn(("path", "a.mp4"), [tuple(row) for row in rows])
        self.assertTrue(stamp)

    # Refusals

    def test_connected_volume_is_refused(self):
        self.untouched(f"Its folder {str(self.old)!r} is connected")
        self.assertEqual(list(self.refusals()), ["connected"])

    def test_second_name_of_a_connected_folder(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        self.register("NEW", self.old)
        self.root = self.old
        self.choose("NEW", "x/a.mp4", "--reject")
        self.assertEqual(self.error()["cause"], "overlap")
        self.assertEqual(self.preview()["same_folder_as"], "NEW")
        self.retire()
        self.assertEqual(self.error()["cause"], "retired_volume")
        self.choose("NEW", "x/b.mp4", "--reject")
        self.choose("NEW", "x/a.mp4", "--undecided")
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/b.mp4"])

    def test_second_name_needs_a_complete_volume_at_the_same_top_folder(self):
        self.register("INNER", self.old / "x")
        self.untouched("is connected, so the volume is not gone")
        self.untouched("is connected, so the volume is not gone", "INNER")
        self.register("NEW", self.old)
        self.assertEqual(self.preview()["blocked"], [])
        with self.db:
            self.db.execute("UPDATE roots SET complete=0 WHERE name='NEW'")
        self.untouched("is connected, so the volume is not gone")

    def test_folder_with_a_new_number_is_refused_if_it_has_the_clips(self):
        with self.db:
            self.db.execute("UPDATE roots SET device=device+1 WHERE name='OLD'")
        self.untouched("it still has clips of this volume")
        self.assertIn("--confirm-root", self.refusals()["same clips"]["next"])
        for file in [*self.old.glob("*.mp4"), *self.old.glob("x/*.mp4")]:
            file.write_bytes(b"other")
        self.assertEqual(self.preview()["folder_state"], "other folder")
        self.retire()

    def test_silent_and_unreadable_folders_are_refused(self):
        self.old.rename(self.root)
        with (
            patch.object(mounts.Drives, "is_near", return_value=False),
            patch.object(mounts.Drives, "numbers", side_effect=mounts.Unanswered("no answer")),
        ):
            self.untouched("cannot be checked: no answer")
            self.assertEqual(list(self.refusals()), ["silent"])
        self.old.mkdir()
        # The user root of a container can read every folder.
        with patch("os.access", return_value=False):
            self.untouched("pyvidsort cannot read it")

    def quarantined(self):
        """Quarantine a clip of OLD, then disconnect the drive."""
        self.volume, self.root = "OLD", self.old
        self.choose("OLD", "x/a.mp4", "--reject")
        runs = self.quarantine()
        self.old.rename(self.base / "new" / "card")
        return runs["x/a.mp4"]

    def test_pending_quarantine_is_refused_until_it_is_restored(self):
        run = self.quarantined()
        self.untouched("'x/a.mp4' is still in quarantine")
        advice = self.refusals()["pending quarantine"]["next"]
        self.assertIn("restore --volume OLD --history", advice)
        (self.base / "new" / "card").rename(self.old)
        self.terminal("restore", "--volume", "OLD", run, "--apply")
        self.old.rename(self.base / "new" / "card")
        self.retire()

    def test_quarantine_of_an_earlier_place_is_refused(self):
        self.quarantined()
        with self.db:
            self.db.execute("UPDATE roots SET device=device+1 WHERE name='OLD'")
        self.untouched("'x/a.mp4' is still in quarantine")

    def test_unfinished_purge_is_refused(self):
        self.quarantined()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            ((data,),) = db.execute("SELECT data FROM operations").fetchall()
            entry = json.loads(data)
            entry.update(state="purging", purge={"prior": "applied", "target": "original.mp4"})
            db.execute("UPDATE operations SET data=?", (json.dumps(entry),))
        self.assertTrue(
            {"unfinished purge", "damaged journal entry"} & self.refusals().keys(), self.refusals()
        )
        with patch.object(quarantine, "is_usable", return_value=True):
            self.untouched("'x/a.mp4' has an unfinished purge")

    def test_damaged_journal_entry_is_refused(self):
        self.quarantined()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            db.execute("UPDATE operations SET data='{'")
        self.untouched("is damaged. pyvidsort never restores")
        self.assertIn("--retire --preview", self.refusals()["damaged journal entry"]["reason"])
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            db.execute("UPDATE operations SET volume='x'")
        self.untouched("does not say its volume any more", code=2)

    def archive(self, **record):
        dest = self.base / "archive"
        dest.mkdir(exist_ok=True)
        part = dest / ".pyvidsort-1.part"
        part.write_bytes(b"part")
        entry = {"volume": "OLD", "source": "a.mp4", "output": "a.mp4"}
        with closing(sqlite3.connect(self.home / "archive.sqlite")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS transfers (target TEXT PRIMARY KEY, data TEXT)")
            db.execute(
                "INSERT OR REPLACE INTO transfers VALUES(?,?)",
                (
                    json.dumps([str(dest), {}, "a.mp4"]),
                    json.dumps({"entry": entry, "temp": part.name, **record}),
                ),
            )
        return part

    def test_unfinished_archive_is_refused(self):
        self.move(scan=False)
        part = self.archive()
        self.untouched("The copy of 'a.mp4' to")
        self.assertIn(str(part), self.refusals()["unfinished archive"]["next"])
        part.parent.rename(self.base / "far")
        self.untouched("this folder cannot be checked")
        (self.base / "far").rename(part.parent)
        part.unlink()
        self.assertEqual(self.preview()["blocked"], [])
        self.archive(published=True)
        self.assertEqual(self.preview()["blocked"], [])
        with closing(sqlite3.connect(self.home / "archive.sqlite")) as db, db:
            db.execute("UPDATE transfers SET data='{'")
        self.untouched("archive.sqlite has a damaged entry", code=2)

    def test_damaged_saved_data_is_refused(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        self.mark("keep", "b.mp4", volume="OLD")
        self.move()
        for name, sql, reason in (
            ("catalog", "UPDATE clips SET stamp='[1]' WHERE root='OLD'", "damaged entry for"),
            ("catalog", "UPDATE clips SET lrf='{' WHERE root='OLD'", "damaged entry for"),
            ("catalog", "UPDATE clips SET stamp='[1]' WHERE root='NEW'", "damaged catalog entry"),
            ("review", "UPDATE library SET data='{'", "review.sqlite from your backup"),
            ("review", "UPDATE versions SET stamp='[1]'", "saved state of the hold"),
            ("review", "UPDATE mark_context SET evidence='{'", "damaged review mark"),
        ):
            with self.subTest(sql):
                path = self.home / f"{name}.sqlite"
                good = path.read_bytes()
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute(sql)
                self.untouched(reason, code=2)
                path.write_bytes(good)
        self.retire()

    def test_damaged_database_and_lost_labels_are_refused(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        self.move(scan=False)
        review = self.home / "review.sqlite"
        good = review.read_bytes()
        review.write_bytes(good[:4096] + b"\xff" * 4096 + good[8192:])
        self.assertIn("damaged", self.retire(code=2).lower())
        review.unlink()
        self.assertIn("review.sqlite is missing", self.retire(code=2))
        review.write_bytes(good)
        self.assertEqual(self.names(), ["OLD"])
        with (
            patch.object(flush, "DAMAGED", flush.DAMAGED),
            patch.object(
                retire_volume.storage,
                "read_journal",
                side_effect=sqlite3.DatabaseError("file is not a database"),
            ),
        ):
            self.assertIn("catalog.sqlite is damaged", self.retire(code=2))
        self.assertEqual(self.names(), ["OLD"])

    def test_words_that_are_refused(self):
        self.move(scan=False)
        for words, reason in (
            (("catalog", "retire"), "Name the volume"),
            (("catalog", "retire", "--volume", "TYPO"), "Unknown volume 'TYPO'"),
            (("catalog", "retire", "--volume", "OLD", "--apply", "--json"), "interactive terminal"),
            (("catalog", "retire", "--volume", "OLD", "--redact"), '"status": "error"'),
            (("catalog", "stats", "--volume", "OLD"), "only with catalog retire"),
            (("catalog", "stats", "--apply"), "only with catalog retire"),
        ):
            with self.subTest(words):
                self.assertIn(reason, self.terminal(*words, code=2))
        with patch("sys.stdin.isatty", return_value=False), redirect_stderr(io.StringIO()) as err:
            words = ["catalog", "retire", "--volume", "OLD", "--apply", "--work-dir", self.home]
            self.assertEqual(main([str(word) for word in words]), 2)
        self.assertIn("interactive terminal", err.getvalue())
        self.assertEqual(self.names(), ["OLD"])

    # One step

    def test_wrong_phrase_and_second_run(self):
        self.move(scan=False)
        for answer, told in (
            ("", "Cancelled."),
            ("retire OLD", "The phrase did not match, so the volume was not retired."),
            ("RETIRE", "The phrase did not match"),
        ):
            self.assertIn(told, self.retire(answer=answer, code=1))
        self.assertEqual(self.names(), ["OLD"])
        self.retire()
        before = self.dump()
        text = self.retire(code=2)
        self.assertIn("was retired on", text)
        self.assertIn("pyvidsort history --volume OLD", text)
        self.assertEqual(self.dump(), before)

    def test_answer_after_five_minutes_is_refused(self):
        self.move()
        for seconds, code in ((301, 2), (299, 0)):
            now = [0.0]
            with patch.object(retire_volume.time, "monotonic", lambda now=now: now[0]):
                text = self.retire(
                    answer=lambda now=now, s=seconds: now.__setitem__(0, s), code=code
                )
            self.assertEqual("Confirmation expired" in text, bool(code))
            self.assertEqual("OLD" in self.names(), bool(code))

    def test_undo_of_a_retired_clip_says_what_is_possible(self):
        uid = self.uid("OLD", "x/a.mp4")
        batch = self.report("tag", "add", uid, "--tag", "sunset")["batch"]
        self.old.rename(self.root)
        self.retire()
        text = self.terminal("tag", "undo", batch, code=2)
        self.assertIn(
            "Volume 'OLD' of 'x/a.mp4' was retired, so this undo is not possible now", text
        )
        self.assertNotIn("not in the catalog", text)
        self.assertNotIn("earlier version with a hold", text)

    def test_undo_behind_a_change_of_a_retired_clip_is_not_called_impossible(self):
        self.root.mkdir()
        (self.root / "new.mp4").write_bytes(b"on another card")
        self.scan()
        old, new = self.uid("OLD", "a.mp4"), self.uid("NEW", "new.mp4")
        first = self.report("tag", "add", new, "--tag", "sunset")["batch"]
        self.report("tag", "add", new, old, "--tag", "beach", "--apply")
        self.old.rename(self.base / "away")
        self.retire()
        before = self.dump()
        text = self.terminal("tag", "undo", first, "--apply", code=2)
        self.assertIn("pyvidsort cannot tell yet whether this undo can work.", text)
        self.assertIn("Volume 'OLD' of 'a.mp4' was retired", text)
        self.assertNotIn("cannot be undone", text)
        self.assertEqual(self.dump(), before)

    def test_end_of_a_retired_hold_and_its_undo(self):
        uid = self.uid("OLD", "x/a.mp4")
        self.terminal("decide", uid, "--protect", "--reason", "for the film")
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.retire()
        error = self.error()
        self.assertEqual((error["path"], error["file"]), ("x/a.mp4", "x/a.mp4"))
        # The step works as it is printed, also for another work folder.
        command = re.search(r"\n +pyvidsort (tag release .+)", error["error"])[1]
        self.assertIn(f"--work-dir {self.home}", command)
        self.assertIn(
            f"tag release {uid} --earlier", self.terminal("decide", uid, "--keep", code=2)
        )
        ended = self.report("tag", "release", uid, "--earlier", "--apply")
        self.assertEqual([r["reason"] for r in ended["cleared_reasons"]], ["for the film"])
        self.assertEqual(len(self.plan()["recordings"]), 1)
        self.terminal("tag", "undo", ended["batch"], "--apply")
        self.assertEqual(self.error()["cause"], "retired_volume")

    def test_hold_on_a_clip_of_the_new_list_is_named_with_its_command(self):
        """The drive of OLD came back and was scanned. Now it is away, and NEW has the same file."""
        uid = self.choose("OLD", "x/a.mp4", "--protect")
        away = self.base / "away"
        self.old.rename(away)
        self.retire()
        away.rename(self.old)
        self.register("OLD", self.old)
        self.old.rename(self.root)
        self.scan()
        self.choose("NEW", "x/a.mp4", "--reject")
        guards = CleanupGuards(Session.recovery(self.db, self.home, "NEW"))
        state = json.loads(catalog.stamp((self.root / "x/a.mp4").stat()))
        with (
            patch.object(CleanupGuards, "overlaps", return_value=False),
            self.assertRaises(Stale) as caught,
        ):
            guards.check("x/a.mp4", state, [])
        self.assertIn("was retired", str(caught.exception))
        self.assertIn("first connect the drive of volume 'OLD'", str(caught.exception))
        self.assertIn(f"\n    pyvidsort decide {uid} --undecided", str(caught.exception))

    def test_names_with_control_characters_are_escaped(self):
        name = "OLD\x1b[2J"
        self.register(name, self.old)
        self.old.rename(self.root)
        text = self.retire(name, "--preview")
        self.assertNotIn("\x1b", text)
        self.assertIn("pyvidsort catalog retire --volume NAME --apply", text)
        self.assertIn("NAME stands for the volume name.", text)
        text = self.retire(name + "2", "--preview", code=2)
        self.assertNotIn("\x1b", text)

    def test_change_during_the_question_is_refused(self):
        self.move()
        for change in (
            lambda: self.save_labels("a.mp4", choice="keep"),
            lambda: self.scan(),
            lambda: self.root.rename(self.old),
        ):
            before = self.names()
            self.assertIn("changed. Preview again.", self.retire(answer=change, code=2))
            self.assertEqual(self.names(), before)

    def test_running_job_is_refused(self):
        self.move(scan=False)
        with (self.home / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("busy", self.retire(code=2))
        held = []

        def start():
            held.append((self.home / "worker.lock").open("a"))
            fcntl.flock(held[0], fcntl.LOCK_EX)

        self.assertIn("busy", self.retire(answer=start, code=2))
        held[0].close()
        self.assertEqual(self.names(), ["OLD"])

    def test_locked_catalog_leaves_the_old_state(self):
        self.move(scan=False)
        real = flush.connect

        def hurried(path, **options):
            return real(path, **{**options, "timeout": 0.1})

        def lock():
            self.db.execute("BEGIN IMMEDIATE")

        try:
            with patch.object(flush, "connect", hurried):
                self.assertIn("locked", self.retire(answer=lock, code=2))
        finally:
            self.db.rollback()
        self.assertEqual(self.names(), ["OLD"])

    def test_killed_process_leaves_the_old_or_the_new_state(self):
        """Stop at each statement of the last step, without any cleanup of Python or SQLite."""
        self.choose("OLD", "x/a.mp4", "--protect")
        self.move()
        self.db.close()
        code = """
import os, sys
from pathlib import Path
from pyvidsort import catalog, flush, retire_volume
home, stop = Path(sys.argv[1]), int(sys.argv[2])
with retire_volume.locked(home) as index:
    report, _, files = retire_volume.inspect(index, home, "OLD")
    seen = []
    def trace(sql):
        if seen or sql.startswith("BEGIN IMMEDIATE"):
            seen.append(sql)
            if len(seen) > stop:
                os._exit(9)
    index.set_trace_callback(trace)
    retire_volume.save(index, home, report, files, [])
"""
        good = (self.home / "catalog.sqlite").read_bytes()
        lists = {}
        for stop in range(40):
            (self.home / "catalog.sqlite").write_bytes(good)
            (self.home / "catalog.sqlite-journal").unlink(missing_ok=True)
            result = subprocess.run(
                [sys.executable, "-B", "-c", code, str(self.home), str(stop)],
                capture_output=True,
                check=False,
                text=True,
            )
            with closing(catalog.connect(self.home)) as db:
                old = db.execute("SELECT count(*) FROM roots WHERE name='OLD'").fetchone()[0]
                clips = db.execute("SELECT count(*) FROM clips WHERE root='OLD'").fetchone()[0]
                self.assertEqual(clips, 4 * old, stop)
                self.assertEqual(catalog.retired(db, "OLD") is None, bool(old), stop)
                lists[stop] = old
            if result.returncode == 0:
                break
            self.assertEqual(result.returncode, 9, result.stderr)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((lists[0], lists[stop]), (1, 0))
        self.assertGreater(stop, 5)

    def test_unconfirmed_storage_is_reported(self):
        self.move(scan=False)
        real = flush.store_folder

        def fail(path):
            if sys._getframe(1).f_code.co_name == "save":
                raise OSError("no")
            return real(path)

        with patch.object(flush, "store_folder", fail):
            self.assertIn(flush.UNSTORED, self.retire(code=1))
        self.assertEqual(self.names(), [])

    def test_damaged_retirement_stops_cleanup(self):
        self.choose("OLD", "a.mp4", "--keep")
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.retire()
        with self.db:
            self.db.execute("UPDATE retired_volumes SET files='{'")
        self.assertIn("entry of the retired volume 'OLD'", self.error()["error"])

    def test_empty_folder_still_ends_a_volume(self):
        """The guide of earlier versions named this way."""
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        empty = self.base / "empty"
        empty.mkdir()
        self.register("OLD", empty, "--confirm-root")
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    # Pages

    def test_page_keeps_the_lines_and_the_commands(self):
        self.choose("OLD", "x/a.mp4", "--protect")
        self.move()
        self.choose("NEW", "x/a.mp4", "--reject")
        self.retire()
        self.browse("web", "--volume", "NEW", "--workspace", "--allow-cleanup")
        code, answer = self.post("/api/batch", {"action": "list"})
        self.assertEqual(code, 200)
        (row,) = answer["rows"]
        self.assertEqual(row["path"], "x/a.mp4")
        reason = row["blocked"]
        lines = reason.split("\0")
        self.assertIn("'x/a.mp4' must stay. Volume 'OLD' was retired", lines[0])
        self.assertIn("pyvidsort tag release", "".join(lines[1:]))
        self.assertNotIn("\n", reason)
        # Only the commands name the work folder.
        shown = reason.replace(f" --work-dir {self.home}", "")
        self.assertNotIn(str(self.base), shown)
        code, _ = self.post("/api/batch", {"action": "preview", "ids": [row["id"]]})
        self.assertEqual(code, 409)
        self.assertEqual(lines, self.error()["error"].splitlines())

    def test_open_page_of_the_retired_volume_stops(self):
        page = Library(Session.recovery(self.db, self.home, "OLD"))
        self.assertEqual(page.request({"action": "find"})["files"], 4)
        self.move()
        self.retire()
        with self.assertRaisesRegex(ValueError, "Unknown volume"):
            page.request({"action": "find"})
        with self.assertRaises(Stale):
            page.request({"action": "storage"})


class RetiredShareTests(test_silent_volumes.ShareCase):
    """NAS lists a copy of x/a.mp4 of T, with a hold. Then the share stops to answer for good."""

    typed = RetireVolumeTests.retire
    freeze = test_silent_volumes.test_other_volumes.OtherVolumeTests.freeze
    refusal = test_silent_volumes.test_other_volumes.OtherVolumeTests.refusal

    def setUp(self):
        super().setUp()
        self.relate("a")
        self.held = self.label("NAS", "day/copy.mp4", {"choice": "protected"})
        self.saved = self.rows()

    def retire(self, *args, **options):
        return self.typed("NAS", *args, **options)

    def retired(self):
        """The share is not mounted any more, and its volume is retired."""
        with self.mounted(errno.ENOENT):
            self.assertIn("Retired.", self.retire())
        self.saved = self.rows()
        self.assertNotIn("NAS", [root[0] for root in self.db.execute("SELECT name FROM roots")])

    def test_share_that_does_not_answer_is_refused_after_one_wait(self):
        for answer, reason in (
            ("wait", test_silent_volumes.SILENT),
            (errno.EHOSTUNREACH, os.strerror(errno.EHOSTUNREACH)),
        ):
            for words in (["--preview"], ["--apply"]):
                with self.subTest(answer, words=words), self.mounted(answer):
                    text = self.retire(*words, code=1)
                    self.assertIn(f"{str(self.other)!r} cannot be checked: {reason}.", text)
                    self.assertIn("Not possible yet.", text)
                    self.assertNotIn("not there now", text)
                    self.assertEqual(len(self.started), 1)
        with self.mounted(), redirect_stderr(io.StringIO()) as notes:
            report = self.invoke("catalog", "retire", "--volume", "NAS", code=1)
        self.assertEqual([item["cause"] for item in report["blocked"]], ["silent"])
        self.assertEqual(report["folder_state"], "silent")
        self.assertIn("Waiting for volume 'NAS'", notes.getvalue())

    def test_retired_volume_is_never_asked_and_still_protects(self):
        self.retired()
        with self.mounted(), redirect_stderr(io.StringIO()) as notes:
            (error,) = self.freeze("a", code=2)["errors"]
            self.assertEqual((error["cause"], error["volume"]), ("retired_volume", "NAS"))
            self.assertIn(f"pyvidsort tag release {self.held}", error["error"])
            self.assertEqual(len(self.freeze("b", "c")["recordings"]), 2)
            for words in (("find",), ("find", "--include-offline"), ("find", "--offline-only")):
                report = self.invoke(*words)
                self.assertNotIn("NAS", {item["volume"] for item in report["items"]})
                self.assertNotIn("warnings", report)
            stats = self.invoke("catalog", "stats")
            self.assertEqual([root["volume"] for root in stats["roots"]], ["T"])
            self.invoke("history", "--marks")
            self.invoke("tags", "export", "--output", self.home.with_name("tags.json"))
            self.invoke("archive", "--dest", self.dest, "--favorite")
            for words in (
                ("find", "--volume", "NAS"),
                ("tags", "import", self.home.with_name("tags.json"), "--volume", "NAS"),
                ("archive", "--dest", self.dest, "--favorite", "--volume", "NAS"),
            ):
                (error,) = self.invoke(*words, code=2)["errors"]
                self.assertIn("nknown volume", error["error"], words)
            page = Library(Session.recovery(self.db, self.home, "T"))
            found = page.request({"action": "find", "all": True})
            self.assertEqual({item["volume"] for item in found["items"]}, {"T"})
            self.assertEqual(found["warnings"], [])
            self.assertEqual((self.started, self.asked()), ([], []))
        self.assertEqual(notes.getvalue(), "")

    def test_marks_of_a_retired_volume_need_no_answer(self):
        own = os.lstat(self.root).st_dev
        self.move(own)
        test_second_mount.SecondMountTests.mark(self, "keep", "day/z.mp4", volume="NAS")
        with self.db:
            # T lists the same file.
            self.db.execute(
                "INSERT INTO clips(root,path,generation,size,stamp,protections,companions) "
                "SELECT 'T','x/z.mp4',1,size,stamp,protections,companions FROM clips "
                "WHERE path='day/z.mp4'"
            )
        self.move(SHARE)
        self.saved = self.rows()
        with self.mounted(), redirect_stderr(io.StringIO()):
            (mark,) = self.invoke("history", "--marks")["marks"]
            self.assertEqual((mark["protects_elsewhere"], mark["unanswered"]), (None, ["NAS"]))
        self.retired()
        with self.mounted():
            for words in (("history", "--marks"), ("tag", "release", mark["id"])):
                report = self.invoke(*words)
                (now,) = report.get("marks") or [report["mark"]]
                self.assertEqual(now["protects_elsewhere"], [{"volume": "T", "path": "x/z.mp4"}])
                self.assertNotIn("unanswered", now)
            self.assertIs(now["online"], False)
            self.assertTrue(now["quarantine_checked"])
            self.assertEqual(self.started, [])

    def test_hold_of_a_retired_volume_beside_a_silent_one(self):
        """T is retired as a second name of NAS. Its paths count there without a look."""
        uid = self.b
        with library.connect(self.home) as db, db:
            labels = {**library.EMPTY, "choice": "protected"}
            library.write(db, uid, "T", "x/a.mp4", 1, library.EMPTY, labels, "f" * 24, "manual")
        self.db.execute(catalog.RETIRED_TABLE)
        with self.db:
            self.db.execute(
                "INSERT INTO retired_volumes(name,path,device,inode,generation,refresh,clips,twin,"
                "files,list) SELECT name,path,device,inode,1,0,6,'NAS','{}','{}' FROM roots WHERE name='T'"
            )
            self.db.execute("DELETE FROM roots WHERE name='T'")
            self.db.execute("UPDATE clips SET path='X/A.mp4' WHERE path='day/copy.mp4'")
        self.saved = self.rows()
        with self.mounted(), redirect_stderr(io.StringIO()):
            hold = self.invoke("tag", "release", uid, "--earlier")["earlier_hold"]
            self.assertEqual(hold["file"], "retired")
            self.assertEqual([clip["path"] for clip in hold["protects_elsewhere"]], ["X/A.mp4"])
            self.assertEqual(len(self.started), 1)

    def test_other_name_of_a_connected_folder_does_not_answer(self):
        """Both volumes saved the same numbers. Only a look at NAS shows if it is the same."""
        root = self.db.execute("SELECT device,inode FROM roots WHERE name='T'").fetchone()
        with self.db:
            self.db.execute("UPDATE roots SET device=?,inode=? WHERE name='NAS'", tuple(root))
            # Both are on one share, so one wait is enough.
            self.db.execute(
                "INSERT INTO roots SELECT 'NAS2',path||'2',device,inode,generation,complete,refresh "
                "FROM roots WHERE name='NAS'"
            )
        self.saved = self.rows()
        with self.mounted(), redirect_stderr(io.StringIO()):
            report = self.invoke("catalog", "retire", "--volume", "T", code=1)
            (item,) = [item for item in report["blocked"] if item["cause"] != "protection"]
            self.assertEqual((item["cause"], report["folder_state"]), ("silent", "connected"))
            self.assertIn("Volume 'NAS' can be another name of the same folder", item["reason"])
            self.assertIn(test_silent_volumes.SILENT, item["reason"])
            self.assertEqual(len(self.started), 1)
        with self.mounted(None):
            report = self.invoke("catalog", "retire", "--volume", "T", code=1)
            causes = {item["cause"] for item in report["blocked"]}
            self.assertEqual(causes - {"protection"}, {"connected"})

    def test_unretired_volume_that_does_not_answer_still_blocks(self):
        with self.mounted(), redirect_stderr(io.StringIO()):
            text = self.refusal(self.freeze("a", code=2))
        self.assertIn("\n  pyvidsort catalog retire --volume NAS --preview", text)
        self.assertIn(f"--work-dir {self.home}", text.splitlines()[-1])
        # A new volume with the old name is asked again.
        self.retired()
        self.scan("NAS", self.other, "--confirm-root")
        self.move(SHARE)
        self.relate("a")
        self.saved = self.rows()
        with self.mounted(), redirect_stderr(io.StringIO()):
            self.refusal(self.freeze("a", code=2))


if __name__ == "__main__":
    unittest.main()
