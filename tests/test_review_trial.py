"""Counterbalanced export scoring without access to media or a persistent library."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort.cli import main as cli_main
from pyvidsort.cli import parser, run
from pyvidsort.exchange import load
from tools import evaluate_review as trial


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.truth = {"schema": 1, "goal_bytes": 150}
        self.notes = {"schema": 1, "first": "assisted"}
        for volume, seconds in (("manual", 22), ("assisted", 16)):
            self.truth[volume] = {
                "volume": volume,
                "clips": {
                    "a": {"path": "original.mp4", "protected": True},
                    "b": {"path": "copy.mp4", "protected": False},
                    "c": {"path": "moment.mp4", "protected": False, "good_seconds": [[1, 3]]},
                },
                "expected_exact": [{"members": ["a", "b"], "preferred": "a", "bytes": 200}],
                "target": ["c", 0],
            }
            self.notes[volume] = {
                "elapsed_seconds": seconds,
                "rescued": [],
                "suggestions": 0 if volume == "manual" else 3,
                "wrong": 0 if volume == "manual" else 1,
                "lookup": {
                    "selected": "c",
                    "replayed_at": 1,
                    "helped": ["keyword"],
                    "offline_seconds": 6,
                },
            }
        self.notes["assisted"]["rescued"] = ["c"]
        self.manual = self.rows("manual", 1)
        self.assisted = self.rows("assisted", 4)

    def rows(self, mode, start):
        return [
            {
                "volume": mode,
                "id": str(index) * 32,
                "path": name + ".mp4",
                "choice": choice,
                "evidence": [[0, 3]] if name == "moment" else [],
            }
            for index, (name, choice) in enumerate(
                [("original", "keep"), ("copy", "reject"), ("moment", "protected")], start
            )
        ]

    def result(self):
        return trial.score(self.truth, self.notes, self.manual, self.assisted)

    def test_counts_and_exclusive_lookup_boundary(self):
        self.notes["manual"]["lookup"]["replayed_at"] = 3
        result = self.result()
        self.assertEqual(result["seconds_saved"], 6)
        self.assertEqual(result["assisted"]["wrong_suggestions"], 1)
        self.assertEqual(result["assisted"]["rescued"], 1)
        self.assertEqual(result["manual"]["moments_without_full_mark"], 0)
        self.assertTrue(result["assisted"]["retrieval"]["replayed_in_range"])
        self.assertFalse(result["manual"]["retrieval"]["replayed_in_range"])
        self.assertNotIn(".mp4", json.dumps(result))

    def test_all_credited_rejections_have_zero_reason_counts(self):
        result = self.result()
        for mode in ("manual", "assisted"):
            arm = result[mode]
            self.assertEqual(arm["uncredited_rejections"], 0)
            self.assertEqual(
                arm.get("uncredited_reasons"),
                {"protected": 0, "outside_exact_group": 0, "keeper_not_retained": 0},
            )

    def test_uncredited_reasons_partition_rejected_clips(self):
        labels = self.truth["manual"]
        labels["clips"]["a"]["good_seconds"] = [[1, 3], [4, 6]]
        labels["clips"].update(
            {
                "extra": {"path": "extra.mp4", "protected": False},
                "keeper": {"path": "keeper.mp4", "protected": False},
                "duplicate": {"path": "duplicate.mp4", "protected": False},
            }
        )
        labels["expected_exact"].append(
            {"members": ["keeper", "duplicate"], "preferred": "keeper", "bytes": 250}
        )
        for row in self.manual:
            row.update(choice="reject", evidence=[])
        self.manual.extend(
            {
                "volume": "manual",
                "id": str(index) * 32,
                "path": labels["clips"][uid]["path"],
                "choice": choice,
                "evidence": [],
            }
            for index, (uid, choice) in enumerate(
                [("extra", "reject"), ("keeper", "keep"), ("duplicate", "reject")], 7
            )
        )

        arm = trial.evaluate(labels, self.notes["manual"], self.manual, 150, None)
        self.assertEqual(arm["reviewed_logical_bytes"], 250)
        self.assertEqual(arm["uncredited_rejections"], 4)
        self.assertEqual(arm["protected_rejections"], 2)
        self.assertEqual(
            arm.get("uncredited_reasons"),
            {"protected": 2, "outside_exact_group": 1, "keeper_not_retained": 1},
        )

    def test_comparison_requires_matching_labeled_moment_counts(self):
        self.truth["manual"]["clips"]["c"]["good_seconds"].append([7, 8])
        result = self.result()
        self.assertEqual(result["mismatches"], ["labeled_moments", "labeled_unique_moments"])
        self.assertIsNone(result["seconds_saved"])
        self.assertEqual(result["manual"]["moments_without_full_mark"], 1)
        self.assertEqual(result["manual"]["unique_moments_without_full_mark"], 1)

    def test_moment_coverage_counts_saved_marks_per_clip(self):
        for mode in ("manual", "assisted"):
            clips = self.truth[mode]["clips"]
            clips["a"]["good_seconds"] = [[1, 3]]
            clips["c"]["good_seconds"] = [[14, 16], [1, 3], [11, 12], [7, 9], [4, 6], [17, 18]]
            del self.notes[mode]["lookup"]
        self.manual[2]["evidence"] = [
            [12, 13],
            [2, 3],
            [1, 2],
            [5, 6],
            [4, 5.5],
            [7, 8],
            [8.000001, 9],
            [10, 11],
            [14, 16],
            [14.5, 15],
            [17.5, 18],
        ]
        result = self.result()
        self.assertEqual(
            result["manual"].get("moment_coverage"),
            {"single_mark": 1, "combined_marks": 2, "partial": 2, "no_overlap": 2},
        )
        self.assertEqual(
            result["manual"]["unique_moment_coverage"],
            {"single_mark": 1, "combined_marks": 2, "partial": 2, "no_overlap": 1},
        )
        self.assertEqual(
            result["assisted"]["moment_coverage"],
            {"single_mark": 1, "combined_marks": 0, "partial": 0, "no_overlap": 6},
        )
        self.assertEqual(result["manual"]["moments_without_full_mark"], 6)
        self.assertEqual(result["manual"]["unique_moments_without_full_mark"], 5)
        self.assertEqual(result["manual"]["reviewed_logical_bytes"], 200)
        self.assertEqual(result["manual"]["review_seconds"], 22)
        self.assertEqual(result["manual"]["seconds_to_goal"], 22)
        self.assertEqual(result["seconds_saved"], 6)
        serialized = json.dumps(result)
        self.assertNotIn(".mp4", serialized)
        for row in self.manual + self.assisted:
            self.assertNotIn(row["id"], serialized)

    def test_moment_coverage_is_null_without_labeled_intervals(self):
        for mode in ("manual", "assisted"):
            del self.truth[mode]["clips"]["c"]["good_seconds"]
            del self.notes[mode]["lookup"]
        result = self.result()
        for mode in ("manual", "assisted"):
            self.assertIn("moment_coverage", result[mode])
            self.assertIsNone(result[mode]["moment_coverage"])
            self.assertIsNone(result[mode]["unique_moment_coverage"])
            self.assertEqual(result[mode]["moments_without_full_mark"], 0)
            self.assertIsNone(result[mode].get("moments_in_rescued_clips", "missing"))
            self.assertIsNone(result[mode].get("unique_moments_in_rescued_clips", "missing"))
            self.assertIsNone(result[mode].get("rescued_moment_coverage", "missing"))
            self.assertIsNone(result[mode].get("rescued_unique_moment_coverage", "missing"))

    def test_rescued_moment_coverage_is_scoped_to_rescued_clips(self):
        for mode in ("manual", "assisted"):
            clips = self.truth[mode]["clips"]
            clips["a"]["good_seconds"] = [[1, 3], [4, 6]]
            clips["b"]["good_seconds"] = [[1, 3]]
            clips["c"]["good_seconds"] += [[4, 6], [7, 9]]
            clips["d"] = {"path": "extra.mp4", "protected": False}
            self.truth[mode]["expected_exact"][0]["members"].append("d")
        for rows, suffix in ((self.manual, "a"), (self.assisted, "b")):
            rows.append({**rows[1], "id": suffix * 32, "path": "extra.mp4"})
        self.notes["assisted"]["rescued"].append("a")
        self.assisted[0]["evidence"] = [[1, 3]]
        self.assisted[2]["evidence"] = [[1, 2], [2, 3], [4, 5]]
        result = self.result()
        assisted = result["assisted"]
        self.assertEqual(assisted["rescued"], 2)
        self.assertEqual(assisted["moments_in_rejected_clips"], 1)
        self.assertEqual(assisted.get("moments_in_rescued_clips"), 5)
        self.assertEqual(assisted["unique_moments_in_rescued_clips"], 3)
        self.assertEqual(
            assisted["rescued_moment_coverage"],
            {"single_mark": 1, "combined_marks": 1, "partial": 1, "no_overlap": 2},
        )
        self.assertEqual(
            assisted["rescued_unique_moment_coverage"],
            {"single_mark": 0, "combined_marks": 1, "partial": 1, "no_overlap": 1},
        )
        manual = result["manual"]
        self.assertEqual(manual["moments_in_rescued_clips"], 0)
        self.assertEqual(manual["unique_moments_in_rescued_clips"], 0)
        empty = {"single_mark": 0, "combined_marks": 0, "partial": 0, "no_overlap": 0}
        self.assertEqual(manual["rescued_moment_coverage"], empty)
        self.assertEqual(manual["rescued_unique_moment_coverage"], empty)

    def test_equal_total_can_hide_unmatched_unique_moment_workloads(self):
        clips = self.truth["assisted"]["clips"]
        clips["a"]["good_seconds"] = clips["c"].pop("good_seconds")
        del self.notes["assisted"]["lookup"]
        self.assisted[0]["evidence"] = [[0, 3]]
        self.assisted[2]["evidence"] = []
        result = self.result()
        self.assertEqual(result["mismatches"], ["labeled_unique_moments"])
        self.assertIsNone(result["seconds_saved"])
        self.assertEqual(result["manual"]["labeled_unique_moments"], 1)
        self.assertEqual(result["manual"]["unique_moments_without_full_mark"], 0)
        self.assertEqual(result["manual"]["unique_moments_in_rejected_clips"], 0)
        self.assertEqual(result["assisted"]["labeled_unique_moments"], 0)
        self.assertIsNone(result["assisted"]["unique_moments_without_full_mark"])
        self.assertIsNone(result["assisted"]["unique_moments_in_rejected_clips"])
        self.assertIn("unique_moment_coverage", result["assisted"])
        self.assertIsNone(result["assisted"]["unique_moment_coverage"])
        self.assertEqual(result["assisted"].get("moments_in_rescued_clips"), 0)
        self.assertIsNone(result["assisted"]["unique_moments_in_rescued_clips"])
        self.assertIsNone(result["assisted"]["rescued_unique_moment_coverage"])

    def test_incomplete_arm_never_claims_goal_even_with_enough_credited_bytes(self):
        for mode in ("manual", "assisted"):
            self.notes[mode]["resources"] = {
                "cpu_seconds": 1,
                "catalog_bytes": 256,
                "usb_read_bytes": None,
            }
        for end in ("stopped", "timeout"):
            with self.subTest(end=end):
                self.notes["assisted"]["end"] = end
                result = self.result()
                self.assertEqual(result["assisted"]["end"], end)
                self.assertEqual(result["assisted"]["review_seconds"], 16)
                self.assertEqual(result["assisted"]["shortfall_bytes"], 0)
                self.assertIsNone(result["assisted"]["seconds_to_goal"])
                self.assertIsNone(result["seconds_saved"])
                self.assertIsNone(result["resource_change"])
        self.notes["assisted"]["end"] = "claimed"
        self.assertEqual(self.result()["seconds_saved"], 6)

    def test_invalid_end_is_rejected(self):
        for end in ("private.mp4", None, True, []):
            with self.subTest(end=end), self.assertRaises(ValueError):
                self.notes["assisted"]["end"] = end
                self.result()

    def test_review_costs_separate_observations_from_credited_bytes(self):
        self.assertNotIn("resources", self.result()["manual"])
        self.notes["manual"]["resources"] = {
            "cpu_seconds": 0.25,
            "catalog_bytes": 256,
            "usb_read_bytes": 600,
        }
        self.notes["assisted"]["resources"] = {
            "cpu_seconds": 0.125,
            "catalog_bytes": 512,
            "usb_read_bytes": 0,
        }
        result = self.result()
        self.assertEqual(result["manual"]["resources"]["usb_bytes_per_reviewed_byte"], 3)
        self.assertEqual(result["assisted"]["resources"]["usb_bytes_per_reviewed_byte"], 0)
        self.assertEqual(
            result["resource_change"],
            {
                "cpu_seconds": -0.125,
                "catalog_bytes": 256,
                "usb_read_bytes": -600,
            },
        )
        self.notes["manual"]["resources"]["usb_read_bytes"] = None
        self.assertIsNone(self.result()["resource_change"]["usb_read_bytes"])
        self.manual[0]["choice"] = "later"
        result = self.result()
        self.assertIsNone(result["resource_change"])
        self.assertIsNone(result["manual"]["resources"]["usb_bytes_per_reviewed_byte"])
        self.assertEqual(result["manual"]["resources"]["catalog_bytes"], 256)
        self.manual[0]["choice"] = "keep"
        self.truth["assisted"]["expected_exact"][0]["bytes"] = 250
        self.assertIsNone(self.result()["resource_change"])
        del self.notes["assisted"]["resources"]
        self.assertIsNone(self.result()["resource_change"])

    def test_invalid_or_identifying_resource_observations_are_rejected(self):
        values = {"cpu_seconds": 1, "catalog_bytes": 40, "usb_read_bytes": None}
        for change in (
            {"cpu_seconds": True},
            {"cpu_seconds": float("nan")},
            {"usb_read_bytes": -1},
            {"usb_read_bytes": 1.2},
            {"catalog_bytes": False},
            {"volume": "private"},
        ):
            self.notes["manual"]["resources"] = {**values, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.result()

    def test_cost_per_reviewed_gib_uses_credit_from_incomplete_review(self):
        self.truth["goal_bytes"] = 2**30
        for mode in ("manual", "assisted"):
            self.truth[mode]["expected_exact"][0]["bytes"] = 3 * 2**29
            self.notes[mode]["end"] = "stopped"
            self.notes[mode]["resources"] = {
                "cpu_seconds": 0.5 if mode == "manual" else 0,
                "catalog_bytes": 1024 if mode == "manual" else 0,
                "usb_read_bytes": None,
            }
        result = self.result()
        self.assertIsNone(result["manual"]["seconds_to_goal"])
        self.assertIsNone(result["resource_change"])
        self.assertEqual(result["manual"]["resources"]["cpu_seconds_per_reviewed_gib"], 0.333333)
        self.assertEqual(
            result["manual"]["resources"]["catalog_bytes_per_reviewed_gib"], 682.666667
        )
        self.assertEqual(result["assisted"]["resources"]["cpu_seconds_per_reviewed_gib"], 0)
        self.assertEqual(result["assisted"]["resources"]["catalog_bytes_per_reviewed_gib"], 0)

    def test_cost_per_reviewed_gib_is_null_without_credit(self):
        self.manual[0]["choice"] = "later"
        self.notes["manual"]["resources"] = {
            "cpu_seconds": 1,
            "catalog_bytes": 0,
            "usb_read_bytes": None,
        }
        result = self.result()["manual"]
        self.assertEqual(result["reviewed_logical_bytes"], 0)
        self.assertIsNone(result["resources"]["cpu_seconds_per_reviewed_gib"])
        self.assertIsNone(result["resources"]["catalog_bytes_per_reviewed_gib"])

    def test_cost_per_reviewed_gib_keeps_unrepresentable_rates_out_of_json(self):
        self.notes["manual"]["resources"] = {
            "cpu_seconds": 1e308,
            "catalog_bytes": 10**310,
            "usb_read_bytes": None,
        }
        result = json.loads(json.dumps(self.result(), allow_nan=False))["manual"]["resources"]
        self.assertEqual(result["cpu_seconds"], 1e308)
        self.assertEqual(result["catalog_bytes"], 10**310)
        self.assertIsNone(result["cpu_seconds_per_reviewed_gib"])
        self.assertIsNone(result["catalog_bytes_per_reviewed_gib"])

    def test_comparison_requires_matched_duplicate_opportunities(self):
        self.truth["assisted"]["expected_exact"][0]["bytes"] = 2_000_000_000
        result = self.result()
        self.assertEqual(result["assisted"]["seconds_to_goal"], 16)
        self.assertIsNone(result["seconds_saved"])
        self.assertEqual(result["mismatches"], ["eligible_logical_bytes"])
        self.truth["assisted"]["expected_exact"][0]["bytes"] = 205
        self.truth["max_byte_difference"] = 5
        self.assertEqual(self.result()["seconds_saved"], 6)
        self.truth["max_byte_difference"] = 4
        self.assertIsNone(self.result()["seconds_saved"])
        self.truth["max_byte_difference"] = True
        with self.assertRaises(ValueError):
            self.result()

    def test_same_total_but_more_copies_needed_to_reach_goal(self):
        for mode in ("manual", "assisted"):
            self.truth[mode]["clips"]["d"] = {"path": "second.mp4", "protected": False}
            self.truth[mode]["clips"]["e"] = {"path": "third.mp4", "protected": True}
            rows = getattr(self, mode)
            for n, path, choice in (("d", "second", "reject"), ("e", "third", "keep")):
                rows.append(
                    {
                        "id": (n + rows[0]["id"][0]) * 16,
                        "volume": mode,
                        "path": path + ".mp4",
                        "choice": choice,
                        "evidence": [],
                    }
                )
            groups = self.truth[mode]["expected_exact"]
            groups[0]["bytes"] = 150 if mode == "manual" else 100
            groups.append(
                {"members": ["d", "e"], "preferred": "e", "bytes": 200 - groups[0]["bytes"]}
            )
        result = self.result()
        self.assertEqual(result["manual"]["eligible_logical_bytes"], 200)
        self.assertEqual(result["assisted"]["eligible_logical_bytes"], 200)
        self.assertEqual(
            result["mismatches"],
            [
                "minimum_copies_to_goal",
                "minimum_keepers_to_goal",
                "copies_reaching_goal_alone",
                "groups_reaching_goal_alone",
            ],
        )
        self.assertIsNone(result["seconds_saved"])
        self.truth["assisted"]["expected_exact"] = [
            {"members": ["a", "b", "d"], "preferred": "a", "bytes": 100}
        ]
        self.assertIn("exact_groups", self.result()["mismatches"])

    def test_equal_totals_can_hide_different_copies_per_keeper(self):
        layouts = {"manual": [2, 4], "assisted": [3, 3]}
        for mode, layout in layouts.items():
            uids = [f"g{group}{n}" for group, size in enumerate(layout) for n in range(size)]
            side = self.truth[mode]
            side["clips"] = {"c": side["clips"]["c"]}
            side["clips"].update({uid: {"path": f"{uid}.mp4", "protected": False} for uid in uids})
            side["expected_exact"] = [
                {
                    "members": [uid for uid in uids if uid[1] == str(group)],
                    "preferred": f"g{group}0",
                    "bytes": 200,
                }
                for group in range(2)
            ]
            rows = getattr(self, mode)[2:]
            for n, uid in enumerate(uids, 10 if mode == "manual" else 20):
                choice = {"g00": "keep", "g01": "reject"}.get(uid, "later")
                row = {"volume": mode, "id": f"{n:032x}", "path": f"{uid}.mp4"}
                rows.append({**row, "choice": choice, "evidence": []})
            setattr(self, mode, rows)
            self.notes[mode]["resources"] = {
                "cpu_seconds": 1,
                "catalog_bytes": 256,
                "usb_read_bytes": None,
            }
        result = self.result()
        for key in ("exact_groups", "eligible_copies", "eligible_logical_bytes"):
            self.assertEqual(result["manual"][key], result["assisted"][key])
        self.assertEqual(result["mismatches"], ["eligible_copies_per_group"])
        self.assertEqual(result["manual"]["eligible_copies_per_group"], [3, 1])
        self.assertEqual(result["assisted"]["eligible_copies_per_group"], [2, 2])
        self.assertIsNone(result["seconds_saved"])
        self.assertIsNone(result["resource_change"])
        for mode, elapsed in (("manual", 22), ("assisted", 16)):
            self.assertEqual(result[mode]["seconds_to_goal"], elapsed)
            self.assertEqual(result[mode]["reviewed_logical_bytes"], 200)
            self.assertEqual(result[mode]["resources"]["cpu_seconds"], 1)

        # Holds decide what remains eligible. Group size and order do not.
        self.truth["manual"]["clips"]["g13"]["protected"] = True
        self.truth["assisted"]["clips"]["g02"]["protected"] = True
        self.truth["assisted"]["expected_exact"].reverse()
        result = self.result()
        self.assertEqual(result["manual"]["eligible_copies_per_group"], [2, 1])
        self.assertEqual(result["assisted"]["eligible_copies_per_group"], [2, 1])
        self.assertEqual(result["mismatches"], [])
        self.assertEqual(result["seconds_saved"], 6)
        self.truth["manual"]["clips"]["g01"]["protected"] = True
        result = self.result()
        self.assertEqual(result["manual"]["eligible_copies_per_group"], [2, 0])
        self.assertIn("eligible_copies_per_group", result["mismatches"])

    def test_shortfall_or_unsafe_decision_never_claims_a_speedup(self):
        self.manual[0]["choice"] = "later"
        result = self.result()
        self.assertEqual(result["manual"]["shortfall_bytes"], 150)
        self.assertIsNone(result["seconds_saved"])
        self.manual[0]["choice"] = "keep"
        self.manual[2].update(choice="reject", evidence=[])
        result = self.result()
        self.assertEqual(result["manual"]["protected_rejections"], 1)
        self.assertEqual(result["manual"]["moments_in_rejected_clips"], 1)
        self.assertEqual(result["manual"]["unique_moments_in_rejected_clips"], 1)
        self.assertEqual(
            result["manual"].get("moment_coverage"),
            {"single_mark": 0, "combined_marks": 0, "partial": 0, "no_overlap": 1},
        )
        self.assertIsNone(result["seconds_saved"])

    def test_malformed_or_overlapping_inputs(self):
        for setup in (
            lambda: self.assisted.clear(),
            lambda: self.assisted[0].update(id=self.manual[0]["id"]),
            lambda: self.assisted[0].update(volume="wrong"),
            lambda: self.notes["manual"].update(elapsed_seconds=float("nan")),
            lambda: self.notes["assisted"].update(wrong=4),
            lambda: self.notes["assisted"].update(rescued=["b"]),
            lambda: self.truth["manual"]["expected_exact"].append(
                self.truth["manual"]["expected_exact"][0]
            ),
            lambda: self.truth["manual"]["clips"]["b"].update(protected=True),
        ):
            self.setUp()
            setup()
            with self.assertRaises(ValueError):
                self.result()

    def test_exact_reports_must_match_the_worksheet_and_reviewed_versions(self):
        def exact(mode, rows):
            ids = {r["path"]: r["id"] for r in rows[:2]}
            return {
                "schema": 1,
                "command": "duplicates",
                "status": "ok",
                "complete": True,
                "errors": [],
                "volume": mode,
                "logical_potential_bytes": 200,
                "metrics": {"cpu_seconds": 0.01, "measured_read_bytes": 800},
                "groups": [
                    {
                        "keeper": "copy.mp4",
                        "copies": ["original.mp4"],
                        "member_ids": ids,
                        "verification": "full byte comparison",
                        "size": 200,
                        "logical_potential_bytes": 200,
                    }
                ],
            }

        m = exact("manual", self.manual)
        a = exact("assisted", self.assisted)

        def compare(report):
            return trial.score(
                self.truth, self.notes, self.manual, self.assisted, exact=[m, report]
            )

        self.assertEqual(compare(a)["seconds_saved"], 6)
        self.assertTrue(compare(a)["exact_reports_checked"])
        self.assertFalse(self.result()["exact_reports_checked"])
        preflight = trial.score(self.truth, exact=[m, a])
        self.assertNotIn("moment_coverage", preflight["manual"])
        self.assertNotIn("unique_moment_coverage", preflight["manual"])
        for edit in (
            {"schema": True},
            {"command": "analyze"},
            {"status": "partial"},
            {"complete": False},
            {"errors": ["private"]},
            {"volume": "wrong"},
            {"keeper_volumes": ["peer"]},
            {"logical_potential_bytes": 201},
            {"groups": []},
            {"groups": a["groups"] * 2},
            {"metrics": {**a["metrics"], "cpu_seconds": float("inf")}},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compare({**a, **edit})
        group = a["groups"][0]
        for edit in (
            {"verification": "fingerprint"},
            {"size": 201},
            {"logical_potential_bytes": 0},
            {"copies": ["moment.mp4"]},
            {"copies": ["copy.mp4"]},
            {"member_ids": {}},
            {"member_ids": {**group["member_ids"], "copy.mp4": "a" * 32}},
            {"member_ids": dict.fromkeys(group["member_ids"], "a" * 32)},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compare({**a, "groups": [{**group, **edit}]})
        self.truth["manual"]["expected_exact"][0]["bytes"] = 201
        with self.assertRaises(ValueError):
            trial.score(self.truth, exact=[m, a])

    def test_export_integration_and_sanitized_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args = ["evaluate_review", str(root / "truth.json"), str(root / "obs.json")]
            (root / "truth.json").write_text(json.dumps(self.truth))
            for i, mode in enumerate(("manual", "assisted")):
                self.notes[mode]["resources"] = {
                    "cpu_seconds": i + 10,
                    "catalog_bytes": 40000,
                    "usb_read_bytes": None,
                }
            (root / "obs.json").write_text(json.dumps(self.notes))
            exact = ["--exact"]
            for volume in ("manual", "assisted"):
                media = root / volume
                media.mkdir()
                for name, data in (("original", b"a"), ("copy", b"a"), ("moment", b"b")):
                    (media / (name + ".mp4")).write_bytes(data * 200)

                def invoke(*args, base=root / ("work-" + volume)):
                    return run(parser().parse_args([*map(str, args), "--work-dir", str(base)]))

                invoke("scan", media, "--volume", volume)
                command = [
                    "duplicates",
                    "--exact",
                    "--volume",
                    volume,
                    "--work-dir",
                    str(root / ("work-" + volume)),
                ]
                report = root / (volume + "-exact.json")
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(cli_main([*command, "--json"]), 0)
                    report.write_text(output.getvalue())
                exact.append(str(report))
                items = invoke("find")["items"]
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(cli_main([*command, "--redact"]), 0)
                    self.assertNotIn("member_ids", output.getvalue())
                    for item in items:
                        self.assertNotIn(item["id"], output.getvalue())
                for item in items:
                    invoke(
                        "decide", item["id"], "--reject" if item["path"] == "copy.mp4" else "--keep"
                    )
                export = root / (volume + ".json")
                invoke("decisions", "export", "--format", "json", "--output", export)
                self.assertEqual(len(load(export, "decisions", "json")), 3)
                args.append(str(export))
            with patch("sys.argv", [*args[:2], *exact]), redirect_stdout(io.StringIO()) as stdout:
                trial.main()
                data = json.loads(stdout.getvalue())
                self.assertNotIn("seconds_saved", data)
                self.assertEqual(data["mismatches"], [])
                self.assertEqual(data["manual"]["exact_check"]["measured_read_bytes"], 1000)
                self.assertNotIn(".mp4", stdout.getvalue())
            with patch("sys.argv", [*args, *exact]), redirect_stdout(io.StringIO()) as stdout:
                trial.main()
                scored = json.loads(stdout.getvalue())
                self.assertEqual(scored["seconds_saved"], 6)
                self.assertEqual(scored["resource_change"]["cpu_seconds"], 1)
                self.assertIsNone(scored["resource_change"]["usb_read_bytes"])
                self.assertNotIn(".mp4", stdout.getvalue())
                self.assertNotIn(items[0]["id"], stdout.getvalue())
                # A rescan of replacement files can preserve names and sizes.
                for name in ("original", "copy"):
                    path = media / (name + ".mp4")
                    replacement = media / "replacement.tmp"
                    replacement.write_bytes(b"x" * 200)
                    replacement.replace(path)
                command[-1] = str(root / "recheck")
                run(parser().parse_args(["scan", str(media), *command[2:]]))
                with redirect_stdout(io.StringIO()) as updated:
                    self.assertEqual(cli_main([*command, "--json"]), 0)
                    self.assertEqual(json.loads(updated.getvalue())["logical_potential_bytes"], 200)
                    report.write_text(updated.getvalue())
                with self.assertRaises(SystemExit) as raised:
                    trial.main()
                self.assertNotIn(str(root), str(raised.exception))
                self.assertNotIn(".mp4", str(raised.exception))
            with patch("sys.argv", args), redirect_stdout(io.StringIO()) as stdout:
                trial.main()
                self.assertEqual(json.loads(stdout.getvalue())["seconds_saved"], 6)
                self.assertNotIn(str(root), stdout.getvalue())
                Path(args[-1]).write_text('{"id":"private.mp4"}')
                with self.assertRaises(SystemExit) as raised:
                    trial.main()
                self.assertNotIn("private.mp4", str(raised.exception))
                self.assertNotIn(str(root), str(raised.exception))
