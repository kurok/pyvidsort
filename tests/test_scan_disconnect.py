"""Exercise inventory races with disposable directories and no external media."""

import errno
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, media
from pyvidsort.cli import main
from pyvidsort.resources import Budget
from pyvidsort.scan import scan


class DisconnectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / "input"
        self.home = self.base / "work"
        for branch in ("a", "b"):
            folder = self.root / branch
            folder.mkdir(parents=True)
            (folder / "take.mp4").write_bytes(b"original")
        self.scan()
        self.uid = self.invoke("find", "--path", "b/take.mp4")["items"][0]["id"]
        self.invoke("tag", "add", self.uid, "--tag", "coast")

    def invoke(self, *args, code=0, text=False):
        out = io.StringIO()
        options = [] if text else ["--json"]
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            status = main([*map(str, args), "--work-dir", str(self.home), *options])
        self.assertEqual(status, code, out.getvalue())
        return out.getvalue() if text else json.loads(out.getvalue())

    def scan(self, *args, code=0):
        return self.invoke("scan", self.root, "-r", "--volume", "Trial", *args, code=code)

    def verify_interruption(self):
        state = self.invoke("catalog", "stats")["roots"][0]
        self.assertEqual(state["state"], "incomplete")
        self.assertEqual(state["catalog_entries"], 2)
        with patch.object(media, "open_checked", side_effect=AssertionError):
            self.assertEqual(self.invoke("find")["files"], 0)
            self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
            (item,) = self.invoke("find", "--tag", "coast", "--include-offline")["items"]
            self.assertFalse(item["online"])
            self.assertFalse(item["complete"])
            self.assertEqual(item["id"], self.uid)
            self.assertIn("scan incomplete", self.invoke("find", "--offline-only", text=True))
            self.invoke("decide", self.uid, "--keep", code=2)
            self.invoke("duplicates", "--volume", "Trial", code=2)
        self.assertTrue(self.scan()["complete"])
        self.assertEqual(self.invoke("find", "--tag", "coast")["items"][0]["id"], self.uid)
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 0)
        self.assertEqual(
            self.invoke("duplicates", "--volume", "Trial")["logical_potential_bytes"], 8
        )

    @contextmanager
    def substitute(self, folder):
        parked = self.base / "parked"
        replacement = self.base / "replacement"
        replacement.mkdir()
        (replacement / "foreign.mp4").write_bytes(b"temporary")
        folder.rename(parked)
        replacement.rename(folder)
        try:
            yield
        finally:
            folder.rename(replacement)
            parked.rename(folder)

    def test_root_replaced_only_while_enumerating(self):
        walk = os.fwalk

        def switched(*args, **kwargs):
            with self.substitute(self.root):
                yield from walk(*args, **kwargs)

        with patch.object(os, "fwalk", switched):
            report = self.scan("--details", code=1)
        self.assertEqual(report["clips"], [])
        self.assertFalse(report["complete"])
        self.verify_interruption()

    def test_subdirectory_replaced_before_descent(self):
        walk = os.fwalk

        def switched(*args, **kwargs):
            stream = walk(*args, **kwargs)
            yield next(stream)
            with self.substitute(self.root / "b"):
                yield from stream

        with patch.object(os, "fwalk", switched):
            report = self.scan("--details", code=1)
        self.assertEqual([i["path"] for i in report["clips"]], ["a/take.mp4"])
        self.verify_interruption()

    def test_missing_walk_is_different_from_empty_directory(self):
        with patch.object(os, "fwalk", return_value=iter([])):
            report = self.scan(code=1)
        self.assertTrue(report["errors"])
        self.verify_interruption()
        self.root.rename(self.base / "old")
        self.root.mkdir()
        report = self.scan("--confirm-root")
        self.assertTrue(report["complete"])
        self.assertEqual(self.invoke("catalog", "stats")["roots"][0]["catalog_entries"], 0)

    def test_replacement_before_probe_loss_keeps_old_offline_tag_until_success(self):
        path = self.root / "b" / "take.mp4"
        path.write_bytes(b"new recording")
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", side_effect=OSError(errno.EIO, "disconnect")),
        ):
            report = self.scan("--profile", "light", "--details", code=1)
        self.assertFalse(report["complete"])
        self.assertEqual([c["size"] for c in report["clips"]], [8, 13])
        (old,) = self.invoke("find", "--offline-only", "--tag", "coast")["items"]
        self.assertEqual((old["id"], old["bytes"], old["complete"]), (self.uid, 8, False))
        self.invoke("decide", self.uid, "--keep", code=2)

        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value={"duration": 5, "streams": []}),
        ):
            report = self.scan("--profile", "light", "--details")
        self.assertTrue(report["complete"])
        self.assertEqual(report["clips"][1]["metadata"]["duration"], 5)
        (new,) = self.invoke("find", "--path", "b/take.mp4")["items"]
        self.assertNotEqual(new["id"], self.uid)
        self.assertEqual((new["bytes"], new["duration"]), (13, 5))
        self.assertEqual(self.invoke("find", "--tag", "coast", "--include-offline")["files"], 0)

    def test_original_returns_after_replacement_was_probed(self):
        folder = self.root / "b"
        with self.substitute(folder):
            (folder / "take.mp4").write_bytes(b"another version")
            with (
                patch.object(media, "tool", return_value="version fd"),
                patch.object(media, "probe", return_value={"duration": 7, "streams": []}),
                patch.object(
                    catalog, "identity", side_effect=[catalog.identity(self.root), (0, 0)]
                ),
            ):
                report = self.scan("--profile", "light", "--details", code=1)
            self.assertFalse(report["complete"])
            self.assertEqual(report["clips"][-1]["metadata"]["duration"], 7)
        (old,) = self.invoke("find", "--offline-only", "--tag", "coast")["items"]
        self.assertEqual(old["id"], self.uid)
        self.assertIsNone(old["duration"])
        self.assertTrue(self.scan()["complete"])
        (restored,) = self.invoke("find", "--tag", "coast")["items"]
        self.assertEqual(restored["id"], self.uid)
        self.assertIsNone(restored["duration"])

    def test_confirmed_remap_waits_for_complete_inventory_and_probe(self):
        original = self.root
        self.root = original.rename(self.base / "remounted")
        (self.root / "extra.mp4").write_bytes(b"new")
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE clips SET probe_key='old', metadata='{}'")
            db.execute("INSERT INTO signatures SELECT root,path,'auto','k','{}' FROM clips")
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", side_effect=[{"duration": 3}, OSError("disconnect")]),
        ):
            result = self.scan("--confirm-root", "--profile", "light", "--details", code=1)
        self.assertFalse(result["complete"])
        self.assertIsNone(result["labels"])
        self.assertEqual(
            [row["path"] for row in result["clips"]], ["a/take.mp4", "b/take.mp4", "extra.mp4"]
        )
        self.assertEqual(result["clips"][-1]["metadata"], {"duration": 3})
        (old,) = self.invoke("find", "--offline-only", "--tag", "coast")["items"]
        self.assertEqual((old["id"], old["complete"]), (self.uid, False))
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
        with closing(catalog.connect(self.home)) as db:
            root = db.execute("SELECT * FROM roots").fetchone()
            self.assertEqual((root["path"], root["refresh"]), (str(original), 1))
            self.assertEqual(db.execute("SELECT count(metadata) FROM clips").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT 1 FROM signatures").fetchone())
        self.scan(code=2)
        result = self.scan("--confirm-root")
        self.assertTrue(result["complete"])
        self.assertEqual(result["labels"]["moved"], 1)
        self.assertEqual(self.invoke("find")["files"], 3)
        (new,) = self.invoke("find", "--path", "b/take.mp4")["items"]
        self.assertNotEqual(new["id"], self.uid)
        # The same file in a renamed folder. Only its new ID has the tag.
        (tagged,) = self.invoke("find", "--tag", "coast", "--include-offline")["items"]
        self.assertEqual(tagged["id"], new["id"])
        self.assertEqual(self.invoke("history")["files"], 0)

    def test_remap_publication_rolls_back_mapping_and_rows_together(self):
        with self.substitute(self.root), closing(catalog.connect(self.home)) as db:
            db.execute(
                """CREATE TEMP TRIGGER fail_completion BEFORE UPDATE OF complete ON roots
                   WHEN NEW.complete=1 BEGIN SELECT RAISE(ABORT,'stop'); END"""
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "stop"):
                scan(db, self.root, "Trial", Budget(self.home), confirm=True)
            self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
            (old,) = self.invoke("find", "--offline-only", "--tag", "coast")["items"]
            self.assertEqual(old["id"], self.uid)
            db.execute("DROP TRIGGER fail_completion")
            result = scan(db, self.root, "Trial", Budget(self.home), confirm=True)
            self.assertTrue(result["complete"])
            (new,) = self.invoke("find")["items"]
            self.assertEqual(new["path"], "foreign.mp4")

    def test_process_exit_during_remap_keeps_only_original_catalog(self):
        with self.substitute(self.root):
            for i in range(200):
                (self.root / f"{i:03}.mp4").write_bytes(b"new")
            self.exit_after_checkpoint(confirm=True)
            self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
            self.scan(code=2)
        self.verify_interruption()

    def test_process_exit_after_inventory_checkpoint_preserves_prior_identity(self):
        replacement = self.base / "other.mp4"
        replacement.write_bytes(b"replaced")
        replacement.replace(self.root / "b" / "take.mp4")
        tail = self.root / "c"
        tail.mkdir()
        for i in range(199):
            (tail / f"{i:03}.mp4").write_bytes(b"test")
        self.exit_after_checkpoint(confirm=False)
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 200)
        (item,) = self.invoke("find", "--offline-only", "--tag", "coast")["items"]
        self.assertEqual(item["id"], self.uid)
        self.assertFalse(item["complete"])
        self.assertTrue(self.scan()["complete"])
        self.assertEqual(self.invoke("find")["files"], 201)
        self.assertEqual(self.invoke("find", "--tag", "coast")["files"], 0)

    def exit_after_checkpoint(self, confirm):
        code = """
import os, sys
from pathlib import Path
from pyvidsort import catalog
from pyvidsort.resources import Budget
from pyvidsort.scan import scan
root, home = map(Path, sys.argv[1:3])
def stop(message):
    if message == "Inventoried 200 videos":
        os._exit(83)
scan(catalog.connect(home), root, "Trial", Budget(home), recursive=True, progress=stop,
     confirm=sys.argv[3] == "True")
"""
        child = subprocess.run(
            [sys.executable, "-c", code, self.root, self.home, str(confirm)], check=False
        )
        self.assertEqual(child.returncode, 83)

    def test_failed_publication_rolls_back_replacement_and_pruning_together(self):
        (self.root / "a" / "take.mp4").rename(self.base / "parked")
        (self.root / "b" / "take.mp4").write_bytes(b"different")
        with closing(catalog.connect(self.home)) as db:
            db.execute(
                """CREATE TEMP TRIGGER fail_completion BEFORE UPDATE OF complete ON roots
                   WHEN NEW.complete=1 BEGIN SELECT RAISE(ABORT,'stop'); END"""
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "stop"):
                scan(db, self.root, "Trial", Budget(self.home), recursive=True)
            self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
            (old,) = self.invoke("find", "--offline-only", "--tag", "coast")["items"]
            self.assertEqual(old["id"], self.uid)
            db.execute("DROP TRIGGER fail_completion")
            result = scan(db, self.root, "Trial", Budget(self.home), recursive=True)
            self.assertTrue(result["complete"])
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_temp_master").fetchall())
        (new,) = self.invoke("find")["items"]
        self.assertNotEqual(new["id"], self.uid)
        self.assertEqual(new["bytes"], 9)

    def test_silent_early_end_keeps_the_unvisited_branch(self):
        walk = os.fwalk

        def interrupted(*args, **kwargs):
            stream = walk(*args, **kwargs)
            try:
                yield next(stream)
                yield next(stream)
            finally:
                stream.close()

        with patch.object(os, "fwalk", interrupted):
            report = self.scan(code=1)
        self.assertEqual(report["files"], 1)
        self.verify_interruption()

    def test_unreadable_directory_preserves_the_tagged_clip(self):
        folder = self.root / "b"
        mode = folder.stat().st_mode & 0o777
        try:
            folder.chmod(0)
            if os.access(folder, os.R_OK):
                self.skipTest("Current account can bypass directory permissions")
            report = self.scan(code=1)
            self.assertFalse(report["complete"])
            self.assertEqual(report["files"], 1)
        finally:
            folder.chmod(mode)
        self.verify_interruption()

    def test_stable_decoder_failure_is_local_and_only_corruption_is_cached(self):
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(
                media,
                "probe",
                side_effect=[media.UnsupportedMedia("broken"), media.ProbeTimeout("deadline")],
            ),
        ):
            report = self.scan("--profile", "light", code=1)
        self.assertTrue(report["complete"])
        self.assertEqual(
            report["recording_issues"], {"a/take.mp4": "broken", "b/take.mp4": "deadline"}
        )
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(media, "probe", return_value={"duration": 4}) as probe,
        ):
            repeat = self.scan("--profile", "light", code=1)
        self.assertEqual(probe.call_count, 1)
        self.assertTrue(repeat["complete"])
        self.assertEqual(repeat["recording_issues"], {"a/take.mp4": "broken"})

    def test_unplug_while_probing_is_not_a_broken_recording(self):
        for fault in (errno.EIO, errno.ENODEV, errno.ETIMEDOUT, errno.EACCES):
            with (
                self.subTest(errno=fault),
                patch.object(media, "tool", return_value="test fd"),
                patch.object(
                    media, "probe", side_effect=OSError(fault, "drive unavailable")
                ) as probe,
            ):
                report = self.scan("--profile", "light", code=1)
                self.assertFalse(report["complete"])
                self.assertEqual(probe.call_count, 1)
                self.assertEqual(report["recording_issues"], {})
                self.verify_interruption()

    def test_file_without_read_access_protects_only_that_clip(self):
        denied = self.root / "a" / "take.mp4"
        mode = denied.stat().st_mode & 0o777
        found = {"duration": 4, "streams": [{"codec_type": "video"}]}
        try:
            denied.chmod(0)
            if os.access(denied, os.R_OK):
                self.skipTest("Current account can bypass file permissions")
            # Neither the repeated scan nor the deeper profile may reuse the failure.
            for profile, probes in (("light", 1), ("light", 0), ("deep", 1)):
                with (
                    self.subTest(profile=profile, probes=probes),
                    patch.object(media, "tool", return_value="test fd"),
                    patch.object(media, "probe", return_value=found) as probe,
                ):
                    report = self.scan("--profile", profile, "--details", code=1)
                    self.assertTrue(report["complete"])
                    self.assertEqual(probe.call_count, probes)
                    self.assertEqual(report["planned_probes"], probes + 1)
                    self.assertEqual(list(report["recording_issues"]), ["a/take.mp4"])
                    self.assertIn("Permission denied", report["recording_issues"]["a/take.mp4"])
                    self.assertEqual(
                        report["protected"], {"a/take.mp4": ["probe failed or changed"]}
                    )
                    self.assertEqual([c["metadata"] for c in report["clips"]], [None, found])
                    compared = self.invoke("duplicates", "--volume", "Trial", "--skip-excluded")
                    self.assertEqual((compared["groups"], len(compared["excluded"])), ([], 1))
                    self.assertEqual(compared["errors"], [])
                    # The other clip has the same size, so the denied clip is opened and named.
                    compared = self.invoke("duplicates", "--volume", "Trial", code=1)
                    self.assertEqual((compared["groups"], len(compared["excluded"])), ([], 1))
                    self.assertEqual([e["path"] for e in compared["errors"]], ["a/take.mp4"])
                    self.assertEqual(
                        compared["excluded_check"]["not_compared"],
                        {"a/take.mp4": "could not be read"},
                    )
        finally:
            denied.chmod(mode)
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(media, "probe", return_value=found) as probe,
        ):
            report = self.scan("--profile", "deep")
        self.assertEqual((probe.call_count, report["protected"]), (1, {}))

    def test_progress_counts_and_saves_files_without_read_access(self):
        for number in range(28):
            (self.root / f"{number:02}.mp4").write_bytes(b"original")
        opened, seen = media.open_checked, []

        def open_checked(root, path, stamp):
            if Path(path).stem in {f"{n:02}" for n in range(20)}:
                raise media.Unreadable(errno.EACCES, "Permission denied", path)
            return opened(root, path, stamp)

        def progress(message):
            if message.startswith("Probed"):
                # Another connection sees only committed rows.
                with closing(catalog.connect(self.home)) as other:
                    query = "SELECT count(*) FROM clips WHERE metadata IS NOT NULL OR failure > ''"
                    seen.append((message, other.execute(query).fetchone()[0]))

        with (
            closing(catalog.connect(self.home)) as db,
            patch.object(media, "tool", return_value="test fd"),
            patch.object(media, "probe", return_value={"duration": 4, "streams": []}),
            patch.object(media, "open_checked", open_checked),
        ):
            report = scan(
                db,
                self.root,
                "Trial",
                Budget(self.home),
                recursive=True,
                profile="light",
                progress=progress,
            )
        self.assertTrue(report["complete"])
        self.assertEqual(len(report["recording_issues"]), 20)
        self.assertEqual(seen, [("Probed 25 videos", 25)])

    def test_permission_error_on_a_lost_or_replaced_file_stops_the_scan(self):
        first = self.root / "a" / "take.mp4"
        away = self.base / "temporarily-away"
        opened = os.open
        for replaced in (False, True):

            def denied(path, *args, replaced=replaced, **kwargs):
                if path == first.name and not away.exists():
                    first.rename(away)
                    if replaced:
                        first.write_bytes(b"another drive")
                    raise PermissionError(errno.EACCES, "Permission denied", path)
                return opened(path, *args, **kwargs)

            try:
                with (
                    self.subTest(replaced=replaced),
                    patch.object(media, "tool", return_value="test fd"),
                    patch.object(media, "probe", side_effect=AssertionError),
                    patch.object(os, "open", denied),
                ):
                    report = self.scan("--profile", "light", code=1)
                    self.assertFalse(report["complete"])
                    self.assertEqual(report["recording_issues"], {})
            finally:
                away.replace(first)
            self.verify_interruption()

    def test_permission_error_in_a_replaced_folder_stops_the_scan(self):
        """The known file is at its path again, or a link leads to it. The denied one is another."""
        folder, away, other = self.root / "a", self.base / "away", self.base / "other"
        opened, checked = os.open, media.open_checked
        for link in (False, True):
            other.mkdir()
            if link:
                (other / "take.mp4").symlink_to(away / "take.mp4")
            else:
                (other / "take.mp4").write_bytes(b"another drive")

            def replaced(root, path, stamp):
                if path == "a/take.mp4":
                    folder.rename(away)
                    other.rename(folder)
                return checked(root, path, stamp)

            def denied(path, *args, link=link, **kwargs):
                if path == "take.mp4" and away.exists():
                    if not link:
                        folder.rename(other)
                        away.rename(folder)
                    raise PermissionError(errno.EACCES, "Permission denied", path)
                return opened(path, *args, **kwargs)

            with (
                self.subTest(link=link),
                patch.object(media, "tool", return_value="test fd"),
                patch.object(media, "probe", return_value={"duration": 4, "streams": []}),
                patch.object(media, "open_checked", replaced),
                patch.object(os, "open", denied),
            ):
                report = self.scan("--profile", "light", code=1)
                self.assertEqual(report["recording_issues"], {})
                self.assertFalse(report["complete"])
                self.assertIn("File changed since inventory", json.dumps(report["errors"]))
            if link:
                folder.rename(other)
                away.rename(folder)
            shutil.rmtree(other)
            self.verify_interruption()

    def test_disappearance_in_decoder_error_still_checks_the_open_file(self):
        first = self.root / "a" / "take.mp4"
        away = self.base / "temporarily-away"

        def failed(*args):
            first.rename(away)
            raise media.UnsupportedMedia("decoder exited")

        try:
            with (
                patch.object(media, "tool", return_value="test fd"),
                patch.object(media, "probe", side_effect=failed) as probe,
            ):
                report = self.scan("--profile", "deep", code=1)
                self.assertFalse(report["complete"])
                self.assertEqual(report["recording_issues"], {})
                self.assertEqual(probe.call_count, 1)
        finally:
            away.rename(first)
        self.verify_interruption()

    def test_disappearing_path_before_open_does_not_drop_prior_rows(self):
        with (
            patch.object(media, "tool", return_value="test fd"),
            patch.object(media, "open_checked", side_effect=FileNotFoundError("lost path")),
        ):
            report = self.scan("--profile", "light", "--exclude", "b", code=1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["recording_issues"], {})
        self.verify_interruption()

    def test_time_limit_requires_a_full_rescan(self):
        self.assertFalse(self.scan("--max-seconds", "0", code=1)["complete"])
        self.verify_interruption()

    def test_recursive_filter_is_intentional(self):
        self.assertTrue(self.scan("--exclude", "b")["complete"])
        self.assertEqual(self.invoke("find", "--include-offline")["files"], 1)
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 0)
        self.assertTrue(self.scan()["complete"])
        self.assertEqual(self.invoke("find", "--tag", "coast")["items"][0]["id"], self.uid)
