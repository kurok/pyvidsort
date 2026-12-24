"""Two cleanups must never strand every exact copy in quarantine."""

import json
import os
import shutil
from unittest.mock import patch

from pyvidsort import catalog, library, plans, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.purge import Purge
from pyvidsort.resources import Budget, BudgetReached
from pyvidsort.review import Session, Stale
from tests.test_purge import confirmation, interrupt_final_check
from tests.test_web import ReviewFixture


class SurvivorTests(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.original = self.target.read_bytes()
        self.reference.write_bytes(self.original)
        self.inventory()
        with self.db:
            self.db.execute("UPDATE clips SET protections='[]'")

    def third(self):
        path = self.root / "third.mp4"
        shutil.copyfile(self.target if self.target.exists() else self.reference, path)
        with self.db:
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions,metadata)
                SELECT root,?,generation,size,?,protections,companions,metadata FROM clips WHERE path=?""",
                (path.name, catalog.stamp(path.stat()), self.reference.name),
            )
        return path

    def queue(self, path, interval=(0, 7)):
        row = {
            "rank": 1,
            "kind": "hold",
            "source": "original",
            "path": path.name,
            "interval": list(interval),
        }
        session = Session(self.db, self.home, dict(self.result, queue=[row]))
        session.mark(dict(self.body, key=next(iter(session.items)), choice="delete"))
        return Cleanup(session, enabled=True)

    def move(self, service):
        item = service.preview()["files"][0]
        service.commit({"ticket": item["ticket"], "confirm": "APPLY"})
        return item["id"]

    def freeze(self, **kw):
        return plans.freeze(self.db, self.home, "Test", 0, **kw)

    def frozen_move(self, pair=False):
        if pair:
            other = self.reference.with_suffix(".LRF")
            shutil.copyfile(self.proxy, other)
            with self.db:
                self.db.execute(
                    "UPDATE clips SET lrf=? WHERE path=?",
                    (
                        json.dumps({"path": other.name, "stamp": catalog.stamp(other.stat())}),
                        self.reference.name,
                    ),
                )
            # Paired quarantine needs a whole-clip rejection without segment cuts.
            with library.connect(self.home) as review:
                item = next(
                    i for i in library.records(self.db, review) if i["path"] == self.target.name
                )
                library.save(
                    self.db,
                    self.home,
                    review,
                    [(item, library.edit(item, {"choice": "reject"}))],
                    "test",
                )
        else:
            self.queue(self.target)
        plan, session, pending = self.freeze(with_lrf=pair)
        self.assertEqual(pending[0]["survivor"]["path"], self.reference.name)
        self.assertFalse(plans.apply(self.db, session, pending, plan)["errors"])
        return pending[0]

    def restore(self, uid):
        service = Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)
        entry = next(r for r in service.preview()["history"] if r["id"] == uid)
        service.commit({"ticket": entry["ticket"], "confirm": "RESTORE"})

    def reject_reference(self):
        with library.connect(self.home) as review:
            item = next(
                i for i in library.records(self.db, review) if i["path"] == self.reference.name
            )
            library.save(
                self.db,
                self.home,
                review,
                [(item, library.edit(item, {"choice": "reject"}))],
                "test",
            )

    def test_quick_purge_requires_a_nonrejected_survivor(self):
        self.reject_reference()
        uid = self.move(self.queue(self.target))
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        preview = purge.preview({"ids": [uid], "goal_bytes": 0})
        self.assertTrue(preview["blocked"])
        self.assertNotIn("ticket", preview)
        self.restore(uid)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_quick_purge_skips_rejected_peer_and_verifies_another(self):
        third = self.third()
        self.reject_reference()
        uid = self.move(self.queue(self.target))
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        preview = purge.preview({"ids": [uid], "goal_bytes": 0})
        self.assertEqual(preview["items"][0]["survivor"], third.name)
        self.assertFalse(purge.commit(confirmation(preview))["errors"])
        self.assertEqual(third.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_rejected_after_staging_requires_new_survivor_approval(self):
        third = self.third()
        uid = self.move(self.queue(self.target))
        # Model a completed rescan after the first recording left the live folder.
        with self.db:
            self.db.execute("DELETE FROM clips WHERE path=?", (self.target.name,))
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        selection = {"ids": [uid], "goal_bytes": 0}
        self.assertEqual(purge.preview(selection)["items"][0]["survivor"], self.reference.name)
        interrupt_final_check(self, purge, uid, self.reject_reference)
        self.assertEqual(purge.preview(selection)["items"][0]["survivor"], third.name)
        self.restore(uid)
        self.assertEqual(self.target.read_bytes(), self.original)

    def late_pair_change(self, change, *, after_master=False):
        entry = self.frozen_move(pair=True)
        pair = entry["paired_lrf"]
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        if after_master:
            ticket = confirmation(service.preview({"ids": [entry["id"]], "goal_bytes": 0}))
            self.assertFalse(service.commit(ticket)["errors"])
        member = pair if after_master else entry
        archive = self.root / member["archive"]
        staged = interrupt_final_check(
            self, service, member["id"], lambda: change(self.root / pair["archive"])
        )
        expected = b"preview" if after_master else self.original
        self.assertEqual((archive.parent / staged).read_bytes(), expected)
        self.restore(member["id"])
        restored = self.proxy if after_master else self.target
        self.assertEqual(restored.read_bytes(), expected)

    def test_lrf_keeper_changed_during_final_master_checks(self):
        keeper = self.reference.with_suffix(".LRF")
        self.late_pair_change(lambda _: keeper.write_bytes(b"changed"))
        self.assertEqual(keeper.read_bytes(), b"changed")

    def test_master_keeper_changed_during_final_lrf_checks(self):
        self.late_pair_change(
            lambda _: self.reference.write_bytes(b"012345678x"), after_master=True
        )
        self.assertEqual(self.reference.read_bytes(), b"012345678x")

    def test_master_rejected_during_final_lrf_checks(self):
        third = self.third()

        def reject(_):
            with self.db:
                self.db.execute("DELETE FROM clips WHERE path=?", (self.target.name,))
            self.reject_reference()

        self.late_pair_change(reject, after_master=True)
        self.assertEqual(third.read_bytes(), self.original)

    def test_new_clip_with_the_number_of_the_purged_master(self):
        entry = self.frozen_move(pair=True)
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        ticket = confirmation(service.preview({"ids": [entry["id"]], "goal_bytes": 0}))
        self.assertFalse(service.commit(ticket)["errors"])
        # Linux drives reuse the number of a deleted file. A copy can also keep its time.
        with self.db:
            self.db.execute("UPDATE clips SET path='new.mp4' WHERE path=?", (self.target.name,))
        selection = {"ids": [entry["paired_lrf"]["id"]], "goal_bytes": 0}
        preview = service.preview(selection)
        self.assertEqual(preview["blocked"], [])
        self.assertFalse(service.commit(confirmation(preview))["errors"])

    def test_paired_hold_during_final_master_checks(self):
        self.late_pair_change(lambda archive: (archive.parent / ".protect").touch())

    def test_paired_archive_moved_during_final_master_checks(self):
        moved = self.root / "moved.LRF"
        self.late_pair_change(lambda archive: archive.rename(moved))
        self.assertEqual(moved.read_bytes(), b"preview")

    def test_frozen_keeper_cannot_become_a_second_isolation(self):
        entry = self.frozen_move()
        service = self.queue(self.reference)
        with patch.object(
            quarantine,
            "fingerprint",
            side_effect=AssertionError("pinned path needs no payload read"),
        ):
            self.assertTrue(service.preview()["blocked"])
            with self.assertRaisesRegex(Stale, "survivor"):
                self.freeze()
        self.restore(entry["id"])
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertTrue(service.preview()["files"])

    def test_pinned_keeper_cannot_be_trimmed_even_with_a_third_copy(self):
        entry = self.frozen_move()
        self.third()
        self.assertTrue(self.queue(self.reference, (1, 3)).preview()["blocked"])
        with self.assertRaisesRegex(Stale, "survivor"):
            self.freeze()
        self.restore(entry["id"])

    def test_paired_master_stays_pinned_until_lrf_recovery(self):
        entry = self.frozen_move(pair=True)
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        approved = confirmation(purge.preview({"ids": [entry["id"]], "goal_bytes": 0}))
        self.assertFalse(purge.commit(approved)["errors"])
        service = self.queue(self.reference)
        self.assertTrue(service.preview()["blocked"])
        self.restore(entry["paired_lrf"]["id"])
        self.assertTrue(service.preview()["files"])
        self.assertEqual(self.proxy.read_bytes(), b"preview")

    def test_second_ticket_cannot_move_the_only_remaining_original(self):
        later = self.queue(self.reference)
        ticket = later.preview()["files"][0]["ticket"]
        first = self.move(self.queue(self.target))
        before = list((self.root / quarantine.VAULT).iterdir())
        with self.assertRaisesRegex(Stale, "survivor"):
            later.commit({"ticket": ticket, "confirm": "APPLY"})
        self.assertEqual(before, list((self.root / quarantine.VAULT).iterdir()))
        self.assertTrue(later.preview()["blocked"])
        with self.assertRaisesRegex(Stale, "survivor"):
            self.freeze()
        self.restore(first)
        self.assertEqual(self.target.read_bytes(), self.reference.read_bytes())

    def test_same_length_different_content_needs_no_survivor(self):
        self.move(self.queue(self.target))
        self.reference.write_bytes(b"9876543210")
        with self.db:
            self.db.execute(
                "UPDATE clips SET stamp=? WHERE path=?",
                (catalog.stamp(self.reference.stat()), self.reference.name),
            )
        self.assertTrue(self.queue(self.reference).preview()["files"])
        self.assertTrue(self.freeze()[2][0]["last_copy"])

    def test_unpinned_collision_consumes_budget_and_checks_third_copy(self):
        third = self.third()
        self.move(self.queue(self.target))
        service = self.queue(self.reference)
        with self.assertRaises(BudgetReached):
            service.preview_locked(budget=Budget(self.home, max_bytes=0))
        budget = Budget(self.home, max_bytes=20)
        item = service.preview_locked(budget=budget)["files"][0]
        self.assertEqual(budget.read_bytes, 20)
        self.assertEqual(item["survivor"], third.name)
        third.write_bytes(b"9876543210")
        with self.assertRaises((OSError, Stale)):
            service.commit({"ticket": item["ticket"], "confirm": "APPLY"})
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_equal_trims_need_an_independent_original(self):
        self.queue(self.target, (1, 2))
        self.queue(self.reference, (2, 3))
        with self.assertRaisesRegex(Stale, "survivor"):
            self.freeze()
        other = self.third()
        pending = self.freeze()[2]
        self.assertEqual([r["survivor"]["path"] for r in pending], [other.name, other.name])

    def test_other_length_skips_payload_checks(self):
        self.move(self.queue(self.target))
        self.reference.write_bytes(b"a different size")
        with self.db:
            self.db.execute(
                "UPDATE clips SET stamp=?,size=? WHERE path=?",
                (
                    catalog.stamp(self.reference.stat()),
                    self.reference.stat().st_size,
                    self.reference.name,
                ),
            )
        service = self.queue(self.reference)
        with patch.object(
            quarantine, "fingerprint", side_effect=AssertionError("unnecessary read")
        ):
            self.assertTrue(service.preview_locked(budget=Budget(self.home, max_bytes=0))["files"])

    def test_renaming_the_pinned_file_cannot_release_it(self):
        self.frozen_move()
        renamed = self.reference.rename(self.root / "moved.mp4")
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?,stamp=? WHERE path=?",
                (renamed.name, catalog.stamp(renamed.stat()), self.reference.name),
            )
        self.assertTrue(self.queue(renamed).preview()["blocked"])
        self.assertEqual(renamed.read_bytes(), self.original)

    def test_trim_purge_needs_both_the_edit_and_an_exact_original(self):
        third = self.third()
        self.move(self.queue(self.target))
        second = self.queue(self.reference, (1, 3))

        # Isolate the journal checks. Real encoding is covered by the benchmark.
        def render(src, dest, *args):
            dest.write(b"edit")
            dest.flush()

        with patch.object(quarantine, "render", render):
            uid = self.move(second)
        selection = {"ids": [uid], "goal_bytes": 0}
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        preview = service.preview(selection)
        self.assertEqual(preview["items"][0]["exact_original"], third.name)
        self.assertEqual(preview["items"][0]["kind"], "retained edit")
        self.assertIsNotNone(preview["items"][0]["ack"])
        approval = confirmation(preview)
        move = quarantine.move

        def swap(*args):
            move(*args)
            third.write_bytes(b"replacement")

        with patch.object(quarantine, "move", swap):
            result = service.commit(approval)
        self.assertTrue(result["errors"])
        self.assertEqual(result["logical_bytes"], 0)
        self.assertTrue(service.preview(selection)["blocked"])
        self.restore(uid)
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertEqual(third.read_bytes(), b"replacement")

    def test_trim_purge_syncs_the_edit_and_the_exact_original(self):
        third = self.third()
        self.move(self.queue(self.target))

        def render(src, dest, *args):
            dest.write(b"edit")
            dest.flush()

        with patch.object(quarantine, "render", render):
            uid = self.move(self.queue(self.reference, (1, 3)))
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        preview = service.preview({"ids": [uid], "goal_bytes": 0})
        kept = [self.root / preview["items"][0]["survivor"], third, self.root]
        real, synced = os.fsync, set()

        def fsync(fd):
            synced.add(os.fstat(fd).st_ino)
            real(fd)

        unlink, checked = os.unlink, []

        def removed(name, *args, **kw):
            if str(name).startswith(".purge-"):
                checked.append({path.stat().st_ino for path in kept} - synced)
            unlink(name, *args, **kw)

        move = quarantine.move

        def moved(*args):
            result = move(*args)
            synced.clear()
            return result

        with (
            patch.object(os, "fsync", fsync),
            patch.object(os, "unlink", removed),
            patch.object(quarantine, "move", moved),
        ):
            self.assertFalse(service.commit(confirmation(preview))["errors"])
        self.assertEqual(checked, [set()])

    def test_release_after_confirmed_duplicate_purge(self):
        entry = self.frozen_move()
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        approved = confirmation(purge.preview({"ids": [entry["id"]], "goal_bytes": 0}))
        self.assertFalse(purge.commit(approved)["errors"])
        self.assertTrue(self.queue(self.reference, (1, 3)).preview()["files"])
        self.assertEqual(self.reference.read_bytes(), self.original)
