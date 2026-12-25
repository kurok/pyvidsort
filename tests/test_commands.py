"""Commands that the program prints for a person to copy."""

import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort.cli import parser
from pyvidsort.commands import command, exact, hide, naming, option, place, shell, work_dir

# With the setting of the last one, zsh also replaces =ls after an equals sign or a colon.
SHELLS = (
    ("sh", "-c", ""),
    ("zsh", "-fc", ""),
    ("zsh", "-fc", "setopt magic_equal_subst; "),
)


PACKAGE = Path(__file__).parents[1] / "pyvidsort"
NAMES = sorted(parser()._subparsers._group_actions[0].choices, key=len, reverse=True)
PRINTED = re.compile(rf"\bpyvidsort (?:{'|'.join(NAMES)})(?![\w-]|\.\w)")
# This names a running program and is no command to copy.
RUNNING = "If pyvidsort web is running"


def without_work_dir(text):
    """Return the printed commands of a text that do not name the work folder."""
    text = text.replace(RUNNING, "")
    found = [text[m.start() :] for m in PRINTED.finditer(text)]
    ends = [PRINTED.search(rest, 1) for rest in found]
    found = [rest[: end and end.start()].partition("\n")[0] for rest, end in zip(found, ends)]
    return [command for command in found if "--work-dir" not in command]


def read_by_shells(command):
    """Return the words that each installed shell passes to the program."""
    result = {}
    for name, flag, setting in SHELLS:
        if shutil.which(name):
            script = setting + "pyvidsort() { printf '%s\\0' \"$@\"; }; " + command
            run = subprocess.run([name, flag, script], capture_output=True, check=False)
            result[name + setting] = (run.stdout.decode().split("\0")[:-1], run.stderr)
    return result


class CommandTests(unittest.TestCase):
    def test_place_names_every_work_folder_but_the_usual_one(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve() / "a b"
            with patch.dict(os.environ, {"PYVIDSORT_HOME": str(home)}):
                self.assertEqual(place(home), [])
                self.assertEqual(place(home / "x"), ["--work-dir", str(home / "x")])
            with patch.dict(os.environ, {"HOME": folder}):
                os.environ.pop("PYVIDSORT_HOME", None)
                self.assertEqual(place(Path(folder) / ".pyvidsort"), [])
                self.assertEqual(place(home), ["--work-dir", str(home)])

    def test_no_place_writes_a_command_by_itself(self):
        """Only command() and exact() know the work folder. Use them for each printed command."""
        found = []
        for path in sorted(PACKAGE.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            texts = {
                id(node.value)
                for node in ast.walk(tree)
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.List) and node.elts and path.name != "commands.py":
                    first = node.elts[0]
                    if isinstance(first, ast.Constant) and first.value == "pyvidsort":
                        found.append(f"{path.name}:{node.lineno}")
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                # These only look at the start of a command.
                known = node.value.endswith(("pyvidsort purge ", "pyvidsort tags import"))
                if id(node) in texts or known:
                    continue
                if PRINTED.search(node.value.replace(RUNNING, "")):
                    found.append(f"{path.name}:{node.lineno}")
        for path in sorted((PACKAGE / "static").iterdir()):
            found += [path.name for _ in PRINTED.finditer(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])

    def test_a_run_names_the_folder_in_every_command_only_if_it_was_given(self):
        def printed(*options):
            with naming(parser().parse_args(["find", *options])):
                self.assertEqual(place(Path("/elsewhere")), place())
                return command("tag", "undo", "x"), exact("collection", "rename", "--", "-a", "-b")

        short = "pyvidsort tag undo x", "pyvidsort collection rename -- -a -b"
        folder = f"--work-dir '{Path.cwd() / '=a b'}'"
        named = f"pyvidsort tag undo x {folder}", f"pyvidsort collection rename {folder} -- -a -b"
        self.assertEqual(printed(), short)
        self.assertEqual(printed("--work-dir", "=a b"), named)
        self.assertEqual(printed("--work-dir", "=a b", "--redact"), short)
        with patch.dict(os.environ, {"PYVIDSORT_HOME": "=a b"}):
            self.assertEqual(printed(), short)
            self.assertEqual(printed("--work-dir", "=a b"), named)
        # A stage of a batch always gets the folder. Only the outer command tells who gave it.
        with naming(parser().parse_args(["find"])):
            self.assertEqual(printed("--work-dir", "=a b"), short)
        self.assertEqual(command("find"), "pyvidsort find")

    def test_a_hidden_folder_stays_in_a_command(self):
        for folder, home in (
            ("/a/b", "/a/b"),
            ("/a/b c", "/a/b c"),
            ("/a/b", "/x y/a/b/it's/a/b"),
            ("/a/b", "/x/a/b"),
        ):
            line = shell(["pyvidsort", "find", "--work-dir", home, "--path", "a"])
            text, shown = f"{folder}/x is lost. {line}", f"the folder/x is lost. {line}"
            with self.subTest(folder=folder, home=home):
                self.assertEqual(hide(text, folder, "the folder"), shown)
                sent = hide(json.dumps(text), folder, "the folder")
                self.assertEqual(json.loads(sent), shown)

    def test_every_shell_reads_the_same_words(self):
        special = 'it\'s "x" $HOME `ls` a\\b * ~ a=~ !1 # {a,b} a;b & a^b %1 \u65c5 a=b --tag=-b'
        equals = "= =it's =ls ==ls a==ls a:=ls a=b:=ls --tag==ls"
        words = ["", "a b", *special.split(), *equals.split()]
        command = shell(["pyvidsort", *words])
        self.assertEqual(shlex.split(command), ["pyvidsort", *words])
        read = read_by_shells(command)
        self.assertIn("sh", read)
        for name, result in read.items():
            self.assertEqual(result, (words, b""), name)

    def test_only_words_that_need_quotes_get_them(self):
        words = ["pyvidsort", "find", "--tag=-wide", "a=b", "=ls", "a==ls", "a:=ls", "a b"]
        self.assertEqual(shell(words), "pyvidsort find --tag=-wide a=b '=ls' 'a==ls' 'a:=ls' 'a b'")

    def test_a_word_that_is_not_safe_to_print_gives_no_command(self):
        for word in ("a\x1b[31m", "a\nb", "a\x7f", "a\u202eb", "a\udcff"):
            self.assertIsNone(shell(["pyvidsort", word]), ascii(word))

    def test_a_value_with_a_dash_stays_with_its_option(self):
        self.assertEqual(option("--tag", "wide"), ["--tag", "wide"])
        self.assertEqual(option("--tag", "-wide"), ["--tag=-wide"])

    def test_the_work_folder_is_complete_and_only_there_if_given(self):
        def words(*options):
            return work_dir(parser().parse_args(["find", *options]))

        self.assertEqual(words(), [])
        self.assertEqual(words("--work-dir", "a b"), ["--work-dir", str(Path.cwd() / "a b")])
        self.assertEqual(words("--work-dir=-b"), ["--work-dir", str(Path.cwd() / "-b")])
        home = str(Path.home().resolve() / "x")
        self.assertEqual(words("--work-dir", "~/x"), ["--work-dir", home])
        # Also if it is the usual folder. The person can copy the command to another terminal.
        usual = os.getenv("PYVIDSORT_HOME", "~/.pyvidsort")
        self.assertEqual(len(words("--work-dir", usual)), 2)


if __name__ == "__main__":
    unittest.main()
