"""Benchmark validity and redaction with disposable stage reports."""

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import duplicates, needs
from tools import benchmark_readonly as benchmark

PROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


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

    def test_sample_memory_reports_a_separate_peak_for_each_stage(self):
        samples = iter(range(1, 13))
        inside_counters = False

        def measure(operation):
            nonlocal inside_counters
            inside_counters = True
            result = operation()
            inside_counters = False
            return result

        def observe(enabled):
            self.assertTrue(enabled and inside_counters)
            return nullcontext({"peak_rss_bytes": next(samples)})

        with (
            patch.object(benchmark, "observe_memory", observe),
            patch.object(benchmark, "require_sampler"),
            patch.object(benchmark, "DeviceReads") as counters,
        ):
            counters.return_value.measure.side_effect = measure
            counters.return_value.summary.return_value = {}
            status, out, _, _, _ = self.run_main("--rank", "--sample-memory", "--device-reads")
        self.assertEqual(status, 0)
        report = json.loads(out)
        stages = [
            *report["scans"].values(),
            *(
                report[key]
                for key in (
                    "exact",
                    "analyze_cold",
                    "analyze_warm",
                    "rank_cold",
                    "rank_warm",
                    "first_jpeg",
                )
            ),
        ]
        self.assertEqual(
            [stage["sampled_memory"]["peak_rss_bytes"] for stage in stages], list(range(1, 13))
        )
        self.assertNotIn("sampled_memory", self.run_main("--rank")[1])

    def test_repeat_costs_are_signed_deltas_of_the_existing_stage_measurements(self):
        seen = set()

        def stage(home, command, *args, **kwargs):
            key = home, command
            warm = key in seen
            seen.add(key)
            data = self.stage(home, command, *args, **kwargs)
            data["metrics"].update(
                elapsed_seconds=1.00024 if warm else 2.00048,
                cpu_seconds=0.72226 if warm else 0.0,
                measured_read_bytes=0 if command == "scan" or warm else 30,
                peak_rss_bytes=10000 if warm else 5000,
            )
            data["cache_bytes"] = 0 if warm else 30
            (home / "catalog.sqlite").write_bytes(bytes(640 if warm else 512))
            data["device_read_bytes"] = 52 if warm else 0
            data["sampled_memory"] = {"peak_rss_bytes": 0 if warm else 100}
            data["storage"] = {
                "peak_bytes": {"cache": 0 if warm else 45, "temporary": 60 if warm else 0}
            }
            return data

        with (
            patch.object(benchmark, "execute", side_effect=stage) as execute,
            patch.object(benchmark, "first_preview", return_value={"source": "master"}),
        ):
            report = benchmark.measure(self.source, self.home, 1, rank=True)
        self.assertEqual(execute.call_count, 12)
        scans = {
            "elapsed_seconds": -1.0002,
            "cpu_seconds": 0.7223,
            "measured_read_bytes": 0,
            "catalog_bytes": 128,
            "cache_bytes": -30,
            "device_read_bytes": 52,
            "sampled_peak_rss_bytes": -100,
            "sampled_peak_cache_bytes": -45,
            "sampled_peak_temporary_bytes": 60,
        }
        analysis = {**scans, "measured_read_bytes": -30}
        self.assertEqual(
            report.get("repeat_costs"),
            {
                "inventory": scans,
                "light": scans,
                "deep": scans,
                "analyze": analysis,
                "rank": analysis,
            },
        )
        self.assertNotIn(str(self.source), json.dumps(report))
        self.assertNotIn(self.master, json.dumps(report))

    def test_repeat_costs_preserve_unknown_readings_without_inventing_a_peak(self):
        def stage(home, command, *args, **kwargs):
            warm = (home / "catalog.sqlite").exists()
            data = self.stage(home, command, *args, **kwargs)
            data["metrics"].update(elapsed_seconds=0, cpu_seconds=None, peak_rss_bytes=200)
            if warm:
                data["sampled_memory"] = {"peak_rss_bytes": None}
                data["device_read_bytes"] = 0
                data["storage"] = {"peak_bytes": {"cache": 0}}
            else:
                data["sampled_memory"] = {"peak_rss_bytes": 0}
            return data

        with patch.object(benchmark, "execute", side_effect=stage):
            report = benchmark.measure(self.source, self.home, 1, scans_only=True)
        expected = {
            "elapsed_seconds": 0.0,
            "cpu_seconds": None,
            "measured_read_bytes": 0,
            "catalog_bytes": 0,
            "cache_bytes": 0,
            "device_read_bytes": None,
            "sampled_peak_rss_bytes": None,
            "sampled_peak_cache_bytes": None,
            "sampled_peak_temporary_bytes": None,
        }
        self.assertEqual(
            report.get("repeat_costs"), dict.fromkeys(("inventory", "light", "deep"), expected)
        )

    def test_repeat_costs_are_null_for_error_warning_or_incomplete_pairs(self):
        seen = set()

        def stage(home, command, *args, **kwargs):
            key = home, command
            warm = key in seen
            seen.add(key)
            data = self.stage(home, command, *args, **kwargs)
            if warm and command == "rank":
                data["errors"] = [{"error": self.master}]
            if not warm and command == "analyze":
                data["complete"] = False
            if not warm and command == "scan" and "light" in args:
                data["warnings"] = [self.master]
            return data

        with (
            patch.object(benchmark, "first_preview", return_value={"source": "master"}),
            patch.object(benchmark, "execute", side_effect=stage),
        ):
            report = benchmark.measure(self.source, self.home, 1, rank=True)
        self.assertEqual(report["incomplete_stages"], ["light_cold", "analyze_cold", "rank_warm"])
        costs = report["repeat_costs"]
        for name in ("light", "analyze", "rank"):
            self.assertIsNone(costs[name])
        self.assertIsNotNone(costs["deep"])
        self.assertNotIn(self.master, json.dumps(report))

    def test_repeat_costs_are_null_when_coverage_changes(self):
        seen = set()
        other = "other.mp4"

        def stage(home, command, *args, **kwargs):
            key = home, command
            warm = key in seen
            seen.add(key)
            data = self.stage(home, command, *args, **kwargs)
            if command == "scan":
                data["clips"].append({**data["clips"][0], "path": other, "lrf": None})
                if "light" in args:
                    # Metadata coverage counts stay equal while the covered clip changes.
                    data["clips"][1 if warm else 0]["metadata"] = None
            elif warm and command == "analyze":
                data["insufficient"] = [self.master]
            elif warm and command == "rank":
                data["sources"] = {"lrf": 1}
            return data

        with (
            patch.object(benchmark, "execute", side_effect=stage),
            patch.object(benchmark, "first_preview", return_value={"source": "master"}),
        ):
            report = benchmark.measure(self.source, self.home, 2, rank=True)
        self.assertTrue(report["complete"])
        costs = report.get("repeat_costs", {})
        for stage in ("light", "analyze", "rank"):
            with self.subTest(stage=stage):
                self.assertIn(stage, costs)
                self.assertIsNone(costs[stage])
        self.assertIn("deep", costs)
        self.assertIsNotNone(costs["deep"])
        self.assertNotIn(self.master, json.dumps(report))

    def test_missing_memory_sampler_stops_before_media_access(self):
        with patch.dict(sys.modules, psutil=None):
            status, out, _, execute, roster = self.run_main("--sample-memory")
        self.assertIn("psutil", str(status))
        self.assertFalse(out)
        execute.assert_not_called()
        roster.assert_not_called()

    def test_system_info_is_opt_in_and_uses_aggregate_fields(self):
        with (
            patch.object(sys, "platform", "darwin"),
            patch.object(benchmark.os, "uname", return_value=SimpleNamespace(machine="AMD64")),
            patch.object(benchmark.os, "cpu_count", return_value=12) as cpu_count,
            patch.object(
                benchmark.os,
                "sysconf",
                {"SC_PHYS_PAGES": 2_097_152, "SC_PAGE_SIZE": 4096}.__getitem__,
                create=True,
            ),
        ):
            status, out, _, _, _ = self.run_main("--scans-only")
            self.assertEqual(status, 0)
            self.assertNotIn("system_info", json.loads(out))
            cpu_count.assert_not_called()
            status, out, _, _, _ = self.run_main("--scans-only", "--system-info")
        self.assertEqual(status, 0)
        self.assertEqual(
            json.loads(out)["system_info"],
            {
                "os_family": "macos",
                "cpu_architecture": "x86_64",
                "logical_cpu_count": 12,
                "physical_memory_bytes": 8_589_934_592,
            },
        )

    def test_system_info_nulls_unknown_values(self):
        for memory in ([-1, 4096], [2097152, True], OSError("private message")):
            with (
                self.subTest(memory=memory),
                patch.object(sys, "platform", "private-os"),
                patch.object(
                    benchmark.os, "uname", return_value=SimpleNamespace(machine="private-model")
                ),
                patch.object(benchmark.os, "cpu_count", return_value=0),
                patch.object(benchmark.os, "sysconf", side_effect=memory, create=True),
            ):
                status, out, _, _, _ = self.run_main("--scans-only", "--system-info")
                self.assertEqual(status, 0)
                self.assertEqual(
                    json.loads(out)["system_info"],
                    dict.fromkeys(
                        (
                            "os_family",
                            "cpu_architecture",
                            "logical_cpu_count",
                            "physical_memory_bytes",
                        )
                    ),
                )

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

    def test_summary_is_opt_in_and_preserves_stdout_json(self):
        base_stage = self.stage

        def stage(home, command, *args, **kwargs):
            warm = (home / "catalog.sqlite").exists()
            data = base_stage(home, command, *args, **kwargs)
            data["metrics"].update(elapsed_seconds=1.25 if warm else 2.5, cpu_seconds=0.5)
            data["device_read_bytes"] = 0 if warm else 100
            data["sampled_memory"] = {"peak_rss_bytes": 256}
            data["storage"] = {
                "peak_bytes": {"cache": 0 if warm else 64, "temporary": 0 if warm else 128}
            }
            return data

        preview = {
            "elapsed_seconds": 0.125,
            "cpu_seconds": 0.0625,
            "measured_read_bytes": 16,
            "source": self.proxy,
        }
        with patch.object(self, "stage", side_effect=stage):
            status, out, err, _, _ = self.run_main("--rank", preview=preview)
            summary_status, summary_out, summary, _, _ = self.run_main(
                "--rank", "--summary", preview=preview
            )

        self.assertEqual((status, summary_status, err), (0, 0, ""))
        self.assertEqual(summary_out, out)
        self.assertIn("Sampled 1 of 1 clips (complete)", summary)
        for label in ("Inventory", "Light", "Deep", "Analyze", "Rank"):
            self.assertIn(f"{label} first", summary)
            self.assertIn(f"{label} repeat", summary)
        self.assertIn("Exact comparison", summary)
        self.assertIn("First JPEG  elapsed 0.1250 s", summary)
        self.assertIn("elapsed 2.5000 s, CPU 0.5000 s, measured reads 0 B", summary)
        self.assertIn("device reads 100 B, catalog 512.00 B/clip", summary)
        self.assertIn("sampled RSS peak 256 B", summary)
        self.assertIn("sampled cache peak 64 B, sampled temp peak 128 B", summary)
        self.assertIn("Repeat minus first", summary)
        self.assertIn("elapsed -1.2500 s, CPU +0.0000 s, measured reads +0 B", summary)
        self.assertIn("sampled cache peak -64 B, sampled temp peak -128 B", summary)
        for name in (str(self.source), self.master, self.proxy):
            self.assertNotIn(name, summary)

    def test_summary_uses_repeat_cost_gating_and_omits_unavailable_readings(self):
        seen = set()
        base_stage = self.stage

        def stage(home, command, *args, **kwargs):
            warm = home in seen
            seen.add(home)
            data = base_stage(home, command, *args, **kwargs)
            if "light" in args:
                data["clips"][0]["metadata"] = None if warm else {"streams": []}
            if "deep" in args and not warm:
                data["warnings"] = [f"Private warning for {self.master}"]
            return data

        with patch.object(self, "stage", side_effect=stage):
            status, out, summary, _, _ = self.run_main("--scans-only", "--summary")
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out)["incomplete_stages"], ["deep_cold"])
        self.assertIn("Sampled 1 of 1 clips (incomplete)", summary)
        observed, comparisons = summary.split("Repeat minus first")
        self.assertIn("Light repeat", observed)
        self.assertIn("Deep first (incomplete)", observed)
        self.assertIn("Inventory", comparisons)
        for unused in ("Light", "Deep"):
            self.assertNotIn(unused, comparisons)
        for unavailable in (
            "device reads",
            "sampled",
            "First JPEG",
            "Private warning",
            self.master,
        ):
            self.assertNotIn(unavailable, summary)

    def test_partial_exact_check_returns_aggregates_and_nonzero_status(self):
        self.incomplete = {"duplicates"}
        with (
            patch.object(benchmark, "execute", side_effect=self.stage),
            patch.object(benchmark, "first_preview", return_value=None),
            patch.object(sys, "argv", ["trial", str(self.source), "--summary"]),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            benchmark.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("Duplicates are unknown.", err.getvalue())
        self.assertIn("Exact comparison (incomplete)", err.getvalue())
        self.assertIn("First JPEG (incomplete)", err.getvalue().splitlines())
        self.assertNotIn(self.master, err.getvalue())
        report = json.loads(out.getvalue())
        self.assertIsNone(report["exact"]["groups"])
        self.assertFalse(report["complete"])
        self.assertEqual(report["incomplete_stages"], ["exact", "first_jpeg"])
        self.assertEqual(set(report["repeat_costs"]), {"inventory", "light", "deep", "analyze"})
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

    def audio_packages(self):
        extra = re.search(r"(?m)^audio = \[(.+)\]$", PROJECT.read_text(encoding="utf-8"))[1]
        names = [name.replace("-", "_") for name in re.findall(r'"([\w-]+)', extra)]
        self.assertIn("numpy", names)
        self.assertGreater(len(names), 1)
        return names

    def run_main(self, *flags, missing=(), preview=None):
        """Run the tool with stub stages and stand-ins for the packages of the audio extra."""
        folder = self.home / "packages"
        folder.mkdir(exist_ok=True)
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict(sys.modules),
            patch.object(sys, "path", [str(folder), *sys.path]),
            patch.object(sys, "argv", ["trial", str(self.source), *flags]),
            patch.object(benchmark, "execute", side_effect=self.stage) as execute,
            patch.object(benchmark, "roster", wraps=benchmark.roster) as roster,
            patch.object(benchmark, "first_preview", return_value=preview or {"source": "master"}),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            for name in self.audio_packages():
                # An import before the rank stage would hide its cost from the measurement.
                (folder / f"{name}.py").write_text("raise AssertionError('imported')\n")
                sys.modules.pop(name, None)
                if name in missing:
                    sys.modules[name] = None
            try:
                benchmark.main()
                status = 0
            except SystemExit as stop:
                status = stop.code
        return status, out.getvalue(), err.getvalue(), execute, roster

    @unittest.skipUnless(PROJECT.is_file(), "Requires a source checkout")
    def test_ranking_without_the_audio_extra_stops_before_the_first_scan(self):
        packages = self.audio_packages()
        for missing in (*([name] for name in packages), packages):
            with self.subTest(missing=missing):
                status, out, err, execute, roster = self.run_main("--rank", missing=missing)
                self.assertEqual(
                    status,
                    "--rank needs the audio extra. No scan was started. "
                    + needs.install_extra("audio"),
                )
                self.assertEqual((out, err), ("", ""))
                execute.assert_not_called()
                roster.assert_not_called()

    @unittest.skipUnless(PROJECT.is_file(), "Requires a source checkout")
    def test_only_ranking_needs_the_audio_extra(self):
        ranked = {"rank_cold", "rank_warm"}
        for flags, missing in (([], self.audio_packages()), (["--rank"], ())):
            with self.subTest(flags=flags):
                status, out, _, _, _ = self.run_main(*flags, missing=missing)
                self.assertEqual(status, 0)
                report = json.loads(out)
                self.assertTrue(report["complete"])
                self.assertEqual(ranked & report.keys(), ranked if flags else set())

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
        self.assertIsNotNone(report["repeat_costs"]["inventory"])
        self.assertIsNone(report["repeat_costs"]["light"])
        self.assertIsNone(report["repeat_costs"]["deep"])

    def compare_large_pair(self, **limits):
        """Run the real comparison on sparse files. Simulate its reads, keep its budget."""
        for name in ("a.mp4", "b.mp4"):
            with (self.source / name).open("wb") as f:
                f.truncate(1 << 29)
        execute = benchmark.execute

        def stage(home, command, *args, **kwargs):
            real = command in {"scan", "duplicates"}
            return (execute if real else self.stage)(home, command, *args, **kwargs)

        def read(file, length, budget):
            budget.check(length)
            budget.read_bytes += length
            return b"same"

        home = self.home / str(limits)
        home.mkdir()
        with (
            patch.object(benchmark, "execute", side_effect=stage),
            patch.object(benchmark, "first_preview", return_value={"source": "master"}),
            patch.object(duplicates, "read", side_effect=read),
            patch("pyvidsort.media.tool", return_value="ffprobe fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 2, "streams": []}),
        ):
            return benchmark.measure(self.source, home, 3, **limits)

    def test_default_read_limit_leaves_a_large_pair_unknown_with_a_working_retry(self):
        report = self.compare_large_pair()
        exact = report["exact"]
        needed = (1 << 30) + 4 * duplicates.EDGE
        self.assertFalse(report["complete"])
        self.assertEqual(report["incomplete_stages"], ["exact"])
        self.assertIsNone(exact["groups"])
        self.assertIsNone(exact["logical_potential_bytes"])
        self.assertEqual(exact["verified_before_stop"], {"groups": 0, "logical_potential_bytes": 0})
        self.assertEqual(exact["stopped_by"], "read limit")
        self.assertEqual(exact["limits"], {"max_bytes": 1 << 30, "max_seconds": 90})
        self.assertEqual((exact["candidate_clips"], exact["estimated_read_bytes"]), (2, needed))
        self.assertLessEqual(exact["metrics"]["charged_bytes"], 1 << 30)
        self.assertIn("Duplicates are unknown. Rerun with --exact-gib 2.", exact["retry"])
        self.assertNotIn("a.mp4", json.dumps(report))

        report = self.compare_large_pair(exact_gib=2)
        exact = report["exact"]
        self.assertTrue(report["complete"])
        self.assertEqual((exact["groups"], exact["logical_potential_bytes"]), (1, 1 << 29))
        self.assertEqual(exact["metrics"]["charged_bytes"], needed)
        self.assertEqual(exact["limits"]["max_bytes"], 2 << 30)
        self.assertNotIn("retry", exact)
        self.assertNotIn("verified_before_stop", exact)

    def test_protected_copy_is_not_read(self):
        # The estimate and the limits of the comparison are for the other clips only.
        with (self.source / "held.mp4").open("wb") as f:
            f.truncate(1 << 29)
        (self.source / "held.keep").touch()
        (self.source / self.master).unlink()
        exact = self.compare_large_pair(exact_gib=2)["exact"]
        self.assertEqual((exact["groups"], exact["protected_clips"]), (1, 1))
        self.assertEqual(exact["metrics"]["charged_bytes"], exact["estimated_read_bytes"])

    def exact(self, reason, *limits, size=1 << 29, groups=()):
        data = self.stage(self.home, "duplicates")
        data.update(
            complete=False,
            errors=[{"error": reason}],
            groups=list(groups),
            excluded={"held.mp4": ["creator hold"]},
        )
        clips = [{"path": f"{i}.mp4", "size": size} for i in range(2)]
        clips.append({"path": "held.mp4", "size": size})
        return benchmark.exact_report(self.home, data, clips, *limits)

    def test_each_stop_names_its_limit_and_a_possible_next_step(self):
        read, late = benchmark.BYTES_REACHED, benchmark.TIME_REACHED
        for reason, limits, size, stopped, retry in (
            # The estimate already fits, so clips differing late must still move up.
            (read, (4, 90), 1 << 29, "read limit", "--exact-gib 8."),
            (read, (1, 90), 5 << 30, "read limit", "--exact-gib 11."),
            (read, (100, 90), 1 << 29, "read limit", "--exact-gib 128."),
            (read, (128, 90), 1 << 29, "read limit", "--exact-gib 128 and a smaller --limit."),
            # The estimate is an upper guess for unlike clips. Offer the largest limit first.
            (read, (1, 90), 1 << 40, "read limit", "with --exact-gib 128."),
            # Keep a limit raised earlier, or the advice alternates between two stops.
            (read, (1, 600), 1 << 31, "read limit", "--exact-gib 5 and --exact-seconds 600."),
            (late, (5, 90), 1 << 31, "time limit", "--exact-gib 5 and --exact-seconds 600."),
            (late, (1, 90), 1 << 29, "time limit", "with --exact-seconds 600."),
            (late, (1, 600), 1 << 29, "time limit", "--exact-seconds 600 and a smaller --limit."),
            ("private.mp4", (1, 90), 1 << 29, "error", "Check the source privately and rerun."),
        ):
            with self.subTest(reason=reason, limits=limits, size=size):
                report = self.exact(reason, *limits, size=size, groups=["found"])
                self.assertEqual(report["stopped_by"], stopped)
                self.assertTrue(report["retry"].endswith(retry), report["retry"])
                self.assertIn("Duplicates are unknown.", report["retry"])
                self.assertIsNone(report["groups"])
                self.assertEqual(report["verified_before_stop"]["groups"], 1)
                self.assertEqual(report["candidate_clips"], 2)
                self.assertEqual(report["protected_clips"], 1)
                self.assertNotIn("private.mp4", json.dumps(report))

    def test_exact_limits_are_bounded_and_need_a_comparison(self):
        for limits in (
            {"exact_gib": 0},
            {"exact_gib": 129},
            {"exact_gib": True},
            {"exact_seconds": 89},
            {"exact_seconds": 601},
            {"exact_gib": 2, "scans_only": True},
            {"exact_seconds": 600, "usb_trial": True},
        ):
            with self.subTest(limits=limits), self.assertRaisesRegex(ValueError, "exact limits"):
                benchmark.measure(self.source, self.home, 1, **limits)
        for flags in (["--exact-gib", "129"], ["--exact-gib", "2", "--scans-only"]):
            with (
                self.subTest(flags=flags),
                patch.object(sys, "argv", ["trial", str(self.source), *flags]),
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as stop,
            ):
                benchmark.main()
            self.assertEqual(stop.exception.code, 2)
            self.assertNotIn(str(self.source), err.getvalue())

    def test_roster_covers_hidden_takes_and_skips_system_folders(self):
        for folder in (".takes", ".Trashes", ".pyvidsort-quarantine", "$RECYCLE.BIN"):
            (self.source / folder).mkdir()
            (self.source / folder / "clip.mp4").write_bytes(folder.encode())
        with (
            patch("pyvidsort.media.tool", return_value="ffprobe fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 2, "streams": []}),
        ):
            scan = benchmark.execute(
                self.home / "scan",
                "scan",
                str(self.source),
                "-r",
                "--details",
                "--profile",
                "light",
            )
        scanned = {c["path"] for c in scan["clips"]}
        entries = benchmark.roster(self.source)
        self.assertEqual(scanned, {self.master, ".takes/clip.mp4"})
        self.assertEqual(set(entries), {*scanned, self.proxy})
        # The first preview needs a roster entry for every scanned clip.
        hidden = [c for c in scan["clips"] if c["path"] == ".takes/clip.mp4"]
        with patch.object(benchmark, "picture", side_effect=self.picture):
            preview = benchmark.first_preview.__wrapped__(
                self.home, self.source, hidden, entries, {".takes/clip.mp4": {"source": "original"}}
            )
        self.assertEqual((preview["source"], self.reads), ("master", [b".takes"]))
        (self.source / ".Trashes/clip.mp4").write_bytes(b"emptied")
        self.assertEqual(benchmark.roster(self.source), entries)
        (self.source / ".takes/clip.mp4").write_bytes(b"replaced")
        self.assertNotEqual(benchmark.roster(self.source), entries)
