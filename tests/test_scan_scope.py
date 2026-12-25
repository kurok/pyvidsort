"""A scan must not take a listed clip out of the catalog without a word."""

import io
import json
import os
import shutil
import sqlite3
import tempfile
import unicodedata
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, library, media, quarantine
from pyvidsort.cli import main, parser, run
from pyvidsort.review import Session, Stale
from pyvidsort.scan import UNLISTED, describe_unlisted, listed_again
from tests.test_inventory import snapshot


class ScopeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "work"
        self.root = self.base / "SHOOT"
        for name in ("top.mp4", "day1/a.mp4", "day1/c.mp4", "day2/b.mp4"):
            self.video(name)

    def video(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        return path

    def terminal(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue() if "--json" in args else out.getvalue() + err.getvalue()

    def report(self, *args, code=0):
        return json.loads(self.terminal(*args, "--json", code=code))

    def scan(self, *args, code=0):
        return self.report("scan", self.root, "--volume", "SHOOT", *args, code=code)

    def clip(self, path):
        return self.report("find", "--path", path, "--include-offline")["items"][0]["id"]

    def tag(self, path):
        self.report("tag", "add", self.clip(path), "--tag", "sunset")

    def listed(self):
        found = self.report("find", "--volume", "SHOOT", "--include-offline")
        return [item["path"] for item in found["items"]]

    def tagged(self):
        return self.report("find", "--tag", "sunset", "--include-offline")["files"]

    def state(self):
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db:
            return [db.execute(f"SELECT * FROM {t}").fetchall() for t in ("roots", "clips")]

    def counts(self, report):
        """Leave out the reasons without clips."""
        self.assertEqual(
            set(report["unlisted"]),
            {"gone", "renamed", "changed_root", "subfolders", "exclude", "edits"},
        )
        return {
            reason: (count["clips"], count["labeled"])
            for reason, count in report["unlisted"].items()
            if count["clips"] or count["labeled"]
        }

    def refused(self, *args):
        before = self.state()
        text = self.terminal("scan", self.root, "--volume", "SHOOT", *args, code=2)
        (error,) = self.scan(*args, code=2)["errors"]
        self.assertEqual(text, f"Error: {error['error']}\n")
        self.assertEqual(error["cause"], "subfolders")
        self.assertEqual(self.state(), before)
        return error

    def test_missing_recursive_flag_changes_nothing(self):
        self.assertEqual(self.counts(self.scan("-r")), {})
        self.tag("day1/a.mp4")
        # This label is on a clip that stays in the list, so the refusal does not count it.
        self.tag("top.mp4")
        before = snapshot(self.root)
        error = self.refused()
        self.assertEqual((error["clips"], error["labeled"]), (3, 1))
        for words in ("has no -r", "3 clips", "'SHOOT'", "Nothing was changed", "--no-recursive"):
            self.assertIn(words, error["error"])
        self.assertEqual(self.tagged(), 2)
        self.assertEqual(self.report("catalog", "stats")["roots"][0]["state"], "complete")
        self.assertEqual(before, snapshot(self.root))
        summary = json.loads(
            self.terminal("scan", self.root, "--volume", "SHOOT", "--redact", code=2)
        )
        self.assertEqual(summary["errors_count"], 1)
        self.assertNotIn("SHOOT", json.dumps(summary))

    def test_refusal_keeps_saved_probes(self):
        found = {"duration": 2, "streams": [{"codec_type": "video"}]}
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value=found) as probe,
            patch.object(catalog, "coarse_stamp", return_value=False),
        ):
            self.scan("-r", "--profile", "light")
            self.assertEqual(probe.call_count, 4)
            self.scan("--profile", "light", code=2)
            self.assertEqual(self.scan("-r", "--profile", "light")["reused_probes"], 4)
            self.assertEqual(probe.call_count, 4)
            # The scanning guide says that these results are lost.
            self.scan("--no-recursive", "--profile", "light")
            self.assertEqual(self.scan("-r", "--profile", "light")["reused_probes"], 1)

    def test_no_recursive_is_an_explicit_choice(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        self.tag("day2/b.mp4")
        report = self.scan("--no-recursive")
        self.assertEqual((report["status"], report["complete"]), ("ok", True))
        self.assertEqual(self.counts(report), {"subfolders": (3, 2)})
        self.assertEqual(self.listed(), ["top.mp4"])
        # The reminder ends with the change. Either form of a flat scan now works.
        for flags in ((), ("--no-recursive",)):
            self.assertEqual(self.counts(self.scan(*flags)), {})
        self.assertEqual(self.counts(self.scan("-r")), {})
        self.assertEqual(self.tagged(), 2)

    def test_flat_folder_without_listed_subfolder_clips_is_unchanged(self):
        with patch.object(os, "listdir", side_effect=AssertionError):
            for _ in range(2):
                report = self.scan()
                self.assertEqual((report["files"], report["status"]), (1, "ok"))
                self.assertEqual(self.counts(report), {})
        self.assertNotIn("left the list", self.terminal("scan", self.root, "--volume", "SHOOT"))

    def test_deleted_subfolders_do_not_block_a_flat_scan(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        shutil.rmtree(self.root / "day1")
        self.assertEqual(self.refused()["clips"], 1)
        shutil.rmtree(self.root / "day2")
        self.assertEqual(self.counts(self.scan()), {"gone": (3, 1)})

    def test_exclusion_and_deleted_files_are_separate(self):
        self.scan("-r")
        for name in ("top.mp4", "day1/a.mp4", "day1/c.mp4"):
            self.tag(name)
        (self.root / "top.mp4").unlink()
        # This clip is both excluded and deleted. No later scan can list it again.
        (self.root / "day1/c.mp4").unlink()
        report = self.scan("-r", "--exclude", "day1")
        self.assertEqual((report["status"], report["files"]), ("ok", 1))
        self.assertEqual(self.counts(report), {"exclude": (1, 1), "gone": (2, 2)})
        self.assertEqual(self.tagged(), 0)
        self.assertEqual(self.counts(self.scan("-r", "--exclude", "day1")), {})
        self.scan("-r")
        self.assertEqual(self.tagged(), 1)

    def test_text_report_names_each_reason(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        (self.root / "day2/b.mp4").unlink()
        text = self.terminal("scan", self.root, "-r", "--volume", "SHOOT", "--exclude", "day1/*")
        self.assertIn("1 clip left the list (0 with labels or a choice): not found under", text)
        self.assertIn("2 clips left the list (1 with labels or a choice): covered by", text)
        self.assertIn("Labels and choices stay saved.", text)
        (self.root / "top.mp4").unlink()
        text = self.terminal("scan", self.root, "-r", "--volume", "SHOOT", "--exclude", "day1/*")
        self.assertIn("1 clip left the list", text)
        self.assertNotIn("stay saved", text)

    def test_redacted_report_has_counts_only(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        flags = ("-r", "--volume", "SHOOT", "--exclude", "day1", "--redact")
        summary = json.loads(self.terminal("scan", self.root, *flags))
        self.assertEqual(self.counts(summary), {"exclude": (2, 1)})
        self.assertFalse(summary["remapped"])
        self.assertNotIn("day1", json.dumps(summary))

    def test_excluded_subfolder_clips_need_no_second_option(self):
        self.scan("-r")
        report = self.scan("--exclude", "day*")
        self.assertEqual(self.counts(report), {"exclude": (3, 0)})

    def test_exclusions_use_the_rules_of_the_traversal(self):
        folder = unicodedata.normalize("NFD", "Café")
        for name in (folder + "/deep/x.mp4", "[x]/y.mp4", "Day1/z.mp4x/v.mp4"):
            self.video(name)
        for pattern in (
            *("day1", "day1/a.mp4", "*/c.mp4", "d*", "DAY1", "[[]x]", "Caf?", "*/deep"),
            *(unicodedata.normalize("NFC", folder), folder, "nothing", "*.mp4"),
        ):
            with self.subTest(pattern=pattern):
                before = self.scan("-r")["files"]
                report = self.scan("-r", "--exclude", pattern)
                gone = before - report["files"]
                self.assertEqual(self.counts(report), {"exclude": (gone, 0)} if gone else {})

    def test_generated_edits_have_their_own_reason(self):
        self.scan("-r")
        # An edit follows a decision, so a journal without one means lost labels.
        self.tag("day1/a.mp4")
        edit = self.video("top.review-fedcba98.mp4")
        with closing(catalog.connect(self.home)) as db, edit.open("rb") as f:
            quarantine.Journal(Session.recovery(db, self.home, "SHOOT")).save(
                {"id": "fedcba98", "output": edit.name, "edited": quarantine.fingerprint(f)},
                "purged",
            )
        self.assertEqual(self.scan("-r", "--include-edits")["files"], 5)
        self.tag(edit.name)
        report = self.scan("-r")
        self.assertEqual(report["excluded_edits"], 1)
        self.assertEqual(self.counts(report), {"edits": (1, 1)})

    def test_only_current_labels_and_choices_count(self):
        self.scan("-r")
        batch = self.report("tag", "add", self.clip("day1/a.mp4"), "--tag", "x", "--apply")
        self.assertTrue(batch["applied"])
        self.report("tag", "undo", batch["batch"], "--apply")
        self.report("decide", self.clip("day1/c.mp4"), "--keep", "--apply")
        report = self.scan("-r", "--exclude", "day*")
        self.assertEqual(self.counts(report), {"exclude": (3, 1)})

    def test_holds_stay_active_for_unlisted_clips(self):
        for flags in (("--no-recursive",), ("-r", "--exclude", "day1")):
            with self.subTest(flags=flags):
                self.scan("-r")
                self.report("decide", self.clip("day1/a.mp4"), "--keep", "--apply")
                self.assertEqual(sum(n for _, n in self.counts(self.scan(*flags)).values()), 1)
                self.assertNotIn("day1/a.mp4", self.listed())
                self.assertEqual(library.held_paths(self.home, "SHOOT"), {"day1/a.mp4"})
                with self.assertRaises(Stale):
                    library.check_hold(self.home, "SHOOT", "day1/a.mp4")
        self.scan("-r")
        (item,) = self.report("find", "--path", "day1/a.mp4")["items"]
        self.assertEqual(item["data"]["choice"], "keep")

    def test_batch_job_runs_and_reports(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        job = self.base / "job.json"
        entry = {"name": "SHOOT", "path": str(self.root), "recursive": False}
        job.write_text(json.dumps({"schema": 1, "roots": [entry], "stages": ["scan", "exact"]}))
        text = self.terminal("batch", "run", job)
        self.assertIn("3 clips left the list (1 with labels or a choice)", text)
        self.assertNotIn("left the list", self.terminal("batch", "run", job))
        self.scan("-r")
        stages = self.report("batch", "run", job)["stages"]
        self.assertEqual([s["state"] for s in stages], ["ok", "ok"])
        self.assertEqual(self.counts(stages[0]["report"]), {"subfolders": (3, 1)})

    def test_browser_rescan_reports_missing_clips(self):
        self.scan("-r", "--exclude", "day2")
        self.tag("day1/a.mp4")
        (self.root / "day1/a.mp4").unlink()
        session = run(
            parser().parse_args(
                ["web", "--workspace", "--volume", "SHOOT", "--scan-folder", str(self.root)]
                + ["--work-dir", str(self.home)]
            )
        )
        with patch("pyvidsort.web.Server") as server:
            session.work(server, {"action": "scan", "profile": "inventory"})
        self.assertEqual(session.error, "")
        self.assertIn("Scanned 3 clips.", session.message)
        self.assertIn("1 clip left the list (1 with labels or a choice)", session.message)
        self.assertEqual(self.listed(), ["day1/c.mp4", "day2/b.mp4", "top.mp4"])

    def test_each_folder_is_read_once_and_only_when_needed(self):
        for i in range(40):
            self.video(f"day1/more-{i}.mp4")
        self.scan("-r", "--exclude", "never")
        real, folders = os.listdir, []

        def listing(folder):
            folders.append(Path(folder).name)
            return real(folder)

        with patch.object(os, "listdir", listing):
            self.scan("-r")
            self.scan("-r", "--exclude", "never")
            self.assertEqual(folders, [])
            self.scan(code=2)
            self.assertEqual(sorted(folders), ["day1", "day2"])
            folders.clear()
            self.scan("-r", "--exclude", "day1")
            self.scan("-r", "--exclude", "day1")
            self.assertEqual(folders, ["day1"])

    def test_unreadable_folder_does_not_make_clips_look_deleted(self):
        self.scan("-r")
        real = os.listdir

        def listing(folder):
            if Path(folder).name == "day1":
                raise PermissionError(13, "Permission denied")
            return real(folder)

        with patch.object(os, "listdir", listing):
            self.assertEqual(self.refused()["clips"], 3)
            report = self.scan("-r", "--exclude", "day1")
        self.assertEqual(self.counts(report), {"exclude": (2, 0)})

    def test_other_form_of_an_accent_is_not_a_deleted_clip(self):
        # A reformatted drive can return names in another form than the catalog has.
        self.video("day1/" + unicodedata.normalize("NFC", "é.mp4"))
        self.video("day1/" + unicodedata.normalize("NFD", "ü.mp4"))
        self.scan("-r")
        real = os.listdir

        def listing(folder, form):
            return [unicodedata.normalize(form, name) for name in real(folder)]

        for form in ("NFC", "NFD"):
            with self.subTest(form=form), patch.object(os, "listdir", partial(listing, form=form)):
                self.assertEqual(self.refused()["clips"], 5)

    def test_linked_folder_holds_no_listed_clip(self):
        self.scan("-r")
        shutil.rmtree(self.root / "day2")
        (self.root / "day1").rename(self.base / "elsewhere")
        (self.root / "day1").symlink_to(self.base / "elsewhere", target_is_directory=True)
        self.assertEqual(self.counts(self.scan()), {"gone": (3, 0)})

    def test_link_in_a_parent_folder_or_a_loop_holds_no_listed_clip(self):
        shutil.rmtree(self.root / "day1")
        shutil.rmtree(self.root / "day2")
        self.video("card/day3/x.mp4")
        self.video("loop/y.mp4")
        self.scan("-r")
        (self.root / "card").rename(self.base / "elsewhere")
        (self.root / "card").symlink_to(self.base / "elsewhere", target_is_directory=True)
        shutil.rmtree(self.root / "loop")
        (self.root / "loop").symlink_to("loop")
        self.assertEqual(self.counts(self.scan()), {"gone": (2, 0)})

    def test_folder_that_became_a_file_holds_no_listed_clip(self):
        self.scan("-r")
        shutil.rmtree(self.root / "day2")
        shutil.rmtree(self.root / "day1")
        (self.root / "day1").write_bytes(b"not a folder")
        self.assertEqual(self.counts(self.scan()), {"gone": (3, 0)})

    def test_stopped_scan_reports_no_change(self):
        self.scan("-r")
        with patch("pyvidsort.scan.shutil.disk_usage", side_effect=OSError("lost")):
            report = self.scan("-r", "--exclude", "day1", code=1)
        self.assertFalse(report["complete"])
        self.assertEqual(self.counts(report), {})
        self.assertEqual(len(self.listed()), 4)
        self.assertEqual(self.counts(self.scan("-r", "--exclude", "day1")), {"exclude": (2, 0)})

    def test_limits_apply_to_the_check(self):
        self.scan("-r")
        before = self.state()
        (error,) = self.scan("--max-seconds", "0", code=2)["errors"]
        self.assertEqual(error["error"], "Time budget reached")
        self.assertEqual(self.state(), before)

    def test_changed_mapping_is_checked_first_and_then_covered(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        self.root = self.root.rename(self.base / "SHOOT 1")
        (error,) = self.scan(code=2)["errors"]
        self.assertIn("changed location or identity", error["error"])
        self.assertEqual(self.refused("--confirm-root")["labeled"], 1)
        report = self.scan("--confirm-root", "--no-recursive")
        self.assertEqual(self.counts(report), {"subfolders": (3, 1)})

    def test_another_folder_under_the_same_name_is_not_refused(self):
        self.scan("-r")
        other = self.base / "other"
        other.mkdir()
        (other / "new.mp4").write_bytes(b"new")
        self.tag("day1/a.mp4")
        text = self.terminal("scan", other, "--volume", "SHOOT", "--confirm-root")
        # All four clips still exist in the first folder.
        self.assertIn(
            "4 clips left the list (1 with labels or a choice): " + UNLISTED["changed_root"], text
        )
        self.assertNotIn("moved to a new clip ID", text)
        self.assertNotIn(UNLISTED["gone"], text)
        # The first folder has the same numbers as before, so its labels return.
        report = self.scan("-r", "--confirm-root")
        self.assertEqual(self.counts(report), {"changed_root": (1, 0)})
        self.assertEqual(self.tagged(), 1)

    def test_replaced_drive_at_the_same_path(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        self.root.rename(self.base / "first drive")
        shutil.copytree(self.base / "first drive", self.root)
        shutil.rmtree(self.root / "day2")
        (error,) = self.scan(code=2)["errors"]
        self.assertIn("changed location or identity", error["error"])
        error = self.refused("--confirm-root")
        self.assertEqual((error["clips"], error["labeled"]), (2, 1))
        report = self.scan("-r", "--confirm-root", "--exclude", "day1/a.mp4")
        self.assertTrue(report["remapped"])
        self.assertEqual(self.counts(report), {"changed_root": (1, 0), "exclude": (1, 1)})

    def test_changed_device_number_of_the_same_folder(self):
        self.scan("-r")
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE roots SET device=device+1")
        (self.root / "day1/a.mp4").unlink()
        (self.root / "day2/b.mp4").rename(self.root / "b.mp4")
        report = self.scan("-r", "--confirm-root")
        self.assertEqual(self.counts(report), {"changed_root": (1, 0), "renamed": (1, 0)})
        # The option alone does not change the folder.
        (self.root / "b.mp4").unlink()
        self.assertEqual(self.counts(self.scan("-r", "--confirm-root")), {"gone": (1, 0)})

    def test_labels_return_after_a_confirmed_rename(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        self.root = self.root.rename(self.base / "SHOOT 1")
        flags = ("--volume", "SHOOT", "--confirm-root", "--exclude", "day1")
        text = self.terminal("scan", self.root, "-r", *flags)
        self.assertIn("Scan with the earlier options", text)
        self.assertEqual(self.tagged(), 0)
        report = self.scan("-r")
        self.assertFalse(report["remapped"])
        # The drive has an exact clock and the file did not change.
        self.assertEqual(report["labels"]["moved"], 1)
        self.assertEqual(self.tagged(), 1)

    def test_clip_with_another_name_is_not_gone(self):
        def rename(old, new):
            (self.root / new).parent.mkdir(exist_ok=True)
            (self.root / old).rename(self.root / new)

        self.scan("-r")
        self.tag("day1/a.mp4")
        rename("day1/a.mp4", "day3/moved.mp4")
        self.assertEqual(self.counts(self.scan("-r")), {"renamed": (1, 1)})
        self.assertEqual(self.tagged(), 0)
        # A new letter case can still open the old path, and the pattern covers only that path.
        rename("day1", "DAY1")
        report = self.scan("-r", "--exclude", "day1")
        self.assertIn("DAY1/c.mp4", self.listed())
        self.assertEqual(self.counts(report), {"renamed": (1, 0)})
        # A clip that takes the place of another listed clip is still in the list.
        rename("DAY1/c.mp4", "day2/b.mp4")
        text = self.terminal("scan", self.root, "-r", "--volume", "SHOOT")
        self.assertIn(UNLISTED["renamed"], text)
        # A move to a folder that the scan leaves out is one of the examples of the text.
        rename("day2/b.mp4", "day4/b.mp4")
        self.assertEqual(self.counts(self.scan("-r", "--exclude", "day4")), {"gone": (1, 0)})

    def test_copied_folder_with_other_accents_is_still_listed(self):
        def name(form, folder):
            return unicodedata.normalize(form, f"Café/{folder}é.mp4")

        for folder in ("1", "2"):
            self.video(name("NFC", folder))
        self.scan("-r")
        copy = self.base / "copy"
        shutil.copytree(self.root, copy)
        self.root = copy
        shutil.rmtree(copy / unicodedata.normalize("NFC", "Café"))
        self.video(name("NFD", "1")).write_bytes(name("NFC", "1").encode())
        # Another size is another recording, so the first one is not in this list.
        self.video(name("NFD", "2")).write_bytes(b"other")
        report = self.scan("-r", "--confirm-root")
        self.assertEqual(self.counts(report), {"changed_root": (1, 0), "renamed": (1, 0)})

    def test_other_name_of_the_same_file_is_not_a_rename(self):
        os.link(self.root / "top.mp4", self.root / "second.mp4")
        for name in ("empty.mp4", "none.mp4"):
            self.video(name).write_bytes(b"")
        self.scan("-r")
        (self.root / "second.mp4").unlink()
        (self.root / "none.mp4").unlink()
        self.assertEqual(self.counts(self.scan("-r")), {"gone": (2, 0)})

    def test_match_needs_number_size_and_time(self):
        dropped = [("a.mp4", "[1,9,7,5,6,1]")]
        self.assertEqual(listed_again(dropped, [("b.mp4", [9, 7, 5])]), {"a.mp4"})
        for state in ([8, 7, 5], [9, 8, 5], [9, 7, 4]):
            with self.subTest(state=state):
                self.assertEqual(listed_again(dropped, [("b.mp4", state)]), set())

    def test_accents_match_in_both_directions(self):
        composed, decomposed = (unicodedata.normalize(f, "Café/é.mp4") for f in ("NFC", "NFD"))
        for old, new in ((composed, decomposed), (decomposed, composed)):
            with self.subTest(old=ascii(old)):
                self.assertEqual(listed_again([(old, "[1,9,7,5,6,1]")], [(new, [8, 7, 4])]), {old})

    def test_renamed_clip_has_to_be_marked_again(self):
        self.scan("-r")
        self.report("decide", self.clip("day1/a.mp4"), "--protect")
        (self.root / "day1/a.mp4").rename(self.root / "day1/new.mp4")
        text = self.terminal("scan", self.root, "-r", "--volume", "SHOOT")
        self.assertIn("Labels, choices and holds stay with the old path.", text)
        self.assertIn("mark it again", text)
        found = self.report("find", "--path", "day1/new.mp4", "--include-offline")["items"][0]
        self.assertEqual(found["data"]["choice"], "undecided")
        self.assertEqual(library.held_paths(self.home, "SHOOT"), {"day1/a.mp4"})

    def test_empty_files_do_not_match_by_number(self):
        # FAT drives give every empty file the same number.
        self.assertEqual(listed_again([("a.mp4", "[1,9,0,5,5,1]")], [("b.mp4", [9, 0, 5])]), set())
        self.assertEqual(
            listed_again([("a.mp4", "[1,9,7,5,5,1]")], [("b.mp4", [9, 7, 5])]), {"a.mp4"}
        )

    def test_quarantined_clip_is_not_called_deleted_only(self):
        self.scan("-r")
        vault = self.root / quarantine.VAULT / "run"
        vault.mkdir(parents=True)
        (self.root / "day2/b.mp4").rename(vault / "b.mp4")
        text = self.terminal("scan", self.root, "-r", "--volume", "SHOOT")
        self.assertIn(UNLISTED["gone"], text)
        self.assertIn("for example after a deletion, move, rename or quarantine", text)

    def test_names_keep_their_letter_case(self):
        self.scan("-r")
        (self.root / "day2/b.mp4").rename(self.root / "day2/B.mp4")
        self.assertEqual(self.refused()["clips"], 2)
        report = self.scan("-r", "--exclude", "day2")
        self.assertEqual(self.counts(report), {"gone": (1, 0)})

    def test_every_reason_has_its_own_text(self):
        count = {"clips": 1, "labeled": 0}
        words = {
            "gone": "for example after a deletion",
            "renamed": "probably listed under another name",
            "changed_root": "The earlier folder",
            "subfolders": "in subfolders, which this scan did not read",
            "exclude": "covered by --exclude",
            "edits": "--include-edits",
        }
        self.assertEqual(set(words), set(UNLISTED))
        for reason, text in words.items():
            for remapped in (False, True):
                line, *hint = describe_unlisted({"unlisted": {reason: count}, "remapped": remapped})
                self.assertIn(text, line)
                left_out = reason in ("subfolders", "exclude", "edits")
                self.assertEqual("earlier options" in "".join(hint), left_out)
                self.assertEqual(len(hint), int(left_out))
                unknown = {"unlisted": {reason: {"clips": 1, "labeled": None}}}
                self.assertEqual(len(describe_unlisted({**unknown, "remapped": remapped})), 1)
        none = {"unlisted": {"gone": {"clips": 0, "labeled": 0}}, "remapped": True}
        self.assertEqual(describe_unlisted(none), [])
        self.assertEqual(describe_unlisted({}), [])

    def test_other_options_do_not_replace_the_flag(self):
        self.scan("-r")
        for flags in (("--force",), ("--include-edits",), ("--profile", "light"), ("--details",)):
            with self.subTest(flags=flags):
                self.assertEqual(self.refused(*flags)["clips"], 3)

    def test_refusal_counts_one_clip(self):
        self.scan("-r", "--exclude", "day1")
        text = self.refused()["error"]
        self.assertIn("so 1 clip in subfolders", text)

    def test_unreadable_labels_do_not_hide_the_report(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        (self.home / "review.sqlite").write_bytes(b"damaged" * 1000)
        error = self.refused()
        self.assertIsNone(error["labeled"])
        self.assertIn("(labels could not be read)", error["error"])
        report = self.scan("--no-recursive", code=1)
        self.assertTrue(report["complete"])
        self.assertEqual(report["unlisted"]["subfolders"], {"clips": 3, "labeled": None})
        self.assertEqual(
            report["warnings"], ["Could not read the labels of the clips that left the list."]
        )
        self.assertEqual(report["errors"], [])
        # Nothing leaves the list now, so the labels are not needed.
        self.assertEqual(self.counts(self.scan("--no-recursive")), {})
        self.scan("-r")
        text = self.terminal("scan", self.root, "--no-recursive", "--volume", "SHOOT", code=1)
        self.assertIn("3 clips left the list (labels could not be read): in subfolders", text)
        self.assertNotIn("stay saved", text)

    def test_scan_does_not_create_the_review_database(self):
        self.scan("-r")
        self.scan(code=2)
        self.scan("--no-recursive")
        self.assertFalse((self.home / "review.sqlite").exists())

    def test_scan_does_not_change_a_review_database_without_labels(self):
        self.scan("-r")
        store = self.home / "review.sqlite"
        with closing(sqlite3.connect(store)) as db:
            db.execute("CREATE TABLE marks (segment TEXT)")
        before = store.read_bytes()
        self.assertEqual(self.refused()["labeled"], 0)
        self.assertEqual(self.counts(self.scan("--no-recursive")), {"subfolders": (3, 0)})
        self.assertEqual(store.read_bytes(), before)

    def test_labels_are_read_from_a_work_folder_with_special_characters(self):
        # Unescaped, each of these would end the path or change the address of the database.
        self.home = self.base / "work ?mode=memory #1 100%25 \u00e9"
        self.scan("-r")
        self.tag("day1/a.mp4")
        report = self.scan("-r", "--exclude", "day1")
        self.assertEqual(report["unlisted"]["exclude"], {"clips": 2, "labeled": 1})

    def test_labels_are_read_after_an_interrupted_edit(self):
        self.scan("-r")
        self.tag("day1/a.mp4")
        store, copy = self.home / "review.sqlite", self.base / "copy.sqlite"
        with closing(sqlite3.connect(store)) as db:
            # A small cache writes to the file before the edit is complete.
            db.execute("PRAGMA cache_size=2")
            db.execute("BEGIN")
            db.execute("CREATE TABLE extra (data)")
            db.executemany("INSERT INTO extra VALUES (?)", [(bytes(3000),)] * 300)
            shutil.copy(store, copy)
            shutil.copy(f"{store}-journal", f"{copy}-journal")
        copy.replace(store)
        Path(f"{copy}-journal").replace(f"{store}-journal")
        self.assertEqual(self.refused()["labeled"], 1)


if __name__ == "__main__":
    unittest.main()
