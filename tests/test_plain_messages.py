"""What a person reads in the terminal: plain reasons, the next step and readable reports."""

import copy
import errno
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import (
    cli,
    exchange,
    library_cli,
    library_web,
    plans,
    priority,
    quarantine,
    summaries,
    wording,
)
from pyvidsort.cli import main
from pyvidsort.commands import Lines
from pyvidsort.purge import Purge, recover_pending
from pyvidsort.resources import BYTES_REACHED, TIME_REACHED
from pyvidsort.review import Blocked, Session, Stale, Unreachable
from tests.test_inventory import snapshot
from tests.test_purge import confirmation
from tests.test_web import ReviewFixture

RAW = re.compile(r"\[Errno|Traceback|\b(None|True|False)\b|\{'|\['")


def phrase(text):
    return re.search("[Tt]ype (.+?)(?: to confirm.*)? > ", text)[1]


class Messages(ReviewFixture):
    """Two clips, edit.mp4 and master.mp4, whose content can be made the same."""

    def run_command(self, *args, answers=None, code=0):
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            patch("sys.stdin.isatty", return_value=answers is not None),
            patch.object(out, "isatty", return_value=answers is not None),
            patch("builtins.input", side_effect=answers or AssertionError("a question")),
        ):
            rc = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(rc, code, out.getvalue() + err.getvalue())
        return out.getvalue(), err.getvalue()

    def terminal(self, *args, answers=None, code=0):
        return "".join(self.run_command(*args, answers=answers, code=code))

    def data(self, *args, code=0):
        return json.loads(self.run_command(*args, "--json", code=code)[0])

    def ids(self):
        return {i["path"]: i["id"] for i in self.data("find")["items"]}

    def reject_copy(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        self.uid = self.ids()[self.target.name]
        self.terminal("decide", self.uid, "--reject", "--reason", "copy")

    def move_copy(self):
        """Move edit.mp4 to quarantine. Return the ID of the entry and what the command printed."""
        self.reject_copy()
        plan = self.home / "plan.json"
        self.terminal("plan", "--volume", "Test", "--out", plan)
        text = self.terminal("quarantine", "--plan", plan, "--apply", answers=phrase)
        return self.data("restore", "--volume", "Test")["entries"][0]["id"], text


class PurgePhraseTests(Messages):
    def test_wrong_quarantine_and_restore_phrases_move_nothing(self):
        self.reject_copy()
        plan = self.home / "plan.json"
        self.terminal("plan", "--volume", "Test", "--out", plan)

        def refused(*command):
            before = snapshot(self.root)
            for wrong in ("QUARANTINE", "yes", ""):
                text = self.terminal(*command, "--apply", answers=[wrong], code=2)
                self.assertEqual(snapshot(self.root), before)
                self.assertEqual("did not match, so nothing was moved" in text, bool(wrong))
                self.assertEqual("Cancelled." in text, not wrong)

        refused("quarantine", "--plan", plan)
        self.terminal("quarantine", "--plan", plan, "--apply", answers=phrase)
        run = self.data("restore", "--volume", "Test")["entries"][0]["id"]
        refused("restore", "--volume", "Test", run)

    def test_wrong_phrase_removes_nothing_and_says_so(self):
        run, _ = self.move_copy()
        before = snapshot(self.root)
        purge = ["purge", "--volume", "Test", run, "--apply"]
        for wrong in ("PURGE WRONG", "purge", ""):
            text = self.terminal(*purge, answers=[wrong], code=2 if wrong else 1)
            self.assertEqual(snapshot(self.root), before)
            if wrong:
                self.assertIn("The phrase did not match, so nothing was removed.", text)
                self.assertIn("Preview again", text)
                self.assertNotIn("expired", text)
            else:
                self.assertIn("Cancelled.", text)
        self.assertEqual(self.data("restore", "--volume", "Test")["entries"][0]["state"], "applied")
        self.terminal(*purge, answers=phrase)
        self.assertNotEqual(snapshot(self.root), before)

    def test_phrase_is_single_use_and_expiry_keeps_its_message(self):
        run, _ = self.move_copy()
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        selection = {"ids": [run], "goal_bytes": 0}
        old = "Purge approval missing, expired or already consumed. Preview again."
        before = snapshot(self.root)
        body = confirmation(purge.preview(selection))
        with self.assertRaisesRegex(Stale, "did not match, so nothing was removed"):
            purge.commit({**body, "confirm": "PURGE WRONG"})
        # The right phrase comes too late, because the wrong one used up the approval.
        with self.assertRaises(Stale) as failed:
            purge.commit(body)
        self.assertEqual(str(failed.exception), old)
        body = confirmation(purge.preview(selection))
        for sent in (body, {**body, "confirm": "PURGE WRONG"}):
            with (
                patch("pyvidsort.purge.time.monotonic", return_value=float("inf")),
                self.assertRaises(Stale) as failed,
            ):
                purge.commit(sent)
            self.assertEqual(str(failed.exception), old)
        body = confirmation(purge.preview(selection))
        for other in ({**body, "ticket": "0" * 32}, {}, None, []):
            with self.assertRaises(Stale) as failed:
                purge.commit(other)
            self.assertEqual(str(failed.exception), old)
            body = confirmation(purge.preview(selection))
        self.assertEqual(snapshot(self.root), before)


class InputFileTests(Messages):
    def test_missing_file_and_folder_are_named(self):
        uid = self.ids()[self.target.name]
        folder, file = self.home / "folder.json", self.home / "file"
        folder.mkdir()
        file.write_text("x")
        link = self.home / "link.json"
        link.symlink_to(file)
        for command, old in (
            (("quarantine", "--plan"), "Choose a local regular plan file."),
            (("plan", "show"), "Choose a local regular plan file."),
            (("decisions", "import"), "Use a regular local file up to 16 MiB."),
            (("tags", "import"), "Use a regular local file up to 16 MiB."),
            (("tags", "inspect", uid, "--xmp"), "Use a regular local file up to 16 MiB."),
            (("batch", "run"), "Use a regular local file up to 16 MiB."),
        ):
            for path, wanted in (
                (self.home / "none.json", f"{str(self.home / 'none.json')!r} does not exist."),
                (folder, f"{str(folder)!r} is a folder, not a file."),
                (file / "a.json", f"{str(file)!r} is not a folder."),
                (link, old),
            ):
                # Python 3.9 takes an optional file name only before the options.
                options = ("--preview",) if command[-1] == "import" else ()
                with self.subTest(command=command, path=path.name):
                    text = self.terminal(*command, path, *options, code=2)
                    self.assertIn(wanted, text)
                    self.assertNotRegex(text, RAW)


class OutputFileTests(Messages):
    def test_existing_output_is_named_and_kept(self):
        self.reject_copy()
        other = self.ids()[self.reference.name]
        self.terminal("tag", "add", other, "--in", 1, "--out", 3, "--tag", "blue")
        taken = self.home / "taken.json"
        taken.write_text("mine")
        job = self.home / "job.json"
        root = {"path": str(self.root), "name": "Test"}
        job.write_text(json.dumps({"schema": 1, "roots": [root], "stages": ["scan"]}))
        for command in (
            ["tags", "export", "--volume", "Test", "--output", taken],
            ["decisions", "export", "--volume", "Test", "--output", taken],
            ["export", "selects", "--output", taken],
            ["review", "--volume", "Test", "--list", "--output", taken],
            ["plan", "--volume", "Test", "--out", taken],
            ["batch", "run", job, "--report", taken],
        ):
            with self.subTest(command=command[:2]):
                text = self.terminal(*command, code=2)
                self.assertIn(f"{str(taken)!r} already exists, and pyvidsort does not", text)
                self.assertRegex(text, "Choose (another name|a new report path)")
                self.assertNotRegex(text, RAW)
                self.assertEqual(taken.read_text(), "mine")

    def test_folder_of_the_output_must_exist(self):
        self.reject_copy()
        file = self.home / "file"
        file.write_text("x")
        for command in (
            ["review", "--volume", "Test", "--list", "--output"],
            ["plan", "--volume", "Test", "--out"],
        ):
            text = self.terminal(*command, self.home / "none" / "a.json", code=2)
            self.assertIn(f"The folder {str(self.home / 'none')!r} does not exist.", text)
            self.assertIn("create the folder first", text)
            text = self.terminal(*command, file / "a.json", code=2)
            self.assertIn(f"{str(file)!r} is not a folder.", text)
            self.assertNotRegex(text, RAW)

    def test_sample_clips_need_a_new_folder(self):
        for command in (["-m", "tools.fixtures"], ["tools/fixtures.py"]):
            ran = subprocess.run(
                [sys.executable, "-B", *command, str(self.root)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ran.returncode, 1)
            name = repr(str(self.root))
            self.assertIn(
                f"Error: {name} already exists. Nothing changed. Choose a new", ran.stderr
            )
            self.assertNotIn("Traceback", ran.stderr)
        self.assertEqual(self.target.read_bytes(), b"0123456789")


class FolderTests(Messages):
    def test_missing_folder_and_a_file_in_its_place(self):
        none, file = self.home.parent / "none", self.home.parent / "file"
        file.write_text("x")
        for command in (
            ["organize", none, self.home / "new"],
            ["scan", none, "--volume", "New"],
        ):
            text = "".join(self.organize(command) if command[0] == "organize" else ())
            text = text or self.terminal(*command, code=2)
            self.assertIn(f"{str(none)!r} does not exist. Check the path.", text)
            self.assertNotRegex(text, RAW)
        for text in (
            self.terminal("scan", file, "--volume", "New", code=2),
            self.organize(["organize", file, self.home / "new"]),
        ):
            self.assertIn(f"{str(file)!r} is not a folder. Choose a folder.", text)
            self.assertNotRegex(text, RAW)
        self.assertFalse((self.home / "new").exists())
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main(["find", "--work-dir", str(file)]), 2)
        self.assertIn(f"{str(file)!r} is not a folder", err.getvalue())

    def organize(self, command):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(main([*map(str, command)]), 2)
        return err.getvalue()

    def test_archive_folder_must_be_created_first(self):
        none = self.home / "none"
        self.terminal("decide", self.ids()[self.target.name], "--keep", "--favorite")
        for command in (
            ["archive", "--volume", "Test", "--favorite", "--dest", none],
            ["web", "--volume", "Test", "--library", "--archive-dest", none],
        ):
            text = self.terminal(*command, code=2)
            self.assertIn(f"The folder {str(none)!r} does not exist.", text)
            self.assertIn("create the folder first", text)
            self.assertNotRegex(text, RAW)
        self.assertFalse(none.exists())


class MovedClipTests(Messages):
    def test_quarantine_and_restore_say_that_a_scan_is_needed(self):
        run, text = self.move_copy()
        self.assertIn("Scan the volume again.", text)
        self.assertIn("find still lists the moved clips", text)
        self.assertNotRegex(text, RAW)
        text = self.terminal("restore", "--volume", "Test", run, "--apply", answers=phrase)
        self.assertIn("Scan again.", text)
        self.assertEqual(self.target.read_bytes(), self.reference.read_bytes())

    def test_duplicates_says_that_a_file_moved(self):
        self.move_copy()
        third = self.root / "third.mp4"
        third.write_bytes(self.reference.read_bytes())
        for command in (["duplicates"], ["analyze"], ["duplicates", "--similar"]):
            text = self.terminal(*command, "--volume", "Test", code=1)
            if command == ["duplicates"]:
                self.assertIn("edit.mp4 The file was moved, renamed, replaced or deleted", text)
                self.assertIn("since the last scan. Scan the volume again.", text)
            self.assertNotIn("[Errno", text)
        error = self.data("duplicates", "--volume", "Test", code=1)["errors"][0]
        self.assertEqual(error["path"], "edit.mp4")
        self.assertIn("moved", error["error"])

    def test_one_clip_that_moved_is_named(self):
        uid = self.ids()[self.target.name]
        self.target.unlink()
        with patch.object(library_cli.lib, "check_readable"):
            text = self.terminal("tags", "inspect", uid, code=2)
        self.assertNotIn("[Errno", text)
        self.assertNotIn("connect that drive", text)

    def test_missing_original_folder_can_be_created_again(self):
        folder = self.root / "day 1"
        folder.mkdir()
        self.target = self.target.rename(folder / self.target.name)
        run = self.nested()
        folder.rmdir()
        for extra in ([], ["--keep-both"]):
            text = self.terminal("restore", "--volume", "Test", run, *extra, code=2)
            self.assertIn("The original folder of 'day 1/edit.mp4' is missing.", text)
            self.assertIn(f"Create the folder {str(folder)!r} again", text)
            self.assertNotIn("[Errno", text)
            # The browser shows this sentence too.
            self.assertNotIn("--", text)
        folder.write_text("a file")
        text = self.terminal("restore", "--volume", "Test", run, code=2)
        self.assertIn("is not a folder any more", text)
        (error,) = self.data("restore", "--volume", "Test", run, code=2)["errors"]
        self.assertEqual((error["cause"], error["path"]), ("restore", "day 1/edit.mp4"))
        self.assertEqual(error["file"], "day 1")
        self.assertTrue(error["error"].startswith("The original folder of"), error)
        folder.unlink()
        folder.mkdir()
        self.terminal("restore", "--volume", "Test", run, "--apply", answers=phrase)
        self.assertEqual(self.target.read_bytes(), self.reference.read_bytes())

    def test_missing_original_folder_after_an_interrupted_purge(self):
        folder = self.root / "day 1"
        folder.mkdir()
        self.target = self.target.rename(folder / self.target.name)
        run = self.nested()
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        body = confirmation(purge.preview({"ids": [run], "goal_bytes": 0}))
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(purge.commit(body)["errors"])
        folder.rmdir()
        text = self.terminal("restore", "--volume", "Test", run, "--apply", answers=phrase, code=2)
        self.assertIn(f"Create the folder {str(folder)!r} again", text)
        self.assertNotIn("[Errno", text)
        folder.mkdir()
        self.terminal("restore", "--volume", "Test", run, "--apply", answers=phrase)
        self.assertEqual(self.target.read_bytes(), self.reference.read_bytes())

    def nested(self):
        self.terminal("scan", self.root, "-r", "--volume", "Test")
        self.reference.write_bytes(self.target.read_bytes())
        self.terminal("scan", self.root, "-r", "--volume", "Test")
        uid = self.ids()["day 1/edit.mp4"]
        self.terminal("decide", uid, "--reject")
        plan = self.home / "plan.json"
        self.terminal("plan", "--volume", "Test", "--out", plan)
        self.terminal("quarantine", "--plan", plan, "--apply", answers=phrase)
        return self.data("restore", "--volume", "Test")["entries"][0]["id"]

    def test_page_names_the_folder_after_an_interrupted_purge(self):
        run, _ = self.move_copy()
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        body = confirmation(purge.preview({"ids": [run], "goal_bytes": 0}))
        with patch("pyvidsort.purge.os.unlink", side_effect=OSError("unplug")):
            self.assertTrue(purge.commit(body)["errors"])
        (record,) = purge.journal.records()
        with (
            patch.object(quarantine, "check_original_folder", side_effect=Stale("the folder")),
            self.assertRaisesRegex(Stale, "the folder"),
        ):
            recover_pending(purge.session, record, purge.journal)
        self.assertEqual(purge.journal.records()[0]["state"], "purging")

    def test_lost_drive_is_not_a_missing_folder(self):
        class Lost:
            directory = self.root

            def check_volume(self):
                raise Stale("Drive offline")

        with (
            patch.object(quarantine, "directory", side_effect=FileNotFoundError(2, "gone", "x")),
            self.assertRaisesRegex(Stale, "Drive offline"),
        ):
            quarantine.check_original_folder(Lost(), {"path": "x/a.mp4"}, Path("x/a.mp4"))


class ChoiceTests(Messages):
    def test_undecided_clears_the_reason_and_undo_brings_it_back(self):
        uid = self.ids()[self.target.name]
        self.terminal("decide", uid, "--keep", "--reason", "best sound")
        text = self.terminal("decide", uid, "--undecided", "--preview")
        self.assertIn("1 reason of the earlier choice will be cleared. history keeps it:", text)
        text = self.terminal("decide", uid, "--undecided")
        self.assertIn("1 reason of the earlier choice cleared. history keeps it:", text)
        self.assertIn("'best sound'", text)
        item = self.data("find")["items"][0]
        self.assertEqual((item["data"]["choice"], item["data"]["reason"]), ("undecided", ""))
        self.assertIn("best sound", self.terminal("history", uid))
        batch = re.search("Saved batch (\\w+)", text)[1]
        self.terminal("tag", "undo", batch, "--apply")
        item = self.data("find")["items"][0]
        self.assertEqual((item["data"]["choice"], item["data"]["reason"]), ("keep", "best sound"))

    def test_reason_that_a_person_gives_or_that_has_no_choice_stays(self):
        uid = self.ids()[self.target.name]
        self.terminal("decide", uid, "--keep", "--reason", "old")
        self.terminal("decide", uid, "--undecided", "--reason", "look again")
        text = self.terminal("decide", uid, "--undecided")
        self.assertNotIn("cleared", text)
        self.assertEqual(self.data("find")["items"][0]["data"]["reason"], "look again")

    def saved(self, uid):
        (item,) = [i for i in self.data("find")["items"] if i["id"] == uid]
        return item["data"]["choice"], item["data"]["reason"]

    def test_plan_does_not_name_the_reason_of_an_earlier_keep(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        uid = self.ids()[self.target.name]
        self.terminal("decide", uid, "--keep", "--reason", "best sound")
        text = self.terminal("decide", uid, "--undecided")
        self.assertIn("1 reason of the earlier choice cleared. history keeps it:", text)
        reject = self.terminal("decide", uid, "--reject")
        plan = self.terminal("plan", "--volume", "Test", "--out", self.home / "plan.json")
        self.assertIn("Reject ''", plan)
        self.assertNotIn("best sound", plan)
        self.assertIn("best sound", self.terminal("history", uid))
        for saved, wanted in ((reject, ("undecided", "")), (text, ("keep", "best sound"))):
            batch = re.search("Saved batch (\\w+)", saved)[1]
            self.assertNotIn("cleared", self.terminal("tag", "undo", batch, "--apply"))
            self.assertEqual(self.saved(uid), wanted)

    def test_each_new_choice_clears_the_reason_and_the_same_choice_keeps_it(self):
        uid = self.ids()[self.target.name]
        options = {
            "keep": "--keep",
            "protected": "--protect",
            "later": "--later",
            "reject": "--reject",
            "undecided": "--undecided",
        }
        for old, first in options.items():
            for new, option in options.items():
                if new == "reject" and old in ("keep", "protected", "later"):
                    # A hold blocks a direct reject. The way through undecided clears the reason.
                    continue
                with self.subTest(old=old, new=new):
                    unique = ("--acknowledge-unique",)
                    self.terminal("decide", uid, "--undecided")
                    self.terminal("decide", uid, first, "--reason", "why", *unique)
                    preview = self.data("decide", uid, option, "--preview", *unique)
                    data = self.data("decide", uid, option, *unique)
                    lost = [{"id": uid, "path": self.target.name, "reason": "why"}]
                    for report in (preview, data):
                        cleared = report.get("cleared_reasons", [])
                        self.assertEqual(cleared, [] if old == new else lost)
                    self.assertEqual(self.saved(uid), (new, "why" if old == new else ""))

    def test_several_clips_and_other_fields(self):
        ids = list(self.ids().values())
        for uid, option in zip(ids, ("--keep", "--later")):
            self.terminal("decide", uid, option, "--reason", "why")
        self.terminal("tag", "add", ids[0], "--rating", "3")
        self.assertEqual(self.saved(ids[0]), ("keep", "why"))
        text = self.terminal("decide", *ids, "--protect", "--preview")
        self.assertIn(
            "2 reasons of the earlier choices will be cleared. history keeps them:\n", text
        )
        text = self.terminal("decide", *ids, "--keep", "--apply")
        self.assertIn("1 reason of the earlier choice cleared", text)
        self.assertEqual([self.saved(uid) for uid in ids], [("keep", "why"), ("keep", "")])
        self.terminal("decide", ids[0], "--later", "--reason", "why")
        self.assertEqual(self.saved(ids[0]), ("later", "why"))
        # An undo puts everything back, so it does not call the newer reason lost.
        batch = self.data("decide", ids[0], "--keep", "--reason", "new")["batch"]
        self.assertNotIn("cleared", self.terminal("tag", "undo", batch, "--apply"))
        self.terminal("decide", ids[1], "--undecided")
        batch = self.data("decide", ids[1], "--later", "--reason", "new")["batch"]
        self.assertNotIn("cleared", self.terminal("tag", "undo", batch, "--apply"))
        self.assertEqual(self.saved(ids[1]), ("undecided", ""))

    def test_interactive_review_keeps_the_reason_of_the_same_choice(self):
        uid = self.ids()[self.target.name]
        self.terminal("decide", uid, "--keep", "--reason", "best sound")
        for key, reason, wanted in (
            ("k", "", ("keep", "best sound")),
            ("k", "steady", ("keep", "steady")),
            ("l", "", ("later", "")),
        ):
            review = ["review", "--search", self.target.name, "--volume", "Test", "--interactive"]
            text = self.terminal(*review, answers=[key, reason])
            self.assertEqual(self.saved(uid), wanted)
            self.assertEqual("reason of the earlier choice cleared" in text, key == "l")

    def test_import_and_pages_follow_the_same_rule(self):
        uid = self.ids()[self.target.name]
        target = self.home / "edits.json"

        def imported(*options, **fields):
            target.unlink(missing_ok=True)
            self.terminal("decisions", "export", "--output", target)
            doc = json.loads(target.read_text())
            for row in doc["rows"]:
                if row["id"] == uid:
                    row.update(fields)
            target.write_text(json.dumps(doc))
            return self.terminal("decisions", "import", target, *(options or ("--apply",)))

        self.terminal("decide", uid, "--reject", "--acknowledge-unique", "--reason", "blurred")
        self.assertIn("1 reason of the earlier choice cleared", imported(choice="keep"))
        self.assertEqual(self.saved(uid), ("keep", ""))
        self.assertNotIn("replaced", imported(reason="sharp"))
        self.assertEqual(self.saved(uid), ("keep", "sharp"))
        self.assertIn("1 earlier reason will be replaced", imported("--preview", reason="steady"))
        self.assertEqual(self.saved(uid), ("keep", "sharp"))
        (replaced,) = self.data("decisions", "import", target)["replaced_reasons"]
        self.assertEqual(replaced, {"id": uid, "path": self.target.name, "reason": "sharp"})
        redacted = json.loads(self.terminal("decisions", "import", target, "--redact"))
        self.assertEqual(redacted["replaced_reasons_count"], 1)
        self.assertNotIn("sharp", json.dumps(redacted))
        self.assertIn("'sharp'", imported(reason="steady"))
        self.assertEqual(self.saved(uid), ("keep", "steady"))
        self.assertNotIn("cleared", imported(notes="n"))
        self.assertEqual(self.saved(uid), ("keep", "steady"))
        self.assertIn("'steady'", imported(reason=""))
        self.assertEqual(self.saved(uid), ("keep", ""))
        self.terminal("decide", uid, "--undecided")
        self.terminal("decide", uid, "--reject", "--acknowledge-unique", "--reason", "blurred")
        self.assertIn("'blurred'", imported(choice="later", reason="look again"))
        self.assertEqual(self.saved(uid), ("later", "look again"))

        page = library_web.Library(Session.recovery(self.db, self.home, "Test"))
        page.request({"action": "find"})

        def revision():
            return next(i["revision"] for i in self.data("find")["items"] if i["id"] == uid)

        plan = page.request({"action": "preview", "ids": {uid: revision()}, "keep": True})
        self.assertEqual([c["reason"] for c in plan["cleared_reasons"]], ["look again"])
        page.request({"action": "apply", "ticket": plan["ticket"]})
        self.assertEqual(self.saved(uid), ("keep", ""))
        self.terminal("decide", uid, "--keep", "--reason", "sharp")
        card = page.request({"action": "open", "id": uid})["card"]
        body = {"action": "choice", "tokens": [card["id"]], "revision": revision()}
        self.assertNotIn("cleared_reasons", page.request({**body, "choice": "keep"}))
        result = page.request({**body, "choice": "later"})
        self.assertEqual([c["reason"] for c in result["cleared_reasons"]], ["sharp"])
        self.assertEqual(self.saved(uid), ("later", ""))
        page.request({"action": "undo-choice", "batch": result["batch"]})
        self.assertEqual(self.saved(uid), ("keep", "sharp"))

    def test_clip_that_became_a_link_needs_a_scan(self):
        uid = self.ids()[self.target.name]
        self.target.unlink()
        self.target.symlink_to("nowhere")
        text = self.terminal("decide", uid, "--reject", code=2)
        self.assertIn("'edit.mp4': The file was moved, renamed, replaced or deleted", text)
        self.assertIn("Scan the volume again.", text)
        self.assertNotIn("Check the drive", text)

    def test_known_copy_is_not_called_unique(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        with self.db:
            self.db.execute("UPDATE clips SET protections='[]'")
        for answer in ("REJECT", "reject", ""):
            asked = []

            def reply(text, answer=answer, asked=asked):
                asked.append(text)
                return (
                    "r"
                    if text.startswith("Keep [k]") and len(asked) == 1
                    else (answer if "REJECT" in text else "q")
                )

            self.terminal(
                "review",
                "--volume",
                "Test",
                "--goal",
                "1GiB",
                "--interactive",
                answers=reply,
                code=0,
            )
            question = next(text for text in asked if "REJECT" in text)
            self.assertIn("full byte comparison found an exact copy, 'edit.mp4'", question)
            self.assertNotIn("unique", question)
            choices = [i["data"]["choice"] for i in self.data("find")["items"]]
            self.assertEqual("reject" in choices, answer == "REJECT")
            self.terminal("decide", self.ids()["master.mp4"], "--undecided")

    def test_copy_that_was_rejected_in_this_session_does_not_count(self):
        clip = {"online": True, "complete": True, "protections": [], "revision": 0}
        rows = [
            {
                **clip,
                "id": uid,
                "priority": {"kind": "exact", "survivor": {"id": other, "path": other}},
            }
            for uid, other in (("a", "b"), ("b", "a"))
        ]
        asked = []

        def reply(text):
            asked.append(text)
            return "r" if text.startswith("Keep [k]") else "REJECT" if "REJECT" in text else ""

        args = cli.parser().parse_args(["review", "--interactive"])
        with (
            patch("builtins.input", side_effect=reply),
            patch("sys.stdin.isatty", return_value=True),
            patch("pyvidsort.priority.display_row"),
        ):
            library_cli.interactive(args, cli.parser, lambda args: {"items": rows})
        first, second = (text for text in asked if "REJECT" in text)
        self.assertIn("exact copy, 'b'", first)
        self.assertIn("This may be unique.", second)

    def test_clip_without_a_kept_copy_can_be_unique(self):
        row = {"priority": {"kind": "exact", "survivor": {"id": "a", "path": "x'\n.mp4"}}}
        question = library_cli.reject_question(row, set())
        self.assertIn(repr("x'\n.mp4"), question)
        self.assertIn("exact copy", question)
        similar = {"priority": {"kind": "similar", "survivor": {"id": "a", "path": "x"}}}
        for item, rejected in ((row, {"a"}), (similar, set()), ({}, set())):
            self.assertIn("This may be unique.", library_cli.reject_question(item, rejected))


class ReportTests(Messages):
    def test_counts_of_one(self):
        self.assertIn("1 match\n", self.terminal("find", "--path", "edit.mp4"))
        self.assertIn("2 matches\n", self.terminal("find"))
        self.assertEqual(wording.count(0, "match", "matches"), "0 matches")
        self.assertEqual(wording.count(1, "candidate pair"), "1 candidate pair")
        single = self.home.parent / "single"
        single.mkdir()
        (single / "a.mp4").write_bytes(b"x")
        code = 1
        text = self.terminal("scan", single, "--volume", "One", "--profile", "light", code=code)
        self.assertIn("1 probe planned", text)
        self.assertIn("One: 1 video, ", text)
        pair = self.home.parent / "pair"
        pair.mkdir()
        for name in ("a.mp4", "b.mp4"):
            (pair / name).write_bytes(b"x")
        self.terminal("scan", pair, "--volume", "Pair")
        self.assertIn("1 verified group, ", self.terminal("duplicates", "--volume", "Pair"))

    def test_reached_limit_names_the_option(self):
        for reached, option in ((BYTES_REACHED, "--max-bytes"), (TIME_REACHED, "--max-seconds")):
            text = cli.limit(reached)
            self.assertIn(f"The limit of {option} is reached", text)
            self.assertIn(f"Repeat the command with a higher {option}.", text)
            self.assertTrue(text.endswith(f"({reached})"))
        self.assertEqual(cli.limit("Short read"), "Short read")
        for command in (["analyze"], ["duplicates", "--similar"]):
            args = [*command, "--volume", "Test", "--max-bytes", 0]
            _, err = self.run_command(*args, code=1)
            self.assertRegex(err, r"(?m)^The limit of --max-bytes is reached")
            self.assertNotRegex(err, r"(?m)^ ")
            errors = self.data(*args, code=1)["errors"]
            self.assertIn({"error": BYTES_REACHED}, errors)

    def test_reports_are_text_without_json(self):
        run, _ = self.move_copy()
        for command, words in (
            (["doctor"], ["Work directory", "FFmpeg:", "bytes free"]),
            (["catalog", "stats"], ["'Test' at", "2 clips", "Catalog: ", "bytes"]),
            (["restore", "--volume", "Test"], ["1 entry that you can restore", run, "'edit.mp4'"]),
            (["restore", "--volume", "Test", "--history"], [run, "UTC applied"]),
            (["restore", "--volume", "Test", run], ["Preview only · nothing was moved", run]),
            (["suggestions", "list"], ["0 suggestions"]),
        ):
            with self.subTest(command=command):
                text, _ = self.run_command(*command)
                for word in words:
                    self.assertIn(word, text)
                self.assertNotRegex(text, RAW)
                self.assertNotIn('{"', text)
                report = self.data(*command)
                self.assertEqual(report["schema"], 1)
        self.terminal("restore", "--volume", "Test", run, "--apply", answers=phrase)
        text = self.terminal("restore", "--volume", "Test")
        self.assertEqual(text, "0 entries that you can restore\n")
        self.assertEqual(self.data("restore", "--volume", "Test")["entries"], [])

    def test_similar_pairs_are_readable(self):
        side = {
            "duration": 4.0,
            "video": {
                "codec_name": "h264",
                "width": 320,
                "height": 240,
                "avg_frame_rate": "10/1",
                "rotation": 0,
                "color_transfer": None,
                "color_primaries": None,
            },
            "audio": [{"codec": "aac", "channels": 1, "language": None}],
        }
        silent = {**side, "audio": []}
        pair = {
            "paths": ["a.mp4", "x/it's.mp4"],
            "mean_similarity": 0.98,
            "evidence": [[0.8, 0.8, 1.0], [2.4, 2.41, 0.96]],
            "media": [side, silent],
            "differences": ["audio", "avg_frame_rate"],
            "uncertainty": "Only sampled pictures matched.",
        }
        out = io.StringIO()
        with redirect_stdout(out):
            summaries.similar_match(pair)
            summaries.similar_details(pair)
        self.assertEqual(
            out.getvalue(),
            "98.0% fingerprint agreement: 'a.mp4' and \"x/it's.mp4\"\n"
            "  Pictures that match, at seconds in the first and in the second clip:\n"
            "    0.80 and 0.80 · 100.0%\n"
            "    2.40 and 2.41 · 96.0%\n"
            "  'a.mp4': 4.0 s · 320 × 240 · 10/1 fps · h264 · sound aac 1 channel\n"
            '  "x/it\'s.mp4": 4.0 s · 320 × 240 · 10/1 fps · h264 · no sound\n'
            "  Different: sound, frame rate\n"
            "  Only sampled pictures matched.\n",
        )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_similar_command(self):
        folder = self.home.parent / "real"
        folder.mkdir()
        source = ["-f", "lavfi", "-i", "testsrc2=s=160x120:r=10:d=4", "-c:v", "libx264", "-g", "5"]
        ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", *source]
        subprocess.run([*ffmpeg, folder / "a.mp4"], check=True)
        shutil.copyfile(folder / "a.mp4", folder / "b.mp4")
        self.terminal("scan", folder, "--volume", "Real", "--profile", "light")
        text = self.terminal("duplicates", "--similar", "--volume", "Real")
        self.assertIn("100.0% fingerprint agreement: 'a.mp4' and 'b.mp4'\n", text)
        self.assertIn("Sources: 2 originals.", text)
        self.assertIn("1 candidate pair. ", text)
        self.assertNotRegex(text, RAW)
        pair = self.data("duplicates", "--similar", "--volume", "Real")["pairs"][0]
        self.assertEqual(pair["paths"], ["a.mp4", "b.mp4"])
        self.assertIsInstance(pair["evidence"][0], list)


class ExchangeMessageTests(Messages):
    def setUp(self):
        super().setUp()
        self.uid = self.ids()[self.target.name]
        self.file = self.home / "labels.json"
        self.terminal(
            "tag", "add", self.uid, "--client", "ACME", "--notes", "secret", "--rating", 5
        )

    def export(self, *args, name="labels.json"):
        file = self.home / name
        return self.terminal("tags", "export", "--clip", self.uid, "--output", file, *args)

    def load(self, *args, code=0):
        return self.terminal("tags", "import", self.file, *args, code=code)

    def change(self, **fields):
        saved = json.loads(self.file.read_text())
        rows = next(v for v in saved.values() if isinstance(v, list))
        rows[0].update(fields)
        self.file.write_text(json.dumps(saved))

    def test_private_fields_that_are_left_out(self):
        note = "2 private fields left out. Use --private to include them.\n"
        self.assertIn(note, self.export())
        self.assertNotIn("left out", self.export("--private", name="all.json"))
        self.assertNotIn("left out", self.load())
        self.file = self.home / "all.json"
        self.assertIn(note, self.load())
        self.assertNotIn("left out", self.load("--private", "--merge", "keep-local"))
        self.assertEqual(self.data("tags", "import", self.file)["private_left_out"], 2)

    def test_malformed_rows_are_refused_and_change_nothing(self):
        self.terminal("tag", "add", self.uid, "--in", 1, "--out", 2, "--notes", "n")
        self.export("--private")
        self.terminal("decisions", "export", "--output", self.home / "decisions.json")
        odd = [None, True, -1, 1e999, "abc", "", ["x"], [[1]], [None], {}, {"a": 1}]
        odd += [[{}], [{"notes": "n"}], [{"start": 1, "end": 2}], [{"notes": []}], "\x1b[2J"]
        before = self.data("find")["items"], self.data("history", self.uid)["history"]
        choose = random.Random(192)
        for command, options in (
            ("tags", ()),
            ("tags", ("--private",)),
            ("tags", ("--merge", "prefer-incoming")),
            ("tags", ("--match-by-content",)),
            ("decisions", ()),
        ):
            file = self.file if command == "tags" else self.home / "decisions.json"
            saved = json.loads(file.read_text())
            (row,) = [r for r in saved["rows"] if r["id"] == self.uid]
            cases = [{field: value} for field in row for value in odd]
            for _ in range(20):
                cases.append({f: choose.choice(odd) for f in choose.sample(sorted(row), 3)})
            changed = self.home / "changed.json"
            refused = 0
            for case in cases:
                with self.subTest(command=command, options=options, case=case):
                    changed.write_text(json.dumps({**saved, "rows": [{**row, **case}]}))
                    out, err = io.StringIO(), io.StringIO()
                    args = [command, "import", changed, *options, "--json"]
                    with redirect_stdout(out), redirect_stderr(err):
                        code = main([*map(str, args), "--work-dir", str(self.home)])
                    data = json.loads(out.getvalue())
                    self.assertIn(code, (0, 1, 2))
                    self.assertEqual(data["status"] == "error", code == 2)
                    refused += code == 2
            self.assertGreater(refused, len(cases) / 3)
            for ranges in (["x"], "abc", [[1]], {"a": 1}):
                changed.write_text(json.dumps({**saved, "rows": [{**row, "ranges": ranges}]}))
                self.terminal(command, "import", changed, *options, "--apply", code=2)
        after = self.data("find")["items"], self.data("history", self.uid)["history"]
        self.assertEqual(after, before)

    def test_left_out_notes_are_counted_before_the_merge(self):
        self.terminal("tag", "add", self.uid, "--in", 1, "--out", 2, "--notes", "n")
        self.export("--private")
        for options in ((), ("--match-by-content",), ("--merge", "keep-local")):
            self.assertIn("3 private fields left out.", self.load(*options))

    def test_refusal_of_a_row_keeps_its_kind_and_has_one_next_step(self):
        row = {"id": "1" * 32, "volume": "Test", "path": "a.mp4"}
        missing = FileNotFoundError(errno.ENOENT, "No such file or directory", "a.mp4")
        for error, kind, text in (
            (Stale("Changed."), Stale, "Changed."),
            (ValueError("Invalid."), ValueError, "Invalid."),
            (KeyError("x"), KeyError, "x"),
            (TypeError("x"), ValueError, "Invalid exchange data."),
            (
                missing,
                Stale,
                (
                    "The file was moved, renamed, replaced or deleted since the last scan. Scan "
                    "the volume again, then repeat the import. (No such file or directory)"
                ),
            ),
            (
                OSError("File changed since inventory"),
                Stale,
                "File changed since inventory. Scan the volume again, then repeat the import.",
            ),
        ):
            with self.assertRaises(Exception) as caught, exchange.naming(row):
                raise error
            self.assertIs(type(caught.exception), kind)
            self.assertTrue(str(caught.exception).strip("'").endswith(text), caught.exception)

    def test_refusal_of_a_row_keeps_its_lines_and_details(self):
        row = {"id": "1" * 32, "volume": "Test", "path": "a.mp4"}
        for kind in (Blocked, Unreachable):
            with self.assertRaises(kind) as caught, exchange.naming(row):
                raise kind(Lines("No answer. Run:", "  pyvidsort scan"), volume="Test")
            self.assertIs(type(caught.exception), kind)
            self.assertEqual(caught.exception.details, {"volume": "Test"})
            first, second = str(caught.exception).lines
            self.assertTrue(first.endswith("'a.mp4': No answer. Run:"), first)
            self.assertEqual(second, "  pyvidsort scan")

    def test_values_that_a_merge_does_not_take(self):
        self.export("--private")
        self.terminal("tag", "add", self.uid, "--rating", 2, "--notes", "mine")
        text = self.load("--private", "--merge", "keep-local")
        self.assertIn("Values of the file that --merge keep-local does not take:", text)
        self.assertIn(f"{self.uid} 'Test' 'edit.mp4' · rating: 5, stays 2\n", text)
        self.assertIn("· notes: 'secret', stays 'mine'\n", text)
        text = self.load("--private", "--merge", "prefer-incoming")
        self.assertIn("· rating: 2, replaced by 5\n", text)
        text = self.load("--merge", "keep-local")
        self.assertIn("· rating: 5, stays 2\n", text)
        self.assertNotIn("secret", text)
        report = self.data("tags", "import", self.file, "--private", "--merge", "keep-local")
        self.assertEqual([e["field"] for e in report["not_taken"]], ["rating", "notes"])
        args = ("tags", "import", self.file, "--private", "--merge", "keep-local", "--redact")
        text = self.terminal(*args)
        self.assertEqual(json.loads(text)["not_taken_count"], 2)
        for private in ("secret", "mine", "edit.mp4"):
            self.assertNotIn(private, text)

    def test_range_notes_that_a_merge_does_not_take(self):
        ends = ["--in", 1, "--out", 3]
        self.terminal("tag", "add", self.uid, *ends, "--tag", "blue", "--notes", "first")
        self.export("--private")
        rows = json.loads(self.file.read_text())
        ranges = next(v for v in rows.values() if isinstance(v, list))[0]["ranges"]
        self.change(ranges=[{**ranges[0], "notes": "second"}])
        report = self.data("tags", "import", self.file, "--private", "--merge", "keep-local")
        lost = [(e["field"], e["not_taken"], e["taken"]) for e in report["not_taken"]]
        self.assertEqual([entry[1:] for entry in lost], [("second", "first")])
        self.assertIn("notes of the range 1", lost[0][0])
        # Without --private, no note is read. The report counts the notes and names none.
        text = self.load("--merge", "keep-local")
        self.assertNotIn("second", text)
        self.assertNotIn("does not take", text)
        # The notes and the client of the clip, and the note of the range.
        self.assertIn("3 private fields left out.", text)

    def test_each_refusal_names_the_clip(self):
        clip = f"Nothing was imported. Clip {self.uid} 'Test' 'edit.mp4': "
        self.export()
        self.terminal("tag", "add", self.uid, "--rating", 2)
        self.assertIn(clip + "Divergent versions.", self.load(code=2))
        self.change(revision=2)
        self.assertIn(clip + "Metadata conflict.", self.load(code=2))
        merge = ["--merge", "keep-local"]
        self.change(sha256="0" * 64)
        self.assertIn(clip + "Portable content check failed.", self.load(*merge, code=2))
        self.change(sha256="", bytes=3)
        self.assertIn(clip + "Invalid recording size or digest.", self.load(*merge, code=2))
        self.change(sha256="0" * 64, bytes=self.target.stat().st_size)
        self.target.write_bytes(b"9876543210")
        text = self.load(*merge, code=2)
        self.assertIn("'edit.mp4'", text)
        self.assertRegex(text, "[Ss]can|[Ss]earch again")
        self.assertEqual(self.data("find", "--path", "edit.mp4")["items"][0]["revision"], 2)

    def test_bad_row_has_its_number(self):
        self.export()
        for change in ({"revision": -1}, {"path": 3}, {"extra": 1}):
            saved = self.file.read_text()
            self.change(**change)
            text = self.load(code=2)
            self.assertIn("Nothing was imported. Row 1 of the file: ", text)
            self.file.write_text(saved)


class EscapeTests(unittest.TestCase):
    """A clip, its metadata or a saved text must not control the terminal."""

    BAD = "\x1b[2J\nFAKE\u202e"

    def check(self, show, *args):
        """Return the printed text, in which each bad value is escaped."""
        out = io.StringIO()
        with redirect_stdout(out):
            show(*args)
        text = out.getvalue()
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)
        self.assertNotRegex(text, r"(?m)^FAKE")
        self.assertIn(r"\x1b[2J\nFAKE\u202e", text)
        return text

    def each(self, show, data, *args):
        """Put the bad value into one text after the other, at any depth, and print the report."""

        def places(value, path=()):
            if path[-1:] == ("install",):
                return
            if isinstance(value, (dict, list)):
                pairs = value.items() if isinstance(value, dict) else enumerate(value)
                for key, part in pairs:
                    yield from places(part, (*path, key))
            elif isinstance(value, str):
                yield path

        found = list(places(data))
        self.assertTrue(found)
        for path in found:
            with self.subTest(show=show.__name__, path=path):
                changed = copy.deepcopy(data)
                *parents, last = path
                part = changed
                for key in parents:
                    part = part[key]
                part[last] = self.BAD
                self.check(show, changed, *args)

    def test_similar_pair(self):
        video = {
            "codec_name": "h264",
            "width": "320",
            "height": "240",
            "avg_frame_rate": "10/1",
            "rotation": "90",
            "color_transfer": "pq",
            "color_primaries": "bt2020",
        }
        audio = [{"codec": "aac", "channels": "2", "language": "eng"}]
        pair = {
            "paths": ["a.mp4", "b.mp4"],
            "media": [{"duration": "4", "video": video, "audio": audio}] * 2,
            "differences": ["other"],
            "uncertainty": "Only pictures.",
        }
        self.each(summaries.similar_details, pair)
        match = {"paths": ["a", "b"], "mean_similarity": 1.0, "evidence": [[1.0, 1.0, 1.0]]}
        self.each(summaries.similar_match, match)
        self.assertNotIn("\x1b", summaries.sources({self.BAD: 1}))

    def test_work_folder_reports(self):
        found = {
            f"{n}{end}": True for n in ("ffmpeg", "ffprobe") for end in ("_available", "_fd_input")
        }
        texts = {"work_dir": "/w", "ffmpeg": "/bin/ffmpeg", "ffprobe": "/bin/ffprobe"}
        entry = {"name": "numpy", "needed_for": "pictures", "install": "Run: pip"}
        numbers = {"writable": True, "free_bytes": 1, "video_decoders_count": 1}
        numbers["native_visual"] = True
        self.each(summaries.doctor, {**found, **texts, **numbers, "missing": [entry]})
        root = {"volume": "V", "path": "/v", "state": "online"}
        sizes = ("database", "review", "cleanup", "plan", "batch", "archive", "journal", "temp")
        data = {f"{name}_bytes": 1 for name in (*sizes, "cache")}
        for name in ("saved", "unused", "unnamed"):
            data.update({f"{name}_frames": 1, f"{name}_frame_bytes": 1})
        root.update(catalog_entries=1, logical_bytes=1)
        self.each(summaries.catalog, {**data, "roots": [root], "unclear_frames": 1})

    def test_recovery_reports(self):
        approved = {"approved_revision": "r", "expires_in_seconds": 1}
        self.each(summaries.quarantine, approved)
        moved = {"revision": "r", "entries": [{"id": "i", "state": "applied", "path": "a"}]}
        self.each(summaries.quarantine, moved)
        entry = dict.fromkeys(("id", "state", "path", "batch", "output", "archive"), "x")
        entry.update(dict.fromkeys(("restore_target", "related_id", "recovery_root"), "x"))
        entry["events"] = [{"created_utc": "2026", "state": "applied"}]
        data = {"volume": "V", "entries": [entry, {**entry, "damaged": "Damaged."}]}
        args = types.SimpleNamespace(history=True, apply=False, at_root=None, volume="V")
        self.each(summaries.restore, data, args, [])

    def test_suggestions(self):
        row = {"id": "i", "state": "pending", "label": "boat", "resolved": "ship", "path": "a"}
        row["evidence"] = {"model": "m", "moments": [{"at": 1.0}]}
        args = types.SimpleNamespace(action="list")
        self.each(summaries.suggestions, {"proposals": [row], "applied": False}, args, [])

    def test_storage_review(self):
        clip = {"id": "i", "path": "a", "bytes": 1, "width": 1, "height": 1, "fps": "10/1"}
        clip.update(duration=1, audio_tracks=1, audio_channels=[2], audio_languages=["eng"])
        clip.update(created="2026", camera="c", rating=1)
        row = {"rank": 1, "verified_bytes": 1, "review_bytes": 1, "remaining_bytes": 1, "seek": 0}
        row.update(kind="exact", clip=clip, survivor=clip, reasons=["Exact copy."])
        self.each(priority.display_row, row)

    def test_real_lines_stay_lines(self):
        lines = Lines("Run:", "  pyvidsort scan " + self.BAD)
        self.assertEqual(wording.safe(lines).lines, ["Run:", repr(lines.lines[1])])
        own = Lines("Run:", "  pyvidsort scan")
        self.assertEqual(wording.safe(own).lines, own.lines)
        for text in (wording.plain(Stale(own)), wording.clip(Stale(own)), cli.limit(own)):
            self.assertEqual(text.lines, own.lines)

    def test_stopped_cleanup_names_the_clip_and_the_reason(self):
        item = {"id": "i", "path": "a.mp4"}
        error = plans.stopped_at(item, OSError(errno.ENOSPC, "No space left", "x"))
        self.assertEqual((error["id"], error["path"]), ("i", "a.mp4"))
        self.assertEqual(
            error["error"],
            "Stopped at 'a.mp4'. The drive of 'x' is full. Free some space on it, then try again. "
            "(No space left)",
        )
        own = Lines("Run:", "  pyvidsort scan")
        self.assertEqual(
            plans.stopped_at(item, Stale(own))["error"].lines,
            ["Stopped at 'a.mp4'. Run:", "  pyvidsort scan"],
        )

    def test_names_in_error_lines(self):
        args = types.SimpleNamespace(command="other", json=False, redact=False)
        for name, shown in (("it's a.mp4", "it's a.mp4"), (self.BAD, repr(self.BAD))):
            for key in ("path", "clip", "id"):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    data = {"errors": [{key: name, "error": "Changed."}]}
                    cli.display(args, data, "partial")
                self.assertEqual(err.getvalue(), f"{shown} Changed.\n")

    def test_system_errors(self):
        for code in (*errno.errorcode, 9999):
            exc = OSError(code, self.BAD, "/x/" + self.BAD)
            clip = OSError(code, "text", "a")
            clip.clip_path = self.BAD
            for text in (wording.plain(exc), wording.clip(exc), wording.plain(clip)):
                self.assertTrue(text.isprintable(), text)
        for call in (wording.missing_folder, wording.real_folder, wording.input_file):
            with self.assertRaises(OSError) as caught:
                raise call(Path("/none") / self.BAD)
            self.assertTrue(wording.plain(caught.exception).isprintable())


class WordingTests(unittest.TestCase):
    def test_lost_drive_is_not_a_moved_clip(self):
        for code in wording.GONE:
            lost = OSError(code, os.strerror(code), "/Volume/SHOOT")
            self.assertEqual(
                wording.clip(lost),
                "The folder '/Volume/SHOOT' cannot be reached. Connect its drive. "
                f"({os.strerror(code)})",
            )
            text = wording.clip(OSError(code, os.strerror(code), "a.mp4"))
            self.assertIn("since the last scan. Scan the volume again. (", text)

    def test_common_system_errors(self):
        for code, expected in (
            (errno.ENOENT, "'/x/a\\n' does not exist. Check the path."),
            (errno.EEXIST, "'/x/a\\n' already exists, and pyvidsort does not replace it."),
            (errno.ENOTDIR, "'/x/a\\n' is not a folder. Choose a folder."),
            (errno.EISDIR, "'/x/a\\n' is a folder, not a file."),
            (errno.EACCES, "This account has no access to '/x/a\\n'."),
            (errno.EPERM, "This account has no access to '/x/a\\n'."),
            (errno.ENOSPC, "The drive of '/x/a\\n' is full. Free some space on it"),
            (errno.EROFS, "The drive of '/x/a\\n' is read-only."),
            (errno.EAGAIN, "'/x/a\\n' is in use by another program."),
            (errno.EIO, "The system reported a problem with '/x/a\\n'."),
        ):
            exc = OSError(code, os.strerror(code), "/x/a\n")
            for text in (wording.plain(exc), wording.plain(OSError(code, os.strerror(code)))):
                self.assertNotIn("[Errno", text)
                self.assertTrue(text.endswith(f"({os.strerror(code)})"))
            self.assertTrue(wording.plain(exc).startswith(expected), wording.plain(exc))
            # A page shows the text about a clip.
            self.assertNotIn(" --", wording.clip(exc))

    def test_own_texts_stay(self):
        for exc in (OSError("File changed since inventory"), ValueError("x"), Stale("y")):
            self.assertEqual(wording.plain(exc), str(exc))
            self.assertEqual(wording.clip(exc), str(exc))

    def test_missing_program_is_not_a_missing_clip(self):
        text = wording.clip(FileNotFoundError(errno.ENOENT, "No such file", "ffmpeg"))
        self.assertIn("ffmpeg", text)
        self.assertNotIn("scan", text)

    def test_new_file_is_private_and_never_replaces(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.json"
            os.close(wording.new_file(path))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.write_text("mine")
            link = Path(folder) / "link.json"
            link.symlink_to(Path(folder) / "target.json")
            for taken in (path, link):
                with self.assertRaises(FileExistsError):
                    wording.new_file(taken)
            self.assertEqual(path.read_text(), "mine")
            self.assertFalse((Path(folder) / "target.json").exists())


if __name__ == "__main__":
    unittest.main()
