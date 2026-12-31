"""An option without a value is refused. It never means all clips or the current folder."""

import argparse
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort.cli import main, number, parser
from tests.test_searches import SearchFixture

BLANK = ("", "  ", "\t")
FIELDS = {"camera", "project", "client", "subject", "location", "shot_type"}
FIND = {"volume", "path", "tag", "exclude_tag", "since", "until", "search", "collection", *FIELDS}
CLIPS = {"volume", "clip"}
EXCHANGE = {*CLIPS, "collection"}
PATTERNS = {"prefer", "backup", "camera_original", "valuable_audio"}
# For each command, the options that select or protect clips or files.
SELECT = {
    "find": FIND,
    "review": {*FIND, *PATTERNS},
    "scan": {"exclude"},
    "history": {"volume"},
    "decide": {"volume", "collection"},
    "tag": {"volume", "collection"},
    "tags": EXCHANGE,
    "decisions": EXCHANGE,
    "export": {*EXCHANGE, "range_tag", "range_search"},
    "archive": {*EXCHANGE, "saved_search"},
    "analyze": CLIPS,
    "duplicates": {*CLIPS, "keeper_volume", "prefer", "backup"},
    "compare": {"volume"},
    "quality": CLIPS,
    "redundancy": CLIPS,
    "rank": CLIPS,
    "plan": CLIPS,
    "web": CLIPS,
    "purge": {"volume"},
    "restore": {"volume", "batch"},
    "suggest-tags": CLIPS,
    "suggestions": CLIPS,
    "catalog": {"volume"},
}
# The other options with text. An empty one selects no clip, clears a field, or is refused.
OTHER = {
    "find": {"save_as", "keyword_counts_containing"},
    "review": {"save_as", "goal"},
    "decide": {"reason", "remind", "notes", *FIELDS},
    "tag": {"tag", "rename", "name", "notes", *FIELDS},
    "tags": {"row"},
    "scan": {"volume"},
    "inspect": {"dismiss", "restore"},
    "plan": {"goal"},
    "cache": {"approved_revision"},
    "quarantine": {"approved_revision"},
    "suggest-tags": {"model"},
    "suggestions": {"rename"},
}
# The arguments with text that are no option. Each is refused without a value. The tests below
# find an exception: a saved search from an old version can have an empty name.
TEXTS = {
    "history": {"id"},
    "decide": {"ids"},
    "tag": {"ids"},
    "collection rename": {"old", "new"},
    "collection delete": {"name"},
    "tags": {"input"},
    "decisions": {"input"},
    "export": {"input"},
    "compare": {"clip"},
    "reference": {"id"},
    "inspect": {"id"},
    "purge": {"ids"},
    "restore": {"ids"},
    "suggestions": {"ids"},
}
# The arguments that are a folder or a file. The walk below finds the options.
PATHS = {
    ("scan", "root"),
    ("batch run", "job"),
    ("plan show", "file"),
    ("organize", "source"),
    ("organize", "destination"),
}
PATTERN = "Give a pattern such as 'Backup/*', or leave the option out."
HELP = {
    **dict.fromkeys((*PATTERNS, "exclude"), PATTERN),
    "volume": "pyvidsort catalog stats lists the volumes.",
    "keeper_volume": "pyvidsort catalog stats lists the volumes.",
    "collection": "pyvidsort collection list shows the saved searches.",
    "saved_search": "pyvidsort collection list shows the saved searches.",
    "clip": "pyvidsort find lists the clips.",
    "path": "pyvidsort find lists the clips.",
    "tag": "pyvidsort find shows the keywords of each clip.",
    "range_tag": "pyvidsort find shows the keywords of each clip.",
    "exclude_tag": "pyvidsort find shows the keywords of each clip.",
    "batch": "pyvidsort restore --volume NAME lists the files with their batch.",
}


class OptionTests(SearchFixture):
    def commands(self):
        """Return a complete command for each use of an option, without the option itself."""
        self.first, _ = self.label()
        self.invoke("find", "--save-as", "best")
        self.out = self.home.parent / "out"
        self.out.mkdir()
        tags, choices = self.home.parent / "tags.json", self.home.parent / "choices.json"
        self.invoke("tags", "export", "--output", tags)
        self.invoke("decisions", "export", "--output", choices)
        new = ("--output", self.out / "new.json", "--format", "json")
        embed = ("tags", "embed", self.first, "--output", self.out / "new.mp4", "--preview")
        volume = ("--volume", "Test")
        return [
            ("scan", self.root, *volume),
            ("find",),
            ("find", "--save-as", "other"),
            ("review",),
            ("review", "--list", "--evidence", "exact", *volume),
            ("history",),
            ("decide", "--later", "--apply"),
            ("decide", self.first, "--later"),
            ("tag", "add", "--tag", "x", "--apply"),
            ("tag", "add", self.first, "--tag", "x"),
            ("tag", "merge", "--rename", "sunset", "dusk", "--apply"),
            ("tag", "release", "--apply"),
            ("tags", "export", *new),
            ("tags", "import", tags, "--apply"),
            ("tags", "import", tags, "--match-by-content", "--merge", "keep-local", "--apply"),
            ("tags", "inspect", self.first, "--apply"),
            embed,
            ("decisions", "export", *new),
            ("decisions", "import", choices, "--apply"),
            ("export", "selects", *new),
            ("archive", "--dest", self.out, "--apply"),
            ("archive", "--dest", self.out, "--resume", "--preview"),
            ("analyze", *volume),
            ("duplicates", *volume),
            ("duplicates", "--similar", "--clip", "edit.mp4", "--clip", "master.mp4", *volume),
            ("compare", "edit.mp4", "master.mp4", "--overlap", *volume),
            ("quality", *volume),
            ("redundancy", *volume),
            ("rank", *volume),
            ("plan", *volume),
            ("plan", "--out", self.out / "plan.json", *volume),
            ("web", *volume),
            ("web", "--library", *volume),
            ("purge", *volume),
            ("restore", *volume),
            ("restore", "--apply", *volume),
            ("suggest-tags", "--model", "gemma3:4b", "--apply"),
            ("suggestions", "list"),
            ("suggestions", "clear", "--apply"),
            ("catalog", "retire"),
        ]

    def uses(self):
        """Return each command with the name of each option that it can get without a value."""
        for command in self.commands():
            for name in sorted(SELECT[command[0]]):
                # Only a list with evidence compares files, and only for exact copies.
                if name in PATTERNS and (
                    "--similar" in command or command[0] == "review" and "--list" not in command
                ):
                    continue
                if command[0] == "archive" and name == "volume":
                    yield (*command, "--collection", "best"), name
                elif "--similar" not in command or name in CLIPS:
                    yield command, name

    def state(self, value):
        return "has only spaces" if value else "is empty"

    def error(self, command):
        """Run a command that must not change anything, and return what it says."""
        # A page has no report. Without the refusal, it would open here.
        if command[0] != "web":
            return self.refused(*command)
        before = self.dump()
        text = self.terminal(*command, code=2)
        self.assertEqual(self.dump(), before)
        return text

    def test_every_option_with_text_is_known_here(self):
        """A new option must be added to one of the lists above, and refused if it selects clips."""
        options, arguments = {}, {}
        for words, action in self.walk():
            # A path has its own test. Any other type can hide a text.
            if (
                action.type in (int, float, number, Path)
                or action.nargs == 0
                or action.choices
                or isinstance(action, argparse.BooleanOptionalAction)
            ):
                continue
            found = options if action.option_strings else arguments
            found.setdefault(" ".join(words), set()).add(action.dest)
        known = {
            name: SELECT.get(name, set()) | OTHER.get(name, set()) for name in {*SELECT, *OTHER}
        }
        self.assertEqual(options, known)
        self.assertEqual(arguments, TEXTS)

    def test_an_argument_without_a_value_is_refused_by_every_command(self):
        first, _ = self.label()
        self.invoke("suggestions", "list")  # Creates the tables.
        self.invoke("find", "--save-as", "best")
        out = self.home.parent / "out.json"
        volume = ("--volume", "Test")
        # Python 3.9 needs the arguments before the options.
        commands = (
            ("history", "id", (None,)),
            ("reference", "id", (None,)),
            ("inspect", "id", (None, "--evidence")),
            ("decide", "ids", (None, "--later")),
            ("decide", "ids", (first, None, "--later", "--apply")),
            ("tag", "ids", ("add", None, "--tag", "x")),
            ("collection rename", "old", (None, "other", "--apply")),
            ("collection rename", "new", ("best", None, "--apply")),
            ("collection delete", "name", (None, "--apply")),
            ("tags", "input", ("export", None, "--output", out)),
            ("tags", "input", ("import", None, "--apply")),
            ("tags", "input", ("inspect", None)),
            ("tags", "input", ("embed", None, "--output", out)),
            ("decisions", "input", ("export", None, "--output", out)),
            ("decisions", "input", ("import", None, "--apply")),
            ("export", "input", ("selects", None, "--output", out)),
            ("compare", "clip", ("edit.mp4", None, "--overlap", *volume)),
            ("purge", "ids", (None, *volume)),
            ("purge", "ids", (None, "--retire", *volume)),
            ("restore", "ids", (None, *volume)),
            ("suggestions", "ids", ("dismiss", None, "--apply")),
        )
        for name, argument, words in commands:
            for value in BLANK:
                with self.subTest(command=name, words=words, value=value):
                    values = [value if word is None else word for word in words]
                    error = self.refused(*name.split(), *values)
                    if argument == "input":
                        label, advice = {
                            "import": ("The import file", "Give the path to the JSON or CSV file"),
                            "inspect": ("The clip ID", "pyvidsort find lists the clips."),
                            "embed": ("The clip ID", "pyvidsort find lists the clips."),
                            "export": ("The extra argument", "name the new file with --output."),
                            "selects": ("The extra argument", "name the new file with --output."),
                        }[words[0]]
                        self.assertTrue(error.startswith(f"{label} {self.state(value)},"), error)
                        self.assertIn(advice, error)
        self.assertFalse(out.exists())
        self.assertEqual(
            {(name, argument) for name, argument, _ in commands},
            {(name, argument) for name in TEXTS for argument in TEXTS[name]},
        )

    def test_an_option_without_a_value_is_refused_by_every_command(self):
        used = set()
        for command, name in self.uses():
            used.add((command[0], name))
            option, help = "--" + name.replace("_", "-"), HELP.get(name, "leave the option out.")
            for value in BLANK:
                with self.subTest(command=command[:2], option=option, value=value):
                    # A repeatable option also has the value that the command has already.
                    text = self.error((*command, f"{option}={value}"))
                    self.assertIn(
                        f"{option} {self.state(value)}, so the command did nothing. ", text
                    )
                    self.assertTrue(text.endswith((help, help + "\n")), text)
        self.assertEqual(used, {(name, option) for name in SELECT for option in SELECT[name]})
        self.assertEqual(list(self.out.iterdir()), [])

    def test_an_empty_option_is_refused_before_the_catalog_is_opened(self):
        uses = list(self.uses())
        self.home = self.home.parent / "new"
        for command, name in uses:
            for value in BLANK:
                with self.subTest(command=command[:2], option=name, value=value):
                    self.terminal(*command, f"--{name.replace('_', '-')}={value}", code=2)
                    self.assertFalse(self.home.exists())
        card = self.home.parent / "  "
        card.mkdir()
        for command in (("scan", card), ("scan", self.root, "--volume", "  ")):
            with self.subTest(command=command):
                text = self.terminal(*command, code=2)
                self.assertIn("The name of a new volume needs more", text)
                self.assertFalse(self.home.exists())

    def walk(self, command=None, words=()):
        """Return each argument and option, with the words of its command."""
        for action in (command or parser())._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    yield from self.walk(child, (*words, name))
            else:
                yield words, action

    def stopped(self, *args):
        """Run a command that the parser must refuse, and return what it says."""
        text = io.StringIO()
        home = patch.dict(os.environ, {"PYVIDSORT_HOME": str(self.home.parent / "new")})
        with home, redirect_stderr(text), self.assertRaises(SystemExit) as stop:
            main([*map(str, args)])
        self.assertFalse((self.home.parent / "new").exists())
        self.assertEqual(stop.exception.code, 2)
        return " ".join(text.getvalue().split())

    def test_a_path_without_a_value_is_refused_by_every_command(self):
        names = set()
        for words, action in self.walk():
            if action.type is not Path:
                continue
            if not action.option_strings:
                names.add((words[0], action.dest))
                continue
            for value in BLANK:
                option = action.option_strings[0]
                with self.subTest(command=words, option=option, value=value):
                    text = self.stopped(*words, f"{option}={value}")
                    self.assertIn(f"argument {option}: the path {self.state(value)}, so", text)
        self.assertEqual(names, {(words.split()[0], name) for words, name in PATHS})
        for words, name in PATHS:
            for value in BLANK:
                with self.subTest(command=words, name=name, value=value):
                    first = [self.root] if name == "destination" else []
                    text = self.stopped(*words.split(), *first, value)
                    self.assertIn(f"argument {name}: the path {self.state(value)}, so", text)

    def test_a_dot_still_means_the_current_folder(self):
        first, _ = self.label()
        self.invoke("decide", first, "--keep")
        folder = self.home.parent / "here"
        folder.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        self.stopped("archive", "--clip", first, "--dest", "", "--apply")
        self.stopped("organize", self.root, "", "--apply")
        self.assertEqual(list(folder.iterdir()), [])
        self.invoke("archive", "--clip", first, "--dest", ".", "--apply")
        self.assertEqual([path.name for path in folder.iterdir()], ["Test"])
        os.chdir(self.root)
        self.assertEqual(self.invoke("scan", ".", "--volume", "Test")["root"], str(self.root))

    def test_an_empty_work_directory_of_the_environment_is_refused(self):
        folder = self.home.parent / "here"
        folder.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        for value in BLANK:
            text = io.StringIO()
            with (
                self.subTest(value=value),
                redirect_stderr(text),
                redirect_stdout(io.StringIO()),
                patch.dict(os.environ, {"PYVIDSORT_HOME": value}),
            ):
                self.assertEqual(main(["find"]), 2)
                self.assertIn(f"PYVIDSORT_HOME {self.state(value)}, so", text.getvalue())
                self.assertEqual(main(["find", "--work-dir", str(self.home), "--limit", "1"]), 0)
        self.assertEqual(list(folder.iterdir()), [])

    def test_a_job_with_an_empty_path_or_pattern_does_nothing(self):
        job = self.home.parent / "job.json"

        def write(**root):
            root = {"name": "Test", "path": str(self.root), **root}
            job.write_text(json.dumps({"schema": 1, "stages": ["scan"], "roots": [root]}))

        for value in BLANK:
            for root in ({"path": value}, {"exclude": [value]}, {"exclude": ["x", value]}):
                with self.subTest(root=root):
                    write(**root)
                    error = self.refused("batch", "run", job)
                    self.assertIn("of 'Test' in the job is empty, so the job did nothing.", error)
        self.assertFalse((self.home / "batches.sqlite").exists())
        write(exclude=["x"])
        self.assertEqual(self.invoke("batch", "run", job)["stages"][0]["state"], "ok")

    def test_one_empty_value_of_several_is_refused(self):
        for command in (
            ("find", "--tag", "sunset", "--tag", ""),
            ("find", "--any-tag", "--tag", "", "--tag", "sunset"),
            ("find", "--exclude-tag", "sunset", "--exclude-tag", ""),
            ("find", "--collection", "best", "--camera", ""),
            ("export", "selects", "--range-tag", "sunset", "--range-tag", ""),
            ("duplicates", "--volume", "Test", "--backup", "Backup/*", "--backup", ""),
            ("duplicates", "--volume", "Test", "--prefer", "", "--prefer", "Best/*"),
            ("scan", self.root, "--volume", "Test", "--exclude", "a", "--exclude", ""),
        ):
            with self.subTest(command=command):
                self.assertIn("is empty, so the command did nothing.", self.refused(*command))

    def test_an_empty_clip_id_is_refused(self):
        self.label()
        self.invoke("suggestions", "list")  # Creates the tables.
        for value in BLANK:
            for command in (("history",), ("reference",), ("inspect", "--evidence")):
                with self.subTest(command=command, value=value):
                    error = self.refused(*command, value)
                    self.assertTrue(error.startswith("The clip ID "), error)
                    self.assertIn("pyvidsort find lists the clips.", error)
            # Python 3.9 needs the ID before the options.
            for command, *more in (
                (("decide",), "--later"),
                (("tag", "add"), "--tag", "x"),
                (("tags", "inspect"),),
                (("restore",), "--volume", "Test"),
                (("purge",), "--volume", "Test"),
                (("suggestions", "dismiss"), "--apply"),
            ):
                with self.subTest(command=command, value=value):
                    self.refused(*command, value, *more)
        # The paths of compare are no option.
        error = self.refused("compare", "edit.mp4", "", "--volume", "Test", "--overlap")
        self.assertNotIn("--clip is empty", error)

    def test_an_empty_list_of_paths_selects_no_clip(self):
        paths = self.home.parent / "paths.txt"
        for text in ("", "\n  \n"):
            paths.write_text(text)
            self.refused("decide", "--later", "--volume", "Test", "--paths-from", paths, "--apply")

    def test_a_volume_can_have_a_name_of_spaces(self):
        with self.db:
            self.db.execute("UPDATE roots SET name='  '")
            self.db.execute("UPDATE clips SET root='  '")
        self.assertEqual(self.invoke("find", "--volume", "  ")["files"], 2)
        self.assertEqual(self.invoke("history", "--volume", "  ")["files"], 0)
        self.assertEqual(self.invoke("restore", "--volume", "  ")["entries"], [])
        self.assertIn("--volume has only spaces", self.refused("find", "--volume", " "))
        self.invoke("find", "--volume", "  ", "--save-as", "best")
        text = self.terminal("collection", "list")
        self.assertIn("pyvidsort find --volume '  '", text)

    def test_an_empty_text_still_clears_a_field(self):
        first, second = self.label()
        self.invoke("tag", "add", second, "--project", "")
        self.assertEqual(self.invoke("find", "--project", "Harbor")["files"], 0)
        self.invoke("decide", first, "--keep", "--reason", "sharp")
        self.invoke("decide", first, "--keep", "--reason", "", "--camera", " ")
        data = self.invoke("find", "--choice", "keep")["items"][0]["data"]
        self.assertEqual((data["reason"], data["camera"]), ("", ""))
        self.invoke("decide", first, "--later", "--remind", "2020-01-01")
        self.assertEqual(self.invoke("find", "--due")["files"], 1)
        self.invoke("decide", first, "--later", "--remind", "")
        self.assertEqual(self.invoke("find", "--due")["files"], 0)

    def test_a_scan_with_an_empty_volume_name_uses_the_folder_name(self):
        card = self.home.parent / "card"
        card.mkdir()
        (card / "clip.mp4").write_bytes(b"clip")
        self.assertEqual(self.invoke("scan", card, "--volume", "")["volume"], "card")

    def test_a_new_volume_needs_more_than_spaces_as_its_name(self):
        card = self.home.parent / "  "
        card.mkdir()
        (card / "clip.mp4").write_bytes(b"clip")
        for command in (("scan", card), ("scan", card, "--volume", "\t"), ("scan", card, "-r")):
            with self.subTest(command=command):
                self.assertIn("The name of a new volume needs more", self.refused(*command))
        self.assertEqual(self.invoke("scan", card, "--volume", "card")["volume"], "card")
        # An earlier version could give this name. The volume and its labels stay in reach.
        with self.db:
            self.db.execute("UPDATE roots SET name='  ' WHERE name='card'")
            self.db.execute("UPDATE clips SET root='  ' WHERE root='card'")
        for command in (("scan", card), ("scan", card, "--volume", "  ")):
            with self.subTest(command=command):
                self.assertEqual(self.invoke(*command)["volume"], "  ")
        self.assertEqual(self.invoke("find", "--volume", "  ")["files"], 1)

    def test_a_saved_search_without_a_name_needs_a_new_name(self):
        self.label()
        self.insert("", '{"favorite": true}')
        self.assertIn("--collection is empty", self.refused("find", "--collection", ""))
        self.terminal("collection", "rename", "", "best", "--apply")
        self.assertEqual(self.invoke("find", "--collection", "best")["files"], 1)

    def test_an_empty_field_of_the_page_is_no_filter(self):
        first, _ = self.label()
        self.launch(library_only=True)
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}

        def send(status=200, **body):
            data = json.dumps(body)
            response, _, data = self.request("/api/library", headers, data, "POST")
            self.assertEqual(response, status, data)
            return json.loads(data)

        # The page sends all its fields, and shows how many clips it found.
        fields = ("collection", "search", "camera", "project", "since", "until", "choice")
        for name in fields:
            self.assertEqual(send(action="find", **{name: ""})["files"], 2)
        # The same fields with text do filter.
        for name in ("search", "camera", "project"):
            self.assertEqual(send(action="find", **{name: "nothing"})["files"], 0, name)
        self.assertEqual(send(action="find", since="2999-01-01")["files"], 0)
        self.assertEqual(send(action="find", until="1971-01-01")["files"], 0)
        # A person can type only spaces. The page does not save them as a filter.
        for name in ("search", "camera", "project", "since", "until"):
            self.assertEqual(send(action="find", **{name: "  "})["files"], 2)
        send(action="find", save="spaces", **dict.fromkeys(("search", "camera", "project"), "  "))
        self.assertEqual(self.saved()["spaces"], {"volume": "Test", "include_offline": True})
        self.insert("old", '{"search": ""}')
        error = send(409, action="find", collection="old")["error"]
        self.assertIn("The collection 'old' has no value for --search, so nothing", error)
        for name in ("tags", "exclude"):
            self.assertEqual(send(action="find", **{name: []})["files"], 2)
            send(400, action="find", **{name: ["  "]})
        self.assertIn("Unknown collection", send(409, action="find", collection="  ")["error"])
        # What copies, exports or changes clips has their IDs, never a filter.
        before = self.dump()
        for action in ("archive", "selects", "preview"):
            for ids in (None, {}, [], "", "  "):
                send(400, action=action, ids=ids, tags=["x"])
            send(409, action=action, ids={"": 0}, tags=["x"])
        for ids in ([], ["", ""], ["", first]):
            self.assertIn("error", send(400 if len(set(ids)) < 2 else 409, action="pair", ids=ids))
        self.assertEqual(self.dump(), before)
