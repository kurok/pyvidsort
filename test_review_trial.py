"""Counterbalanced export scoring without access to media or a persistent library."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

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

    def test_export_integration_and_sanitized_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args = ["evaluate_review", str(root / "truth.json"), str(root / "obs.json")]
            (root / "truth.json").write_text(json.dumps(self.truth))
            (root / "obs.json").write_text(json.dumps(self.notes))
            for volume in ("manual", "assisted"):
                media = root / volume
                media.mkdir()
                for name, data in (("original", b"a"), ("copy", b"a"), ("moment", b"b")):
                    (media / (name + ".mp4")).write_bytes(data * 200)

                def invoke(*args, base=root / ("work-" + volume)):
                    return run(parser().parse_args([*map(str, args), "--work-dir", str(base)]))

                invoke("scan", media, "--volume", volume)
                for item in invoke("find")["items"]:
                    invoke(
                        "decide", item["id"], "--reject" if item["path"] == "copy.mp4" else "--keep"
                    )
                export = root / (volume + ".json")
                invoke("decisions", "export", "--format", "json", "--output", export)
                self.assertEqual(len(load(export, "decisions", "json")), 3)
                args.append(str(export))
            with patch("sys.argv", args), redirect_stdout(io.StringIO()) as stdout:
                trial.main()
                self.assertEqual(json.loads(stdout.getvalue())["seconds_saved"], 6)
                self.assertNotIn(str(root), stdout.getvalue())
                Path(args[-1]).write_text('{"id":"private.mp4"}')
                with self.assertRaises(SystemExit) as raised:
                    trial.main()
                self.assertNotIn("private.mp4", str(raised.exception))
                self.assertNotIn(str(root), str(raised.exception))
