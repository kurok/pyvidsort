"""Browser checks for independent review labels with mocked video loading."""

import os
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def page_hidden(page, selector):
    return page.eval_on_selector(selector, "node => node.hidden")


@unittest.skipUnless(
    sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
)
class LabelPlayerTests(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.set_default_timeout(5000)
        html = Path(__file__).parents[1] / "tools" / "timed_review.html"
        self.page.set_content(html.read_text())
        self.page.evaluate(
            """() => {
            Object.defineProperties(player, {
                src: {value:"", writable:true},
                currentSrc: {get:() => player.src},
                currentTime: {value:0, writable:true}
            });
            Object.defineProperty(side, "src", {value:"", writable:true});
            player.requestVideoFrameCallback = undefined;
            }"""
        )

    def start(self, mode="reference", elapsed=1801):
        self.page.evaluate(
            """([mode, elapsed]) => {
                const clips = [1, 1, 1, null].map((group, i) =>
                    ({group, name:"Synthetic " + i, url:"/clip/" + i, bytes:10}));
                intro({mode, set:2, count:clips.length, goal:20, limit:1800});
                begin({clips, cues:[], elapsed});
            }""",
            [mode, elapsed],
        )

    def choice(self, name):
        return self.page.locator(f"[data-choice={name}]")

    def select(self, index):
        self.page.click(f"#clip{index}")
        self.page.evaluate("player.onloadeddata()")

    def mark(self, start, stop):
        self.page.evaluate("at => player.currentTime = at", start)
        self.page.click("#markIn")
        self.page.evaluate("at => player.currentTime = at", stop)
        self.page.click("#markOut")

    def test_only_complete_independent_labels_can_be_saved(self):
        self.start()
        page = self.page
        save = page.locator("#claim")
        self.assertTrue(page.locator("#study").is_visible())
        self.assertFalse(page.locator("#clock").is_visible())
        self.assertFalse(page.locator("#amount").is_visible())
        self.assertFalse(page.locator("#cue").is_visible())
        self.assertFalse(self.choice("reject").is_visible())
        self.assertIn("Group 1", page.locator("#info0").inner_text())
        self.assertIn("Set 2", page.locator("header").inner_text())
        self.assertEqual(save.inner_text(), "Save labels")
        self.assertTrue(self.choice("keep").is_disabled())
        self.assertTrue(save.is_disabled())
        self.assertIn("4 left", page.locator("#labelStatus").inner_text())

        self.select(0)
        self.assertEqual(self.choice("keep").get_attribute("aria-pressed"), "false")
        self.choice("keep").click()
        self.select(1)
        self.choice("keep").click()
        self.select(2)
        self.choice("later").click()
        self.select(3)
        self.assertFalse(self.choice("keep").is_visible())
        self.choice("later").click()
        self.assertTrue(save.is_disabled())
        self.choice("protected").click()
        self.select(1)
        self.choice("later").click()
        self.assertIn("Mark at least one interval", page.locator("#labelStatus").inner_text())
        self.assertTrue(save.is_disabled())

        # A distinct recording becomes protected when an interval is completed.
        self.select(3)
        self.choice("later").click()
        self.mark(1, 3)
        self.assertEqual(self.choice("protected").get_attribute("aria-pressed"), "true")
        self.assertFalse(save.is_disabled())

        self.select(1)
        self.choice("keep").click()
        self.assertTrue(save.is_disabled())
        self.choice("later").click()
        self.mark(1, 2)
        self.assertEqual(self.choice("protected").get_attribute("aria-pressed"), "true")
        self.assertTrue(save.is_disabled())
        page.click("#undo")
        self.assertTrue(save.is_disabled())
        self.choice("later").click()
        self.assertFalse(save.is_disabled())

        # An unfinished mark blocks saving even after navigating to another clip.
        page.click("#markIn")
        self.select(3)
        self.assertTrue(save.is_disabled())
        self.select(1)
        page.click("#undo")
        self.assertFalse(save.is_disabled())

        self.select(0)
        self.mark(4, 5)
        self.assertEqual(self.choice("keep").get_attribute("aria-pressed"), "true")
        self.assertTrue(self.choice("later").is_disabled())
        save.click()
        answer = page.evaluate("window.answer")
        self.assertEqual(answer["end"], "claimed")
        self.assertEqual(
            [p["choice"] for p in answer["picks"]], ["keep", "later", "later", "protected"]
        )
        self.assertEqual(answer["picks"][0]["ranges"], [[4, 5]])
        self.assertEqual(answer["picks"][3]["ranges"], [[1, 3]])
        self.assertTrue(all(p["viewed"] and not p["rejected"] for p in answer["picks"]))

    def test_unfinished_labels_can_be_cancelled(self):
        self.start()
        stop = self.page.locator("#stop")
        stop.click()
        self.assertIsNone(self.page.evaluate("window.answer ?? null"))
        self.assertEqual(stop.inner_text(), "Discard all labels")
        # Any other action keeps the labels.
        for act in (
            lambda: self.page.click("#clip1"),
            lambda: self.page.click("#pin"),
            lambda: self.page.click("h2"),
            lambda: self.page.evaluate("player.dispatchEvent(new Event('play'))"),
            lambda: self.page.evaluate("player.dispatchEvent(new Event('seeking'))"),
        ):
            act()
            self.assertEqual(stop.inner_text(), "Cancel")
            # A double click only asks.
            stop.dblclick()
            stop.press("Enter")
            self.assertIsNone(self.page.evaluate("window.answer ?? null"))
            self.assertEqual(stop.inner_text(), "Discard all labels")
        # A key that is held down only asks, also after a pause.
        self.page.click("h2")
        stop.focus()
        self.page.keyboard.down("Enter")
        self.page.wait_for_timeout(600)
        self.page.keyboard.down("Enter")
        self.page.keyboard.up("Enter")
        # So does a slow double click.
        self.page.wait_for_timeout(600)
        self.page.evaluate("$('stop').dispatchEvent(new MouseEvent('click', {detail: 2}))")
        self.assertIsNone(self.page.evaluate("window.answer ?? null"))
        self.assertEqual(stop.inner_text(), "Discard all labels")
        stop.click()
        self.assertEqual(self.page.evaluate("window.answer.end"), "stopped")

    def test_timed_review_stops_with_one_click(self):
        self.start(mode="manual", elapsed=0)
        self.page.click("#stop")
        self.assertEqual(self.page.evaluate("window.answer.end"), "stopped")

    def test_saved_labels_can_be_corrected(self):
        self.start()
        page = self.page
        for index, name in enumerate(("keep", "later", "later", "protected")):
            self.select(index)
            self.choice(name).click()
        self.mark(1, 3)
        page.click("#pin")
        page.click("#claim")
        self.assertFalse(page.locator("#study").is_visible())
        page.evaluate("revise('Set 1 has 2 marked moments.')")
        self.assertIsNone(page.evaluate("window.answer"))
        self.assertTrue(page.locator("#study").is_visible())
        self.assertFalse(page.locator("#welcome").is_visible())
        self.assertFalse(page.locator("#side").is_visible())
        self.assertIn("Set 1 has 2 marked", page.locator("#labelStatus").inner_text())
        self.assertIn("1.00–3.00", page.locator("#range").inner_text())
        page.evaluate("player.onloadeddata()")
        self.mark(4, 5)
        self.assertIn("Set 1 has 2 marked", page.locator("#labelStatus").inner_text())
        page.click("#claim")
        answer = page.evaluate("window.answer")
        self.assertEqual(answer["end"], "claimed")
        self.assertEqual(answer["picks"][3]["ranges"], [[1, 3], [4, 5]])
        self.assertEqual(
            [p["choice"] for p in answer["picks"]], ["keep", "later", "later", "protected"]
        )

    def test_note_is_shown_only_when_given(self):
        self.start()
        self.assertTrue(page_hidden(self.page, "#note"))
        self.page.evaluate(
            "intro({mode:'reference', set:2, count:4, goal:20, limit:1800, note:'Set 1 has 3.'})"
        )
        self.assertFalse(page_hidden(self.page, "#note"))
        self.assertEqual(self.page.locator("#note").text_content(), "Set 1 has 3.")

    def test_pending_timed_mark_blocks_finish_across_navigation(self):
        self.start(mode="manual", elapsed=0)
        page = self.page
        claim = page.locator("#claim")
        for index in (0, 1, 2):
            self.select(index)
            self.choice("reject").click()
        self.assertFalse(claim.is_disabled())

        for index in (0, 1):
            self.select(index)
            page.evaluate("player.currentTime = 1")
            page.click("#markIn")
        self.select(3)
        self.assertIn("Pending In mark", page.locator("#info0").inner_text())
        self.assertIn("Pending In mark", page.locator("#info1").inner_text())
        self.assertTrue(claim.is_disabled())

        self.select(0)
        self.assertIn("In at 1.00 s", page.locator("#range").inner_text())
        page.evaluate("player.currentTime = 3")
        page.click("#markOut")
        self.assertTrue(claim.is_disabled())
        self.select(1)
        page.click("#undo")
        self.assertFalse(claim.is_disabled())
        claim.click()
        answer = page.evaluate("window.answer")
        self.assertEqual(answer["end"], "claimed")
        self.assertEqual(answer["picks"][0]["choice"], "keep")
        self.assertTrue(answer["picks"][0]["rejected"])
        self.assertEqual(answer["picks"][0]["ranges"], [[1, 3]])
        self.assertEqual(answer["picks"][1]["choice"], "reject")
        self.assertEqual(answer["picks"][1]["ranges"], [])

    def test_timed_pass_retains_review_controls(self):
        self.start(mode="manual", elapsed=0)
        page = self.page
        self.assertTrue(page.locator("#clock").is_visible())
        self.assertTrue(page.locator("#amount").is_visible())
        self.assertTrue(self.choice("reject").is_visible())
        self.assertEqual(self.choice("keep").inner_text(), "Keep")
        self.assertNotIn("Group 1", page.locator("#info0").inner_text())
        self.assertNotIn("Set 2", page.locator("header").inner_text())
        self.assertEqual(page.locator("#claim").inner_text(), "Finish at goal")
        self.select(3)
        self.mark(0, 1)
        self.assertEqual(self.choice("keep").get_attribute("aria-pressed"), "true")
        self.select(0)
        self.choice("reject").click()
        self.select(1)
        self.choice("reject").click()
        page.click("#claim")
        self.assertEqual(page.evaluate("window.answer.end"), "claimed")


@unittest.skipUnless(
    sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
)
class AccuracyPlayerTests(unittest.TestCase):
    def test_check_uses_the_isolated_player_and_generated_clips(self):
        from tools import label_accuracy

        label_accuracy.main(["--check"])
