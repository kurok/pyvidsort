"""A purge must find the protection of a clip that was saved under another path of its file."""

import io
import itertools
import json
import os
import re
import shutil
import sqlite3
import unicodedata
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, library, purge, quarantine, visual
from pyvidsort.cleanup import Cleanup
from pyvidsort.holds import describe_release
from pyvidsort.purge import Purge
from pyvidsort.review import CleanupGuards, Session, Stale
from pyvidsort.web_plans import Basket
from tests import test_same_file
from tests.test_purge import confirmation

WARNING = "If you reject it again after that, this protection can be lost."
# The commands of the guide that take back each hold.
TAKE_BACK = {
    "protected": ("decide", "--undecided"),
    "kept": ("decide", "--undecided"),
    "later": ("decide", "--undecided"),
    "favorite": ("tag", "add", "--no-favorite"),
    "project hold": ("tag", "add", "--no-project-hold"),
    "saved range": ("tag", "release", "--apply"),
}


def as_saved_before(entry):
    """Return a journal entry as an earlier version saved it, without the states of the file."""
    entry = {k: v for k, v in entry.items() if k not in ("stamp", "stored_stamp")}
    if "purge" in entry:
        entry["purge"] = {k: v for k, v in entry["purge"].items() if k != "stamp"}
    return entry


class OtherPathTests(unittest.TestCase):
    """T has the folder v. The link w, or one link in it, stands for a second mount."""

    setUp = test_same_file.SameFileTests.setUp
    start = test_same_file.SameFileTests.start
    scan = test_same_file.SameFileTests.scan
    scan_before = test_same_file.SameFileTests.scan_before
    decided = test_same_file.SameFileTests.decided
    real_folder = test_same_file.SameFileTests.real_folder
    set_duration = test_same_file.SameFileTests.set_duration
    protections = test_same_file.SameFileTests.protections
    freeze = test_same_file.SameFileTests.freeze
    quarantine = test_same_file.SameFileTests.quarantine
    mark = test_same_file.SameFileTests.mark
    decide = test_same_file.SameFileTests.decide
    tag = test_same_file.SameFileTests.tag
    invoke = test_same_file.SameFileTests.invoke
    approve = test_same_file.SameFileTests.approve

    def kinds(self, path="w/b.mp4", other="w/a.mp4"):
        """Every way to protect a path."""
        return {
            "Keep segment": lambda: self.mark("keep", path),
            "reference segment": lambda: self.mark("delete", other, path),
            "protected": lambda: self.decide("T", path, "--protect"),
            "kept": lambda: self.decide("T", path, "--keep"),
            "later": lambda: self.decide("T", path, "--later"),
            "favorite": lambda: self.tag("--favorite", path=path),
            "project hold": lambda: self.tag("--project-hold", path=path),
            "saved range": lambda: self.tag(
                "--in", "1", "--out", "2", "--name", "select", path=path
            ),
        }

    def queue(self, path):
        """Open the ranked review of a clip, with the marks that it has."""
        row = {"rank": 1, "path": path, "interval": [1, 2], "kind": "quality", "source": "original"}
        counts = dict.fromkeys(("analyzed", "potential_bytes", "version_bytes"), 0)
        lists = {name: [] for name in ("skipped", "excluded", "errors", "warnings")}
        result = {"volume": "T", "complete": True, "queue": [row], **counts, **lists}
        return Session(self.db, self.home, result)

    def purge(self, uid):
        """Preview the purge. Return the text of its refusal, or remove the file."""
        service = Purge(Session.recovery(self.db, self.home, "T"))
        selection = {"ids": [uid], "goal_bytes": 0}
        preview = service.preview(selection)
        if not preview["blocked"]:
            result = service.commit(confirmation(preview))
            self.assertEqual((result["errors"], len(result["removed"])), ([], 1))
            return None
        self.assertNotIn("ticket", preview)
        return preview["blocked"][0]["error"]

    def purge_in_terminal(self, uid, code=0):
        """Type each phrase that the command asks for."""
        self.approve(
            *("purge", uid, "--volume", "T", "--apply"),
            answers=lambda text: text.rpartition("type ")[2].partition(" >")[0],
            code=code,
        )

    def restore(self, uid, code=0):
        return self.approve("restore", "--volume", "T", uid, "--apply", code=code)

    def stored(self, uid):
        (path,) = self.root.glob(f"*/{uid}/original.mp4")
        return path

    def plain(self, protect=lambda: None):
        """One mount only. Protect a clip or not, then quarantine v/b.mp4."""
        self.start()
        self.link.unlink()
        self.scan()
        self.set_duration()
        protect()
        self.decide("T", "v/b.mp4", "--reject")
        self.freeze()
        self.approve("quarantine", "--plan", self.plan, "--apply")
        self.assertFalse(self.clip.exists())
        (entry,) = Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"]
        return entry["id"]

    def protect_in_quarantine(self, kind, name):
        """Mount the file in quarantine at w, protect it there and disconnect that mount."""
        uid = self.plain()
        path = f"w/{name}"
        self.link.mkdir()
        (self.link / name).symlink_to(self.stored(uid))
        self.scan(linked=name)
        self.assertIn(path, self.protections())
        self.set_duration()
        # The program does not open a link. A mounted file is no link.
        stored = self.stored(uid)
        with patch.object(visual.media, "open_checked", lambda *_: stored.open("rb")):
            if kind:
                self.kinds(path, "v/a.mp4")[kind]()
        shutil.rmtree(self.link)
        self.scan()
        self.assertNotIn(path, self.protections())
        return uid

    def journal(self, change):
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            for uid, data in db.execute("SELECT id,data FROM operations").fetchall():
                entry = change(json.loads(data))
                db.execute("UPDATE operations SET data=? WHERE id=?", (json.dumps(entry), uid))

    def test_protection_from_before_the_quarantine(self):
        for name, protect in {"nothing": lambda: None, **self.kinds()}.items():
            with self.subTest(name):
                self.decided(protect)
                uid = self.quarantine()
                self.link.unlink()
                self.scan()
                if name == "nothing":
                    self.assertIsNone(self.purge(uid))
                    continue
                error = self.purge(uid)
                self.assertIn("'w/b.mp4'", error)
                self.assertIn("Restore it first.", error)
                self.restore(uid)
                self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_protection_from_during_the_quarantine(self):
        for name in ("b.mp4", "other.mp4"):
            for kind in (None, *self.kinds()):
                with self.subTest(kind, name=name):
                    uid = self.protect_in_quarantine(kind, name)
                    if not kind:
                        self.assertIsNone(self.purge(uid))
                        continue
                    error = self.purge(uid)
                    self.assertIn(f"'w/{name}'", error)
                    self.assertIn("Restore it first.", error)
                    self.restore(uid)
                    self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_keep_from_the_stored_state_after_a_metadata_change(self):
        uid = self.protect_in_quarantine("Keep segment", "other.mp4")
        stored = self.stored(uid)
        before = stored.stat().st_ctime_ns
        stored.chmod(0o600)
        if stored.stat().st_ctime_ns == before:
            self.skipTest("This drive keeps the change time after chmod.")

        service = Purge(Session.recovery(self.db, self.home, "T"))
        preview = service.preview({"ids": [uid], "goal_bytes": 0})
        self.assertEqual(len(preview["blocked"]), 1)
        self.assertIn("under its other path 'w/other.mp4'", preview["blocked"][0]["error"])
        self.assertNotIn("ticket", preview)
        self.assertEqual(stored.read_bytes(), b"0123456789")

    def test_keep_on_a_remounted_clip_edited_in_place(self):
        self.show(self.clip)
        self.scan("--exclude", "v/b.mp4", linked="other.mp4")
        with self.readable(self.clip):
            self.mark("keep", "w/other.mp4")
        content = b"edited in place"
        self.clip.write_bytes(content)
        self.clip.with_name("a.mp4").write_bytes(content)
        self.hide()
        uid = self.rejected()
        stored = self.stored(uid)
        self.show(stored)
        self.scan("--exclude", "w")

        service = Purge(Session.recovery(self.db, self.home, "T"))
        preview = service.preview({"ids": [uid], "goal_bytes": 0})
        self.assertEqual(len(preview["blocked"]), 1)
        self.assertIn("under its other path 'w/other.mp4'", preview["blocked"][0]["error"])
        self.hide()
        self.scan()
        self.assertIsNone(self.purge(uid))

    def damage_labels(self, path, value="{", column="data"):
        """Damage the labels that a person saved, and the mark that says that they are a hold."""
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            sql = f"UPDATE library SET held=0,{column}=? WHERE path=?"
            self.assertEqual(review.execute(sql, (value, path)).rowcount, 1)

    def test_damaged_labels_from_during_the_quarantine(self):
        """They can hide a hold, so the purge refuses the file and names them."""
        for name in ("b.mp4", "other.mp4"):
            path = f"w/{name}"
            for column, value in (("data", "{"), ("data", "null"), ("path", path.encode())):
                with self.subTest(name=name, column=column, value=value):
                    uid = self.protect_in_quarantine("protected", name)
                    self.damage_labels(path, value, column)
                    error = self.purge(uid)
                    self.assertIn(f"Damaged labels of {path!r}", error)
                    self.assertIn("review.sqlite from your backup", error)
                    self.assertNotIn("tag release", error)
                    self.assertTrue(self.stored(uid).exists())

    def test_damaged_decision_of_a_file_in_quarantine(self):
        for column, value in (("data", "{"), ("path", b"v/b.mp4"), ("path", b"")):
            with self.subTest(column=column, value=value):
                uid = self.plain()
                self.damage_labels("v/b.mp4", value, column)
                self.assertIsNotNone(self.purge(uid))
                self.assertTrue(self.stored(uid).exists())

    def test_damaged_labels_stop_a_plan_through_another_path(self):
        self.start()
        self.scan()
        self.set_duration()
        with self.readable(self.clip):
            self.decide("T", "w/b.mp4", "--protect")
        self.hide()
        self.scan()
        self.decide("T", "v/b.mp4", "--reject")
        self.damage_labels("w/b.mp4")
        error = self.freeze(code=2)["errors"][0]["error"]
        self.assertIn("Damaged labels of 'w/b.mp4'", error)
        rows = Basket(self.service()).listing(self.db)["rows"]
        (blocked,) = [row["blocked"] for row in rows if row["path"] == "v/b.mp4"]
        self.assertIn("Damaged labels of 'w/b.mp4'", blocked)
        self.assertNotIn("tag release", blocked)

    def service(self):
        return Cleanup(Session.recovery(self.db, self.home, "T"))

    def test_damaged_labels_during_an_interrupted_purge(self):
        uid = self.protect_in_quarantine(None, "other.mp4")
        self.interrupt(uid)
        self.link.mkdir()
        (staged,) = self.root.glob(f"*/{uid}/.purge-*")
        (self.link / "other.mp4").symlink_to(staged)
        self.scan(linked="other.mp4")
        with self.readable(staged):
            self.decide("T", "w/other.mp4", "--protect")
        self.hide()
        self.scan()
        self.damage_labels("w/other.mp4")
        self.assertIn("Damaged labels of 'w/other.mp4'", self.purge(uid))
        self.assertTrue(staged.exists())

    def holds(self, path="w/b.mp4"):
        """Every kind that is a hold of the library, not a mark on a passage."""
        return {name: kind for name, kind in self.kinds(path).items() if "segment" not in name}

    def saved_on(self, device):
        """Give each saved hold the ID and the stamp that it had on another device number."""
        root = dict(self.db.execute("SELECT * FROM roots").fetchone())
        first = {**root, "device": device}
        with library.connect(self.home) as review, review:
            for uid, path, stamp in review.execute(
                """SELECT l.id, l.path, v.stamp FROM library l JOIN versions v ON v.id=l.id
                WHERE l.held=1"""
            ).fetchall():
                self.assertEqual(library.clip_id(root, path, stamp), uid)
                stamp = json.dumps([device, *json.loads(stamp)[1:]])
                new = library.clip_id(first, path, stamp)
                review.execute("UPDATE library SET id=? WHERE id=?", (new, uid))
                review.execute("UPDATE versions SET id=?,stamp=? WHERE id=?", (new, stamp, uid))

    def test_hold_that_moved_to_a_new_clip_id(self):
        """A scan moves a hold when the clip changes. Its new ID names the state before the move."""
        for name, protect in self.holds().items():
            with self.subTest(name):
                self.start()
                with self.real_folder():
                    self.scan()
                    self.set_duration()
                    protect()
                    (self.link / "b.mp4").chmod(0o600)
                    self.assertEqual(self.scan()["labels"]["moved"], 1)
                self.link.unlink()
                self.scan()
                self.decide("T", "v/b.mp4", "--reject")
                self.freeze(code=2)
                uid = self.quarantine()
                self.scan()
                self.assertIn("same file as 'w/b.mp4'", self.purge(uid))
                self.restore(uid)
                self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_hold_from_another_place_or_device_number(self):
        def new_place():
            moved = self.root.with_name("elsewhere")
            self.root.rename(moved)
            self.root, self.clip, self.link = moved, moved / "v" / "b.mp4", moved / "w"
            self.scan("--confirm-root")

        def new_device():
            self.saved_on(self.clip.stat().st_dev + 1)

        for change in (new_place, new_device):
            for name in self.holds():
                with self.subTest(name, change=change.__name__):
                    if self.root.name == "elsewhere":
                        shutil.rmtree(self.root)
                        self.root = self.root.with_name("media")
                    self.decided(self.holds()[name])
                    self.link.unlink()
                    change()
                    self.scan()
                    self.assertNotIn("w/b.mp4", self.protections())
                    self.set_duration()
                    self.decide("T", "v/b.mp4", "--reject")
                    self.freeze(code=2)
                    uid = self.quarantine()
                    self.scan()
                    self.assertIn("same file as 'w/b.mp4'", self.purge(uid))
                    self.restore(uid)
                    self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_hold_from_another_device_number_under_another_name(self):
        """Only a purge compares it. The hold has the state before the move, or that after it."""
        self.start()
        self.link.unlink()
        self.link.mkdir()
        (self.link / "other.mp4").symlink_to(self.clip)
        self.scan(linked="other.mp4")
        with patch.object(visual.media, "open_checked", lambda *_: self.clip.open("rb")):
            self.decide("T", "w/other.mp4", "--protect")
        shutil.rmtree(self.link)
        self.scan()
        self.saved_on(self.clip.stat().st_dev + 1)
        self.set_duration()
        self.decide("T", "v/b.mp4", "--reject")
        self.freeze()
        self.approve("quarantine", "--plan", self.plan, "--apply")
        (entry,) = Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"]
        self.assertIn("same file as 'w/other.mp4'", self.purge(entry["id"]))
        self.restore(entry["id"])
        uid = self.protect_in_quarantine("protected", "other.mp4")
        self.saved_on(self.root.stat().st_dev + 1)
        self.assertIn("same file as 'w/other.mp4'", self.purge(uid))
        self.restore(uid)

    def show(self, path, name="other.mp4"):
        """Mount one file at w. A mount follows its file to quarantine, but a link does not."""
        self.hide()
        self.link.mkdir()
        (self.link / name).symlink_to(path)

    def hide(self):
        if self.link.is_symlink():
            self.link.unlink()
        elif self.link.exists():
            shutil.rmtree(self.link)

    def readable(self, path):
        """The program does not open a link. A mounted file is no link."""
        return patch.object(visual.media, "open_checked", lambda *_: path.open("rb"))

    def rejected(self, code=0):
        """Scan, reject v/b.mp4 and plan it. Return the ID of the entry in quarantine."""
        self.scan("--exclude", "w")
        self.set_duration()
        self.decide("T", "v/b.mp4", "--reject")
        self.freeze(code=code)
        if code:
            return None
        self.approve("quarantine", "--plan", self.plan, "--apply")
        return self.entries()[0]["id"]

    def entries(self):
        """Journal entries, the newest one first."""
        return Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"]

    def refused(self, uid, path="w/other.mp4"):
        error = self.purge(uid)
        self.assertIn(f"'v/b.mp4' is the same file as {path!r}", error)
        self.assertIn(f"Restore it first. {WARNING}", error)
        self.restore(uid)
        self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_mounted_path_counts_in_any_state(self):
        """The clip changes after its protection, and no later scan lists the mounted path."""
        for name, protect in self.holds("w/other.mp4").items():
            for changed in (True, False):
                with self.subTest(name, changed=changed):
                    self.start()
                    self.show(self.clip)
                    self.scan(linked="other.mp4")
                    self.set_duration()
                    with self.readable(self.clip):
                        protect()
                    if changed:
                        self.clip.chmod(0o600)
                    for _ in range(2):
                        self.hide()
                        uid = self.rejected()
                        self.show(self.stored(uid))
                        self.scan("--exclude", "w")
                        self.refused(uid)

    def test_mounted_path_with_an_old_state_in_the_list(self):
        """The last scan listed the held path, and the file was then edited in place."""
        self.start()
        self.hide()
        self.link.mkdir()
        shutil.copyfile(self.clip, self.link / "other.mp4")
        self.scan()
        self.decide("T", "w/other.mp4", "--protect")
        (self.link / "other.mp4").write_bytes(b"edited in place")
        state = json.loads(catalog.stamp((self.link / "other.mp4").stat()))
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        guards.refresh()
        root = guards.session.root
        self.assertEqual(guards.unlisted_holds(root), set())
        self.assertEqual(guards.held_as(root, [("v/b.mp4", state)], True), {"w/other.mp4"})
        self.assertEqual(guards.held_as(root, [("v/b.mp4", state)], False), set())
        (self.link / "other.mp4").unlink()
        self.assertEqual(guards.held_as(root, [("v/b.mp4", state)], True), set())

    def test_hold_counts_again_after_a_restore(self):
        """The other path is gone. Its hold names the clip before or during the first quarantine."""
        for name in self.holds():
            for path in ("w/b.mp4", "w/other.mp4"):
                for during in (True, False):
                    with self.subTest(name, path=path, during=during):
                        if during:
                            uid = self.protect_in_quarantine(name, Path(path).name)
                        else:
                            self.start()
                            self.show(self.clip, Path(path).name)
                            self.scan(linked=Path(path).name)
                            self.set_duration()
                            with self.readable(self.clip):
                                self.holds(path)[name]()
                            self.hide()
                            self.scan()
                            self.set_duration()
                            self.decide("T", "v/b.mp4", "--reject")
                            uid = self.quarantine()
                            self.scan()
                        self.refused(uid, path)
                        # A plan compares holds of the same file name, a purge all of them.
                        same_name = path == "w/b.mp4"
                        uid = self.rejected(code=2 if same_name else 0)
                        if uid:
                            self.refused(uid, path)
                        self.take_back(name, path)
                        self.assertIsNone(self.purge(self.rejected()))

    def take_back(self, kind, path):
        """Mount the other path again and scan only that one, as the guide says."""
        self.show(self.clip, Path(path).name)
        with self.readable(self.clip):
            self.scan("--exclude", "v", linked=Path(path).name)
            self.set_duration()
            (clip,) = self.invoke("find", "--volume", "T", "--path", path)["items"]
            command, *words = TAKE_BACK[kind]
            options = [words.pop(0)] if command == "tag" else []
            self.invoke(command, *options, clip["id"], *words)
        self.hide()

    def released(self, error, blocked=(), damage=None):
        """Follow the command in a refusal. Its preview names the entries that the hold blocks."""
        (uid,) = re.findall(r"pyvidsort tag release (\w{32}) --earlier\b", error)
        words = ("tag", "release", uid, "--earlier")
        hold = self.invoke(*words)["earlier_hold"]
        self.assertEqual(
            [(e["id"], e["path"]) for e in hold["quarantine_elsewhere"]], list(blocked)
        )
        self.assertEqual(hold["quarantine"], [])
        self.assertEqual(
            (hold["quarantine_checked"], hold["quarantine_damage"]), (not damage, damage)
        )
        text = "\n".join(describe_release(self.invoke(*words, "--apply")))
        self.assertEqual(f"{damage} is damaged, so" in text, bool(damage))
        self.assertNotIn("more such entries", text)

    def test_release_lists_three_entries_and_counts_the_others(self):
        uid = self.protect_in_quarantine("protected", "other.mp4")
        error = self.purge(uid)
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            for number in range(4):
                db.execute(
                    "INSERT INTO operations SELECT ?1,volume,replace(data,?2,?1) FROM operations"
                    " WHERE id=?2",
                    (f"{number:032}", uid),
                )
        (hold,) = re.findall(r"tag release (\w{32}) --earlier\b", error)
        text = "\n".join(describe_release(self.invoke("tag", "release", hold, "--earlier")))
        self.assertEqual(text.count("The same recording is in quarantine from"), 3)
        self.assertIn("  2 more such entries in quarantine.", text)

    def test_release_names_an_entry_whose_file_is_gone(self):
        """The journal still knows the file, and it can come back."""
        for lose in (Path.unlink, lambda file: shutil.rmtree(file.parent)):
            with self.subTest(lose):
                uid = self.protect_in_quarantine("protected", "other.mp4")
                error = self.purge(uid)
                lose(self.stored(uid))
                self.released(error, [(uid, "v/b.mp4")])

    def test_named_command_frees_the_purge(self):
        """Nobody has to restore the clip or to mount the other path again."""

        def without(*keys):
            self.journal(lambda e: {k: v for k, v in e.items() if k not in keys})

        for kind in self.holds():
            for path in ("w/b.mp4", "w/other.mp4"):
                with self.subTest(kind, path=path):
                    uid = self.protect_in_quarantine(kind, Path(path).name)
                    if path == "w/b.mp4":
                        # An earlier version or a crash did not save the states. The file has one.
                        without("stamp", "stored_stamp")
                    self.released(self.purge(uid), [(uid, "v/b.mp4")])
                    self.assertIsNone(self.purge(uid))

    def test_released_hold_names_the_entry_of_a_second_round(self):
        uid = self.protect_in_quarantine("protected", "other.mp4")
        self.restore(uid)
        uid = self.rejected()
        self.released(self.purge(uid), [(uid, "v/b.mp4")])
        self.assertIsNone(self.purge(uid))

    def test_release_names_only_the_entries_of_its_own_hold(self):
        """Another hold that stops the same purge is not the last one, and needs its own command."""
        for name in ("b.mp4", "other.mp4"):
            with self.subTest(name):
                uid = self.protect_in_quarantine("protected", name)
                if name == "b.mp4":
                    # Both folders are the same one, so the name is enough.
                    self.link.symlink_to(self.root / "v", target_is_directory=True)
                    self.assertIn("'w/b.mp4'", self.purge(uid))
                (self.root / "v" / "c.mp4").rename(self.root / "v" / "d.mp4")
                self.decide("T", "v/a.mp4", "--later")
                (self.root / "v" / "a.mp4").rename(self.root / "v" / "e.mp4")
                self.hide() if name == "b.mp4" else None
                self.scan()
                with library.connect(self.home) as review:
                    query = "SELECT path,id FROM library WHERE held=1"
                    holds = dict(map(tuple, review.execute(query)))
                self.assertEqual(set(holds), {f"w/{name}", "v/a.mp4"})
                if name == "b.mp4":
                    self.link.symlink_to(self.root / "v", target_is_directory=True)
                for path, hold in holds.items():
                    shown = self.invoke("tag", "release", hold, "--earlier")["earlier_hold"]
                    named = [entry["id"] for entry in shown["quarantine_elsewhere"]]
                    self.assertEqual(named, [uid] if path == f"w/{name}" else [])

    def test_release_with_a_damaged_entry(self):
        """Nobody can tell whether the hold names the file of this entry."""
        for change in ({"stamp": None}, {"original": None}):
            with self.subTest(change):
                uid = self.protect_in_quarantine("protected", "other.mp4")
                error = self.purge(uid)
                self.journal(lambda entry, change=change: {**entry, **change})
                self.released(error, damage="The recovery journal")

    def test_hold_with_a_damaged_state(self):
        """It can be on any file. The refusal names the command that ends it."""
        uid = self.protect_in_quarantine("protected", "other.mp4")
        # On another device number it had another ID, so only the state can name the file.
        self.saved_on(1)
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("UPDATE versions SET stamp='[1]'")
        error = self.purge(uid)
        self.assertIn("The saved state of the hold on 'w/other.mp4' is damaged", error)
        self.released(error, damage="A saved state")
        self.assertIsNone(self.purge(uid))

    def test_way_out_of_a_mark(self):
        """A mark stays with the state of the clip. The refusal says that a new reject ends it."""
        uid = self.protect_in_quarantine("Keep segment", "other.mp4")
        error = self.purge(uid)
        self.assertIn("under its other path 'w/other.mp4'. Restore it first.", error)
        self.assertIn(WARNING, error)
        self.restore(uid)
        self.assertIsNone(self.purge(self.rejected()))

    def test_ordinary_steps_after_a_restore(self):
        """Earlier states of a clip block nothing that a person did without a second mount."""

        def protected_again():
            self.decide("T", "v/b.mp4", "--protect")
            self.freeze(code=2)
            self.decide("T", "v/b.mp4", "--undecided")

        def renamed():
            self.decide("T", "v/b.mp4", "--protect")
            before = self.clip.stat().st_ctime_ns
            self.clip.rename(self.root / "v" / "new.mp4")
            if (self.root / "v" / "new.mp4").stat().st_ctime_ns == before:
                self.skipTest("This drive keeps the change time of a renamed file.")
            self.scan()

        for change in (protected_again, renamed):
            with self.subTest(change.__name__):
                self.restore(self.plain())
                self.scan()
                self.set_duration()
                change()
                path = "v/new.mp4" if change is renamed else "v/b.mp4"
                self.decide("T", path, "--reject")
                self.plan.unlink(missing_ok=True)
                self.invoke("plan", "--volume", "T", "--clip", path, "--out", self.plan)
                self.approve("quarantine", "--plan", self.plan, "--apply")
                self.assertIsNone(self.purge(self.entries()[0]["id"]))

    def test_hold_that_changes_between_two_checks(self):
        """One session checks several clips. The list stays the same, but the holds do not."""
        uid = self.protect_in_quarantine("protected", "other.mp4")
        session = Session.recovery(self.db, self.home, "T")
        service = Purge(session)
        for held in (0, 1, 0, 1):
            with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
                review.execute(
                    """UPDATE library SET held=?1,data=json_set(data,'$.choice',
                    CASE ?1 WHEN 1 THEN 'protected' ELSE 'undecided' END)
                    WHERE path='w/other.mp4'""",
                    (held,),
                )
            preview = service.preview({"ids": [uid], "goal_bytes": 0})
            self.assertEqual(len(preview["blocked"]), held)

    def test_other_volume_that_shows_the_clip_under_another_name(self):
        """The clip changed after its protection, and the last scan of N left it out."""
        for kind in ("hold", "mark"):
            for connected in (True, False):
                with self.subTest(kind, connected=connected):
                    self.start()
                    self.hide()
                    other = self.root.with_name("n")
                    shutil.rmtree(other, ignore_errors=True)
                    (other / "w").mkdir(parents=True)
                    (other / "w" / "other.mp4").symlink_to(self.clip)
                    self.scan_other(other, "-r")
                    self.set_duration()
                    with self.readable(self.clip):
                        if kind == "hold":
                            self.decide("N", "w/other.mp4", "--protect")
                        else:
                            self.mark("keep", "w/other.mp4", volume="N")
                    self.clip.chmod(0o600)
                    self.scan_other(other, "--no-recursive")
                    (other / "w" / "other.mp4").unlink()
                    uid = self.rejected()
                    if not connected:
                        self.assertIsNone(self.purge(uid))
                        continue
                    (other / "w" / "other.mp4").symlink_to(self.stored(uid))
                    error = self.purge(uid)
                    self.assertIn("Volume 'N' can hold or protect it too. Restore it first.", error)
                    self.assertIn(WARNING, error)
                    self.restore(uid)

    def test_other_volume_that_lists_the_clip_before_an_edit(self):
        """Its recording alone does not protect an edited clip, but a hold on it does."""
        for protected in (True, False):
            with self.subTest(protected=protected):
                self.start()
                self.hide()
                other = self.root.with_name("n")
                shutil.rmtree(other, ignore_errors=True)
                (other / "w").mkdir(parents=True)
                (other / "w" / "other.mp4").symlink_to(self.clip)
                self.scan_other(other, "-r")
                if protected:
                    with self.readable(self.clip):
                        self.decide("N", "w/other.mp4", "--protect")
                # The other clip stays the exact copy that a rejection needs.
                for clip in (self.clip, self.clip.with_name("a.mp4")):
                    clip.write_bytes(b"edited in place")
                uid = self.rejected()
                (other / "w" / "other.mp4").unlink()
                (other / "w" / "other.mp4").symlink_to(self.stored(uid))
                error = self.purge(uid)
                if protected:
                    self.assertIn("Volume 'N' can hold or protect it too.", error)
                    self.restore(uid)
                else:
                    self.assertIsNone(error)

    def test_hold_and_a_finished_entry(self):
        """A hold stays with a restored clip. After a purge, a new clip can have its number."""
        damaged = {"stamp": None, "stored_stamp": None}
        for change, refused in (
            ({}, True),
            ({"state": "purged", "purge": {"prior": "applied"}}, False),
            # This purge removed the edit only, or nobody can tell what it removed.
            ({"state": "purged", "purge": {"prior": "restored"}}, True),
            ({"state": "purged", "purge": {"prior": 1}}, True),
            ({"state": "purged", "purge": "applied"}, True),
            ({"state": "purged"}, True),
            # The number, size and time still show that it is the same file.
            (damaged, True),
            # Nothing in the entry tells which file it was, but the hold still names this one.
            ({**damaged, "original": None}, True),
        ):
            with self.subTest(change):
                uid = self.protect_in_quarantine("protected", "b.mp4")
                self.restore(uid)
                self.journal(lambda entry, change=change: {**entry, **change})
                new = self.rejected(code=2 if refused else 0)
                if not refused:
                    self.assertIsNone(self.purge(new))

    def scan_other(self, folder, *options):
        with test_same_file.seen_as_folder("other.mp4"):
            self.invoke("scan", folder, "--volume", "N", "--profile", "inventory", *options)

    def pair(self):
        """Quarantine v/b.mp4 with its LRF. Return both IDs."""
        self.start()
        self.hide()
        for name in "ab":
            (self.root / "v" / f"{name}.LRF").write_bytes(b"preview")
        self.scan()
        self.decide("T", "v/b.mp4", "--reject")
        self.plan.unlink(missing_ok=True)
        clip = ("--clip", "v/b.mp4", "--with-lrf")
        entry = self.invoke("plan", "--volume", "T", *clip, "--out", self.plan)["recordings"][0]
        self.approve("quarantine", "--plan", self.plan, "--apply")
        return entry["id"], entry["paired_lrf"]["id"]

    def interrupt(self, uid, step="os.unlink", effect=OSError):
        """Start the purge of an entry, and lose the drive at a step. Return its record."""
        service = Purge(Session.recovery(self.db, self.home, "T"))
        body = confirmation(service.preview({"ids": [uid], "goal_bytes": 0}))
        with patch(f"pyvidsort.purge.{step}", side_effect=effect):
            self.assertTrue(service.commit(body)["errors"])
        (record,) = [entry for entry in service.journal.records() if entry["id"] == uid]
        self.assertEqual(record["state"], "purging")
        return record

    def close(self, uid):
        """End the purge of a file that is gone."""
        # Only macOS can find the file outside the scanned folder.
        words = ("purge", uid, "--volume", "T", "--close-missing", "--apply")
        with patch.object(purge, "known_id", return_value=None):
            self.approve(*words, answers=[f"MISSING {uid[:8]}"])

    def lose(self, uid, new=None):
        """Interrupt the purge of an entry, take its file away and close it as missing."""
        self.interrupt(uid)
        (staged,) = self.root.glob(f"*/{uid}/.purge-*")
        staged.rename(new) if new else staged.unlink()
        self.close(uid)

    def test_lrf_of_a_clip_that_was_closed_as_missing(self):
        """Nobody purged the clip. Someone moved it to another registered folder."""
        for name in ("taken.mp4", "b.mp4"):
            with self.subTest(name):
                uid, lrf = self.pair()
                other = self.root.with_name("other")
                other.mkdir(exist_ok=True)
                self.lose(uid, other / name)
                self.assertEqual(self.entries()[1]["state"], "missing")
                self.invoke("scan", other, "--volume", "O", "--profile", "inventory")
                self.decide("O", name, "--protect")
                self.scan()
                error = self.purge(lrf)
                self.assertIn("Volume 'O' can hold or protect it too.", error)
                self.assertIn("Restore the LRF first.", error)
                self.restore(lrf)
                self.assertEqual((self.root / "v" / "b.LRF").read_bytes(), b"preview")
                shutil.rmtree(other)

    def test_lrf_of_a_missing_clip_that_is_at_the_path_of_a_hold(self):
        """Nobody purged the clip, so a path that shows its number shows the clip."""
        uid, lrf = self.pair()
        taken = self.root.with_name("taken.mp4")
        self.lose(uid, taken)
        self.link.mkdir()
        taken.rename(self.link / "other.mp4")
        self.scan()
        self.decide("T", "w/other.mp4", "--protect")
        # It has another state now, so only the path leads to the file.
        (self.link / "other.mp4").chmod(0o600)
        self.scan("--exclude", "w")
        self.assertIn("'v/b.mp4' is the same file as 'w/other.mp4'", self.purge(lrf))
        session = Session.recovery(self.db, self.home, "T")
        guards = CleanupGuards(session)
        guards.refresh()
        saved = {entry["id"]: entry for entry in Purge(session).journal.records()}
        self.assertTrue(purge.is_held_elsewhere(guards, saved[lrf], "w/other.mp4", saved[uid]))

    def test_lrf_of_a_purged_clip_whose_number_has_a_new_file(self):
        uid, lrf = self.pair()
        self.assertIsNone(self.purge(uid))
        new = self.root / "v" / "new.mp4"
        shutil.copyfile(self.root / "v" / "a.mp4", new)
        self.scan()
        info = new.stat()
        numbers = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]

        def reuse(entry):
            """Drives give a free number to a new file at any time, so save it as the old one."""
            if entry["id"] == uid:
                entry["original"] = [*numbers, entry["original"][-1]]
            return entry

        self.journal(reuse)
        self.decide("T", "v/new.mp4", "--protect")
        # The preview of a release uses the same rule.
        session = Session.recovery(self.db, self.home, "T")
        guards = CleanupGuards(session)
        guards.refresh()
        saved = {entry["id"]: entry for entry in Purge(session).journal.records()}
        held = purge.is_held_elsewhere(guards, saved[lrf], "v/new.mp4", saved[uid])
        self.assertFalse(held)
        self.assertIsNone(self.purge(lrf))

    def test_hold_on_a_clip_and_its_lrf(self):
        """A release names the LRF exactly when the hold on the clip can stop its purge."""
        for state in ("applied", "missing", "purged"):
            with self.subTest(state):
                uid, lrf = self.pair()
                stored = self.stored(uid)
                self.show(stored, "other.mp4")
                self.scan(linked="other.mp4")
                with self.readable(stored):
                    self.decide("T", "w/other.mp4", "--protect")
                self.hide()
                self.scan()
                (hold,) = re.findall(r"tag release (\w{32}) --earlier\n", self.purge(uid))
                words = ("tag", "release", hold, "--earlier")

                def named(words=words):
                    entries = self.invoke(*words)["earlier_hold"]["quarantine_elsewhere"]
                    return {entry["id"] for entry in entries}

                self.assertEqual(named(), {uid, lrf})
                batch = self.invoke(*words, "--apply")["batch"]
                if state == "missing":
                    self.lose(uid)
                elif state == "purged":
                    self.assertIsNone(self.purge(uid))
                self.invoke("tag", "undo", batch, "--apply")
                if state == "purged":
                    # The hold names a recording that is gone.
                    self.assertEqual(named(), set())
                else:
                    self.assertEqual(named(), {uid, lrf} if state == "applied" else {lrf})
                    error = self.purge(uid if state == "applied" else lrf)
                    self.assertIn(f"tag release {hold} --earlier", error)
                    batch = self.invoke(*words, "--apply")["batch"]
                    if state == "applied":
                        self.assertIsNone(self.purge(uid))
                    self.invoke("tag", "undo", batch, "--apply")
                # A hold at the path of the clip blocks its LRF too.
                with library.connect(self.home) as review, review:
                    review.execute("UPDATE library SET path='v/b.mp4' WHERE held=1")
                self.assertIn(f"tag release {hold} --earlier\n", self.purge(lrf))
                self.assertEqual(self.invoke(*words)["earlier_hold"]["quarantine"], [lrf])
                self.invoke(*words, "--apply")
                self.assertIsNone(self.purge(lrf))

    def test_hold_on_a_restored_pair(self):
        """The other path showed the clip only in quarantine. The hold still names it there."""
        uid, lrf = self.pair()
        self.show(self.stored(uid), "b.mp4")
        self.scan(linked="b.mp4")
        with self.readable(self.stored(uid)):
            self.decide("T", "w/b.mp4", "--protect")
        self.hide()
        self.scan()
        self.assertIn("'v/b.mp4' is the same file as 'w/b.mp4'", self.purge(uid))
        self.restore(lrf)
        self.restore(uid)
        self.scan()
        self.decide("T", "v/b.mp4", "--reject")
        self.plan.unlink()
        clip = ("--clip", "v/b.mp4", "--with-lrf")
        result = self.invoke("plan", "--volume", "T", *clip, "--out", self.plan, code=2)
        self.assertIn("'v/b.mp4' is the same file as 'w/b.mp4'", json.dumps(result["errors"]))

    def test_lrf_that_was_dragged_out_of_quarantine(self):
        uid, lrf = self.pair()
        (stored,) = self.root.glob(f"*/{lrf}/original.LRF")
        stored.rename(self.root / "aside.LRF")
        error = self.purge(uid)
        self.assertIn("'v/b.LRF' is not in its quarantine folder any more.", error)
        (self.root / "aside.LRF").rename(self.root / "v" / "b.LRF")
        self.assertIn("It is back at its old path. Restore it", self.purge(uid))
        self.restore(lrf)
        self.restore(uid)

    def trim(self):
        """Cut a passage out of v/b.mp4 on the cleanup page. Return the ID of the entry."""
        self.set_duration()
        self.mark("delete", "v/b.mp4")
        service = Cleanup(self.queue("v/b.mp4"), enabled=True)
        (row,) = service.preview()["files"]

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        with patch.object(quarantine, "render", render):
            service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        return row["id"]

    def protect_at(self, file, path="w/other.mp4"):
        """Mount one file at a second place, protect it there and disconnect that mount."""
        name = Path(path).name
        self.show(file, name)
        self.scan(linked=name)
        with self.readable(file):
            self.decide("T", path, "--protect")
        self.hide()
        self.scan()

    def test_original_stays_held_after_the_purge_of_its_edit(self):
        """This purge removes the edit only. The original is at its old path."""
        self.start()
        self.hide()
        self.protect_at(self.clip)
        for _ in range(3):
            uid = self.trim()
            (stored,) = self.root.glob(f"*/{uid}/original.mp4")
            self.purge_in_terminal(uid, code=1)
            self.assertEqual(stored.read_bytes(), b"0123456789")
            self.refused(uid)
            self.assertFalse(stored.exists())
            self.scan()
            self.purge_in_terminal(uid)
            self.assertFalse(stored.with_name("edit.mp4").exists())
            self.scan()

    def test_hold_that_comes_back_during_the_purge_of_an_edit(self):
        """The start of the purge gave the file another name, and so another state."""
        self.start()
        self.hide()
        self.scan()
        uid = self.trim()
        self.restore(uid)
        (edit,) = self.root.glob(f"*/{uid}/edit.mp4")
        self.protect_at(edit)
        batch = self.end_hold(self.purge(uid))
        self.interrupt(uid)
        self.invoke("tag", "undo", batch, "--apply")
        self.purge_in_terminal(uid, code=1)
        (staged,) = edit.parent.glob(".purge-*")
        self.assertEqual(staged.read_bytes(), b"edited")
        self.released(self.purge(uid), [(uid, f"v/b.review-{uid[:8]}.mp4")])
        self.purge_in_terminal(uid)
        self.assertFalse(staged.exists())
        self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_edit_that_was_protected_before_the_restore(self):
        """The restore moves the edit to quarantine and saves no state of it."""
        self.start()
        self.hide()
        self.scan()
        uid = self.trim()
        (edit,) = self.root.glob("v/b.review-*.mp4")
        self.protect_at(edit)
        self.restore(uid)
        self.released(self.purge(uid), [(uid, f"v/{edit.name}")])
        self.assertIsNone(self.purge(uid))

    def end_hold(self, error):
        """Follow the command in a refusal. Return the batch that tag undo takes back."""
        (hold,) = re.findall(r"tag release (\w{32}) --earlier\b", error)
        return self.invoke("tag", "release", hold, "--earlier", "--apply")["batch"]

    def in_quarantine(self, kind):
        """Put a clip, its LRF or an edit in quarantine. Return its ID, file and old path."""
        if kind == "clip":
            uid = self.plain()
            return uid, self.stored(uid), self.clip
        if kind == "LRF":
            clip, uid = self.pair()
            self.assertIsNone(self.purge(clip))
            (stored,) = self.root.glob(f"*/{uid}/original.LRF")
            return uid, stored, self.root / "v" / "b.LRF"
        self.start()
        self.hide()
        self.scan()
        uid = self.trim()
        self.restore(uid)
        (edit,) = self.root.glob(f"*/{uid}/edit.mp4")
        return uid, edit, None

    def test_hold_that_comes_back_at_each_step_of_a_purge(self):
        """The second purge has the same checks as the first one, with the holds of now."""
        steps = {
            "storage.move": "before the file has its hidden name",
            "storage.sync_file": "before the last checks",
            "os.unlink": "before the file is gone",
        }
        for kind in ("clip", "LRF", "edit"):
            for step, earlier in itertools.product(steps, (False, True)):
                with self.subTest(kind, stops=steps[step], begun_by_an_earlier_version=earlier):
                    uid, stored, home = self.in_quarantine(kind)
                    content = stored.read_bytes()
                    # No journal entry has this state yet, only the start of the purge saves it.
                    stored.chmod(0o600)
                    self.protect_at(stored)
                    batch = self.end_hold(self.purge(uid))
                    self.interrupt(uid, step)
                    record = self.interrupt(uid, step)
                    staged = stored.with_name(record["purge"]["staged"])
                    file = stored if step == "storage.move" else staged
                    self.assertEqual(file.read_bytes(), content)
                    if earlier:
                        self.journal(as_saved_before)
                    self.invoke("tag", "undo", batch, "--apply")
                    error = self.purge(uid)
                    self.assertIn("is the same file as 'w/other.mp4'", error)
                    self.assertEqual(file.read_bytes(), content)
                    if home:
                        self.assertIn(f"Restore it first. {WARNING}", error)
                        self.restore(uid)
                        self.assertEqual(home.read_bytes(), content)
                        continue
                    self.assertIn("until it ends, no clip can move to quarantine", error)
                    self.assertNotIn("it blocks nothing", error)
                    self.assertIn(f"copy it from '{file.relative_to(self.root)}'", error)
                    self.end_hold(error)
                    self.assertIsNone(self.purge(uid))
                    self.rejected()

    def test_release_ends_a_purge_that_a_hold_stopped(self):
        """Nobody has to restore the file, also if an earlier version began the purge."""
        for kind, earlier in itertools.product(("clip", "LRF"), (False, True)):
            with self.subTest(kind, begun_by_an_earlier_version=earlier):
                uid, stored, home = self.in_quarantine(kind)
                self.protect_at(stored)
                batch = self.end_hold(self.purge(uid))
                self.interrupt(uid)
                if earlier:
                    self.journal(as_saved_before)
                self.invoke("tag", "undo", batch, "--apply")
                path = str(home.relative_to(self.root))
                self.released(self.purge(uid), [(uid, path)])
                self.assertIsNone(self.purge(uid))

    def test_hold_that_comes_back_after_the_file_is_gone(self):
        """Nothing is left to protect, so the hold does not keep the entry open."""
        unlink = os.unlink

        def remove(name, *, dir_fd):
            unlink(name, dir_fd=dir_fd)
            raise OSError("unplug")

        for kind in ("clip", "LRF", "edit"):
            with self.subTest(kind):
                uid, stored, _ = self.in_quarantine(kind)
                self.protect_at(stored)
                batch = self.end_hold(self.purge(uid))
                record = self.interrupt(uid, effect=remove)
                self.assertFalse(stored.with_name(record["purge"]["staged"]).exists())
                self.invoke("tag", "undo", batch, "--apply")
                self.assertIn("The file is missing after an interrupted purge", self.purge(uid))
                self.close(uid)
                self.assertEqual(self.entries()[0]["state"], "missing")

    def test_archived_edit_that_is_protected_at_another_path(self):
        """Nothing can restore the edit, so the advice for a clip in quarantine is wrong here."""
        self.start()
        self.hide()
        self.scan()
        uid = self.trim()
        self.restore(uid)
        (edit,) = self.root.glob(f"*/{uid}/edit.mp4")
        for kind in ("protected", "Keep segment"):
            with self.subTest(kind):
                self.show(edit)
                self.scan(linked="other.mp4")
                self.set_duration()
                error = self.purge(uid)
                self.assertIn("two paths of the same file. Restore cannot bring back", error)
                with self.readable(edit):
                    self.kinds("w/other.mp4")[kind]()
                self.hide()
                self.scan()
                error = self.purge(uid)
                self.assertIn("'w/other.mp4'", error)
                self.assertIn("Restore cannot bring back this archived edit", error)
                self.assertIn(f"copy it from '{edit.parent.relative_to(self.root)}'", error)
                self.assertNotIn("Restore it first", error)
                self.assertNotIn(WARNING, error)
                self.assertEqual(edit.read_bytes(), b"edited")
                if kind == "protected":
                    # The person who ends the hold learns that it is the last protection.
                    (hold,) = re.findall(r"tag release (\w{32}) --earlier\b", error)
                    named = self.invoke("tag", "release", hold, "--earlier")["earlier_hold"]
                    (entry,) = named["quarantine_elsewhere"]
                    self.assertEqual(entry["id"], uid)
                    self.assertRegex(entry["path"], r"^v/b\.review-\w+\.mp4$")
                with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
                    review.execute(
                        "UPDATE library SET held=0,data=json_set(data,'$.choice','undecided')"
                    )
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("DELETE FROM marks WHERE choice='keep'")
        # The purge of the edit can be interrupted too. A person can then protect the file.
        self.interrupt(uid)
        (staged,) = self.root.glob(f"*/{uid}/.purge-*")
        self.show(staged)
        self.scan(linked="other.mp4")
        with self.readable(staged):
            self.decide("T", "w/other.mp4", "--protect")
        self.hide()
        self.scan()
        self.released(self.purge(uid), [(uid, entry["path"])])
        self.assertIsNone(self.purge(uid))
        self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_damaged_state_in_the_journal(self):
        """It stops the purge, because a protection can name it, but never the restore."""
        for key in ("stamp", "stored_stamp"):
            for value in (
                None,
                7,
                "",
                "{",
                "7",
                "{}",
                "[1]",
                "[" * 200_000,
                "[1, 2, 3, 4, 5.5, 1]",
            ):
                with self.subTest(key, value=str(value)[:30]):
                    uid = self.plain()
                    self.journal(lambda e, key=key, value=value: {**e, key: value})
                    error = self.purge(uid)
                    self.assertIn("The journal entry of 'v/b.mp4' has a damaged file state", error)
                    self.assertIn("Restore it first:", error)
                    self.restore(uid)
                    self.assertEqual(self.clip.read_bytes(), b"0123456789")
                    # Do what the message says. A finished entry blocks nothing.
                    self.assertIsNone(self.purge(self.rejected()))

    def save_start(self, uid, stamp):
        """Save another state of the file as the one from before its purge began."""

        def change(entry):
            if entry["id"] == uid:
                entry["purge"]["stamp"] = stamp
            return entry

        self.journal(change)

    def held_and_interrupted(self, kind):
        """Interrupt the purge of a file that changed in quarantine, then protect that file again.

        Only the start of the purge saved the state that the hold names.
        """
        uid, stored, home = self.in_quarantine(kind)
        stored.chmod(0o600)
        self.protect_at(stored)
        batch = self.end_hold(self.purge(uid))
        record = self.interrupt(uid)
        self.invoke("tag", "undo", batch, "--apply")
        return record, stored.with_name(record["purge"]["staged"]), home

    def test_start_of_a_purge_with_the_state_of_another_file(self):
        """Another valid state would hide the hold. The purge names the file and leaves it."""
        for kind in ("clip", "LRF"):
            record, staged, home = self.held_and_interrupted(kind)
            uid, content = record["id"], staged.read_bytes()
            state = json.loads(record["purge"]["stamp"])
            changed = [[*state[:i], state[i] + 1, *state[i + 1 :]] for i in range(4)]
            for wrong in ([1, 2, 3, 4, 5, 1], *changed):
                with self.subTest(kind, wrong=wrong):
                    self.save_start(uid, json.dumps(wrong))
                    error = self.purge(uid) or "purged"
                    path = str(home.relative_to(self.root))
                    self.assertIn(f"The journal entry of {path!r} has a damaged file state", error)
                    self.assertIn("Restore it first:", error)
                    self.assertEqual(staged.read_bytes(), content)
                    # An LRF has no clip ID. The message leads to its clip.
                    self.assertIn("find --volume T --path=v/b.mp4 --work-dir ", error)
                    self.assertEqual("It belongs to 'v/b.mp4'." in error, kind == "LRF")
            # The right state finds the hold. With a wrong one, the way out of the message works.
            self.save_start(uid, record["purge"]["stamp"])
            self.assertIn("is the same file as 'w/other.mp4'", self.purge(uid))
            self.save_start(uid, "[1, 2, 3, 4, 5, 1]")
            self.restore(uid)
            self.assertEqual(home.read_bytes(), content)

    def test_start_of_a_purge_without_a_usable_state(self):
        """Then each hold with the number, size and time of the file counts. Nothing else stops."""
        for kind in ("clip", "LRF", "edit"):
            for value in (None, 7, "", "{", "[1]", "[1, 2, 3, 4, 5.5, 1]"):
                with self.subTest(kind, value=value):
                    record, staged, _ = self.held_and_interrupted(kind)
                    uid, content = record["id"], staged.read_bytes()
                    self.save_start(uid, value)
                    error = self.purge(uid)
                    self.assertIn("is the same file as 'w/other.mp4'", error)
                    self.assertEqual(staged.read_bytes(), content)
                    self.end_hold(error)
                    # A purge of an earlier version can stop again in this one.
                    self.interrupt(uid)
                    self.assertIsNone(self.purge(uid))
                    self.assertFalse(staged.exists())

    def test_purge_of_an_edit_does_not_use_the_state_from_its_start(self):
        """Each hold with the number, size and time of the edit counts, as without this state.

        A refusal would block the volume for good, because nothing can restore an edit.
        """
        record, staged, _ = self.held_and_interrupted("edit")
        self.save_start(record["id"], "[1, 2, 3, 4, 5, 1]")
        error = self.purge(record["id"])
        self.assertIn("is the same file as 'w/other.mp4'", error)
        self.assertEqual(staged.read_bytes(), b"edited")
        self.end_hold(error)
        self.assertIsNone(self.purge(record["id"]))
        self.assertFalse(staged.exists())
        self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_file_that_changes_between_two_starts_of_a_purge(self):
        """The first start stopped before the file had its hidden name. The second saves anew."""
        for kind in ("clip", "LRF"):
            with self.subTest(kind):
                uid, stored, home = self.in_quarantine(kind)
                content = stored.read_bytes()
                first = self.interrupt(uid, "storage.move")
                self.assertTrue(stored.exists())
                stored.chmod(0o600)
                self.assertNotEqual(first["purge"]["stamp"], catalog.stamp(stored.stat()))
                self.protect_at(stored)
                batch = self.end_hold(self.purge(uid))
                self.interrupt(uid)
                self.assertFalse(stored.exists())
                self.invoke("tag", "undo", batch, "--apply")
                error = self.purge(uid) or "purged"
                self.assertIn("is the same file as 'w/other.mp4'", error)
                self.restore(uid)
                self.assertEqual(home.read_bytes(), content)

    def test_damaged_entry_from_an_earlier_place_of_the_volume(self):
        """It comes first in the journal. The states of the entries after it still count."""
        for damaged in (
            "7",
            "null",
            '"text"',
            "[]",
            "{}",
            "{",
            "[" * 200_000,
            '{"state": "restored", "stamp": 7, "original": 7}',
            '{"state": "restored", "stamp": 7, "original": "text"}',
            '{"state": ["purged"], "stamp": "[1]"}',
        ):
            with self.subTest(damaged=damaged[:60]):
                uid = self.protect_in_quarantine("protected", "b.mp4")
                self.restore(uid)
                place = json.dumps(["T", "/an/earlier/place", 1, "2"])
                with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
                    db.execute(
                        "INSERT INTO operations(rowid,id,volume,data) VALUES(-1,?,?,?)",
                        ("0" * 32, place, damaged),
                    )
                self.scan()
                self.decide("T", "v/b.mp4", "--reject")
                # Only the entry of the restored clip knows the state that the hold names.
                (error,) = self.freeze(code=2)["errors"]
                self.assertIn("'v/b.mp4' is the same file as 'w/b.mp4'", error["error"])
                self.end_hold(error["error"])
                self.assertIsNone(self.purge(self.rejected()))

    def test_damaged_hold_on_a_clip_with_the_name_of_a_purged_one(self):
        """The journal has no state of the purged clip. So the hold cannot be one on it."""
        uid, lrf = self.pair()
        self.assertIsNone(self.purge(uid))
        (self.root / "x").mkdir()
        (self.root / "x" / "b.mp4").write_bytes(b"another recording")
        self.scan()
        self.decide("T", "x/b.mp4", "--protect")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("UPDATE versions SET stamp='[1]'")
        self.assertIsNone(self.purge(lrf))

    def test_refusal_stops_only_its_own_clip(self):
        uid = self.protect_in_quarantine("protected", "other.mp4")
        self.decide("T", "v/c.mp4", "--reject")
        self.plan.unlink()
        self.invoke("plan", "--volume", "T", "--clip", "v/c.mp4", "--out", self.plan)
        self.approve("quarantine", "--plan", self.plan, "--apply")
        service = Purge(Session.recovery(self.db, self.home, "T"))
        ids = [entry["id"] for entry in service.listing()["entries"]]
        preview = service.preview({"ids": ids, "goal_bytes": 0})
        self.assertEqual([entry["id"] for entry in preview["blocked"]], [uid])
        (other,) = set(ids) - {uid}
        self.assertIsNone(self.purge(other))

    def test_path_that_shows_another_file_now(self):
        for path in ("w/b.mp4", "w/other.mp4"):
            with self.subTest(path):
                uid = self.protect_in_quarantine("protected", Path(path).name)
                self.link.mkdir()
                (self.root / path).write_bytes(b"another recording")
                self.scan()
                self.assertIn(path, self.protections())
                # The new recording has a decision of its own.
                self.decide("T", path, "--protect")
                self.assertIn(f"{path!r}", self.purge(uid))
                self.restore(uid)

    def test_trim_with_a_keep_under_the_other_path(self):
        """A trim may leave a Keep range alone, but a purge removes the whole original."""
        self.decided(self.kinds()["Keep segment"])
        before = json.loads(catalog.stamp(self.clip.stat()))
        uid = self.quarantine()
        self.link.unlink()
        self.scan()
        state = json.loads(catalog.stamp(self.stored(uid).stat()))
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        guards.check("v/b.mp4", before, [[5, 6]])
        with self.assertRaisesRegex(Stale, "under its other path 'w/b.mp4'. Restore it first."):
            guards.check("v/b.mp4", state, [[5, 6]], purge=True, earlier=[before])

    def test_healthy_clips_are_not_blocked(self):
        def renamed():
            # The protection of the old name stays saved.
            (self.root / "v" / "a.mp4").rename(self.root / "v" / "old.mp4")
            self.scan()
            self.set_duration()
            for name, protect in self.kinds("v/old.mp4").items():
                if name != "reference segment":
                    protect()
            self.clip.unlink()
            before = (self.root / "v" / "old.mp4").stat().st_ctime_ns
            (self.root / "v" / "old.mp4").rename(self.clip)
            shutil.copyfile(self.clip, self.root / "v" / "a.mp4")
            if self.clip.stat().st_ctime_ns == before:
                self.skipTest("This drive keeps the change time of a renamed file.")
            self.scan()

        def copied():
            (self.root / "x").mkdir()
            for name in ("b.mp4", "other.mp4"):
                shutil.copy2(self.clip, self.root / "x" / name)
            self.scan()
            self.set_duration()
            for path in ("x/b.mp4", "x/other.mp4"):
                for protect in self.kinds(path, "v/a.mp4").values():
                    protect()

        def protected_before():
            self.decide("T", "v/b.mp4", "--protect")
            self.decide("T", "v/b.mp4", "--undecided")

        def neighbors():
            for path in ("v/a.mp4", "v/c.mp4"):
                self.kinds(path)["protected"]()

        for change in (renamed, copied, protected_before, neighbors):
            for interrupted in (False, True):
                with self.subTest(change.__name__, interrupted=interrupted):
                    uid = self.plain(change)
                    self.scan()
                    if interrupted:
                        self.interrupt(uid)
                    self.assertIsNone(self.purge(uid))

    def test_names_with_accents(self):
        for form in ("NFC", "NFD"):
            for other in ("NFC", "NFD"):
                with self.subTest(form, other=other):
                    self.start("ac")
                    self.link.unlink()
                    name, saved = (unicodedata.normalize(f, "é.mp4") for f in (form, other))
                    self.clip = self.root / "v" / name
                    self.clip.write_bytes(b"0123456789")
                    self.scan()
                    (path,) = (p for p in self.protections() if p not in ("v/a.mp4", "v/c.mp4"))
                    self.decide("T", path, "--reject")
                    self.plan.unlink(missing_ok=True)
                    self.invoke("plan", "--volume", "T", "--clip", path, "--out", self.plan)
                    self.approve("quarantine", "--plan", self.plan, "--apply")
                    (entry,) = Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"]
                    # A drive can return the accents of the name in another form.
                    self.journal(lambda e, saved=saved: {**e, "path": f"v/{saved}"})
                    self.assertIsNone(self.purge(entry["id"]))

    def test_restored_and_rejected_again(self):
        uid = self.plain()
        self.restore(uid)
        self.scan()
        self.decide("T", "v/b.mp4", "--protect")
        self.freeze(code=2)
        self.decide("T", "v/b.mp4", "--undecided")
        self.decide("T", "v/b.mp4", "--reject")
        self.freeze()
        self.approve("quarantine", "--plan", self.plan, "--apply")
        entries = Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"]
        (new,) = (entry["id"] for entry in entries if entry["id"] != uid)
        self.assertIsNone(self.purge(new))

    def test_entry_of_an_earlier_version(self):
        def without_stamp(entry):
            del entry["stamp"]
            return entry

        uid = self.plain()
        self.journal(without_stamp)
        self.assertIsNone(self.purge(uid))
        # The state in quarantine is enough for a protection that was saved there.
        for kind in ("protected", "Keep segment"):
            uid = self.protect_in_quarantine(kind, "other.mp4")
            self.journal(without_stamp)
            self.assertIn("'w/other.mp4'", self.purge(uid))
            self.restore(uid)
        # The guide says to mount the other path again before such a purge.
        for name in ("protected", "Keep segment"):
            self.decided(self.kinds()[name])
            uid = self.quarantine()
            self.journal(without_stamp)
            self.scan()
            self.assertIn("'w/b.mp4'", self.purge(uid))
            self.restore(uid)

    def test_entry_with_the_state_of_another_file(self):
        for key in ("stamp", "stored_stamp"):
            uid = self.plain()
            self.journal(lambda e, key=key: {**e, key: "[1, 2, 3, 4, 5, 1]"})
            error = self.purge(uid)
            self.assertIn("'v/b.mp4' has a damaged file state", error)
            self.assertIn("Restore it first:", error)
            self.restore(uid)
            self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_drive_that_keeps_the_time_of_a_moved_file(self):
        """Such a drive cannot tell a renamed clip from one that is mounted twice."""
        for name, blocked in (("other.mp4", False), ("b.mp4", True)):
            for kind in self.kinds():
                with self.subTest(kind, name=name):
                    uid = self.protect_in_quarantine(kind, name)
                    state = json.loads(catalog.stamp(self.stored(uid).stat()))
                    guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
                    earlier = [*state[:4], state[4] - 1, state[5]]
                    with self.assertRaisesRegex(Stale, f"'w/{name}'"):
                        guards.check("v/b.mp4", state, [], purge=True, earlier=[earlier])
                    try:
                        guards.check("v/b.mp4", state, [], purge=True, earlier=[state])
                        self.assertFalse(blocked)
                    except Stale as exc:
                        self.assertTrue(blocked, exc)

    def test_new_clip_with_the_number_of_a_purged_file(self):
        """The LRF file of a purged clip has its own purge. The clip itself is gone."""
        self.start()
        self.scan_before()
        self.set_duration()
        for protect in self.kinds("v/b.mp4", "v/a.mp4").values():
            protect()
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        state = json.loads(catalog.stamp(self.clip.stat()))
        for change in (0, 1):
            # A copy can also have the size and the time of the purged clip.
            identity = [*state[:3], state[3] + change, "sha"]
            for path in ("x/b.mp4", "x/z.mp4"):
                with self.subTest(path, change=change):
                    guards.check(path, identity, [], purge=True, gone=True)
        # A second mount of the same folder still counts.
        with self.assertRaisesRegex(Stale, "'v/b.mp4'"):
            guards.check("w/b.mp4", [*state[:4], "sha"], [], purge=True, gone=True)

    def test_old_path_reused_after_original_was_dragged_out(self):
        uid = self.plain()
        moved = self.stored(uid).rename(self.root / "moved.mp4")
        self.clip.write_bytes(b"another recording")
        error = self.purge(uid)
        self.assertIn("Never replace another file.", error)
        self.assertIn("new empty folder", error)
        self.assertNotIn("Move it back", error)
        self.assertEqual(self.clip.read_bytes(), b"another recording")
        self.assertEqual(moved.read_bytes(), b"0123456789")

    def test_clip_that_was_dragged_out_of_quarantine(self):
        for place, scanned in (("x/b.mp4", True), ("x/b.mp4", False), ("../away.mp4", True)):
            with self.subTest(place, scanned=scanned):
                uid = self.plain()
                (self.root / "x").mkdir()
                moved = self.stored(uid).rename(self.root / place)
                if scanned:
                    self.scan()
                error = self.purge(uid)
                self.assertIn("'v/b.mp4' is not in its quarantine folder any more.", error)
                found = scanned and place in self.protections()
                self.assertEqual("It is now 'x/b.mp4'." in error, found)
                self.assertIn("Move the missing file back only if the destination is empty.", error)
                self.assertIn("Never replace another file.", error)
                self.assertNotIn("Restore it first", error)
                with patch("sys.stderr", io.StringIO()) as text:
                    self.restore(uid, code=2)
                advice = "Never replace another file."
                self.assertIn(advice, text.getvalue())
                self.assertTrue(moved.exists())
                # Do what both messages say.
                moved.rename(self.clip)
                error = self.purge(uid)
                self.assertIn("It is back at its old path. Restore it to end this entry.", error)
                self.restore(uid)
                self.assertEqual(self.clip.read_bytes(), b"0123456789")
                (entry,) = Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"]
                self.assertEqual(entry["state"], "restored")
                self.scan()
                self.decide("T", "v/b.mp4", "--reject")
                self.freeze()
