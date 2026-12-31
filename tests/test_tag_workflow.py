"""Check private trial accounting against offline searches. Responses are scripted."""

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import local_model
from pyvidsort.cli import main
from tests.test_suggestions import DETAILS, NAME
from tools.evaluate_tags import inference_cost, manual_baseline, score
from tools.evaluate_tags import main as evaluate
from tools.fixtures import generate


class InferenceCostTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "command": "suggest-tags",
            "status": "ok",
            "applied": True,
            "fits": True,
            "selected": 1,
            "analyzed": 1,
            "proposed": 0,
            "reused": 0,
            "errors": [],
            "analyzed_clips": [{"id": "c" * 32, "proposal_ids": []}],
            "model": "gemma4-fast",
            "prompt_version": "visible-mlx-v2",
            "digest": "a" * 64,
            "runtime": "mlx-vlm",
            "runtime_released": True,
            "mlx_peak_bytes": 3 << 20,
            "runtime_memory": {"samples": 3, "peak_rss_bytes": 2 << 20, "limit_exceeded": False},
            "max_mib": 3,
            "model_bytes": 1 << 20,
            "review_growth_bytes": 0,
            "metrics": {"cpu_seconds": 1.1, "elapsed_seconds": 0.8, "peak_rss_bytes": 4 << 20},
            "private": "sensitive",
        }

    def test_both_reports_require_worker_exit_and_separate_peaks(self):
        truth = {"clips": {"one": {"path": "private.mp4", "tags": ["coast"]}}}
        export = {
            "kind": "tags",
            "schema": 1,
            "rows": [
                {
                    "id": "c" * 32,
                    "volume": "Trial",
                    "path": "private.mp4",
                    "bytes": 100,
                    "keywords": [],
                }
            ],
        }
        review = {"command": "suggestions", "status": "ok", "proposals": []}

        def scored(run):
            return score(truth, export, export, review, run, 5, 7)

        with self.assertRaises(ValueError):
            scored({**self.report, "runtime_released": False})
        costs = inference_cost(self.report)
        result = scored(self.report)
        self.assertEqual(costs["mlx_peak_bytes"], 3 << 20)
        self.assertTrue(costs["runtime_released"])
        self.assertEqual(costs["peak_rss_bytes"], 4 << 20)
        self.assertEqual(costs["runtime_memory"]["peak_rss_bytes"], 2 << 20)
        self.assertIsNone(costs["gpu_usage"])
        for key, value in costs.items():
            self.assertEqual(result[key], value)
        for invalid in (
            {"runtime_released": 1},
            {"runtime_released": False},
            {"runtime": "other"},
            {"model": NAME},
            {"mlx_peak_bytes": 0},
            {"mlx_peak_bytes": True},
            {"mlx_peak_bytes": 1.5},
            {"mlx_peak_bytes": (3 << 20) + 1},
            {"max_mib": 1},
        ):
            for check in (scored, inference_cost):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    check({**self.report, **invalid})
        for name in ("runtime_memory", "runtime_released", "mlx_peak_bytes", "runtime"):
            with self.subTest(missing=name), self.assertRaises(ValueError):
                inference_cost({k: v for k, v in self.report.items() if k != name})

    def test_inference_only_requires_a_fresh_complete_pass(self):
        one = {"id": "d" * 32, "proposal_ids": ["e" * 24]}
        pair = {
            "selected": 2,
            "analyzed": 2,
            "proposed": 1,
            "analyzed_clips": [self.report["analyzed_clips"][0], one],
        }
        costs = inference_cost({**self.report, **pair})
        self.assertEqual((costs["clips"], costs["proposed"]), (2, 1))
        for invalid in (
            {"selected": 2},
            {"proposed": 1},
            {"reused": 1},
            {"applied": False},
            {"skipped": "not run"},
            {"errors": ["failure"]},
            {"status": "partial"},
            {"analyzed": 0, "selected": 0, "analyzed_clips": []},
            {"analyzed_clips": [{"id": "invalid", "proposal_ids": []}]},
            {**pair, "analyzed_clips": [one, one], "proposed": 2},
            {**pair, "analyzed_clips": [one, {**one, "id": "b" * 32}], "proposed": 2},
            {**pair, "analyzed_clips": [one, {**one, "proposal_ids": []}]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                inference_cost({**self.report, **invalid})

    def test_inference_rejects_invalid_explicit_schema(self):
        for schema in (None, 2, True, 1.0):
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                inference_cost({**self.report, "schema": schema})

    def test_inference_rejects_inconsistent_model_and_prompt(self):
        for model, prompt, mlx_fields in (
            ("unapproved-model", "visible-v1", False),
            ("gemma3:4b-cloud", "visible-v1", False),
            ("gemma4-fast", "unknown-prompt", True),
            ("gemma4-fast", "visible-v1", True),
            ("gemma3:4b", "visible-mlx-v1", False),
            ("gemma3:4b", "visible-mlx-v2", False),
            ("gemma3:4b", "visible-v1", True),
            ("gemma4-fast", "visible-mlx-v1", False),
        ):
            run = {**self.report, "model": model, "prompt_version": prompt}
            if not mlx_fields:
                for field in ("runtime", "runtime_released", "mlx_peak_bytes"):
                    del run[field]
            with (
                self.subTest(model=model, prompt=prompt, mlx_fields=mlx_fields),
                self.assertRaises(ValueError),
            ):
                inference_cost(run)

    def test_inference_accepts_historical_mlx_and_local_ollama(self):
        historical = {**self.report, "prompt_version": "visible-mlx-v1"}
        self.assertEqual(inference_cost(historical), inference_cost(self.report))

        ollama = {**self.report, "model": "gemma3:4b", "prompt_version": "visible-v1"}
        for field in ("runtime", "runtime_released", "mlx_peak_bytes", "runtime_memory"):
            del ollama[field]
        result = inference_cost(ollama)
        self.assertEqual(result["inference_elapsed_seconds"], 0.8)
        self.assertIsNone(result["runtime_memory"])
        self.assertNotIn("mlx_peak_bytes", result)
        self.assertNotIn("runtime_released", result)

    def test_cli_rejects_invalid_model_prompt_privately(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "private-report.json"
            run = {**self.report, "prompt_version": "private-prompt"}
            report.write_text(json.dumps(run))
            with (
                patch("sys.argv", ["evaluate", "--inference-only", str(report)]),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as error,
            ):
                evaluate()
            self.assertEqual(out.getvalue(), "")
            diagnostic = errors.getvalue() + str(error.exception)
            for value in (str(report), run["model"], run["prompt_version"]):
                self.assertNotIn(value, diagnostic)

    def test_cli_rejects_duplicate_json_keys_privately(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "sensitive.json"
            raw = json.dumps(self.report)
            report.write_text(raw.replace('"applied": true', '"applied": false, "applied": true'))
            with (
                patch("sys.argv", ["evaluate", "--inference-only", str(report)]),
                redirect_stdout(io.StringIO()) as out,
                self.assertRaises(SystemExit) as error,
            ):
                evaluate()
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn("sensitive", str(error.exception))

    def test_cli_argument_errors_do_not_expose_values(self):
        for args in (
            ["--manual-seconds", "sensitive"],
            ["--sensitive"],
            ["--inference-only=sensitive", "--manual-only"],
        ):
            with (
                self.subTest(args=args),
                patch("sys.argv", ["evaluate", *args]),
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit),
            ):
                evaluate()
            self.assertNotIn("sensitive", errors.getvalue())

    def test_cli_returns_costs_without_labels_timings_or_private_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "sensitive.json"
            args = ["evaluate", "--inference-only", str(report)]
            report.write_text(json.dumps(self.report))
            with patch("sys.argv", args), redirect_stdout(io.StringIO()) as out:
                evaluate()
            data = json.loads(out.getvalue())
            self.assertEqual(data["inference_elapsed_seconds"], 0.8)
            self.assertEqual(data["proposed"], 0)
            for name in (
                "accepted",
                "manual",
                "assisted",
                "seconds_saved",
                "missed",
                "retrieval_errors",
                "retrieval_error_comparison",
                "range_retrieval",
                "analyzed_clips",
            ):
                self.assertNotIn(name, data)
            for value in ("sensitive", self.report["model"], "c" * 32, "a" * 64):
                self.assertNotIn(value, out.getvalue())
            for extra in (["--manual-only"], ["--manual-seconds", "10"], [str(report)], []):
                report.write_text(json.dumps({**self.report, "mlx_peak_bytes": "sensitive"}))
                with (
                    patch("sys.argv", args + extra),
                    redirect_stdout(io.StringIO()) as out,
                    redirect_stderr(io.StringIO()) as errors,
                    self.assertRaises(SystemExit) as error,
                ):
                    evaluate()
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn("sensitive", errors.getvalue() + str(error.exception))


class TagTrialTests(unittest.TestCase):
    def setUp(self):
        self.truth = {"clips": {"a": {"path": "a.mp4", "tags": ["café"]}}}
        self.row = {"id": "a" * 32, "volume": "Trial", "path": "a.mp4", "bytes": 1, "keywords": []}
        self.export = {"kind": "tags", "schema": 1, "rows": [self.row]}

    def compare_proposals(self, run, review):
        rows = review["proposals"]
        self.row.update(id=rows[0]["clip"], path=rows[0]["path"])
        words = [row["resolved"] for row in rows if row["resolved"] is not None]
        # Dismissing every proposal still needs a reference term to score.
        self.truth["clips"]["a"] = {"path": self.row["path"], "tags": words or ["missed"]}
        assisted = {**self.export, "rows": [{**self.row, "keywords": words}]}
        return score(self.truth, self.export, assisted, review, run, 5, 7)

    def test_comparison_rejects_impossible_current_proposal_labels(self):
        from tests.test_tag_retrieval import PAIR, reports

        for ollama in (False, True):
            for label, category in (
                ("impossible keyword 111", "subjects"),
                ("boat", "actions"),
                ("boat", None),
            ):
                run, review = reports(PAIR[0])
                proposal = review["proposals"][0]
                if ollama:
                    for field in ("runtime", "runtime_released", "mlx_peak_bytes"):
                        del run[field]
                    run.update(model=NAME, prompt_version="visible-v1")
                    proposal["evidence"].update(model=NAME, prompt="visible-v1")
                proposal.update(
                    label=label, category=category, state="accepted", resolved=label, batch="b" * 24
                )
                with (
                    self.subTest(ollama=ollama, label=label, category=category),
                    self.assertRaises(ValueError),
                ):
                    self.compare_proposals(run, review)

    def test_comparison_rejects_mismatched_current_backend_prompt(self):
        from tests.test_tag_retrieval import PAIR, reports

        for prompt in ("visible-v1", "visible-mlx-v999", "unknown"):
            run, review = reports(PAIR[0])
            run["prompt_version"] = prompt
            proposal = review["proposals"][0]
            proposal["evidence"]["prompt"] = prompt
            proposal.update(state="accepted", resolved="boat", batch="b" * 24)
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                self.compare_proposals(run, review)

    def test_comparison_rejects_impossible_current_sampling_evidence(self):
        from tests.test_tag_retrieval import reports

        frames = (("boat", "dog", "cat"), "bird", "boat")
        for changes in (
            [{"source": "lrf", "at": 0}, {"source": "lrf", "at": 0}],  # repeated time
            [{"source": "original", "at": 1}],  # inconsistent source on this clip
            [{"source": "lrf", "at": 0}, {"source": "original", "at": 1}],  # mixed sources
            [{"source": "lrf", "at": 0}],  # fourth subject at time 0
            [{"source": "lrf", "at": 1}, {"source": "lrf", "at": 3}],  # fourth time
        ):
            run, review = reports(frames)
            for proposal in review["proposals"]:
                proposal.update(state="dismissed", batch="b" * 24)
            self.assertEqual(self.compare_proposals(run, review)["dismissed"], 4)
            review["proposals"][-1]["evidence"]["moments"] = changes
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.compare_proposals(run, review)

    def test_comparison_allows_original_frames_and_arbitrary_human_rename(self):
        from tests.test_tag_retrieval import PAIR, reports

        run, review = reports(PAIR[0])
        proposal = review["proposals"][0]
        proposal.update(state="renamed", resolved="café terrace", batch="b" * 24)
        for moment in proposal["evidence"]["moments"]:
            moment["source"] = "original"
        counts = self.compare_proposals(run, review)
        self.assertEqual((counts["edited"], counts["assisted"]["correct"]), (1, 1))

    def test_comparison_preserves_legacy_report_without_category(self):
        from tests.test_tag_retrieval import PAIR, reports

        run, review = reports(PAIR[0])
        run["prompt_version"] = "visible-mlx-v1"
        proposal = review["proposals"][0]
        proposal["evidence"]["prompt"] = run["prompt_version"]
        proposal.update(state="accepted", resolved="boat")
        for field in ("category", "batch"):
            del proposal[field]
        for report in (run, review):
            del report["schema"]
        self.assertEqual(self.compare_proposals(run, review)["accepted"], 1)

    def test_retrieval_requires_current_prompt(self):
        from tests.test_tag_retrieval import PAIR, reports
        from tools.evaluate_tag_retrieval import score as score_retrieval

        run, review = reports(*PAIR)
        score_retrieval(run, review)
        run["prompt_version"] = "visible-mlx-v1"
        for proposal in review["proposals"]:
            proposal["evidence"]["prompt"] = run["prompt_version"]
        with self.assertRaises(ValueError):
            score_retrieval(run, review)

    def test_comparison_rejects_contradictory_reports(self):
        from tests.test_tag_retrieval import PAIR, reports

        run, review = reports(PAIR[0])
        uid = run["analyzed_clips"][0]["id"]
        self.row.update(id=uid, path=review["proposals"][0]["path"], keywords=["café"])
        self.truth["clips"]["a"]["path"] = self.row["path"]
        review["proposals"][0].update(state="renamed", resolved="café", batch="b" * 24)

        def compared(reference=self.truth, decisions=review):
            return score(reference, self.export, self.export, decisions, run, 5, 7)

        self.assertEqual(compared()["edited"], 1)
        with self.assertRaises(ValueError):
            compared(reference={**self.truth, "schema": False})
        for changes in ({"schema": 2}, {"applied": True}, {"applied": 0}, {"batch": None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compared(decisions={**review, **changes})
        row = review["proposals"][0]
        with self.assertRaises(ValueError):
            compared(decisions={**review, "proposals": [{**row, "resolution": "café"}]})

        with self.assertRaises(ValueError):
            compared(decisions={**review, "proposals": [{**row, "batch": None}]})
        legacy_row = {k: v for k, v in row.items() if k != "batch"}
        self.assertEqual(compared(decisions={**review, "proposals": [legacy_row]})["edited"], 1)

        duplicate = {**row, "id": "d" * 24, "label": "ＢＯＡＴ"}
        run["analyzed_clips"][0]["proposal_ids"].append(duplicate["id"])
        run["proposed"] += 1
        with self.assertRaises(ValueError):
            compared(decisions={**review, "proposals": [row, duplicate]})

    def test_renaming_to_the_same_keyword_counts_as_accepting(self):
        from tests.test_tag_retrieval import PAIR, reports

        run, review = reports(PAIR[0])
        proposal = review["proposals"][0]
        self.row.update(id=proposal["clip"], path=proposal["path"], keywords=["ＢＯＡＴ"])
        self.truth["clips"]["a"]["path"] = proposal["path"]
        proposal.update(state="renamed", resolved="ＢＯＡＴ", batch="b" * 24)

        counts = score(self.truth, self.export, self.export, review, run, 5, 7)
        self.assertEqual((counts["accepted"], counts["edited"]), (1, 0))

    def test_equal_hit_totals_preserve_gained_and_lost_queries_privately(self):
        from tests.test_tag_retrieval import reports

        run, review = reports(("", "", ""))
        self.truth["clips"]["a"]["tags"] = ["café", "river", "lane", "unfound"]
        self.row.update(id=run["analyzed_clips"][0]["id"], keywords=["river"])
        assisted = {**self.export, "rows": [{**self.row, "keywords": ["CAFÉ", "lane"]}]}
        self.row["ranges"] = [{"keywords": ["Cafe\u0301", "river"]}]
        report = score(self.truth, self.export, assisted, review, run, 5, 7)
        self.assertEqual(report["manual"]["exact_retrievals"], 2)
        self.assertEqual(report["assisted"]["exact_retrievals"], 2)
        self.assertEqual(
            report["model_proposals"],
            {"correct": 0, "wrong": 0, "missed": 4, "precision": None, "recall": 0, "f1": 0},
        )
        self.assertEqual(
            report["retrieval_comparison"],
            {"both": 1, "manual_only": 1, "assisted_only": 1, "neither": 1},
        )
        self.assertEqual(
            report["manual"].get("range_retrieval"),
            {"recovered_matches": 1, "extra_matches": 0, "gained_exact": 1, "lost_exact": 0},
        )
        self.assertEqual(
            report["assisted"].get("range_retrieval"),
            {"recovered_matches": 0, "extra_matches": 0, "gained_exact": 0, "lost_exact": 0},
        )
        self.assertNotIn("river", json.dumps(report))
        self.assertNotIn("retrieval_comparison", manual_baseline(self.truth, self.export, 5))

    def test_manual_precision_distinguishes_empty_predictions_from_wrong_predictions(self):
        for predictions, precision in (([], None), (["dog"], 0)):
            with self.subTest(predictions=predictions):
                self.row.update(keywords=predictions, ranges=[{"keywords": ["Cafe\u0301"]}])
                manual = manual_baseline(self.truth, self.export, 5)["manual"]
                self.assertEqual(manual["exact_retrievals"], 1)
                self.assertEqual(
                    (manual["precision"], manual["recall"], manual["f1"]), (precision, 0, 0)
                )

    def test_review_outcomes_track_clip_keyword_pairs_through_review(self):
        from tests.test_tag_retrieval import reports

        run, review = reports(("boat", "dog", "cat"), ("boat", "", ""))
        lost, renamed, retained, kept = review["proposals"]
        lost.update(state="dismissed", batch="a" * 24)
        renamed.update(state="renamed", resolved=" BIRD ", batch="b" * 24)
        retained.update(state="dismissed", batch="c" * 24)
        kept.update(state="accepted", resolved="boat", batch="d" * 24)
        self.row.update(id=lost["clip"], path=lost["path"])
        second = {**self.row, "id": kept["clip"], "path": kept["path"]}
        self.row["keywords"] = ["ＢＯＡＴ", "boat", "dog"]
        self.export["rows"].append(second)
        self.truth["clips"] = {
            "a": {"path": self.row["path"], "tags": ["ＢＯＡＴ", "bird", "café"]},
            "b": {"path": second["path"], "tags": ["boat", "ＢＯＡＴ", "deer"]},
        }
        final = {
            **self.row,
            "keywords": ["Bird", "ＣＡＴ", "fox", "FOX", "Cafe\u0301"],
            "ranges": [{"keywords": ["boat", "dog", "CAFE\u0301", "seal"]}],
        }
        assisted = {**self.export, "rows": [final, {**second, "keywords": [" ＢＯＡＴ "]}]}

        report = score(self.truth, self.export, assisted, review, run, 5, 7)
        for stage, rates in (
            ("manual", (0.5, 0.2, 2 / 7)),
            ("model_proposals", (0.5, 0.4, 4 / 9)),
            ("assisted", (0.6, 0.6, 0.6)),
        ):
            with self.subTest(stage=stage):
                measured = report[stage]
                self.assertEqual(tuple(measured[m] for m in ("precision", "recall", "f1")), rates)
        self.assertEqual(
            tuple(report["model_proposals"][m] for m in ("correct", "wrong", "missed")), (2, 2, 3)
        )
        self.assertEqual(
            report.get("review_outcomes"),
            {
                "correct_kept": 1,
                "correct_lost": 1,
                "missed_recovered": 2,
                "missed_remaining": 1,
                "incorrect_removed": 1,
                "incorrect_remaining": 1,
                "new_incorrect": 1,
            },
        )
        self.assertEqual((report["accepted"], report["edited"], report["dismissed"]), (1, 1, 2))
        self.assertEqual(report["incorrect_proposals"], report["assisted"]["wrong"])
        self.assertEqual(report["assisted"]["missed"], 2)
        self.assertEqual((report["incorrect_proposals"], report["missed_proposals"]), (2, 3))
        serialized = json.dumps(report)
        for private in (
            "boat",
            "bird",
            "fox",
            lost["path"],
            kept["path"],
            lost["clip"],
            kept["id"],
        ):
            self.assertNotIn(private, serialized)
        self.assertNotIn("review_outcomes", manual_baseline(self.truth, self.export, 5))
        self.assertNotIn("review_outcomes", inference_cost(run))

        # Further changes affect the final membership without changing the logged decisions.
        final["keywords"] = ["boat", "BIRD", "Cafe\u0301", "fox", "owl"]
        updated = score(self.truth, self.export, assisted, review, run, 5, 7)
        self.assertEqual(updated["model_proposals"], report["model_proposals"])
        self.assertEqual(
            updated["review_outcomes"],
            {
                "correct_kept": 2,
                "correct_lost": 0,
                "missed_recovered": 2,
                "missed_remaining": 1,
                "incorrect_removed": 2,
                "incorrect_remaining": 0,
                "new_incorrect": 2,
            },
        )

    def test_equal_retrieval_error_totals_preserve_distinct_clip_keyword_pairs(self):
        from tests.test_tag_retrieval import reports

        entries = (
            (["café"], ["river", "unlisted"], ["ＲＩＶＥＲ", "unlisted"]),
            (["café"], ["river"], ["CAFÉ", "summit"]),
            (["café"], ["Cafe\u0301", "summit"], ["River"]),
            (["river", "summit"], ["river", "summit", "café"], ["river", "summit", "café"]),
        )
        run, review = reports(*[("", "", "") for _ in entries])
        truth = {"clips": {}}
        manual = {**self.export, "rows": []}
        assisted = {**self.export, "rows": []}
        for i, (gold, before, after) in enumerate(entries):
            row = {
                **self.row,
                "id": run["analyzed_clips"][i]["id"],
                "path": f"private/{i}.mp4",
            }
            truth["clips"][str(i)] = {"path": row["path"], "tags": gold}
            manual["rows"].append({**row, "ranges": [{"keywords": before}]})
            assisted["rows"].append({**row, "ranges": [{"keywords": after}]})

        report = score(truth, manual, assisted, review, run, 5, 7)

        for side in ("manual", "assisted"):
            errors = report[side]["retrieval_errors"]
            self.assertEqual((errors["missing_matches"], errors["extra_matches"]), (2, 4))
        self.assertEqual(
            report.get("retrieval_error_comparison"),
            {
                "missing_matches": {"both": 1, "manual_only": 1, "assisted_only": 1},
                "extra_matches": {"both": 2, "manual_only": 2, "assisted_only": 2},
            },
        )
        serialized = json.dumps(report, ensure_ascii=False)
        for private in ("private/", "café", "river", "summit", "unlisted"):
            self.assertNotIn(private, serialized)
        self.assertNotIn("retrieval_error_comparison", manual_baseline(truth, manual, 5))

    def test_retrieval_errors_classify_reference_queries_and_count_clip_matches(self):
        entries = {
            "a.mp4": (
                ["canyon", "forest", "river", "summit", "trail"],
                ["forest", "river", "unlisted"],
            ),
            "b.mp4": (["canyon", "forest", "trail"], ["forest", "river", "trail"]),
            "c.mp4": (["forest"], ["river", "summit"]),
            "d.mp4": (["meadow"], ["meadow", "trail"]),
        }
        truth = {
            "clips": {path: {"path": path, "tags": gold} for path, (gold, _) in entries.items()}
        }
        export = {
            **self.export,
            "rows": [
                {**self.row, "id": f"{i:032x}", "path": path, "keywords": observed}
                for i, (path, (_, observed)) in enumerate(entries.items())
            ],
        }
        export["rows"][2]["ranges"] = [{"keywords": ["ＲＩＶＥＲ", "Summit"]}]

        report = manual_baseline(truth, export, 5)["manual"]

        self.assertEqual((report["queries"], report["exact_retrievals"]), (6, 1))
        self.assertEqual(
            report.get("retrieval_errors"),
            {
                "missing_only": 2,
                "extra_only": 1,
                "mixed": 2,
                "missing_matches": 5,
                "extra_matches": 4,
            },
        )
        serialized = json.dumps(report)
        for private in (*entries, "canyon", "river", "summit", "unlisted"):
            self.assertNotIn(private, serialized)

    def test_range_impact_counts_compensating_exact_changes_and_partial_matches(self):
        entries = {
            "private/a.mp4": (["café", "coast", "partial", "mixed"], ["coast"]),
            "private/b.mp4": (["partial", "mixed"], []),
            "private/c.mp4": ([], []),
        }
        truth = {
            "clips": {path: {"path": path, "tags": gold} for path, (gold, _) in entries.items()}
        }
        export = {
            **self.export,
            "rows": [
                {**self.row, "id": f"{i:032x}", "path": path, "keywords": observed}
                for i, (path, (_, observed)) in enumerate(entries.items())
            ],
        }
        export["rows"][0]["ranges"] = [
            {"keywords": ["CAFE\u0301", "COAST", "PARTIAL", "mixed", "unlisted"]},
            {"keywords": ["café", "ＰＡＲＴＩＡＬ"]},
        ]
        export["rows"][1]["ranges"] = [{"keywords": ["coast"]}, {"keywords": ["ＣＯＡＳＴ"]}]
        export["rows"][2]["ranges"] = [{"keywords": ["mixed", "unlisted"]}]

        report = manual_baseline(truth, export, 5)["manual"]

        self.assertEqual(report["exact_retrievals"], 1)
        self.assertEqual(report["whole_clip_exact_retrievals"], 1)
        self.assertEqual(
            report.get("range_retrieval"),
            {"recovered_matches": 3, "extra_matches": 2, "gained_exact": 1, "lost_exact": 1},
        )
        serialized = json.dumps(report, ensure_ascii=False)
        for private in (*entries, "café", "coast", "partial", "unlisted"):
            self.assertNotIn(private, serialized)

    def test_optional_ranges_and_repeated_normalized_keywords(self):
        before = manual_baseline(self.truth, self.export, 5)["manual"]
        self.assertEqual(before["exact_retrievals"], 0)
        self.assertEqual(
            before.get("range_retrieval"),
            {"recovered_matches": 0, "extra_matches": 0, "gained_exact": 0, "lost_exact": 0},
        )
        self.assertEqual(
            before.get("retrieval_errors"),
            {
                "missing_only": 1,
                "extra_only": 0,
                "mixed": 0,
                "missing_matches": 1,
                "extra_matches": 0,
            },
        )
        self.row["ranges"] = [{"keywords": ["CAFE\u0301"]}, {"keywords": ["Cafe\u0301"]}]
        after = manual_baseline(self.truth, self.export, 5)["manual"]
        self.assertEqual(
            after,
            {
                **before,
                "exact_retrievals": 1,
                "retrieval_errors": dict.fromkeys(before["retrieval_errors"], 0),
                "range_retrieval": {
                    "recovered_matches": 1,
                    "extra_matches": 0,
                    "gained_exact": 1,
                    "lost_exact": 0,
                },
            },
        )
        self.assertEqual(after["whole_clip_exact_retrievals"], 0)
        self.assertEqual(after["missed"], 1)

    def test_manual_scoring_reports_hash_matches_privately_and_rejects_contradictions(self):
        labeled = self.truth["clips"]["a"]
        labeled["sha256"] = "f" * 64
        self.row["keywords"] = labeled["tags"]
        with tempfile.TemporaryDirectory() as tmp:
            truth = Path(tmp) / "private-labels.json"
            manual = Path(tmp) / "private-export.json"
            truth.write_text(json.dumps(self.truth))
            args = ["evaluate", str(truth), str(manual), "--manual-only", "--manual-seconds", "5"]
            for hash_fields, matches in (({}, 0), ({"sha256": ""}, 0), ({"sha256": "F" * 64}, 1)):
                self.row.update(hash_fields)
                manual.write_text(json.dumps(self.export))
                with patch("sys.argv", args), redirect_stdout(io.StringIO()) as output:
                    evaluate()
                report = json.loads(output.getvalue())
                self.assertEqual(report["manual"]["correct"], 1)
                self.assertEqual(report["manual"]["reference_hash_matches"], matches)
                for private in (labeled["path"], labeled["sha256"], "F" * 64):
                    self.assertNotIn(private, output.getvalue())

            self.row["sha256"] = "e" * 64
            manual.write_text(json.dumps(self.export))
            with (
                patch("sys.argv", args),
                redirect_stdout(io.StringIO()) as output,
                self.assertRaises(SystemExit) as error,
            ):
                evaluate()
            self.assertEqual(output.getvalue(), "")
            for private in (labeled["path"], labeled["sha256"], self.row["sha256"], str(manual)):
                self.assertNotIn(private, str(error.exception))

    def test_reference_without_any_keyword_cannot_score_either_report(self):
        from tests.test_tag_retrieval import PAIR, reports

        run, review = reports(*PAIR)
        clips = [
            {**self.row, "id": clip["id"], "path": row["path"], "keywords": ["boat"]}
            for clip, row in zip(run["analyzed_clips"], review["proposals"])
        ]
        for row in review["proposals"]:
            row.update(state="dismissed", resolved=None)
            row.pop("batch", None)
        export = {**self.export, "rows": clips}
        paths = [clip["path"] for clip in clips]

        def truth(*tags):
            return {"clips": {p: {"path": p, "tags": t} for p, t in zip(paths, tags)}}

        for empty in (truth([], []), truth([])):
            with self.subTest(clips=len(empty["clips"])):
                rows = {**export, "rows": clips[: len(empty["clips"])]}
                with self.assertRaises(ValueError):
                    manual_baseline(empty, rows, 5)
                with self.assertRaises(ValueError):
                    score(empty, rows, rows, review, run, 5, 7)
        # A clip can have no relevant words when another clip supplies a query.
        partial = truth(["boat"], [])
        self.assertEqual(manual_baseline(partial, export, 5)["manual"]["queries"], 1)
        result = score(partial, export, export, review, run, 5, 7)
        self.assertEqual((result["manual"]["queries"], result["assisted"]["queries"]), (1, 1))

        with tempfile.TemporaryDirectory() as tmp:
            reference, manual = Path(tmp) / "labels.json", Path(tmp) / "export.json"
            reference.write_text(json.dumps(truth([], [])))
            manual.write_text(json.dumps(export))
            args = ["evaluate", str(reference), str(manual), "--manual-only"]
            with (
                patch("sys.argv", [*args, "--manual-seconds", "5"]),
                redirect_stdout(io.StringIO()) as output,
                self.assertRaises(SystemExit) as error,
            ):
                evaluate()
            self.assertEqual(output.getvalue(), "")
            self.assertIn("Trial incomplete", str(error.exception))

    def test_scoring_rejects_malformed_supplied_hash_even_without_a_counterpart(self):
        for row in (self.row, self.truth["clips"]["a"]):
            for digest in (
                None,
                False,
                0,
                "f" * 63,
                "g" * 64,
                "f" * 64 + "\n",
                "sha256:" + "f" * 64,
            ):
                with self.subTest(digest=digest), self.assertRaises(ValueError):
                    row["sha256"] = digest
                    manual_baseline(self.truth, self.export, 5)
            row.pop("sha256")

    def test_scoring_rejects_conflicting_hash_for_repeated_reference_path(self):
        labeled = self.truth["clips"]["a"]
        labeled["sha256"] = "f" * 64
        self.truth["clips"]["b"] = {"path": labeled["path"], "sha256": "e" * 64}
        with self.assertRaises(ValueError):
            manual_baseline(self.truth, self.export, 5)

    def test_paired_scoring_checks_each_pair_of_supplied_hashes(self):
        from tests.test_tag_retrieval import reports

        run, review = reports(("", "", ""))
        self.row.update(id=run["analyzed_clips"][0]["id"], keywords=["café"])
        labeled = self.truth["clips"]["a"]
        assisted_row = dict(self.row)
        assisted = {**self.export, "rows": [assisted_row]}
        matching, different = "f" * 64, "e" * 64

        def compare(reference, manual_hash, assisted_hash):
            for row, digest in zip(
                (labeled, self.row, assisted_row), (reference, manual_hash, assisted_hash)
            ):
                row["sha256"] = digest
            return score(self.truth, self.export, assisted, review, run, 5, 7)

        for inputs, expected in (
            (("", "", ""), (0, 0, 0)),
            ((matching, "", matching), (0, 1, 0)),
            (("", matching, matching), (0, 0, 1)),
            ((matching, matching, matching), (1, 1, 1)),
        ):
            with self.subTest(inputs=inputs):
                result = compare(*inputs)
                self.assertEqual(result["assisted"]["correct"], 1)
                self.assertEqual(
                    (
                        result["manual"]["reference_hash_matches"],
                        result["assisted"]["reference_hash_matches"],
                        result["export_hash_matches"],
                    ),
                    expected,
                )
        for inputs in (
            (matching, different, ""),
            (matching, "", different),
            ("", matching, different),
        ):
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                compare(*inputs)

    def test_malformed_range_keywords_fail_privately(self):
        with tempfile.TemporaryDirectory() as tmp:
            truth = Path(tmp) / "truth.json"
            manual = Path(tmp) / "sensitive.json"
            truth.write_text(json.dumps(self.truth))
            args = ["evaluate", str(truth), str(manual), "--manual-only", "--manual-seconds", "5"]
            for ranges in (
                None,
                {},
                ["sensitive"],
                [{}],
                [{"keywords": "sensitive"}],
                [{"keywords": ["sensitive", None]}],
                [{"keywords": []}] * 501,
            ):
                self.row["ranges"] = ranges
                manual.write_text(json.dumps(self.export))
                with (
                    self.subTest(ranges=ranges),
                    patch("sys.argv", args),
                    redirect_stdout(io.StringIO()) as output,
                    redirect_stderr(io.StringIO()) as errors,
                ):
                    with self.assertRaises(SystemExit) as error:
                        evaluate()
                    self.assertEqual(output.getvalue(), "")
                    self.assertNotIn("sensitive", errors.getvalue() + str(error.exception))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class TagWorkflowTests(unittest.TestCase):
    def invoke(self, home, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            status = main([*map(str, args), "--json", "--work-dir", str(home)])
        self.assertEqual(status, 0, output.getvalue())
        return json.loads(output.getvalue())

    def test_offline_search_matches_two_catalogs_with_repeated_basenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            generate(folder / "generated")
            drive = folder / "drive"
            drive.mkdir()
            for part in ("a", "b"):
                (folder / "generated" / part).rename(drive / part)
            gold = {
                "a/001.mp4": ["boat", "coast"],
                "b/001.mp4": ["boat"],
            }
            truth = {"clips": {p: {"path": p, "tags": terms} for p, terms in gold.items()}}
            manual, assisted = folder / "manual", folder / "assisted"
            for home in (manual, assisted):
                self.invoke(home, "scan", drive, "--volume", "Trial", "-r", "--profile", "light")
                ids = {r["path"]: r["id"] for r in self.invoke(home, "find")["items"]}
                self.assertEqual(ids.keys(), gold.keys())
                self.invoke(home, "decide", *ids.values(), "--keep", "--apply")

            def export(home):
                path = home.with_suffix(".json")
                self.invoke(home, "tags", "export", "--volume", "Trial", "--output", path)
                return json.loads(path.read_text())

            self.invoke(manual, "tag", "add", ids["a/001.mp4"], "--tag", "coast")
            # Only saved ranges supply both expected boat matches.
            for uid in ids.values():
                self.invoke(manual, "tag", "add", uid, "--in", 0, "--out", 1, "--tag", "BOAT")
            baseline = export(manual)
            with patch.object(local_model, "local") as local:
                runtime = local.return_value.__enter__.return_value
                runtime.inspect.return_value = DETAILS
                runtime.predict.return_value = {"boat": "subjects"}
                run = self.invoke(
                    assisted, "suggest-tags", "--model", NAME, "--frames", 1, "--apply"
                )
                self.assertEqual(runtime.predict.call_count, 2)
                for call in runtime.predict.call_args_list:
                    self.assertTrue(call.args[1].startswith(b"\xff\xd8"))
            proposals = self.invoke(assisted, "suggestions", "list")["proposals"]
            self.assertEqual(len(proposals), 2)
            self.invoke(assisted, "suggestions", "accept", proposals[0]["id"], "--apply")
            self.invoke(
                assisted, "suggestions", "rename", proposals[1]["id"], "--as", "ＢＯＡＴ", "--apply"
            )
            self.invoke(assisted, "tag", "add", ids["a/001.mp4"], "--tag", "Coast")
            # A range on the other clip spoils an otherwise exact coast search.
            self.invoke(
                assisted, "tag", "add", ids["b/001.mp4"], "--in", 0, "--out", 1, "--tag", "coast"
            )
            reviewed = self.invoke(assisted, "suggestions", "list", "--state", "all")
            # Range-only matches cannot establish that the approvals were applied.
            with self.assertRaises(ValueError):
                score(truth, baseline, baseline, reviewed, run, 60, 120)
            # Timings here exercise accounting only.
            trial = score(truth, baseline, export(assisted), reviewed, run, 60, 120)
            self.assertEqual(trial["manual"], manual_baseline(truth, baseline, 60)["manual"])
            self.assertEqual(trial["accepted"], 2)
            self.assertEqual(trial["edited"], 0)
            self.assertEqual(trial["manual"]["missed"], 2)
            self.assertEqual(trial["manual"]["whole_clip_exact_retrievals"], 1)
            self.assertEqual(trial["assisted"]["correct"], 3)
            self.assertEqual(trial["assisted"]["wrong"], 0)
            self.assertEqual(trial["assisted"]["whole_clip_exact_retrievals"], 2)
            self.assertEqual(
                trial["manual"].get("range_retrieval"),
                {"recovered_matches": 2, "extra_matches": 0, "gained_exact": 1, "lost_exact": 0},
            )
            self.assertEqual(
                trial["assisted"].get("range_retrieval"),
                {"recovered_matches": 0, "extra_matches": 1, "gained_exact": 0, "lost_exact": 1},
            )
            no_errors = {
                "missing_only": 0,
                "extra_only": 0,
                "mixed": 0,
                "missing_matches": 0,
                "extra_matches": 0,
            }
            self.assertEqual(trial["manual"].get("retrieval_errors"), no_errors)
            self.assertEqual(
                trial["assisted"].get("retrieval_errors"),
                {**no_errors, "extra_only": 1, "extra_matches": 1},
            )
            drive.rename(folder / "offline")
            for home in (manual, assisted):
                exact = set()
                for term in ("boat", "coast"):
                    expected = {p for p in gold if term in gold[p]}
                    found = self.invoke(home, "find", "--tag", term, "--offline-only")
                    observed = {row["path"] for row in found["items"]}
                    if home == assisted and term == "coast":
                        self.assertEqual(observed - expected, {"b/001.mp4"})
                        self.assertEqual(expected - observed, set())
                    if observed == expected:
                        exact.add(term)
                self.assertEqual(exact, {"boat", "coast"} if home == manual else {"boat"})
                self.assertEqual(trial[home.name]["exact_retrievals"], len(exact))
