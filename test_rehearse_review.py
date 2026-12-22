"""Exercise the private rehearsal with generated recordings and real playback."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from pyvidsort.media import tool
from tools import observe_review, rehearse_review
from tools.observe_review import MODES, roster

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class RehearsalCLITests(unittest.TestCase):
    def test_argument_errors_hide_private_arguments(self):
        out = io.StringIO()
        with (
            patch(
                "sys.argv",
                [
                    "rehearse_review.py",
                    "private-manual",
                    "private-assisted",
                    "--goal-bytes",
                    "private-value",
                ],
            ),
            redirect_stderr(out),
            self.assertRaises(SystemExit) as error,
        ):
            rehearse_review.main()
        self.assertEqual(error.exception.code, 2)
        self.assertNotIn("private-", out.getvalue())


class RehearsalPrerequisiteTests(unittest.TestCase):
    def test_fixture_skips_when_libx264_is_unavailable(self):
        def capabilities(*args):
            return "Input:\n  fd\n" if args[-1] == "-protocols" else " V..... mpeg4 MPEG-4\n"

        fixture = RehearsalTests()
        self.addCleanup(fixture.doCleanups)
        with (
            patch(f"{__name__}.tool", side_effect=capabilities),
            patch(
                "subprocess.run", side_effect=AssertionError("Attempted to encode without libx264")
            ),
            self.assertRaisesRegex(unittest.SkipTest, "libx264"),
        ):
            fixture.setUp()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class RehearsalTests(unittest.TestCase):
    def setUp(self):
        if "fd" not in tool("ffprobe", "-protocols").split():
            self.skipTest("FFprobe fd protocol required")
        if "libx264" not in tool("ffmpeg", "-hide_banner", "-encoders").split():
            self.skipTest("FFmpeg libx264 encoder required")
        temp = tempfile.TemporaryDirectory(prefix="hidden-rehearsal-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.roots = {}
        for arm, mode in enumerate(MODES):
            root = self.roots[mode] = self.base / mode
            root.mkdir()
            for i in (0, 1, 2):
                path = root / f"{i}-private.mp4"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        f"testsrc2=s=96x64:r=12:d=2,hue=h={45 * (arm * 3 + i)}",
                        "-threads",
                        "1",
                        "-c:v",
                        "libx264",
                        str(path),
                    ],
                    check=True,
                )
            shutil.copyfile(root / "0-private.mp4", root / "3-private.mp4")
        self.options = {
            "goal_bytes": 1000,
            "max_byte_difference": 5000,
            "max_duration_difference_ms": 0,
        }

    def test_preflight_rejects_shared_recordings_and_an_impossible_goal(self):
        with self.assertRaisesRegex(ValueError, "Insufficient eligible bytes"):
            rehearse_review.rehearse(
                self.base / "short", None, self.roots, **{**self.options, "goal_bytes": 10**9}
            )
        shutil.copyfile(
            self.roots["manual"] / "1-private.mp4", self.roots["assisted"] / "1-private.mp4"
        )
        with self.assertRaisesRegex(ValueError, "Invalid or unmatched review trial"):
            rehearse_review.rehearse(self.base / "shared", None, self.roots, **self.options)

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_nonadjacent_duplicate_and_two_controls_with_both_orders_and_counter_brackets(self):
        if "fd" not in tool("ffmpeg", "-protocols").split():
            self.skipTest("FFmpeg fd protocol required for all-evidence review")
        before = {m: roster(self.roots[m]) for m in MODES}
        replay = rehearse_review.replay

        def check_order(labels, page, items, clips):
            expected = page.evaluate(
                """() => {
                    window.playedOrder = [];
                    player.addEventListener("play", () => playedOrder.push("clip" + current));
                    return [...document.querySelectorAll("#list button")].map(b => b.id);
                }"""
            )
            if labels["volume"] == "assisted":
                self.assertNotEqual(expected[0], "clip0")
            replay(labels, page, items, clips)
            self.assertEqual(page.evaluate("() => playedOrder"), expected)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                for first, evidence in (("manual", "auto"), ("assisted", "all")):
                    roots = (
                        self.roots
                        if first == "manual"
                        else dict(zip(MODES, (self.roots[m] for m in MODES[::-1])))
                    )
                    ticks = iter([0, 0, 10, 522, 600, 700, 800, 1000])
                    with (
                        patch.object(rehearse_review, "replay", side_effect=check_order),
                        patch(
                            "tools.device_reads.reader",
                            return_value=(
                                "sysfs",
                                "usb",
                                lambda ticks=ticks: ("private-device", next(ticks)),
                            ),
                        ),
                        patch.object(
                            observe_review, "scan_sets", wraps=observe_review.scan_sets
                        ) as scan,
                    ):
                        report = rehearse_review.rehearse(
                            self.base / f"trial-{first}",
                            browser,
                            roots,
                            **self.options,
                            first=first,
                            evidence=evidence,
                            usb_reads=True,
                        )
                    scan.assert_called_once()
                    self.assertEqual(report["first"], first)
                    self.assertEqual(report["evidence"], evidence)
                    self.assertTrue(report["scripted"])
                    self.assertTrue(report["labels_version_checked"])
                    self.assertEqual(report["mismatches"], [])
                    self.assertIsNone(report["seconds_saved"])
                    self.assertIsNone(report["resource_change"])
                    self.assertEqual(
                        report["preflight_usb"],
                        {"scope": "whole_disk", "disks": 1, "usb_read_bytes": 512},
                    )
                    for mode, delta in zip(
                        (first, next(m for m in MODES if m != first)), (100, 200)
                    ):
                        arm = report[mode]
                        self.assertEqual(arm["device_reads"]["samples"], 2)
                        self.assertEqual(arm["resources"]["usb_read_bytes"], delta)
                        self.assertEqual(arm["end"], "claimed")
                        self.assertGreater(arm["first_preview_seconds"], 0)
                        self.assertEqual(arm["clips_loaded"], 4)
                        self.assertEqual(arm["exact_groups"], 1)
                        self.assertEqual(arm["eligible_copies"], 1)
                        self.assertEqual(arm["labeled_unique_moments"], 2)
                        self.assertEqual(
                            arm["reviewed_logical_bytes"],
                            (roots[mode] / "3-private.mp4").stat().st_size,
                        )
                        self.assertIsNone(arm["seconds_to_goal"])
                        for key in (
                            "shortfall_bytes",
                            "protected_rejections",
                            "uncredited_rejections",
                            "moments_without_full_mark",
                            "rescued",
                            "suggestions_reviewed",
                            "wrong_suggestions",
                        ):
                            self.assertEqual(arm[key], 0, key)
                    self.assertGreaterEqual(report["assisted"]["presented_suggestions"], 1)
                    raw = json.dumps(report)
                    for private in ("private.mp4", "hidden-rehearsal", "private-device", "/media/"):
                        self.assertNotIn(private, raw)
                with (
                    patch.object(
                        rehearse_review, "replay", side_effect=lambda _, p, *_args: p.click("#stop")
                    ),
                    self.assertRaisesRegex(ValueError, "Invalid or unmatched review trial"),
                ):
                    rehearse_review.rehearse(
                        self.base / "stopped", browser, self.roots, **self.options
                    )
            finally:
                browser.close()
        self.assertEqual({m: roster(self.roots[m]) for m in MODES}, before)
