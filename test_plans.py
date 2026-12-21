"""Exercise the CLI and approval boundary only on temporary copies."""

import io
import json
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
from test_inventory import snapshot
from test_purge import confirmation
from test_web import ReviewFixture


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
    def test_frozen_segment_edit_and_restore(self):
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
        self.approve(*self.q, "--apply")
        self.assertFalse(self.target.exists())
        self.assertTrue((self.root / self.entry["output"]).exists())
        self.approve(*self.undo, self.entry["id"], "--apply")
        self.assertEqual(self.target.read_bytes(), before)
        self.assertFalse((self.root / self.entry["output"]).exists())

    def test_read_budget_and_invalid_goal(self):
        self.reject()
        self.invoke(*self.plan, "--max-bytes", "1", code=2)
        self.assertFalse(self.file.exists())
        self.assertRaises(ValueError, plans.size, "-1GiB")
