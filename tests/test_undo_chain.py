"""The first refusal of an undo says whether the way through the later changes ends well."""

import contextlib
import io
import json
import math
import os
import random
import re
import shlex
import shutil
import sqlite3
import threading
import time
import unittest
from collections import Counter
from contextlib import closing
from unittest.mock import patch

from pyvidsort import catalog, duplicates, failures, label_file, library, mounts, undo_trial
from pyvidsort.cli import main
from pyvidsort.library_web import Library
from pyvidsort.resources import BYTES_REACHED, TIME_REACHED, BudgetReached
from pyvidsort.review import Blocked, Stale
from pyvidsort.web import for_page
from tests import test_undo
from tests.test_other_volumes import SHARE
from tests.test_silent_volumes import ShareCase
from tests.test_web import ReviewFixture

NAMES = test_undo.NAMES
VAIN = "Do not undo later changes for this: this batch cannot be undone after that either."
NO_WAY = "pyvidsort found no way to undo this batch."
FORK = "The undo needs another copy that is not rejected."
UNTESTED = "pyvidsort has not tested whether all steps up to your undo work: "
ACCEPT = "Decide first whether you want that. Only then undo this change:"
UNKNOWN = "pyvidsort cannot tell yet whether this undo can work."
HOLD = "An undo would reject 'a.mp4' again, but a hold protects it."
UNIQUE = "An undo would reject 'b.mp4' again. Keep an exact survivor."
SLOW = "It then compares the whole file with a copy, which can take long."


class Steps(test_undo.Commands):
    save = test_undo.StepTests.save
    step = test_undo.StepTests.step
    reach = test_undo.StepTests.reach
    copy = test_undo.StepTests.copy
    suggest = test_undo.StepTests.suggest

    def setUp(self):
        super().setUp()
        self.home = self.base / "my work"
        # A slow computer must not change the answers. The tests of the limit set their own end.
        limit = patch.object(undo_trial, "TRIAL_SECONDS", 600)
        limit.start()
        self.addCleanup(limit.stop)

    def everything(self):
        """All that a refusal must leave as it is: labels, history, catalog and files."""
        found = {}
        for name in ("review.sqlite", "catalog.sqlite"):
            with closing(sqlite3.connect(self.home / name)) as db:
                found[name] = list(db.iterdump())
        return found, sorted(str(path) for path in self.home.rglob("*"))

    def refused(self, batch, *parts):
        """A refusal without a command, which changes nothing. Return its text."""
        before = self.everything()
        for apply in ("--apply", "--preview"):
            error, words = self.step(batch) if apply == "--apply" else (self.preview(batch), None)
            self.assertIsNone(words, error)
            self.assertNotIn("pyvidsort tag undo", error)
            for part in parts:
                self.assertIn(part, error)
        self.assertEqual(self.everything(), before)
        return error

    def preview(self, batch):
        return self.report("tag", "undo", batch, code=2)["errors"][0]["error"]

    def passing(self, batch, *parts):
        """A refusal for now. It does not claim that the undo is impossible."""
        error = self.refused(batch, UNKNOWN, *parts)
        self.assertNotIn("cannot be undone", error)
        self.assertNotIn(library.BY_HAND, error)
        return error


class ChainTests(Steps, unittest.TestCase):
    def test_keep_after_a_reject(self):
        """The first sequence of the issue."""
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        self.save(("decide", "--reject", "--reason", "x"))
        keep = self.save(("decide", "--keep"))
        self.save(("tag", "add", "--rating", "5"))
        error = self.refused(keep, HOLD, VAIN)
        text = f"'a.mp4' was changed after this batch. {VAIN} {HOLD} {library.BY_HAND}"
        self.assertEqual(error, text)
        (data,) = self.state("a.mp4")
        self.assertEqual((data["rating"], data["choice"]), (5, "keep"))
        self.assertEqual(self.held(), {"a.mp4"})

    def test_keep_after_a_reject_without_a_copy(self):
        """The second sequence. The way would take the Keep, and with it the protection."""
        self.ready()
        reject = self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4")
        undecided = self.save(("decide", "--undecided"), "b.mp4")
        self.save(("decide", "--keep"), "b.mp4")
        self.refused(undecided, UNIQUE, VAIN)
        self.refused(reject, UNIQUE, f"The later batch {undecided} cannot be undone.")
        self.assertEqual(self.held(), {"b.mp4"})
        # With a copy, the same way works. The trial must not see the Keep that is still saved.
        self.copy("b.mp4", "copy.mp4")
        self.scan("--profile", "inventory")
        self.assertIsNotNone(self.step(reject)[1])
        self.assertEqual(self.reach(reject), "")
        self.assertEqual(self.state("b.mp4"), [library.EMPTY])

    def test_way_that_brings_back_the_reason_of_an_earlier_choice(self):
        self.ready()
        self.save(("decide", "--keep", "--reason", "best sound"), "b.mp4")
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("decide", "--later"), "a.mp4", "b.mp4")
        kept = {**library.EMPTY, "choice": "keep", "reason": "best sound"}
        self.assertEqual(self.state("b.mp4"), [{**library.EMPTY, "choice": "later"}])
        error, words = self.step(first)
        self.assertIn(
            "1 other clip changes: 'b.mp4' loses Later; 'b.mp4' gets Keep, reason again.", error
        )
        self.assertIsNotNone(words)
        self.assertEqual(self.reach(first), "")
        self.assertEqual(self.state("a.mp4", "b.mp4"), [library.EMPTY, kept])

    def test_the_way_leaves_no_trace(self):
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), *NAMES)
        for word in ("two", "three", "four"):
            last = self.save(("tag", "add", "--tag", word), "b.mp4")
        before = self.everything()
        error, words = self.step(first)
        self.assertEqual((words[2], self.everything()), (last, before))
        self.assertNotIn("take long", error)
        self.assertEqual(self.reach(first), "")

    def test_only_the_last_clip_of_a_batch_blocks(self):
        """The reason names the clip, also if another clip has the later change."""
        self.ready()
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4")
        batch = self.save(("decide", "--undecided", "--reason", "x"), "a.mp4", "b.mp4", "c.mp4")
        self.save(("tag", "add", "--tag", "one"), "a.mp4")
        error = self.refused(batch, UNIQUE, VAIN, "'a.mp4' was changed after this batch.")
        self.assertIn("An undo needs all 3 clips of the batch.", error)

    def test_later_batch_that_a_good_step_hides(self):
        """The newest batch can go, but the one below it cannot. The refusal names that one."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4")
        both = self.save(("decide", "--undecided", "--reason", "x"), "a.mp4", "b.mp4")
        self.save(("tag", "add", "--tag", "two"), "a.mp4")
        self.save(("tag", "add", "--tag", "two"), "b.mp4")
        self.refused(first, f"The later batch {both} cannot be undone.", UNIQUE)

    def test_undo_that_the_damaged_history_hides(self):
        """The undo of the later batch works, but nobody can tell afterwards what it took back."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        both = self.save(("tag", "add", "--tag", "two"), "a.mp4", "b.mp4")
        self.undo(self.save(("tag", "add", "--tag", "three"), "b.mp4"))
        self.sql("UPDATE changes SET data='x' WHERE batch=? AND id=?", both, self.uid("a.mp4"))
        error = self.refused(first, VAIN, undo_trial.UNTRACED)
        self.assertNotIn(both, error)
        # This is what would happen on that way.
        self.undo(both)
        self.assertIn("Damaged history entry", self.undo(first, code=2))

    def test_refusal_for_a_batch_does_not_save_a_correction(self):
        """The page has more to restore with its undo. The trial must not do that."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"))
        self.save(("tag", "add", "--tag", "two"))
        restored = []
        with (
            closing(catalog.connect(self.home)) as index,
            library.connect(self.home) as db,
            self.assertRaisesRegex(Stale, "First undo this later change"),
        ):
            library.undo(index, self.home, db, first, True, restore=restored.append)
        self.assertEqual(restored, [])

    def test_accepted_suggestion_on_the_way(self):
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"))
        accepted = self.report("suggestions", "accept", self.suggest(), "--apply")["batch"]
        before = self.everything()
        self.assertEqual(self.step(first)[1][2], accepted)
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.sql("SELECT state FROM suggestions"), [("accepted",)])
        self.assertEqual(self.reach(first), "")

    def test_random_ways(self):
        """Walk each way to its end. A command leads to a finished undo, a refusal is right."""
        counts = Counter()
        for seed in range(100, 112):
            with self.subTest(seed=seed):
                self.home = self.base / f"work {seed}"
                self.saved = self.base / f"saved {seed}"
                self.random_steps(random.Random(seed), counts)
        self.assertGreater(counts["way"], 10)
        self.assertGreater(counts["vain"], 5)

    random_steps = test_undo.StepTests.random_steps

    def check_step(self, batch):
        error, words = self.step(batch)
        if not error:
            return "undone"
        if "was changed after this batch" not in error or UNKNOWN in error:
            return "other"
        shutil.copytree(self.home, self.saved)
        try:
            if words:
                self.assertEqual(self.reach(batch), "")
                return "way"
            self.assertFalse(self.walk(batch), error)
            return "vain"
        finally:
            shutil.rmtree(self.home)
            self.saved.rename(self.home)

    def walk(self, batch):
        """Undo later batches as long as one can go. Say whether the batch itself can go then."""
        with closing(catalog.connect(self.home)) as index, library.connect(self.home) as db:
            todo = [batch]
            while todo:
                try:
                    library.take_back(index, self.home, db, todo[-1], True, None, ())
                    todo.pop()
                except library.Later as exc:
                    todo.append(exc.batch)
                except ValueError:
                    return False
            return True


class CauseTests(Steps, unittest.TestCase):
    """What stops an undo only for now has its own text, with the step that helps."""

    def other_volume(self):
        """Return a batch whose later batch also has a clip on another volume, and that folder."""
        self.ready()
        self.other = self.base / "OTHER"
        self.other.mkdir()
        (self.other / "z.mp4").write_bytes(b"z" * 5000)
        self.scan_other()
        first = self.save(("tag", "add", "--tag", "one"))
        self.save(("tag", "add", "--tag", "two"), "a.mp4", "z.mp4")
        return first

    def scan_other(self):
        self.report("scan", self.other, "--volume", "OTHER", "--profile", "inventory")

    def test_drive_and_scan_of_a_later_batch(self):
        first = self.other_volume()
        away = self.other.rename(self.base / "away")
        self.passing(first, "volume 'OTHER' with 'z.mp4' is not connected", "Connect it, then")
        away.rename(self.other)
        self.sql("UPDATE roots SET complete=0 WHERE name='OTHER'", name="catalog.sqlite")
        self.passing(first, "last scan of volume 'OTHER' did not finish. Scan it, then repeat")
        self.sql("UPDATE roots SET complete=1", name="catalog.sqlite")
        self.sql("UPDATE clips SET stamp='x' WHERE root='OTHER'", name="catalog.sqlite")
        self.passing(
            first,
            "Damaged catalog entry of 'z.mp4' on volume 'OTHER'. Scan that volume again first.",
        )
        self.scan_other()
        self.assertEqual(self.reach(first), "")

    def test_volume_that_is_not_in_the_catalog(self):
        first = self.other_volume()
        self.sql("DELETE FROM roots WHERE name='OTHER'", name="catalog.sqlite")
        self.passing(first, "Volume 'OTHER' of 'z.mp4' is not in the catalog. Scan it, then")

    def test_damaged_entry_with_a_good_stamp(self):
        first = self.other_volume()
        self.sql("UPDATE clips SET protections='x' WHERE root='OTHER'", name="catalog.sqlite")
        self.passing(first, "Damaged catalog entry of 'z.mp4' on volume 'OTHER'.")

    def test_lasting_cause_is_not_called_temporary(self):
        first = self.other_volume()
        (self.other / "z.mp4").unlink()
        self.scan_other()
        error = self.refused(first, "'z.mp4' is not in the list of the last scan")
        self.assertNotIn(UNKNOWN, error)
        self.assertIn(library.BY_HAND, error)

    def rejected(self):
        """Return a batch whose undo rejects a clip with a copy again, after one later change."""
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        self.save(("decide", "--reject"))
        batch = self.save(("decide", "--undecided"))
        self.save(("tag", "add", "--tag", "one"))
        return batch

    def test_pause_file(self):
        batch = self.rejected()
        pause = self.home / "pause"
        pause.touch()
        self.passing(batch, "Paused. Remove the work directory's pause file and rerun.")
        pause.unlink()
        self.assertEqual(self.reach(batch), "")

    def test_damaged_entry_of_the_copy(self):
        batch = self.rejected()
        self.sql("UPDATE clips SET protections='x' WHERE path='copy.mp4'", name="catalog.sqlite")
        self.passing(
            batch,
            "Damaged catalog entry of 'copy.mp4' on volume 'SHOOT'. Scan that volume again first.",
        )
        self.scan("--profile", "inventory")
        self.assertEqual(self.reach(batch), "")

    def test_clip_that_no_scan_could_read(self):
        """The next scan can read it, so the undo is not impossible. Its hold is another matter."""
        batch = self.rejected()
        sql = "UPDATE clips SET protections=? WHERE path='a.mp4'"
        for reasons in ([failures.REASON], [failures.ACTIVE, failures.REASON], [failures.ACTIVE]):
            with self.subTest(reasons):
                self.sql(sql, json.dumps(reasons), name="catalog.sqlite")
                self.passing(batch, "cannot be rejected.", failures.advice(reasons))
        self.sql(sql, "[]", name="catalog.sqlite")
        self.assertEqual(self.reach(batch), "")

    def test_hold_under_another_name(self):
        """The drive finds this clip also under the held name. Such a hold is no silent drive."""
        batch = self.rejected()
        with library.connect(self.home) as db, db:
            data = {**library.EMPTY, "favorite": True}
            library.write(db, "x" * 32, "SHOOT", "A.mp4", 1, library.EMPTY, data, "x", "manual")
        later = self.sql("SELECT batch FROM changes WHERE batch!='x' ORDER BY rowid DESC LIMIT 1")
        with patch.object(catalog, "same_place", return_value=True):
            for kind in ("last step", "alone"):
                with self.subTest(kind):
                    before = self.everything()
                    (entry,) = self.report("tag", "undo", batch, code=2)["errors"]
                    self.assertEqual(self.everything(), before)
                    error = entry["error"]
                    self.assertIn("'a.mp4' is on hold.", error)
                    self.assertIn("'A.mp4', not in the list of the last scan · favorite", error)
                    self.assertNotIn("tag undo", error)
                    self.assertNotIn(UNKNOWN, error)
                    self.assertNotIn(UNTESTED, error)
                    self.assertEqual(VAIN in error, kind == "last step")
                    self.assertEqual((entry["cause"], entry["path"]), ("hold", "a.mp4"))
                self.sql("DELETE FROM changes WHERE batch=?", *later[0])
                self.sql(
                    "UPDATE library SET revision=2, data=(SELECT data FROM changes WHERE batch=?) "
                    "WHERE path='a.mp4'",
                    batch,
                )

    def test_unknown_kind_of_refusal(self):
        """Nobody has said that it lasts, so it is no proof. The reason is still there."""
        batch, blocked = self.rejected(), Blocked("Something new.", cause="new")
        with patch.object(library, "check_hold", side_effect=blocked):
            error = self.refused(batch, NO_WAY, "Something new.")
        self.assertNotIn(VAIN, error)
        self.assertNotIn(UNKNOWN, error)

    def test_hold_in_the_copy_of_the_labels(self):
        """The trial has its own labels. The text must not tell about the saved ones."""
        self.ready()
        uid = self.uid("a.mp4")
        with library.connect(self.home) as db, undo_trial.rehearsal(db, math.inf) as copied:
            data = {**library.EMPTY, "favorite": True}
            for clip, words in ((uid, "To take back a hold of the clip in"), ("x" * 32, "Earlier")):
                library.write(copied, clip, "SHOOT", "a.mp4", 1, library.EMPTY, data, "x", "manual")
                with self.assertRaisesRegex(Blocked, words):
                    library.check_hold(self.home, "SHOOT", "a.mp4", copied)

    def test_damaged_labels_of_the_copy(self):
        """No scan can repair them, so this cause does not end."""
        batch = self.rejected()
        copied = self.uid("copy.mp4")
        self.run_on(("tag", "add", "--tag", "one", "--apply"), "copy.mp4")
        self.sql("UPDATE library SET data='x' WHERE id=?", copied)
        error = self.refused(batch, VAIN, "Damaged labels of 'copy.mp4'", library.RESTORE)
        self.assertNotIn(UNKNOWN, error)
        self.assertNotIn(library.BY_HAND, error)

    def test_two_copies_with_different_damage(self):
        """A scan repairs one of them, and one readable copy is enough. So this cause can end."""
        batch = self.rejected()
        self.copy("a.mp4", "second.mp4")
        self.scan("--profile", "inventory")
        self.run_on(("tag", "add", "--tag", "one", "--apply"), "second.mp4")
        self.sql("UPDATE library SET data='x' WHERE path='second.mp4'")
        self.sql("UPDATE clips SET protections='x' WHERE path='copy.mp4'", name="catalog.sqlite")
        self.passing(
            batch, "Damaged catalog entry of 'copy.mp4' on", "Damaged labels of 'second.mp4'"
        )
        self.scan("--profile", "inventory", code=1)
        self.assertEqual(self.reach(batch), "")

    def test_damaged_labels_of_a_later_batch(self):
        """No command can change these labels, so the refusal must not advise it."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        both = self.save(("tag", "add", "--tag", "two"), "a.mp4", "b.mp4")
        uid = self.uid("b.mp4")
        self.sql("UPDATE library SET data='x' WHERE id=?", uid)
        error = self.refused(first, f"The later batch {both} cannot be undone.", library.RESTORE)
        self.assertNotIn(library.BY_HAND, error)
        self.report("tag", "add", uid, "--tag", "three", code=2)

    def test_changed_file(self):
        batch = self.rejected()
        for name in ("copy.mp4", "a.mp4"):
            with self.subTest(name):
                (self.root / name).write_bytes(b"another recording")
                text = f"Could not read '{name}': File changed since inventory. Check the drive"
                error = self.passing(batch, text)
                self.assertIn("scan the volume again. Then repeat the undo.", error)
        # After the scan, the answer is certain.
        self.scan("--profile", "inventory")
        self.assertNotIn(UNKNOWN, self.step(batch)[0])

    def test_errors_and_limits_during_the_trial(self):
        batch = self.rejected()
        for error, text in (
            (OSError(5, "Input/output error"), "Could not read a file: Input/output error."),
            (PermissionError(13, "Permission denied"), "Permission denied. Check the drive"),
            (BudgetReached(BYTES_REACHED), f"{BYTES_REACHED}."),
        ):
            with self.subTest(text), patch.object(duplicates, "identical", side_effect=error):
                self.passing(batch, text)
        # An error of an unknown kind is a refusal too, and no traceback.
        with patch.object(duplicates, "identical", side_effect=ValueError):
            self.refused(batch, NO_WAY, "ValueError")
        self.assertEqual(self.reach(batch), "")


class ForkTests(Steps, unittest.TestCase):
    """Another change can bring back the copy that a Reject needs."""

    def rejects(self, *before):
        """Reject the copy after a decision. Return the batches in their order."""
        self.copy("a.mp4", "b.mp4")
        self.ready()
        batches = [self.save(command, "a.mp4", "b.mp4") for command in before]
        batches.append(self.save(("decide", "--reject"), "a.mp4"))
        batches.append(self.save(("decide", "--undecided"), "a.mp4"))
        batches.append(self.save(("decide", "--reject"), "b.mp4"))
        batches.append(self.save(("tag", "add", "--rating", "5"), "a.mp4"))
        return batches

    def printed(self, batch):
        """Run each printed command until the undo works. Return the batches in their order."""
        found = []
        while True:
            error, words = self.step(batch)
            if not error:
                return found
            self.assertIsNotNone(words, error)
            found.append(words[2])
            self.assertEqual(FORK in error, words[2] in self.forks, error)
            self.undo(words[2])

    def test_reject_of_the_copy(self):
        _, undecided, copy, rating = self.rejects()
        self.forks = {copy}
        self.assertEqual(self.printed(undecided), [rating, copy])

    def test_reject_of_the_copy_on_a_longer_way(self):
        first, reject, undecided, copy, rating = self.rejects(("tag", "add", "--tag", "one"))
        self.forks = {copy}
        self.assertEqual(self.printed(first), [rating, copy, undecided, reject])
        self.assertEqual(self.state("a.mp4", "b.mp4"), [library.EMPTY] * 2)

    def test_text_names_the_rejected_copy(self):
        _, undecided, copy, rating = self.rejects()
        self.undo(rating)
        error, words = self.step(undecided)
        text = "An undo would reject 'a.mp4' again. Keep an exact survivor. Every other copy is "
        self.assertTrue(error.startswith(text + "rejected: 'b.mp4'."), error)
        self.assertEqual(words[2], copy)

    def test_second_copy_if_the_first_one_must_stay_rejected(self):
        """The newest Reject is of a clip that is gone since then. The other fork leads on."""
        self.copy("a.mp4", "b.mp4")
        self.copy("a.mp4", "d.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        other = self.save(("decide", "--reject"), "b.mp4")
        both = self.save(("decide", "--reject", "--acknowledge-unique"), "c.mp4", "d.mp4")
        self.forks = {other}
        (self.root / "c.mp4").unlink()
        self.scan("--profile", "inventory")
        self.undo(both, code=2)
        self.assertEqual(self.printed(undecided), [other])

    def test_newest_reject_of_two_copies(self):
        self.copy("a.mp4", "b.mp4")
        self.copy("a.mp4", "c.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        for name in ("b.mp4", "c.mp4"):
            copy = self.save(("decide", "--reject", "--acknowledge-unique"), name)
        self.forks = {copy}
        self.assertEqual(self.printed(undecided), [copy])
        self.assertEqual(self.state("b.mp4")[0]["choice"], "reject")

    def test_earlier_reject_of_the_copy_does_not_matter(self):
        """Only the last Reject counts. The first one has a clip that is gone since then."""
        self.copy("a.mp4", "b.mp4")
        self.ready()
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4", "c.mp4")
        self.save(("decide", "--undecided"), "b.mp4")
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        copy = self.save(("decide", "--reject"), "b.mp4")
        (self.root / "c.mp4").unlink()
        self.scan("--profile", "inventory")
        self.forks = {copy}
        self.assertEqual(self.printed(undecided), [copy])

    def test_undo_that_rejected_the_copy_again(self):
        _, undecided, copy, rating = self.rejects()
        self.undo(rating)
        back = self.save(("decide", "--undecided"), "b.mp4")
        again = self.undo(back)["batch"]
        self.assertNotEqual(again, copy)
        self.forks = {copy}
        self.assertEqual(self.printed(undecided), [copy])

    def test_rejected_copy_next_to_a_damaged_one(self):
        """The damage is not the last word if the undo of another Reject gives the copy."""
        self.copy("a.mp4", "d.mp4")
        for name, text in (
            ("review.sqlite", "UPDATE library SET data='x' WHERE path='d.mp4'"),
            ("catalog.sqlite", "UPDATE clips SET protections='x' WHERE path='d.mp4'"),
        ):
            with self.subTest(name):
                self.copy("a.mp4", "b.mp4")
                self.ready()
                self.save(("tag", "add", "--tag", name), "d.mp4")
                self.save(("decide", "--reject"), "a.mp4")
                undecided = self.save(("decide", "--undecided"), "a.mp4")
                copy = self.save(("decide", "--reject"), "b.mp4")
                self.sql(text, name=name)
                self.forks = {copy}
                error, _ = self.step(undecided)
                self.assertIn("Every other readable copy is rejected: 'b.mp4'. Damaged ", error)
                self.assertEqual(self.printed(undecided), [copy])
                self.undo(undecided, code=2)
                shutil.rmtree(self.home)

    def test_fork_after_another_order_failed(self):
        """The way itself brings back the Reject, and no other order avoids that."""
        self.copy("a.mp4", "b.mp4")
        self.ready()
        first = self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        copy = self.save(("decide", "--reject"), "b.mp4")
        both = self.save(("tag", "add", "--tag", "one"), "a.mp4", "b.mp4")
        last = self.save(("decide", "--undecided"), "b.mp4")
        self.forks = {copy}
        self.assertEqual(self.printed(first), [last, both, copy, undecided])

    def test_cause_that_can_end_on_one_of_two_ways(self):
        for name in ("b.mp4", "d.mp4"):
            self.copy("a.mp4", name)
        (self.root / "e.mp4").write_bytes(b"small")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        good = self.save(("decide", "--reject"), "b.mp4")
        self.save(("decide", "--reject", "--acknowledge-unique"), "d.mp4", "e.mp4")
        (self.root / "e.mp4").write_bytes(b"other")
        self.forks = {good}
        self.assertEqual(self.printed(undecided), [good])

    def test_cause_that_can_end_on_the_only_way(self):
        self.copy("a.mp4", "b.mp4")
        (self.root / "e.mp4").write_bytes(b"small")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4", "e.mp4")
        (self.root / "e.mp4").write_bytes(b"other")
        self.passing(undecided, "rejected: 'b.mp4'", "Could not read 'e.mp4'")

    def test_only_copies_outside_of_the_batch_are_named(self):
        for name in ("b.mp4", "c.mp4"):
            self.copy("a.mp4", name)
        self.ready()
        self.save(("decide", "--reject"), "a.mp4", "b.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4", "b.mp4")
        copy = self.save(("decide", "--reject"), "c.mp4")
        self.assertIn("Every other copy is rejected: 'c.mp4'. ", self.step(undecided)[0])
        self.forks = {copy}
        self.assertEqual(self.printed(undecided), [copy])

    def test_no_way_is_no_proof(self):
        """The only fork ends at a clip that is gone. The text names all that blocks."""
        self.copy("a.mp4", "b.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4", "c.mp4")
        rating = self.save(("tag", "add", "--rating", "5"), "a.mp4")
        (self.root / "c.mp4").unlink()
        self.scan("--profile", "inventory")
        copy, gone = "Every other copy is rejected: 'b.mp4'.", "'c.mp4' is not in the list"
        for _ in range(2):
            error = self.refused(undecided, NO_WAY, copy, gone, "so there can be a way")
            self.assertNotIn("batch cannot be undone after", error)
            self.assertEqual(error.count(library.BY_HAND), 1)
            self.assertEqual(error.count(copy), 1)
            if self.state("a.mp4")[0]["rating"]:
                self.undo(rating)

    def test_other_order_of_the_same_steps(self):
        """The newest change of c.mp4 must wait, or no copy is left on the way."""
        for name in ("b.mp4", "c.mp4"):
            self.copy("a.mp4", name)
        self.ready()
        first = self.save(("decide", "--reject"), "c.mp4")
        rating = self.save(("tag", "add", "--rating", "5"), *NAMES)
        third = self.save(("decide", "--undecided"), "c.mp4")
        both = self.save(("decide", "--reject"), "a.mp4", "b.mp4")
        last = self.save(("decide", "--undecided"), "b.mp4")
        self.forks = {both}
        self.assertEqual(self.printed(first), [last, both, third, rating])
        self.assertEqual(self.state(*NAMES), [library.EMPTY] * 3)

    def test_lasting_reason_ends_the_trial_early(self):
        """The Keep is named at once, without the undo of each change after it."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("tag", "add", "--tag", "two"), "a.mp4", "b.mp4")
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4")
        keep = self.save(("decide", "--keep"), "b.mp4")
        for rating in "12345":
            self.save(("tag", "add", "--rating", rating), "b.mp4")
        with patch.object(library, "take_back", wraps=library.take_back) as tried:
            error, _ = self.step(first)
        self.assertIn(f"The later batch {keep} cannot be undone.", error)
        self.assertLess(tried.call_count, 5)

    def test_batch_of_the_trial_is_never_named(self):
        """An undo of the trial has a number that no other command knows."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"))
        self.save(("tag", "add", "--tag", "two"))
        real, made = library.take_back, []

        def take_back(catalog_db, home, db, batch, apply, *rest):
            if made:
                raise library.Later("", made[0], "")
            report = real(catalog_db, home, db, batch, apply, *rest)
            made.extend([report["batch"]] if apply else [])
            return report

        with patch.object(library, "take_back", take_back):
            error, words = self.step(first)
        self.assertIsNone(words)
        self.assertIn(undo_trial.UNTRACED, error)
        self.assertNotIn(made[0], error)


class SilentTests(ShareCase):
    """A later batch also has a clip on a share that does not answer."""

    def setUp(self):
        super().setUp()
        self.first = self.invoke("tag", "add", self.a, "--tag", "one")["batch"]
        self.later = self.invoke("tag", "add", self.a, "--tag", "two")["batch"]
        with library.connect(self.home) as db, db:
            (saved,) = db.execute("SELECT data FROM library WHERE id=?", (self.z,)).fetchone()
            before = json.loads(saved)
            data = {**before, "rating": 4}
            library.write(db, self.z, "NAS", "day/z.mp4", 2, before, data, self.later, "manual")
        self.saved = self.rows()

    def test_not_tested_is_no_refusal_for_ever(self):
        with self.mounted():
            for more in ((), ("--apply",)):
                self.started.clear()
                text = self.refused("tag", "undo", self.first, *more)
                self.assertIn(UNKNOWN, text)
                self.assertNotIn("cannot be undone", text)
                self.assertNotIn(library.BY_HAND, text)
                self.assertEqual(len(self.started), 1)

    def test_limit_of_the_trial_ends_the_wait(self):
        """The refusal comes after the shorter limit, and it still names the volume."""
        with self.mounted(limit=60), patch.object(undo_trial, "TRIAL_SECONDS", 1):
            began = time.monotonic()
            (error,) = self.invoke("tag", "undo", self.first, code=2)["errors"]
            self.assertLess(time.monotonic() - began, 20)
        self.assertEqual((error["cause"], error["volume"]), ("unreachable", "NAS"))
        self.assertIn(UNKNOWN, error["error"])

    def test_silence_is_known_on_both_sides(self):
        """Neither the trial nor the undo waits for a share that did not answer the other."""
        root = {"name": "NAS", "path": str(self.other), "device": SHARE, "inode": 1}
        for trial_first in (False, True):
            with self.subTest(trial_first=trial_first), self.mounted():
                drives = mounts.Drives(self.home)
                pair = [drives, drives.within(time.monotonic() + 60)]
                for part in reversed(pair) if trial_first else pair:
                    self.assertEqual(part.connected([root]), {"NAS": None})
                self.assertEqual(len(self.started), 1)

    def test_drives_of_the_page(self):
        """The page has asked before. Its undo does not wait again for the same share."""
        with self.mounted():
            drives = mounts.Drives(self.home, lasting=True)
            root = {"name": "NAS", "path": str(self.other), "device": SHARE, "inode": 1}
            drives.connected([root])
            with library.connect(self.home) as db, self.assertRaises(Blocked) as caught:
                library.undo(self.db, self.home, db, self.first, True, drives=drives)
            self.assertIn(UNKNOWN, str(caught.exception))
            with self.db:
                self.db.execute("DELETE FROM clips WHERE root='NAS'")
            self.saved = self.rows()
            with library.connect(self.home) as db, self.assertRaisesRegex(Blocked, "undo needs"):
                library.undo(self.db, self.home, db, "f" * 24, True, drives=drives)
            self.assertEqual(len(self.started), 1)
            drives.end()


class LimitTests(Steps, unittest.TestCase):
    def test_long_chain(self):
        """The first step is still useful. The text says that nobody checked the end."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"))
        for rating in "12345":
            last = self.save(("tag", "add", "--rating", rating))
        real, count = library.take_back, []

        def slow(catalog_db, home, db, *rest):
            count.append(rest[0])
            if len(count) == 8:
                db.deadline = 0
            return real(catalog_db, home, db, *rest)

        with patch.object(library, "take_back", slow):
            error, words = self.step(first)
        self.assertEqual(len(count), 8)
        self.assertEqual(words[2], last)
        self.assertIn(UNTESTED + "the check ends after 600 seconds.", error)
        self.assertNotIn(UNTESTED, self.step(first)[0])

    def test_no_time_after_the_way_to_the_first_step(self):
        """The later batch has a later one too, and that one is printed."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("tag", "add", "--rating", "2"), "a.mp4", "c.mp4")
        last = self.save(("tag", "add", "--rating", "3"), "c.mp4")
        real, tried = library.take_back, []

        def slow(catalog_db, home, db, batch, *rest):
            tried.append(batch)
            if len(tried) == 5:
                db.deadline = 0
            return real(catalog_db, home, db, batch, *rest)

        with patch.object(library, "take_back", slow):
            error, words = self.step(first)
        self.assertEqual(words[2], last)
        self.assertIn(UNTESTED, error)

    def test_no_time_after_a_fork(self):
        """This first step is only one of several, so without an end nobody should take it."""
        self.copy("a.mp4", "b.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        copy = self.save(("decide", "--reject"), "b.mp4")
        real, tried = library.take_back, []

        def slow(catalog_db, home, db, batch, *rest):
            tried.append(batch)
            if len(tried) == 5:
                db.deadline = 0
            return real(catalog_db, home, db, batch, *rest)

        with patch.object(library, "take_back", slow):
            error, words = self.step(undecided)
        self.assertIsNone(words, error)
        self.assertIn(NO_WAY, error)
        self.assertIn(UNTESTED + "the check ends after 600 seconds.", error)
        self.assertEqual(tried, [undecided, undecided, copy, copy, undecided])
        self.assertNotIn(copy, error)

    def test_limit_is_a_few_seconds(self):
        patch.stopall()
        self.assertEqual(undo_trial.TRIAL_SECONDS, 3)

    def test_no_time_at_all(self):
        """Without an answer, the refusal prints the next step and says that this is no promise."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"))
        later = self.save(("tag", "add", "--tag", "two"))
        with patch.object(undo_trial, "TRIAL_SECONDS", -1):
            error, words = self.step(first)
        self.assertEqual(words[2], later)
        self.assertIn(UNTESTED, error)

    def rejected(self):
        """Return the batches of the review: a tag, a Reject and its end."""
        self.copy("a.mp4", "b.mp4")
        self.ready()
        return [
            self.save(command, "a.mp4")
            for command in (
                ("tag", "add", "--tag", "one"),
                ("decide", "--reject"),
                ("decide", "--undecided"),
            )
        ]

    def test_large_files(self):
        """The trial does not start to compare them. The steps after it still show what blocks."""
        first, reject, undecided = self.rejected()
        with patch.object(undo_trial, "TRIAL_BYTES", 1000):
            with patch.object(duplicates, "identical", side_effect=AssertionError):
                error, words = self.step(first)
            self.assertEqual(words[2], undecided)
            self.assertIn(UNTESTED + "the check does not compare large files.", error)
            self.assertIn(SLOW, error)
            # The undo itself compares them.
            with patch.object(duplicates, "identical", return_value=False) as compared:
                self.assertIn("Keep an exact survivor", self.undo(undecided, code=2))
            self.assertTrue(compared.called)
            self.undo(undecided)
            self.assertNotIn(UNTESTED, self.step(first)[0])
            self.undo(reject)
        self.assertEqual(self.step(first), ("", None))

    def test_large_files_with_a_keep_after_them(self):
        """What is certain without a comparison still counts."""
        first, *_ = self.rejected()
        self.save(("decide", "--reject"), "a.mp4")
        keep = self.save(("decide", "--keep"), "a.mp4")
        with patch.object(undo_trial, "TRIAL_BYTES", 1000):
            self.assertIn(f"batch {keep} cannot be undone.", self.refused(first))

    def test_large_files_without_a_way(self):
        """The next step does not become a no if the files could differ."""
        first, *_ = self.rejected()
        copy = self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4", "c.mp4")
        rating = self.save(("tag", "add", "--rating", "5"), "a.mp4")
        (self.root / "c.mp4").unlink()
        self.scan("--profile", "inventory")
        with patch.object(undo_trial, "TRIAL_BYTES", 1000):
            error, words = self.step(first)
        self.assertEqual(words[2], rating)
        self.assertIn(UNTESTED, error)
        self.assertNotIn(copy, error)

    def test_slow_comparison(self):
        first, _, undecided = self.rejected()
        budgets = []

        def identical(a, b, budget):
            budgets.append(budget.seconds)
            raise BudgetReached(TIME_REACHED)

        with patch.object(duplicates, "identical", identical):
            error, words = self.step(first)
            self.assertEqual(words[2], undecided)
            self.assertIn(UNTESTED + "the check ends after", error)
            self.assertLessEqual(budgets[0], undo_trial.TRIAL_SECONDS)
            # The undo itself has no limit.
            self.assertIn(TIME_REACHED, self.undo(undecided, code=2))
            self.assertIsNone(budgets[-1])

    def test_read_that_hangs(self):
        first, _, undecided = self.rejected()
        before, end = threading.enumerate(), threading.Event()
        self.addCleanup(end.set)
        with (
            patch.object(undo_trial, "TRIAL_SECONDS", 0.2),
            patch.object(duplicates, "identical", lambda *_: end.wait(60)),
        ):
            started = time.monotonic()
            error, words = self.step(first)
            self.assertLess(time.monotonic() - started, 20)
        # The read still hangs. A command could never end if it waited for this thread.
        left = [thread for thread in threading.enumerate() if thread not in before]
        self.assertEqual([thread.daemon for thread in left], [True])
        self.assertEqual(words[2], undecided)
        self.assertIn(UNTESTED, error)


class OtherClipTests(Steps, unittest.TestCase):
    """No printed step changes a clip that the person did not ask about without a word."""

    def two_pairs(self):
        """Reject a.mp4, end this, and reject its copy together with one of another pair."""
        (self.root / "d.mp4").write_bytes((self.root / "c.mp4").read_bytes())
        self.copy("a.mp4", "b.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        both = self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4", "c.mp4")
        return undecided, both, self.save(("decide", "--undecided"), "c.mp4")

    def test_protect_of_another_clip(self):
        undecided, *_ = self.two_pairs()
        self.save(("tag", "add", "--favorite"), "c.mp4")
        protect = self.save(("decide", "--protect"), "c.mp4")
        error, words = self.step(undecided)
        self.assertEqual(words[2], protect)
        text = "2 other clips change: 'c.mp4' loses Protected, favorite; 'b.mp4' loses Reject. "
        self.assertIn(f"On the way, {text}{ACCEPT}\n", error)
        self.assertNotIn("First undo", error)
        self.assertEqual(self.reach(undecided), "")
        self.assertEqual(self.state("c.mp4"), [library.EMPTY])

    def test_step_that_a_later_one_takes_back(self):
        """The first step rejects the other clip again, so the text names this too."""
        undecided, _, first = self.two_pairs()
        error, words = self.step(undecided)
        self.assertEqual(words[2], first)
        self.assertIn("'c.mp4' gets Reject again", error)
        self.assertIn("First undo this change:", error)

    def test_way_that_spares_a_hold(self):
        """The newest Reject of a copy would cost a Keep. The other one takes more steps."""
        (self.root / "e.mp4").write_bytes((self.root / "c.mp4").read_bytes())
        self.copy("a.mp4", "b.mp4")
        self.copy("a.mp4", "d.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        good = self.save(("decide", "--reject"), "b.mp4")
        ratings = [self.save(("tag", "add", "--rating", x), "b.mp4") for x in "12345"]
        self.save(("decide", "--reject", "--acknowledge-unique"), "c.mp4", "d.mp4")
        self.save(("decide", "--undecided"), "c.mp4")
        self.save(("decide", "--keep"), "c.mp4")
        found = []
        while (step := self.step(undecided))[0]:
            self.assertNotIn(ACCEPT, step[0])
            self.assertIn("1 other clip changes: 'b.mp4' loses ", step[0])
            found.append(step[1][2])
            self.undo(found[-1])
        self.assertEqual(found, [*reversed(ratings), good])
        self.assertEqual(self.state("c.mp4")[0]["choice"], "keep")

    def test_way_with_fewer_other_clips(self):
        self.copy("a.mp4", "b.mp4")
        self.copy("a.mp4", "d.mp4")
        self.ready()
        self.save(("decide", "--reject"), "a.mp4")
        undecided = self.save(("decide", "--undecided"), "a.mp4")
        good = self.save(("decide", "--reject"), "b.mp4")
        self.save(("decide", "--reject", "--acknowledge-unique"), "c.mp4", "d.mp4")
        error, words = self.step(undecided)
        self.assertEqual(words[2], good)
        self.assertIn("1 other clip changes: 'b.mp4' loses Reject.", error)

    def test_order_that_spares_other_clips(self):
        """The undo of the newest change first would need the Reject of another clip to go."""
        self.copy("a.mp4", "b.mp4")
        self.copy("a.mp4", "d.mp4")
        self.ready()
        self.save(("decide", "--reject"), "d.mp4")
        first = self.save(("tag", "add", "--rating", "1"), "a.mp4", "b.mp4")
        self.save(("decide", "--reject"), "a.mp4")
        ended = self.save(("decide", "--undecided"), "a.mp4")
        other = self.save(("decide", "--reject"), "b.mp4")
        found = []
        while (step := self.step(first))[0]:
            self.assertNotIn("other clip", step[0])
            found.append(step[1][2])
            self.undo(found[-1])
        self.assertEqual(found[:2], [other, ended])
        self.assertEqual(self.state("d.mp4")[0]["choice"], "reject")

    def test_other_clip_that_changes_several_times(self):
        """Its last step here is the first of the way, and the text must not cancel it."""
        undecided, _, _ = self.two_pairs()
        self.save(("decide", "--reject", "--acknowledge-unique"), "c.mp4")
        first = self.save(("decide", "--undecided"), "c.mp4")
        error, words = self.step(undecided)
        self.assertEqual(words[2], first)
        self.assertIn("'c.mp4' gets Reject again", error)

    def test_damaged_history_of_another_clip(self):
        """The labels themselves are readable, so they say what the clip loses."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        later = self.save(("tag", "add", "--favorite"), "a.mp4", "c.mp4")
        self.sql("UPDATE changes SET data='x' WHERE id=?", self.uid("c.mp4"))
        error, words = self.step(first)
        self.assertEqual(words[2], later)
        self.assertIn("'c.mp4' loses favorite. " + ACCEPT, error)

    def test_lines_on_the_page(self):
        """The command has its own line there. A line break in a name does not make one."""
        name = "c\n  pyvidsort x --apply.mp4"
        (self.root / name).write_bytes(b"c" * 3000)
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        later = self.save(("tag", "add", "--favorite"), "a.mp4", name)
        with library.connect(self.home) as db, closing(catalog.connect(self.home)) as index:
            for place in (("--work-dir", "NAME"), ("--work-dir", "bad\x1bplace")):
                with self.assertRaises(Stale) as caught:
                    library.undo(index, self.home, db, first, True, place=place)
                lines = for_page(str(caught.exception)).split("\0")
                self.assertTrue(lines[0].endswith(ACCEPT), lines)
                self.assertIn(r"c\n", lines[0])
                self.assertTrue(lines[1].startswith(f"  pyvidsort tag undo {later} "), lines)
                self.assertNotIn("\n", "".join(lines))
                self.assertEqual(len(lines), 2 if place[1] == "NAME" else 3, lines)
        self.assertTrue(lines[2].startswith("NAME stands for your work directory."))

    def test_hold_of_an_earlier_file_on_the_page(self):
        self.ready()
        batch = self.save(("decide", "--keep"))
        self.replace("a.mp4", b"x" * 500_000)
        self.scan("--profile", "inventory")
        with (
            library.connect(self.home) as db,
            closing(catalog.connect(self.home)) as index,
            self.assertRaises(Stale) as caught,
        ):
            library.undo(index, self.home, db, batch, True)
        lines = for_page(str(caught.exception)).split("\0")
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[1].startswith("  pyvidsort tag release "), lines)

    def test_other_value_of_the_same_label(self):
        self.ready()
        self.save(("tag", "add", "--rating", "3"), "c.mp4")
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("tag", "add", "--rating", "5"), "a.mp4", "c.mp4")
        self.assertIn("1 other clip changes: 'c.mp4' loses rating. First", self.step(first)[0])

    def test_many_other_clips(self):
        names = [f"n{number}.mp4" for number in range(5)]
        for name in names:
            (self.root / name).write_bytes(name.encode())
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("tag", "add", "--rating", "2"), "a.mp4", *names)
        error, _ = self.step(first)
        self.assertIn("5 other clips change: 'n0.mp4' loses rating; 'n1.mp4' loses rating;", error)
        self.assertIn("'n2.mp4' loses rating; and 2 more. First undo this later change:", error)
        self.save(("tag", "add", "--favorite"), "a.mp4", "n4.mp4")
        error, _ = self.step(first)
        self.assertIn("5 other clips change: 'n4.mp4' loses favorite, rating; 'n0.mp4'", error)
        self.assertIn(ACCEPT, error)


class ReferenceTests(Steps, unittest.TestCase):
    """Compare each answer with a search that tries all orders and knows no rule of the program."""

    def test_random_histories(self):
        counts = Counter()
        self.compare(range(24), counts)
        self.assertGreater(counts["way"], 30)
        self.assertGreater(counts["cannot"], 5)
        self.assertGreater(counts["hold"], 5)
        self.assertEqual(counts["missed"] + counts["costly"], 0)

    def compare(self, seeds, counts):
        self.copy("a.mp4", "b.mp4")
        self.ready()
        shutil.copytree(self.home, self.base / "empty")
        for seed in seeds:
            with self.subTest(seed=seed):
                shutil.rmtree(self.home)
                shutil.copytree(self.base / "empty", self.home)
                with (
                    closing(catalog.connect(self.home)) as index,
                    library.connect(self.home) as db,
                ):
                    self.index = index
                    for batch in self.random_history(random.Random(seed), db):
                        counts[self.judge(db, batch)] += 1

    def random_history(self, rng, db, steps=7):
        """Save random changes and undos of three clips, two of them copies. Return the batches."""
        batches = []
        while len(batches) < steps:
            items = {i["path"]: i for i in library.records(self.index, db)}
            names = rng.sample(NAMES, rng.choice((1, 1, 1, 2, 3)))
            fields = rng.choice(
                [{"choice": "reject"}] * 4
                + [{"choice": "undecided"}] * 3
                + [
                    {"choice": "keep"},
                    {"choice": "protected"},
                    {"favorite": True},
                    {"rating": rng.randrange(1, 6)},
                    {"notes": str(rng.random())},
                ]
            )
            try:
                if batches and rng.random() < 0.15:
                    old = rng.choice(batches)
                    report = library.take_back(self.index, self.home, db, old, True, None, ())
                else:
                    changes = [(items[n], {**items[n]["data"], **fields}) for n in names]
                    origin = library.DECISION if "choice" in fields else "manual"
                    options = {"acknowledge": rng.random() < 0.4}
                    report = library.save(self.index, self.home, db, changes, origin, **options)
            except ValueError:
                continue
            batches += [report["batch"]] if report["batch"] else []
        return batches

    def labels(self, db):
        return {uid: json.loads(data) for uid, data in db.execute("SELECT id, data FROM library")}

    def changed(self, before, after, asked):
        """Return the other clips with new labels, and those that lost a hold."""
        clips = {uid for uid in before if before[uid] != after[uid]} - asked
        holds = {
            uid
            for uid in clips
            if any(
                before[uid][name] not in (after[uid][name], *nothing)
                for name, nothing in (("choice", ("undecided", "reject")), ("favorite", (False,)))
            )
        }
        return clips, holds

    def judge(self, db, batch):
        asked = {uid for (uid,) in db.execute("SELECT id FROM changes WHERE batch=?", (batch,))}
        paths = dict(db.execute("SELECT id, path FROM library").fetchall())
        accept = False
        with undo_trial.rehearsal(db) as copied:
            for step in range(50):
                try:
                    library.undo(self.index, self.home, copied, batch, True)
                    result = "way" if step else "direct"
                    break
                except Stale as exc:
                    error = str(exc)
                found = re.findall("\n  pyvidsort tag undo ([0-9a-f]+) --apply$", error)
                if not found:
                    # A printed command never leads to a refusal.
                    self.assertEqual(step, 0, error)
                    result = ""
                    break
                # The printed command works as it is, and the text names all that it changes.
                before = self.labels(copied)
                library.take_back(self.index, self.home, copied, found[0], True, None, ())
                clips, holds = self.changed(before, self.labels(copied), asked)
                if clips:
                    (text,) = re.findall("On the way, (.*)", error)
                    for uid in clips:
                        self.assertIn(paths[uid], text)
                if holds:
                    self.assertIn(ACCEPT, error)
                    self.assertTrue(accept or not step, error)
                accept = accept or ACCEPT in error
            else:
                self.fail("The commands do not end.")
        if accept:
            # No way spares the holds of all other clips.
            return "costly" if self.search(db, batch, asked) else "hold"
        if result:
            return result
        if "is already undone for" in error:
            return "done"  # Only an undo of its undo makes it possible again.
        possible = self.search(db, batch)
        if NO_WAY in error:
            return "missed" if possible else "no way"
        self.assertFalse(possible, error)
        return "cannot"

    def search(self, db, batch, asked=None):
        """Undo all other batches in every order. Say whether the undo of this one works then.

        With the clips that the person asked about, take no step that costs another one a hold.
        """
        batches = {name for (name,) in db.execute("SELECT DISTINCT batch FROM changes")} - {batch}
        seen = set()

        def reached(state, undone):
            try:
                library.take_back(self.index, self.home, state, batch, False, None, ())
                return True
            except ValueError:
                pass
            for name in batches - undone:
                after = undone | {name}
                if after in seen:
                    continue
                with undo_trial.rehearsal(state) as copied:
                    try:
                        library.take_back(self.index, self.home, copied, name, True, None, ())
                    except ValueError:
                        continue
                    if asked is not None:
                        both = self.labels(state), self.labels(copied)
                        if self.changed(*both, asked)[1]:
                            continue
                    seen.add(after)
                    if reached(copied, after):
                        return True
            return False

        return reached(db, frozenset())


class ComparisonTests(Steps, unittest.TestCase):
    def test_each_pair_is_compared_once(self):
        """The way sets the Reject two times, and the undo itself a third time."""
        self.copy("a.mp4", "copy.mp4")
        (self.root / "c.mp4").write_bytes(b"x" * (self.root / "a.mp4").stat().st_size)
        self.ready()
        batches = []
        for _ in range(3):
            self.save(("decide", "--reject"))
            batches.append(self.save(("decide", "--undecided")))
        pairs = Counter()

        def identical(a, b, budget, original=duplicates.identical):
            pairs[a.path, b.path] += 1
            return original(a, b, budget)

        with patch.object(duplicates, "identical", identical):
            error, words = self.step(batches[0])
        self.assertIsNotNone(words)
        self.assertTrue(pairs)
        self.assertEqual(set(pairs.values()), {1})
        self.assertIn(SLOW, error)
        self.assertTrue(error.splitlines()[0].endswith("First undo this later change:"))
        self.assertEqual(self.reach(batches[0]), "")

    def test_trial_uses_the_comparison_of_the_undo(self):
        """The undo has compared both files before it was refused. Large ones take minutes."""
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        self.save(("decide", "--reject"))
        batch = self.save(("decide", "--undecided"))
        copy = self.save(("decide", "--reject"), "copy.mp4")
        with (
            patch.object(undo_trial, "TRIAL_BYTES", 1000),
            patch.object(duplicates, "identical", wraps=duplicates.identical) as compared,
        ):
            error, words = self.step(batch)
        self.assertEqual(words[2], copy)
        self.assertNotIn(UNTESTED, error)
        pairs = [frozenset(clip.path for clip in call.args[:2]) for call in compared.call_args_list]
        self.assertEqual(len(pairs), len(set(pairs)))

    def test_other_commands_can_save_during_a_comparison(self):
        """Large files take minutes. The trial locks nothing and leaves no file behind."""
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        self.save(("decide", "--reject"))
        batch = self.save(("decide", "--undecided"))
        self.save(("tag", "add", "--tag", "one"))
        files, seen = sorted(os.listdir(self.home)), []

        def identical(*_):
            seen.append(sorted(os.listdir(self.home)))
            path = self.home / "review.sqlite"
            with closing(sqlite3.connect(path, timeout=0)) as db, db:
                db.execute("INSERT OR REPLACE INTO collections VALUES('new','{}')")
            return True

        with patch.object(duplicates, "identical", identical):
            self.assertIsNotNone(self.step(batch)[1])
        self.assertEqual(seen, [files])

    def test_locked_file(self):
        """The copy waits for another program only as long as every other command."""
        self.ready()
        self.save(("tag", "add", "--tag", "one"))
        path = self.home / "review.sqlite"
        with closing(sqlite3.connect(path)) as other, library.connect(self.home) as db:
            db.execute("PRAGMA busy_timeout=10")
            other.execute("BEGIN EXCLUSIVE")
            with (
                self.assertRaisesRegex(sqlite3.OperationalError, "locked"),
                undo_trial.rehearsal(db),
            ):
                self.fail("The copy needs the file.")
            other.rollback()
            self.assertFalse(db.in_transaction)
            with undo_trial.rehearsal(db) as copied:
                copied.execute("DELETE FROM changes")
                self.assertEqual(db.execute("SELECT count(*) FROM changes").fetchone()[0], 1)

    def test_hold_that_only_the_trial_knows(self):
        self.ready()
        self.save(("tag", "add", "--tag", "one"))
        with library.connect(self.home) as db, undo_trial.rehearsal(db) as copied:
            data = {**library.EMPTY, "favorite": True}
            with copied:
                place = "x" * 32, "SHOOT", "a.mp4", 1
                library.write(copied, *place, library.EMPTY, data, "x", "manual")
            library.check_hold(self.home, "SHOOT", "a.mp4")
            library.check_hold(self.home, "SHOOT", "a.mp4", db)
            with self.assertRaisesRegex(Stale, f"tag release {'x' * 32} --earlier"):
                library.check_hold(self.home, "SHOOT", "a.mp4", copied)


class LabelFileTests(Steps, unittest.TestCase):
    """The trial is no use of the label file, but it needs one that is not lost."""

    def files(self):
        return {path.name: path.read_bytes() for path in self.home.iterdir() if path.is_file()}

    def rejected(self):
        """Return two batches. The way to the first one works, and that to the second is in vain."""
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        way = self.save(("tag", "add", "--tag", "one"))
        for _ in range(2):
            self.save(("decide", "--reject"))
            self.save(("decide", "--undecided"))
        self.save(("decide", "--reject", "--acknowledge-unique"), "b.mp4")
        vain = self.save(("decide", "--undecided"), "b.mp4")
        self.save(("tag", "add", "--tag", "two"), "b.mp4")
        return way, vain

    def both_refusals(self, way, vain):
        self.assertIsNotNone(self.step(way)[1])
        self.assertIn(VAIN, self.step(vain)[0])

    def test_no_file_changes(self):
        batches = self.rejected()
        before = self.files()
        self.assertIn(label_file.RECORD, before)
        self.both_refusals(*batches)
        self.assertEqual(self.files(), before)

    def test_no_record_in_the_folder_of_an_earlier_pyvidsort(self):
        batches = self.rejected()
        (self.home / label_file.RECORD).unlink()
        self.sql("DROP TABLE label_file")
        before, history = self.files(), self.sql("SELECT * FROM changes")
        self.both_refusals(*batches)
        after = self.files()
        # Every command that opens the labels gives the file its ID. The trial adds nothing.
        self.assertEqual(after.keys(), before.keys())
        self.assertEqual(self.sql("SELECT * FROM changes"), history)
        others = {name for name in before if before[name] != after[name]}
        self.assertEqual(others, {label_file.NAME})
        self.both_refusals(*batches)
        self.assertEqual(self.files(), after)

    def test_labels_that_are_lost(self):
        way, vain = self.rejected()
        (self.home / label_file.NAME).unlink()
        for batch in (way, vain):
            error, words = self.step(batch)
            self.assertIsNone(words)
            self.assertIn("review.sqlite is missing, but", error)
        self.assertFalse((self.home / label_file.NAME).exists())

    def test_labels_that_are_lost_during_the_trial(self):
        """The comparison of large files takes long. Afterwards no printed command would work."""
        way, vain = self.rejected()
        path, backup = self.home / label_file.NAME, self.base / "backup"
        shutil.copy2(path, backup)

        def identical(*_):
            path.unlink(missing_ok=True)
            return True

        # A second Reject on the way finds the loss at once, a single one at the end.
        (newest,) = self.sql(
            "SELECT batch FROM changes WHERE id=? AND revision=4", self.uid("a.mp4")
        )
        for batch in (way, newest[0]):
            with self.subTest(batch=batch), patch.object(duplicates, "identical", identical):
                error, words = self.step(batch)
                self.assertIsNone(words, error)
                self.assertTrue(error.startswith("review.sqlite is missing, but"), error)
                self.assertNotIn(library.BY_HAND, error)
            shutil.copy2(backup, path)
        self.both_refusals(way, vain)

    def test_labels_that_are_lost_at_the_end_of_the_trial(self):
        way, _ = self.rejected()
        real = undo_trial.Trial.run

        def run(trial):
            found = real(trial)
            (self.home / label_file.NAME).unlink()
            return found

        with patch.object(undo_trial.Trial, "run", run):
            error, words = self.step(way)
        self.assertIsNone(words, error)
        self.assertTrue(error.startswith("review.sqlite is missing, but"), error)

    def test_holds_of_an_open_file_that_is_gone(self):
        """An undo that sets a Reject reads the holds from the file that it has open."""
        self.rejected()
        with library.connect(self.home) as db:
            self.assertEqual(library.held_paths(self.home, "SHOOT", db=db), set())
            shutil.move(self.home / label_file.NAME, self.base / "backup")
            for target in (None, "a.mp4"):
                with self.assertRaises(label_file.Lost):
                    library.held_paths(self.home, "SHOOT", target, db)
            shutil.move(self.base / "backup", self.home / label_file.NAME)


class FolderTests(Steps, unittest.TestCase):
    """No terminal gets a control character, so the message explains the gap in the command."""

    def setUp(self):
        super().setUp()
        self.home = self.base / "my\x1bwork"

    def run_printed(self, error):
        lines = error.splitlines()
        self.assertTrue(lines[-1].startswith("NAME stands for your work directory."), error)
        self.assertIn(repr(str(self.home)), lines[-1])
        self.assertNotIn("\x1b", error)
        words = shlex.split(lines[-2])[1:]
        self.assertEqual(words.count("NAME"), 1)
        words[words.index("NAME")] = str(self.home)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(words), 0)
        return words

    def test_command_with_a_gap(self):
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"))
        last = self.save(("tag", "add", "--tag", "two"))
        self.assertEqual(self.run_printed(self.preview(first))[2], last)
        self.undo(first)

    def test_other_commands_of_a_refusal(self):
        self.ready()
        batch = self.report("suggestions", "dismiss", self.suggest(), "--apply")["batch"]
        self.assertEqual(self.run_printed(self.preview(batch))[:2], ["suggestions", "undo"])
        batch = self.save(("decide", "--keep"))
        self.replace("a.mp4", b"x" * 500_000)
        self.scan("--profile", "inventory")
        self.assertEqual(self.run_printed(self.preview(batch))[:2], ["tag", "release"])


class PageTests(ReviewFixture, unittest.TestCase):
    def test_page_shows_the_same_refusal(self):
        """The choice on the page is a Keep on a clip that was rejected before."""
        library_page = Library(self.session)
        self.session.sources["clip"] = {
            "path": self.target.name,
            "stamp": catalog.stamp(self.target.stat()),
        }

        def items():
            return library.records(self.db, db)

        with library.connect(self.home) as db:
            (item,) = [item for item in items() if item["path"] == self.target.name]
            change = item, {**item["data"], "choice": "reject"}
            library.save(self.db, self.home, db, [change], "decision", acknowledge=True)
            body = {"action": "choice", "tokens": ["clip"], "choice": "keep", "revision": 1}
            batch = library_page.request(body)["batch"]
            (item,) = [item for item in items() if item["path"] == self.target.name]
            library.save(self.db, self.home, db, [(item, {**item["data"], "rating": 5})], "manual")
            with self.assertRaises(Stale) as caught:
                library_page.request({"action": "undo-choice", "batch": batch})
            with self.assertRaises(Stale) as terminal:
                library.undo(self.db, self.home, db, batch, True)
            (item,) = [item for item in items() if item["path"] == self.target.name]
        self.assertEqual(str(caught.exception), str(terminal.exception))
        self.assertIn(VAIN, str(caught.exception))
        self.assertEqual((item["data"]["choice"], item["data"]["rating"]), ("keep", 5))

    def test_undo_with_the_drives_of_the_page(self):
        page = Library(self.session)
        page.last_choice = "one"
        page.last = "two"
        report = {"files": 1, "changed": 1, "items": []}
        for action, batch in (("undo-choice", "one"), ("undo", "two")):
            with self.subTest(action), patch.object(library, "undo", return_value=report) as undo:
                page.request({"action": action, "batch": batch})
                self.assertIs(undo.call_args.kwargs["drives"], page.drives)


if __name__ == "__main__":
    unittest.main()
