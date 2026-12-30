"""Private publication for completed, local creator trials."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock

from tools.trial_report import run_with_report


class TrialReportTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.base = Path(private.name)
        self.source = self.base / "private-clips"
        self.source.mkdir()
        self.output = self.base / "private-result.json"

    def test_folder_replacement_keeps_completed_result_only_on_stdout(self):
        def run():
            self.source.rename(self.base / "original")
            self.source.mkdir()
            return {"scripted": False, "goal_bytes": 100}

        with redirect_stdout(io.StringIO()) as out, self.assertRaisesRegex(SystemExit, "stdout"):
            run_with_report(self.output, folders=[self.source], run=run)
        self.assertEqual(json.loads(out.getvalue()), {"scripted": False, "goal_bytes": 100})
        self.assertFalse(self.output.exists())

    def test_nested_report_refused_before_trial(self):
        run = Mock()
        nested = self.source / "nested"
        nested.mkdir()
        with self.assertRaises(SystemExit) as error:
            run_with_report(nested / "result.json", folders=[self.source], run=run)
        run.assert_not_called()
        self.assertNotIn("private-clips", str(error.exception))
        self.assertEqual(list(nested.iterdir()), [])

    def test_cancelled_run_leaves_no_report_and_preserves_exception(self):
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            run_with_report(self.output, run=Mock(side_effect=RuntimeError("stopped")))
        self.assertFalse(self.output.exists())
