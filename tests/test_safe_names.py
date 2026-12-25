"""No command lets a file, folder, volume or saved word control the terminal."""

import argparse
import contextlib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import (
    cli,
    commands,
    evidence,
    exchange,
    flush,
    library_cli,
    local_model,
    marks,
    priority,
    retire,
    suggestions,
    web,
    wording,
)
from tests import test_help

# The package has a function with the name of this module.
organize = importlib.import_module("pyvidsort.organize")

# Colors, a false line of output, C0, DEL, C1, a line separator and marks that reverse a text.
FALSE_LINE = "Saved 9 files"
ODD = f"\x1b[31mé 🎬\n{FALSE_LINE}\r\t\x7f\x9b2J\u2028\u202e"
SHOWN = "\\x1b[31mé 🎬\\nSaved 9 files\\r\\t\\x7f\\x9b2J\\u2028\\u202e"
# A label cannot hold C0 characters, but all others.
LABEL = "é\x7f\x9b2j\u2028\u202e!"
LABEL_SHOWN = "é\\x7f\\x9b2j\\u2028\\u202e!"
MODEL = "gemma3:4b"
FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def raw(text):
    """Return the characters of a text that could control a terminal."""
    return sorted({c for c in text if not c.isprintable() and c != "\n"})


def operations(parser):
    """Yield each command with each of its subcommands and operations, from the real parser."""
    for words, command in test_help.commands(parser):
        if any(isinstance(action, argparse._SubParsersAction) for action in command._actions):
            continue
        choices = [
            action
            for action in command._actions
            if not action.option_strings and isinstance(action.choices, (list, tuple))
        ]
        for action in choices:
            for choice in action.choices:
                yield (*words, choice)
        if not choices or choices[0].nargs == "?":
            yield words


class Terminal(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / ("work" + ODD)
        self.root = self.base / ("media" + ODD)
        self.volume = "Trip" + ODD
        self.ran = set()

    def assert_safe(self, text):
        self.assertEqual(raw(text), [], ascii(text))
        # A line break in a name would start a line that looks like one of pyvidsort.
        self.assertFalse([s for s in text.split("\n") if s.startswith(FALSE_LINE)], text)

    def capture(self, call, *args, **options):
        """Return the result, standard output and standard error. A lone surrogate would fail."""
        out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8") for _ in range(2))
        asked = []

        def answer(text):
            asked.append(text)
            found = re.search("[Tt]ype (.+?)(?: to confirm.*)? > ", text)
            return found[1] if found else ""

        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            patch("sys.stdin", SimpleNamespace(isatty=lambda: True)),
            patch.object(out, "isatty", return_value=True, create=True),
            patch("builtins.input", side_effect=answer),
        ):
            result = call(*args, **options)
            for stream in (out, err):
                stream.flush()
        texts = [stream.buffer.getvalue().decode() for stream in (out, err)]
        return (result, *texts, "\n".join(asked))

    def run_command(self, *args, code=0):
        words = [*map(str, args)]
        if words[0] != "organize":
            words += ["--work-dir", str(self.home)]
        result, out, err, asked = self.capture(cli.main, words)
        self.assertEqual(result, code, out + err)
        return out, err, asked

    def show(self, *args, code=0, named=True, count=1):
        """Run a command for a person. Its text must be safe, and name something odd if it can."""
        parsed = cli.parser().parse_args([*map(str, args)])
        words = [parsed.command]
        words += [
            word
            for word in (getattr(parsed, "operation", None), getattr(parsed, "action", None))
            if word
        ]
        self.ran.add(tuple(words))
        text = "\n".join(self.run_command(*args, code=code))
        self.assert_safe(text)
        if named:
            self.assertGreaterEqual(text.count(SHOWN), count, text)
        return text

    def data(self, *args, code=0):
        return json.loads(self.run_command(*args, "--json", code=code)[0])

    def display(self, command, data, status="ok"):
        """Print the report of a command that needs more than this computer has."""
        args = cli.parser().parse_args([*map(str, command)])
        _, out, err, _ = self.capture(cli.display, args, data, status)
        self.assert_safe(out + err)
        return out + err


@unittest.skipUnless(
    FFMPEG and importlib.util.find_spec("numpy"), "Requires FFmpeg, ffprobe and the quality extra"
)
class EveryCommand(Terminal):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.clip = Path(folder.name) / "clip.mp4"
        source = "testsrc2=size=160x96:rate=12:duration=8"
        words = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", source, "-g", "6"]
        subprocess.run([*words, "-c:v", "mpeg4", str(cls.clip)], check=True)

    def setUp(self):
        super().setUp()
        self.first, self.copy = f"a{ODD}.mp4", f"x{ODD}/a{ODD}.mp4"
        self.broken, self.held = f"b{ODD}.mp4", f"c{ODD}.mp4"
        for name in (self.first, self.copy, self.held):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.clip, path)
        with open(self.root / self.held, "ab") as clip:
            clip.write(b"another size")
        (self.root / self.broken).write_bytes(b"broken")
        # A preview that does not work, and a file that looks like part of a clip.
        (self.root / f"c{ODD}.LRF").write_bytes(b"broken")
        (self.root / f"d{ODD}.LRF").write_bytes(b"alone")

    def ids(self):
        return {item["path"]: item["id"] for item in self.data("find")["items"]}

    def scan(self):
        self.run_command(
            *("scan", self.root, "-r", "--volume", self.volume, "--profile", "light"), code=1
        )

    def test_every_command_escapes_odd_names(self):
        for part in (
            self.scans,
            self.analysis,
            self.other_volumes,
            self.labels,
            self.exchanged,
            self.models,
            self.copies,
            self.cleanup,
            self.pages,
        ):
            with self.subTest(part=part.__name__):
                part()
        # A new command or operation must get a call above.
        self.assertEqual(set(operations(cli.parser())) - self.ran, set())

    def scans(self):
        words = ("scan", self.root, "-r", "--volume", self.volume, "--profile", "light")
        text = self.show(*words, "--details", code=1, count=5)
        for line in ("  Recording issue: ", "  Protected ", f"  'x{SHOWN}': "):
            self.assertIn("\n" + line, text)
        rows = [json.loads(line) for line in text.split("\n") if line.startswith("{")]
        self.assertIn(self.first, [row["path"] for row in rows])
        self.show("scan", self.base / ("gone" + ODD), code=2)
        self.show("doctor")
        self.show("catalog", "stats", count=2)
        self.show("find", count=4)
        self.show("find", "--volume", "gone" + ODD, code=2, named=False)

    def analysis(self):
        volume = ("--volume", self.volume)
        text = self.show("duplicates", *volume, count=2)
        self.assertIn(f"Keep 'a{SHOWN}.mp4' (first path", text)
        self.assertIn(f"  Identical: 'x{SHOWN}/a{SHOWN}.mp4'", text)
        self.show("duplicates", *volume, "--similar", "--check-edits", count=2)
        self.show("duplicates", *volume, "--similar", "--adaptive", count=2)
        self.show("analyze", *volume, count=3)
        self.show("compare", self.first, self.copy, *volume, "--overlap", count=2)
        text = self.show("quality", *volume, count=5)
        self.assertRegex(text, r"\nUnscored: 'b")
        self.assertRegex(text, r"\nUsing original: 'c")
        self.show("quality", *volume, "--segments", count=5)
        text = self.show("redundancy", *volume, count=4)
        self.assertRegex(text, r"\n    Reference 'a")
        self.assertRegex(text, r"\nUsing original: 'c")
        row = {
            "rank": 1,
            "score": 5,
            "action": "compare",
            "path": self.first,
            "source": "lrf",
            "interval": [0, 1],
            "reference": {"path": self.copy, "interval": [0, 1]},
        }
        row.update(reasons=[], components={}, quiet_ranges=[], potential_bytes=0, version_bytes=0)
        result = {"ranked": 1, "excluded": [], "potential_bytes": 0, "version_bytes": 0}
        result.update(reused=0, queue=[row], warnings=[f"Check {ODD}"])
        ranking = SimpleNamespace(analyze=lambda *args, **options: dict(result))
        with patch.dict(sys.modules, {"pyvidsort.ranking": ranking}):
            self.show("rank", *volume, code=1, count=3)

    def labels(self):
        ids = self.ids()
        self.show("decide", ids[self.held], "--keep", "--reason", LABEL, count=2)
        self.show("decide", ids[self.held], "--later", count=3)
        text = self.show("history", ids[self.held], named=False)
        self.assertIn(
            LABEL, [json.loads(s)["data"]["reason"] for s in text.split("\n") if "{" in s]
        )
        with open(self.root / self.held, "ab") as clip:
            clip.write(b"another recording")
        self.scan()
        self.show("history", "--volume", self.volume)
        self.show("tag", "add", ids[self.first], "--tag", "sea", "--tag", LABEL, "--favorite")
        self.show("tag", "merge", ids[self.first], "--rename", "sea", "coast", count=2)
        batch = self.data("tag", "add", ids[self.first], "--tag", "x", "--apply")["batch"]
        self.show("tag", "undo", batch, "--apply", count=2)
        self.show("tag", "release", ids[self.first], "--preview", count=2)
        release = ("tag", "release", ids[self.first], "--earlier")
        text = self.show(*release, code=2)
        self.assertIn("\nTo take back the holds of this clip:\n  pyvidsort tag add ", text)
        self.show("tag", "accept-loss", "no" + ODD, code=2, named=False)
        self.show("inspect", ids[self.first], "--evidence", named=False)
        self.show("inspect", ids[self.broken], "--evidence", named=False)
        self.show("reference", ids[self.first], "--at", "1")
        self.show("cache", "prune", named=False)
        self.show("cache", "prune", "--unused-frames", named=False)
        self.show("review", count=4)
        self.show("review", "--volume", self.volume, "--list", "--goal", "1", count=2)
        self.show("find", "--path", self.first, "--save-as", LABEL, count=2)
        self.assertIn(LABEL_SHOWN, self.show("collection", "list", named=False))
        self.show("collection", "rename", LABEL, "nights", "--apply", named=False)
        self.show("collection", "delete", "none" + ODD, code=2)
        self.show("collection", "delete", "nights", "--apply", named=False)

    def exchanged(self):
        uid = self.ids()[self.first]
        range_words = ("--in", "1", "--out", "2", "--name", LABEL)
        self.show("tag", "add", uid, *range_words, "--apply")
        for command, operation in (
            ("tags", "export"),
            ("decisions", "export"),
            ("export", "selects"),
        ):
            target = self.base / f"{command}{ODD}.json"
            self.show(command, operation, "--output", target, "--format", "json")
        self.show("tags", "import", self.base / f"tags{ODD}.json", "--merge", "keep-local")
        self.show("decisions", "import", self.base / f"decisions{ODD}.json")
        self.show("decisions", "import", self.base / f"gone{ODD}.json", code=2)
        self.show("tags", "inspect", uid, named=False)
        data = {"applied": False, "output": str(self.base / ODD), "required_bytes": 1}
        data.update(streams=["h264"], keywords=[ODD], ranges_omitted=0)
        with patch.object(exchange, "execute", return_value=data):
            self.show("tags", "embed", uid, "--output", "new.mp4", "--preview", count=2)

    def models(self):
        uid = self.ids()[self.held]
        text = self.show("suggest-tags", "--model", MODEL, named=False)
        self.assertIn("\nIf the clips are already marked Keep, connect ", text)
        self.run_command("decide", uid, "--keep")
        self.show("suggest-tags", "--model", MODEL + ODD, code=2, named=False)
        details = {"model": MODEL, "digest": "a" * 64, "fits": True, "model_bytes": 1}
        runtime = SimpleNamespace(
            inspect=lambda *args: details,
            verify_identity=lambda *args: None,
            check_memory=lambda *args: None,
            predict=lambda *args: {"boat" + LABEL: "subjects", "coast": "setting"},
            monitor=lambda *args: None,
        )
        pictures = [("lrf", 1.5, b"a"), ("lrf", 4, b"b")]
        with (
            patch.object(local_model, "local") as local,
            patch.object(suggestions, "images", return_value=pictures),
        ):
            local.return_value.__enter__.return_value = runtime
            self.show("suggest-tags", "--model", MODEL, "--clip", uid, "--apply", named=False)
        rows = {row["label"]: row["id"] for row in self.data("suggestions", "list")["proposals"]}
        one, two = rows.values()
        self.show("suggestions", "list", count=2)
        self.show("suggestions", "accept", one, "--apply")
        self.show("suggestions", "rename", two, "--as", "beach", "--apply")
        self.show("suggestions", "dismiss", two, "--preview", code=2, named=False)
        self.show("suggestions", "undo", "none" + ODD, code=2, named=False)
        self.show("suggestions", "clear", "--volume", self.volume, named=False)

    def copies(self):
        self.run_command("decide", self.ids()[self.first], "--keep", "--favorite")
        target = self.base / ("copy" + ODD)
        target.mkdir()
        self.show("archive", "--favorite", "--dest", target, "--preview", count=2)
        self.show("archive", "--favorite", "--dest", target, "--apply", count=3)
        self.show("organize", self.root, self.base / ("sorted" + ODD), "--apply", count=6)
        job = self.base / f"job{ODD}.json"
        roots = [{"name": "Batch" + ODD, "path": "batch"}]
        (self.base / "batch").mkdir()
        (self.base / "batch" / f"d{ODD}.LRF").write_bytes(b"alone")
        job.write_text(json.dumps({"schema": 1, "roots": roots, "stages": ["scan", "exact"]}))
        self.show("batch", "run", job)
        self.show("batch", "status", job)
        self.show("batch", "run", self.base / ("gone" + ODD), code=2)
        shutil.rmtree(self.base / "batch")
        self.run_command("catalog", "retire", "--volume", "Batch" + ODD, "--apply")

    def cleanup(self):
        volume, ids = ("--volume", self.volume), self.ids()
        self.run_command("decide", ids[self.first], "--undecided", "--no-favorite")
        self.run_command("decide", ids[self.copy], "--reject")
        plan = self.home / f"plan{ODD}.json"
        result = dict.fromkeys(("analyzed", "reused", "ranked"), 0)
        for key in ("queue", "errors", "warnings", "skipped", "excluded"):
            result[key] = []
        result.update(volume=self.volume, complete=True, potential_bytes=0, version_bytes=0)
        ranking = SimpleNamespace(analyze=lambda *args, **options: dict(result))
        with patch.dict(sys.modules, {"pyvidsort.ranking": ranking}):
            self.show("plan", *volume, named=False)
        self.show("plan", *volume, "--out", plan, count=3)
        self.show("plan", "show", plan, count=3)
        self.show("quarantine", "--plan", plan, "--apply", count=1)
        (entry,) = self.data("restore", *volume)["entries"]
        self.show("restore", *volume)
        self.show("restore", *volume, "--history", count=2)
        self.show("purge", *volume, count=2)
        self.show("purge", *volume, entry["id"], "--preview", count=3)
        self.show("restore", *volume, entry["id"], "--apply", count=2)

    def pages(self):
        with patch.object(web.Server, "handle_request", side_effect=KeyboardInterrupt):
            self.show("web", "--library", "--volume", self.volume, named=False)
        self.show("web", "--library", "--volume", "gone" + ODD, code=2, named=False)

    def other_volumes(self):
        other, name = self.base / ("other" + ODD), "Other" + ODD
        other.mkdir()
        shutil.copyfile(self.clip, other / self.first)
        shutil.copyfile(self.clip, other / self.held)
        self.run_command("scan", other, "--volume", name)
        pair = ("--volume", self.volume, "--keeper-volume", name)
        text = self.show("duplicates", *pair, count=9)
        for start in (
            f"Keep ['Other{SHOWN}'] ",
            f"  Identical: ['Trip{SHOWN}'] ",
            f"  Also retained ['Other{SHOWN}'] ",
            f"Read-only estimate for ['Trip{SHOWN}'] only. ",
            f"['Other{SHOWN}'] 0 excluded",
            f"Videos on ['Trip{SHOWN}'] with an identical copy on ['Other{SHOWN}']: ",
        ):
            self.assertIn("\n" + start, "\n" + text)
        self.show("catalog", "retire", "--volume", name, "--preview", code=1, count=3)
        shutil.rmtree(other)
        self.show("catalog", "retire", "--volume", name, "--apply", count=2)
        # The rest of the run must find the first volume only.


class SafeText(Terminal):
    """Places that a normal run of a command does not reach, and the rules of the helper."""

    def test_readable_names_stay_as_they_are(self):
        for name in (
            "Été à Nîmes.mp4",
            "日本 🎬 ❤️.mp4",
            'it\'s a "clip" \\ $HOME.mp4',
            "e\u0301.mp4",
        ):
            self.assertEqual(wording.safe(name), name)
        self.assertEqual(wording.safe(ODD), f"'{SHOWN}'")
        self.assertEqual(wording.safe("a\udcff.mp4"), "'a\\udcff.mp4'")
        lines = commands.Lines("one", ODD)
        self.assertEqual(wording.safe(lines), f"one\n'{SHOWN}'")

    def test_json_lines_keep_their_values(self):
        for value in ({"é": ODD}, ["a\udcff", "\U000e0001", 1, None], {"path": "日本 🎬"}):
            for indent in (None, 2):
                text = wording.record(value, indent=indent)
                self.assertEqual(raw(text), [])
                self.assertEqual(json.loads(text), value)
        self.assertEqual(wording.record({"path": "日本 🎬"}), '{"path": "日本 🎬"}')
        self.assertNotIn("\n", wording.record({"path": ODD}))

    def test_refused_words_of_the_command_line(self):
        for words in (["scan", "a", ODD], ["cache", ODD], [ODD]):
            with self.subTest(words=words), contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as stop:
                    cli.main(words)
                self.assertEqual(stop.exception.code, 2)
                # Python 3.14 can color its own words here.
                self.assert_safe(re.sub(r"\x1b\[[0-9;]*m", "", err.getvalue()))
                self.assertIn("\\x9b2J", err.getvalue())

    def test_errors_warnings_and_reasons(self):
        data = {
            "errors": [{"path": ODD, "error": "Failed " + ODD}, {"error": ODD}],
            "warnings": [ODD, commands.Lines("To go on:", "  pyvidsort find")],
        }
        text = self.display(["suggest-tags", "--model", MODEL], {**data, "skipped": "no"})
        self.assertIn(f"\n'{SHOWN}' 'Failed {SHOWN}'\n'{SHOWN}'\n", text)
        self.assertIn("\nTo go on:\n  pyvidsort find\n", text)
        text = self.display(["suggest-tags", "--model", MODEL], {"errors": [], "skipped": ODD})
        self.assertTrue(text.endswith(f"\n'{SHOWN}'\n"), text)
        with patch.object(cli, "run", side_effect=ValueError("Failed " + ODD)):
            _, err, _ = self.run_command("find", code=2)
        self.assertEqual(err, f"Error: 'Failed {SHOWN}'\n")
        lines = commands.Lines("Failed. To go on:", "  pyvidsort find")
        with patch.object(cli, "run", side_effect=ValueError(lines)):
            _, err, _ = self.run_command("find", code=2)
        self.assertEqual(err, f"Error: {lines}\n")
        self.assertIsInstance(flush.explain(ValueError(lines), self.home), commands.Lines)

    def test_json_report_keeps_the_raw_text(self):
        with patch.object(cli, "run", side_effect=ValueError("Failed " + ODD)):
            out, _, _ = self.run_command("find", "--json", code=2)
        self.assertEqual(json.loads(out)["errors"], [{"error": "Failed " + ODD}])

    def test_reasons_of_a_damaged_catalog(self):
        base = {"volume": "Trip", "allocation": "", "excluded": {}, "exclusions": {}}
        item = {"path": ODD, "reasons": [ODD]}
        copies = [{"excluded": [item, item], "identical": []}]
        data = {**base, "groups": [], "logical_potential_bytes": 0, "excluded_copies": copies}
        text = self.display(["duplicates", "--volume", "Trip"], data)
        self.assertIn(f"Keep '{SHOWN}' (excluded: '{SHOWN}')", text)
        _, out, _, _ = self.capture(evidence.display, {"score": None, "reason": ODD})
        self.assertEqual(out, f"Unscored · '{SHOWN}'\n")
        keys = ("free_bytes", "goal_bytes", "verified_bytes", "review_bytes")
        data = {**dict.fromkeys(keys, 0), "queue": [], "shortfall": "", "excluded": {ODD: [ODD]}}
        data["excluded_not_compared"] = 0
        _, out, _, _ = self.capture(priority.display, data)
        self.assert_safe(out)
        self.assertIn(f"Excluded '{SHOWN}' '{SHOWN}'\n", out)

    def test_reports_about_skipped_clips(self):
        metrics = {"cpu_seconds": 0, "elapsed_seconds": 0, "sampled_frames": 0}
        empty = {"analyzed": 0, "reused": 0, "sources": {}, "metrics": metrics}
        found = {"skipped": {ODD: "why"}, "fallbacks": {ODD: "why"}}
        data = {**empty, **found, "matches": [], "matches_bytes": 0, "holds": [], "holds_bytes": 0}
        data["unmatched"] = {ODD: [[0, 1]]}
        text = self.display(["redundancy", "--volume", "Trip"], data)
        for start in ("Skipped: ", "Using original: ", "  Outside reported matches · "):
            self.assertIn(f"\n{start}'{SHOWN}' ", text)
        data = {**empty, **found, "scored": 0, "flagged": 0, "recording_issues": {ODD: ODD}}
        text = self.display(["quality", "--volume", "Trip"], {**data, "clips": []})
        for start in ("Skipped: ", "Using original: ", "Unscored: "):
            self.assertIn(f"\n{start}'{SHOWN}' — ", text)
        checks = {"checked_clips": 1, "candidate_clips": 1, "sampled_seconds": 1}
        checks.update(reused_clips=0, rate_hz=4, fallbacks={ODD: "why"})
        data = {**empty, **found, "eligible": 0, "insufficient": [], "edit_checks": checks}
        data.update(preview_review_bytes=0, weak_pairs=[], pairs=[])
        text = self.display(["duplicates", "--volume", "Trip", "--similar"], data)
        self.assertIn(f"\n  Used original for edit check of '{SHOWN}' (why)", text)
        self.assertIn(f"\n  Used original for '{SHOWN}': why", text)

    def test_interactive_review(self):
        args = cli.parser().parse_args(["review", "--interactive"])
        errors = [{"path": ODD, "error": ODD}, {"error": ODD}]
        result = {"errors": errors, "warnings": [ODD], "items": []}
        _, _, err, _ = self.capture(library_cli.interactive, args, cli.parser, lambda args: result)
        self.assert_safe(err)
        self.assertEqual(err.count(SHOWN), 4)

    def test_damaged_journal_entry(self):
        item = dict.fromkeys(("path", "bytes"))
        item.update(id="entry-1", state=ODD, old_path="unknown", folder=ODD, files=[ODD])
        item.update(events=[{"created_utc": ODD, "state": ODD}], protections=[], in_quarantine=[])
        item["blocked"] = [commands.Lines("Restore it first:", "  pyvidsort restore")]
        session = SimpleNamespace(root={"name": ODD}, home=self.home)
        _, out, _, _ = self.capture(retire.show, session, item)
        self.assert_safe(out)
        self.assertIn(f"\n  Last state: '{SHOWN}'\n  '{SHOWN}' UTC · '{SHOWN}'\n", out)
        self.assertIn("Restore it first:\n  pyvidsort restore", out)

    def test_marks_and_partners(self):
        side = {"path": ODD, "range": [0, 1]}
        mark = {**side, "choice": "x" + ODD, "set_utc": ODD, "references": [side]}
        for path, count in ((ODD, 4), (None, 2)):
            text = marks.told({**mark, "path": path})
            self.assert_safe(text)
            self.assertEqual(text.lower().count(SHOWN.lower()), count)
        self.home.mkdir()
        with (
            patch.object(marks, "Decisions"),
            patch.object(marks, "find", return_value=({"choice": "", "revision": 2}, None)),
            self.assertRaises(ValueError) as caught,
        ):
            marks.release(None, self.home, None, "abc")
        self.assertRegex(
            wording.safe(caught.exception.args[0]), r"undo this:\n  pyvidsort tag undo "
        )
        entry = {"id": "two", "master_id": "one", "state": "quarantined", "path": ODD}
        journal = SimpleNamespace(records=lambda: [{**entry, "id": "one", "master_id": ""}, entry])
        session = SimpleNamespace(root={"name": "Trip"}, home=self.home)
        with patch.object(retire, "moved", return_value=False):
            (text,) = retire.check_partner(session, journal, {"archive": "vault/one"})
        self.assert_safe(wording.safe(text))
        self.assertRegex(wording.safe(text), r"Restore it first:\n  pyvidsort restore ")

    def test_organize(self):
        self.root.mkdir()
        target = self.base / ("copy" + ODD)
        words = ("organize", self.root, target, "--by", "format")
        name = f"a{ODD}.mp4"

        def show(*options, code=0, count=2, patches=()):
            with contextlib.ExitStack() as stack:
                for change in patches:
                    stack.enter_context(change)
                text = "\n".join(self.run_command(*words, *options, code=code))
            self.assert_safe(text)
            self.assertGreaterEqual(text.count(SHOWN), count, text)
            return text

        show(count=1)
        clip, copy = self.root / name, target / "mp4" / name
        clip.write_bytes(b"clip")
        self.assertIn("Would copy '", show(count=4))
        times = os.stat(clip).st_atime_ns, os.stat(clip).st_mtime_ns
        lost = OSError(95, "not supported")
        lost.errno = next(iter(organize.UNSUPPORTED))
        text = show("--apply", patches=[patch.object(shutil, "copystat", side_effect=lost)])
        self.assertIn("' has the file date of '", text)
        self.assertIn("Would compare '", show(count=4))
        os.utime(clip, (1, 1))
        text = show("--apply", count=6)
        self.assertIn("Skipping existing '", text)
        self.assertIn("The file date of '", text)
        os.utime(clip, ns=times)
        with patch("pyvidsort.duplicates.identical", side_effect=OSError(5, "broken")):
            show("--apply", code=1)
        for side in (0, 1):

            def damaged(*clips, side=side):
                error = OSError(5, "broken")
                error.clip = clips[side]
                raise error

            with patch("pyvidsort.duplicates.identical", side_effect=damaged):
                self.assertIn("' exists but could not be", show("--apply", code=1, count=5))
        copy.write_bytes(b"other")
        self.assertIn("Compare it with '", show("--apply", code=1, count=4))
        copy.unlink()
        os.link(clip, copy)
        self.assertIn("Deleting it or '", show("--apply", code=1, count=4))
        copy.unlink()
        hidden = self.root / ("._" + name)
        hidden.write_bytes(b"a real clip")
        self.assertIn(" together with '", show(code=1, count=4))
        hidden.unlink()
        # An unreadable helper beside the target, and a clip that is gone.
        beside = copy.with_name("._" + name)
        beside.write_bytes(b"x")
        with patch.object(organize, "is_helper", side_effect=lambda p, f=None: self.fail_for(p)):
            self.assertIn("' could not be read (", show(code=1))
        beside.unlink()
        with patch.object(organize, "find_clips", return_value=([clip.with_name(ODD)], 0)):
            self.assertIn("Not copied. '", show(code=1))
        with patch.object(organize, "copy_file", side_effect=OSError("changed")):
            self.assertIn("It stopped at clip 1 of 1, '", show("--apply", code=2))
        error = OSError(f"{ODD}")
        with patch.object(organize, "copy_file", side_effect=error):
            show("--apply", code=2)

    @staticmethod
    def fail_for(path):
        if os.path.basename(path).startswith("._"):
            raise OSError(5, "broken")
        return False

    def test_errors_of_organize_name_the_file(self):
        folder = self.base / ODD
        folder.mkdir()
        partial, target = folder / "part", folder / "clip.mp4"
        partial.touch()
        target.touch()
        with (
            patch("os.link", side_effect=PermissionError(1, "no links")),
            self.assertRaises(FileExistsError) as caught,
        ):
            organize.publish(partial, target)
        self.assert_safe(str(caught.exception))
        self.assertIn(f"{SHOWN}/clip.mp4' appeared", str(caught.exception))
        with closing(organize.HeldFolder(folder, "source")) as held:
            folder.rename(self.base / "away")
            with self.assertRaises(OSError) as caught:
                held.check()
        self.assertIn(f"{SHOWN}' was disconnected", str(caught.exception))
        folder.mkdir()
        target.write_bytes(b"clip")

        def grow(original, copy):
            copy.write(original.read() + b"more")

        destination = SimpleNamespace(make=lambda path: path.mkdir())
        with (
            patch.object(shutil, "copyfileobj", side_effect=grow),
            self.assertRaises(OSError) as caught,
        ):
            organize.copy_file(target, self.base / "copy" / "clip.mp4", destination, lambda: None)
        self.assertIn(f"{SHOWN}/clip.mp4' changed", str(caught.exception))

    @unittest.skipUnless(sys.platform == "linux", "Only Linux keeps such a name")
    def test_name_that_is_no_text(self):
        self.root.mkdir()
        clip = os.path.join(os.fsencode(self.root), b"a\xff.mp4")
        with open(clip, "wb") as file:
            file.write(b"clip")
        text = "".join(self.run_command("organize", self.root, self.base / "copy")[:2])
        self.assertIn("a\\udcff.mp4'", text)
        self.assert_safe(text)
        for words in (("scan", self.root), ("find",)):
            _, out, err, _ = self.capture(
                cli.main, [*map(str, words), "--work-dir", str(self.home)]
            )
            self.assert_safe(out + err)

    def test_tooltips_of_the_review_page(self):
        text = (Path(web.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        titles = re.findall(r"\.title\s*=\s*([^;]*\.path\b[^;]*);", text)
        self.assertEqual(len(titles), 4)
        self.assertEqual([title for title in titles if "visibleText(" not in title], [])


if __name__ == "__main__":
    unittest.main()
