"""Private timed review checks. Synthetic media only."""

import importlib.util
import io
import json
import os
import resource
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import library, priority
from pyvidsort.media import tool
from tools import label_review
from tools import observe_review as study
from tools.evaluate_review import evaluate, score

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class DebriefTests(unittest.TestCase):
    def setUp(self):
        self.report = self.make_report()

    def make_report(
        self,
        *,
        assisted_end="timeout",
        assisted_goal=False,
        extra_rejection=False,
        moments=True,
        keeper_not_retained=False,
    ):
        labels = {"schema": 1, "goal_bytes": 1000}
        observations = {"schema": 1, "first": "manual"}
        exports = []
        for mode in study.MODES:
            assisted = mode == "assisted"
            names = ("a", "b", "c", "d", "e", "f", "g")
            clips = {name: {"path": f"private-{name}.mp4", "protected": False} for name in names}
            if moments:
                clips["e"]["good_seconds"] = [[1, 3], [4, 5]]
                clips["f"]["good_seconds"] = [[1, 3]]
            labels[mode] = {
                "volume": f"private-{mode}",
                "clips": clips,
                "expected_exact": [
                    {"members": ["a", "b"], "preferred": "a", "bytes": 1000},
                    {"members": ["c", "d"], "preferred": "c", "bytes": 800},
                ],
            }
            if assisted and not assisted_goal:
                rejected = {"d", "g"}
                if moments:
                    rejected.add("f")
            else:
                rejected = {"b"}
                if assisted and extra_rejection:
                    rejected.add("g")
            choices = {"c": "later"} if assisted and keeper_not_retained else {}
            exports.append(
                [
                    {
                        "volume": labels[mode]["volume"],
                        "id": f"{mode}-{name}",
                        "path": clip["path"],
                        "choice": "reject" if name in rejected else choices.get(name, "keep"),
                        "evidence": [[1, 2]] if name == "e" and moments else [],
                    }
                    for name, clip in clips.items()
                ]
            )
            observations[mode] = {
                "elapsed_seconds": 20 if assisted and assisted_end == "timeout" else 12,
                "end": assisted_end if assisted else "claimed",
                "rescued": ["e"] if assisted else [],
                "suggestions": 3 if assisted else 0,
                "wrong": 1 if assisted else 0,
                "resources": {
                    "cpu_seconds": 5 if assisted else 1,
                    "catalog_bytes": 8000 if assisted else 4000,
                    "usb_read_bytes": 0 if assisted else None,
                },
            }
        return {
            **score(labels, observations, *exports),
            "limit_seconds": 20,
            "preflight_totals": {"elapsed_seconds": 3, "cpu_seconds": 1},
            "preflight_usb": None,
            "scripted": False,
        }

    def run_observer(self, answers, options, *, terminal=None, save_report=False):
        stdin, stderr, stdout = io.StringIO(answers), terminal or io.StringIO(), io.StringIO()
        stdin.isatty = stderr.isatty = lambda: True
        browser = SimpleNamespace(close=lambda: None)
        chromium = SimpleNamespace(launch=lambda **_: browser)
        playwright = SimpleNamespace(
            sync_playwright=lambda: nullcontext(SimpleNamespace(chromium=chromium))
        )
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            labels = base / "labels.json"
            labels.write_text("{}")
            manual, assisted = base / "manual", base / "assisted"
            manual.mkdir()
            assisted.mkdir()
            destination = base / "private-report.json"
            args = [str(labels), str(manual), str(assisted), *options]
            if save_report:
                args.extend(["--report", str(destination)])
            with (
                patch("sys.argv", ["observe_review", *args]),
                patch.dict("sys.modules", {"playwright.sync_api": playwright}),
                patch("sys.stdin", stdin),
                patch("sys.stderr", stderr),
                patch("sys.stdout", stdout),
                patch.object(study, "trial", return_value=self.report.copy()),
            ):
                try:
                    study.main()
                except SystemExit as error:
                    self.fail(f"Observation exited with {error}. {stderr.getvalue()}")
            aggregate = json.loads(stdout.getvalue())
            if save_report:
                self.assertEqual(json.loads(destination.read_text()), aggregate)
        return aggregate, stderr.getvalue()

    def test_report_includes_completed_debrief(self):
        report, _ = self.run_observer("1\n", ["--debrief"], save_report=True)
        self.assertEqual(report, {**self.report, "creator_feedback": {"worth_cost": "yes"}})

    def test_debrief_reports_both_passes_and_records_only_fixed_choices(self):
        report, output = self.run_observer("private text\n1\n3\n2\n", ["--debrief"])
        self.assertEqual(
            report.pop("creator_feedback"),
            {
                "worth_cost": "yes",
                "surprise": "misleading_cues",
                "recommended_default": "assisted",
            },
        )
        self.assertEqual(report, self.report)
        self.assertNotIn("private text", output)
        for text in (
            "1,000 of 1,000 reviewed logical bytes",
            "800 of 1,000 reviewed logical bytes",
            "goal reached in 12",
            "goal incomplete",
            "elapsed 20",
            "CPU 5",
            "catalog 8,000 bytes",
            "USB reads unmeasured",
            "USB reads 0 bytes",
        ):
            self.assertIn(text, output)
        self.assertNotIn("private-", output)

    def test_debrief_explains_timeout_and_counts_protected_rejections_in_total(self):
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("time limit reached", output)
        self.assertIn("200 bytes short", output)
        self.assertIn("2 uncredited rejections, including 1 protected clip", output)
        self.assertIn("Paired comparison unavailable", output)

    def test_debrief_explains_the_nonzero_uncredited_reasons(self):
        self.report = self.make_report(keeper_not_retained=True)
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn(
            "3 uncredited rejections, including 1 protected clip "
            "(preferred keeper, explicit protection, or labeled moment).",
            output,
        )
        self.assertIn("1 clip outside any labeled exact copy group.", output)
        self.assertIn("The preferred keeper was not kept for 1 eligible clip.", output)
        self.assertNotIn("private-", output)

    def test_debrief_preserves_total_when_reason_counts_are_absent(self):
        self.report["assisted"].pop("uncredited_reasons", None)
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("2 uncredited rejections, including 1 protected clip.", output)
        self.assertNotIn("outside any labeled exact copy group", output)

    def test_debrief_reports_cost_per_credited_gib_for_partial_review(self):
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn(
            "Per GiB of credited reviewed logical bytes, CPU 6,710,886.4 s, "
            "catalog 10,737,418,240.0 bytes.",
            output,
        )

    def test_debrief_omits_unavailable_cost_per_credited_gib(self):
        for key in ("cpu_seconds_per_reviewed_gib", "catalog_bytes_per_reviewed_gib"):
            self.report["manual"]["resources"].pop(key, None)
            self.report["assisted"]["resources"][key] = None
        _, output = self.run_observer("", ["--debrief"])
        self.assertNotIn("Per GiB", output)
        self.assertIn("CPU 1 s, catalog 4,000 bytes", output)
        self.assertIn("CPU 5 s, catalog 8,000 bytes", output)

    def test_debrief_explains_early_stop_even_when_the_byte_target_was_met(self):
        self.report = self.make_report(assisted_end="stopped", assisted_goal=True)
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("stopped early", output)
        self.assertIn("The byte target was met", output)
        self.assertNotIn("0 bytes short", output)
        self.assertIn("Paired comparison unavailable", output)

    def test_debrief_explains_timeout_even_when_the_byte_target_was_met(self):
        self.report = self.make_report(assisted_end="timeout", assisted_goal=True)
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("No goal claim was recorded within the time limit.", output)
        self.assertNotIn("The review ended before the goal was claimed", output)

    def test_debrief_explains_why_a_claim_with_enough_bytes_can_fail(self):
        self.report = self.make_report(
            assisted_end="claimed", assisted_goal=True, extra_rejection=True
        )
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("goal incomplete", output)
        self.assertIn("The byte target was met", output)
        self.assertIn("Every rejection must qualify for credit", output)
        self.assertIn("1 uncredited rejection", output)
        self.assertIn("1 clip outside any labeled exact copy group.", output)
        self.assertNotIn("explicit protection, or labeled moment", output)
        self.assertNotIn("The preferred keeper was not kept for", output)
        self.assertIn("Paired comparison unavailable", output)

    def test_debrief_reports_rescues_ratings_and_moment_coverage(self):
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("1 clip rescued", output)
        self.assertIn("changed from Reject to Keep or Protected", output)
        self.assertIn("No suggestions rated", output)
        self.assertIn("1 of 3 rated suggestions marked wrong", output)
        self.assertIn("0 labeled moments in rescued clips", output)
        self.assertIn("2 labeled moments in rescued clips", output)
        self.assertIn("2 labeled moments in rescued clips outside exact copy groups", output)
        self.assertIn("0 fully covered by one mark", output)
        self.assertIn("0 fully covered by combined marks", output)
        self.assertIn("1 partially covered and 1 with no overlap", output)
        self.assertIn("Of 3 labeled moments outside exact copy groups", output)
        self.assertIn("1 had partial mark coverage and 2 had no overlap with marks", output)
        self.assertIn("Rejected clips account for 1 of those with no overlap", output)

    def test_debrief_distinguishes_missing_moment_labels_from_zero_misses(self):
        self.report = self.make_report(moments=False)
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("No moments labeled outside exact copy groups", output)
        self.assertIn("Moment coverage in rescued clips is unknown", output)
        self.assertNotIn("0 labeled moments in rescued clips", output)
        self.assertNotIn("had no overlap", output)

    def test_debrief_gives_paired_directions_and_distinguishes_unavailable_usb(self):
        self.report = self.make_report(assisted_end="claimed", assisted_goal=True)
        for saved, usb, time_text, usb_text in (
            (2, 0, "2 s sooner", "USB reads were equal"),
            (-2, -512, "2 s later", "512 fewer bytes from USB"),
            (0, None, "Time to goal was equal", "USB read comparison unavailable"),
            (1, 512, "1 s sooner", "512 more bytes from USB"),
        ):
            with self.subTest(saved=saved, usb=usb):
                self.report["seconds_saved"] = saved
                self.report["assisted"]["review_seconds"] = 12 - saved
                self.report["assisted"]["seconds_to_goal"] = 12 - saved
                self.report["resource_change"]["usb_read_bytes"] = usb
                self.report["manual"]["resources"]["usb_read_bytes"] = (
                    None if usb is None else max(-usb, 0)
                )
                self.report["assisted"]["resources"]["usb_read_bytes"] = (
                    0 if usb is None else max(usb, 0)
                )
                _, output = self.run_observer("", ["--debrief"])
                self.assertIn(time_text, output)
                self.assertIn("4 s more CPU", output)
                self.assertIn("catalog was 4,000 bytes larger", output)
                self.assertIn(usb_text, output)

    def test_debrief_does_not_infer_missing_paired_differences(self):
        self.report = self.make_report(assisted_end="claimed", assisted_goal=True)
        del self.report["seconds_saved"], self.report["resource_change"]
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("Paired comparison unavailable", output)
        self.assertNotIn("4 s more CPU", output)

    def test_debrief_ignores_paired_differences_when_workloads_are_unmatched(self):
        self.report = self.make_report(assisted_end="claimed", assisted_goal=True)
        self.report["mismatches"] = ["private-mismatch"]
        _, output = self.run_observer("", ["--debrief"])
        self.assertIn("Paired comparison unavailable", output)
        self.assertNotIn("private-mismatch", output)
        self.assertNotIn("4 s more CPU", output)

    def test_debrief_retains_accepted_choices_after_skip_and_eof(self):
        report, _ = self.run_observer("\n2\n", ["--debrief"])
        self.assertEqual(report.pop("creator_feedback"), {"surprise": "helpful_cues"})
        self.assertEqual(report, self.report)
        self.assertEqual(self.run_observer("", ["--debrief"])[0], self.report)

    def test_lost_terminal_preserves_the_comparison_and_accepted_answers(self):
        class LostTerminal(io.StringIO):
            def write(self, value):
                if "What surprised" in value:
                    raise OSError("disconnected")
                return super().write(value)

        result, _ = self.run_observer("3\n", ["--debrief"], terminal=LostTerminal())
        self.assertEqual(result, {**self.report, "creator_feedback": {"worth_cost": "unsure"}})

    def test_malformed_debrief_options_do_not_disclose_input(self):
        stderr = io.StringIO()
        with (
            patch("sys.argv", ["observe_review", "--debrief=private-name"]),
            patch("sys.stderr", stderr),
            self.assertRaises(SystemExit),
        ):
            study.main()
        self.assertNotIn("private-name", stderr.getvalue())

    def test_observer_omits_debrief_without_opt_in(self):
        self.assertEqual(self.run_observer("", []), (self.report, ""))

    def test_debrief_reports_sampled_peak_or_unavailable(self):
        for mode, peak in (("manual", 1024), ("assisted", None)):
            self.report[mode]["sampled_memory"] = {"peak_rss_bytes": peak}
        with patch.object(study, "require_sampler", create=True):
            report, output = self.run_observer("", ["--debrief", "--sample-memory"])
        self.assertEqual(report, self.report)
        self.assertIn("Sampled peak RSS 1,024 bytes", output)
        self.assertIn("Sampled peak RSS unavailable", output)

    def test_sample_memory_requires_sampler_before_starting_check(self):
        def unavailable():
            raise SystemExit("Install the optional memory sampler.")

        with (
            patch("sys.argv", ["observe_review", "--check", "--sample-memory"]),
            patch.object(study, "require_sampler", side_effect=unavailable, create=True),
            self.assertRaises(SystemExit) as error,
        ):
            study.main()
        self.assertEqual(str(error.exception), "Install the optional memory sampler.")

    def test_debrief_rejects_scripted_or_noninteractive_use_before_reading_inputs(self):
        for args, message in (
            (["--check", "--debrief"], "cannot combine --check and --debrief"),
            (["--debrief", "missing", "missing", "missing"], "requires an interactive terminal"),
        ):
            stderr = io.StringIO()
            with (
                self.subTest(args=args),
                patch("sys.argv", ["observe_review", *args]),
                patch("sys.stdin", io.StringIO()),
                patch("sys.stderr", stderr),
                self.assertRaises(SystemExit) as error,
            ):
                study.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn(message, stderr.getvalue())


class TimedReviewTests(unittest.TestCase):
    def setUp(self):
        self.item = {
            "id": "clip",
            "volume": "Trial",
            "path": "secret.mp4",
            "revision": 0,
            "duration": 5,
            "data": library.EMPTY,
        }
        self.labels = {
            "clips": {"a": {"path": "secret.mp4", "protected": False}},
            "expected_exact": [],
        }
        self.pick = {"viewed": True, "choice": "protected", "rejected": True, "ranges": [[1, 3]]}
        self.answer = {"feedback": ["wrong"], "picks": [self.pick]}

    def freeze(self):
        return study.freeze(
            [self.item], self.labels, self.answer, [{"index": 0, "kind": "technical"}]
        )

    def test_rescue_range_and_explicit_rating(self):
        (row,), log = self.freeze()
        self.assertEqual(row["choice"], "protected")
        self.assertEqual(row["evidence"], [[1, 3]])
        self.assertEqual(log["rescued"], ["a"])
        self.assertEqual(log["suggestions"], 1)
        self.assertEqual(log["wrong"], 1)
        self.assertIn("suggestions_by_kind", log)
        self.assertEqual(
            log["suggestions_by_kind"]["technical"],
            {
                "available": 1,
                "rated": 1,
                "wrong": 1,
            },
        )
        self.answer["feedback"] = ["unrated"]
        self.assertEqual(self.freeze()[1]["suggestions"], 0)
        self.assertEqual(self.item["data"]["choice"], "undecided")

    def test_sample_memory_measures_each_pass_through_playback(self):
        phases = []

        @contextmanager
        def memory(enabled):
            if not enabled:
                yield None
                return
            phases.clear()
            result = {}
            yield result
            result.update(
                peak_rss_bytes=1024 * len(phases),
                samples=len(phases),
                missed_samples=0,
                interval_ms=100,
                scope="process_tree",
            )

        def evaluate_page(expression, data=None):
            if "begin" in expression:
                phases.append("playback")
            if "window.answer" in expression:
                return {
                    **self.answer,
                    "feedback": [],
                    "end": "stopped",
                    "failed": False,
                    "firstFrameSeconds": None,
                }
            return None

        def queue(*args):
            phases.append("queue")
            return [], 0

        page = SimpleNamespace(
            evaluate=evaluate_page,
            click=lambda *args: None,
            wait_for_function=lambda *a, **kw: None,
        )
        labels = {
            "goal_bytes": 1,
            **{mode: {**self.labels, "volume": mode} for mode in study.MODES},
        }
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(
                study, "player", side_effect=lambda *a: nullcontext((page, [self.item], []))
            ),
            patch.object(study, "queue", side_effect=queue),
            patch.object(study, "exercise"),
            patch.object(study, "observe_memory", side_effect=memory, create=True),
        ):
            home = Path(folder)
            (home / "catalog.sqlite").touch()
            _, _, ordinary = study.observe(None, home, labels, "manual", 90, True, None, "auto")
            self.assertNotIn("sampled_memory", ordinary)
            for mode, count in (("manual", 1), ("assisted", 2)):
                with self.subTest(mode=mode):
                    _, _, stats = study.observe(
                        None, home, labels, mode, 90, True, None, "auto", sample_memory=True
                    )
                    self.assertEqual(
                        stats.get("sampled_memory"),
                        {
                            "peak_rss_bytes": 1024 * count,
                            "samples": count,
                            "missed_samples": 0,
                            "interval_ms": 100,
                            "scope": "process_tree",
                        },
                    )

    def test_preflight_totals_include_checks_and_exclude_playback_and_counter_cost(self):
        comparison = {"elapsed_seconds": 4, "cpu_seconds": 2, "measured_read_bytes": 123}
        sets = {
            "metrics": comparison.copy(),
            **{
                mode: {"clips": {"a.mp4": {"duration": 5}, "b.mp4": {"duration": 5}}}
                for mode in study.MODES
            },
        }
        labels = {
            mode: {
                "volume": mode,
                "clips": {
                    "a": {"path": "a.mp4", "good_seconds": [[1, 3]]},
                    "b": {"path": "b.mp4"},
                },
            }
            for mode in study.MODES
        }

        def advance(seconds, own_cpu, child_cpu=0):
            nonlocal elapsed, cpu, children
            elapsed += seconds
            cpu += own_cpu
            children += child_cpu

        def light_scan(home, volume, *args):
            advance(2 if volume == "manual" else 3, 0.25, 0.5)
            return {"files": 2, "protected": 0}

        def compare(*args):
            nonlocal read_bytes
            advance(4, 1, 1)
            read_bytes += 123
            return sets

        def score(reference, logs=None, *args, **kwargs):
            advance(5, 1)
            return {"mismatches": [], **{mode: {"review_seconds": 20} for mode in study.MODES}}

        def duration_check(interval):
            advance(1, 0.25)
            return interval

        def rehearsal_labels(comparison):
            advance(2, 0.5)
            return labels

        def playback(*args, **kwargs):
            advance(20, 5, 1)
            return [], {}, {"end": "stopped", "resources": {"cpu_seconds": 6}}

        def sample():
            advance(100, 20, 10)
            return "disk", read_bytes

        def monotonic():
            return elapsed

        def getrusage(kind):
            return SimpleNamespace(
                ru_utime=cpu if kind == resource.RUSAGE_SELF else children,
                ru_stime=0,
                ru_maxrss=0,
            )

        for scripted, usb_reads, rehearsal in (
            (False, False, None),
            (False, True, None),
            (True, False, None),
            (True, True, None),
            (True, False, (rehearsal_labels, nullcontext)),
            (True, True, (rehearsal_labels, nullcontext)),
        ):
            with self.subTest(scripted=scripted, usb_reads=usb_reads, rehearsal=bool(rehearsal)):
                elapsed, cpu, children, read_bytes = 0, 0, 0, 0
                with (
                    tempfile.TemporaryDirectory() as folder,
                    patch.object(study.time, "monotonic", side_effect=monotonic),
                    patch("pyvidsort.resources.resource.getrusage", side_effect=getrusage),
                    patch("tools.device_reads.reader", return_value=("sysfs", "usb", sample)),
                    patch.object(study, "invoke", side_effect=light_scan),
                    patch.object(study, "media_job", side_effect=nullcontext),
                    patch.object(study.duplicates, "checked_roots"),
                    patch.object(study.prepare_review, "inspect", side_effect=compare),
                    patch.object(study, "score", side_effect=score),
                    patch.object(study, "span", side_effect=duration_check),
                    patch.object(study, "observe", side_effect=playback),
                ):
                    base = Path(folder)
                    roots = {mode: base / mode for mode in study.MODES}
                    for root in roots.values():
                        root.mkdir()
                    report = study.trial(
                        base / "work",
                        None,
                        None if rehearsal else labels,
                        roots,
                        "manual",
                        90,
                        usb_reads,
                        scripted,
                        rehearsal=rehearsal,
                    )
                self.assertEqual(
                    report.get("preflight_totals"), {"elapsed_seconds": 16, "cpu_seconds": 5}
                )
                self.assertEqual(report["comparison_preflight"], comparison)
                self.assertEqual(
                    report["preflight_usb"],
                    (
                        {"scope": "whole_disk", "disks": 1, "usb_read_bytes": 123}
                        if usb_reads
                        else None
                    ),
                )
                for mode in study.MODES:
                    self.assertEqual(report[mode]["resources"]["cpu_seconds"], 6)
                    self.assertEqual(
                        report[mode]["scripted_seconds" if scripted else "review_seconds"], 20
                    )

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
        "FFmpeg, FFprobe and NumPy required",
    )
    def test_all_evidence_after_exact_goal(self):
        if any("fd" not in tool(exe, "-protocols").split() for exe in ("ffprobe", "ffmpeg")):
            self.skipTest("FFmpeg and FFprobe fd protocols required")
        encoders = tool("ffmpeg", "-hide_banner", "-encoders")
        encoder_names = {line.split()[1] for line in encoders.splitlines() if len(line.split()) > 1}
        if not {"libx264", "aac"} <= encoder_names:
            self.skipTest("FFmpeg libx264 and AAC encoders required")
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            home, root = base / "work", base / "clips"
            root.mkdir()

            def encode(source, name, *audio):
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        source,
                        *audio,
                        "-c:v",
                        "libx264",
                        "-threads",
                        "1",
                        str(root / name),
                    ],
                    check=True,
                )

            pattern = "testsrc2=s=160x96:r=10:d=4"
            encode(pattern, "a.mp4")
            shutil.copyfile(root / "a.mp4", root / "b.mp4")
            encode(pattern, "c.mp4", "-f", "lavfi", "-i", "sine=frequency=440:duration=4")
            encode(pattern, "d.mp4", "-f", "lavfi", "-i", "sine=frequency=880:duration=4")
            encode("color=black:s=160x96:r=10:d=4", "e.mp4")
            goal = (root / "a.mp4").stat().st_size
            study.invoke(home, "Trial", "scan", root, "--profile", "light")
            items = sorted(study.invoke(home, "Trial", "find")["items"], key=lambda x: x["path"])

            cues, warnings = study.queue(home, "Trial", goal, items, evidence="all")
            auto, auto_warnings = study.queue(home, "Trial", goal, items)
            self.assertEqual([cue["kind"] for cue in auto], ["exact"])
            self.assertEqual(auto_warnings, 0)
            self.assertEqual([cue["kind"] for cue in cues], ["exact", "version", "technical"])
            self.assertEqual(warnings, 0)
            with patch.object(priority.visual, "similar", side_effect=ValueError("private.mp4")):
                _, unavailable = study.queue(home, "Trial", goal, items, evidence="all")
            self.assertEqual(unavailable, 1)

            labels = {
                "volume": "Trial",
                "clips": {p: {"path": p + ".mp4", "protected": p == "a"} for p in "abcde"},
                "expected_exact": [{"members": ["a", "b"], "preferred": "a", "bytes": goal}],
            }
            picks = [
                {**self.pick, "choice": choice, "ranges": [], "rejected": False}
                for choice in ("keep", "reject", "keep", "reject", "reject")
            ]
            feedback = ["useful", "wrong", "unrated"]
            rows, log = study.freeze(items, labels, {"picks": picks, "feedback": feedback}, cues)
            self.assertEqual(
                log["suggestions_by_kind"],
                {
                    "exact": {"available": 1, "rated": 1, "wrong": 0},
                    "version": {"available": 1, "rated": 1, "wrong": 1},
                    "technical": {"available": 1, "rated": 0, "wrong": 0},
                },
            )
            self.assertEqual(log["exact_label_conflicts"], 0)
            labels["expected_exact"][0]["preferred"] = "b"
            _, conflicting = study.freeze(
                items, labels, {"picks": picks, "feedback": feedback}, cues
            )
            self.assertEqual(conflicting, {**log, "exact_label_conflicts": 1})
            labels["expected_exact"][0]["preferred"] = "a"
            result = evaluate(labels, {**log, "elapsed_seconds": 10}, rows, goal, exact=None)
            self.assertEqual(result["reviewed_logical_bytes"], goal)
            self.assertEqual(result["shortfall_bytes"], 0)
            self.assertEqual(result["uncredited_rejections"], 2)
            self.assertEqual(result["suggestions_reviewed"], 2)
            self.assertEqual(result["wrong_suggestions"], 1)

    def test_cue_maps_version_reference_seek(self):
        items = [{"id": key} for key in ("keeper", "copy", "other")]
        keeper, copy, other = items
        rows = [
            priority.row(
                "version",
                copy,
                keeper,
                ["Matched"],
                evidence=[
                    {"at": 10.2, "reference_at": 10, "agreement": 1},
                    {"at": 12.2, "reference_at": 12, "agreement": 1},
                ],
                seconds=10.2,
            ),
            priority.row("exact", other, keeper, ["Exact"]),
            priority.row("technical", other, None, ["Picture"], seconds=4),
        ]
        with patch.object(study, "invoke", return_value={"queue": rows, "warnings": []}):
            cues, warnings = study.queue(None, "Trial", 10, items, evidence="all")
        self.assertEqual(warnings, 0)
        self.assertEqual(
            [(c["index"], c["reference"], c["seek"], c.get("reference_seek")) for c in cues],
            [(1, 0, 10.2, 10), (2, 0, 0, None), (2, None, 4, None)],
        )

    def test_useful_exact_cue_is_counted_when_it_conflicts_with_labels(self):
        names = ("keeper", "held", "moment", "spare", "other")
        items = [{**self.item, "id": name, "path": f"secret-{name}.mp4"} for name in names]
        labels = {
            "clips": {
                name: {"path": f"secret-{name}.mp4", "protected": name == "held"} for name in names
            },
            "expected_exact": [{"members": list(names[:4]), "preferred": "keeper", "bytes": 5}],
        }
        labels["clips"]["moment"]["good_seconds"] = [[1, 3]]
        pick = {**self.pick, "choice": "later", "ranges": [], "rejected": False}

        def log(*cues, rating="useful"):
            cues = [{"index": names.index(name), "kind": kind} for name, kind in cues]
            answer = {"picks": [pick] * len(items), "feedback": [rating] * len(cues)}
            return study.freeze(items, labels, answer, cues)[1]

        for name, expected in (("keeper", 1), ("held", 1), ("moment", 1), ("spare", 0)):
            with self.subTest(candidate=name):
                result = log((name, "exact"))
                self.assertEqual(result["exact_label_conflicts"], expected)
                self.assertEqual(result["suggestions"], 1)
                self.assertEqual(result["wrong"], 0)
                self.assertEqual(
                    result["suggestions_by_kind"]["exact"],
                    {"available": 1, "rated": 1, "wrong": 0},
                )
                self.assertNotIn("secret", json.dumps(result))
        mixed = log(("keeper", "exact"), ("spare", "exact"), ("keeper", "version"))
        self.assertEqual(mixed["exact_label_conflicts"], 1)
        self.assertEqual(log(("held", "technical"))["exact_label_conflicts"], 0)
        self.assertEqual(log()["exact_label_conflicts"], 0)
        for rating in ("unrated", "wrong"):
            result = log(("keeper", "exact"), rating=rating)
            self.assertEqual(result["exact_label_conflicts"], 1)
            self.assertEqual(result["wrong"], int(rating == "wrong"))

    def test_unseen_and_invalid_claims(self):
        for field, value in [
            ("viewed", False),
            ("ranges", [[2, 7]]),
            ("ranges", [[1, 1]]),
            ("choice", "reject"),
            ("choice", "delete"),
        ]:
            with (
                self.subTest(field=field),
                patch.dict(self.pick, {field: value}),
                self.assertRaises(ValueError),
            ):
                self.freeze()
        for value in ([], ["wrong", "wrong"], ["maybe"]):
            with patch.dict(self.answer, {"feedback": value}), self.assertRaises(ValueError):
                self.freeze()

    def test_no_temporary_directory_in_either_source(self):
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp).resolve()
            other, source = parent / "a", parent / "b"
            other.mkdir()
            source.mkdir()
            with (
                patch.dict(os.environ, {"TMPDIR": str(source)}),
                patch("tempfile.TemporaryDirectory") as create,
                self.assertRaises(ValueError),
            ):
                study.trial_directory(other, source)
            create.assert_not_called()

    def test_usb_requires_verified_counters_before_enumeration(self):
        roots = {m: Path("/") / m for m in study.MODES}
        with (
            patch.object(study, "DeviceReads") as reader,
            patch.object(study, "roster") as scan,
            self.assertRaises(ValueError),
        ):
            reader.return_value.connection = "internal"
            study.trial(None, None, {}, roots, "manual", 25, True)
        scan.assert_not_called()

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_frame_clock_includes_queue_and_ignores_stale_callbacks(self):
        html = Path(study.__file__).with_name("timed_review.html").read_text()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                for case, expected in (("switch", 1.5), ("missing", None), ("unsupported", None)):
                    page = browser.new_page()
                    page.set_content(html)
                    # No actual sources. Deliver callbacks out of order on A -> B -> A.
                    result = page.evaluate(
                        """test => {
                        const frames = [];
                        Object.defineProperty(performance, "now", {value: () => 100});
                        Object.defineProperty(player, "src", {value: "", writable: true});
                        Object.defineProperty(player, "currentSrc", {get: () => player.src});
                        player.requestVideoFrameCallback =
                            test === "unsupported" ? undefined : cb => frames.push(cb);
                        const clips = ["a","b"].map(name => ({name, url:"/"+name, bytes:10}));
                        intro({mode:"assisted", limit:30, goal:10, count:2});
                        begin({clips, cues:[], elapsed:1.25});
                        if (test === "switch") {
                            $("clip1").click();
                            $("clip0").click();
                            frames[0](101, {presentationTime:101});
                            frames[2](110, {presentationTime:90});
                            frames[3](360, {presentationTime:350});
                            $("clip1").click();
                        }
                        $("stop").click();
                        if (test === "missing") frames[0](400, {presentationTime:400});
                        return window.answer.firstFrameSeconds;
                    }""",
                        case,
                    )
                    self.assertEqual(result, expected)
                    page.close()
            finally:
                browser.close()

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH") and shutil.which("ffmpeg"),
        "Chrome, Playwright and FFmpeg required",
    )
    def test_browser_seeks_both_version_clips_and_ignores_stale_seeks(self):
        html = Path(study.__file__).with_name("timed_review.html").read_text()
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
            clip = Path(folder) / "synthetic.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=64x48:r=10:d=5",
                    "-c:v",
                    "libx264",
                    str(clip),
                ],
                check=True,
            )
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                page = browser.new_page()
                content = clip.read_bytes()

                def media(route):
                    requested = route.request.headers.get("range")
                    if not requested:
                        return route.fulfill(content_type="video/mp4", body=content)
                    first, last = requested.removeprefix("bytes=").split("-", 1)
                    first, last = int(first), int(last) if last else len(content) - 1
                    route.fulfill(
                        status=206,
                        content_type="video/mp4",
                        body=content[first : last + 1],
                        headers={"Content-Range": f"bytes {first}-{last}/{len(content)}"},
                    )

                page.route("http://review.test/*.mp4", media)
                page.route(
                    "http://review.test/",
                    lambda route: route.fulfill(content_type="text/html", body=html),
                )
                page.goto("http://review.test/")
                clips = [{"name": name, "url": f"/{name}.mp4", "bytes": 10} for name in "abcde"]
                cues = [
                    {
                        "index": 1,
                        "reference": 0,
                        "kind": "version",
                        "reasons": [],
                        "seek": 2.4,
                        "reference_seek": 1.3,
                    },
                    {
                        "index": 2,
                        "reference": 1,
                        "kind": "version",
                        "reasons": [],
                        "seek": 1.2,
                        "reference_seek": 3.1,
                    },
                    {
                        "index": 3,
                        "reference": None,
                        "kind": "technical",
                        "reasons": [],
                        "seek": 0.8,
                    },
                    {"index": 4, "reference": 0, "kind": "exact", "reasons": [], "seek": 0},
                ]
                page.evaluate(
                    """data => {
                        intro({mode:"assisted", limit:30, goal:10, count:5});
                        begin(data);
                        window.oldPlayerSeek = player.onloadedmetadata;
                        window.oldSideSeek = side.onloadedmetadata;
                    }""",
                    {"clips": clips, "cues": cues, "elapsed": 0},
                )

                def check(video, name, at):
                    page.wait_for_function(
                        """([id, name, at]) => {
                            const v = $(id);
                            return v.currentSrc.endsWith("/" + name + ".mp4") &&
                                v.readyState >= 2 && !v.seeking &&
                                Math.abs(v.currentTime - at) < 0.05;
                        }""",
                        arg=[video, name, at],
                        timeout=3000,
                    )

                check("player", "b", 2.4)
                check("side", "a", 1.3)
                page.evaluate("""() => {
                    $("clip2").click();
                    $("clip1").click();
                    $("clip2").click();
                }""")
                check("player", "c", 1.2)
                check("side", "b", 3.1)
                page.evaluate("() => { oldPlayerSeek.call(player); oldSideSeek.call(side); }")
                check("player", "c", 1.2)
                check("side", "b", 3.1)
                page.click("#pin")
                self.assertTrue(page.locator("#side").is_hidden())
                page.click("#pin")
                check("side", "c", 0)
                page.evaluate("() => oldSideSeek.call(side)")
                check("side", "c", 0)
                page.click("#clip3")
                check("player", "d", 0.8)
                check("side", "c", 0)
                page.click("#clip4")
                check("player", "e", 0)
                check("side", "a", 0)
                # Reusing a source must not revive its previous cue.
                page.evaluate("() => oldSideSeek.call(side)")
                check("side", "a", 0)
                page.evaluate("""() => {
                    $("clip1").click();
                    const pendingSeek = side.onloadedmetadata;
                    $("pin").click();
                    pendingSeek.call(side);
                    $("pin").click();
                }""")
                check("side", "b", 0)

                page.reload()
                page.evaluate(
                    """data => {
                        intro({mode:"manual", limit:30, goal:10, count:5});
                        begin(data);
                    }""",
                    {"clips": clips, "cues": [], "elapsed": 0},
                )
                check("player", "a", 0)
                self.assertTrue(page.locator("#cue").is_hidden())
                self.assertTrue(page.locator("#side").is_hidden())
                page.click("#pin")
                check("side", "a", 0)
                page.click("#clip1")
                check("player", "b", 0)
                check("side", "a", 0)
                page.click("#clip0")
                check("player", "a", 0)
                check("side", "b", 0)
            finally:
                browser.close()

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH") and shutil.which("ffmpeg"),
        "Chrome, Playwright and FFmpeg required",
    )
    def test_browser_organizer_corrects_different_marks(self):
        waits, statuses = [], []

        def distinct(page):
            count = page.locator("#list button").count()
            texts = [page.locator(f"#info{i}").inner_text() for i in range(count)]
            return [{"group": None if "Distinct" in text else 1} for text in texts]

        def organizer(page, expression, timeout, late):
            if "started" in expression:
                page.click("#start")
                return
            waits.append(expression)
            clips = distinct(page)
            i = next(i for i, clip in enumerate(clips) if clip["group"] is None)
            if len(waits) == 1:
                label_review.exercise(page, clips)
                return
            page.click(f"#clip{i}")
            page.wait_for_function("() => player.readyState >= 2")
            if len(waits) == 2:
                for t, button in ((0.1, "markIn"), (0.4, "markOut")):
                    page.evaluate("t => { player.currentTime = t; }", t)
                    page.wait_for_function("() => !player.seeking")
                    page.click("#" + button)
                label_review.exercise(page, clips)
                return
            statuses.append(page.locator("#labelStatus").inner_text())
            page.click("#undo")
            page.click("#claim")

        with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
            base = Path(folder).resolve()
            labels, roots = study.example(base)
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                with patch.object(label_review, "wait", organizer):
                    result = label_review.trial(
                        base / "reference",
                        browser,
                        roots,
                        labels["goal_bytes"],
                        labels["max_byte_difference"],
                        0,
                    )
            finally:
                browser.close()
        self.assertEqual(len(waits), 3)
        self.assertIn("Marked moments: set 1 has 1, this set had 2.", statuses[0])
        marks = [
            sum(len(clip["good_seconds"]) for clip in result[mode]["clips"].values())
            for mode in study.MODES
        ]
        self.assertEqual(marks, [1, 1])

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH") and shutil.which("ffmpeg"),
        "Chrome, Playwright and FFmpeg required",
    )
    def test_browser_organizer_reads_old_counts_as_those_of_the_last_save(self):
        saved, shown = [], []

        def choose(page, i, choice):
            page.click(f"#clip{i}")
            page.wait_for_function("i => current === i && player.readyState >= 2", arg=i)
            page.click(f"button[data-choice={choice}]")

        def mark(page):
            for t, button in ((0.5, "markIn"), (1.5, "markOut")):
                page.evaluate("t => { player.currentTime = t; }", t)
                page.wait_for_function("() => !player.seeking")
                page.click("#" + button)

        def organizer(page, expression, timeout, late):
            if "started" in expression:
                page.click("#start")
                return
            rows, status = page.locator("#list small"), page.locator("#labelStatus")
            if len(saved) == len(shown):
                groups = [text.split(" · ")[0] for text in rows.all_inner_texts()]
                for i, group in enumerate(groups):
                    choose(page, i, "later" if group in groups[:i] else "keep")
                choose(page, 0, "keep")
                mark(page)
                saved.append(rows.all_inner_texts())
            else:
                self.assertEqual(rows.all_inner_texts(), saved[-1])
                texts = [status.inner_text()]
                choose(page, 1, "protected")
                texts.append(status.inner_text())
                mark(page)
                texts.append(status.inner_text())
                shown.append(texts)
            page.click("#claim")

        with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
            base = Path(folder).resolve()
            patterns = base / "patterns"
            study.generate(patterns)
            roots = {mode: base / mode for mode in study.MODES}
            for (mode, root), sizes in zip(roots.items(), ((4, 2), (3, 3))):
                root.mkdir()
                for group, copies in enumerate(sizes):
                    take = patterns / f"take-{2 * group + study.MODES.index(mode)}.LRF"
                    for n in range(copies):
                        shutil.copyfile(take, root / f"{'ab'[group]}{n}.mp4")
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                with patch.object(label_review, "wait", organizer):
                    result = label_review.trial(base / "work", browser, roots, 1, 10**9, 0)
            finally:
                browser.close()
        self.assertEqual(len(shown), 2)
        for texts, counts in zip(
            shown,
            (
                ["Copies that could go then: group 1: 3, group 2: 1."],
                [
                    "Marked moments: set 1 has 2, this set had 1.",
                    "highest first: set 1 has 2 and 1, this set had 2 and 2.",
                ],
            ),
        ):
            # The advice stays, and its counts belong to the last save after each change.
            self.assertEqual(texts, texts[:1] * 3)
            self.assertIn("your last save", texts[0])
            for count in counts:
                self.assertIn(count, texts[0])
            self.assertNotRegex(texts[0], r"\bnow\b|this set has")
        for mode in study.MODES:
            clips = result[mode]["clips"].values()
            self.assertEqual(sorted(label_review.removable(result[mode])), [1, 2])
            self.assertEqual(sum(len(clip["good_seconds"]) for clip in clips), 2)

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH") and shutil.which("ffmpeg"),
        "Chrome, Playwright and FFmpeg required",
    )
    def test_browser_labeling_gives_a_reason_when_the_page_or_browser_stops(self):
        label, summary = label_review.exercise, label_review.summary
        pages = []

        def crash(page):
            with self.assertRaises(PlaywrightError):
                page.goto("chrome://crash")

        def close(page):
            page.context.browser.new_browser_cdp_session().send("Browser.close")

        def between(labels):
            close(pages[-1])
            return summary(labels)

        stopped = "The labeling page stopped unexpectedly. Nothing was saved."
        closed = "The labeling window was closed or the browser stopped. Nothing was saved."
        for name, number, end, reason in (
            ("page crashes in set 1", 1, crash, stopped),
            ("page crashes in set 2", 2, crash, stopped),
            ("browser ends in set 1", 1, close, closed),
            ("browser ends between the sets", 3, None, closed),
        ):
            pages.clear()

            def exercise(page, clips, number=number, end=end):
                pages.append(page)
                if len(pages) == number:
                    end(page)
                else:
                    label(page, clips)

            with (
                self.subTest(name),
                patch("sys.argv", ["label_review", "--check"]),
                patch.object(label_review, "exercise", exercise),
                patch.object(label_review, "summary", between if end is None else summary),
            ):
                with self.assertRaises(SystemExit) as error:
                    label_review.main()
                self.assertEqual(str(error.exception), reason)

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH") and shutil.which("ffmpeg"),
        "Chrome, Playwright and FFmpeg required",
    )
    def test_browser_synthetic_passes_and_early_stop(self):
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
            base = Path(folder).resolve()
            labels, roots = study.example(base)
            before = {m: study.roster(roots[m]) for m in study.MODES}
            browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
            try:
                reference = label_review.trial(
                    base / "reference",
                    browser,
                    roots,
                    labels["goal_bytes"],
                    labels["max_byte_difference"],
                    0,
                    scripted=True,
                )
                self.assertEqual(reference["schema"], 2)
                result = study.trial(base, browser, reference, roots, "assisted", 90, scripted=True)
                self.assertTrue(result["labels_version_checked"])
                for mode in study.MODES:
                    for clip in reference[mode]["clips"].values():
                        self.assertNotIn(clip["version"], json.dumps(result))
                self.assertTrue(result["scripted"])
                self.assertEqual(result["evidence"], "auto")
                self.assertIsNone(result["seconds_saved"])
                self.assertIsNone(result["preflight_usb"])
                self.assertNotIn(".mp4", json.dumps(result))
                for mode in study.MODES:
                    arm = result[mode]
                    self.assertEqual(arm["end"], "claimed")
                    self.assertGreater(arm["first_preview_seconds"], 0)
                    self.assertLessEqual(arm["first_preview_seconds"], arm["scripted_seconds"])
                    self.assertEqual(arm["rescued"], 1)
                    self.assertEqual(arm["shortfall_bytes"], 0)
                    self.assertEqual(arm["moments_without_full_mark"], 0)
                    expected = int(mode == "assisted")
                    self.assertEqual(arm["suggestions_reviewed"], expected)
                    self.assertEqual(
                        arm["suggestions_by_kind"]["exact"],
                        {"available": expected, "rated": expected, "wrong": 0},
                    )
                    self.assertEqual(arm["exact_label_conflicts"], 0)
                    self.assertEqual(arm["analysis_warnings"], 0)
                    self.assertIsNone(arm["resources"]["usb_read_bytes"])
                    self.assertGreater(arm["storage"]["peak_bytes"]["total"], 0)

                def stop(page, assisted):
                    self.assertEqual(page.locator("#cue").is_visible(), assisted)
                    self.assertTrue(page.locator("#labelInstructions").is_hidden())
                    self.assertTrue(page.locator("#labelSet").is_hidden())
                    self.assertEqual(page.locator("[data-choice=keep]").inner_text(), "Keep")
                    self.assertTrue(page.is_disabled("#claim"))
                    page.click("#stop")

                ticks = iter([0, 0, 100, 612, 2000, 2000, 3000, 4024])
                with (
                    patch.object(study, "exercise", side_effect=stop),
                    patch(
                        "tools.device_reads.reader",
                        return_value=("sysfs", "usb", lambda: ("hidden", next(ticks))),
                    ),
                ):
                    stopped = study.trial(
                        base / "retry",
                        browser,
                        labels,
                        roots,
                        "manual",
                        90,
                        usb_reads=True,
                        scripted=True,
                        evidence="all",
                    )
                self.assertEqual(stopped["evidence"], "all")
                self.assertFalse(stopped["labels_version_checked"])
                self.assertEqual(
                    stopped["preflight_usb"],
                    {"scope": "whole_disk", "disks": 1, "usb_read_bytes": 512},
                )
                self.assertEqual(stopped["manual"]["resources"]["usb_read_bytes"], 0)
                self.assertEqual(stopped["assisted"]["resources"]["usb_read_bytes"], 1024)
                self.assertNotIn("hidden", json.dumps(stopped))
                for mode in study.MODES:
                    self.assertEqual(stopped[mode]["end"], "stopped")
                    self.assertEqual(stopped[mode]["device_reads"]["samples"], 2)
                    self.assertEqual(stopped[mode]["reviewed_logical_bytes"], 0)
                    self.assertEqual(study.roster(roots[mode]), before[mode])
            finally:
                browser.close()
