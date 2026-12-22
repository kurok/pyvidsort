"""Benchmark validity and redaction with disposable stage reports."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import benchmark_readonly as benchmark


class CoverageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.source = base / "private-video"
        self.source.mkdir()
        self.home = base / "work"
        self.home.mkdir()
        self.master = "private.mp4"
        self.proxy = "private.lrf"
        (self.source / self.master).write_bytes(b"original")
        (self.source / self.proxy).write_bytes(b"preview")
        self.coverage = {self.master: {"source": "original"}}
        self.incomplete = set()
        self.reads = []

    def stage(self, home, command, *args, **kwargs):
        home.mkdir(exist_ok=True)
        (home / "catalog.sqlite").write_bytes(bytes(512))
        report = {
            "metrics": dict.fromkeys(
                ("sampled_frames", "probes", "charged_bytes", "measured_read_bytes"), 0
            ),
            "complete": command not in self.incomplete,
            "errors": [{"error": self.master}] if command in self.incomplete else [],
            "cache_bytes": 0,
            "sources": {},
        }
        if command == "scan":
            report.update(
                clips=[
                    {"path": self.master, "lrf": self.proxy, "size": 8, "metadata": {"streams": []}}
                ],
                logical_bytes=8,
                lrf={"paired": 1},
            )
        if command == "duplicates":
            report.update(groups=[], logical_potential_bytes=0)
        if command == "analyze":
            report.update(
                insufficient=[], coverage=self.coverage, fallbacks={self.master: "bad duration"}
            )
        if command == "rank":
            report.update(ranked=0, fallbacks={})
        return report

    def picture(self, file, t, budget):
        self.reads.append(file.read())
        return 0, b"jpeg"

    def measure(self):
        with (
            patch.object(benchmark, "execute", side_effect=self.stage),
            patch.object(benchmark, "picture", side_effect=self.picture),
            patch.object(benchmark, "first_preview", benchmark.first_preview.__wrapped__),
        ):
            return benchmark.measure(self.source, self.home, 1, rank=True)

    def test_ranking_cannot_reenable_a_rejected_preview(self):
        report = self.measure()
        self.assertEqual(self.reads, [b"original"])
        self.assertEqual(report["first_jpeg"]["source"], "master")
        self.assertTrue(report["complete"])
        self.assertEqual(report["incomplete_stages"], [])
        self.assertEqual(report["scans"]["light_cold"]["catalog_bytes_per_clip"], 512)
        self.assertEqual(report["analyze_warm"]["catalog_bytes_per_clip"], 512)

    def test_missing_visual_coverage_never_opens_an_unchecked_preview(self):
        self.coverage = {}
        self.incomplete = {"analyze"}
        report = self.measure()
        self.assertFalse(self.reads)
        self.assertIsNone(report["first_jpeg"])
        self.assertEqual(
            report["incomplete_stages"], ["analyze_cold", "analyze_warm", "first_jpeg"]
        )
        self.assertNotIn(self.master, json.dumps(report))

    def test_failed_preview_only_tries_masters_selected_during_analysis(self):
        self.coverage[self.master] = {"source": "lrf"}
        clips = self.stage(self.home, "scan")["clips"]

        def invalid(file, *_):
            data = file.read()
            self.reads.append(data)
            if data == b"preview":
                raise benchmark.Stale("failed")
            return 0, b"jpeg"

        for extra in (False, True):
            if extra:
                (self.source / "other.mp4").write_bytes(b"other")
                clips.append({"path": "other.mp4", "metadata": {"streams": []}})
                self.coverage["other.mp4"] = {"source": "original"}
            self.reads.clear()
            with patch.object(benchmark, "picture", side_effect=invalid):
                report = benchmark.first_preview.__wrapped__(
                    self.home, self.source, clips, benchmark.roster(self.source), self.coverage
                )
            self.assertEqual(self.reads, [b"preview", b"other"] if extra else [b"preview"])
            self.assertEqual(report is None, not extra)

    def test_partial_exact_check_returns_aggregates_and_nonzero_status(self):
        self.incomplete = {"duplicates"}
        with (
            patch.object(benchmark, "execute", side_effect=self.stage),
            patch.object(benchmark, "first_preview", return_value={"source": "master"}),
            patch.object(sys, "argv", ["trial", str(self.source)]),
            redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as stop,
        ):
            benchmark.main()
        self.assertEqual(stop.exception.code, 1)
        report = json.loads(out.getvalue())
        self.assertFalse(report["complete"])
        self.assertEqual(report["incomplete_stages"], ["exact"])
        self.assertNotIn(self.master, out.getvalue())

    def test_bad_arguments_do_not_echo_private_names(self):
        with (
            patch.object(sys, "argv", ["trial", str(self.source), "--limit", self.master]),
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            benchmark.main()
        self.assertEqual(stop.exception.code, 2)
        self.assertNotIn(self.master, err.getvalue())

    def test_warning_only_metadata_downgrade_is_not_a_successful_scan_trial(self):
        def downgrade(home, command, *args, **kwargs):
            data = self.stage(home, command, *args, **kwargs)
            if "light" in args or "deep" in args:
                data["warnings"] = ["ffprobe unavailable. Inventory only."]
                data["clips"][0]["metadata"] = None
            return data

        with patch.object(benchmark, "execute", side_effect=downgrade):
            report = benchmark.measure(self.source, self.home, 1, scans_only=True)
        self.assertFalse(report["complete"])
        self.assertEqual(
            report["incomplete_stages"], ["light_cold", "light_warm", "deep_cold", "deep_warm"]
        )
        self.assertNotIn("first_jpeg", report)
