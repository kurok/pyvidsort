"""Import labels for a drive that holds identical copies. Small generated files, no FFmpeg."""

import copy
import errno
import io
import itertools
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import exchange, library
from pyvidsort.cli import main

COMMAND = "    pyvidsort "


class ImportCopies(unittest.TestCase):
    """SHOOT has a.mp4, its copy x/a.mp4 and b.mp4. MOVED is a copy of the whole folder."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "work"
        self.file = self.base / "labels.json"
        self.shoot, self.moved = self.base / "SHOOT", self.base / "MOVED"
        for name, content in (("a.mp4", b"sunset"), ("x/a.mp4", b"sunset"), ("b.mp4", b"harbor")):
            (self.shoot / name).parent.mkdir(parents=True, exist_ok=True)
            (self.shoot / name).write_bytes(content)
        self.source = self.scan(self.shoot)

    def main(self, *args, code=0):
        """Run one command as a person does, and return its text."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main([*map(str, args), "--work-dir", str(self.home)])
        self.errors = err.getvalue()
        self.assertEqual(status, code, out.getvalue() + self.errors)
        return out.getvalue()

    def cli(self, *args, code=0):
        return json.loads(self.main(*args, "--json", code=code))

    def scan(self, folder):
        with (
            patch("pyvidsort.media.tool", return_value="version fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []}),
        ):
            args = ("scan", folder, "-r", "--volume", folder.name, "--profile", "light")
            self.cli(*args)
        return {i["path"]: i["id"] for i in self.cli("find", "--volume", folder.name)["items"]}

    def move(self):
        shutil.copytree(self.shoot, self.moved)
        self.target = self.scan(self.moved)
        return self.target

    def tag(self, path, *words, ranges=0, volume=None):
        uid = (volume or self.source)[path]
        for word in words:
            self.cli("tag", "add", uid, "--tag", word)
        for start in range(ranges):
            self.cli("tag", "add", uid, "--in", start, "--out", start + 1)

    def export(self, *paths, options=()):
        self.file.unlink(missing_ok=True)
        clips = [arg for path in paths for arg in ("--clip", self.source[path])]
        selected = clips or ["--volume", "SHOOT"]
        self.main("tags", "export", *selected, "--portable", *options, "--output", self.file)

    def prepare(self):
        """The case of the issue: one row with two matches and one row with one match."""
        self.tag("a.mp4", "sunset", ranges=2)
        self.tag("b.mp4", "boat")
        self.export("a.mp4", "b.mp4")
        self.move()

    def load(self, *options, **more):
        return self.cli(*self.command(*options), **more)

    def command(self, *options):
        return ("tags", "import", self.file, "--match-by-content", "--volume", "MOVED", *options)

    def labels(self, volume="MOVED"):
        """Return the keywords of each clip that has a label, a hold or a revision."""
        items = self.cli("find", "--volume", volume)["items"]
        return {i["path"]: i["data"]["keywords"] for i in items if i["revision"]}

    def data(self, path, volume="MOVED"):
        items = self.cli("find", "--volume", volume)["items"]
        return next(i for i in items if i["path"] == path)

    def printed(self, text):
        """Return the commands for one clip that a text shows."""
        return [line[4:] for line in text.splitlines() if line.startswith(COMMAND)]

    def words(self, line):
        """Let each shell of this computer read a line. Return the words that the program gets."""
        folder = self.base / "bin"
        folder.mkdir(exist_ok=True)
        script = folder / "pyvidsort"
        script.write_text("#!/bin/sh\nprintf '%s\\0' \"$@\"\n")
        script.chmod(0o755)
        env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}
        found = []
        for command in (
            ["sh", "-c"],
            ["zsh", "-f", "-c"],
            ["zsh", "-f", "-o", "magicequalsubst", "-c"],
        ):
            if shutil.which(command[0]):
                result = subprocess.run(
                    [*command, line], check=False, env=env, capture_output=True, timeout=30
                )
                self.assertEqual((result.returncode, result.stderr), (0, b""), line)
                found.append(os.fsdecode(result.stdout).split("\0")[:-1])
        self.assertEqual(found, found[:1] * len(found), line)
        return found[0]

    def run_literally(self, line, *more, code=0):
        """Run a printed command as it is, without the options that this class adds."""
        out = io.StringIO()
        args = self.words(line)
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            status = main([*args, *more])
        self.assertEqual(status, code, out.getvalue())
        return out.getvalue()

    # What the person sees.

    def test_preview_names_clear_and_ambiguous_rows(self):
        self.prepare()
        data = self.load("--preview", code=1)
        self.assertEqual(data["status"], "partial")
        self.assertFalse(data["applied"])
        (clear,) = data["items"]
        self.assertEqual((clear["volume"], clear["path"]), ("MOVED", "b.mp4"))
        source = {"id": self.source["b.mp4"], "volume": "SHOOT", "path": "b.mp4"}
        self.assertEqual(clear["source"], source)
        (row,) = data["unclear"]
        self.assertEqual((row["volume"], row["path"]), ("SHOOT", "a.mp4"))
        self.assertEqual((row["id"], row["reason"]), (self.source["a.mp4"], "several matches"))
        self.assertEqual(row["labels"], {"keywords": ["sunset"], "ranges": 2})
        state = {
            "revision": 0,
            "choice": "undecided",
            "has_labels": False,
            "hold_released": False,
        }
        self.assertEqual(
            row["candidates"],
            [
                {"id": self.target[p], "volume": "MOVED", "path": p, **state}
                for p in ("a.mp4", "x/a.mp4")
            ],
        )
        self.assertEqual(data["unchanged"], [])
        self.assertEqual(self.labels(), {})

        text = self.main(*self.command("--preview"), code=1)
        for name in ("'SHOOT' 'a.mp4'", "'MOVED' 'a.mp4'", "'MOVED' 'x/a.mp4'", "'MOVED' 'b.mp4'"):
            self.assertIn(name, text)
        for uid in (self.source["a.mp4"], self.target["a.mp4"], self.target["x/a.mp4"]):
            self.assertIn(uid, text)
        self.assertIn("Labels from 'SHOOT' 'b.mp4'", text)
        self.assertIn("'sunset' · 2 saved ranges", text)
        self.assertIn("1 of 2 rows does not match exactly one clip", self.errors)
        self.assertIn("With --apply, nothing is imported unless --skip-unclear", self.errors)
        self.assertEqual(self.labels(), {})

    def test_missing_protection_is_said(self):
        self.prepare()
        self.main(*self.command("--skip-unclear", "--apply"), code=1)
        self.assertIn("This import gives no clip the hold of 1 row with saved ranges.", self.errors)
        self.assertIn("never contains Keep, Protected, Later, favorites or project", self.errors)
        for path in ("a.mp4", "x/a.mp4"):
            self.assertFalse(self.data(path)["data"]["range_hold"])
        # Without a saved range in the file, it says nothing about them.
        self.export("b.mp4")
        self.main(*self.command("--clip", self.target["a.mp4"]), code=1)
        self.assertNotIn("Saved ranges", self.errors)
        self.assertIn("never contains Keep", self.errors)

    def test_apply_without_the_option_saves_nothing_and_names_the_copies(self):
        self.prepare()
        data = self.load("--apply", code=2)
        (error,) = data["errors"]
        (row,) = error["unclear"]
        self.assertEqual([c["path"] for c in row["candidates"]], ["a.mp4", "x/a.mp4"])
        self.assertIn("1 of 2 rows does not match exactly one clip", error["error"])
        self.assertEqual(self.main(*self.command("--apply"), code=2), "")
        for name in ("so nothing was imported", "'a.mp4'", "'x/a.mp4'", "--skip-unclear --apply"):
            self.assertIn(name, self.errors)
        self.assertEqual(self.labels(), {})

    def test_redacted_reports_have_counts_and_no_names(self):
        self.prepare()
        for options, code in (((), 1), (("--apply",), 2), (("--skip-unclear", "--apply"), 1)):
            text = self.main(*self.command(*options), "--redact", code=code)
            self.assertEqual(self.errors, "")
            for name in ("mp4", "MOVED", "SHOOT", "sunset", "boat", self.source["a.mp4"][:8]):
                self.assertNotIn(name, text)
            rows = json.loads(text)["file_rows"]
            self.assertEqual((rows["total"], rows["matched"], rows["unclear"]), (2, 1, 1))
            self.assertEqual(rows["unclear_with_ranges"], 1)
        # Another refusal has no counts, and its message stays out too.
        (self.moved / "x/a.mp4").unlink()
        data = json.loads(self.main(*self.command("--apply"), "--redact", code=2))
        self.assertEqual((data["errors_count"], "file_rows" in data), (1, False))

    def test_control_characters_do_not_reach_the_terminal(self):
        self.prepare()
        document = json.loads(self.file.read_text())
        row = next(r for r in document["rows"] if r["path"] == "a.mp4")
        row.update(path="a\x1b[2J\n.mp4", volume="S\x1b]0;x\x07", project="p\x9b\u202e")
        document["rows"].append({**row, "id": "1" * 32, "sha256": "0" * 64})
        self.file.write_text(json.dumps(document))
        for options, code in (("--preview", 1), ("--apply", 2)):
            text = self.main(*self.command(options), code=code) + self.errors
            self.assertIn("a\\x1b[2J\\n.mp4", text)
            for char in "\x1b\x07\x9b\u202e":
                self.assertNotIn(char, text)
        renamed = self.file.rename(self.base / "labels\x1b[2J.json")
        self.file = renamed
        self.assertNotIn("\x1b", self.main(*self.command(), code=1) + self.errors)

    def test_long_lists_are_cut_and_say_how_to_get_all(self):
        for n in range(23):
            (self.shoot / f"{n:02}.mp4").write_bytes(b"%02d" % n)
        for n in range(7):
            (self.shoot / f"copy{n}.mp4").write_bytes(b"many")
        self.source = self.scan(self.shoot)
        names = ["copy0.mp4", *(f"{n:02}.mp4" for n in range(23))]
        self.tag("22.mp4", "last", ranges=1)
        ids = [self.source[name] for name in names[:-1]]
        self.cli("tag", "add", *ids, "--tag", "x", "--apply")
        self.export(*names)
        for n in range(23):
            (self.shoot / f"{n:02}.mp4").unlink()
        self.move()
        text = self.main(*self.command(), code=1)
        self.assertIn("  2 more clips\n", text)
        self.assertIn("\n4 more rows\n", text)
        self.assertEqual(len(self.printed(text)), 5)
        # First the row that a person can decide, then the row whose hold is missing.
        self.assertLess(text.index("'copy0.mp4'"), text.index("'22.mp4'"))
        self.assertLess(text.index("'22.mp4'"), text.index("'00.mp4'"))
        (line,) = [x for x in text.splitlines() if x.startswith("To list all of them: ")]
        data = json.loads(self.run_literally(line.split(": ", 1)[1], code=1))
        self.assertEqual(len(data["unclear"]), 24)
        self.assertEqual(len(data["unclear"][0]["candidates"]), 7)
        # A short list of rows can have a long list of clips.
        self.export("copy0.mp4")
        text = self.main(*self.command(), code=1)
        self.assertNotIn("more rows", text)
        self.assertIn("  2 more clips\nTo list all of them: pyvidsort tags import", text)

    # What the import saves.

    def test_skip_imports_the_clear_row_and_the_printed_command_the_other(self):
        self.prepare()
        text = self.main(*self.command("--skip-unclear", "--apply"), code=1)
        self.assertIn("Saved batch", text)
        self.assertIn("Not imported:", text)
        self.assertIn("This import left it out.", self.errors)
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
        first, second = self.printed(text)
        self.assertIn(self.target["x/a.mp4"], second)
        # The command is a preview until the person adds --apply.
        self.assertIn("Rows used from the file: 1 of 2", self.run_literally(second))
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
        self.run_literally(second, "--apply")
        self.assertEqual(self.labels(), {"b.mp4": ["boat"], "x/a.mp4": ["sunset"]})
        self.assertTrue(self.data("x/a.mp4")["data"]["range_hold"])
        self.assertFalse(self.data("a.mp4")["data"]["range_hold"])
        # The other copy can have the labels too.
        self.run_literally(first, "--apply")
        self.assertTrue(self.data("a.mp4")["data"]["range_hold"])

    def test_printed_command_for_the_clear_rows(self):
        self.prepare()
        text = self.main(*self.command(), code=1)
        start = "To import only the rows with exactly one match: "
        (line,) = [x[len(start) :] for x in text.splitlines() if x.startswith(start)]
        self.run_literally(line, code=1)
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})

    def test_printed_commands_keep_the_options_and_quote_names(self):
        self.tag("a.mp4", "sunset")
        self.cli("tag", "add", self.source["a.mp4"], "--notes", "secret")
        self.export("a.mp4", options=["--private"])
        self.move()
        self.cli("tag", "add", self.target["a.mp4"], "--notes", "local")
        folder = self.base / "it's $HOME"
        folder.mkdir()
        self.file = self.file.rename(folder / "-labels.txt")
        options = ("--private", "--merge", "keep-local", "--format", "json")
        self.assertNotIn("secret", self.main(*self.command(*options), code=1))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        self.file = "./-labels.txt"
        text = self.main(*self.command(*options), code=1)
        for command, path, notes in zip(
            self.printed(text), ("a.mp4", "x/a.mp4"), ("local", "secret")
        ):
            self.run_literally(command, "--apply")
            data = self.data(path)["data"]
            self.assertEqual((data["notes"], data["keywords"]), (notes, ["sunset"]))

    def test_printed_command_for_a_clip_that_was_changed_before(self):
        self.prepare()
        self.cli("tag", "add", self.source["a.mp4"], "--rating", 5)
        self.export("a.mp4")
        self.cli("tag", "add", self.target["a.mp4"], "--rating", 2)
        text = self.main(*self.command(), code=1)
        self.assertEqual(text.count("With --merge keep-local, its own values win over"), 1)
        for command, rating in zip(self.printed(text), (2, 5)):
            self.assertEqual("--merge" in command, rating == 2)
            self.run_literally(command, "--apply")
        for path, rating in (("a.mp4", 2), ("x/a.mp4", 5)):
            data = self.data(path)["data"]
            self.assertEqual((data["rating"], data["keywords"]), (rating, ["sunset"]))
        # The choice of the person stays in the command.
        text = self.main(*self.command("--merge", "prefer-incoming"))
        self.assertNotIn("keep-local", text)

    def test_printed_command_quotes_the_file_name(self):
        self.prepare()
        folder = self.base / "it's $HOME; touch new & more"
        folder.mkdir()
        self.file = self.file.rename(folder / "my labels.json")
        text = self.main(*self.command(), code=1)
        self.run_literally(self.printed(text)[1], "--apply")
        self.assertEqual(self.labels(), {"x/a.mp4": ["sunset"]})
        (line,) = [x for x in text.splitlines() if x.startswith("To import only the rows")]
        self.run_literally(line.split(": ", 1)[1])
        self.assertEqual(self.labels(), {"x/a.mp4": ["sunset"], "b.mp4": ["boat"]})

    def test_name_that_is_not_safe_to_print_is_explained(self):
        self.prepare()
        self.assertNotIn("NAME", self.main(*self.command(), code=1))
        # macOS writes this space into the names of screen recordings.
        name = self.file = self.file.rename(self.base / "labels 4.05\u202fPM.json")
        self.main(*self.command("--apply"), code=2)
        refusal, text = self.errors, self.main(*self.command(), code=1)
        for shown in (refusal, text):
            self.assertNotIn("\u202f", shown)
            self.assertIn("NAME stands for a name with characters that are not safe", shown)
            self.assertIn("use --clip with clip IDs", shown)
        command = shlex.split(self.printed(text)[1])
        command[command.index("NAME")] = str(name)
        self.run_literally(shlex.join(command), "--apply")
        self.assertEqual(self.labels(), {"x/a.mp4": ["sunset"]})
        # A text without such a command needs no explanation.
        self.run_literally(
            shlex.join(command).replace(self.target["x/a.mp4"], self.target["a.mp4"]), "--apply"
        )
        self.assertNotIn("NAME", self.main(*self.command()))

    def test_work_directory_is_in_the_command_only_if_it_is_not_the_default(self):
        self.prepare()
        self.assertIn("--work-dir", self.printed(self.main(*self.command(), code=1))[0])
        with patch.dict(os.environ, PYVIDSORT_HOME=str(self.home)):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(main([*map(str, self.command())]), 1)
            self.assertNotIn("--work-dir", out.getvalue())
            self.run_literally(self.printed(out.getvalue())[0])

    def test_file_name_that_zsh_would_expand(self):
        self.prepare()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        self.file.rename("=labels.json")
        self.file = "=labels.json"
        text = self.main(*self.command(), code=1)
        # Not every computer has zsh.
        self.assertIn("pyvidsort tags import '=labels.json' ", text)
        self.run_literally(self.printed(text)[1], "--apply")
        start = "To import only the rows with exactly one match: "
        (line,) = [x[len(start) :] for x in text.splitlines() if x.startswith(start)]
        self.run_literally(line)
        self.assertEqual(self.labels(), {"x/a.mp4": ["sunset"], "b.mp4": ["boat"]})

    def test_volume_name_that_zsh_would_expand(self):
        self.prepare()
        self.moved = self.shoot.rename(self.base / "=X")
        self.scan(self.moved)
        command = ("tags", "import", self.file, "--match-by-content", "--volume", "=X")
        text = self.main(*command, code=1)
        line = next(x for x in text.splitlines() if x.startswith("To import only the rows"))
        self.assertIn(" --volume '=X' ", line)
        self.run_literally(line.split(": ", 1)[1], code=1)
        self.assertEqual(self.labels("=X"), {"b.mp4": ["boat"]})

    def test_undo_command_names_the_work_directory(self):
        self.prepare()
        text = self.main(*self.command("--skip-unclear"), code=1)
        self.assertIn(f"pyvidsort tag undo BATCH_ID --work-dir {self.home} --apply\n", text)
        text = self.main(*self.command("--skip-unclear", "--apply"), code=1)
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
        (line,) = [x for x in text.splitlines() if x.startswith("To undo: ")]
        self.run_literally(line.split(": ", 1)[1])
        self.assertEqual(self.labels(), {"b.mp4": []})

    def test_two_rows_for_one_clip_need_a_person(self):
        self.tag("a.mp4", "sunset")
        self.tag("x/a.mp4", "wave")
        self.tag("b.mp4", "boat")
        self.export("a.mp4", "x/a.mp4", "b.mp4")
        shutil.rmtree(self.shoot / "x")
        self.move()
        self.load("--apply", code=2)
        data = self.load("--skip-unclear", "--apply", code=1)
        self.assertEqual([r["reason"] for r in data["unclear"]], ["shared match"] * 2)
        self.assertEqual({r["path"] for r in data["unclear"]}, {"a.mp4", "x/a.mp4"})
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
        first, second = self.printed(self.main(*self.command("--skip-unclear"), code=1))
        self.run_literally(second, "--apply")
        self.assertEqual(self.labels()["a.mp4"], ["wave"])
        # The row that the person chose is done. The other one still needs a decision.
        (row,) = self.load(code=1)["unclear"]
        self.assertEqual(row["path"], "a.mp4")
        self.run_literally(first, "--merge", "keep-local", "--apply")
        self.assertEqual(self.labels()["a.mp4"], ["wave", "sunset"])
        self.assertEqual(self.load("--apply")["file_rows"]["unchanged"], 3)

    def test_copies_with_labels_on_both_drives_are_never_paired_by_name(self):
        self.tag("a.mp4", "sunset")
        self.tag("x/a.mp4", "wave")
        self.export("a.mp4", "x/a.mp4")
        self.move()
        data = self.load("--skip-unclear", code=1)
        self.assertEqual([len(r["candidates"]) for r in data["unclear"]], [2, 2])
        self.assertEqual(data["files"], 0)
        # One selected clip does not make one of two rows the right one.
        chosen = ("--clip", self.target["a.mp4"], "--skip-unclear")
        data = self.load(*chosen, code=1)
        self.assertEqual([r["reason"] for r in data["unclear"]], ["shared match"] * 2)
        self.load(*chosen, "--apply", code=2)
        self.assertEqual(self.labels(), {})

    def test_row_without_a_match_and_without_a_checksum(self):
        self.prepare()
        (self.moved / "b.mp4").write_bytes(b"other!")
        self.scan(self.moved)
        document = json.loads(self.file.read_text())
        row = next(r for r in document["rows"] if r["path"] == "b.mp4")
        document["rows"].append({**row, "id": "1" * 32, "path": "c.mp4", "sha256": ""})
        self.file.write_text(json.dumps(document))
        data = self.load(code=1)
        self.assertEqual(
            [(r["path"], r["reason"], len(r["candidates"])) for r in data["unclear"]],
            [
                ("a.mp4", "several matches", 2),
                ("b.mp4", "no match", 0),
                ("c.mp4", "no checksum", 0),
            ],
        )
        text = self.main(*self.command(), code=1)
        self.assertIn("No selected clip has the same content.", text)
        self.assertIn("Export it with --portable.", text)
        self.assertIn("Nothing to import", text)
        # Nothing is clear, so an import has nothing to save and must not look like a success.
        for options in ((), ("--skip-unclear",)):
            self.load(*options, "--apply", code=2)
        self.assertEqual(self.labels(), {})

    def test_selected_clip_decides_and_the_other_rows_are_counted(self):
        self.prepare()
        chosen = ("--clip", self.target["x/a.mp4"])
        self.load(*chosen, "--apply", code=2)
        data = self.load(*chosen, "--skip-unclear", "--apply", code=1)
        self.assertEqual([r["reason"] for r in data["unclear"]], ["no match"])
        self.assertEqual(self.labels(), {"x/a.mp4": ["sunset"]})

    def test_rows_without_labels_do_not_stop_an_import(self):
        self.tag("b.mp4", "boat")
        self.export()
        self.move()
        data = self.load("--apply")
        self.assertEqual((data["status"], data["files"]), ("ok", 1))
        rows = data["file_rows"]
        self.assertEqual((rows["selected"], rows["unclear"], rows["without_labels"]), (3, 0, 2))
        self.assertEqual({r["path"] for r in data["unclear_without_labels"]}, {"a.mp4", "x/a.mp4"})
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
        # An empty row of a copy does not take the only clip from the row with labels.
        self.tag("a.mp4", "sunset")
        self.export()
        shutil.rmtree(self.moved / "x")
        self.scan(self.moved)
        self.load("--merge", "keep-local", "--apply")
        self.assertEqual(self.labels(), {"a.mp4": ["sunset"], "b.mp4": ["boat"]})

    def test_private_fields_count_as_labels_only_if_they_are_imported(self):
        self.cli("tag", "add", self.source["a.mp4"], "--notes", "secret")
        self.export("a.mp4", options=["--private"])
        self.move()
        data = self.load("--apply")
        self.assertEqual((data["files"], data["file_rows"]["without_labels"]), (0, 1))
        self.assertIn("no labels to import: 1", self.main(*self.command()))
        self.load("--private", "--apply", code=2)
        text = self.main(*self.command("--private"), code=1)
        self.assertIn("  private fields\n", text)
        self.assertNotIn("secret", text + json.dumps(self.load("--private", code=1)))
        self.assertEqual(self.labels(), {})

    def test_private_fields_of_a_copy_count(self):
        self.tag("a.mp4", "sunset")
        self.cli("tag", "add", self.source["a.mp4"], "--notes", "secret")
        self.export("a.mp4", options=["--private"])
        self.move()
        self.tag("a.mp4", "sunset", volume=self.target)
        self.assertEqual(self.load()["file_rows"]["unchanged"], 1)
        (row,) = self.load("--private", code=1)["unclear"]
        self.assertEqual([c["has_labels"] for c in row["candidates"]], [False, False])
        self.cli("tag", "add", self.target["a.mp4"], "--notes", "secret")
        self.assertEqual(self.load("--private")["file_rows"]["unchanged"], 1)

    # Which rows are done.

    def test_released_hold_is_not_done_and_the_text_says_what_brings_it_back(self):
        self.prepare()
        step = self.command("--skip-unclear", "--apply")
        text = self.main(*step, code=1)
        self.run_literally(self.printed(text)[0], "--apply")
        self.assertEqual(self.cli(*step)["unclear"], [])
        uid = self.target["a.mp4"]
        self.cli("tag", "release", uid, "--apply")
        self.cli("decide", uid, "--reject")
        data = self.cli(*step, code=1)
        (row,) = data["unclear"]
        self.assertEqual(data["file_rows"]["unclear_with_ranges"], 1)
        self.assertEqual(
            [(c["choice"], c["has_labels"], c["hold_released"]) for c in row["candidates"]],
            [("reject", True, True), ("undecided", False, False)],
        )
        text = self.main(*step, code=1)
        self.assertIn(f"{uid} 'MOVED' 'a.mp4' · reject\n", text)
        self.assertIn("The hold of its saved ranges was released, and an import does not", text)
        self.assertIn("gives no clip the hold of 1 row with saved ranges", self.errors)
        # No second import is offered for this clip, because it would change nothing.
        self.assertEqual(len(self.printed(text)), 1)
        home = f"--work-dir {self.home}"
        undecided = f"pyvidsort decide {uid} {home} --undecided"
        add = f"pyvidsort tag add {uid} {home} --in START --out END"
        for command in (undecided, add):
            self.assertIn(command + "\n", text)
        add = add.replace("START", "3").replace("END", "4")
        self.run_literally(add, code=2)
        self.run_literally(undecided)
        self.assertNotIn("--undecided", self.main(*step, code=1))
        self.run_literally(add)
        self.assertTrue(self.data("a.mp4")["data"]["range_hold"])
        self.assertEqual(self.cli(*step)["unclear"], [])

    def test_undo_of_the_release_brings_the_hold_back(self):
        self.prepare()
        chosen = ("--row", self.source["a.mp4"], "--clip", self.target["a.mp4"], "--apply")
        self.load(*chosen)
        batch = self.cli("tag", "release", self.target["a.mp4"], "--apply")["batch"]
        # The same import again does not hold the clip, and says so.
        data = self.load(*chosen)
        self.assertEqual((data["files"], data["file_rows"]["hold_released"]), (0, 1))
        self.assertIn(
            "The hold of its saved ranges was released", self.main(*self.command(*chosen))
        )
        self.assertFalse(self.data("a.mp4")["data"]["range_hold"])
        self.cli("tag", "undo", batch, "--apply")
        self.assertEqual(self.load(*chosen)["file_rows"]["hold_released"], 0)

    def test_released_hold_of_a_clear_row_is_said_in_the_same_words(self):
        self.prepare()
        self.tag("b.mp4", ranges=1)
        self.export("a.mp4", "b.mp4")
        step = self.command("--skip-unclear", "--apply")
        self.main(*step, code=1)
        self.run_literally(self.printed(self.main(*step, code=1))[0], "--apply")
        self.main(*step)
        uid = self.target["b.mp4"]
        self.cli("tag", "release", uid, "--apply")
        data = self.cli(*step)
        self.assertEqual((data["files"], data["unclear"], data["status"]), (0, [], "ok"))
        # A long list is cut, so this clip comes first.
        self.assertEqual([r["path"] for r in data["unchanged"]], ["b.mp4", "a.mp4"])
        clip = data["unchanged"][0]["clips"][0]
        self.assertEqual((clip["path"], clip["has_labels"]), ("b.mp4", True))
        self.assertTrue(clip["hold_released"])
        self.assertEqual(data["file_rows"]["hold_released"], 1)
        said = (
            "The hold of its saved ranges was released, and an import does not bring it back. To "
            f"hold the clip again, add a range: pyvidsort tag add {uid} --work-dir {self.home} "
            "--in START --out END"
        )
        text = self.main(*step)
        self.assertIn(said, text)
        self.assertIn("Clips with saved ranges that do not hold them any more: 1\n", text)
        # The same without --skip-unclear, and for an import that needs no option.
        self.export("b.mp4")
        data = self.load("--merge", "keep-local")
        self.assertEqual((data["items"][0]["hold_released"], data["status"]), (True, "ok"))
        text = self.main(*self.command("--merge", "keep-local"))
        self.assertIn(f"{uid} 'MOVED' 'b.mp4'\n  {said}\n", text)
        # The clip has its own ID in this file, so it can be found without its content.
        self.cli("tags", "export", "--clip", uid, "--output", self.base / "own.json")
        text = self.main("tags", "import", self.base / "own.json")
        self.assertIn(f"{uid} 'MOVED' 'b.mp4'\n  {said}\n", text)
        # An import that adds a range sets the hold.
        self.cli("tag", "add", self.source["b.mp4"], "--in", 4, "--out", 5)
        self.export("b.mp4")
        self.assertFalse(self.load("--merge", "keep-local", "--apply")["items"][0]["hold_released"])
        self.assertTrue(self.data("b.mp4")["data"]["range_hold"])

    def test_one_copy_settles_one_row(self):
        self.tag("a.mp4", "sunset", ranges=1)
        self.tag("x/a.mp4", "sunset", ranges=1)
        self.export("a.mp4", "x/a.mp4")
        self.move()
        first, _, _, last = self.printed(self.main(*self.command(), code=1))
        self.run_literally(first, "--apply")
        document = json.loads(self.file.read_text())
        for _ in range(2):
            document["rows"].reverse()
            self.file.write_text(json.dumps(document))
            data = self.load(code=1)
            self.assertEqual([r["path"] for r in data["unclear"]], ["a.mp4", "x/a.mp4"])
            self.assertEqual(data["unchanged"], [])
            for row in data["unclear"]:
                self.assertEqual([c["has_labels"] for c in row["candidates"]], [True, False])
        text = self.main(*self.command(), code=1)
        self.assertIn("It has these labels, but one clip can count for one row only.", text)
        self.assertEqual(len(self.printed(text)), 2)
        self.assertFalse(self.data("x/a.mp4")["data"]["range_hold"])
        self.run_literally(last, "--apply")
        data = self.load()
        self.assertEqual((data["unclear"], data["file_rows"]["unchanged"]), ([], 2))
        self.assertTrue(self.data("x/a.mp4")["data"]["range_hold"])

    def test_clip_of_a_clear_row_does_not_settle_another_row(self):
        self.tag("a.mp4", "sunset", ranges=1)
        self.export("a.mp4")
        document = json.loads(self.file.read_text())
        document["rows"].append({**document["rows"][0], "id": "1" * 32, "volume": "OLD"})
        self.file.write_text(json.dumps(document))
        args = ("tags", "import", self.file, "--match-by-content", "--volume", "SHOOT")
        data = self.cli(*args, "--skip-unclear", code=1)
        # One row has the ID of a.mp4. The other one can be for a.mp4 or for its copy.
        self.assertEqual([r["volume"] for r in data["unchanged"]], ["SHOOT"])
        (row,) = data["unclear"]
        self.assertEqual((row["volume"], row["reason"]), ("OLD", "several matches"))
        self.tag("x/a.mp4", "sunset", ranges=1)
        self.assertEqual(self.cli(*args, "--skip-unclear")["unclear"], [])

    def test_row_without_labels_does_not_block_the_clip_with_its_id(self):
        self.tag("a.mp4", "sunset", ranges=1)
        self.export("a.mp4", "x/a.mp4")
        document = json.loads(self.file.read_text())
        labeled = next(r for r in document["rows"] if r["path"] == "a.mp4")
        empty = next(r for r in document["rows"] if r["path"] == "x/a.mp4")
        # The labels are from another drive. The row without labels has the ID of a clip here.
        document["rows"] = [{**labeled, "id": "1" * 32, "volume": "OLD"}, empty]
        self.file.write_text(json.dumps(document))
        self.cli("tag", "release", self.source["a.mp4"], "--apply")
        args = ("tags", "import", self.file, "--match-by-content", "--volume", "SHOOT")
        chosen = ("--row", "1" * 32, "--clip", self.source["x/a.mp4"], "--apply")
        self.cli(*args, *chosen)
        data = self.cli(*args, "--skip-unclear")
        self.assertEqual([r["volume"] for r in data["unchanged"]], ["OLD"])
        self.assertEqual([c["path"] for c in data["unchanged"][0]["clips"]], ["x/a.mp4"])

    def test_rejected_clip_of_a_choice_is_named(self):
        self.prepare()
        uid = self.target["a.mp4"]
        self.cli("decide", uid, "--reject")
        chosen = ("--row", self.source["a.mp4"], "--clip", uid, "--apply")
        data = self.load(*chosen, code=2)
        (row,) = data["errors"][0]["unclear"]
        self.assertEqual((row["reason"], row["candidates"][0]["choice"]), ("rejected", "reject"))
        self.main(*self.command(*chosen), code=2)
        self.assertIn("The row is for a rejected clip, so nothing was imported.", self.errors)
        self.assertIn(f"{uid} 'MOVED' 'a.mp4' · reject\n", self.errors)
        self.assertEqual(self.labels(), {"a.mp4": []})
        # A row without saved ranges needs no hold.
        self.cli("decide", self.target["b.mp4"], "--reject", "--acknowledge-unique")
        self.load("--row", self.source["b.mp4"], "--merge", "keep-local", "--apply")
        self.assertEqual(self.labels()["b.mp4"], ["boat"])

    def test_rejected_clip_of_a_clear_row_does_not_stop_the_others(self):
        shutil.rmtree(self.shoot / "x")
        self.source = self.scan(self.shoot)
        self.prepare()
        uid = self.target["a.mp4"]
        self.cli("decide", uid, "--reject", "--acknowledge-unique")
        self.main(*self.command("--apply"), code=2)
        self.assertIn("1 of 2 rows is for a rejected clip, so nothing was", self.errors)
        self.assertEqual(self.labels(), {"a.mp4": []})
        text = self.main(*self.command("--skip-unclear", "--apply"), code=1)
        self.assertIn("The only clip with the same content is rejected:\n", text)
        self.assertIn("gives no clip the hold of 1 row with saved ranges", self.errors)
        self.assertEqual(self.labels(), {"a.mp4": [], "b.mp4": ["boat"]})
        start = "To take back the reject first: "
        (undecided,) = [x.split(start)[1] for x in text.splitlines() if start in x]
        (command,) = self.printed(text)
        self.run_literally(command, "--apply", code=2)
        self.run_literally(undecided)
        self.run_literally(command, "--apply")
        self.assertTrue(self.data("a.mp4")["data"]["range_hold"])
        self.assertEqual(self.load("--skip-unclear")["unclear"], [])

    def test_rejected_clip_is_named_without_the_content_too(self):
        uid = self.source["a.mp4"]
        self.tag("a.mp4", "sunset", ranges=1)
        self.export("a.mp4")
        document = json.loads(self.file.read_text())
        document["rows"][0]["ranges"][0]["start"] = 0.5
        self.file.write_text(json.dumps(document))
        self.cli("tag", "release", uid, "--apply")
        self.cli("decide", uid, "--reject")
        self.main("tags", "import", self.file, "--merge", "keep-local", "--apply", code=2)
        self.assertIn(f"Nothing was imported. {uid} 'SHOOT' 'a.mp4'\n", self.errors)
        line = self.errors.splitlines()[-1]
        self.run_literally(line.split("To take back the reject first: ")[1])
        self.main("tags", "import", self.file, "--merge", "keep-local", "--apply")
        self.assertTrue(self.data("a.mp4", "SHOOT")["data"]["range_hold"])

    def test_wrong_checksum_for_the_id_of_a_clip_stops_the_import(self):
        self.tag("b.mp4", "boat")
        self.export("b.mp4")
        document = json.loads(self.file.read_text())
        document["rows"][0].update(sha256="0" * 64, keywords=["other"])
        self.file.write_text(json.dumps(document))
        for options in ((), ("--match-by-content",), ("--match-by-content", "--skip-unclear")):
            data = self.cli("tags", "import", self.file, *options, "--apply", code=2)
            error = data["errors"][0]["error"]
            self.assertIn("'b.mp4': Portable content check failed.", error)
        self.assertEqual(self.labels("SHOOT"), {"b.mp4": ["boat"]})

    def test_import_that_adds_a_label_says_that_the_hold_stays_released(self):
        self.tag("b.mp4", "boat", ranges=1)
        self.export("b.mp4")
        self.move()
        self.load("--apply")
        self.cli("tag", "release", self.target["b.mp4"], "--apply")
        self.cli("tag", "add", self.source["b.mp4"], "--rating", 4)
        self.export("b.mp4")
        options = ("--skip-unclear", "--merge", "keep-local", "--apply")
        data = self.load(*options)
        self.assertEqual((data["files"], data["file_rows"]["hold_released"]), (1, 1))
        self.assertTrue(data["items"][0]["hold_released"])
        saved = self.data("b.mp4")["data"]
        self.assertEqual((saved["rating"], saved["range_hold"]), (4, False))

    def test_two_equal_rows_are_done_if_their_only_copy_has_the_labels(self):
        self.tag("a.mp4", "sunset", ranges=1)
        self.tag("x/a.mp4", "sunset", ranges=1)
        self.export("a.mp4", "x/a.mp4")
        shutil.rmtree(self.shoot / "x")
        self.move()
        first, _ = self.printed(self.main(*self.command(), code=1))
        self.run_literally(first, "--apply")
        data = self.load()
        self.assertEqual((data["unclear"], data["file_rows"]["unchanged"]), ([], 2))
        self.cli("tag", "release", self.target["a.mp4"], "--apply")
        self.assertEqual(self.load(code=1)["file_rows"]["unclear"], 2)

    def test_done_rows_are_listed_with_their_clips(self):
        self.prepare()
        text = self.main(*self.command("--skip-unclear", "--apply"), code=1)
        self.run_literally(self.printed(text)[1], "--apply")
        data = self.load()
        self.assertEqual(
            [
                (r["id"], r["volume"], r["path"], [c["path"] for c in r["clips"]])
                for r in data["unchanged"]
            ],
            [
                (self.source["a.mp4"], "SHOOT", "a.mp4", ["x/a.mp4"]),
                (self.source["b.mp4"], "SHOOT", "b.mp4", ["b.mp4"]),
            ],
        )
        self.assertEqual(data["unchanged"][0]["labels"], {"keywords": ["sunset"], "ranges": 2})
        text = self.main(*self.command("--skip-unclear"))
        for row, clip in (("a.mp4", "x/a.mp4"), ("b.mp4", "b.mp4")):
            line = f"{self.source[row]} 'SHOOT' '{row}'\n  {self.target[clip]} 'MOVED' '{clip}'\n"
            self.assertIn(line, text)

    def test_other_copy_without_the_labels_is_mentioned(self):
        self.prepare()
        text = self.main(*self.command("--skip-unclear", "--apply"), code=1)
        self.run_literally(self.printed(text)[0], "--apply")
        data = self.load("--skip-unclear")
        row = data["unchanged"][0]
        self.assertEqual([c["path"] for c in row["clips"]], ["a.mp4"])
        self.assertEqual([c["path"] for c in row["other_copies"]], ["x/a.mp4"])
        text = self.main(*self.command("--skip-unclear"))
        self.assertIn("  Other copies without these labels or their hold:\n", text)
        self.assertIn("Add --apply to save the labels there", text)
        (command,) = self.printed(text)
        self.run_literally(command, "--apply")
        self.assertTrue(self.data("x/a.mp4")["data"]["range_hold"])
        self.assertEqual(self.load("--skip-unclear")["unchanged"][0]["other_copies"], [])
        self.assertNotIn("Other copies", self.main(*self.command("--skip-unclear")))

    def test_copy_that_settles_another_row_is_no_other_copy(self):
        self.tag("a.mp4", "sunset")
        self.tag("x/a.mp4", "wave")
        self.export("a.mp4", "x/a.mp4")
        self.move()
        first, _, _, last = self.printed(self.main(*self.command(), code=1))
        for command in (first, last):
            self.run_literally(command, "--apply")
        self.assertEqual([r["other_copies"] for r in self.load()["unchanged"]], [[], []])

    def test_long_list_of_done_rows_is_cut(self):
        for n in range(23):
            (self.shoot / f"{n:02}.mp4").write_bytes(b"%02d" % n)
        self.source = self.scan(self.shoot)
        names = [f"{n:02}.mp4" for n in range(23)]
        self.cli("tag", "add", *(self.source[n] for n in names), "--tag", "x", "--apply")
        self.export(*names)
        self.move()
        self.load("--apply")
        text = self.main(*self.command("--skip-unclear"))
        self.assertIn("Rows whose clip needs no change: 23\n", text)
        self.assertIn("'SHOOT' '19.mp4'\n", text)
        self.assertNotIn("'20.mp4'", text)
        self.assertIn("\n3 more rows\nTo list all of them: pyvidsort tags import", text)
        line = next(x for x in text.splitlines() if x.startswith("To list all of them: "))
        data = json.loads(self.run_literally(line.split(": ", 1)[1]))
        self.assertEqual(len(data["unchanged"]), 23)

    def test_settled_rows_are_the_ones_with_a_copy_in_every_assignment(self):
        def brute(copies):
            """Return the rows that no largest assignment leaves out."""
            sizes = {}
            for pick in itertools.product(*([None, *clips] for clips in copies.values())):
                used = [clip for clip in pick if clip]
                if len(used) == len(set(used)):
                    rows = frozenset(row for row, clip in zip(copies, pick) if clip)
                    sizes.setdefault(len(rows), []).append(rows)
            return frozenset.intersection(*sizes[max(sizes)])

        edges = [(row, clip) for row in "123" for clip in "ABC"]
        for chosen in range(2 ** len(edges)):
            pairs = [edge for n, edge in enumerate(edges) if chosen >> n & 1]
            copies = {row: [c for r, c in pairs if r == row] for row in "123"}
            wanted = brute(copies)
            for order in ("123", "321", "231"):
                turned = {row: copies[row][:: 1 if order == "123" else -1] for row in order}
                self.assertEqual(exchange.settled(turned), wanted, turned)

    def test_conflict_that_keeps_the_local_value_stays_in_the_list(self):
        for path in ("a.mp4", "b.mp4"):
            self.cli("tag", "add", self.source[path], "--rating", 5)
        self.export("a.mp4", "b.mp4")
        self.move()
        for path in ("a.mp4", "b.mp4"):
            self.cli("tag", "add", self.target[path], "--rating", 2)
        chosen = ("--merge", "keep-local", "--apply")
        self.load("--row", self.source["a.mp4"], "--clip", self.target["a.mp4"], *chosen)
        data = self.load("--skip-unclear", *chosen, code=1)
        self.assertEqual([r["path"] for r in data["unclear"]], ["a.mp4"])
        (row,) = data["unchanged"]
        self.assertEqual((row["path"], row["clips"][0]["has_labels"]), ("b.mp4", False))
        text = self.main(*self.command("--skip-unclear", *chosen), code=1)
        self.assertIn("It keeps its own values where they differ, because of --merge", text)

    # Clips that cannot be compared.

    def damage(self, path, how):
        """Make one clip of MOVED impossible to compare. Return a part of the message."""
        clip = self.moved / path
        if how == "missing":
            clip.unlink()
            return "The file was moved, renamed, replaced or deleted since the last scan."
        clip.write_bytes(b"change")
        os.utime(clip, (1, 1))
        return "File changed since inventory"

    def damage_labels(self, path):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            sql = "UPDATE library SET data='null' WHERE id=?"
            self.assertEqual(db.execute(sql, (self.target[path],)).rowcount, 1)

    def test_only_match_with_damaged_labels(self):
        """Its content is compared, so the clip does not block other clips of the same size."""
        self.tag("a.mp4", "sunset")
        self.tag("b.mp4", "boat", ranges=1)
        self.export("a.mp4", "b.mp4")
        (self.shoot / "x/a.mp4").unlink()
        self.move()
        self.tag("b.mp4", "pier", volume=self.target)
        self.damage_labels("b.mp4")
        text = "1 of 2 rows is for a clip with damaged labels"
        for options in (("--preview",), ("--apply", "--skip-unclear")):
            data = self.load(*options, code=1)
            self.assertEqual([item["path"] for item in data["items"]], ["a.mp4"])
            self.assertEqual((data["file_rows"]["matched"], data["file_rows"]["unclear"]), (1, 1))
            (row,) = data["unclear"]
            self.assertEqual((row["path"], row["reason"]), ("b.mp4", "damaged labels"))
            (clip,) = row["candidates"]
            self.assertEqual(
                [clip[key] for key in ("path", "choice", "has_labels", "hold_released")],
                ["b.mp4", "unknown", False, False],
            )
            self.assertTrue(data["warnings"][0].startswith(text), data["warnings"][0])
            self.assertIn("gives no clip the hold of 1 row with saved ranges", data["warnings"][0])
        # The row stays in the list, also if all others are done.
        data = self.load("--preview", code=1)
        self.assertEqual([row["path"] for row in data["unchanged"]], ["a.mp4"])
        self.assertEqual([row["path"] for row in data["unclear"]], ["b.mp4"])
        shown = self.main(*self.command("--preview"), code=1)
        self.assertIn("The only clip with the same content has damaged labels", shown)
        self.assertIn("'b.mp4' · unknown\n", shown)
        self.assertIn("Its labels are damaged. Put back review.sqlite from your backup", shown)
        self.assertEqual(self.printed(shown), [])
        for options in ((), ("--row", self.source["b.mp4"], "--merge", "prefer-incoming")):
            report = self.load("--apply", *options, code=2)
            self.assertIn("for a clip with damaged labels", report["errors"][0]["error"])

    def test_copy_with_damaged_labels_is_a_candidate_without_a_command(self):
        self.prepare()
        self.tag("a.mp4", "pier", volume=self.target)
        self.damage_labels("a.mp4")
        data = self.load("--preview", code=1)
        self.assertEqual([item["path"] for item in data["items"]], ["b.mp4"])
        (row,) = data["unclear"]
        self.assertEqual(row["reason"], "several matches")
        found = [(clip["path"], clip["choice"]) for clip in row["candidates"]]
        self.assertEqual(found, [("a.mp4", "unknown"), ("x/a.mp4", "undecided")])
        text = self.main(*self.command("--preview"), code=1)
        self.assertIn("Its labels are damaged. Put back review.sqlite from your backup", text)
        (line,) = self.printed(text)
        self.assertIn(self.target["x/a.mp4"], line)
        self.main(*self.words(line)[:-2], "--apply")
        # The labels are on one copy now, and the report still names the other one.
        data = self.load("--row", self.source["a.mp4"], "--preview")
        (row,) = data["unchanged"]
        self.assertEqual([clip["path"] for clip in row["clips"]], ["x/a.mp4"])
        self.assertEqual([clip["choice"] for clip in row["other_copies"]], ["unknown"])
        text = self.main(*self.command("--row", self.source["a.mp4"], "--preview"))
        self.assertIn("Its labels are damaged.", text)
        self.assertEqual(self.printed(text), [])

    def test_row_without_labels_for_a_clip_with_damaged_labels(self):
        self.tag("a.mp4", "sunset")
        self.export("a.mp4", "b.mp4")
        (self.shoot / "x/a.mp4").unlink()
        self.move()
        self.tag("b.mp4", "pier", volume=self.target)
        self.damage_labels("b.mp4")
        data = self.load("--apply")
        self.assertEqual([item["path"] for item in data["items"]], ["a.mp4"])
        self.assertEqual(data["file_rows"]["without_labels"], 1)
        (row,) = data["unclear_without_labels"]
        self.assertEqual((row["path"], row["reason"]), ("b.mp4", "damaged labels"))
        self.assertEqual([clip["has_labels"] for clip in row["candidates"]], [False])

    def test_clip_with_the_id_of_a_row_and_damaged_labels(self):
        self.tag("a.mp4", "sunset")
        self.tag("b.mp4", "boat")
        self.export("a.mp4", "b.mp4")
        self.tag("a.mp4", "pier")
        self.target = self.source
        self.damage_labels("b.mp4")
        command = ("tags", "import", self.file, "--match-by-content", "--volume", "SHOOT")
        data = self.cli(*command, "--merge", "keep-local", "--preview", code=1)
        self.assertEqual([row["path"] for row in data["unchanged"]], ["a.mp4"])
        found = [(row["path"], row["reason"]) for row in data["unclear"]]
        self.assertEqual(found, [("b.mp4", "damaged labels")])

    def test_filter_that_can_miss_damaged_labels_is_said(self):
        """The one copy that the collection finds must not look like the only match."""
        self.tag("a.mp4", "sunset")
        self.tag("b.mp4", "boat")
        self.export("a.mp4", "b.mp4")
        self.move()
        for path in ("a.mp4", "x/a.mp4"):
            self.cli("decide", self.target[path], "--keep")
        self.main("find", "--choice", "keep", "--volume", "MOVED", "--save-as", "best")
        self.damage_labels("a.mp4")
        command = ("tags", "import", self.file, "--match-by-content", "--collection", "best")
        for mode in ("--preview", "--apply"):
            data = self.cli(*command, "--skip-unclear", mode, code=1)
            self.assertEqual([item["path"] for item in data["items"]], ["x/a.mp4"])
            damaged, unclear = data["warnings"]
            self.assertIn("1 clip has damaged labels: 'a.mp4'. This command", damaged)
            self.assertIn("1 of 2 rows does not match exactly one clip", unclear)

    def test_clip_that_cannot_be_compared_is_named(self):
        for how in ("missing", "changed"):
            with self.subTest(how):
                self.prepare()
                (self.moved / "b.mp4").write_bytes(b"harbor!")
                self.shoot.joinpath("b.mp4").write_bytes(b"harbor!")
                self.source, self.target = self.scan(self.shoot), self.scan(self.moved)
                self.tag("b.mp4", "boat")
                self.export("a.mp4", "b.mp4")
                error = self.damage("x/a.mp4", how)
                for options in ((), ("--apply",)):
                    data = self.load(*options, code=2)
                    (clip,) = data["errors"][0]["not_compared"]
                    self.assertEqual((clip["volume"], clip["path"]), ("MOVED", "x/a.mp4"))
                    self.assertIn(error, clip["error"])
                self.assertEqual(self.labels(), {})
                self.main(*self.command("--apply"), code=2)
                # Each clip has its own line.
                self.assertRegex(
                    self.errors, rf"(?m)^ *{self.target['x/a.mp4']} 'MOVED' 'x/a\.mp4' · "
                )
                self.assertIn("so nothing was imported", self.errors)
                self.assertIn("scan its volume again", self.errors)

                data = self.load("--skip-unclear", "--apply", code=1)
                (row,) = data["unclear"]
                self.assertEqual((row["path"], row["reason"]), ("a.mp4", "not compared"))
                self.assertEqual([c["path"] for c in row["not_compared"]], ["x/a.mp4"])
                self.assertEqual([c["path"] for c in row["candidates"]], ["a.mp4"])
                self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
                text = self.main(*self.command("--skip-unclear"), code=1)
                self.assertIn("could not be read, so it can be another copy:\n", text)
                self.assertIn("'MOVED' 'x/a.mp4' · ", text)
                self.assertIn("If a clip was changed, moved or deleted, scan its volume", text)
                # The person can still choose the other clip. The row stays in the list.
                self.run_literally(self.printed(text)[0], "--apply")
                data = self.load("--skip-unclear", code=1)
                self.assertEqual([r["path"] for r in data["unclear"]], ["a.mp4"])
                self.assertTrue(data["unclear"][0]["candidates"][0]["has_labels"])
                text = self.main(*self.command("--skip-unclear"), code=1)
                self.assertIn("    It has these labels and the hold of its saved ranges.\n", text)
                self.assertNotIn("gives no clip the hold", self.errors)
                self.assertIn(
                    "For 1 row with saved ranges, a clip already has the hold", self.errors
                )
                # After a scan, the only copy that is left has the labels.
                self.scan(self.moved)
                self.assertEqual(self.load("--skip-unclear")["unclear"], [])
                shutil.rmtree(self.moved)
                shutil.rmtree(self.home)
                self.source = self.scan(self.shoot)

    def test_bad_copy_of_a_row_without_labels_does_not_stop_an_import(self):
        self.shoot.joinpath("c.mp4").write_bytes(b"cloudy sky")
        self.source = self.scan(self.shoot)
        self.tag("c.mp4", "cloud")
        self.export()
        self.move()
        for how in ("missing", "changed"):
            self.damage("b.mp4", how)
            self.assertEqual(self.load()["status"], "ok")
        data = self.load("--apply")
        self.assertEqual((data["files"], data["unclear"]), (1, []))
        self.assertEqual(self.labels(), {"c.mp4": ["cloud"]})
        rows = {r["path"]: r["reason"] for r in data["unclear_without_labels"]}
        self.assertEqual(rows["b.mp4"], "not compared")

    def test_missing_clip_with_the_id_of_a_row_is_named(self):
        self.tag("b.mp4", "boat")
        self.export("b.mp4")
        (self.shoot / "b.mp4").unlink()
        args = ("tags", "import", self.file, "--match-by-content", "--volume", "SHOOT")
        for options in ((), ("--apply",)):
            (error,) = self.cli(*args, *options, code=2)["errors"]
            self.assertEqual([c["path"] for c in error["not_compared"]], ["b.mp4"])
        (row,) = self.cli(*args, "--skip-unclear", code=1)["unclear"]
        self.assertEqual(row["reason"], "not compared")

    def test_disk_error_in_one_clip_does_not_stop_the_others(self):
        self.prepare()
        document = json.loads(self.file.read_text())
        self.shoot.joinpath("c.mp4").write_bytes(b"cloudy sky")
        shutil.copy(self.shoot / "c.mp4", self.moved)
        self.source, self.target = self.scan(self.shoot), self.scan(self.moved)
        self.tag("c.mp4", "cloud")
        self.export("c.mp4")
        document["rows"] += json.loads(self.file.read_text())["rows"]
        self.file.write_text(json.dumps(document))
        digest = exchange.digest

        def broken(index, item):
            if item["path"] == "b.mp4":
                raise OSError(errno.EIO, "Input/output error")
            return digest(index, item)

        with patch.object(exchange, "digest", side_effect=broken):
            self.main(*self.command("--apply"), code=2)
            self.assertIn(
                "'MOVED' 'b.mp4' · 'The system reported a problem. (Input/output error)'",
                self.errors,
            )
            data = self.load("--skip-unclear", "--apply", code=1)
        # All three have the same size, so none of these rows is clear.
        self.assertEqual([r["reason"] for r in data["unclear"]], ["not compared"] * 2)
        self.assertEqual(self.labels(), {"c.mp4": ["cloud"]})

    def test_drive_that_goes_away_stops_the_import(self):
        self.prepare()
        away = self.base / "away"
        digest = exchange.digest

        def unplugged(index, item):
            if self.moved.exists():
                self.moved.rename(away)
            return digest(index, item)

        with patch.object(exchange, "digest", side_effect=unplugged):
            data = self.load("--skip-unclear", "--apply", code=2)
        self.assertIn("Volume 'MOVED' is not connected", data["errors"][0]["error"])
        self.assertNotIn("not_compared", data["errors"][0])
        # The drive is still away at the next start.
        for options in ((), ("--apply",), ("--skip-unclear", "--apply")):
            data = self.load(*options, code=2)
            self.assertIn("Volume 'MOVED' is not connected", data["errors"][0]["error"])
        # Without --volume, another drive is connected. The row names the volume that is not.
        by_content = ("tags", "import", self.file, "--match-by-content")
        self.moved.mkdir()
        away.joinpath("b.mp4").unlink()
        document = json.loads(self.file.read_text())
        for n, row in enumerate(document["rows"]):
            row.update(id=str(n) * 32, sha256="0" * 64 if row["path"] == "b.mp4" else row["sha256"])
        document["rows"] = [r for r in document["rows"] if r["path"] == "b.mp4"]
        self.file.write_text(json.dumps(document))
        (row,) = self.cli(*by_content, code=1)["unclear"]
        self.assertEqual((row["reason"], row["not_connected"]), ("not connected", ["MOVED"]))
        text = self.main(*by_content, code=1)
        self.assertIn("A volume that is not connected, or whose scan did not finish, has", text)
        self.assertIn("a clip of this size: 'MOVED'.\n", text)

    def test_every_row_has_one_fate(self):
        self.prepare()
        self.export()
        for options, code in (
            ((), 1),
            (("--skip-unclear", "--apply"), 1),
            (("--skip-unclear",), 1),
        ):
            data = self.load(*options, code=code)
            rows = data["file_rows"]
            parts = (rows[k] for k in ("matched", "unchanged", "unclear", "without_labels"))
            self.assertEqual(sum(parts), rows["selected"])
            self.assertEqual((rows["total"], rows["matched"]), (3, data["files"]))

    # Repeats, undo and interruption.

    def test_repeat_changes_nothing(self):
        self.prepare()
        options = ("--skip-unclear", "--apply")
        self.load(*options, code=1)
        # The clip can have more labels by now.
        self.tag("b.mp4", "own", volume=self.target)
        again = self.load(*options, code=1)
        self.assertEqual((again["files"], again["applied"], again["batch"]), (0, False, None))
        self.assertEqual(again["file_rows"]["unchanged"], 1)
        self.assertEqual(self.data("b.mp4")["revision"], 2)
        self.assertIn("Nothing to import", self.main(*self.command(*options), code=1))

    def test_undo_takes_back_only_the_partial_import(self):
        self.prepare()
        batch = self.load("--skip-unclear", "--apply", code=1)["batch"]
        self.load("--skip-unclear", "--apply", code=1)
        text = self.main(*self.command("--skip-unclear"), code=1)
        self.run_literally(self.printed(text)[0], "--apply")
        self.cli("tag", "undo", batch, "--apply")
        self.assertEqual(self.labels(), {"a.mp4": ["sunset"], "b.mp4": []})
        # The clip has a history now, so the person says who wins.
        self.load("--skip-unclear", "--apply", code=2)
        data = self.load("--skip-unclear", "--merge", "keep-local", "--apply")
        self.assertEqual((data["files"], data["file_rows"]["unchanged"]), (1, 1))
        self.assertEqual(self.labels(), {"a.mp4": ["sunset"], "b.mp4": ["boat"]})

    def test_conflict_is_no_repeat(self):
        self.cli("tag", "add", self.source["b.mp4"], "--rating", 5)
        self.tag("a.mp4", "sunset")
        self.export("a.mp4", "b.mp4")
        self.move()
        self.cli("tag", "add", self.target["b.mp4"], "--rating", 2)
        self.load("--skip-unclear", "--apply", code=2)
        self.assertEqual(self.data("b.mp4")["data"]["rating"], 2)
        # A candidate with another value does not have the labels of the row.
        self.cli("tag", "add", self.source["a.mp4"], "--rating", 4)
        self.cli("tag", "add", self.target["a.mp4"], "--tag", "sunset", "--rating", 1)
        self.export("a.mp4")
        self.assertEqual(self.load("--merge", "keep-local", code=1)["file_rows"]["unclear"], 1)

    def test_interrupted_import_saves_nothing_and_can_be_repeated(self):
        (self.shoot / "c.mp4").write_bytes(b"cloud")
        self.source = self.scan(self.shoot)
        self.tag("c.mp4", "cloud")
        self.tag("b.mp4", "boat")
        self.tag("a.mp4", "sunset")
        self.export("a.mp4", "b.mp4", "c.mp4")
        self.move()
        write, count = library.write, 0

        def interrupt(*args):
            nonlocal count
            count += 1
            if count == 2:
                raise KeyboardInterrupt
            return write(*args)

        with patch.object(library, "write", interrupt):
            self.main(*self.command("--skip-unclear", "--apply"), code=130)
        self.assertEqual(self.labels(), {})
        self.load("--skip-unclear", "--apply", code=1)
        self.assertEqual(self.labels(), {"b.mp4": ["boat"], "c.mp4": ["cloud"]})

    # What stays as it was.

    def test_repeat_of_an_import_of_every_row_counts_the_unchanged_rows(self):
        self.tag("a.mp4", "sunset", ranges=1)
        self.cli("tag", "add", self.source["b.mp4"], "--tag", "boat", "--rating", 3)
        self.export("a.mp4", "b.mp4")
        shutil.rmtree(self.shoot / "x")
        self.move()

        def numbers(data):
            rows = data["file_rows"]
            counts = [rows[k] for k in ("matched", "unchanged", "hold_released")]
            self.assertEqual(len(data["unchanged"]), rows["unchanged"])
            return [data["files"], data["changed"], *counts]

        self.assertEqual(numbers(self.load("--apply")), [2, 2, 2, 0, 0])
        self.cli("tag", "release", self.target["a.mp4"], "--apply")
        for options in ((), ("--apply",)):
            again = self.load(*options)
            self.assertEqual(numbers(again), [2, 0, 0, 2, 1])
            self.assertEqual((again["batch"], again["applied"]), (None, False))
            self.assertEqual([row["path"] for row in again["unchanged"]], ["a.mp4", "b.mp4"])
        # The list has the clips already, so the text does not repeat them for the rows.
        text = self.main(*self.command("--apply"))
        self.assertTrue(text.startswith("Nothing to change\n2 matches\n"), text)
        self.assertIn("Rows whose clip needs no change: 2\n", text)
        self.assertEqual(text.count(f"{self.target['b.mp4']} "), 1)
        self.assertEqual(text.count("The hold of its saved ranges was released"), 1)
        # One of the two clips has another rating by now.
        self.cli("tag", "add", self.target["b.mp4"], "--rating", 2)
        self.assertEqual(numbers(self.load("--merge", "prefer-incoming")), [2, 1, 1, 1, 1])

    def test_import_without_copies_covers_every_row(self):
        self.tag("b.mp4", "boat")
        self.export("a.mp4", "b.mp4")
        shutil.rmtree(self.shoot / "x")
        self.move()
        data = self.load("--apply")
        # The row without labels changes nothing, so its clip gets no revision.
        self.assertEqual((data["status"], data["files"], data["changed"]), ("ok", 2, 1))
        self.assertNotIn("warnings", data)
        self.assertEqual([data["file_rows"][k] for k in ("matched", "unchanged")], [1, 1])
        self.assertEqual(self.labels(), {"b.mp4": ["boat"]})
        # The same without the content, for a clip that has its ID.
        data = self.cli("tags", "import", self.file, "--apply")
        self.assertNotIn("file_rows", data)
        self.assertNotIn("source", data["items"][0])
        self.assertEqual(self.labels("SHOOT"), {"b.mp4": ["boat"]})

    def test_invalid_row_stops_the_import_also_if_it_would_be_skipped(self):
        self.prepare()
        original = json.loads(self.file.read_text())
        for change in ({"rating": 9}, {"keywords": "x"}, {"ranges": [{}]}, {"bytes": "6"}):
            document = copy.deepcopy(original)
            next(r for r in document["rows"] if r["path"] == "a.mp4").update(change)
            self.file.write_text(json.dumps(document))
            data = self.load("--skip-unclear", "--apply", code=2)
            self.assertNotIn("unclear", data["errors"][0])
        self.assertEqual(self.labels(), {})

    def test_options_need_an_import_by_content(self):
        self.prepare()
        for options in (("--skip-unclear",), ("--row", self.source["a.mp4"])):
            self.cli("tags", "import", self.file, *options, code=2)
            target = self.base / "new.json"
            by_content = ("--match-by-content", *options)
            self.cli("tags", "export", *by_content, "--output", target, code=2)
            self.assertFalse(target.exists())
        data = self.load("--row", "x\x1b", code=2)
        self.assertEqual(data["errors"][0]["error"], "The file has no row 'x\\x1b'.")

    def test_each_clip_is_read_once(self):
        self.tag("a.mp4", "sunset")
        self.tag("x/a.mp4", "wave")
        self.tag("b.mp4", "boat")
        self.export()
        self.move()
        with patch.object(exchange, "digest", side_effect=exchange.digest) as digest:
            self.load(code=1)
        self.assertEqual(digest.call_count, 3)


if __name__ == "__main__":
    unittest.main()
