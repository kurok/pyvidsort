"""Check private trial accounting against offline searches. Responses are scripted."""

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import local_model
from pyvidsort.cli import main
from test_suggestions import DETAILS, NAME
from tools.evaluate_tags import manual_baseline, score
from tools.fixtures import generate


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
            reviewed = self.invoke(assisted, "suggestions", "list", "--state", "all")
            # Timings here exercise accounting only.
            trial = score(truth, baseline, export(assisted), reviewed, run, 60, 120)
            self.assertEqual(trial["manual"], manual_baseline(truth, baseline, 60)["manual"])
            self.assertEqual(trial["accepted"], 2)
            self.assertEqual(trial["manual"]["missed"], 2)
            self.assertEqual(trial["assisted"]["correct"], 3)
            drive.rename(folder / "offline")
            for home in (manual, assisted):
                exact = 0
                for term in ("boat", "coast"):
                    expected = {p for p in gold if term in gold[p]}
                    found = self.invoke(home, "find", "--tag", term, "--offline-only")
                    exact += {row["path"] for row in found["items"]} == expected
                self.assertEqual(trial[home.name]["exact_retrievals"], exact)
                self.assertEqual(exact, 1 if home == manual else 2)
