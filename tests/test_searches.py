"""Saved searches: list, use, replace, rename and delete them, also damaged ones."""

import fcntl
import io
import json
import os
import shlex
import shutil
import sqlite3
import unicodedata
from contextlib import closing, redirect_stderr, redirect_stdout
from unittest import skipUnless
from unittest.mock import patch

from pyvidsort import catalog, library, searches
from pyvidsort.cli import main
from tests.test_commands import read_by_shells
from tests.test_web import ReviewFixture

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

DEEP = "[" * 100_000
# Filters that this version cannot use. The search would fail, or find too much.
DAMAGED = (
    "",
    "null",
    "[]",
    "not json",
    DEEP,
    b'{"search": "\xff',
    '{"search": "a\x07b"',
    '{"rating_min": "4"}',
    '{"rating_min": 9}',
    '{"min_width": Infinity}',
    '{"favorite": 1}',
    '{"tag": "sunset"}',
    '{"tag": [1]}',
    '{"choice": "maybe"}',
    '{"volume": null}',
    '{"faces": "Kim"}',
)
# The text as typed, and the name as saved.
NAMES = (
    ("Summer Trip", "summer trip"),
    ("  coast ", "coast"),
    ("it's", "it's"),
    ('6" lens', '6" lens'),
    ("both ' and \"", "both ' and \""),
    ("$HOME `x` !! \\n *", "$home `x` !! \\n *"),
    ("-b", "-b"),
    ("--json", "--json"),
    ("-5", "-5"),
    # In zsh, a word such as =ls stands for the path of a program.
    ("=ls", "=ls"),
    ("=Best", "=best"),
    ("-a==ls:=ls", "-a==ls:=ls"),
    ("Cafe\u0301", "caf\u00e9"),
    ("STRASSE", "strasse"),
    ("\u65c5\u884c", "\u65c5\u884c"),
    ("n" * 250, "n" * 250),
    # The terminal must not print these as they are.
    ("del\x7f", "del\x7f"),
    ("csi\x9b31m", "csi\x9b31m"),
    ("bidi\u202egnp", "bidi\u202egnp"),
    ("\U0001f468\u200d\U0001f467", "\U0001f468\u200d\U0001f467"),
)


class SearchFixture(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.invoke("find")  # Creates the tables.

    def terminal(self, *args, code=0):
        self.settle()
        out, err = io.StringIO(), io.StringIO()
        # The folder comes from the environment, because a name after two dashes ends the options.
        home = {"PYVIDSORT_HOME": str(self.home)}
        with redirect_stdout(out), redirect_stderr(err), patch.dict(os.environ, home):
            status = main([*map(str, args)])
        text = out.getvalue() + err.getvalue()
        self.assertEqual(status, code, text)
        for line in text.splitlines():
            self.assertTrue(line.isprintable(), ascii(line))
        return text

    def invoke(self, *args, code=0):
        # A name after two dashes ends the options. Python 3.9 needs a clip ID before them.
        end = args.index("--") if "--" in args else len(args)
        report = json.loads(self.terminal(*args[:end], "--json", *args[end:], code=code))
        self.assertEqual(report["schema"], 1)
        return report

    def follow(self, command):
        """Run a command that the program printed, as a shell would."""
        program, *words = shlex.split(command)
        self.assertEqual(program, "pyvidsort")
        for name, result in read_by_shells(command).items():
            self.assertEqual(result, (words, b""), (name, command))
        return self.terminal(*words)

    def refused(self, *args):
        """Run a command that must not change anything. Return its error."""
        before = self.dump()
        report = self.invoke(*args, code=2)
        self.assertEqual(report["status"], "error")
        text = report["errors"][0]["error"]
        self.assertIn(text, self.terminal(*args, code=2))
        self.assertEqual(self.dump(), before)
        return text

    def dump(self):
        """Return everything in both databases, as one list of lines each."""
        result = {}
        for name in ("review.sqlite", "catalog.sqlite"):
            with closing(sqlite3.connect(self.home / name)) as db:
                db.text_factory = bytes
                tables = [
                    row[0].decode()
                    for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                ]
                result[name] = {
                    table: sorted(map(repr, db.execute(f'SELECT * FROM "{table}"')))
                    for table in tables
                }
        return result

    def saved(self):
        with library.connect(self.home) as db:
            return {row.name: row.filters for row in searches.load(db)}

    def insert(self, name, filters):
        """Write a row as it can be in an old or damaged database."""
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            values = [
                f"CAST(x'{value.hex()}' AS TEXT)" if isinstance(value, bytes) else "?"
                for value in (name, filters)
            ]
            texts = [value for value in (name, filters) if not isinstance(value, bytes)]
            db.execute(f"INSERT INTO collections VALUES({','.join(values)})", texts)

    def label(self):
        """Give the clips labels, a choice, a range and holds."""
        first, second = (item["id"] for item in self.invoke("find")["items"])
        self.invoke("tag", "add", first, "--tag", "sunset", "--rating", 4, "--favorite")
        self.invoke("tag", "add", first, "--in", 1, "--out", 2, "--name", "Coast")
        self.invoke("decide", first, "--keep")
        self.invoke("tag", "add", second, "--project", "Harbor", "--project-hold")
        return first, second


class SearchTests(SearchFixture):
    def test_a_used_name_is_refused_and_nothing_changes(self):
        report = self.invoke("find", "--volume", "Test", "--save-as", "Best")
        self.assertEqual(report["collection"]["name"], "best")
        self.assertEqual(report["collection"]["filters"], {"volume": "Test"})
        self.assertNotIn("before", report["collection"])
        for name in ("best", " BEST "):
            for kind in ("find", "review"):
                error = self.refused(kind, "--rating-min", 4, "--save-as", name)
                self.assertIn("The collection 'best' already exists. It did not change.", error)
                self.assertIn("--replace", error)
                self.assertNotIn("UNIQUE", error)
        self.assertEqual(self.saved(), {"best": {"volume": "Test"}})
        self.assertIn("Saved the collection 'two'", self.terminal("find", "--save-as", "two"))

    def test_the_list_shows_names_and_filters(self):
        self.assertEqual(self.invoke("collection", "list")["collections"], [])
        self.assertEqual(self.terminal("collection", "list"), "0 collections\n")
        self.terminal("find", "--tag", "sunset", "--tag=-wide", "--rating-min", 4, "--save-as", "b")
        self.terminal("find", "--search", "it's $5", "--save-as", "a")
        self.assertEqual(
            self.terminal("collection", "list"),
            "2 collections\n"
            "'a'\n  pyvidsort find --search 'it'\"'\"'s $5'\n"
            "'b'\n  pyvidsort find --tag sunset --tag=-wide --rating-min 4\n",
        )
        report = self.invoke("collection", "list")
        self.assertEqual(report["status"], "ok")
        self.assertEqual([row["name"] for row in report["collections"]], ["a", "b"])
        self.assertEqual(report["collections"][0]["filters"], {"search": "it's $5"})
        self.assertEqual(
            report["collections"][1]["filters"], {"tag": ["sunset", "-wide"], "rating_min": 4}
        )
        # A redacted report has no names.
        redacted = json.loads(self.terminal("collection", "list", "--redact"))
        self.assertEqual(redacted["collections_count"], 2)
        self.assertNotIn("collections", redacted)

    def test_the_list_works_while_the_drive_is_away(self):
        self.invoke("find", "--volume", "Test", "--save-as", "best")
        self.root.rename(self.home.parent / "away")
        self.assertIn("'best'", self.terminal("collection", "list"))
        self.terminal("collection", "delete", "best", "--apply")
        self.assertEqual(self.saved(), {})

    def test_replacing_needs_the_option_and_names_the_earlier_filters(self):
        self.invoke("find", "--volume", "Test", "--search", "edit", "--save-as", "best")
        self.invoke("find", "--save-as", "other")
        report = self.invoke("find", "--rating-min", 4, "--save-as", "BEST", "--replace")
        entry = report["collection"]
        self.assertEqual((entry["name"], entry["filters"]), ("best", {"rating_min": 4}))
        self.assertEqual(entry["before"]["filters"], {"volume": "Test", "search": "edit"})
        self.assertEqual(self.saved(), {"best": {"rating_min": 4}, "other": {}})
        # The report has the way back.
        self.assertIn("Replaced the collection 'best'", self.follow(entry["before"]["restore"]))
        self.assertEqual(self.saved()["best"], {"volume": "Test", "search": "edit"})
        text = self.terminal("review", "--resume", "--save-as", "best", "--replace")
        back = "pyvidsort find --volume Test --search edit --save-as best --replace"
        self.assertTrue(
            text.endswith(f"Replaced the collection 'best'\nTo go back: {back}\n"), text
        )
        self.assertEqual(self.saved()["best"], {"choice": "undecided"})
        # A saved search can be the start of its own replacement.
        self.terminal("find", "--collection", "best", "--due", "--save-as", "best", "--replace")
        self.assertEqual(self.saved()["best"], {"choice": "undecided", "due": True})

        self.assertIn("--save-as NAME", self.refused("find", "--replace"))
        error = self.refused("find", "--save-as", "bset", "--replace")
        self.assertIn("Unknown collection 'bset'. Saved: 'best', 'other'.", error)
        # A search that fails replaces nothing.
        self.refused("find", "--volume", "Unknown", "--save-as", "best", "--replace")
        self.refused("find", "--since", "soon", "--save-as", "best", "--replace")
        # The earlier filters are private, and a redacted report cannot name them.
        before = self.dump()
        self.terminal("find", "--save-as", "best", "--replace", "--redact", code=2)
        self.assertEqual(self.dump(), before)

    def test_interactive_review_names_the_replaced_filters(self):
        self.invoke("find", "--volume", "Test", "--save-as", "best")
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="q"),
        ):
            text = self.terminal("review", "--interactive", "--save-as", "best", "--replace")
        self.assertIn("pyvidsort find --volume Test --save-as best --replace", text)

    def test_deleting_changes_no_clip_label_choice_or_hold(self):
        self.label()
        self.invoke("find", "--tag", "sunset", "--save-as", "best")
        self.invoke("find", "--save-as", "other")
        media = {path.name: path.read_bytes() for path in self.root.iterdir()}
        before = self.dump()
        self.assertTrue(before["review.sqlite"]["library"])
        self.assertTrue(before["review.sqlite"]["labels"])
        self.assertTrue(before["review.sqlite"]["changes"])

        for option in ((), ("--preview",)):
            report = self.invoke("collection", "delete", "best", *option)
            self.assertFalse(report["applied"])
            text = self.terminal("collection", "delete", "best", *option)
            self.assertIn("Preview only", text)
            self.assertIn("pyvidsort find --tag sunset", text)
            self.assertIn("--apply", text)
            self.assertEqual(self.dump(), before)

        text = self.terminal("collection", "delete", "BEST", "--apply")
        restore = "pyvidsort find --tag sunset --save-as best"
        self.assertIn("Deleted the collection 'best'", text)
        self.assertIn("To save it again: " + restore, text)
        after = self.dump()
        rows, left = (d["review.sqlite"].pop("collections") for d in (before, after))
        self.assertEqual(left, [row for row in rows if "best" not in row])
        self.assertEqual(len(left), 1)
        # Without this one row, both databases are the same.
        self.assertEqual(after, before)
        before["review.sqlite"]["collections"] = rows
        self.assertEqual(media, {path.name: path.read_bytes() for path in self.root.iterdir()})

        self.assertIn("Unknown collection 'best'", self.refused("collection", "delete", "best"))
        self.assertIn("Unknown", self.refused("collection", "delete", "best", "--apply"))
        self.follow(restore)
        self.assertEqual(self.dump(), before)
        # A redacted report could not say how to save the search again.
        self.terminal("collection", "delete", "best", "--apply", "--redact", code=2)
        self.assertEqual(self.dump(), before)

    def test_renaming_keeps_the_filters_and_refuses_a_used_name(self):
        self.label()
        self.invoke("find", "--tag", "sunset", "--save-as", "best")
        self.invoke("find", "--volume", "Test", "--save-as", "coast")
        before = self.dump()
        text = self.terminal("collection", "rename", "best", "Sun Set")
        self.assertIn("Rename the collection 'best' to 'sun set'", text)
        self.assertIn("--apply", text)
        self.assertEqual(self.dump(), before)
        for option in ((), ("--apply",)):
            error = self.refused("collection", "rename", "best", "COAST", *option)
            self.assertIn("The collection 'coast' already exists. It did not change.", error)
            error = self.refused("collection", "rename", "best", "Best", *option)
            self.assertIn("has this name already", error)
            self.assertIn(
                "Unknown collection", self.refused("collection", "rename", "x", "y", *option)
            )
            self.refused("collection", "rename", "best", " ", *option)
        text = self.terminal("collection", "rename", "best", "Sun Set", "--apply")
        self.assertEqual(
            self.saved(), {"coast": {"volume": "Test"}, "sun set": {"tag": ["sunset"]}}
        )
        after = self.dump()
        after["review.sqlite"].pop("collections")
        expected = {name: dict(tables) for name, tables in before.items()}
        expected["review.sqlite"].pop("collections")
        self.assertEqual(after, expected)
        self.assertIn("Unknown collection 'best'", self.refused("find", "--collection", "best"))
        self.follow(text.split("To go back: ")[1])
        self.assertEqual(self.dump(), before)

    def test_every_name_can_be_saved_used_renamed_and_deleted(self):
        for typed, name in NAMES:
            with self.subTest(name=ascii(name)):
                with library.connect(self.home) as db, db:
                    db.execute("DELETE FROM collections")
                report = self.invoke("find", "--volume=Test", "--save-as=" + typed)
                self.assertEqual(report["collection"]["name"], name)
                self.assertEqual(self.saved(), {name: {"volume": "Test"}})
                other = unicodedata.normalize("NFD", typed.upper())
                if library.key(other) == name:
                    self.assertEqual(self.invoke("find", "--collection=" + other)["files"], 2)
                    self.refused("find", "--save-as=" + other)
                shown = self.terminal("collection", "list").splitlines()[1]
                self.assertEqual(shown, repr(name))
                # The spelling in the list works too.
                for spelling in (typed, name, shown[1:-1]):
                    self.assertEqual(self.invoke("find", "--collection=" + spelling)["files"], 2)
                    self.assertFalse(self.invoke("collection", "delete", "--", spelling)["applied"])
                    self.assertIn(shown, self.terminal("collection", "delete", "--", spelling))

                report = self.invoke("find", "--save-as=" + shown[1:-1], "--replace")
                self.assertEqual(self.saved(), {name: {}})
                back = report["collection"]["before"]["restore"]
                self.assertEqual(bool(back), name.isprintable())
                self.follow(back or "pyvidsort find")
                if back:
                    self.assertEqual(self.saved(), {name: {"volume": "Test"}})
                self.assertIn(shown, self.terminal("find", "--save-as=" + typed, "--replace"))

                report = self.invoke("collection", "rename", "--apply", "--", typed, "new")
                self.assertEqual(self.saved(), {"new": {}})
                back = report["collection"]["restore"]
                self.assertEqual(bool(back), name.isprintable())
                back = back or shlex.join(
                    ["pyvidsort", "collection", "rename", "--apply", "--", "new", typed]
                )
                self.follow(back)
                self.assertEqual(self.saved(), {name: {}})

                text = self.terminal("collection", "delete", "--apply", "--", shown[1:-1])
                self.assertEqual(self.saved(), {})
                self.assertEqual("To save it again: " in text, name.isprintable())
                if name.isprintable():
                    self.follow(text.split("To save it again: ")[1])
                    self.assertEqual(self.saved(), {name: {}})
                    self.terminal("collection", "delete", "--apply", "--", typed)

    def test_a_name_that_cannot_be_saved_is_refused(self):
        self.invoke("find", "--save-as", "best")
        # One Arabic ligature stands for 18 letters, so the saved name would be too long.
        for name in ("", "  ", "a\nb", "a\x1b[31m", "x" * 251, "\ufdfa" * 20, "a\udcff"):
            with self.subTest(name=ascii(name)):
                self.assertIn("collection", self.refused("find", "--save-as", name))
                self.assertIn("collection", self.refused("collection", "rename", "best", name))
                self.assertIn("Unknown", self.refused("collection", "delete", name))
                self.assertIn("Unknown", self.refused("find", "--save-as", name, "--replace"))

    def test_a_wrong_name_says_which_names_exist(self):
        self.label()
        out = self.home.parent / "out"
        out.mkdir()
        commands = (
            ("find", "--collection"),
            ("review", "--collection"),
            ("review", "--volume", "Test", "--list", "--collection"),
            ("tag", "add", "--tag", "x", "--apply", "--collection"),
            ("decide", "--later", "--apply", "--collection"),
            ("tags", "export", "--output", out / "tags.json", "--collection"),
            ("decisions", "export", "--output", out / "decisions.json", "--collection"),
            ("export", "selects", "--output", out / "selects.csv", "--collection"),
            ("archive", "--dest", out, "--apply", "--collection"),
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertIn("No collection is saved yet", self.refused(*command, "bset"))
        names = ["best", "bidi\u202egnp", "c", "d", "e", "f", "g"]
        for name in names:
            self.invoke("find", "--save-as", name)
        for command in commands:
            with self.subTest(command=command):
                error = self.refused(*command, "bs\u202eet")
                self.assertIn("Unknown collection 'bs\\u202eet'", error)
                self.assertIn("'best', 'bidi\\u202egnp', 'c', 'd', 'e' and 2 more", error)
                self.assertIn("pyvidsort collection list", error)
        self.assertEqual(list(out.iterdir()), [])

    def second_volume(self):
        """Add a volume with one clip that has the same name as a clip of the first one."""
        root = self.home.parent / "other"
        root.mkdir()
        clip = root / self.target.name
        clip.write_bytes(b"other clip")
        catalog.begin(self.db, "Other", root, False)
        with self.db:
            self.db.execute("UPDATE roots SET complete=1")
            self.db.execute(
                """INSERT INTO clips
                (root,path,generation,size,stamp,protections,companions,metadata)
                SELECT 'Other',path,1,?,?,protections,companions,metadata
                FROM clips WHERE root='Test' AND path=?""",
                (clip.stat().st_size, catalog.stamp(clip.stat()), clip.name),
            )

    def test_a_volume_never_replaces_the_one_of_a_saved_search(self):
        self.label()
        self.second_volume()
        out = self.home.parent / "out"
        out.mkdir()
        tags, choices = out / "tags.json", out / "choices.json"
        self.invoke("tags", "export", "--output", tags)
        self.invoke("decisions", "export", "--output", choices)
        self.invoke("find", "--volume", "Test", "--save-as", "here")
        commands = (
            ("tag", "add", "--tag", "x", "--apply", "--collection"),
            ("tag", "add", "--tag", "x", "--preview", "--collection"),
            ("tag", "merge", "--rename", "sunset", "x", "--apply", "--collection"),
            ("tag", "release", "--apply", "--collection"),
            ("decide", "--reject", "--apply", "--collection"),
            ("decide", "--reject", "--preview", "--collection"),
            ("tags", "export", "--output", out / "new.json", "--collection"),
            ("tags", "import", tags, "--apply", "--collection"),
            ("tags", "inspect", tags, "--collection"),
            ("decisions", "export", "--output", out / "decisions.json", "--collection"),
            ("decisions", "import", choices, "--apply", "--collection"),
            ("export", "selects", "--output", out / "selects.csv", "--collection"),
            ("archive", "--dest", out, "--apply", "--collection"),
            ("archive", "--dest", out, "--apply", "--saved-search"),
        )
        for command in commands:
            with self.subTest(command=command):
                error = self.refused(*command, "here", "--volume", "Other")
                self.assertIn("'here' is saved for the volume 'Test', not for 'Other'", error)
                self.assertIn("Leave out --volume", error)
        self.assertEqual(set(out.iterdir()), {tags, choices})

    def test_a_volume_narrows_a_saved_search_without_one(self):
        self.second_volume()
        self.invoke("find", "--save-as", "all")
        self.invoke("find", "--volume", "Other", "--save-as", "there")
        self.invoke("find", "--volume", "Other", "--tag", "none", "--save-as", "tagged")
        self.invoke("find", "--tag", "none", "--save-as", "anywhere")
        words = "tag", "add", "--tag", "x", "--preview", "--volume", "Other", "--collection"
        for name in ("all", "there"):
            with self.subTest(name=name):
                self.assertEqual(self.invoke(*words, name)["changed"], 1)
        # The other saved filters must stay.
        for name in ("tagged", "anywhere"):
            with self.subTest(name=name):
                self.assertIn("Select distinct matching", self.refused(*words, name))
        # find and review change and copy no clip, so their options still replace saved filters.
        self.invoke("find", "--volume", "Test", "--save-as", "here")
        (item,) = self.invoke("find", "--collection", "here", "--volume", "Other")["items"]
        self.assertEqual(item["volume"], "Other")
        # The clip is no real video, so the list is partial.
        words = "review", "--list", "--collection", "here", "--volume", "Other"
        self.assertEqual(self.invoke(*words, code=1)["volume"], "Other")

    def test_damaged_searches_are_listed_and_never_used(self):
        first, _ = self.label()
        out = self.home.parent / "out"
        out.mkdir()
        self.invoke("find", "--favorite", "--save-as", "good")
        clean = self.dump()
        for filters in DAMAGED:
            with self.subTest(filters=filters[:40]):
                self.insert("old", filters)
                before = self.dump()
                report = self.invoke("collection", "list", code=1)
                self.assertEqual(report["status"], "partial")
                good, old = report["collections"]
                self.assertEqual(good["filters"], {"favorite": True})
                self.assertEqual((old["name"], old["filters"], old["command"]), ("old", None, None))
                if isinstance(filters, str):
                    self.assertEqual(old["damaged"], filters)
                self.assertIn("'old'", report["warnings"][0])
                text = self.terminal("collection", "list", code=1)
                self.assertIn("'good'\n  pyvidsort find --favorite\n'old'\n  Cannot be used.", text)
                self.assertLess(len(text), 1000)
                for command in (
                    ("find",),
                    ("review",),
                    ("tag", "add", "--tag", "x", "--apply"),
                    ("decide", "--later", "--apply"),
                    ("tags", "export", "--output", out / "tags.json"),
                    ("archive", "--dest", out, "--apply"),
                ):
                    error = self.refused(*command, "--collection", "old")
                    self.assertIn("The filters of the collection 'old' are damaged", error)
                self.assertEqual(self.invoke("find", "--collection", "good")["files"], 1)

                self.terminal("collection", "rename", "old", "older", "--apply")
                self.terminal("collection", "rename", "older", "old", "--apply")
                self.assertEqual(self.dump(), before)
                text = self.terminal("collection", "delete", "old", "--apply")
                self.assertIn("Cannot be used. Saved text: ", text)
                self.assertNotIn("To save it again", text)
                self.assertEqual(self.dump(), clean)

                self.insert("old", filters)
                text = self.terminal("find", "--due", "--save-as", "old", "--replace")
                self.assertIn("Before:\n  Cannot be used. Saved text: ", text)
                self.assertEqual(self.saved()["old"], {"due": True})
                self.terminal("collection", "delete", "old", "--apply")
                self.assertEqual(self.dump(), clean)
        self.assertEqual(list(out.iterdir()), [])
        self.assertEqual(self.invoke("history", first)["files"], 3)

    def test_damaged_names_are_listed_and_can_be_deleted(self):
        clean = self.dump()
        # The second value is what a person types. A terminal passes a wrong byte on like this.
        for name, spellings in (
            (b"be\xffst", ("be\udcffst", "be\\udcffst")),
            (None, ("",)),
            ("", ("",)),
            ("Best", ("Best",)),
            ("two\nlines", ("two\nlines", "two\\nlines")),
            ("esc\x1b[31m", ("esc\\x1b[31m",)),
            ("\ufdfa" * 250, ("\ufdfa" * 250,)),
            ("long" * 2000, ("long" * 2000,)),
        ):
            for spelling in spellings:
                with self.subTest(name=str(name)[:40], spelling=ascii(spelling)[:40]):
                    self.insert(name, '{"favorite": true}')
                    (entry,) = self.invoke("collection", "list")["collections"]
                    self.assertEqual(entry["filters"], {"favorite": True})
                    self.terminal("collection", "list")
                    if spelling:
                        self.assertEqual(self.invoke("find", "--collection", spelling)["files"], 0)
                    report = self.invoke("collection", "delete", spelling, "--apply")
                    # No command could save this name again, so the report offers none.
                    self.assertIsNone(report["collection"]["restore"])
                    self.assertEqual(self.dump(), clean)

    def test_the_exact_name_wins(self):
        # pyvidsort never saves capitals. If they are in the database, both rows can be reached.
        for name, filters in ("best", {}), ("Best", {"due": True}), ("BEST\\", {"due": True}):
            self.insert(name, json.dumps(filters))
        self.terminal("collection", "delete", "BEST\\", "--apply")
        self.terminal("collection", "delete", "Best", "--apply")
        self.assertEqual(self.saved(), {"best": {}})
        self.assertEqual(self.invoke("find", "--collection", "Best")["files"], 2)

        # The code that the list shows for one name can be another name.
        self.insert("a\x7f", "{}")
        self.insert("a\\x7f", "{}")
        for name in ("a\\x7f", "a\x7f"):
            report = self.invoke("collection", "delete", "a\\x7f", "--apply")
            self.assertEqual(report["collection"]["name"], name)

    def test_the_way_back_leads_to_the_same_catalog(self):
        self.invoke("find", "--volume", "Test", "--save-as", "best")
        default, other = self.home, self.home.parent / "other = catalog"
        shutil.copytree(default, other)
        before = self.dump()
        self.addCleanup(os.chdir, os.getcwd())
        away = default.parent / "elsewhere"
        away.mkdir()
        for given in (other, other.name):
            place = ("--work-dir", given)
            for command in (
                ("find", "--due", "--save-as", "best", "--replace", *place),
                ("review", "--due", "--save-as", "best", "--replace", *place),
                ("collection", "rename", "best", "new", "--apply", *place),
                ("collection", "rename", "--apply", *place, "--", "best", "-new"),
                ("collection", "delete", "best", "--apply", *place),
            ):
                with self.subTest(command=command):
                    os.chdir(other.parent)
                    text = self.terminal(*command)
                    self.assertEqual(self.dump(), before)
                    with patch.object(self, "home", other):
                        self.assertNotEqual(self.dump(), before)
                    back = text.splitlines()[-1].split(": ", 1)[1]
                    self.assertIn(f"--work-dir '{other}'", back)
                    # The person can be in another folder by then.
                    os.chdir(away)
                    self.follow(back)
                    self.assertEqual(self.dump(), before)
                    with patch.object(self, "home", other):
                        self.assertEqual(self.dump(), before)
        # Without the option, the command stays short.
        self.assertNotIn("--work-dir", self.terminal("find", "--save-as", "best", "--replace"))
        # A folder with a name that is not safe to print has no command. The filters are there.
        odd = self.home.parent / "odd\x7f"
        shutil.copytree(self.home, odd)
        text = self.terminal("collection", "delete", "best", "--apply", "--work-dir", odd)
        self.assertIn("  Filters: {}\n", text)
        self.assertNotIn("pyvidsort", text)
        self.assertNotIn("To save it again", text)

    def test_the_last_look_shows_all_of_a_damaged_search(self):
        words = " ".join(f"word{number}" for number in range(100))
        saved = '{"tag": ["first\x1b[31m\n", "' + words + '"], "faces": "last"}'
        shown = repr(saved)
        self.insert("old", saved)
        self.assertNotIn("first", self.terminal("collection", "list", code=1))
        for option in ((), ("--preview",)):
            self.assertIn(shown, self.terminal("collection", "delete", "old", *option))
        self.assertIn(shown, self.terminal("find", "--save-as", "old", "--replace"))
        self.insert("older", saved)
        self.assertIn(shown, self.terminal("collection", "delete", "older", "--apply"))
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="q"),
        ):
            self.insert("oldest", saved)
            text = self.terminal("review", "--interactive", "--save-as", "oldest", "--replace")
        self.assertIn(shown, text)

    def test_an_old_search_with_a_filter_without_a_value_is_not_used(self):
        """An older version saved --project "$NAME" without a value, and so found every clip."""
        self.label()
        out = self.home.parent / "out"
        out.mkdir()
        for filters, options in (
            ({"project": ""}, "--project"),
            ({"volume": "", "favorite": True}, "--volume"),
            ({"search": "  ", "since": ""}, "--search and --since"),
            ({"exclude_tag": ["a", ""]}, "--exclude-tag"),
            ({"tag": ["  "]}, "--tag"),
        ):
            with self.subTest(filters=filters):
                self.insert("best", json.dumps(filters))
                for command in (
                    ("find", "--collection", "best"),
                    ("find", "--collection", "best", "--project", "Harbor"),
                    ("decide", "--collection", "best", "--later", "--apply"),
                    ("tags", "export", "--collection", "best", "--output", out / "new.json"),
                    ("archive", "--collection", "best", "--dest", out, "--apply"),
                    ("archive", "--saved-search", "best", "--dest", out, "--apply"),
                ):
                    error = self.refused(*command)
                    self.assertIn(f"The collection 'best' has no value for {options}, so", error)
                    self.assertIn("use pyvidsort find FILTERS --save-as NAME --replace", error)
                    self.assertIn("pyvidsort collection delete NAME", error)
                text = self.terminal("collection", "list", code=1)
                self.assertIn(f"'best'\n  Filters: {filters}", text)
                self.assertIn("A filter of 'best' has no value, so no command uses it.", text)
                # No command is offered that would find every clip.
                text = self.terminal("collection", "delete", "best", "--apply")
                self.assertIn(f"Filters: {filters}", text)
                self.assertNotIn("To save it again", text)
        self.assertEqual(list(out.iterdir()), [])
        # The two ways out of the message.
        self.insert("best", '{"project": ""}')
        self.terminal("collection", "rename", "best", "boats", "--apply")
        self.invoke("find", "--project", "Harbor", "--save-as", "boats", "--replace")
        self.assertEqual(self.saved(), {"boats": {"project": "Harbor"}})
        self.assertNotIn("warnings", self.invoke("collection", "list"))
        # One warning must not hide the other.
        self.insert("blank", '{"project": ""}')
        self.insert("broken", "{")
        warnings = self.invoke("collection", "list", code=1)["warnings"]
        self.assertEqual(len(warnings), 2)
        self.assertIn("'broken' are damaged or unknown", warnings[0])
        self.assertIn("'blank' has no value", warnings[1])
        self.terminal("collection", "delete", "blank", "--apply")
        self.terminal("collection", "delete", "broken", "--apply")
        # A search without any filter was saved on purpose.
        self.insert("all", "{}")
        self.assertEqual(self.invoke("find", "--collection", "all")["files"], 2)
        # A volume can have a name of only spaces.
        self.insert("odd", '{"volume": "  "}')
        self.assertEqual(self.refused("find", "--collection", "odd"), "Unknown volume.")
        self.assertIn("find --volume '  '", self.terminal("collection", "list"))

    def test_the_way_back_has_every_filter(self):
        options = {
            "volume": "-Test's",
            "path": "a b/$x.mp4",
            "include_offline": True,
            "offline_only": True,
            "due": True,
            "tag": ["harbor, boat", "-wide", '"both"', "=ls", "a==ls", "-a:=ls"],
            "exclude_tag": ["\u65c5", "b"],
            "any_tag": True,
            "rating_min": 0,
            "min_width": 1920,
            "min_height": 1080,
            "min_duration": 0.1,
            "max_duration": -1e-07,
            "since": "2026-01-01",
            "until": "2026-12-31",
            "favorite": True,
            "choice": "keep",
            "search": "a  b",
            "camera": "--json",
            "project": "=ls",
            "client": "a\\b",
            "subject": "*",
            "location": "~",
            "shot_type": "!",
        }
        self.assertEqual(set(options), set(searches.FILTERS))
        self.assertEqual(searches.parse(json.dumps(options)), options)
        with self.db:
            self.db.execute("UPDATE roots SET name=?", (options["volume"],))
            self.db.execute("UPDATE clips SET root=?", (options["volume"],))
        for filters in (options, *({name: value} for name, value in options.items()), {}):
            with self.subTest(filters=filters):
                self.insert("best", json.dumps(filters))
                text = self.terminal("collection", "delete", "best", "--apply")
                self.follow(text.split("To save it again: ")[1])
                self.assertEqual(self.saved(), {"best": filters})
                self.terminal("collection", "delete", "best", "--apply")
        # The page saves these forms. The command finds the same clips.
        page = {"any_tag": False, "tag": ["a"], "min_width": 1919.5, "min_height": 1080.0}
        self.insert("best", json.dumps(page))
        text = self.terminal("collection", "delete", "best", "--apply")
        self.follow(text.split("To save it again: ")[1])
        self.assertEqual(
            self.saved(), {"best": {"tag": ["a"], "min_width": 1920, "min_height": 1080}}
        )
        self.terminal("collection", "delete", "best", "--apply")
        # Such text is shown as a code, and no command is offered for it.
        self.invoke("find", "--search", "a\x9b\u202eb", "--save-as", "odd")
        text = self.terminal("collection", "list")
        self.assertIn("'odd'\n  Filters: {'search': 'a\\x9b\\u202eb'}", text)
        text = self.terminal("collection", "delete", "odd", "--apply")
        self.assertIn("Filters: {'search': 'a\\x9b\\u202eb'}", text)
        self.assertNotIn("To save it again", text)

    def test_two_programs_cannot_change_a_search_at_the_same_time(self):
        self.invoke("find", "--volume", "Test", "--save-as", "best")
        changes = (
            ("collection", "delete", "best", "--apply"),
            ("collection", "rename", "best", "new", "--apply"),
            ("find", "--save-as", "best", "--replace"),
            ("find", "--save-as", "new"),
        )
        with (self.home / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for command in changes:
                self.assertIn("catalog is busy", self.refused(*command))
        # Also a program that ignores this lock cannot get between the check and the change.
        load, tried = searches.load, []

        def intrude(db):
            rows = load(db)
            with closing(sqlite3.connect(self.home / "review.sqlite", timeout=0)) as other:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"), other:
                    other.execute("DELETE FROM collections")
                tried.append(rows)
            return rows

        with patch.object(searches, "load", intrude), library.connect(self.home) as db:
            searches.save(db, "new", {})
            searches.save(db, "new", {"due": True}, replace=True)
            searches.rename(db, "new", "newer", True)
            searches.delete(db, "newer", True)
        self.assertEqual(len(tried), 4)
        self.assertEqual(self.saved(), {"best": {"volume": "Test"}})

    def test_an_open_page_follows_a_changed_search(self):
        self.label()
        self.invoke("find", "--tag", "sunset", "--save-as", "best")
        self.launch(library_only=True)
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}

        def send(status=200, **body):
            data = json.dumps({"action": "find", **body})
            response, _, data = self.request("/api/library", headers, data, "POST")
            self.assertEqual(response, status, data)
            return json.loads(data)

        def error(**body):
            before = self.dump()
            text = send(409, **body)["error"]
            self.assertEqual(self.dump(), before)
            return text

        self.assertEqual(send(collection="best")["files"], 1)
        self.assertEqual(send(save="From page", rating=4)["collections"], ["best", "from page"])
        self.assertEqual(
            self.saved()["from page"], {"rating_min": 4, "volume": "Test", "include_offline": True}
        )
        for name in ("best", "BEST", "from page"):
            text = error(save=name)
            self.assertIn("already exists. It did not change.", text)
            self.assertIn("--replace", text)
        for name in (" ", "a\nb", "x" * 251, "\ud800"):
            self.assertIn("collection", error(save=name))
        # The page has no way to replace a search by itself.
        self.assertIn("already exists", error(save="best", replace=True))

        self.terminal("find", "--save-as", "best", "--replace")
        self.assertEqual(send(collection="best")["files"], 2)
        self.terminal("collection", "rename", "best", "coast", "--apply")
        text = error(collection="best")
        self.assertIn("Unknown collection 'best'. Saved: 'coast', 'from page'.", text)
        self.assertIn("Unknown collection", error(collection=["best"]))
        # Damaged searches do not close the library.
        self.insert("old", "not json")
        self.insert(b"be\xffst", "{}")
        self.assertEqual(send()["collections"], ["be\udcffst", "coast", "from page", "old"])
        self.assertEqual(send(collection="be\udcffst")["files"], 2)
        self.assertIn("collection 'old' are damaged", error(collection="old"))
        # In the menu of the page, an empty name stands for all clips.
        for name in (None, "", b""):
            self.insert(name, '{"rating_min": 5}')
            self.assertEqual(send()["collections"], ["be\udcffst", "coast", "from page", "old"])
            self.terminal("collection", "delete", "", "--apply")

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_explains_a_used_or_missing_name(self):
        self.label()
        self.invoke("find", "--tag", "sunset", "--save-as", "best")
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        # The fixture has no decodable video. Its message must not come later.
        page.wait_for_function("() => items.length === 2 && video.error")
        names = "() => Array.from($('collection').options, o => o.value)"

        def search(*args):
            # Read the message at once. The player replaces it when it cannot play the clip.
            return page.evaluate(
                "async args => { await search(...args); return $('status').textContent; }", args
            )

        page.once("dialog", lambda dialog: dialog.accept("Best"))
        page.click("#save")
        used = "The collection 'best' already exists. It did not change."
        page.locator("#status").filter(has_text=used).wait_for()
        self.assertEqual(self.saved(), {"best": {"tag": ["sunset"]}})
        self.assertIn("Collection filters saved.", search("Page"))
        self.assertEqual(page.evaluate(names), ["", "best", "page"])

        # Search with a collection. Then delete it in the terminal.
        page.select_option("#collection", "best")
        search()
        self.assertEqual(page.evaluate("() => items.length"), 1)
        self.terminal("collection", "delete", "best", "--apply")
        self.assertIn("Unknown collection 'best'. Saved: 'page'.", search(None, None, 0))
        self.assertEqual(page.evaluate("() => items.length"), 1)
        page.select_option("#collection", "")
        search()
        self.assertEqual(page.evaluate(names), ["", "page"])
        self.assertEqual(page.evaluate("() => items.length"), 2)

        # A search without a name is not a second entry for all clips.
        self.insert(None, '{"rating_min": 5}')
        search()
        self.assertEqual(page.evaluate(names), ["", "page"])

        # The menu shows all clips again if only the menu had the renamed collection.
        page.select_option("#collection", "page")
        self.terminal("collection", "rename", "page", "new", "--apply")
        search(None, None, 0)
        self.assertEqual(page.evaluate(names), ["", "new"])
        self.assertEqual(page.evaluate("() => $('collection').selectedIndex"), 0)
