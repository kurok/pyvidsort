"""Exercise the CLI and approval boundary only on temporary copies."""

import io
import json
import os
import shutil
import sqlite3
import subprocess
import unittest
from contextlib import closing, redirect_stdout
from unittest.mock import patch

from pyvidsort import catalog, plans, quarantine
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import Session
from tests.test_inventory import before_ppn_and_klv, snapshot
from tests.test_purge import confirmation
from tests.test_web import ReviewFixture


class PlanTests(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.file = self.home / "review.json"
        self.plan = ["plan", "--volume", "Test", "--out", self.file, "--goal", "1GiB"]
        self.show = ["plan", "show", self.file]
        self.q = ["quarantine", "--plan", self.file]
        self.undo = ["restore", "--volume", "Test"]
        self.original = self.target.read_bytes()

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([*map(str, args), "--work-dir", str(self.home), "--json"])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue())

    def approve(self, *args, answers=None, code=0):
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch(
                "builtins.input",
                side_effect=answers or (lambda s: s.split("Type ")[1].split(" to confirm")[0]),
            ),
        ):
            rc = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(rc, code, out.getvalue())
        return out.getvalue()

    def reject(self, unique=False):
        if not unique:
            self.reference.write_bytes(self.original)
            self.inventory()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke(
            "decide",
            self.uid,
            "--reject",
            "--reason",
            "reviewed",
            *(["--acknowledge-unique"] if unique else []),
        )

    def freeze(self):
        before = snapshot(self.root)
        p = self.invoke(*self.plan)
        self.assertEqual(p["revision"], self.invoke(*self.show)["revision"])
        self.assertEqual(p["revision"], self.invoke(*self.q)["revision"])
        self.assertEqual(before, snapshot(self.root))
        self.rev = p["revision"]
        self.entry = p["recordings"][0]
        return p

    def execute_plan(self, code=0):
        return self.invoke(*self.q, "--apply", "--approved-revision", self.rev, code=code)

    def test_end_to_end_approved_job_and_restore(self):
        self.reject()
        plan = self.freeze()
        self.assertEqual(self.entry["survivor"]["path"], self.reference.name)
        self.assertEqual(plan["immediate_bytes"], 0)
        self.assertEqual(plan["remaining_bytes"], (1 << 30) - plan["projected_bytes"])
        self.assertEqual(self.entry["companion"]["path"], self.proxy.name)
        self.execute_plan(2)
        self.approve(*self.q, "--approve")
        self.assertEqual(self.execute_plan()["immediate_bytes"], 0)
        self.assertFalse(self.target.exists())
        self.execute_plan(2)
        self.assertEqual(self.invoke(*self.undo)["entries"][0]["batch"], self.rev)
        self.assertFalse(self.invoke(*self.undo, self.entry["id"])["applied"])
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.assertEqual(self.invoke(*self.undo)["entries"], [])
        self.invoke(*self.undo, self.entry["id"], code=2)

    def test_purge_requires_revalidated_whole_decision_and_survivor(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        selection = {"ids": [self.entry["id"]], "goal_bytes": 0}
        verified = purge.preview(selection)
        self.assertEqual(verified["items"][0]["survivor"], self.reference.name)
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("UPDATE library SET revision=revision+1")
        self.assertTrue(purge.preview(selection)["blocked"])
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("UPDATE library SET revision=revision-1")
        self.assertFalse(purge.commit(confirmation(purge.preview(selection)))["errors"])
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertFalse((self.root / self.entry["archive"]).exists())
        self.invoke(*self.undo, self.entry["id"], code=2)

    def test_unique_requires_second_confirmation_and_cannot_purge(self):
        self.reject(unique=True)
        self.assertEqual(self.freeze()["projected_bytes"], 0)
        self.assertTrue(self.entry["last_copy"])
        self.approve(*self.q, "--apply", answers=["QUARANTINE " + self.rev[:8]], code=2)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.approve(*self.q, "--apply")
        report = self.invoke("purge", "--volume", "Test", self.entry["id"], "--preview", code=1)
        self.assertTrue(report["blocked"])
        self.approve(*self.undo, self.entry["id"], "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_tampered_or_imported_plan_and_unsafe_dest(self):
        self.reject()
        self.invoke(*self.plan, "--out", self.root / "bad.json", code=2)
        self.assertFalse((self.root / "bad.json").exists())
        self.freeze()
        self.approve(*self.q, "--approve")
        raw = self.file.read_bytes()
        self.file.write_bytes(raw.replace(b"edit.mp4", b"../edit.mp4"))
        self.execute_plan(2)
        self.file.write_bytes(raw)
        foreign = self.home.parent / "foreign"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([*map(str, self.show), "--work-dir", str(foreign)]), 2)
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def test_expired_and_offline_approvals(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--approve")
        with patch("pyvidsort.plans.time.time", return_value=10**10):
            self.execute_plan(2)
        self.approve(*self.q, "--approve")
        away = self.root.with_name("offline")
        self.root.rename(away)
        self.root.mkdir()
        self.execute_plan(2)
        self.root.rmdir()
        away.rename(self.root)
        self.execute_plan(2)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_decision_lock_and_space_change(self):
        self.reject()
        self.freeze()
        with patch.object(quarantine, "available", return_value=100):
            self.invoke(*self.show, code=2)
        lock = self.target.with_suffix(".keep")
        lock.touch()
        self.invoke(*self.show, code=2)
        lock.unlink()
        self.approve(*self.q, "--approve")
        self.invoke("decide", self.uid, "--keep")
        self.execute_plan(2)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_replaced_survivor_same_content(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--approve")
        self.reference.rename(self.root / "old.mp4")
        self.reference.write_bytes(self.original)
        self.execute_plan(2)
        self.assertTrue(self.target.exists())

    def test_recovery_after_lost_connection_and_collision(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--approve")
        move = quarantine.move

        def fail(*args):
            move(*args)
            raise OSError("disconnect")

        with patch.object(quarantine, "move", fail):
            self.assertTrue(self.execute_plan(1)["errors"])
        self.assertEqual(self.invoke(*self.undo)["entries"][0]["state"], "prepared")
        self.target.write_bytes(b"occupied")
        self.invoke(*self.undo, self.entry["id"], code=2)
        self.assertEqual(self.target.read_bytes(), b"occupied")
        self.target.rename(self.root / "collision.mp4")
        self.approve(*self.undo, self.entry["id"], "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def after_preparation(self, change, *, paired=False):
        if paired:
            self.prepare_pair()
        else:
            self.reject()
        self.freeze()
        self.approve(*self.q, "--approve")
        save = quarantine.Journal.save_all

        def interrupt(journal, records, state):
            save(journal, records, state)
            if state == "prepared":
                change(records)

        with patch.object(quarantine.Journal, "save_all", interrupt):
            result = self.execute_plan(1)
        self.assertTrue(result["errors"])
        self.assertEqual(result["entries"], [])
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.execute_plan(2)

    def test_survivor_lost_while_journaling_leaves_live_source(self):
        other = self.root / "moved.mp4"
        self.after_preparation(lambda records: self.reference.rename(other))
        self.assertEqual(other.read_bytes(), self.original)
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_missing_pair_keeper_before_first_move_leaves_both_live(self):
        self.after_preparation(
            lambda records: self.paired_keeper.rename(self.root / "moved.LRF"), paired=True
        )
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.proxy.read_bytes(), b"preview")

    def test_late_space_loss_before_first_move_is_recoverable(self):
        with patch.object(quarantine, "available", return_value=quarantine.RESERVE + 1) as space:
            self.after_preparation(lambda records: setattr(space, "return_value", 1))
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_replaced_quarantine_folder_does_not_receive_a_move(self):
        def replace(records):
            folder = self.root / records[0]["archive"]
            folder.rename(self.root / "detached")
            folder.mkdir()

        self.after_preparation(replace)
        detached = self.root / "detached"
        self.assertEqual([p.name for p in detached.iterdir()], ["recovery.json"])
        self.assertFalse((self.root / self.entry["archive"]).exists())

    def test_keep_both_after_interrupted_purge(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        uid = self.entry["id"]
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        body = confirmation(purge.preview({"ids": [uid], "goal_bytes": 0}))
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(purge.commit(body)["errors"])
        self.target.write_bytes(b"newer")
        both = [*self.undo, uid, "--keep-both"]
        preview = self.invoke(*both, "--preview")
        restored = self.root / preview["entries"][0]["restore_target"]
        self.approve(*both, "--apply")
        self.assertEqual(self.target.read_bytes(), b"newer")
        self.assertEqual(restored.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertEqual(self.invoke(*self.undo)["entries"], [])

    def test_keep_both_persists_destination_across_restore_interruption(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        uid = self.entry["id"]
        both = [*self.undo, uid, "--keep-both"]
        self.invoke(*both, code=2)
        self.invoke(*self.undo, "--batch", self.rev, "--keep-both", code=2)
        self.target.symlink_to(self.reference)
        self.invoke(*both, code=2)
        self.target.unlink()
        self.target.write_bytes(b"newer")
        original = snapshot(self.root)
        self.invoke(*self.undo, uid, code=2)
        preview = self.invoke(*both, "--preview")
        restored = self.root / preview["entries"][0]["restore_target"]
        self.assertEqual(restored.name, f"edit.recovered-{uid}.mp4")
        self.assertEqual(original, snapshot(self.root))
        restored.write_bytes(b"occupied")
        self.approve(*both, "--apply", code=2)
        self.assertEqual(restored.read_bytes(), b"occupied")
        restored.unlink()
        move = quarantine.move

        def fail(*args):
            move(*args)
            raise OSError("interrupted restore")

        with patch.object(quarantine, "move", fail):
            self.approve(*both, "--apply", code=1)
        pending = self.invoke(*self.undo, uid, "--preview")["entries"][0]
        self.assertEqual(pending["restore_target"], restored.name)
        self.assertEqual(pending["state"], "restoring")
        events = self.invoke(*self.undo, "--history")["entries"][0]["events"]
        self.assertTrue(events[-1]["state"].startswith("restore failed"))
        self.approve(*self.undo, uid, "--apply")
        self.assertEqual(self.target.read_bytes(), b"newer")
        self.assertEqual(restored.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)

    def prepare_pair(self):
        self.paired_keeper = self.reference.with_suffix(".LRF")
        self.paired_keeper.write_bytes(self.proxy.read_bytes())
        self.reference.write_bytes(self.original)
        self.invoke("scan", self.root, "--volume", "Test")
        item = next(i for i in self.invoke("find")["items"] if i["path"] == self.target.name)
        self.invoke("decide", item["id"], "--reject", "--reason", "reviewed pair")
        self.plan.append("--with-lrf")

    def interrupt_pair_read(self, change, *, after_move=False):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--approve")
        self.archived_master = self.root / self.entry["archive"]
        self.archived_preview = self.root / self.entry["paired_lrf"]["archive"]
        watched = self.archived_preview if after_move else self.paired_keeper
        verify = quarantine.verify

        def interrupt(folder, name, expected):
            stamp = verify(folder, name, expected)
            if name == watched.name and self.archived_master.exists():
                change()
            return stamp

        with patch.object(quarantine, "verify", interrupt):
            result = self.execute_plan(1)
        self.assertTrue(result["errors"])
        self.assertEqual(result["entries"], [])
        pending = self.invoke(*self.undo)["entries"]
        self.assertCountEqual(
            [(row["id"], row["state"]) for row in pending],
            [(self.entry["id"], "prepared"), (self.entry["paired_lrf"]["id"], "prepared")],
        )
        for archive in (self.archived_master, self.archived_preview):
            self.assertTrue(archive.with_name("recovery.json").is_file())
        self.assertEqual(self.archived_preview.exists(), after_move)
        self.assertEqual(
            (self.archived_preview if after_move else self.proxy).read_bytes(), b"preview"
        )

    def restore_pair(self):
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.assertEqual(self.invoke(*self.undo)["entries"], [])

    def test_pair_master_keeper_lost_during_preview_keeper_read(self):
        away = self.root / "offline.mp4"
        self.interrupt_pair_read(lambda: self.reference.rename(away))
        self.assertEqual(self.archived_master.read_bytes(), self.original)
        self.restore_pair()
        self.assertEqual(away.read_bytes(), self.original)
        self.assertEqual(self.paired_keeper.read_bytes(), b"preview")

    def test_pair_preview_keeper_changed_after_its_read(self):
        self.interrupt_pair_read(lambda: self.paired_keeper.write_bytes(b"changed"))
        self.restore_pair()
        self.assertEqual(self.paired_keeper.read_bytes(), b"changed")
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_pair_archive_replaced_during_preview_keeper_read(self):
        saved = self.root / "saved.mp4"

        def replace():
            self.archived_master.rename(saved)
            self.archived_master.write_bytes(b"unrelated")

        self.interrupt_pair_read(replace)
        self.invoke(*self.undo, "--batch", self.rev, code=2)
        other = self.archived_master.rename(self.root / "other.mp4")
        saved.rename(self.archived_master)
        self.restore_pair()
        self.assertEqual(other.read_bytes(), b"unrelated")

    def test_pair_master_source_reused_during_preview_keeper_read(self):
        self.interrupt_pair_read(lambda: self.target.write_bytes(b"occupied"))
        self.invoke(*self.undo, "--batch", self.rev, code=2)
        other = self.target.rename(self.root / "other.mp4")
        self.restore_pair()
        self.assertEqual(other.read_bytes(), b"occupied")

    def test_pair_keeper_lost_during_final_archive_read(self):
        away = self.root / "offline.LRF"
        self.interrupt_pair_read(lambda: self.paired_keeper.rename(away), after_move=True)
        self.restore_pair()
        self.assertEqual(away.read_bytes(), b"preview")
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_pair_preview_source_reused_during_final_archive_read(self):
        self.interrupt_pair_read(lambda: self.proxy.write_bytes(b"occupied"), after_move=True)
        self.invoke(*self.undo, "--batch", self.rev, code=2)
        other = self.proxy.rename(self.root / "other.LRF")
        self.restore_pair()
        self.assertEqual(other.read_bytes(), b"occupied")

    def test_pair_master_archive_replaced_during_final_archive_read(self):
        saved = self.root / "saved.mp4"

        def replace():
            self.archived_master.rename(saved)
            self.archived_master.write_bytes(self.original)

        self.interrupt_pair_read(replace, after_move=True)
        self.invoke(*self.undo, "--batch", self.rev, code=2)
        other = self.archived_master.rename(self.root / "other.mp4")
        saved.rename(self.archived_master)
        self.restore_pair()
        self.assertEqual(other.read_bytes(), self.original)

    def test_pair_has_two_separate_survivors_and_purge_confirmations(self):
        self.prepare_pair()
        plan = self.freeze()
        pair = self.entry["paired_lrf"]
        self.assertEqual(plan["projected_bytes"], len(self.original) + len(b"preview"))
        self.assertEqual(pair["survivor"]["path"], self.paired_keeper.name)
        self.approve(*self.q, "--approve")
        moved = self.execute_plan()
        self.assertEqual([m["path"] for m in moved["entries"]], [self.target.name, self.proxy.name])
        self.assertFalse(self.target.exists())
        self.assertFalse(self.proxy.exists())
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        master = {"ids": [self.entry["id"]], "goal_bytes": 0}
        lrf = {"ids": [pair["id"]], "goal_bytes": 0}
        self.assertTrue(service.preview(lrf)["blocked"])
        self.assertNotIn("ticket", service.preview({**lrf, "ids": master["ids"] + lrf["ids"]}))
        self.assertTrue(
            next(r for r in service.listing()["entries"] if r["id"] == pair["id"])[
                "waiting_for_master"
            ]
        )
        first = service.commit(confirmation(service.preview(master)))
        self.assertEqual(first["logical_bytes"], len(self.original))
        self.assertEqual((self.root / pair["archive"]).read_bytes(), b"preview")
        preview = service.preview(lrf)
        self.assertEqual(preview["items"][0]["survivor"], self.paired_keeper.name)
        self.assertEqual(service.commit(confirmation(preview))["logical_bytes"], len(b"preview"))
        self.assertEqual(self.paired_keeper.read_bytes(), b"preview")
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertFalse((self.root / pair["archive"]).exists())
        self.assertFalse(self.invoke(*self.undo)["entries"])

    def test_pair_requires_a_distinct_matching_keeper_and_unchanged_proofs(self):
        self.prepare_pair()
        self.paired_keeper.write_bytes(b"differ!")
        self.invoke("scan", self.root, "--volume", "Test")
        self.invoke(*self.plan, code=2)
        self.paired_keeper.write_bytes(b"preview")
        self.invoke("scan", self.root, "--volume", "Test")
        lock = self.root / "edit.LRF.lock"
        lock.touch()
        self.invoke(*self.plan, code=2)
        lock.unlink()
        self.freeze()
        self.approve(*self.q, "--approve")
        self.paired_keeper.write_bytes(b"differ!")
        self.execute_plan(2)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def test_lrf_survivor_loss_after_master_purge_still_allows_lrf_recovery(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--apply")
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        master = {"ids": [self.entry["id"]], "goal_bytes": 0}
        self.assertFalse(service.commit(confirmation(service.preview(master)))["errors"])
        uid = self.entry["paired_lrf"]["id"]
        lrf = {"ids": [uid], "goal_bytes": 0}
        permit = confirmation(service.preview(lrf))
        self.paired_keeper.write_bytes(b"changed")
        self.assertTrue(service.commit(permit)["errors"])
        self.assertTrue(service.preview(lrf)["blocked"])
        self.approve(*self.undo, uid, "--apply")
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.assertEqual(self.paired_keeper.read_bytes(), b"changed")
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_lrf_purge_after_the_master_was_closed_as_missing(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--apply")
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        uid = self.entry["paired_lrf"]["id"]
        lrf = {"ids": [uid], "goal_bytes": 0}
        for run in (self.entry["id"], uid):
            selection = {"ids": [run], "goal_bytes": 0}
            save = service.journal.save

            def killed(record, state, save=save):
                if state == "purged":
                    raise KeyboardInterrupt
                save(record, state)

            permit = confirmation(service.preview(selection))
            with (
                patch.object(service.journal, "save", killed),
                self.assertRaises(KeyboardInterrupt),
            ):
                service.commit(permit)
            self.assertTrue(service.preview(lrf)["blocked"])
            self.invoke("scan", self.root, "--volume", "Test", "--confirm-root")
            service = Purge(Session.recovery(self.db, self.home, "Test"))
            answer = ["MISSING " + run[:8]]
            close = ["purge", "--volume", "Test", run, "--close-missing", "--apply"]
            missing, survivor = (
                (("paired LRF", self.proxy), self.paired_keeper)
                if run == uid
                else (("whole recording", self.target), self.reference)
            )
            item = self.invoke(*close[:-1])
            names = [item["missing_role"], item["missing_name"], *item["survivor_roles"]]
            self.assertEqual(names, [missing[0], missing[1].name, "exact copy"])
            text = self.approve(*close, answers=answer)
            self.assertIn(f"The missing file is the {missing[0]} {missing[1].name!r}.", text)
            self.assertIn(f"Verified survivor {survivor.name!r} · exact copy", text)
        states = {r["id"]: r["state"] for r in service.journal.records()}
        self.assertEqual(set(states.values()), {"missing"})
        self.assertEqual(self.paired_keeper.read_bytes(), b"preview")
        self.assertEqual(self.reference.read_bytes(), self.original)
        # Finished entries no longer block a new location for this volume.
        other = self.home.parent / "other"
        other.mkdir()
        self.invoke("scan", other, "--volume", "Test", "--confirm-root")

    def test_hold_added_between_moves_blocks_only_remaining_rename(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--approve")
        move = quarantine.move

        def add_hold(*args):
            move(*args)
            (self.root / "edit.LRF.keep").touch()

        with patch.object(quarantine, "move", add_hold):
            self.assertTrue(self.execute_plan(1)["errors"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertTrue((self.root / "edit.LRF.keep").exists())
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_sony_metadata_added_between_moves_keeps_the_lrf(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--approve")
        move = quarantine.move

        def add_metadata(*args):
            move(*args)
            (self.root / "editM01.XML").touch()

        with patch.object(quarantine, "move", add_metadata):
            self.assertTrue(self.execute_plan(1)["errors"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_sony_metadata_blocks_the_purge_of_a_pair(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--apply")
        xml = self.root / "editM01.XML"
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        for uid in (self.entry["id"], self.entry["paired_lrf"]["id"]):
            selection = {"ids": [uid], "goal_bytes": 0}
            xml.touch()
            (blocked,) = service.preview(selection)["blocked"]
            self.assertIn("Companion", blocked["error"])
            xml.unlink()
            self.assertFalse(service.commit(confirmation(service.preview(selection)))["errors"])

    def test_pair_late_change_preserves_both_archives(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--apply")
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        master = {"ids": [self.entry["id"]], "goal_bytes": 0}
        permit = confirmation(service.preview(master))
        self.paired_keeper.unlink()
        self.assertTrue(service.commit(permit)["errors"])
        self.assertEqual((self.root / self.entry["archive"]).read_bytes(), self.original)
        self.assertEqual((self.root / self.entry["paired_lrf"]["archive"]).read_bytes(), b"preview")
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_mount_swap_after_recovery_check_preserves_pending_quarantine(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        identity = catalog.identity
        parked = self.home.parent / "parked"

        def swap_after_stat(path):
            observed = identity(path)
            if path == self.root and not parked.exists():
                self.root.rename(parked)
                self.root.mkdir()
                (self.root / "foreign.mp4").write_bytes(b"other")
            return observed

        with patch.object(catalog, "identity", swap_after_stat):
            result = self.invoke("scan", self.root, "--volume", "Test", "--confirm-root", code=1)
        self.assertFalse(result["complete"])
        self.assertEqual(result["files"], 0)
        self.invoke("scan", self.root, "--volume", "Test", "--confirm-root", code=2)
        self.root.rename(self.home.parent / "foreign")
        parked.rename(self.root)
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_remap_uses_candidate_journal_for_generated_edits(self):
        # A quarantine always follows a decision, so a journal without one means lost labels.
        self.reject()
        edited = self.root / "edit.review-fedcba98.mp4"
        edited.write_bytes(b"generated")
        journal = quarantine.Journal(Session.recovery(self.db, self.home, "Test"))
        with edited.open("rb") as stream:
            journal.save(
                {"id": "fedcba98", "output": edited.name, "edited": quarantine.fingerprint(stream)},
                "purged",
            )
        other = self.home.parent / "other"
        other.mkdir()
        self.invoke("scan", other, "--volume", "Test", "--confirm-root")
        result = self.invoke("scan", self.root, "--volume", "Test", "--confirm-root", "--details")
        self.assertEqual(result["excluded_edits"], 1)
        self.assertEqual({row["path"] for row in result["clips"]}, {"edit.mp4", "master.mp4"})

    def test_recover_between_moves_at_different_mount(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--approve")
        move = quarantine.move

        def unplug(*args):
            move(*args)
            raise OSError("lost drive")

        with patch.object(quarantine, "move", unplug):
            self.assertTrue(self.execute_plan(1)["errors"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        new = self.root.rename(self.home.parent / "remounted")
        self.invoke(*self.undo, code=2)
        audit = self.invoke(*self.undo, "--history")["entries"]
        self.assertEqual(len(audit), 2)
        master = next(i for i in audit if i["id"] == self.entry["id"])
        self.assertTrue(master["events"][-1]["state"].startswith("quarantine failed"))
        self.assertTrue(master["events"][-1]["created_utc"])
        self.assertNotIn("lost drive", json.dumps(audit))
        self.invoke("scan", new, "--volume", "Test", "--confirm-root", code=2)
        args = [*self.undo, "--batch", self.rev, "--at-root"]
        alias = self.home.parent / "alias"
        alias.symlink_to(new, target_is_directory=True)
        self.invoke(*args, alias, code=2)
        different = self.home.parent / "other"
        different.mkdir()
        self.invoke(*args, different, code=2)
        self.root.mkdir()
        self.invoke(*args, new, code=2)
        self.root.rmdir()
        self.assertNotIn("device_changed", self.invoke(*args, new)["entries"][0])
        entries = self.invoke(*args, new, "--preview")["entries"]
        self.assertEqual(len(entries), 2)
        self.assertEqual({r["state"] for r in entries}, {"prepared"})
        self.assertEqual({r["recovery_root"] for r in entries}, {str(new)})
        self.approve(*args, new, "--apply", answers=["RESTORE 2"])
        self.assertEqual((new / self.target.name).read_bytes(), self.original)
        self.assertEqual((new / self.proxy.name).read_bytes(), b"preview")
        self.assertEqual(self.db.execute("SELECT path FROM roots").fetchone()[0], str(self.root))
        self.invoke("scan", new, "--volume", "Test", "--confirm-root")

    def renumber(self):
        """Save old device numbers, as if the drive had returned with a new one."""
        old = self.db.execute("SELECT * FROM roots WHERE name='Test'").fetchone()
        with self.db:
            self.db.execute("UPDATE roots SET device=device+1 WHERE name='Test'")
        new = self.db.execute("SELECT * FROM roots WHERE name='Test'").fetchone()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            for uid, data in db.execute("SELECT id,data FROM operations").fetchall():
                row = json.loads(data)
                manifest = self.root / row["archive"] / "recovery.json"
                saved = json.loads(manifest.read_text())
                for entry in (row, saved):
                    for key in ("original", "edited"):
                        if entry.get(key):
                            entry[key][0] = new["device"]
                manifest.write_text(json.dumps(saved))
                db.execute(
                    "UPDATE operations SET volume=?,data=? WHERE id=? AND volume=?",
                    (
                        quarantine.journal_volume(new),
                        json.dumps(row),
                        uid,
                        quarantine.journal_volume(old),
                    ),
                )

    def reconnected(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        self.renumber()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db:
            row = json.loads(db.execute("SELECT data FROM operations").fetchone()[0])
        self.archive = self.root / row["archive"]
        return [*self.undo, self.entry["id"], "--at-root", self.root]

    def test_restore_after_a_new_device_number(self):
        args = self.reconnected()
        scan = ["scan", self.root, "--volume", "Test", "--confirm-root"]
        self.invoke(*scan, code=2)
        for command in (self.undo, ["purge", "--volume", "Test"]):
            out = io.StringIO()
            with patch("sys.stderr", out):
                self.approve(*command, self.entry["id"], code=2)
            self.assertIn("restore --at-root", out.getvalue())
        before = snapshot(self.root)
        (entry,) = self.invoke(*args, "--preview")["entries"]
        self.assertTrue(entry["device_changed"])
        self.approve(*args, "--apply", answers=["RESTORE 1"], code=2)
        self.assertEqual(before, snapshot(self.root))
        saved = tuple(self.db.execute("SELECT * FROM roots").fetchone())
        self.approve(*args, "--apply", answers=["SAME DRIVE RESTORE 1"])
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(tuple(self.db.execute("SELECT * FROM roots").fetchone()), saved)
        self.invoke(*scan)
        item = next(i for i in self.invoke("find")["items"] if i["path"] == self.target.name)
        self.invoke("decide", item["id"], "--reject", "--reason", "reviewed again")
        self.file.unlink()
        self.freeze()
        self.approve(*self.q, "--apply")
        self.assertFalse(self.target.exists())

    def test_new_device_number_needs_matching_recovery_folders(self):
        args = self.reconnected()
        manifest = self.archive / "recovery.json"
        stored = self.archive / "original.mp4"
        good = manifest.read_bytes()
        away = self.archive.with_name("away")

        def refuse():
            before = snapshot(self.root)
            self.invoke(*args, code=2)
            self.approve(*args, "--apply", code=2)
            self.assertEqual(before, snapshot(self.root))
            self.assertFalse(self.target.exists())

        for data in (b"{}", good.replace(b"edit.mp4", b"next.mp4")):
            manifest.write_bytes(data)
            refuse()
        manifest.unlink()
        refuse()
        manifest.write_bytes(good)
        listing = [*self.undo, "--at-root", self.root]
        (entry,) = self.invoke(*listing)["entries"]
        self.assertTrue(entry["recovery_folder_matches"])
        self.archive.rename(away)
        refuse()
        (entry,) = self.invoke(*listing)["entries"]
        self.assertFalse(entry["recovery_folder_matches"])
        error = self.invoke(*args, code=2)["errors"][0]["error"]
        self.assertIn("recovery folder is missing", error)
        away.rename(self.archive)
        info = stored.stat()
        stored.write_bytes(b"9876543210")
        os.utime(stored, ns=(info.st_atime_ns, info.st_mtime_ns))
        refuse()
        stored.write_bytes(self.original)
        os.utime(stored, ns=(info.st_atime_ns, info.st_mtime_ns))
        # This copy has other file numbers. That is usual, but not certain.
        original = self.root.rename(self.root.with_name("first"))
        shutil.copytree(original, self.root)
        refuse()
        error = self.invoke(*self.undo, self.entry["id"], code=2)["errors"][0]["error"]
        self.assertIn("Drive offline or replaced", error)
        shutil.rmtree(self.root)
        original.rename(self.root)

        def replace(prompt):
            manifest.write_bytes(b"{}")
            return "SAME DRIVE RESTORE 1"

        self.approve(*args, "--apply", answers=replace, code=1)
        self.assertFalse(self.target.exists())
        manifest.write_bytes(good)
        self.approve(*args, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_new_device_number_and_path_with_an_interrupted_pair(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--apply")
        self.renumber()
        new = self.root.rename(self.home.parent / "remounted")
        args = [*self.undo, "--batch", self.rev, "--at-root", new]
        self.root.mkdir()
        self.invoke(*args, code=2)
        self.root.rmdir()
        move = quarantine.move

        def unplug(*args):
            move(*args)
            raise OSError("lost drive")

        with patch.object(quarantine, "move", unplug):
            self.approve(*args, "--apply", code=1)
        self.assertIn("restoring", {r["state"] for r in self.invoke(*args)["entries"]})
        self.approve(*args, "--apply")
        self.assertEqual((new / self.target.name).read_bytes(), self.original)
        self.assertEqual((new / self.proxy.name).read_bytes(), b"preview")
        self.invoke("scan", new, "--volume", "Test", "--confirm-root")

    def test_alternate_root_needs_a_changed_path_or_number(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        entry = [*self.undo, self.entry["id"]]
        error = self.invoke(*entry, "--at-root", self.root, code=2)["errors"][0]["error"]
        self.assertIn("without --at-root", error)
        # Another folder at the old path has another inode.
        away = self.root.rename(self.root.with_name("away"))
        self.root.mkdir()
        error = self.invoke(*entry, code=2)["errors"][0]["error"]
        self.assertIn("Drive offline or replaced", error)
        self.root.rmdir()
        away.rename(self.root)
        self.approve(*entry, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_new_device_number_after_an_interrupted_purge(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        uid = self.entry["id"]
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        body = confirmation(purge.preview({"ids": [uid], "goal_bytes": 0}))
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(purge.commit(body)["errors"])
        self.renumber()
        self.target.write_bytes(b"newer")
        args = [*self.undo, uid, "--at-root", self.root, "--keep-both"]
        restored = self.root / self.invoke(*args)["entries"][0]["restore_target"]
        self.approve(*args, "--apply")
        self.assertEqual(self.target.read_bytes(), b"newer")
        self.assertEqual(restored.read_bytes(), self.original)
        self.invoke("scan", self.root, "--volume", "Test", "--confirm-root")

    def test_second_move_and_restore_interruption(self):
        self.prepare_pair()
        self.freeze()
        self.approve(*self.q, "--approve")
        move = quarantine.move

        def fail_on_lrf(src, name, dst, target):
            move(src, name, dst, target)
            if name.lower().endswith(".lrf"):
                raise OSError("lost drive")

        with patch.object(quarantine, "move", fail_on_lrf):
            self.assertTrue(self.execute_plan(1)["errors"])
            self.assertFalse(self.proxy.exists())
            self.assertFalse(self.target.exists())
            self.approve(*self.undo, "--batch", self.rev, "--apply", code=1)
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertFalse(self.invoke(*self.undo)["entries"])

    def test_purge_rechecks_preview_even_when_left_in_place(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--apply")
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        master = {"ids": [self.entry["id"]], "goal_bytes": 0}
        permit = confirmation(service.preview(master))
        self.proxy.write_bytes(b"changed")
        self.assertTrue(service.commit(permit)["errors"])
        self.assertEqual(self.proxy.read_bytes(), b"changed")
        self.assertTrue((self.root / self.entry["archive"]).exists())

    def test_segment_revision_and_preview_identity(self):
        self.session.mark(dict(self.body, choice="trim", trim=[1.5, 3]))
        self.freeze()
        self.assertEqual(self.entry["cuts"], [[1.5, 3]])
        self.assertEqual(self.entry["references"][0]["path"], self.reference.name)
        self.approve(*self.q, "--approve")
        self.session.mark(dict(self.body, revision=1))
        self.execute_plan(2)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_batch_uses_one_survivor_and_selected_restore(self):
        other = self.root / "second.mp4"
        shutil.copyfile(self.target, other)
        self.reject()
        with self.db:
            self.db.execute(
                "INSERT INTO clips(root,path,generation,size,stamp,protections,companions) VALUES('Test',?,1,?,?, '[]','[]')",
                (other.name, len(self.original), catalog.stamp(other.stat())),
            )
        uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == other.name)
        self.invoke("decide", uid, "--reject")
        p = self.freeze()
        self.assertEqual(p["files"], 2)
        self.approve(*self.q, "--apply")
        self.assertFalse(other.exists())
        self.approve(*self.undo, self.entry["id"], "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertFalse(other.exists())
        self.approve(*self.undo, "--batch", self.rev, "--apply")
        self.assertEqual(other.read_bytes(), self.original)
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_sony_metadata_blocks_planning_and_an_approved_plan(self):
        self.reject()
        self.freeze()
        self.approve(*self.q, "--approve")
        xml = self.root / "editM01.XML"
        xml.write_text("<NonRealTimeMeta/>")
        before = snapshot(self.root)
        (error,) = self.execute_plan(2)["errors"]
        self.assertIn("Companion", error["error"])
        self.assertEqual(snapshot(self.root), before)
        # The catalog still has the scan from before the file appeared.
        plan = ["plan", "--volume", "Test", "--out", self.home / "second.json"]
        (error,) = self.invoke(*plan, code=2)["errors"]
        self.assertIn("Companion", error["error"])
        self.invoke("scan", self.root, "--volume", "Test")
        (error,) = self.invoke(*plan, code=2)["errors"]
        self.assertIn("protected", error["error"])
        self.invoke("decide", self.uid, "--undecided")
        self.invoke("decide", self.uid, "--reject", code=2)
        xml.unlink()
        self.invoke("scan", self.root, "--volume", "Test")
        self.invoke("decide", self.uid, "--reject")
        self.invoke(*plan)

    def test_plan_names_files_that_look_like_part_of_a_clip(self):
        self.reject()
        self.assertEqual(self.freeze()["unmatched"], [])
        # A file of tags export --adjacent does not count, also if it is newer than the plan.
        (self.root / "edit.mp4.pyvidsort.json").write_bytes(b"labels")
        self.assertEqual(self.invoke(*self.q)["unmatched"], [])
        # Each file could be data of edit.mp4 or of a missing copy. The last two are not close.
        names = ["edit copy.XMP", "editM01 2.XML", "editR02.BIM"]
        for name in (*names, "edit2M01.XML", "b 2.xmp"):
            (self.root / name).write_bytes(b"metadata of " + name.encode())
        # A plan from before the files appeared must be reviewed again.
        (error,) = self.invoke(*self.q, code=2)["errors"]
        self.assertIn("Review again", error["error"])
        self.file.unlink()
        self.assertEqual(self.freeze()["unmatched"], names)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main([*map(str, self.show), "--work-dir", str(self.home)]), 0)
        self.assertIn("3 files look like parts of clips", out.getvalue())
        self.assertIn(repr("editM01 2.XML"), out.getvalue())
        self.approve(*self.q, "--apply")
        self.assertFalse(self.target.exists())
        for name in names:
            self.assertEqual((self.root / name).read_bytes(), b"metadata of " + name.encode())

    def test_plan_names_files_only_near_its_clips_and_with_their_folder(self):
        self.proxy.unlink()
        self.reference.unlink()
        for name in ("Copies/edit.mp4", "Copies/old/edit Kopie.mp4", "Copies/old/edit.mp4"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(self.original)
        near = ["Copies/edit.en.srt", "Copies/old/editM01 Kopie.XML"]
        # Clips that stay own these files: the original, another clip and one that is not planned.
        (self.root / "Copies/sea.mp4").write_bytes(b"sea")
        for name in (*near, "edit 2.xmp", "Copies/sea 2.xmp", "Copies/old/sea.en.srt"):
            (self.root / name).write_bytes(b"metadata")
        self.invoke("scan", self.root, "-r", "--volume", "Test")
        planned = ("Copies/edit.mp4", "Copies/old/edit Kopie.mp4")
        for item in self.invoke("find")["items"]:
            if item["path"] in planned:
                self.invoke("decide", item["id"], "--reject")
        with patch.object(plans, "unmatched", wraps=plans.unmatched) as check:
            plan = self.freeze()
        self.assertEqual({r["path"] for r in plan["recordings"]}, set(planned))
        self.assertEqual(plan["unmatched"], near)
        self.assertEqual(
            {c.args[1][0] for c in check.call_args_list}, {"edit.mp4", "edit Kopie.mp4"}
        )
        self.file.unlink()
        self.plan.extend(["--clip", planned[0]])
        self.assertEqual(self.freeze()["unmatched"], near[:1])

    def test_plan_names_files_near_each_clip_of_a_folder(self):
        self.proxy.unlink()
        self.reference.unlink()
        (self.root / "Copies").mkdir()
        for stem in ("edit", "sea"):
            (self.root / "Copies" / (stem + ".mp4")).write_bytes(self.original)
            (self.root / "Copies" / (stem + ".en.srt")).write_bytes(b"text")
        self.invoke("scan", self.root, "-r", "--volume", "Test")
        for item in self.invoke("find")["items"]:
            if item["path"].startswith("Copies/"):
                self.invoke("decide", item["id"], "--reject")
        plan = self.freeze()
        self.assertEqual(len(plan["recordings"]), 2)
        self.assertEqual(plan["unmatched"], ["Copies/edit.en.srt", "Copies/sea.en.srt"])

    def test_bim_and_copied_metadata_block_an_approved_plan(self):
        copy = self.root / "edit 2.mp4"
        self.target = self.target.rename(copy)
        self.proxy.unlink()
        self.reference.write_bytes(self.original)
        self.invoke("scan", self.root, "--volume", "Test")
        (found,) = self.invoke("find", "--path", copy.name)["items"]
        self.invoke("decide", found["id"], "--reject")
        for name in ("editM01 2.XML", "EDITr01 2.bim", "editi01 2.PPN", "editM02 2.klv"):
            with self.subTest(name=name):
                self.file.unlink(missing_ok=True)
                self.freeze()
                self.approve(*self.q, "--approve")
                side = self.root / name
                side.touch()
                (error,) = self.execute_plan(2)["errors"]
                self.assertIn("Companion", error["error"])
                self.assertTrue(copy.exists())
                side.unlink()

    def test_plan_from_an_older_catalog_moves_nothing_beside_a_ppn_or_klv_file(self):
        self.proxy.unlink()
        self.reference.write_bytes(self.original)
        (self.root / "a.mp4").write_bytes(self.original)
        scan = ["scan", self.root, "--volume", "Test"]
        plan = ["plan", "--volume", "Test", "--out", self.home / "second.json"]
        for name in ("editI01.PPN", "editM02.KLV"):
            with self.subTest(name=name):
                side = self.root / name
                side.write_bytes(b"picture pointers")
                self.file.unlink(missing_ok=True)
                with before_ppn_and_klv():
                    self.assertEqual(self.invoke(*scan)["protected"], {})
                    ids = {i["path"]: i["id"] for i in self.invoke("find")["items"]}
                    for clip in ("a.mp4", "edit.mp4"):
                        self.invoke("decide", ids[clip], "--reject")
                    self.assertEqual(self.freeze()["files"], 2)
                    self.approve(*self.q, "--approve")
                before = snapshot(self.root)
                # The catalog and the approved plan are from the older version.
                for command in (plan, self.q):
                    (error,) = self.invoke(*command, code=2)["errors"]
                    self.assertIn("Companion file", error["error"])
                (error,) = self.execute_plan(2)["errors"]
                self.assertIn("Companion file", error["error"])
                self.assertEqual(snapshot(self.root), before)
                self.assertEqual(self.invoke(*scan)["protected"], {"edit.mp4": ["companion"]})
                (error,) = self.invoke(*plan, code=2)["errors"]
                self.assertIn("Protected since the review: 1 of 2", error["error"])
                self.assertEqual(snapshot(self.root), before)
                side.unlink()

    def test_ppn_file_that_an_earlier_version_left_blocks_purge_but_not_restore(self):
        self.proxy.unlink()
        side = self.root / "editI01.PPN"
        side.write_bytes(b"picture pointers")
        self.reference.write_bytes(self.original)
        with before_ppn_and_klv():
            self.invoke("scan", self.root, "--volume", "Test")
            (item,) = self.invoke("find", "--path", "edit.mp4")["items"]
            self.invoke("decide", item["id"], "--reject")
            self.freeze()
            self.approve(*self.q, "--apply")
        self.assertFalse(self.target.exists())
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        (blocked,) = service.preview({"ids": [self.entry["id"]], "goal_bytes": 0})["blocked"]
        self.assertIn("Companion or hold present at the former path.", blocked["error"])
        self.approve(*self.undo, self.entry["id"], "--apply")
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(side.read_bytes(), b"picture pointers")
        data = self.invoke("scan", self.root, "--volume", "Test")
        self.assertEqual(data["protected"], {"edit.mp4": ["companion"]})

    def test_relative_selection_and_unexpected_companion(self):
        self.reject()
        self.invoke(*self.plan, "--clip", "../edit.mp4", code=2)
        self.plan.extend(["--clip", self.target.name])
        self.assertEqual(self.freeze()["selection"], [self.target.name])
        self.approve(*self.q, "--approve")
        self.proxy.write_bytes(b"changed")
        self.execute_plan(2)
        self.assertTrue(self.target.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_trim_can_be_restored_after_a_new_device_number(self):
        before = self.trimmed()
        self.renumber()
        edit = self.root / self.entry["output"]
        content = edit.read_bytes()
        args = [*self.undo, self.entry["id"], "--at-root", self.root]
        edit.write_bytes(b"changed")
        self.invoke(*args, code=2)
        self.assertFalse(self.target.exists())
        edit.unlink()
        self.invoke(*args, code=2)
        edit.write_bytes(content)
        self.invoke(*args, code=2)

        # The recreated edit has another file number. Record it as the published one.
        info = edit.stat()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            row = json.loads(db.execute("SELECT data FROM operations").fetchone()[0])
            row["edited"][1:4] = [info.st_ino, info.st_size, info.st_mtime_ns]
            db.execute("UPDATE operations SET data=?", (json.dumps(row),))
        # The manifest was written before the move, so it lacks these two fields.
        saved = {k: v for k, v in row.items() if k not in ("state", "stored_stamp")}
        (self.root / row["archive"] / "recovery.json").write_text(json.dumps(saved))
        self.approve(*args, "--apply")
        self.assertEqual(self.target.read_bytes(), before)
        self.assertFalse(edit.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_unpublished_trim_can_be_restored_after_a_new_device_number(self):
        move = quarantine.move

        def unplug(src, name, dst, target):
            if name == "edit.mp4":
                raise OSError("lost drive")
            move(src, name, dst, target)

        with patch.object(quarantine, "move", unplug):
            before = self.trimmed(code=1)
        self.assertFalse((self.root / self.entry["output"]).exists())
        self.renumber()
        args = [*self.undo, self.entry["id"], "--at-root", self.root]
        self.approve(*args, "--apply", answers=["SAME DRIVE RESTORE 1"])
        self.assertEqual(self.target.read_bytes(), before)
        self.assertFalse((self.root / self.entry["output"]).exists())

    def trimmed(self, code=0):
        self.target.unlink()
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=128x72:r=10:d=7",
                "-f",
                "lavfi",
                "-i",
                "sine=d=7",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-c:a",
                "aac",
                str(self.target),
            ],
            check=True,
        )
        before = self.target.read_bytes()
        self.inventory()
        session = Session(self.db, self.home, self.result)
        session.mark(dict(self.body, key=next(iter(session.items)), choice="trim", trim=[1.5, 3]))
        self.freeze()
        self.approve(*self.q, "--apply", code=code)
        # The edit is published before the original moves.
        self.assertEqual(self.target.exists(), code != 0)
        self.assertEqual((self.root / self.entry["output"]).exists(), code == 0)
        return before

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_frozen_segment_edit_and_restore(self):
        before = self.trimmed()
        self.target.write_bytes(b"newer version")
        self.approve(*self.undo, self.entry["id"], "--keep-both", "--apply")
        self.assertEqual(self.target.read_bytes(), b"newer version")
        self.assertFalse((self.root / self.entry["output"]).exists())
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        preview = service.preview({"ids": [self.entry["id"]], "goal_bytes": 0})
        proof = preview["items"][0]
        restored = self.root / proof["survivor"]
        self.assertEqual(proof["kind"], "restored original")
        self.assertEqual(restored.read_bytes(), before)
        self.assertFalse(service.commit(confirmation(preview))["errors"])
        self.assertEqual(self.target.read_bytes(), b"newer version")
        self.assertEqual(restored.read_bytes(), before)

    def test_read_budget_and_invalid_goal(self):
        self.reject()
        self.invoke(*self.plan, "--max-bytes", "1", code=2)
        self.assertFalse(self.file.exists())
        self.assertRaises(ValueError, plans.size, "-1GiB")
