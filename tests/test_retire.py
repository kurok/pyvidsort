"""A person can end a damaged journal entry. No file moves, and nothing looks free by that."""

import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from unittest.mock import patch

from pyvidsort import catalog, flush, library, quarantine, retire
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main
from pyvidsort.library_web import Library
from pyvidsort.purge import Purge
from pyvidsort.review import CleanupGuards, Session, Stale
from pyvidsort.survivors import Survivors
from tests import test_damaged_journal as damage
from tests import test_purge_other_path
from tests.test_inventory import snapshot

NOTE = "moved back by hand"


class RetireTests(damage.Damage, unittest.TestCase):
    setUp, clips, reject, two, pair = (
        getattr(damage.RejectedClips, name) for name in ("setUp", "clips", "reject", "two", "pair")
    )

    def damaged(self, text="{"):
        bad, good = self.two(purging=False)
        self.write(bad, text)
        return bad, good

    def folder(self, run):
        return self.root / quarantine.VAULT / run

    def take_out(self, run, target="x/a.mp4"):
        """Do what the guide says: move the file out of the quarantine folder."""
        shutil.move(self.folder(run) / "original.mp4", self.root / target)

    def tables(self):
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db:
            return "\n".join(db.iterdump())

    def retire(self, handle, *args, answers=(NOTE, None), code=0):
        """Type the note and then the phrase, or None for the phrase that the prompt names."""
        out, given = io.StringIO(), iter(answers)

        def answer(text):
            value = next(given)
            if isinstance(value, BaseException):
                raise value
            return re.search("type (.+) > $", text)[1] if value is None else value

        with (
            redirect_stdout(out),
            redirect_stderr(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch("builtins.input", side_effect=answer),
        ):
            words = ("purge", "--volume", "Test", handle, "--retire", *(args or ("--apply",)))
            result = main([*map(str, words), "--work-dir", str(self.home)])
        if code is not None:
            self.assertEqual(result, code, out.getvalue())
        return out.getvalue()

    def untouched(self, handle, reason, *args, code=1):
        """The preview and --apply both refuse. Files and journal stay as they are."""
        files, journal = snapshot(self.root), self.tables()
        text = self.retire(handle, "--preview", *args, code=code)
        self.assertIn(reason, text)
        self.assertIn(reason, self.retire(handle, "--apply", *args, code=code))
        self.assertEqual((snapshot(self.root), self.tables()), (files, journal))
        return text

    def test_whole_way_from_the_refused_plan_to_a_new_one(self):
        bad, good = self.damaged()
        saved = self.journal("SELECT * FROM operations ORDER BY rowid")
        text, _ = self.refused()
        (command,) = re.findall("^  (pyvidsort purge .+--retire --preview .+)$", text, re.MULTILINE)
        text = self.terminal(*shlex.split(command)[1:], code=1, printed=True)
        self.assertIn("still has 'original.mp4'. Copy each file to a safe place", text)
        self.assertIn("into a new empty folder outside quarantine", text)
        self.take_out(bad)
        files, journal = snapshot(self.root), self.tables()
        for _ in range(2):
            text = self.follow(command, preview=False)
        self.assertNotIn("Not possible yet", text)
        self.assertEqual((snapshot(self.root), self.tables()), (files, journal))
        self.refused()

        text = self.retire(bad)
        self.assertIn("Retired. No file was moved or removed.", text)
        self.assertEqual(snapshot(self.root), files)
        self.assertEqual(self.journal("SELECT * FROM operations ORDER BY rowid"), saved)
        rows = self.journal("SELECT id,data,reason,created FROM retired")
        self.assertEqual(rows[0][:3], (bad, "{", NOTE))
        self.assertRegex(rows[0][3], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        history = {
            r["id"]: r for r in self.report("restore", "--volume=Test", "--history")["entries"]
        }
        self.assertEqual(history[bad]["state"], "retired")
        self.assertEqual(history[bad]["retired"], {"created_utc": rows[0][3], "reason": NOTE})
        self.assertIn(NOTE, self.terminal("restore", "--volume=Test", "--history"))
        # It is no error any more, and other clips can come back.
        self.assertEqual(self.report("restore", "--volume", "Test").get("errors", []), [])

        # A scan and a review have to come first.
        self.assertIn("retired after the last scan", self.refused_plan())
        self.scan()
        text, error = self.refused()
        self.assertEqual(error["cause"], "retired")
        (row,) = error["blocked"]
        self.assertEqual(row["path"], "x/c.mp4")
        for _ in range(2):
            self.follow(row["command"], preview=False)
        self.reject("a.mp4", "c.mp4")
        self.assertEqual({r["path"] for r in self.plan()["recordings"]}, {"x/a.mp4", "x/c.mp4"})
        # What was quarantined before can only come back.
        text = self.terminal("purge", "--volume", "Test", good, "--apply", code=1)
        self.assertIn("was quarantined before a damaged journal entry was retired", text)
        (command,) = re.findall("^ *(pyvidsort restore .+--apply .+)$", text, re.MULTILINE)
        self.follow(command, preview=False)
        self.assertTrue((self.root / "x/b.mp4").exists())
        self.terminal("quarantine", "--plan", self.file, "--apply")
        rows = self.report("restore", "--volume", "Test")["entries"]
        new = next(r["id"] for r in rows if r["path"] == "x/a.mp4")
        self.terminal("purge", "--volume", "Test", new, "--apply")
        self.assertFalse((self.root / "x/a.mp4").exists())

    def test_plan_from_before_does_not_count(self):
        bad, _ = self.two(purging=False)
        self.plan()
        self.write(bad, "{")
        self.take_out(bad)
        self.retire(bad)
        apply = "quarantine", "--plan", self.file, "--apply"
        self.assertIn("retired after the last scan", self.terminal(*apply, code=2))
        self.scan()
        self.assertIn("Their decisions are too old", self.terminal(*apply, code=2))
        self.assertTrue((self.root / "x/c.mp4").exists())

    def refused_plan(self):
        return self.plan(code=2)["errors"][0]["error"]

    def test_healthy_unknown_and_retired_entries(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.untouched(good, "is not damaged, so it cannot be retired", code=2)
        self.untouched("0" * 32, "Unknown operation for this volume", code=2)
        self.retire(bad)
        self.untouched(bad, "You retired it on", code=2)
        for words in (("restore",), ("purge",)):
            code = 1 if words == ("purge",) else 2
            text = self.terminal(*words, "--volume", "Test", bad, "--preview", code=code)
            self.assertIn("You retired it on", text)

    def test_every_kind_of_file_that_is_left_blocks_it(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        for name in (".purge-" + "0" * 32, "edit.mp4", "original.LRF", "notes.txt"):
            with self.subTest(name):
                (self.folder(bad) / name).write_bytes(b"x")
                self.untouched(bad, repr(name))
                (self.folder(bad) / name).unlink()
        (self.folder(bad) / "more").mkdir()
        self.untouched(bad, "'more'")
        (self.folder(bad) / "more").rmdir()
        (self.folder(bad) / ".DS_Store").write_bytes(b"x")
        self.retire(bad)

    def test_every_note_ends_with_a_command_that_works(self):
        self.damaged()
        listed = self.terminal("purge", "--volume", "Test")
        errors = self.report("restore", "--volume", "Test", code=1)["errors"]
        lines = [line for line in listed.splitlines() if "is damaged" in line]
        for text in (*lines, errors[0]["error"]):
            _, found, command = text.partition("before you retire it: ")
            self.assertTrue(found, text)
            words = shlex.split(command)[1:]
            text = self.terminal(*words, code=1, printed=True)
            self.assertIn("still has 'original.mp4'", text)
        self.assertEqual(len(lines), 1)

    def test_missing_folder(self):
        bad, _ = self.damaged()
        self.folder(bad).rename(self.home / "away")
        self.untouched(bad, "is missing, so pyvidsort cannot tell where its file is")
        # Somebody renamed the folder.
        (self.home / "away").rename(self.folder("renamed"))
        self.untouched(bad, "is missing")
        self.folder(bad).mkdir()
        self.untouched(bad, f"No journal entry names '{quarantine.VAULT}/renamed'")

    @unittest.skipIf(os.geteuid() == 0, "root can read every folder")
    def test_folder_that_cannot_be_read(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        self.folder(bad).chmod(0)
        self.addCleanup(self.folder(bad).chmod, 0o700)
        self.assertIn("cannot be read", self.retire(bad, "--preview", code=1))
        self.assertIn("cannot be read", self.retire(bad, code=1))
        self.assertNotIn("CREATE TABLE retired", self.tables())

    def test_entry_without_a_folder_name_looks_in_the_whole_quarantine(self):
        bad, good = self.damaged()
        self.journal("UPDATE operations SET id=NULL WHERE id=?", bad)
        text, _ = self.refused()
        (command,) = re.findall("^  (pyvidsort purge .+--retire --preview .+)$", text, re.MULTILINE)
        handle = shlex.split(command)[4]
        self.assertRegex(handle, r"^entry-\d+$")
        text = self.untouched(handle, f"No journal entry names '{quarantine.VAULT}/{bad}'")
        self.assertNotIn(good, text)
        self.take_out(bad)
        self.retire(handle, answers=(NOTE, "RETIRE"), code=1)
        self.retire(handle)
        self.assertEqual(self.report("restore", "--volume", "Test").get("errors", []), [])

    def test_partner_in_quarantine_comes_first(self):
        runs = self.pair()
        master, _ = runs["x/a.mp4"], runs["x/a.LRF"]
        self.write(master, "{")
        self.take_out(master)
        text = self.untouched(master, "'x/a.LRF' is still in quarantine and belongs to this entry")
        (command,) = re.findall("^ *(pyvidsort restore .+--apply .+)$", text, re.MULTILINE)
        self.follow(command, preview=False)
        self.retire(master)

    def test_only_a_person_can_do_it(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        journal = self.tables()
        for answers in (
            ("", None),
            ("   ", None),
            (NOTE, "retire " + bad[:8]),
            (NOTE, ""),
            (NOTE, "y"),
            (NOTE, EOFError()),
            (KeyboardInterrupt(),),
        ):
            with self.subTest(answers=repr(answers)):
                self.assertIn("Cancelled.", self.retire(bad, answers=answers, code=1))
        self.retire(bad, answers=("two\x1blines", None), code=2)
        with patch.object(retire, "TTL", 0):
            self.assertIn("Confirmation expired", self.retire(bad, code=2))
        for words in (["--goal-bytes", "5"], ["--close-missing"]):
            with self.subTest(words):
                self.terminal("purge", "--volume", "Test", bad, "--retire", *words, code=2)
        self.terminal("purge", "--volume", "Test", "--retire", "--apply", code=2)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            words = ["purge", "--volume", "Test", bad, "--retire", "--apply"]
            self.assertEqual(main([*words, "--work-dir", str(self.home)]), 2)
        self.assertEqual(self.tables(), journal)

    def test_change_during_the_question(self):
        bad, _ = self.damaged()
        self.take_out(bad)

        def add_file():
            (self.folder(bad) / ".purge-1").write_bytes(b"clip")

        for change in (add_file, lambda: self.write(bad, "[")):
            real = library.text

            def note(value, limit, change=change, real=real):
                change()
                return real(value, limit)

            with patch.object(library, "text", note):
                self.assertIn("changed. Preview again", self.retire(bad, code=2))
            self.assertNotIn("CREATE TABLE retired", self.tables())
            (self.folder(bad) / ".purge-1").unlink(missing_ok=True)

    def test_interrupted_run(self):
        """It is done as a whole or not at all, and the command can run again."""
        bad, _ = self.damaged()
        self.take_out(bad)
        journal = self.tables()
        with patch.object(retire.secrets, "token_hex", side_effect=KeyboardInterrupt):
            self.retire(bad, code=130)
        self.assertEqual(self.tables(), journal)
        # Stop between the copy of the entry and its event.
        stop = "CREATE TRIGGER stop BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END"
        self.journal(stop)
        self.retire(bad, code=2)
        self.journal("DROP TRIGGER stop")
        self.assertEqual(self.tables(), journal)
        self.refused()
        # Stop after the commit.
        with patch.object(flush, "store_folder", side_effect=KeyboardInterrupt):
            self.retire(bad, code=130)
        self.assertIn("You retired it on", self.retire(bad, code=2))
        self.assertEqual(self.journal("SELECT count(*) FROM retired"), [(1,)])
        self.assertIn("retired after the last scan", self.refused_plan())

    def test_an_entry_that_changes_later_blocks_again(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        self.retire(bad)
        self.write(bad, "[]")
        self.assertIn("until you retire the damaged entry", self.refused()[0])

    def test_earlier_pyvidsort_still_stops_at_it(self):
        """It reads this table only, and it refuses each entry that it cannot use."""
        bad, _ = self.damaged()
        before = self.journal("SELECT rowid,* FROM operations")
        columns = self.journal("PRAGMA table_info(operations)")
        self.take_out(bad)
        self.retire(bad)
        self.assertEqual(self.journal("SELECT rowid,* FROM operations"), before)
        self.assertEqual(self.journal("PRAGMA table_info(operations)"), columns)
        with patch.object(quarantine, "has_retired", return_value=False):
            self.assertIn(f"{bad} ", self.refused()[0])

    def test_saved_state_cannot_claim_to_be_retired(self):
        bad, _ = self.two(purging=False)
        self.write(bad, {**self.saved(bad), "state": "retired"})
        record = self.records()[bad]
        self.assertIn("is damaged", record["damaged"])
        self.refused()

    def labels(self, clip, **columns):
        """Change saved labels. pyvidsort itself never writes such values."""
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            for column, value in columns.items():
                db.execute(f"UPDATE library SET {column}=? WHERE path=?", (value, clip))

    def test_damaged_labels_count_as_protected(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        # The text of the entry is lost, so nobody can tell whose labels these are.
        good = {}
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db:
            good.update(db.execute("SELECT path,data FROM library"))
        for path, columns in (("x/a.mp4", {"data": "{"}), ("x/c.mp4", {"data": '{"choice": 5}'})):
            self.labels(path, **columns)
            text = self.retire(bad, "--preview")
            self.assertIn(f"damaged labels of {path!r}, which count as protected", text)
            self.labels(path, data=good[path])
        self.labels("x/c.mp4", data="{")
        self.retire(bad)
        self.terminal("scan", self.root, "-r", "--volume=Test", code=1)
        files = snapshot(self.root)
        text = self.refused_plan()
        self.assertIn("Damaged labels of 'x/c.mp4'. Such a clip counts as protected.", text)
        self.assertEqual(snapshot(self.root), files)
        # A clip with a segment mark gets here too. No command can clear damaged labels.
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db:
            clip = db.execute("SELECT path,stamp FROM clips WHERE path='x/c.mp4'").fetchone()
        with self.assertRaisesRegex(Stale, "^Damaged labels of 'x/c.mp4'"):
            retire.check_decisions(self.recovery(), [clip])
        # The labels from a backup are still older than the new scan.
        self.labels("x/c.mp4", data=good["x/c.mp4"])
        self.assertIn("Their decisions are too old", self.refused_plan())

    def uid(self, path):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db:
            return db.execute("SELECT id FROM library WHERE path=?", (path,)).fetchone()[0]

    def test_labels_of_the_entry_are_named_and_others_are_not(self):
        bad, _ = self.two(purging=False)
        entry = self.saved(bad)
        self.write(bad, {**entry, "state": 5})
        self.take_out(bad)
        self.labels("x/c.mp4", data="{")
        self.assertNotIn("damaged labels", self.retire(bad, "--preview"))
        self.labels("x/a.mp4", data="{")
        text = self.retire(bad, "--preview")
        self.assertIn("damaged labels of 'x/a.mp4'", text)
        self.assertNotIn("x/c.mp4", text)
        # Without a readable path, the labels can be of any clip.
        self.labels("x/c.mp4", path=b"x/\xff.mp4")
        self.assertIn("damaged labels of 'x/\\udcff.mp4'", self.retire(bad, "--preview"))

    def test_older_backup_of_the_labels_does_not_count(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        store, backup = self.home / "review.sqlite", self.home.parent / "backup.sqlite"
        shutil.copy(store, backup)
        uid = self.uid("x/c.mp4")
        self.terminal("decide", uid, "--reject", "--notes", "later", "--reason", "r")
        self.retire(bad)
        self.scan()
        # The backup is from before that scan, so another one has to come first.
        shutil.copy(backup, store)
        self.assertIn("review.sqlite is older", self.refused_plan())
        self.scan()
        self.assertIn("Their decisions are too old", self.refused_plan())

    def test_record_reaches_the_drive_beside_the_real_journal(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        journal, real = self.home / "cleanup.sqlite", self.home.parent / "real.sqlite"
        journal.rename(real)
        journal.symlink_to(real)
        with patch.object(flush, "store_folder", wraps=flush.store_folder) as stored:
            self.retire(bad)
        self.assertEqual(stored.call_args.args, (real.resolve().parent,))
        self.assertTrue(journal.is_symlink())

    def test_damaged_databases_are_named(self):
        for name in ("review.sqlite", "cleanup.sqlite"):
            with self.subTest(name):
                path = self.home / name
                if name == "review.sqlite":
                    bad, _ = self.damaged()
                    self.take_out(bad)
                content = path.read_bytes()
                path.write_bytes(b"not a database, " * 512)
                text = self.retire(bad, "--preview", code=2)
                self.assertIn("Damaged in the work directory:", text)
                self.assertIn(name, text)
                path.write_bytes(content)

    def rejects_again(self, uid):
        self.terminal("decide", uid, "--undecided")
        self.terminal("decide", uid, "--reject", "--reason", "r", "--acknowledge-unique")

    def item(self, path):
        return next(i for i in self.report("find")["items"] if i["path"] == path)

    def end(self, *, scan=True):
        """Retire an entry while x/c.mp4 has an old reject."""
        bad, _ = self.damaged()
        self.take_out(bad)
        self.retire(bad)
        if scan:
            self.scan()

    def never_goes(self):
        """The old decision starts no cleanup, and the file stays."""
        self.assertRegex(self.refused_plan(), "too old for a cleanup|No pending reviewed rejects")
        self.assertTrue((self.root / "x/c.mp4").exists())

    def test_old_reject_does_not_count_at_a_new_path(self):
        for scan in (False, True):
            with self.subTest(scanned_before=scan):
                if scan:
                    self.doCleanups()
                    self.setUp()
                self.end(scan=scan)
                # Nothing of this volume may be in quarantine when it moves.
                for row in self.report("restore", "--volume", "Test")["entries"]:
                    self.terminal("restore", row["id"], "--volume", "Test", "--apply")
                old = self.uid("x/c.mp4")
                self.root = self.root.rename(self.root.with_name("moved"))
                self.terminal("scan", self.root, "-r", "--volume=Test", "--confirm-root")
                self.assertNotEqual(self.item("x/c.mp4")["id"], old)
                self.never_goes()
                self.rejects_again(self.item("x/c.mp4")["id"])
                self.assertIn("x/c.mp4", {r["path"] for r in self.plan()["recordings"]})
                self.terminal("quarantine", "--plan", self.file, "--apply")
                rows = self.report("restore", "--volume", "Test")["entries"]
                (new,) = (r["id"] for r in rows if r["path"] == "x/c.mp4")
                self.terminal("purge", "--volume", "Test", new, "--apply")
                self.assertFalse((self.root / "x/c.mp4").exists())

    def test_reject_before_the_scan_does_not_count(self):
        self.end(scan=False)
        self.rejects_again(self.uid("x/c.mp4"))
        self.assertIn("retired after the last scan", self.refused_plan())
        self.scan()
        self.never_goes()

    def test_reject_that_an_undo_brings_back_does_not_count(self):
        self.end()
        uid = self.uid("x/c.mp4")
        batch = self.report("decide", uid, "--undecided", "--apply")["batch"]
        self.assertIn("No pending", self.refused_plan())
        self.terminal("tag", "undo", batch, "--apply")
        self.assertEqual(self.item("x/c.mp4")["data"]["choice"], "reject")
        self.never_goes()

    def test_only_a_decision_makes_a_reject_new(self):
        """Any other origin of the last change could bring back an old reject."""
        self.end()
        self.rejects_again(self.uid("x/c.mp4"))
        self.plan()
        for origin in ("undo", library.UNDO_EARLIER, "decisions import", "tags import"):
            with self.subTest(origin):
                with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
                    last = "(SELECT max(rowid) FROM changes)"
                    db.execute(f"DELETE FROM changes WHERE rowid<{last}")
                    db.execute("UPDATE changes SET origin=?", (origin,))
                self.never_goes()

    def test_import_and_other_labels_do_not_make_a_reject_new(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        uid, file = self.uid("x/c.mp4"), self.home.parent / "decisions.json"
        self.retire(bad)
        self.scan()
        self.terminal("tag", "add", uid, "--tag", "boat")
        self.never_goes()
        self.terminal("decisions", "export", "--output", file)
        self.terminal("decisions", "import", file, "--apply")
        self.never_goes()

    def test_labels_without_a_history_do_not_count(self):
        self.end()
        self.rejects_again(self.uid("x/c.mp4"))
        self.plan()
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM changes")
        self.never_goes()

    def test_purge_needs_the_scan_too(self):
        """An older review.sqlite came back after the clip went to quarantine."""
        self.end(scan=False)
        backup = self.home.parent / "backup.sqlite"
        shutil.copy(self.home / "review.sqlite", backup)
        self.scan()
        self.rejects_again(self.uid("x/c.mp4"))
        runs = self.quarantine()
        shutil.copy(backup, self.home / "review.sqlite")
        text = self.terminal("purge", "--volume=Test", runs["x/c.mp4"], "--apply", code=1)
        self.assertIn("review.sqlite is older", text)

    def test_damaged_start_of_a_review_needs_another_scan(self):
        self.end()
        self.rejects_again(self.uid("x/c.mp4"))
        self.plan()
        for column, value in (("marks", "{"), ("marks", '{"a": "b"}'), ("change", "x")):
            with self.subTest(column, value=value):
                with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
                    db.execute(f"UPDATE review_starts SET {column}=?", (value,))
                self.assertIn("Scan volume 'Test' again", self.refused_plan())
                self.scan()
                self.never_goes()

    def test_scan_that_cannot_read_the_labels_starts_no_review(self):
        self.end(scan=False)
        with patch("pyvidsort.versions.carry", side_effect=sqlite3.DatabaseError("damaged")):
            self.terminal("scan", self.root, "-r", "--volume=Test", code=1)
        self.assertIn("retired after the last scan", self.refused_plan())

    def test_printed_commands_reach_this_work_folder(self):
        """Another catalog, which a command without --work-dir uses, lists the same drive."""
        bad, _ = self.two(purging=False)
        entry = self.saved(bad)
        self.write(bad, {**entry, "state": 5})
        self.take_out(bad, "x/recovered.mp4")
        (self.root / "x/a.mp4").write_bytes(b"another clip at the former path")
        other = {"PYVIDSORT_HOME": str(self.home.parent / "other")}
        with patch.dict(os.environ, other), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["scan", str(self.root), "-r", "--volume", "Test"]), 0)
        text = self.retire(bad)
        find, protect = re.findall("^  (pyvidsort (?:find|decide) .+)$", text, re.MULTILINE)
        self.assertIn("again.\n", text)
        self.scan()
        shown = self.terminal(*shlex.split(find)[1:], printed=True)
        uid = self.item("x/recovered.mp4")["id"]
        self.assertIn(uid, shown)
        words = [uid if w == "CLIP_ID" else w for w in shlex.split(protect)[1:]]
        self.terminal(*words, printed=True)
        self.assertEqual(self.item("x/recovered.mp4")["data"]["choice"], "protected")

    def moved_drive(self, renumber=False):
        """Give the drive another path, or a catalog that knows another device number."""
        if renumber:
            with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
                (path, inode) = db.execute("SELECT path,inode FROM roots").fetchone()
                db.execute("UPDATE roots SET device=device+1")
                (device,) = db.execute("SELECT device FROM roots").fetchone()
            volume = json.dumps(["Test", path, device, inode])
            self.journal("UPDATE operations SET volume=?", volume)
        else:
            self.root = self.root.rename(self.root.with_name("moved"))
        return "--at-root", str(self.root)

    def test_drive_at_a_new_path_or_number(self):
        for renumber in (False, True):
            with self.subTest(renumber=renumber):
                if renumber:
                    self.doCleanups()
                    self.setUp()
                bad, good = self.damaged()
                self.take_out(bad)
                at = self.moved_drive(renumber)
                scan = "scan", self.root, "-r", "--volume=Test", "--confirm-root"
                text = self.terminal(*scan, code=2)
                self.assertIn("For a damaged entry, use purge --retire --at-root.", text)
                self.assertIn("repeat this command with --at-root", self.retire(bad, code=2))
                text = self.terminal("purge", "--volume=Test", bad, *at, "--preview", code=2)
                self.assertIn("Use --at-root with --retire", text)
                files = snapshot(self.root)
                self.retire(bad, "--preview", *at)
                self.assertIn("again with --confirm-root", self.retire(bad, "--apply", *at))
                self.assertEqual(snapshot(self.root), files)
                # The other clip comes back first, and then the volume can move.
                self.terminal("restore", "--volume=Test", good, *at, "--apply")
                self.terminal(*scan)
                self.never_goes()

    def test_partner_at_a_new_path_is_restored_there(self):
        runs = self.pair()
        self.write(runs["x/a.mp4"], "{")
        self.take_out(runs["x/a.mp4"])
        at = self.moved_drive()
        text = self.retire(runs["x/a.mp4"], "--preview", *at, code=1)
        (command,) = re.findall("^ *(pyvidsort restore .+)$", text, re.MULTILINE)
        self.terminal(*shlex.split(command)[1:], printed=True)
        self.retire(runs["x/a.mp4"], "--apply", *at)

    def test_new_number_needs_a_sign_that_it_is_the_same_drive(self):
        bad, _ = self.damaged()
        self.journal("UPDATE operations SET id=NULL WHERE id=?", bad)
        self.take_out(bad)
        (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
        handle, at = f"entry-{number}", self.moved_drive(renumber=True)
        self.retire(handle, "--preview", *at)
        manifest = self.folder(bad) / "recovery.json"
        content = manifest.read_bytes()
        manifest.write_bytes(b"{}")
        self.assertIn("Nothing on this drive shows", self.retire(handle, "--apply", *at, code=1))
        # The folder of all entries has no ID.
        loose = self.root / quarantine.VAULT / "recovery.json"
        loose.write_text(json.dumps({"id": quarantine.VAULT, "archive": quarantine.VAULT}))
        self.assertIn("Nothing on this drive shows", self.retire(handle, "--apply", *at, code=1))
        loose.unlink()
        manifest.write_bytes(content)
        # Another folder at the same place is no drive of this volume.
        away = self.root.rename(self.root.with_name("away"))
        shutil.copytree(away, self.root)
        self.assertIn("same directory identity", self.retire(handle, "--apply", *at, code=2))

    def other_drive(self):
        """Put another drive with the same path and numbers in place of the real one."""
        real = self.root.rename(self.root.with_name("real"))
        self.root.mkdir()
        info = self.root.stat()
        volume = json.dumps(["Test", str(self.root), info.st_dev, str(info.st_ino)])
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE roots SET device=?,inode=?", (info.st_dev, str(info.st_ino)))
        self.journal("UPDATE operations SET volume=?", volume)
        return real

    def test_another_drive_with_the_same_numbers_ends_no_entry(self):
        """The file is still in quarantine on the real drive."""
        for renumber in (False, True):
            with self.subTest(renumber=renumber):
                if renumber:
                    self.doCleanups()
                    self.setUp()
                bad, _ = self.damaged()
                real = self.other_drive()
                at = self.moved_drive(renumber=True) if renumber else ()
                manifest = (real / quarantine.VAULT / bad / "recovery.json").read_bytes()

                def refused(bad=bad, at=at):
                    text = self.untouched(bad, "Nothing on this drive shows", *at)
                    self.assertNotIn("make an empty folder", text)

                refused()
                self.folder(bad).mkdir(parents=True)
                refused()
                other = json.dumps({**json.loads(manifest), "id": "f" * 32}).encode()
                elsewhere = {**json.loads(manifest), "archive": f"{quarantine.VAULT}/{'f' * 32}"}
                for text in (b"{}", b"[]", b"{", other, json.dumps(elsewhere).encode()):
                    (self.folder(bad) / "recovery.json").write_bytes(text)
                    refused()
                self.assertTrue((real / quarantine.VAULT / bad / "original.mp4").exists())
                # The real drive comes back and shows it.
                shutil.rmtree(self.root)
                self.root.mkdir()
                shutil.move(real / quarantine.VAULT, self.root)
                info = self.root.stat()
                with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
                    db.execute("UPDATE roots SET inode=?", (str(info.st_ino),))
                    (device,) = db.execute("SELECT device FROM roots").fetchone()
                volume = json.dumps(["Test", str(self.root), device, str(info.st_ino)])
                self.journal("UPDATE operations SET volume=?", volume)
                (self.folder(bad) / "original.mp4").unlink()
                self.retire(bad, "--apply", *at)

    def test_only_the_folder_of_the_entry_shows_its_drive(self):
        """A person cannot make this folder by hand, and a healthy entry does not replace it."""
        bad, _ = self.damaged()
        self.take_out(bad)
        manifest = self.folder(bad) / "recovery.json"
        content = manifest.read_bytes()
        manifest.unlink()
        self.untouched(bad, "Nothing on this drive shows")
        self.folder(bad).rmdir()
        text = self.untouched(bad, f"its own recovery.json: '{quarantine.VAULT}/{bad}'")
        self.assertNotIn("make an empty folder", text)
        self.folder(bad).mkdir()
        self.untouched(bad, "Nothing on this drive shows")
        # A link can lead to a file on another drive.
        saved = self.home.parent / "saved.json"
        saved.write_bytes(content)
        manifest.symlink_to(saved)
        self.untouched(bad, "Nothing on this drive shows")
        manifest.unlink()
        manifest.write_bytes(content)
        self.retire(bad)

    def test_healthy_entry_of_another_drive_proves_nothing(self):
        """Two cards can have the same name, path and numbers. Each has files in quarantine."""
        for nameless in (False, True):
            with self.subTest(nameless=nameless):
                if nameless:
                    self.doCleanups()
                    self.setUp()
                self.clips("a.mp4", "k.mp4")
                self.reject("a.mp4", "k.mp4")
                runs = self.quarantine()
                bad, other = runs["x/a.mp4"], runs["x/k.mp4"]
                # This drive has only the second clip. The first one is on the real drive.
                real = self.root.with_name("real") / bad
                real.parent.mkdir()
                self.folder(bad).rename(real)
                self.write(bad, "{")
                handle = bad
                if nameless:
                    self.journal("UPDATE operations SET id=NULL WHERE id=?", bad)
                    (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
                    handle = f"entry-{number}"
                text = self.untouched(handle, "Nothing on this drive shows")
                self.assertIn(bad, text)
                self.assertNotIn("make an empty folder", text)
                self.folder(bad).mkdir()
                self.untouched(handle, "Nothing on this drive shows")
                self.assertTrue((real / "original.mp4").exists())
                self.folder(bad).rmdir()
                real.rename(self.folder(bad))
                self.untouched(handle, "'original.mp4'")
                self.take_out(bad)
                self.retire(handle)
                self.assertTrue((self.folder(other) / "original.mp4").exists())

    def test_entries_without_an_id_need_each_lost_folder(self):
        """Nobody knows which folder belongs to which entry."""
        runs = self.pair()
        first, second = runs["x/a.mp4"], runs["x/b.mp4"]
        for run in runs.values():
            self.write(run, "{")
        for run in (first, second):
            self.take_out(run, f"x/{run}.mp4")
            self.journal("UPDATE operations SET id=NULL WHERE id=?", run)
        (number,), _ = self.journal("SELECT rowid FROM operations WHERE id IS NULL")
        handle = f"entry-{number}"
        self.assertNotIn("Nothing on this drive", self.retire(handle, "--preview", code=None))
        for run in (first, second):
            away = self.folder(run).rename(self.home / "away")
            text = self.untouched(handle, "Nothing on this drive shows")
            self.assertIn(f"its own recovery.json: '{quarantine.VAULT}/{run}'", text)
            away.rename(self.folder(run))
        # An entry without events can be the one of another drive.
        self.journal("DELETE FROM events WHERE id=?", second)
        self.untouched(handle, "does not say which quarantine folder the entry had")
        self.journal("DELETE FROM events")
        self.untouched(handle, "does not say which quarantine folder the entry had")

    def test_folder_of_the_work_directory_is_no_drive(self):
        bad, _ = self.damaged()
        inside = self.home / "drive"
        inside.mkdir()
        for folder in (self.home, inside, self.home.parent):
            with self.subTest(folder):
                text = self.retire(bad, "--preview", "--at-root", folder, code=2)
                self.assertIn("private work directories must be separate", text)

    def test_two_retired_entries(self):
        """Only what is from after the last scan of both counts."""
        self.end()
        self.rejects_again(self.uid("x/c.mp4"))
        runs = self.quarantine()
        good = next(r for r, e in self.records().items() if e["path"] == "x/b.mp4")
        between = self.item("x/a.mp4")["id"]
        self.rejects_again(between)
        self.write(good, "{")
        self.take_out(good, "x/b.mp4")
        self.retire(good)
        self.assertEqual(len(self.journal("SELECT token FROM retired")), 2)
        # One of the two has its scan already.
        self.assertIn("retired after the last scan", self.refused_plan())
        words = "purge", "--volume=Test", runs["x/c.mp4"], "--apply"
        self.assertIn("retired after the last scan", self.terminal(*words, code=1))
        self.scan()
        self.assertIn("Their decisions are too old", self.refused_plan())
        self.assertIn("was quarantined before a damaged", self.terminal(*words, code=1))
        self.rejects_again(self.item("x/a.mp4")["id"])
        self.assertEqual({r["path"] for r in self.plan()["recordings"]}, {"x/a.mp4"})

    def test_archived_edit_of_a_restored_clip_can_go(self):
        """The original is back, so an older entry protects nothing in this purge."""
        bad, good = self.damaged()
        self.take_out(bad)
        self.retire(bad)
        session = self.recovery()
        with self.assertRaisesRegex(Stale, "after the last scan"):
            retire.check_purge(session, {"id": good, "path": "x/b.mp4"}, "restored")
        self.scan()
        retire.check_purge(session, {"id": good, "path": "x/b.mp4"}, "restored")
        with self.assertRaisesRegex(Stale, "was quarantined before"):
            retire.check_purge(session, {"id": good, "path": "x/b.mp4"}, "applied")

    def test_reject_on_the_review_page_is_a_new_one(self):
        self.end()
        self.terminal("decide", self.uid("x/c.mp4"), "--undecided")
        session, clip = self.recovery(), self.root / "x/c.mp4"
        session.sources["clip"] = {"path": "x/c.mp4", "stamp": catalog.stamp(clip.stat())}
        body = {"action": "choice", "tokens": ["clip"], "choice": "reject", "unique": True}
        revision = self.item("x/c.mp4")["revision"]
        self.assertTrue(Library(session).request({**body, "revision": revision})["batch"])
        self.assertEqual({r["path"] for r in self.plan()["recordings"]}, {"x/c.mp4"})

    def test_partner_of_a_damaged_preview_and_of_an_entry_without_an_id(self):
        runs = self.pair()
        clip, preview = runs["x/a.mp4"], runs["x/a.LRF"]
        saved = self.saved(preview)
        self.write(preview, "{")
        self.folder(preview).joinpath("original.LRF").rename(self.root / "x/a.LRF")
        self.untouched(preview, "'x/a.mp4' is still in quarantine and belongs to this entry")
        self.write(preview, saved)
        (self.root / "x/a.LRF").rename(self.folder(preview) / "original.LRF")
        # Nobody knows the ID, but the preview still names a clip that is not in the journal.
        self.write(clip, "{")
        self.journal("UPDATE operations SET id=NULL WHERE id=?", clip)
        self.take_out(clip)
        (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
        self.untouched(f"entry-{number}", "'x/a.LRF' is still in quarantine")

    def test_healthy_pair_does_not_block_an_entry_without_an_id(self):
        runs = self.pair()
        self.write(runs["x/b.mp4"], "{")
        self.journal("UPDATE operations SET id=NULL WHERE id=?", runs["x/b.mp4"])
        self.take_out(runs["x/b.mp4"], "x/b.mp4")
        (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
        self.retire(f"entry-{number}")

    def test_loose_file_and_folders_of_other_entries(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.retire(bad, "--preview")
        loose = self.root / quarantine.VAULT / "clip.mp4"
        loose.write_bytes(b"clip")
        text = self.untouched(bad, "No journal entry names")
        self.assertIn(f"{quarantine.VAULT}/clip.mp4", text)
        loose.unlink()
        # A folder that only an entry of another volume names is not of this entry.
        self.journal('UPDATE operations SET volume=\'["Else","/x",1,"2"]\' WHERE id=?', good)
        self.assertNotIn("No journal entry names", self.retire(bad, "--preview"))
        # The entry itself claims no other folder.
        folder = self.folder("f" * 32)
        folder.mkdir()
        (folder / "original.mp4").write_bytes(b"clip")
        self.untouched(bad, f"No journal entry names '{quarantine.VAULT}/{'f' * 32}'")

    def test_folder_with_the_odd_id_of_the_entry_itself(self):
        bad, _ = self.damaged()
        self.journal("UPDATE operations SET id='renamed' WHERE id=?", bad)
        self.folder(bad).rename(self.folder("renamed"))
        self.untouched("renamed", f"No journal entry names '{quarantine.VAULT}/renamed'")

    def test_entry_that_changes_just_before_the_write(self):
        bad, _ = self.damaged()
        self.take_out(bad)
        session = self.recovery()
        journal = quarantine.Journal(session)
        record, exact, _ = retire.inspect(session, journal, bad)
        self.write(bad, "[")
        with self.assertRaisesRegex(Stale, "The entry changed"):
            retire.save(session, journal, record, exact, NOTE)
        self.assertNotIn("CREATE TABLE retired", self.tables())
        # The text is the same, but the entry belongs to another volume now.
        self.write(bad, "{")
        self.journal("UPDATE operations SET volume='other' WHERE id=?", bad)
        journal_before = self.tables()
        with self.assertRaisesRegex(Stale, "The entry changed"):
            retire.save(session, journal, record, exact, NOTE)
        self.assertEqual(self.tables(), journal_before)

    def test_one_entry_at_a_time(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.write(good, "{")
        self.take_out(good, "x/b.mp4")
        journal = self.tables()
        for ids in ((), (bad, good), (good, bad)):
            text = self.terminal("purge", "--volume=Test", *ids, "--retire", "--preview", code=2)
            self.assertIn("Use --retire with one operation ID", text)
        self.assertEqual(self.tables(), journal)

    def test_folder_of_an_entry_that_lost_only_its_id(self):
        """Its text still names the folder, so the file there belongs to that entry."""
        bad, good = self.damaged()
        self.take_out(bad)
        self.journal("UPDATE operations SET id=NULL WHERE id=?", good)
        self.assertNotIn("No journal entry names", self.retire(bad))
        self.assertTrue((self.folder(good) / "original.mp4").exists())

    def test_cannot_retire_into_the_folder_of_another_entry(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.take_out(good, "x/b.mp4")
        self.write(bad, {"archive": f"{quarantine.VAULT}/{good}"})
        self.journal("UPDATE operations SET id=NULL WHERE id=?", bad)
        (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
        handle = f"entry-{number}"
        self.untouched(handle, "the ID of another journal entry")
        (self.root / "x/b.mp4").rename(self.folder(good) / "original.mp4")
        message = self.untouched(handle, "the ID of another journal entry")
        self.assertNotIn("Copy each file", message)

    def test_cannot_retire_when_two_unreadable_ids_name_the_same_folder(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.write(bad, {"archive": f"{quarantine.VAULT}/{good}"})
        self.journal("UPDATE operations SET id=NULL WHERE id IN (?,?)", bad, good)
        for (number,) in self.journal("SELECT rowid FROM operations WHERE id IS NULL"):
            with self.subTest(number=number):
                message = self.untouched(f"entry-{number}", "another journal entry")
                self.assertNotIn("Copy each file", message)

    def test_folder_id_with_another_case_claims_only_the_same_folder(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.take_out(good, "x/b.mp4")
        run = "a" * 32
        archive = f"{quarantine.VAULT}/{run}"
        self.folder(run).mkdir()
        (self.folder(run) / "recovery.json").write_text(json.dumps({"id": run, "archive": archive}))
        self.write(bad, {"archive": archive})
        self.journal("UPDATE operations SET id=NULL WHERE id=?", bad)
        self.journal("UPDATE operations SET id=? WHERE id=?", run.upper(), good)
        (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
        handle = f"entry-{number}"
        if self.folder(run.upper()).exists():
            self.untouched(handle, "the ID of another journal entry")
        else:
            self.folder(run.upper()).mkdir()
            self.retire(handle)

    def test_folder_claimed_by_another_entry_during_confirmation(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.take_out(good, "x/b.mp4")
        self.write(bad, {"archive": f"{quarantine.VAULT}/{good}"})
        self.journal("UPDATE operations SET id=NULL WHERE id=?", bad)
        self.journal(
            "UPDATE operations SET id=?,volume=? WHERE id=?", bad, '["Else","/x",1,"2"]', good
        )
        (number,) = self.journal("SELECT rowid FROM operations WHERE id IS NULL")[0]
        files = snapshot(self.root)

        def note(value, limit, real=library.text):
            # The claim comes from another volume, so the local entry and its files do not change.
            self.journal("UPDATE operations SET id=? WHERE id=?", good, bad)
            return real(value, limit)

        with patch.object(library, "text", note):
            self.assertIn("changed. Preview again", self.retire(f"entry-{number}", code=2))
        self.assertNotIn("CREATE TABLE retired", self.tables())
        self.assertEqual(snapshot(self.root), files)

    def test_file_at_the_old_path_with_an_unknown_size(self):
        bad, _ = self.damaged(json.dumps({"path": "x/a.mp4"}))
        self.take_out(bad)
        text = self.retire(bad, "--preview")
        self.assertIn("At its old path now: a file, but its earlier size is unknown\n", text)

    def test_start_of_a_review_is_no_label(self):
        """A file with nothing else has lost all labels, and must not look like a complete one."""
        self.end()
        self.scan()
        labels = self.home / "review.sqlite"
        with closing(sqlite3.connect(labels)) as db, db:
            self.assertTrue(db.execute("SELECT * FROM review_starts").fetchall())
            for table in ("library", "marks"):
                db.execute(f"DELETE FROM {table}")
        self.assertIn("review.sqlite has no labels", self.refused_plan())

    def test_equal_entries_without_an_id_are_two_entries(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        self.reject("a.mp4", "b.mp4", "c.mp4")
        # The third entry stays healthy and shows the drive.
        runs = self.quarantine()
        bad, good = runs["x/a.mp4"], runs["x/b.mp4"]
        for run in (bad, good):
            self.write(run, "{")
            self.take_out(run, f"x/{run}.mp4")
            self.journal("UPDATE operations SET id=NULL WHERE id=?", run)
        numbers = [n for (n,) in self.journal("SELECT rowid FROM operations WHERE id IS NULL")]
        self.retire(f"entry-{numbers[0]}")
        records = quarantine.Journal(self.recovery()).records()
        states = {r["number"]: r["state"] for r in records if r.get("damaged")}
        self.assertEqual(states, {numbers[0]: "retired", numbers[1]: None})

    def test_every_field_of_the_entry_must_still_match(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.retire(bad)
        self.assertEqual(self.records()[bad]["state"], "retired")
        # Another entry with the same text was never retired.
        text = self.journal("SELECT data FROM operations WHERE id=?", bad)[0][0]
        self.write(good, text)
        self.assertNotEqual(self.records()[good]["state"], "retired")
        self.refused()
        self.journal("UPDATE operations SET id='x' WHERE id=?", bad)
        self.assertNotIn("retired", {r["state"] for r in self.records().values()})

    def test_drive_that_changes_during_the_question(self):
        bad, _ = self.damaged()
        self.take_out(bad)

        def note(value, limit, real=library.text):
            away = self.root.with_name("away")
            if not away.exists():
                shutil.copytree(self.root.rename(away), self.root)
            return real(value, limit)

        with patch.object(library, "text", note):
            self.assertIn("Drive offline or replaced", self.retire(bad, code=2))
        self.assertNotIn("CREATE TABLE retired", self.tables())

    def test_empty_id_selects_no_entry(self):
        bad, _ = self.damaged()
        self.journal("UPDATE operations SET id='' WHERE id=?", bad)
        for handle in ("", " "):
            self.untouched(handle, "Unknown operation for this volume", code=2)

    def test_last_copy_still_needs_its_own_consent(self):
        """The clip of the entry is gone. The copy that it named is now the only one."""
        self.clips("a.mp4")
        self.reject("a.mp4")
        (bad,) = self.quarantine().values()
        self.write(bad, "{")
        self.take_out(bad, "../away.mp4")
        self.retire(bad)
        self.scan()
        (item,) = self.report("find")["items"]
        self.assertEqual(item["path"], "a.mp4")
        self.terminal("decide", item["id"], "--reject", code=2)
        self.terminal("decide", item["id"], "--reject", "--reason", "r", "--acknowledge-unique")
        self.assertTrue(self.plan()["recordings"][0]["last_copy"])

    def test_browser_cleanup_needs_the_scan_too(self):
        bad, good = self.damaged()
        self.take_out(bad)
        self.retire(bad)
        session = self.recovery()
        for path in ("a.mp4", "x/c.mp4"):
            with self.assertRaisesRegex(Stale, "retired after the last scan"):
                Survivors(session, []).check_target(path, "[]")
        page = {r["id"]: r for r in Cleanup(session, restore_only=True).preview()["history"]}
        self.assertIn("ticket", page[good])
        self.assertNotIn("ticket", page[bad])
        proof = Purge(session).preview({"ids": [good], "goal_bytes": 0})
        self.assertIn("retired after the last scan", proof["blocked"][0]["error"])

    def test_other_volume_is_free_again(self):
        bad, _ = self.damaged()
        other = self.home.parent / "second"
        (other / "x").mkdir(parents=True)
        for name in ("z.mp4", "x/z.mp4"):
            (other / name).write_bytes(b"another recording")
        self.terminal("scan", other, "-r", "--volume", "Other")
        items = self.report("find", "--volume", "Other")["items"]
        self.terminal("decide", next(i["id"] for i in items if "/" in i["path"]), "--reject")
        words = ("plan", "--volume", "Other", "--out", self.home / "other.json")
        self.assertIn("damaged recovery journal entry", self.terminal(*words, code=2))
        self.take_out(bad)
        self.retire(bad)
        self.terminal(*words)


class ProtectedClips(unittest.TestCase):
    """The entry of a clip that was protected under another path."""

    vars().update(
        {
            name: value
            for name, value in vars(test_purge_other_path.OtherPathTests).items()
            if not name.startswith(("test", "__"))
        }
    )

    def test_protected_clip_does_not_look_free(self):
        for name in ("b.mp4", "other.mp4"):
            with self.subTest(name):
                uid = self.protect_in_quarantine("protected", name)
                with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
                    db.execute("UPDATE operations SET data='{'")
                os.rename(self.stored(uid), self.clip)
                session = Session.recovery(self.db, self.home, "T")
                journal = quarantine.Journal(session)
                record, exact, item = retire.inspect(session, journal, uid)
                self.assertEqual(item["blocked"], [])
                self.assertIn(f"a hold on 'w/{name}'", item["protections"])
                retire.save(session, journal, record, exact, NOTE)
                self.scan()
                self.set_duration()
                if name == "b.mp4":
                    self.rejected(code=2)
                else:
                    self.assertIn("is the same file as 'w/other.mp4'", self.purge(self.rejected()))
                self.assertTrue(CleanupGuards(session))

    def test_segment_decisions_from_before_do_not_count(self):
        self.start()
        self.link.unlink()
        self.scan()
        self.set_duration()
        self.mark("delete", "v/b.mp4", "v/a.mp4")
        ended = [{"token": "t", "last": 0}]
        plan = "plan", "--volume", "T", "--out", self.plan
        with patch.object(retire, "retirements", return_value=ended):
            retire.start_review(self.home, "T")
            (error,) = self.invoke(*plan, code=2)["errors"]
            self.assertEqual((error["cause"], error["blocked"][0]["path"]), ("retired", "v/b.mp4"))
            self.assertIn("web --volume T --workspace", error["blocked"][0]["command"])
            # The same marks, set again after that, count. A repeated scan starts nothing new.
            self.mark("delete", "v/b.mp4", "v/a.mp4")
            retire.start_review(self.home, "T")
            self.invoke(*plan)
            self.plan.unlink()
            # They are from before the scan of a second retirement.
            ended.append({"token": "u", "last": 0})
            retire.start_review(self.home, "T")
            self.assertEqual(self.invoke(*plan, code=2)["errors"][0]["cause"], "retired")
            self.mark("delete", "v/b.mp4", "v/a.mp4")
            self.invoke(*plan)


if __name__ == "__main__":
    unittest.main()
