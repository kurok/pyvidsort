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
        for binary in ("ffmpeg", "ffprobe"):
            if "fd" not in tool(binary, "-protocols").split():
                self.skipTest(f"{binary} fd protocol required")
        if "libx264" not in tool("ffmpeg", "-hide_banner", "-encoders").split():
            self.skipTest("FFmpeg libx264 encoder required")

        def choose(page, count):
            page.set_viewport_size({"width": 375, "height": 620})
            page.click("#beginLookup")
            confirm = page.locator("#confirmLookup")
            expect(confirm).to_be_disabled()
            expect(page.locator("#missLookup")).to_be_enabled()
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

        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            base = Path(tmp)
            lookup.generate(base / "generated")
            sources = lookup.inputs(sorted((base / "generated").glob("*.LRF")))
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                with patch.object(lookup, "scripted_lookup", choose):
                    result = lookup.trial(base, browser, sources, False, True)
            finally:
                browser.close()

        self.assertEqual(result["offline_media_requests"], 0)
        self.assertTrue(result["correct_clip"])
        self.assertTrue(result["replayed_in_range"])
        delay = result["replay_first_frame_seconds"]
        self.assertTrue(math.isfinite(delay))
        self.assertGreaterEqual(delay, 0)
