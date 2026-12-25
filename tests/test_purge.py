"""Exercise final removal only in isolated test folders with generated data."""

import io
import json
import os
import sys
import unicodedata
from contextlib import redirect_stdout
from functools import partial
from unittest.mock import patch

from pyvidsort import catalog, library, plans, purge, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import Session, Stale
from tests.test_inventory import snapshot
from tests.test_web import ReviewFixture


def confirmation(preview):
    return {
        "ticket": preview["ticket"],
        "confirm": preview["phrase"],
        "acknowledgments": [e["ack"] for e in preview["items"] if e["ack"]],
    }


def interrupt_final_check(case, service, uid, change):
    """Change real files after staging and hold verification, before the final checks."""
    body = confirmation(service.preview({"ids": [uid], "goal_bytes": 0}))
    check = purge.check_holds
    triggered = []

    def after_checks(session, record, prior, db):
        result = check(session, record, prior, db)
        if record["state"] == "purging":
            triggered.append(record["id"])
            change()
        return result

    with patch.object(purge, "check_holds", after_checks):
        outcome = service.commit(body)
    case.assertEqual(triggered, [uid])
    case.assertTrue(outcome["errors"])
    case.assertEqual((outcome["removed"], outcome["logical_bytes"]), ([], 0))
    with case.assertRaises(Stale):
        service.commit(body)
    record = next(r for r in service.journal.records() if r["id"] == uid)
    case.assertEqual(record["state"], "purging")
    return record["purge"]["staged"]


class PurgeTests(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.original = self.target.read_bytes()
        self.reference.write_bytes(self.original)
        self.inventory()
        self.row["interval"] = [0, 7]
        self.run_id = self.quarantine()
        self.purge = Purge(self.session)
        self.selection = {"ids": [self.run_id], "goal_bytes": 65536}
        self.archive = self.root / quarantine.VAULT / self.run_id
        self.stored = self.archive / "original.mp4"

    def quarantine(self):
        self.session = Session(self.db, self.home, self.result)
        self.session.mark(dict(self.body, key=next(iter(self.session.items)), choice="delete"))
        self.cleanup = Cleanup(self.session, True)
        row = self.cleanup.preview()["files"][0]
        self.cleanup.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        return row["id"]

    def preview(self):
        return self.purge.preview(self.selection)

    def test_actual_removal_and_no_undo_or_neighbor_deletion(self):
        other = self.archive / "unrelated.mp4"
        other.write_bytes(b"keep")
        preview = self.preview()
        self.assertEqual(preview["items"][0]["kind"], "exact copy")
        self.assertEqual(preview["logical_bytes"], 10)
        self.assertTrue(self.stored.exists())
        body = confirmation(preview)
        result = self.purge.commit(body)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["logical_bytes"], 10)
        self.assertEqual(result["delta_bytes"], result["after_bytes"] - result["before_bytes"])
        self.assertEqual(result["remaining_bytes"], max(0, 65536 - max(0, result["delta_bytes"])))
        self.assertFalse(self.stored.exists())
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertEqual(other.read_bytes(), b"keep")
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        history = self.cleanup.preview()["history"][0]
        self.assertNotIn("ticket", history)
        self.assertEqual(history["state"], "purged")
        with self.assertRaises(Stale):
            self.purge.commit(body)
        self.assertTrue(self.preview()["blocked"])

    def test_damaged_catalog_entry_blocks_purge(self):
        for column in ("protections", "companions"):
            for value in ("null", "0", "", "{}", "not json", "[" * 100_000):
                with self.subTest(column=column, value=value[:20]):
                    with self.db:
                        self.db.execute("UPDATE clips SET protections='[]', companions='[]'")
                    self.assertEqual(self.preview()["blocked"], [])
                    with self.db:
                        self.db.execute(
                            f"UPDATE clips SET {column}=? WHERE path=?", (value, self.target.name)
                        )
                    self.assertIn("Catalog protection", str(self.preview()["blocked"]))

    def test_no_survivor_without_exact_content(self):
        self.reference.write_bytes(b"unrelated!")
        self.inventory_keeper()
        self.assertTrue(self.preview()["blocked"])
        self.assertNotIn("ticket", self.preview())
        self.assertTrue(self.stored.exists())

    def inventory_keeper(self):
        with self.db:
            self.db.execute(
                "UPDATE clips SET stamp=? WHERE path=?",
                (catalog.stamp(self.reference.stat()), self.reference.name),
            )

    def test_missing_keeper_and_changed_quarantine(self):
        body = confirmation(self.preview())
        self.reference.unlink()
        self.assertTrue(self.purge.commit(body)["errors"])
        self.assertEqual(self.stored.read_bytes(), self.original)
        self.reference.write_bytes(self.original)
        self.inventory_keeper()
        body = confirmation(self.preview())
        self.stored.write_bytes(b"tampered!!")
        self.assertTrue(self.purge.commit(body)["errors"])
        self.assertTrue(self.stored.exists())

    def test_replaced_keeper_even_if_identical(self):
        body = confirmation(self.preview())
        self.reference.rename(self.root / "other.mp4")
        self.reference.write_bytes(self.original)
        self.inventory_keeper()
        self.assertTrue(self.purge.commit(body)["errors"])
        self.assertTrue(self.stored.exists())

    def test_target_links_and_external_paths(self):
        body = confirmation(self.preview())
        self.stored.unlink()
        self.stored.symlink_to(self.reference)
        self.assertTrue(self.purge.commit(body)["errors"])
        self.assertTrue(self.stored.is_symlink())
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.stored.unlink()
        os.link(self.reference, self.stored)
        self.assertTrue(self.preview()["blocked"])
        for ids in ([str(self.reference)], ["../bad"], [], [self.run_id, self.run_id], ["a" * 32]):
            with self.assertRaises(Stale):
                self.purge.preview({"ids": ids, "goal_bytes": 0})

    def test_holds_and_revision(self):
        body = confirmation(self.preview())
        (self.root / "edit.lock").touch()
        self.assertTrue(self.purge.commit(body)["errors"])
        (self.root / "edit.lock").unlink()
        body = confirmation(self.preview())
        self.session.store.save(next(iter(self.session.items)), 1, "keep", None)
        self.assertTrue(self.purge.commit(body)["errors"])
        self.assertTrue(self.stored.exists())

    def test_cancel_expiry_and_confirmation(self):
        body = confirmation(self.preview())
        self.purge.cancel({"ticket": body["ticket"]})
        with self.assertRaises(Stale):
            self.purge.commit(body)
        body = confirmation(self.preview())
        with (
            patch("pyvidsort.purge.time.monotonic", return_value=float("inf")),
            self.assertRaises(Stale),
        ):
            self.purge.commit(body)
        for bad in ({"confirm": "APPLY"}, {"confirm": "PURGE"}, {"ids": [self.run_id]}):
            body = confirmation(self.preview())
            with self.assertRaises(Stale):
                self.purge.commit({**body, **bad})
            with self.assertRaises(Stale):
                self.purge.commit(body)
        self.assertTrue(self.stored.exists())

    def test_interrupted_purge_can_only_retry_after_new_preview(self):
        body = confirmation(self.preview())
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(self.purge.commit(body)["errors"])
        fresh = Purge(Session.recovery(self.db, self.home, "Test"))
        self.assertEqual(fresh.listing()["entries"][0]["state"], "purging")
        with self.assertRaises(Stale):
            fresh.commit(body)
        result = fresh.commit(confirmation(fresh.preview(self.selection)))
        self.assertEqual(result["logical_bytes"], 10)
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_archive_swap_during_intent_blocks_staging_and_unlink(self):
        body = confirmation(self.preview())
        save = self.purge.journal.save
        detached = self.archive.with_name("detached")

        def swap(record, state):
            save(record, state)
            if state == "purging":
                self.archive.rename(detached)
                self.archive.mkdir()

        with patch.object(self.purge.journal, "save", swap):
            result = self.purge.commit(body)
        self.assertTrue(result["errors"])
        self.assertFalse(result["removed"])
        self.assertEqual((detached / self.stored.name).read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertFalse(list(self.archive.iterdir()))
        self.archive.rename(self.archive.with_name("replacement"))
        detached.rename(self.archive)
        with self.assertRaises(Stale):
            self.purge.commit(body)
        self.assertFalse(self.purge.commit(confirmation(self.preview()))["errors"])
        self.assertEqual(self.reference.read_bytes(), self.original)

    def check_late_restore(self, staged):
        self.assertEqual((self.archive / staged).read_bytes(), self.original)
        service = Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)
        ticket = service.preview()["history"][0]["ticket"]
        service.commit({"ticket": ticket, "confirm": "RESTORE"})
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_mount_replaced_during_final_checks(self):
        offline = self.root.with_name("offline")

        def replace():
            self.root.rename(offline)
            self.root.mkdir()

        staged = interrupt_final_check(self, self.purge, self.run_id, replace)
        self.assertEqual(list(self.root.iterdir()), [])
        self.root.rmdir()
        offline.rename(self.root)
        self.check_late_restore(staged)

    def test_archive_replaced_during_final_checks(self):
        detached = self.archive.with_name("detached")

        def swap():
            self.archive.rename(detached)
            self.archive.mkdir()

        staged = interrupt_final_check(self, self.purge, self.run_id, swap)
        self.assertEqual(list(self.archive.iterdir()), [])
        self.archive.rmdir()
        detached.rename(self.archive)
        self.check_late_restore(staged)

    def test_new_archive_hold_during_final_checks(self):
        hold = self.archive / "late.KEEP"
        staged = interrupt_final_check(self, self.purge, self.run_id, hold.touch)
        self.assertTrue(self.preview()["blocked"])
        self.check_late_restore(staged)
        self.assertTrue(hold.exists())

    def test_changed_live_companion_during_final_checks(self):
        staged = interrupt_final_check(
            self, self.purge, self.run_id, lambda: self.proxy.write_bytes(b"changed")
        )
        self.check_late_restore(staged)
        self.assertEqual(self.proxy.read_bytes(), b"changed")

    def test_late_collision_preserves_staged_purge_until_a_new_restore(self):
        body = confirmation(self.preview())
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(self.purge.commit(body)["errors"])
        service = Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)
        ticket = service.preview()["history"][0]["ticket"]
        record = service.journal.records()[0]
        staged = self.archive / record["purge"]["staged"]
        self.assertEqual(staged.read_bytes(), self.original)
        self.target.write_bytes(b"other take")
        with self.assertRaisesRegex(Stale, "occupied"):
            service.commit({"ticket": ticket, "confirm": "RESTORE"})
        self.assertEqual(self.target.read_bytes(), b"other take")
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertEqual(service.journal.records()[0], record)
        self.assertEqual(staged.read_bytes(), self.original)
        self.assertFalse(self.stored.exists())
        self.target.rename(self.root / "other.mp4")
        with self.assertRaises(Stale):
            service.commit({"ticket": ticket, "confirm": "RESTORE"})
        fresh = service.preview()["history"][0]["ticket"]
        service.commit({"ticket": fresh, "confirm": "RESTORE"})
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual((self.root / "other.mp4").read_bytes(), b"other take")

    def test_restore_after_interrupted_purge(self):
        body = confirmation(self.preview())
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(self.purge.commit(body)["errors"])
        service = Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)
        ticket = service.preview()["history"][0]["ticket"]
        service.commit({"ticket": ticket, "confirm": "RESTORE"})
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertTrue(self.preview()["blocked"])

    def test_interruption_after_unlink_is_never_counted_twice(self):
        body = confirmation(self.preview())
        unlink = os.unlink

        def interrupted(*args, **kwargs):
            unlink(*args, **kwargs)
            raise InterruptedError()

        with patch("pyvidsort.purge.os.unlink", side_effect=interrupted):
            self.assertTrue(self.purge.commit(body)["errors"])
        self.assertTrue(self.preview()["blocked"])
        self.assertEqual(self.reference.read_bytes(), self.original)

    def lose_file(self, run=None):
        """Stop between a real unlink and the final journal write, like a killed process."""
        selection = {**self.selection, "ids": [run or self.run_id]}
        body = confirmation(self.purge.preview(selection))
        save = self.purge.journal.save

        def killed(record, state):
            if state == "purged":
                raise KeyboardInterrupt
            save(record, state)

        with (
            patch.object(self.purge.journal, "save", killed),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.purge.commit(body)
        return self.entry(run)

    def entry(self, run=None):
        run = run or self.run_id
        return next(r for r in self.purge.journal.records() if r["id"] == run)

    def close_missing(self, *extra, run=None, answer=None, code=0):
        out, err = io.StringIO(), io.StringIO()
        base = ["purge", run or self.run_id, "--volume", "Test", "--work-dir", str(self.home)]
        with (
            redirect_stdout(out),
            patch("sys.stderr", err),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch("builtins.input", side_effect=answer or (lambda s: s[s.index("MISSING") : -3])),
        ):
            result = main([*base, "--close-missing", *extra])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def refuse_missing(self, message, **options):
        record = self.entry()
        self.assertIn(message, self.close_missing("--apply", code=2, **options))
        self.assertEqual(self.entry(), record)
        self.assertEqual(record["state"], "purging")

    def test_missing_after_unlink_can_be_closed_without_another_removal(self):
        record = self.lose_file()
        self.assertEqual(record["state"], "purging")
        self.assertFalse((self.archive / record["purge"]["staged"]).exists())
        self.assertIn("--close-missing", self.preview()["blocked"][0]["error"])
        with self.assertRaisesRegex(Stale, "interrupted operations"):
            plans.freeze(self.db, self.home, "Test", 0)
        before = snapshot(self.root)
        self.assertIn(self.reference.name, self.close_missing())
        item = json.loads(self.close_missing("--json"))
        self.assertEqual(item["survivors"], [self.reference.name])
        self.close_missing("--apply", answer=lambda text: "yes", code=1)
        self.assertEqual(self.entry(), record)
        with patch("pyvidsort.purge.os.unlink", side_effect=AssertionError("removal")):
            self.close_missing("--apply")
        self.assertEqual(snapshot(self.root), before)
        closed = self.entry()
        self.assertEqual(closed["state"], "missing")
        self.assertNotIn("delta_bytes", closed["purge"])
        self.assertEqual(self.purge.journal.events()[self.run_id][-1]["state"], "missing")
        self.assertFalse(self.purge.listing()["entries"][0]["eligible"])
        self.assertTrue(self.preview()["blocked"])
        history = Cleanup(self.session, True).preview()["history"][0]
        self.assertEqual(history["state"], "missing")
        self.assertNotIn("ticket", history)
        self.assertIn("Only an interrupted purge", self.close_missing("--apply", code=2))
        # The volume accepts a plan for another copy, which still needs its own survivor.
        self.target.write_bytes(self.original)
        self.inventory()
        self.session = Session(self.db, self.home, self.result)
        self.session.mark(dict(self.body, key=next(iter(self.session.items)), choice="delete"))
        planned = plans.freeze(self.db, self.home, "Test", 0)[0]["recordings"]
        self.assertEqual([i["survivor"]["path"] for i in planned], [self.reference.name])

    def test_new_clip_with_the_number_of_a_missing_file(self):
        """The new clip is not the file of the entry, so the advice must stay the same."""
        info = self.stored.stat()
        self.lose_file()
        clip = self.root / "new.mp4"
        clip.write_bytes(b"another recording")
        # Linux drives reuse the number of a deleted file.
        stamp = [info.st_dev, info.st_ino, 17, clip.stat().st_mtime_ns, clip.stat().st_ctime_ns, 1]
        with self.db:
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions,metadata)
                SELECT root,?,generation,17,?,'[]','[]',metadata FROM clips WHERE path=?""",
                (clip.name, json.dumps(stamp), self.reference.name),
            )
        numbers = catalog.numbers
        with patch.object(
            catalog,
            "numbers",
            lambda path: (stamp[0], stamp[1]) if path == clip else numbers(path),
        ):
            self.assertIn("--close-missing", self.preview()["blocked"][0]["error"])
            self.close_missing("--apply")
        self.assertEqual(self.entry()["state"], "missing")

    def test_close_missing_refuses_a_file_that_was_moved(self):
        body = confirmation(self.preview())
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(self.purge.commit(body)["errors"])
        staged = self.archive / self.entry()["purge"]["staged"]
        self.refuse_missing("is present")
        moved = staged.rename(self.root / "rescued.mp4")
        self.refuse_missing("rescued.mp4")
        with patch.object(purge, "known_id", return_value=None):
            self.refuse_missing("rescued.mp4")
            # Another program can change the modification time of a moved file.
            stamp = moved.stat()
            os.utime(moved, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 10**9))
            self.refuse_missing("rescued.mp4")
            os.utime(moved, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        # A file outside the scanned folder is only visible through its file ID.
        moved = moved.rename(self.home.parent / "outside.mp4")
        with patch.object(purge, "known_id", return_value=True):
            self.refuse_missing("elsewhere on this drive")
        if sys.platform == "darwin":
            self.refuse_missing("elsewhere on this drive")
        moved.rename(self.stored)
        staged.write_bytes(b"other take")
        self.refuse_missing("is present")
        self.assertIn("conflicting", self.preview()["blocked"][0]["error"])
        staged.unlink()
        self.assertFalse(self.purge.commit(confirmation(self.preview()))["errors"])

    def test_close_missing_needs_the_original_folder(self):
        record = self.lose_file()
        detached = self.archive.rename(self.archive.with_name("detached"))
        self.refuse_missing("folder is missing")
        self.archive.mkdir()
        self.refuse_missing("replaced")
        manifest = (detached / "recovery.json").read_bytes()
        (self.archive / "recovery.json").write_bytes(manifest)
        self.refuse_missing("replaced")
        # An older entry has no folder ID. Its manifest must still match.
        record["purge"].pop("folder")
        self.purge.journal.save(record, "purging")
        (self.archive / "recovery.json").write_bytes(manifest.replace(b"edit.mp4", b"next.mp4"))
        self.refuse_missing("manifest")
        saved = json.loads(manifest)
        for changed in (
            {"id": saved["id"]},
            {k: v for k, v in saved.items() if k != "original"},
            {**saved, "extra": None},
            [saved],
        ):
            (self.archive / "recovery.json").write_text(json.dumps(changed))
            self.refuse_missing("manifest")
        (self.archive / "recovery.json").unlink()
        self.refuse_missing("manifest")
        self.archive.rmdir()
        detached.rename(self.archive)
        for name in ("late.keep", "copy.mp4"):
            extra = self.archive / name
            extra.touch()
            self.refuse_missing("Unexpected files or a hold")
            extra.unlink()
        self.close_missing("--apply")

    def test_close_missing_needs_the_drive_and_a_verified_survivor(self):
        self.lose_file()
        offline = self.root.rename(self.home.parent / "offline")
        self.refuse_missing("Drive offline or replaced")
        self.root.mkdir()
        self.refuse_missing("Drive offline or replaced")
        self.root.rmdir()
        offline.rename(self.root)
        self.reference.write_bytes(b"unrelated!")
        self.inventory_keeper()
        self.refuse_missing("No independent byte-identical survivor")
        self.reference.write_bytes(self.original)
        # A new file could reuse the lost file's inode on Linux. Keep the same one.
        aside = self.reference.rename(self.root / "aside.mp4")
        self.refuse_missing("No independent byte-identical survivor")
        aside.rename(self.reference)
        self.inventory_keeper()

        def change(text):
            self.reference.write_bytes(b"late write")
            return text[text.index("MISSING") : -3]

        self.refuse_missing("No independent byte-identical survivor", answer=change)
        self.assertTrue(
            self.purge.journal.events()[self.run_id][-1]["state"].startswith("close missing failed")
        )

    def test_close_missing_rechecks_after_confirmation(self):
        self.lose_file()

        def returned(text):
            self.stored.write_bytes(self.original)
            return text[text.index("MISSING") : -3]

        self.refuse_missing("is present", answer=returned)
        self.stored.unlink()
        with patch.object(purge, "TTL", 0):
            self.refuse_missing("expired")
        self.assertIn("one operation ID", self.close_missing("--goal-bytes", "1", code=2))
        self.assertIn("Unknown operation", self.close_missing(run="a" * 32, code=2))
        self.assertIn("interactive terminal", self.close_missing("--apply", "--json", code=2))

    def test_close_missing_for_a_trim_and_its_archived_edit(self):
        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        self.cleanup.commit(
            {"ticket": self.cleanup.preview()["history"][0]["ticket"], "confirm": "RESTORE"}
        )
        self.row["interval"] = [1, 3]
        self.inventory()
        with patch.object(quarantine, "render", render):
            first = self.quarantine()
        ticket = next(h for h in self.cleanup.preview()["history"] if h["id"] == first)["ticket"]
        self.cleanup.commit({"ticket": ticket, "confirm": "RESTORE"})
        self.assertEqual(self.lose_file(first)["purge"]["prior"], "restored")
        self.assertIn("'edit.mp4'", self.close_missing("--apply", run=first))
        self.inventory()
        with patch.object(quarantine, "render", render):
            second = self.quarantine()
        record = self.lose_file(second)
        edit = self.root / record["output"]
        aside = edit.rename(self.root / "aside.mp4")
        self.assertIn("unavailable", self.close_missing("--apply", run=second, code=2))
        aside.rename(edit)
        self.assertIn(edit.name, self.close_missing("--apply", run=second))
        self.assertEqual(self.entry(second)["purge"]["survivor"], edit.name)

    def trim(self):
        """Restore the clip of the fixture and quarantine it again with a generated edit."""

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        if self.entry()["state"] == "applied":
            self.undo(self.run_id)
        self.row["interval"] = [1, 3]
        self.inventory()
        with patch.object(quarantine, "render", render):
            return self.quarantine()

    def undo(self, run):
        ticket = next(h for h in self.cleanup.preview()["history"] if h["id"] == run)["ticket"]
        self.cleanup.commit({"ticket": ticket, "confirm": "RESTORE"})

    def check_roles(self, record, missing, survivors, kind):
        """Compare all output and the journal with those from before the roles were named."""
        run = record["id"]
        role, name = missing
        place = f"{quarantine.VAULT}/{run}/{record['purge']['staged']}"
        size = (record["edited"] if role == "archived edit" else record["original"])[2]
        item = json.loads(self.close_missing("--json", run=run))
        self.assertEqual(
            [item.pop("missing_role"), item.pop("missing_name"), item.pop("survivor_roles")],
            [role, name, [r for r, _ in survivors]],
        )
        searched, unread = item.pop("searched"), item.pop("unreadable_folders")
        old = {"id": run, "path": record["path"], "missing": place, "logical_bytes": size}
        self.assertEqual(item, {**old, "survivors": [path for _, path in survivors]})
        end = "." if role != "archived edit" else ". A cleanup generated it."
        first = f"  The missing file is the {role} {name!r}{end}"
        found = (
            "  No file with this ID is left on the drive"
            if searched == "filesystem"
            else "  Not found in the scanned folder. Locations outside it were not checked · "
            f"{unread} unreadable folders"
        )
        lines = [
            "Volume 'Test' · interrupted purge · nothing will be removed",
            f"{run} {record['path']!r}",
            first if role else "  The role of the missing file is not known.",
            f"  Missing {place!r} · {size} bytes",
            *(f"  Verified survivor {p!r} · {r or 'role not known'}" for r, p in survivors),
            found,
            "  This cannot prove that purge removed the file. No space is credited.",
        ]
        before, events = snapshot(self.root), self.purge.journal.events()[run]
        self.assertEqual(self.close_missing("--preview", run=run).splitlines(), lines)
        self.assertEqual((self.entry(run), self.purge.journal.events()[run]), (record, events))
        for reply, said in (("MISSING", "The phrase did not match"), ("", "Cancelled.")):
            text = self.close_missing("--apply", run=run, answer=[reply], code=1)
            self.assertIn(said, text.splitlines()[-1])
            self.assertEqual(self.entry(run), record)
        asked = []

        def answer(text):
            asked.append(text)
            return "MISSING " + run[:8]

        text = self.close_missing("--apply", run=run, answer=answer)
        lines.append("Recorded as missing. Rescan before planning more cleanup.")
        self.assertEqual(text.splitlines(), lines)
        self.assertEqual(asked, [f"End recovery for this file · type MISSING {run[:8]} > "])
        self.assertEqual(snapshot(self.root), before)
        closed = {**record["purge"], "survivor": survivors[0][1]}
        self.assertEqual(closed.get("kind"), kind)
        self.assertEqual(self.entry(run), {**record, "state": "missing", "purge": closed})
        states = [e["state"] for e in self.purge.journal.events()[run]]
        self.assertEqual(states, [*(e["state"] for e in events), "missing"])

    def test_close_missing_says_that_the_archived_edit_is_missing(self):
        run = self.trim()
        self.undo(run)
        record = self.lose_file(run)
        edit = f"edit.review-{run[:8]}.mp4"
        kept = [("restored original", self.target.name)]
        self.check_roles(record, ("archived edit", edit), kept, "restored original")

    def test_close_missing_names_a_restored_original_with_a_new_name(self):
        run = self.trim()
        self.target.write_bytes(b"other take")
        self.cleanup = Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)
        (record,) = [r for r in self.purge.journal.records() if r["id"] == run]
        quarantine.restore(
            self.session, record, self.purge.journal, lambda text: None, keep_both=True
        )
        self.target.unlink()
        record = self.lose_file(run)
        kept = [("restored original", f"edit.recovered-{run}.mp4")]
        self.check_roles(record, ("archived edit", record["output"]), kept, "restored original")

    def test_close_missing_names_the_whole_recording(self):
        kept = [("exact copy", self.reference.name)]
        missing = "whole recording", self.target.name
        self.check_roles(self.lose_file(), missing, kept, "exact copy")

    def test_close_missing_names_a_retained_edit_and_an_exact_original(self):
        for frozen in (False, True):
            with self.subTest(frozen=frozen):
                run = self.trim()
                record = self.entry(run)
                kept = [("retained edit", record["output"])]
                if frozen:
                    # A plan records an exact copy like this, also in recovery.json.
                    stamp = catalog.stamp(self.reference.stat())
                    record["survivor"] = {
                        "path": self.reference.name,
                        "stamp": stamp,
                        "sha256": record["original"][-1],
                        "bytes": len(self.original),
                        "allocated_bytes": 0,
                    }
                    self.save_entry(record)
                    kept.append(("exact original", self.reference.name))
                record = self.lose_file(run)
                missing = "original after a cut", self.target.name
                self.check_roles(record, missing, kept, "retained edit")
                # Start again with the same clip.
                (self.root / record["output"]).unlink()
                self.target.write_bytes(self.original)

    def save_entry(self, record):
        """Change an entry and its copy in the quarantine folder in the same way."""
        added = ("state", "purge", "restore_target", "stored_stamp")
        saved = {k: v for k, v in record.items() if k not in added}
        path = self.root / record["archive"] / "recovery.json"
        path.write_text(json.dumps(saved))
        self.purge.journal.save(record, record["state"])

    def test_close_missing_with_a_role_that_is_not_known(self):
        record = self.lose_file()
        for kind in ("retained edit", "new kind", None, [], {"a": 1}, 5):
            with self.subTest(kind=kind):
                record["purge"]["kind"] = kind
                self.save_entry(record)
                item = json.loads(self.close_missing("--json"))
                self.assertEqual(
                    [item["missing_role"], item["missing_name"], item["survivor_roles"]],
                    [None, None, [None]],
                )
        kept = [(None, self.reference.name)]
        self.check_roles(record, (None, None), kept, 5)

    def test_close_missing_of_an_lrf_without_its_recording(self):
        record = {"path": "a.LRF", "output": None, "purge": {"kind": "exact copy"}}
        found = purge.roles(record, "applied", ["b.LRF"])
        self.assertEqual((found["missing_role"], found["survivor_roles"]), (None, [None]))

    def test_close_missing_for_an_entry_of_an_earlier_version(self):
        record = self.lose_file()
        for name in ("whole", "last_copy", "companion", "survivor", "batch", "stamp"):
            record.pop(name, None)
        for name in ("kind", "folder", "stamp"):
            record["purge"].pop(name)
        self.save_entry(record)
        kept = [("exact copy", self.reference.name)]
        self.check_roles(record, ("whole recording", self.target.name), kept, None)

    def test_close_missing_of_a_damaged_entry_is_still_refused(self):
        record = self.lose_file()
        record["purge"]["prior"] = "unknown"
        self.purge.journal.save(record, "purging")
        for words in (["--preview"], ["--json"], ["--apply"]):
            text = self.close_missing(*words, code=2)
            self.assertIn("is damaged", text)
            self.assertNotIn("Traceback", text)

    def test_close_missing_escapes_names(self):
        record = self.lose_file()
        names = [f"{letter}\x1b[2J\u202e\nb.mp4" for letter in "ab"]
        record["path"] = names[0]
        self.save_entry(record)
        self.reference = self.reference.rename(self.root / names[1])
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?, stamp=? WHERE path='master.mp4'",
                (names[1], catalog.stamp(self.reference.stat())),
            )
        for words in (["--preview"], ["--json"]):
            text = self.close_missing(*words)
            self.assertTrue(text.replace("\n", "").isprintable(), text)
        item = json.loads(text)
        self.assertEqual([item["missing_name"], *item["survivors"]], names)
        text = self.close_missing()
        self.assertIn(f"The missing file is the whole recording {names[0]!r}.", text)
        self.assertIn(f"Verified survivor {names[1]!r} · exact copy", text)

    def test_hold_in_another_case_blocks_purge_of_both_files_of_a_trim(self):
        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        self.cleanup.commit(
            {"ticket": self.cleanup.preview()["history"][0]["ticket"], "confirm": "RESTORE"}
        )
        self.row["interval"] = [1, 3]
        self.inventory()
        with patch.object(quarantine, "render", render):
            run = self.quarantine()
        record = self.entry(run)
        keep = {**library.EMPTY, "choice": "keep"}
        for prior, path in (("applied", record["path"]), ("restored", record["output"])):
            with self.subTest(prior):
                other = path.upper()
                counts = (self.root / self.reference.name.upper()).exists()
                self.assertNotEqual(other, path)
                with library.connect(self.home) as db, db:
                    db.execute("DELETE FROM library")
                    place = "0" * 32, "Test", other, 1 if prior == "applied" else 2
                    library.write(db, *place, library.EMPTY, keep, prior, "decision")
                check = partial(purge.check_holds, self.session, record, prior, self.db)
                if counts:
                    self.assertRaisesRegex(Stale, "protects this path", check)
                elif prior == "applied":
                    check()

    def test_archived_edit_that_is_not_in_quarantine_any_more(self):
        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        def undo(uid):
            history = self.cleanup.preview()["history"]
            ticket = next(h for h in history if h["id"] == uid)["ticket"]
            self.cleanup.commit({"ticket": ticket, "confirm": "RESTORE"})

        undo(self.run_id)
        self.row["interval"] = [1, 3]
        self.inventory()
        with patch.object(quarantine, "render", render):
            run = self.quarantine()
        undo(run)
        (edit,) = (self.root / quarantine.VAULT / run).glob("*.mp4")
        edit.rename(self.home.parent / "aside.mp4")
        result = self.purge.preview({"ids": [run], "goal_bytes": 0})
        error = result["blocked"][0]["error"]
        self.assertIn("The archived edit of 'edit.mp4' is not in its quarantine folder", error)
        self.assertIn("The original is restored, and this entry blocks nothing.", error)
        # Nothing is blocked: the volume accepts another cleanup.
        self.inventory()
        with patch.object(quarantine, "render", render):
            self.assertNotEqual(self.quarantine(), run)

    def test_hold_file_and_older_journal(self):
        hold = self.archive / ".keep"
        hold.touch()
        self.assertTrue(self.preview()["blocked"])
        hold.unlink()
        record = self.purge.journal.records()[0]
        record.pop("decisions")
        self.purge.journal.save(record, "applied")
        self.assertTrue(self.preview()["blocked"])

    def test_late_hold_blocks_purge_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é") for f in ("NFC", "NFD"))
        (record,) = self.purge.journal.records()
        for clip, marker in ((composed, decomposed), (decomposed, composed)):
            with self.subTest(clip=ascii(clip)):
                accented = {**record, "path": clip + ".mp4"}
                with self.db:
                    self.db.execute(
                        "UPDATE clips SET path=? WHERE path<>?",
                        (accented["path"], self.reference.name),
                    )
                purge.check_holds(self.session, accented, "applied", self.db)
                hold = self.root / (marker + ".keep")
                hold.touch()
                with self.assertRaisesRegex(Stale, "former path"):
                    purge.check_holds(self.session, accented, "applied", self.db)
                hold.unlink()

    def test_sony_metadata_at_the_former_path_blocks_purge(self):
        (self.root / "edit2M01.XML").touch()
        (self.root / "editM02.XML").touch()
        self.assertFalse(self.preview()["blocked"])
        body = confirmation(self.preview())
        xml = self.root / "EDITm01.xml"
        xml.touch()
        self.assertTrue(self.purge.commit(body)["errors"])
        (blocked,) = self.preview()["blocked"]
        self.assertIn("former path", blocked["error"])
        self.assertEqual(self.stored.read_bytes(), self.original)
        xml.unlink()
        self.assertFalse(self.purge.commit(confirmation(self.preview()))["errors"])

    def test_late_sony_metadata_blocks_purge_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é") for f in ("NFC", "NFD"))
        (record,) = self.purge.journal.records()
        for clip, name in ((composed, decomposed), (decomposed, composed)):
            with self.subTest(clip=ascii(clip)):
                accented = {**record, "path": clip + ".mp4"}
                with self.db:
                    self.db.execute(
                        "UPDATE clips SET path=? WHERE path<>?",
                        (accented["path"], self.reference.name),
                    )
                purge.check_holds(self.session, accented, "applied", self.db)
                xml = self.root / (name + "M01.XML")
                xml.touch()
                with self.assertRaisesRegex(Stale, "former path"):
                    purge.check_holds(self.session, accented, "applied", self.db)
                xml.unlink()

    def test_late_bim_or_copied_metadata_blocks_purge_only_of_its_clip(self):
        (record,) = self.purge.journal.records()
        for clip, name, other in (
            ("C0001", "c0001R01.BIM", "C0001R02.BIM"),
            ("C0001 2", "C0001M01 2.XML", "C0001M01.XML"),
            ("C0001 copy", "C0001R01 copy.BIM", "C0001R01 copy 2.BIM"),
            ("C0001", "C0001M01.XML", "C0001M01 2.XML"),
            ("C0001", "c0001I01.PPN", "C0001I02.PPN"),
            ("C0001 2", "C0001I01 2.PPN", "C0001I01.PPN"),
            ("C0001", "C0001m02.KLV", "C0001M01.KLV"),
            ("C0001 copy", "C0001M02 copy.KLV", "C0001M02.KLV"),
        ):
            with self.subTest(clip=clip, name=name):
                moved = {**record, "path": clip + ".mp4"}
                with self.db:
                    self.db.execute(
                        "UPDATE clips SET path=? WHERE path<>?",
                        (moved["path"], self.reference.name),
                    )
                (self.root / other).touch()
                purge.check_holds(self.session, moved, "applied", self.db)
                (self.root / name).touch()
                with self.assertRaisesRegex(Stale, "former path"):
                    purge.check_holds(self.session, moved, "applied", self.db)
                (self.root / other).unlink()
                (self.root / name).unlink()

    def test_unavailable_moves_leave_purge_and_restore_recoverable(self):
        body = confirmation(self.preview())
        with patch.object(quarantine, "require_moves", side_effect=Stale("Review only")):
            self.assertTrue(self.purge.commit(body)["errors"])
            self.assertTrue(self.preview()["blocked"])
            ticket = self.cleanup.preview()["history"][0]["ticket"]
            with self.assertRaises(Stale):
                self.cleanup.commit({"ticket": ticket, "confirm": "RESTORE"})
        self.assertEqual(self.purge.listing()["entries"][0]["state"], "applied")
        self.assertEqual(self.stored.read_bytes(), self.original)

    def test_changed_drive_identity(self):
        body = confirmation(self.preview())
        offline = self.home.parent / "offline"
        self.root.rename(offline)
        self.root.mkdir()
        with self.assertRaises(Stale):
            self.purge.commit(body)
        self.assertTrue((offline / self.stored.relative_to(self.root)).is_file())

    def test_subset_and_stopping_after_failure(self):
        self.target = self.root / "second.mp4"
        self.target.write_bytes(self.original)
        self.row["path"] = self.target.name
        self.row["source"] = "original"
        self.inventory()
        second = self.quarantine()
        batch = self.purge.preview({"ids": [self.run_id, second], "goal_bytes": 0})
        self.assertEqual(len(batch["items"]), 2)
        self.assertEqual(self.preview()["logical_bytes"], 10)
        with self.assertRaises(Stale):
            self.purge.commit(confirmation(batch))
        batch = self.purge.preview({"ids": [self.run_id, second], "goal_bytes": 0})
        self.stored.write_bytes(b"tampered!!")
        result = self.purge.commit(confirmation(batch))
        self.assertEqual(result["not_attempted"], 1)
        self.assertEqual(result["logical_bytes"], 0)
        self.assertTrue((self.root / quarantine.VAULT / second / "original.mp4").exists())
        only_second = self.purge.preview({"ids": [second], "goal_bytes": 0})
        self.assertEqual(self.purge.commit(confirmation(only_second))["logical_bytes"], 10)
        self.assertTrue(self.stored.exists())

    def test_cli_preview_does_not_issue_an_approval(self):
        buf = io.StringIO()
        args = ["purge", self.run_id, "--work-dir", str(self.home), "--volume", "Test", "--json"]
        with redirect_stdout(buf):
            self.assertEqual(main([*args, "--preview"]), 0)
        result = json.loads(buf.getvalue())
        self.assertNotIn("ticket", result)
        self.assertNotIn("phrase", result)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([*args, "--apply"]), 2)
        self.assertTrue(self.stored.exists())

    def test_cli_tty_needs_fresh_phrase(self):
        args = ["purge", self.run_id, "--work-dir", str(self.home), "--volume", "Test", "--apply"]
        with (
            redirect_stdout(io.StringIO()),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value="yes"),
            patch("sys.stderr", new=io.StringIO()),
        ):
            self.assertEqual(main(args), 2)
        self.assertTrue(self.stored.exists())
        with (
            redirect_stdout(io.StringIO()),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", side_effect=lambda text: text.split("type ")[1].split(" >")[0]),
        ):
            self.assertEqual(main(args), 0)
        self.assertFalse(self.stored.exists())
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_changed_survivor_during_staging_blocks_unlink(self):
        body = confirmation(self.preview())
        move = quarantine.move

        def changed(*args):
            move(*args)
            self.reference.write_bytes(b"changed")

        with patch.object(quarantine, "move", changed):
            self.assertTrue(self.purge.commit(body)["errors"])
        entry = self.purge.listing()["entries"][0]
        self.assertEqual((self.archive / entry["purge"]["staged"]).read_bytes(), self.original)
        self.assertTrue(self.preview()["blocked"])

    def test_server_requires_separate_mode(self):
        self.launch(allow_cleanup=True)
        headers = {**self.auth, "Origin": self.server.origin, "Content-Type": "application/json"}
        self.assertEqual(
            self.request("/api/purge/preview", headers, json.dumps(self.selection), "POST")[0], 403
        )
        self.assertTrue(self.stored.exists())

    def test_local_api_confirmation_and_replay(self):
        self.launch(allow_purge=True)
        headers = {**self.auth, "Content-Type": "application/json"}
        path = "/api/purge/preview"
        self.assertEqual(self.request(path, headers, json.dumps(self.selection), "POST")[0], 403)
        headers["Origin"] = self.server.origin
        p = json.loads(self.request(path, headers, json.dumps(self.selection), "POST")[2])
        body = json.dumps(confirmation(p))
        self.assertEqual(self.request("/api/purge/confirm", headers, body, "POST")[0], 200)
        self.assertFalse(self.stored.exists())
        self.assertEqual(self.request("/api/purge/confirm", headers, body, "POST")[0], 409)
