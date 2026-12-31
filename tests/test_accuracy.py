"""Private scoring must distinguish misses, excluded inputs and unlabelled evidence."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_batch import spelled
from tools import benchmark_readonly as benchmark
from tools import evaluate_accuracy as trial
from tools import trial_memory


def group(label, picture, **flags):
    return {"exact": label, "picture": picture, "flags": flags}


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.labels = {
            "a": group("1", "X", underexposure=True),
            "b": group("1", "X", underexposure=True),
            "c": group("2", "X", underexposure=False),
            "d": group("3", "Y"),
        }
        self.exact = {
            "excluded": {},
            "groups": [{"keeper": "b", "copies": ["a"], "verification": "full byte comparison"}],
        }
        self.visual = {
            "pairs": [{"paths": ["a", "b"]}, {"paths": ["c", "a"]}, {"paths": ["a", "d"]}],
            "weak_pairs": [{"paths": ["b", "c"]}],
            "insufficient": [],
            "truncated": 0,
            "coverage": dict.fromkeys(self.labels),
        }
        self.quality = {
            "clips": [
                {
                    "path": p,
                    "windows": [
                        {"penalties": {"underexposure": 50} if p != "b" else {}, "shake": None}
                    ]
                    * 2,
                }
                for p in self.labels
            ]
        }

    def score(self):
        return trial.score(self.labels, self.exact, self.visual, self.quality)

    def test_pairs_weak_candidates_and_unknown_flags(self):
        r = self.score()
        self.assertEqual(r["exact"]["hits"], 1)
        self.assertEqual(r["visual"]["hits"], 1)
        self.assertEqual(r["visual"]["precision"], 0.5)
        self.assertEqual(r["visual"]["recall"], 0.5)
        self.assertEqual(r["weak"]["hits"], 1)
        dark = r["signals"]["underexposure"]
        self.assertEqual((dark["hits"], dark["misses"], dark["false_positives"]), (1, 1, 1))
        self.assertEqual(dark["unlabeled"], 1)
        self.assertEqual(dark["false_positive_rate"], 1)
        self.assertIsNone(r["signals"]["possible blur"]["precision"])

    def test_visual_misses_partition_mixed_evidence(self):
        for path, picture in {"e": "Y", "f": "Y", "g": "Z", "h": "Z"}.items():
            self.labels[path] = group(path, picture)
            self.quality["clips"].append({"path": path, "windows": [{"penalties": {}}]})
        self.visual.update(
            coverage=dict.fromkeys(self.labels),
            pairs=[{"paths": ["c", "a"]}],
            insufficient=["d", "e"],
        )
        result = self.score()
        self.assertEqual(result["visual"]["misses"], 5)
        self.assertEqual(
            result.get("visual_misses"), {"weak_only": 1, "insufficient": 3, "unreported": 1}
        )

    def test_visual_with_weak_counts_review_pairs_and_added_false_positives(self):
        self.visual["weak_pairs"].extend([{"paths": ["d", "b"]}, {"paths": ["b", "a"]}])
        result = self.score()
        self.assertEqual(
            result.get("visual_with_weak"),
            {
                "evaluated": 5,
                "positives": 2,
                "hits": 2,
                "false_positives": 2,
                "misses": 0,
                "precision": 0.5,
                "recall": 1.0,
                "false_positive_rate": 2 / 3,
                "review_pairs": 4,
                "extra_false_positives": 1,
            },
        )

    def test_visual_with_weak_preserves_empty_denominators(self):
        self.labels = {"a": self.labels["a"], "b": self.labels["b"]}
        self.quality["clips"] = self.quality["clips"][:2]
        self.visual.update(coverage=dict.fromkeys(self.labels), pairs=[], weak_pairs=[])
        result = self.score()
        self.assertEqual(
            result.get("visual_misses"), {"weak_only": 0, "insufficient": 0, "unreported": 0}
        )
        self.assertEqual(
            result["visual_with_weak"],
            {
                "evaluated": 0,
                "positives": 0,
                "hits": 0,
                "false_positives": 0,
                "misses": 0,
                "precision": None,
                "recall": None,
                "false_positive_rate": None,
                "review_pairs": 0,
                "extra_false_positives": 0,
            },
        )

    def test_absent_motion_does_not_count_as_correct(self):
        self.labels["a"]["flags"]["possible shake"] = False
        shake = self.score()["signals"]["possible shake"]
        self.assertEqual(shake["unmeasured"], 1)
        self.assertIsNone(shake["false_positive_rate"])

    def test_exclusions_and_insufficient_samples_remain_visible(self):
        self.exact.update(excluded={"a": ["companion"]}, groups=[])
        self.visual.update(pairs=[], weak_pairs=[], insufficient=["c"])
        r = self.score()
        self.assertEqual(r["exact"]["excluded_positive_pairs"], 1)
        self.assertEqual(r["exact"]["misses"], 0)
        self.assertIsNone(r["exact"]["recall"])
        self.assertEqual(r["visual"]["misses"], 2)
        self.assertEqual(r["insufficient"], 1)

    def test_false_exact_and_missed_pairs_are_reported(self):
        self.exact["groups"][0]["copies"] = ["c"]
        r = self.score()
        self.assertEqual(r["exact"]["false_positives"], 1)
        self.assertEqual(r["exact"]["misses"], 1)
        self.assertFalse(r["exact_agreement"])

    def test_incomplete_or_unexpected_evidence_fails(self):
        for item, field, bad in [
            (self.visual, "truncated", 1),
            (self.visual, "coverage", {"a": {}}),
            (self.visual, "pairs", [{"paths": ["a", "a"]}]),
            (self.visual, "weak_pairs", [{"paths": ["a", "c"]}]),
            (self.quality, "clips", []),
            (self.exact["groups"][0], "verification", "size"),
        ]:
            with (
                self.subTest(field=field),
                patch.dict(item, {field: bad}),
                self.assertRaises(ValueError),
            ):
                self.score()


class EditWorksheetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "recordings"
        self.root.mkdir()
        self.path = self.base / "private.json"
        self.paths = ["private-a.mp4", "private-b.mp4", "private-c.mp4"]
        for name in self.paths:
            (self.root / name).write_text(name)
        # These stages use synthetic bytes and never start FFmpeg.
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("pyvidsort.cli.media_job", return_value=contextlib.nullcontext()))
        stack.enter_context(patch("pyvidsort.media.tool", return_value="ffprobe fd"))
        stack.enter_context(
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []})
        )
        trial.measure(self.root, self.path, create=True)
        sheet = json.loads(self.path.read_text())
        for name, clip in sheet["clips"].items():
            clip.update(group(name, "private-picture-label"))
        self.path.write_text(json.dumps(sheet))
        self.run_stage = trial.run
        self.edits = {
            "candidate_clips": 3,
            "checked_clips": 3,
            "reused_clips": 1,
            "sources": {"original": 3, str(self.root): 1},
            "changed_pairs": 1,
            "inconclusive_pairs": 1,
            "sampled_seconds": 13.5,
            "fallbacks": {self.paths[0]: str(self.root)},
        }

    def stage(self, args):
        common = {"complete": True, "errors": [], "metrics": {}, "sources": {}, "fallbacks": {}}
        if args.command == "duplicates" and args.similar:
            a, b, c = self.paths
            pairs = [{"paths": [a, b]}, {"paths": [b, c]}, {"paths": [a, c]}]
            visual = {
                **common,
                "pairs": pairs,
                "weak_pairs": [],
                "mode": "auto",
                "aligned": args.aligned or args.check_edits,
                "coverage": dict.fromkeys(self.paths),
                "insufficient": [],
                "truncated": 0,
                "comparisons": 3,
            }
            if args.check_edits:
                visual.update(pairs=pairs[:1], weak_pairs=pairs[1:], edit_checks=self.edits)
                pairs[1]["edit_check"] = {"ranges": [{"start": 1.25, "end": 2.5}]}
            return visual
        if args.command == "quality":
            return {
                **common,
                "clips": [{"path": name, "windows": [{"penalties": {}}]} for name in self.paths],
                "cache_bytes": 0,
            }
        return self.run_stage(args)

    def test_opt_in_scores_primary_pairs_and_prints_only_edit_aggregates(self):
        with (
            patch.dict("sys.modules", {"psutil": None}),
            patch.object(trial, "run", side_effect=self.stage),
            patch("sys.argv", ["accuracy", str(self.root), str(self.path), "--check-edits"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            trial.main()
            baseline = trial.measure(self.root, self.path)
        payload = out.getvalue()
        result = json.loads(payload)
        self.assertTrue(result["aligned"])
        self.assertEqual(result["visual"]["recall"], 1 / 3)
        self.assertEqual(result["visual"]["precision"], 1)
        self.assertEqual(result["weak"]["hits"], 2)
        self.assertEqual(baseline["visual"]["hits"], 3)
        for metrics in baseline["metrics"].values():
            self.assertNotIn("sampled_memory", metrics)
        self.assertNotIn("edit_checks", baseline)
        self.assertFalse(baseline["aligned"])
        self.assertEqual(
            result["edit_checks"],
            {
                "checked_clips": 3,
                "reused_clips": 1,
                "sources": {"original": 3},
                "changed_pairs": 1,
                "inconclusive_pairs": 1,
            },
        )
        for private in (str(self.base), *self.paths, "private-picture-label", "ranges"):
            self.assertNotIn(private, payload)

    def test_incomplete_edit_coverage_never_prints_a_score(self):
        self.edits["checked_clips"] = 2
        with (
            patch.object(trial, "run", side_effect=self.stage),
            patch("sys.argv", ["accuracy", str(self.root), str(self.path), "--check-edits"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaisesRegex(SystemExit, "No score") as stop,
        ):
            trial.main()
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn(str(self.root), str(stop.exception))

    def test_paired_originals_rejects_proxy_evidence_before_publishing(self):
        report = self.base / "result.json"

        def stage(args):
            data = self.stage(args)
            if args.command == "quality" or (args.command == "duplicates" and args.similar):
                data["mode"] = "original" if args.originals else "auto"
                data["metrics"] = {"cpu_seconds": 1, "elapsed_seconds": 1}
            if args.command == "quality" and args.originals:
                data["sources"] = {"lrf": 1}
            return data

        with (
            patch.object(trial, "run", side_effect=stage),
            patch(
                "sys.argv",
                [
                    "accuracy",
                    str(self.root),
                    str(self.path),
                    "--compare-sources",
                    "--report",
                    str(report),
                ],
            ),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaisesRegex(SystemExit, "No score"),
        ):
            trial.main()
        self.assertEqual(out.getvalue(), "")
        self.assertFalse(report.exists())

    def test_paired_report_scores_visual_misses_and_weak_review_per_arm(self):
        def stage(args):
            data = self.stage(args)
            if args.command == "quality" or (args.command == "duplicates" and args.similar):
                data["mode"] = "original" if args.originals else "auto"
                data["metrics"] = {"cpu_seconds": 1, "elapsed_seconds": 1}
            if args.command == "duplicates" and args.similar and args.originals:
                a, b, c = self.paths
                data.update(pairs=[{"paths": [a, b]}], weak_pairs=[], insufficient=[c])
            elif args.command == "duplicates" and args.similar:
                data["weak_pairs"].append(data["pairs"].pop())
            return data

        with (
            patch.object(trial, "run", side_effect=stage),
            patch("sys.argv", ["accuracy", str(self.root), str(self.path), "--compare-sources"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            trial.main()
        payload = out.getvalue()
        result = json.loads(payload)
        for arm, weak, insufficient, review_pairs in (
            ("automatic", 1, 0, 3),
            ("originals", 0, 2, 1),
        ):
            with self.subTest(arm=arm):
                self.assertEqual(
                    result[arm].get("visual_misses"),
                    {"weak_only": weak, "insufficient": insufficient, "unreported": 0},
                )
                self.assertEqual(result[arm]["visual_with_weak"]["review_pairs"], review_pairs)
        self.assertEqual(
            result["comparison"]["visual"]["matches"],
            {"both": 1, "automatic_only": 1, "originals_only": 0, "neither": 1},
        )
        for private in (*self.paths, "private-picture-label"):
            self.assertNotIn(private, payload)

    def test_sample_memory_is_scoped_to_each_scoring_stage(self):
        for paired in (False, True):
            with self.subTest(paired=paired):
                self.assert_scoped_stage_memory(paired=paired)

    def assert_scoped_stage_memory(self, *, paired):
        active = None
        calls = []
        readings = iter([100, 200, 300, 400, 500, 600, 700])

        @contextlib.contextmanager
        def observe(enabled):
            nonlocal active
            if not enabled:
                yield None
                return
            self.assertIsNone(active)
            active = {
                "scope": "process_tree",
                "interval_ms": 250,
                "samples": 2,
                "missed_samples": 0,
                "peak_rss_bytes": next(readings),
            }
            try:
                yield active
            finally:
                active = None

        def stage(args):
            name = args.command
            if name == "duplicates":
                name = "visual" if args.similar else "exact"
            calls.append((args.work_dir.name, name, active is not None))
            data = self.stage(args)
            if name in ("visual", "quality"):
                data["mode"] = "original" if args.originals else "auto"
                data["metrics"] = {
                    "cpu_seconds": 1,
                    "elapsed_seconds": 1,
                    "peak_rss_bytes": 900,
                }
            return data

        def snapshot(*args, **kwargs):
            self.assertIsNone(active)
            return real_snapshot(*args, **kwargs)

        real_snapshot = trial.snapshot
        report = self.base / f"sampled-{paired}.json"
        flags = ["--compare-sources"] if paired else []
        with (
            patch.dict("sys.modules", {"psutil": object()}),
            patch.object(trial_memory, "observe_memory", observe),
            patch.object(trial, "run", side_effect=stage),
            patch.object(trial, "snapshot", side_effect=snapshot),
            patch(
                "sys.argv",
                [
                    "accuracy",
                    str(self.root),
                    str(self.path),
                    "--sample-memory",
                    "--report",
                    str(report),
                    *flags,
                ],
            ),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            trial.main()
        self.assertIsNone(active)
        expected = [
            ("scout", "scan", False),
            ("trial", "scan", True),
            ("trial", "exact", True),
            ("trial", "visual", True),
            ("trial", "quality", True),
        ]
        if paired:
            expected += [("originals", name, True) for name in ("scan", "visual", "quality")]
        self.assertEqual(calls, [*expected, ("scout", "scan", False)])
        self.assertEqual(report.read_text(), out.getvalue())
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)
        result = json.loads(out.getvalue())
        automatic = result["automatic"]["metrics"] if paired else result["metrics"]
        exact = result["exact_metrics"] if paired else automatic["exact"]
        self.assertEqual(exact["sampled_memory"]["peak_rss_bytes"], 200)
        for name, peak in (("scan", 100), ("visual", 300), ("quality", 400)):
            self.assertEqual(automatic[name]["sampled_memory"]["peak_rss_bytes"], peak)
        self.assertEqual(automatic["visual"]["peak_rss_bytes"], 900)
        if paired:
            for name, peak in (("scan", 500), ("visual", 600), ("quality", 700)):
                metrics = result["originals"]["metrics"][name]
                self.assertEqual(metrics["sampled_memory"]["peak_rss_bytes"], peak)

    def test_sample_memory_stops_and_closes_the_sampler_on_stage_error(self):
        @contextlib.contextmanager
        def observe(enabled):
            if not enabled:
                yield None
                return
            events.append("start")
            try:
                yield {"peak_rss_bytes": 100}
            finally:
                events.append("stop")

        def stage(args):
            events.append(args.command)
            if args.command == "duplicates" and args.similar:
                return {"complete": False, "errors": [{"path": "private"}]}
            return self.stage(args)

        events = []
        report = self.base / "failed.json"
        with (
            patch.dict("sys.modules", {"psutil": object()}),
            patch.object(trial_memory, "observe_memory", observe),
            patch.object(trial, "run", side_effect=stage),
            patch(
                "sys.argv",
                [
                    "accuracy",
                    str(self.root),
                    str(self.path),
                    "--sample-memory",
                    "--report",
                    str(report),
                ],
            ),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaisesRegex(SystemExit, r"^No score\. visual stopped") as stop,
        ):
            trial.main()
        self.assertNotIn("private", str(stop.exception))
        self.assertEqual(out.getvalue(), "")
        self.assertFalse(report.exists())
        self.assertEqual(
            events,
            [
                "scan",
                "start",
                "scan",
                "stop",
                "start",
                "duplicates",
                "stop",
                "start",
                "duplicates",
                "stop",
            ],
        )

    def test_edit_checks_cannot_prepare_a_worksheet(self):
        unused = self.base / "unused.json"
        with self.assertRaises(ValueError):
            trial.measure(self.root, unused, create=True, check_edits=True)
        with (
            patch(
                "sys.argv", ["accuracy", str(self.root), str(unused), "--prepare", "--check-edits"]
            ),
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            trial.main()
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("--check-edits cannot be used with --prepare", err.getvalue())
        self.assertFalse(unused.exists())


class WorksheetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "sources"
        self.root.mkdir()
        self.path = self.base / "private.json"
        self.source = self.root / "personal.mp4"
        self.source.write_bytes(b"sample")
        self.proxy = self.source.with_suffix(".LRF")
        self.proxy.write_bytes(b"preview")
        self.sidecar = self.source.with_suffix(".xmp")
        self.sidecar.write_bytes(b"private")
        (self.root / "another.mp4").write_bytes(b"sample")
        self.assertEqual(trial.measure(self.root, self.path, create=True), {"prepared": 2})
        self.sheet = json.loads(self.path.read_text())
        for c in self.sheet["clips"].values():
            c.update(group("copy", "same"))
        self.path.write_text(json.dumps(self.sheet))

    def test_limit_matches_read_only_benchmark_and_keeps_labels_blank(self):
        for folder in ("b", "c"):
            (self.root / folder).mkdir()
            (self.root / folder / "take.mp4").write_bytes(b"take")
        (self.root / "empty.mp4").touch()
        sheet = self.base / "sample.json"
        with (
            patch(
                "sys.argv", ["accuracy", str(self.root), str(sheet), "--prepare", "--limit", "2"]
            ),
            patch("pyvidsort.media.probe", side_effect=AssertionError("decoded")),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            trial.main()
        self.assertEqual(json.loads(out.getvalue()), {"prepared": 2})
        clips = json.loads(sheet.read_text())["clips"]
        self.assertEqual(list(clips), ["b/take.mp4", "personal.mp4"])
        for entry in clips.values():
            self.assertIsNone(entry["picture"])
            self.assertIsNone(entry["exact"])
            self.assertTrue(all(v is None for v in entry["flags"].values()))
        actual = []
        execute = benchmark.execute

        def capture(*args, **kwargs):
            data = execute(*args, **kwargs)
            if "--profile" in args:
                actual.append(sorted(c["path"] for c in data["clips"]))
            return data

        home = self.base / "benchmark"
        home.mkdir()
        with (
            patch.object(benchmark, "execute", side_effect=capture),
            patch("pyvidsort.media.tool", return_value="ffprobe fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 2, "streams": []}),
        ):
            benchmark.measure(self.root, home, 2, scans_only=True)
        self.assertEqual(actual, [list(clips)] * 6)

    def test_limit_only_applies_to_preparation_and_changes_stop_publication(self):
        sheet = self.base / "sample.json"
        for create, limit in ((False, 2), (True, 1), (True, 65), (True, True)):
            with self.assertRaises(ValueError):
                trial.measure(self.root, sheet, create=create, limit=limit)
        with (
            patch.object(trial, "roster", side_effect=[trial.roster(self.root), {}]),
            self.assertRaises(ValueError),
        ):
            trial.measure(self.root, sheet, create=True, limit=16)
        self.assertFalse(sheet.exists())

    def test_worksheet_is_exclusive_and_separate(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for bad in (self.path, self.root / "other.json", self.source):
            with self.assertRaises((OSError, ValueError)):
                trial.measure(self.root, bad, create=True)
        self.assertFalse((self.root / "other.json").exists())
        self.assertEqual(self.source.read_bytes(), b"sample")
        self.assertEqual(json.loads(self.path.read_text()), self.sheet)

    def test_worksheet_inside_the_source_is_not_scored(self):
        """Private labels next to the clips can be shared or lost together with them."""
        (self.root / "notes").mkdir()
        again = self.base / "again"
        again.symlink_to(self.root, target_is_directory=True)
        with patch.object(trial, "roster", side_effect=AssertionError("scanned")):
            for folder in (self.root, self.root / "notes", again / "notes"):
                sheet = folder / "labels.json"
                sheet.write_bytes(self.path.read_bytes())
                with (
                    self.subTest(folder.relative_to(self.base)),
                    self.assertRaisesRegex(ValueError, "Missing or inconsistent"),
                ):
                    trial.measure(self.root, sheet)
            # The same worksheet outside the source gets to the scan.
            with self.assertRaisesRegex(AssertionError, "scanned"):
                trial.measure(self.root, self.path)

    def test_worksheet_stays_outside_the_checkout_under_any_spelling(self):
        checkout = self.base / "Checkout"
        (checkout / "private").mkdir(parents=True)
        (checkout / "tools").mkdir()
        (self.base / "Checkout 2").mkdir()
        alias = self.base / "again"
        alias.symlink_to(self.base, target_is_directory=True)
        inside = [checkout, checkout / "private", alias / "Checkout", alias / "Checkout/private"]
        # On a drive that ignores case, this is the same folder too.
        if (self.base / "CHECKOUT").exists():
            inside += [self.base / "CHECKOUT", self.base / "CHECKOUT/PRIVATE"]
        with patch.object(benchmark, "CHECKOUT", checkout):
            for folder in inside:
                with (
                    self.subTest(folder=folder.relative_to(self.base)),
                    spelled(alias),
                    patch.object(trial, "roster", side_effect=AssertionError("scanned")),
                    self.assertRaisesRegex(ValueError, "inside the source checkout"),
                ):
                    trial.measure(self.root, folder / "labels.json", create=True)
            self.assertEqual(list(checkout.rglob("*.json")), [])
            # A folder next to the checkout, with a similar name, stays allowed.
            for folder in (self.base / "Checkout 2", self.base, alias):
                sheet = folder / "labels.json"
                with self.subTest(folder=folder.relative_to(self.base)), spelled(alias):
                    trial.measure(self.root, sheet, create=True)
                sheet.unlink()

    def test_changed_preview_and_master_fail_before_any_probe(self):
        for path in (self.proxy, self.source):
            with self.subTest(subject=path.suffix):
                if path == self.source:
                    self.path.unlink()
                    trial.measure(self.root, self.path, create=True)
                    doc = json.loads(self.path.read_text())
                    for c in doc["clips"].values():
                        c.update(group("copy", "same"))
                    self.path.write_text(json.dumps(doc))
                path.write_bytes(b"changed and replaced")
                with (
                    patch("pyvidsort.media.probe", side_effect=AssertionError),
                    self.assertRaises(ValueError),
                ):
                    trial.measure(self.root, self.path)

    def test_same_size_sidecar_replacement_invalidates_the_worksheet(self):
        replacement = self.base / "replacement"
        replacement.write_bytes(b"updated")
        replacement.replace(self.sidecar)
        with (
            patch("pyvidsort.media.probe", side_effect=AssertionError),
            self.assertRaises(ValueError),
        ):
            trial.measure(self.root, self.path)

    def test_hidden_take_sidecar_is_bound_but_system_folders_are_not(self):
        for folder in (".takes", ".Trashes"):
            (self.root / folder).mkdir()
            (self.root / folder / "hidden.mp4").write_bytes(b"sample")
            (self.root / folder / "hidden.xmp").write_bytes(b"private")
        self.path.unlink()
        self.assertEqual(trial.measure(self.root, self.path, create=True), {"prepared": 3})
        doc = json.loads(self.path.read_text())
        self.assertIn(".takes/hidden.mp4", doc["clips"])
        for c in doc["clips"].values():
            c.update(group("copy", "same"))
        self.path.write_text(json.dumps(doc))

        class Accepted(Exception):
            pass

        def replace(folder):
            replacement = self.base / "replacement"
            replacement.write_bytes(b"updated")
            replacement.replace(self.root / folder / "hidden.xmp")

        # Reaching the first probe means that every label version was accepted.
        for folder, expected in ((".Trashes", Accepted), (".takes", ValueError)):
            replace(folder)
            with (
                self.subTest(folder=folder),
                patch("pyvidsort.media.tool", return_value="version fd"),
                patch.object(trial, "read_labels", wraps=trial.read_labels) as labels,
                patch.object(trial, "score", side_effect=AssertionError),
                patch.object(trial, "invoke", side_effect=self.stop_after_scout(Accepted)),
                self.assertRaises(expected),
            ):
                trial.measure(self.root, self.path)
            labels.assert_called_once()

    @staticmethod
    def stop_after_scout(error):
        real = trial.invoke

        def stage(home, *args, **kwargs):
            if home.name != "scout":
                raise error
            return real(home, *args, **kwargs)

        return stage

    def test_scanned_clip_missing_from_the_roster_stops_the_check(self):
        entries = trial.roster(self.root)
        home = self.base / "scout"
        trial.invoke(home, "scan", self.root, "-r")
        self.assertEqual(len(trial.snapshot(home, entries)), 2)
        del entries["another.mp4"]
        with self.assertRaises(ValueError):
            trial.snapshot(home, entries)

    def test_refuse_missing_ambiguous_or_unknown_labels(self):
        for change in (
            {"exact": None},
            {"picture": "contradiction"},
            {"flags": {"possible shake": 0}},
            {"flags": {"unlisted": True}},
            {"path": "../other"},
            {"bytes": True},
        ):
            with (
                self.subTest(change=change),
                patch.dict(self.sheet["clips"][self.source.name], change),
                self.assertRaises(ValueError),
            ):
                self.path.write_text(json.dumps(self.sheet))
                trial.measure(self.root, self.path)
        self.path.write_text('{"schema":1,"schema":1,"clips":{}}')
        with self.assertRaises(ValueError):
            trial.measure(self.root, self.path)

    def run_main(self, *flags):
        """Return the exit status or message. Nothing may be printed without a score."""
        with (
            patch("sys.argv", ["accuracy", str(self.root), str(self.path), *flags]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            trial.main()
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        return stop.exception.code

    def test_preparation_names_the_wrong_place_and_what_to_do(self):
        checkout = self.base / "checkout"
        for folder in (checkout / "tools", self.root / "notes"):
            folder.mkdir(parents=True)
        for folder, reason in (
            (checkout / "tools", "Choose a folder outside the checkout."),
            (self.root / "notes", "Choose a folder outside the folders with the clips."),
        ):
            self.path = folder / "labels.json"
            with self.subTest(reason=reason), patch.object(benchmark, "CHECKOUT", checkout):
                text = self.run_main("--prepare")
                self.assertTrue(text.startswith("No score. "))
                self.assertIn(reason, text)
                self.assertNotIn(str(folder), text)
                self.assertFalse(self.path.exists())

    def test_unfilled_labels_are_counted_before_the_scan(self):
        advice = "Fill in exact and picture for each clip, or remove the clip."
        self.path.unlink()
        trial.measure(self.root, self.path, create=True)
        fresh = self.path.read_text()
        first, second = json.loads(fresh)["clips"]
        filled = group("copy", "same")
        for labels, count in (
            ({}, "4 unfilled labels"),
            ({first: filled}, "2 unfilled labels"),
            ({first: filled, second: {**filled, "picture": ""}}, "1 unfilled label"),
            ({first: filled, second: {**filled, "exact": None}}, "1 unfilled label"),
        ):
            doc = json.loads(fresh)
            for name, values in labels.items():
                doc["clips"][name].update(values)
            self.path.write_text(json.dumps(doc))
            with (
                self.subTest(count=count, labels=labels),
                patch.object(trial, "roster", side_effect=AssertionError("listed")),
                patch.object(trial, "invoke", side_effect=AssertionError("scanned")),
            ):
                # The whole message is compared, so it cannot contain a name, path or label.
                self.assertEqual(self.run_main(), f"No score. The worksheet has {count}. {advice}")

    def test_filled_worksheet_with_unknown_flags_is_accepted(self):
        for clip in self.sheet["clips"].values():
            clip["flags"] = dict.fromkeys(trial.SIGNALS)
        self.path.write_text(json.dumps(self.sheet))
        # Reaching the first stage after the inventory means that every label was accepted.
        stage = self.stop_after_scout(trial.Interrupted("labels accepted"))
        with patch.object(trial, "invoke", side_effect=stage):
            self.assertEqual(self.run_main(), "No score. labels accepted")

    def test_other_worksheet_faults_keep_the_general_message(self):
        clip = self.sheet["clips"][self.source.name]
        for change in (
            {"exact": " "},
            {"picture": "x" * 81},
            {"exact": 0},
            {"picture": "contradiction"},
            {"flags": {"possible shake": 0}},
            {"version": "older"},
            {"note": None},
        ):
            with self.subTest(change=change), patch.dict(clip, change):
                self.path.write_text(json.dumps(self.sheet))
                self.assertEqual(
                    self.run_main(),
                    "No score. Check the worksheet, input versions, budgets and decoder "
                    "support privately. ValueError",
                )

    def test_worksheet_needs_two_to_64_clips(self):
        version = {"version": "v", "bytes": 1}
        clips = {str(i): {**version, **group(str(i), "same")} for i in range(65)}
        inventory = dict.fromkeys(clips, version)
        for count, accepted in ((1, False), (2, True), (64, True), (65, False)):
            some = dict(list(clips.items())[:count])
            with self.subTest(count=count):
                if accepted:
                    self.assertEqual(trial.read_labels(some, inventory), some)
                else:
                    self.assertRaises(ValueError, trial.read_labels, some, inventory)

    def test_incomplete_stage_never_scores_or_leaks(self):
        with (
            patch.object(
                trial, "run", return_value={"complete": False, "errors": [{"path": "secret"}]}
            ),
            patch("sys.argv", ["accuracy", str(self.root), str(self.path)]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            trial.main()
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.assertIn("scan stopped", str(stop.exception))
        self.assertNotIn("secret", str(stop.exception))
        self.assertNotIn(str(self.base), str(stop.exception))

    def test_time_budget_and_private_stage_diagnostic(self):
        data = {
            "complete": False,
            "errors": [{"path": "sensitive"}],
            "metrics": {"elapsed_seconds": 2.14},
        }
        with (
            patch.object(trial, "run", return_value=data) as call,
            self.assertRaisesRegex(
                trial.Interrupted, "visual stopped after 2.14 s.*Time limit reached"
            ),
        ):
            trial.invoke(self.base, "duplicates", "--similar", seconds=2)
        self.assertEqual(call.call_args.args[0].max_seconds, 2)
        for invalid in (0, True, 601):
            with self.assertRaises(ValueError):
                trial.measure(self.root, self.path, seconds=invalid)

    def assert_late_change_rejected(self, path):
        real = trial.invoke

        def stage(home, *args, **kwargs):
            if args[0] == "scan":
                return real(home, *args, **kwargs)
            if args[0] == "quality":
                path.write_bytes(b"changed during scoring")
            return {
                "mode": "auto",
                "aligned": False,
                "sources": {},
                "fallbacks": {},
                "comparisons": 0,
                "metrics": {},
                "cache_bytes": 0,
            }

        with (
            patch.object(trial, "invoke", side_effect=stage),
            patch.object(trial, "score", return_value={}) as score,
            patch("pyvidsort.media.tool", return_value="version fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []}),
            patch("sys.argv", ["accuracy", str(self.root), str(self.path)]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            trial.main()
        score.assert_called_once()
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.assertIn("No score", str(stop.exception))
        self.assertNotIn(path.name, str(stop.exception))
        self.assertNotIn(str(self.root), str(stop.exception))

    def test_late_preview_replacement_discards_the_result(self):
        self.assert_late_change_rejected(self.proxy)

    def test_late_sidecar_edit_discards_the_result(self):
        self.assert_late_change_rejected(self.sidecar)

    def test_new_unrelated_file_discards_the_result(self):
        self.assert_late_change_rejected(self.root / "private-notes.txt")

    def test_compare_sources_and_report_option_conflicts(self):
        cases = (
            ["--compare-sources", "--prepare"],
            ["--compare-sources", "--originals"],
            ["--prepare", "--report", str(self.base / "result.json")],
            ["--prepare", "--sample-memory"],
        )
        for flags in cases:
            with (
                self.subTest(flags=flags),
                patch("sys.argv", ["accuracy", str(self.root), str(self.path), *flags]),
                contextlib.redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as stop,
            ):
                trial.main()
            self.assertEqual(stop.exception.code, 2)
            self.assertRegex(err.getvalue(), r"cannot be used|not allowed with")

    def test_missing_sampler_is_reported_before_reading_media(self):
        with (
            patch.dict("sys.modules", {"psutil": None}),
            patch.object(trial, "roster", side_effect=AssertionError("read media")),
        ):
            self.assertIn("--sample-memory requires psutil", self.run_main("--sample-memory"))

    def test_false_exact_causes_nonzero_exit_after_aggregate_report(self):
        r = {"exact": {"false_positives": 1, "misses": 0}}
        with (
            patch.object(trial, "measure", return_value=r),
            patch("sys.argv", ["accuracy", "input", "labels"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as stop,
        ):
            trial.main()
        self.assertEqual(stop.exception.code, 1)
        self.assertEqual(json.loads(out.getvalue()), r)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_live_subset_and_lrf_with_private_names(self):
        from pyvidsort.media import tool
        from tools.fixtures import generate_pairs

        if "fd" not in tool("ffprobe", "-protocols") or "fd" not in tool("ffmpeg", "-protocols"):
            self.skipTest("FFmpeg fd protocol required")
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("Quality extra required")
        root = self.base / "cameras"
        generate_pairs(root)
        shutil.copyfile(root / "main.mp4", root / "copy.mp4")
        shutil.copyfile(root / "small.mp4", root / "main.LRF")
        (root / "private[0]?.mp4").write_bytes(b"broken")
        (root / "private[0]?.xmp").write_bytes(b"private sidecar")
        (root / "notes.txt").write_bytes(b"private notes")
        before = {p.name: p.read_bytes() for p in root.iterdir()}
        path = self.base / "labels.json"
        trial.measure(root, path, create=True)
        doc = json.loads(path.read_text())
        keep = {"main.mp4", "copy.mp4", "small.mp4", "alternate.mp4", "dark.mp4"}
        doc["clips"] = {p: c for p, c in doc["clips"].items() if p in keep}
        for p, c in doc["clips"].items():
            dark = p == "dark.mp4"
            c.update(
                group(
                    "main.mp4" if p == "copy.mp4" else p,
                    "black" if dark else "private-label",
                    underexposure=dark,
                )
            )
        path.write_text(json.dumps(doc))
        for original, aligned in ((False, False), (True, False), (False, True)):
            with self.subTest(original=original, aligned=aligned):
                report = trial.measure(root, path, originals=original, aligned=aligned)
                self.assertEqual(report["source_stat_changes"], 0)
                self.assertEqual(report["aligned"], aligned)
                self.assertTrue(report["exact_agreement"])
                self.assertEqual(report["exact"]["hits"], 1)
                self.assertEqual(report["visual"]["positives"], 5)
                self.assertEqual(report["visual"]["hits"], 5)
                self.assertEqual(report["signals"]["underexposure"]["hits"], 1)
                self.assertEqual(report["sources"]["visual"].get("lrf", 0), int(not original))
                for private in (str(self.base), "private-label", ".mp4", "private[0]"):
                    self.assertNotIn(private, json.dumps(report))
        report_path = self.base / "comparison.json"
        with (
            patch(
                "sys.argv",
                [
                    "accuracy",
                    str(root),
                    str(path),
                    "--compare-sources",
                    "--report",
                    str(report_path),
                ],
            ),
            patch.object(trial, "invoke", wraps=trial.invoke) as stages,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            trial.main()
        payload = out.getvalue()
        paired = json.loads(payload)
        self.assertEqual(json.loads(report_path.read_text()), paired)
        self.assertEqual(report_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(sum("--exact" in call.args for call in stages.call_args_list), 1)
        visual_homes = {call.args[0] for call in stages.call_args_list if "--similar" in call.args}
        self.assertEqual(len(visual_homes), 2)
        self.assertEqual(paired["source_stat_changes"], 0)
        self.assertEqual(paired["exact"]["hits"], 1)
        for method, lrfs in (("automatic", 1), ("originals", 0)):
            with self.subTest(method=method):
                self.assertEqual(paired[method]["sources"]["visual"].get("lrf", 0), lrfs)
                self.assertEqual(paired[method]["visual"]["hits"], 5)
                self.assertEqual(
                    paired[method]["visual_misses"],
                    {"weak_only": 0, "insufficient": 0, "unreported": 0},
                )
                self.assertEqual(paired[method]["visual_with_weak"]["hits"], 5)
                self.assertEqual(paired[method]["visual_with_weak"]["recall"], 1.0)
                self.assertEqual(paired[method]["signals"]["underexposure"]["hits"], 1)
        self.assertIn("comparison", paired)
        for private in (str(self.base), "private-label", ".mp4", "private[0]"):
            self.assertNotIn(private, payload)
        self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})
