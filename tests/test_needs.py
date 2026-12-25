"""Missing programs, extras and models are named with a step that works. Nothing is installed."""

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pyvidsort
from pyvidsort import local_model, mlx_runtime, needs, quarantine
from pyvidsort.cli import main
from pyvidsort.review import Stale
from pyvidsort.workspace import Workspace
from tests.test_web import ReviewFixture

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "pyproject.toml"
WITHOUT = (
    "import sys\n"
    "sys.modules.update(dict.fromkeys(sys.argv.pop(1).split(',')))\n"
    "from pyvidsort.cli import main\n"
    "raise SystemExit(main(sys.argv[1:]))"
)


class AdviceTests(unittest.TestCase):
    def advise(self, name="quality", *, pip=True, managed=False, python="/my env/bin/python"):
        with (
            patch.object(needs.sys, "executable", python),
            patch.object(needs, "managed", return_value=managed),
            patch.object(needs, "importable", return_value=pip),
            patch.object(needs, "supports_audio", return_value=True),
        ):
            return needs.install_extra(name)

    @unittest.skipUnless(PROJECT.is_file(), "Requires a source checkout")
    def test_requirements_and_version_match_the_project_file(self):
        project = PROJECT.read_text(encoding="utf-8")
        for name, packages in needs.EXTRAS.items():
            (saved,) = re.findall(rf"^{name} = (\[.*\])$", project, re.MULTILINE)
            self.assertEqual(json.loads(saved), list(packages.values()))
        self.assertIn(f'\nversion = "{pyvidsort.__version__}"\n', project)

    def test_version_needs_no_command(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pyvidsort", "--version"],
            capture_output=True,
            text=True,
            check=False,
            cwd=ROOT,
        )
        self.assertEqual(
            (result.returncode, result.stdout), (0, f"pyvidsort {pyvidsort.__version__}\n")
        )

    def test_extra_is_installed_by_name_for_the_python_that_runs_pyvidsort(self):
        for name, packages in needs.EXTRAS.items():
            advice = self.advise(name)
            self.assertNotIn(" -e", advice)
            self.assertEqual(
                shlex.split(advice.partition("Run: ")[2]),
                ["/my env/bin/python", "-m", "pip", "install", *packages.values()],
            )

    def test_environment_without_pip_uses_uv_or_the_copy_that_python_brings(self):
        with patch.object(needs, "executable", return_value="/bin/uv"):
            self.assertEqual(
                shlex.split(self.advise(pip=False).partition("Run: ")[2]),
                ["/bin/uv", "pip", "install", "--python", "/my env/bin/python", "numpy>=1.24"],
            )
        with patch.object(needs, "executable", return_value=None):
            first, _, second = self.advise(pip=False).partition(" && ")
        self.assertTrue(first.endswith(" -m ensurepip"))
        self.assertTrue(second.endswith("-m pip install 'numpy>=1.24'"))

    @unittest.skipUnless(PROJECT.is_file(), "Requires a source checkout")
    def test_python_that_refuses_packages_gets_a_virtual_environment(self):
        advice = self.advise(managed=True)
        steps = [shlex.split(step) for step in advice.rpartition("folder: ")[2].split(" && ")]
        python = str(ROOT / ".venv" / "bin" / "python")
        self.assertEqual(
            steps,
            [
                ["/my env/bin/python", "-m", "venv", str(ROOT / ".venv")],
                [python, "-m", "pip", "install", "numpy>=1.24"],
                ["cd", str(ROOT)],
            ],
        )
        self.assertIn(shlex.join([python, "-m", "pyvidsort"]), advice)

    def test_debian_python_without_venv_names_its_package_first(self):
        package = ["sudo", "apt", "install", "python3-venv"]
        steps = {True: ["-m", "venv"], False: ["-m", "ensurepip"]}
        for managed, step in steps.items():
            for apt, complete, named in ((True, False, True), (True, True, False), (False,) * 3):
                parts = {"ensurepip": complete}
                with (
                    self.subTest(managed=managed, apt=apt, complete=complete),
                    patch.object(needs.sys, "executable", "/usr/bin/python3"),
                    patch.object(needs, "managed", return_value=managed),
                    patch.object(needs, "importable", side_effect=lambda n, p=parts: p.get(n)),
                    patch.object(
                        needs,
                        "executable",
                        side_effect=lambda n, apt=apt: (
                            "/usr/bin/apt" if apt and n == "apt" else None
                        ),
                    ),
                ):
                    advice = needs.install_extra("quality")
                    line = advice.rpartition("folder: " if managed else "Run: ")[2]
                    commands = [shlex.split(part) for part in line.split(" && ")]
                    self.assertEqual(commands[0] == package, named)
                    self.assertEqual(commands[int(named)][:3], ["/usr/bin/python3", *step])

    def test_managed_python_without_a_source_folder_names_no_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            module = Path(folder, "site-packages", "pyvidsort", "needs.py")
            with patch.object(needs, "__file__", str(module)):
                advice = self.advise(managed=True)
        self.assertEqual(advice, f"Install pyvidsort in a virtual environment. See {needs.GUIDE}.")

    def test_new_path_reaches_a_running_page_only_after_a_restart(self):
        def which(name, path=None):
            return f"/opt/homebrew/bin/{name}" if path else None

        with (
            patch.object(needs, "has_extra", return_value=True),
            patch.object(needs.shutil, "which", which),
        ):
            for text in (needs.ranking(), needs.program("ffmpeg")):
                self.assertIn("If pyvidsort web is running, stop it first", text)
                self.assertTrue(text.endswith('Run: export PATH="$PATH":/opt/homebrew/bin'), text)
        with (
            patch.object(needs, "has_extra", return_value=True),
            patch.object(needs.shutil, "which", return_value=None),
        ):
            self.assertNotIn("stop it first", needs.ranking())

    def test_managed_python_is_recognized_only_outside_a_virtual_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "EXTERNALLY-MANAGED").touch()
            for base, expected in (("/usr", True), ("/other", False)):
                fake = SimpleNamespace(prefix="/usr", base_prefix=base)
                with (
                    self.subTest(base=base),
                    patch.object(needs, "sys", fake),
                    patch.object(needs.sysconfig, "get_path", return_value=folder),
                ):
                    self.assertIs(needs.managed(), expected)

    def test_unsafe_or_unknown_python_path_gives_no_broken_command(self):
        for python in ("/bad\n/python", "", None):
            for options in ({}, {"managed": True}, {"pip": False}):
                with self.subTest(python=python, options=options):
                    with patch.object(needs, "executable", return_value=None):
                        advice = self.advise(python=python, **options)
                    self.assertIn("Install numpy>=1.24 in the Python environment", advice)
                    self.assertNotIn("None", advice)

    def test_audio_extra_is_not_promised_for_an_unsupported_python(self):
        for version, name, free, works in (
            ((3, 9, 6), "cpython", 0, False),
            ((3, 10, 0), "cpython", 0, True),
            ((3, 14, 1), "cpython", None, True),
            ((3, 14, 1), "cpython", 1, False),
            ((3, 15, 0), "cpython", 0, False),
            ((3, 11, 0), "pypy", 0, False),
        ):
            fake = SimpleNamespace(
                version_info=version,
                implementation=SimpleNamespace(name=name),
                executable="/env/bin/python",
                prefix="/env",
                base_prefix="/usr",
            )
            with (
                self.subTest(version=version, name=name, free=free),
                patch.object(needs, "sys", fake),
                patch.object(needs.sysconfig, "get_config_var", return_value=free),
                patch.object(needs, "importable", return_value=True),
            ):
                advice = needs.extra("audio")
                self.assertEqual("pip install" in advice, works)
                self.assertEqual("needs standard CPython 3.10 to 3.14" in advice, not works)
                self.assertIn("pip install", needs.extra("quality"))

    def test_program_advice_fits_the_system(self):
        def which(found, on_path):
            return lambda name, path=None: found.get(name) if path or on_path else None

        brew, apt = {"brew": "/opt/homebrew/bin/brew"}, {"apt": "/usr/bin/apt"}
        broken = {"ffmpeg": "/opt/homebrew/bin/ffmpeg"}
        for system, found, on_path, end in (
            ("darwin", brew, True, "Run: brew install ffmpeg"),
            ("darwin", brew, False, "Run: /opt/homebrew/bin/brew install ffmpeg"),
            ("darwin", {}, True, "https://brew.sh, then run: brew install ffmpeg"),
            ("darwin", {**brew, **broken}, True, "Run: brew reinstall ffmpeg"),
            ("darwin", broken, False, 'Run: export PATH="$PATH":/opt/homebrew/bin'),
            ("linux", apt, True, "Run: sudo apt install ffmpeg"),
            ("linux", {**apt, **broken}, True, "Run: sudo apt install --reinstall ffmpeg"),
            ("linux", {}, True, "with the package manager of this system."),
        ):
            with (
                self.subTest(system=system, found=found, on_path=on_path),
                patch.object(needs, "sys", SimpleNamespace(platform=system)),
                patch.object(needs.shutil, "which", which(found, on_path)),
            ):
                text = needs.program("ffmpeg")
                self.assertTrue(text.startswith("FFmpeg is missing or does not start. "), text)
                self.assertTrue(text.endswith(end), text)

    def test_only_a_program_that_did_not_start_is_explained(self):
        self.assertIn("FFmpeg is missing", needs.explain(FileNotFoundError(2, "No", "ffmpeg")))
        clip = FileNotFoundError(2, "No such file", "clip.mp4")
        self.assertEqual(needs.explain(clip), str(clip))
        self.assertEqual(needs.explain(clip, "other"), "other")

    def test_ollama_and_mlx_say_which_part_is_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            cases = [(None, "command ollama was not found"), ("/ollama", "model store")]
            for found, reason in cases:
                with (
                    self.subTest(found=found),
                    patch.dict(os.environ, OLLAMA_MODELS=str(home / "none")),
                    patch.object(local_model.shutil, "which", return_value=found),
                    self.assertRaisesRegex(local_model.Unavailable, reason) as caught,
                    local_model.local(home, 0),
                ):
                    pass
                self.assertIn("ollama pull MODEL", str(caught.exception))
            service = local_model.Runtime(None, 0, 0)
            with (
                patch.object(service, "call", return_value={"models": []}),
                self.assertRaisesRegex(local_model.Unavailable, "ollama pull gemma3:4b$"),
            ):
                service.installed("gemma3:4b")
            with (
                patch.object(mlx_runtime, "sys", SimpleNamespace(platform="darwin")),
                patch.object(mlx_runtime, "SANDBOX", sys.executable),
            ):
                for python, name, variant, option in (
                    (home / "none", "gemma4", False, "--mlx-python"),
                    (Path(sys.executable), "gemma4", False, "--mlx-model-dir"),
                    (Path(sys.executable), "gemma4-fast", True, "--mlx-model-dir"),
                    (Path(sys.executable), "gemma4", True, "--mlx-review-dir"),
                ):
                    with (
                        self.subTest(option=option, name=name),
                        self.assertRaisesRegex(local_model.Unavailable, option + r"\.$"),
                    ):
                        mlx_runtime.prepare(python, name, home / "none", check_variant=variant)


class MissingTests(ReviewFixture):
    """Run each command without one part. No test needs the part itself."""

    def setUp(self):
        super().setUp()
        empty = self.home.parent / "empty"
        empty.mkdir()
        self.empty = str(empty)
        with self.db:
            self.db.execute("UPDATE clips SET protections='[]'")

    def command(self, *args):
        """Return the status, the report and the terminal text of a command without programs."""
        with patch.dict(os.environ, PATH=self.empty):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                code = main([*args, "--json", "--work-dir", str(self.home)])
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main([*args, "--work-dir", str(self.home)]), code)
        return code, json.loads(out.getvalue()), err.getvalue()

    def without(self, modules, *args):
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run(
            [sys.executable, "-B", "-c", WITHOUT, modules, *args, "--work-dir", str(self.home)],
            capture_output=True,
            text=True,
            check=False,
            cwd=ROOT,
            env=env,
        )

    def uid(self):
        return self.command("find", "--path", self.target.name)[1]["items"][0]["id"]

    def test_doctor_without_ffmpeg_is_not_a_complete_setup(self):
        code, report, shown = self.command("doctor")
        self.assertEqual((code, report["status"]), (1, "partial"))
        entries = {entry["name"]: entry for entry in report["missing"]}
        for name, label in (("ffmpeg", "FFmpeg"), ("ffprobe", "ffprobe")):
            self.assertIn(f"{label} is missing or does not start.", shown)
            self.assertIn(needs.FFMPEG_USES[name], shown)
            self.assertIn(needs.FFMPEG_USES[name], entries[name]["needed_for"])
            self.assertIn(label, entries[name]["install"])

    def test_doctor_names_a_missing_extra_and_stays_usable(self):
        lines = "Input:\n fd\nOutput:\n"
        for lost, names in (
            ((), []),
            (("silero_vad_lite",), ["audio extra"]),
            (("numpy", "silero_vad_lite"), ["quality extra", "audio extra"]),
        ):
            with (
                self.subTest(lost=lost),
                patch("pyvidsort.media.tool", return_value=lines),
                patch.object(
                    needs, "importable", side_effect=lambda name, lost=lost: name not in lost
                ),
            ):
                code, report, shown = self.command("doctor")
                self.assertEqual((code, report["status"], shown), (0, "ok", ""))
                extras = [e for e in report["missing"] if e["name"].endswith("extra")]
                self.assertEqual([entry["name"] for entry in extras], names)
                self.assertTrue(all(e["install"] and e["needed_for"] for e in extras))

    def test_commands_without_ffmpeg_name_it(self):
        uid = self.uid()
        for args in (
            ["analyze", "--volume", "Test"],
            ["duplicates", "--volume", "Test", "--similar"],
            ["reference", uid, "--at", "1"],
            ["tags", "inspect", uid],
        ):
            with self.subTest(args=args[0]):
                code, report, shown = self.command(*args)
                self.assertEqual((code, report["status"]), (2, "error"))
                name = "ffprobe" if args[0] == "tags" else "FFmpeg"
                self.assertIn(f"{name} is missing or does not start.", shown)
                self.assertIn(report["errors"][0]["error"], shown)
                self.assertNotIn("Errno", shown)
        code, report, _ = self.command(
            "scan", str(self.root), "--volume", "Test", "--profile=light"
        )
        self.assertEqual((code, report["status"]), (1, "partial"))
        self.assertIn("Only file statistics were collected. ffprobe is missing", str(report))

    def test_command_that_cannot_start_a_program_names_it(self):
        for name, label in (("ffmpeg", "FFmpeg"), ("ffprobe", "ffprobe")):
            error = FileNotFoundError(2, "No such file or directory", name)
            with self.subTest(name=name), patch("pyvidsort.cli.run", side_effect=error):
                code, report, shown = self.command("doctor")
                self.assertEqual((code, report["status"]), (2, "error"))
                for text in (report["errors"][0]["error"], shown):
                    self.assertIn(f"{label} is missing or does not start.", text)
                    self.assertNotIn("Errno", text)

    def test_programs_without_fd_input_are_named(self):
        def tool(name, *args):
            # The output side has the protocol in every build. Only the input side counts.
            if "-protocols" in args:
                lost = "" if name == without else "  fd\n"
                return f"Supported file protocols:\nInput:\n  file\n{lost}Output:\n  file\n"
            return f"{name} version 4.0\n"

        for without, label in (("ffmpeg", "FFmpeg"), ("ffprobe", "ffprobe")):
            text = f"This {label} cannot read a file that is already open"
            with self.subTest(without=without), patch("pyvidsort.media.tool", side_effect=tool):
                code, report, shown = self.command("doctor")
                self.assertEqual((code, report["status"]), (1, "partial"))
                self.assertEqual(report["missing"][0]["name"], f"{without} fd input")
                self.assertEqual(
                    report["missing"][0]["needed_for"], needs.FFMPEG_USES[without], shown
                )
                (warning,) = report["warnings"]
                self.assertIn(text, warning)
                self.assertIn(needs.FFMPEG_USES[without], warning)
                self.assertIn(text, shown)
                if without == "ffmpeg":
                    args, status = ["duplicates", "--volume", "Test", "--similar"], 2
                else:
                    args = ["scan", str(self.root), "--volume", "Test", "--profile=light"]
                    status = 1
                code, _, shown = self.command(*args)
                self.assertEqual(code, status)
                self.assertIn(text, shown)
                self.assertNotIn("is missing or does not start", shown)

    def test_tagging_without_a_keep_clip_ends_well_and_says_what_to_do(self):
        for action in ("--preview", "--apply"):
            with self.subTest(action=action):
                code, report, shown = self.command(
                    "suggest-tags", "--volume", "Test", "--model", "gemma3:4b", action
                )
                self.assertEqual((code, report["status"], report["selected"]), (0, "ok", 0))
                self.assertNotIn("warnings", report)
                self.assertEqual(shown, report["skipped"] + "\n")
                step = next(line for line in shown.splitlines() if "decide" in line)
                words = shlex.split(step.partition("with: ")[2])
                self.assertEqual(words[:4], ["pyvidsort", "decide", "CLIP_ID", "--keep"])
        # The printed step is enough: afterwards the job has a clip and looks for the model.
        words[2] = self.uid()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(words[1:]), 0)
        code, report, _ = self.command(
            "suggest-tags", "--volume", "Test", "--model", "gemma3:4b", "--preview"
        )
        self.assertEqual((code, report["selected"]), (1, 1))

    def test_keyword_copy_names_the_missing_program_and_the_sidecar(self):
        uid = self.uid()
        self.command("tag", "add", uid, "--tag", "coast")
        target = str(self.home.parent / "copy.mp4")
        code, _, shown = self.command("tags", "embed", uid, "--output", target, "--preview")
        self.assertEqual(code, 2)
        self.assertIn("Missing exiftool. Use tags export to a JSON or XMP sidecar.", shown)
        with patch.dict(os.environ, PATH=self.empty):
            self.assertIn(needs.optional("exiftool"), shown)

    def test_trim_without_ffmpeg_names_it_and_leaves_the_original(self):
        plan = {"audio": False, "retain": [[0, 1]]}
        before = self.target.read_bytes()
        with (
            patch.dict(os.environ, PATH=self.empty),
            self.target.open("rb") as source,
            tempfile.TemporaryFile() as edit,
            self.assertRaisesRegex(Stale, "Original untouched. FFmpeg is missing"),
        ):
            quarantine.render(source, edit, plan, self.home, 1 << 20)
        self.assertEqual(self.target.read_bytes(), before)

    def test_tagging_without_ffmpeg_names_it_for_the_clip(self):
        self.command("decide", self.uid(), "--keep")
        runtime = SimpleNamespace(
            inspect=lambda *args: {"model": "gemma3:4b", "digest": "a" * 64, "fits": True},
            monitor=lambda *args: None,
            check_memory=lambda: None,
            verify_identity=lambda info: None,
        )
        with patch.object(local_model, "local") as local:
            local.return_value.__enter__.return_value = runtime
            code, report, shown = self.command(
                "suggest-tags", "--model", "gemma3:4b", "--clip", self.uid(), "--apply"
            )
        self.assertEqual((code, report["analyzed"], report["left_out"]["clips"]), (1, 0, 1))
        self.assertIn(self.uid() + " FFmpeg is missing or does not start.", shown)

    def test_tagging_without_ollama_prints_the_reason_and_fails(self):
        self.command("decide", self.uid(), "--keep")
        for action in ("--preview", "--apply"):
            with self.subTest(action=action):
                code, report, shown = self.command(
                    "suggest-tags", "--volume", "Test", "--model", "gemma3:4b", action
                )
                self.assertEqual((code, report["status"], report["analyzed"]), (1, "partial", 0))
                self.assertIn("command ollama was not found", report["skipped"])
                self.assertEqual(shown.count(report["skipped"]), 1)

    def test_commands_without_an_extra_give_a_command_that_needs_no_folder(self):
        uid = self.uid()
        audio = needs.install_extra("audio")
        for args, extra in (
            (["quality", "--volume", "Test"], "quality"),
            (["redundancy", "--volume", "Test"], "quality"),
            (["inspect", uid, "--evidence"], "quality"),
            (["compare", "edit.mp4", "master.mp4", "--volume", "Test", "--overlap"], "quality"),
            (["redundancy", "--volume", "Test", "--audio"], "audio"),
            (["rank", "--volume", "Test"], "audio"),
            (["plan", "--volume", "Test"], "audio"),
            (["web", "--volume", "Test"], "audio"),
        ):
            with self.subTest(args=args):
                result = self.without("numpy,silero_vad_lite", *args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(f"Error: This needs the {extra} extra.", result.stderr)
                self.assertNotIn("Install the", result.stderr)
                self.assertNotIn("-e ", result.stderr)
                if extra == "audio":
                    self.assertIn(audio, result.stderr)
                elif not needs.managed():
                    self.assertIn("Run: ", result.stderr)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and ffprobe"
    )
    def test_storage_review_without_numpy_names_the_extra(self):
        for path, picture in ((self.target, "testsrc2"), (self.reference, "mandelbrot")):
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{picture}=s=64x64:r=8"]
                + ["-t", "2", str(path)],
                check=True,
            )
        with redirect_stdout(io.StringIO()):
            folder = ["scan", str(self.root), "--volume", "Test", "--profile", "light"]
            self.assertEqual(main([*folder, "--work-dir", str(self.home)]), 0)
        result = self.without(
            "numpy", "review", "--volume", "Test", "--goal", "1GiB", "--list", "--evidence", "all"
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(
            "Technical sampling unavailable. This needs the quality extra.", result.stderr
        )
        self.assertNotIn("No module named", result.stderr)

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_long_command_fits_a_narrow_workspace_page(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        self.open_workspace()
        lacks = "Analyze segments needs the audio extra. Run: /" + "long_folder_name" * 8
        with patch.object(needs, "ranking", return_value=lacks):
            page = browser.new_page(viewport={"width": 375, "height": 800})
            page.goto(self.server.origin + "/#" + self.server.token)
            page.wait_for_function("document.getElementById('nextHint').innerText.includes('Run:')")
            page.wait_for_function("!document.getElementById('files').innerText.includes('—')")
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)

    def open_workspace(self):
        args = SimpleNamespace(
            volume="Test",
            archive_dest=None,
            scan_folder=None,
            allow_cleanup=False,
            work_dir=self.home,
            work_dir_given=True,
            cache_mib=128,
            max_bytes=None,
            max_seconds=None,
            duty=100,
        )
        self.session = Workspace(self.db, self.home, args)
        self.launch()

    def test_workspace_says_what_analyze_segments_needs(self):
        with patch.object(needs, "has_extra", return_value=False):
            self.open_workspace()
            status = json.loads(self.request("/api/workspace", self.auth)[2])
        self.assertIn("Analyze segments needs the audio extra.", status["rank_needs"])
        self.assertIn(needs.install_extra("audio"), status["rank_needs"])
        with (
            patch.object(needs, "has_extra", return_value=True),
            patch.dict(os.environ, PATH=self.empty),
        ):
            self.assertIn("needs FFmpeg", self.session.counts()["rank_needs"])
        with (
            patch.object(needs, "has_extra", return_value=True),
            patch.object(needs.shutil, "which", return_value="/bin/ffmpeg"),
        ):
            self.assertEqual(self.session.counts()["rank_needs"], "")

    def test_workspace_job_reports_the_missing_part_and_hides_other_errors(self):
        self.open_workspace()
        reason = needs.extra("audio")
        for error, shown in (
            (needs.Missing(reason), reason),
            (ValueError("/private/path"), "Job stopped. Check the drive"),
        ):
            with patch("pyvidsort.cli.run", side_effect=error):
                self.session.work(self.server, {"action": "rank"})
            self.assertTrue(self.session.error.startswith(shown), self.session.error)

    def test_browser_preview_without_ffmpeg_does_not_blame_the_clip(self):
        self.launch()
        with patch.dict(os.environ, PATH=self.empty):
            status, _, body = self.request(self.media + "poster")
        self.assertEqual(status, 409)
        self.assertIn("FFmpeg is missing", json.loads(body)["error"])

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_workspace_page_offers_a_step_that_works(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        self.open_workspace()
        for lacks, title in (
            (
                "Analyze segments needs the audio extra. Run: x",
                "Browse the library or review storage",
            ),
            ("", "Analyze segments"),
        ):
            with self.subTest(lacks=lacks), patch.object(needs, "ranking", return_value=lacks):
                page = browser.new_page()
                page.goto(self.server.origin + "/#" + self.server.token)
                page.wait_for_function("!document.getElementById('files').innerText.includes('—')")
                self.assertEqual(page.locator("#nextTitle").inner_text(), title)
                self.assertEqual(lacks in page.locator("#nextHint").inner_text(), True)
                self.assertEqual(page.locator("#rank").is_disabled(), bool(lacks))
                classes = page.locator("#library").get_attribute("class").split()
                self.assertEqual("primary" in classes, bool(lacks))
                self.assertEqual(page.locator("#library").get_attribute("aria-disabled"), "false")
                page.locator("#library").click()
                page.wait_for_url("**/library")


if __name__ == "__main__":
    unittest.main()
