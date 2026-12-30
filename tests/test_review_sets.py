"""Checks on generated private sets and the existing review trial scorer."""

import io
import json
import shutil
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from pyvidsort import catalog, duplicates, exchange
from pyvidsort.cli import parser, run
from pyvidsort.resources import BudgetReached
from tests.test_batch import spelled
from tools import benchmark_readonly, evaluate_review, observe_review, prepare_review


class ReviewSetsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "work"
        self.path = self.base / "sets.json"
        self.labels = {"schema": 1, "goal_bytes": 150}
        self.log = {"schema": 1, "first": "assisted"}
        self.rows = []
        self.names = ("manual", "assisted")
        for i, mode in enumerate(self.names):
            folder = self.base / mode
            folder.mkdir()
            for path in ("original", "copy", "moment"):
                length = 201 if path == "moment" else 200
                (folder / (path + ".mp4")).write_bytes(bytes([i + length]) * length)
            self.labels[mode] = {
                "volume": mode,
                "clips": {
                    "a": {"path": "original.mp4", "protected": True},
                    "b": {"path": "copy.mp4", "protected": False},
                    "c": {"path": "moment.mp4", "protected": True, "good_seconds": [[1, 3]]},
                },
                "expected_exact": [{"members": ["a", "b"], "preferred": "a", "bytes": 200}],
            }
            self.log[mode] = {
                "elapsed_seconds": [22, 16][i],
                "rescued": [],
                "suggestions": i,
                "wrong": 0,
                "resources": {"cpu_seconds": 1, "catalog_bytes": 100, "usb_read_bytes": None},
            }
        self.scan()

    def scan(self):
        self.rows = []
        for mode in self.names:

            def call(*args, mode=mode):
                return run(
                    parser().parse_args([*args, "--volume", mode, "--work-dir", str(self.home)])
                )

            call("scan", str(self.base / mode))
            items = call("find")["items"]
            self.rows.append(
                [
                    {
                        "volume": mode,
                        "id": c["id"],
                        "path": c["path"],
                        "choice": "reject" if c["path"] == "copy.mp4" else "keep",
                        "evidence": [],
                    }
                    for c in items
                ]
            )
        # Stub only ffprobe metadata. Comparison, paths and IDs use real files.
        self.metadata = {
            "container": "mp4",
            "duration": "4.0",
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 320,
                    "height": 180,
                    "avg_frame_rate": "30/1",
                }
            ],
        }
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE clips SET metadata=?", (json.dumps(self.metadata),))

    def prepare(self, **kwargs):
        return prepare_review.prepare(self.home, self.names, self.path, **kwargs)

    def report(self):
        return json.loads(self.path.read_text())

    def score(self, data=None):
        return evaluate_review.score(
            self.labels, self.log, *self.rows, sets=self.report() if data is None else data
        )

    def bind_labels(self):
        sets = self.report()
        self.labels["schema"] = 2
        for mode in self.names:
            for clip in self.labels[mode]["clips"].values():
                clip["version"] = sets[mode]["clips"][clip["path"]]["id"]
        return sets

    def test_versioned_worksheet_requires_a_verified_comparison(self):
        self.prepare()
        sets = self.bind_labels()
        for result in (evaluate_review.score(self.labels, sets=sets), self.score(sets)):
            self.assertIs(result["labels_version_checked"], True)
            self.assertNotIn(".mp4", json.dumps(result))
            for mode in self.names:
                for clip in self.labels[mode]["clips"].values():
                    self.assertNotIn(clip["version"], json.dumps(result))
        exact = [sets[mode]["exact"] for mode in self.names]
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, exact=exact)
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, self.log, *self.rows)
        thin = self.report()
        del thin["manual"]["clips"]
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, sets=thin)
        sets["manual"]["exact"]["groups"][0]["verification"] = "fingerprint"
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, sets=sets)

    def test_versioned_worksheet_requires_every_label_version(self):
        self.prepare()
        sets = self.bind_labels()
        clip = self.labels["assisted"]["clips"]["c"]
        del clip["version"]
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, sets=sets)
        for version in (None, 42, "x" * 32, "f" * 32):
            clip["version"] = version
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.score(sets)
        self.bind_labels()
        self.labels["schema"] = 1
        for reports in ({"sets": sets}, {"exact": [sets[mode]["exact"] for mode in self.names]}):
            with self.assertRaises(ValueError):
                evaluate_review.score(self.labels, **reports)
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, self.log, *self.rows)

    def test_legacy_version_field_is_rejected_and_version_clip_key_is_allowed(self):
        self.prepare()
        manual = self.labels["manual"]
        manual["clips"]["version"] = manual["clips"].pop("c")
        self.assertIs(self.score()["labels_version_checked"], False)
        manual["expected_exact"][0]["version"] = None
        with self.assertRaises(ValueError):
            self.score()

    def test_cli_sanitizes_malformed_versioned_entries(self):
        self.prepare()
        self.bind_labels()
        sheet = self.base / "worksheet.json"
        argv = ["evaluate_review", str(sheet), "--sets", str(self.path)]
        original_sets = self.path.read_text()
        original_labels = json.dumps(self.labels)
        for document, keys in (
            ("sets", ("manual", "exact", "groups", 0)),
            ("sets", ("manual", "clips", "copy.mp4")),
            ("sets", ("manual", "clips", "moment.mp4")),
            ("sets", ("manual", "exact")),
            ("labels", ("manual", "clips", "c")),
            ("labels", ("manual", "expected_exact", 0)),
        ):
            sets = json.loads(original_sets)
            labels = json.loads(original_labels)
            entry = sets if document == "sets" else labels
            for key in keys[:-1]:
                entry = entry[key]
            entry[keys[-1]] = None
            self.path.write_text(json.dumps(sets))
            sheet.write_text(json.dumps(labels))
            with (
                self.subTest(document=document, keys=keys),
                patch("sys.argv", argv),
                redirect_stdout(io.StringIO()) as out,
            ):
                with self.assertRaises(SystemExit) as caught:
                    evaluate_review.main()
                self.assertEqual(
                    str(caught.exception),
                    "Trial incomplete or inputs inconsistent. Check local reports privately.",
                )
                self.assertEqual(out.getvalue(), "")

    def test_same_size_replacement_outside_exact_groups_invalidates_labels(self):
        self.prepare()
        original = self.bind_labels()
        path = self.base / "manual" / "moment.mp4"
        replacement = path.with_suffix(".tmp")
        replacement.write_bytes(b"x" * path.stat().st_size)
        replacement.replace(path)
        self.scan()
        self.path = self.base / "rescanned.json"
        self.prepare()
        current = self.report()
        before = original["manual"]["clips"][path.name]
        after = current["manual"]["clips"][path.name]
        self.assertEqual(before["bytes"], after["bytes"])
        self.assertNotEqual(before["id"], after["id"])
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, sets=current)
        with self.assertRaises(ValueError):
            self.score(current)
        with self.assertRaises(ValueError):
            self.score(original)

    def test_trial_withholds_comparison_on_stops_timeouts_and_missing_keeper(self):
        self.prepare()
        sets = self.report()
        runs = {
            m: (rows, self.log[m], {"end": "claimed"}) for m, rows in zip(self.names, self.rows)
        }

        def finish(scripted=False):
            return observe_review.summarize(self.labels, sets, runs, "manual", scripted)

        complete = finish()
        self.assertEqual(complete["seconds_saved"], 6)
        self.assertEqual(complete["manual"]["seconds_to_goal"], 22)
        self.assertNotIn(".mp4", json.dumps(complete))
        for end in ("stopped", "timeout"):
            runs["manual"][2]["end"] = end
            out = finish()
            self.assertIsNone(out["manual"]["seconds_to_goal"])
            self.assertIsNone(out["seconds_saved"])
            self.assertIsNone(out["resource_change"])
        runs["manual"][2]["end"] = "claimed"
        out = finish(True)
        self.assertIsNone(out["seconds_saved"])
        self.assertIsNone(out["resource_change"])
        self.assertNotIn("review_seconds", out["manual"])
        self.assertEqual(out["manual"]["scripted_seconds"], 22)
        keeper = next(r for r in runs["manual"][0] if r["path"] == "original.mp4")
        keeper["choice"] = "undecided"
        self.assertEqual(finish()["manual"]["reviewed_logical_bytes"], 0)
        self.assertIsNone(finish()["seconds_saved"])

    def test_trial_rechecks_first_set_after_second_review(self):
        self.prepare()
        roots = {m: self.base / m for m in self.names}
        scratch = self.base / "study"
        shutil.copytree(self.home, scratch / "preflight")

        def change(*args):
            if args[3] == "assisted":
                (roots["manual"] / "copy.mp4").write_bytes(b"replaced")

        with (
            patch.object(observe_review, "preflight", return_value=self.report()),
            patch.object(observe_review, "observe", side_effect=change) as observed,
            patch.object(observe_review, "summarize") as final,
            self.assertRaises(ValueError),
        ):
            observe_review.trial(scratch, None, self.labels, roots, "manual", 20)
        self.assertEqual(observed.call_count, 2)
        final.assert_not_called()

    def test_complete_rosters_bound_to_all_ids_including_unique_clips(self):
        self.prepare()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.score()["seconds_saved"], 6)
        self.assertTrue(self.score()["media_checked"])
        self.assertTrue(self.score()["exact_reports_checked"])
        self.assertIs(self.score()["labels_version_checked"], False)
        self.assertFalse(self.score()["mismatches"])
        self.assertNotIn("mp4", json.dumps(self.score()))
        self.assertNotIn(self.rows[0][0]["id"], json.dumps(self.score()))
        preflight = evaluate_review.score(self.labels, sets=self.report())
        self.assertNotIn("seconds_saved", preflight)
        self.assertEqual(preflight["manual"]["playback_seconds"], 12)
        for transform in (
            lambda d: d["manual"]["clips"].pop("moment.mp4"),
            lambda d: d["manual"]["clips"]["moment.mp4"].update(id="f" * 32),
            lambda d: d["manual"]["clips"]["copy.mp4"].update(id="f" * 32),
            lambda d: d["manual"]["clips"]["copy.mp4"].update(bytes=201),
            lambda d: d["manual"]["clips"]["moment.mp4"].update(duration=2),
            lambda d: d.update(shared_groups=False),
        ):
            d = self.report()
            transform(d)
            with self.subTest(transform=transform), self.assertRaises(ValueError):
                self.score(d)
        next(r for r in self.rows[0] if r["path"] == "moment.mp4")["id"] = "f" * 32
        with self.assertRaises(ValueError):
            self.score()

    def test_equal_copy_workloads_can_require_different_numbers_of_keepers(self):
        self.labels["goal_bytes"] = 700
        self.labels["max_byte_difference"] = 100
        for mode, size_a, size_d in (("manual", 300, 400), ("assisted", 400, 200)):
            labels = self.labels[mode]
            labels["expected_exact"] = [
                {"members": ["d", "e"], "preferred": "d", "bytes": size_d},
                {"members": ["a", "b", "f", "g"], "preferred": "a", "bytes": size_a},
            ]
            for group, members, size in (("a", "abfg", size_a), ("d", "de", size_d)):
                for uid in members:
                    path = {"a": "original.mp4", "b": "copy.mp4"}.get(uid, f"{uid}.mp4")
                    labels["clips"][uid] = {"path": path, "protected": uid == "g"}
                    (self.base / mode / path).write_bytes((mode + group).encode().ljust(size, b"0"))
        self.scan()
        self.prepare()
        for mode, rows in zip(self.names, self.rows):
            second_rejection = "e.mp4" if mode == "manual" else "f.mp4"
            next(row for row in rows if row["path"] == second_rejection)["choice"] = "reject"

        sets = self.bind_labels()
        preflight = evaluate_review.score(self.labels, sets=sets)
        scored = self.score(sets)
        for result in (preflight, scored):
            with self.subTest(scored="seconds_saved" in result):
                self.assertEqual(
                    result["mismatches"], ["minimum_keepers_to_goal", "groups_reaching_goal_alone"]
                )
                for mode, minimum in (("manual", 2), ("assisted", 1)):
                    self.assertEqual(result[mode]["eligible_copies"], 3)
                    self.assertEqual(result[mode]["eligible_logical_bytes"], 1000)
                    self.assertEqual(result[mode]["minimum_copies_to_goal"], 2)
                    self.assertEqual(result[mode]["minimum_keepers_to_goal"], minimum)
        self.assertNotIn("seconds_saved", preflight)
        self.assertNotIn("resource_change", preflight)
        self.assertEqual(scored["manual"]["seconds_to_goal"], 22)
        self.assertEqual(scored["assisted"]["seconds_to_goal"], 16)
        self.assertEqual(scored["manual"]["reviewed_logical_bytes"], 700)
        self.assertEqual(scored["assisted"]["reviewed_logical_bytes"], 800)
        self.assertIsNone(scored["seconds_saved"])
        self.assertIsNone(scored["resource_change"])

        self.labels["goal_bytes"] = 600
        self.assertEqual(evaluate_review.score(self.labels, sets=sets)["mismatches"], [])
        matched = self.score(sets)
        self.assertEqual(matched["manual"]["minimum_keepers_to_goal"], 1)
        self.assertEqual(matched["assisted"]["minimum_keepers_to_goal"], 1)
        self.assertEqual(matched["seconds_saved"], 6)
        self.assertEqual(
            matched["resource_change"],
            {"cpu_seconds": 0, "catalog_bytes": 0, "usb_read_bytes": None},
        )

    def test_equal_minimums_can_hide_more_ways_to_reach_the_goal_alone(self):
        for mode, sizes in zip(self.names, ((180, 60, 60), (110, 100, 90))):
            labels = self.labels[mode]
            labels["expected_exact"] = []
            for index, size in enumerate(sizes):
                members = ["a", "b", "extra0"] if index == 0 else [f"{index}{n}" for n in range(3)]
                keeper = members[0]
                labels["expected_exact"].append(
                    {"members": members, "preferred": keeper, "bytes": size}
                )
                for uid in members:
                    path = {"a": "original.mp4", "b": "copy.mp4"}.get(uid, f"{uid}.mp4")
                    labels["clips"][uid] = {"path": path, "protected": False}
                    (self.base / mode / path).write_bytes(
                        (mode + keeper).encode().ljust(size, b"0")
                    )
        self.scan()
        self.prepare()
        sets = self.bind_labels()
        group_count = "groups_reaching_goal_alone"
        copy_count = "copies_reaching_goal_alone"
        for goal in (100, 200):
            with self.subTest(goal=goal):
                self.labels["goal_bytes"] = goal
                for mode, rows in zip(self.names, self.rows):
                    for group in self.labels[mode]["expected_exact"]:
                        copy, extra = group["members"][1:]
                        clips = self.labels[mode]["clips"]
                        clips[extra]["protected"] = goal == 100
                        paths = {
                            clips[uid]["path"]
                            for uid in (copy, extra)
                            if not clips[uid]["protected"]
                        }
                        for row in rows:
                            if row["path"] in paths:
                                row["choice"] = "reject"
                expected = [copy_count, group_count] if goal == 100 else [group_count]
                self.assertEqual(
                    evaluate_review.score(self.labels, sets=sets)["mismatches"], expected
                )
                result = self.score(sets)
                self.assertEqual(result["mismatches"], expected)
                self.assertIsNone(result["seconds_saved"])
                self.assertIsNone(result["resource_change"])
                for mode, number, elapsed in (("manual", 1, 22), ("assisted", 2, 16)):
                    arm = result[mode]
                    self.assertEqual(arm["eligible_logical_bytes"], 3 * goal)
                    self.assertEqual(arm["minimum_copies_to_goal"], goal // 100)
                    self.assertEqual(arm["minimum_keepers_to_goal"], 1)
                    self.assertEqual(arm[copy_count], number if goal == 100 else 0)
                    self.assertEqual(arm[group_count], number)
                    self.assertEqual(arm["seconds_to_goal"], elapsed)
                    self.assertEqual(arm["resources"]["cpu_seconds"], 1)

    def test_reuse_blocks_times_and_cost_even_across_names(self):
        p = self.base / "assisted" / "moment.mp4"
        p.write_bytes((self.base / "manual" / "moment.mp4").read_bytes())
        p.rename(p.with_name("different.mp4"))
        self.labels["assisted"]["clips"]["c"]["path"] = "different.mp4"
        self.scan()
        self.prepare()
        self.assertEqual(self.report()["shared_groups"], 1)
        scored = self.score()
        self.assertEqual(scored["mismatches"], ["shared_recordings"])
        self.assertIsNone(scored["seconds_saved"])
        self.assertIsNone(scored["resource_change"])
        self.assertEqual(scored["manual"]["seconds_to_goal"], 22)

    def test_duration_tolerance_and_sound_difference(self):
        self.prepare()
        data = self.report()
        data["manual"]["clips"]["moment.mp4"]["duration"] = 4.25
        self.assertEqual(self.score(data)["mismatches"], ["duration"])
        self.assertEqual(self.score(data)["largest_observed_difference_ms"], 250)
        self.labels["max_duration_difference_ms"] = 250
        self.assertEqual(self.score(data)["seconds_saved"], 6)
        with self.assertRaises(ValueError):
            evaluate_review.score(self.labels, self.log, *self.rows)
        self.labels["max_duration_difference_ms"] = 249
        self.assertIsNone(self.score(data)["seconds_saved"])
        self.metadata["streams"].append(
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}
        )
        with closing(catalog.connect(self.home)) as db, db:
            db.execute(
                "UPDATE clips SET metadata=? WHERE root='manual' AND path='moment.mp4'",
                (json.dumps(self.metadata),),
            )
        self.path = self.base / "other.json"
        self.prepare()
        self.assertEqual(self.score()["mismatches"], ["formats"])
        self.assertIsNone(self.score()["largest_observed_difference_ms"])

    def test_one_representative_per_group_and_no_reads_for_different_sizes(self):
        for p in (self.base / "assisted").iterdir():
            p.write_bytes((self.base / "manual" / p.name).read_bytes())
        self.scan()
        summary = self.prepare()
        self.assertEqual(summary["shared_groups"], 2)
        # Two fingerprints and two comparison reads for each of the two lengths.
        self.assertEqual(summary["cross_read_bytes"], 4 * (200 + 201))
        self.assertIsNone(self.score()["seconds_saved"])
        for p in (self.base / "assisted").iterdir():
            p.write_bytes(p.read_bytes() + b"other")
        self.scan()
        self.path = self.base / "new.json"
        summary = self.prepare()
        self.assertEqual(summary["cross_read_bytes"], 0)
        self.assertEqual(summary["shared_groups"], 0)

    def test_edge_collision_requires_full_comparison(self):
        for i, mode in enumerate(self.names):
            path = self.base / mode / "moment.mp4"
            path.write_bytes(b"a" * 40000 + bytes([i]) + b"z" * 40000)
        self.scan()
        read = duplicates.read

        def damaged(f, length, budget):
            if length > duplicates.EDGE:
                raise OSError("Input/output error")
            return read(f, length, budget)

        # An unread recording could be shared, so the sets are refused.
        with patch.object(duplicates, "read", damaged), self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.path.exists())
        summary = self.prepare()
        self.assertEqual(summary["shared_groups"], 0)
        self.assertGreater(summary["cross_read_bytes"], 160002)
        self.assertEqual(self.score()["mismatches"], [])

    def test_incomplete_overlapping_held_or_unprobed_sets_are_refused(self):
        with self.assertRaises(ValueError):
            prepare_review.prepare(self.home, ("manual", "manual"), self.path)
        with closing(catalog.connect(self.home)) as db:
            for change in (
                "UPDATE roots SET complete=0 WHERE name='manual'",
                "UPDATE clips SET metadata=NULL",
                """UPDATE clips SET protections='["hold"]' WHERE path='moment.mp4'""",
            ):
                with db:
                    db.execute(change)
                with self.subTest(change=change), self.assertRaises((TypeError, ValueError)):
                    self.prepare()
                self.assertFalse(self.path.exists())
                with db:
                    db.execute("UPDATE roots SET complete=1")
                    db.execute(
                        "UPDATE clips SET metadata=?, protections='[]'",
                        (json.dumps(self.metadata),),
                    )

    def test_comparison_stays_out_of_every_registered_folder(self):
        """The folder of a volume that is not in the trial has private clips too."""
        other = self.base / "other"
        (other / "notes").mkdir(parents=True)
        (other / "clip.mp4").write_bytes(b"clip")
        words = ("scan", str(other), "--volume", "other", "--work-dir", str(self.home))
        run(parser().parse_args(words))
        for folder in (other, other / "notes"):
            self.path = folder / "sets.json"
            with (
                self.subTest(folder.name),
                patch.object(prepare_review, "inspect", side_effect=AssertionError("compared")),
                self.assertRaises(ValueError),
            ):
                self.prepare()
            self.assertFalse(self.path.exists())
        self.path = self.base / "sets.json"
        self.prepare()
        self.assertTrue(self.path.exists())

    def test_comparison_is_written_to_the_folder_that_was_checked(self):
        """A link in the path of the output can lead to the clips when the comparison ends."""
        private, link = self.base / "private", self.base / "link"
        private.mkdir()
        link.symlink_to(private, target_is_directory=True)
        inspect = prepare_review.inspect

        def switched(*args):
            report = inspect(*args)
            link.unlink()
            link.symlink_to(self.base / "manual", target_is_directory=True)
            return report

        self.path = link / "sets.json"
        with patch.object(prepare_review, "inspect", switched):
            self.prepare()
        self.assertFalse((self.base / "manual" / "sets.json").exists())
        self.assertEqual([file.name for file in private.iterdir()], ["sets.json"])

    def test_cannot_overwrite_or_write_in_source_or_continue_after_change(self):
        self.path = self.base / "manual" / "output.json"
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.path.exists())
        self.path = self.base / "existing.json"
        self.path.write_text("preserve")
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(self.path.read_text(), "preserve")
        self.path = self.base / "other.json"
        with self.assertRaises((ValueError, BudgetReached)):
            self.prepare(max_bytes=1)
        self.assertFalse(self.path.exists())
        p = self.base / "manual" / "moment.mp4"
        p.write_bytes(b"changed")
        with self.assertRaises((ValueError, OSError)):
            self.prepare()
        self.assertFalse(self.path.exists())

    def test_cli_names_the_wrong_place_for_the_comparison(self):
        again = self.base / "again"
        again.symlink_to(self.base, target_is_directory=True)
        checkout = self.base / "checkout"
        for folder in (checkout / "tools", self.base / "assisted/notes"):
            folder.mkdir(parents=True)
        clips = "inside a folder with the clips"
        for folder, place in (
            (checkout / "tools", "inside the source checkout"),
            (self.base / "assisted/notes", clips),
            (again / "manual", clips),
        ):
            output = folder / "sets.json"
            argv = ["prepare_review", "--work-dir", str(self.home), "--output", str(output)]
            with (
                self.subTest(folder=folder.name),
                spelled(again),
                patch.object(benchmark_readonly, "CHECKOUT", checkout),
                patch("sys.argv", [*argv, *self.names]),
                redirect_stdout(io.StringIO()) as out,
                self.assertRaises(SystemExit) as caught,
            ):
                prepare_review.main()
            self.assertEqual(out.getvalue(), "")
            self.assertIn(place, str(caught.exception))
            self.assertNotIn(str(self.base), str(caught.exception))
            self.assertFalse(output.exists())

    def test_scorer_rejects_duplicate_object_keys_in_every_json_input(self):
        self.prepare()
        sets = self.report()
        sheet = self.base / "worksheet.json"
        observations = self.base / "observations.json"
        documents = {
            sheet: (json.dumps(self.labels), '"goal_bytes": 150', '"goal_bytes": 1'),
            observations: (
                json.dumps(self.log),
                '"elapsed_seconds": 22',
                '"elapsed_seconds": 1',
            ),
            self.path: (self.path.read_text(), '"shared_groups": 0', '"shared_groups": 1'),
        }
        args = ["evaluate_review", str(sheet), str(observations)]
        exact = ["--exact"]
        for mode, rows in zip(self.names, self.rows):
            decisions = self.base / f"{mode}-decisions.json"
            export = exchange.dump(
                "decisions",
                [dict(row, revision=0, reason="", notes="", remind="") for row in rows],
                "json",
            )
            documents[decisions] = (export, '"choice": "reject"', '"choice": "keep"')
            args.append(str(decisions))
            report = self.base / f"{mode}-exact.json"
            documents[report] = (
                json.dumps(sets[mode]["exact"]),
                '"size": 200',
                '"size": 1',
            )
            exact.append(str(report))

        for path, (original, _, _) in documents.items():
            path.write_text(original)
        for evidence in (["--sets", str(self.path)], exact):
            with patch("sys.argv", [*args, *evidence]), redirect_stdout(io.StringIO()) as out:
                evaluate_review.main()
                self.assertEqual(json.loads(out.getvalue())["seconds_saved"], 6)

        for path, (original, field, duplicate) in documents.items():
            evidence = exact if str(path) in exact else ["--sets", str(self.path)]
            path.write_text(original.replace(field, f"{duplicate}, {field}", 1))
            try:
                with (
                    self.subTest(path=path.name),
                    patch("sys.argv", [*args, *evidence]),
                    redirect_stdout(io.StringIO()) as out,
                ):
                    with self.assertRaises(SystemExit) as caught:
                        evaluate_review.main()
                    self.assertEqual(out.getvalue(), "")
                    self.assertNotIn(str(self.base), str(caught.exception))
            finally:
                path.write_text(original)

    def test_timed_review_rejects_duplicate_worksheet_keys_before_launch(self):
        sheet = self.base / "worksheet.json"
        original = json.dumps(self.labels)
        sheet.write_text(
            original.replace('"protected": false', r'"prote\u0063ted": true, "protected": false', 1)
        )
        argv = ["observe_review", str(sheet), *(str(self.base / mode) for mode in self.names)]
        playwright = ModuleType("playwright.sync_api")
        with (
            patch.object(playwright, "sync_playwright", create=True) as start,
            patch.dict("sys.modules", {"playwright.sync_api": playwright}),
            patch("sys.argv", argv),
            patch.object(observe_review, "trial", return_value={}),
            redirect_stdout(io.StringIO()) as out,
        ):
            with self.assertRaises(SystemExit) as caught:
                observe_review.main()
            start.assert_not_called()
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn(str(self.base), str(caught.exception))

    def test_cli_preflight_is_aggregate_and_refuses_invalid_sets(self):
        argv = [
            "prepare_review",
            "--work-dir",
            str(self.home),
            "--output",
            str(self.path),
            *self.names,
        ]
        with patch("sys.argv", argv), redirect_stdout(io.StringIO()) as out:
            prepare_review.main()
            self.assertEqual(json.loads(out.getvalue())["shared_groups"], 0)
            self.assertNotIn("mp4", out.getvalue())
        sheet = self.base / "worksheet.json"
        sheet.write_text(json.dumps(self.labels))
        argv = ["evaluate_review", str(sheet), "--sets", str(self.path)]
        with patch("sys.argv", argv), redirect_stdout(io.StringIO()) as out:
            evaluate_review.main()
            self.assertEqual(json.loads(out.getvalue())["mismatches"], [])
            self.assertNotIn("mp4", out.getvalue())
        self.bind_labels()
        sheet.write_text(json.dumps(self.labels))
        with patch("sys.argv", argv), redirect_stdout(io.StringIO()) as out:
            evaluate_review.main()
            self.assertIs(json.loads(out.getvalue())["labels_version_checked"], True)
            self.assertNotIn("mp4", out.getvalue())
        with patch("sys.argv", argv), redirect_stdout(io.StringIO()) as out:
            self.path.write_text('{"private.mp4": 0}')
            with self.assertRaises(SystemExit) as caught:
                evaluate_review.main()
            self.assertNotIn("private.mp4", str(caught.exception))
            self.assertEqual(out.getvalue(), "")
