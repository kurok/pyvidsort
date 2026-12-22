"""Validate routed tagging reports with synthetic clips and resource accounting."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import routing
from test_tag_retrieval import PAIR, reports
from tools.evaluate_tag_retrieval import score as retrieval_score
from tools.evaluate_tags import inference_cost, score
from tools.observe_tags import inference as observe_inference
from tools.observe_tags import main as observe

MIB = 1 << 20
LEGACY = "clip-disagreement-v1"
COVERAGE = "clip-coverage-v2"
EVIDENCE = "clip-evidence-v3"
TERRAIN = "clip-terrain-v4"
POLICY_PROMPTS = {
    LEGACY: "visible-mlx-v2",
    COVERAGE: "visible-mlx-v2",
    EVIDENCE: "visible-mlx-v3",
    TERRAIN: "visible-mlx-v4",
    "unknown": "visible-mlx-v2",
}
POLICY_DIGESTS = {
    LEGACY: "9069cd6871eb5e908cde8e3b843355b99be96317dc5519519650e74830ec41fa",
    COVERAGE: "c3a794875db0f54f93e94f6fc28326697a3fabaae91b0ef3b6a37d2784e5edbf",
    EVIDENCE: "430a764d169c8304c9ce5d4730f4c10d9394ff11633634df935d71599fc77e0c",
    TERRAIN: "0061dbe90a00a7f3b430c3fc835d26e1ff761f2310169c9bffd41e94a214f234",
    "unknown": "7bff2baf7b06a7116a5a07f6b786460585ce05ec8e2018c23c35297b2ff64a81",
}


def routed_reports(*clips, escalated=True, policy=routing.POLICY):
    run, review = reports(*clips)
    digests = {routing.FAST: "2" * 64, routing.SLOW: "3" * 64}
    first = {
        "clips": len(clips),
        "runtime_released": True,
        "runtime_memory": {"samples": 3, "peak_rss_bytes": 2 * MIB, "limit_exceeded": False},
        "mlx_peak_bytes": MIB,
        "digest": digests[routing.FAST],
    }
    stages = {routing.FAST: first}
    if escalated:
        stages[routing.SLOW] = {
            "clips": 1,
            "runtime_released": True,
            "runtime_memory": {"samples": 4, "peak_rss_bytes": MIB, "limit_exceeded": False},
            "mlx_peak_bytes": 3 * MIB,
            "digest": digests[routing.SLOW],
        }
    run.update(
        model=routing.AUTO,
        digest=POLICY_DIGESTS[policy],
        digests=digests,
        policy=policy,
        prompt_version=POLICY_PROMPTS[policy],
        escalated=int(escalated),
        stages=stages,
        mlx_peak_bytes=3 * MIB if escalated else MIB,
        model_bytes=3 * MIB,
        estimated_mib=3,
        runtime_memory={**first["runtime_memory"], "samples": 7 if escalated else 3},
    )
    producers = {}
    for i, clip in enumerate(run["analyzed_clips"]):
        reviewed = escalated and i == len(clips) - 1
        producer = routing.SLOW if reviewed else routing.FAST
        clip.update(producer=producer, reasons=["missing_category"] if reviewed else [])
        producers[clip["id"]] = producer
    for row in review["proposals"]:
        producer = producers[row["clip"]]
        row["evidence"].update(
            model=producer, digest=digests[producer], policy=policy, prompt=POLICY_PROMPTS[policy]
        )
    return run, review


def human_score(run, review):
    manual = []
    labels = {}
    for row in review["proposals"]:
        row.update(state="accepted", resolved=row["label"], batch="f" * 24)
        labels[row["path"]] = {"path": row["path"], "tags": [row["label"]]}
        manual.append(
            {
                "id": row["clip"],
                "volume": "synthetic",
                "path": row["path"],
                "bytes": 1,
                "keywords": [],
            }
        )
    export = {"schema": 1, "kind": "tags", "rows": manual}
    assisted = [{**row, "keywords": labels[row["path"]]["tags"]} for row in manual]
    return score({"clips": labels}, export, {**export, "rows": assisted}, review, run, 4, 5)


class AutoScoreTests(unittest.TestCase):
    def test_observer_accepts_auto_and_budgets_for_both_workers(self):
        with (
            patch("sys.argv", ["observe_tags", "--help"]),
            redirect_stdout(io.StringIO()) as output,
            self.assertRaises(SystemExit) as exit_,
        ):
            observe()
        self.assertEqual(exit_.exception.code, 0)
        self.assertIn(routing.AUTO, output.getvalue())

        report, _ = routed_reports(*PAIR)

        def synthetic_job(args):
            self.assertEqual(args.model, routing.AUTO)
            self.assertEqual(args.max_seconds, 240)
            self.assertEqual(args.max_mib, 24576)
            self.assertEqual(args.frames, 2)
            return report

        with patch("tools.observe_tags.run", synthetic_job):
            self.assertEqual(observe_inference(Path("synthetic-home"), routing.AUTO, 2), report)

    def test_mixed_costs_use_job_totals_and_redact_models_and_clips(self):
        run, _ = routed_reports(*PAIR)
        totals = inference_cost(run)
        self.assertEqual(totals["clips"], 2)
        self.assertEqual(totals["proposed"], 2)
        self.assertEqual(
            totals["runtime_memory"], {"samples": 7, "peak_rss_bytes": 2 * MIB, "max_mib": 3}
        )
        self.assertEqual(totals["mlx_peak_bytes"], 3 * MIB)
        self.assertEqual(totals["model_bytes"], 3 * MIB)
        self.assertTrue(totals["runtime_released"])
        output = json.dumps(totals)
        for private in (
            *run["digests"],
            *run["digests"].values(),
            run["digest"],
            routing.POLICY,
            run["analyzed_clips"][0]["id"],
            "stages",
            "producer",
        ):
            self.assertNotIn(private, output)

    def test_fresh_auto_can_skip_review_or_complete_with_no_review_labels(self):
        fast, _ = routed_reports(*PAIR, escalated=False)
        self.assertEqual(inference_cost(fast)["runtime_memory"]["samples"], 3)
        empty_review, _ = routed_reports(PAIR[0], ("", "", ""))
        self.assertEqual(inference_cost(empty_review)["proposed"], 1)

    def test_mixed_retrieval_and_human_scoring_follow_each_final_producer(self):
        run, review = routed_reports(*PAIR)
        self.assertEqual(retrieval_score(run, review)["strict_top1"], 2)
        result = human_score(run, review)
        self.assertEqual(result["accepted"], 2)
        self.assertEqual(result["incorrect_proposals"], 0)

    def test_scores_archived_and_current_routing_policies(self):
        for policy, reasons in (
            (LEGACY, ["missing_category", "low_overlap"]),
            (COVERAGE, ["missing_category", "low_overlap"]),
            (COVERAGE, ["sparse_context"]),
            (COVERAGE, ["motion_scale_only"]),
            (EVIDENCE, ["missing_category", "low_overlap"]),
            (EVIDENCE, ["sparse_context"]),
            (EVIDENCE, ["motion_scale_only"]),
            (TERRAIN, ["missing_category", "low_overlap"]),
            (TERRAIN, ["sparse_context"]),
            (TERRAIN, ["motion_scale_only"]),
        ):
            with self.subTest(policy=policy, reasons=reasons):
                run, review = routed_reports(*PAIR, policy=policy)
                run["analyzed_clips"][1]["reasons"] = reasons
                totals = inference_cost(run)
                self.assertEqual(totals["clips"], 2)
                for private in (policy, "reasons", *reasons):
                    self.assertNotIn(private, json.dumps(totals))
                self.assertEqual(retrieval_score(run, review)["strict_top1"], 2)
                self.assertEqual(human_score(run, review)["accepted"], 2)

    def test_rejects_incompatible_routing_reasons_in_all_scorers(self):
        for policy, reasons in (
            (LEGACY, ["sparse_context"]),
            (LEGACY, ["motion_scale_only"]),
            (COVERAGE, ["missing_category", "sparse_context"]),
            (COVERAGE, ["motion_scale_only", "low_overlap"]),
            (COVERAGE, ["sparse_context", "motion_scale_only"]),
            (COVERAGE, ["sparse_context", "sparse_context"]),
            (COVERAGE, [["sparse_context"]]),
            (COVERAGE, "sparse_context"),
            (EVIDENCE, ["missing_category", "sparse_context"]),
            (EVIDENCE, ["sparse_context", "motion_scale_only"]),
            (TERRAIN, ["missing_category", "sparse_context"]),
            (TERRAIN, ["sparse_context", "motion_scale_only"]),
        ):
            with self.subTest(policy=policy, reasons=reasons):
                run, review = routed_reports(*PAIR, policy=policy)
                run["analyzed_clips"][1]["reasons"] = reasons
                with self.assertRaises(ValueError):
                    inference_cost(run)
                for scorer in (retrieval_score, human_score):
                    with self.assertRaises(ValueError):
                        scorer(run, review)

    def test_rejects_forged_and_malformed_policies_in_all_scorers(self):
        for policy, digest_policy in (
            (LEGACY, COVERAGE),
            (COVERAGE, LEGACY),
            (COVERAGE, EVIDENCE),
            (EVIDENCE, COVERAGE),
            (EVIDENCE, TERRAIN),
            (TERRAIN, EVIDENCE),
            ("unknown", "unknown"),
            ([EVIDENCE], EVIDENCE),
            (None, EVIDENCE),
        ):
            with self.subTest(policy=policy, digest_policy=digest_policy):
                run, review = routed_reports(*PAIR, policy=digest_policy)
                run["policy"] = policy
                if isinstance(policy, str):
                    run["prompt_version"] = POLICY_PROMPTS[policy]
                for row in review["proposals"]:
                    row["evidence"].update(policy=policy, prompt=run["prompt_version"])
                with self.assertRaises(ValueError):
                    inference_cost(run)
                for scorer in (retrieval_score, human_score):
                    with self.assertRaises(ValueError):
                        scorer(run, review)

    def test_rejects_wrong_routing_prompt_even_when_proposals_match(self):
        for policy, prompt in (
            (LEGACY, "visible-mlx-v3"),
            (COVERAGE, "visible-mlx-v3"),
            (EVIDENCE, "visible-mlx-v2"),
            (EVIDENCE, "visible-mlx-v4"),
            (TERRAIN, "visible-mlx-v3"),
        ):
            with self.subTest(policy=policy, prompt=prompt):
                run, review = routed_reports(*PAIR, policy=policy)
                run["prompt_version"] = prompt
                for row in review["proposals"]:
                    row["evidence"]["prompt"] = prompt
                with self.assertRaises(ValueError):
                    inference_cost(run)
                for scorer in (retrieval_score, human_score):
                    with self.assertRaises(ValueError):
                        scorer(run, review)

    def test_rejects_missing_routing_policy_for_routed_only_prompts(self):
        for policy in (EVIDENCE, TERRAIN):
            with self.subTest(policy=policy):
                run, review = routed_reports(*PAIR, policy=policy)
                del run["policy"]
                for row in review["proposals"]:
                    del row["evidence"]["policy"]
                with self.assertRaises(ValueError):
                    inference_cost(run)
                for scorer in (retrieval_score, human_score):
                    with self.assertRaises(ValueError):
                        scorer(run, review)

    def test_rejects_routed_only_prompts_for_both_standalone_models(self):
        for model in (routing.FAST, routing.SLOW):
            for policy in (EVIDENCE, TERRAIN):
                prompt = POLICY_PROMPTS[policy]
                with self.subTest(model=model, prompt=prompt):
                    run, review = reports(*PAIR)
                    run.update(model=model, prompt_version=prompt)
                    for row in review["proposals"]:
                        row["evidence"].update(model=model, prompt=prompt)
                    with self.assertRaises(ValueError):
                        inference_cost(run)
                    for scorer in (retrieval_score, human_score):
                        with self.assertRaises(ValueError):
                            scorer(run, review)

    def test_rejects_mixed_fallback_sources_under_each_policy(self):
        for policy in (LEGACY, COVERAGE, EVIDENCE, TERRAIN):
            for scorer in (retrieval_score, human_score):
                with self.subTest(policy=policy, scorer=scorer), self.assertRaises(ValueError):
                    run, review = routed_reports(*PAIR, policy=policy)
                    review["proposals"][1]["evidence"]["moments"][0]["source"] = "original"
                    scorer(run, review)

    def test_rejects_wrong_producer_digest_prompt_and_policy_in_both_review_tools(self):
        for policy, other in (
            (LEGACY, EVIDENCE),
            (COVERAGE, EVIDENCE),
            (EVIDENCE, COVERAGE),
            (TERRAIN, EVIDENCE),
        ):
            for scorer in (retrieval_score, human_score):
                for field, value in (
                    ("model", routing.FAST),
                    ("digest", "2" * 64),
                    ("prompt", POLICY_PROMPTS[other]),
                    ("policy", other),
                    ("policy", None),
                ):
                    with (
                        self.subTest(policy=policy, scorer=scorer, field=field),
                        self.assertRaises(ValueError),
                    ):
                        run, review = routed_reports(*PAIR, policy=policy)
                        review["proposals"][1]["evidence"][field] = value
                        scorer(run, review)

    def test_rejects_forged_or_incomplete_routing_records(self):
        for field, value in (
            ("digest", "a" * 64),
            ("digests", {routing.FAST: "2" * 64}),
            ("policy", "unknown"),
            ("prompt_version", "visible-mlx-v1"),
            ("escalated", 0),
            ("escalated", True),
            ("stages", {}),
            ("status", "partial"),
            ("analyzed", 1),
            ("reused", 1),
            ("skipped", "not completed"),
            ("model", routing.FAST),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                run, _ = routed_reports(*PAIR)
                inference_cost({**run, field: value})
        for index, field, value in (
            (0, "producer", routing.AUTO),
            (0, "reasons", ["missing_category"]),
            (1, "reasons", []),
            (1, "reasons", ["invented"]),
            (1, "reasons", [None]),
        ):
            with self.subTest(index=index, field=field, value=value), self.assertRaises(ValueError):
                run, _ = routed_reports(*PAIR)
                run["analyzed_clips"][index][field] = value
                inference_cost(run)

    def test_rejects_per_stage_and_aggregate_accounting_forgery(self):
        for worker, field, value in (
            (None, "runtime_released", False),
            (
                None,
                "runtime_memory",
                {"samples": 6, "peak_rss_bytes": 2 * MIB, "limit_exceeded": False},
            ),
            (None, "mlx_peak_bytes", 2 * MIB),
            (None, "estimated_mib", 4),
            (routing.FAST, "clips", 1),
            (routing.SLOW, "clips", True),
            (routing.SLOW, "digest", "2" * 64),
            (routing.SLOW, "runtime_released", False),
            (routing.SLOW, "mlx_peak_bytes", 4 * MIB),
            (
                routing.SLOW,
                "runtime_memory",
                {"samples": 4, "peak_rss_bytes": MIB, "limit_exceeded": True},
            ),
            (
                routing.SLOW,
                "runtime_memory",
                {"samples": 4, "peak_rss_bytes": 4 * MIB, "limit_exceeded": False},
            ),
        ):
            with (
                self.subTest(worker=worker, field=field, value=value),
                self.assertRaises(ValueError),
            ):
                run, _ = routed_reports(*PAIR)
                target = run["stages"][worker] if worker else run
                target[field] = value
                inference_cost(run)
