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
                self.assertNotIn(".mp4", json.dumps(result))
                for mode in study.MODES:
                    arm = result[mode]
                    self.assertEqual(arm["end"], "claimed")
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

                with patch.object(study, "exercise", side_effect=stop):
                    stopped = study.trial(
                        base / "retry", browser, labels, roots, "manual", 90, scripted=True
                    )
                for mode in study.MODES:
                    self.assertEqual(stopped[mode]["end"], "stopped")
                    self.assertEqual(stopped[mode]["reviewed_logical_bytes"], 0)
                    self.assertEqual(study.roster(roots[mode]), before[mode])
            finally:
                browser.close()
