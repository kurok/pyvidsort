"""Private timed review checks. Synthetic media only."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import library
from tools import observe_review as study

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class TimedReviewTests(unittest.TestCase):
    def setUp(self):
        self.item = {
            "id": "clip",
            "volume": "Trial",
            "path": "secret.mp4",
            "revision": 0,
            "duration": 5,
            "data": library.EMPTY,
        }
        self.labels = {"clips": {"a": {"path": "secret.mp4"}}}
        self.pick = {"viewed": True, "choice": "protected", "rejected": True, "ranges": [[1, 3]]}
        self.answer = {"feedback": ["wrong"], "picks": [self.pick]}

    def freeze(self):
        return study.freeze([self.item], self.labels, self.answer, [{"index": 0}])

    def test_rescue_range_and_explicit_rating(self):
        (row,), log = self.freeze()
        self.assertEqual(row["choice"], "protected")
        self.assertEqual(row["evidence"], [[1, 3]])
        self.assertEqual(log, {"rescued": ["a"], "suggestions": 1, "wrong": 1})
        self.answer["feedback"] = ["unrated"]
        self.assertEqual(self.freeze()[1]["suggestions"], 0)
        self.assertEqual(self.item["data"]["choice"], "undecided")

    def test_unseen_and_invalid_claims(self):
        for field, value in [
            ("viewed", False),
            ("ranges", [[2, 7]]),
            ("ranges", [[1, 1]]),
            ("choice", "reject"),
            ("choice", "delete"),
        ]:
            with (
                self.subTest(field=field),
                patch.dict(self.pick, {field: value}),
                self.assertRaises(ValueError),
            ):
                self.freeze()
        for value in ([], ["wrong", "wrong"], ["maybe"]):
            with patch.dict(self.answer, {"feedback": value}), self.assertRaises(ValueError):
                self.freeze()

    def test_no_temporary_directory_in_either_source(self):
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp).resolve()
            other, source = parent / "a", parent / "b"
            other.mkdir()
            source.mkdir()
            with (
                patch.dict(os.environ, {"TMPDIR": str(source)}),
                patch("tempfile.TemporaryDirectory") as create,
                self.assertRaises(ValueError),
            ):
                study.trial_directory(other, source)
            create.assert_not_called()

    def test_usb_requires_verified_counters_before_enumeration(self):
        roots = {m: Path("/") / m for m in study.MODES}
        with (
            patch.object(study, "DeviceReads") as reader,
            patch.object(study, "roster") as scan,
            self.assertRaises(ValueError),
        ):
            reader.return_value.connection = "internal"
            study.trial(None, None, {}, roots, "manual", 25, True)
        scan.assert_not_called()

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_frame_clock_includes_queue_and_ignores_stale_callbacks(self):
        html = Path(study.__file__).with_name("timed_review.html").read_text()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                for case, expected in (("switch", 1.5), ("missing", None), ("unsupported", None)):
                    page = browser.new_page()
                    page.set_content(html)
                    # No actual sources. Deliver callbacks out of order on A -> B -> A.
                    result = page.evaluate(
                        """test => {
                        const frames = [];
                        Object.defineProperty(performance, "now", {value: () => 100});
                        Object.defineProperty(player, "src", {value: "", writable: true});
                        Object.defineProperty(player, "currentSrc", {get: () => player.src});
                        player.requestVideoFrameCallback =
                            test === "unsupported" ? undefined : cb => frames.push(cb);
                        const clips = ["a","b"].map(name => ({name, url:"/"+name, bytes:10}));
                        intro({mode:"assisted", limit:30, goal:10, count:2});
                        begin({clips, cues:[], elapsed:1.25});
                        if (test === "switch") {
                            $("clip1").click();
                            $("clip0").click();
                            frames[0](101, {presentationTime:101});
                            frames[2](110, {presentationTime:90});
                            frames[3](360, {presentationTime:350});
                            $("clip1").click();
                        }
                        $("stop").click();
                        if (test === "missing") frames[0](400, {presentationTime:400});
                        return window.answer.firstFrameSeconds;
                    }""",
                        case,
                    )
                    self.assertEqual(result, expected)
                    page.close()
            finally:
                browser.close()

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH") and shutil.which("ffmpeg"),
        "Chrome, Playwright and FFmpeg required",
    )
    def test_browser_synthetic_passes_and_early_stop(self):
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
            base = Path(folder).resolve()
            labels, roots = study.example(base)
            before = {m: study.roster(roots[m]) for m in study.MODES}
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                result = study.trial(base, browser, labels, roots, "assisted", 90, scripted=True)
                self.assertTrue(result["scripted"])
                self.assertIsNone(result["seconds_saved"])
                self.assertIsNone(result["preflight_usb"])
                self.assertNotIn(".mp4", json.dumps(result))
                for mode in study.MODES:
                    arm = result[mode]
                    self.assertEqual(arm["end"], "claimed")
                    self.assertGreater(arm["first_preview_seconds"], 0)
                    self.assertLessEqual(arm["first_preview_seconds"], arm["scripted_seconds"])
                    self.assertEqual(arm["rescued"], 1)
                    self.assertEqual(arm["shortfall_bytes"], 0)
                    self.assertEqual(arm["moments_without_full_mark"], 0)
                    self.assertEqual(arm["suggestions_reviewed"], int(mode == "assisted"))
                    self.assertIsNone(arm["resources"]["usb_read_bytes"])
                    self.assertGreater(arm["storage"]["peak_bytes"]["total"], 0)

                def stop(page, assisted):
                    self.assertEqual(page.locator("#cue").is_visible(), assisted)
                    self.assertTrue(page.is_disabled("#claim"))
                    page.click("#stop")

                ticks = iter([0, 0, 100, 612, 2000, 2000, 3000, 4024])
                with (
                    patch.object(study, "exercise", side_effect=stop),
                    patch(
                        "tools.device_reads.reader",
                        return_value=("sysfs", "usb", lambda: ("hidden", next(ticks))),
                    ),
                ):
                    stopped = study.trial(
                        base / "retry",
                        browser,
                        labels,
                        roots,
                        "manual",
                        90,
                        usb_reads=True,
                        scripted=True,
                    )
                self.assertEqual(
                    stopped["preflight_usb"],
                    {"scope": "whole_disk", "disks": 1, "usb_read_bytes": 512},
                )
                self.assertEqual(stopped["manual"]["resources"]["usb_read_bytes"], 0)
                self.assertEqual(stopped["assisted"]["resources"]["usb_read_bytes"], 1024)
                self.assertNotIn("hidden", json.dumps(stopped))
                for mode in study.MODES:
                    self.assertEqual(stopped[mode]["end"], "stopped")
                    self.assertEqual(stopped[mode]["device_reads"]["samples"], 2)
                    self.assertEqual(stopped[mode]["reviewed_logical_bytes"], 0)
                    self.assertEqual(study.roster(roots[mode]), before[mode])
            finally:
                browser.close()
