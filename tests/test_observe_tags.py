"""Private trial checks. Every label and decision in this file is synthetic."""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tests.test_auto_scores import PAIR, routed_reports
from tests.test_batch import spelled
from tools import observe_tags as trial


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.copies = self.base / "copies"
        self.copies.mkdir()
        self.files = []
        for index in range(3):
            path = self.base / f"private-{index}.LRF"
            path.write_bytes(bytes([index + 1]))
            self.files.append(path)
        self.copies = self.copies / "clips"
        trial.copy_clips(trial.inputs(self.files), self.copies)
        self.before = trial.fingerprints(self.copies)
        self.export = {
            "rows": [
                {"path": name, "keywords": ["Café"] if i == 0 else [], "id": "hidden"}
                for i, name in enumerate(self.before)
            ]
        }
        self.truth = trial.make_reference(self.export, self.before)

    def test_private_worksheet_is_exclusive_and_tied_to_bytes_and_order(self):
        output = self.base / "key.json"
        trial.save_reference(output, self.truth)
        self.assertEqual(output.stat().st_mode & 0o077, 0)
        self.assertNotIn("private-", output.read_text())
        self.assertNotIn("hidden", output.read_text())
        with self.assertRaises(FileExistsError):
            trial.save_reference(output, {})
        labels = trial.validate_reference(json.loads(output.read_text()), self.before)
        self.assertEqual(list(labels.values()), [{"café"}, set(), set()])
        for wrong in [self.files[::-1], self.files]:
            if wrong == self.files:
                wrong[1].write_bytes(b"z")
            root = self.base / ("second" if wrong == self.files else "reordered")
            trial.copy_clips(trial.inputs(wrong), root)
            with patch.object(trial, "review") as reviewed, self.assertRaises(ValueError):
                trial.compare(
                    None, root, self.truth, trial.fingerprints(root), "gemma4", "manual", False
                )
            reviewed.assert_not_called()

    def test_missing_labels_and_empty_reference_rejected(self):
        first = next(iter(self.truth["clips"].values()))
        for value in [[], [None], "private"]:
            first["tags"] = value
            with self.assertRaises(ValueError):
                trial.validate_reference(self.truth, self.before)
        first["tags"] = ["coast"]
        self.truth["clips"].popitem()
        with self.assertRaises(ValueError):
            trial.validate_reference(self.truth, self.before)

    def test_abort_or_source_change_cannot_create_a_worksheet(self):
        args = SimpleNamespace(check=False, label=self.base / "key.json")
        for changed in (False, True):
            base = self.base / str(changed)
            base.mkdir()

            def interrupted(*args, changed=changed):
                if not changed:
                    raise RuntimeError("window closed")
                self.files[0].write_bytes(b"changed")
                return self.export, {}, None

            with (
                patch.object(trial, "review", interrupted),
                self.assertRaises((RuntimeError, ValueError)),
            ):
                trial.trial(base, None, trial.inputs(self.files), args)
            self.assertFalse(args.label.exists())

    def test_duplicate_contents_are_rejected_before_review(self):
        self.files[1].write_bytes(self.files[0].read_bytes())
        args = SimpleNamespace(check=False, label=self.base / "key.json")
        with patch.object(trial, "review") as reviewed, self.assertRaises(ValueError):
            trial.trial(self.base, None, trial.inputs(self.files), args)
        reviewed.assert_not_called()
        self.assertFalse(args.label.exists())

    def test_duplicate_reference_fingerprints_are_rejected(self):
        names = list(self.before)
        self.before[names[1]] = self.before[names[0]]
        self.truth["clips"][names[1]]["sha256"] = self.before[names[1]]
        with self.assertRaises(ValueError):
            trial.validate_reference(self.truth, self.before)

    def test_verify_labels_reports_only_clip_count_and_source_changes(self):
        worksheet = self.base / "private-key.json"
        trial.save_reference(worksheet, self.truth)
        before = {path: path.read_bytes() for path in self.base.rglob("*") if path.is_file()}
        with (
            patch(
                "sys.argv",
                ["observe_tags", "--verify-labels", str(worksheet), *map(str, self.files)],
            ),
            patch.dict("sys.modules", {"playwright.sync_api": None}),
            patch.object(trial.tempfile, "TemporaryDirectory", side_effect=AssertionError),
            patch.object(trial, "invoke", side_effect=AssertionError),
            redirect_stdout(io.StringIO()) as out,
        ):
            trial.main()
        self.assertEqual(json.loads(out.getvalue()), {"verified_clips": 3, "source_changes": 0})
        self.assertEqual(
            {path: path.read_bytes() for path in self.base.rglob("*") if path.is_file()}, before
        )

    def test_coverage_counts_normalized_terms_and_indistinguishable_clips(self):
        for index in (3, 4):
            path = self.base / f"private-{index}.LRF"
            path.write_bytes(bytes([index + 1]))
            self.files.append(path)
        copies = self.base / "coverage-copies"
        trial.copy_clips(trial.inputs(self.files), copies)
        fingerprints = trial.fingerprints(copies)
        for case, terms, expected in (
            (
                "all_labeled",
                [
                    ["Café", "CAFE\u0301", "Forest", "River", "Rocks"],
                    ["forest", "river"],
                    ["RIVER", "Trail"],
                    ["FOREST", "RIVER"],
                    ["River"],
                ],
                {
                    "labeled_clips": 5,
                    "empty_clips": 0,
                    "distinct_terms": 5,
                    "clip_term_pairs": 11,
                    "singleton_terms": 3,
                    "shared_terms": 1,
                    "ubiquitous_terms": 1,
                    "clips_with_unique_term": 2,
                    "clips_with_duplicate_term_sets": 2,
                },
            ),
            (
                "with_empty",
                [["Coast", "River"], ["RIVER", "COAST"], ["Bay", "river"], [], []],
                {
                    "labeled_clips": 3,
                    "empty_clips": 2,
                    "distinct_terms": 3,
                    "clip_term_pairs": 6,
                    "singleton_terms": 1,
                    "shared_terms": 2,
                    "ubiquitous_terms": 0,
                    "clips_with_unique_term": 1,
                    "clips_with_duplicate_term_sets": 4,
                },
            ),
        ):
            export = {
                "rows": [
                    {"path": name, "keywords": words} for name, words in zip(fingerprints, terms)
                ]
            }
            worksheet = self.base / f"private-{case}.json"
            trial.save_reference(worksheet, trial.make_reference(export, fingerprints))
            with (
                self.subTest(case=case),
                patch(
                    "sys.argv",
                    [
                        "observe_tags",
                        "--verify-labels",
                        str(worksheet),
                        "--coverage",
                        *map(str, self.files),
                    ],
                ),
                patch.object(trial, "_run_trial", side_effect=AssertionError),
                patch.object(trial, "read_report", wraps=trial.read_report) as read_report,
                patch.object(trial.media, "open_checked", wraps=trial.media.open_checked) as opened,
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
            ):
                trial.main()
                self.assertEqual(
                    json.loads(out.getvalue()),
                    {"verified_clips": 5, "source_changes": 0, "coverage": expected},
                )
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(opened.call_count, len(self.files))
                read_report.assert_called_once_with(worksheet)

    def test_coverage_requires_verify_labels(self):
        for options in (
            ["--label", "private-key", "private.mp4"],
            ["--compare", "private-key", "--model", "gemma4", "--first", "manual", "private.mp4"],
            ["--manual-only", "private-key", "private.mp4"],
            ["--check", "--model", "gemma4", "--first", "manual"],
        ):
            with (
                self.subTest(options=options),
                patch("sys.argv", ["observe_tags", "--coverage", *options]),
                patch.object(trial, "_run_trial", side_effect=AssertionError),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as failure,
            ):
                trial.main()
            self.assertEqual(failure.exception.code, 2)
            self.assertIn("--coverage requires --verify-labels.", err.getvalue())
            self.assertNotIn("private", err.getvalue())
            self.assertEqual(out.getvalue(), "")

    def test_verify_labels_rejects_invalid_worksheets_and_clips_privately(self):
        worksheet = self.base / "private-key.json"
        trial.save_reference(worksheet, self.truth)
        changed, duplicate = (
            self.base / f"private-{name}.LRF" for name in ("changed", "duplicate")
        )
        changed.write_bytes(b"z")
        duplicate.write_bytes(self.files[0].read_bytes())
        malformed = self.base / "private-malformed.json"
        malformed.write_text('{"clips": "private-value"}')
        for answers, files in (
            (worksheet, self.files[::-1]),
            (worksheet, [*self.files[:2], changed]),
            (worksheet, [*self.files[:2], duplicate]),
            (worksheet, self.files[:2]),
            (malformed, self.files),
        ):
            with (
                self.subTest(answers=answers.name, files=files),
                patch(
                    "sys.argv", ["observe_tags", "--verify-labels", str(answers), *map(str, files)]
                ),
                redirect_stderr(io.StringIO()) as err,
                redirect_stdout(io.StringIO()) as out,
                self.assertRaisesRegex(SystemExit, "No result") as failure,
            ):
                trial.main()
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue(), "")
            self.assertNotIn("private-", str(failure.exception))

    def test_verify_labels_rechecks_source_stamps_before_printing_coverage(self):
        worksheet = self.base / "private-key.json"
        trial.save_reference(worksheet, self.truth)

        def edit_after_hashing(*args):
            self.files[0].write_bytes(b"changed")
            return self.truth

        with (
            patch(
                "sys.argv",
                [
                    "observe_tags",
                    "--verify-labels",
                    str(worksheet),
                    "--coverage",
                    *map(str, self.files),
                ],
            ),
            patch.object(trial, "read_report", side_effect=edit_after_hashing),
            redirect_stdout(io.StringIO()) as out,
            self.assertRaisesRegex(SystemExit, "No result"),
        ):
            trial.main()
        self.assertEqual(out.getvalue(), "")

    def test_offline_search_rejects_wrong_paths_or_online_results(self):
        for row in self.export["rows"]:
            row["ranges"] = []
        labels = trial.validate_reference(self.truth, self.before)
        for row in [
            {"online": True, "path": "Shot-01.mp4"},
            {"online": False, "path": "Shot-03.mp4"},
        ]:
            with (
                patch.object(trial, "invoke", return_value={"items": [row]}),
                self.assertRaises(ValueError),
            ):
                trial.retrievals(None, labels, self.export)

    def test_manual_only_excludes_other_modes_and_comparison_options(self):
        for options, diagnostic in (
            (["--check"], "Check the required arguments"),
            (["--label", "secret-key"], "Check the required arguments"),
            (["--compare", "secret-key"], "Check the required arguments"),
            (["--verify-labels", "secret-key"], "Check the required arguments"),
            (["--model", "gemma4"], "without a model"),
            (["--first", "manual"], "review order"),
            (["--auto-policy", "clip-terrain-v4"], "routing policy"),
        ):
            with (
                self.subTest(options=options),
                patch(
                    "sys.argv",
                    ["observe_tags", "--manual-only", "secret-key", *options, "secret.mp4"],
                ),
                patch.object(trial, "_run_trial", side_effect=AssertionError),
                redirect_stderr(io.StringIO()) as err,
                redirect_stdout(io.StringIO()) as out,
                self.assertRaises(SystemExit) as failure,
            ):
                trial.main()
            self.assertEqual(failure.exception.code, 2)
            self.assertIn(diagnostic, err.getvalue())
            self.assertNotIn("secret", err.getvalue())
            self.assertEqual(out.getvalue(), "")

    def test_manual_only_validates_content_and_order_before_review(self):
        worksheet = self.base / "private-key.json"
        trial.save_reference(worksheet, self.truth)
        changed = self.base / "private-changed.LRF"
        changed.write_bytes(b"z")
        duplicate = self.base / "private-duplicate.LRF"
        duplicate.write_bytes(self.files[0].read_bytes())
        malformed = self.base / "private-malformed.json"
        malformed.write_text('{"clips": "private-value"}')
        playwright = SimpleNamespace(sync_playwright=MagicMock())
        for answers, files in (
            (worksheet, self.files[::-1]),
            (worksheet, [*self.files[:2], changed]),
            (worksheet, [*self.files[:2], duplicate]),
            (worksheet, self.files[:2]),
            (malformed, self.files),
        ):
            with (
                self.subTest(answers=answers.name, files=files),
                patch(
                    "sys.argv", ["observe_tags", "--manual-only", str(answers), *map(str, files)]
                ),
                patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                patch.object(trial, "review", side_effect=AssertionError) as reviewed,
                redirect_stderr(io.StringIO()) as err,
                redirect_stdout(io.StringIO()) as out,
                self.assertRaisesRegex(SystemExit, "No result") as failure,
            ):
                trial.main()
            reviewed.assert_not_called()
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue(), "")
            self.assertNotIn("private-", str(failure.exception))

    def test_manual_only_scores_one_guided_pass_and_writes_private_aggregate(self):
        worksheet = self.base / "key.json"
        self.truth["clips"]["Shot-02.mp4"]["tags"] = ["Coast"]
        trial.save_reference(worksheet, self.truth)
        self.export.update(schema=1, kind="tags")
        for index, row in enumerate(self.export["rows"]):
            row.update(id=f"{index:032x}", volume="Trial", bytes=1, ranges=[])
            row["sha256"] = self.before[row["path"]]
        stats = {
            "peak_rss_bytes": 100,
            "samples": 1,
            "missed_samples": 0,
            "interval_ms": 250,
            "scope": "process_tree",
        }
        reviewed = []
        searches = []

        def budget(home):
            self.assertFalse((home.parent / "numbered").exists())
            self.assertEqual(searches, [])
            timer = MagicMock()

            def metrics():
                self.assertCountEqual(searches, ["--tag=café", "--tag=coast"])
                return {"elapsed_seconds": 0.004, "cpu_seconds": 0, "peak_rss_bytes": 900}

            timer.metrics.side_effect = metrics
            return timer

        def review(_browser, root, home, stage, model, count, scripted, *, sample_memory=False):
            reviewed.append((stage, model, count, scripted, sample_memory))
            self.assertEqual(home, root.parent / "manual")
            self.assertEqual(sorted(p.name for p in root.iterdir()), list(self.before))
            usage = {"elapsed_seconds": 4, "cpu_seconds": 1, "work_bytes": 2, "peak_rss_bytes": 3}
            if sample_memory:
                usage["sampled_memory"] = stats
            return self.export, usage, None

        def invoke(home, *options):
            self.assertFalse((home.parent / "numbered").exists())
            self.assertEqual(options[:2], ("find", "--offline-only"))
            searches.append(options[2])
            matches = {
                ("--tag=café",): [{"online": False, "path": "Shot-01.mp4"}],
                ("--tag=coast",): [],
            }
            return {"items": matches[options[2:]]}

        playwright = SimpleNamespace(sync_playwright=MagicMock())
        with tempfile.TemporaryDirectory() as outputs:
            cases = (
                (False, False, False),
                (False, True, False),
                (True, True, False),
                (True, True, True),
            )
            for sample, summary, measure in cases:
                searches.clear()
                destination = Path(outputs) / f"report-{sample}-{summary}-{measure}.json"
                options = ["--summary"] if summary else []
                if sample:
                    options.append("--sample-memory")
                if measure:
                    options.append("--measure-search")
                with (
                    self.subTest(sample=sample, summary=summary, measure=measure),
                    patch(
                        "sys.argv",
                        [
                            "observe_tags",
                            "--manual-only",
                            str(worksheet),
                            "--report",
                            str(destination),
                            *options,
                            *map(str, self.files),
                        ],
                    ),
                    patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                    patch.object(trial, "review", review),
                    patch.object(trial, "invoke", invoke),
                    patch.object(trial, "Budget", side_effect=budget) as started,
                    patch.object(trial, "require_sampler"),
                    patch.object(trial, "inference", side_effect=AssertionError),
                    redirect_stdout(io.StringIO()) as out,
                    redirect_stderr(io.StringIO()) as err,
                ):
                    trial.main()
                self.assertEqual(started.call_count, int(measure))
                self.assertCountEqual(searches, ["--tag=café", "--tag=coast"])
                manual = {
                    "elapsed_seconds": 4,
                    "reference_hash_matches": 3,
                    "correct": 1,
                    "wrong": 0,
                    "missed": 1,
                    "precision": 1.0,
                    "recall": 0.5,
                    "f1": 2 / 3,
                    "queries": 2,
                    "exact_retrievals": 1,
                    "whole_clip_exact_retrievals": 1,
                    "retrieval_errors": {
                        "missing_only": 1,
                        "extra_only": 0,
                        "mixed": 0,
                        "missing_matches": 1,
                        "extra_matches": 0,
                    },
                    "range_retrieval": {
                        "recovered_matches": 0,
                        "extra_matches": 0,
                        "gained_exact": 0,
                        "lost_exact": 0,
                    },
                    "offline_exact_retrievals": 1,
                    "cpu_seconds": 1,
                    "work_bytes": 2,
                }
                if sample:
                    manual["sampled_memory"] = stats
                if measure:
                    manual["offline_search_cost"] = {
                        "queries": 2,
                        "elapsed_seconds": 0.004,
                        "cpu_seconds": 0,
                    }
                expected = {
                    "scripted": False,
                    "clips": 3,
                    "manual": manual,
                    "session_peak_rss_bytes": 3,
                    "source_changes": 0,
                }
                self.assertEqual(json.loads(out.getvalue()), expected)
                self.assertEqual(json.loads(destination.read_text()), expected)
                self.assertEqual(destination.stat().st_mode & 0o077, 0)
                if summary:
                    peak = "100 bytes" if sample else "not sampled"
                    search_cost = (
                        "  Offline search cost · 2 queries · 0.0040 s elapsed · 0.0000 s CPU\n"
                        if measure
                        else ""
                    )
                    self.assertEqual(
                        err.getvalue(),
                        "Manual whole-clip tags · 1 correct, 0 wrong, 1 missed\n"
                        "  Precision 100.0% · Recall 50.0% · F1 66.7%\n"
                        "  Offline searches · 1/2 exact · Missing matches 1 · Extra matches 0\n"
                        f"{search_cost}"
                        "  Saved ranges vs. whole-clip only · 0 matches recovered, 0 extra"
                        " · 0 exact searches gained, 0 lost\n"
                        "  Cost · 4.0000 s elapsed · 1.0000 s CPU · Work 2 bytes"
                        f" · Sampled peak RSS {peak}\n",
                    )
                else:
                    self.assertEqual(err.getvalue(), "")
        self.assertEqual(
            reviewed,
            [("manual", None, 3, False, False)] * 2 + [("manual", None, 3, False, True)] * 2,
        )
        self.assertEqual([path.read_bytes() for path in self.files], [b"\x01", b"\x02", b"\x03"])

    def test_manual_only_rejects_inconsistent_offline_search_and_changed_media(self):
        worksheet = self.base / "key.json"
        trial.save_reference(worksheet, self.truth)
        self.export.update(schema=1, kind="tags")
        for index, row in enumerate(self.export["rows"]):
            row.update(id=f"{index:032x}", volume="Trial", bytes=1, ranges=[])
        args = SimpleNamespace(check=False, label=None, manual_only=worksheet)

        for failure in ("search", "score", "copies", "sources"):
            base = self.base / f"trial-{failure}"
            base.mkdir()
            item = {"online": False, "path": "Shot-01.mp4"}

            def review(_browser, root, *args, failure=failure, **kwargs):
                if failure == "sources":
                    self.files[0].write_bytes(b"changed")
                if failure == "copies":
                    (root / "Shot-01.mp4").write_bytes(b"changed")
                usage = {
                    "elapsed_seconds": 4,
                    "cpu_seconds": 1,
                    "work_bytes": 2,
                    "peak_rss_bytes": 3,
                }
                return self.export, usage, None

            retrieve = (
                patch.object(trial, "retrievals", return_value=0)
                if failure == "score"
                else nullcontext()
            )
            if failure == "search":
                item["path"] = "Shot-02.mp4"
            with (
                self.subTest(failure=failure),
                patch.object(trial, "review", review),
                patch.object(trial, "invoke", return_value={"items": [item]}),
                retrieve,
                self.assertRaises(ValueError),
            ):
                trial.trial(base, None, trial.inputs(self.files), args)
            self.assertTrue((base / "numbered").is_dir())
            self.assertFalse((base / "away").exists())

    def test_cli_keeps_check_labeling_and_model_use_separate(self):
        for args in [
            ["--check", "--model", "gemma4", "--first", "manual", "secret.mp4"],
            ["--label", "key", "--model", "gemma4", "secret.mp4"],
            ["--compare", "key", "--first", "manual", "secret.mp4"],
            ["--check", "--model", "gemma4"],
            ["--auto-policy", "clip-evidence-v3"],
            [
                "--check",
                "--model",
                "gemma4-auto",
                "--first",
                "manual",
                "--auto-policy",
                "secret-policy",
            ],
            ["--label", "key", "--model", "secret-model", "secret.mp4"],
            ["--secret-option"],
            ["--verify-labels", "key", "--model", "gemma4", "secret.mp4"],
            ["--verify-labels", "key", "--first", "manual", "secret.mp4"],
            ["--verify-labels", "key", "--auto-policy", "clip-terrain-v4", "secret.mp4"],
            ["--verify-labels", "key", "--label", "secret-key", "secret.mp4"],
            ["--verify-labels", "key", "--compare", "secret-key", "secret.mp4"],
            ["--verify-labels", "key", "--check"],
        ]:
            with (
                patch("sys.argv", ["observe_tags", *args]),
                patch.object(trial, "trial") as started,
                redirect_stderr(io.StringIO()) as err,
                redirect_stdout(io.StringIO()) as out,
                self.assertRaises(SystemExit),
            ):
                trial.main()
            started.assert_not_called()
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn("secret", err.getvalue())

    def test_cli_rejects_auto_policy_without_an_auto_model(self):
        for options, diagnostic in (
            (["--label", "key", "secret.mp4"], "Label independently"),
            (["--check", "--model", "gemma4", "--first", "manual"], "requires --model"),
            (
                ["--compare", "key", "--model", "gemma4-fast", "--first", "manual", "secret.mp4"],
                "requires --model",
            ),
        ):
            with (
                self.subTest(options=options),
                patch("sys.argv", ["observe_tags", *options, "--auto-policy", "clip-terrain-v4"]),
                patch.object(trial, "trial") as started,
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as failure,
            ):
                trial.main()
            started.assert_not_called()
            self.assertEqual(failure.exception.code, 2)
            self.assertIn(diagnostic, err.getvalue())
            self.assertNotIn("secret", err.getvalue())

    def test_cli_rejects_memory_sampling_in_reference_modes(self):
        for mode in ("--label", "--verify-labels"):
            with (
                self.subTest(mode=mode),
                patch("sys.argv", ["observe_tags", mode, "private-key", "--sample-memory", "clip"]),
                patch.object(trial, "require_sampler") as preflight,
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as failure,
            ):
                trial.main()
            self.assertEqual(failure.exception.code, 2)
            self.assertIn("--sample-memory requires", err.getvalue())
            self.assertNotIn("private-key", err.getvalue())
            preflight.assert_not_called()

    def test_cli_checks_memory_sampler_before_creating_trial_files(self):
        args = [
            "observe_tags",
            "--check",
            "--model",
            "gemma4-fast",
            "--first",
            "manual",
            "--sample-memory",
        ]
        with (
            patch("sys.argv", args),
            patch.dict("sys.modules", {"playwright.sync_api": None}),
            patch.object(trial, "require_sampler", side_effect=SystemExit("sampler unavailable")),
            patch.object(trial.tempfile, "TemporaryDirectory", side_effect=AssertionError),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(SystemExit, "sampler unavailable"),
        ):
            trial.main()
        self.assertEqual(out.getvalue(), "")

    def test_memory_samples_cover_each_timed_review_including_assisted_inference(self):
        events = []
        report, decisions = routed_reports(*PAIR)
        for index, row in enumerate(self.export["rows"]):
            row.update(id=str(index), revision=0, ranges=[])
        browser = MagicMock()
        page = browser.new_page.return_value

        def evaluate(script, stage=None):
            if stage is None:
                return {"0": 0, "1": 0, "2": 0}
            events.append("review " + stage.lower())

        page.evaluate.side_effect = evaluate
        worksheet = self.base / "key.json"
        trial.save_reference(worksheet, self.truth)

        @contextmanager
        def observe(enabled):
            if not enabled:
                yield None
                return
            events.append("sample start")
            start = len(events)
            collected = {}
            yield collected
            assisted = "inference" in events[start:]
            events.append("sample stop")
            collected.update(
                peak_rss_bytes=987 if assisted else None,
                samples=int(assisted),
                missed_samples=int(not assisted),
                interval_ms=250,
                scope="process_tree",
            )

        def invoke(home, command, *args):
            if command == "suggestions":
                return decisions
            events.append("export " + home.name)
            args[-1].write_text(json.dumps(self.export))

        def prepare(root, home, count):
            home.mkdir()
            events.append("prepare " + home.name)

        def infer(*args, **kwargs):
            events.append("inference")
            return report

        def retrieve(home, *args):
            events.append("lookup " + home.name)
            return 1

        for check in (True, False):
            events.clear()
            destination = self.base / str(check)
            destination.mkdir()
            args = SimpleNamespace(
                check=check,
                label=None,
                compare=worksheet,
                model=trial.routing.AUTO,
                first="manual",
                sample_memory=True,
            )
            score = {
                "manual": {"exact_retrievals": 1},
                "assisted": {"exact_retrievals": 1},
                "model_proposals": {"precision": 1, "recall": 1, "f1": 1},
            }
            with (
                self.subTest(check=check),
                patch.object(trial, "observe_memory", observe),
                patch.object(trial, "initialize", prepare),
                patch.object(trial, "Server"),
                patch.object(trial, "begin"),
                patch.object(trial, "rehearse"),
                patch.object(trial, "inference", infer),
                patch.object(trial, "invoke", invoke),
                patch.object(trial, "score", return_value=score),
                patch.object(trial, "missing", return_value=nullcontext()),
                patch.object(trial, "retrievals", retrieve),
            ):
                result = trial.trial(destination, browser, trial.inputs(self.files), args)
                self.assertEqual(
                    events,
                    (["prepare reference", "review reference", "export reference"] if check else [])
                    + [
                        "prepare manual",
                        "sample start",
                        "review manual",
                        "sample stop",
                        "export manual",
                        "prepare assisted",
                        "sample start",
                        "inference",
                        "review assisted",
                        "sample stop",
                        "export assisted",
                        "lookup manual",
                        "lookup assisted",
                    ],
                )
                expected = {
                    "manual": {"peak_rss_bytes": None, "samples": 0, "missed_samples": 1},
                    "assisted": {"peak_rss_bytes": 987, "samples": 1, "missed_samples": 0},
                }
                for stage, stats in expected.items():
                    self.assertEqual(
                        result[stage]["sampled_memory"],
                        dict(stats, interval_ms=250, scope="process_tree"),
                    )
                if check:
                    self.assertEqual(result["checked_passes"], 2)
                    self.assertTrue(result["offline_search_verified"])
                    self.assertNotIn("seconds_saved", result)
                    self.assertNotIn("model_proposals", result)
                    self.assertEqual(set(result["manual"]), {"sampled_memory"})
                    self.assertEqual(set(result["assisted"]), {"sampled_memory"})
                else:
                    self.assertEqual(result["manual"]["offline_exact_retrievals"], 1)
                    self.assertEqual(result["assisted"]["offline_exact_retrievals"], 1)

    def test_cli_keeps_the_worksheet_out_of_a_clip_folder_under_any_spelling(self):
        base = self.base.resolve()
        alias = base / "again"
        alias.symlink_to(base, target_is_directory=True)
        # The clips can come from several folders. Each one stays free of the worksheet.
        first, clips = base / "First", base / "Clips"
        first.mkdir()
        clips.mkdir()
        files = [str(shutil.copy(self.files[0], first))]
        files += [str(shutil.copy(path, clips)) for path in self.files[1:]]
        refused = [first, clips, alias / "First", alias / "Clips"]
        if (base / "CLIPS").exists():
            refused.append(base / "CLIPS")
        playwright = SimpleNamespace(sync_playwright=MagicMock())
        for folder in (*refused, base, alias):
            with (
                self.subTest(folder=folder.relative_to(base)),
                spelled(alias),
                patch("sys.argv", ["observe_tags", "--label", str(folder / "key.json"), *files]),
                patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                patch.object(trial, "trial", return_value={}) as started,
                redirect_stdout(io.StringIO()),
            ):
                if folder in refused:
                    with self.assertRaisesRegex(SystemExit, "No result"):
                        trial.main()
                    started.assert_not_called()
                else:
                    trial.main()
                    started.assert_called_once()

    def label(self, target, files):
        """Return why --label stops, or an empty text and the file it will write."""
        playwright = SimpleNamespace(sync_playwright=MagicMock())
        with (
            patch("sys.argv", ["observe_tags", "--label", str(target), *map(str, files)]),
            patch.dict("sys.modules", {"playwright.sync_api": playwright}),
            patch.object(trial, "trial", return_value={}) as started,
            redirect_stdout(io.StringIO()) as out,
        ):
            try:
                trial.main()
            except SystemExit as stop:
                playwright.sync_playwright.assert_not_called()
                started.assert_not_called()
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn(str(self.base), str(stop))
                return str(stop), None
        started.assert_called_once()
        return "", started.call_args.args[3].label

    def test_cli_refuses_the_checkout_before_the_browser_opens(self):
        checkout = Path(trial.__file__).resolve().parents[1]
        alias = self.base.resolve() / "again"
        alias.symlink_to(checkout, target_is_directory=True)
        refused = [checkout, checkout / "docs/results", alias, alias / "docs"]
        for other in (checkout.with_name(checkout.name.swapcase()), checkout / "DOCS"):
            if other.exists():
                refused.append(other)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(checkout / "docs")
        # A plain name lands in the current folder. The tool is started from the checkout.
        for target in (Path("key.json"), *(folder / "key.json" for folder in refused)):
            with self.subTest(target=target), spelled(alias):
                reason, _ = self.label(target, self.files)
                self.assertIn("inside the source checkout", reason)
                self.assertIn("Choose a folder outside the checkout.", reason)
                self.assertFalse(target.exists())

    def test_cli_refuses_every_level_of_each_folder_with_clips(self):
        base = self.base.resolve()
        first, clips = base / "First", base / "Caf\u00e9"
        for folder in (first / "notes", clips / "notes/deep", base / "Caf\u00e9 2"):
            folder.mkdir(parents=True)
        files = [shutil.copy(self.files[0], first)]
        files += [shutil.copy(path, clips) for path in self.files[1:]]
        alias, inner = base / "again", base / "inner"
        alias.symlink_to(base, target_is_directory=True)
        inner.symlink_to(clips / "notes", target_is_directory=True)
        refused = [first, first / "notes", clips, clips / "notes", clips / "notes/deep"]
        refused += [alias / "First/notes", alias / clips.name / "notes/deep", inner, inner / "deep"]
        refused.append(first / "../First/notes")
        # macOS has a second path for each folder of the user, and it is not a link.
        second = Path("/System/Volumes/Data", *base.parts[1:])
        if second.exists():
            refused += [second / "First", second / clips.name / "notes/deep"]
        # On a drive that ignores case or the form of an accent, these are the same folders too.
        for other in ("FIRST/NOTES", "CAF\u00c9/notes", "Cafe\u0301/notes/deep"):
            if (base / other).exists():
                refused.append(base / other)
        for folder in refused:
            for typed in (files, [alias / Path(path).relative_to(base) for path in files]):
                with self.subTest(folder=folder), spelled(alias):
                    reason, _ = self.label(folder / "key.json", typed)
                    self.assertIn("inside a folder with the clips", reason)
                    self.assertIn("Choose a folder outside the folders with the clips.", reason)
        self.assertEqual(list(base.rglob("key.json")), [])
        # A similar name is another folder.
        target = base / "Caf\u00e9 2/key.json"
        self.assertEqual(self.label(target, files), ("", target))

    def test_cli_writes_to_the_folder_that_it_checked(self):
        base = self.base.resolve()
        private, link = base / "private", base / "link"
        private.mkdir()
        (base / "clips").mkdir()
        files = [shutil.copy(path, base / "clips") for path in self.files]
        link.symlink_to(private, target_is_directory=True)
        # A link can point to the clips later, while a person labels them.
        self.assertEqual(self.label(link / "key.json", files), ("", private / "key.json"))
        (private / "key.json").write_text("keep")
        (private / "dangling.json").symlink_to(base / "clips/key.json")
        for name in ("key.json", "dangling.json", "key.json/key.json", "missing/key.json"):
            with self.subTest(name=name):
                reason, _ = self.label(link / name, files)
                self.assertIn("No result", reason)
        self.assertEqual((private / "key.json").read_text(), "keep")

    def test_cli_passes_explicit_auto_policy_to_check_and_compare(self):
        for options, files in ((["--check"], []), (["--compare", "key"], self.files)):
            args = [
                "observe_tags",
                *options,
                "--model",
                "gemma4-auto",
                "--first",
                "manual",
                "--auto-policy",
                "clip-combined-v5",
                *map(str, files),
            ]
            playwright = SimpleNamespace(sync_playwright=MagicMock())
            with (
                self.subTest(options=options[0]),
                patch("sys.argv", args),
                patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                patch.object(trial, "generate"),
                patch.object(trial, "inputs", return_value=tuple(self.files)),
                patch.object(trial, "trial", return_value={}) as started,
                redirect_stdout(io.StringIO()),
            ):
                trial.main()
            self.assertEqual(started.call_args.args[-1].auto_policy, "clip-combined-v5")

    def test_cli_saves_the_aggregate_for_compare_and_check(self):
        reports = tempfile.TemporaryDirectory()
        self.addCleanup(reports.cleanup)
        for mode, files in ((["--check"], []), (["--compare", "key"], self.files)):
            destination = Path(reports.name, f"{mode[0]}.json")
            aggregate = {"scripted": not files, "source_changes": 0}
            playwright = SimpleNamespace(sync_playwright=MagicMock())
            with (
                self.subTest(mode=mode[0]),
                patch(
                    "sys.argv",
                    [
                        "observe_tags",
                        *mode,
                        "--model",
                        "gemma4",
                        "--first",
                        "manual",
                        "--report",
                        str(destination),
                        *map(str, files),
                    ],
                ),
                patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                patch.object(trial, "generate"),
                patch.object(trial, "inputs", return_value=tuple(files)),
                patch.object(trial, "trial", return_value=aggregate),
                redirect_stdout(io.StringIO()) as out,
            ):
                trial.main()
                self.assertEqual(json.loads(out.getvalue()), aggregate)
                self.assertEqual(json.loads(destination.read_text()), aggregate)

    def test_cli_rejects_reports_in_reference_modes(self):
        for mode in ("--label", "--verify-labels"):
            destination = self.base / "private-report.json"
            with (
                self.subTest(mode=mode),
                patch(
                    "sys.argv",
                    [
                        "observe_tags",
                        mode,
                        "key",
                        "--report",
                        str(destination),
                        *map(str, self.files),
                    ],
                ),
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as error,
            ):
                trial.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn("--report requires --compare or --check", err.getvalue())
            self.assertNotIn(destination.name, err.getvalue())
            self.assertFalse(destination.exists())

    def test_cli_rejects_measuring_search_in_reference_modes(self):
        for mode in ("--label", "--verify-labels"):
            with (
                self.subTest(mode=mode),
                patch(
                    "sys.argv",
                    [
                        "observe_tags",
                        mode,
                        "private-key",
                        "--measure-search",
                        *map(str, self.files),
                    ],
                ),
                patch.object(trial, "verify_labels", side_effect=AssertionError),
                patch.object(trial, "_run_trial", side_effect=AssertionError),
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as error,
            ):
                trial.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn(
                "--measure-search requires --compare or --check or --manual-only.", err.getvalue()
            )
            self.assertNotIn("private-", err.getvalue())

    def test_cli_measures_both_search_passes_on_the_same_reference(self):
        worksheet = self.base / "key.json"
        trial.save_reference(worksheet, self.truth)
        for row in self.export["rows"]:
            row["ranges"] = []
        usage = {"elapsed_seconds": 4, "cpu_seconds": 1, "work_bytes": 2, "peak_rss_bytes": 3}
        costs = {"assisted": 0.2, "manual": 0}
        events = []
        sources = trial.inputs(self.files)

        def invoke(home, command, *args):
            if command == "suggestions":
                return {}
            self.assertFalse((home.parent / "numbered").exists())
            self.assertEqual((command, *args), ("find", "--offline-only", "--tag=café"))
            events.append(("find", home.name))
            return {"items": [{"online": False, "path": "Shot-01.mp4"}]}

        def budget(home):
            self.assertFalse((home.parent / "numbered").exists())
            events.append(("start", home.name))
            timer = MagicMock()

            def metrics():
                events.append(("stop", home.name))
                return {"elapsed_seconds": costs[home.name], "cpu_seconds": 0}

            timer.metrics.side_effect = metrics
            return timer

        for check in (False, True):
            events.clear()
            options = ["--check"] if check else ["--compare", str(worksheet), *map(str, self.files)]
            base = self.base / str(check)
            base.mkdir()
            scores = {stage: {"queries": 1, "exact_retrievals": 1} for stage in costs}
            with (
                patch(
                    "sys.argv",
                    [
                        "observe_tags",
                        "--model",
                        "gemma4",
                        "--first",
                        "assisted",
                        "--measure-search",
                        *options,
                    ],
                ),
                patch.object(
                    trial, "_run_trial", side_effect=partial(trial.trial, base, None, sources)
                ),
                patch.object(trial, "review", return_value=(self.export, usage, {})),
                patch.object(trial, "score", return_value=scores),
                patch.object(
                    trial, "inference_cost", return_value={"inference_elapsed_seconds": 1}
                ),
                patch.object(trial, "invoke", side_effect=invoke),
                patch.object(trial, "Budget", side_effect=budget),
                redirect_stdout(io.StringIO()) as out,
            ):
                trial.main()
            result = json.loads(out.getvalue())
            self.assertEqual(
                events, [(event, stage) for stage in costs for event in ("start", "find", "stop")]
            )
            for stage, elapsed in costs.items():
                expected = {
                    "offline_search_cost": {
                        "queries": 1,
                        "elapsed_seconds": elapsed,
                        "cpu_seconds": 0,
                    }
                }
                if not check:
                    expected.update(
                        queries=1,
                        exact_retrievals=1,
                        offline_exact_retrievals=1,
                        cpu_seconds=1,
                        work_bytes=2,
                    )
                self.assertEqual(result[stage], expected)
            if check:
                self.assertEqual(result["checked_passes"], 2)
                self.assertTrue(result["offline_search_verified"])

    def test_cli_rejects_summary_before_reference_or_scripted_trial_starts(self):
        for mode, options in (
            ("--label", ["private-key.json", *map(str, self.files)]),
            ("--verify-labels", ["private-key.json", *map(str, self.files)]),
            ("--check", ["--model", "gemma4-fast", "--first", "manual"]),
        ):
            with (
                self.subTest(mode=mode),
                patch("sys.argv", ["observe_tags", "--summary", mode, *options]),
                patch.object(trial, "verify_labels", side_effect=AssertionError),
                patch.object(trial, "_run_trial", side_effect=AssertionError),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as error,
            ):
                trial.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn("--summary requires --compare or --manual-only.", err.getvalue())
            self.assertNotIn("private-", err.getvalue())
            self.assertEqual(out.getvalue(), "")

    def test_comparison_summary_reports_mixed_results_and_signed_cost_changes(self):
        aggregate = {
            "scripted": False,
            "clips": 3,
            "source_changes": 0,
            "first": "assisted",
            "model": "gemma4-fast",
            "manual": {
                "correct": 0,
                "wrong": 0,
                "missed": 5,
                "precision": None,
                "recall": 0,
                "f1": 0,
                "queries": 5,
                "offline_exact_retrievals": 2,
                "retrieval_errors": {"missing_matches": 3, "extra_matches": 1},
                "elapsed_seconds": 4,
                "cpu_seconds": 2,
                "work_bytes": 0,
                "sampled_memory": {"samples": 1, "peak_rss_bytes": 100},
                "offline_search_cost": {"queries": 5, "elapsed_seconds": 0.125, "cpu_seconds": 0},
            },
            "assisted": {
                "correct": 4,
                "wrong": 2,
                "missed": 1,
                "precision": 2 / 3,
                "recall": 0.8,
                "f1": 8 / 11,
                "queries": 5,
                "offline_exact_retrievals": 3,
                "retrieval_errors": {"missing_matches": 1, "extra_matches": 2},
                "range_retrieval": {
                    "recovered_matches": 3,
                    "extra_matches": 1,
                    "gained_exact": 2,
                    "lost_exact": 1,
                },
                "elapsed_seconds": 6,
                "cpu_seconds": 1,
                "work_bytes": 512,
                "sampled_memory": {"samples": 1, "peak_rss_bytes": 100},
                "offline_search_cost": {"queries": 5, "elapsed_seconds": 0, "cpu_seconds": 0},
            },
            "accepted": 3,
            "edited": 2,
            "dismissed": 1,
            "missed_proposals": 2,
            "incorrect_proposals": 3,
            "model_proposals": {
                "correct": 3,
                "wrong": 3,
                "missed": 2,
                "precision": 0.5,
                "recall": 0.6,
                "f1": 6 / 11,
            },
            "inference_elapsed_seconds": 2,
            "gpu_usage": None,
            "retrieval_comparison": {"both": 1, "manual_only": 1, "assisted_only": 2, "neither": 1},
        }
        with tempfile.TemporaryDirectory() as outputs:
            destination = Path(outputs) / "private-output.json"
            args = [
                "observe_tags",
                "--compare",
                "private-key.json",
                "--model",
                "gemma4-fast",
                "--first",
                "assisted",
                "--summary",
                "--measure-search",
                "--report",
                str(destination),
                *map(str, self.files),
            ]
            for peak, sampled in ((100, "100 bytes"), (0, "0 bytes"), (None, "unavailable")):
                aggregate["assisted"]["sampled_memory"] = {
                    "samples": int(peak is not None),
                    "peak_rss_bytes": peak,
                }
                with (
                    self.subTest(peak=peak),
                    patch("sys.argv", args),
                    patch.object(trial, "_run_trial", return_value=aggregate),
                    redirect_stdout(io.StringIO()) as out,
                    redirect_stderr(io.StringIO()) as err,
                ):
                    trial.main()
                self.assertEqual(json.loads(out.getvalue()), aggregate)
                self.assertEqual(json.loads(destination.read_text()), aggregate)
                destination.unlink()
                summary = err.getvalue()
                self.assertIn("Manual whole-clip tags · 0 correct, 0 wrong, 5 missed", summary)
                self.assertIn("Precision unavailable · Recall 0.0% · F1 0.0%", summary)
                self.assertIn(
                    "Offline searches · 2/5 exact · Missing matches 3 · Extra matches 1", summary
                )
                self.assertIn("Work 0 bytes", summary)
                self.assertIn("Assisted whole-clip tags · 4 correct, 2 wrong, 1 missed", summary)
                self.assertIn("Precision 66.7% · Recall 80.0% · F1 72.7%", summary)
                self.assertIn(
                    "Offline searches · 3/5 exact · Missing matches 1 · Extra matches 2", summary
                )
                self.assertEqual(
                    [line for line in summary.splitlines() if "Offline search cost" in line],
                    [
                        "  Offline search cost · 5 queries · 0.1250 s elapsed · 0.0000 s CPU",
                        "  Offline search cost · 5 queries · 0.0000 s elapsed · 0.0000 s CPU",
                    ],
                )
                range_lines = [line for line in summary.splitlines() if "Saved ranges vs." in line]
                self.assertEqual(
                    range_lines,
                    [
                        (
                            "  Saved ranges vs. whole-clip only · 3 matches recovered, 1 extra"
                            " · 2 exact searches gained, 1 lost"
                        )
                    ],
                )
                self.assertGreater(
                    summary.index(range_lines[0]), summary.index("Assisted whole-clip")
                )
                self.assertIn(f"Sampled peak RSS {sampled}", summary)
                self.assertIn(
                    "Proposals · 3 accepted, 2 edited, 1 dismissed, 2 missed, 3 incorrect", summary
                )
                self.assertIn("Inference · 2.0000 s · GPU usage unavailable", summary)
                self.assertIn(
                    "Model proposals before review · Precision 50.0% · Recall 60.0% · F1 54.5%",
                    summary,
                )
                self.assertIn("Exact offline searches · 2 gained, 1 lost", summary)
                self.assertIn(
                    "Assisted minus manual · +2.0000 s elapsed · -1.0000 s CPU · Work +512 bytes",
                    summary,
                )
                if peak is None:
                    self.assertNotIn("Sampled peak RSS -", summary)
                else:
                    self.assertIn(f"Sampled peak RSS {peak - 100:+d} bytes", summary)
                for private in ("private-", "Café", "Shot-", "gemma4-fast"):
                    self.assertNotIn(private, summary)

            with (
                patch("sys.argv", args),
                patch.object(trial, "_run_trial", return_value=aggregate),
                patch("tools.trial_report.save", side_effect=OSError),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
                self.assertRaisesRegex(SystemExit, "Could not confirm the private report"),
            ):
                trial.main()
            self.assertEqual(json.loads(out.getvalue()), aggregate)
            self.assertEqual(err.getvalue(), "")
            self.assertFalse(destination.exists())

    def test_selected_policy_reaches_only_assisted_review_and_is_reported(self):
        combined = "clip-combined-v5"
        measured = {"elapsed_seconds": 2, "cpu_seconds": 1, "work_bytes": 1, "peak_rss_bytes": 1}
        score = {"manual": {"exact_retrievals": 1}, "assisted": {"exact_retrievals": 1}}
        worksheet = self.base / "key.json"
        trial.save_reference(worksheet, self.truth)

        def simulated_review(
            _browser, _root, _home, stage, _model, _count, _scripted, *, auto_policy=None
        ):
            self.assertEqual(auto_policy, selected if stage == "assisted" else None)
            return self.export, measured, report if stage == "assisted" else None

        for check, selected in ((True, combined), (False, combined), (True, None)):
            destination = self.base / f"{check}-{selected}"
            report, decisions = routed_reports(
                *PAIR, PAIR[0], policy=selected or trial.routing.POLICY
            )
            report.update(reply="private-model-reply")
            if selected:
                report["terrain_frames"] = 1
            destination.mkdir()
            args = SimpleNamespace(
                check=check,
                label=None,
                compare=worksheet,
                model="gemma4-auto",
                first="manual",
                auto_policy=selected,
            )
            with (
                self.subTest(check=check),
                patch.object(trial, "review", simulated_review),
                patch.object(trial, "invoke", return_value=decisions),
                patch.object(trial, "score", return_value=score),
                patch.object(trial, "missing", return_value=nullcontext()),
                patch.object(trial, "retrievals", return_value=1),
            ):
                result = trial.trial(destination, None, trial.inputs(self.files), args)
                self.assertEqual(result["policy"], report["policy"])
                self.assertNotIn("private-", json.dumps(result))
                self.assertNotIn("Shot-", json.dumps(result))
                if check and selected:
                    self.assertEqual(result["terrain_frames"], 1)


class InferenceTests(unittest.TestCase):
    def test_explicit_policy_reaches_suggest_tags_with_appropriate_deadline(self):
        for policy, seconds in (("clip-terrain-v4", 240), ("clip-combined-v5", 420)):
            report, _ = routed_reports(*PAIR, policy=policy)
            with (
                self.subTest(policy=policy),
                patch.object(trial, "run", return_value=report) as run,
            ):
                self.assertEqual(
                    trial.inference(Path("synthetic-home"), "gemma4-auto", 2, auto_policy=policy),
                    report,
                )
                args = run.call_args.args[0]
                self.assertEqual(args.model, "gemma4-auto")
                self.assertEqual(args.auto_policy, policy)
                self.assertEqual(args.max_seconds, seconds)
                self.assertEqual(args.max_mib, 24576)
                self.assertEqual(args.frames, 2)

    def test_inference_rejects_a_completed_run_for_the_wrong_policy(self):
        report, _ = routed_reports(*PAIR, policy="clip-evidence-v3")
        with (
            patch.object(trial, "run", return_value=report),
            self.assertRaisesRegex(ValueError, "Incomplete or inconsistent tagging trial"),
        ):
            trial.inference(Path("synthetic-home"), "gemma4-auto", 2, auto_policy="clip-terrain-v4")


@unittest.skipUnless(
    os.getenv("CHROME_PATH")
    and Path(os.environ["CHROME_PATH"]).is_file()
    and shutil.which("ffmpeg")
    and shutil.which("ffprobe"),
    "set CHROME_PATH with Playwright and FFmpeg for the browser trial",
)
class BrowserTests(unittest.TestCase):
    def test_private_passes_and_real_offline_queries_with_scripted_tags(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("requires Playwright")
        # Exercise the human report branch in memory with generated data and a test model.
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            base = Path(tmp)
            trial.generate(base / "generated")
            sources = trial.inputs(sorted((base / "generated").glob("*.LRF")))
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                review = trial.review
                rehearse = trial.rehearse
                order = []

                def show(page, index):
                    page.locator(".clip button").nth(index).click()
                    page.wait_for_function(
                        "i => active === items[i] && video.readyState >= 2", arg=index
                    )

                def saved(page):
                    return page.evaluate("() => items.map(i => [i.revision, i.data.keywords])")

                def apply(page):
                    before = page.evaluate("() => active.revision")
                    page.click("#apply")
                    page.wait_for_function(
                        "r => active.revision > r && !$('reviewed').disabled && "
                        "video.readyState >= 2",
                        arg=before,
                    )

                def add(page, words):
                    page.fill("#keywords", words)
                    page.click("#preview")
                    apply(page)

                def correct_earlier(page, count):
                    add(page, "pattern, wrong")
                    page.click("#reviewed")
                    page.wait_for_function("() => active === items[1] && video.readyState >= 2")
                    add(page, "pattern")
                    other = saved(page)[1]
                    show(page, 0)
                    self.assertIn("Reviewed", page.locator(".clip small").first.inner_text())

                    button = page.get_by_role("button", name="Correct keyword wrong")
                    dialog = page.get_by_role("dialog", name="Correct saved keyword")
                    page.fill("#keywords", "typed")
                    button.click()
                    self.assertFalse(dialog.is_visible())
                    self.assertIn("Apply your keywords first", page.locator("#status").inner_text())
                    page.fill("#keywords", "")
                    button.click()
                    dialog.get_by_role("button", name="Cancel").click()
                    self.assertFalse(page.locator("#confirm").is_visible())
                    button.click()
                    field = dialog.get_by_role("textbox", name="Replace with")
                    field.fill(" WRONG ")
                    field.press("Enter")
                    self.assertIn("Change the keyword", dialog.get_by_role("alert").inner_text())
                    field.fill("harbor, boat")
                    field.press("Enter")
                    self.assertIn("without commas", dialog.get_by_role("alert").inner_text())
                    self.assertFalse(page.locator("#confirm").is_visible())

                    # A refresh keeps the dialog valid. Another open clip stops it.
                    page.evaluate("() => search()")
                    page.wait_for_function("() => active === items[0] && video.readyState >= 2")
                    page.evaluate("() => choose(items[1])")
                    dialog.get_by_role("button", name="Preview removal").click()
                    page.wait_for_function(
                        "() => $('status').textContent.includes('Nothing was corrected')"
                    )
                    self.assertFalse(page.locator("#confirm").is_visible())
                    show(page, 0)
                    button.click()
                    page.evaluate("() => search()")
                    page.wait_for_function("() => active === items[0] && video.readyState >= 2")

                    dialog.get_by_role("button", name="Preview removal").click()
                    page.locator("#confirm").wait_for(state="visible")
                    summary = page.locator("#summary").inner_text()
                    self.assertIn("Remove wrong", summary)
                    self.assertIn("Keywords after this change · pattern", summary)
                    self.assertEqual(saved(page)[0][1], ["pattern", "wrong"])
                    apply(page)
                    self.assertEqual(saved(page)[0][1], ["pattern"])
                    self.assertEqual(saved(page)[1], other)
                    # The corrected clip needs another look before it counts again.
                    self.assertNotIn("Reviewed", page.locator(".clip small").first.inner_text())

                    page.click("#undo")
                    page.wait_for_function(
                        "() => active.data.keywords.includes('wrong') && "
                        "!$('reviewed').disabled && video.readyState >= 2"
                    )
                    button.click()
                    field.fill("even")
                    field.press("Enter")
                    page.locator("#confirm").wait_for(state="visible")
                    self.assertIn("Replace wrong with even", page.locator("#summary").inner_text())
                    apply(page)
                    self.assertEqual(saved(page)[0][1], ["pattern", "even"])
                    self.assertEqual(saved(page)[1], other)
                    rehearse(page, count)

                def correct_accepted(page):
                    """Remove an accepted suggestion after a later save on another clip."""
                    show(page, 1)
                    page.locator(".proposal").get_by_role("button", name="Accept").click()
                    apply(page)
                    self.assertEqual(saved(page)[1][1], ["boat"])
                    show(page, 2)
                    add(page, "pattern")
                    other = saved(page)[2]
                    show(page, 1)
                    page.get_by_role("button", name="Correct keyword boat").click()
                    page.get_by_role("button", name="Preview removal").click()
                    page.locator("#confirm").wait_for(state="visible")
                    apply(page)
                    self.assertEqual(saved(page)[1][1], [])
                    self.assertEqual(saved(page)[2], other)
                    self.assertTrue(page.locator("#suggestions").is_hidden())
                    show(page, 2)
                    self.assertEqual(page.locator(".proposal").count(), 1)
                    show(page, 0)

                def undo_dismissal(page, count):
                    # A dismissal changes the proposal, but leaves the tag revision alone.
                    revision = page.evaluate("() => active.revision")
                    page.locator(".proposal").get_by_text("Dismiss", exact=True).click()
                    page.click("#apply")
                    page.wait_for_function("() => $('suggestions').hidden && video.readyState >= 2")
                    page.click("#reviewed")
                    page.wait_for_function("() => active === items[1] && video.readyState >= 2")
                    self.assertIn("Reviewed", page.locator(".clip small").first.inner_text())
                    page.click("#undo")
                    page.wait_for_function(
                        "() => $('undo').disabled && !$('reviewed').disabled && video.readyState >= 2"
                    )
                    self.assertTrue(page.evaluate("() => active === items[0]"))
                    self.assertEqual(page.evaluate("() => active.revision"), revision)
                    self.assertNotIn("Reviewed", page.locator(".clip small").first.inner_text())
                    self.assertEqual(page.locator(".proposal").count(), 1)
                    page.click("#reviewed")
                    self.assertIn("pending", page.locator("#status").inner_text())
                    self.assertFalse(page.evaluate("() => !!window.tagTrial"))

                    rename = page.locator(".proposal").get_by_role("button", name="Rename")
                    dialog = page.get_by_role("dialog", name="Rename suggestion")
                    rename.click()
                    dialog.get_by_role("button", name="Cancel").click(timeout=1000)
                    self.assertFalse(dialog.is_visible())
                    self.assertFalse(page.locator("#confirm").is_visible())
                    self.assertEqual(page.locator(".proposal").count(), 1)

                    rename.click()
                    keyword = dialog.get_by_role("textbox", name="Keyword to add instead")
                    self.assertEqual(keyword.input_value(), "boat")
                    for value, message in (
                        ("boat", "Use Accept to keep the suggested keyword."),
                        ("  BOAT  ", "Use Accept to keep the suggested keyword."),
                        ("ＢＯＡＴ", "Use Accept to keep the suggested keyword."),
                        ("   ", "Enter a replacement keyword."),
                        ("harbor, boat", "Enter one keyword without commas."),
                    ):
                        keyword.fill(value)
                        keyword.press("Enter")
                        self.assertEqual(
                            dialog.get_by_role("alert").inner_text(timeout=1000), message
                        )
                        self.assertTrue(dialog.is_visible())
                        self.assertFalse(page.locator("#confirm").is_visible())
                        self.assertEqual(page.locator(".proposal").count(), 1)

                    # If the server refuses the keyword, the dialog returns with the reason and the text.
                    refused = []

                    def refuse_once(route):
                        if route.request.post_data_json["action"] != "suggest" or refused:
                            return route.fallback()
                        refused.append(route.request.post_data_json["rename"])
                        return route.fulfill(status=409, json={"error": "Metadata changed."})

                    page.route("**/api/library", refuse_once)
                    keyword.fill("pattern")
                    keyword.press("Enter")
                    dialog.get_by_role("alert").filter(has_text="Metadata changed.").wait_for()
                    self.assertEqual(refused, ["pattern"])
                    self.assertEqual(keyword.input_value(), "pattern")
                    self.assertFalse(page.locator("#confirm").is_visible())
                    page.unroute("**/api/library", refuse_once)

                    keyword.press("Enter")
                    page.locator("#confirm").wait_for(state="visible")
                    self.assertIn("pattern", page.locator("#summary").inner_text())
                    requests = {"applies": 0, "failed_refreshes": 0, "failed_opens": 0}

                    def fail_refresh_once(route):
                        body = route.request.post_data_json
                        if body["action"] == "apply":
                            requests["applies"] += 1
                        if (
                            body["action"] == "find"
                            and requests["applies"]
                            and not requests["failed_refreshes"]
                        ):
                            requests["failed_refreshes"] += 1
                            return route.abort()
                        if (
                            body["action"] == "open"
                            and requests["failed_refreshes"]
                            and not requests["failed_opens"]
                        ):
                            requests["failed_opens"] += 1
                            return route.abort()
                        return route.fallback()

                    page.route("**/api/library", fail_refresh_once)
                    page.click("#apply")
                    retry = page.get_by_role("button", name="Retry refresh")
                    retry.wait_for(state="visible", timeout=1000)
                    self.assertIn("refresh", page.locator("#status").inner_text())
                    self.assertTrue(page.locator("#reviewed").is_disabled())
                    retry_button = retry.element_handle()
                    retry.click()
                    page.wait_for_function("button => !button.disabled", arg=retry_button)
                    self.assertTrue(retry.is_visible())
                    self.assertTrue(page.locator("#reviewed").is_disabled())
                    retry.click()
                    retry.wait_for(state="hidden")
                    page.wait_for_function(
                        "() => $('suggestions').hidden && video.readyState >= 2 && "
                        "active.data.keywords.includes('pattern')"
                    )
                    self.assertFalse(page.locator("#reviewed").is_disabled())
                    self.assertEqual(
                        requests, {"applies": 1, "failed_refreshes": 1, "failed_opens": 1}
                    )
                    page.unroute("**/api/library", fail_refresh_once)
                    self.assertFalse(page.evaluate("() => active.data.keywords.includes('boat')"))

                    page.fill("#keywords", "even")
                    page.click("#preview")
                    lost = {"applies": 0}

                    def lose_apply_response(route):
                        if route.request.post_data_json["action"] != "apply":
                            return route.fallback()
                        lost["applies"] += 1
                        response = route.fetch()
                        self.assertTrue(response.ok)
                        return route.abort()

                    page.route("**/api/library", lose_apply_response)
                    page.click("#apply")
                    retry.wait_for(state="visible", timeout=1000)
                    self.assertIn("outcome is unknown", page.locator("#status").inner_text())
                    self.assertTrue(page.locator("#reviewed").is_disabled())
                    retry.click()
                    retry.wait_for(state="hidden")
                    page.wait_for_function(
                        "() => video.readyState >= 2 && active.data.keywords.includes('even')"
                    )
                    self.assertIn(
                        "Inspect the refreshed clip", page.locator("#status").inner_text()
                    )
                    self.assertTrue(page.locator("#undo").is_disabled())
                    self.assertFalse(page.locator("#reviewed").is_disabled())
                    self.assertEqual(lost["applies"], 1)
                    page.unroute("**/api/library", lose_apply_response)

                    correct_accepted(page)

                    # Change the active clip while the submitted clip is still being checked.
                    def interrupt_check(route):
                        body = route.request.post_data_json
                        if body["action"] == "find" and body.get("pending"):
                            page.locator(".clip button").first.click()
                            return route.abort()
                        return route.fallback()

                    page.route("**/api/library", interrupt_check)
                    rehearse(page, count)
                    page.wait_for_function(
                        "() => !$('reviewed').disabled && $('status').textContent.includes('retry')"
                    )
                    self.assertFalse(page.evaluate("() => !!window.tagTrial"))
                    self.assertTrue(page.evaluate("() => active === items[0]"))
                    cards = page.locator(".clip small").all_inner_texts()
                    self.assertEqual(["Reviewed" in text for text in cards], [True] * 3 + [False])
                    self.assertIn("3 of 4 reviewed", page.locator("#searchForm").inner_text())
                    page.unroute("**/api/library", interrupt_check)
                    page.locator(".clip button").last.click()
                    page.wait_for_function("() => active === items[3] && video.readyState >= 2")
                    self.assertEqual(page.locator("#reviewed").inner_text(), "Finish this pass")
                    page.click("#reviewed")

                def interact(browser, root, home, stage, model, count, scripted):
                    order.append(stage)
                    script = {"assisted": undo_dismissal, "manual": correct_earlier}.get(
                        stage, rehearse
                    )
                    with patch.object(trial, "rehearse", script):
                        return review(browser, root, home, stage, model, count, True)

                key = base / "private.json"
                for mode in ("label", "compare"):
                    directory = base / mode
                    directory.mkdir()
                    args = SimpleNamespace(
                        check=False,
                        label=key if mode == "label" else None,
                        compare=key,
                        first="assisted",
                        model="gemma4-fast",
                    )
                    with (
                        patch.object(trial, "review", interact),
                        patch("pyvidsort.mlx_runtime.local") as worker,
                    ):
                        runtime = worker.return_value.__enter__.return_value
                        runtime.inspect.return_value = {
                            "model": args.model,
                            "digest": "a" * 64,
                            "fits": True,
                            "model_bytes": 500,
                            "runtime": "mlx-vlm",
                            "runtime_released": True,
                            "mlx_peak_bytes": 200,
                            "max_mib": 8192,
                            "runtime_memory": {
                                "peak_rss_bytes": 300,
                                "samples": 1,
                                "limit_exceeded": False,
                            },
                        }
                        runtime.predict.return_value = {"boat": "subjects"}
                        result = trial.trial(directory, browser, sources, args)
                        if mode == "label":
                            worker.assert_not_called()
                            self.assertEqual(result["labeled_clips"], 4)
                        else:
                            self.assertEqual(runtime.predict.call_count, 4)
            finally:
                browser.close()
            self.assertEqual(order, ["reference", "assisted", "manual"])
            self.assertEqual(result["dismissed"], 3)
            self.assertEqual(result["edited"], 1)
            self.assertEqual(result["incorrect_proposals"], 4)
            self.assertEqual(result["missed_proposals"], 6)
            self.assertEqual(result["source_changes"], 0)
            for stage in ("manual", "assisted"):
                self.assertEqual(result[stage]["correct"], 6)
                self.assertEqual(result[stage]["wrong"], 0)
                self.assertEqual(result[stage]["offline_exact_retrievals"], 2)
                self.assertGreater(result[stage]["work_bytes"], 0)
                self.assertGreater(result[stage]["cpu_seconds"], 0)
            for hidden in ("Shot-", "pattern", "boat", "private.json", "take-", "a" * 64):
                self.assertNotIn(hidden, json.dumps(result))
