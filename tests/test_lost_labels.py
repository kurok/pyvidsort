"""A missing, empty or other review.sqlite must not look like clips without a hold."""

import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, cli, flush, label_file, library, plans, quarantine, survivors
from pyvidsort.cli import parser, run
from pyvidsort.purge import Purge
from pyvidsort.review import Decisions
from tests.test_inventory import snapshot
from tests.test_stored_labels import LABELS, LOST, Work, lost_page, no_database, recorded

RECORD = label_file.RECORD
GONE = "tag accept-loss"


def missing(path):
    path.unlink()


def empty(path):
    path.write_bytes(b"")


def no_tables(path):
    path.unlink()
    with closing(sqlite3.connect(path)) as db:
        db.execute("VACUUM")


def no_rows(path):
    """An earlier pyvidsort makes all tables when it finds no file."""
    path.unlink()
    with closing(sqlite3.connect(path)) as db:
        db.executescript(library.SCHEMA)


def other(path):
    """Take the file of another work directory, with labels."""
    path.unlink()
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder).resolve()
        with library.connect(home) as db, db:
            data = {**library.EMPTY, "rating": 3}
            library.write(db, "other", "Else", "z.mp4", 1, library.EMPTY, data, "batch", "manual")
        shutil.copy2(home / LABELS, path)


def only_id(path):
    """Take a backup from the moment between the ID and the first label."""
    with closing(sqlite3.connect(path)) as db, db:
        for name in label_file.tables(db) - {"label_file"}:
            db.execute(f"DELETE FROM {name}")


LOSSES = missing, empty, no_tables, no_rows, other, only_id


class Losing(Work):
    def setUp(self):
        super().setUp()
        self.backup = self.home.parent / "backup.sqlite"

    def protect(self, *names):
        for name in names:
            self.terminal("decide", self.uid(name), "--protect")
        shutil.copy2(self.labels, self.backup)

    def lose(self, loss=missing):
        shutil.copy2(self.backup, self.labels)
        loss(self.labels)

    def put_back(self):
        shutil.copy2(self.backup, self.labels)

    def content(self):
        return self.labels.read_bytes() if self.labels.exists() else None

    def try_out(self, *args):
        """Run a command that can succeed or fail, as a script without checks does."""
        out = io.StringIO()
        answer = re.compile("[Tt]ype (.+?)(?: to confirm.*)? > ")
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch("builtins.input", side_effect=lambda text: answer.search(text)[1]),
        ):
            code = cli.main([*map(str, args), "--work-dir", str(self.home)])
        return code, out.getvalue()

    def earlier_version(self):
        """Take away what an earlier pyvidsort does not write."""
        (self.home / RECORD).unlink(missing_ok=True)
        with closing(sqlite3.connect(self.labels)) as db, db:
            db.execute("DROP TABLE IF EXISTS label_file")

    def accept(self):
        shown = self.report("tag", "accept-loss")["accepted_loss"]
        self.follow(shown["command"], preview=False)
        return shown


class LostTests(Losing, unittest.TestCase):
    def test_a_protected_clip_is_never_purged(self):
        """The case of the issue: reject the clip again, then plan, quarantine and purge."""
        self.protect("x/a.mp4")
        uid = self.uid("x/a.mp4")
        before = snapshot(self.root)
        for loss in LOSSES:
            with self.subTest(loss=loss.__name__):
                self.lose(loss)
                content, file = self.content(), self.home.parent / f"{loss.__name__}.json"
                steps = [
                    ("decide", uid, "--reject"),
                    ("plan", "--volume", "Test", "--out", file),
                    ("quarantine", "--plan", file, "--apply"),
                ]
                for step in steps:
                    self.try_out(*step)
                rows = json.loads(self.try_out("restore", "--volume", "Test", "--json")[1])
                for entry in rows["entries"]:
                    self.try_out("purge", entry["id"], "--volume", "Test", "--apply")
                self.assertEqual(snapshot(self.root), before)
                self.assertEqual(self.content(), content)

    def test_the_purge_of_an_earlier_quarantine(self):
        """A new clip took the path and has a hold. The hold blocks the purge."""
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        run_id = self.quarantine()["x/a.mp4"]
        (self.root / "x/a.mp4").write_bytes(b"another recording")
        self.scan()
        self.protect("x/a.mp4")
        purge = "purge", run_id, "--volume", "Test", "--apply"
        self.assertIn("hold", self.terminal(*purge, code=1).casefold())
        stored = next(self.root.glob(".pyvidsort-quarantine/*/original*"))
        for loss in LOSSES:
            with self.subTest(loss=loss.__name__):
                self.lose(loss)
                self.assertIn(GONE, self.terminal(*purge, code=2))
                self.assertIn(GONE, self.terminal(*purge[:-1], "--preview", code=2))
                # A session that was opened before the loss must notice it too.
                shown = Purge(self.recovery(marks=False))
                with self.assertRaises(label_file.Lost):
                    library.check_hold(self.home, "Test", "x/a.mp4")
                try:
                    items = shown.preview({"ids": [run_id], "goal_bytes": 0})["items"]
                except label_file.Lost:
                    items = []
                self.assertEqual(items, [])
                self.assertTrue(stored.exists())
        # The Reject is lost too, so an accepted loss does not release this file.
        self.lose()
        self.accept()
        self.assertIn("Restore and review again", self.terminal(*purge, code=1))
        self.assertTrue(stored.exists())

    def test_every_command_that_needs_the_labels_refuses(self):
        self.protect("x/a.mp4")
        uid, before = self.uid("x/a.mp4"), snapshot(self.root)
        self.terminal("decide", self.uid("x/b.mp4"), "--reject")
        self.plan()
        shutil.copy2(self.labels, self.backup)
        started = AssertionError("The web page started.")
        patcher = patch("pyvidsort.web.serve", side_effect=started)
        patcher.start()
        self.addCleanup(patcher.stop)
        target = self.home.parent / "archive"
        target.mkdir()
        commands = (
            ("duplicates", "--volume", "Test"),
            ("decide", uid, "--reject"),
            ("tag", "add", uid, "--tag", "harbor"),
            ("tag", "undo", "0" * 24, "--apply"),
            ("find",),
            ("history",),
            ("review", "--volume", "Test"),
            ("collection", "list"),
            ("plan", "--volume", "Test", "--out", self.home.parent / "new.json"),
            ("quarantine", "--plan", self.file),
            ("quarantine", "--plan", self.file, "--apply"),
            ("purge", "--volume", "Test"),
            ("tags", "export", "--volume", "Test", "--output", self.home.parent / "tags.json"),
            ("archive", "--volume", "Test", "--favorite", "--dest", target),
            ("web", "--volume", "Test", "--library"),
            ("web", "--volume", "Test", "--workspace"),
            ("web", "--volume", "Test", "--allow-purge"),
        )
        for loss in LOSSES:
            self.lose(loss)
            content = self.content()
            for command in commands:
                with self.subTest(loss=loss.__name__, command=command):
                    text = self.terminal(*command, code=2)
                    self.assertIn(f"Error: {LABELS} ", text)
                    self.assertIn(repr(str(self.home)), text)
                    self.assertIn("backup", text)
                    self.assertIn("favorites", text)
                    self.assertIn(GONE, text)
                    self.assertEqual(self.content(), content)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(list(target.iterdir()), [])
        self.put_back()
        for command in (commands[0], ("find",), ("purge", "--volume", "Test")):
            self.terminal(*command)
        self.assertEqual(library.held_paths(self.home, "Test"), {"x/a.mp4"})

    def test_functions_that_run_during_a_long_command(self):
        """A file can disappear after the start of a command or browser session."""
        self.protect("x/a.mp4")
        session = self.recovery()
        original = {"bytes": 11, "path": "a.mp4", "sha256": "", "stamp": "[1,2]"}
        for loss in LOSSES:
            self.lose(loss)
            content = self.content()
            with closing(catalog.connect(self.home)) as index:
                calls = {
                    "held paths": lambda: library.held_paths(self.home, "Test"),
                    "labeled": lambda: library.labeled(
                        self.home, {"name": "Test", "inode": 1}, [("x/a.mp4", None)]
                    ),
                    "marks": lambda: session.store.read(["segment"]),
                    "save": lambda: session.store.save("segment", 0, "keep", None),
                    "new session": self.recovery,
                    "new store": lambda: Decisions(self.home),
                    "plan": lambda index=index: plans.freeze(index, self.home, "Test", 0),
                    "survivors": lambda: list(
                        survivors.Survivors(session, []).alternatives(original, ())
                    ),
                }
                for name, call in calls.items():
                    with self.subTest(loss=loss.__name__, call=name):
                        self.assertRaises(label_file.Lost, call)
                        self.assertEqual(self.content(), content)

    def test_a_file_that_goes_during_a_command(self):
        """The check passed, and then the file is a new one. Nothing may be saved in it."""
        self.protect("x/a.mp4")
        check = label_file.check

        def then_remove(home):
            result = check(home)
            self.labels.unlink(missing_ok=True)
            return result

        with (
            patch.object(label_file, "check", then_remove),
            self.assertRaisesRegex(label_file.Lost, "during this command"),
            library.connect(self.home),
        ):
            pass
        self.terminal("find", code=2)
        self.put_back()
        with library.connect(self.home) as db, db:
            db.recorded = False
            db.execute("UPDATE label_file SET id='x'")
            with self.assertRaisesRegex(label_file.Lost, "during this command"):
                label_file.record(db)

    def test_restore_works(self):
        for name in ("x/a.mp4", "x/b.mp4", "x/c.mp4"):
            self.terminal("decide", self.uid(name), "--reject")
        runs = self.quarantine()
        shutil.copy2(self.labels, self.backup)
        for loss, name in ((missing, "x/a.mp4"), (empty, "x/b.mp4"), (other, "x/c.mp4")):
            with self.subTest(loss=loss.__name__):
                self.lose(loss)
                content = self.content()
                self.report("restore", "--volume", "Test")
                self.report("restore", "--volume", "Test", "--history")
                self.terminal("restore", runs[name], "--volume", "Test", "--apply")
                self.assertTrue((self.root / name).exists())
                self.assertEqual(self.content(), content)

    def test_a_scan_warns_and_changes_nothing(self):
        self.protect("x/a.mp4")
        for loss in LOSSES:
            for options in ((), ("--confirm-root",)):
                with self.subTest(loss=loss.__name__, options=options):
                    self.lose(loss)
                    content, events = self.content(), label_file.history(self.home)
                    command = "scan", self.root, "-r", "--volume", "Test", *options
                    report = self.report(*command, code=1)
                    self.assertTrue(report["complete"])
                    (text,) = (w for w in report["warnings"] if GONE in w)
                    self.assertIn(LABELS, text)
                    self.assertEqual(self.content(), content)
                    self.assertEqual(label_file.history(self.home), events)
        # A new volume has no labels, but the others do.
        new = self.home.parent / "new"
        new.mkdir()
        self.lose()
        report = self.report("scan", new, "--volume", "New", code=1)
        self.assertIn(GONE, report["warnings"][0])
        self.assertFalse(self.labels.exists())

    def test_a_batch_stops_and_names_the_file(self):
        self.protect("x/a.mp4")
        self.lose()
        job = self.home.parent / "job.json"
        root = {"name": "Test", "path": str(self.root), "recursive": True}
        job.write_text(json.dumps({"schema": 1, "roots": [root], "stages": ["scan", "exact"]}))
        text = self.terminal("batch", "run", job, code=1)
        self.assertIn(GONE, text)
        self.assertNotIn("'Test' exact ok", text)
        self.assertFalse(self.labels.exists())

    def test_a_batch_that_only_scans(self):
        self.protect("x/a.mp4")
        self.lose()
        job = self.home.parent / "job.json"
        root = {"name": "Test", "path": str(self.root), "recursive": True}
        job.write_text(json.dumps({"schema": 1, "roots": [root], "stages": ["scan"]}))
        text = self.terminal("batch", "run", job, code=1)
        self.assertIn("'Test' scan partial", text)
        self.assertIn(GONE, text)
        (step,) = self.report("batch", "run", job, code=1)["stages"]
        self.assertEqual((step["state"], step["report"]["complete"]), ("partial", True))
        self.assertIn(GONE, step["error"])
        self.assertFalse(self.labels.exists())
        self.put_back()
        self.assertIn("'Test' scan ok", self.terminal("batch", "run", job))
        # The file can also go after the scan has read it.
        with patch("pyvidsort.batch.stamp", side_effect=label_file.Lost("gone now")):
            text = self.terminal("batch", "run", job, code=1)
        self.assertIn("'Test' scan partial", text)
        self.assertIn("gone now", text)

    def test_a_replaced_catalog_does_not_hide_the_loss(self):
        """The troubleshooting guide tells how to replace a damaged catalog."""
        self.protect("x/a.mp4")
        self.lose()
        (self.home / "catalog.sqlite").unlink()
        self.terminal("scan", self.root, "-r", "--volume", "Test", code=1)
        self.assertIn(GONE, self.terminal("duplicates", "--volume", "Test", code=2))

    def test_a_folder_without_labels(self):
        """A search makes the file, but nothing was saved in it, so nothing is lost."""
        self.assertFalse((self.home / RECORD).exists())
        for loss in (missing, empty, no_tables, no_rows):
            with self.subTest(loss=loss.__name__):
                self.uid("a.mp4")
                self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "x", "--preview")
                self.assertFalse((self.home / RECORD).exists())
                loss(self.labels)
                self.scan()
                self.terminal("duplicates", "--volume", "Test")
                self.terminal("find")
        self.terminal("decide", self.uid("a.mp4"), "--keep")
        ((uid, *_),) = self.rows("SELECT id FROM label_file")
        events = [event[:2] for event in label_file.history(self.home)]
        self.assertEqual(events, [(uid, "labels saved"), (uid, "first label")])
        # More labels add nothing.
        self.terminal("decide", self.uid("b.mp4"), "--keep")
        self.assertEqual(len(label_file.history(self.home)), 2)

    def test_a_scan_makes_no_file(self):
        self.scan()
        self.assertFalse(self.labels.exists() or (self.home / RECORD).exists())

    def test_a_segment_mark_counts(self):
        Decisions(self.home).save("segment", 0, "keep", None, {"root": {"name": "Test"}})
        self.labels.unlink()
        self.assertIn(GONE, self.terminal("duplicates", "--volume", "Test", code=2))


class OrderTests(Losing, unittest.TestCase):
    """The ID, its record, the first label, and the record that there are labels.

    Each step is on the drive before the next.
    """

    def test_order(self):
        def first(folder, mark):
            events = []
            for event in recorded_events:
                events.append(event if event == "stored" else (event[0], event[3]))
            return events

        for save in ("label", "mark"):
            with self.subTest(save), tempfile.TemporaryDirectory() as folder:
                home = Path(folder).resolve()
                with recorded(home) as recorded_events:
                    if save == "label":
                        with library.connect(home) as db, db:
                            data = {**library.EMPTY, "rating": 1}
                            place = "id", "Test", "a.mp4", 1
                            library.write(db, *place, library.EMPTY, data, "batch", "manual")
                    else:
                        Decisions(home).save("segment", 0, "keep", None)
                events = first(home, save)

                def at(name, start, events=events):
                    return next(
                        i for i, e in enumerate(events) if e[0] == name and e[1].startswith(start)
                    )

                ident = at(LABELS, "INSERT OR IGNORE INTO label_file")
                record = at(RECORD, "INSERT INTO label_files")
                table = "INSERT INTO changes" if save == "label" else "INSERT INTO marks"
                label = at(LABELS, table)
                marked = next(
                    i
                    for i, e in enumerate(events)
                    if e[0] == RECORD and e[1].startswith("INSERT") and "labels saved" in e[1]
                )
                for step, following in ((ident, record), (record, label), (label, marked)):
                    between = events[step:following]
                    self.assertIn("stored", between)
                    self.assertTrue(
                        any(e != "stored" and e[1] == "COMMIT" for e in between[:-1]), between
                    )
                self.assertLess(ident, record)
                self.assertLess(record, label)
                self.assertLess(label, marked)
                self.assertIn("stored", events[marked:])

    def test_a_stop_between_the_steps(self):
        uid = self.uid("a.mp4")
        note = label_file.note

        def before(*args):
            raise KeyboardInterrupt

        def after(*args):
            note(*args)
            raise KeyboardInterrupt

        for stop, records in ((before, 0), (after, 1)):
            with self.subTest(stop=stop.__name__):
                with patch.object(label_file, "note", stop):
                    self.terminal("decide", uid, "--keep", code=130)
                self.assertEqual(self.rows("SELECT * FROM library"), [])
                self.assertEqual(len(label_file.history(self.home)), records)
                self.terminal("duplicates", "--volume", "Test")
        self.terminal("decide", uid, "--keep")
        self.assertEqual(library.held_paths(self.home, "Test"), {"a.mp4"})

    def test_a_stop_before_the_record_of_the_labels(self):
        """The labels are saved. The next command that opens them makes the record."""
        uid = self.uid("a.mp4")
        with patch.object(label_file, "mark"):
            self.terminal("decide", uid, "--keep")
        self.assertEqual(label_file.history(self.home)[0][1], "first label")
        self.terminal("find")
        self.assertEqual(label_file.history(self.home)[0][1], "labels saved")

    def test_a_failed_record_of_the_labels_is_no_failure(self):
        uid, note = self.uid("a.mp4"), label_file.note

        def fail(home, uid, event, *args):
            if event == label_file.SAVED:
                raise sqlite3.OperationalError("disk is full")
            note(home, uid, event, *args)

        with patch.object(label_file, "note", fail):
            self.terminal("decide", uid, "--keep")
        self.assertEqual(library.held_paths(self.home, "Test"), {"a.mp4"})

    def test_an_open_transaction_is_no_saved_label(self):
        self.identify()
        with library.connect(self.home) as db:
            db.execute("BEGIN")
            data = {**library.EMPTY, "rating": 1}
            library.write(db, "id", "Test", "a.mp4", 1, library.EMPTY, data, "batch", "manual")
        self.assertEqual(self.rows("SELECT * FROM library"), [])
        self.assertEqual([e[1] for e in label_file.history(self.home)], ["first label"])
        self.terminal("find")

    def test_full_disk_is_named_only_when_saving_the_first_label(self):
        uid = self.uid("a.mp4")
        self.labels.unlink()
        fault = sqlite3.OperationalError("database or disk is full")
        with patch.object(label_file, "identify", side_effect=fault):
            self.terminal("find")
            text = self.terminal("decide", uid, "--keep", code=2)
            self.assertIn("drive is full", text)
            self.assertIn("Nothing was saved", text)
        self.assertEqual(label_file.history(self.home), [])
        self.terminal("decide", uid, "--keep")

    def test_an_id_that_was_not_saved_is_not_recorded(self):
        """Else the record names an ID that no file has after a stop, and nothing works."""
        uid = self.uid("a.mp4")
        self.labels.unlink()
        fault = sqlite3.OperationalError("database is locked")
        with patch.object(label_file, "identify", side_effect=fault):
            text = self.terminal("decide", uid, "--keep", code=2)
            self.assertEqual(text, f"Error: {label_file.NO_ID}\n")
            with self.assertRaisesRegex(label_file.Stale, "Repeat the command"):
                Decisions(self.home).save("segment", 0, "keep", None)
        self.assertEqual(label_file.history(self.home), [])
        self.terminal("find")
        self.terminal("decide", uid, "--keep")

    def test_the_way_out_if_a_drive_takes_the_id_back(self):
        """A drive that does not store on request can lose the ID, but keep the record."""
        uid = self.uid("a.mp4")
        with self.assertRaises(KeyboardInterrupt), library.connect(self.home) as db, db:
            label_file.record(db)
            raise KeyboardInterrupt
        with closing(sqlite3.connect(self.labels)) as db, db:
            db.execute("DROP TABLE label_file")
        self.assertIn("has no labels", self.terminal("decide", uid, "--keep", code=2))
        self.accept()
        self.terminal("decide", uid, "--keep")
        self.assertEqual(library.held_paths(self.home, "Test"), {"a.mp4"})

    def test_damaged_labels_are_refused_before_the_record(self):
        self.protect("a.mp4")
        with library.connect(self.home) as db:
            db.execute("UPDATE library SET data='{'")
            ((uid, path),) = db.execute("SELECT id,path FROM library").fetchall()
            with patch.object(label_file, "record") as record, self.assertRaises(label_file.Stale):
                library.write(db, uid, "Test", path, 2, library.EMPTY, library.EMPTY, "b", "manual")
            record.assert_not_called()

    def test_no_label_without_a_record(self):
        uid = self.uid("a.mp4")
        (self.home / RECORD).mkdir()
        self.terminal("decide", uid, "--keep", code=2)
        (self.home / RECORD).rmdir()
        self.assertEqual(self.rows("SELECT * FROM library"), [])
        with (
            patch.object(label_file, "note", side_effect=sqlite3.OperationalError("disk is full")),
            self.assertRaisesRegex(sqlite3.OperationalError, "full"),
        ):
            Decisions(self.home).save("segment", 0, "keep", None)
        self.assertEqual(self.rows("SELECT * FROM marks"), [])

    def test_unconfirmed_steps_are_reported_once_with_the_label(self):
        with recorded(self.home, LOST):
            text = self.terminal("find")
            self.assertNotIn(flush.UNSTORED, text)
            text = self.terminal("decide", self.uid("a.mp4"), "--keep", code=2)
        self.assertEqual(text, f"Error: {flush.UNSTORED}\n")
        self.assertEqual(library.held_paths(self.home, "Test"), {"a.mp4"})
        self.assertEqual(len(label_file.history(self.home)), 1)

    def test_a_folder_that_is_read_only(self):
        if os.geteuid() == 0:
            self.skipTest("An administrator can write everywhere.")
        self.protect("a.mp4")
        self.earlier_version()
        self.labels.chmod(0o400)
        self.home.chmod(0o500)
        self.addCleanup(self.home.chmod, 0o700)
        with library.connect(self.home) as db:
            self.assertEqual(len(db.execute("SELECT * FROM library").fetchall()), 1)
        self.home.chmod(0o700)
        self.assertFalse((self.home / RECORD).exists())


class AcceptTests(Losing, unittest.TestCase):
    def test_only_a_separate_act_goes_on(self):
        self.protect("x/a.mp4")
        self.lose()
        files = snapshot(self.home)
        text = self.terminal("tag", "accept-loss")
        for part in ("is missing", "Nothing has changed", "quarantined and purged", "0 clips"):
            self.assertIn(part, text)
        self.assertEqual(self.content(), None)
        shown = self.report("tag", "accept-loss")["accepted_loss"]
        for command in (
            ("tag", "accept-loss", "--apply"),
            ("tag", "accept-loss", "0" * 12, "--apply"),
            ("tag", "accept-loss", shown["code"]),
            ("tag", "accept-loss", shown["code"], shown["code"], "--apply"),
            ("tag", "accept-loss", shown["code"], "--apply", "--tag", "x"),
            ("tag", "accept-loss", shown["code"], "--apply", "--favorite"),
            ("tag", "accept-loss", shown["code"], "--apply", "--volume", "Test"),
        ):
            with self.subTest(command):
                self.terminal(*command, code=2)
        self.assertFalse(self.labels.exists())
        self.assertEqual(
            {k: v for k, v in files.items() if "lock" not in str(k)},
            {k: v for k, v in snapshot(self.home).items() if "lock" not in str(k)},
        )
        # The code is for this state only.
        empty(self.labels)
        self.terminal("tag", "accept-loss", shown["code"], "--apply", code=2)
        self.labels.unlink()
        self.assertIn("recorded", self.follow(shown["command"], preview=False))
        latest, _, earliest = label_file.history(self.home)
        self.assertEqual((latest[1], earliest[1]), ("loss accepted", "first label"))
        self.assertEqual(json.loads(latest[2])["lost"], earliest[0])
        self.assertNotEqual(latest[0], earliest[0])
        self.assertEqual(library.held_paths(self.home, "Test"), set())
        # Only now the clip counts as one that was never protected.
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        run_id = self.quarantine()["x/a.mp4"]
        self.terminal("purge", run_id, "--volume", "Test", "--apply")
        self.assertFalse((self.root / "x/a.mp4").exists())
        self.scan()
        self.assertIn("You accepted one on", self.terminal("tag", "accept-loss", code=2))
        # The lost file is now the wrong one, so a person decides again.
        self.put_back()
        self.assertIn("another work directory or was made later", self.terminal("find", code=2))
        self.accept()
        self.assertEqual(library.held_paths(self.home, "Test"), {"x/a.mp4"})
        # A second loss is refused again.
        self.labels.unlink()
        self.terminal("find", code=2)

    def code(self):
        return self.report("tag", "accept-loss")["accepted_loss"]["code"]

    def test_the_code_covers_the_whole_state(self):
        self.protect("a.mp4")
        self.earlier_version()
        shutil.copy2(self.labels, self.backup)
        self.put_back()
        with closing(sqlite3.connect(self.home / RECORD)) as db, db:
            db.execute(label_file.RECORDED)
            db.execute("INSERT INTO label_files(id,event) VALUES('one','labels saved')")
        first = self.code()
        self.assertEqual(self.code(), first)
        with self.subTest("another backup with as many labels"):
            with closing(sqlite3.connect(self.labels)) as db, db:
                db.execute("UPDATE library SET path='b.mp4'")
            self.assertNotEqual(self.code(), first)
            self.terminal("tag", "accept-loss", first, "--apply", code=2)
            self.put_back()
            self.assertEqual(self.code(), first)
        with self.subTest("another lost file"):
            with closing(sqlite3.connect(self.home / RECORD)) as db, db:
                db.execute("UPDATE label_files SET id='two'")
            self.assertNotEqual(self.code(), first)
            with closing(sqlite3.connect(self.home / RECORD)) as db, db:
                db.execute("UPDATE label_files SET id='one'")
        with self.subTest("a copied work directory"):
            home, self.home = self.home, self.home.parent / "copy"
            shutil.copytree(home, self.home)
            self.assertNotEqual(self.code(), first)

    def test_the_commands_name_the_work_directory(self):
        """A person can copy them to another terminal."""
        self.protect("a.mp4")
        self.lose()
        place = f"--work-dir {self.home}"
        with patch.dict(os.environ, PYVIDSORT_HOME=str(self.home)):
            out = io.StringIO()
            with contextlib.redirect_stderr(out):
                self.assertEqual(cli.main(["find"]), 2)
        self.assertIn(f"pyvidsort tag accept-loss {place}\n", out.getvalue())
        self.assertIn("scan and restore still work", out.getvalue())
        code = self.code()
        text = self.terminal("tag", "accept-loss")
        self.assertIn(f"pyvidsort tag accept-loss {code} --apply {place}\n", text)
        text = self.terminal("tag", "accept-loss", "0" * 12, "--apply", code=2)
        self.assertIn(place, text)

    def test_the_act_is_stored(self):
        self.protect("a.mp4")
        self.lose()
        code = self.code()
        with recorded(self.home) as events:
            self.terminal("tag", "accept-loss", code, "--apply")

        def at(name, start):
            return next(
                i
                for i, e in enumerate(events)
                if e != "stored" and e[0] == name and e[3].startswith(start)
            )

        ident = at(LABELS, "INSERT OR IGNORE INTO label_file")
        record = at(RECORD, "INSERT INTO label_files")
        self.assertIn("stored", events[ident:record])
        self.assertIn("stored", events[record:])

    def test_a_file_keeps_its_id(self):
        """So a newer backup of the same file is still the right one after the act."""
        self.protect("a.mp4")
        self.lose(only_id)
        uid = self.rows("SELECT id FROM label_file")
        self.assertIn(f"{LABELS} has no labels", self.terminal("find", code=2))
        self.accept()
        self.assertEqual(self.rows("SELECT id FROM label_file"), uid)
        self.terminal("find")
        self.assertEqual(library.held_paths(self.home, "Test"), set())
        self.put_back()
        self.terminal("find")
        self.assertEqual(library.held_paths(self.home, "Test"), {"a.mp4"})
        # The file has labels again, so their loss is noticed again.
        self.lose(only_id)
        self.terminal("find", code=2)

    def test_the_latest_id_counts(self):
        """After an accepted loss, a change must not go to the file from before it."""
        self.protect("a.mp4")
        old = label_file.history(self.home)[0][0]
        self.lose()
        self.accept()
        new = label_file.history(self.home)[0][0]
        for event in (label_file.FIRST, label_file.SAVED):
            with self.subTest(event), self.assertRaises(label_file.Lost):
                label_file.note(self.home, old, event)
        # The file was replaced after the command opened it, so its change is lost.
        with self.assertRaises(label_file.Lost), library.connect(self.home) as db:
            with db:
                data = {**library.EMPTY, "rating": 1}
                library.write(db, "id", "Test", "z.mp4", 1, library.EMPTY, data, "b", "manual")
            label_file.note(self.home, "third", label_file.ACCEPTED)
        with closing(sqlite3.connect(self.home / RECORD)) as db, db:
            db.execute("DELETE FROM label_files WHERE id='third'")
        self.terminal("decide", self.uid("a.mp4"), "--keep")
        self.assertEqual(label_file.history(self.home)[0][:2], (new, "labels saved"))
        # Two commands at once can both add it.
        events = label_file.history(self.home)
        label_file.note(self.home, new, label_file.SAVED)
        self.assertEqual(label_file.history(self.home), events)
        with patch.object(label_file, "note") as note:
            self.terminal("find")
        note.assert_not_called()

    def test_segments_are_counted(self):
        store = Decisions(self.home)
        for revision, key in ((0, "one"), (1, "one"), (0, "two")):
            store.save(key, revision, "keep", None)
        self.earlier_version()
        shutil.copy2(self.labels, self.backup)
        Decisions(self.home).save("three", 0, "keep", None)
        self.put_back()
        text = self.terminal("tag", "accept-loss")
        self.assertIn("choices of 0 clips and marks of 2 segments", text)
        self.assertEqual(self.accept()["left"], {"clips": 0, "segments": 2})

    def test_the_text_about_clips_in_quarantine(self):
        """A backup without an ID can still have the decisions, and then a purge works."""
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        run_id = self.quarantine()["x/a.mp4"]
        self.earlier_version()
        shutil.copy2(self.labels, self.backup)
        self.terminal("find")
        self.put_back()
        shown = self.report("tag", "accept-loss")["accepted_loss"]
        text = self.terminal("tag", "accept-loss", shown["code"], "--apply")
        self.assertNotIn("have lost their decisions", text)
        self.assertIn("cannot be purged if its decision is not in the file", text)
        self.terminal("purge", run_id, "--volume", "Test", "--apply")

    def test_nothing_to_accept(self):
        self.assertIn("No labels are missing", self.terminal("tag", "accept-loss", code=2))
        self.protect("a.mp4")
        text = self.terminal("tag", "accept-loss", code=2)
        self.assertIn("No labels are missing", text)
        self.assertNotIn("You accepted", text)

    def test_a_stop_during_the_act(self):
        """The file has its ID first. Until the record has it too, everything still refuses."""
        self.protect("a.mp4")
        self.lose()
        shown = self.report("tag", "accept-loss")["accepted_loss"]
        words = "tag", "accept-loss", shown["code"], "--apply"
        with patch.object(label_file, "note", side_effect=KeyboardInterrupt):
            self.terminal(*words, code=130)
        self.assertTrue(self.labels.exists())
        self.terminal("find", code=2)
        self.accept()
        self.terminal("find")

    def test_an_unconfirmed_act(self):
        self.protect("a.mp4")
        self.lose()
        code = self.report("tag", "accept-loss")["accepted_loss"]["code"]
        with recorded(self.home, LOST):
            text = self.terminal("tag", "accept-loss", code, "--apply", code=1)
        self.assertEqual(text.count(flush.UNSTORED), 1)
        self.terminal("find")

    def test_a_damaged_file_is_not_replaced(self):
        self.protect("a.mp4")
        no_database(self.labels)
        content = self.content()
        for options in ((), ("0" * 12, "--apply")):
            text = self.terminal("tag", "accept-loss", *options, code=2)
            self.assertIn(f"Damaged in the work directory: {LABELS}", text)
        self.assertEqual(self.content(), content)

    def test_the_rest_of_another_file_is_counted(self):
        self.protect("a.mp4")
        self.lose(other)
        shown = self.accept()
        self.assertEqual(shown["left"], {"clips": 1, "segments": 0})
        self.assertEqual(self.rows("SELECT id FROM library"), [("other",)])


class EarlierVersionTests(Losing, unittest.TestCase):
    def test_a_good_folder_gets_its_record(self):
        self.protect("x/a.mp4")
        for command in (("find",), ("scan", self.root, "-r", "--volume", "Test")):
            with self.subTest(command):
                self.earlier_version()
                self.terminal(*command)
                self.assertEqual(len(label_file.history(self.home)), 1)
                self.labels.unlink()
                self.terminal("find", code=2)
                self.put_back()
                (self.home / RECORD).unlink()

    def test_what_its_data_shows(self):
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        self.quarantine()
        self.protect("x/b.mp4")
        for gone, name in (("cleanup.sqlite", "plans.sqlite"), ("plans.sqlite", "cleanup.sqlite")):
            kept = (self.home / gone).read_bytes()
            for loss in (missing, empty, no_tables, no_rows):
                with self.subTest(name=name, loss=loss.__name__):
                    self.put_back()
                    self.earlier_version()
                    (self.home / gone).unlink()
                    loss(self.labels)
                    text = self.terminal("duplicates", "--volume", "Test", code=2)
                    self.assertIn(name, text)
                    self.assertIn(GONE, text)
                    (self.home / gone).write_bytes(kept)
        # With its labels, the same folder is good.
        self.put_back()
        self.earlier_version()
        self.terminal("find")
        # After an accepted loss, the old plan and quarantine say nothing any more.
        self.earlier_version()
        self.labels.unlink()
        self.accept()
        self.terminal("find")

    def test_a_folder_with_marks_only(self):
        """A plan from marks needs no choice of a whole clip."""
        Decisions(self.home).save("segment", 0, "delete", None, {"root": {"name": "Test"}})
        self.earlier_version()
        with closing(plans.database(self.home)) as db, db:
            db.execute("INSERT INTO plans VALUES('digest','revision',NULL,0)")
        self.terminal("duplicates", "--volume", "Test")
        self.terminal("find")
        self.assertEqual(len(label_file.history(self.home)), 1)

    def test_the_limit(self):
        """Without a plan or a quarantine, nothing shows that there were labels."""
        self.protect("x/a.mp4")
        self.earlier_version()
        self.labels.unlink()
        self.terminal("find")

    def test_a_backup_without_an_id(self):
        self.protect("x/a.mp4")
        copy = self.home.parent / "old"
        shutil.copytree(self.home, copy)
        self.earlier_version()
        shutil.copy2(self.labels, self.backup)
        shutil.copy2(copy / LABELS, self.labels)
        shutil.copy2(copy / RECORD, self.home / RECORD)
        self.put_back()
        self.assertIn("backup from an earlier pyvidsort", self.terminal("find", code=2))
        self.assertEqual(self.accept()["left"], {"clips": 1, "segments": 0})
        self.assertEqual(library.held_paths(self.home, "Test"), {"x/a.mp4"})


class CopyTests(Losing, unittest.TestCase):
    def test_a_copied_folder(self):
        self.protect("x/a.mp4")
        first, copy = self.home, self.home.parent / "copy"
        shutil.copytree(self.home, copy)
        self.home = copy
        self.terminal("decide", self.uid("a.mp4"), "--keep")
        self.home = first
        self.terminal("find")

    def test_a_lost_or_damaged_record(self):
        self.protect("x/a.mp4")
        (uid, *_), record = label_file.history(self.home)[0], self.home / RECORD
        record.unlink()
        self.terminal("find")
        self.assertEqual(label_file.history(self.home)[0][0], uid)
        for damage in (lost_page, no_database):
            with self.subTest(damage=damage.__name__):
                damage(record)
                text = self.terminal("find", code=2)
                self.assertTrue(text.endswith(f"work directory: {RECORD}\n"), text)
                self.terminal("restore", "--volume", "Test")
                record.unlink()
                self.terminal("find")
        self.assertEqual(library.held_paths(self.home, "Test"), {"x/a.mp4"})


class BrowserTests(Losing, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.protect("x/a.mp4")

    def open(self, *options):
        words = "web", "--volume", "Test", *options, "--work-dir", str(self.home)
        self.session = run(parser().parse_args(words))
        self.launch(library_only="--library" in options, allow_purge="--allow-purge" in options)

    def test_open_pages_refuse(self):
        self.open("--library")
        for loss in LOSSES:
            self.lose(loss)
            content = self.content()
            for body in ({"action": "find", "filters": {}}, {"action": "storage"}):
                with self.subTest(loss=loss.__name__, body=body):
                    code, data = self.post("/api/library", body)
                    self.assertEqual(code, 409, data)
                    self.assertIn(GONE, data["error"])
                    self.assertEqual(self.content(), content)

    def test_a_page_does_not_say_where_the_work_folder_is(self):
        """Also with a name that a shell, Python or JSON writes in another way."""
        work = self.home
        for name in ("it's here", 'a "b" é', "back\\slash"):
            for linked in (False, True):
                with self.subTest(name, linked=linked):
                    self.home = work.rename(work.with_name(name))
                    link = work.with_name("link")
                    link.symlink_to(self.home)
                    if linked:
                        self.home = link
                    with patch.dict(os.environ, PYVIDSORT_HOME=str(self.home)):
                        self.open("--library")
                        self.session.home = self.home
                        self.launch(library_only=True)
                        labels = self.home / LABELS
                        away = labels.rename(self.home / "away")
                        body = {"action": "find", "filters": {}}
                        code, data = self.post("/api/library", body)
                    self.assertEqual(code, 409, data)
                    self.assertIn("from your backup back into the work directory.", data["error"])
                    self.assertTrue(data["error"].endswith("pyvidsort tag accept-loss"), data)
                    away.rename(labels)
                    link.unlink()
                    self.home = work.with_name(name).rename(work)

    def test_the_workspace_names_the_file(self):
        self.open("--workspace", "--scan-folder", str(self.root))
        for job in ({"action": "scan", "profile": "inventory"}, {"action": "rank"}):
            with self.subTest(job):
                self.lose()
                current = self.session.current
                self.session.work(self.server, job)
                self.assertIn(GONE, self.session.error)
                self.assertFalse(self.labels.exists())
                self.session.current = current
        no_database(self.labels)
        self.session.work(self.server, {"action": "scan", "profile": "inventory"})
        self.assertIn(f"Damaged in the work directory: {LABELS}.", self.session.error)

    def test_a_page_names_the_damaged_file(self):
        self.open("--library")
        for name in (LABELS, RECORD, "catalog.sqlite"):
            path = self.home / name
            good = path.read_bytes()
            no_database(path)
            with self.subTest(name):
                code, data = self.post("/api/library", {"action": "find", "filters": {}})
                self.assertEqual(code, 503)
                self.assertIn(f"unavailable. Damaged in the work directory: {name}.", data["error"])
            path.write_bytes(good)
        with patch.object(library, "connect", side_effect=sqlite3.OperationalError("locked")):
            code, data = self.post("/api/library", {"action": "find", "filters": {}})
        self.assertEqual(data["error"], "Local catalog or decision store unavailable.")


class StoredStatementTests(Work, unittest.TestCase):
    """Smaller findings of the review of #238."""

    def test_an_undone_transaction_was_not_saved(self):
        with closing(flush.connect(self.labels, stored=True)) as db:
            db.execute("CREATE TABLE t (a)")
            with patch.object(flush, "store_folder", side_effect=LOST) as store:
                for undo in ("ROLLBACK", " rollback;", "-- no\nROLLBACK", "/* a\nb */ Rollback"):
                    with self.subTest(undo):
                        db.execute("BEGIN")
                        db.execute("INSERT INTO t VALUES(1)")
                        db.execute(undo)
                        self.assertFalse(db.in_transaction)
                store.assert_not_called()
                for save in ("COMMIT", "END", "-- ROLLBACK\nCOMMIT"):
                    with self.subTest(save):
                        db.execute("BEGIN")
                        db.execute("INSERT INTO t VALUES(1)")
                        self.assertRaises(flush.Unstored, db.execute, save)

    def test_only_an_unconfirmed_change_is_noted(self):
        problems = []
        with flush.noting(problems):
            raise flush.Unstored("saved")
        for error in (sqlite3.OperationalError("full"), sqlite3.DatabaseError("damaged")):
            with self.assertRaises(type(error)), flush.noting(problems):
                raise error
        self.assertEqual(problems, ["saved"])

    def batch(self, *stages, code):
        job = self.home.parent / "job.json"
        root = {"name": "Test", "path": str(self.root), "recursive": True}
        job.write_text(json.dumps({"schema": 1, "roots": [root], "stages": stages}))
        return self.terminal("batch", "run", job, code=code)

    def test_a_batch_shows_an_unconfirmed_change(self):
        self.terminal("decide", self.uid("a.mp4"), "--keep")
        (self.root / "a.mp4").chmod(0o600)
        with recorded(self.home, LOST):
            text = self.batch("scan", code=1)
        self.assertIn("'Test' scan partial", text)
        self.assertEqual(text.count(flush.UNSTORED), 1)

    def test_a_batch_names_the_damaged_file(self):
        self.terminal("decide", self.uid("a.mp4"), "--keep")
        no_database(self.labels)
        self.assertIn(f"Damaged in the work directory: {LABELS}", self.batch("scan", code=1))

    def test_the_folder_of_a_linked_journal_is_stored(self):
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        self.quarantine()
        place = self.home.parent / "place"
        place.mkdir()
        path = self.home / "cleanup.sqlite"
        path.rename(place / path.name)
        path.symlink_to(place / path.name)
        journal = quarantine.Journal(self.recovery())
        (entry,) = journal.records()
        with patch.object(flush, "store_folder") as store:
            journal.save(entry, "applied")
        store.assert_called_once_with(place)

    def test_a_damaged_catalog_is_closed(self):
        opened = []
        connect = flush.connect

        def keep(*args, **options):
            opened.append(connect(*args, **options))
            return opened[-1]

        path = self.home / "catalog.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA user_version=99")
        newer = path.read_bytes()
        for content, error in (
            (b"not a database " * 1000, sqlite3.DatabaseError),
            (newer, ValueError),
        ):
            path.write_bytes(content)
            with patch.object(flush, "connect", keep), self.assertRaises(error):
                catalog.connect(self.home)
            with self.assertRaisesRegex(sqlite3.ProgrammingError, "closed"):
                opened[-1].execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
