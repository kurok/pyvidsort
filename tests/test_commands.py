"""Commands that the program prints for a person to copy."""

import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort.cli import parser
from pyvidsort.commands import option, place, shell, work_dir

# With the setting of the last one, zsh also replaces =ls after an equals sign or a colon.
SHELLS = (
    ("sh", "-c", ""),
    ("zsh", "-fc", ""),
    ("zsh", "-fc", "setopt magic_equal_subst; "),
)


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
