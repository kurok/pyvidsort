"""Browser coverage for the guided offline lookup on generated media."""

import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort.media import tool
from tools import observe_lookup as lookup

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(
    sync_playwright
    and os.getenv("CHROME_PATH")
    and shutil.which("ffmpeg")
    and shutil.which("ffprobe"),
    "Chrome, Playwright and FFmpeg required",
)
class GuidedLookupTests(unittest.TestCase):
    def test_default_and_filtered_clips_require_a_fresh_preview(self):
        def choose(page, count, *, preview_on_select):
            page.set_viewport_size({"width": 375, "height": 620})
            page.click("#beginLookup")
            confirm = page.locator("#confirmLookup")
            expect(confirm).to_be_disabled()
            expect(page.locator("#missLookup")).to_be_enabled()
            expect(page.get_by_role("button", name="Next unseen frame")).to_have_count(0)
            first = page.locator(".clip button").first
            first.click()
            expect(confirm).to_be_disabled()
            page.click("#readStill")
            expect(page.locator("#still")).to_be_visible()
            expect(confirm).to_be_enabled()
            page.evaluate("""() => {
                const original = request;
                request = async () => {
                    request = original;
                    throw Error("Saved frame unavailable");
                };
            }""")
            page.click("#readStill")
            expect(page.locator("#referenceState")).to_have_text("Saved frame unavailable")
            expect(confirm).to_be_disabled(timeout=500)
            expect(page.locator("#still")).to_be_hidden()
            page.locator(".clip button").nth(1).click()
            expect(confirm).to_be_disabled()
            page.fill("#search", "no such recording")
            page.click("#searchForm .primary")
            expect(page.locator(".clip button")).to_have_count(0)
            expect(confirm).to_be_disabled()
            expect(page.locator("#missLookup")).to_be_enabled()
            page.fill("#search", "")
            page.click("#searchForm .primary")
            expect(page.locator(".clip button")).to_have_count(4)
            expect(confirm).to_be_disabled()
            matches = [i for i in range(4) if lookup.read_saved_match(page, i) is True]
            self.assertEqual(len(matches), 1)
            self.assertTrue(lookup.read_saved_match(page, matches[0]))
            expect(confirm).to_be_enabled()
            page.fill("#search", "an unsubmitted search")
            confirm.click()
            page.check('input[value="thumbnail"]')
            page.click("#finishLookup")

        self.check_trial(choose, preview_on_select=False)

    def test_opt_in_opens_only_fresh_explicit_previews(self):
        script = lookup.scripted_lookup

        def choose(page, count, *, preview_on_select):
            click = page.click

            def start_with_preview_checks(selector):
                click(selector)
                if selector != "#beginLookup":
                    return
                confirm = page.locator("#confirmLookup")
                saved = page.locator("#still")
                clips = page.locator(".clip button")
                expect(page.locator("#previewPreference")).to_be_hidden()
                expect(page.locator("#title")).to_have_text("Select a clip")
                expect(confirm).to_be_disabled()
                expect(saved).to_be_hidden()
                page.evaluate("""() => {
                    const original = request;
                    window.lookupReads = [];
                    request = async (action, payload) => {
                        if (action === "reference") {
                            lookupReads.push(payload.id);
                            if (lookupReads.length === 1) {
                                await new Promise(resolve => window.releaseLookupRead = resolve);
                            }
                            if (window.failLookupRead) throw Error("Saved frame unavailable");
                        }
                        return original(action, payload);
                    };
                }""")
                clips.nth(0).click()
                page.wait_for_function("() => !!window.releaseLookupRead")
                clips.nth(1).click()
                clips.nth(2).click()
                expect(confirm).to_be_disabled()
                expect(saved).to_be_hidden()
                self.assertFalse(page.evaluate("!!window.lookupAnswer"))
                self.assertEqual(page.evaluate("lookupReads.length"), 1)
                page.evaluate("releaseLookupRead()")
                expect(saved).to_be_visible()
                expect(confirm).to_be_enabled()
                self.assertTrue(
                    page.evaluate("""lookupReads.length === 2 &&
                        lookupReads[0] === items[0].id && lookupReads[1] === items[2].id""")
                )

                page.evaluate("window.failLookupRead = true")
                clips.nth(2).click()
                expect(page.locator("#referenceState")).to_have_text("Saved frame unavailable")
                expect(saved).to_be_hidden()
                expect(confirm).to_be_disabled()
                page.evaluate("window.failLookupRead = false")
                click("#searchForm .primary")
                page.wait_for_function("() => !$('clips').inert")
                expect(page.locator("#title")).to_have_text("Select a clip")
                expect(confirm).to_be_disabled()
                expect(saved).to_be_hidden()
                self.assertEqual(page.evaluate("lookupReads.length"), 3)

            with patch.object(page, "click", side_effect=start_with_preview_checks):
                script(page, count, preview_on_select=preview_on_select)

        self.check_trial(choose, preview_on_select=True)

    def test_progress_counts_distinct_previews_in_the_filtered_list(self):
        def choose(page, count, *, preview_on_select):
            page.click("#beginLookup")
            tally = page.get_by_role("status").filter(has_text="saved frames viewed")
            advance = page.get_by_role("button", name="Next unseen frame")
            clips = page.locator(".clip button")
            saved = page.locator("#still")
            confirm = page.locator("#confirmLookup")
            expect(tally).to_have_text("0 of 4 saved frames viewed")
            expect(advance).to_be_enabled()
            page.evaluate("""() => {
                const original = request;
                window.lookupReads = [];
                request = async (action, payload) => {
                    if (action === "reference") {
                        lookupReads.push(payload.id);
                        if (lookupReads.length === 1) {
                            await new Promise(resolve => window.releaseLookupRead = resolve);
                        }
                        if (lookupReads.length === 2) throw Error("Saved frame unavailable");
                    }
                    return original(action, payload);
                };
            }""")
            clips.first.click()
            expect(saved).to_be_hidden()
            expect(confirm).to_be_disabled()
            self.assertEqual(page.evaluate("lookupReads.length"), 0)
            advance.click()
            page.wait_for_function("() => !!window.releaseLookupRead")
            expect(advance).to_be_disabled()
            clips.nth(1).click()
            page.evaluate("releaseLookupRead()")
            expect(advance).to_be_enabled()
            expect(tally).to_have_text("0 of 4 saved frames viewed")
            expect(confirm).to_be_disabled()

            advance.click()
            expect(page.locator("#referenceState")).to_have_text("Saved frame unavailable")
            expect(tally).to_have_text("0 of 4 saved frames viewed")
            expect(confirm).to_be_disabled()
            advance.click()
            expect(tally).to_have_text("1 of 4 saved frames viewed")
            expect(clips.first).to_contain_text("Saved frame viewed")
            expect(confirm).to_be_enabled()
            clips.first.click()
            expect(confirm).to_be_disabled()
            page.click("#readStill")
            expect(confirm).to_be_enabled()
            expect(tally).to_have_text("1 of 4 saved frames viewed")

            file_name = page.evaluate("items[0].path")
            page.fill("#search", file_name)
            page.click("#searchForm .primary")
            expect(tally).to_have_text("1 of 1 saved frames viewed")
            expect(advance).to_be_disabled()
            expect(clips.first).to_contain_text("Saved frame viewed")
            expect(confirm).to_be_disabled()
            page.fill("#search", "no such recording")
            page.click("#searchForm .primary")
            expect(tally).to_have_text("0 of 0 saved frames viewed")
            expect(advance).to_be_disabled()
            page.fill("#search", "")
            page.click("#searchForm .primary")
            expect(tally).to_have_text("1 of 4 saved frames viewed")
            self.assertEqual(page.evaluate("lookupReads.length"), 4)
            advance.click()
            expect(tally).to_have_text("2 of 4 saved frames viewed")
            self.assertTrue(page.evaluate("lookupReads.at(-1) === items[1].id"))

            matches = [i for i in range(4) if lookup.read_saved_match(page, i) is True]
            self.assertEqual(len(matches), 1)
            expect(tally).to_have_text("4 of 4 saved frames viewed")
            expect(advance).to_be_disabled()
            self.assertTrue(lookup.read_saved_match(page, matches[0]))
            confirm.click()
            page.check('input[value="thumbnail"]')
            page.click("#finishLookup")

        self.check_trial(choose, preview_on_select=False, show_progress=True)

    def check_trial(self, choose, *, preview_on_select, show_progress=False):
        for binary in ("ffmpeg", "ffprobe"):
            if "fd" not in tool(binary, "-protocols").split():
                self.skipTest(f"{binary} fd protocol required")
        if "libx264" not in tool("ffmpeg", "-hide_banner", "-encoders").split():
            self.skipTest("FFmpeg libx264 encoder required")

        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            base = Path(tmp)
            lookup.generate(base / "generated")
            sources = lookup.inputs(sorted((base / "generated").glob("*.LRF")))
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                with patch.object(lookup, "scripted_lookup", choose):
                    result = lookup.trial(
                        base,
                        browser,
                        sources,
                        False,
                        True,
                        preview_on_select=preview_on_select,
                        show_progress=show_progress,
                    )
            finally:
                browser.close()

        self.assertEqual(result["offline_media_requests"], 0)
        self.assertTrue(result["scripted"])
        self.assertIs(result["preview_on_select"], preview_on_select)
        self.assertIs(result["show_progress"], show_progress)
        self.assertEqual(
            result.keys(),
            {
                "scripted",
                "preview_on_select",
                "show_progress",
                "disconnect",
                "clips",
                "offline_seconds",
                "replay_first_frame_seconds",
                "selected",
                "correct_clip",
                "replayed_in_range",
                "helped",
                "offline_media_requests",
            },
        )
        self.assertTrue(result["correct_clip"])
        self.assertTrue(result["replayed_in_range"])
        delay = result["replay_first_frame_seconds"]
        self.assertTrue(math.isfinite(delay))
        self.assertGreaterEqual(delay, 0)
