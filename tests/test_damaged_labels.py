"""Damaged labels of one clip affect this clip only, and nothing replaces or drops them."""

import copy
import io
import itertools
import json
import os
import random
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from unittest.mock import patch

from pyvidsort import (
    catalog,
    cleanup,
    inspection,
    library,
    library_web,
    plans,
    suggestions,
    versions,
)
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import parser
from pyvidsort.purge import Purge, exact_survivor
from pyvidsort.quarantine import Journal
from pyvidsort.review import CleanupGuards, Session, Stale
from pyvidsort.survivors import Survivors
from pyvidsort.web_plans import Basket
from pyvidsort.workspace import Workspace
from tests import test_damaged_state, test_plans, test_undo, test_versions
from tests.test_web import ReviewFixture

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

PART = {"start": 1, "end": 2, "name": "", "keywords": [], "notes": "", "origin": "manual"}
FULL = {**library.EMPTY, "choice": "keep", "keywords": ["sunset"], "ranges": [PART]}


def full(**fields):
    return json.dumps({**FULL, **fields})


def part(**fields):
    return full(ranges=[{**PART, **fields}])


# Damaged in each way that the text can still be read, or not.
DAMAGED = (
    *test_damaged_state.ANY,
    "[]",
    "{}",
    *(json.dumps({k: v for k, v in FULL.items() if k != name}) for name in FULL),
    *(json.dumps({k: v for k, v in FULL.items() if k == name}) for name in ("choice", "keywords")),
    *(full(choice=value) for value in (None, 5, "", "maybe", "unknown", ["keep"], {})),
    *(full(keywords=value) for value in (None, 5, "sunset", {}, [5], [None], [["a"]], [""])),
    *(full(rating=value) for value in (None, "5", 2.5, True, -1, 6, [5])),
    *(full(**{name: 5}) for name in ("favorite", "project_hold", "range_hold", "remind")),
    *(full(**{name: None}) for name in ("favorite", "project_hold", "range_hold")),
    full(remind="soon"),
    *(full(**{name: value}) for name in library.FIELDS for value in (None, 5, ["a"])),
    *(full(ranges=value) for value in (None, 5, {}, [5], [None], [[]], [{}], ["a"])),
    *(
        full(ranges=[{k: v for k, v in PART.items() if k != name}])
        for name in ("start", "end", "name", "keywords", "notes", "origin")
    ),
    *(part(start=value) for value in (None, "1", True, [1], 3, -1)),
    *(part(end=value) for value in (None, "2", 1, float("nan"), float("inf"), 10**400)),
    *(part(**{name: 5}) for name in ("name", "keywords", "notes", "origin")),
    # No text with this half of a character can be saved, printed or exported.
    full(project="\ud800"),
    full(keywords=["\udcff"]),
)
# One of each kind, for the commands that take longer.
FEW = ("null", "5", '{"choice": "undecided"}', "not json")


class DamagedLabelTests(unittest.TestCase):
    setUp = test_versions.VersionTests.setUp
    terminal = test_versions.VersionTests.terminal
    report = test_versions.VersionTests.report
    scan = test_versions.VersionTests.scan
    item = test_versions.VersionTests.item
    tag = test_versions.VersionTests.tag
    add = test_versions.VersionTests.add
    decide = test_versions.VersionTests.decide
    tagged = test_versions.VersionTests.tagged
    labels = test_versions.VersionTests.labels
    sql = test_versions.VersionTests.sql
    held = test_versions.VersionTests.held
    replace = test_versions.VersionTests.replace
    read = test_damaged_state.DamagedStateTests.read
    save = test_damaged_state.DamagedStateTests.save

    def prepare(self, choice="--keep"):
        """List three clips. The first and the second have a tag, a range and a choice."""
        self.scan()
        meta = json.dumps(test_damaged_state.META)
        self.sql("UPDATE clips SET metadata=?", meta, name="catalog.sqlite")
        self.ids = {path: self.item(path)["id"] for path in ("a.mp4", "b.mp4", "c.mp4")}
        for path in ("a.mp4", "b.mp4"):
            self.tag(path, "--project", "Coast")
            self.add(path, "--in", "1", "--out", "2")
            if choice == "--reject":
                self.report("tag", "release", self.ids[path], "--apply")
        self.decide("a.mp4", "--keep")
        unique = ("--acknowledge-unique",) if choice == "--reject" else ()
        self.decide("b.mp4", choice, *unique)
        self.save()

    def restore(self):
        for path, content in self.files.items():
            path.write_bytes(content)

    def damage(self, value, path="b.mp4", **columns):
        """Damage the labels of one clip only, or other columns of its row."""
        self.restore()
        for column, text in (columns or {"data": value}).items():
            self.sql(f"UPDATE library SET {column}=? WHERE path=?", text, path)

    def each(self, check, values=FEW):
        for value in values:
            with self.subTest(value=repr(value)[:80]):
                self.damage(value)
                check(value)
                # Whatever a command did, the damaged text is still there.
                self.assertEqual(
                    self.sql("SELECT data FROM library WHERE path='b.mp4'"), [(value,)]
                )
        self.restore()

    def saved(self):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db:
            db.text_factory = bytes
            tables = "library", "changes", "labels"
            return [db.execute(f"SELECT * FROM {t} ORDER BY 1,2").fetchall() for t in tables]

    def named(self, text):
        self.assertIn("damaged labels: 'b.mp4'", text)
        self.assertRegex(text, "[Pp]ut back review.sqlite from your backup")

    def refused(self, *args):
        """The command refuses the clip, names it and says what helps."""
        before = self.saved()
        error = self.report(*args, code=2)["errors"][0]["error"]
        self.assertIn("Damaged labels of 'b.mp4'", error)
        self.assertIn("Put back review.sqlite from your backup", error)
        self.assertEqual(self.saved(), before)
        return error

    def test_find_shows_the_other_clips_and_names_this_one(self):
        self.prepare()
        good = self.item("a.mp4")

        def check(value):
            report = self.report("find", "--volume", "SHOOT", code=1)
            clips = {item["path"]: item for item in report["items"]}
            self.assertEqual(set(clips), {"a.mp4", "b.mp4", "c.mp4"})
            for key in ("id", "revision", "data", "protections"):
                self.assertEqual(clips["a.mp4"][key], good[key])
            (warning,) = report["warnings"]
            self.named(warning)
            # Nobody can take it for a clip without a decision.
            self.assertEqual(clips["b.mp4"]["data"]["choice"], "unknown")
            (protection,) = clips["b.mp4"]["protections"]
            self.assertIn("damaged labels", protection)

        self.each(check, DAMAGED)

    def test_text_for_people(self):
        self.prepare()

        def check(value):
            text = self.terminal("find", "--volume", "SHOOT", "--origins", code=1)
            self.assertIn("3 matches", text)
            self.named(text)

        self.each(check)

    def test_filters_name_the_clip_that_they_can_miss(self):
        self.prepare()
        cases = {
            ("--choice", "keep"): ["a.mp4"],
            ("--choice", "undecided"): ["c.mp4"],
            ("--project", "Coast"): ["a.mp4"],
            ("--search", "sunset"): ["a.mp4"],
            ("--favorite",): [],
        }

        def check(value):
            for args, expected in cases.items():
                report = self.report("find", *args, code=1)
                self.assertEqual([item["path"] for item in report["items"]], expected)
                self.named(report["warnings"][0])
            report = self.report("review", "--volume", "SHOOT", "--resume", code=1)
            self.assertEqual([item["path"] for item in report["items"]], ["c.mp4"])

        self.each(check)
        self.each(lambda value: self.assertEqual(self.item_of("c.mp4"), "undecided"))

    def item_of(self, path):
        """Read one other clip. The damaged one does not get into this report."""
        return self.report("find", "--path", path)["items"][0]["data"]["choice"]

    def test_interactive_review_does_not_ask_about_the_clip(self):
        self.prepare()

        def check(value):
            answers = []

            def skip(prompt):
                answers.append(prompt)
                return ""

            with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", skip):
                text = self.terminal("review", "--volume", "SHOOT", "--interactive", code=1)
            self.assertEqual(len(answers), 2)
            self.named(text)

        self.each(check)

    def test_history_of_the_volume_goes_on(self):
        self.prepare()
        self.replace("a.mp4", b"x" * 500_000)
        self.labels(self.scan(), changed=1)
        self.save()

        def check(value):
            report = self.report("history", "--volume", "SHOOT", code=1)
            self.assertEqual([row["path"] for row in report["earlier"]], ["a.mp4"])
            self.assertEqual(report["earlier"][0]["data"]["keywords"], ["sunset"])
            (warning,) = report["warnings"]
            self.named(warning)
            self.named(self.terminal("history", code=1))

        self.each(check, DAMAGED)
        # The same for damaged labels that are not on the listed clip.
        self.replace("b.mp4", b"y" * 500_000)
        self.labels(self.scan(), changed=1)
        self.save()
        self.each(check)

    def test_history_of_the_clip_shows_the_readable_entries(self):
        self.prepare()

        def check(value):
            report = self.report("history", self.ids["b.mp4"], code=1)
            self.assertEqual(report["files"], 3)
            self.assertEqual(report["history"][0]["data"]["choice"], "keep")
            self.named(report["warnings"][0])
            self.assertNotIn("warnings", self.report("history", self.ids["a.mp4"]))

        self.each(check)

    def test_damaged_history_entry_is_shown_as_damaged(self):
        self.prepare()
        uid = self.ids["b.mp4"]
        for column, revision in (("data", 1), ("data", 3)):
            for value in DAMAGED:
                with self.subTest(revision=revision, value=repr(value)[:80]):
                    self.restore()
                    sql = f"UPDATE changes SET {column}=? WHERE id=? AND revision=?"
                    self.sql(sql, value, uid, revision)
                    report = self.report("history", uid, code=1)
                    rows = {row["revision"]: row["data"] for row in report["history"]}
                    self.assertIsNone(rows.pop(revision))
                    self.assertTrue(all("sunset" in data["keywords"] for data in rows.values()))
                    self.assertIn(f"revision {revision}", report["warnings"][0])
                    self.assertIn("review.sqlite from your backup", report["warnings"][0])
                    self.assertIn(f'"revision": {revision}', self.terminal("history", uid, code=1))
                    # The labels themselves are fine.
                    item = self.report("find", "--path", "b.mp4", "--origins")["items"][0]
                    self.assertEqual(item["data"]["choice"], "keep")
                    (origin,) = item["keyword_origins"]
                    self.assertEqual(origin["origin"], "unknown")

    def test_every_edit_of_the_clip_is_refused(self):
        self.prepare()
        uid = self.ids["b.mp4"]
        ((batch,),) = self.sql("SELECT batch FROM changes WHERE id=? AND revision=3", uid)
        xmp = self.base / "labels.xmp"
        xmp.write_text('<x xmlns:xmp="http://ns.adobe.com/xap/1.0/"><xmp:Rating>5</xmp:Rating></x>')

        def check(value):
            self.refused("decide", uid, "--keep")
            self.refused("decide", uid, "--undecided", "--preview")
            self.refused("decide", uid, "--reject", "--acknowledge-unique")
            self.refused("decide", uid, self.ids["a.mp4"], "--later", "--apply")
            self.refused("decide", uid, "--keep", "--only-undecided")
            self.refused("tag", "add", uid, "--tag", "night")
            self.refused("tag", "add", uid, "--in", "1", "--out", "2")
            self.refused("tag", "merge", uid, "--rename", "sunset", "dusk")
            self.refused("tag", "release", uid, "--apply")
            self.refused("tag", "undo", batch, "--apply")
            self.refused("tag", "undo", batch)
            self.refused("tags", "inspect", uid, "--xmp", xmp, "--apply")
            self.refused("tags", "embed", uid, "--output", self.base / "new.mp4", "--apply")

        self.each(check)

    def test_edit_by_path_and_collection_reports_the_clip(self):
        self.prepare()
        self.report("find", "--volume", "SHOOT", "--save-as", "all")
        self.save()
        listed = self.base / "paths.txt"
        listed.write_text("a.mp4\nb.mp4\n")

        def check(value):
            command = ("tag", "add", "--volume", "SHOOT", "--paths-from", listed, "--tag", "x")
            report = self.report(*command, "--apply", code=1)
            self.assertEqual((report["files"], report["applied"]), (0, False))
            (error,) = report["errors"]
            self.assertEqual(error["path"], "b.mp4")
            self.assertIn("damaged labels", error["error"])
            for command in (
                ("tag", "add", "--collection", "all", "--tag", "night"),
                ("decide", "--collection", "all", "--later"),
            ):
                for apply in ((), ("--apply",)):
                    report = self.report(*command, *apply, code=1)
                    paths = [item["path"] for item in report["items"]]
                    self.assertEqual(paths, ["a.mp4", "c.mp4"])
                    self.named(report["warnings"][0])

        self.each(check)
        self.damage("null")
        report = self.report("decide", "--collection", "all", "--only-undecided", "--later", code=1)
        self.assertEqual([item["path"] for item in report["items"]], ["c.mp4"])
        self.assertEqual(report["skipped_choices"], {"keep": 1})

    def test_last_check_before_labels_are_replaced(self):
        """No path to a write replaces damaged labels, also one that checked too early."""
        self.prepare()
        uid = self.ids["b.mp4"]
        for value in DAMAGED:
            with self.subTest(value=repr(value)[:80]):
                self.damage(value)
                with library.connect(self.home) as db, self.assertRaisesRegex(Stale, "b.mp4"):
                    place = uid, "SHOOT", "b.mp4", 4
                    library.write(db, *place, library.EMPTY, library.EMPTY, "x", "manual")
                self.assertEqual(self.sql("SELECT data FROM library WHERE id=?", uid), [(value,)])

    def test_exports_contain_the_other_clips(self):
        self.prepare()
        self.report("find", "--volume", "SHOOT", "--save-as", "all")
        self.save()
        out = self.base / "out.json"
        commands = {
            ("tags", "export"): ["a.mp4", "c.mp4"],
            ("decisions", "export"): ["a.mp4", "c.mp4"],
            ("export", "selects"): ["a.mp4"],
        }

        def check(value):
            for command, expected in commands.items():
                for scope in (("--volume", "SHOOT"), ("--collection", "all")):
                    out.unlink(missing_ok=True)
                    args = (*command, *scope, "--output", out, "--format", "json")
                    report = self.report(*args, code=1)
                    self.named(report["warnings"][0])
                    rows = json.loads(out.read_text())["rows"]
                    self.assertEqual([row["path"] for row in rows], expected)
                out.unlink(missing_ok=True)
                uid = self.ids["b.mp4"]
                self.refused(*command, "--clip", uid, "--output", out, "--format", "json")
                self.assertFalse(out.exists())

        self.each(check, DAMAGED[:4] + FEW)

    def test_imports_change_the_other_clips(self):
        self.prepare()
        files = {}
        for command in ("tags", "decisions"):
            for name in ("all", "a"):
                file = files[command, name] = self.base / f"{command} {name}.json"
                scope = ("--volume", "SHOOT") if name == "all" else ("--clip", self.ids["a.mp4"])
                self.report(command, "export", *scope, "--output", file, "--format", "json")
                file.write_text(file.read_text().replace('"rating": 0', '"rating": 4'))

        def check(value):
            for command in ("tags", "decisions"):
                self.damage(value)
                self.refused(command, "import", files[command, "all"], "--apply")
                self.report(command, "import", files[command, "a"], "--apply")

        self.each(check)

    def test_archive_copies_the_other_clips(self):
        self.prepare()
        self.report("find", "--volume", "SHOOT", "--save-as", "all")
        self.report("find", "--volume", "SHOOT", "--choice", "keep", "--save-as", "kept")
        self.save()
        dest = self.base / "archive"
        dest.mkdir()

        def check(value):
            report = self.report("archive", "--collection", "kept", "--dest", dest, code=1)
            self.assertEqual((report["files"], report["errors"]), (1, []))
            self.named(report["warnings"][0])
            self.refused("archive", "--clip", self.ids["b.mp4"], "--dest", dest)

        self.each(check)

    def test_suggestions_leave_the_clip_out(self):
        self.prepare()
        suggest = ("suggest-tags", "--model", "gemma4:test", "--apply")

        def check(value):
            with patch.object(suggestions, "single_infer") as infer:
                report = self.report(*suggest, "--volume", "SHOOT", code=1)
                self.assertEqual([i["path"] for i in infer.call_args[0][4]], ["a.mp4"])
                self.named(report["warnings"][0])
            sql = "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,'x','y',?)"
            moments = [{"source": "original", "at": 1}]
            evidence = {"model": "m", "digest": "d", "prompt": "p", "moments": moments}
            for path, name in (("a.mp4", "1"), ("b.mp4", "2")):
                self.sql(sql, name, self.ids[path], json.dumps(evidence))
            report = self.report("suggestions", "list", code=1)
            self.assertEqual([row["path"] for row in report["proposals"]], ["a.mp4"])
            self.named(report["warnings"][0])
            error = self.report("suggestions", "accept", "2", "--apply", code=2)["errors"][0]
            self.named(error["error"])
            self.report("suggestions", "accept", "1", "--apply")
            self.refused(*suggest, "--clip", self.ids["b.mp4"])

        # This creates the table.
        with patch.object(suggestions, "single_infer"):
            self.report(*suggest, "--volume", "SHOOT")
        self.save()
        self.each(check)

    def page(self, db):
        return library_web.Library(Session.recovery(db, self.home, "SHOOT"))

    def test_library_page(self):
        self.prepare()
        uid = self.ids["b.mp4"]

        def check(value):
            with closing(catalog.connect(self.home)) as db:
                page = self.page(db)
                for sort in library_web.SORTS:
                    found = page.request({"action": "find", "sort": sort})
                    clips = {item["path"]: item for item in found["items"]}
                    self.assertEqual(
                        {path: item["editable"] for path, item in clips.items()},
                        {"a.mp4": True, "b.mp4": False, "c.mp4": True},
                    )
                    self.assertEqual(clips["b.mp4"]["data"]["choice"], "unknown")
                    self.named(found["warnings"][0])
                found = page.request({"action": "find", "choice": "undecided"})
                self.assertEqual([item["path"] for item in found["items"]], ["c.mp4"])
                self.named(found["warnings"][0])
                opened = page.request({"action": "open", "id": self.ids["a.mp4"]})
                self.assertEqual(opened["card"]["choice"], "keep")
                self.assertEqual(
                    page.request({"action": "origins", "id": uid, "revision": 3}),
                    {"keyword_origins": []},
                )
                ids = {uid: 3}
                for body in (
                    {"action": "open", "id": uid},
                    {"action": "preview", "ids": ids, "tags": ["night"]},
                    {"action": "preview", "ids": ids, "keep": True},
                    {
                        "action": "preview",
                        "ids": ids,
                        "correct": {"keyword": "sunset", "replacement": None},
                    },
                    {"action": "selects", "ids": ids},
                    {"action": "save-reference", "id": uid, "at": 1},
                ):
                    with self.subTest(body=body), self.assertRaisesRegex(Stale, "Damaged labels"):
                        page.request(body)
                ids = {self.ids["a.mp4"]: 3}
                ticket = page.request({"action": "preview", "ids": ids, "tags": ["night"]})
                saved = page.request({"action": "apply", "ticket": ticket["ticket"]})
                page.request({"action": "undo", "batch": saved["batch"]})

        self.each(check)

    def test_edit_that_waits_for_a_confirmation(self):
        self.prepare()
        with closing(catalog.connect(self.home)) as db:
            page = self.page(db)
            body = {"action": "preview", "ids": {self.ids["b.mp4"]: 3}, "tags": ["night"]}
            ticket = page.request(body)["ticket"]
            self.sql("UPDATE library SET data='null' WHERE path='b.mp4'")
            with self.assertRaisesRegex(Stale, "Damaged labels of 'b.mp4'"):
                page.request({"action": "apply", "ticket": ticket})
        self.assertEqual(self.sql("SELECT data FROM library WHERE path='b.mp4'"), [("null",)])

    def equal_clips(self, choice):
        """List three equal clips. The second has a choice and damaged labels."""
        for name in "abc":
            (self.root / f"{name}.mp4").write_bytes(b"0123456789" * 100)
        self.scan()
        meta = json.dumps(test_damaged_state.META)
        self.sql("UPDATE clips SET metadata=?", meta, name="catalog.sqlite")
        self.ids = {path: self.item(path)["id"] for path in ("a.mp4", "b.mp4", "c.mp4")}
        # A decision that changes nothing saves no labels.
        self.tag("b.mp4")
        self.decide("b.mp4", choice)
        self.save()

    def test_storage_review_offers_only_the_other_clips(self):
        self.equal_clips("--reject")

        def check(value):
            for args in ((), ("--resume",)):
                queue = ("review", "--list", "--volume", "SHOOT", "--evidence", "exact", *args)
                report = self.report(*queue)
                (row,) = report["queue"]
                self.assertEqual({row["clip"]["path"], row["survivor"]["path"]}, {"a.mp4", "c.mp4"})
                self.assertIn("damaged labels", report["excluded"]["b.mp4"][-1])
            with closing(catalog.connect(self.home)) as db:
                report = self.page(db).request(
                    {"action": "storage", "goal": "1", "evidence": "exact"}
                )
            (row,) = report["queue"]
            self.assertNotIn("b.mp4", (row["clip"]["path"], row["survivor"]["path"]))
            self.named(report["warnings"]["rows"][0])

        self.each(check)
        # The clip is also no survivor of the last other copy.
        (self.root / "c.mp4").unlink()
        self.scan()
        self.save()
        queue = ("review", "--list", "--volume", "SHOOT", "--evidence", "exact")
        self.each(lambda value: self.assertEqual(self.report(*queue)["queue"], []))

    def test_only_a_copy_with_readable_labels_allows_a_reject(self):
        self.equal_clips("--undecided")
        reject = ("decide", self.ids["a.mp4"], "--reject")
        self.each(lambda value: self.report(*reject), DAMAGED[:3] + FEW)
        (self.root / "c.mp4").unlink()
        self.scan()
        self.save()

        def check(value):
            for args in ((), ("--acknowledge-unique",)):
                self.assertIn("Keep an exact survivor. ", self.refused(*reject, *args))

        self.each(check, DAMAGED[:3] + FEW)
        self.restore()
        self.report(*reject)

    def test_review_page_shows_and_refuses_the_clip(self):
        self.prepare()

        def check(value):
            with closing(catalog.connect(self.home)) as db, library.connect(self.home) as review:
                session = Session.recovery(db, self.home, "SHOOT")
                stamps = dict(db.execute("SELECT path,stamp FROM clips").fetchall())
                session.sources = {p: {"path": p, "stamp": s} for p, s in stamps.items()}
                cards = [{"path": path} for path in stamps]
                shown = inspection.queue(session, {"items": [{"cards": cards}]})
                a, b, c = shown["items"][0]["cards"]
                self.assertEqual((a["choice"], a["held"]), ("keep", True))
                self.assertEqual((b["choice"], b["held"]), ("unknown", True))
                self.assertEqual((c["choice"], c["held"]), ("undecided", False))
                body = {"tokens": ["b.mp4"], "choice": "reject", "revision": 3, "unique": True}
                with self.assertRaisesRegex(Stale, "Damaged labels of 'b.mp4'"):
                    inspection.decide(session, db, review, body)

        self.each(check)

    def test_workspace_counts(self):
        self.prepare("--reject")
        options = ["web", "--workspace", "--volume", "SHOOT", "--work-dir", str(self.home)]
        options = parser().parse_args(options)

        def check(value):
            with closing(catalog.connect(self.home)) as db:
                counts = Workspace(db, self.home, options).summary
            self.assertEqual((counts["files"], counts["held"]), (3, 2))
            # The clip can have any choice, so a number could be too low.
            for name in ("keep", "reject", "later", "undecided", "rejected"):
                self.assertIsNone(counts[name])
            self.named(counts["damaged"])

        self.each(check)
        self.restore()
        with closing(catalog.connect(self.home)) as db:
            counts = Workspace(db, self.home, options).summary
        self.assertEqual((counts["keep"], counts["reject"], counts["undecided"]), (1, 1, 1))
        self.assertEqual((counts["held"], counts["damaged"]), (1, ""))

    def test_damaged_labels_protect_the_path(self):
        self.prepare("--reject")
        self.assertEqual(self.held(), {"a.mp4"})

        def check(value):
            self.assertEqual(self.held(), {"a.mp4", "b.mp4"})
            with self.assertRaisesRegex(Stale, "protects this path"):
                library.check_hold(self.home, "SHOOT", "b.mp4")
            library.check_hold(self.home, "SHOOT", "c.mp4")

        self.each(check, DAMAGED)
        # The mark of the hold is a second copy of what the labels say.
        self.restore()
        self.sql("UPDATE library SET held=0")
        self.assertEqual(self.held(), {"a.mp4"})

    def test_refusal_names_the_damaged_labels(self):
        self.prepare("--reject")

        def check(value):
            with self.assertRaises(Stale) as caught:
                library.check_hold(self.home, "SHOOT", "b.mp4")
            self.assertIn("Damaged labels of 'b.mp4'", str(caught.exception))
            self.assertIn("review.sqlite from your backup", str(caught.exception))

        self.each(check, DAMAGED)

    def test_plan_refuses_the_clip_and_allows_the_others(self):
        self.equal_clips("--reject")
        plan = self.base / "plan.json"

        def refused(value):
            for args in ((), ("--clip", "b.mp4")):
                self.refused("plan", "--volume", "SHOOT", "--out", plan, *args)
                self.assertFalse(plan.exists())

        self.each(refused, DAMAGED)
        self.restore()
        self.decide("b.mp4", "--undecided")
        self.decide("c.mp4", "--reject")
        self.save()

        def allowed(value):
            plan.unlink(missing_ok=True)
            report = self.report("plan", "--volume", "SHOOT", "--out", plan, code=1)
            self.assertEqual([r["path"] for r in report["recordings"]], ["c.mp4"])
            self.named(report["warnings"][0])
            self.assertIn("leaves out such a clip", report["warnings"][0])
            # The same words again would stop at the file of this plan.
            step = "from your backup, then make a new plan with a new file name."
            self.assertTrue(report["warnings"][0].endswith(step), report["warnings"][0])
            again = self.report("plan", "--volume", "SHOOT", "--out", plan, code=2)
            self.assertIn("File exists", again["errors"][0]["error"])
            # Only this report has the warning. The plan does not change.
            self.assertNotIn("warnings", json.loads(plan.read_text()))
            again = self.report("plan", "show", plan, code=1)
            self.assertEqual(again["warnings"], report["warnings"])
            # A list of clips leaves out the others on purpose.
            plan.unlink()
            chosen = self.report("plan", "--volume", "SHOOT", "--clip", "c.mp4", "--out", plan)
            self.assertNotIn("warnings", chosen)
            # The survivor is a clip that nobody can have rejected.
            self.assertEqual(report["recordings"][0]["survivor"]["path"], "a.mp4")

        self.each(allowed)
        plan.unlink()
        (self.root / "a.mp4").unlink()
        self.scan()
        self.save()

        def last_copy(value):
            plan.unlink(missing_ok=True)
            report = self.report("plan", "--volume", "SHOOT", "--out", plan, code=1)
            (clip,) = report["recordings"]
            # The remaining copy can be a rejected one. A purge never takes a last copy.
            self.assertEqual((clip["survivor"], clip["last_copy"]), (None, True))
            self.assertEqual(clip["unread_copies"], ["b.mp4"])
            with redirect_stdout(io.StringIO()) as out:
                plans.show(report)
            self.assertIn("LAST COPY", out.getvalue())
            self.assertIn("A copy does not count. Damaged labels of 'b.mp4'.", out.getvalue())

        self.each(last_copy)
        # A copy of another content explains nothing.
        self.damage("null")
        (self.root / "b.mp4").write_bytes(b"9876543210" * 100)
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            info = (self.root / "b.mp4").stat()
            values = catalog.stamp(info), "b.mp4"
            before = self.item_id("b.mp4")
            db.execute("UPDATE clips SET stamp=? WHERE path=?", values)
        self.sql("UPDATE library SET id=? WHERE id=?", self.item_id("b.mp4"), before)
        plan.unlink()
        (clip,) = self.report("plan", "--volume", "SHOOT", "--out", plan, code=1)["recordings"]
        self.assertTrue(clip["last_copy"])
        self.assertNotIn("unread_copies", clip)

    def item_id(self, path):
        with closing(catalog.connect(self.home)) as index:
            root = index.execute("SELECT * FROM roots").fetchone()
            return versions.listed(index, root, path)[0]

    def test_damaged_path_of_the_labels(self):
        """Labels with such a path belong to no clip that a person can name, so they protect it."""
        self.equal_clips("--reject")
        plan = self.base / "plan.json"
        for value in (b"b.mp4", b"b\xff.mp4", b""):
            with self.subTest(value=value):
                self.restore()
                self.sql("UPDATE library SET path=?", value)
                for args in ((), ("--clip", "b.mp4")):
                    plan.unlink(missing_ok=True)
                    self.refused("plan", "--volume", "SHOOT", "--out", plan, *args)
                self.named(self.report("find", code=1)["warnings"][0])
                warning = self.report("history", code=1)["warnings"][0]
                self.assertIn(f"damaged labels: {library.saved_path(value)!r}", warning)
                self.refused("decide", self.ids["b.mp4"], "--keep")
                self.assertEqual(self.held(), {library.saved_path(value)})
                self.decide("c.mp4", "--reject")
                report = self.report("plan", "--volume", "SHOOT", "--out", plan, code=1)
                self.assertEqual([r["path"] for r in report["recordings"]], ["c.mp4"])
                self.assertEqual(report["recordings"][0]["survivor"]["path"], "a.mp4")
                self.named(report["warnings"][0])
                index, review = catalog.connect(self.home), library.connect(self.home)
                with closing(index), review as review:
                    damage = cleanup.damaged_entries(index, review, "SHOOT")
                    # A scan of a new drive counts the labels that it can move.
                    root = index.execute("SELECT * FROM roots").fetchone()
                    versions.forecast(self.home, index, root)
                self.assertTrue(damage.unknown)
                self.assertEqual(damage.labels, ["b.mp4"])
                sql = "SELECT typeof(path) FROM library WHERE id=?"
                self.assertEqual(self.sql(sql, self.ids["b.mp4"]), [("blob",)])
                warning = self.scan(code=1)["warnings"][0]
                self.assertIn(f"damaged labels: {library.saved_path(value)!r}", warning)
                self.assertEqual(self.sql(sql, self.ids["b.mp4"]), [("blob",)])

    def test_one_form_of_a_reminder(self):
        """An earlier version saved what its Python accepts. Python 3.9 knows one form only."""
        self.prepare()
        forms = ("20261224", "2026-12-24", "2026-W52-4", "2026W524")
        for form in (*forms, "2026-W52", "2026W52"):
            with self.subTest(form=form):
                day = "2026-12-24" if form in forms else "2026-12-21"
                self.damage(full(remind=form))
                self.assertEqual(self.item("b.mp4")["data"]["remind"], day)
                self.tag("b.mp4", "--tag", "more")
                self.assertEqual(self.item("b.mp4")["data"]["remind"], day)
                self.decide("b.mp4", "--later", "--remind", form)
                ((text,),) = self.sql("SELECT data FROM library WHERE path='b.mp4'")
                self.assertEqual(json.loads(text)["remind"], day)
        self.damage(full(remind="20000101"))
        due = self.report("review", "--due")["items"]
        self.assertEqual([clip["path"] for clip in due], ["b.mp4"])
        for form in (
            "2026-1224",
            "202612-24",
            "2026-13-01",
            "2026-W54-1",
            "2026-W52-8",
            "24.12.2026",
            "2026-12",
            "٢٠٢٦1224",
        ):
            with self.subTest(form=form):
                self.assertIsNone(library.saved_labels(full(remind=form)))
                self.report("decide", self.ids["b.mp4"], "--later", "--remind", form, code=2)

    def test_mark_and_labels_both_protect(self):
        """If the mark of the hold and the labels differ, one of them is damaged."""
        self.prepare("--reject")
        for mark, labels, held in (
            (0, full(choice="keep"), True),
            (1, full(choice="undecided"), True),
            (0, full(choice="undecided"), False),
        ):
            with self.subTest(mark=mark, held=held):
                self.damage(labels)
                self.sql("UPDATE library SET held=? WHERE path='b.mp4'", mark)
                self.assertEqual("b.mp4" in self.held(), held)

    def test_text_with_a_damaged_character(self):
        """SQLite does not return such a text as it is."""
        self.equal_clips("--reject")
        plan = self.base / "plan.json"
        good = full(choice="reject", ranges=[]).encode()
        for value in (good.replace(b"sunset", b"sun\xffset"), b"{\xc3", b"\xff" * 9):
            with self.subTest(value=value[:40]):
                self.restore()
                self.sql("UPDATE library SET data=CAST(? AS TEXT)", value)
                self.assertEqual(self.sql("SELECT typeof(data) FROM library"), [("text",)])
                for args in (("find",), ("history",), ("history", self.ids["b.mp4"])):
                    self.named(self.report(*args, code=1)["warnings"][0])
                self.assertEqual(self.held(), {"b.mp4"})
                self.refused("decide", self.ids["b.mp4"], "--keep")
                self.refused("plan", "--volume", "SHOOT", "--out", plan)
                self.decide("c.mp4", "--reject")
                plan.unlink(missing_ok=True)
                report = self.report("plan", "--volume", "SHOOT", "--out", plan, code=1)
                (clip,) = report["recordings"]
                self.named(report["warnings"][0])
                self.assertEqual(clip["survivor"]["path"], "a.mp4")
                self.named(self.scan("--exclude", "b.mp4", code=1)["warnings"][0])

    def test_clip_with_both_kinds_of_damage(self):
        self.prepare()
        self.damage("null")
        self.sql("UPDATE clips SET metadata='null' WHERE path='b.mp4'", name="catalog.sqlite")
        entry, labels = self.report("find", code=1)["warnings"]
        self.assertIn("1 clip has a damaged catalog entry: 'b.mp4'", entry)
        self.assertIn("Scan 'SHOOT' again", entry)
        self.named(labels)
        error = self.report("tag", "add", self.ids["b.mp4"], "--tag", "x", code=2)["errors"][0]
        self.assertIn("Damaged catalog entry of 'b.mp4'", error["error"])
        self.assertIn("Damaged labels of 'b.mp4'", error["error"])

    def test_same_file_under_another_path_is_held(self):
        self.prepare("--reject")
        identity = json.loads(self.sql("SELECT stamp FROM versions")[1][0])

        def check(value):
            with closing(catalog.connect(self.home)) as db:
                guards = CleanupGuards(Session.recovery(db, self.home, "SHOOT"))
                guards.review.refresh()
                self.assertEqual(set(guards.held("SHOOT")[1]), {"a.mp4", "b.mp4"})
                root = dict(db.execute("SELECT * FROM roots").fetchone())
                ((stamp,),) = db.execute("SELECT stamp FROM clips WHERE path='b.mp4'").fetchall()
                self.assertTrue(guards.held_there(root, "b.mp4", stamp))

        self.assertEqual(len(identity), 6)
        self.each(check, DAMAGED)

    def test_scan_moves_the_labels_of_the_other_clips(self):
        self.prepare()

        def check(value):
            for path in ("a.mp4", "b.mp4"):
                (self.root / path).chmod(0o600)
            report = self.scan(code=1)
            self.assertEqual((report["files"], report["labels"]["moved"]), (3, 1))
            self.assertEqual(self.tagged(), ["a.mp4"])
            (warning,) = report["warnings"]
            self.named(warning)
            self.assertEqual(self.held(), {"a.mp4", "b.mp4"})
            # The damaged labels wait. They are named again until they are repaired.
            report = self.scan(code=1)
            self.labels(report)
            self.named(report["warnings"][0])
            for path in ("a.mp4", "b.mp4"):
                (self.root / path).chmod(0o644)

        self.each(check)

    def test_labels_put_back_after_a_scan_move_to_the_new_clip(self):
        self.prepare()
        ((good,),) = self.sql("SELECT data FROM library WHERE path='b.mp4'")
        (self.root / "b.mp4").chmod(0o600)
        for value in FEW:
            with self.subTest(value=value):
                self.damage(value)
                self.scan(code=1)
                self.sql("UPDATE library SET data=? WHERE path='b.mp4'", good)
                self.labels(self.scan(), moved=1)
                self.assertEqual(self.item("b.mp4")["data"], json.loads(good))

    def test_scan_does_not_join_with_a_damaged_listed_clip(self):
        """The labels of an earlier version must not replace the damaged ones of the clip."""
        self.prepare()
        content = (self.root / "b.mp4").read_bytes()
        self.replace("b.mp4", b"x" * len(content))
        self.scan()
        self.tag("b.mp4", "--rating", "2")
        ((new,),) = self.sql(
            "SELECT id FROM library WHERE path='b.mp4' ORDER BY rowid DESC LIMIT 1"
        )
        self.save()
        for value in FEW:
            with self.subTest(value=value):
                self.restore()
                self.sql("UPDATE library SET data=? WHERE id=?", value, new)
                # Now the drive says that both versions are the same recording.
                with patch.object(versions, "compare", return_value="same"):
                    report = self.scan(code=1)
                self.named(report["warnings"][0])
                self.assertEqual(self.sql("SELECT data FROM library WHERE id=?", new), [(value,)])
                ((old,),) = self.sql("SELECT data FROM library WHERE id=?", self.ids["b.mp4"])
                self.assertEqual(json.loads(old)["choice"], "keep")

    def test_moved_volume_counts_the_clip(self):
        self.prepare()
        self.root = self.root.rename(self.base / "moved")

        def check(value):
            (error,) = self.scan(code=2)["errors"]
            self.assertEqual((error["labeled"], error["unchecked"]), (2, 0))

        self.each(check)

    def test_clip_that_leaves_the_list_counts_as_labeled(self):
        self.prepare()

        def check(value):
            report = self.scan("--exclude", "b.mp4", code=1)
            self.assertEqual(report["unlisted"]["exclude"], {"clips": 1, "labeled": 1})

        self.each(check, DAMAGED[:3] + FEW)

    def test_undo_of_other_changes(self):
        self.prepare()
        self.decide("a.mp4", "--later")
        batch = "SELECT batch FROM changes WHERE id=? ORDER BY revision DESC LIMIT 1"
        ((last,),) = self.sql(batch, self.ids["a.mp4"])
        self.save()
        for value in DAMAGED:
            for column in ("data", "before_data"):
                with self.subTest(column=column, value=repr(value)[:80]):
                    self.restore()
                    # All older entries, also those of the same clip.
                    sql = f"UPDATE changes SET {column}=? WHERE batch<>?"
                    self.sql(sql, value, last)
                    self.report("tag", "undo", last, "--apply")
                    self.assertEqual(self.item("a.mp4")["data"]["choice"], "keep")

    def test_undo_of_one_change_for_several_clips(self):
        """An undo is for the whole change. The other changes of these clips can be undone."""
        self.prepare()
        self.report("find", "--volume", "SHOOT", "--save-as", "all")
        batches = [
            self.report("decide", "--collection", "all", choice, "--apply")["batch"]
            for choice in ("--later", "--keep")
        ]
        self.save()
        for value in DAMAGED:
            with self.subTest(value=repr(value)[:80]):
                self.restore()
                sql = "UPDATE changes SET before_data=? WHERE batch=? AND id=?"
                self.sql(sql, value, batches[0], self.ids["b.mp4"])
                report = self.report("tag", "undo", batches[1], "--apply")
                self.assertEqual(report["files"], 3)
                self.assertEqual(self.item_of("b.mp4"), "later")

    def test_undo_without_a_readable_entry_is_refused(self):
        self.prepare()
        uid = self.ids["b.mp4"]
        ((batch,),) = self.sql("SELECT batch FROM changes WHERE id=? AND revision=3", uid)
        for value in DAMAGED:
            with self.subTest(value=repr(value)[:80]):
                self.restore()
                self.sql("UPDATE changes SET before_data=? WHERE batch=?", value, batch)
                before = self.read("review.sqlite")
                for apply in ((), ("--apply",)):
                    error = self.report("tag", "undo", batch, *apply, code=2)["errors"][0]["error"]
                    self.assertIn("Damaged history entry of 'b.mp4'", error)
                    self.assertIn("review.sqlite from your backup", error)
                self.assertEqual(self.read("review.sqlite"), before)

    def earlier_file(self):
        """Leave a Keep at the path of the second clip, on a file that is not there any more."""
        self.prepare()
        self.replace("b.mp4", b"x" * 500_000)
        self.labels(self.scan(), changed=1)
        self.save()
        return self.ids["b.mp4"]

    def test_release_of_a_damaged_earlier_version(self):
        uid = self.earlier_file()

        def check(value):
            for apply in ((), ("--apply",)):
                self.refused("tag", "release", uid, "--earlier", *apply)
            self.refused("tag", "add", uid, "--tag", "night")
            with self.assertRaises(Stale) as caught:
                library.check_hold(self.home, "SHOOT", "b.mp4")
            self.assertIn("Damaged labels of 'b.mp4'", str(caught.exception))

        self.each(check, DAMAGED[:3] + FEW)

    def test_refused_release_names_a_damaged_version_without_a_command(self):
        """The listed clip has no hold. The earlier version has damaged labels."""
        uid = self.earlier_file()
        self.tag("b.mp4", "--rating", "2")
        ((listed,),) = self.sql("SELECT id FROM library WHERE path='b.mp4' AND id<>?", uid)
        self.save()

        def refusal():
            report = self.report("tag", "release", listed, "--earlier", code=2)
            return report["errors"][0]["error"]

        command = f"pyvidsort tag release {uid} --earlier"
        self.assertIn(command, refusal())
        for value in FEW:
            with self.subTest(value=value):
                self.restore()
                self.sql("UPDATE library SET data=? WHERE id=?", value, uid)
                self.assertIn("Damaged labels of 'b.mp4'\n    Put back review.sqlite", refusal())
                self.assertNotIn(command, refusal())

    def test_release_names_the_listed_clip_with_damaged_labels(self):
        """The hold of the earlier file ends, but the listed clip still counts as protected."""
        uid = self.earlier_file()
        self.tag("b.mp4", "--rating", "2")
        sql = "SELECT id FROM library WHERE path='b.mp4' AND id<>?"
        ((listed,),) = self.sql(sql, uid)
        report = self.report("tag", "release", uid, "--earlier")["earlier_hold"]
        self.assertEqual((report["current_id"], report["current_held"]), (listed, False))
        self.save()
        for value in FEW:
            with self.subTest(value=value):
                self.restore()
                self.sql("UPDATE library SET data=? WHERE id=?", value, listed)
                report = self.report("tag", "release", uid, "--earlier", "--apply")["earlier_hold"]
                self.assertTrue(report["current_held"])
                self.assertEqual(self.held(), {"a.mp4", "b.mp4"})

    def test_batch_job_names_the_clip_and_goes_on(self):
        self.prepare()
        job = self.base / "job.json"
        roots = [{"name": "SHOOT", "path": str(self.root), "profile": "light"}]
        stages = ["scan", "exact", "tags"]
        job.write_text(json.dumps({"schema": 1, "stages": stages, "roots": roots}))

        def check(value):
            report = self.report("batch", "run", job, code=1)
            scan, _, tags = report["stages"]
            self.assertEqual([s["state"] for s in report["stages"]], ["partial", "ok", "partial"])
            for stage in (scan, tags):
                self.named(stage["report"]["warnings"][0])
            paths = [item["path"] for item in tags["report"]["items"]]
            self.assertEqual(paths, ["a.mp4", "b.mp4", "c.mp4"])

        self.each(check, FEW)

    def test_batch_job_does_not_repeat_an_older_exact_report(self):
        """The clip was held before too, so only the damage makes the older report wrong."""
        self.prepare()
        job = self.base / "job.json"
        roots = [{"name": "SHOOT", "path": str(self.root), "profile": "inventory"}]
        job.write_text(json.dumps({"schema": 1, "stages": ["scan", "exact"], "roots": roots}))
        self.report("batch", "run", job)

        def exact(code):
            (stage,) = [
                stage
                for stage in self.report("batch", "run", job, "--resume", code=code)["stages"]
                if stage["stage"] == "exact"
            ]
            return stage.get("resumed"), stage["report"]["excluded"]["b.mp4"]

        self.assertEqual(exact(0), (True, ["creator hold"]))
        self.save()
        for value in FEW:
            with self.subTest(value=value):
                self.damage(value)
                # The scan names the clip too, so the job has a warning.
                found = exact(1)
                self.assertEqual(found, (None, ["creator hold", library.DAMAGED]))
                self.sql("UPDATE library SET data=? WHERE path='b.mp4'", full(choice="keep"))
                self.assertEqual(exact(0), (None, ["creator hold"]))

    def exact(self, *args):
        """Return the report about copies and its text."""
        words = ("duplicates", "--volume", "SHOOT", *args)
        return self.report(*words), self.terminal(*words)

    def test_copy_report_names_the_clip_and_never_counts_it(self):
        self.equal_clips("--keep")
        held = self.exact()[0]
        self.assertEqual(held["excluded_check"]["with_copy"], ["b.mp4"])

        def check(value):
            data, text = self.exact()
            self.assertEqual(data["excluded"], {"b.mp4": ["creator hold", library.DAMAGED]})
            self.assertEqual(
                data["excluded_check"],
                {"with_copy": [], "without_copy": [], "not_compared": {"b.mp4": library.DAMAGED}},
            )
            self.assertEqual(data["excluded_copies"], [])
            (group,) = data["groups"]
            self.assertEqual((group["keeper"], group["copies"]), ("a.mp4", ["c.mp4"]))
            self.assertEqual(data["logical_potential_bytes"], 1000)
            self.named(text)
            self.assertIn("This report never counts such a clip as a copy.", text)
            self.assertIn("With an identical copy on this volume: 0 of 1", text)
            # No command can help before the labels are readable.
            self.assertNotIn("pyvidsort find", text)
            text = self.terminal("duplicates", "--volume", "SHOOT", "--redact")
            counts = json.loads(text.partition("\n")[0])
            self.assertEqual(counts["exclusions"], {"creator hold": 1, library.DAMAGED: 1})
            self.assertNotIn("b.mp4", json.dumps(counts))

        self.each(check)

    def test_clip_is_no_copy_of_another_held_clip(self):
        self.equal_clips("--undecided")
        (self.root / "c.mp4").unlink()
        self.scan()
        self.decide("a.mp4", "--keep")
        self.assertEqual(self.exact()[0]["excluded_check"]["with_copy"], ["a.mp4"])
        self.save()

        def check(value):
            data, _ = self.exact()
            self.assertEqual((data["groups"], data["excluded_copies"]), ([], []))
            self.assertEqual(data["excluded_check"]["with_copy"], [])
            self.assertEqual(
                data["excluded_check"]["not_compared"],
                {"a.mp4": "a file of the same size was not compared", "b.mp4": library.DAMAGED},
            )

        self.each(check)

    def test_card_check_counts_no_clip_with_damaged_labels(self):
        """On the card and on the other volume, the copy is not certain."""
        self.equal_clips("--undecided")
        for name in ("a.mp4", "c.mp4"):
            (self.root / name).unlink()
        self.scan()
        vault = self.base / "VAULT"
        vault.mkdir()
        (vault / "copy.mp4").write_bytes((self.root / "b.mp4").read_bytes())
        self.report("scan", vault, "--volume", "VAULT")
        self.add("copy.mp4", "--tag", "vault")
        self.save()
        words = ("--keeper-volume", "VAULT")
        self.assertEqual(self.exact(*words)[0]["keeper_check"]["with_copy"], ["b.mp4"])
        causes = {"b.mp4": library.DAMAGED, "copy.mp4": "a file of the same size was not compared"}
        for (path, cause), value in itertools.product(causes.items(), FEW):
            with self.subTest(path=path, value=value):
                self.damage(value, path)
                data, text = self.exact(*words)
                self.assertEqual(
                    data["keeper_check"],
                    {"with_copy": [], "without_copy": [], "not_compared": {"b.mp4": cause}},
                )
                self.assertEqual((data["groups"], data["logical_potential_bytes"]), ([], 0))
                self.assertIn(f"1 clip has damaged labels: {path!r}", text)
                self.assertIn("identical copy on [VAULT]: 0 of 1", text)

    def test_storage_review_names_no_command_that_cannot_help(self):
        self.equal_clips("--keep")
        queue = ("review", "--list", "--volume", "SHOOT", "--evidence", "exact")
        self.assertIn("pyvidsort duplicates", self.report(*queue)["compare_command"])

        def check(value):
            report = self.report(*queue)
            self.assertEqual((report["files"], report["verified_bytes"]), (1, 1000))
            self.assertIsNone(report["compare_command"])
            self.assertIn(
                f"Excluded 'b.mp4' creator hold, {library.DAMAGED}", self.terminal(*queue)
            )

        self.each(check)

    def test_undo_of_a_release_with_other_damaged_entries(self):
        uid = self.earlier_file()
        released = self.report("tag", "release", uid, "--earlier", "--apply")["batch"]
        self.assertEqual(self.held(), {"a.mp4"})
        self.save()
        for value in DAMAGED:
            for column in ("data", "before_data"):
                with self.subTest(column=column, value=repr(value)[:80]):
                    self.restore()
                    sql = f"UPDATE changes SET {column}=? WHERE batch<>?"
                    self.sql(sql, value, released)
                    self.report("tag", "undo", released, "--apply")
                    self.assertEqual(self.held(), {"a.mp4", "b.mp4"})
                    # And the hold can be ended again.
                    self.report("tag", "release", uid, "--earlier", "--apply")
                    self.assertEqual(self.held(), {"a.mp4"})
        for value in FEW:
            with self.subTest(own=value):
                self.restore()
                self.sql("UPDATE changes SET before_data=? WHERE batch=?", value, released)
                error = self.report("tag", "undo", released, code=2)["errors"][0]["error"]
                self.assertIn("Damaged history entry of 'b.mp4'", error)
                # No command can change the labels of an earlier version by hand.
                self.assertNotIn(library.BY_HAND, error)
                self.assertIn("set it on the listed clip", error)
                self.restore()
                self.sql("UPDATE library SET data=? WHERE id=?", value, uid)
                self.refused("tag", "undo", released, "--apply")

    def test_unknown_change_ends_no_hold(self):
        """A hold that a person took back and perhaps set again stays when versions join."""
        self.scan()
        self.add("b.mp4", "--favorite")
        self.add("b.mp4", "--no-favorite")
        self.add("b.mp4", "--favorite")
        old = self.item("b.mp4")["id"]
        (self.root / "b.mp4").chmod(0o600)
        self.save()
        for value in DAMAGED:
            for column in ("data", "before_data"):
                with self.subTest(column=column, value=repr(value)[:80]):
                    self.restore()
                    sql = f"UPDATE changes SET {column}=? WHERE id=? AND revision=3"
                    self.sql(sql, value, old)
                    self.labels(self.scan(), moved=1)
                    self.assertTrue(self.item("b.mp4")["data"]["favorite"])
                    self.assertEqual(self.held(), {"b.mp4"})

    def test_unknown_change_moves_no_reject(self):
        """A decision can be unknown, so the scan asks for a new one."""
        self.scan()
        self.decide("b.mp4", "--reject", "--acknowledge-unique")
        self.tag("b.mp4")
        self.tag("b.mp4", "--tag", "harbor")
        old = self.item("b.mp4")["id"]
        # A Reject moves only if the change time is still the same.
        self.root = self.root.rename(self.base / "moved")
        self.save()
        self.labels(self.scan("--confirm-root"), moved=1)
        self.assertEqual(self.item_of("b.mp4"), "reject")
        places = itertools.product((1, 2, 3), ("data", "before_data"), FEW)
        for revision, column, value in places:
            with self.subTest(revision=revision, column=column, value=value):
                self.restore()
                sql = f"UPDATE changes SET {column}=? WHERE id=? AND revision=?"
                self.sql(sql, value, old, revision)
                report = self.scan("--confirm-root")
                self.assertEqual(report["rejects_to_review"], ["b.mp4"])
                self.assertEqual(self.item_of("b.mp4"), "undecided")

    def test_good_labels_are_not_damaged(self):
        for value in (library.EMPTY, FULL, {**FULL, "remind": "2024-05-01", "rating": 5}):
            self.assertEqual(library.saved_labels(json.dumps(value)), value)
        value = copy.deepcopy(FULL)
        value.update(choice="reject", notes="a\u00e9 \u6f22 \U0001f600", ranges=[])
        self.assertEqual(library.saved_labels(json.dumps(value)), value)
        self.assertEqual(library.saved_labels(json.dumps(value, ensure_ascii=False)), value)


class DamagedLabelCleanupTests(ReviewFixture):
    """The checks between a plan and the purge, with labels that are damaged in the meantime."""

    invoke = test_plans.PlanTests.invoke
    approve = test_plans.PlanTests.approve
    reject = test_plans.PlanTests.reject
    freeze = test_plans.PlanTests.freeze

    def setUp(self):
        super().setUp()
        self.original = self.target.read_bytes()
        self.file = self.home / "review.json"
        self.plan = ["plan", "--volume", "Test", "--out", self.file, "--goal", "1GiB"]
        self.show = ["plan", "show", self.file]
        self.q = ["quarantine", "--plan", self.file]
        self.reject()
        self.labels = (self.home / "review.sqlite").read_bytes()

    def sql(self, statement, *values):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            return db.execute(statement, values).fetchall()

    def test_approved_plan_does_not_move_the_clip(self):
        self.freeze()
        for value in FEW:
            with self.subTest(value=value):
                ((good,),) = self.sql("SELECT data FROM library")
                self.sql("UPDATE library SET data=?", value)
                self.approve(*self.q, "--apply", code=2)
                self.assertEqual(self.target.read_bytes(), self.original)
                self.sql("UPDATE library SET data=?", good)

    def test_cleanup_page_counts_the_clip_as_protected(self):
        ((good,),) = self.sql("SELECT data FROM library")
        for value in FEW:
            with self.subTest(value=value):
                self.sql("UPDATE library SET data=?", value)
                report = Cleanup(Session.recovery(self.db, self.home, "Test"), True).preview()
                # Unknown is not zero.
                self.assertIsNone(report["rejected"])
                (trouble,) = report["trouble"]
                self.assertIn(f"damaged labels: '{self.target.name}'", trouble)
                self.assertIn("Put back review.sqlite from your backup", trouble)
        self.sql("UPDATE library SET data=?", good)
        report = Cleanup(Session.recovery(self.db, self.home, "Test"), True).preview()
        self.assertEqual((report["rejected"]["files"], report["trouble"]), (1, []))

    def test_batch_list_names_the_clip_and_does_not_offer_it(self):
        basket = Basket(Cleanup(Session.recovery(self.db, self.home, "Test"), True))
        (row,) = basket.request({"action": "list"})["rows"]
        self.assertEqual((row["path"], row["blocked"]), (self.target.name, ""))
        for value in FEW:
            with self.subTest(value=value):
                self.sql("UPDATE library SET data=?", value)
                (row,) = basket.request({"action": "list"})["rows"]
                self.assertIn(f"Damaged labels of '{self.target.name}'", row["blocked"])
                with self.assertRaises(Stale):
                    basket.request({"action": "preview", "ids": [row["id"]]})

    def test_segment_cut_of_a_clip_with_damaged_labels_is_refused(self):
        self.invoke("decide", self.uid, "--undecided")
        for value in FEW:
            with self.subTest(value=value):
                self.sql("UPDATE library SET data=?", value)
                with library.connect(self.home) as review:
                    items = library.records(self.db, review, {"volume": "Test"})
                session = Session.recovery(self.db, self.home, "Test")
                named = {i["path"]: i for i in items}
                with self.assertRaisesRegex(Stale, "Damaged labels of 'edit.mp4'"):
                    plans.check_recordings(self.db, session, {"edit.mp4"}, set(), named, set())

    def test_purge_refuses_the_clip(self):
        self.freeze()
        self.approve(*self.q, "--apply")
        ((good,),) = self.sql("SELECT data FROM library")
        purge = Purge(Session.recovery(self.db, self.home, "Test"))
        selection = {"ids": [self.entry["id"]], "goal_bytes": 0}
        self.assertFalse(purge.preview(selection)["blocked"])
        for value in FEW:
            with self.subTest(value=value):
                self.sql("UPDATE library SET data=?", value)
                (blocked,) = purge.preview(selection)["blocked"]
                self.assertIn("Damaged labels of", blocked["error"])
        self.sql("UPDATE library SET data=?", good)
        self.assertFalse(purge.preview(selection)["blocked"])

    def test_purge_uses_only_a_copy_with_readable_labels(self):
        """A purge without a frozen survivor looks at each copy."""
        third = self.root / "other.mp4"
        third.write_bytes(self.original)
        with self.db:
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions,metadata)
                   VALUES('Test','other.mp4',1,?,?,'[]','[]','{}')""",
                (len(self.original), catalog.stamp(third.stat())),
            )
        self.freeze()
        self.approve(*self.q, "--apply")
        session = Session.recovery(self.db, self.home, "Test")
        (record,) = [r for r in Journal(session).records() if r["path"] == self.target.name]
        record = {k: v for k, v in record.items() if k != "survivor"}
        self.assertEqual(exact_survivor(session, record, self.db)[0], self.reference.name)
        add = "INSERT INTO library VALUES(?,'Test',?,1,0,'null')"
        for name, following in ((self.reference.name, "other.mp4"), ("other.mp4", None)):
            row = self.db.execute("SELECT stamp FROM clips WHERE path=?", (name,)).fetchone()
            self.sql(add, library.clip_id(session.root, name, row[0]), name)
            if following:
                self.assertEqual(exact_survivor(session, record, self.db)[0], following)
            else:
                with self.assertRaisesRegex(Stale, f"No independent copy.*{self.reference.name}"):
                    exact_survivor(session, record, self.db)

    @unittest.skipUnless(
        sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required"
    )
    def test_browser_library(self):
        """One clip has damaged labels. The other one has a damaged suggestion."""
        name, other = self.target.name, self.reference.name
        items = {item["path"]: item["id"] for item in self.invoke("find")["items"]}
        self.sql("UPDATE library SET data='null' WHERE path=?", name)
        moments = [{"source": "original", "at": 1}]
        good = {"model": "vision", "digest": "d" * 64, "prompt": "p", "moments": moments}
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            for uid, label, evidence in (("1", "boat", good), ("2", "coast", {})):
                db.execute(
                    "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,'x',?)",
                    (uid, items[other], label, json.dumps(evidence)),
                )
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        warning = f"1 clip has damaged labels: '{name}'"
        page.locator("#status").filter(has_text=warning).wait_for()
        page.locator(".clip button").filter(has_text=name).click()
        advice = "Damaged labels. Put back review.sqlite from your backup"
        page.locator("#offline").filter(has_text=advice).wait_for()
        self.assertFalse(page.locator("#editor").is_visible())
        self.assertTrue(page.locator(".clip").filter(has_text=name).locator("input").is_disabled())
        page.locator(".clip button").filter(has_text=other).click()
        page.locator(".proposal").filter(has_text="boat").get_by_text("Accept").wait_for()
        damaged = page.locator(".proposal").filter(has_text="coast")
        damaged.filter(has_text="Run suggest-tags again for this clip.").wait_for()
        self.assertEqual(damaged.locator("button").count(), 0)
        self.assertFalse(page.locator("#offline").is_visible())

    def test_survivor_with_damaged_labels_is_no_survivor(self):
        self.freeze()
        session = Session.recovery(self.db, self.home, "Test")
        root = session.root
        row = self.db.execute("SELECT * FROM clips WHERE path=?", (self.reference.name,)).fetchone()
        uid = library.clip_id(root, row["path"], row["stamp"])
        survivors = Survivors(session, Journal(session).records())
        proof = survivors.proof(self.target.name, self.stamp_of(self.target.name))
        place = uid, "Test", row["path"], 1, 0
        self.assertEqual(len(list(survivors.alternatives(proof, set()))), 1)
        self.sql("INSERT INTO library VALUES(?,?,?,?,?,?)", *place, json.dumps(library.EMPTY))
        self.assertEqual(len(list(survivors.alternatives(proof, set()))), 1)
        self.sql("UPDATE library SET path=? WHERE id=?", row["path"].encode(), uid)
        self.assertEqual(list(survivors.alternatives(proof, set())), [])
        self.sql("UPDATE library SET path=? WHERE id=?", row["path"], uid)
        for value in DAMAGED:
            with self.subTest(value=repr(value)[:80]):
                self.sql("UPDATE library SET data=? WHERE id=?", value, uid)
                self.assertEqual(list(survivors.alternatives(proof, set())), [])

    def damage_reference(self):
        row = self.db.execute("SELECT * FROM clips WHERE path=?", (self.reference.name,)).fetchone()
        root = Session.recovery(self.db, self.home, "Test").root
        uid = library.clip_id(root, row["path"], row["stamp"])
        self.sql("INSERT INTO library VALUES(?,?,?,1,0,?)", uid, "Test", row["path"], "null")

    def test_refusal_names_the_unread_copy(self):
        self.freeze()
        self.damage_reference()
        session = Session.recovery(self.db, self.home, "Test")
        survivors = Survivors(session, Journal(session).records())
        stamp = self.stamp_of(self.target.name)
        proof = survivors.proof(self.target.name, stamp)
        # An earlier cleanup took another copy of this content.
        survivors.archived[proof["bytes"]] = {proof["sha256"]}
        with self.assertRaises(Stale) as caught:
            survivors.protect_single({"path": self.target.name}, stamp, set())
        self.assertIn("No independent live survivor would remain", str(caught.exception))
        self.assertIn(f"Damaged labels of '{self.reference.name}'", str(caught.exception))

    def test_page_names_the_unread_copy(self):
        self.damage_reference()
        basket = Basket(Cleanup(Session.recovery(self.db, self.home, "Test"), True))
        rows = basket.request({"action": "list"})["rows"]
        (uid,) = [row["id"] for row in rows if row["path"] == self.target.name]
        (row,) = basket.request({"action": "preview", "ids": [uid]})["recordings"]
        self.assertTrue(row["last_copy"])
        self.assertIn(f"Damaged labels of '{self.reference.name}'", row["unread_copies"])

    def stamp_of(self, path):
        return self.db.execute("SELECT stamp FROM clips WHERE path=?", (path,)).fetchone()[0]


if __name__ == "__main__":
    unittest.main()


COLUMNS = ("before_data", "data", "before_data data")


class DamagedUndoTests(test_undo.Commands, unittest.TestCase):
    """Damage can only add a refusal. It never lets an undo go past a change or lose a hold."""

    save = test_damaged_state.DamagedStateTests.save
    read = test_damaged_state.DamagedStateTests.read
    restore = DamagedLabelTests.restore
    keyword = test_undo.UndoTests.keyword
    words = test_undo.UndoTests.words

    def damage(self, columns, revision, value="null"):
        self.restore()
        for column in columns.split():
            self.sql(f"UPDATE changes SET {column}=? WHERE revision=?", value, revision)

    def refused(self, batch, words):
        before = self.sql("SELECT * FROM changes"), self.sql("SELECT * FROM library")
        for apply in ((), ("--apply",)):
            error = self.report("tag", "undo", batch, *apply, code=2)["errors"][0]["error"]
            self.assertIn(words, error)
        self.assertEqual(
            (self.sql("SELECT * FROM changes"), self.sql("SELECT * FROM library")), before
        )
        return error

    def test_undo_stops_at_a_damaged_later_change(self):
        self.ready()
        batches = [self.keyword(word) for word in ("one", "two", "three")]
        self.undo(batches[2])
        self.save()
        named = (
            f"'a.mp4' was changed after this batch. The later batch {batches[1]} cannot be undone. "
            "Damaged history entry of 'a.mp4'"
        )
        for column, value in itertools.product(COLUMNS, DAMAGED):
            with self.subTest(column=column, value=repr(value)[:80]):
                self.damage(column, 2, value)
                error = self.refused(batches[0], named)
                self.assertNotIn("pyvidsort tag", error)
                self.assertEqual(error.count(library.BY_HAND), 1)
                self.refused(batches[1], "Damaged history entry of 'a.mp4'")
                self.assertEqual(self.words(), ["one", "two"])

    def test_damaged_entry_of_the_change_itself(self):
        """Nobody is sent to undo a later change for nothing."""
        self.ready()
        first, second = self.keyword("one"), self.keyword("two")
        self.save()
        for column, value in itertools.product(COLUMNS, DAMAGED):
            with self.subTest(column=column, value=repr(value)[:80]):
                self.damage(column, 1, value)
                self.refused(first, "Damaged history entry of 'a.mp4'")
                self.undo(second)
                # Labels from after the change must show that the history leads to the present ones.
                self.refused(first, "Damaged history entry of 'a.mp4'")
                self.assertEqual(self.words(), ["one"])

    def test_damaged_newest_entry_that_an_undo_does_not_need(self):
        """The undo needs only the labels from before the newest change. So its command works."""
        self.ready()
        first, second = self.keyword("one"), self.keyword("two")
        self.save()
        for value in DAMAGED:
            with self.subTest(value=repr(value)[:80]):
                self.damage("data", 2, value)
                self.refused(
                    first, f"First undo this later change:\n  pyvidsort tag undo {second} "
                )
                self.undo(second)
                self.assertEqual(self.words(), ["one"])

    def test_later_batch_with_another_damaged_clip(self):
        """The later batch looks fine for the first clip. Only its trial finds the damage."""
        self.ready()
        first = self.keyword("one")
        both = self.keyword("two", "a.mp4", "b.mp4")
        last = self.keyword("three", "b.mp4")
        self.refused(first, f"First undo this later change:\n  pyvidsort tag undo {last} ")
        self.save()
        uid = self.uid("b.mp4")
        labels = "UPDATE library SET data=? WHERE id=?"
        entry = "UPDATE changes SET before_data=? WHERE id=? AND revision="
        for sql, batch, reason in (
            (labels, both, "Damaged labels of 'b.mp4'"),
            (entry + "1", both, "Damaged history entry of 'b.mp4'"),
            (entry + "2", last, "Damaged history entry of 'b.mp4'"),
        ):
            for value in FEW:
                with self.subTest(sql=sql, value=value):
                    self.restore()
                    self.sql(sql, value, uid)
                    named = f"The later batch {batch} cannot be undone. {reason}"
                    self.assertNotIn("pyvidsort tag", self.refused(first, named))
                    # Undoing it by hand is refused for the same reason.
                    self.refused(batch, reason)

    def test_batch_number_that_nobody_can_type(self):
        self.ready()
        first, _ = self.keyword("one"), self.keyword("two")
        self.save()
        for value in ("'a' || char(10)", "char(27)", "CAST(X'FF' AS TEXT)", "X'61'"):
            with self.subTest(value=value):
                self.restore()
                self.sql(f"UPDATE changes SET batch={value} WHERE revision=2")
                error = self.report("tag", "undo", first, code=2)["errors"][0]["error"]
                self.assertIn("Damaged history entry of 'a.mp4'", error)
                self.assertNotIn("pyvidsort tag", error)
                self.assertEqual(self.words(), ["one", "two"])

    def test_clip_with_a_new_id_and_damaged_labels(self):
        """No release and no change by hand can work, so the refusal names none."""
        self.ready()
        self.run_on(("tag", "add", "--tag", "one"), "a.mp4")
        batch, old = self.run_on(("decide", "--keep"), "a.mp4")["batch"], self.uid("a.mp4")
        self.replace("a.mp4", b"x" * 500_000)
        self.scan("--profile", "inventory")
        new = self.uid("a.mp4")
        self.run_on(("tag", "add", "--tag", "two"), "a.mp4")
        self.assertIn(f"tag release {old} --earlier", self.undo(batch, code=2))
        self.save()
        for uid, value in itertools.product((old, new), FEW):
            with self.subTest(earlier=uid == old, value=value):
                self.restore()
                self.sql("UPDATE library SET data=? WHERE id=?", value, uid)
                error = self.refused(batch, "Damaged labels of 'a.mp4'")
                self.assertNotIn(library.BY_HAND, error)
                if uid == old:
                    self.assertNotIn("tag release", error)

    def test_undo_that_would_reject_a_clip_beside_damaged_labels(self):
        """Damaged labels of another version hold the path. They also make a copy no survivor."""
        for path in ("b.mp4", "c.mp4"):
            (self.root / path).write_bytes((self.root / "a.mp4").read_bytes())
        self.ready()
        self.run_on(("decide", "--reject"), "a.mp4")
        batch = self.run_on(("decide", "--undecided"), "a.mp4")["batch"]
        test_undo.UndoTests.another_version(self, "a.mp4")
        for path in ("b.mp4", "c.mp4"):
            self.keyword("copy", path)
        self.save()
        for value in FEW:
            with self.subTest(value=value):
                self.restore()
                self.sql("UPDATE library SET data=? WHERE id=?", value, "x" * 32)
                again = "An undo would reject 'a.mp4' again. Damaged labels of 'a.mp4'"
                self.assertNotIn(library.BY_HAND, self.refused(batch, again))
                self.restore()
                self.sql("UPDATE library SET data=? WHERE path<>'a.mp4'", value)
                self.refused(batch, "Keep an exact survivor. Damaged labels of 'b.mp4', 'c.mp4'")
                # One readable copy is enough.
                self.restore()
                self.sql("UPDATE library SET data=? WHERE path='b.mp4'", value)
                self.undo(batch)
                self.assertEqual(self.item("a.mp4")["data"]["choice"], "reject")

    def test_one_damaged_clip_of_a_batch(self):
        self.ready()
        batch = self.keyword("one", *test_undo.NAMES)
        self.save()
        whole = "An undo needs all 3 clips of the batch."
        self.sql("UPDATE changes SET before_data='null' WHERE id=?", self.uid("b.mp4"))
        self.assertIn(whole, self.refused(batch, "Damaged history entry of 'b.mp4'"))
        self.restore()
        self.sql("UPDATE library SET data='null' WHERE path='b.mp4'")
        self.assertIn(whole, self.refused(batch, "Damaged labels of 'b.mp4'"))
        self.assertEqual([self.words(path) for path in ("a.mp4", "c.mp4")], [["one"], ["one"]])

    def test_damaged_labels_are_never_unchanged(self):
        """An earlier pyvidsort saved a change that made no difference."""
        self.ready()
        self.keyword("one")
        self.by_earlier_pyvidsort("a.mp4", "repeat")
        self.unchanged(self.undo("repeat"))
        command = ("tag", "add", self.uid("a.mp4"), "--tag", "one")
        self.unchanged(self.report(*command))
        self.save()
        for value in DAMAGED:
            with self.subTest(value=repr(value)[:80]):
                self.restore()
                self.sql("UPDATE library SET data=? WHERE path='a.mp4'", value)
                self.refused("repeat", "Damaged labels of 'a.mp4'")
                error = self.report(*command, code=2)["errors"][0]["error"]
                self.assertIn("Damaged labels of 'a.mp4'", error)
                self.damage("before_data", 2, value)
                self.refused("repeat", "Damaged history entry of 'a.mp4'")
                self.damage("before_data data", 2, value)
                self.refused("repeat", "Damaged history entry of 'a.mp4'")
                self.damage("data", 2, value)
                report = self.undo("repeat")
                self.assertEqual((report["changed"], self.words()), (1, ["one"]))

    def test_repeat_is_saved_if_the_history_does_not_show_the_first_time(self):
        """With another version, a scan compares the times. So in doubt the repeat counts."""
        self.ready()
        self.run_on(("decide", "--undecided", "--favorite"), "a.mp4")
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        self.run_on(("decide", "--keep"), "a.mp4")
        self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))
        self.save()
        uid = self.uid("a.mp4")
        for column in ("before_data", "data"):
            with self.subTest(column):
                self.restore()
                self.sql(f"UPDATE changes SET {column}='null' WHERE id=?", uid)
                self.assertEqual(self.run_on(("decide", "--keep"), "a.mp4")["changed"], 1)
                self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))

    def test_keyword_sources_after_an_undo_past_a_damaged_entry(self):
        self.ready()
        self.keyword("harbor")
        merge = self.run_on(("tag", "merge", "--rename", "harbor", "coast"), "a.mp4")["batch"]
        self.by_earlier_pyvidsort("a.mp4", "repeat")
        self.undo(merge)
        self.save()

        def source():
            (item,) = self.report("find", "--path", "a.mp4", "--origins")["items"]
            ((word, origin),) = [(e["keyword"], e["origin"]) for e in item["keyword_origins"]]
            self.assertEqual(word, "harbor")
            return origin

        self.assertEqual(source(), "manual")
        for column, revision in itertools.product(("before_data", "data"), (1, 2, 3, 4)):
            with self.subTest(column=column, revision=revision):
                self.damage(column, revision)
                self.assertIn(source(), ("manual", "unknown"))
                if column == "data":
                    self.assertEqual(source(), "unknown")

    def held_after_a_scan(self):
        """Give the clip a new ID. The scan must move the Keep, whatever entry is damaged."""
        count = self.changes()
        self.other_number()
        self.save()
        for column, revision, value in itertools.product(COLUMNS, range(1, count + 1), FEW):
            with self.subTest(column=column, revision=revision, value=value):
                self.damage(column, revision, value)
                self.scan("--profile", "inventory", "--confirm-root")
                self.assertEqual(self.item("a.mp4")["data"]["choice"], "keep")
                self.assertEqual(self.held(), {"a.mp4"})

    def test_scan_keeps_a_hold_that_an_undo_brought_back(self):
        """If damage hides which change an undo took back, no release of a hold counts as valid."""
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        released = self.run_on(("decide", "--undecided"), "a.mp4")["batch"]
        self.by_earlier_pyvidsort("a.mp4", "repeat")
        self.undo(released)
        self.assertEqual(self.sql("SELECT origin FROM changes")[-1], (library.UNDO_EARLIER,))
        self.held_after_a_scan()

    def test_scan_keeps_a_hold_before_an_undo_without_a_difference(self):
        """If this undo is damaged, it must not look like the undo of the Keep."""
        self.ready()
        for choice in ("--keep", "--undecided", "--keep"):
            self.run_on(("decide", choice), "a.mp4")
        self.by_earlier_pyvidsort("a.mp4", "repeat")
        self.by_earlier_pyvidsort("a.mp4", "undo", library.UNDO_EARLIER)
        self.held_after_a_scan()

    def test_scan_asks_about_a_reject_after_a_damaged_undo(self):
        """The undo can have shown the clip without its Reject."""
        self.ready()
        self.run_on(("decide", "--reject", "--acknowledge-unique"), "a.mp4")
        self.undo(self.keyword("one"))
        # A Reject moves only if the change time is still the same.
        self.root = self.root.rename(self.base / "moved")
        self.save()
        scan = ("--profile", "inventory", "--confirm-root")
        self.assertEqual(self.scan(*scan)["rejects_to_review"], [])
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "reject")
        self.damage("data", 3)
        self.assertEqual(self.scan(*scan)["rejects_to_review"], ["a.mp4"])
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "undecided")

    def outcomes(self, batches):
        """Return for each batch the labels that an undo would save, or None if it is refused."""
        found = []
        with closing(catalog.connect(self.home)) as index, library.connect(self.home) as db:
            for batch in batches:
                try:
                    (item,) = library.undo(index, self.home, db, batch, False)["items"]
                    found.append(item["data"])
                except Stale:
                    found.append(None)
        return found

    def test_damage_changes_no_result_of_an_undo(self):
        """Compare each undo with and without one damaged entry, after random steps."""
        self.ready()
        self.save()
        allowed = 0
        for seed in range(12):
            dice = random.Random(seed)
            self.restore()
            batches = []
            for number in range(6):
                action = dice.choice(("tag", "tag", "repeat", "undo", "undo"))
                if action == "tag":
                    batches.append(self.keyword(f"word {number}"))
                elif action == "repeat":
                    batches.append(f"repeat {number}")
                    self.by_earlier_pyvidsort("a.mp4", batches[-1])
                else:
                    ready = [b for b, d in zip(batches, self.outcomes(batches)) if d is not None]
                    if ready:
                        batches.append(self.undo(dice.choice(ready))["batch"])
                        batches = [batch for batch in batches if batch]
            present = self.item("a.mp4")["data"]
            good = self.outcomes(batches)
            files = self.files
            self.save()
            count = self.changes()
            for column, revision in itertools.product(COLUMNS, range(1, count + 1)):
                with self.subTest(seed=seed, column=column, revision=revision):
                    self.damage(column, revision)
                    for batch, expected, found in zip(batches, good, self.outcomes(batches)):
                        # A change without a difference can be undone too. That changes nothing.
                        self.assertIn(found, (None, expected, present), batch)
                        self.assertFalse(expected is None and found not in (None, present), batch)
                        allowed += found is not None
            self.files = files
        self.assertGreater(allowed, 100)
