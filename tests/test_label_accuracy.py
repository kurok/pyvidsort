"""The guided worksheet accepts only explicit labels for the sampled live clips."""

import io
import json
import stat
import tempfile
import unittest
from contextlib import (
    ExitStack,
    closing,
    contextmanager,
    nullcontext,
    redirect_stderr,
    redirect_stdout,
)
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from pyvidsort import catalog, library
from tools import evaluate_accuracy, label_accuracy

FLAGS = {
    "underexposure": True,
    "overexposure": False,
    "near blank": None,
    "low contrast or detail": None,
    "possible blur": None,
    "possible shake": None,
    "static or frozen": None,
}


def label(exact, picture="same-picture"):
    return {"exact": exact, "picture": picture, "flags": FLAGS.copy()}


class AnswerTests(unittest.TestCase):
    def setUp(self):
        self.freeze = label_accuracy.freeze
        self.inventory = {
            "a.mp4": {"version": "a-version", "bytes": 12},
            "b.mp4": {"version": "b-version", "bytes": 34},
            "c.mp4": {"version": "c-version", "bytes": 56},
        }

    def test_answer_order_uses_server_paths_and_keeps_an_explicit_skip_out(self):
        doc = self.freeze(
            self.inventory, ["b.mp4", "c.mp4", "a.mp4"], {"rows": [label("B"), None, label("A")]}
        )
        self.assertEqual(list(doc["clips"]), ["b.mp4", "a.mp4"])
        self.assertEqual(
            doc,
            {
                "schema": 1,
                "clips": {
                    "b.mp4": {"version": "b-version", "bytes": 34, **label("B")},
                    "a.mp4": {"version": "a-version", "bytes": 12, **label("A")},
                },
            },
        )

    def test_malformed_and_inconsistent_answers_are_refused(self):
        first = label("A")
        second = label("B")
        bad_answers = [
            None,
            {"rows": [first, second]},
            {"rows": [first, second, None], "cancelled": False},
            {"rows": [first, None, None]},
            {"rows": {"a.mp4": first, "b.mp4": second, "c.mp4": None}},
            {"rows": [first, {**second, "version": "forged"}, None]},
            {"rows": [first, {**second, "flags": []}, None]},
            {"rows": [first, {**second, "flags": {"near blank": None}}, None]},
            {"rows": [first, {**second, "flags": {**FLAGS, "near blank": 0}}, None]},
            {"rows": [first, {**second, "flags": {**FLAGS, "unknown signal": True}}, None]},
            {"rows": [first, {**second, "exact": 2}, None]},
            {"rows": [first, {**second, "picture": " "}, None]},
            {"rows": [first, label("A"), None]},  # Byte counts differ for the proposed group.
        ]
        for answer in bad_answers:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                self.freeze(self.inventory, list(self.inventory), answer)

    def test_server_paths_must_cover_selected_inventory_once(self):
        for paths in (["a.mp4", "a.mp4", "c.mp4"], ["a.mp4", "x.mp4", "c.mp4"]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.freeze(self.inventory, paths, {"rows": [label("A"), label("B"), None]})


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.command = label_accuracy
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.base = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "private-source"
        self.root.mkdir()
        for name in ("private-a.mp4", "private-b.mp4", "private-c.mp4", "private-d.mp4"):
            (self.root / name).write_text(name)
        (self.root / "private-b.LRF").write_bytes(b"synthetic preview")
        self.output = self.base / "private-labels.json"
        self.answer = {"rows": [label("B"), label("D")]}
        self.after_playback = lambda: None
        self.after_cleanup = lambda: None
        self.change_playlist = lambda clips: None
        stack.enter_context(patch("pyvidsort.cli.media_job", return_value=nullcontext()))
        stack.enter_context(patch("pyvidsort.media.tool", return_value="ffprobe fd"))
        stack.enter_context(
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []})
        )
        stack.enter_context(patch.object(self.command.observe_review, "player", self.player))
        stack.enter_context(patch.object(self.command, "trial_directory", self.trial_directory))
        self.pw = SimpleNamespace(chromium=Mock(), firefox=Mock())
        self.pw.chromium.launch.return_value = self
        spa = ModuleType("playwright.sync_api")
        spa.sync_playwright = lambda: nullcontext(self.pw)
        spa.Error = RuntimeError
        stack.enter_context(patch.dict("sys.modules", {"playwright.sync_api": spa}))

    def close(self):
        pass

    def evaluate(self, expression, data=None):
        if expression == "() => window.answer":
            return self.answer
        self.assertEqual(expression, "data => begin(data)")
        self.assertEqual(set(data), {"clips", "signals"})
        self.assertEqual(set(data["signals"]), set(FLAGS))
        self.assertEqual(
            [clip["name"] for clip in data["clips"]], ["private-b.mp4", "private-d.mp4"]
        )

    def wait_for_selector(self, selector, **options):
        self.assertEqual(selector, "#done")
        self.assertEqual(options["state"], "visible")
        self.assertEqual(options["timeout"], 3_600_000)

    @contextmanager
    def trial_directory(self, *sources):
        with tempfile.TemporaryDirectory(dir=self.base) as folder:
            yield folder
        self.assertFalse(self.output.exists())
        self.after_cleanup()

    @contextmanager
    def player(self, browser, home, volume, *, page_name):
        self.assertEqual((volume, page_name), ("Trial", "label_accuracy.html"))
        with closing(catalog.connect(home)) as index, library.connect(home) as db:
            items = sorted(library.records(index, db, {"volume": volume}), key=lambda c: c["path"])
        clips = [
            {"name": item["path"], "bytes": item["bytes"], "url": f"/media/{i}/original"}
            for i, item in enumerate(items)
        ]
        self.change_playlist(clips)
        yield self, items, clips
        self.after_playback()

    def run_command(self, output=None):
        self.command.main([str(self.root), "--output", str(output or self.output), "--limit", "2"])

    def test_output_matches_evaluator_sample_and_is_published_after_cleanup(self):
        template = self.base / "prepare.json"
        evaluate_accuracy.measure(self.root, template, create=True, limit=2)
        inventory = json.loads(template.read_text())["clips"]
        with redirect_stdout(io.StringIO()) as out:
            self.run_command()
        self.assertEqual(out.getvalue(), "Sampled clips: 2. Labeled clips: 2. Skipped clips: 0.\n")
        doc = json.loads(self.output.read_text())
        self.assertEqual(set(doc["clips"]), {"private-b.mp4", "private-d.mp4"})
        for path, clip in doc["clips"].items():
            self.assertEqual(clip["bytes"], inventory[path]["bytes"])
            self.assertEqual(clip["version"], inventory[path]["version"])
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)

    def test_cancelled_session_produces_no_worksheet(self):
        self.answer = {"cancelled": True}
        with self.assertRaises(SystemExit) as error:
            self.run_command()
        self.assertIn("canceled", str(error.exception))
        self.assertFalse(self.output.exists())

    def test_changes_to_selected_sidecar_or_unselected_file_invalidate_all_labels(self):
        for name in ("private-b.LRF", "private-a.mp4"):
            with self.subTest(name=name):
                self.after_playback = lambda name=name: (self.root / name).write_bytes(b"edited")
                with self.assertRaises(SystemExit) as error:
                    self.run_command()
                self.assertNotIn(name, str(error.exception))
                self.assertFalse(self.output.exists())

    def test_changes_during_temporary_cleanup_prevent_publication(self):
        self.after_cleanup = lambda: (self.root / "new-private-note").write_bytes(b"new entry")
        with self.assertRaises(SystemExit):
            self.run_command()
        self.assertFalse(self.output.exists())

    def test_unexpected_playback_metadata_prevents_labeling(self):
        self.change_playlist = lambda clips: clips[0].update(recommendation="private inference")
        with self.assertRaises(SystemExit) as error:
            self.run_command()
        self.assertNotIn("private inference", str(error.exception))
        self.assertFalse(self.output.exists())

    def test_failed_playback_diagnostics_do_not_disclose_session_urls(self):
        with (
            patch.object(self, "evaluate", side_effect=OSError("/media/private-session/original")),
            self.assertRaises(SystemExit) as error,
        ):
            self.run_command()
        self.assertNotIn("private-session", str(error.exception))
        self.assertFalse(self.output.exists())

    def test_unsafe_or_existing_destination_refused_before_playback(self):
        self.output.write_bytes(b"existing worksheet")
        with patch.object(self.command, "trial_directory") as scratch:
            for output in (self.output, self.root / "forbidden.json"):
                with self.subTest(output=output), self.assertRaises(SystemExit) as error:
                    self.run_command(output)
                self.assertNotIn(str(output), str(error.exception))
            scratch.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b"existing worksheet")
        self.assertFalse((self.root / "forbidden.json").exists())

    def test_redirected_destination_during_playback_is_never_used(self):
        folder = self.base / "reports"
        folder.mkdir()
        moved = self.base / "original-reports"

        def redirect():
            folder.rename(moved)
            folder.symlink_to(self.root, target_is_directory=True)

        self.after_playback = redirect
        with self.assertRaises(SystemExit):
            self.run_command(folder / "labels.json")
        self.assertFalse((self.root / "labels.json").exists())
        self.assertFalse((moved / "labels.json").exists())

    def test_check_with_firefox_stays_headless_and_saves_no_worksheet(self):
        for args in (["--check", "--browser", "firefox"], ["--browser=firefox", "--check"]):
            self.pw.firefox.reset_mock()
            with (
                self.subTest(args=args),
                patch("tools.benchmark_samples.generate") as generate,
                patch.object(
                    self.command, "trial", return_value=({"clips": [1, 2, 3]}, {}, 4)
                ) as trial,
                redirect_stdout(io.StringIO()) as out,
            ):
                self.command.main(args)
                self.pw.firefox.launch.assert_called_once_with(headless=True)
                self.pw.chromium.launch.assert_not_called()
                base, browser, root, _ = trial.call_args.args
                self.assertIs(browser, self.pw.firefox.launch.return_value)
                self.assertEqual(root, base / "generated")
                generate.assert_called_once_with(root)
                self.assertEqual(
                    out.getvalue(), "Sampled clips: 4. Labeled clips: 3. Skipped clips: 1.\n"
                )
                self.assertFalse(self.output.exists())

    def test_invalid_cli_arguments_are_redacted(self):
        for args in (
            [str(self.root), "--output", str(self.output), "--limit", "21"],
            [str(self.root), "--output", str(self.output), "--limit", "path-secret"],
            ["--check", "--limit", "16"],
            ["--check", str(self.root)],
            ["--check", "--browser", "firefox", "--output", str(self.output)],
            ["--check", "--browser", "firefox", "--limit", "16"],
            ["--check", "--browser", "firefox", str(self.root)],
            ["--check", "--browser", "path-secret"],
        ):
            with self.subTest(args=args), redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as error:
                    self.command.main(args)
                self.assertEqual(error.exception.code, 2)
                self.assertNotIn(str(self.root), err.getvalue())
                self.assertNotIn("path-secret", err.getvalue())
