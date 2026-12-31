"""Offline creator observations without any physical drive or participant."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tools import observe_lookup as lookup
from tools import trial_report


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.clips = {str(i): {"start": 5, "end": 8} for i in range(3)}
        self.answer = {"selected": "1", "elapsed": 1.5, "helped": ["filter", "thumbnail"]}

    def test_misses_and_failed_replay_stay_separate(self):
        for choice, at, delay, correct, replay, reported in (
            ("1", 5, 0.4321, True, True, 0.432),
            ("1", 7.99, None, True, True, None),
            ("1", 8, 0.23, True, False, 0.23),
            ("1", None, None, True, False, None),
            ("0", 6, 0.3456, False, False, 0.346),
            (None, None, None, False, False, None),
        ):
            with self.subTest(choice=choice, at=at, delay=delay):
                result = lookup.outcome(
                    self.clips, "1", {**self.answer, "selected": choice}, at, delay
                )
                self.assertEqual(result["correct_clip"], correct)
                self.assertEqual(result["replayed_in_range"], replay)
                self.assertEqual(result.get("replay_first_frame_seconds", "missing"), reported)
                self.assertEqual(result["offline_seconds"], 1.5)
                self.assertTrue(result["helped"]["thumbnail"])
                self.assertFalse(result["helped"]["keyword"])
                self.assertNotIn("elapsed", result)
                self.assertIs(type(result["selected"]), bool)

    def test_summary_distinguishes_lookup_outcomes(self):
        for choice, at, delay, heading in (
            (None, None, None, "No clip selected"),
            ("0", 6, 0.2, "Different clip selected"),
            ("1", None, None, "Matching clip selected, no frame observed"),
            ("1", 8, 0, "Matching clip selected, replay outside target range"),
            ("1", 5, 0, "Matching shot replayed"),
        ):
            with self.subTest(choice=choice, at=at, delay=delay):
                report = lookup.outcome(
                    self.clips, "1", {**self.answer, "selected": choice}, at, delay
                )
                self.assertEqual(lookup.summary(report).splitlines()[1], heading)

    def test_summary_uses_only_aggregate_fields_and_known_aids(self):
        report = {
            "scripted": True,
            "selected": True,
            "correct_clip": True,
            "replayed_in_range": True,
            "replay_first_frame_seconds": 0,
            "helped": {"thumbnail": True, "notes": False, "keyword": True, "private aid": True},
            "answer": {"selected": "/private/clip.mp4", "cue": "private cue"},
            "session_url": "http://localhost/#private-token",
        }
        self.assertEqual(
            lookup.summary(report).splitlines(),
            [
                "Offline lookup result (automated rehearsal)",
                "Matching shot replayed",
                "Offline lookup time · unavailable",
                "Reconnect to first observed frame · 0 seconds",
                "Selected aids · Keyword, Saved frame",
            ],
        )

    def test_invalid_replay_timing_cannot_enter_observations(self):
        for bad in (True, "0.4", -0.01, float("nan"), float("inf")):
            with self.subTest(delay=bad), self.assertRaises(ValueError):
                lookup.outcome(self.clips, "1", self.answer, 5, bad)
        with self.assertRaises(ValueError):
            lookup.outcome(self.clips, "1", self.answer, None, 0.4)

    def test_unexpected_values_cannot_enter_observations(self):
        for bad in (
            {"selected": "other"},
            {"helped": ["private"]},
            {"helped": ["filter", "filter"]},
            {"elapsed": True},
            {"elapsed": float("nan")},
            {"elapsed": 0},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lookup.outcome(self.clips, "1", {**self.answer, **bad}, None)
        clean = lookup.outcome(self.clips, "1", {**self.answer, "private": "name.mp4"}, 5)
        self.assertNotIn("name.mp4", json.dumps(clean))
        self.assertIn("replay_first_frame_seconds", clean)
        self.assertIsNone(clean["replay_first_frame_seconds"])

    def test_requires_separate_bounded_regular_files(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            files = [base / f"clip-{i}.LRF" for i in range(3)]
            for path in files:
                path.write_bytes(b"shot")
            self.assertEqual(len(lookup.inputs(files)), 3)
            link = base / "link.mp4"
            link.symlink_to(files[0])
            alias = base / "alias.mp4"
            os.link(files[0], alias)
            for invalid in (
                files[:2],
                files + [files[1]],
                files + [link],
                files + [alias],
                files * 3,
            ):
                with self.assertRaises(ValueError):
                    lookup.inputs(invalid)
            with patch.object(lookup, "LIMIT", 11), self.assertRaises(ValueError):
                lookup.inputs(files)
            sources = lookup.inputs(files)
            files[0].write_bytes(b"different")
            with self.assertRaises(OSError):
                lookup.prepare(sources, base / "copies", base / "home")
            self.assertFalse((base / "home").exists())
            self.assertEqual(files[0].read_bytes(), b"different")

    def test_offline_folder_returns_even_on_cancel(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            lookup.drive(Path(folder), False) as (root, disconnect),
        ):
            root.mkdir()
            (root / "clip.mp4").write_bytes(b"copy")
            with self.assertRaises(KeyboardInterrupt), disconnect():
                self.assertFalse(root.exists())
                raise KeyboardInterrupt()
            self.assertEqual((root / "clip.mp4").read_bytes(), b"copy")

    def test_scripted_lookup_uses_the_unique_rendered_match(self):
        for preview_on_select in (False, True):
            with self.subTest(preview_on_select=preview_on_select):
                page = MagicMock()
                page.locator.return_value.inner_text.return_value = "Keyword “longer” · about 8 s"
                page.locator.return_value.count.return_value = 3
                with patch.object(
                    lookup, "read_saved_match", side_effect=[False, True, False, True]
                ) as read:
                    lookup.scripted_lookup(page, 3, preview_on_select=preview_on_select)
                page.fill.assert_called_once_with("#filterTags", "longer")
                self.assertEqual([call.args[1] for call in read.call_args_list], [0, 1, 2, 1])
                self.assertTrue(
                    all(
                        call.kwargs["preview_on_select"] is preview_on_select
                        for call in read.call_args_list
                    )
                )
                self.assertIn(
                    ("#confirmLookup",), [call.args for call in page.click.call_args_list]
                )

    def test_scripted_lookup_rejects_unverified_matches(self):
        for frames in ([False, False], [True, True], [True, None], [False, True, False]):
            with self.subTest(frames=frames):
                page = MagicMock()
                page.locator.return_value.inner_text.return_value = "Keyword “shorter” · about 8 s"
                page.locator.return_value.count.return_value = 2
                with (
                    patch.object(lookup, "read_saved_match", side_effect=frames),
                    self.assertRaises(ValueError),
                ):
                    lookup.scripted_lookup(page, 2)
                self.assertNotIn(
                    ("#confirmLookup",), [call.args for call in page.click.call_args_list]
                )

    def test_scripted_lookup_requires_every_filtered_result(self):
        page = MagicMock()
        page.locator.return_value.inner_text.return_value = "Keyword “longer” · about 8 s"
        page.locator.return_value.count.return_value = 1
        with (
            patch.object(lookup, "read_saved_match", return_value=True),
            self.assertRaises(ValueError),
        ):
            lookup.scripted_lookup(page, 2)

    @contextmanager
    def report_session(self, *options, pw=None):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            clips = base / "private-shots"
            clips.mkdir()
            files = [clips / f"private-{i}.LRF" for i in range(3)]
            for path in files:
                path.write_bytes(b"shot")
            output = base / "private-report.json"
            stdout, stderr = io.StringIO(), io.StringIO()
            if pw is None:
                pw = MagicMock()
            playwright = SimpleNamespace(
                sync_playwright=lambda: nullcontext(pw), Error=RuntimeError
            )
            with (
                patch(
                    "sys.argv",
                    ["observe_lookup", *options, "--report", str(output), *map(str, files)],
                ),
                patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                patch.object(
                    lookup, "trial", return_value={"scripted": False, "selected": False}
                ) as run,
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                yield output, run, stdout, stderr

    def test_private_report_keeps_a_completed_miss(self):
        with self.report_session() as (output, run, stdout, _):
            lookup.main()
            self.assertEqual(json.loads(output.read_text()), run.return_value)
            self.assertEqual(output.read_text(), stdout.getvalue())
            self.assertEqual(output.stat().st_mode & 0o077, 0)

    def test_summary_is_opt_in_and_does_not_change_json(self):
        for options in ((), ("--summary",)):
            with (
                self.subTest(options=options),
                self.report_session(*options) as (output, run, stdout, stderr),
            ):
                run.return_value = {
                    "scripted": False,
                    **lookup.outcome(self.clips, "1", {**self.answer, "selected": None}, None),
                }
                lookup.main()
                expected_json = json.dumps(run.return_value, indent=2, allow_nan=False) + "\n"
                self.assertEqual(stdout.getvalue(), expected_json)
                self.assertEqual(output.read_text(), expected_json)
                if options:
                    self.assertEqual(
                        stderr.getvalue().splitlines(),
                        [
                            "Offline lookup result",
                            "No clip selected",
                            "Offline lookup time · 1.5 seconds",
                            "Reconnect to first observed frame · unavailable",
                            "Selected aids · Filters, Saved frame",
                        ],
                    )
                else:
                    self.assertEqual(stderr.getvalue(), "")

    def test_preview_on_select_is_opt_in(self):
        for options in ((), ("--preview-on-select",)):
            with self.subTest(options=options), self.report_session(*options) as (_, run, _, _):
                lookup.main()
                self.assertIs(run.call_args.kwargs["preview_on_select"], bool(options))

    def test_show_progress_is_opt_in(self):
        for options in ((), ("--show-progress", "--preview-on-select")):
            with self.subTest(options=options), self.report_session(*options) as (_, run, _, _):
                lookup.main()
                self.assertIs(run.call_args.kwargs["show_progress"], bool(options))

    def test_browser_selection_preserves_chrome_override_for_chromium(self):
        for options in ((), ("--browser", "chromium"), ("--browser", "firefox")):
            pw = MagicMock()
            with (
                self.subTest(options=options),
                self.report_session(*options, pw=pw) as (_, run, stdout, _),
                patch.dict(os.environ, CHROME_PATH="/private/chrome"),
            ):
                lookup.main()
                if options == ("--browser", "firefox"):
                    pw.firefox.launch.assert_called_once_with(headless=False)
                    pw.chromium.launch.assert_not_called()
                    self.assertIs(run.call_args.args[1], pw.firefox.launch.return_value)
                    self.assertNotIn("/private/chrome", stdout.getvalue())
                else:
                    pw.chromium.launch.assert_called_once_with(
                        headless=False, executable_path="/private/chrome"
                    )
                    pw.firefox.launch.assert_not_called()

    def test_missing_firefox_suggests_install_without_revealing_paths(self):
        pw = MagicMock()
        pw.firefox.launch.side_effect = RuntimeError("Executable doesn't exist at /private/browser")
        with self.report_session("--browser", "firefox", pw=pw) as (output, run, stdout, _):
            with self.assertRaises(SystemExit) as error:
                lookup.main()
            self.assertIn("python -m playwright install firefox", str(error.exception))
            self.assertNotIn("/private/browser", str(error.exception))
            self.assertFalse(output.exists())
            self.assertEqual(stdout.getvalue(), "")
            pw.chromium.launch.assert_not_called()
            run.assert_not_called()

    def test_firefox_startup_failure_keeps_launch_details_private(self):
        for message, advice in (
            ("Could not find profile folder.", "temporary profile"),
            ("Browser exited early.", "Check the Playwright-managed Firefox installation"),
        ):
            pw = MagicMock()
            pw.firefox.launch.side_effect = RuntimeError(f"{message} /private/launch-details")
            with (
                self.subTest(message=message),
                self.report_session("--browser", "firefox", pw=pw) as (output, run, stdout, _),
            ):
                with self.assertRaises(SystemExit) as error:
                    lookup.main()
                self.assertIn(advice, str(error.exception))
                self.assertIn("--browser chromium", str(error.exception))
                self.assertNotIn("install firefox", str(error.exception))
                self.assertNotIn("/private/launch-details", str(error.exception))
                self.assertFalse(output.exists())
                self.assertEqual(stdout.getvalue(), "")
                pw.chromium.launch.assert_not_called()
                run.assert_not_called()

    def test_unsafe_report_path_stops_before_trial(self):
        for location in ("existing", "media", "checkout"):
            with self.subTest(location=location), self.report_session() as (output, run, _, err):
                if location == "existing":
                    output.write_text("keep")
                elif location == "media":
                    output = output.parent / "private-shots" / output.name
                else:
                    output = Path(__file__).parent / output.name
                with (
                    patch("sys.argv", ["observe_lookup", "--report", str(output), *sys.argv[3:]]),
                    self.assertRaises(SystemExit),
                ):
                    lookup.main()
                run.assert_not_called()
                self.assertNotIn("private-", err.getvalue())
                if location == "existing":
                    self.assertEqual(output.read_text(), "keep")
                else:
                    self.assertFalse(output.exists())

    def test_late_collision_keeps_both_the_other_file_and_stdout(self):
        with self.report_session("--summary") as (output, run, stdout, stderr):

            def collision(*args, **kwargs):
                output.write_text("keep")
                return run.return_value

            run.side_effect = collision
            with self.assertRaisesRegex(SystemExit, "stdout"):
                lookup.main()
            self.assertEqual(output.read_text(), "keep")
            self.assertEqual(json.loads(stdout.getvalue()), run.return_value)
            self.assertEqual(stderr.getvalue(), "")

    def test_redirected_clip_folder_cannot_receive_the_report(self):
        with self.report_session() as (output, run, stdout, _):
            base = output.parent
            alias = base / "alias"
            alias.symlink_to(base / "private-shots", target_is_directory=True)
            files = [alias / Path(name).name for name in sys.argv[3:]]
            for path in files:
                (base / path.name).write_bytes(b"other shot")
            original = trial_report.destination

            @contextmanager
            def redirect(*args):
                with original(*args) as publish:
                    alias.unlink()
                    alias.symlink_to(base, target_is_directory=True)
                    yield publish

            with (
                patch("sys.argv", ["observe_lookup", "--report", str(output), *map(str, files)]),
                patch.object(trial_report, "destination", redirect),
                self.assertRaisesRegex(SystemExit, "stdout"),
            ):
                lookup.main()
            self.assertFalse(output.exists())
            self.assertEqual(json.loads(stdout.getvalue()), run.return_value)

    def test_no_report_for_cancelled_trial(self):
        with self.report_session("--summary") as (output, run, stdout, stderr):
            run.side_effect = RuntimeError("private-name")
            with self.assertRaisesRegex(SystemExit, "No result"):
                lookup.main()
            self.assertFalse(output.exists())
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(stderr.getvalue(), "")

    def test_preserves_attached_image_even_when_mountpoint_is_offline(self):
        for failure in ("attach", "remount"):
            with self.subTest(failure=failure):
                self.check_preserved_image(failure)

    def check_preserved_image(self, failure):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "trial"
            base.mkdir()
            backing_file = base / "APFS.dmg"
            playwright = SimpleNamespace(sync_playwright=MagicMock())
            image = SimpleNamespace(
                name="test",
                path=backing_file,
                mount=base / "APFS",
                attached=False,
                create=backing_file.touch,
            )

            def attach():
                image.attached = True
                if failure == "attach":
                    raise RuntimeError("attach left the device without a verified mount")

            @contextmanager
            def offline():
                yield
                raise RuntimeError("remount failed")

            def exercise(
                folder, browser, sources, apfs, scripted, *, image, preview_on_select, show_progress
            ):
                with lookup.drive(folder, apfs, image=image) as (_, disconnect), disconnect():
                    pass

            image.attach = attach
            image.offline = offline
            image.detach = MagicMock(side_effect=RuntimeError("offline"))
            macos = SimpleNamespace(Image=MagicMock(return_value=image), command=MagicMock())
            with (
                patch("sys.argv", ["observe_lookup", "--check", "--apfs"]),
                patch.dict(
                    "sys.modules",
                    {"playwright.sync_api": playwright, "tools.benchmark_macos": macos},
                ),
                patch("sys.platform", "darwin"),
                patch.object(lookup.tempfile, "mkdtemp", return_value=str(base)),
                patch.object(lookup, "generate"),
                patch.object(lookup, "inputs"),
                patch.object(lookup, "trial", side_effect=exercise),
                patch.object(Path, "is_mount", return_value=False),
                self.assertRaisesRegex(SystemExit, "detachment unverified"),
            ):
                lookup.main()

            image.detach.assert_called_once_with()
            self.assertTrue(backing_file.exists())

    @patch("sys.argv", ["observe_lookup", "--check", "some.mp4"])
    def test_check_mode_never_accepts_a_private_file(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as exc:
            lookup.main()
        self.assertEqual(exc.exception.code, 2)
