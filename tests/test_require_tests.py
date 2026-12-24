"""CI fails if a browser or audio test is skipped, or if NumPy is missing for the test suite."""

import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
# Signs that a test module needs a browser or the audio extra. Fake Playwright modules do not count.
NEEDS = re.compile(
    r"CHROME_PATH|google-chrome|(?:from|import) playwright|silero_vad_lite|pyvidsort\.audio"
    r"|from pyvidsort import (?:[^\n(]*|\([^)]*)\baudio\b"
)
SAMPLE = """import unittest


class SampleTests(unittest.TestCase):
    def test_runs(self):
        pass

    @unittest.skipIf({skip}, "Chrome is missing")
    def test_browser(self):
        self.assertFalse({fail})
"""


class RequiredTests(unittest.TestCase):
    def run_samples(self, **modules):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in modules.items():
                (Path(folder) / f"{name}.py").write_text(text, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "tools.require_tests", *modules],
                check=False,
                cwd=ROOT,
                env={**os.environ, "PYTHONPATH": folder, "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True,
                text=True,
                timeout=60,
            )

    def test_complete_run_passes(self):
        done = self.run_samples(sample=SAMPLE.format(skip=False, fail=False))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_skipped_test_fails_and_is_named_with_its_reason(self):
        done = self.run_samples(sample=SAMPLE.format(skip=True, fail=False))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(
            done.stderr.splitlines()[-1],
            "Required test was skipped: sample.SampleTests.test_browser: Chrome is missing",
        )

    def test_failed_test_fails(self):
        done = self.run_samples(sample=SAMPLE.format(skip=False, fail=True))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("FAILED (failures=1)", done.stderr)
        self.assertNotIn("Required test was skipped", done.stderr)

    def test_expected_failure_fails(self):
        text = SAMPLE.format(skip=False, fail=True)
        text = text.replace(
            '@unittest.skipIf(False, "Chrome is missing")', "@unittest.expectedFailure"
        )
        done = self.run_samples(sample=text)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(
            done.stderr.splitlines()[-1],
            "Required test is an expected failure: sample.SampleTests.test_browser",
        )

    def test_one_module_without_tests_fails(self):
        done = self.run_samples(sample=SAMPLE.format(skip=False, fail=False), empty="")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stderr.splitlines()[-1], "No tests found: empty")

    def test_no_module_fails(self):
        self.assertEqual(self.run_samples().returncode, 1)

    def test_signs_of_a_browser_or_the_audio_extra(self):
        for text in (
            'os.getenv("CHROME_PATH")',
            'shutil.which("google-chrome")',
            "from playwright.sync_api import sync_playwright",
            "import playwright",
            "from pyvidsort import audio",
            "from pyvidsort import quality, audio",
            "from pyvidsort import (\n    audio,\n)",
            "import pyvidsort.audio",
        ):
            with self.subTest(text=text):
                self.assertRegex(text, NEEDS)
        for text in ('ModuleType("playwright")', "from pyvidsort import quality\naudio = None"):
            with self.subTest(text=text):
                self.assertNotRegex(text, NEEDS)

    @unittest.skipUnless(WORKFLOW.is_file(), "Requires a source checkout")
    def test_ci_requires_every_module_that_needs_chrome_or_the_audio_extra(self):
        needed = {
            f"tests.{file.stem}"
            for file in (ROOT / "tests").glob("test_*.py")
            if file != Path(__file__).resolve() and NEEDS.search(file.read_text(encoding="utf-8"))
        }
        self.assertIn("tests.test_library", needed)
        self.assertIn("tests.test_audio", needed)
        command = r"python -m tools\.require_tests((?:[ \\\n]+tests\.test_\w+)+)\n"
        jobs = re.split(r"\n(?=  [\w-]+:\n)", WORKFLOW.read_text(encoding="utf-8"))
        found = [(job, match[1]) for job in jobs for match in re.finditer(command, job)]
        self.assertEqual(len(found), 1, "ci.yml must run tools.require_tests in one job")
        job, modules = found[0]
        self.assertEqual(needed - set(re.findall(r"tests\.test_\w+", modules)), set())
        self.assertNotRegex(job, r"(?m)^[ -]*(if|continue-on-error):")


@unittest.skipUnless(WORKFLOW.is_file(), "Requires a source checkout")
class QualityExtraTests(unittest.TestCase):
    """Without NumPy the suite skips tests and still passes, so its job must check for NumPy."""

    def setUp(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        jobs = re.split(r"\n(?=  [\w-]+:\n)", workflow)
        (self.job,) = (job for job in jobs if "\n    name: Tests (Python 3.14)\n" in job)
        # Drop comments, so that a disabled step does not count.
        text = re.sub(r"(?m)^ *#.*\n", "", self.job)
        self.steps = re.split(r"\n(?=      - )", text)[1:]

    def only(self, text):
        found = [i for i, step in enumerate(self.steps) if text in step]
        self.assertEqual(len(found), 1, f"Expected one step with: {text}")
        return found[0]

    def run_check(self, numpy):
        """Run the step like the CI runner, with a stand-in for NumPy that comes first."""
        script = textwrap.dedent(self.steps[self.only("import numpy")].split("run: |\n")[1])
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "numpy.py").write_text(numpy, encoding="utf-8")
            python = Path(folder) / "python"
            python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
            python.chmod(0o755)
            return subprocess.run(
                ["bash", "-e", "-c", script],
                check=False,
                cwd=ROOT,
                env={
                    **os.environ,
                    "PATH": folder + os.pathsep + os.environ["PATH"],
                    "PYTHONPATH": folder,
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
                capture_output=True,
                text=True,
                timeout=60,
            )

    def test_missing_numpy_stops_the_job_with_a_clear_message(self):
        done = self.run_check("raise ModuleNotFoundError(\"No module named 'numpy'\")\n")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(
            done.stdout,
            "::error::NumPy cannot be imported. Check the quality extra in pyproject.toml.\n",
        )

    def test_installed_numpy_passes(self):
        done = self.run_check("")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_check_comes_between_the_installation_and_the_suite(self):
        install, check = self.only("pip install"), self.only("import numpy")
        suite = self.only("python -m unittest")
        self.assertLess(install, check)
        self.assertLess(check, suite)
        for step in (self.job.split("    steps:\n")[0], self.steps[check], self.steps[suite]):
            self.assertNotRegex(step, r"(?m)^[ -]*(if|continue-on-error):")

    def test_numpy_comes_only_from_the_quality_extra(self):
        install = self.steps[self.only("pip install")]
        self.assertIn("'.[quality]'", install)
        self.assertNotRegex(install, r"(?i)numpy|\s(-r|--requirement)\b")
        named = [i for i, step in enumerate(self.steps) if re.search("(?i)numpy", step)]
        self.assertEqual(named, [self.only("import numpy")])

    def test_a_failed_suite_fails_the_job(self):
        suite = self.steps[self.only("python -m unittest")]
        self.assertRegex(suite, r"(?m)^        run: python -m unittest -v$")


if __name__ == "__main__":
    unittest.main()
