"""Exercise the retrieval trial with generated local reports."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def reports(*clips):
    """Each clip is an early, middle and late sequence of visible terms."""
    run = {
        "analyzed": len(clips),
        "applied": True,
        "command": "suggest-tags",
        "digest": "a" * 64,
        "errors": [],
        "fits": True,
        "model": "gemma4-fast",
        "prompt_version": "visible-mlx-v2",
        "reused": 0,
        "schema": 1,
        "runtime": "mlx-vlm",
        "runtime_released": True,
        "mlx_peak_bytes": 3 << 20,
        "runtime_memory": {"samples": 3, "peak_rss_bytes": 2 << 20, "limit_exceeded": False},
        "max_mib": 3,
        "model_bytes": 1 << 20,
        "review_growth_bytes": 0,
        "metrics": {"cpu_seconds": 1.1, "elapsed_seconds": 0.8, "peak_rss_bytes": 4 << 20},
        "selected": len(clips),
        "status": "ok",
        "analyzed_clips": [],
    }
    review = {
        "applied": False,
        "command": "suggestions",
        "status": "ok",
        "proposals": [],
        "schema": 1,
    }
    for ordinal, frames in enumerate(clips, 1):
        frames = [
            ((frame,) if frame else ()) if isinstance(frame, str) else frame for frame in frames
        ]
        clip = {"id": f"{ordinal:032x}", "proposal_ids": []}
        run["analyzed_clips"].append(clip)
        for label in dict.fromkeys(label for frame in frames for label in frame):
            uid = f"{len(review['proposals']) + 1:024x}"
            clip["proposal_ids"].append(uid)
            review["proposals"].append(
                {
                    "id": uid,
                    "clip": clip["id"],
                    "label": label,
                    "category": "subjects",
                    "state": "pending",
                    "resolved": None,
                    "batch": None,
                    "path": f"synthetic-secret-folder/{ordinal}.mp4",
                    "evidence": {
                        "digest": run["digest"],
                        "model": run["model"],
                        "prompt": run["prompt_version"],
                        "moments": [
                            {"source": "lrf", "at": at}
                            for at, frame in enumerate(frames)
                            if label in frame
                        ],
                    },
                }
            )
    run["proposed"] = len(review["proposals"])
    return run, review


PAIR = (("boat", "boat", "boat"), ("dog", "dog", "dog"))


class TagRetrievalTests(unittest.TestCase):
    @staticmethod
    def score(run, review):
        from tools.evaluate_tag_retrieval import score

        return score(run, review)

    def test_only_outer_terms_enter_candidate_and_jaccard_penalizes_extra_terms(self):
        result = self.score(
            *reports((("boat", "ship"), "boat", ("boat",)), ("boat", "dog", "boat"))
        )
        self.assertEqual(
            result,
            {
                "candidates": 2,
                "queries": 2,
                "strict_top1": 0,
                "top1_ties": 0,
                "top1_misses": 2,
                "strict_top3": 1,
            },
        )

    def test_ties_are_order_independent_and_entire_tie_must_fit_top_three(self):
        for size, top3 in ((3, 3), (4, 0)):
            with self.subTest(size=size):
                run, review = reports(*([("boat", "boat", "boat")] * size))
                result = self.score(run, review)
                self.assertEqual(result["strict_top1"], 0)
                self.assertEqual(result["top1_ties"], size)
                self.assertEqual(result["top1_misses"], 0)
                self.assertEqual(result["strict_top3"], top3)
                review["proposals"].reverse()
                for row in review["proposals"]:
                    row["evidence"]["moments"].reverse()
                run["analyzed_clips"].reverse()
                self.assertEqual(self.score(run, review), result)

    def test_coverage_requires_every_frame_of_every_completed_clip(self):
        for incomplete in (("", "", ""), ("boat", "", "boat"), ("boat", "boat", "ship", "ship")):
            with (
                self.subTest(incomplete=incomplete),
                self.assertRaisesRegex(ValueError, "coverage"),
            ):
                self.score(*reports(incomplete, PAIR[1]))

    def test_validates_fresh_run_and_clip_count(self):
        for run_field, value in (
            ("applied", False),
            ("reused", 1),
            ("skipped", "synthetic-secret"),
            ("errors", [{"error": "synthetic-secret"}]),
            ("model", "unapproved-model"),
            ("digest", "bad-digest"),
        ):
            with self.subTest(run_field=run_field):
                run, review = reports(*PAIR)
                run[run_field] = value
                with self.assertRaises(ValueError) as caught:
                    self.score(run, review)
                self.assertNotIn(str(value), str(caught.exception))
        for count in (1, 101):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.score(*reports(*([PAIR[0]] * count)))

    def test_both_reports_require_integer_schema_one(self):
        for side in (0, 1):
            for schema in (None, 2, True, 1.0):
                with self.subTest(side=side, schema=schema), self.assertRaises(ValueError):
                    pair = reports(*PAIR)
                    if schema is None:
                        del pair[side]["schema"]
                    else:
                        pair[side]["schema"] = schema
                    self.score(*pair)

    def test_run_requires_valid_cost_and_runtime_accounting(self):
        for field, value in (
            ("runtime_released", False),
            ("runtime_memory", {"samples": 1, "peak_rss_bytes": 1, "limit_exceeded": True}),
            ("mlx_peak_bytes", 4 << 20),
            ("model_bytes", 0),
            ("metrics", {"elapsed_seconds": -1, "cpu_seconds": 0.1, "peak_rss_bytes": 1}),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                run, review = reports(*PAIR)
                self.score({**run, field: value}, review)

    def test_distinct_clip_ids_cannot_share_one_path(self):
        run, review = reports(*PAIR)
        first, second = review["proposals"]
        second["path"] = first["path"]
        with self.assertRaises(ValueError):
            self.score(run, review)

    def test_rejects_a_resolution_preview_even_when_proposals_are_pending(self):
        for resolution in (None, "boat"):
            with self.subTest(resolution=resolution), self.assertRaises(ValueError):
                run, review = reports(*PAIR)
                review["proposals"][0]["resolution"] = resolution
                self.score(run, review)

    def test_limits_labels_per_category_at_each_timestamp(self):
        frames = (("boat", "ship", "dog"), ("boat", "cat"), "boat")
        run, review = reports(frames, PAIR[1])
        self.assertEqual(self.score(run, review)["queries"], 2)
        cat = next(row for row in review["proposals"] if row["label"] == "cat")
        cat["evidence"]["moments"].append({"source": "lrf", "at": 0})
        with self.assertRaises(ValueError):
            self.score(run, review)

    def test_review_rejects_mismatches_and_duplicate_or_missing_rows(self):
        for target, field, value in (
            ("row", "state", "accepted"),
            ("row", "clip", "synthetic-secret-clip"),
            ("row", "category", "actions"),
            ("row", "label", "synthetic-secret-label"),
            ("row", "id", "synthetic-secret-id"),
            ("row", "resolved", "synthetic-secret-resolution"),
            ("row", "batch", "synthetic-secret-batch"),
            ("evidence", "model", "synthetic-secret-model"),
            ("evidence", "digest", "synthetic-secret-digest"),
            ("evidence", "prompt", "synthetic-secret-prompt"),
            ("moment", "source", "original"),
            ("moment", "at", True),
            ("moment", "at", -1),
            ("moment", "at", float("inf")),
            ("moment", "at", 1),
        ):
            with self.subTest(target=target, field=field, value=value):
                run, review = reports(*PAIR)
                row = review["proposals"][0]
                evidence = row["evidence"]
                {"row": row, "evidence": evidence, "moment": evidence["moments"][0]}[target][
                    field
                ] = value
                with self.assertRaises(ValueError) as caught:
                    self.score(run, review)
                self.assertNotIn("synthetic-secret", str(caught.exception))
        run, review = reports(*PAIR)
        review["proposals"][1] = review["proposals"][0]
        with self.assertRaises(ValueError):
            self.score(run, review)
        review["proposals"].pop()
        with self.assertRaises(ValueError):
            self.score(run, review)

    def test_malformed_structures_raise_only_sanitized_errors(self):
        run, review = reports(*PAIR)
        for args in (([], review), (run, None), ({"analyzed": ["synthetic-secret"]}, review)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError) as caught:
                    self.score(*args)
                self.assertNotIn("synthetic-secret", str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)

    def test_cli_prints_only_aggregates_and_redacts_file_errors(self):
        run, review = reports(*PAIR)
        with tempfile.TemporaryDirectory() as directory:
            run_path = Path(directory) / "synthetic-secret-run.json"
            rows_path = Path(directory) / "synthetic-secret-proposals.json"
            run_path.write_text(json.dumps(run), encoding="utf-8")
            rows_path.write_text(json.dumps(review), encoding="utf-8")
            cmd = [
                sys.executable,
                "-m",
                "tools.evaluate_tag_retrieval",
                str(run_path),
                str(rows_path),
            ]
            result = subprocess.run(cmd, check=False, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                json.loads(result.stdout),
                {
                    "candidates": 2,
                    "queries": 2,
                    "strict_top1": 2,
                    "top1_ties": 0,
                    "top1_misses": 0,
                    "strict_top3": 2,
                },
            )
            for bad_report in (None, '{"synthetic-secret":', '{"status":"ok","status":"ok"}'):
                if bad_report is None:
                    rows_path.unlink()
                else:
                    rows_path.write_text(bad_report, encoding="utf-8")
                result = subprocess.run(cmd, check=False, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("synthetic-secret", result.stderr)
                self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
