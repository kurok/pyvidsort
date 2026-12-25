import io
import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing, nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import batch, cli, visual
from tools import evaluate_accuracy as trial


class AdaptiveCliTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "media"
        self.root.mkdir()
        self.work = self.base / "work"
        patcher = patch.object(cli, "media_job", return_value=nullcontext())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.report = {
            "aligned": True,
            "comparison_version": visual.COMPARISON_VERSION,
            "eligible": 2,
            "insufficient": [],
            "skipped": [],
            "reused": 0,
            "sources": {"lrf": 2},
            "fallbacks": {},
            "preview_review_bytes": 0,
            "pairs": [],
            "weak_pairs": [
                {
                    "paths": ["synthetic-a.mp4", "synthetic-b.mp4"],
                    "weak_reason": "visual_edit",
                    "edit_check": {
                        "status": "changed",
                        "ranges": [{"start": 37.25, "end": 37.50}],
                        "windows": [[37, 38]],
                        "screened_seconds": 60,
                        "omitted_windows": 2,
                    },
                }
            ],
            "edit_checks": {
                "adaptive": True,
                "screen_hz": 8,
                "rate_hz": 16,
                "candidate_clips": 2,
                "checked_clips": 2,
                "reused_clips": 1,
                "sources": {"lrf": 2, "synthetic-a.mp4": 1},
                "changed_pairs": 1,
                "inconclusive_pairs": 0,
                "sampled_seconds": 120,
                "refined_seconds": 2,
                "fallbacks": {"synthetic-a.mp4": "fixture diagnostic"},
            },
        }

    def duplicates(self, *flags, code=0):
        output = io.StringIO()
        with redirect_stdout(output):
            actual = cli.main(
                ["duplicates", "--volume", "Fixture", "--work-dir", str(self.work), *flags]
            )
        self.assertEqual(actual, code, output.getvalue())
        return output.getvalue()

    def similarity(self, *_args, **options):
        self.assertTrue(options["adaptive"])
        self.assertTrue(options["check_edits"])
        self.assertTrue(options["aligned"])
        return self.report

    def test_adaptive_implies_aligned_edit_checks(self):
        with patch.object(cli, "similar", side_effect=self.similarity):
            for explicit in ((), ("--aligned", "--check-edits")):
                with self.subTest(explicit=explicit):
                    result = json.loads(
                        self.duplicates("--similar", "--adaptive", "--json", *explicit)
                    )
                    self.assertEqual(result["weak_pairs"], self.report["weak_pairs"])

    def test_adaptive_requires_similar(self):
        result = json.loads(self.duplicates("--exact", "--adaptive", "--json", code=2))
        self.assertIn("--adaptive requires --similar", result["errors"][0]["error"])
        self.assertFalse(self.work.exists())

    def test_adaptive_display_describes_screening_and_refinement(self):
        with patch.object(cli, "similar", side_effect=self.similarity):
            output = self.duplicates("--similar", "--adaptive")
        self.assertIn("8 Hz", output)
        self.assertIn("16 Hz", output)
        self.assertIn("2.00 seconds", output)
        self.assertIn("37.25–37.50s", output)
        self.assertNotIn("up to 8 seconds", output)

    def test_adaptive_pair_reports_show_screening_and_omitted_refinements(self):
        for status in ("changed", "no_change_detected"):
            with self.subTest(status=status):
                pair = self.report["weak_pairs"][0]
                if status == "no_change_detected":
                    pair["edit_check"].update(status=status, ranges=[])
                    self.report["weak_pairs"] = []
                    self.report["pairs"] = [
                        {
                            **pair,
                            "mean_similarity": 0.95,
                            "evidence": [],
                            "media": [],
                            "differences": [],
                            "uncertainty": "Fixture",
                        }
                    ]
                with patch.object(cli, "similar", side_effect=self.similarity):
                    output = self.duplicates("--similar", "--adaptive")
                self.assertIn("Screened 60.00 seconds", output)
                self.assertIn("Refinement windows 37.00–38.00s", output)
                self.assertIn("2 additional refinement windows omitted", output)

    def assert_edit_aggregates(self, result):
        for key, value in (
            ("adaptive", True),
            ("screen_hz", 8),
            ("rate_hz", 16),
            ("sampled_seconds", 120),
            ("refined_seconds", 2),
            ("checked_clips", 2),
            ("reused_clips", 1),
            ("sources", {"lrf": 2}),
        ):
            self.assertEqual(result["edit_checks"][key], value)

    def test_redaction_keeps_adaptive_aggregates(self):
        with patch.object(cli, "similar", side_effect=self.similarity):
            output = self.duplicates("--similar", "--adaptive", "--redact")
        result = json.loads(output)
        self.assert_edit_aggregates(result)
        self.assertEqual(result["edit_checks"]["fallbacks_count"], 1)
        self.assertNotIn(".mp4", output)
        self.assertNotIn("fixture diagnostic", output)

    def test_adaptive_display_shows_videotoolbox_request(self):
        self.report["edit_checks"]["decoder_request"] = "videotoolbox"
        with patch.object(cli, "similar", side_effect=self.similarity):
            output = self.duplicates("--similar", "--adaptive")
        self.assertIn("requested VideoToolbox", output)

    def test_redaction_only_includes_known_decoder_requests(self):
        for request in ("software", "videotoolbox", "/private/decoder", ["private"]):
            self.report["edit_checks"]["decoder_request"] = request
            with (
                self.subTest(request=request),
                patch.object(cli, "similar", side_effect=self.similarity),
            ):
                output = self.duplicates("--similar", "--adaptive", "--redact")
            checks = json.loads(output)["edit_checks"]
            if request in ("software", "videotoolbox"):
                self.assertEqual(checks.get("decoder_request"), request)
            else:
                self.assertNotIn("decoder_request", checks)
                self.assertNotIn("private", output)

    def test_batch_status_reuses_only_the_current_decoder_request(self):
        with (
            closing(sqlite3.connect(":memory:")) as db,
            patch.object(sys, "platform", "darwin"),
            patch.dict(os.environ),
        ):
            db.execute("CREATE TABLE steps(job,root,stage,version,data, UNIQUE(job,root,stage))")
            for root, request in (
                ("legacy", None),
                ("software", "software"),
                ("vt", "videotoolbox"),
            ):
                report = {
                    "comparison_version": visual.COMPARISON_VERSION,
                    "edit_checks": {"decoder_request": request} if request else {},
                }
                step = {"volume": root, "stage": "adaptive", "state": "ok", "report": report}
                batch.save(db, "job", root, "adaptive", "stamp", step)
            os.environ.pop("PYVIDSORT_VIDEOTOOLBOX", None)
            self.assertEqual(
                set(batch.status(db, "job")), {("legacy", "adaptive"), ("software", "adaptive")}
            )
            os.environ["PYVIDSORT_VIDEOTOOLBOX"] = "1"
            self.assertEqual(set(batch.status(db, "job")), {("vt", "adaptive")})

    def test_batch_status_keeps_an_adaptive_failure_without_a_report(self):
        with (
            closing(sqlite3.connect(":memory:")) as db,
            patch.object(sys, "platform", "darwin"),
            patch.dict(os.environ, PYVIDSORT_VIDEOTOOLBOX="1"),
        ):
            db.execute("CREATE TABLE steps(job,root,stage,version,data, UNIQUE(job,root,stage))")
            failure = {"volume": "Fixture", "stage": "adaptive", "state": "error"}
            failure["error"] = "Volume offline"
            batch.save(db, "job", "Fixture", "adaptive", "stamp", failure)
            self.assertEqual(
                batch.status(db, "job").get(("Fixture", "adaptive")), ("stamp", failure)
            )

    @patch.dict(os.environ, PYVIDSORT_VIDEOTOOLBOX="0")
    def test_batch_adaptive_requires_probe_profile_and_rejects_stale_results(self):
        job = self.base / "job.json"
        spec = {
            "schema": 1,
            "stages": ["scan", "adaptive"],
            "roots": [{"name": "Fixture", "path": "media"}],
        }
        job.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "Use light or deep inventory"):
            batch.load(job)
        spec["roots"][0]["profile"] = "light"
        job.write_text(json.dumps(spec))
        loaded = batch.load(job)
        args = batch.invocation(cli.parser, self.work, loaded["roots"][0], "adaptive", {})
        self.assertTrue(args.similar)
        self.assertTrue(args.adaptive)

        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE steps(job,root,stage,version,data, UNIQUE(job,root,stage))")
            step = {"volume": "Fixture", "stage": "adaptive", "state": "ok", "report": self.report}
            batch.save(db, "job", "Fixture", "adaptive", "stamp", step)
            self.assertIn(("Fixture", "adaptive"), batch.status(db, "job"))
            with patch.object(visual, "COMPARISON_VERSION", visual.COMPARISON_VERSION + 1):
                self.assertNotIn(("Fixture", "adaptive"), batch.status(db, "job"))

    def test_evaluation_rejects_prepare_before_starting_a_trial(self):
        worksheet = self.base / "worksheet.json"
        with self.assertRaises(ValueError):
            trial.measure(self.root, worksheet, create=True, adaptive=True)
        with (
            patch(
                "sys.argv", ["accuracy", str(self.root), str(worksheet), "--prepare", "--adaptive"]
            ),
            redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit) as stop,
        ):
            trial.main()
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("--adaptive cannot be used with --prepare", errors.getvalue())
        self.assertFalse(worksheet.exists())

    def evaluate_adaptive(self, names):
        worksheet = self.base / "worksheet.json"
        for name in names:
            (self.root / name).write_text(name)
        run_stage = trial.run

        def stage(args):
            common = {"complete": True, "errors": [], "metrics": {}, "sources": {}, "fallbacks": {}}
            if args.command == "duplicates" and args.similar:
                self.assertTrue(args.adaptive)
                return {
                    **common,
                    **self.report,
                    "mode": "auto",
                    "coverage": dict.fromkeys(names),
                    "truncated": 0,
                    "comparisons": len(self.report["pairs"]) + len(self.report["weak_pairs"]),
                }
            if args.command == "quality":
                return {
                    **common,
                    "cache_bytes": 0,
                    "clips": [{"path": p, "windows": [{"penalties": {}}]} for p in names],
                }
            return run_stage(args)

        with (
            patch("pyvidsort.media.tool", return_value="ffprobe fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 60, "streams": []}),
            patch.object(trial, "run", side_effect=stage),
        ):
            trial.measure(self.root, worksheet, create=True)
            labels = json.loads(worksheet.read_text())
            for name, clip in labels["clips"].items():
                clip.update(exact=name, picture="fixture picture label", flags={})
            worksheet.write_text(json.dumps(labels))
            with (
                patch("sys.argv", ["accuracy", str(self.root), str(worksheet), "--adaptive"]),
                redirect_stdout(io.StringIO()) as output,
            ):
                trial.main()
        return output.getvalue()

    def test_evaluation_scores_changed_pairs_separately_and_prints_aggregates(self):
        names = self.report["weak_pairs"][0]["paths"]
        self.report["edit_checks"]["decoder_request"] = "videotoolbox"
        payload = self.evaluate_adaptive(names)
        result = json.loads(payload)
        self.assert_edit_aggregates(result)
        self.assertEqual(result["edit_checks"]["decoder_request"], "videotoolbox")
        self.assertEqual(result["visual"]["misses"], 1)
        self.assertEqual(result["weak"]["hits"], 1)
        for private in (str(self.root), *names, "fixture picture label", "ranges"):
            self.assertNotIn(private, payload)

    def add_incompatible_adaptive_pair(self):
        a, b = self.report["weak_pairs"][0]["paths"]
        c = "synthetic-c.mp4"
        self.report["weak_pairs"].append(
            {
                "paths": [b, c],
                "weak_reason": "edit_check_incomplete",
                "edit_check": {
                    "status": "inconclusive",
                    "reason": "Durations or sample counts differ",
                    "reason_code": "incompatible_timeline",
                    "ranges": [],
                },
            }
        )
        self.report["edit_checks"].update(candidate_clips=3, inconclusive_pairs=1)
        return [a, b, c]

    def test_evaluation_accounts_for_incompatible_participant(self):
        names = self.add_incompatible_adaptive_pair()
        payload = self.evaluate_adaptive(names)
        result = json.loads(payload)
        self.assertEqual(result["edit_checks"]["checked_clips"], 2)
        self.assertEqual(result["edit_checks"]["inconclusive_pairs"], 1)
        self.assertEqual(result["weak"]["hits"], 2)
        for private in (*names, "reason_code", "incompatible_timeline"):
            self.assertNotIn(private, payload)

    def test_evaluation_rejects_candidate_with_no_edit_evidence(self):
        names = self.add_incompatible_adaptive_pair()
        missing = "synthetic-d.mp4"
        self.report["weak_pairs"].append({"paths": [names[0], missing]})
        self.report["edit_checks"]["candidate_clips"] = 4
        with self.assertRaisesRegex(SystemExit, "No score") as stop:
            self.evaluate_adaptive([*names, missing])
        self.assertNotIn(missing, str(stop.exception))
