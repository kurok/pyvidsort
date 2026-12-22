"""Check private trial accounting against offline searches. Responses are scripted."""

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import local_model
from pyvidsort.cli import main
from test_suggestions import DETAILS, NAME
from tools.evaluate_tags import main as evaluate
from tools.evaluate_tags import manual_baseline, score
from tools.fixtures import generate


class TagTrialTests(unittest.TestCase):
    def setUp(self):
        self.truth = {"clips": {"a": {"path": "a.mp4", "tags": ["café"]}}}
        self.row = {"id": "a" * 32, "volume": "Trial", "path": "a.mp4", "bytes": 1, "keywords": []}
        self.export = {"kind": "tags", "schema": 1, "rows": [self.row]}

    def test_optional_ranges_and_repeated_normalized_keywords(self):
        before = manual_baseline(self.truth, self.export, 5)["manual"]
        self.assertEqual(before["exact_retrievals"], 0)
        self.row["ranges"] = [{"keywords": ["CAFE\u0301"]}, {"keywords": ["Cafe\u0301"]}]
        after = manual_baseline(self.truth, self.export, 5)["manual"]
        self.assertEqual(after, {**before, "exact_retrievals": 1})
        self.assertEqual(after["whole_clip_exact_retrievals"], 0)
        self.assertEqual(after["missed"], 1)

    def test_malformed_range_keywords_fail_privately(self):
        with tempfile.TemporaryDirectory() as tmp:
            truth = Path(tmp) / "truth.json"
            manual = Path(tmp) / "sensitive.json"
            truth.write_text(json.dumps(self.truth))
            args = ["evaluate", str(truth), str(manual), "--manual-only", "--manual-seconds", "5"]
            for ranges in (
                None,
                {},
                ["sensitive"],
                [{}],
                [{"keywords": "sensitive"}],
                [{"keywords": ["sensitive", None]}],
                [{"keywords": []}] * 501,
            ):
                self.row["ranges"] = ranges
                manual.write_text(json.dumps(self.export))
                with (
                    self.subTest(ranges=ranges),
                    patch("sys.argv", args),
                    redirect_stdout(io.StringIO()) as output,
                    redirect_stderr(io.StringIO()) as errors,
                ):
                    with self.assertRaises(SystemExit) as error:
                        evaluate()
                    self.assertEqual(output.getvalue(), "")
                    self.assertNotIn("sensitive", errors.getvalue() + str(error.exception))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class TagWorkflowTests(unittest.TestCase):
    def invoke(self, home, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            status = main([*map(str, args), "--json", "--work-dir", str(home)])
        self.assertEqual(status, 0, output.getvalue())
        return json.loads(output.getvalue())

    def test_offline_search_matches_two_catalogs_with_repeated_basenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            generate(folder / "generated")
            drive = folder / "drive"
            drive.mkdir()
            for part in ("a", "b"):
                (folder / "generated" / part).rename(drive / part)
            gold = {
                "a/001.mp4": ["boat", "coast"],
                "b/001.mp4": ["boat"],
            }
            truth = {"clips": {p: {"path": p, "tags": terms} for p, terms in gold.items()}}
            manual, assisted = folder / "manual", folder / "assisted"
            for home in (manual, assisted):
                self.invoke(home, "scan", drive, "--volume", "Trial", "-r", "--profile", "light")
                ids = {r["path"]: r["id"] for r in self.invoke(home, "find")["items"]}
                self.assertEqual(ids.keys(), gold.keys())
                self.invoke(home, "decide", *ids.values(), "--keep", "--apply")

            def export(home):
                path = home.with_suffix(".json")
                self.invoke(home, "tags", "export", "--volume", "Trial", "--output", path)
                return json.loads(path.read_text())

            self.invoke(manual, "tag", "add", ids["a/001.mp4"], "--tag", "coast")
            # Only saved ranges supply both expected boat matches.
            for uid in ids.values():
                self.invoke(manual, "tag", "add", uid, "--in", 0, "--out", 1, "--tag", "BOAT")
            baseline = export(manual)
            with patch.object(local_model, "local") as local:
                runtime = local.return_value.__enter__.return_value
                runtime.inspect.return_value = DETAILS
                runtime.predict.return_value = {"boat": "subjects"}
                run = self.invoke(
                    assisted, "suggest-tags", "--model", NAME, "--frames", 1, "--apply"
                )
                self.assertEqual(runtime.predict.call_count, 2)
                for call in runtime.predict.call_args_list:
                    self.assertTrue(call.args[1].startswith(b"\xff\xd8"))
            proposals = self.invoke(assisted, "suggestions", "list")["proposals"]
            self.assertEqual(len(proposals), 2)
            self.invoke(assisted, "suggestions", "accept", *(p["id"] for p in proposals), "--apply")
            self.invoke(assisted, "tag", "add", ids["a/001.mp4"], "--tag", "Coast")
            # A range on the other clip spoils an otherwise exact coast search.
            self.invoke(
                assisted, "tag", "add", ids["b/001.mp4"], "--in", 0, "--out", 1, "--tag", "coast"
            )
            reviewed = self.invoke(assisted, "suggestions", "list", "--state", "all")
            # Range-only matches cannot establish that the approvals were applied.
            with self.assertRaises(ValueError):
                score(truth, baseline, baseline, reviewed, run, 60, 120)
            # Timings here exercise accounting only.
            trial = score(truth, baseline, export(assisted), reviewed, run, 60, 120)
            self.assertEqual(trial["manual"], manual_baseline(truth, baseline, 60)["manual"])
            self.assertEqual(trial["accepted"], 2)
            self.assertEqual(trial["manual"]["missed"], 2)
            self.assertEqual(trial["manual"]["whole_clip_exact_retrievals"], 1)
            self.assertEqual(trial["assisted"]["correct"], 3)
            self.assertEqual(trial["assisted"]["wrong"], 0)
            self.assertEqual(trial["assisted"]["whole_clip_exact_retrievals"], 2)
            drive.rename(folder / "offline")
            for home in (manual, assisted):
                exact = set()
                for term in ("boat", "coast"):
                    expected = {p for p in gold if term in gold[p]}
                    found = self.invoke(home, "find", "--tag", term, "--offline-only")
                    if {row["path"] for row in found["items"]} == expected:
                        exact.add(term)
                self.assertEqual(exact, {"boat", "coast"} if home == manual else {"boat"})
                self.assertEqual(trial[home.name]["exact_retrievals"], len(exact))
