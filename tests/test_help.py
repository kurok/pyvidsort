"""Every option and argument of every command says what it does."""

import argparse
import ast
import io
import json
import os
import re
import sqlite3
import sys
import unittest
from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pyvidsort import cli, exchange, library_web, priority, suggestions, workspace

SOURCE = Path(cli.__file__).parent
# What a person must know before using the option, because it deletes, leaves out, writes or permits.
WARNINGS = {
    "scan --cache-mib": "deleted",
    "scan --exclude": "leave the list",
    "scan --no-recursive": "leave the list",
    "scan --force": "clear",
    "scan --confirm-root": "leave the list",
    "cache --max-mib": "deletes all",
    "cache --apply": "delete",
    "duplicates --backup": "leave out",
    "duplicates --skip-excluded": "do not read",
    "review --backup": "leave out",
    "review --output": "file",
    "find --exclude-tag": "leave out",
    "decide --acknowledge-unique": "only copy",
    "batch --resume": "discards",
    "batch --report": "write",
    "tags --output": "new file",
    "tags --adjacent": "on its drive",
    "plan --out": "new file",
    "quarantine --apply": "move",
    "restore --apply": "edited copy moves to quarantine",
    "purge --apply": "for good",
    "web --allow-cleanup": "cut",
    "web --allow-purge": "for good",
    "archive --apply": "nothing is copied",
    "archive --clip": "choice Keep",
    "archive --volume": "replaces the volume saved",
    "decide --volume": "replaces the volume saved",
    "tag --volume": "replaces the volume saved",
    "tags --volume": "replaces the volume saved",
    "decisions --volume": "replaces the volume saved",
    "export --volume": "replaces the volume saved",
    "decide --preview": "saved at once",
    "tag --preview": "saved at once",
    "find --min-duration": "left out",
    "find --since": "left out",
    "quarantine --approve": "--approved-revision",
    "organize --apply": "copy",
}
# The value of these defaults is not compared with the code. The help of the MLX options and of
# --auto-policy uses the constant that the code uses.
UNCHECKED = {
    "scan --volume",
    "reference --at",
    "tags --merge",
    "suggest-tags --auto-policy",
    "suggest-tags --mlx-python",
    "suggest-tags --mlx-model-dir",
    "suggest-tags --mlx-review-dir",
}
# They have the same code, which makes the budget of the job.
LIMITED = (
    "scan",
    "analyze",
    "duplicates",
    "compare",
    "reference",
    "inspect",
    "quality",
    "redundancy",
    "rank",
    "plan",
    "web",
)


def commands(parser, *words):
    """Yield each command and subcommand with its parser. The first one has no words."""
    yield words, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from commands(child, *words, name)


def arguments(parser):
    """Yield the full name and the action of each option and positional argument."""
    for words, command in commands(parser):
        for action in command._actions:
            if not isinstance(action, argparse._SubParsersAction):
                for name in action.option_strings or [action.dest]:
                    yield " ".join([*words, name]), action


def missing(parser):
    return [
        name
        for name, action in arguments(parser)
        if action.help in (None, argparse.SUPPRESS) or not action.help.strip()
    ]


def names(text, value):
    """Say whether a text names exactly this value as the default, not only a part of a number."""
    value = re.escape(str(value))
    return bool(
        re.search(rf"(?<![\w.-])(default {value}(?![\w.-]*\w)|{value}, the default\b)", text)
    )


class Seen(Exception):
    """Stops a command as soon as the value of its default is known."""


class HelpTests(unittest.TestCase):
    def setUp(self):
        self.parser = cli.parser()
        self.texts = {name: action.help for name, action in arguments(self.parser)}

    def test_every_argument_has_a_help_text(self):
        self.assertGreater(len(self.texts), 400)
        self.assertEqual(missing(self.parser), [])

    def test_the_check_finds_an_argument_without_a_help_text(self):
        parser = argparse.ArgumentParser()
        child = parser.add_subparsers().add_parser("outer").add_subparsers().add_parser("inner")
        child.add_argument("place")
        child.add_argument("--quiet", help=" ")
        child.add_argument("--secret", help=argparse.SUPPRESS)
        child.add_argument("--good", help="says something")
        expected = ["outer inner place", "outer inner --quiet", "outer inner --secret"]
        self.assertEqual(missing(parser), expected)

    def test_help_works_for_every_command(self):
        found = list(commands(self.parser))
        self.assertGreater(len(found), 30)
        for words, command in found:
            with self.subTest(command=words), redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(SystemExit) as stop:
                    cli.main([*words, "--help"])
                self.assertEqual(stop.exception.code, 0)
                text = re.sub(r"\x1b\[[0-9;]*m", "", out.getvalue())
                self.assertNotIn("%", text)
                for action in command._actions:
                    for name in action.option_strings:
                        self.assertIn(name, text)

    def test_a_help_text_names_the_default_of_the_parser(self):
        for name, action in arguments(self.parser):
            value = action.default
            if type(value) not in (int, float, str) or value in ("", argparse.SUPPRESS):
                continue
            if name == "plan --goal":
                self.assertEqual(value, "0")
                value = "no goal"
            with self.subTest(argument=name):
                self.assertTrue(names(action.help, value), action.help)

    def test_a_part_of_a_number_is_not_the_default(self):
        wrong = "default 100", "default 1.5", "1 to 3, default 2", "default 1-3", "11, the default"
        for text in wrong:
            self.assertFalse(names(text, 1), text)
        for text in ("default 1", "default 1. More", "(default 1)", "Only 1, the default, is"):
            self.assertTrue(names(text, 1), text)

    def test_a_help_text_names_the_default_that_a_command_sets(self):
        """Run each command without the option, and compare the value that its code then uses."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        clips = base / "clips"
        clips.mkdir()
        for name, size in (("a.mp4", 100), ("b.mp4", 100), ("c.mp4", 200)):
            (clips / name).write_bytes(b"x" * size)
        checked = set()

        def call(*words):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                args = cli.parser().parse_args([*words, "--work-dir", str(base / "work")])
                return cli.run(args)

        def seen(owner, function, *words):
            """Return the arguments of the first call of a function."""
            stopped = patch.object(owner, function, side_effect=Seen)
            with stopped as found, self.assertRaises(Seen):
                call(*words)
            return found.call_args

        def check(name, value, form="default {}"):
            checked.add(name)
            with self.subTest(argument=name, value=value):
                text = self.texts[name]
                if form != "default {}":
                    self.assertIn(form.format(value), text)
                else:
                    self.assertTrue(names(text, value), text)

        def limit(value):
            return "no limit" if value is None else value

        def size(value):
            return "no limit" if value is None else f"{value / 2**30:g} GiB"

        volume = ("--volume", "Demo")
        call("scan", str(clips), *volume)
        more = {
            "compare": ("a.mp4", "b.mp4", "--overlap", *volume),
            "reference": ("ID",),
            "inspect": ("ID", "--evidence"),
            "scan": (str(clips), *volume),
        }
        for command in LIMITED:
            # The budget gets the folder, the bytes, the seconds, the free space and the duty.
            used = seen(cli, "Budget", command, *more.get(command, volume)).args
            check(f"{command} --max-bytes", size(used[1]))
            check(f"{command} --max-seconds", limit(used[2]))
        model = ("--model", "gemma3:4b", *volume, "--preview")
        used = seen(suggestions, "Budget", "suggest-tags", *model).args
        check("suggest-tags --max-bytes", size(used[1]))

        used = seen(priority, "Budget", "review", "--list", *volume)
        check("review --max-bytes", size(used.args[1]))
        check("review --max-seconds", limit(used.args[2]))
        check("review --duty", used.kwargs["duty"])
        self.assertEqual(call("review", "--list", *volume)["goal_bytes"], 0)
        check("review --goal", "no goal")
        check("review --evidence", self.evidence(call, base / "work", volume))

        used = seen(cli, "similar", "duplicates", "--similar", *volume)
        check("duplicates --samples", used.kwargs["samples"])
        for command, kind in (("tags", "export"), ("decisions", "export"), ("export", "selects")):
            output = ("--output", str(base / command))
            used = seen(exchange, "dump", command, kind, *volume, *output)
            check(f"{command} --format", used.args[2])

        # The page for a storage goal sets its own limit.
        args = cli.parser().parse_args(["web", *volume])
        session = SimpleNamespace(root={"complete": 1, "name": "Demo"})
        workspace.configure_library(session, args)
        body = {"action": "storage", "goal": "1GiB", "evidence": "auto"}
        page = SimpleNamespace(session=session, home=base)
        stopped = patch.object(library_web.priority, "run", side_effect=Seen)
        with stopped as found, self.assertRaises(Seen):
            library_web.Library.storage(page, None, None, body)
        used = found.call_args.args[3]
        check("web --max-seconds", used.max_seconds, ", but {} for a list for a storage goal")

        for name, action in arguments(self.parser):
            if name.endswith("--work-dir"):
                check(name, "PYVIDSORT_HOME or ~/.pyvidsort")
        with patch.dict(os.environ, {"PYVIDSORT_HOME": "/elsewhere"}):
            self.assertEqual(cli.parser().parse_args(["doctor"]).work_dir, Path("/elsewhere"))
            del os.environ["PYVIDSORT_HOME"]
            self.assertEqual(cli.parser().parse_args(["doctor"]).work_dir, Path("~/.pyvidsort"))

        # A new option with a late default must come into this test, or into the list above.
        late = {
            name
            for name, action in arguments(self.parser)
            if action.nargs != 0
            and (action.default is None or name.endswith("--work-dir"))
            and "default" in action.help
        }
        self.assertEqual(late, checked | UNCHECKED)

    def evidence(self, call, home, volume):
        """Return the mode of --evidence that does the same steps as a run without the option."""
        metadata = {"duration": "10", "streams": [{"codec_type": "video"}]}
        with closing(sqlite3.connect(home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE clips SET metadata=?", (json.dumps(metadata),))

        def steps(*words):
            found = []
            for goal in ("1B", "1TiB"):
                empty = {"pairs": [], "errors": [], "warnings": []}
                quality = SimpleNamespace(quality=Mock(return_value=empty))
                similar = patch.object(priority.visual, "similar", return_value=empty)
                queue = patch.object(priority.evidence, "for_queue", return_value=[])
                modules = patch.dict(sys.modules, {"pyvidsort.quality": quality})
                with similar as similar, queue, modules:
                    call("review", "--list", "--goal", goal, *volume, *words)
                found.append((similar.called, quality.quality.called))
            return found

        modes = {mode: steps("--evidence", mode) for mode in ("auto", "exact", "visual", "all")}
        self.assertEqual(len({str(found) for found in modes.values()}), 4, modes)
        usual = steps()
        return next(mode for mode, found in modes.items() if found == usual)

    def test_an_option_with_an_effect_on_files_or_the_list_says_so(self):
        for name, text in WARNINGS.items():
            with self.subTest(argument=name):
                self.assertIn(text, self.texts[name])

    def test_a_shared_text_is_written_once(self):
        texts = Counter(
            node.value
            for path in SOURCE.glob("*.py")
            for call in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(call, ast.Call)
            for keyword in call.keywords
            if keyword.arg == "help"
            for node in ast.walk(keyword.value)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            # Shorter ones only join the parts of a text.
            if len(node.value) > 25
        )
        self.assertGreater(len(texts), 100)
        self.assertEqual([text for text, number in texts.items() if number > 1], [])


if __name__ == "__main__":
    unittest.main()
