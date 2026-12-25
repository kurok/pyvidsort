"""A hold of an earlier file blocks its path until a person ends it for this one version."""

import json
import os
import shutil
import sqlite3
import unicodedata
import unittest
from contextlib import closing
from functools import partial
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, holds, library, versions
from pyvidsort.review import Stale
from tests import test_same_file, test_versions
from tests.test_damaged_state import ANY, DAMAGED

COMES_BACK = "comes back, for example from quarantine or with another card, this hold no longer"
HOLDS = {
    "keep": ("decide", "--keep"),
    "protected": ("decide", "--protect"),
    "later": ("decide", "--later"),
    "favorite": ("tag", "add", "--favorite"),
    "project hold": ("tag", "add", "--project-hold"),
    "saved range": ("tag", "add", "--in", "1", "--out", "2"),
}


class Helpers:
    """The steps of the version tests, without their tests."""

    setUp = test_versions.VersionTests.setUp
    terminal = test_versions.VersionTests.terminal
    report = test_versions.VersionTests.report
    scan = test_versions.VersionTests.scan
    unread = test_versions.VersionTests.unread
    item = test_versions.VersionTests.item
    tag = test_versions.VersionTests.tag
    decide = test_versions.VersionTests.decide
    sql = test_versions.VersionTests.sql
    held = test_versions.VersionTests.held
    other_number = test_versions.VersionTests.other_number
    replace = test_versions.VersionTests.replace
    durations = test_versions.VersionTests.durations
    approve = test_versions.VersionTests.approve
    earlier = test_versions.VersionTests.earlier


class HoldTests(Helpers, unittest.TestCase):
    @property
    def place(self):
        return f" --work-dir {self.home}"

    def act(self, path, *action):
        # Python 3.9 accepts the ID only before the options.
        words = 1 if action[0] == "decide" else 2
        self.report(*action[:words], self.item(path)["id"], *action[words:])

    def replaced(self, *action, path="a.mp4"):
        """Hold a clip, then put another recording at its path. Return the ID of the first one."""
        self.scan()
        self.durations()
        self.tag(path)
        self.act(path, *(action or HOLDS["later"]))
        old = self.item(path)["id"]
        self.replace(path, b"x" * (self.root / path).stat().st_size)
        self.scan()
        self.assertNotEqual(self.item(path)["id"], old)
        self.assertEqual(self.held(), {path})
        return old

    def end(self, uid, *args, code=0):
        return self.report("tag", "release", uid, "--earlier", *args, code=code)

    def refused(self, uid, *args):
        """A refused release leaves the holds and the history as they are."""
        before = self.held(), self.sql("SELECT * FROM changes")
        (error,) = self.end(uid, "--apply", *args, code=2)["errors"]
        self.assertEqual((self.held(), self.sql("SELECT * FROM changes")), before)
        return error["error"]

    def reject(self, path="a.mp4", code=0):
        report = self.report(
            "decide", self.item(path)["id"], "--reject", "--acknowledge-unique", code=code
        )
        return report["errors"][0]["error"] if code else report

    def test_refusal_names_the_hold_and_its_command(self):
        for name, action in HOLDS.items():
            with self.subTest(name):
                old = self.replaced(*action)
                (created,) = self.sql(
                    "SELECT created FROM changes WHERE id=? ORDER BY revision DESC LIMIT 1", old
                )[0]
                text = self.reject(code=2)
                self.assertIn("protects this path.", text)
                self.assertIn("not a decision on the clip that is in the list now", text)
                label = {"saved range": "1 saved range"}.get(name, name)
                label = label.capitalize() if action[0] == "decide" else label
                self.assertIn(f"Earlier file at 'a.mp4' · {label}, set {created} UTC", text)
                self.assertIn(f"pyvidsort tag release {old} --earlier{self.place}\n", text)
                self.assertIn("pyvidsort history --volume SHOOT", text)
                self.end(old, "--apply")
                self.assertEqual(self.held(), set())
                (self.root / "a.mp4").write_bytes(b"a.mp4" * 100_000)

    def test_end_of_an_earlier_choice_clears_its_reason(self):
        old = self.replaced("decide", "--keep", "--reason", "best take")
        report = self.end(old, "--apply")
        self.assertEqual([c["reason"] for c in report["cleared_reasons"]], ["best take"])
        self.assertEqual(report["items"][0]["data"]["reason"], "")
        undone = self.report("tag", "undo", report["batch"], "--apply")
        self.assertEqual(undone["items"][0]["data"]["reason"], "best take")
        self.assertEqual(undone["items"][0]["data"]["choice"], "keep")
        self.assertNotIn("cleared_reasons", undone)

    def test_plan_quarantine_and_purge_name_the_hold(self):
        old = self.replaced()
        plan = self.base / "plan.json"
        command = f"pyvidsort tag release {old} --earlier"

        def freeze(code=0):
            plan.unlink(missing_ok=True)
            args = ("plan", "--volume", "SHOOT", "--clip", "a.mp4", "--out", plan)
            return self.terminal(*args, code=code)

        batch = self.end(old, "--apply")["batch"]
        self.reject()
        # The undo sets the hold again after the Reject, after the plan and after the quarantine.
        self.report("tag", "undo", batch, "--apply")
        self.assertIn(command, freeze(code=2))
        batch = self.end(old, "--apply")["batch"]
        freeze()
        self.report("tag", "undo", batch, "--apply")
        text = self.terminal("quarantine", "--plan", plan, code=2)
        self.assertIn(command, text)
        batch = self.end(old, "--apply")["batch"]
        freeze()
        self.approve("quarantine", "--plan", plan, "--apply")
        (entry,) = self.report("restore", "--volume", "SHOOT")["entries"]
        self.report("tag", "undo", batch, "--apply")
        text = self.terminal("purge", entry["id"], "--volume", "SHOOT", code=1)
        self.assertIn(command, text)
        self.assertFalse((self.root / "a.mp4").exists())

    def test_release_is_a_preview_until_it_is_confirmed(self):
        old = self.replaced(*HOLDS["protected"])
        before = self.sql("SELECT * FROM library"), self.sql("SELECT * FROM changes")
        report = self.end(old)
        self.assertEqual((report["applied"], report["batch"]), (False, None))
        text = self.terminal("tag", "release", old, "--earlier")
        self.assertIn("Preview only", text)
        self.assertIn("Ends: Protected, set 20", text)
        self.assertIn("has changed or is another recording", text)
        self.assertIn(f"Clip in the list: {self.item('a.mp4')['id']}", text)
        command = f"pyvidsort tag release {old} --earlier{self.place} --revision 2 --apply"
        self.assertIn(f"To end this hold: {command}\n", text)
        self.assertEqual(
            (self.sql("SELECT * FROM library"), self.sql("SELECT * FROM changes")), before
        )
        self.assertIn("stale revision", self.refused(old, "--revision", "1"))
        text = self.terminal(*command.split()[1:])
        self.assertIn("Ended: Protected, set 20", text)
        self.assertEqual(self.held(), set())
        last, *rest = self.report("history", old)["history"]
        self.assertEqual((last["origin"], len(rest)), (versions.RELEASED, 2))
        self.assertIn(f"To undo: pyvidsort tag undo {last['batch']}{self.place} --apply", text)
        # Tags are no hold. They stay, and the rest of the history too.
        self.assertEqual(last["data"]["keywords"], ["sunset"])
        self.assertEqual(rest[0]["data"]["choice"], "protected")
        self.assertEqual(self.earlier("choice"), [("a.mp4", "undecided")])
        self.assertIn("has no hold", self.refused(old))
        self.reject()

    def test_history_lists_each_hold_and_its_command(self):
        old = self.replaced(*HOLDS["saved range"])
        self.tag("b.mp4")
        (self.root / "b.mp4").unlink()
        self.scan()
        rows = {row["path"]: row for row in self.report("history")["earlier"]}
        self.assertEqual((rows["b.mp4"]["holds"], rows["b.mp4"]["release_id"]), ([], None))
        (hold,) = rows["a.mp4"]["holds"]
        self.assertEqual((hold["kind"], hold["ranges"]), ("range_hold", 1))
        self.assertTrue(hold["set_utc"])
        self.assertEqual(rows["a.mp4"]["release_id"], old)
        text = self.terminal("history", "--volume", "SHOOT")
        self.assertIn(f"  Hold: 1 saved range, set {hold['set_utc']} UTC\n", text)
        self.assertEqual(text.count("--earlier"), 1)
        self.assertIn(f"pyvidsort tag release {old} --earlier{self.place}\n", text)

    def test_all_holds_of_one_version_end_together(self):
        self.scan()
        self.durations()
        for action in HOLDS.values():
            self.act("a.mp4", *action)
        old = self.item("a.mp4")["id"]
        self.replace("a.mp4", b"x" * 500_000)
        self.scan()
        kinds = {hold["kind"] for hold in self.end(old)["earlier_hold"]["holds"]}
        self.assertEqual(kinds, {"choice", "favorite", "project_hold", "range_hold"})
        self.end(old, "--apply")
        self.assertEqual(self.held(), set())
        row = self.report("history", old)["history"][0]
        self.assertEqual(len(row["data"]["ranges"]), 1)

    def test_deleted_and_reused_name(self):
        self.scan()
        self.decide("a.mp4", "--keep")
        old = self.item("a.mp4")["id"]
        (self.root / "a.mp4").unlink()
        self.scan()
        text = self.terminal("tag", "release", old, "--earlier")
        self.assertIn("No file is at this path now.", text)
        self.assertIn(COMES_BACK, text)
        self.assertIn("The last scan did not list a clip at this path.", text)
        (self.root / "a.mp4").write_bytes(b"a new recording")
        self.assertEqual(self.end(old)["earlier_hold"]["file"], "changed")
        self.scan()
        self.assertEqual(self.held(), {"a.mp4"})
        self.assertIn("Earlier file at 'a.mp4' · Keep", self.reject(code=2))
        self.end(old, "--apply")
        self.reject()

    def test_no_hold_ends_by_itself(self):
        old = self.replaced(*HOLDS["keep"])
        for number in range(2):
            self.other_number()
            self.scan("--confirm-root")
            self.scan()
            self.assertEqual(self.held(), {"a.mp4"}, number)
        self.act("a.mp4", *HOLDS["favorite"])
        self.act("a.mp4", "tag", "add", "--no-favorite")
        self.assertEqual(self.held(), {"a.mp4"})
        self.assertEqual(self.end(old)["earlier_hold"]["file"], "changed")

    def test_release_stays_after_scans_and_a_returning_device_number(self):
        old = self.replaced(*HOLDS["keep"])
        for number in range(3):
            if number == 1:
                self.end(self.report("history")["earlier"][0]["release_id"], "--apply")
            self.assertEqual(self.held(), set() if number else {"a.mp4"})
            for args in ([], ["--confirm-root"], ["--confirm-root"]):
                if args:
                    self.other_number()
                self.scan(*args)
                self.assertEqual(self.held(), set() if number else {"a.mp4"})
        self.assertIn(old, [row["id"] for row in self.report("history")["earlier"]])
        self.reject()

    def two_versions(self, first, second):
        """Set holds on two versions of one recording that no scan has joined."""
        self.scan()
        self.durations()
        self.act("a.mp4", *first)
        self.other_number()
        old = self.item("a.mp4")["id"]
        self.unread("--confirm-root")
        self.durations()
        self.act("a.mp4", *second)
        self.assertNotEqual(self.item("a.mp4")["id"], old)
        return old

    def test_same_recording_needs_a_scan_and_no_release(self):
        """The hold is still valid for this file. A scan moves it to the clip in the list."""
        old = self.two_versions(HOLDS["keep"], HOLDS["favorite"])
        text = self.refused(old)
        self.assertIn("is still the recording with this hold. Scan the volume again", text)
        self.scan()
        data = self.item("a.mp4")["data"]
        self.assertEqual((data["choice"], data["favorite"]), ("keep", True))

    def test_release_leaves_the_same_hold_of_the_listed_clip(self):
        """A release says something about one version only, also after a scan joins the two."""
        for name, action in HOLDS.items():
            with self.subTest(name):
                old = self.two_versions(action, action)
                with patch.object(holds, "compare", return_value="changed"):
                    self.end(old, "--apply")
                for args in ([], ["--confirm-root"], []):
                    if args:
                        self.other_number()
                    self.scan(*args)
                    self.assertEqual(self.held(), {"a.mp4"})
                    self.assertTrue(versions.held(versions.split(self.item("a.mp4")["data"])))
                for file in ("review.sqlite", "label-record.sqlite", "catalog.sqlite"):
                    (self.home / file).unlink()

    def test_earlier_version_of_the_same_clip(self):
        """The listed clip shows Later, so the older Keep stays behind and blocks the path."""
        self.two_versions(HOLDS["keep"], HOLDS["later"])
        self.scan()
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "later")
        (row,) = self.report("history")["earlier"]
        self.decide("a.mp4", "--undecided")
        text = self.reject(code=2)
        self.assertIn("Earlier version of 'a.mp4' · Keep, set ", text)
        self.assertIn(f"tag release {row['release_id']} --earlier", text)
        text = self.terminal("tag", "release", row["release_id"], "--earlier")
        self.assertIn("The clip in the list is the same recording", text)
        self.end(row["release_id"], "--apply")
        self.assertEqual(self.held(), set())
        for args in ([], ["--confirm-root"], ["--confirm-root"]):
            if args:
                self.other_number()
            self.scan(*args)
            self.assertEqual(self.held(), set())
            self.assertEqual(self.item("a.mp4")["data"]["choice"], "undecided")
        self.reject()

    def test_hold_that_a_scan_put_on_another_version(self):
        """The drive returns with the first number. The first clip is listed again, with Later."""
        self.two_versions(HOLDS["keep"], HOLDS["later"])
        self.scan()
        self.other_number()
        self.scan("--confirm-root")
        before = self.report("history")["earlier"]
        (row,) = before
        listed = self.item("a.mp4")["id"]
        # The list names the version that a person marked. The hold itself is on the other one.
        self.assertEqual((row["id"], row["data"]["choice"]), (listed, "keep"))
        self.assertNotEqual(row["release_id"], listed)
        self.assertIn("is the clip in the list", self.refused(listed))
        batch = self.end(row["release_id"], "--apply")["batch"]
        self.assertEqual(self.report("history")["earlier"], [])
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "later")
        self.report("tag", "undo", batch, "--apply")
        self.assertEqual(self.report("history")["earlier"], before)
        self.end(row["release_id"], "--apply")
        self.decide("a.mp4", "--undecided")
        self.scan()
        self.assertEqual(self.held(), set())

    def test_refusal_names_the_hold_of_the_listed_clip_too(self):
        old = self.replaced()
        self.decide("a.mp4", "--keep")
        text = self.reject(code=2)
        self.assertIn("The clip in the list has a hold, and so does another version:", text)
        self.assertIn(f"tag release {old} --earlier", text)
        self.end(old, "--apply")
        text = self.reject(code=2)
        self.assertIn("protects this path.", text)
        self.assertNotIn("--earlier", text)

    def test_hold_of_the_listed_clip_does_not_end_this_way(self):
        self.scan()
        self.durations()
        for action in (
            HOLDS["keep"],
            HOLDS["favorite"],
            HOLDS["project hold"],
            HOLDS["saved range"],
        ):
            self.act("a.mp4", *action)
        uid = self.item("a.mp4")["id"]
        text = self.refused(uid)
        self.assertIn("is the clip in the list at 'a.mp4'", text)
        commands = [
            line.split()[1:] for line in text.splitlines() if line.startswith("  pyvidsort")
        ]
        self.assertEqual(len(commands), 4)
        for command in commands:
            self.report(*command)
        self.assertEqual(self.held(), set())

    def test_undo_sets_the_hold_again(self):
        old = self.replaced(*HOLDS["protected"])
        batch = self.end(old, "--apply")["batch"]
        self.scan()
        self.report("tag", "undo", batch)
        self.assertEqual(self.held(), set())
        # This only adds a hold, so it works without the drive.
        self.root.rename(self.base / "away")
        text = self.terminal("tag", "undo", batch, "--apply")
        self.assertIn("Holds again: Protected, set 20", text)
        self.assertIn(f"pyvidsort tag release {old} --earlier", text)
        self.assertEqual(self.held(), {"a.mp4"})
        self.assertIn("Connect the drive of volume 'SHOOT'", self.refused(old))
        (self.base / "away").rename(self.root)
        self.scan()
        self.assertEqual(self.held(), {"a.mp4"})
        (row,) = self.report("history")["earlier"]
        self.assertEqual((row["id"], row["release_id"]), (old, old))
        # The undo is a change like another one.
        again = self.report("history", old)["history"][0]["batch"]
        self.report("tag", "undo", batch, "--apply", code=2)
        self.report("tag", "undo", again, "--apply", code=2)
        self.end(old, "--apply")
        self.assertEqual(self.held(), set())

    def test_undo_after_a_scan_that_moved_the_rest(self):
        """The release ended a hold in doubt. Then a scan finds that it is the same recording."""
        old = self.two_versions(HOLDS["keep"], ("tag", "add", "--rating", "3"))
        self.other_number()
        with patch.object(versions, "compare", side_effect=OSError("cannot read")):
            self.scan("--confirm-root")
        self.other_number()
        self.unread("--confirm-root")
        with patch.object(holds, "compare", return_value="unchecked"):
            text = self.terminal("tag", "release", old, "--earlier")
            self.assertIn("It can be this recording or a copy of it. Look at it before", text)
            batch = self.end(old, "--apply")["batch"]
        self.assertEqual(self.held(), set())
        self.report("tag", "undo", batch, "--apply")
        self.assertEqual(self.held(), {"a.mp4"})
        self.scan()
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "keep")

    def test_release_needs_the_drive_and_a_finished_scan(self):
        old = self.replaced()
        self.sql("UPDATE roots SET complete=0", name="catalog.sqlite")
        self.assertIn("finish a scan first", self.refused(old))
        self.scan()
        self.root.rename(self.base / "away")
        self.assertIn("its hold stays", self.refused(old))
        (self.base / "away").rename(self.root)
        self.sql("DELETE FROM roots", name="catalog.sqlite")
        self.assertIn("Connect the drive", self.refused(old))

    def test_release_needs_the_file_of_the_last_scan(self):
        old = self.replaced()
        (self.root / "a.mp4").chmod(0o600)
        self.assertIn("changed after the last scan. Scan the volume again", self.refused(old))
        (self.root / "a.mp4").unlink()
        self.assertIn("changed after the last scan", self.refused(old))
        self.scan()
        with (
            patch.object(holds, "on_disk", return_value=("a.mp4", "[1, 2, 3, 4, 5, 1]")),
            patch.object(holds, "compare", side_effect=PermissionError(13, "denied")),
        ):
            self.assertIn("Could not read the file at 'a.mp4'", self.refused(old))
        self.end(old, "--apply")

    def test_file_that_the_last_scan_did_not_list(self):
        folder = self.root / "day1"
        folder.mkdir()
        (self.root / "a.mp4").rename(folder / "a.mp4")
        self.scan("-r")
        self.decide("day1/a.mp4", "--keep")
        old = self.item("day1/a.mp4")["id"]
        self.scan("-r", "--exclude", "day1")
        self.assertIn("is still the recording with this hold", self.refused(old))
        (folder / "a.mp4").write_bytes(b"another recording")
        text = self.terminal("tag", "release", old, "--earlier")
        self.assertIn("has changed or is another recording", text)
        self.assertIn("The last scan did not list a clip at this path.", text)

    def test_usage(self):
        old = self.replaced()
        other = self.item("b.mp4")["id"]
        listing = self.base / "list.txt"
        listing.write_text("a.mp4\n")
        for args in (
            ("release", old, other, "--earlier"),
            ("release", "--earlier"),
            ("release", old, "--earlier", "--volume", "SHOOT"),
            ("release", old, "--earlier", "--favorite"),
            ("release", old, "--earlier", "--rating", "0"),
            ("release", old, "--earlier", "--in", "0"),
            ("add", old, "--earlier"),
            ("merge", old, "--earlier"),
            ("undo", old, "--earlier"),
            ("release", "--earlier", "--volume", "SHOOT", "--paths-from", listing),
        ):
            with self.subTest(args):
                text = self.report("tag", *args, "--apply", code=2)["errors"][0]["error"]
                self.assertIn("Use tag release CLIP --earlier with one clip ID", text)
        self.assertIn("No saved label has this clip ID", self.refused("0" * 24))
        self.assertEqual(self.held(), {"a.mp4"})

    def test_other_commands_point_to_the_release(self):
        old = self.replaced()
        for args in (("decide", old, "--undecided"), ("tag", "release", old, "--apply")):
            (error,) = self.report(*args, code=2)["errors"]
            self.assertIn("Search again.", error["error"])
            self.assertIn(f"pyvidsort tag release {old} --earlier", error["error"])
        self.end(old, "--apply")
        (error,) = self.report("decide", old, "--undecided", code=2)["errors"]
        self.assertTrue(error["error"].endswith("Search again."))
        self.assertEqual(self.held(), set())

    def test_untrusted_names_are_printable_and_short(self):
        name = "\x1b[31m\u202e\n" + "n" * 200 + ".mp4"
        (self.root / name).write_bytes(b"first recording")
        self.scan()
        self.act(name, "tag", "add", "--project", "\u202e" + "p" * 240, "--project-hold")
        old = self.item(name)["id"]
        (self.root / name).write_bytes(b"another recording")
        self.scan()
        refusal = self.reject(name, code=2)
        for text in (
            refusal,
            self.terminal("tag", "release", old, "--earlier"),
            self.terminal("tag", "release", old, "--earlier", "--apply"),
        ):
            self.assertIn("nnn.mp4'", text)
            self.assertTrue(all(line.isprintable() for line in text.splitlines()), text)
        lines = refusal.splitlines()
        self.assertLess(max(map(len, lines)), 400)
        self.assertIn("…", refusal)

    def test_long_list_of_holds_is_short(self):
        self.scan()
        for number in range(5):
            self.decide("a.mp4", "--later")
            (self.root / "a.mp4").write_bytes(b"%d" % number * 1000)
            self.scan()
        text = self.reject(code=2)
        self.assertEqual(text.count("--earlier"), 3)
        self.assertIn("\n  2 more.\n", text)
        for left in range(4, -1, -1):
            row = self.report("history")["earlier"][0]
            self.assertEqual(
                self.end(row["release_id"])["earlier_hold"]["other_holds"].__len__(), left
            )
            self.assertEqual(self.held(), {"a.mp4"})
            self.end(row["release_id"], "--apply")
        self.assertEqual(self.held(), set())

    def test_newest_hold_of_several_names_comes_first(self):
        """Two names that differ only in case can both have a hold."""
        self.scan()
        for path in ("a.mp4", "b.mp4", "a.mp4"):
            with self.subTest(path):
                self.decide(path, "--undecided")
                self.decide(path, "--later")
                with closing(sqlite3.connect(self.home / "catalog.sqlite")) as index:
                    index.row_factory = sqlite3.Row
                    with library.connect(self.home) as db:
                        found = holds.holders(index, db, "SHOOT", "a.mp4", "b.mp4")
                self.assertEqual(found[0]["path"], path)

    def test_refusal_stands_without_its_details(self):
        self.replaced()
        with patch.object(holds, "holders", side_effect=ValueError("damaged")):
            text = self.reject(code=2)
        self.assertTrue(text.endswith("protects this path."), text)

    def test_accents_in_the_other_form(self):
        self.scan()
        (self.root / "Caf\u00e9.mp4").write_bytes(b"first")
        self.scan()
        self.decide("Caf\u00e9.mp4", "--keep")
        old = self.item("Caf\u00e9.mp4")["id"]
        (self.root / "Caf\u00e9.mp4").unlink()
        (self.root / "Cafe\u0301.mp4").write_bytes(b"second")
        self.scan()
        (path,) = [i["path"] for i in self.report("find")["items"] if i["path"].startswith("Caf")]
        self.assertIn(f"tag release {old} --earlier", self.reject(path, code=2))
        self.assertTrue(self.end(old)["earlier_hold"]["current_id"])
        self.end(old, "--apply")
        self.reject(path)

    def saved(self):
        return self.sql("SELECT * FROM library"), self.sql("SELECT * FROM changes")

    def damage(self, column, value, path="b.mp4"):
        sql = f"UPDATE clips SET {column}=? WHERE path=?"
        self.sql(sql, value, path, name="catalog.sqlite")

    def test_damaged_entry_in_the_list_keeps_the_hold(self):
        """A damaged entry can be the file with this hold. A scan repairs it."""
        old = self.replaced(*HOLDS["keep"])
        for path in ("a.mp4", "b.mp4"):
            self.scan()
            for value in DAMAGED["stamp"]:
                with self.subTest(path=path, value=repr(value)[:60]):
                    self.damage("stamp", value, path)
                    text = self.refused(old)
                    self.assertIn(f"damaged entry for '{path}'", text)
                    self.assertIn("Scan volume 'SHOOT' again. The hold stays.", text)
                    self.end(old, code=2)
        self.scan()
        for column in DAMAGED.keys() - {"stamp"}:
            for value in DAMAGED[column]:
                with self.subTest(column=column, value=repr(value)[:60]):
                    self.damage(column, value)
                    batch = self.end(old, "--apply")["batch"]
                    self.assertEqual(self.held(), set())
                    self.report("tag", "undo", batch, "--apply")
                    self.assertEqual(self.held(), {"a.mp4"})

    def test_damaged_state_of_the_hold(self):
        """No scan can repair it, so a person can still end the hold. The preview says it."""
        old = self.replaced(*HOLDS["keep"])
        saved = self.sql("SELECT stamp, sample FROM versions WHERE id=?", old)[0]
        for column, values in (("stamp", (None, *DAMAGED["stamp"])), ("sample", (None, *ANY))):
            for value in values:
                with self.subTest(column=column, value=repr(value)[:60]):
                    sql = "UPDATE versions SET stamp=?, sample=? WHERE id=?"
                    self.sql(sql, *saved, old)
                    self.sql(f"UPDATE versions SET {column}=? WHERE id=?", value, old)
                    self.scan()
                    self.assertEqual(self.held(), {"a.mp4"})
                    text = self.terminal("tag", "release", old, "--earlier")
                    if column == "stamp":
                        self.assertIn("cannot tell whether the file at this path is the same", text)
                        self.assertIn("is in the list under another path", text)
                        self.assertIn(
                            f"decide {self.item('a.mp4')['id']} --keep{self.place}\n", text
                        )
                    text = self.terminal("tag", "release", old, "--earlier", "--apply")
                    self.assertEqual(self.held(), set())
                    self.report("tag", "undo", text.split()[2], "--apply")
                    self.assertEqual(self.held(), {"a.mp4"})

    def test_damaged_entry_of_the_held_clip_itself(self):
        """The hold is on the clip in the list. No text may call it a hold of an earlier file."""
        self.scan()
        self.decide("b.mp4", "--keep")
        uid = self.item("b.mp4")["id"]
        for value in DAMAGED["stamp"]:
            with self.subTest(repr(value)[:60]):
                self.damage("stamp", value)
                with self.assertRaises(Stale) as caught:
                    library.check_hold(self.home, "SHOOT", "b.mp4")
                refused = self.report("decide", uid, "--undecided", code=2)["errors"][0]["error"]
                for text in (str(caught.exception), refused, self.refused(uid)):
                    self.assertIn("damaged entry for 'b.mp4'", text)
                    self.assertNotIn("--earlier", text)
        # The volume has no other hold, but the question can be about any label.
        self.tag("c.mp4")
        self.assertIn("damaged entry for 'b.mp4'", self.refused(self.item("c.mp4")["id"]))

    def test_nothing_fails_after_the_change(self):
        old = self.replaced(*HOLDS["keep"])
        broken = {"side_effect": ValueError("broken")}
        for name in ("on_disk", "compare", "is_copy", "other_path", "quarantined", "is_held"):
            with self.subTest(name), patch.object(holds, name, **broken):
                self.assertIn("broken", self.refused(old))
        with patch.object(library, "outcome", **broken):
            self.assertIn("broken", self.refused(old))
        batch = self.end(old, "--apply")["batch"]
        before = self.saved()
        for name in ("holds", "history"):
            with self.subTest(undo=name), patch.object(holds, name, **broken):
                self.report("tag", "undo", batch, "--apply", code=2)
                self.assertEqual(self.saved(), before)
        with patch.object(library, "outcome", **broken):
            self.report("decide", self.item("a.mp4")["id"], "--keep", code=2)
            self.assertEqual(self.saved(), before)

    def test_renamed_clip_needs_its_own_hold(self):
        """A hold stays with its path. The preview must not promise more."""
        self.scan()
        self.decide("a.mp4", "--keep")
        old = self.item("a.mp4")["id"]
        (self.root / "a.mp4").rename(self.root / "z.mp4")
        (self.root / "a.mp4").write_bytes(b"another recording")
        self.scan()
        uid = self.item("z.mp4")["id"]
        text = self.terminal("tag", "release", old, "--earlier")
        self.assertIn("The same file is in the list as 'z.mp4'. A hold stays with its path", text)
        self.assertIn("do not rely on this one there", text)
        command = f"pyvidsort decide {uid} --keep"
        self.assertIn(
            f"If you need that clip, first give it its own hold: {command}{self.place}\n", text
        )
        # The hold that is still active does not protect the clip under the other name.
        self.reject("z.mp4")
        self.terminal(*command.split()[1:])
        self.assertIn("protects this path", self.reject("z.mp4", code=2))
        text = self.terminal("tag", "release", old, "--earlier", "--apply")
        self.assertIn("That clip has its own hold, which stays.", text)
        self.assertNotIn(command, text)
        self.assertEqual(self.held(), {"z.mp4"})
        self.assertIn("protects this path", self.reject("z.mp4", code=2))

    def test_second_card_with_the_same_name(self):
        """The first card comes back after the release. The preview says so before."""
        self.scan()
        self.decide("a.mp4", "--keep")
        old, first = self.item("a.mp4")["id"], self.base / "first card"
        self.root.rename(first)
        self.root.mkdir()
        (self.root / "a.mp4").write_bytes(b"a recording on the second card")
        self.scan("--confirm-root")
        text = self.terminal("tag", "release", old, "--earlier")
        self.assertIn("has changed or is another recording", text)
        self.assertIn(COMES_BACK, text)
        self.end(old, "--apply")
        self.root.rename(self.base / "second card")
        first.rename(self.root)
        self.scan("--confirm-root")
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "undecided")
        self.reject()

    def test_held_clip_in_quarantine(self):
        """Another file has the path now. The hold still blocks the purge of the first one."""
        old = self.replaced(*HOLDS["keep"])
        batch = self.end(old, "--apply")["batch"]
        self.reject()
        plan = self.base / "plan.json"
        self.report("plan", "--volume", "SHOOT", "--clip", "a.mp4", "--out", plan)
        self.approve("quarantine", "--plan", plan, "--apply")
        (entry,) = self.report("restore", "--volume", "SHOOT")["entries"]
        self.report("tag", "undo", batch, "--apply")
        (self.root / "a.mp4").write_bytes(b"a new recording")
        self.scan()
        release = "tag", "release", old, "--earlier"
        text = self.terminal(*release)
        self.assertIn("has changed or is another recording", text)
        self.assertIn(COMES_BACK, text)
        self.assertIn(f"In quarantine from this path: {entry['id']}. Holds at this path also", text)
        self.assertNotIn("journal is damaged", text)
        text = self.terminal("purge", entry["id"], "--volume", "SHOOT", code=1)
        self.assertIn("protects this path", text)
        # An entry can be damaged. Then nobody knows its path.
        journal = {"name": "cleanup.sqlite"}
        (data,) = self.sql("SELECT data FROM operations", **journal)[0]
        for value in ("garbage", "5", "{}", b"\xff", data.replace('"a.mp4"', "5")):
            with self.subTest(value[:20]):
                self.sql("UPDATE operations SET data=?", value, **journal)
                text = self.terminal(*release)
                self.assertIn("journal is damaged, so pyvidsort cannot tell whether", text)
        # The entry of another clip says nothing about this one.
        self.sql("UPDATE operations SET data=?", data.replace('"a.mp4"', '"b.mp4"'), **journal)
        text = self.terminal(*release)
        self.assertNotIn("In quarantine", text)
        self.assertNotIn("journal is damaged", text)
        self.sql("UPDATE operations SET data=?", data, **journal)
        connect = partial(sqlite3.connect, timeout=0)
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as other:
            other.execute("BEGIN EXCLUSIVE")
            with patch.object(sqlite3, "connect", connect):
                text = self.refused(old)
            self.assertIn("Another program uses the recovery journal", text)
            self.assertIn("Try again. The hold stays.", text)
        # A finished entry has no file in quarantine.
        self.sql("UPDATE operations SET data=replace(data, 'applied', 'restored')", **journal)
        text = self.terminal(*release)
        self.assertNotIn("In quarantine", text)
        self.assertNotIn("journal is damaged", text)
        (self.home / "cleanup.sqlite").write_bytes(b"no database" * 100)
        self.assertIn("journal is damaged", self.terminal(*release))

    def test_new_case_of_a_name(self):
        """A drive that ignores case finds the clip under both names. The named step must work."""
        for number, (first, second) in enumerate(
            (("one/c1.mp4", "one/C1.MP4"), ("two/c2.mp4", "TWO/c2.mp4"))
        ):
            with self.subTest(second):
                (self.root / first).parent.mkdir()
                (self.root / first).write_bytes(first.encode() * 5000)
                self.scan("-r")
                self.durations()
                self.decide(first, "--keep")
                old = self.item(first)["id"]
                if number:
                    (self.root / "two").rename(self.root / "TWO")
                else:
                    (self.root / first).rename(self.root / second)
                ignores = (self.root / first).exists()
                if ignores:
                    # The held clip is there under the new name, and the list does not have it.
                    self.scan("-r", "--exclude", second.split("/")[0])
                    text = self.refused(old)
                    self.assertIn(f"The file at '{second}' is not in the list of the last", text)
                self.scan("-r")
                self.durations()
                plan = self.base / "plan.json"
                make = ("plan", "--volume", "SHOOT", "--clip", second, "--out", plan)
                blocked = ignores or bool(number)
                if ignores:
                    text = self.reject(second, code=2)
                else:
                    self.reject(second)
                    text = self.terminal(*make, code=2 * blocked)
                command = f"pyvidsort tag release {old} --earlier"
                self.assertEqual(command in text, blocked)
                text = self.terminal(*command.split()[1:])
                uid = self.item(second)["id"]
                self.assertIn(f"pyvidsort decide {uid} --keep{self.place}\n", text)
                if ignores:
                    self.assertIn("The clip in the list is the same recording.", text)
                    self.assertIn(f"Clip in the list: {uid} '{second}'\n", text)
                else:
                    self.assertIn(f"The same file is in the list as '{second}'.", text)
                self.end(old, "--apply")
                plan.unlink(missing_ok=True)
                self.reject(second)
                self.terminal(*make)
                plan.unlink()

    def released(self, first, second):
        """Hold a clip, give it a name in another case and end the hold. Return the undo ID."""
        (self.root / first).parent.mkdir(exist_ok=True)
        (self.root / first).write_bytes(first.encode() * 5000)
        self.scan("-r")
        self.durations()
        self.decide(first, "--keep")
        self.old = self.item(first)["id"]
        folder, name = os.path.split(second)
        if os.path.dirname(first) != folder:
            (self.root / first).parent.rename(self.root / folder)
        (self.root / folder / os.path.basename(first)).rename(self.root / second)
        shutil.copy(self.root / second, self.root / f"copy of {name}")
        self.scan("-r")
        self.durations()
        self.plan = self.base / "plan.json"
        self.plan.unlink(missing_ok=True)
        return self.end(self.old, "--apply")["batch"]

    def freeze(self, path, code=0):
        args = "--volume", "SHOOT", "--clip", path, "--out", self.plan
        return self.terminal("plan", *args, code=code)

    def test_hold_in_another_case_blocks_a_purge(self):
        """The clip is in quarantine when the undo sets the hold on the old spelling again.

        On a drive that respects case, a new name of the folder leaves the file as it was. The
        hold then still names exactly this recording, so a purge refuses it, as a plan does. A new
        name of the file changes its state. Then the hold counts only where both names lead to it.
        """
        for first, second in (
            ("d1.mp4", "D1.MP4"),
            ("one/d2.mp4", "ONE/d2.mp4"),
            ("two/d3.mp4", "TWO/D3.mp4"),
            ("three/d4.mp4", "three/D4.mp4"),
            ("old/d5.mp4", "new/d5.mp4"),
        ):
            with self.subTest(second):
                batch = self.released(first, second)
                counts = (self.root / first).exists()
                self.reject(second)
                self.freeze(second)
                self.approve("quarantine", "--plan", self.plan, "--apply")
                (entry,) = self.report("restore", "--volume", "SHOOT")["entries"]
                self.report("tag", "undo", batch, "--apply")
                if first.startswith("three") and not counts:
                    # The folder is empty. On Linux nobody can tell how it treats case.
                    counts = catalog.ignores_case(self.root / "three") is None
                    self.assertEqual(counts, not hasattr(os, "chflags"))
                purge = "purge", entry["id"], "--volume", "SHOOT"
                exact = first.startswith(("one", "old")) and not counts
                text = self.terminal(*purge, code=int(counts or exact))
                self.assertEqual(f"tag release {self.old} --earlier" in text, counts or exact)
                self.assertEqual(f"'{second}' is the same file as '{first}'" in text, exact)
                text = self.terminal("tag", "release", self.old, "--earlier")
                self.assertEqual(f"In quarantine from this path: {entry['id']}." in text, counts)
                same = f"The same recording is in quarantine from '{second}': {entry['id']}. This"
                self.assertEqual(same in text, exact)
                self.end(self.old, "--apply")
                self.approve(*purge, "--apply")
                self.assertEqual(self.report("restore", "--volume", "SHOOT")["entries"], [])

    def test_hold_in_another_case_blocks_each_step_before(self):
        batch = self.released("d.mp4", "D.MP4")
        counts = (self.root / "d.mp4").exists()
        command = f"tag release {self.old} --earlier"
        self.report("tag", "undo", batch, "--apply")
        if counts:
            self.assertIn(command, self.reject("D.MP4", code=2))
        batch = self.end(self.old, "--apply")["batch"]
        self.reject("D.MP4")
        self.report("tag", "undo", batch, "--apply")
        self.assertEqual(command in self.freeze("D.MP4", code=2 * counts), counts)
        batch = self.end(self.old, "--apply")["batch"]
        self.plan.unlink(missing_ok=True)
        self.freeze("D.MP4")
        self.report("tag", "undo", batch, "--apply")
        # Any new decision makes the plan old. Only the hold names the command.
        text = self.terminal("quarantine", "--plan", self.plan, code=2)
        self.assertEqual(command in text, counts)

    def test_file_that_is_replaced_during_the_check_does_not_end_a_hold(self):
        """Another program puts a new file under the name between the two looks at it."""
        with (
            patch.object(catalog.sys, "platform", "darwin"),
            patch.object(os, "pathconf", return_value=0),
            patch.object(os.path, "samestat", return_value=False),
        ):
            self.assertIs(catalog.ignores_case(self.root), True)
            self.assertTrue(catalog.same_place(self.root, "a.mp4", "A.MP4"))

    def test_hold_counts_if_nobody_can_tell_how_the_drive_treats_case(self):
        self.scan()
        self.decide("b.mp4", "--keep")
        check = partial(library.check_hold, self.home, "SHOOT")
        for answer, counts in ((True, True), (None, True), (False, False)):
            with self.subTest(answer), patch.object(catalog, "ignores_case", return_value=answer):
                for path in ("B.MP4", "b.MP4"):
                    if counts:
                        self.assertRaisesRegex(Stale, "protects this path", check, path)
                    else:
                        check(path)
                self.assertRaises(Stale, check, "b.mp4")
                for path in ("c.mp4", "day/b.mp4", "b.mp4/b.mp4"):
                    check(path)
        # The catalog names the folder of the volume.
        (self.home / "catalog.sqlite").write_bytes(b"no database" * 100)
        self.assertRaisesRegex(Stale, "protects this path", check, "B.MP4")
        (self.home / "catalog.sqlite").unlink()
        self.assertRaisesRegex(Stale, "protects this path", check, "B.MP4")

    def test_how_a_folder_treats_case(self):
        ignores = (self.root / "A.MP4").exists()
        self.assertIs(catalog.ignores_case(self.root), ignores)
        self.assertIsNone(catalog.ignores_case(self.root / "missing"))
        folder = self.root / "123"
        folder.mkdir()
        # macOS answers for an empty folder. Linux does not.
        empty = ignores if hasattr(os, "chflags") else None
        self.assertIs(catalog.ignores_case(folder), empty)
        (folder / "456").touch()
        self.assertIs(catalog.ignores_case(folder), empty)
        (folder / "a.mp4").touch()
        self.assertIs(catalog.ignores_case(folder), ignores)
        if not ignores:
            # Two files are no sign of a drive that ignores case.
            (folder / "A.MP4").touch()
            self.assertIs(catalog.ignores_case(folder), False)
        for first, second, equal in (
            ("day/a.mp4", "DAY/A.mp4", ignores),
            ("day/Caf\u00e9.mp4", "day/Cafe\u0301.mp4", True),
            ("day/a.mp4", "day/b.mp4", False),
            ("day/a.mp4", "day", False),
            ("day", "day/a.mp4", False),
        ):
            self.assertIs(catalog.same_place(self.root, first, second), equal, (first, second))
        # An error is no answer. It must not look like a missing file. Without reading a file,
        # macOS can still say that the drive ignores case.
        error = OSError(5, "Input/output error")
        with patch.object(Path, "lstat", side_effect=error):
            self.assertIs(catalog.ignores_case(folder), empty or None)
            with patch.object(os, "pathconf", side_effect=error):
                self.assertIsNone(catalog.ignores_case(folder))
        # A name that disappears during the check is no answer.
        with patch.object(os, "listdir", return_value=["gone.mp4"]):
            self.assertIs(catalog.ignores_case(folder), empty)

    def test_folder_with_a_new_case_after_the_scan(self):
        """The file has not changed, but the list has its old path."""
        (self.root / "day").mkdir()
        (self.root / "a.mp4").rename(self.root / "day" / "a.mp4")
        self.scan("-r")
        self.decide("day/a.mp4", "--keep")
        old = self.item("day/a.mp4")["id"]
        (self.root / "day" / "a.mp4").write_bytes(b"another recording")
        self.scan("-r")
        (self.root / "day").rename(self.root / "DAY")
        self.assertIn("changed after the last scan. Scan the volume again", self.refused(old))

    def test_another_file_with_a_new_case_of_the_name(self):
        """The drive leads from the held name to another recording. The hold can still end."""
        self.scan()
        self.decide("a.mp4", "--keep")
        old = self.item("a.mp4")["id"]
        (self.root / "a.mp4").unlink()
        (self.root / "A.MP4").write_bytes(b"another recording")
        ignores = (self.root / "a.mp4").exists()
        self.scan()
        hold = self.end(old)["earlier_hold"]
        self.assertEqual(hold["file"], "changed" if ignores else "missing")
        self.assertEqual(hold["current_path"], "A.MP4" if ignores else None)
        self.assertIsNone(hold["listed_as"])
        self.end(old, "--apply")
        self.assertEqual(self.held(), set())

    def test_exact_path_on_the_drive(self):
        (self.root / "day").mkdir()
        (self.root / "day" / "c.mp4").write_bytes(b"c")
        (self.root / "link").symlink_to(self.root / "day", target_is_directory=True)
        root = {"path": str(self.root)}
        path, stamp = holds.on_disk(root, "day/c.mp4")
        self.assertEqual((path, bool(stamp)), ("day/c.mp4", True))
        for missing in ("day/d.mp4", "no/c.mp4", "a.mp4/c.mp4", "link/c.mp4"):
            self.assertEqual(holds.on_disk(root, missing), (missing, None))
        ignores = (self.root / "DAY").exists()
        expected = ("day/c.mp4", stamp) if ignores else ("DAY/C.mp4", None)
        self.assertEqual(holds.on_disk(root, "DAY/C.mp4"), expected)

    def test_exact_path_with_similar_names(self):
        """More than one name can look equal. Only the drive knows which one it finds."""
        for name in ("other.mp4", "b2.mp4"):
            (self.root / name).write_bytes(name.encode())
        os.link(self.root / "b2.mp4", self.root / "linked.mp4")
        root = {"path": str(self.root)}
        with (
            patch.object(os, "listdir", return_value=["other.mp4", "linked.mp4"]),
            patch.object(catalog, "side_key", return_value="equal"),
        ):
            self.assertEqual(holds.on_disk(root, "b2.mp4")[0], "linked.mp4")

    def test_exact_path_with_accents_in_the_other_form(self):
        """This is no new name. The path stays as the list has it."""
        composed, decomposed = (unicodedata.normalize(f, "Caf\u00e9.mp4") for f in ("NFC", "NFD"))
        (self.root / composed).write_bytes(b"clip")
        if not (self.root / decomposed).exists():
            os.link(self.root / composed, self.root / decomposed)
        root = {"path": str(self.root)}
        for path, there in ((composed, decomposed), (decomposed, composed)):
            with patch.object(os, "listdir", return_value=[there]):
                found, stamp = holds.on_disk(root, path)
            self.assertEqual((found, bool(stamp)), (path, True))

    def test_equal_parts_of_another_size_are_no_copy(self):
        self.scan()
        (self.root / "a.mp4").write_bytes(bytes(300_000))
        self.scan()
        self.decide("a.mp4", "--keep")
        old = self.item("a.mp4")["id"]
        (self.root / "a.mp4").write_bytes(bytes(400_000))
        self.scan()
        self.assertEqual(self.end(old)["earlier_hold"]["file"], "changed")

    def test_copy_of_the_held_recording(self):
        """A copy from a backup has another number. It is not simply another recording."""
        self.scan()
        self.decide("a.mp4", "--keep")
        old = self.item("a.mp4")["id"]
        copy = self.base / "backup.mp4"
        for keep_time in (True, False):
            with self.subTest(keep_time=keep_time):
                shutil.copy2(self.root / "a.mp4", copy)
                if not keep_time:
                    os.utime(copy, (1_000_000_000, 1_000_000_000))
                os.replace(copy, self.root / "a.mp4")
                self.scan()
                text = self.terminal("tag", "release", old, "--earlier")
                self.assertIn("It can be this recording or a copy of it.", text)
                self.assertNotIn("is another recording", text)
                self.assertIn(COMES_BACK, text)
                self.assertIn(
                    f"pyvidsort decide {self.item('a.mp4')['id']} --keep{self.place}\n", text
                )
        # Other content of the same size is no copy.
        (self.root / "a.mp4").write_bytes(b"x" * (self.root / "a.mp4").stat().st_size)
        self.scan()
        self.assertEqual(self.end(old)["earlier_hold"]["file"], "changed")

    def test_date_of_each_hold(self):
        """The date is that of the last such choice, not of another edit or a release."""
        self.scan()
        for choice in ("--keep", "--undecided", "--keep"):
            self.decide("a.mp4", choice)
        self.act("a.mp4", "tag", "add", "--favorite")
        self.tag("a.mp4")
        old = self.item("a.mp4")["id"]
        self.sql(
            "UPDATE changes SET created='2024-01-0' || revision || ' 10:00:00' WHERE id=?", old
        )
        self.replace("a.mp4", b"x" * 500_000)
        self.scan()
        expected = "Keep, set 2024-01-03 10:00:00 UTC · favorite, set 2024-01-04 10:00:00 UTC"
        self.assertIn(expected, self.reject(code=2))
        batch = self.end(old, "--apply")["batch"]
        self.report("tag", "undo", batch, "--apply")
        self.assertIn(expected, self.reject(code=2))
        text = self.terminal("tag", "release", old, "--earlier")
        for line in expected.split(" · "):
            self.assertIn(f"Ends: {line}\n", text)
        text = self.terminal("history", "--volume", "SHOOT")
        for line in expected.split(" · "):
            self.assertIn(f"Hold: {line}\n", text)


class SecondPathTests(unittest.TestCase):
    """A hold at one path of a file protects the file also at its other path."""

    setUp = test_same_file.SameFileTests.setUp
    start = test_same_file.SameFileTests.start
    invoke = test_same_file.SameFileTests.invoke
    scan = test_same_file.SameFileTests.scan
    decide = test_same_file.SameFileTests.decide
    refusal = test_same_file.SameFileTests.refusal
    set_duration = test_same_file.SameFileTests.set_duration
    real_folder = test_same_file.SameFileTests.real_folder

    def release(self, uid, *args):
        return self.invoke("tag", "release", uid, "--earlier", *args)

    def held_clip(self, path):
        return self.invoke("find", "--volume", "T", "--path", path)["items"][0]["id"]

    def test_folder_that_was_mounted_twice(self):
        self.start()
        self.scan()
        self.set_duration()
        old = self.held_clip("w/b.mp4")
        with self.real_folder():
            self.decide("T", "w/b.mp4", "--protect")
        # Both mounts are there, so this is the hold of a clip in the list.
        self.assertNotIn("--earlier", self.refusal())
        self.link.unlink()
        self.scan()
        self.set_duration()
        text = self.refusal()
        self.assertIn("'v/b.mp4' is the same file as 'w/b.mp4'", text)
        self.assertIn("'w/b.mp4', not in the list of the last scan · Protected, set ", text)
        self.assertIn(f"pyvidsort tag release {old} --earlier", text)
        hold = self.release(old)["earlier_hold"]
        self.assertEqual((hold["file"], hold["listed_as"]), ("missing", "v/b.mp4"))
        self.assertEqual(hold["listed_as_id"], self.held_clip("v/b.mp4"))
        self.assertIn("w/b.mp4", self.refusal())
        self.release(old, "--apply")
        self.assertIsNone(self.refusal())
        # The second mount returns. The hold does not.
        self.link.symlink_to(self.root / "v", target_is_directory=True)
        self.scan()
        self.assertEqual(library.held_paths(self.home, "T"), set())

    def test_renamed_folder(self):
        self.start()
        self.link.unlink()
        self.scan()
        old = self.held_clip("v/b.mp4")
        self.decide("T", "v/b.mp4", "--keep")
        (self.root / "v").rename(self.root / "x")
        self.scan()
        self.assertIn(f"tag release {old} --earlier", self.refusal("x/b.mp4"))
        self.assertEqual(self.release(old)["earlier_hold"]["listed_as"], "x/b.mp4")
        # A scan follows no link, so it would not find the clip at the old path again.
        (self.root / "v").symlink_to(self.root / "x", target_is_directory=True)
        self.assertEqual(self.release(old)["earlier_hold"]["file"], "missing")
        self.release(old, "--apply")
        self.assertIsNone(self.refusal("x/b.mp4"))


class ReplacedChoiceTests(Helpers, unittest.TestCase):
    """A decision on several clips names each choice that it replaces."""

    def project(self):
        """An undecided clip, a Keep and a Later in one list."""
        self.scan()
        self.decide("b.mp4", "--keep", "--reason", "best take")
        self.decide("c.mp4", "--later")
        self.list = self.base / "project.txt"
        self.list.write_text("a.mp4\nb.mp4\nc.mp4\n")
        return ("decide", "--volume", "SHOOT", "--paths-from", self.list)

    def choices(self):
        return [self.item(name)["data"]["choice"] for name in ("a.mp4", "b.mp4", "c.mp4")]

    def test_preview_and_result_name_each_replaced_choice(self):
        command = self.project()
        for option, applied in (("--preview", False), ("--apply", True)):
            with self.subTest(option):
                text = self.terminal(*command, "--protect", option)
                self.assertIn("  keep → protected\n", text)
                self.assertIn("  later → protected\n", text)
                self.assertIn("  undecided → protected\n", text)
                verb = "replaced" if applied else "will be replaced"
                self.assertIn(f"2 existing choices {verb}: 1 keep, 1 later\n", text)
                self.assertEqual(self.choices()[1], "protected" if applied else "keep")
                self.assertIn("pyvidsort tag undo ", text)
                if applied:
                    self.report("tag", "undo", text.split()[2], "--apply")
        self.assertEqual(self.choices(), ["undecided", "keep", "later"])
        report = self.report(*command, "--protect")
        self.assertFalse(report["applied"])
        earlier = {item["path"]: item["earlier_choice"] for item in report["items"]}
        self.assertEqual(earlier, {"a.mp4": "undecided", "b.mp4": "keep", "c.mp4": "later"})
        self.assertEqual(report["replaced_choices"], {"keep": 1, "later": 1})
        named = [(clip["path"], clip["from"], clip["to"]) for clip in report["replaced"]]
        self.assertEqual(named, [("b.mp4", "keep", "protected"), ("c.mp4", "later", "protected")])

    def test_repeat_needs_nothing_more(self):
        command = self.project()
        self.report(*command, "--protect", "--apply")
        report = self.report(*command, "--protect", "--apply")
        self.assertEqual((report["replaced_choices"], report["replaced"]), ({}, []))
        self.assertNotIn("existing choice", self.terminal(*command, "--protect", "--apply"))

    def test_only_undecided(self):
        command = self.project()
        text = self.terminal(*command, "--protect", "--only-undecided")
        self.assertIn("Preview only", text)
        self.assertIn("Left as they are, because they have a choice: 1 keep, 1 later\n", text)
        report = self.report(*command, "--protect", "--only-undecided", "--apply")
        self.assertEqual((report["files"], report["skipped_choices"]), (1, {"keep": 1, "later": 1}))
        self.assertEqual(self.choices(), ["protected", "keep", "later"])
        report = self.report(*command, "--protect", "--only-undecided", "--apply")
        self.assertEqual((report["files"], report["applied"]), (0, False))
        text = self.terminal(*command, "--protect", "--only-undecided", "--apply")
        self.assertIn("Nothing to change\n0 matches\n", text)
        self.assertEqual(self.choices(), ["protected", "keep", "later"])

    def test_only_undecided_still_previews_a_list(self):
        """One clip is left of the list. The command does not save it without --apply."""
        command = self.project()
        self.assertFalse(self.report(*command, "--protect", "--only-undecided")["applied"])
        self.assertEqual(self.choices()[0], "undecided")

    def test_single_clip_names_its_earlier_choice(self):
        self.project()
        text = self.terminal("decide", self.item("b.mp4")["id"], "--later")
        self.assertIn("  keep → later\n1 existing choice replaced: 1 keep\n", text)

    def test_many_clips_have_counts_and_a_short_list(self):
        names = [f"n{number:02}.mp4" for number in range(30)]
        for name in names:
            (self.root / name).write_bytes(name.encode() * 10)
        self.scan()
        listing = self.base / "all.txt"
        listing.write_text("\n".join(names))
        command = ("decide", "--volume", "SHOOT", "--paths-from", listing)
        self.report(*command, "--later", "--apply")
        self.decide("n29.mp4", "--protect")
        self.decide("n28.mp4", "--keep")
        report = self.report(*command, "--undecided")
        self.assertEqual(report["replaced_choices"], {"later": 28, "protected": 1, "keep": 1})
        self.assertEqual(len(report["replaced"]), library.LISTED)
        # The list is cut, so it starts with the choices that protect a clip for good.
        self.assertEqual([c["path"] for c in report["replaced"][:2]], ["n29.mp4", "n28.mp4"])
        text = self.terminal(*command, "--undecided")
        summary = text[text.index("30 existing choices") :]
        self.assertIn(
            "30 existing choices will be replaced: 1 keep, 28 later, 1 protected\n", summary
        )
        self.assertIn("'n29.mp4' protected → undecided\n", summary)
        self.assertIn("\n  10 more\n", summary)
        redacted = self.terminal(*command, "--undecided", "--redact")
        self.assertEqual(json.loads(redacted)["replaced_choices"], report["replaced_choices"])
        self.assertNotIn("n29.mp4", redacted)


if __name__ == "__main__":
    unittest.main()
