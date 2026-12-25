"""The work of a person stays readable after a power loss, and a restore does not depend on it."""

import errno
import json
import re
import shutil
import sqlite3
import struct
import tempfile
import time
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, flush, library, plans, quarantine, suggestions
from pyvidsort.cli import parser, run
from pyvidsort.purge import Purge
from pyvidsort.review import Decisions, Session
from pyvidsort.versions import used
from tests import test_plan_refusals as refusals
from tests.test_inventory import snapshot
from tests.test_web import ReviewFixture

LABELS = "review.sqlite"
LOST = OSError(errno.EIO, "Input/output error")
UNREADABLE = "malformed|not a database"


@contextmanager
def recorded(home, answer=True):
    """List the statements for each database of a work directory, and each time it is stored.

    An event is the name of the database, the number of its connection, if this can write, and the
    statement. Storing the work directory gives the event "stored".
    """

    def connect(name, *args, **options):
        db = real(name, *args, **options)
        path, _, query = str(name).partition("?")
        if Path(re.sub("^file:/*", "/", path)).parent == home:
            opened.append(name)
            place = path.rpartition("/")[2], len(opened), query != "mode=ro"
            db.set_trace_callback(lambda sql: events.append((*place, sql.strip())))
        return db

    def folder(path):
        if path == home:
            events.append("stored")
            if isinstance(answer, OSError):
                raise answer
            return answer
        return store(path)

    real, store, events, opened = sqlite3.connect, flush.store_folder, [], []
    with (
        patch.object(sqlite3, "connect", connect),
        patch.object(flush, "store_folder", folder),
    ):
        yield events


def interrupt(path):
    """Leave a database as a power loss during a commit would leave it.

    Its first page is only partly written, and the rollback journal has the old one. The journal is
    made here in the file format of SQLite, because not every SQLite writes one before a commit.
    """
    data = path.read_bytes()
    size = int.from_bytes(data[16:18], "big")
    old, nonce = data[:size], 7
    # The number of saved pages, the start of each checksum, the pages of the database, and the
    # sizes of a sector and a page
    numbers = struct.pack(">5I", 1, nonce, len(data) // size, 512, size)
    header = (bytes.fromhex("d9d505f920a163d7") + numbers).ljust(512, b"\0")
    check = struct.pack(">I", nonce + sum(old[size - 200 : 0 : -200]))
    left = path.with_name(path.name + "-journal")
    left.write_bytes(header + struct.pack(">I", 1) + old + check)
    lost_page(path)
    return left


def lost_page(path):
    """Keep the size, but lose the first page. Writes in another order can leave this."""
    data = path.read_bytes()
    path.write_bytes(data[:100] + bytes(4096 - 100) + data[4096:])


def no_database(path):
    path.write_bytes(b"not a database " * 1000)


DAMAGE = lost_page, no_database


class Work(refusals.Commands):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "work"
        self.root = self.home.parent / "media"
        self.labels = self.home / LABELS
        (self.root / "x").mkdir(parents=True)
        for number, name in enumerate(("a.mp4", "b.mp4", "c.mp4")):
            for path in (self.root / name, self.root / "x" / name):
                path.write_bytes(f"recording {number}".encode())
        self.scan()
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("""UPDATE clips SET metadata='{"duration":"7","streams":[]}'""")

    def uid(self, path):
        return self.report("find", "--path", path, "--include-offline")["items"][0]["id"]

    def recovery(self, **options):
        with closing(catalog.connect(self.home)) as db:
            return Session.recovery(db, self.home, "Test", **options)

    def identify(self):
        """Make the file with its ID, which is a change of its own."""
        with library.connect(self.home):
            pass

    def rows(self, sql, name=LABELS):
        with closing(sqlite3.connect(self.home / name)) as db:
            return db.execute(sql).fetchall()


class StoredTests(Work, unittest.TestCase):
    def check(self, events, name=LABELS):
        """Each write of a person must be in a transaction, and the next event must store it."""
        inside, commits = set(), 0
        for position, event in enumerate(events):
            if event == "stored" or event[0] != name:
                continue
            _, number, _, sql = event
            word = sql.partition(" ")[0].upper()
            if word == "BEGIN":
                inside.add(number)
            elif word in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
                self.assertIn(number, inside, sql)
            elif word == "COMMIT":
                inside.remove(number)
                self.assertEqual(events[position + 1 : position + 2], ["stored"])
                commits += 1
        self.assertFalse(inside)
        return commits

    def saves(self, *args, commits=1):
        before = self.rows("SELECT count(*) FROM changes")
        with recorded(self.home) as events:
            result = self.report(*args)
        self.assertEqual(self.check(events), commits, args)
        self.assertNotEqual(before, self.rows("SELECT count(*) FROM changes"), args)
        return result

    def test_labels_are_stored_before_success(self):
        a, b = self.uid("a.mp4"), self.uid("b.mp4")
        self.saves("tag", "add", a, "--tag", "harbor", "--favorite")
        self.saves("tag", "add", a, "--in", "1", "--out", "2")
        self.saves("tag", "release", a, "--apply")
        self.saves("tag", "merge", a, "--rename", "harbor", "port")
        self.saves("decide", a, "--protect")
        batch = self.saves("tag", "add", a, b, "--rating", "4", "--apply")["batch"]
        self.saves("tag", "undo", batch, "--apply")
        self.assertEqual(self.rows("SELECT count(*) FROM library"), [(2,)])

    def test_import_is_stored_before_success(self):
        self.saves("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        file = self.home.parent / "tags.json"
        self.terminal("tags", "export", "--volume", "Test", "--output", file)
        with recorded(self.home) as events:
            self.terminal("tag", "merge", self.uid("a.mp4"), "--rename", "harbor", "port")
            self.terminal(
                "tags", "import", file, "--volume", "Test", "--merge", "prefer-incoming", "--apply"
            )
        self.assertEqual(self.check(events), 2)
        ((data,),) = self.rows("SELECT data FROM library")
        self.assertEqual(json.loads(data)["keywords"], ["port", "harbor"])

    def test_saved_search_is_stored_before_success(self):
        self.identify()
        commands = (
            ("find", "--tag", "harbor", "--save-as", "Harbor"),
            ("collection", "rename", "Harbor", "Port", "--apply"),
            ("collection", "delete", "Port", "--apply"),
        )
        for command in commands:
            with self.subTest(command), recorded(self.home) as events:
                self.report(*command)
                self.assertEqual(self.check(events), 1)
        self.assertEqual(self.rows("SELECT * FROM collections"), [])

    def test_labels_that_a_scan_moves_are_stored(self):
        self.saves("decide", self.uid("a.mp4"), "--keep")
        (self.root / "a.mp4").chmod(0o600)
        with recorded(self.home) as events:
            report = self.report("scan", self.root, "-r", "--volume", "Test")
        self.assertEqual(report["labels"]["moved"], 1)
        self.assertGreaterEqual(self.check(events), 1)

    def test_browser_mark_is_stored_before_success(self):
        self.identify()
        for choice in ("keep", None):
            with self.subTest(choice), recorded(self.home) as events:
                store = Decisions(self.home)
                revision = store.read(["segment"])["segment"]["revision"]
                store.save("segment", revision, choice, None, {"root": {"name": "Test"}})
                self.assertEqual(self.check(events), 1)
        self.assertEqual(
            self.rows("SELECT choice FROM marks ORDER BY revision"), [("keep",), (None,)]
        )

    def test_every_writer_keeps_the_order_of_its_writes(self):
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        job = self.home.parent / "job.json"
        entry = {"name": "Test", "path": str(self.root)}
        job.write_text(json.dumps({"schema": 1, "roots": [entry], "stages": ["scan", "exact"]}))
        dest = self.home.parent / "keep"
        dest.mkdir()
        with recorded(self.home) as events:
            self.report("decide", self.uid("b.mp4"), "--keep")
            self.report("tag", "add", self.uid("b.mp4"), "--favorite")
            self.report("archive", "--collection", "favorites", "--dest", dest, "--apply")
            self.quarantine()
            self.terminal("batch", "run", job)
            self.scan()
            Decisions(self.home).read(["segment"])
        first = {}
        for event in events:
            if event != "stored" and event[2]:
                first.setdefault(event[:2], event[3])
        names = {name for name, _ in first}
        wanted = {"catalog", "review", "plans", "batches", "archive"}
        self.assertLessEqual({name + ".sqlite" for name in wanted}, names)
        for (name, _), sql in first.items():
            # The recovery journal has its own test in test_flush.
            if name != "cleanup.sqlite":
                self.assertEqual(sql, "PRAGMA fullfsync=ON", name)

    def test_connection_settings(self):
        for stored in (False, True):
            with self.subTest(stored), closing(flush.connect(self.labels, stored=stored)) as db:
                values = [
                    db.execute(f"PRAGMA {name}").fetchone()[0]
                    for name in ("synchronous", "fullfsync", "journal_mode")
                ]
                # 2 is FULL. fullfsync covers every sync of SQLite.
                self.assertEqual(values, [2, 1, "delete"])

    def test_only_a_change_is_stored(self):
        path = self.home / "test.sqlite"
        with recorded(self.home) as events, closing(flush.connect(path, stored=True)) as db:
            db.execute("CREATE TABLE t(n)")
            with db:
                db.execute("SELECT * FROM t").fetchall()
            db.commit()
            self.assertNotIn("stored", events)
            with self.assertRaises(ZeroDivisionError), db:
                db.execute("INSERT INTO t VALUES(1)")
                raise ZeroDivisionError
            self.assertNotIn("stored", events)
            self.assertEqual(db.execute("SELECT * FROM t").fetchall(), [])
            db.execute("INSERT INTO t VALUES(2)")
            db.commit()
            self.assertEqual(events.count("stored"), 1)
            with db:
                db.execute("INSERT INTO t VALUES(3)")
            self.assertEqual(events.count("stored"), 2)
            self.assertEqual(self.check(events, path.name), 2)

    def test_failed_commit_ends_the_transaction(self):
        path = self.home / "test.sqlite"
        with closing(flush.connect(path, stored=True)) as db:
            db.executescript(
                "PRAGMA foreign_keys=ON; CREATE TABLE p(n PRIMARY KEY);"
                "CREATE TABLE t(n REFERENCES p DEFERRABLE INITIALLY DEFERRED);"
            )
            with self.assertRaises(sqlite3.IntegrityError), db:
                db.execute("INSERT INTO t VALUES(1)")
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute("SELECT * FROM t").fetchall(), [])

    def test_unconfirmed_change_is_no_success(self):
        uid = self.uid("a.mp4")
        with recorded(self.home, LOST):
            text = self.terminal("tag", "add", uid, "--tag", "harbor", code=2)
        self.assertEqual(text, f"Error: {flush.UNSTORED}\n")
        # SQLite has saved it. A second attempt finds nothing to change.
        self.assertFalse(self.report("tag", "add", uid, "--tag", "harbor")["applied"])

    def test_a_scan_says_that_unconfirmed_labels_moved(self):
        """Nobody must put back an older file, because the labels are saved."""
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor", "--favorite")
        (self.root / "a.mp4").chmod(0o600)
        with recorded(self.home, LOST):
            report = self.report("scan", self.root, "-r", "--volume", "Test", code=1)
        self.assertEqual((report["complete"], report["labels"]["moved"]), (True, 1))
        self.assertEqual([e["error"] for e in report["errors"]], [flush.UNSTORED])
        self.assertEqual(report["warnings"], [])
        (item,) = self.report("find", "--tag", "harbor")["items"]
        self.assertEqual(item["path"], "a.mp4")

    def test_a_scan_reports_evidence_that_is_unconfirmed(self):
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        with closing(sqlite3.connect(self.labels)) as db, db:
            db.execute("UPDATE versions SET stamp=NULL")
        real, answers = flush.store_folder, [LOST]

        def first(path):
            if path == self.home and answers:
                raise answers.pop()
            return real(path)

        with patch.object(flush, "store_folder", first):
            report = self.report("scan", self.root, "-r", "--volume", "Test", code=1)
        self.assertEqual([e["error"] for e in report["errors"]], [flush.UNSTORED])
        self.assertTrue(report["complete"])

    def test_suggestions_report_an_unconfirmed_change(self):
        self.terminal("decide", self.uid("b.mp4"), "--keep")
        command = "suggest-tags", "--model", "gemma4:test", "--volume", "Test", "--apply"
        with patch.object(suggestions, "single_infer", side_effect=flush.Unstored(flush.UNSTORED)):
            report = self.report(*command, code=1)
        self.assertEqual(report["errors"], [{"error": flush.UNSTORED}])

    def test_a_commit_as_a_statement_is_stored(self):
        path = self.home / "test.sqlite"
        with recorded(self.home) as events, closing(flush.connect(path, stored=True)) as db:
            db.execute("CREATE TABLE t(n)")
            ways = (
                lambda: (db.execute("INSERT INTO t VALUES(1)"), db.execute("COMMIT")),
                lambda: (
                    db.execute("BEGIN"),
                    db.execute("INSERT INTO t VALUES(1)"),
                    db.execute("END"),
                ),
                lambda: db.executescript("BEGIN; INSERT INTO t VALUES(1); COMMIT;"),
                lambda: db.executescript("INSERT INTO t VALUES(1);"),
                lambda: (db.execute("INSERT INTO t VALUES(1)"), db.executescript("SELECT 1;")),
            )
            for number, way in enumerate(ways, 1):
                with self.subTest(number):
                    way()
                    self.assertFalse(db.in_transaction)
                    self.assertEqual(events.count("stored"), number)
            db.executescript("CREATE TABLE IF NOT EXISTS t(n);")
            self.assertEqual(events.count("stored"), len(ways))

    def test_the_folder_of_a_linked_database_is_stored(self):
        """SQLite has the rollback journal there."""
        other = self.home.parent / "other"
        other.mkdir()
        self.terminal("decide", self.uid("a.mp4"), "--keep")
        self.labels.rename(other / LABELS)
        self.labels.symlink_to(other / LABELS)
        with patch.object(flush, "store_folder") as store:
            self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        store.assert_called_once_with(other)

    def test_drive_without_this_request_still_saves(self):
        self.identify()
        with recorded(self.home, False) as events:
            self.report("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        self.assertEqual(self.check(events), 1)


class InterruptedWriteTests(Work, unittest.TestCase):
    """A power loss during a write leaves a rollback journal that only a writer can use."""

    def test_every_command_reads_the_labels_again(self):
        uid = self.uid("x/a.mp4")
        self.terminal("tag", "add", uid, "--tag", "harbor", "--favorite")
        before = self.rows("SELECT * FROM library")
        commands = (
            ("duplicates", "--volume", "Test"),
            ("find", "--tag", "harbor"),
            ("history", "--volume", "Test"),
            ("scan", self.root, "-r", "--volume", "Test"),
        )
        for command in commands:
            with self.subTest(command):
                left = interrupt(self.labels)
                # Progress follows the report.
                report = json.loads(self.terminal(*command, "--json").splitlines()[0])
                self.assertFalse(left.exists())
                self.assertEqual(self.rows("SELECT * FROM library"), before)
                if command[0] == "duplicates":
                    self.assertIn("x/a.mp4", report["excluded"])

    def test_the_undo_of_a_write_keeps_its_order(self):
        """It writes to the database too, so a second power loss could damage it."""
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        self.terminal("decide", self.uid("x/a.mp4"), "--reject")
        self.quarantine()
        for name in (LABELS, "cleanup.sqlite"):
            left = interrupt(self.home / name)
            with self.subTest(name), recorded(self.home) as events:
                self.report("restore", "--volume", "Test", "--history")
                self.assertFalse(left.exists())
                (first, *_) = [event for event in events if event[0] == name]
                self.assertEqual((first[2], first[3]), (True, "PRAGMA fullfsync=ON"))

    def test_a_linked_database_and_a_name_with_special_characters(self):
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        before = self.rows("SELECT * FROM library")
        folder = self.home.parent / "50%20 of #1?mode=ro"
        folder.mkdir()
        real = folder / LABELS
        self.labels.rename(real)
        self.labels.symlink_to(real)
        for path in (real, self.labels):
            for undo in (flush.settle, lambda path: quarantine.read_journal(path).close()):
                with self.subTest(path=path, undo=undo):
                    left = interrupt(real)
                    undo(path)
                    self.assertFalse(left.exists())
                    self.assertEqual(self.rows("SELECT * FROM library"), before)

    def test_the_recovery_journal_keeps_the_order_too(self):
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        interrupt(self.labels)
        journal = quarantine.Journal(self.recovery(marks=False))
        for use in (lambda: quarantine.read_journal(self.labels), journal.connect):
            with self.subTest(use), recorded(self.home) as events:
                use().close()
                self.assertEqual(events[0][3], "PRAGMA fullfsync=ON")

    def test_only_an_interrupted_write_opens_the_file(self):
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        with recorded(self.home) as events:
            flush.settle(self.labels)
        self.assertEqual(events, [])

    def test_a_running_write_is_not_waited_for(self):
        self.terminal("tag", "add", self.uid("a.mp4"), "--tag", "harbor")
        with closing(sqlite3.connect(self.labels, isolation_level=None)) as db:
            db.execute("BEGIN EXCLUSIVE")
            self.labels.with_name(LABELS + "-journal").touch()
            started = time.monotonic()
            flush.settle(self.labels)
            self.assertLess(time.monotonic() - started, 3)

    def test_nothing_is_created_or_removed_for_a_missing_database(self):
        journal = self.home / "test.sqlite-journal"
        journal.write_bytes(b"left by a database that someone moved away")
        flush.settle(self.home / "test.sqlite")
        self.assertTrue(journal.exists())
        self.assertFalse((self.home / "test.sqlite").exists())
        # An empty label file has no holds, so a reader must never make one.
        self.labels.unlink(missing_ok=True)
        with patch.object(Path, "exists", return_value=True):
            for read in (
                lambda: library.labeled(self.home, {"name": "Test"}, [("a", None)]),
                lambda: used(self.home),
            ):
                with self.assertRaisesRegex(sqlite3.OperationalError, "unable to open"):
                    read()
        self.assertFalse(self.labels.exists())


class UnreadableLabelsTests(Work, unittest.TestCase):
    """A restore works without the labels. Everything that must know the holds refuses."""

    def setUp(self):
        super().setUp()
        self.terminal("tag", "add", self.uid("b.mp4"), "--favorite")
        self.terminal("tag", "add", self.uid("x/b.mp4"), "--favorite")
        for name in ("x/a.mp4", "x/c.mp4"):
            self.terminal("decide", self.uid(name), "--reject")
        self.runs = self.quarantine()
        self.good = self.labels.read_bytes()

    @contextmanager
    def broken(self, damage):
        """The file must stay as it is, because a person can try to repair it."""
        self.labels.write_bytes(self.good)
        damage(self.labels)
        content = self.labels.read_bytes()
        with self.assertRaisesRegex(sqlite3.DatabaseError, UNREADABLE):
            self.rows("SELECT * FROM library")
        yield
        self.assertEqual(self.labels.read_bytes(), content)

    def test_restore(self):
        for damage, name in zip(DAMAGE, ("x/a.mp4", "x/c.mp4")):
            with self.subTest(damage=damage.__name__), self.broken(damage):
                entries = self.report("restore", "--volume", "Test")["entries"]
                self.assertIn(name, [entry["path"] for entry in entries])
                self.report("restore", "--volume", "Test", "--history")
                self.report("restore", self.runs[name], "--volume", "Test", "--preview")
                self.assertFalse((self.root / name).exists())
                self.terminal("restore", self.runs[name], "--volume", "Test", "--apply")
                self.assertEqual(
                    (self.root / name).read_bytes(), (self.root / name[2:]).read_bytes()
                )
        self.assertEqual(self.report("restore", "--volume", "Test")["entries"], [])

    def test_restore_at_another_path(self):
        new = self.root.with_name("again")
        self.root.rename(new)
        at = "restore", self.runs["x/a.mp4"], "--volume", "Test", "--at-root", new
        for damage in DAMAGE:
            with self.subTest(damage=damage.__name__), self.broken(damage):
                self.report(*at, "--preview")
        self.terminal(*at, "--apply")
        self.assertEqual((new / "x/a.mp4").read_bytes(), b"recording 0")

    def restore_in_the_browser(self, name):
        words = "web", "--volume", "Test", "--restore-only", "--work-dir", str(self.home)
        self.session = run(parser().parse_args(words))
        self.launch(restore_only=True)
        self.assertEqual(self.request("/api/queue", self.auth)[0], 200)
        code, _, data = self.request("/api/cleanup", self.auth)
        self.assertEqual(code, 200)
        tickets = {e["id"]: e.get("ticket") for e in json.loads(data)["history"]}
        body = {"ticket": tickets[self.runs[name]], "confirm": "RESTORE"}
        self.assertEqual(self.post("/api/cleanup", body)[0], 200)
        self.assertTrue((self.root / name).exists())

    def test_restore_in_the_browser(self):
        for damage, name in zip(DAMAGE, ("x/a.mp4", "x/c.mp4")):
            with self.subTest(damage=damage.__name__), self.broken(damage):
                self.restore_in_the_browser(name)

    def test_restore_without_access_to_the_labels(self):
        """A folder in its place cannot be opened, also not by an administrator."""
        self.labels.unlink()
        self.labels.mkdir()
        left = self.labels.with_name(LABELS + "-journal")
        left.write_bytes(b"left by an interrupted write")
        command = "restore", self.runs["x/a.mp4"], "--volume", "Test", "--apply"
        self.terminal(*command)
        self.restore_in_the_browser("x/c.mp4")
        self.assertEqual((self.root / "x/a.mp4").read_bytes(), b"recording 0")
        self.assertTrue(left.exists())
        self.assertRegex(self.terminal("find", code=2), "unable to open")

    def test_restore_with_a_journal_beside_damaged_labels(self):
        no_database(self.labels)
        self.labels.with_name(LABELS + "-journal").write_bytes(b"left by an interrupted write")
        self.assertEqual(len(self.report("restore", "--volume", "Test")["entries"]), 2)
        self.assertRegex(self.terminal("find", code=2), UNREADABLE)

    def test_nothing_else_treats_a_held_clip_as_free(self):
        # A command that is not refused must not wait here for a browser.
        started = AssertionError("The web page started.")
        patcher = patch("pyvidsort.web.serve", side_effect=started)
        patcher.start()
        self.addCleanup(patcher.stop)
        before = snapshot(self.root)
        entry = self.runs["x/a.mp4"]
        refused = (
            ("purge", entry, "--volume", "Test", "--apply"),
            ("plan", "--volume", "Test", "--out", self.home / "no.json"),
            ("duplicates", "--volume", "Test"),
            ("web", "--volume", "Test", "--allow-purge"),
            ("web", "--volume", "Test", "--library"),
            ("web", "--volume", "Test", "--workspace"),
            ("find",),
        )
        for damage in DAMAGE:
            with self.subTest(damage=damage.__name__), self.broken(damage):
                for command in refused:
                    with self.subTest(command=command):
                        self.assertRegex(self.terminal(*command, code=2), UNREADABLE)
                with self.assertRaises(sqlite3.DatabaseError):
                    self.recovery()
                with self.assertRaises(sqlite3.DatabaseError):
                    library.check_hold(self.home, "Test", "b.mp4")
                # A session for a restore must not open a way around this.
                session = self.recovery(marks=False)
                with self.assertRaises(sqlite3.DatabaseError):
                    session.store.read(["segment"])
                shown = Purge(session).preview({"ids": [entry], "goal_bytes": 0})
                self.assertEqual((shown["items"], len(shown["blocked"])), ([], 1))
                self.assertNotIn("ticket", shown)
                with (
                    closing(catalog.connect(self.home)) as index,
                    self.assertRaises(sqlite3.DatabaseError),
                ):
                    plans.freeze(index, self.home, "Test", 0)
        self.assertEqual(snapshot(self.root), before)
        records = quarantine.Journal(self.recovery(marks=False)).records()
        self.assertEqual([record["state"] for record in records], ["applied"] * 2)

    def test_labels_come_back_with_the_backup(self):
        backup = self.home.parent / "backup.sqlite"
        shutil.copy2(self.labels, backup)
        lost_page(self.labels)
        self.terminal("restore", self.runs["x/a.mp4"], "--volume", "Test", "--apply")
        text = self.terminal("scan", self.root, "-r", "--volume", "Test", code=1)
        self.assertIn("Could not read the labels", text)
        shutil.copy2(backup, self.labels)
        self.scan()
        self.assertEqual(library.held_paths(self.home, "Test"), {"b.mp4", "x/b.mp4"})

    def test_the_message_names_the_damaged_file(self):
        """A person moves this file away, so it must be the right one."""
        scan = "scan", self.root, "-r", "--volume", "Test"
        for name, command in (
            ("catalog.sqlite", scan),
            ("cleanup.sqlite", scan),
            (LABELS, ("find",)),
        ):
            for damage in DAMAGE:
                path = self.home / name
                good = path.read_bytes()
                damage(path)
                with self.subTest(name=name, damage=damage.__name__):
                    text = self.terminal(*command, code=2)
                    self.assertRegex(text, UNREADABLE)
                    self.assertTrue(
                        text.endswith(f" Damaged in the work directory: {name}\n"), text
                    )
                    self.assertEqual(re.findall(r"\w+\.sqlite", text), [name])
                    # Python can add a warning about an open connection.
                    lines = self.terminal(*command, "--json", code=2).splitlines()
                    report = json.loads(lines[0])
                    self.assertIn(name, report["errors"][0]["error"])
                path.write_bytes(good)
        self.assertEqual(
            flush.explain(ValueError("file is not a database"), self.home), "file is not a database"
        )

    def test_a_scan_makes_a_damaged_catalog_again(self):
        """The troubleshooting guide says so. Labels and the recovery journal are other files."""
        path = self.home / "catalog.sqlite"
        lost_page(path)
        for command in (
            ("scan", self.root, "-r", "--volume", "Test"),
            ("restore", "--volume=Test"),
        ):
            self.assertRegex(self.terminal(*command, code=2), UNREADABLE)
        path.rename(self.home / "damaged-catalog")
        self.scan()
        self.assertEqual(library.held_paths(self.home, "Test"), {"b.mp4", "x/b.mp4"})
        self.terminal("restore", self.runs["x/a.mp4"], "--volume", "Test", "--apply")
        self.assertEqual((self.root / "x/a.mp4").read_bytes(), b"recording 0")


class BrowserTests(ReviewFixture):
    post = refusals.Commands.post

    def test_unconfirmed_mark_is_no_success(self):
        self.launch()
        with recorded(self.home, LOST):
            code, data = self.post("/api/mark", self.body)
        self.assertEqual((code, data["error"]), (503, flush.UNSTORED))
        with recorded(self.home) as events:
            code, _ = self.post("/api/mark", {**self.body, "revision": 1})
        # The mark, and after it the record that this work directory has labels.
        self.assertEqual((code, events.count("stored")), (200, 2))

    def test_the_workspace_shows_an_unconfirmed_scan(self):
        with library.connect(self.home) as db:
            item = library.records(self.db, db, {"path": self.target.name})[0]
            library.save(
                self.db, self.home, db, [(item, library.edit(item, {"rating": 4}))], "test"
            )
        words = "web", "--volume", "Test", "--workspace", "--scan-folder", str(self.root)
        self.session = run(parser().parse_args([*words, "--work-dir", str(self.home)]))
        self.launch()
        self.target.chmod(0o600)
        with recorded(self.home, LOST):
            self.session.work(self.server, {"action": "scan", "profile": "inventory"})
        self.assertEqual(self.session.error, flush.UNSTORED)
        with patch("pyvidsort.cli.run", side_effect=flush.Unstored(flush.UNSTORED)):
            self.session.work(self.server, {"action": "rank"})
        self.assertEqual(self.session.error, flush.UNSTORED)

    def test_context_of_an_older_mark_is_stored(self):
        self.session.mark(self.body)
        path = self.home / LABELS
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM mark_context")
        # Only the first session has something to save.
        for stored in (1, 0):
            with self.subTest(stored), recorded(self.home) as events:
                Session(self.db, self.home, self.result)
                self.assertEqual(events.count("stored"), stored)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(len(db.execute("SELECT * FROM mark_context").fetchall()), 1)


if __name__ == "__main__":
    unittest.main()
