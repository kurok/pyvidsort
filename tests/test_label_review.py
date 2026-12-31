"""Organizer workflow checks without personal footage."""

import errno
import io
import json
import os
import stat
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import Mock, patch

from tools import benchmark_readonly, trial_report
from tools import label_review as organizer


def comparison(mode="manual", first_id=1):
    clips = {
        name: {"id": str(i) * 32, "duration": 4, "bytes": 10, "format": 1}
        for i, name in enumerate(("a.mp4", "b.mp4", "c.mp4"), first_id)
    }
    return {
        "clips": clips,
        "exact": {
            "schema": 1,
            "command": "duplicates",
            "volume": mode,
            "status": "ok",
            "complete": True,
            "errors": [],
            "groups": [
                {
                    "verification": "full byte comparison",
                    "keeper": "a.mp4",
                    "copies": ["b.mp4"],
                    "size": 10,
                    "logical_potential_bytes": 10,
                    "member_ids": {path: clips[path]["id"] for path in ("a.mp4", "b.mp4")},
                }
            ],
            "logical_potential_bytes": 10,
            "metrics": {"cpu_seconds": 0, "measured_read_bytes": 0},
        },
    }


def finished():
    return {
        "end": "claimed",
        "failed": False,
        "picks": [
            {"viewed": True, "choice": "later", "ranges": []},
            {"viewed": True, "choice": "keep", "ranges": []},
            {"viewed": True, "choice": "protected", "ranges": [[1, 3]]},
        ],
    }


class OrganizerTests(unittest.TestCase):
    def test_preflight_reports_only_aggregate_suitability_and_never_loads_browser(self):
        sets = {
            "schema": 1,
            "command": "review-sets",
            "shared_groups": 0,
            "manual": comparison(),
            "assisted": comparison("assisted", 4),
        }
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            roots = {mode: base / f"private-{mode}" for mode in organizer.MODES}
            for root in roots.values():
                root.mkdir()
            args = ["label_review", "--preflight", *map(str, roots.values()), "--goal-bytes", "10"]
            with (
                patch.dict("sys.modules", {"playwright.sync_api": None}),
                patch.object(organizer.observe_review, "scan_sets", return_value=sets) as scan,
                patch.object(organizer, "recheck") as recheck,
                patch("sys.argv", args),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                organizer.main()
                counts = {
                    "clips": 3,
                    "exact_groups": 1,
                    "exact_copies": 1,
                    "logical_potential_bytes": 10,
                }
                self.assertEqual(
                    json.loads(stdout.getvalue()),
                    {
                        "schema": 1,
                        "command": "label-review-preflight",
                        "suitable": True,
                        "mismatches": [],
                        "goal_bytes": 10,
                        "max_byte_difference": 0,
                        "max_duration_difference_ms": 0,
                        "shared_groups": 0,
                        "largest_duration_difference_ms": 0,
                        "manual": counts,
                        "assisted": counts,
                    },
                )
                home = scan.call_args.args[0]
                scan.assert_called_once_with(home, roots, organizer.MODES)
                recheck.assert_called_once_with(home, roots, sets)
                self.assertEqual(set(base.iterdir()), set(roots.values()))
                self.assertFalse(home.parent.exists())

                assisted, exact = sets["assisted"]["clips"], sets["assisted"]["exact"]
                assisted["a.mp4"]["bytes"] = assisted["b.mp4"]["bytes"] = 11
                assisted["c.mp4"]["duration"] = 4.25
                exact["logical_potential_bytes"] = 11
                exact["groups"][0].update(size=11, logical_potential_bytes=11)
                sets["shared_groups"] = 1
                stdout.seek(0)
                stdout.truncate()
                with self.assertRaises(SystemExit) as error:
                    organizer.main()
                self.assertEqual(error.exception.code, 1)
                report = json.loads(stdout.getvalue())
                self.assertFalse(report["suitable"])
                self.assertEqual(report["shared_groups"], 1)
                self.assertEqual(report["largest_duration_difference_ms"], 250)
                self.assertEqual(
                    set(report["mismatches"]),
                    {"shared_recordings", "duration", "max_byte_difference"},
                )

                sets["shared_groups"] = 0
                with (
                    patch(
                        "sys.argv",
                        [
                            *args,
                            "--max-byte-difference",
                            "1",
                            "--max-duration-difference-ms",
                            "250",
                        ],
                    ),
                    redirect_stdout(io.StringIO()) as tolerated,
                ):
                    organizer.main()
                self.assertTrue(json.loads(tolerated.getvalue())["suitable"])

    def test_preflight_withholds_report_after_failed_scan_or_changed_source(self):
        sets = {
            "schema": 1,
            "command": "review-sets",
            "shared_groups": 1,
            "manual": comparison(),
            "assisted": comparison("assisted", 4),
        }
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            roots = {mode: base / mode for mode in organizer.MODES}
            for root in roots.values():
                root.mkdir()
            args = ["label_review", "--preflight", *map(str, roots.values()), "--goal-bytes", "10"]
            with (
                patch.dict("sys.modules", {"playwright.sync_api": None}),
                patch.object(organizer.observe_review, "scan_sets", return_value=sets) as scan,
                patch.object(organizer, "recheck") as recheck,
                patch("sys.argv", args),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                scan.side_effect = ValueError("private-scan.mp4")
                with self.assertRaises(SystemExit) as error:
                    organizer.main()
                self.assertIn("No complete preflight report", str(error.exception))
                self.assertNotIn("private-scan.mp4", str(error.exception))
                self.assertEqual(stdout.getvalue(), "")
                recheck.assert_not_called()

                scan.side_effect = None
                recheck.side_effect = ValueError("private-catalog.mp4")
                with self.assertRaises(SystemExit) as error:
                    organizer.main()
                self.assertIn("No complete preflight report", str(error.exception))
                self.assertNotIn("private-catalog.mp4", str(error.exception))
                self.assertEqual(stdout.getvalue(), "")

                recheck.side_effect = lambda *args: (roots["manual"] / "changed").touch()
                with self.assertRaises(SystemExit) as error:
                    organizer.main()
                self.assertIn("No complete preflight report", str(error.exception))
                self.assertEqual(stdout.getvalue(), "")

    def test_preflight_reports_missing_capacity_and_incompatible_copy_workloads(self):
        sets = {
            "schema": 1,
            "command": "review-sets",
            "shared_groups": 0,
            "manual": comparison(),
            "assisted": comparison("assisted", 4),
        }
        for mode, size in zip(organizer.MODES, (10, 20)):
            clips, exact = sets[mode]["clips"], sets[mode]["exact"]
            group = exact["groups"][0]
            group["copies"].append("c.mp4")
            group["member_ids"]["c.mp4"] = clips["c.mp4"]["id"]
            group.update(size=size, logical_potential_bytes=2 * size)
            exact["logical_potential_bytes"] = 2 * size
            for clip in clips.values():
                clip["bytes"] = size

        snapshots = {mode: {} for mode in organizer.MODES}
        with (
            patch.object(organizer, "scan", return_value=(None, snapshots, sets)),
            patch.object(organizer, "recheck"),
            patch.object(organizer, "roster", return_value={}),
        ):
            roots = dict.fromkeys(organizer.MODES)
            report = organizer.preflight(None, roots, 20, 100, 0)
            self.assertEqual(report["mismatches"], ["copy_workload"])
            self.assertFalse(report["suitable"])
            report = organizer.preflight(None, roots, 21, 100, 0)
            self.assertEqual(report["mismatches"], ["goal_bytes"])
            self.assertFalse(report["suitable"])

            sets["assisted"]["exact"].update(groups=[], logical_potential_bytes=0)
            sets["assisted"]["clips"].pop("c.mp4")
            report = organizer.preflight(None, roots, 21, 100, 0)
            self.assertEqual(
                set(report["mismatches"]), {"clip_count", "exact_groups", "goal_bytes", "formats"}
            )
            self.assertIsNone(report["largest_duration_difference_ms"])

    def test_preflight_rejects_conflicting_or_invalid_arguments_without_echoing_them(self):
        args = ["label_review", "private-1", "private-2", "--goal-bytes", "10"]
        for options, diagnostic in (
            (["--preflight", "--check"], "Use --preflight without --check or --output."),
            (
                ["--preflight", "--output", "private-output"],
                "Use --preflight without --check or --output.",
            ),
            (["--preflight", "--private-flag"], "Check the required arguments and options."),
            (["--private-flag"], "Check the required arguments and options."),
            ([], "Choose two folders, the byte goal and a private output."),
        ):
            with (
                self.subTest(options=options),
                patch("sys.argv", [*args, *options]),
                patch.object(organizer.observe_review, "scan_sets") as scan,
                redirect_stdout(io.StringIO()) as stdout,
                redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit) as error,
            ):
                organizer.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn(diagnostic, stderr.getvalue())
            self.assertNotIn("private-", stderr.getvalue())
            self.assertEqual(stdout.getvalue(), "")
            scan.assert_not_called()

    def test_freeze_uses_human_preference_and_versions_for_all_paths(self):
        source = comparison()
        labels = organizer.freeze("manual", source, list(source["clips"]), finished())
        ids = {clip["path"]: uid for uid, clip in labels["clips"].items()}
        self.assertEqual(
            labels["expected_exact"],
            [{"members": [ids["a.mp4"], ids["b.mp4"]], "preferred": ids["b.mp4"], "bytes": 10}],
        )
        self.assertEqual(labels["clips"][ids["c.mp4"]]["version"], "3" * 32)
        self.assertEqual(labels["clips"][ids["c.mp4"]]["good_seconds"], [[1, 3]])
        self.assertTrue(labels["clips"][ids["b.mp4"]]["protected"])
        self.assertFalse(labels["clips"][ids["a.mp4"]]["protected"])

    def test_freeze_rejects_stops_incomplete_choices_and_ranges(self):
        source = comparison()
        for change in ({"end": "stopped"}, {"end": "timeout"}, {"failed": True}, {"picks": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                organizer.freeze("manual", source, list(source["clips"]), {**finished(), **change})
        for i, change in (
            (0, {"viewed": False}),
            (0, {"choice": "keep"}),
            (0, {"choice": "reject"}),
            (0, {"ranges": [[1, 3]]}),
            (1, {"choice": "protected"}),
            (2, {"choice": "keep"}),
            (2, {"ranges": []}),
            (2, {"ranges": [[1, 5]]}),
            (2, {"ranges": [[2, 2]]}),
            (2, {"ranges": [[1, float("nan")]]}),
        ):
            with self.subTest(index=i, change=change), self.assertRaises(ValueError):
                answer = finished()
                answer["picks"][i].update(change)
                organizer.freeze("manual", source, list(source["clips"]), answer)

    def test_collect_sends_no_preferred_identity_or_cues(self):
        source = comparison()
        items = [{"path": path, **clip} for path, clip in source["clips"].items()]
        clips = [
            {"name": path, "url": f"/media/{i}", "bytes": 10}
            for i, path in enumerate(source["clips"])
        ]
        page = Mock()
        page.evaluate.side_effect = [None, None, finished()]
        with patch.object(
            organizer.observe_review, "player", return_value=nullcontext((page, items, clips))
        ):
            organizer.collect(None, None, "manual", 1, source, 10)
        intro, playlist, answer = page.evaluate.call_args_list
        self.assertEqual(
            intro.args[1],
            {
                "mode": "reference",
                "set": 1,
                "limit": 1800,
                "count": 3,
                "goal": 10,
                "note": None,
            },
        )
        self.assertEqual(
            playlist.args[1],
            {
                "clips": [{**clip, "group": group} for clip, group in zip(clips, (1, 1, None))],
                "cues": [],
                "elapsed": 0,
            },
        )
        self.assertEqual(answer.args, ("() => window.answer",))

    def play(self, page, **kwargs):
        source = comparison("assisted", 4)
        items = [{"path": path, **clip} for path, clip in source["clips"].items()]
        clips = [{"name": path, "url": "/media", "bytes": 10} for path in source["clips"]]
        with patch.object(
            organizer.observe_review, "player", return_value=nullcontext((page, items, clips))
        ):
            return organizer.collect(None, None, "assisted", 2, source, 10, **kwargs)

    def test_different_marks_keep_the_page_open_for_a_correction(self):
        first = organizer.freeze("manual", comparison(), list(comparison()["clips"]), finished())
        sets = {
            "schema": 1,
            "command": "review-sets",
            "shared_groups": 0,
            "manual": comparison(),
            "assisted": comparison("assisted", 4),
        }
        labels = {"schema": 2, "goal_bytes": 10, "manual": first}

        def check(second):
            return organizer.correction(organizer.score({**labels, "assisted": second}, sets=sets))

        extra = finished()
        extra["picks"][2]["ranges"] = [[0, 1], [1, 3]]
        page = Mock()
        page.evaluate.side_effect = [None, None, extra, None, finished()]
        saved = self.play(page, note="Set 1: marked moments 1.", check=check)
        self.assertEqual(sum(len(c["good_seconds"]) for c in saved["clips"].values()), 1)
        self.assertEqual(page.evaluate.call_args_list[0].args[1]["note"][:6], "Set 1:")
        revise = page.evaluate.call_args_list[3].args
        self.assertIn("revise", revise[0])
        self.assertIn("Marked moments: set 1 has 1, this set had 2.", revise[1])
        self.assertIn("outside the numbered groups: set 1 has 1, this set had 2.", revise[1])
        self.assertNotIn("Copies", revise[1])
        self.assertNotIn("Bytes", revise[1])
        self.assertNotIn(".mp4", revise[1])

        # A generated check has nobody to correct it.
        page.evaluate.side_effect = [None, None, extra]
        with patch.object(organizer, "exercise"), self.assertRaises(ValueError):
            self.play(page, check=check, scripted=True)

    def test_media_differences_cannot_be_corrected_with_labels(self):
        self.assertIsNone(organizer.correction({"mismatches": []}))
        for name in ("formats", "duration", "shared_recordings"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                organizer.correction({"mismatches": ["labeled_moments", name]})

    def test_correction_names_every_count_that_differs(self):
        same = dict.fromkeys(organizer.COUNTS, 2)
        for key, name in organizer.COUNTS.items():
            first, second = ([1, 1], [2, 0]) if key.endswith("per_group") else (2000, 3000)
            text = organizer.correction(
                {
                    "mismatches": [key],
                    "max_byte_difference": 500,
                    "manual": {**same, key: first},
                    "assisted": {**same, key: second},
                }
            )
            shown = [organizer.listed(value) for value in (first, second)]
            with self.subTest(key=key):
                self.assertNotEqual(*shown)
                self.assertIn(f"{name}: set 1 has {shown[0]}, this set had {shown[1]}.", text)
                self.assertEqual(text.count("set 1 has"), 1)
                self.assertEqual("Hold copies in other groups" in text, key in organizer.SIZES)
                self.assertEqual("difference is 500 bytes" in text, key.endswith("_bytes"))
        self.assertEqual(organizer.listed([1, 1]), "1 and 1")

    def test_sets_that_no_label_can_match_are_refused_before_labeling(self):
        def sets(*shapes):
            return {
                mode: {"exact": {"groups": [{"copies": [0] * n, "size": b} for n, b in shape]}}
                for mode, shape in zip(organizer.MODES, shapes)
            }

        for left, right, goal, gap, advice in (
            ([(1, 100)], [(1, 101)], 50, 0, "larger --max-byte-difference"),
            ([(1, 100)], [(1, 101)], 50, 1, None),
            ([(1, 101)], [(1, 100)], 50, 1, None),
            ([(1, 100)], [(1, 100)], 101, 0, "smaller --goal-bytes"),
            # A hold can make groups of different sizes match.
            ([(3, 10), (1, 10)], [(2, 10), (2, 10)], 30, 0, None),
            ([(3, 10), (1, 10)], [(2, 10), (2, 10)], 40, 99, "smaller --goal-bytes"),
            # Equal copies, but one set needs more of them to reach the goal.
            ([(2, 1000), (2, 1000)], [(2, 990), (2, 990)], 3000, 100, "smaller --goal-bytes"),
            (
                [(1, 180), (1, 60), (1, 60)],
                [(1, 110), (1, 100), (1, 90)],
                100,
                0,
                "larger --max-byte-difference",
            ),
            # With room to vary byte totals, holds can equalize the single-copy wins.
            ([(1, 180), (1, 60), (1, 60)], [(1, 110), (1, 100), (1, 90)], 100, 40, None),
            ([(1, 10), (1, 90)], [(1, 90), (1, 10)], 100, 0, None),
            # The order of the groups does not matter.
            ([(2, 10), (1, 10)], [(1, 10), (2, 10)], 30, 0, None),
        ):
            with self.subTest(left=left, right=right, goal=goal, gap=gap):
                if advice is None:
                    organizer.check_holds(sets(left, right), goal, gap)
                    continue
                with self.assertRaises(organizer.Unfinished) as error:
                    organizer.check_holds(sets(left, right), goal, gap)
                self.assertIn(advice, str(error.exception))
                self.assertIn("Nothing was saved", str(error.exception))

    def test_first_set_is_corrected_while_its_page_is_open(self):
        shapes = ([(3, 10), (1, 10)], [(2, 10), (2, 10)])
        sets = {
            mode: {"exact": {"groups": [{"copies": [0] * n, "size": b} for n, b in shape]}}
            for mode, shape in zip(organizer.MODES, shapes)
        }

        def labels(*removable):
            clips, groups = {}, []
            for group, n in enumerate(removable):
                members = [f"{group}-{i}" for i in range(4)]
                clips.update({uid: {"protected": i >= n} for i, uid in enumerate(members)})
                groups.append({"members": members})
            return {"clips": clips, "expected_exact": groups}

        text = organizer.check_first(labels(3, 1), sets, 20, 0)
        self.assertIn("Copies that could go then: group 1: 3, group 2: 1.", text)
        self.assertIn("Set 2 can match, for example: group 1: 2, group 2: 1.", text)
        self.assertIsNone(organizer.check_first(labels(2, 1), sets, 20, 0))

    def test_every_early_end_gives_its_reason(self):
        for change, reason in (
            ({"end": "stopped"}, "canceled"),
            ({"end": "stopped", "failed": True}, "could not be played"),
        ):
            page = Mock()
            page.evaluate.side_effect = [None, None, {**finished(), **change}]
            with self.subTest(reason=reason), self.assertRaises(organizer.Unfinished) as error:
                self.play(page)
            self.assertIn(reason, str(error.exception))
            self.assertIn("Nothing was saved", str(error.exception))

        class TimeoutError(Exception):
            pass

        for closed, failure, calls, reason in (
            (False, TimeoutError(), 1, "did not start within 10 minutes"),
            (False, TimeoutError(), 2, "30 minutes for set 2 ended"),
            (True, RuntimeError("private.mp4"), 2, "window was closed"),
        ):
            page = Mock()
            page.is_closed.return_value = closed
            page.wait_for_function.side_effect = [None] * (calls - 1) + [failure]
            with self.subTest(reason=reason), self.assertRaises(organizer.Unfinished) as error:
                self.play(page)
            self.assertIn(reason, str(error.exception))
            self.assertNotIn("private", str(error.exception))

        page = Mock()
        page.is_closed.return_value = False
        page.wait_for_function.side_effect = RuntimeError("unexpected")
        with self.assertRaises(RuntimeError):
            self.play(page)

    def test_trial_validates_goal_formats_and_final_rosters(self):
        sets = {
            "schema": 1,
            "command": "review-sets",
            "shared_groups": 0,
            "manual": comparison(),
            "assisted": comparison("assisted", 4),
        }

        def collect(browser, home, mode, number, source, goal, scripted, note, check):
            answer = finished()
            answer["picks"][1]["ranges"] = [[1, 2]]
            return organizer.freeze(mode, source, list(source["clips"]), answer)

        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            roots = {mode: base / mode for mode in organizer.MODES}
            for root in roots.values():
                root.mkdir()
            with (
                patch.object(organizer.observe_review, "scan_sets", return_value=sets),
                patch.object(organizer, "collect", side_effect=collect) as played,
                patch.object(organizer, "recheck") as recheck,
            ):
                labels = organizer.trial(base, None, roots, 10, 0, 0)
                self.assertEqual(labels["schema"], 2)
                self.assertEqual([call.args[3] for call in played.call_args_list], [1, 2])
                one, two = (call.kwargs for call in played.call_args_list)
                self.assertIsNone(one["note"])
                self.assertIsNone(one["check"](labels["manual"]))
                self.assertIn("marked moments 2, outside the numbered groups 1,", two["note"])
                self.assertIn("in each group, highest first, 1.", two["note"])
                self.assertIsNone(two["check"](labels["assisted"]))
                recheck.assert_called_once_with(base / "preflight", roots, sets)
                played.reset_mock()
                with self.assertRaises(ValueError):
                    organizer.trial(base, None, roots, 11, 0, 0)
                with (
                    patch.dict(sets["assisted"]["clips"]["c.mp4"], {"format": 2}),
                    self.assertRaises(ValueError),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                with (
                    patch.dict(sets["assisted"]["clips"]["c.mp4"], {"duration": 5}),
                    self.assertRaises(ValueError),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                with (
                    patch.dict(sets["assisted"]["exact"], {"groups": []}),
                    self.assertRaises(ValueError),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                larger = deepcopy(sets["assisted"])
                larger["clips"]["a.mp4"]["bytes"] = larger["clips"]["b.mp4"]["bytes"] = 11
                larger["exact"]["logical_potential_bytes"] = 11
                larger["exact"]["groups"][0].update(size=11, logical_potential_bytes=11)
                with (
                    patch.dict(sets, {"assisted": larger}),
                    self.assertRaises(organizer.Unfinished),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                played.assert_not_called()
                recheck.side_effect = lambda *args: (roots["manual"] / "changed").touch()
                with self.assertRaises(ValueError):
                    organizer.trial(base, None, roots, 10, 0, 0)

    def test_output_is_private_and_exclusive(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            root = base / "source"
            root.mkdir()
            roots = {"manual": root}
            alias = base / "alias"
            alias.symlink_to(root, target_is_directory=True)
            repo = Path(organizer.__file__).resolve().parents[1]
            for output in (alias / "labels.json", repo / "labels.json"):
                with self.assertRaises(ValueError):
                    trial_report.output_path(output, roots)
            target = trial_report.output_path(base / "labels.json", roots)
            with trial_report.destination(target, roots) as publish:
                publish({"schema": 2})
            self.assertEqual(set(base.iterdir()), {root, alias, target})
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(json.loads(target.read_text()), {"schema": 2})
            with (
                self.assertRaises(FileExistsError),
                trial_report.destination(target, roots) as publish,
            ):
                publish({"schema": 1})
            self.assertEqual(json.loads(target.read_text()), {"schema": 2})
            dangling = base / "dangling"
            dangling.symlink_to(root / "outside")
            with self.assertRaises(FileExistsError):
                trial_report.output_path(dangling, roots)
            self.assertFalse((root / "outside").exists())

    def test_destination_refuses_redirected_or_replaced_ancestor(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            roots = {"manual": base / "source"}
            roots["manual"].mkdir()
            (roots["manual"] / "private").mkdir()
            ancestor = base / "reports"
            parent = ancestor / "private"
            parent.mkdir(parents=True)
            target = parent / "labels.json"
            for redirect in (True, False):
                with (
                    self.subTest(redirect=redirect),
                    trial_report.destination(target, roots) as publish,
                ):
                    moved = base / "moved"
                    ancestor.rename(moved)
                    if redirect:
                        ancestor.symlink_to(roots["manual"], target_is_directory=True)
                    else:
                        parent.mkdir(parents=True)
                    with self.assertRaises((OSError, ValueError)):
                        publish({"schema": 2})
                    self.assertFalse(target.exists())
                    self.assertFalse((moved / "private" / "labels.json").exists())
                    if redirect:
                        ancestor.unlink()
                    else:
                        parent.rmdir()
                        ancestor.rmdir()
                    moved.rename(ancestor)

    def test_failed_partial_write_leaves_no_worksheet_or_staging_file(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            target = base / "labels.json"

            def partial_write(data):
                fd = staged.call_args.args[0]
                trial_report.os.write(fd, data[:5])
                raise OSError(errno.ENOSPC, "disk is full")

            with (
                trial_report.destination(target, {}) as publish,
                patch.object(trial_report.os, "fdopen") as staged,
                self.assertRaises(OSError) as error,
            ):
                staged.return_value.__enter__.return_value.write.side_effect = partial_write
                publish({"schema": 2})
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            self.assertEqual(list(base.iterdir()), [])

    def test_fsync_failure_leaves_no_worksheet_or_staging_file(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            with (
                trial_report.destination(base / "labels.json", {}) as publish,
                patch.object(
                    trial_report.os, "fsync", side_effect=OSError(errno.EIO, "sync failed")
                ),
                self.assertRaises(OSError),
            ):
                publish({"schema": 2})
            self.assertEqual(list(base.iterdir()), [])

    def test_parent_change_after_write_prevents_publication(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            parent = base / "reports"
            parent.mkdir()
            target = parent / "labels.json"
            moved = base / "moved"

            def replace_parent(fd):
                parent.rename(moved)
                parent.mkdir()

            with (
                trial_report.destination(target, {}) as publish,
                patch.object(trial_report.os, "fsync", side_effect=replace_parent),
                self.assertRaises(ValueError),
            ):
                publish({"schema": 2})
            self.assertEqual(list(parent.iterdir()), [])
            self.assertEqual(list(moved.iterdir()), [])

    def test_worksheet_created_during_publication_is_preserved(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            target = base / "labels.json"
            link = os.link

            def install_competing_file(src, dst, **kwargs):
                target.write_bytes(b"another worksheet")
                link(src, dst, **kwargs)

            with (
                trial_report.destination(target, {}) as publish,
                patch.object(trial_report.os, "link", side_effect=install_competing_file),
                self.assertRaises(FileExistsError),
            ):
                publish({"schema": 2})
            self.assertEqual(target.read_bytes(), b"another worksheet")
            self.assertEqual(list(base.iterdir()), [target])

    def test_replacement_staging_file_is_neither_published_nor_removed(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            target = base / "labels.json"
            staged = base / ".worksheet-test.tmp"

            def replace_staged(fd):
                staged.unlink()
                staged.write_bytes(b"unrelated file")

            with (
                trial_report.destination(target, {}) as publish,
                patch.object(trial_report.secrets, "token_hex", return_value="test"),
                patch.object(trial_report.os, "fsync", side_effect=replace_staged),
                self.assertRaises(ValueError),
            ):
                publish({"schema": 2})
            self.assertEqual(staged.read_bytes(), b"unrelated file")
            self.assertEqual(list(base.iterdir()), [staged])

    def test_cli_defaults_and_generated_check_publishes_nothing(self):
        # Playwright raises errors with these class names.
        class Error(Exception):
            pass

        class TargetClosedError(Error):
            pass

        playwright = ModuleType("playwright")
        sync_api = ModuleType("playwright.sync_api")
        pw = Mock()
        sync_api.sync_playwright = lambda: nullcontext(pw)
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            roots = {mode: base / mode for mode in organizer.MODES}
            for root in roots.values():
                root.mkdir()
            target = base / "labels.json"
            args = ["label_review", str(roots["manual"]), str(roots["assisted"])]
            args.extend(["--goal-bytes", "10", "--output", str(target)])
            modules = {"playwright": playwright, "playwright.sync_api": sync_api}
            with (
                patch.dict("sys.modules", modules),
                patch.object(organizer, "trial_directory", return_value=nullcontext(base)),
                patch.object(organizer, "trial", return_value={"schema": 2}) as trial,
                patch("sys.argv", args),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                organizer.main()
                self.assertEqual(trial.call_args.args[-3:], (10, 0, 0))
                self.assertEqual(stdout.getvalue(), "Private worksheet saved.\n")
                self.assertEqual(json.loads(target.read_text()), {"schema": 2})
                target.unlink()
                trial.reset_mock()
                checkout = base / "checkout"
                for folder in (checkout / "tools", roots["assisted"] / "notes"):
                    folder.mkdir(parents=True)
                for folder, place, advice in (
                    (
                        checkout / "tools",
                        "inside the source checkout",
                        "Choose a folder outside the checkout.",
                    ),
                    (
                        roots["assisted"] / "notes",
                        "inside a folder with the clips",
                        "Choose a folder outside the folders with the clips.",
                    ),
                ):
                    wrong = folder / "labels.json"
                    with (
                        self.subTest(place=place),
                        patch.object(benchmark_readonly, "CHECKOUT", checkout),
                        patch("sys.argv", [*args[:-1], str(wrong)]),
                        self.assertRaises(SystemExit) as error,
                    ):
                        organizer.main()
                    self.assertIn(place, str(error.exception))
                    self.assertIn(advice, str(error.exception))
                    self.assertNotIn(str(folder), str(error.exception))
                    trial.assert_not_called()
                    self.assertFalse(wrong.exists())
                for failure, shown in (
                    (organizer.Unfinished("Labeling was canceled."), "Labeling was canceled."),
                    (
                        Error("Page.wait_for_function: Target crashed private.mp4"),
                        "The labeling page stopped unexpectedly. Nothing was saved.",
                    ),
                    (
                        Error("Page crashed private.mp4"),
                        "The labeling page stopped unexpectedly. Nothing was saved.",
                    ),
                    (
                        TargetClosedError("Browser.new_page: private.mp4"),
                        "The labeling window was closed or the browser stopped. Nothing was saved.",
                    ),
                    # Anything else can have left a file, so the text asks to check the folder.
                    (ValueError("private.mp4"), "did not finish cleanly"),
                    (Error("Page.evaluate: private.mp4"), "did not finish cleanly"),
                    (OSError("Target crashed/private.mp4"), "did not finish cleanly"),
                ):
                    trial.side_effect = failure
                    with self.subTest(shown=shown), self.assertRaises(SystemExit) as error:
                        organizer.main()
                    self.assertIn(shown, str(error.exception))
                    self.assertNotIn("private.mp4", str(error.exception))
                    self.assertFalse(target.exists())
                trial.side_effect = None
                with (
                    patch("sys.argv", ["label_review", "--check"]),
                    patch.object(
                        organizer.observe_review,
                        "example",
                        return_value=({"goal_bytes": 10, "max_byte_difference": 0}, roots),
                    ),
                    patch.object(trial_report, "save") as save,
                ):
                    organizer.main()
                    self.assertTrue(trial.call_args.kwargs["scripted"])
                    save.assert_not_called()
                with (
                    patch("sys.argv", ["label_review", "--check", "--max-byte-difference", "0"]),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    organizer.main()
