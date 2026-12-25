"""One damaged entry in the cleanup journal must not block the way back for other clips."""

import copy
import json
import os
import sqlite3
import unittest
from contextlib import closing, contextmanager
from itertools import product
from pathlib import Path, PurePath
from unittest.mock import patch

from pyvidsort import catalog, plans, purge, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.purge import Purge
from pyvidsort.review import Session, Stale
from tests import test_plan_refusals as refusals
from tests.test_inventory import snapshot
from tests.test_purge import confirmation

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

MISSING = object()
# Nothing reads these fields from the journal.
UNREAD = {"whole.choice", "whole.reason", "companion.size"}
UNREAD |= {f"survivor.{k}" for k in ("sha256", "bytes", "allocated_bytes")}
UNREAD_PURGE = {f"purge.{k}" for k in ("kind", "before_bytes", "logical_bytes")}
# Without this state, a purge compares holds with the fields that a move keeps.
UNREAD_PURGE |= {"purge.stamp"}
# Only a purge reads the states of the file. It refuses damage there, but a restore works.
STATES = {"stamp", "stored_stamp"}
UNREAD |= STATES
# A null is normal here.
EMPTY = {"batch", "whole"}
ODD = (None, [], {}, "", 0, -1, False, True, 1.5, "odd", ["odd"], {"odd": 1})
# A valid value of each field that only some entries have.
STRAY = {
    "edited": [1, 2, 3, 4, "0" * 64],
    "purge": {
        "prior": "applied",
        "staged": ".purge-" + "0" * 32,
        "survivor": "a.mp4",
        "delta_bytes": 0,
    },
    "master_id": "0" * 32,
    "master_path": "x/a.mp4",
    "preview_id": "0" * 32,
}


# Python 3.14 finds no extension in "..mp4". The first rule is that of all older versions.
SPLITS = quarantine.split_name, os.path.splitext


@contextmanager
def python_names(split):
    """Let pathlib split names as another Python version does."""
    stem, suffix = (property(lambda path, i=i: split(path.name)[i]) for i in range(2))
    with patch.object(PurePath, "stem", stem), patch.object(PurePath, "suffix", suffix):
        yield


def fields(value, path=()):
    """Every key and list position inside an entry, at any depth."""
    if isinstance(value, dict):
        rows = value.items()
    elif isinstance(value, list):
        rows = enumerate(value)
    else:
        return
    for key, inner in rows:
        yield (*path, key)
        yield from fields(inner, (*path, key))


def changed(entry, path, value):
    entry = copy.deepcopy(entry)
    parent = entry
    for key in path[:-1]:
        parent = parent[key]
    if value is MISSING:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return entry


class Damage(refusals.Commands):
    def journal(self, statement, *values):
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            return db.execute(statement, values).fetchall()

    def saved(self, run_id):
        return json.loads(self.journal("SELECT data FROM operations WHERE id=?", run_id)[0][0])

    def write(self, run_id, entry):
        data = json.dumps(entry) if isinstance(entry, dict) else entry
        self.journal("UPDATE operations SET data=? WHERE id=?", data, run_id)

    def recovery(self):
        with closing(catalog.connect(self.home)) as db:
            return Session.recovery(db, self.home, "Test")

    def records(self):
        return {r["id"]: r for r in quarantine.Journal(self.recovery()).records()}

    def check_surfaces(self, bad, good):
        """Every reader of the journal must survive the entry. Healthy clips stay recoverable."""
        before = snapshot(self.root)
        saved = self.journal("SELECT * FROM operations ORDER BY id")
        broken = bool(self.records()[bad].get("damaged"))
        listing = self.report("restore", "--volume", "Test", code=int(broken))
        self.assertIn(good, [r["id"] for r in listing["entries"]])
        self.report("restore", "--volume", "Test", good, "--preview")
        history = {
            r["id"]: r for r in self.report("restore", "--volume=Test", "--history")["entries"]
        }
        self.assertLessEqual({bad, good}, set(history))
        session = self.recovery()
        page = {r["id"]: r for r in Cleanup(session, restore_only=True).preview()["history"]}
        self.assertIn("ticket", page[good])
        service = Purge(session)
        shown = {r["id"]: r for r in service.listing()["entries"]}
        proof = service.preview({"ids": [bad], "goal_bytes": 0})
        quarantine.edit_identities(self.home, session.root)
        if broken:
            self.assertNotIn(bad, [r["id"] for r in listing["entries"]])
            (error,) = listing["errors"]
            for text in (error["error"], history[bad]["damaged"], page[bad]["damaged"]):
                self.assertIn(f"Journal entry {bad} is damaged.", text)
                finished = self.records()[bad]["state"] in quarantine.FINISHED
                self.assertEqual(quarantine.STAYS_BLOCKED in text, not finished)
            self.assertEqual(history[bad]["archive"], f"{quarantine.VAULT}/{bad}")
            self.assertNotIn("ticket", page[bad])
            self.assertEqual(page[bad]["events"], history[bad]["events"])
            self.assertFalse(shown[bad]["eligible"])
            self.assertNotIn("ticket", proof)
            for words in (["restore"], ["purge"], ["purge", "--close-missing"]):
                code = 1 if words == ["purge"] else 2
                text = self.terminal(*words, "--volume", "Test", bad, "--preview", code=code)
                self.assertIn(f"Journal entry {bad} is damaged.", text)
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual(saved, self.journal("SELECT * FROM operations ORDER BY id"))
        return broken

    def accepted(self, bad, good, value):
        """Damage each field in turn. Return the ones that change nothing for any reader."""
        entry = self.saved(bad)
        self.assertFalse(self.check_surfaces(bad, good))
        ignored = set()
        for path in fields(entry):
            damaged = changed(entry, path, value)
            if damaged == entry:
                continue
            with self.subTest(path=path, value=value):
                self.write(bad, damaged)
                if not self.check_surfaces(bad, good):
                    ignored.add(".".join("*" if len(str(k)) == 64 else str(k) for k in path))
        self.write(bad, entry)
        return ignored

    def walk(self, bad, good):
        """Give every field each odd value. Return the fields that may change their type."""
        entry = self.saved(bad)
        self.assertFalse(self.check_surfaces(bad, good))
        ignored = set()
        for path in fields(entry):
            old = entry
            for key in path:
                old = old[key]
            for value in ODD:
                self.write(bad, changed(entry, path, value))
                # A scan reads two fields without the other checks.
                quarantine.edit_identities(self.home, self.recovery().root)
                # Every damaged entry looks the same to the other code. The rest must be safe.
                if self.records()[bad].get("damaged"):
                    continue
                with self.subTest(path=path, value=value):
                    self.assertFalse(self.check_surfaces(bad, good))
                    if type(value) is not type(old):
                        ignored.add(".".join("*" if len(str(k)) == 64 else str(k) for k in path))
        for key in STRAY.keys() - entry.keys():
            with self.subTest(stray=key):
                self.write(bad, {**entry, key: STRAY[key]})
                self.assertTrue(self.check_surfaces(bad, good))
        self.write(bad, entry)
        return ignored


class RejectedClips(Damage, unittest.TestCase):
    setUp, clips, reject = (
        getattr(refusals.RejectedClips, name) for name in ("setUp", "clips", "reject")
    )

    def two(self, *, purging=True):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        self.reject("a.mp4", "b.mp4")
        runs = self.quarantine()
        self.reject("c.mp4")
        bad, good = runs["x/a.mp4"], runs["x/b.mp4"]
        if purging:
            self.stop_purge(bad, removed=False)
        return bad, good

    def pair(self):
        self.clips("a.mp4", "b.mp4", scan=False)
        for folder in (self.root, self.root / "x"):
            (folder / "a.LRF").write_bytes(b"preview")
        self.scan()
        self.reject("a.mp4", "b.mp4")
        runs = {}
        for args in (["--clip", "x/a.mp4", "--with-lrf"], ["--clip", "x/b.mp4"]):
            self.plan(*args)
            self.terminal("quarantine", "--plan", self.file, "--apply")
        for row in self.report("restore", "--volume", "Test")["entries"]:
            runs[row["path"]] = row["id"]
        return runs

    def test_null_in_every_field_of_an_interrupted_purge(self):
        bad, good = self.two()
        ignored = UNREAD - {"companion.size"} | UNREAD_PURGE | EMPTY
        self.assertEqual(self.accepted(bad, good, None), ignored)

    def test_every_missing_field_of_an_interrupted_purge(self):
        bad, good = self.two()
        ignored = UNREAD - {"companion.size"} | UNREAD_PURGE | EMPTY
        # Entries of older versions do not have these fields.
        ignored |= {"companion", "last_copy", "purge.folder"}
        self.assertEqual(self.accepted(bad, good, MISSING), ignored)

    def test_odd_value_in_every_field_of_a_rejected_clip(self):
        bad, good = self.two(purging=False)
        self.plan()
        self.terminal("quarantine", "--plan", self.file, "--apply")
        rows = self.report("restore", "--volume", "Test")["entries"]
        (last,) = (r["id"] for r in rows if r["path"] == "x/c.mp4")
        unread = UNREAD - {"companion.size"} | EMPTY
        self.assertEqual(self.walk(bad, good), unread)
        self.stop_purge(bad, removed=False)
        self.assertEqual(self.walk(bad, good), unread | UNREAD_PURGE)
        self.stop_purge(bad, removed=True)
        self.terminal("purge", "--volume", "Test", bad, "--close-missing", "--apply")
        unread |= UNREAD_PURGE | {f"purge.{k}" for k in ("prior", "staged", "folder")}
        unread |= {"purge.folder.0", "purge.folder.1"}
        self.assertEqual(self.walk(bad, good), unread)
        self.terminal("purge", "--volume", "Test", good, "--apply")
        self.assertEqual(self.walk(good, last), unread | {"purge.after_bytes"})

    def test_odd_value_in_every_field_of_a_pair(self):
        runs = self.pair()
        for name in ("x/a.mp4", "x/a.LRF"):
            with self.subTest(name=name):
                self.assertLessEqual(self.walk(runs[name], runs["x/b.mp4"]), UNREAD)

    def test_null_in_every_field_of_a_pair(self):
        runs = self.pair()
        good = runs["x/b.mp4"]
        for name in ("x/a.mp4", "x/a.LRF"):
            ignored = self.accepted(runs[name], good, None)
            self.assertLessEqual(ignored, UNREAD, name)

    def test_unreadable_entries(self):
        bad, good = self.two()
        entry = self.saved(bad)
        purge, original = entry["purge"], entry["original"]
        damaged = [
            *(None, "", "{", b"\xff{}", "7", "null", "[]", "{}", "[" * 200_000),
            *({**entry, "id": value} for value in (7, good, "\x1b[2J")),
            *({**entry, "state": value} for value in ("odd", ["applied"], {})),
            *(
                {**entry, "path": value}
                for value in ("", "/a.mp4", "../a.mp4", "\ud800.mp4", "a\0.mp4")
            ),
            *({**entry, "archive": value} for value in ("..", f"{quarantine.VAULT}/{good}")),
            *({**entry, "purge": {**purge, "prior": value}} for value in ("restored", "odd")),
            *({**entry, "purge": {**purge, "staged": value}} for value in ("x", "original.mp4")),
            *(
                {**entry, "original": value}
                for value in (original[:4], [*original, 1], [*original[:2], 1 << 64, 1, ""])
            ),
            *({**entry, "cuts": value} for value in ([[1]], [[3, 1]], [[0, float("nan")]])),
            *({**entry, "restore_target": value} for value in (None, "", [], {}, "x/other.mp4")),
            *(
                {**entry, "survivor": {**entry["survivor"], "stamp": value}}
                for value in ("[1", "[1, 2, 3, 4]")
            ),
            {**entry, "last_copy": True},
            {**entry, "damaged": False},
        ]
        for value in damaged:
            with self.subTest(value=str(value)[:300]):
                self.write(bad, value)
                self.assertTrue(self.check_surfaces(bad, good))
                # A plan and a purge stay refused, and both name the entry.
                text, error = self.refused()
                (row,) = error["blocked"]
                self.assertEqual((row["id"], error["cause"]), (bad, "interrupted"))
                self.assertEqual(row["command"], self.command("restore --volume Test --history"))
                self.assertIn(f"Quarantine folder: {quarantine.VAULT}/{bad}\n", text)
                self.assertTrue(all(line.isprintable() for line in text.splitlines()))
                self.assertIn(quarantine.STAYS_BLOCKED, text)
                self.assertNotIn("Rescan before you plan again", text)
                self.assertIn(bad, self.follow(row["command"], preview=False))
                text = self.terminal("purge", "--volume", "Test", good, "--apply", code=1)
                self.assertIn(f"Journal entry {bad} is damaged.", text)
                self.assertIn(quarantine.STAYS_BLOCKED, text)
        # The healthy clip comes back while the other entry is still damaged.
        self.terminal("restore", "--volume", "Test", good, "--apply")
        self.assertEqual((self.root / "x/b.mp4").read_bytes(), (self.root / "b.mp4").read_bytes())
        self.assertFalse((self.root / "x/a.mp4").exists())
        # After a repair everything goes on as before.
        self.write(bad, entry)
        self.terminal("restore", "--volume", "Test", bad, "--apply")
        self.scan()
        self.reject("c.mp4")
        self.assertEqual(self.plan()["files"], 1)

    def test_entry_without_a_readable_key(self):
        bad, good = self.two()
        folder = f"{quarantine.VAULT}/{bad}"
        for key in (None, b"\xff", "\x1b[2J"):
            with self.subTest(key=key):
                self.journal("UPDATE operations SET id=? WHERE id IS NOT ?", key, good)
                (error,) = self.report("restore", "--volume", "Test", code=1)["errors"]
                self.assertIn("entry without a readable ID is damaged.", error["error"])
                self.assertEqual((error["path"], error["archive"]), ("x/a.mp4", folder))
                text, blocked = self.refused()
                self.assertIn("  unknown ID 'x/a.mp4' · ", text)
                self.assertEqual(blocked["blocked"][0]["folder"], folder)
                self.terminal("restore", "--volume", "Test", "--history")
                self.assertIn(folder, self.terminal("purge", "--volume", "Test"))
        self.terminal("restore", "--volume", "Test", good, "--apply")

    def test_entry_whose_id_could_leave_the_quarantine(self):
        bad, good = self.two()
        for run_id in ("../x", "odd"):
            entry = {**self.saved(bad), "id": run_id, "archive": f"{quarantine.VAULT}/{run_id}"}
            self.journal(
                "UPDATE operations SET id=?,data=? WHERE id=?", run_id, json.dumps(entry), bad
            )
            bad = run_id
            record = self.records()[run_id]
            self.assertIn("is damaged", record["damaged"])
            self.assertEqual(record["archive"], quarantine.VAULT)
        self.terminal("restore", "--volume", "Test", good, "--apply")

    def test_purge_checks_the_layout_again(self):
        """The reader finds these first. The check beside the removal must not depend on it."""
        bad, good = self.two(purging=False)
        entry = self.saved(bad)
        self.assertEqual(purge.describe(entry)[1], "original.mp4")
        for change in (
            {"id": "../x", "archive": f"{quarantine.VAULT}/../x"},
            {"archive": f"{quarantine.VAULT}/{good}"},
            {"stored": "recovery.json"},
            {"output": "b.mp4"},
        ):
            with self.assertRaisesRegex(Stale, "Unexpected recovery layout"):
                purge.describe({**entry, **change})

    def test_damaged_event_log_keeps_the_entries(self):
        bad, good = self.two()
        for value in (b"\xff", None):
            self.journal("UPDATE events SET state=CAST(? AS TEXT),created=?", value, value)
            self.assertFalse(self.check_surfaces(bad, good))

    def test_damaged_entry_in_quarantine_blocks_plans_and_purges(self):
        bad, _ = self.two(purging=False)
        self.write(bad, changed(self.saved(bad), ("original",), None))
        _, error = self.refused()
        self.assertEqual([(r["id"], r["state"]) for r in error["blocked"]], [(bad, "applied")])

    def test_damage_after_the_check_still_stops_the_work(self):
        bad, good = self.two(purging=False)
        entry = self.saved(bad)
        with closing(catalog.connect(self.home)) as db:
            plan, session, pending = plans.freeze(db, self.home, "Test", 0)
            service = Purge(session)
            preview = service.preview({"ids": [good], "goal_bytes": 0})
            self.write(bad, "{")
            before = snapshot(self.root)
            result = plans.apply(db, session, pending, plan)
            self.assertIn(f"Journal entry {bad} is damaged.", result["errors"][0]["error"])
            result = service.commit(confirmation(preview))
            self.assertIn(f"Journal entry {bad} is damaged.", result["errors"][0]["error"])
            self.assertEqual((result["removed"], before), ([], snapshot(self.root)))
            self.write(bad, entry)
            preview = service.preview({"ids": [good], "goal_bytes": 0})
            self.assertEqual(service.commit(confirmation(preview))["errors"], [])

    def test_missing_file_of_another_entry_can_still_be_closed(self):
        bad, good = self.two()
        entry = self.saved(bad)
        self.stop_purge(good, removed=True)
        self.write(bad, changed(entry, ("purge",), None))
        rows = {r["id"]: r for r in self.refused()[1]["blocked"]}
        self.follow(rows[good]["command"])
        self.assertEqual(self.records()[good]["state"], "missing")
        self.assertEqual(self.saved(bad)["state"], "purging")

    def test_finished_entry_is_named_but_blocks_nothing(self):
        bad, good = self.two(purging=False)
        self.terminal("purge", "--volume", "Test", bad, "--apply")
        self.scan()
        for path in (("purge",), ("purge", "delta_bytes"), ("path",)):
            entry = self.saved(bad)
            self.write(bad, changed(entry, path, None))
            self.assertTrue(self.check_surfaces(bad, good))
            self.assertEqual(self.plan()["files"], 1)
            self.assertIn(
                "ticket", Purge(self.recovery()).preview({"ids": [good], "goal_bytes": 0})
            )
            self.write(bad, entry)
        # Without its own ID the state cannot be trusted either.
        self.write(bad, changed(self.saved(bad), ("id",), MISSING))
        self.assertEqual(self.refused()[1]["blocked"][0]["state"], None)

    def test_damaged_master_still_protects_its_keeper(self):
        runs = self.pair()
        master, preview = runs["x/a.mp4"], runs["x/a.LRF"]
        self.terminal("purge", "--volume", "Test", master, "--apply")
        entry = self.saved(master)
        self.write(master, changed(entry, ("survivor",), None))
        self.assertTrue(self.check_surfaces(master, preview))
        text, error = self.refused()
        self.assertEqual(error["blocked"][0]["id"], master)
        # Here the user can end the block.
        self.assertIn(quarantine.BLOCKED_BY_LRF, text)
        self.assertIn("Rescan before you plan again", text)
        self.assertNotIn(quarantine.STAYS_BLOCKED, text)
        text = self.terminal("purge", "--volume", "Test", runs["x/b.mp4"], "--preview", code=1)
        self.assertIn(f"Journal entry {master} is damaged.", text)
        self.assertIn(quarantine.BLOCKED_BY_LRF, text)
        # That way out is not enough beside another damaged entry.
        other = self.saved(runs["x/b.mp4"])
        self.write(other["id"], {**other, "original": None})
        for text in (
            self.refused()[0],
            self.terminal("purge", "--volume", "Test", preview, "--preview", code=1),
        ):
            self.assertIn(quarantine.STAYS_BLOCKED, text)
            self.assertNotIn(quarantine.BLOCKED_BY_LRF, text)
            # The order of the entries does not matter.
            rows = list(self.records().values())
            for order in (rows, rows[::-1]):
                with self.assertRaisesRegex(Stale, quarantine.STAYS_BLOCKED):
                    quarantine.refuse_damaged(order)
        self.write(other["id"], other)
        text = self.terminal("purge", "--volume", "Test", preview, "--preview", code=1)
        self.assertIn(f"Journal entry {master} is damaged.", text)
        self.terminal("restore", "--volume", "Test", preview, "--apply")
        # Once the preview is back, the finished master protects nothing.
        self.scan()
        self.assertIn("No pending", self.plan(code=2)["errors"][0]["error"])

    def test_master_with_a_damaged_restored_preview(self):
        runs = self.pair()
        master, preview = runs["x/a.mp4"], runs["x/a.LRF"]
        self.terminal("restore", "--volume", "Test", preview, "--apply")
        self.write(preview, changed(self.saved(preview), ("master_path",), MISSING))
        text = self.terminal("purge", "--volume", "Test", master, "--preview", code=1)
        self.assertIn(f"Journal entry {preview} is damaged.", text)
        self.terminal("restore", "--volume", "Test", master, "--apply")

    def test_batch_restore_names_a_damaged_member(self):
        bad, good = self.two()
        entry = self.saved(bad)
        args = ["restore", "--volume", "Test", "--batch", entry["batch"]]
        self.write(bad, {**entry, "purge": None, "batch": "0" * 32})
        self.assertEqual(self.report(*args)["errors"], [])
        for value in ({**entry, "purge": None}, "{"):
            self.write(bad, value)
            report = self.report(*args, "--preview", code=1)
            self.assertEqual([r["id"] for r in report["entries"]], [good])
            self.assertEqual([r["id"] for r in report["errors"]], [bad])
        self.assertIn(f"Journal entry {bad} is damaged.", self.terminal(*args, "--apply", code=1))
        self.assertTrue((self.root / "x/b.mp4").exists())
        self.assertEqual(self.journal("SELECT data FROM operations WHERE id=?", bad), [("{",)])

    def test_scan_goes_on_and_a_new_root_stays_refused(self):
        bad, good = self.two()
        self.write(bad, "{")
        self.scan()
        self.assertEqual(len(self.report("find")["items"]), 4)
        # No healthy entry is pending. Only the damaged one keeps the old root.
        self.terminal("restore", "--volume", "Test", good, "--apply")
        other = self.home.parent / "other"
        other.mkdir()
        text = self.terminal("scan", other, "--volume", "Test", "--confirm-root", code=2)
        self.assertIn("Recover pending quarantines", text)

    def test_browser_recovery_and_purge_pages(self):
        bad, good = self.two()
        note = f"Journal entry {bad} is damaged."
        entry = self.saved(bad)
        for value in ("{", {**entry, "purge": None}, {**entry, "output": []}):
            self.write(bad, value)
            self.session = self.recovery()
            self.launch(allow_purge=True)
            code, _, data = self.request("/api/purge", self.auth)
            rows = {r["id"]: r for r in json.loads(data)["entries"]}
            self.assertEqual((code, rows[bad]["eligible"]), (200, False))
            self.assertIn(note, rows[bad]["damaged"])
            code, reply = self.post("/api/purge/preview", {"ids": [good], "goal_bytes": 0})
            self.assertEqual((code, "ticket" in reply), (200, False))
            self.assertIn(note, reply["blocked"][0]["error"])
            self.launch(restore_only=True)
            code, _, data = self.request("/api/cleanup", self.auth)
            rows = {r["id"]: r for r in json.loads(data)["history"]}
            self.assertEqual((code, "ticket" in rows[bad]), (200, False))
            self.assertIn(note, rows[bad]["damaged"])
        code, reply = self.post(
            "/api/cleanup", {"ticket": rows[good]["ticket"], "confirm": "RESTORE"}
        )
        self.assertEqual((code, reply["state"]), (200, "restored"))
        self.assertTrue((self.root / "x/b.mp4").exists())

    def test_browser_batch_and_workspace(self):
        bad, _ = self.two()
        self.write(bad, "{")
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
        self.assertEqual(self.session.request(self.server)["quarantined"], 2)
        rows = self.post("/api/batch", {"action": "list"})[1]["rows"]
        ids = [r["id"] for r in rows if r["path"] == "x/c.mp4"]
        code, reply = self.post("/api/batch", {"action": "preview", "ids": ids})
        self.assertEqual((code, bad in reply["error"]), (409, True))

    def damaged_note(self, run_id):
        """Damage the entry, but keep its state readable. Return the note about it."""
        entry = self.saved(run_id)
        self.write(run_id, {**entry, "original": None})
        note = self.records()[run_id]["damaged"]
        self.write(run_id, entry)
        return note

    def test_note_names_the_place_of_the_file_in_each_state(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        self.reject("a.mp4")
        folder = '{} on this volume, named "original" with its old extension'
        hidden = 'hidden file whose name starts with ".purge-" and has no extension'

        def files(run_id):
            names = {p.name for p in (self.root / quarantine.VAULT / run_id).iterdir()}
            return names - {"recovery.json"}

        # The journal has the entry, but the clip never moved.
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.plan()
            self.terminal("quarantine", "--plan", self.file, "--apply", code=1)
        (row,) = self.report("restore", "--volume", "Test")["entries"]
        run_id, archive = row["id"], row["archive"]
        self.assertEqual((row["state"], files(run_id)), ("prepared", set()))
        self.assertTrue((self.root / "x/a.mp4").exists())
        note = self.damaged_note(run_id)
        self.assertIn("can still be at its old path", note)
        self.assertIn(folder.format(archive), note)
        # Undo stopped after the move back.
        save = quarantine.Journal.save

        def killed(journal, record, state):
            if state == "restored":
                raise KeyboardInterrupt
            save(journal, record, state)

        with patch.object(quarantine.Journal, "save", killed):
            self.terminal("restore", "--volume", "Test", run_id, "--apply", code=130)
        self.assertEqual(self.saved(run_id)["state"], "restoring")
        note = self.damaged_note(run_id)
        self.assertIn("back at its old path", note)
        self.assertIn(folder.format(archive), note)
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        note = self.damaged_note(run_id)
        self.assertIn("restored to its old path", note)
        self.assertNotIn(quarantine.STAYS_BLOCKED, note)

        self.scan()
        self.reject("a.mp4", "b.mp4", "c.mp4")
        runs = self.quarantine()
        first, second, third = (runs[f"x/{name}.mp4"] for name in "abc")
        self.assertEqual(files(first), {"original.mp4"})
        note = self.damaged_note(first)
        self.assertIn(folder.format(self.saved(first)["archive"]), note)
        self.assertNotIn("old path", note)
        self.stop_purge(first, removed=False)
        (name,) = files(first)
        self.assertRegex(name, r"^\.purge-[0-9a-f]{32}$")
        note = self.damaged_note(first)
        self.assertIn(hidden, note)
        self.assertIn('"original" or "edit" with an extension', note)
        self.assertIn("the original is at its old path", note)
        self.assertIn("can have removed the file already", note)
        self.assertIn("Look in " + self.saved(first)["archive"], note)
        self.terminal("purge", "--volume", "Test", second, "--apply")
        self.assertEqual(files(second), set())
        self.assertIn("removed the file from quarantine for good", self.damaged_note(second))
        self.stop_purge(third, removed=True)
        self.terminal("purge", "--volume", "Test", third, "--close-missing", "--apply")
        self.assertIn("already missing when its purge was closed", self.damaged_note(third))
        # Without a state that belongs to this ID, every place is possible.
        self.write(first, "{")
        note = self.records()[first]["damaged"]
        for words in ("at its old path", '".recovered-"', folder.format("quarantine")[13:], hidden):
            self.assertIn(words, note)

    def test_only_sizes_and_cuts_must_not_be_negative(self):
        bad, good = self.two(purging=False)
        entry = self.saved(bad)
        # A long recording can have several terabytes.
        self.write(bad, changed(entry, ("original", 2), 5 << 40))
        self.assertFalse(self.records()[bad].get("damaged"))
        for path, value in ((("original", 2), -1), (("cuts",), [[-1, 1]])):
            self.write(bad, changed(entry, path, value))
            self.assertTrue(self.check_surfaces(bad, good), path)
        # A file from before 1970 has a negative time.
        self.write(bad, changed(entry, ("original", 3), -1))
        self.assertFalse(self.check_surfaces(bad, good))
        self.write(bad, entry)
        self.terminal("purge", "--volume", "Test", bad, "--apply")
        # Other programs can use more space during a purge than it frees.
        self.write(bad, changed(self.saved(bad), ("purge", "delta_bytes"), -4096))
        self.assertFalse(self.check_surfaces(bad, good))

    def test_pair_that_also_claims_to_be_a_last_copy(self):
        runs = self.pair()
        master, good = runs["x/a.mp4"], runs["x/b.mp4"]
        entry = {**self.saved(master), "last_copy": True}
        self.write(master, {**entry, "survivor": None})
        self.assertTrue(self.check_surfaces(master, good))
        entry.pop("survivor")
        self.write(master, entry)
        self.assertTrue(self.check_surfaces(master, good))

    def test_only_the_extension_rule_differs_between_python_versions(self):
        self.assertEqual(quarantine.split_name("..mp4"), (".", ".mp4"))
        self.assertEqual(quarantine.split_name(".mp4"), (".mp4", ""))
        self.assertEqual(quarantine.split_name("a.b.MP4"), ("a.b", ".MP4"))
        self.assertEqual(quarantine.split_name("a."), ("a.", ""))
        path = Path("x/..a.mp4")
        for split in SPLITS:
            with python_names(split):
                self.assertEqual((path.stem, path.suffix), ("..a", ".mp4"))

    def test_name_with_only_dots_on_each_python_version(self):
        self.clips("..mp4", "b.mp4", "c.mp4", scan=False)
        for folder in (self.root, self.root / "x"):
            (folder / "..LRF").write_bytes(b"preview")

        def scan():
            # Python 3.14 does not list such a clip. An older version can have listed it.
            with python_names(quarantine.split_name):
                self.scan()

        scan()
        self.reject("c.mp4")
        for writer, reader in product(SPLITS, repeat=2):
            with self.subTest(writer=writer.__name__, reader=reader.__name__):
                scan()
                self.reject("..mp4", "b.mp4")
                with python_names(writer):
                    plan = self.plan("--clip", "x/..mp4", "--clip", "x/b.mp4")
                    self.terminal("quarantine", "--plan", self.file, "--apply")
                runs = {
                    r["path"]: r["id"] for r in self.records().values() if r["state"] == "applied"
                }
                self.assertTrue(plan["recordings"][0]["archive"].endswith("/original.mp4"))
                dots, other = runs["x/..mp4"], runs["x/b.mp4"]
                self.assertEqual(self.saved(dots)["stored"], "original.mp4")
                with python_names(reader):
                    self.assertFalse(self.check_surfaces(dots, other))
                    # It does not block a plan for another clip.
                    self.plan("--clip", "x/c.mp4")
                    self.terminal("restore", "--volume", "Test", dots, other, "--apply")
                self.assertTrue((self.root / "x/..mp4").exists())

    def test_recorded_names_of_older_versions(self):
        """On Python 3.14 they wrote no extension for a name with only dots before it."""
        bad, good = self.two(purging=False)
        entry = {**self.saved(bad), "path": "x/..mp4"}
        folder = self.root / entry["archive"]
        manifest = json.loads((folder / "recovery.json").read_text())
        (folder / "recovery.json").write_text(json.dumps({**manifest, "path": "x/..mp4"}))
        names = "x/..recovered-{}.mp4", "x/..mp4.recovered-{}"
        stored = "original.mp4"
        for new, name, split in product(("original", "original.mp4"), names, SPLITS):
            with self.subTest(stored=new, target=name, split=split.__name__), python_names(split):
                (folder / stored).rename(folder / new)
                stored, target = new, self.root / name.format(bad)
                entry = {**entry, "stored": stored, "state": "restoring"}
                self.write(bad, {**entry, "restore_target": str(target.relative_to(self.root))})
                self.assertFalse(self.check_surfaces(bad, good))
                self.terminal("restore", "--volume", "Test", bad, "--apply")
                target.rename(folder / stored)
        self.write(bad, entry)
        (self.root / "x/..mp4").write_bytes(b"new")
        self.terminal("restore", "--volume", "Test", bad, "--keep-both", "--apply")
        self.assertTrue((self.root / names[0].format(bad)).exists())
        for change in ({"stored": "original.mov"}, {"restore_target": "x/..mp4"}):
            self.write(bad, {**entry, **change})
            self.assertTrue(self.records()[bad]["damaged"])

    def test_restored_pair_keeps_one_recovery_name(self):
        runs = self.pair()
        master, preview = (self.saved(runs[name]) for name in ("x/a.mp4", "x/a.LRF"))
        for entry, suffix in ((master, "mp4"), (preview, "LRF")):
            self.assertEqual(
                str(quarantine.restore_path(entry, True)),
                f"x/a.recovered-{master['id']}.{suffix}",
            )

    def test_pages_name_no_work_folder_and_say_so_once(self):
        """The notes and refusals come from the terminal too, where they name it."""
        bad, _ = self.two(purging=False)
        self.write(bad, "{")
        self.assertIn("--work-dir", self.records()[bad]["damaged"])
        other = {"PYVIDSORT_HOME": str(self.home.parent / "other")}
        usual = {"PYVIDSORT_HOME": str(self.home)}
        note = "do not name your work directory"
        for options, pages, texts in (
            # The dialog with the cleanup plan covers the note of the review page.
            ({"restore_only": True}, ["/"], ["/api/cleanup"]),
            ({"allow_purge": True}, ["/"], ["/api/purge"]),
            ({"library_only": True}, ["/"], []),
        ):
            for environment, count in ((other, 1), (usual, 0)):
                with self.subTest(**options, count=count), patch.dict(os.environ, environment):
                    self.session = self.recovery()
                    self.launch(**options)
                    for page in pages:
                        text = self.request(page)[2].decode()
                        dialogs = text.count('id="basket"')
                        self.assertEqual(text.count(note), count * (1 + dialogs))
                        self.assertNotIn(str(self.home), text)
                    for path in texts:
                        text = self.request(path, self.auth)[2].decode()
                        self.assertIn("--retire --preview", text)
                        self.assertNotIn("--work-dir", text)
                        self.assertNotIn(str(self.home.resolve()), text)
        # Commands name the real folder, also if the session got a link to it.
        link = self.home.with_name("link")
        link.symlink_to(self.home)
        with patch.dict(os.environ, other):
            self.session = self.recovery()
            self.session.home = link
            self.launch(allow_purge=True)
            text = self.request("/api/purge", self.auth)[2].decode()
        self.assertIn("--retire --preview", text)
        self.assertNotIn("--work-dir", text)
        with patch.dict(os.environ, other):
            self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
            for page in ("/", "/library", "/storage", "/review", "/cleanup"):
                count = 2 if page in ("/review", "/cleanup") else 1
                self.assertEqual(self.request(page)[2].decode().count(note), count, page)
            _, reply = self.post("/api/batch", {"action": "list"})
            self.assertNotIn("--work-dir", json.dumps(reply))

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_pages_show_the_note_and_offer_only_the_healthy_clip(self):
        bad, _ = self.two()
        entry = self.saved(bad)
        self.write(bad, {**entry, "output": []})
        note = self.records()[bad]["damaged"]
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        for options in ({"restore_only": True}, {"allow_purge": True}):
            with self.subTest(**options):
                self.session = self.recovery()
                self.launch(**options)
                page = browser.new_page()
                page.set_default_timeout(5000)
                page.goto(self.server.origin + "/#" + self.server.token)
                card = page.locator(".planCard").filter(has_text="x/a.mp4")
                card.wait_for()
                shown = note.replace(f" --work-dir {self.home.resolve()}", "")
                self.assertNotEqual(shown, note)
                self.assertIn(shown, card.inner_text())
                # Only the page for a purge has no dialog.
                place = "body > " if "allow_purge" in options else "#basket "
                self.assertTrue(page.locator(place + ".workFolder").is_visible())
                other = page.locator(".planCard").filter(has_text="x/b.mp4")
                if "restore_only" in options:
                    self.assertEqual(card.get_by_text("Undo cleanup").count(), 0)
                    self.assertEqual(other.get_by_text("Undo cleanup").count(), 1)
                else:
                    self.assertTrue(card.locator("input").is_disabled())
        # A mark that a restore left behind stops nothing, so the proof must show it.
        self.write(bad, entry)
        left = "A Keep range names this file as 'w/b.mp4'."
        with patch.object(purge, "earlier_marks", return_value=[left]):
            self.session = self.recovery()
            self.launch(allow_purge=True)
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(self.server.origin + "/#" + self.server.token)
            page.locator(".purgeRow").filter(has_text="x/b.mp4").locator("input").check()
            page.get_by_role("button", name="Verify survivors").click()
            card = page.locator(".planCard").filter(has=page.locator(".keepPath"))
            card.wait_for()
            self.assertIn("Check first. " + left, card.inner_text())

    # The first versions wrote only these fields.
    FIRST = ("id", "path", "output", "archive", "cuts", "stored", "original", "edited", "state")

    def test_journal_of_an_older_version(self):
        bad, good = self.two()
        old = {}
        for run_id in (bad, good):
            entry = self.saved(run_id)
            old[run_id] = {k: entry[k] for k in (*self.FIRST, "purge") if k in entry}
        del old[bad]["purge"]["folder"]
        for run_id, entry in old.items():
            self.write(run_id, entry)
        self.assertEqual(self.records(), old)
        self.assertFalse(self.check_surfaces(bad, good))
        self.terminal("restore", "--volume", "Test", bad, good, "--apply")
        self.assertTrue((self.root / "x/a.mp4").exists() and (self.root / "x/b.mp4").exists())
        self.scan()
        self.reject("c.mp4")
        self.assertEqual(self.plan()["files"], 1)


class SegmentMarks(Damage, refusals.ReviewFixture):
    def setUp(self):
        super().setUp()
        self.scan()
        self.original = self.target.read_bytes()
        self.session = Session(self.db, self.home, self.result)

    def trim(self):
        self.session.mark(dict(self.body, choice="delete"))

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        with patch.object(quarantine, "render", render):
            return self.quarantine()["edit.mp4"]

    def copy(self, run_id):
        """Add a second healthy entry, so that each check has something to restore."""
        other = "f" * 32
        entry = {**self.saved(run_id), "id": other, "path": "other.mp4", "output": None}
        entry.pop("edited")
        entry["archive"] = f"{quarantine.VAULT}/{other}"
        folder = self.root / entry["archive"]
        folder.mkdir()
        (folder / "original.mp4").write_bytes(b"other")
        with (folder / "original.mp4").open("rb") as stream:
            entry["original"] = quarantine.fingerprint(stream)
        entry["state"] = "applied"
        volume = quarantine.journal_volume(self.recovery().root)
        self.journal("INSERT INTO operations VALUES(?,?,?)", other, volume, json.dumps(entry))
        return other

    def test_null_in_every_field_of_a_trim_and_its_archived_edit(self):
        run_id = self.trim()
        good = self.copy(run_id)
        ignored = {"batch", "companion", "companion.size", "decisions.*.choice", *STATES}
        self.assertEqual(self.accepted(run_id, good, None), ignored)
        # Undo moves the edit too, so its recorded name must be the one that cleanup made.
        entry = self.saved(run_id)
        self.write(run_id, {**entry, "output": self.reference.name})
        self.assertTrue(self.check_surfaces(run_id, good))
        self.write(run_id, entry)
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.accepted(run_id, good, None), ignored)
        self.stop_purge(run_id, removed=False)
        self.assertEqual(
            self.accepted(run_id, good, None),
            ignored | UNREAD_PURGE,
        )

    def test_odd_value_in_every_field_of_a_trim_and_its_archived_edit(self):
        run_id = self.trim()
        good = self.copy(run_id)
        # Not every clip has an LRF or a batch. A cut can start at 0 or at a fraction.
        ignored = {"companion", "companion.size", "batch", "cuts.0.0", *STATES}
        # Nothing reads the marked range again, and a mark can have no choice.
        ignored |= {"decisions.*.choice", "decisions.*.trim"}
        self.assertEqual(self.walk(run_id, good), ignored)
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        self.assertEqual(self.walk(run_id, good), ignored)
        self.stop_purge(run_id, removed=False)
        self.assertEqual(self.walk(run_id, good), ignored | UNREAD_PURGE)

    def test_trim_of_a_name_with_only_dots(self):
        for old, new in ((self.target, "..mp4"), (self.proxy, "..LRF")):
            old.rename(self.root / new)
        self.target, self.proxy = self.root / "..mp4", self.root / "..LRF"
        self.row["path"] = "..mp4"
        meta = json.dumps({"duration": "7", "streams": [{"codec_type": "video"}]})

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        for writer, reader in product(SPLITS, repeat=2):
            with self.subTest(writer=writer.__name__, reader=reader.__name__):
                with python_names(quarantine.split_name):
                    self.scan()
                with self.db:
                    self.db.execute("UPDATE clips SET metadata=?", (meta,))
                self.session = Session(self.db, self.home, self.result)
                item = self.session.snapshot()["items"][0]
                self.session.mark(
                    {
                        "key": item["key"],
                        "revision": item["decision"]["revision"],
                        "choice": "delete",
                        "trim": None,
                    }
                )
                with python_names(writer), patch.object(quarantine, "render", render):
                    run_id = self.quarantine()["..mp4"]
                entry = self.saved(run_id)
                self.assertEqual(entry["output"], f"..review-{run_id[:8]}.mp4")
                (row,) = json.loads(self.file.read_text())["recordings"]
                self.assertTrue(row["archive"].endswith("/original.mp4"))
                # Older versions on Python 3.14 used the whole name.
                older = {**entry, "output": f"..mp4.review-{run_id[:8]}.mp4"}
                with python_names(reader):
                    self.assertFalse(self.records()[run_id].get("damaged"))
                    self.write(run_id, older)
                    self.assertFalse(self.records()[run_id].get("damaged"))
                    self.write(run_id, entry)
                    self.terminal("restore", "--volume", "Test", run_id, "--apply")
                self.assertEqual(self.target.read_bytes(), self.original)

    def test_new_edit_goes_on_beside_a_finished_damaged_entry(self):
        self.session.mark(dict(self.body, choice="delete"))
        service = Cleanup(self.session, True)
        run_id = "e" * 32
        service.journal.save({"id": run_id}, "restored")
        (row,) = service.preview()["files"]

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        with patch.object(quarantine, "render", render):
            reply = service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        self.assertEqual(reply["state"], "applied")
        self.assertEqual(self.saved(run_id), {"id": run_id, "state": "restored"})
        self.terminal("restore", "--volume", "Test", row["id"], "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_new_edit_is_blocked_with_the_reason(self):
        self.session.mark(dict(self.body, choice="delete"))
        service = Cleanup(self.session, True)
        (row,) = service.preview()["files"]
        run_id = "e" * 32
        service.journal.save({"id": run_id}, "applied")
        with self.assertRaisesRegex(Stale, f"Journal entry {run_id} is damaged."):
            service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        page = service.preview()
        self.assertEqual(page["files"], [])
        self.assertIn(f"Journal entry {run_id} is damaged.", page["blocked"][0]["reason"])
        self.assertNotIn("ticket", page["history"][0])
        self.assertEqual(self.target.read_bytes(), self.original)
