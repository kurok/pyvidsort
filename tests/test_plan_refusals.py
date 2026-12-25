"""A refused plan must name what blocks it and suggest commands that work."""

import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, plans, purge, quarantine
from pyvidsort.cli import main, parser, run
from pyvidsort.review import Session, Stale
from tests.test_inventory import snapshot
from tests.test_web import ReviewFixture


class Commands:
    """Run commands as a creator types them. Each prompt gets the phrase it asks for."""

    volume = "Test"
    RESTORE = "restore --volume Test {run} --preview"
    launch, request, settle = (
        getattr(ReviewFixture, name) for name in ("launch", "request", "settle")
    )
    usual = None

    def terminal(self, *args, code=0, printed=False):
        """Run a command in the work folder of this test. A printed one must name it itself."""
        self.settle()
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch(
                "builtins.input",
                side_effect=lambda text: re.search("[Tt]ype (.+?)(?: to confirm.*)? > ", text)[1],
            ),
        ):
            place = [] if printed else ["--work-dir", str(self.home)]
            # Without its own work folder, a printed command would use this other one.
            usual = self.usual or self.home.parent / "other"
            with patch.dict(os.environ, {"PYVIDSORT_HOME": str(usual)}):
                result = main([*map(str, args), *place])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def report(self, *args, code=0):
        return json.loads(self.terminal(*args, "--json", code=code))

    def scan(self):
        self.terminal("scan", self.root, "-r", "--volume=" + self.volume)

    def plan(self, *args, code=0):
        self.file = self.home / f"plan-{len(list(self.home.glob('plan-*')))}.json"
        return self.report("plan", "--volume=" + self.volume, "--out", self.file, *args, code=code)

    def refused(self, *args):
        """Return the text and the details. Both must describe the same refusal."""
        before = snapshot(self.root)
        text = self.terminal(
            "plan", "--volume=" + self.volume, "--out", self.home / "no.json", *args, code=2
        )
        report = self.plan(*args, code=2)
        self.assertEqual(report["status"], "error")
        (error,) = report["errors"]
        self.assertEqual(text, f"Error: {error['error']}\n")
        self.assertFalse((self.home / "no.json").exists() or self.file.exists())
        # Only a printed command may show a full path, because it has to find the work folder.
        shown = (text + json.dumps(report)).replace(f" --work-dir {self.home.resolve()}", "")
        self.assertNotIn(str(self.home.parent), shown)
        self.assertEqual(before, snapshot(self.root))
        return text, error

    def browse(self, *words):
        """Start the browser session that a web command opens."""
        self.settle()
        self.session = run(parser().parse_args([*words, "--work-dir", str(self.home)]))
        self.launch(allow_cleanup="--allow-cleanup" in words)

    def post(self, path, body):
        headers = {**self.auth, "Origin": self.server.origin, "Content-Type": "application/json"}
        code, _, data = self.request(path, headers, json.dumps(body), "POST")
        return code, json.loads(data)

    def follow(self, command, *, preview=True, named=True):
        """Run a suggested command exactly as printed, then its version with --apply.

        The commands of a page and of a report do not name the work folder, and a note says so.
        """
        words = shlex.split(command)
        self.assertEqual(words[0], "pyvidsort")
        shown = self.terminal(*words[1:], printed=named)
        if preview:
            self.assertIn("--preview", words)
            apply = [w.replace("--preview", "--apply") for w in words[1:]]
            self.terminal(*apply, printed=named)
        return shown

    def command(self, words):
        return f"pyvidsort {words} --work-dir {shlex.quote(str(self.home.resolve()))}"

    def quarantine(self, code=0):
        self.plan()
        self.terminal("quarantine", "--plan", self.file, "--apply", code=code)
        return {
            r["path"]: r["id"] for r in self.report("restore", "--volume=" + self.volume)["entries"]
        }

    def pending(self):
        rows = self.report("restore", "--volume=" + self.volume, "--history")["entries"]
        return [r for r in rows if r["state"] in ("prepared", "restoring", "purging")]

    def interrupted(self, reason, command, *, total=1):
        text, error = self.refused()
        self.assertIn(f"This volume has {total}.", text)
        # The closing advice must fit the suggested commands.
        self.assertEqual("--apply instead of --preview" in text, "--preview" in command)
        self.assertEqual("inspect the quarantine folder by hand" in text, "--history" in command)
        self.assertEqual("first look for the file" in text, "--close-missing" in command)
        self.assertEqual("A restored clip can lose its decision" in text, command == self.RESTORE)
        self.assertNotIn("NAME", text)
        self.assertEqual(error["cause"], "interrupted")
        pending = self.pending()
        self.assertEqual(
            [(r["id"], r["path"], r["state"]) for r in error["blocked"]],
            [(r["id"], r["path"], r["state"]) for r in pending],
        )
        for row in error["blocked"]:
            self.assertEqual(row["reason"], reason)
            self.assertEqual(
                row["command"], self.command(command.format(run=row["id"])), error["error"]
            )
            self.assertIn(f"  {row['id']} {row['path']!r} · {reason}\n    {row['command']}\n", text)
        return error["blocked"]

    def recover(self, rows):
        for row in rows:
            self.follow(row["command"])
        self.assertEqual(self.pending(), [])
        self.scan()

    def stop_purge(self, run_id, *, removed):
        """Stop before the removal, or between the removal and the last journal write."""
        save = quarantine.Journal.save

        def killed(journal, record, state):
            if state == "purged":
                raise KeyboardInterrupt
            save(journal, record, state)

        failure = (
            patch.object(quarantine.Journal, "save", killed)
            if removed
            else patch.object(purge.os, "unlink", side_effect=OSError("unplug"))
        )
        with failure:
            self.terminal(
                "purge", "--volume", "Test", run_id, "--apply", code=130 if removed else 1
            )


class RejectedClips(Commands, unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "work"
        self.root = self.home.parent / "media"
        (self.root / "x").mkdir(parents=True)

    def clips(self, *names, scan=True):
        for number, name in enumerate(names):
            data = f"recording {number}".encode()
            (self.root / name).write_bytes(data)
            (self.root / "x" / name).write_bytes(data)
        if scan:
            self.scan()

    def reject(self, *names):
        ids = {i["path"]: i["id"] for i in self.report("find")["items"]}
        for name in names:
            self.terminal("decide", ids["x/" + name], "--reject")
        return [ids["x/" + name] for name in names]

    def hold(self, *names):
        for name in names:
            (self.root / "x" / name).with_suffix(".keep").touch()
        self.scan()

    def test_hold_marker_after_a_rejection_names_the_clip_and_both_ways_out(self):
        self.clips("a.mp4", "b.mp4")
        _, uid = self.reject("a.mp4", "b.mp4")
        self.plan()
        self.hold("b.mp4")
        text, error = self.refused()
        self.assertIn("1 of 2 recordings", text)
        self.assertIn("'x/b.mp4' · protected: companion, hold marker", text)
        self.assertNotIn("x/a.mp4", text)
        self.assertIn("Or plan only other recordings with --clip PATH.", text)
        self.assertNotIn("segment marks", text)
        self.assertEqual(error["cause"], "protected")
        (row,) = error["blocked"]
        self.assertEqual((row["id"], row["path"], row["decision"]), (uid, "x/b.mp4", "reject"))
        self.assertIn(row["command"], text)
        # A rescan alone changes nothing. The text offers it only for a cause that is gone.
        self.scan()
        self.assertEqual(self.refused()[1]["blocked"], error["blocked"])
        self.assertIn("A rescan helps only after the cause of the protection is gone.", text)
        # Other rejects stay available and the protected clip never enters a plan.
        chosen = self.plan("--clip", "x/a.mp4")
        self.assertEqual([r["path"] for r in chosen["recordings"]], ["x/a.mp4"])
        self.assertEqual(
            self.refused("--clip", "x/a.mp4", "--clip", "x/b.mp4")[1]["blocked"], error["blocked"]
        )
        self.follow(row["command"], preview=False)
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    def test_removed_marker_needs_only_a_rescan(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.hold("a.mp4")
        text, _ = self.refused()
        # No other recording is left, so --clip could not help here.
        self.assertNotIn("--clip", text)
        (self.root / "x/a.keep").unlink()
        self.scan()
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    def test_clip_is_not_offered_when_every_other_reject_is_protected(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        self.hold("a.mp4", "b.mp4")
        text, error = self.refused("--clip", "x/a.mp4")
        self.assertIn("1 of 1 recordings", text)
        self.assertEqual([r["path"] for r in error["blocked"]], ["x/a.mp4"])
        self.assertNotIn("--clip", text)

    def test_an_older_plan_names_the_protected_clip_too(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        self.plan()
        self.hold("b.mp4")
        for args in (("plan", "show", self.file), ("quarantine", "--plan", self.file)):
            (error,) = self.report(*args, code=2)["errors"]
            self.assertEqual([r["path"] for r in error["blocked"]], ["x/b.mp4"])

    def test_long_lists_are_shortened_with_a_total_and_kept_whole_in_json(self):
        names = [f"{n}.mp4" for n in range(plans.LISTED + 2)]
        self.clips("free.mp4", *names)
        self.reject("free.mp4", *names)
        self.hold(*names)
        text, error = self.refused()
        self.assertIn("7 of 8 recordings", text)
        self.assertEqual(text.count("pyvidsort decide"), plans.LISTED)
        self.assertIn("2 more. --json lists all of them.", text)
        self.assertEqual([r["path"] for r in error["blocked"]], ["x/" + n for n in names])
        for row in error["blocked"]:
            self.follow(row["command"], preview=False)
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/free.mp4"])

    def test_other_protections_are_named(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        with closing(catalog.connect(self.home)) as db, db:
            db.execute(
                "UPDATE clips SET protections=? WHERE path='x/a.mp4'",
                (json.dumps(["camera structure or possible span"]),),
            )
            # The catalog can block a clip without a listed protection.
            db.execute("UPDATE clips SET failure='private detail' WHERE path='x/b.mp4'")
        text, error = self.refused()
        self.assertIn("protected: camera structure or possible span", text)
        self.assertEqual(error["blocked"][1]["reason"], "protected: recording issue")
        with closing(catalog.connect(self.home)) as db, db:
            db.execute(
                "UPDATE clips SET failure=NULL,companions='[\"b.xmp\"]' WHERE path='x/b.mp4'"
            )
        self.assertEqual(self.refused()[1]["blocked"][1]["reason"], "protected: companion")

    def test_changed_and_missing_files_are_told_apart_from_protected_ones(self):
        self.clips("a.mp4", "b.mp4", "c.mp4", "d.mp4")
        self.reject("a.mp4", "b.mp4", "c.mp4", "d.mp4")
        self.hold("d.mp4")
        (self.root / "x/b.mp4").write_bytes(b"another take")
        (self.root / "x/c.mp4").unlink()
        text, error = self.refused()
        self.assertIn("2 of 4 recordings", text)
        self.assertEqual(error["cause"], "changed")
        self.assertEqual(
            [(r["path"], r["reason"]) for r in error["blocked"]],
            [("x/b.mp4", "changed"), ("x/c.mp4", "missing or no access")],
        )
        self.assertIn("\nRescan, then review them again.", text)
        self.scan()
        self.assertEqual(self.refused()[1]["cause"], "protected")

    def test_folder_without_access_is_not_called_only_missing(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        folder = self.root / "x"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        text = self.terminal("plan", "--volume", "Test", "--out", self.home / "no.json", code=2)
        self.assertIn("'x/a.mp4' · missing or no access", text)
        self.assertFalse((self.home / "no.json").exists())

    def test_lost_drive_is_not_reported_as_changed_files(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        check = plans.storage.require_moves
        away = self.root.with_name("away")

        def unplug(folder):
            check(folder)
            self.root.rename(away)

        with patch.object(plans.storage, "require_moves", unplug):
            text = self.terminal("plan", "--volume", "Test", "--out", self.home / "no", code=2)
        self.assertIn("Drive offline", text)

    def test_names_cannot_change_the_terminal_or_the_command(self):
        name = "a\x1b[2J\n\u202e'.mp4"
        # Without a space, a value that starts with a dash needs the --volume=NAME form.
        self.volume = "-my'drive';$(touch${IFS}owned)"
        self.clips(name)
        self.reject(name)
        self.hold(name)
        text, error = self.refused()
        self.assertEqual(error["blocked"][0]["path"], "x/" + name)
        self.assertIn(repr("x/" + name), text)
        self.assertTrue(all(line.isprintable() for line in text.splitlines()))
        (self.root / "x" / name).with_suffix(".keep").unlink()
        self.scan()
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.quarantine(code=1)
        text, error = self.refused()
        self.assertTrue(all(line.isprintable() for line in text.splitlines()))
        self.follow(error["blocked"][0]["command"])
        self.assertEqual(self.pending(), [])

    def test_control_characters_in_a_volume_name_are_not_printed(self):
        self.volume = "a\x1b[2J"
        self.clips("a.mp4")
        self.reject("a.mp4")
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.quarantine(code=1)
        text, error = self.refused()
        self.assertNotIn("\x1b", text)
        self.assertIn("restore --volume NAME ", error["blocked"][0]["command"])
        self.assertIn("NAME stands for the volume name.", text)

    def test_redacted_errors_keep_only_a_count(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.hold("a.mp4")
        args = ["plan", "--volume", "Test", "--redact"]
        out = self.terminal(*args, "--out", self.home / "no", code=2)
        self.assertEqual(json.loads(out)["errors_count"], 1)
        blocked = plans.Blocked("x/a.mp4", cause="protected", blocked=[{"path": "x/a.mp4"}])
        with patch.object(plans, "execute", side_effect=blocked):
            out = self.terminal(*args, "--out", self.home / "no", code=2)
        self.assertEqual(json.loads(out)["errors_count"], 1)
        self.assertNotIn("a.mp4", out)

    def test_interrupted_move_before_and_after_the_rename(self):
        self.clips("a.mp4", "b.mp4")
        original = (self.root / "x/a.mp4").read_bytes()
        move = quarantine.move

        def late(*args):
            move(*args)
            raise OSError("unplug")

        for failure in (OSError("unplug"), late):
            with self.subTest(failure=failure):
                self.reject("a.mp4", "b.mp4")
                with patch.object(quarantine, "move", side_effect=failure):
                    self.quarantine(code=1)
                self.assertEqual((self.root / "x/a.mp4").exists(), failure is not late)
                self.recover(self.interrupted("move to quarantine stopped", self.RESTORE))
                self.assertEqual((self.root / "x/a.mp4").read_bytes(), original)
                # Only a clip that really moved loses its decision. The advice covers both.
                left = ["x/b.mp4"] if failure is late else ["x/a.mp4", "x/b.mp4"]
                self.assertEqual([r["path"] for r in self.plan()["recordings"]], left)

    def test_interrupted_restore(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (run_id,) = self.quarantine().values()
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.terminal("restore", "--volume", "Test", run_id, "--apply", code=1)
        self.recover(self.interrupted("restore stopped", self.RESTORE))
        self.assertTrue((self.root / "x/a.mp4").exists())

    def test_interrupted_purge_with_and_without_its_file(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        runs = self.quarantine()
        self.stop_purge(runs["x/a.mp4"], removed=False)
        self.recover(self.interrupted("purge stopped, file still there", self.RESTORE))
        self.assertTrue((self.root / "x/a.mp4").exists())
        self.stop_purge(runs["x/b.mp4"], removed=True)
        self.recover(
            self.interrupted(
                "purge stopped, file missing",
                "purge --volume Test {run} --close-missing --preview",
            )
        )
        self.assertFalse((self.root / "x/b.mp4").exists())
        self.assertTrue((self.root / "b.mp4").exists())
        self.reject("a.mp4")
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    def test_unusable_quarantine_folder_points_to_the_history(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (run_id,) = self.quarantine().values()
        self.stop_purge(run_id, removed=False)
        folder = self.root / quarantine.VAULT / run_id
        away = folder.rename(folder.with_name("away"))
        history = "restore --volume Test --history"
        reason = "quarantine folder or journal entry not usable"
        (row,) = self.interrupted(reason, history)
        self.assertIn(run_id, self.follow(row["command"], preview=False))
        away.rename(folder)
        (staged,) = folder.glob(".purge-*")
        shutil.copyfile(staged, folder / "original.mp4")
        self.interrupted("purge stopped, two files claim this entry", history)
        (folder / "original.mp4").unlink()
        self.recover(self.interrupted("purge stopped, file still there", self.RESTORE))

    def test_damaged_journal_entry_is_refused_like_an_unusable_one(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (run_id,) = self.quarantine().values()
        self.stop_purge(run_id, removed=False)
        journal = self.home / "cleanup.sqlite"
        with closing(sqlite3.connect(journal)) as db:
            (saved,) = db.execute("SELECT data FROM operations").fetchone()
        entry = json.loads(saved)
        damaged = [{k: v for k, v in entry.items() if k != "purge"}, {**entry, "purge": None}]
        damaged += [{**entry, "purge": {**entry["purge"], "staged": v}} for v in (7, "x")]
        damaged += [{**entry, "archive": None}]
        for record in damaged:
            with self.subTest(purge=record.get("purge")), closing(sqlite3.connect(journal)) as db:
                with db:
                    db.execute("UPDATE operations SET data=?", (json.dumps(record),))
                (row,) = self.interrupted(
                    "quarantine folder or journal entry not usable",
                    "restore --volume Test --history",
                )
                self.assertIn(run_id, self.follow(row["command"], preview=False))

    def test_many_interrupted_operations(self):
        names = [f"{n}.mp4" for n in range(plans.LISTED + 1)]
        self.clips(*names)
        self.reject(*names)
        for run_id in self.quarantine().values():
            self.stop_purge(run_id, removed=False)
        text, error = self.refused()
        self.assertIn(f"This volume has {len(names)}.", text)
        self.assertIn("1 more. --json lists all of them.", text)
        self.assertEqual(text.count("pyvidsort restore"), plans.LISTED)
        self.assertEqual(len(error["blocked"]), len(names))
        self.recover(error["blocked"])

    def test_browser_batch_shows_the_same_refusal(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.quarantine(code=1)
        _, error = self.refused()
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
        # The list still opens. Only the check of a selection refuses.
        (row,) = self.post("/api/batch", {"action": "list"})[1]["rows"]
        self.assertEqual((row["path"], row["blocked"]), ("x/b.mp4", ""))
        reply = self.post("/api/batch", {"action": "preview", "ids": [row["id"]]})
        # A page names no work folder, and says that once at its top. Only the lines of pyvidsort
        # have a mark that no file name can hold.
        shown = error["error"].replace(f" --work-dir {self.home.resolve()}", "")
        self.assertNotEqual(shown, error["error"])
        self.assertEqual(reply, (409, {"error": shown.replace("\n", "\0")}))
        command = error["blocked"][0]["command"].partition(" --work-dir ")[0]
        self.assertIn(command, reply[1]["error"])

    def test_interrupted_pair_names_both_files(self):
        self.clips("a.mp4", scan=False)
        for folder in (self.root, self.root / "x"):
            (folder / "a.LRF").write_bytes(b"preview")
        self.scan()
        self.reject("a.mp4")
        self.plan("--with-lrf")
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.terminal("quarantine", "--plan", self.file, "--apply", code=1)
        rows = self.interrupted("move to quarantine stopped", self.RESTORE, total=2)
        self.assertEqual({r["path"] for r in rows}, {"x/a.mp4", "x/a.LRF"})
        self.recover(rows)


class SegmentMarks(Commands, ReviewFixture):
    def setUp(self):
        super().setUp()
        self.original = self.target.read_bytes()
        # Save the marks after a real scan, so that a later scan finds the same evidence.
        self.scan()
        self.session = Session(self.db, self.home, self.result)
        self.session.mark(dict(self.body, choice="delete"))

    def test_protected_clip_with_marks_points_to_the_workspace(self):
        self.target.with_suffix(".keep").touch()
        self.scan()
        text, error = self.refused()
        (row,) = error["blocked"]
        self.assertEqual((row["path"], row["decision"]), ("edit.mp4", "segments"))
        self.assertEqual(row["command"], self.command("web --volume Test --workspace"))
        self.assertIn(row["command"], text)
        self.assertIn("Clear segment marks under Preview cleanup.", text)
        # The suggested session still shows the marks and can clear them.
        self.browse(*shlex.split(row["command"])[1:])
        page = json.loads(self.request("/api/cleanup", self.auth)[2])
        self.assertEqual(page["files"], [])
        (blocked,) = page["blocked"]
        self.assertEqual(blocked["path"], "edit.mp4")
        self.assertIn("'edit.mp4' is protected (companion, hold marker)", blocked["reason"])
        (item,) = json.loads(self.request("/api/queue", self.auth)[2])["items"]
        clear = {"key": item["key"], "revision": 1, "choice": None, "trim": None}
        self.assertEqual(self.post("/api/mark", clear)[0], 200)
        self.assertIn("No pending reviewed", self.plan(code=2)["errors"][0]["error"])

    def test_target_check_separates_a_change_from_a_protection(self):
        (token,) = [t for t, s in self.session.sources.items() if s["path"] == "edit.mp4"]
        self.session.check_target(token)
        with self.db:
            self.db.execute("UPDATE clips SET protections='[\"hard link\"]' WHERE path='edit.mp4'")
        with self.assertRaisesRegex(Stale, r"'edit.mp4' is protected \(hard link\)"):
            self.session.check_target(token)
        for change in ("stamp='[]'", "generation=9", "path='other.mp4'"):
            with self.subTest(change=change), self.db:
                self.db.execute("SAVEPOINT here")
                self.db.execute(f"UPDATE clips SET {change} WHERE path='edit.mp4'")
                self.db.commit()
                with self.assertRaisesRegex(Stale, "'edit.mp4' changed since its review. Rescan"):
                    self.session.check_target(token)
                self.db.execute("DELETE FROM clips WHERE path='other.mp4'")
                self.inventory()

    def stop_edit_purge(self, *, removed):
        """Restore the original of a trim, then interrupt the purge of its archived edit."""

        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        with patch.object(quarantine, "render", render):
            run_id = self.quarantine()["edit.mp4"]
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        self.stop_purge(run_id, removed=removed)
        # The original is back, so restore has nothing left to recover.
        self.terminal("restore", "--volume", "Test", run_id, "--preview", code=2)

    def test_interrupted_purge_of_an_archived_edit(self):
        self.stop_edit_purge(removed=False)
        self.recover(
            self.interrupted(
                "purge of its edited copy stopped. --apply permanently deletes that copy",
                "purge --volume Test {run} --preview",
            )
        )
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_interrupted_purge_that_removed_an_archived_edit(self):
        self.stop_edit_purge(removed=True)
        self.recover(
            self.interrupted(
                "purge of its edited copy stopped, file missing",
                "purge --volume Test {run} --close-missing --preview",
            )
        )
        self.assertEqual(self.target.read_bytes(), self.original)
