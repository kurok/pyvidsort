"""Saved intervals must survive a change of queue and a restart."""

import io
import json
import os
from contextlib import redirect_stdout
from unittest.mock import patch

from pyvidsort import catalog, library, plans, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import Session, Stale
from tests.test_purge import confirmation, interrupt_final_check
from tests.test_web import ReviewFixture


class SavedHoldTests(ReviewFixture):
    def queue(self, interval, *, reverse=False):
        row = dict(self.row, interval=interval, kind="quality")
        row.pop("reference")
        if reverse:
            with self.db:
                self.db.execute("UPDATE clips SET protections='[]'")
            row.update(
                path=self.reference.name,
                source="original",
                kind="repeat",
                reference={"path": self.target.name, "source": "original", "interval": [2, 4]},
            )
        return Session(self.db, self.home, dict(self.result, queue=[row]))

    def mark(self, session, choice, revision=0):
        return session.mark(
            dict(self.body, key=next(iter(session.items)), choice=choice, revision=revision)
        )

    def deletion(self, interval=(0, 7)):
        session = self.queue(list(interval))
        self.mark(session, "delete")
        return Cleanup(session, enabled=True)

    def test_hidden_keep_blocks_preview_and_frozen_plan(self):
        self.session.mark(self.body)
        service = self.deletion()
        result = service.preview()
        self.assertEqual(result["files"], [])
        self.assertIn("Keep", result["blocked"][0]["reason"])
        self.assertEqual(result["potential_bytes"], 0)
        with self.assertRaises(Stale):
            plans.freeze(self.db, self.home, "Test", 0)
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def test_keep_after_preview_consumes_ticket_before_any_staging(self):
        service = self.deletion()
        ticket = service.preview()["files"][0]["ticket"]
        request = {"ticket": ticket, "confirm": "APPLY"}
        self.session.mark(self.body)
        with self.assertRaisesRegex(Stale, "Keep"):
            service.commit(request)
        self.mark(self.session, None, 1)
        with self.assertRaisesRegex(Stale, "Confirmation invalid"):
            service.commit(request)
        self.assertTrue(service.preview()["files"])
        self.assertFalse((self.root / quarantine.VAULT).exists())
        self.assertFalse(service.journal.records())

    def test_prior_comparison_protects_its_other_side(self):
        previous = self.queue([0, 2], reverse=True)
        self.mark(previous, "delete")
        service = self.deletion((3, 5))
        self.assertIn("reference", service.preview()["blocked"][0]["reason"])
        self.mark(previous, None, 1)
        self.assertEqual(service.preview()["files"][0]["cuts"], [[3, 5]])

    def test_disjoint_keep_and_hidden_delete_never_expand_current_cut(self):
        self.session.mark(self.body)
        self.mark(self.queue([4, 5]), "delete")
        result = self.deletion((3.5, 4)).preview()
        self.assertEqual(result["files"][0]["cuts"], [[3.5, 4]])
        self.assertEqual(result["files"][0]["retain"], [[0, 3.5], [4, 7]])

    def test_same_path_different_recording_does_not_inherit_mark(self):
        self.session.mark(self.body)
        self.target.rename(self.root / "old.mp4")
        self.target.write_bytes(b"new recording")
        self.inventory()
        self.assertTrue(self.deletion().preview()["files"])

    def test_protection_survives_rename_and_rescan(self):
        self.session.mark(self.body)
        moved = self.root / "away.mp4"
        self.target.rename(moved)
        moved.rename(self.target)
        self.inventory()
        service = self.deletion()
        self.assertTrue(service.preview()["blocked"])
        with self.assertRaises(Stale):
            plans.freeze(self.db, self.home, "Test", 0)

    def test_second_name_after_preview_blocks_both_planners(self):
        service = self.deletion()
        ticket = service.preview()["files"][0]["ticket"]
        catalog.begin(self.db, "Alias", self.root, False)
        self.assertTrue(service.preview()["blocked"])
        with self.assertRaisesRegex(Stale, "ambiguous"):
            service.commit({"ticket": ticket, "confirm": "APPLY"})
        with self.assertRaisesRegex(Stale, "ambiguous"):
            plans.freeze(self.db, self.home, "Test", 0)
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def test_only_overlapping_registered_folders_block_a_target(self):
        nested = self.root / "card"
        nested.mkdir()
        self.target.rename(nested / self.target.name)
        self.row.update(path="card/edit.mp4", source="original")
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?,stamp=?,lrf=NULL WHERE path=?",
                (
                    self.row["path"],
                    catalog.stamp((nested / self.target.name).stat()),
                    self.target.name,
                ),
            )
        service = self.deletion()
        subfolder = self.root / "other"
        subfolder.mkdir()
        catalog.begin(self.db, "Sibling", subfolder, False)
        self.assertTrue(service.preview()["files"])
        catalog.begin(self.db, "Nested", nested, False)
        self.assertTrue(service.preview()["blocked"])
        self.assertTrue((nested / self.target.name).exists())

    def test_another_spelling_of_an_overlapping_folder_blocks_cleanup(self):
        # A link gives the same folder a second path, like another case or a firmlink on macOS.
        parent = self.home.parent
        (parent / "again").symlink_to(parent, target_is_directory=True)
        sibling = parent / "media2"
        sibling.mkdir()
        service = self.deletion()
        ticket = service.preview()["files"][0]["ticket"]
        catalog.begin(self.db, "Sibling", parent / "again" / sibling.name, False)
        self.assertTrue(service.preview()["files"])
        gone = parent / "gone"
        gone.mkdir()
        catalog.begin(self.db, "Gone", gone, False)
        gone.rmdir()
        self.assertTrue(service.preview()["files"])
        catalog.begin(self.db, "Parent", parent / "again", False)
        self.assertTrue(service.preview()["blocked"])
        with self.assertRaisesRegex(Stale, "ambiguous"):
            service.commit({"ticket": ticket, "confirm": "APPLY"})
        with self.assertRaisesRegex(Stale, "ambiguous"):
            plans.freeze(self.db, self.home, "Test", 0)
        self.assertTrue(self.target.exists())

    def test_replaced_or_renamed_folder_still_blocks_cleanup(self):
        nested = self.root / "card"
        nested.mkdir()
        self.target.rename(nested / self.target.name)
        self.row.update(path="card/edit.mp4", source="original")
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?,stamp=?,lrf=NULL WHERE path=?",
                (
                    self.row["path"],
                    catalog.stamp((nested / self.target.name).stat()),
                    self.target.name,
                ),
            )
        service = self.deletion()
        self.assertTrue(service.preview()["files"])
        parent = self.home.parent
        (parent / "again").symlink_to(parent, target_is_directory=True)
        elsewhere = parent / "elsewhere"
        elsewhere.mkdir()
        spelled = parent / "again" / self.root.name / "card"
        for path, inode in (
            (spelled, elsewhere.stat().st_ino),
            (elsewhere, nested.stat().st_ino),
        ):
            with self.subTest(path=path.name):
                with self.db:
                    self.db.execute("DELETE FROM roots WHERE name='Nested'")
                catalog.begin(self.db, "Nested", path, False)
                with self.db:
                    self.db.execute("UPDATE roots SET inode=? WHERE name='Nested'", (str(inode),))
                    self.db.execute(
                        """INSERT OR REPLACE INTO clips
                        (root,path,generation,size,stamp,protections,companions)
                        SELECT 'Nested','edit.mp4',1,size,stamp,'[]','[]' FROM clips
                        WHERE root='Test' AND path='card/edit.mp4'"""
                    )
                self.assertTrue(service.preview()["blocked"])
                if path != elsewhere:
                    continue
                # Another drive can reuse both numbers. Its own recordings do not match.
                stamp = json.loads(catalog.stamp((nested / self.target.name).stat()))
                for name, changed, blocked in (
                    ("edit.mp4", [*stamp[:2], 1, 1, 1, 1], True),
                    ("other.mp4", stamp, True),
                    ("other.mp4", [*stamp[:2], 1, 1, 1, 1], False),
                    ("edit.mp4", [stamp[0], stamp[1] + 1, *stamp[2:]], False),
                ):
                    with self.db:
                        self.db.execute(
                            "UPDATE clips SET path=?,stamp=? WHERE root='Nested'",
                            (name, json.dumps(changed)),
                        )
                    self.assertEqual(bool(service.preview()["blocked"]), blocked, name)
        self.assertTrue((nested / self.target.name).exists())

    def test_volume_with_an_old_device_number_still_blocks_cleanup(self):
        nested = self.root / "card"
        nested.mkdir()
        self.target.rename(nested / self.target.name)
        self.row.update(path="card/edit.mp4", source="original")
        stamp = catalog.stamp((nested / self.target.name).stat())
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?,stamp=?,lrf=NULL WHERE path=?",
                (self.row["path"], stamp, self.target.name),
            )
        service = self.deletion()
        catalog.begin(self.db, "Nested", nested, False)
        old = json.loads(stamp)
        old[0] += 1
        other = [old[0], old[1] + 1, *old[2:]]
        # Another card with the same layout gives this clip the same number and name.
        twin = [*old[:2], old[2] + 1, old[3] + 1, *old[4:]]
        inode = nested.stat().st_ino
        # No file has the highest number. The next one can belong to the clip itself.
        no_folder = 2**64 - 1
        sibling = self.root / "sibling"
        sibling.mkdir()
        missing = self.root / "missing"
        for number, recorded, path, blocked in (
            (inode, old, nested, True),
            (no_folder, old, nested, True),
            (inode, old, missing, True),
            (inode, old, sibling, True),
            (inode, None, nested, False),
            (inode, other, nested, False),
            (inode, twin, nested, False),
            (inode, twin, missing, False),
            (no_folder, old, missing, False),
            (no_folder, old, sibling, False),
        ):
            with self.subTest(same=number == inode, recorded=recorded, path=path.name):
                with self.db:
                    self.db.execute(
                        "UPDATE roots SET device=?,inode=?,path=? WHERE name='Nested'",
                        (old[0], str(number), str(path)),
                    )
                    self.db.execute("DELETE FROM clips WHERE root='Nested'")
                    if recorded:
                        self.db.execute(
                            """INSERT INTO clips
                            (root,path,generation,size,stamp,protections,companions)
                            VALUES('Nested','edit.mp4',1,10,?,'[]','[]')""",
                            (json.dumps(recorded),),
                        )
                self.assertEqual(bool(service.preview()["blocked"]), blocked)

    def returned_drive(self, folder, path):
        """Save a volume with an old device number, an edited clip and one more recording."""
        folder.mkdir(parents=True)
        self.target.rename(folder / self.target.name)
        self.row.update(
            path=str((folder / self.target.name).relative_to(self.root)), source="original"
        )
        stamp = catalog.stamp((folder / self.target.name).stat())
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?,stamp=?,lrf=NULL WHERE path=?",
                (self.row["path"], stamp, self.target.name),
            )
        service = self.deletion()
        catalog.begin(self.db, "Nested", folder, False)
        with self.db:
            self.db.execute(
                "UPDATE roots SET device=device+1,path=? WHERE name='Nested'", (str(path),)
            )
        return service, json.loads(stamp)

    def record(self, name, stamp):
        with self.db:
            self.db.execute(
                """INSERT OR REPLACE INTO clips
                (root,path,generation,size,stamp,protections,companions)
                VALUES('Nested',?,1,10,?,'[]','[]')""",
                (name, json.dumps(stamp)),
            )

    def test_original_folder_below_the_saved_path_blocks_cleanup(self):
        card = self.root / "card"
        folder = card / "2024"
        service, stamp = self.returned_drive(folder, card)
        neighbor = folder / "other.mp4"
        neighbor.write_bytes(b"other")
        self.record("edit.mp4", [*stamp[:3], stamp[3] + 1, *stamp[4:]])
        self.assertTrue(service.preview()["files"])
        self.record("other.mp4", json.loads(catalog.stamp(neighbor.stat())))
        self.assertTrue(service.preview()["blocked"])

    def test_connected_original_does_not_block_its_copy(self):
        original = self.root / "original"
        original.mkdir()
        service, stamp = self.returned_drive(self.root / "card", original)
        self.record("edit.mp4", stamp)
        kept = original / "other.mp4"
        kept.write_bytes(b"other")
        self.record("other.mp4", json.loads(catalog.stamp(kept.stat())))
        self.assertTrue(service.preview()["blocked"])

        # Pretend that the other folder is on its own drive, with equal numbers.
        saved = self.db.execute("SELECT device,inode FROM roots WHERE name='Nested'").fetchone()
        real = catalog.numbers

        def numbers(path):
            return (saved[0], int(saved[1])) if path == original else real(path)

        with patch.object(catalog, "numbers", numbers):
            self.assertTrue(service.preview()["files"])
            # A copy can take the old place. Only its change time is different.
            info = kept.stat()
            kept.chmod(0o600)
            os.utime(kept, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertTrue(service.preview()["blocked"])
            # Equal numbers and times do not make files of different sizes the same recording.
            state = json.loads(catalog.stamp(kept.stat()))
            self.record("other.mp4", [*state[:2], state[2] + 1, *state[3:]])
            self.assertTrue(service.preview()["blocked"])
            self.record("other.mp4", state)
            self.assertTrue(service.preview()["files"])
            # Another card does not hold the recordings.
            kept.write_bytes(b"changed")
            self.assertTrue(service.preview()["blocked"])

    def test_any_unchanged_recording_identifies_a_renamed_folder(self):
        nested = self.root / "card"
        nested.mkdir()
        self.target.rename(nested / self.target.name)
        self.row.update(path="card/edit.mp4", source="original")
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?,stamp=?,lrf=NULL WHERE path=?",
                (
                    self.row["path"],
                    catalog.stamp((nested / self.target.name).stat()),
                    self.target.name,
                ),
            )
        neighbor = nested / "sub" / "other.mp4"
        neighbor.parent.mkdir()
        neighbor.write_bytes(b"other")
        service = self.deletion()
        ticket = service.preview()["files"][0]["ticket"]
        catalog.begin(self.db, "Nested", nested, False)
        with self.db:
            self.db.execute("UPDATE roots SET path='/missing/card' WHERE name='Nested'")
        # The target was replaced after the nested scan, so only the neighbor is known there.
        self.assertTrue(service.preview()["files"])
        with self.db:
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                VALUES('Nested','sub/other.mp4',1,5,?,'[]','[]')""",
                (catalog.stamp(neighbor.stat()),),
            )
        with self.assertRaisesRegex(Stale, "ambiguous"):
            service.commit({"ticket": ticket, "confirm": "APPLY"})
        neighbor.write_bytes(b"changed")
        self.assertTrue(service.preview()["files"])

    def test_recording_with_another_size_does_not_identify_a_folder(self):
        card = self.root / "card"
        service, _ = self.returned_drive(card, self.root / "missing")
        neighbor = card / "other.mp4"
        neighbor.write_bytes(b"other")
        before = neighbor.stat()
        self.record("other.mp4", json.loads(catalog.stamp(before)))
        self.assertIn("ambiguous", service.preview()["blocked"][0]["reason"])
        # An edit in place can keep the file number and the modification time.
        neighbor.write_bytes(b"longer")
        os.utime(neighbor, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = neighbor.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertTrue(service.preview()["files"])

    def test_root_with_the_same_numbers_blocks_under_an_unrelated_path(self):
        service = self.deletion()
        catalog.begin(self.db, "Alias", self.root, False)
        with self.db:
            self.db.execute("UPDATE roots SET path='/missing' WHERE name='Alias'")
        self.assertTrue(service.preview()["blocked"])

    def test_lrf_recorded_by_another_volume_blocks_a_cut(self):
        service = self.deletion()
        catalog.begin(self.db, "Nested", self.home, False)
        # The clip has another name there, so only the LRF shows that it is the same.
        self.record("card/other.mp4", [1, 2, 3, 4, 5, 1])
        self.assertTrue(service.preview()["files"])
        lrf = {"path": "card/edit.LRF", "stamp": catalog.stamp(self.proxy.stat())}
        with self.db:
            self.db.execute("UPDATE clips SET lrf=? WHERE root='Nested'", (json.dumps(lrf),))
        self.assertIn("'Nested'", service.preview()["blocked"][0]["reason"])

    def test_volume_with_an_old_device_number_blocks_purge(self):
        recovery, selection, _ = self.archived()
        purge = Purge(recovery)
        permit = confirmation(purge.preview(selection))
        catalog.begin(self.db, "Alias", self.root, False)
        with self.db:
            self.db.execute("UPDATE roots SET device=device+1 WHERE name='Alias'")
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                SELECT 'Alias',path,1,size,stamp,'[]','[]' FROM clips
                WHERE root='Test' AND path=?""",
                (self.target.name,),
            )
        self.assertTrue(purge.commit(permit)["errors"])
        self.assertNotIn("ticket", purge.preview(selection))
        self.restore(recovery)

    def test_another_spelling_of_a_parent_folder_blocks_purge(self):
        recovery, selection, _ = self.archived()
        purge = Purge(recovery)
        permit = confirmation(purge.preview(selection))
        parent = self.home.parent
        (parent / "again").symlink_to(parent, target_is_directory=True)
        catalog.begin(self.db, "Parent", parent / "again", False)
        self.assertTrue(purge.commit(permit)["errors"])
        self.assertNotIn("ticket", purge.preview(selection))
        self.restore(recovery)

    def archived(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        previous = self.queue([1, 2])
        key = next(iter(previous.items))
        service = self.deletion()
        row = service.preview()["files"][0]
        service.commit({"ticket": row["ticket"], "confirm": "APPLY"})

        # Reconstruct a legacy journal that omitted the other queue's saved decision.
        def old_mark():
            previous.store.save(key, 0, "keep", None, previous.context(key))

        recovery = Session.recovery(self.db, self.home, "Test")
        return recovery, {"ids": [row["id"]], "goal_bytes": 0}, old_mark

    def restore(self, session):
        undo = Cleanup(session, restore_only=True)
        ticket = undo.preview()["history"][0]["ticket"]
        undo.commit({"ticket": ticket, "confirm": "RESTORE"})
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        self.assertEqual(self.reference.read_bytes(), b"0123456789")

    def test_alias_added_after_purge_preview_preserves_undo(self):
        recovery, selection, _ = self.archived()
        purge = Purge(recovery)
        permit = confirmation(purge.preview(selection))
        catalog.begin(self.db, "Alias", self.root, False)
        self.assertTrue(purge.commit(permit)["errors"])
        self.assertNotIn("ticket", purge.preview(selection))
        self.restore(recovery)

    def archived_edit(self, before_undo=None):
        """Trim the clip and restore it. The edited file stays in quarantine."""

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        service = self.deletion((1, 3))
        row = service.preview()["files"][0]
        with patch.object(quarantine, "render", render):
            service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        if before_undo:
            before_undo(self.root / row["output"])
        recovery = Session.recovery(self.db, self.home, "Test")
        self.restore(recovery)
        edit = self.root / quarantine.VAULT / row["id"] / "edit.mp4"
        self.assertEqual(edit.read_bytes(), b"edited")
        return Purge(recovery), {"ids": [row["id"]], "goal_bytes": 0}, edit

    def purge_archived_edit(self, purge, selection, edit):
        preview = purge.preview(selection)
        self.assertEqual(preview["blocked"], [])
        self.assertEqual(preview["items"][0]["target"], str(edit.relative_to(self.root)))
        result = purge.commit(confirmation(preview))
        self.assertEqual(result["errors"], [])
        self.assertEqual([e["id"] for e in result["removed"]], selection["ids"])
        self.assertFalse(edit.exists())
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_alias_blocks_purge_preview_of_an_archived_edit(self):
        purge, selection, edit = self.archived_edit()
        catalog.begin(self.db, "Alias", self.root, False)
        preview = purge.preview(selection)
        self.assertNotIn("ticket", preview)
        self.assertEqual(preview["items"], [])
        self.assertIn("ambiguous", preview["blocked"][0]["error"])
        self.assertEqual(edit.read_bytes(), b"edited")
        # The overlapping volume is the only reason for the refusal.
        with self.db:
            self.db.execute("DELETE FROM roots WHERE name='Alias'")
        self.purge_archived_edit(purge, selection, edit)

    def test_alias_added_after_purge_preview_preserves_an_archived_edit(self):
        purge, selection, edit = self.archived_edit()
        permit = confirmation(purge.preview(selection))
        catalog.begin(self.db, "Alias", self.root, False)
        result = purge.commit(permit)
        self.assertEqual(result["removed"], [])
        self.assertIn("ambiguous", result["errors"][0]["error"])
        self.assertEqual(edit.read_bytes(), b"edited")
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        with self.db:
            self.db.execute("DELETE FROM roots WHERE name='Alias'")
        self.purge_archived_edit(purge, selection, edit)

    def test_keep_on_a_live_edit_blocks_its_purge_after_undo(self):
        def keep(edit):
            with patch.object(self, "target", edit), patch.dict(self.row, path=edit.name):
                self.inventory()
                self.mark(self.queue([0, 2]), "keep")

        purge, selection, edit = self.archived_edit(keep)
        preview = purge.preview(selection)
        self.assertNotIn("ticket", preview)
        self.assertIn("Keep", preview["blocked"][0]["error"])
        self.assertEqual(edit.read_bytes(), b"edited")

    def refusal(self, service, selection):
        """Preview the purge. Return the text of its refusal, or an empty one."""
        return "".join(item["error"] for item in service.preview(selection)["blocked"])

    def refuse_archived_edit(self, archived, block, unblock, reason):
        """Refuse the purge of an edit for one reason at three times. Then purge the same edit."""
        service, selection, edit = archived
        move = quarantine.move

        def refused(error, file):
            unblock()
            self.assertRegex(error, reason)
            self.assertEqual(file.read_bytes(), b"edited")
            self.assertEqual(self.target.read_bytes(), b"0123456789")

        with self.subTest("before the preview"):
            block()
            preview = service.preview(selection)
            self.assertNotIn("ticket", preview)
            refused(preview["blocked"][0]["error"], edit)

        with self.subTest("between the preview and the purge"):
            permit = confirmation(service.preview(selection))
            block()
            result = service.commit(permit)
            self.assertEqual((result["removed"], result["logical_bytes"]), ([], 0))
            refused(result["errors"][0]["error"], edit)

        def staging(*args):
            move(*args)
            block()

        with self.subTest("directly before the removal"):
            permit = confirmation(service.preview(selection))
            with patch.object(quarantine, "move", staging):
                result = service.commit(permit)
            self.assertEqual((result["removed"], result["logical_bytes"]), ([], 0))
            (staged,) = edit.parent.glob(".purge-*")
            refused(result["errors"][0]["error"], staged)
            # Nothing else is in the way.
            self.purge_archived_edit(service, selection, staged)

    def listed_edit(self, edit):
        """List the edit, as a scan before the restore does."""
        with patch.object(self, "target", edit):
            self.inventory()

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            code = main([*args, "--work-dir", str(self.home), "--json"])
        self.assertEqual(code, 0, out.getvalue())
        return json.loads(out.getvalue())

    def test_changed_original_preserves_its_archived_edit(self):
        """Only the content shows that this is not the original that was restored."""
        archived = self.archived_edit()
        info = self.target.stat()

        def write(content):
            self.target.write_bytes(content)
            os.utime(self.target, ns=(info.st_atime_ns, info.st_mtime_ns))
            now = self.target.stat()
            self.assertEqual(
                (now.st_ino, now.st_size, now.st_mtime_ns),
                (info.st_ino, info.st_size, info.st_mtime_ns),
            )

        self.refuse_archived_edit(
            archived,
            lambda: write(b"9876543210"),
            lambda: write(b"0123456789"),
            "File identity or contents changed|A checked file changed",
        )

    def test_alias_at_any_time_preserves_an_archived_edit(self):
        def remove():
            with self.db:
                self.db.execute("DELETE FROM roots WHERE name='Alias'")

        self.refuse_archived_edit(
            self.archived_edit(),
            lambda: catalog.begin(self.db, "Alias", self.root, False),
            remove,
            "belongs to ambiguous volume roots",
        )

    def test_keep_at_any_time_preserves_an_archived_edit(self):
        saved = []

        def review(edit):
            self.listed_edit(edit)
            with patch.object(self, "target", edit), patch.dict(self.row, path=edit.name):
                session = self.queue([0, 2])
            (key,) = session.items
            saved.append((session.store, key, session.context(key)))

        archived = self.archived_edit(review)
        ((store, key, context),) = saved

        def mark(choice):
            store.save(key, store.read([key])[key]["revision"], choice, None, context)

        self.refuse_archived_edit(
            archived, lambda: mark("keep"), lambda: mark(None), "A saved Keep range protects"
        )

    def held_edit(self, *command):
        """Hold the edit with a command before the restore. The refusal can come back later."""
        held = []

        def hold(edit):
            self.listed_edit(edit)
            (clip,) = self.command("find", "--volume", "Test", "--path", edit.name)["items"]
            action, *options = command
            words = action.split()
            self.command(*words, clip["id"], *options)
            held.append(clip["id"])

        archived = self.archived_edit(hold)
        # The next scan does not list the edit any more.
        with self.db:
            self.db.execute("DELETE FROM clips WHERE path LIKE 'edit.review-%'")
        (uid,) = held
        batches = []

        def end():
            words = ("tag", "release", uid, "--earlier", "--apply")
            batches.append(self.command(*words)["batch"])

        def again():
            # As tag undo does. The command itself waits for the end of a purge.
            with library.connect(self.home) as review:
                library.undo(self.db, self.home, review, batches.pop(), True)

        self.assertIn("saved range protects this path", self.refusal(*archived[:2]))
        end()
        self.refuse_archived_edit(archived, again, end, "saved range protects this path")

    def test_creator_hold_at_any_time_preserves_an_archived_edit(self):
        self.held_edit("decide", "--protect")

    def test_saved_range_at_any_time_preserves_an_archived_edit(self):
        self.held_edit("tag add", "--in", "1", "--out", "2", "--name", "select")

    def test_catalog_protection_at_any_time_preserves_an_archived_edit(self):
        archived = self.archived_edit(self.listed_edit)
        service, selection, _ = archived
        reason = "Catalog protection or companion blocks purge"

        def save(column, value):
            with self.db:
                changed = self.db.execute(
                    f"UPDATE clips SET {column}=? WHERE path LIKE 'edit.review-%'", (value,)
                )
            self.assertEqual(changed.rowcount, 1)

        for column, value, free in (
            ("companions", '["edit.xmp"]', "[]"),
            ("failure", "Unreadable video", None),
        ):
            with self.subTest(column):
                save(column, value)
                self.assertIn(reason, self.refusal(service, selection))
                save(column, free)
                self.assertEqual(self.refusal(service, selection), "")
        self.refuse_archived_edit(
            archived,
            lambda: save("protections", '["recording lock"]'),
            lambda: save("protections", "[]"),
            reason,
        )

    def test_incomplete_scan_preserves_an_archived_edit(self):
        service, selection, edit = self.archived_edit()

        def complete(value):
            with self.db:
                self.db.execute("UPDATE roots SET complete=?", (value,))
            return Purge(Session.recovery(self.db, self.home, "Test"))

        permit = confirmation(service.preview(selection))
        self.assertIn("Complete the scan before purging", self.refusal(complete(0), selection))
        # A session from before this scan stops too.
        with self.assertRaisesRegex(Stale, "The catalog was rescanned"):
            service.commit(permit)
        self.assertEqual(edit.read_bytes(), b"edited")
        self.purge_archived_edit(complete(1), selection, edit)

    def test_hold_file_at_any_time_preserves_an_archived_edit(self):
        archived = self.archived_edit()
        hold = archived[2].parent / "late.KEEP"
        self.refuse_archived_edit(archived, hold.touch, hold.unlink, "Hold present in the quar")

    def test_hold_file_during_the_final_checks_preserves_an_archived_edit(self):
        service, selection, edit = self.archived_edit()
        (uid,) = selection["ids"]
        hold = edit.parent / ".keep"
        staged = edit.with_name(interrupt_final_check(self, service, uid, hold.touch))
        failure = service.journal.events()[uid][-1]["state"]
        self.assertIn("Hold present in the quarantine folder", failure)
        self.assertEqual(staged.read_bytes(), b"edited")
        hold.unlink()
        self.purge_archived_edit(service, selection, staged)

    def test_legacy_quarantine_with_unlisted_keep_can_only_restore(self):
        recovery, selection, old_mark = self.archived()
        old_mark()
        result = Purge(recovery).preview(selection)
        self.assertNotIn("ticket", result)
        self.assertIn("Keep", result["blocked"][0]["error"])
        self.restore(recovery)

    def test_hold_rechecked_after_purge_staging(self):
        recovery, selection, old_mark = self.archived()
        purge = Purge(recovery)
        permit = confirmation(purge.preview(selection))
        move = quarantine.move

        def staging(*args):
            move(*args)
            old_mark()

        with patch.object(quarantine, "move", staging), patch.object(os, "unlink") as unlink:
            result = purge.commit(permit)
            unlink.assert_not_called()
        self.assertTrue(result["errors"])
        self.assertEqual(result["logical_bytes"], 0)
        self.restore(recovery)

    def test_unmapped_older_mark_blocks_purge_but_allows_restore(self):
        recovery, selection, _ = self.archived()
        recovery.store.save("unknown", 0, "keep", None)
        self.assertTrue(Purge(recovery).preview(selection)["blocked"])
        self.restore(recovery)
