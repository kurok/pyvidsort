"""The cleanup page and the workspace count the same clips as the command line."""

import json
import os
import shutil
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from pyvidsort import catalog, cleanup, library, quarantine, web_plans
from pyvidsort.cli import parser, run
from pyvidsort.commands import shell
from pyvidsort.review import Session, Stale
from tests import test_plan_refusals as refusals
from tests.test_damaged_state import DAMAGED
from tests.test_inventory import snapshot

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

browser_only = unittest.skipUnless(
    sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
)
EMPTY = "Nothing waits for cleanup."
BATCH = "Review batch and whole-clip rejects"


class Pages(refusals.Commands):
    """Read what the pages get, and what they show."""

    def cleanup(self, *words):
        """Return the data of the cleanup page and of the workspace for the current catalog."""
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup", *words)
        code, _, data = self.request("/api/cleanup", self.auth)
        self.assertEqual(code, 200, data)
        self.totals = self.session.request(self.server)
        return json.loads(data)

    def batch(self):
        return self.post("/api/batch", {"action": "list"})

    def run_as_printed(self, reason):
        """Run the command at the end of a text, as a person who copies the rest of the line."""
        command = reason.partition(" run: ")[2]
        self.follow(command, preview=False)
        return command

    def damage(self, column, value, path):
        """Write a value into the catalog entry of one clip. Return the old value."""
        with closing(catalog.connect(self.home)) as db, db:
            query = f"SELECT {column} FROM clips WHERE path=?"
            (old,) = db.execute(query, (path,)).fetchone()
            db.execute(f"UPDATE clips SET {column}=? WHERE path=?", (value, path))
        return old

    def each_damage(self, path):
        """Damage one column after the other in every way, and repair it again."""
        for column, values in DAMAGED.items():
            for value in values:
                with self.subTest(column=column, value=repr(value)[:60]):
                    old = self.damage(column, value, path)
                    yield column
                    self.damage(column, old, path)

    def tiles(self, page):
        """Return the number and the line under it for each figure at the top."""
        cells = page.locator(".planMetrics > div")
        cells.first.wait_for()
        return {
            cell.locator("span").first.inner_text(): (
                cell.locator("strong").inner_text(),
                cell.locator("span").last.inner_text(),
            )
            for cell in cells.all()
        }

    def entry(self, run_id, change=None):
        """Return a journal entry. With a change, save it first."""
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            query = "SELECT data FROM operations WHERE id=?"
            saved = json.loads(db.execute(query, (run_id,)).fetchone()[0])
            if change:
                saved.update(change)
                query = "UPDATE operations SET data=? WHERE id=?"
                db.execute(query, (json.dumps(saved), run_id))
        return saved

    def reuse_number(self, run_id, path):
        """Act like ext4, where a copy from a backup can get the number of the purged file."""
        info = path.stat()
        known = self.entry(run_id)["original"]
        self.assertEqual(known[2:4], [info.st_size, info.st_mtime_ns])
        self.entry(run_id, {"original": [info.st_dev, info.st_ino, *known[2:]]})

    def open(self, *words, path="/cleanup"):
        """Show one page of a new session without a window."""
        self.browse("web", "--volume", "Test", "--workspace", *words)
        return self.show(path)

    def show(self, path):
        if not hasattr(self, "browser"):
            pw = sync_playwright().start()
            self.addCleanup(pw.stop)
            self.browser = pw.chromium.launch(
                headless=True, executable_path=os.environ["CHROME_PATH"]
            )
            self.addCleanup(self.browser.close)
        page = self.browser.new_page()
        page.set_default_timeout(5000)
        self.problems = []
        page.on("pageerror", lambda error: self.problems.append(str(error)))
        page.goto(self.server.origin + path + "#" + self.server.token)
        return page

    def text(self, page):
        self.assertEqual(self.problems, [])
        return page.locator("#basketBody").inner_text()

    def overlap(self, volume, folder):
        """Return the refusal of the terminal. Each command in it has a line of its own."""
        text, error = self.refused_plan()
        self.assertEqual((error["volume"], error["folder"]), (volume, str(folder)))
        lines = [line.strip() for line in text.removeprefix("Error: ").splitlines()]
        self.assertEqual(sum(line.startswith("pyvidsort ") for line in lines), 2)
        return "\n".join(lines) + "\n"

    def check_commands(self, page, note, text):
        """The page says what the terminal says. Only its commands show the work folder."""
        option = " " + shell(["--work-dir", str(self.home.resolve())])
        self.assertGreater(text.count(option), 0, text)
        self.assertEqual(note.inner_text(), text)
        shown = page.locator("body").inner_text().replace(option, "")
        for folder in (str(self.home.resolve()), str(self.home)):
            self.assertNotIn(folder, shown)

    def refused_plan(self):
        words = "plan", "--volume", "Test", "--out", self.home / "no.json"
        text = self.terminal(*words, code=2)
        return text, self.report(*words, code=2)["errors"][0]


class RejectedClips(Pages, unittest.TestCase):
    setUp, clips, reject, hold = (
        getattr(refusals.RejectedClips, name) for name in ("setUp", "clips", "reject", "hold")
    )

    def check(self, *, rejected, stored, blocked=()):
        """Compare the page, the workspace, the batch list and the terminal."""
        report = self.cleanup()
        sizes = {p: (self.root / p).stat().st_size for p in rejected if (self.root / p).exists()}
        waiting = report["rejected"]
        self.assertEqual((waiting["files"], self.totals["rejected"]), (len(rejected),) * 2)
        if len(sizes) == len(rejected):
            self.assertEqual(waiting["bytes"], sum(sizes.values()))
        self.assertEqual(waiting["blocked_files"], len(blocked))
        self.assertEqual([r["path"] for r in waiting["blocked"]], list(blocked))
        self.assertEqual((report["cuts"], self.totals["cuts"], report["trouble"]), (0, 0, []))
        self.assertEqual(
            (report["quarantine"]["files"], self.totals["quarantined"]), (len(stored),) * 2
        )
        entries = self.report("restore", "--volume", "Test")["entries"]
        self.assertEqual({r["path"] for r in entries}, set(stored))
        rows = self.batch()[1]["rows"]
        self.assertEqual({r["path"] for r in rows}, set(rejected))
        ready = {r["path"] for r in rows if not r["blocked"]}
        self.assertEqual(ready, set(rejected) - set(blocked))
        # The terminal plans exactly the clips that the page calls ready.
        plan = self.plan(code=0 if ready and not blocked else 2)
        if ready and not blocked:
            self.assertEqual({r["path"] for r in plan["recordings"]}, ready)
            self.assertEqual(plan["projected_bytes"], waiting["bytes"])
        return report

    def test_every_state_agrees_with_the_terminal(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        self.check(rejected=[], stored=[])
        self.reject("a.mp4", "b.mp4")
        both = ["x/a.mp4", "x/b.mp4"]
        size = sum((self.root / p).stat().st_size for p in both)
        # A saved plan changes nothing.
        for _ in range(2):
            self.check(rejected=both, stored=[])
        runs = self.quarantine()
        report = self.check(rejected=[], stored=both)
        self.assertEqual(report["quarantine"]["bytes"], size)
        self.assertEqual(report["quarantine"]["interrupted"], 0)
        # The catalog still has both clips until the next scan.
        self.scan()
        self.check(rejected=[], stored=both)
        self.terminal("restore", "--volume", "Test", runs["x/b.mp4"], "--apply")
        self.check(rejected=[], stored=["x/a.mp4"])
        self.scan()
        self.check(rejected=[], stored=["x/a.mp4"])
        self.terminal("purge", "--volume", "Test", runs["x/a.mp4"], "--apply")
        self.check(rejected=[], stored=[])

    def test_restored_clip_waits_again_without_a_scan(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        runs = self.quarantine()
        self.terminal("restore", "--volume", "Test", runs["x/a.mp4"], "--apply")
        report = self.check(rejected=["x/a.mp4"], stored=[], blocked=["x/a.mp4"])
        self.assertIn("Scan again", report["rejected"]["blocked"][0]["blocked"])

    def test_purged_clip_does_not_wait_before_the_next_scan(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        run_id = self.quarantine()["x/a.mp4"]
        self.terminal("purge", "--volume", "Test", run_id, "--apply")
        self.check(rejected=[], stored=[])
        # A new file at the same place is another clip. It is not hidden by the old entry.
        (self.root / "x/a.mp4").write_bytes((self.root / "a.mp4").read_bytes())
        self.scan()
        self.reject("a.mp4")
        self.check(rejected=["x/a.mp4"], stored=[])

    def test_purged_clip_from_a_backup_waits_again(self):
        self.clips("a.mp4")
        clip, backup = self.root / "x/a.mp4", self.home.parent / "backup.mp4"
        shutil.copy2(clip, backup)
        self.reject("a.mp4")
        run_id = self.quarantine()["x/a.mp4"]
        self.terminal("purge", "--volume", "Test", run_id, "--apply")
        shutil.copy2(backup, clip)
        self.reuse_number(run_id, clip)
        self.scan()
        self.check(rejected=[], stored=[])
        self.reject("a.mp4")
        self.check(rejected=["x/a.mp4"], stored=[])
        # The workspace also counts it while the drive is away.
        self.root.rename(self.home.parent / "away")
        self.assertEqual(self.session.request(self.server)["rejected"], 1)

    def test_restored_recording_waits_while_its_preview_is_stored(self):
        runs = self.pair()
        self.terminal("restore", "--volume", "Test", runs["x/a.mp4"], "--apply")
        report = self.cleanup()
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (1, 1))
        self.assertEqual(report["quarantine"]["files"], 1)

    def test_last_copy_is_counted_and_needs_another_copy_before_a_purge(self):
        run_id = self.last_copy()
        stored = self.cleanup()["quarantine"]
        self.assertEqual((stored["files"], stored["last_copies"]), (1, ["x/a.mp4"]))
        text = self.terminal("purge", "--volume", "Test", run_id, "--apply", code=1)
        self.assertIn("A last-copy isolation cannot be purged.", text)
        # These are the steps that the page names.
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        shutil.copyfile(self.root / "x/a.mp4", self.root / "a.mp4")
        self.scan()
        self.reject("a.mp4")
        run_id = self.quarantine()["x/a.mp4"]
        self.assertEqual(self.cleanup()["quarantine"]["last_copies"], [])
        self.terminal("purge", "--volume", "Test", run_id, "--apply")

    def last_copy(self, *names):
        names = names or ("a.mp4",)
        self.clips(*names, scan=False)
        for name in names:
            (self.root / name).unlink()
        self.scan()
        for item in self.report("find")["items"]:
            self.terminal("decide", item["id"], "--reject", "--acknowledge-unique")
        return self.quarantine()["x/" + names[0]]

    def decided(self):
        """Reject two clips, keep one, set one aside and leave the four copies undecided."""
        self.clips("a.mp4", "b.mp4", "c.mp4", "d.mp4")
        ids = {i["path"]: i["id"] for i in self.report("find")["items"]}
        self.reject("a.mp4", "b.mp4")
        self.terminal("decide", ids["c.mp4"], "--keep")
        self.terminal("decide", ids["d.mp4"], "--later")
        names = "keep", "reject", "later", "undecided", "held", "rejected", "cuts"
        return lambda: dict(zip(names, [self.totals[name] for name in names]))

    def test_damaged_entry_of_a_rejected_clip(self):
        totals = self.decided()
        self.cleanup()
        good = {"keep": 1, "reject": 2, "later": 1, "undecided": 4, "held": 2, "rejected": 2}
        good["cuts"] = 0
        self.assertEqual((totals(), self.totals["damaged"]), (good, ""))
        for column in self.each_damage("x/b.mp4"):
            report = self.cleanup()
            (note,) = report["trouble"]
            self.assertEqual(self.totals["damaged"], note)
            self.assertIn("1 clip has a damaged catalog entry: 'x/b.mp4'.", note)
            self.assertIn("First scan the whole folder again", note)
            expected = {**good, "held": 3}
            if column == "stamp":
                # The ID leads to no decision. The two other numbers do not depend on this clip.
                expected.update(reject=None, undecided=None, rejected=None)
                self.assertIsNone(report["rejected"])
            else:
                blocked = [{"path": "x/b.mp4", "blocked": "Damaged catalog entry. Scan again."}]
                self.assertEqual(report["rejected"]["files"], 2)
                self.assertEqual(report["rejected"]["blocked"], blocked)
            self.assertEqual((totals(), report["cuts"]), (expected, 0))
            # The page allows a batch of the other clip only if the terminal plans it.
            stops = column in ("stamp", "lrf")
            self.assertEqual("no clip can move to quarantine now" in note, stops)
            code, listed = self.batch()
            if stops:
                self.assertEqual((code, listed["error"]), (409, note))
            else:
                self.assertEqual(code, 200)
                self.assertEqual(
                    [(r["path"], r["blocked"]) for r in listed["rows"]],
                    [("x/a.mp4", ""), ("x/b.mp4", "Damaged catalog entry. Scan again.")],
                )
            if column != "lrf":
                self.plan("--clip", "x/a.mp4", code=2 if stops else 0)
            self.assertIn("amaged catalog entry", self.plan(code=2)["errors"][0]["error"])
        self.cleanup()
        self.assertEqual(totals(), good)

    def test_scan_after_the_damage_brings_the_numbers_back(self):
        totals = self.decided()
        self.cleanup()
        good = totals()
        for _ in self.each_damage("x/b.mp4"):
            self.scan()
            report = self.cleanup()
            self.assertEqual((report["rejected"]["files"], report["trouble"]), (2, []))
            self.assertEqual((totals(), self.totals["damaged"]), (good, ""))

    def test_damaged_state_hides_only_the_choices_of_its_path(self):
        totals = self.decided()
        for path, hidden in (
            # No decision was ever saved for this path, so all numbers are certain.
            ("a.mp4", []),
            ("c.mp4", ["keep", "undecided"]),
            ("d.mp4", ["later", "undecided"]),
        ):
            with self.subTest(path=path):
                old = self.damage("stamp", "null", path)
                report = self.cleanup()
                unknown = [name for name, number in totals().items() if number is None]
                self.assertEqual(unknown, hidden)
                self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (2, 2))
                self.assertIn(repr(path), report["trouble"][0])
                self.assertEqual(self.batch()[0], 409)
                self.plan(code=2)
                self.damage("stamp", old, path)

    def test_long_list_of_damaged_entries_keeps_its_total(self):
        self.clips(*[f"{n}.mp4" for n in range(7)])
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE clips SET companions='' WHERE path LIKE 'x/%'")
        (note,) = self.cleanup()["trouble"]
        self.assertIn("7 clips have a damaged catalog entry: 'x/0.mp4', ", note)
        self.assertIn("'x/4.mp4' and 2 more. ", note)
        self.assertIn("these clips cannot move to quarantine now", note)
        self.assertEqual(self.totals["held"], 7)

    def end_hold(self, uid):
        command = "tag", "release", uid, "--earlier"
        revision = self.report(*command)["items"][0]["revision"]
        return self.report(*command, "--revision", revision, "--apply")["batch"]

    def held_before(self, name, *choices):
        """Hold one version after the other, and reject the clip that takes their place."""
        self.clips(name)
        clip, versions = self.root / "x" / name, []
        for choice in choices:
            ids = {i["path"]: i["id"] for i in self.report("find")["items"]}
            versions.append(ids["x/" + name])
            self.terminal("decide", versions[-1], choice)
            clip.write_bytes(b"another take" * len(versions))
            shutil.copyfile(clip, self.root / name)
            self.scan()
        batches = [self.end_hold(uid) for uid in versions]
        self.reject(name)
        self.check(rejected=["x/" + name], stored=[])
        # An undo sets the hold again. The plan refuses then, so the page must not say "ready".
        for batch in batches:
            self.terminal("tag", "undo", batch, "--apply")
        return versions

    def reason_of(self, path):
        report = self.check(rejected=[path], stored=[], blocked=[path])
        # The server marks its own lines with a character that no file name can hold.
        return report["rejected"]["blocked"][0]["blocked"].replace("\0", "\n")

    def test_hold_of_an_earlier_file_blocks_with_the_command_that_ends_it(self):
        (uid,) = self.held_before("a.mp4", "--later")
        reason = self.reason_of("x/a.mp4")
        self.assertRegex(reason, "^Held by an earlier file with this name: Later, set .+ UTC. ")
        self.assertNotIn("such holds", reason)
        self.assertEqual(self.run_as_printed(reason), self.command(f"tag release {uid} --earlier"))
        # The command only shows the hold.
        self.assertEqual(self.reason_of("x/a.mp4"), reason)
        self.end_hold(uid)
        self.check(rejected=["x/a.mp4"], stored=[])

    def test_all_holds_of_earlier_files_are_counted(self):
        for uid, kind, more in zip(
            reversed(self.held_before("a.mp4", "--later", "--keep")),
            ("Keep", "Later"),
            (" This is 1 of 2 such holds. ", None),
        ):
            reason = self.reason_of("x/a.mp4")
            self.assertIn(f": {kind}, set ", reason)
            self.assertEqual(more in reason if more else "such holds" not in reason, True, reason)
            self.assertIn(uid, self.run_as_printed(reason))
            self.end_hold(uid)
        self.check(rejected=["x/a.mp4"], stored=[])

    def test_hold_under_another_case_of_the_name_counts_as_in_the_plan(self):
        """A drive that ignores case finds the clip under the held name too."""
        (uid,) = self.held_before("a.mp4", "--later")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("UPDATE library SET path='X/A.mp4' WHERE id=?", (uid,))
        if (self.root / "X" / "A.mp4").exists():
            self.assertIn(uid, self.run_as_printed(self.reason_of("x/a.mp4")))
            self.end_hold(uid)
        self.check(rejected=["x/a.mp4"], stored=[])

    def test_hold_under_another_form_of_the_name_counts(self):
        """A drive that was formatted again can return the accents in another form."""
        (uid,) = self.held_before("caf\u00e9.mp4", "--later")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            saved = "x/cafe\u0301.mp4"
            changed = db.execute("UPDATE library SET path=? WHERE id=?", (saved, uid)).rowcount
        self.assertEqual(changed, 1)
        self.assertIn(uid, self.reason_of("x/caf\u00e9.mp4"))
        # The list has a clip at this path, so the hold is not on a clip that is left out.
        self.assertIn("Earlier file at", self.plan(code=2)["errors"][0]["error"])

    def test_hold_from_before_a_new_name_of_the_folder(self):
        """The hold still names exactly this recording, so the plan refuses the clip."""
        self.clips("a.mp4", "b.mp4")
        (uid,) = [i["id"] for i in self.report("find")["items"] if i["path"] == "x/a.mp4"]
        self.terminal("decide", uid, "--later")
        (self.root / "x").rename(self.root / "y")

        def reject_again():
            self.scan()
            for item in self.report("find")["items"]:
                if item["path"].startswith("y/"):
                    self.terminal("decide", item["id"], "--reject")

        reject_again()
        both = ["y/a.mp4", "y/b.mp4"]
        report = self.check(rejected=both, stored=[], blocked=both[:1])
        reason = report["rejected"]["blocked"][0]["blocked"]
        start = "^Held for the same file under its other path 'x/a.mp4': Later, set .+ UTC. "
        self.assertRegex(reason, start)
        self.assertEqual(self.run_as_printed(reason), self.command(f"tag release {uid} --earlier"))
        batch = self.end_hold(uid)
        self.check(rejected=both, stored=[])
        runs = self.quarantine()
        # The hold comes back while the clip is in quarantine. Only its purge stops.
        self.terminal("tag", "undo", batch, "--apply")
        self.check(rejected=[], stored=both)
        text = self.terminal("tag", "release", uid, "--earlier")
        self.assertIn(f"from 'y/a.mp4': {runs['y/a.mp4']}. This hold also blocks its purge.", text)
        # After a restore, the clip has another state. Its journal entry still knows the first one.
        self.terminal("restore", "--volume", "Test", *runs.values(), "--apply")
        reject_again()
        self.check(rejected=both, stored=[], blocked=both[:1])
        self.end_hold(uid)
        self.check(rejected=both, stored=[])

    def test_damaged_hold_of_the_same_name_in_another_folder(self):
        """It can be on this file, so the page says the same as the plan."""
        (uid,) = self.held_before("a.mp4", "--later")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("UPDATE library SET path='old/a.mp4' WHERE id=?", (uid,))
            db.execute("UPDATE versions SET stamp='[1]' WHERE id=?", (uid,))
        reason = self.reason_of("x/a.mp4")
        self.assertIn("The saved state of the hold on 'old/a.mp4' is damaged", reason)
        self.assertIn(reason.splitlines()[0], self.plan(code=2)["errors"][0]["error"])
        self.assertIn(f"pyvidsort tag release {uid} --earlier\n", reason)
        self.end_hold(uid)
        self.check(rejected=["x/a.mp4"], stored=[])

    def test_damaged_finished_entry_is_not_in_quarantine(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        runs = self.quarantine()
        self.terminal("purge", "--volume", "Test", runs["x/a.mp4"], "--apply")
        self.entry(runs["x/a.mp4"], {"original": None})
        report = self.cleanup()
        stored = report["quarantine"]
        self.assertEqual((stored["files"], stored["damaged"]), (1, 0))
        self.assertEqual(self.totals["quarantined"], 1)
        # The entry does not name its clip any more, so the clip waits until the next scan.
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (1, 1))
        self.scan()
        self.assertEqual(self.cleanup()["rejected"]["files"], 0)

    def test_blocked_row_cannot_be_selected(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        self.hold("b.mp4")
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
        for path, status in (("x/b.mp4", 409), ("x/a.mp4", 200)):
            (row,) = [r for r in self.batch()[1]["rows"] if r["path"] == path]
            code, reply = self.post("/api/batch", {"action": "preview", "ids": [row["id"]]})
            self.assertEqual(code, status, reply)
            if status == 409:
                self.assertIn("Select 1–32 distinct pending recordings", reply["error"])

    def test_new_file_at_the_place_of_a_stored_clip_is_counted_and_blocked(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.quarantine()
        (self.root / "x/a.mp4").write_bytes((self.root / "a.mp4").read_bytes())
        self.scan()
        self.reject("a.mp4")
        report = self.cleanup()
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (1, 1))
        self.assertEqual(report["rejected"]["blocked_files"], 1)
        self.assertIn("in quarantine needs", report["rejected"]["blocked"][0]["blocked"])

    def test_plan_names_a_rejected_replacement_and_can_plan_other_clips(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        run_id = self.quarantine()["x/a.mp4"]
        self.reject("b.mp4")
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/b.mp4"])
        replacement = self.root / "x/a.mp4"
        data = (self.root / "a.mp4").read_bytes()
        replacement.write_bytes(data)
        self.scan()
        self.reject("a.mp4")

        for args in ((), ("--clip", "x/a.mp4")):
            text, error = self.refused(*args)
            self.assertEqual(error["cause"], "reserved_path")
            self.assertEqual([r["path"] for r in error["blocked"]], ["x/a.mp4"])
            self.assertIn(run_id, text)
        self.assertEqual(
            [r["path"] for r in self.plan("--clip", "x/b.mp4")["recordings"]], ["x/b.mp4"]
        )
        self.assertEqual(replacement.read_bytes(), data)

    def test_reserved_source_at_different_case(self):
        self.clips("take.mp4")
        self.reject("take.mp4")
        run_id = self.quarantine()["x/take.mp4"]
        (self.root / "x/TAKE.MP4").write_bytes((self.root / "take.mp4").read_bytes())
        self.scan()
        self.reject("TAKE.MP4")

        for ignores_case in (True, False):
            with (
                self.subTest(ignores_case=ignores_case),
                patch.object(catalog, "ignores_case", return_value=ignores_case),
                closing(catalog.connect(self.home)) as index,
            ):
                session = Session.recovery(index, self.home, "Test")
                service = cleanup.Cleanup(session, enabled=True)
                report = web_plans.overview(service)["rejected"]
                self.assertEqual(report["files"], 1)
                self.assertEqual(report["blocked_files"], int(ignores_case))
                if ignores_case:
                    self.assertIn("in quarantine needs", report["blocked"][0]["blocked"])
                    text, error = self.refused("--clip", "x/TAKE.MP4")
                    self.assertEqual(error["cause"], "reserved_path")
                    self.assertIn(run_id, text)
                else:
                    self.assertEqual(
                        self.plan("--clip", "x/TAKE.MP4")["recordings"][0]["path"], "x/TAKE.MP4"
                    )

    def test_survivor_for_a_quarantined_clip_cannot_be_selected(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.quarantine()
        self.scan()
        (keeper,) = self.report("find")["items"]
        self.terminal("decide", keeper["id"], "--reject", "--acknowledge-unique")
        self.assertEqual(self.refused()[1]["cause"], "survivor")

        with closing(catalog.connect(self.home)) as index:
            service = cleanup.Cleanup(Session.recovery(index, self.home, "Test"), enabled=True)
            report = web_plans.overview(service)
            (blocked,) = report["rejected"]["blocked"]
            self.assertEqual(blocked["path"], "a.mp4")
            self.assertIn("a survivor for an earlier quarantine", blocked["blocked"])
            basket = web_plans.Basket(service)
            (row,) = basket.listing(index)["rows"]
            self.assertEqual(row["blocked"], blocked["blocked"])
            self.assertEqual(basket.offer[1], {})

    def test_other_volume_blocks_the_recording_before_batch_selection(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.terminal("scan", self.root / "x", "--volume", "INBOX")
        _, error = self.refused_plan()
        with closing(catalog.connect(self.home)) as index:
            service = cleanup.Cleanup(Session.recovery(index, self.home, "Test"), enabled=True)
            (blocked,) = web_plans.overview(service)["rejected"]["blocked"]
            self.assertEqual(blocked["blocked"], error["error"])
            basket = web_plans.Basket(service)
            (row,) = basket.listing(index)["rows"]
            self.assertEqual(row["blocked"], blocked["blocked"])
            self.assertEqual(basket.offer[1], {})

    def test_interrupted_recovery_refuses_the_batch_list(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            self.quarantine(code=1)
        _, error = self.refused()
        with closing(catalog.connect(self.home)) as index:
            service = cleanup.Cleanup(Session.recovery(index, self.home, "Test"), enabled=True)
            basket = web_plans.Basket(service)
            with self.assertRaises(Stale) as refused:
                basket.listing(index)
            self.assertEqual(str(refused.exception), error["error"])
            self.assertIsNone(basket.offer)

    def test_clip_that_no_scan_could_read_names_the_option(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        self.hold("b.mp4")
        self.damage("protections", json.dumps(["probe failed or changed"]), "x/a.mp4")
        first, second = [r["blocked"] for r in self.cleanup()["rejected"]["blocked"]]
        self.assertIn("scan again with --profile light. To keep it, run: ", first)
        self.assertIn("scan again. To keep it, run: ", second)

    def test_blocked_clips_are_counted_with_a_reason(self):
        self.clips("a.mp4", "b.mp4", "c.mp4", "d.mp4")
        self.reject("a.mp4", "b.mp4", "c.mp4", "d.mp4")
        self.hold("b.mp4")
        (self.root / "x/c.mp4").unlink()
        (self.root / "x/d.mp4").write_bytes(b"another take")
        paths = ["x/a.mp4", "x/b.mp4", "x/c.mp4", "x/d.mp4"]
        report = self.check(rejected=paths, stored=[], blocked=paths[1:])
        reasons = [r["blocked"] for r in report["rejected"]["blocked"]]
        for reason, words in zip(reasons, ("Protected:", "Missing or no access", "Changed since")):
            self.assertIn(words, reason)
        # The page names the same cause and the same command as the terminal.
        cause, command = "companion, hold marker", reasons[0].partition(" run: ")[2]
        self.assertIn(cause, reasons[0])
        (self.root / "x/c.mp4").write_bytes(b"new")
        self.scan()
        text = self.refused()[0]
        self.assertIn(cause, text)
        self.assertIn(f"    {command}\n", text)
        self.run_as_printed(reasons[0])

    def test_long_list_of_blocked_clips_keeps_its_total(self):
        names = [f"{n}.mp4" for n in range(8)]
        self.clips(*names)
        self.reject(*names)
        self.hold(*names)
        waiting = self.cleanup()["rejected"]
        self.assertEqual((waiting["blocked_files"], len(waiting["blocked"])), (8, 5))

    def test_interrupted_and_damaged_entries_are_counted(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        self.reject("a.mp4", "b.mp4")
        runs = self.quarantine()
        self.stop_purge(runs["x/a.mp4"], removed=False)
        report = self.cleanup()
        stored = report["quarantine"]
        self.assertEqual((stored["files"], stored["interrupted"], stored["damaged"]), (2, 1, 0))
        size = (self.root / "b.mp4").stat().st_size
        entry = self.entry(runs["x/a.mp4"])
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            db.execute("UPDATE operations SET data='{' WHERE id=?", (runs["x/a.mp4"],))
        self.reject("c.mp4")
        report = self.cleanup()
        stored = report["quarantine"]
        self.assertEqual((stored["files"], stored["damaged"], stored["bytes"]), (2, 1, size))
        self.assertEqual(self.totals["quarantined"], 2)
        # Nobody knows which clip the entry is about, so its clip still counts as waiting.
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (2, 2))
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            db.execute(
                "UPDATE operations SET data=? WHERE id=?",
                (json.dumps({**entry, "original": None}), runs["x/a.mp4"]),
            )
        report = self.cleanup()
        self.assertEqual(report["quarantine"]["damaged"], 1)
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (2, 2))
        (row,) = report["rejected"]["blocked"]
        self.assertEqual(row["path"], "x/a.mp4")
        self.assertIn("damaged entry for this file name", row["blocked"])

    def test_incomplete_scan_still_counts_and_says_why_nothing_can_move(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE roots SET complete=0 WHERE name='Test'")
        report = self.cleanup()
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (1, 1))
        self.assertIn("Incomplete scan", report["trouble"][0])
        code, reply = self.batch()
        self.assertEqual((code, "Incomplete scan" in reply.get("error", "")), (409, True))

    def test_unreadable_decisions_are_unknown_and_keep_the_history(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        self.quarantine()
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
        for error in (sqlite3.DatabaseError("damaged"), OSError(5, "I/O", str(self.home))):
            with (
                self.subTest(error=error),
                patch("pyvidsort.web_plans.library.records", side_effect=error),
            ):
                code, _, data = self.request("/api/cleanup", self.auth)
            report = json.loads(data)
            self.assertEqual((code, report["rejected"]), (200, None))
            self.assertEqual(len(report["history"]), 1)
            self.assertEqual(report["quarantine"]["files"], 1)
            self.assertIn("cannot be read", report["trouble"][0])
            self.assertNotIn(str(self.home), json.dumps(report["trouble"]))

    def test_lost_drive_is_not_reported_as_missing_clips(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")

        def unplug(*args):
            self.root.rename(self.home.parent / "away")
            return False

        with patch("pyvidsort.web_plans.is_unchanged", unplug):
            code, _, data = self.request("/api/cleanup", self.auth)
        report = json.loads(data)
        self.assertEqual((code, report["rejected"]), (200, None))
        self.assertIn("Drive offline", report["trouble"][0])

    def pair(self):
        self.clips("a.mp4", scan=False)
        for folder in (self.root, self.root / "x"):
            (folder / "a.LRF").write_bytes(b"preview")
        self.scan()
        self.reject("a.mp4")
        self.plan("--clip", "x/a.mp4", "--with-lrf")
        self.terminal("quarantine", "--plan", self.file, "--apply")
        return {r["path"]: r["id"] for r in self.report("restore", "--volume", "Test")["entries"]}

    def test_pair_counts_both_files(self):
        self.pair()
        report = self.cleanup()
        stored = report["quarantine"]
        self.assertEqual((stored["files"], stored["previews"]), (2, 1))
        self.assertEqual(stored["bytes"], len(b"recording 0") + len(b"preview"))
        self.assertEqual(report["rejected"]["files"], 0)

    @browser_only
    def test_page_before_and_after_a_quarantine(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        page = self.open("--allow-cleanup")
        self.assertEqual(
            {name: value for name, (value, _) in self.tiles(page).items()},
            {
                "Rejected clips": "0 clips",
                "Cuts inside clips": "0 clips",
                "In quarantine": "0 clips",
            },
        )
        self.assertIn(EMPTY, self.text(page))

        self.reject("a.mp4", "b.mp4")
        page = self.open("--allow-cleanup")
        tiles = self.tiles(page)
        self.assertEqual(tiles["Rejected clips"], ("2 clips", "22 B · not in quarantine yet"))
        self.assertEqual(tiles["In quarantine"][0], "0 clips")
        text = self.text(page)
        self.assertNotIn(EMPTY, text)
        self.assertIn("2 rejected clips wait for your check. Use the button below", text)
        self.assertNotRegex(text, "(?i)saving|freed|will free|0 pending")
        page.get_by_role("button", name=BATCH).click()
        page.locator(".batchEntry").first.wait_for()
        choices = page.locator(".batchEntry").filter(has_text="x/")
        self.assertEqual(choices.locator("input").count(), 2)

        self.quarantine()
        before = snapshot(self.root)
        page = self.open("--allow-cleanup")
        tiles = self.tiles(page)
        self.assertEqual(tiles["Rejected clips"], ("0 clips", "None waiting"))
        self.assertEqual(tiles["In quarantine"], ("2 clips", "22 B · this space is not free yet"))
        text = self.text(page)
        self.assertIn("Files in quarantine still use the drive.", text)
        self.assertIn("choose Undo cleanup", text)
        self.assertIn("--allow-purge", text)
        self.assertNotRegex(text, "(?i)saving|freed|0 pending")
        self.assertEqual(snapshot(self.root), before)

    @browser_only
    def test_other_volume_that_blocks_a_batch(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.terminal("scan", self.root / "x", "--volume", "INBOX")
        page = self.open("--allow-cleanup")
        page.get_by_role("button", name=BATCH).click()
        row = page.locator(".batchEntry").filter(has_text="ambiguous")
        row.wait_for()
        self.assertTrue(row.locator("input").is_disabled())
        self.assertIn(self.overlap("INBOX", self.root / "x").rstrip("\n"), row.inner_text())

    @browser_only
    def test_other_volume_that_blocks_a_purge(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        run_id = self.quarantine()["x/a.mp4"]
        self.terminal("scan", self.root / "x", "--volume", "INBOX")
        (blocked,) = self.report("purge", "--volume", "Test", run_id, code=1)["blocked"]
        words = ["web", "--volume", "Test", "--allow-purge", "--work-dir", str(self.home)]
        self.session = run(parser().parse_args(words))
        self.launch(allow_purge=True)
        page = self.show("/")
        page.locator(".purgeRow input").check()
        page.locator(".verifySelection").click()
        note = page.locator(".planCard").filter(has_text="ambiguous")
        note.wait_for()
        lines = [line.strip() for line in blocked["error"].splitlines()]
        self.assertIn(f"Volume 'INBOX' is the folder {str(self.root / 'x')!r}.", lines)
        self.check_commands(page, note, "x/a.mp4 · " + "\n".join(lines))

    @browser_only
    def test_workspace_and_a_session_that_moves_nothing(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        page = self.open(path="/")
        page.locator("#rejected").filter(has_text="1").wait_for()
        self.assertEqual(page.locator("#cuts").inner_text(), "0")
        self.assertEqual(page.locator("#quarantined").inner_text(), "0")
        page.click("#cleanup")
        self.assertEqual(self.tiles(page)["Rejected clips"][0], "1 clip")
        text = self.text(page)
        self.assertIn("1 rejected clip waits for your check.", text)
        self.assertIn("This session moves nothing.", text)
        self.assertNotIn("Undo cleanup", text)

    @browser_only
    def test_unknown_is_not_shown_as_zero(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        with patch("pyvidsort.web_plans.library.records", side_effect=sqlite3.DatabaseError("x")):
            page = self.open("--allow-cleanup")
            self.assertEqual(
                self.tiles(page)["Rejected clips"], ("Unknown", "Could not be counted")
            )
        text = self.text(page)
        self.assertIn("The catalog or the saved decisions cannot be read.", text)
        self.assertNotIn(EMPTY, text)

    @browser_only
    def test_incomplete_scan_does_not_say_that_nothing_waits(self):
        self.clips("a.mp4")
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE roots SET complete=0 WHERE name='Test'")
        text = self.text_of_plan()
        self.assertIn("Incomplete scan.", text)
        self.assertNotIn(EMPTY, text)
        self.scan()
        self.reject("a.mp4")
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE roots SET complete=0 WHERE name='Test'")
        text = self.text_of_plan()
        self.assertIn("1 clip\n", text)
        # The button would refuse, so the page says what to do before it.
        self.assertIn("First scan the whole folder again", text)
        self.assertNotIn("Use the button below", text)

    @browser_only
    def test_damaged_entry_on_the_pages(self):
        odd = "<img src=x onerror=boom()>\n\u202e" + "long" * 45 + ".mp4"
        self.clips("a.mp4", odd)
        self.reject("a.mp4", odd)
        self.damage("stamp", "null", "x/" + odd)
        page = self.open("--allow-cleanup", path="/")
        note = page.locator("#damaged")
        note.wait_for()
        for name, number in {"keep": "0", "later": "0", "held": "1", "cuts": "0"}.items():
            self.assertEqual(page.locator("#" + name).inner_text(), number, name)
        for name in ("reject", "undecided", "rejected"):
            self.assertEqual(page.locator("#" + name).inner_text(), "Unknown", name)
        shown = "1 clip has a damaged catalog entry: 'x/<img src=x onerror=boom()>\\n\\u202elong"
        self.assertIn(shown, note.inner_text())
        self.assertIn("First scan the whole folder again, with Rescan drive", note.inner_text())
        self.assertEqual(page.locator("#damaged img").count(), 0)
        for width in (1000, 375):
            page.set_viewport_size({"width": width, "height": 800})
            wide = page.locator("html").evaluate("e => e.scrollWidth - e.clientWidth")
            self.assertLessEqual(wide, 0)
        page.click("#cleanup")
        tiles = self.tiles(page)
        self.assertEqual(tiles["Rejected clips"], ("Unknown", "Could not be counted"))
        text = self.text(page)
        self.assertIn(shown, text)
        self.assertNotIn("Use the button below", text)
        self.assertNotIn(EMPTY, text)
        page.get_by_role("button", name=BATCH).click()
        page.locator("#planNotice").filter(has_text="First scan the whole folder").wait_for()
        self.scan()
        page = self.open("--allow-cleanup", path="/")
        page.locator("#rejected").filter(has_text="2").wait_for()
        self.assertFalse(page.locator("#damaged").is_visible())

    @browser_only
    def test_last_copy_on_the_page(self):
        run_id = self.last_copy()
        text = self.text_of_plan()
        reason = "1 clip was moved as a possible last copy and cannot be purged: x/a.mp4."
        self.assertIn(reason, text)
        self.assertIn("first restore the clip and put an exact copy of it on this drive", text)
        self.assertNotIn("--allow-purge", text)
        # Another clip in quarantine can be purged.
        (self.root / "b.mp4").write_bytes(b"other")
        shutil.copyfile(self.root / "b.mp4", self.root / "x/b.mp4")
        self.scan()
        self.reject("b.mp4")
        self.assertEqual(set(self.quarantine()), {"x/a.mp4", "x/b.mp4"})
        text = self.text_of_plan()
        self.assertIn("To remove the other files for good", text)
        self.assertIn(reason, text)
        self.assertNotEqual(self.entry(run_id)["state"], "purged")

    @browser_only
    def test_names_of_last_copies_are_plain_text(self):
        odd = ["4" + "long" * 55 + ".mp4", "5\n\u202e.mp4", "6<img src=x onerror=boom()>.mp4"]
        self.last_copy("0.mp4", "1.mp4", "2.mp4", "3.mp4", *odd)
        page = self.open("--allow-cleanup")
        self.tiles(page)
        text = self.text(page)
        self.assertIn("7 clips were moved as a possible last copy", text)
        # The newest is first, as under Recovery history.
        self.assertIn("x/6<img src=x onerror=boom()>.mp4, x/5\\u000a\\u202e.mp4, x/4long", text)
        self.assertIn(".mp4, x/3.mp4, x/2.mp4 and 2 more. To free that space", text)
        self.assertEqual(page.locator("#basketBody img").count(), 0)
        for width in (1000, 375):
            page.set_viewport_size({"width": width, "height": 800})
            wide = page.locator("#basketBody").evaluate("e => e.scrollWidth - e.clientWidth")
            self.assertLessEqual(wide, 0)

    @browser_only
    def test_long_list_on_the_page_says_how_many_more(self):
        names = [f"{n}.mp4" for n in range(7)]
        self.clips(*names)
        self.reject(*names)
        self.hold(*names)
        page = self.open("--allow-cleanup")
        self.tiles(page)
        self.assertIn("7 rejected clips cannot move to quarantine now:", self.text(page))
        rows = page.locator(".planList li").all_inner_texts()
        self.assertEqual((len(rows), rows[-1]), (6, "And 2 more"))

    @browser_only
    def test_interrupted_and_damaged_entries_on_the_page(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        self.reject("a.mp4", "b.mp4")
        runs = self.quarantine()
        self.reject("c.mp4")
        self.stop_purge(runs["x/a.mp4"], removed=False)
        text = self.text_of_plan()
        self.assertIn("1 earlier operation did not finish.", text)
        # The next step is the history, not a batch that would be refused.
        self.assertNotIn("for your check", text)
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            db.execute("UPDATE operations SET data='{' WHERE id=?", (runs["x/a.mp4"],))
        text = self.text_of_plan()
        self.assertIn("11 B without 1 damaged entry · this space is not free yet", text)
        self.assertIn("1 entry under Recovery history cannot be read in full.", text)
        # A damaged entry stops every batch too.
        self.assertNotIn("for your check", text)
        # It stops every purge on this volume.
        self.assertNotIn("--allow-purge", text)

    @browser_only
    def test_size_of_damaged_entries_is_unknown(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.quarantine()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db, db:
            db.execute("UPDATE operations SET data='{'")
        tile = self.tiles(self.open("--allow-cleanup"))["In quarantine"]
        self.assertEqual(tile, ("1 clip", "Size unknown · this space is not free yet"))

    def text_of_plan(self):
        page = self.open("--allow-cleanup")
        self.tiles(page)
        return self.text(page)

    @browser_only
    def test_names_are_plain_text(self):
        names = ["<img src=x onerror=boom()>.mp4", "a\n\u202e\x1b[2J.mp4", "long" * 55 + ".mp4"]
        self.clips(*names)
        self.reject(*names)
        self.hold(*names)
        page = self.open("--allow-cleanup")
        self.tiles(page)
        text = self.text(page)
        self.assertIn("x/<img src=x onerror=boom()>.mp4 · Protected: ", text)
        self.assertIn("x/a\\u000a\\u202e\\u001b[2J.mp4 · Protected: ", text)
        self.assertEqual(page.locator("#basketBody img").count(), 0)
        for width in (1000, 375):
            page.set_viewport_size({"width": width, "height": 800})
            wide = page.locator("#basketBody").evaluate("e => e.scrollWidth - e.clientWidth")
            self.assertLessEqual(wide, 0)


class SegmentMarks(Pages, refusals.ReviewFixture):
    def setUp(self):
        super().setUp()
        self.scan()
        self.row.update(reasons=["Repeated picture"], project="", tags=[])
        self.session = Session(self.db, self.home, self.result)
        self.session.mark(dict(self.body, choice="delete"))

    def trim(self):
        def render(src, dest, *args):
            dest.write(b"edited")
            dest.flush()

        with patch.object(quarantine, "render", render):
            return self.quarantine()["edit.mp4"]

    stop_edit_purge, stop_purge = (
        getattr(refusals.SegmentMarks, name) for name in ("stop_edit_purge", "stop_purge")
    )

    def mark_again(self):
        """Mark the scanned version. An inventory scan reads no duration, so take the old one."""
        with self.db:
            self.db.execute(
                """UPDATE clips SET metadata=(SELECT metadata FROM clips WHERE path='master.mp4')
                WHERE path='edit.mp4'"""
            )
        self.session = Session(self.db, self.home, self.result)
        body = dict(self.body, key=self.session.snapshot()["items"][0]["key"], choice="delete")
        self.session.mark(body)

    def test_cuts_are_counted_apart_from_rejected_clips(self):
        report = self.cleanup()
        self.assertEqual((report["cuts"], self.totals["cuts"]), (1, 1))
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (0, 0))
        run_id = self.trim()
        report = self.cleanup()
        self.assertEqual((report["cuts"], self.totals["cuts"]), (0, 0))
        self.assertEqual((report["quarantine"]["files"], report["quarantine"]["edits"]), (1, 0))
        # Undo brings the original back. The edited copy still uses space.
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        stored = self.cleanup()["quarantine"]
        self.assertEqual((stored["files"], stored["edits"]), (1, 1))
        self.assertEqual((stored["bytes"], self.totals["quarantined"]), (len(b"edited"), 1))

    def test_keep_mark_is_not_a_cut(self):
        self.session.mark(dict(self.body, choice="keep", revision=1))
        report = self.cleanup()
        self.assertEqual((report["cuts"], self.totals["cuts"]), (0, 0))

    def test_mark_of_another_mount_or_version_is_not_a_cut(self):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db:
            (saved,) = db.execute("SELECT evidence FROM mark_context").fetchone()
            other = json.loads(saved)
            other["root"]["device"] += 1
            for evidence, cuts in ((json.dumps(other), 0), (saved, 1)):
                with db:
                    db.execute("UPDATE mark_context SET evidence=?", (evidence,))
                report = self.cleanup()
                self.assertEqual((report["cuts"], self.totals["cuts"]), (cuts, cuts))
        self.target.write_bytes(b"another take")
        self.scan()
        report = self.cleanup()
        self.assertEqual((report["cuts"], self.totals["cuts"]), (0, 0))

    def test_damaged_entry_hides_whether_a_cut_waits(self):
        for column in self.each_damage("edit.mp4"):
            report = self.cleanup()
            (note,) = report["trouble"]
            self.assertIn("'edit.mp4'", note)
            cuts = None if column == "stamp" else 1
            self.assertEqual((report["cuts"], self.totals["cuts"]), (cuts, cuts))
            # The marks need a scan, not a new analysis.
            self.assertEqual(self.totals["error"], "")
            code, listed = self.batch()
            if column in ("stamp", "lrf"):
                self.assertEqual((code, listed["error"]), (409, note))
            else:
                (row,) = listed["rows"]
                self.assertEqual(row["blocked"], "Damaged catalog entry. Scan again.")
        self.assertEqual((self.cleanup()["cuts"], self.totals["cuts"]), (1, 1))

    def test_damaged_reference_asks_for_a_scan_and_not_for_a_new_review(self):
        for column in self.each_damage("master.mp4"):
            report = self.cleanup()
            (note,) = report["trouble"]
            self.assertIn("'master.mp4'", note)
            self.assertEqual((report["cuts"], self.totals["error"]), (1, ""))
            self.assertEqual(self.batch()[0], 409 if column in ("stamp", "lrf") else 200)

    def test_finished_cut_is_certain_despite_a_damaged_entry(self):
        self.trim()
        self.damage("stamp", "null", "edit.mp4")
        self.assertEqual((self.cleanup()["cuts"], self.totals["cuts"]), (0, 0))

    def test_other_cut_of_a_clip_in_quarantine_does_not_wait(self):
        self.trim()
        # Another review has marked the same version. The catalog lists it until the next scan.
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute(
                """INSERT INTO marks(segment,revision,choice,start,end)
                SELECT 'other',revision,choice,start,end FROM marks"""
            )
            db.execute("INSERT INTO mark_context SELECT 'other',volume,evidence FROM mark_context")
        self.assertEqual((self.cleanup()["cuts"], self.totals["cuts"]), (0, 0))

    def test_trimmed_clip_from_a_backup_waits_again(self):
        backup = self.home.parent / "backup.mp4"
        shutil.copy2(self.target, backup)
        run_id = self.trim()
        self.terminal("purge", "--volume", "Test", run_id, "--apply")
        self.assertEqual((self.cleanup()["cuts"], self.totals["cuts"]), (0, 0))
        shutil.copy2(backup, self.target)
        self.reuse_number(run_id, self.target)
        self.scan()
        self.mark_again()
        report = self.cleanup()
        self.assertEqual((report["cuts"], self.totals["cuts"]), (1, 1))
        self.assertEqual([r["path"] for r in self.batch()[1]["rows"]], ["edit.mp4"])

    def test_purge_of_an_edited_copy(self):
        self.stop_edit_purge(removed=False)
        stored = self.cleanup()["quarantine"]
        self.assertEqual((stored["files"], stored["edits"], stored["interrupted"]), (1, 1, 1))
        self.assertEqual((stored["bytes"], self.totals["quarantined"]), (len(b"edited"), 1))
        (entry,) = self.pending()
        self.terminal("purge", "--volume", "Test", entry["id"], "--apply")
        report = self.cleanup()
        self.assertEqual((report["quarantine"]["files"], self.totals["quarantined"]), (0, 0))
        # The restored original is still there, so its saved cut waits for a decision.
        self.assertEqual((report["cuts"], self.totals["cuts"]), (1, 1))

    def test_held_clip_with_marks_is_blocked_with_the_way_out(self):
        (uid,) = [i["id"] for i in self.report("find")["items"] if i["path"] == "edit.mp4"]
        for words, cause in (
            (["decide", uid, "--keep"], "the decision keep"),
            (["tag", "add", uid, "--favorite", "--project-hold"], "favorite, project hold"),
        ):
            self.terminal(*words)
            self.cleanup()
            (row,) = self.batch()[1]["rows"]
            self.assertEqual(
                row["blocked"],
                f"Held by {cause}. To clean it up, end the hold. To keep it, clear its marks in the "
                "segment review.",
            )
            self.refused()

    def test_hold_at_another_path_blocks_a_clip_with_marks(self):
        (old,) = [i for i in self.report("find")["items"] if i["path"] == "edit.mp4"]
        self.terminal("decide", old["id"], "--later")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            # The clip was in another folder with the same number when the person held it.
            root = dict(self.db.execute("SELECT * FROM roots").fetchone())
            (stamp,) = db.execute("SELECT stamp FROM versions WHERE id=?", (old["id"],)).fetchone()
            uid = library.clip_id(root, "old/edit.mp4", stamp)
            db.execute("UPDATE library SET id=?,path='old/edit.mp4' WHERE held=1", (uid,))
            db.execute("UPDATE versions SET id=? WHERE id=?", (uid, old["id"]))
        self.cleanup()
        (row,) = self.batch()[1]["rows"]
        self.assertIn("Held for the same file under its other path 'old/edit.mp4'", row["blocked"])
        self.assertIn("is the same file as 'old/edit.mp4'", self.refused()[0])
        self.assertIn(uid, self.run_as_printed(row["blocked"]))
        self.terminal("tag", "release", uid, "--earlier", "--apply")
        self.cleanup()
        self.assertEqual([r["blocked"] for r in self.batch()[1]["rows"]], [""])

    def test_rejection_that_conflicts_with_marks_is_blocked(self):
        for item in self.report("find")["items"]:
            words = ["--reject", "--acknowledge-unique"]
            self.terminal("decide", item["id"], *words)
        waiting = self.cleanup()["rejected"]
        # One clip has a cut inside it. The other one is the reference of that cut.
        self.assertEqual([r["path"] for r in waiting["blocked"]], ["edit.mp4", "master.mp4"])
        for row in waiting["blocked"]:
            self.assertIn("Conflicting marks or reference.", row["blocked"])
        self.assertEqual(self.batch()[1]["rows"][0]["blocked"], waiting["blocked"][0]["blocked"])
        self.assertIn("conflicts with segment choices", self.refused()[0])
        for row in waiting["blocked"]:
            self.run_as_printed(row["blocked"])
        self.assertEqual(self.cleanup()["rejected"]["files"], 0)

    def test_new_file_at_the_place_of_an_edited_copy_is_blocked(self):
        self.trim()
        (path,) = self.root.glob("edit.review-*")
        path.write_bytes(self.reference.read_bytes())
        self.scan()
        (edit,) = [i for i in self.report("find")["items"] if "review-" in i["path"]]
        self.terminal("decide", edit["id"], "--reject")
        report = self.cleanup()
        self.assertEqual((report["rejected"]["files"], self.totals["rejected"]), (1, 1))
        self.assertEqual(report["rejected"]["blocked_files"], 1)
        (row,) = report["rejected"]["blocked"]
        self.assertEqual(row["path"], edit["path"])
        self.assertIn("in quarantine needs", row["blocked"])
        # The terminal does not plan it either.
        self.refused()

    def test_unknown_cuts_are_not_zero(self):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM mark_context")
        report = self.cleanup()
        self.assertEqual((report["cuts"], self.totals["cuts"]), (None, None))
        self.assertIn("Unmapped older segment decision", report["trouble"][0])
        self.assertEqual(report["rejected"]["files"], 0)

    @browser_only
    def test_edited_copy_on_the_page(self):
        run_id = self.trim()
        self.terminal("restore", "--volume", "Test", run_id, "--apply")
        page = self.open("--allow-cleanup")
        self.assertEqual(self.tiles(page)["In quarantine"][0], "1 file")
        text = self.text(page)
        self.assertIn("1 edited copy of restored clips stayed in quarantine.", text)
        # Nothing is left to undo.
        self.assertNotIn("choose Undo cleanup", text)
        self.assertIn("--allow-purge instead.", text)

    @browser_only
    def test_cuts_outside_this_review(self):
        self.session = Session(self.db, self.home, {**self.result, "queue": []})
        self.launch(allow_cleanup=True)
        page = self.show("/")
        page.get_by_role("button", name="Cleanup", exact=True).click()
        self.assertEqual(
            self.tiles(page)["Cuts inside clips"], ("1 clip", "None can be applied now")
        )
        text = self.text(page)
        self.assertIn("Some saved cuts belong to clips outside this review.", text)
        self.assertNotIn(EMPTY, text)

    @browser_only
    def test_other_volume_that_blocks_a_cut(self):
        self.terminal("scan", self.root, "--volume", "AGAIN")
        self.session = Session(self.db, self.home, self.result)
        self.launch(allow_cleanup=True)
        page = self.show("/")
        page.get_by_role("button", name="Cleanup", exact=True).click()
        note = page.locator("#basketBody .modeNote").filter(has_text="ambiguous")
        note.wait_for()
        text = self.overlap("AGAIN", self.root)
        self.check_commands(page, note, f"{self.target.name} · {text}".rstrip("\n"))

    @browser_only
    def test_unknown_cuts_keep_the_way_to_the_cleanup_page(self):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM mark_context")
        for path in self.root.iterdir():
            path.unlink()
        self.scan()
        page = self.open(path="/")
        page.locator("#cuts").filter(has_text="Unknown").wait_for()
        self.assertEqual(page.locator("#files").inner_text(), "0 clips")
        page.locator("#cleanup:not([aria-disabled=true])").wait_for()

    @browser_only
    def test_cuts_on_the_page(self):
        page = self.open("--allow-cleanup")
        tiles = self.tiles(page)
        self.assertEqual(tiles["Cuts inside clips"][0], "1 clip")
        self.assertEqual(tiles["Rejected clips"][0], "0 clips")
        text = self.text(page)
        self.assertNotIn(EMPTY, text)
        self.assertNotRegex(text, "(?i)saving|freed")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute("DELETE FROM mark_context")
        page = self.open(path="/")
        page.locator("#cuts").filter(has_text="Unknown").wait_for()
        page.click("#cleanup")
        self.assertEqual(self.tiles(page)["Cuts inside clips"], ("Unknown", "Could not be counted"))
        self.assertNotIn(EMPTY, self.text(page))


if __name__ == "__main__":
    unittest.main()
