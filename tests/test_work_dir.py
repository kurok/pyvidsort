"""A printed command works as it is for a person who uses --work-dir."""

import json
import os
import re
import shlex
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import web
from pyvidsort.cleanup import describe_damage
from pyvidsort.cli import main, parser
from pyvidsort.commands import naming, shell
from pyvidsort.web_plans import incomplete
from tests import test_plan_refusals as refusals
from tests.test_commands import PRINTED, read_by_shells

# What follows a command inside of a sentence.
SENTENCE = re.compile(r" (?:lists|shows|with (?:new|your) filters|in the terminal|before you)\b.*")


class PrintedCommands(refusals.Commands, unittest.TestCase):
    """The folders and the volume have names that sh or zsh would change without quotes."""

    volume = "=ls it's"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home, self.root = self.base / "=w it's $HOME", self.base / "=media x"
        (self.root / "x").mkdir(parents=True)
        self.option = shell(["--work-dir", str(self.home)])
        # Nothing may use the catalog that a command without the option would find.
        self.addCleanup(lambda: self.assertFalse((self.base / "other").exists()))
        for name in ("a.mp4", "=b.mp4"):
            for path in (self.root / name, self.root / "x" / name):
                path.write_bytes(name.encode())
        self.scan()

    def ids(self):
        return {i["path"]: i["id"] for i in self.report("find")["items"]}

    def lines(self, text):
        """Return each printed command of a text, without the rest of its sentence."""
        found = [text[m.start() :].partition("\n")[0] for m in PRINTED.finditer(text)]
        self.assertTrue(found, text)
        ends = [PRINTED.search(line, 1) for line in found]
        return [SENTENCE.sub("", line[: end and end.start()]) for line, end in zip(found, ends)]

    def paste(self, line, code=0, **names):
        """Let each shell read a command, then run it. A person fills in names in capitals."""
        self.assertIn(self.option, line)
        words = shlex.split(line)[1:]
        for shell_name, result in read_by_shells(line).items():
            self.assertEqual(result, (words, b""), shell_name)
        return self.terminal(*(names.get(word, word) for word in words), code=code, printed=True)

    def paste_all(self, text, count, code=0, **names):
        lines = self.lines(text)
        self.assertEqual(len(lines), count, text)
        return [self.paste(line, code, **names) for line in lines]

    def test_labels_and_their_history(self):
        uid = self.ids()["a.mp4"]
        text = self.terminal("tag", "add", uid, "--tag", "harbor", "--apply")
        self.paste_all(text, 1)
        self.assertEqual(self.report("find", "--tag", "harbor")["files"], 0)
        text = self.terminal("tag", "undo", "nothing", "--apply", code=2)
        self.paste_all(text, 1, CLIP_ID=uid)
        (self.base / "copy").mkdir()
        text = self.terminal("archive", "--favorite", "--dest", self.base / "copy", code=2)
        self.paste_all(text, 1, CLIP_ID=uid)
        text = self.terminal("tag", "release", "mark-0", code=2)
        self.paste_all(text, 1)
        text = self.terminal("tag", "release", uid, "--earlier", code=2)
        self.assertIn("--earlier ends only holds", text)
        self.paste_all(text, 2)
        text = self.terminal("tag", "release", "nothing", "--earlier", code=2)
        self.paste_all(text, 1)
        text = self.terminal("tag", "release", uid, uid, "--earlier", code=2)
        self.paste_all(text, 1)
        text = self.terminal("tag", "undo", "mark-0", "mark-1", code=2)
        self.paste_all(text, 1)

    def test_options_without_a_value(self):
        for option in (["--favorite", "--volume"], ["--clip"], ["--collection"]):
            with self.subTest(option=option):
                words = ("archive", "--dest", self.base / "copy", *option, "")
                self.paste_all(self.terminal(*words, code=2), 1)
        self.paste_all(self.terminal("find", "--tag", "", code=2), 1)
        text = self.terminal("restore", "--volume", self.volume, "--batch", "", code=2)
        self.paste_all(text, 1, NAME=self.volume)

    def test_saved_searches(self):
        self.terminal("find", "--tag", "=ls", "--save-as", "=best")
        self.paste_all(self.terminal("collection", "list"), 1)
        self.paste_all(self.terminal("find", "--collection", "none", code=2), 1)
        text = self.terminal("find", "--tag", "x", "--save-as", "=best", "--replace")
        self.paste_all(text, 1)
        self.paste_all(self.terminal("collection", "rename", "=best", "new $one", "--apply"), 1)
        self.paste_all(self.terminal("collection", "delete", "=best", "--apply"), 1)
        (entry,) = self.report("collection", "list")["collections"]
        self.assertEqual((entry["name"], entry["filters"]["tag"]), ("=best", ["=ls"]))
        for words, code, count, after in (
            (("collection", "list"), 1, 2, 0),
            (("find", "--collection", "=best"), 2, 1, 1),
        ):
            # The first printed command saves the search again, so nothing is damaged after it.
            with refusals.closing(refusals.sqlite3.connect(self.home / "review.sqlite")) as db, db:
                db.execute("UPDATE collections SET filters='{'")
            text = self.terminal(*words, code=code)
            self.paste_all(text, count, after, NAME="=best", FILTERS="--tag=y")

    def saved(self):
        return {c["name"]: c["filters"] for c in self.report("collection", "list")["collections"]}

    def test_the_command_that_replaces_a_search_has_the_new_filters(self):
        """A command without them would work, and the search would then find every clip."""
        filters = ["--tag", "it's x", "--tag=-y", "--rating-min", 4, "--favorite"]
        new = {"tag": ["it's x", "-y"], "rating_min": 4, "favorite": True}
        for kind in ("find", "review"):
            with self.subTest(kind=kind):
                self.terminal("find", "--tag", "old", "--save-as", "=best")
                text = self.terminal(kind, *filters, "--save-as", "=BEST", code=2)
                self.assertEqual(self.saved(), {"=best": {"tag": ["old"]}})
                self.paste_all(text, 1)
                self.assertEqual(self.saved(), {"=best": new})
                self.terminal("collection", "delete", "=best", "--apply")
        self.terminal("find", "--tag", "old", "--save-as", "best")
        # Nobody can type this filter, so there is no command.
        text = self.terminal("find", "--search", "a\x9bb", "--save-as", "best", code=2)
        self.assertEqual(PRINTED.findall(text), [])
        self.assertIn("in the terminal with --replace", text)
        text = self.terminal("find", "--tag", "x", "--save-as", "best", "--redact", code=2)
        self.assertNotIn("--tag", text)

    def test_a_command_for_unknown_filters_does_nothing_without_them(self):
        text = self.terminal("find", "--collection", "none", code=2)
        for name in ("empty", "damaged"):
            if name == "damaged":
                with refusals.closing(refusals.sqlite3.connect(self.home / "review.sqlite")) as db:
                    db.execute("UPDATE collections SET filters='{'")
                    db.commit()
                text = self.terminal("collection", "list", code=1)
            with self.subTest(name=name):
                (line, *_) = self.lines(text)
                before = self.report("collection", "list", code=int(name == "damaged"))
                with self.assertRaises(SystemExit) as stop:
                    self.paste(line, NAME="best")
                self.assertEqual(stop.exception.code, 2)
                after = self.report("collection", "list", code=int(name == "damaged"))
                self.assertEqual(before, after)
                self.paste(line, NAME="best", FILTERS="--tag=x")
                self.assertEqual(self.saved(), {"best": {"tag": ["x"]}})

    def test_a_page_says_how_to_scan_again(self):
        """No page shows the folder of a volume, so a person adds it."""
        with naming(parser().parse_args(["web", "--volume", "x", "--work-dir", str(self.home)])):
            texts = [incomplete(self.volume), describe_damage(self.volume, ["a"], "x")]
            unreadable = incomplete("a\x07b")
        for text in texts:
            self.assertIn("FOLDER stands for the folder of this volume.", text)
            self.paste_all(text, 1, FOLDER=str(self.root))
            self.assertEqual(self.report("find")["files"], 4)
        self.assertIn("NAME stands for the volume name.", unreadable)
        self.assertNotIn("\x07", unreadable)

    def test_a_folder_that_cannot_be_shown_is_explained_once(self):
        self.home = self.base / "w\x07x"
        self.scan()
        note = "NAME stands for your work directory. Its path has a character"
        uid = self.ids()["a.mp4"]
        for words, code in (
            (("tag", "add", uid, "--tag", "x", "--apply"), 0),
            (("tag", "undo", "nothing", "--apply"), 2),
            (("find", "--collection", "none"), 2),
        ):
            with self.subTest(words=words):
                text = self.terminal(*words, code=code)
                self.assertIn("--work-dir NAME", text)
                self.assertEqual(text.count(note), 1, text)
                self.assertIn("w\\x07x'. Put the real path in place of NAME.\n", text)
                self.assertNotIn("\x07", text)
        # No command, no explanation. A report for a script stays valid.
        self.assertNotIn("NAME", self.terminal("find"))
        self.assertTrue(self.report("tag", "add", uid, "--tag", "y", "--apply")["applied"])

    def test_a_closed_or_broken_stream_changes_no_result(self):
        """The explanation of NAME comes after the work, so it must not turn it into a failure."""
        self.home = self.base / "w\x07é"
        self.scan()
        uid = self.ids()["a.mp4"]
        place = ["--work-dir", str(self.home)]
        add, bad = ["tag", "add", uid, "--apply", "--tag"], ["find", "--collection", "none"]

        class Gone(refusals.io.StringIO):
            """The reader of the pipe ends at this text."""

            def __init__(self, end):
                super().__init__()
                self.end, self.gone = end, False

            def write(self, text):
                self.gone = self.gone or self.end in text
                if self.gone:
                    raise BrokenPipeError(32, "Broken pipe")
                return super().write(text)

        ascii_only = refusals.io.TextIOWrapper(refusals.io.BytesIO(), encoding="ascii")
        for name, words, streams, code in (
            ("no stdout", [*add, "x"], {"stdout": None}, 0),
            ("no stderr", bad, {"stderr": None}, 2),
            ("gone at the command", [*add, "y"], {"stdout": Gone("--work-dir NAME")}, 2),
            ("only ASCII", [*add, "w"], {"stdout": ascii_only}, 0),
            ("gone at the explanation", [*add, "z"], {"stdout": Gone("NAME stands for")}, 0),
        ):
            with self.subTest(name):
                both = {"stdout": refusals.io.StringIO(), "stderr": refusals.io.StringIO()}
                with patch.multiple("sys", **{**both, **streams}):
                    self.assertEqual(main([*words, *place]), code)
        for tag in "wxyz":
            self.assertEqual(self.report("find", "--tag", tag)["files"], 1)

    def test_a_removed_current_folder_is_a_normal_error(self):
        self.addCleanup(os.chdir, os.getcwd())
        for more in ((), ("--json",)):
            gone = self.base / "gone"
            gone.mkdir()
            os.chdir(gone)
            gone.rmdir()
            out, err = refusals.io.StringIO(), refusals.io.StringIO()
            with self.subTest(more=more), patch("sys.stdout", out), patch("sys.stderr", err):
                self.assertEqual(main(["find", "--work-dir", "rel", *more]), 2)
            if more:
                report = json.loads(out.getvalue())
                self.assertEqual((report["status"], len(report["errors"])), ("error", 1))
                self.assertEqual(err.getvalue(), "")
            else:
                self.assertTrue(err.getvalue().startswith("Error: "), err.getvalue())
                self.assertEqual(out.getvalue(), "")

    def test_scans_and_volumes(self):
        text = self.terminal("duplicates", "--volume", "none", code=2)
        self.assertIn(self.volume, self.paste_all(text, 1)[0])
        with refusals.closing(refusals.sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE roots SET complete=0")
        self.terminal("duplicates", "--volume", self.volume, code=2)
        self.scan()
        self.root.rename(self.base / "away")
        self.paste_all(self.terminal("catalog", "retire", "--volume", self.volume), 1)
        text = self.terminal("catalog", "retire", "--volume", self.volume, code=2)
        self.assertIn("was retired", text)
        self.paste_all(text, 1)

    def test_copies_of_a_held_clip(self):
        self.terminal("decide", self.ids()["a.mp4"], "--keep")
        text = self.terminal("duplicates", "--volume", self.volume, "--exact")
        self.assertIn("'x/a.mp4'", self.paste_all(text, 1)[0])
        text = self.terminal(
            "review", "--volume", self.volume, "--list", "--goal", "1GiB", "--evidence", "exact"
        )
        self.assertIn("Identical: 'x/a.mp4'", self.paste_all(text, 1)[0])

    def test_refusals_and_quarantine(self):
        uid = self.ids()["x/a.mp4"]
        self.terminal("decide", uid, "--reject")
        text = self.terminal("restore", "--volume", self.volume)
        self.assertEqual(PRINTED.findall(text), [])
        self.quarantine()
        text = self.terminal("restore", "--volume", self.volume)
        (run_id,) = [r["id"] for r in self.report("restore", "--volume", self.volume)["entries"]]
        self.paste_all(text, 1, ID=run_id)
        self.terminal("restore", "--volume", self.volume, run_id, "--apply")
        self.scan()
        uid = self.ids()["x/a.mp4"]
        self.terminal("decide", uid, "--reject")
        (self.root / "x" / "a.keep").touch()
        self.scan()
        text, _ = self.refused()
        self.paste_all(text, 1)
        self.assertEqual(self.report("find", "--choice", "reject")["files"], 0)
        self.terminal("decide", self.ids()["a.mp4"], "--protect")

    def test_a_relative_folder_works_from_any_other_folder(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        home, self.home = self.home, self.home.relative_to(self.base)
        text = self.terminal("tag", "add", self.ids()["a.mp4"], "--tag", "x", "--apply")
        os.chdir(self.root)
        self.paste_all(text, 1)
        self.home = home
        self.assertEqual(self.report("find", "--tag", "x")["files"], 0)

    def test_redacted_and_short_reports_do_not_name_the_folder(self):
        uid = self.ids()["a.mp4"]
        self.terminal("decide", uid, "--keep")
        words = ("duplicates", "--volume", self.volume, "--exact")
        for more in ((*words, "--redact"), ("tag", "undo", "nothing", "--redact")):
            code = 2 if "undo" in more else 0
            self.assertNotIn(str(self.home), self.terminal(*more, code=code))
        with (
            patch.dict(os.environ, {"PYVIDSORT_HOME": str(self.home)}),
            patch("sys.stdout", new_callable=refusals.io.StringIO) as out,
        ):
            self.assertEqual(main([*words]), 0)
        (line,) = self.lines(out.getvalue())
        self.assertEqual(shlex.split(line)[-2:], ["--path", "x/a.mp4"])

    def test_pages_of_a_server(self):
        """Start the server as the web command does, and copy the commands that its pages get."""
        self.terminal("decide", self.ids()["a.mp4"], "--keep")
        uid = self.ids()["x/a.mp4"]
        self.terminal("decide", uid, "--reject")
        (self.root / "x" / "a.keep").touch()
        self.scan()
        started, servers = threading.Event(), []

        class Server(web.Server):
            def __init__(self, *args, **options):
                super().__init__(*args, **options)
                servers.append(self)
                started.set()

        words = ["web", "--volume", self.volume, "--workspace", "--allow-cleanup"]
        words += ["--work-dir", str(self.home)]
        with patch.object(web, "Server", Server), patch("sys.stdout", refusals.io.StringIO()):
            thread = threading.Thread(target=main, args=(words,), daemon=True)
            thread.start()
            self.assertTrue(started.wait(20))
            self.server = servers[0]
            self.auth = {"X-Review-Token": self.server.token}
            try:
                _, reply = self.post("/api/batch", {"action": "list"})
                body = {"action": "storage", "goal": "1GiB", "evidence": "exact"}
                _, queue = self.post("/api/library", body)
            finally:
                self.server.expires = 0  # The loop of the command ends.
                thread.join(20)
                del self.server
        self.assertFalse(thread.is_alive())
        (row,) = [row for row in reply["rows"] if row["path"] == "x/a.mp4"]
        self.assertIn("Protected: companion, hold marker", row["blocked"])
        self.paste_all(row["blocked"], 1)
        self.assertEqual(self.report("find", "--choice", "reject")["files"], 0)
        for name in ("command", "compare_command"):
            self.paste(queue[name])


if __name__ == "__main__":
    unittest.main()
