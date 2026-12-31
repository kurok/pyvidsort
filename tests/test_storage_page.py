"""The storage page names each clip that it could not check or left out, as the terminal does."""

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import catalog
from pyvidsort.resources import TIME_REACHED
from tests import test_plan_refusals as refusals
from tests import test_priority as priority
from tests.test_damaged_state import DAMAGED
from tests.test_inventory import snapshot

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

browser_only = unittest.skipUnless(
    sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
)
ODD_NAME = "<img src=x onerror=boom()>\n\u202e.mp4"


class StoragePage(refusals.Commands, unittest.TestCase):
    damaged_inventory = priority.PriorityTests.damaged_inventory
    render = priority.PriorityTests.render

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "work"
        self.root = self.home.parent / "media"
        self.root.mkdir()

    def odd_clips(self):
        """A damaged clip and one without a duration beside three healthy clips."""
        self.damaged_inventory()
        source = ("-f", "lavfi", "-i", "testsrc2=s=160x96:r=12:d=4", "-c:v", "libx264")
        command = ["ffmpeg", "-nostdin", "-v", "error", *source, "-threads", "1"]
        # A muxer that cannot seek back never writes the duration.
        data = subprocess.run(
            [*command, "-f", "matroska", "-"], check=True, capture_output=True
        ).stdout
        (self.root / "streamed.mkv").write_bytes(data)
        shutil.copyfile(self.root / "dark.mp4", self.root / "held.mp4")
        (self.root / "held.keep").touch()
        self.terminal("scan", self.root, "--volume", "Test", "--profile", "light")

    def storage(self, evidence="all"):
        self.browse("web", "--volume", "Test", "--workspace")
        body = {"action": "storage", "goal": "20GiB", "evidence": evidence}
        return self.post("/api/library", body)

    def open(self, *, evidence="all", unit="GiB"):
        """Build a queue on the page of a new session, without a window."""
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        self.browse("web", "--volume", "Test", "--workspace")
        page = browser.new_page()
        page.set_default_timeout(20000)
        self.problems = []
        page.on("pageerror", lambda error: self.problems.append(str(error)))
        page.goto(self.server.origin + "/storage#" + self.server.token)
        page.get_by_label("Evidence").select_option(evidence)
        page.get_by_label("Unit").select_option(unit)
        page.get_by_role("button", name="Build queue").click()
        page.locator(".storageResults").wait_for()
        self.assertEqual(self.problems, [])
        return page

    @browser_only
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_goal_threshold_jumps_across_pages_and_resets_after_a_choice(self):
        self.render("00.mp4", 1)
        # Pad each playable exact copy to 84 KiB, so 1 MiB is reached at row 13.
        data = (self.root / "00.mp4").read_bytes()
        padding = (84 << 10) - len(data)
        data += padding.to_bytes(4, "big") + b"free" + bytes(padding - 8)
        for n in range(15):
            (self.root / f"{n:02}.mp4").write_bytes(data)
        self.terminal("scan", self.root, "--volume", "Test", "--profile", "light")
        before = snapshot(self.root)

        page = self.open(evidence="exact", unit="MiB")
        summary = page.get_by_text("The first 13 exact copies total", exact=False)
        self.assertIn("68 KiB above the goal", summary.inner_text())
        marker = page.get_by_role("heading", name="Exact copy · Storage goal threshold")
        jump = page.get_by_role("button", name="Jump to goal threshold")
        self.assertEqual(marker.count(), 0)
        jump.focus()
        page.keyboard.press("Enter")
        marker.wait_for()
        self.assertTrue(marker.evaluate("node => document.activeElement === node"))
        self.assertIn("Showing 13–14 of 14", page.locator(".storagePager").inner_text())
        self.assertEqual(page.locator(".pairReview[open]").count(), 0)
        row = page.locator(".storageRow").filter(has=marker)
        self.assertEqual(row.get_by_text("Undecided", exact=True).count(), 2)

        row.get_by_role("button", name="Compare clips").click()
        pair = page.locator(".pairReview")
        pair.get_by_role("button", name="Keep B").click()
        pair.get_by_text("B is saved as Keep", exact=False).wait_for()
        pair.get_by_role("button", name="Close", exact=True).click()
        jump.wait_for(state="hidden")
        self.assertFalse(summary.is_visible())
        self.assertEqual(marker.count(), 0)

        page.get_by_role("button", name="Rebuild queue").click()
        jump.wait_for()
        self.assertIn("Showing 1–12 of 13", page.locator(".storagePager").inner_text())
        self.assertEqual(marker.count(), 0)
        self.assertEqual(self.problems, [])
        self.assertEqual(snapshot(self.root), before)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
        "requires ffmpeg and the quality extra",
    )
    def test_page_data_matches_the_terminal(self):
        self.odd_clips()
        before = snapshot(self.root)
        words = ("review", "--volume", "Test", "--list", "--goal", "20GiB", "--evidence", "all")
        listed = self.report(*words, code=1)
        code, shown = self.storage()
        self.assertEqual(code, 200)
        errors = [{"path": e["path"], "reason": e["error"]} for e in listed["errors"]]
        self.assertEqual(shown["errors"], {"total": len(errors), "rows": errors})
        self.assertEqual([e["path"] for e in errors], ["broken.mp4"])
        warnings = listed["warnings"]
        self.assertEqual(shown["warnings"], {"total": len(warnings), "rows": warnings})
        self.assertTrue(any("duration" in w for w in warnings), warnings)
        rows = {r["path"]: r["reason"] for r in shown["excluded"]["rows"]}
        self.assertEqual(rows, {p: ", ".join(r) for p, r in listed["excluded"].items()})
        self.assertIn("held.mp4", rows)
        option = ["--work-dir", str(self.home.resolve())]
        text = json.dumps(shown).replace(" " + shlex.join(option), "")
        self.assertNotIn(str(self.home.parent), text)
        # The page gives this command for a list that it shortens.
        self.assertEqual(shlex.split(shown["command"]), ["pyvidsort", *words, *option])
        text = self.terminal(*words, code=1)
        for part in ("broken.mp4", "held.mp4", *warnings):
            self.assertIn(part, text)
        self.assertEqual(snapshot(self.root), before)

    @browser_only
    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
        "requires ffmpeg and the quality extra",
    )
    def test_page_names_a_damaged_clip_and_one_without_a_duration(self):
        self.odd_clips()
        page = self.open()
        notes = page.locator(".storageNotes")
        errors = notes.filter(has_text="1 problem during the check")
        self.assertRegex(errors.locator("li").inner_text(), r"^broken\.mp4 · .+")
        warnings = notes.filter(has_text="warning")
        self.assertIn("duration", warnings.inner_text())
        # The list of clips left out opens with the keyboard from its total.
        left = notes.filter(has_text="left out")
        self.assertFalse(left.locator("li").first.is_visible())
        left.locator("summary").focus()
        page.keyboard.press("Enter")
        left.locator("li").filter(has_text="held.mp4").wait_for()
        self.assertIn("hold marker", left.inner_text())

    def copies(self):
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            (self.root / name).write_bytes(b"clip")
        self.scan()

    def test_page_names_each_damaged_entry(self):
        self.copies()
        self.browse("web", "--volume", "Test", "--workspace")
        body = {"action": "storage", "goal": "1GiB", "evidence": "exact"}
        for column, values in DAMAGED.items():
            for value in values:
                with self.subTest(column=column, value=repr(value)[:60]):
                    with closing(catalog.connect(self.home)) as db, db:
                        query = f"SELECT {column} FROM clips WHERE path='b.mp4'"
                        (old,) = db.execute(query).fetchone()
                        change = f"UPDATE clips SET {column}=? WHERE path='b.mp4'"
                        db.execute(change, (value,))
                    code, shown = self.post("/api/library", body)
                    with closing(catalog.connect(self.home)) as db, db:
                        db.execute(change, (old,))
                    self.assertEqual(code, 200, shown)
                    (note,) = shown["warnings"]["rows"]
                    self.assertIn("1 clip has a damaged catalog entry: 'b.mp4'.", note)
                    self.assertIn("this queue can miss copies of it", note)
                    self.assertIn("First scan the whole folder again", note)
                    (row,) = [r for r in shown["excluded"]["rows"] if r["path"] == "b.mp4"]
                    self.assertIn("damaged catalog entry, scan again", row["reason"])
        shown = self.post("/api/library", body)[1]
        self.assertEqual((shown["warnings"]["total"], len(shown["queue"])), (0, 2))

    def test_damaged_entry_is_the_first_warning(self):
        self.clip()
        with self.fake(warnings=["Sampled less"], excluded={"a.mp4": [catalog.DAMAGED]}):
            rows = self.storage()[1]["warnings"]["rows"]
        self.assertIn("damaged catalog entry: 'a.mp4'", rows[0])
        self.assertEqual(rows[1:], ["Sampled less"])

    @browser_only
    def test_damaged_entry_is_named_before_the_queue(self):
        self.copies()
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE clips SET companions='' WHERE path<>'a.mp4'")
        page = self.open()
        notes = page.locator(".storageNotes").filter(has_text="1 warning")
        text = notes.locator("li").inner_text()
        self.assertIn("2 clips have a damaged catalog entry: 'b.mp4', 'c.mp4'.", text)
        self.assertIn("this queue can miss copies of them", text)

    def keep(self, *names):
        for name in names:
            (item,) = self.report("find", "--volume", "Test", "--path", name)["items"]
            self.terminal("decide", item["id"], "--keep")

    def test_recordings_left_out_are_not_read(self):
        self.copies()
        self.keep("a.mp4", "b.mp4")
        code, shown = self.storage("exact")
        self.assertEqual((code, shown["metrics"]["measured_read_bytes"]), (200, 0))
        rows = [{"path": name, "reason": "creator hold"} for name in ("a.mp4", "b.mp4")]
        self.assertEqual(shown["excluded"], {"total": 2, "rows": rows})
        self.assertEqual(shown["excluded_not_compared"], 2)
        self.assertIn("Identical: 'c.mp4'", self.follow(shown["compare_command"], preview=False))

    @browser_only
    def test_page_names_the_command_for_recordings_left_out(self):
        self.copies()
        self.keep("a.mp4", "b.mp4")
        page = self.open()
        note = page.locator(".storageCompare")
        command = self.command("duplicates --volume Test")
        self.assertEqual(
            note.inner_text(),
            "2 clips left out were not compared with other files. "
            f"This command looks for identical copies of them: {command}",
        )
        self.assertEqual(note.locator("code").inner_text(), command)

    def fake(self, **changes):
        report = {
            "volume": "Test",
            "goal_bytes": 20 << 30,
            "verified_bytes": 0,
            "review_bytes": 0,
            "remaining_bytes": 20 << 30,
            "available_rows": 0,
            "files": 0,
            "queue": [],
            "errors": [],
            "warnings": [],
            "excluded": {},
        }
        return patch("pyvidsort.priority.run", return_value={**report, **changes})

    def clip(self):
        (self.root / "a.mp4").write_bytes(b"clip")
        self.scan()

    @browser_only
    def test_names_and_messages_are_plain_text(self):
        self.clip()
        long = "long" * 60 + ".mp4"
        errors = [{"path": ODD_NAME, "error": f"Bad '{ODD_NAME}'"}, {"error": TIME_REACHED}]
        with self.fake(errors=errors, warnings=["<b>low</b>\x1b[2J"], excluded={long: ["locked"]}):
            page = self.open()
        rows = page.locator(".storageNotes").first.locator("li").all_inner_texts()
        name = "<img src=x onerror=boom()>\\u000a\\u202e.mp4"
        self.assertEqual(
            rows, [f"{name} · Bad '{name}'", "Checks incomplete · Time budget reached"]
        )
        self.assertEqual(page.locator(".storageNotes li b, .storageNotes img").count(), 0)
        self.assertIn("<b>low</b>\\u001b[2J", page.locator(".storageNotes").nth(1).inner_text())
        page.locator(".storageNotes summary").last.click()
        for width in (1000, 375):
            page.set_viewport_size({"width": width, "height": 800})
            wide = page.locator(".storageReview").evaluate("e => e.scrollWidth - e.clientWidth")
            self.assertLessEqual(wide, 0)

    @browser_only
    def test_long_lists_are_shortened_with_a_total(self):
        self.clip()
        errors = [{"path": f"{n:03}.mp4", "error": "Short read"} for n in range(60)]
        with self.fake(errors=errors, excluded={"b.mp4": ["locked"]}):
            page = self.open()
        notes = page.locator(".storageNotes")
        self.assertEqual(notes.count(), 2)
        self.assertEqual(
            notes.locator("summary").all_inner_texts()[0], "60 problems during the check"
        )
        self.assertFalse(notes.first.locator("li").first.is_visible())
        notes.first.locator("summary").click()
        self.assertEqual(notes.first.locator("li").count(), 50)
        text = notes.first.inner_text()
        self.assertIn("Showing 50 of 60.", text)
        command = "pyvidsort review --volume Test --list --goal 1GiB --evidence all"
        self.assertIn(command, text)
        self.assertEqual(notes.last.locator("summary").inner_text(), "1 clip left out")

    @browser_only
    def test_nothing_to_name(self):
        self.clip()
        with self.fake():
            page = self.open()
        self.assertEqual(page.locator(".storageNotes").count(), 0)
        self.assertFalse(page.locator(".storageLimits").is_visible())


if __name__ == "__main__":
    unittest.main()
