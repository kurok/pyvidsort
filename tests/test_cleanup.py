"""Safety tests for review plans, real edits and interrupted reversible moves."""

import fcntl
import json
import os
import shutil
import subprocess
from unittest import skipUnless
from unittest.mock import patch

from pyvidsort import catalog, quarantine
from pyvidsort.cleanup import Cleanup, intervals
from pyvidsort.cli import parser, run
from pyvidsort.purge import Purge
from pyvidsort.review import Session, Stale
from tests.test_web import ReviewFixture


class CleanupTests(ReviewFixture):
    def test_mac_rename_capability_needs_valid_positive_flag(self):
        def query(folder, attrs, result, size, flags):
            result[0], result[2], result[6] = size, supported, valid
            return 0

        with (
            patch("pyvidsort.quarantine.sys.platform", "darwin"),
            patch("pyvidsort.quarantine.ctypes.CDLL") as libc,
            self.target.open("rb") as src,
        ):
            libc.return_value.fgetattrlist.side_effect = query
            supported = valid = 0x00080000
            quarantine.require_moves(src.fileno())
            for supported, valid in [(0, 0x00080000), (0x00080000, 0), (0, 0)]:
                with self.assertRaisesRegex(Stale, "exclusive rename"):
                    quarantine.require_moves(src.fileno())
            libc.return_value.fgetattrlist.side_effect = None
            libc.return_value.fgetattrlist.return_value = -1
            with self.assertRaisesRegex(Stale, "Cannot verify"):
                quarantine.require_moves(src.fileno())

    def test_lost_move_support_blocks_before_creating_any_staging_files(self):
        self.approve(False)
        with patch.object(quarantine, "require_moves", side_effect=Stale("Review only")):
            self.assertTrue(self.service.preview()["blocked"])
            with self.assertRaises(Stale):
                self.service.commit(self.apply)
        self.assertFalse((self.root / quarantine.VAULT).exists())
        self.assertFalse(self.service.journal.records())

    def test_offline_attempt_consumes_approval(self):
        self.approve()
        with (
            patch.object(self.session, "check_volume", side_effect=Stale("offline")),
            self.assertRaisesRegex(Stale, "offline"),
        ):
            self.service.commit(self.apply)
        with self.assertRaisesRegex(Stale, "Confirmation invalid"):
            self.service.commit(self.apply)
        self.assertTrue(self.target.exists())

    def approve(self, whole=True):
        if whole:
            self.row["interval"] = [0, 7]
        self.session = Session(self.db, self.home, self.result)
        self.service = Cleanup(self.session, True)
        self.body.update(key=next(iter(self.session.items)), choice="delete")
        self.session.mark(self.body)
        self.preview = self.service.preview()
        self.file = self.preview["files"][0]
        self.apply = {"ticket": self.file["ticket"], "confirm": "APPLY"}

    def undo(self, service=None):
        service = service or self.service
        ticket = service.preview()["history"][0]["ticket"]
        return service.commit({"ticket": ticket, "confirm": "RESTORE"})

    def test_merged_intervals_and_keep_conflict(self):
        self.assertEqual(intervals([[1, 3], [2, 4], [4, 6]], 7, []), ([[1, 6]], [[0, 1], [6, 7]]))
        with self.assertRaises(Stale):
            intervals([[1, 3]], 7, [[2, 4]])
        for cut in ([-1, 3], [6, 8], [1, 1], [1, float("nan")]):
            with self.assertRaises(Stale):
                intervals([cut], 7, [])

    def test_empty_then_read_only_and_estimates(self):
        only = Cleanup(self.session)
        self.assertFalse(only.preview()["files"])
        self.session.mark(dict(self.body, choice="trim", trim=[1.5, 3]))
        preview = only.preview()
        self.assertEqual(preview["files"][0]["retain"], [[0, 1.5], [3, 7]])
        self.assertEqual(preview["potential_bytes"], 2)
        self.assertEqual(preview["extra_bytes"], 8)
        self.assertNotIn("ticket", preview["files"][0])
        with self.assertRaises(Stale):
            only.commit({"ticket": "x", "confirm": "APPLY"})
        self.assertFalse((self.root / quarantine.VAULT).exists())
        self.assertFalse((self.home / "cleanup.sqlite").exists())
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_quarantine_restart_restore_and_replay(self):
        self.approve()
        self.assertEqual(self.preview["immediate_bytes"], 0)
        self.assertEqual(self.file["potential_bytes"], 10)
        self.assertIsNone(self.file["output"])
        self.assertEqual(self.service.commit(self.apply)["state"], "applied")
        self.assertFalse(self.target.exists())
        self.assertEqual((self.root / self.file["archive"]).read_bytes(), b"0123456789")
        with self.assertRaises(Stale):
            self.service.commit(self.apply)
        self.assertEqual(self.reference.read_bytes(), b"reference")
        self.assertEqual(self.proxy.read_bytes(), b"preview")
        recovered = Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)
        self.assertEqual(self.undo(recovered)["state"], "restored")
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        self.assertNotIn("ticket", recovered.preview()["history"][0])

    def test_confirmation_tamper_expiry_and_changed_marks(self):
        self.approve()
        for bad in (dict(self.apply, path="../x"), dict(self.apply, ticket="unknown")):
            with self.assertRaises(Stale):
                self.service.commit(bad)
        with (
            patch("pyvidsort.cleanup.time.monotonic", return_value=float("inf")),
            self.assertRaises(Stale),
        ):
            self.service.commit(self.apply)
        new = self.service.preview()["files"][0]["ticket"]
        with self.assertRaises(Stale):
            self.service.commit({"ticket": new, "confirm": "yes"})
        new = self.service.preview()["files"][0]["ticket"]
        self.session.mark(dict(self.body, revision=1, choice="keep"))
        with self.assertRaises(Stale):
            self.service.commit({"ticket": new, "confirm": "APPLY"})
        self.assertTrue(self.target.exists())

    def test_busy_low_space_and_source_replacement(self):
        self.approve()
        with (self.home / "worker.lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            with self.assertRaises(Stale):
                self.service.commit(self.apply)
        with patch("pyvidsort.cleanup.shutil.disk_usage") as disk:
            disk.return_value.free = 1
            self.assertTrue(self.service.preview()["blocked"])
            with self.assertRaises(Stale):
                self.service.commit(self.apply)
        self.target.unlink()
        self.target.symlink_to(self.reference)
        self.assertTrue(self.service.preview()["blocked"])
        self.assertEqual(self.reference.read_bytes(), b"reference")

    def test_lock_and_missing_reference(self):
        self.approve()
        lock = self.target.with_suffix(".lock")
        lock.touch()
        with self.assertRaises(Stale):
            self.service.commit(self.apply)
        lock.unlink()
        self.reference.unlink()
        self.assertTrue(self.service.preview()["blocked"])
        self.assertTrue(self.target.exists())

    def test_protection_added_after_preview(self):
        self.approve()
        with self.db:
            self.db.execute(
                "UPDATE clips SET protections=? WHERE path=?", ('["protected"]', self.target.name)
            )
        with self.assertRaises(Stale):
            self.service.commit(self.apply)
        self.assertTrue(self.target.exists())

    @skipUnless(os.geteuid() != 0, "Root bypasses mode bits")
    def test_read_only_directory(self):
        self.approve()
        self.root.chmod(0o555)
        try:
            self.assertTrue(self.service.preview()["blocked"])
            with self.assertRaises(Stale):
                self.service.commit(self.apply)
        finally:
            self.root.chmod(0o700)
        self.assertTrue(self.target.exists())

    def test_reused_mount_point(self):
        self.approve()
        offline = self.root.parent / "offline"
        self.root.rename(offline)
        self.root.mkdir()
        self.target.write_bytes(b"replacement")
        with self.assertRaises(Stale):
            self.service.commit(self.apply)
        self.assertEqual((offline / self.target.name).read_bytes(), b"0123456789")
        self.assertEqual(self.target.read_bytes(), b"replacement")

    def test_new_hold_during_journal_write_prevents_quarantine(self):
        self.approve()
        save = self.service.journal.save
        hold = self.target.with_suffix(".keep")

        def late_hold(record, state):
            save(record, state)
            if state == "prepared":
                hold.touch()

        with patch.object(self.service.journal, "save", late_hold), self.assertRaises(Stale):
            self.service.commit(self.apply)
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        self.assertEqual(self.service.journal.records()[0]["state"], "prepared")
        with self.assertRaises(Stale):
            self.service.commit(self.apply)
        self.assertEqual(self.undo()["state"], "restored")
        self.assertTrue(hold.exists())

    def test_root_reused_after_prepared_or_restoring_intent(self):
        self.approve()
        offline = self.root.with_name("offline")
        save = self.service.journal.save

        def swap(record, state):
            save(record, state)
            if state not in {"prepared", "restoring"}:
                return
            self.root.rename(offline)
            self.root.mkdir()
            self.target.write_bytes(b"unrelated")

        with patch.object(self.service.journal, "save", swap), self.assertRaises(Stale):
            self.service.commit(self.apply)
        self.assertEqual((offline / self.target.name).read_bytes(), b"0123456789")
        self.assertEqual(self.target.read_bytes(), b"unrelated")
        self.root.rename(self.root.with_name("replacement"))
        offline.rename(self.root)
        self.undo()
        plan = self.service.preview()["files"][0]
        self.service.commit({"ticket": plan["ticket"], "confirm": "APPLY"})
        with patch.object(self.service.journal, "save", swap), self.assertRaises(Stale):
            self.undo()
        self.assertEqual(self.target.read_bytes(), b"unrelated")
        self.assertFalse((offline / self.target.name).exists())
        self.assertEqual((offline / plan["archive"]).read_bytes(), b"0123456789")
        self.root.rename(self.root.with_name("second-replacement"))
        offline.rename(self.root)
        self.assertEqual(self.undo()["state"], "restored")
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_rescan_or_quarantine_symlink(self):
        self.approve()
        (self.root / quarantine.VAULT).symlink_to(self.home)
        with self.assertRaises(OSError):
            self.service.commit(self.apply)
        catalog.begin(self.db, "Test", self.root, False)
        with self.assertRaises(Stale):
            self.service.preview()
        self.assertTrue(self.target.exists())

    def test_colliding_restore_and_modified_quarantine(self):
        self.approve()
        self.service.commit(self.apply)
        self.target.write_bytes(b"different")
        with self.assertRaises(Stale):
            self.undo()
        self.assertEqual(self.target.read_bytes(), b"different")
        self.target.unlink()
        (self.root / self.file["archive"]).write_bytes(b"tampered!!")
        with self.assertRaises(Stale):
            self.undo()
        self.assertFalse(self.target.exists())

    def test_interruption_after_move(self):
        self.approve()
        move = quarantine.move

        def interrupted(*args):
            move(*args)
            raise OSError("interrupted")

        with patch.object(quarantine, "move", interrupted), self.assertRaises(OSError):
            self.service.commit(self.apply)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.service.preview()["history"][0]["state"], "prepared")
        self.undo(Cleanup(self.session, True))
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_failed_render_leaves_original(self):
        self.approve(False)
        with (
            patch.object(quarantine, "render", side_effect=Stale("encoder error")),
            self.assertRaises(Stale),
        ):
            self.service.commit(self.apply)
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        self.assertFalse((self.root / self.file["output"]).exists())

    def test_changed_staging_file_cannot_replace_the_checked_edit(self):
        self.approve(False)
        save = self.service.journal.save

        def swap(record, state):
            save(record, state)
            if state == "prepared":
                staged = self.root / record["archive"] / "edit.mp4"
                staged.rename(staged.with_name("previous.mp4"))
                staged.write_bytes(b"unexpected")

        with (
            patch.object(
                quarantine, "render", lambda src, dest, *args: os.write(dest.fileno(), b"test edit")
            ),
            patch.object(self.service.journal, "save", swap),
            self.assertRaisesRegex(Stale, "Staged edit"),
        ):
            self.service.commit(self.apply)
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        self.assertFalse((self.root / self.file["output"]).exists())

    def test_space_lost_after_first_move_blocks_publication_but_allows_undo(self):
        self.approve(False)
        move = quarantine.move
        with patch.object(quarantine, "available", return_value=quarantine.RESERVE + 100) as space:

            def lose_space(*args):
                move(*args)
                space.return_value = 1

            with (
                patch.object(
                    quarantine,
                    "render",
                    lambda src, dest, *args: os.write(dest.fileno(), b"test edit"),
                ),
                patch.object(quarantine, "move", lose_space),
                self.assertRaisesRegex(Stale, "reserve"),
            ):
                self.service.commit(self.apply)
            self.assertFalse((self.root / self.file["output"]).exists())
            self.assertEqual((self.root / self.file["archive"]).read_bytes(), b"0123456789")
            self.assertEqual(self.undo()["state"], "restored")
            self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_http_preview_and_approval(self):
        self.approve()
        self.launch(allow_cleanup=True)
        path = "/api/cleanup"
        self.assertEqual(self.request(path)[0], 403)
        data = json.loads(self.request(path, self.auth)[2])
        body = json.dumps({"ticket": data["files"][0]["ticket"], "confirm": "APPLY"})
        headers = {**self.auth, "Content-Type": "application/json"}
        self.assertEqual(self.request(path, headers, body, "POST")[0], 403)
        headers["Origin"] = self.server.origin
        self.assertEqual(self.request(path, headers, body, "POST")[0], 200)
        self.assertEqual(self.request(path, headers, body, "POST")[0], 409)
        self.undo()

    def test_preview_server_rejects_writes(self):
        self.approve()
        self.launch()
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}
        self.assertEqual(
            self.request("/api/cleanup", headers, json.dumps(self.apply), "POST")[0], 403
        )
        self.assertTrue(self.target.exists())

    @skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_real_trim_and_delete_with_original_audio_and_undo(self):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=24:duration=7",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=7",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                self.target,
            ],
            check=True,
        )
        original = self.target.read_bytes()
        self.inventory()
        self.result["queue"].append(dict(self.row, rank=2, interval=[4, 6]))
        self.approve(False)
        key = list(self.session.items)[1]
        self.session.mark(dict(self.body, key=key, choice="trim", trim=[4.5, 5]))
        preview = self.service.preview()
        self.assertEqual(len(preview["files"]), 1)
        row = preview["files"][0]
        self.assertEqual(row["removed_seconds"], 3)
        self.service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        edited = self.root / row["output"]
        data = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-of",
                    "json",
                    "-show_entries",
                    "format=duration:stream=codec_name",
                    edited,
                ]
            )
        )
        self.assertAlmostEqual(float(data["format"]["duration"]), 4, delta=0.1)
        self.assertEqual([s["codec_name"] for s in data["streams"]], ["h264", "aac"])
        purge = Purge(self.session)
        selection = {"ids": [row["id"]], "goal_bytes": 0}
        preview = purge.preview(selection)
        self.assertEqual(preview["items"][0]["cuts"], row["cuts"])
        with self.assertRaises(Stale):
            purge.commit(
                {"ticket": preview["ticket"], "confirm": preview["phrase"], "acknowledgments": []}
            )
        # Even a valid loss acknowledgment cannot permit a missing retained edit.
        preview = purge.preview(selection)
        moved = edited.rename(self.root / "offline.mp4")
        result = purge.commit(
            {
                "ticket": preview["ticket"],
                "confirm": preview["phrase"],
                "acknowledgments": [preview["items"][0]["ack"]],
            }
        )
        self.assertTrue(result["errors"])
        moved.rename(edited)
        self.assertEqual((self.root / row["archive"]).read_bytes(), original)

        def rescan(*extra):
            return run(
                parser().parse_args(
                    [
                        "scan",
                        str(self.root),
                        "--details",
                        "--volume",
                        "Test",
                        "--work-dir",
                        str(self.home),
                        *extra,
                    ]
                )
            )

        lookalike = self.root / "holiday.review-ab123456.mp4"
        lookalike.write_bytes(b"unrelated")
        before = catalog.stamp(edited.stat())
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            report = rescan()
        self.assertEqual(report["excluded_edits"], 1)
        self.assertEqual(report["excluded_edit_bytes"], edited.stat().st_size)
        self.assertEqual(
            {x["path"] for x in report["clips"]}, {self.reference.name, lookalike.name}
        )
        self.assertEqual(report["metrics"]["charged_bytes"], 0)
        included = rescan("--include-edits")
        self.assertEqual(included["excluded_edits"], 0)
        self.assertIn("generated review edit", included["protected"][edited.name])
        self.assertEqual(catalog.stamp(edited.stat()), before)
        with self.assertRaises(Stale):
            self.undo()
        self.undo(Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True))
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(edited.exists())
        edited.write_bytes(b"replacement at a previously generated path")
        report = rescan()
        self.assertEqual(report["excluded_edits"], 0)
        self.assertIn(edited.name, {x["path"] for x in report["clips"]})
