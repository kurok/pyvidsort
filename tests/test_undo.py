"""A command that changes nothing leaves no trace, and an undo works or says why it does not."""

import copy
import io
import json
import os
import random
import re
import shlex
import sqlite3
import sys
import unittest
from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import catalog, holds, library, suggestions, versions
from pyvidsort.cli import main, parser, run
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_holds import Helpers
from tests.test_web import ReviewFixture

NAMES = ("a.mp4", "b.mp4", "c.mp4")


class Commands(Helpers):
    def ready(self):
        self.scan("--profile", "inventory")
        self.durations()

    def uid(self, path):
        return self.item(path)["id"]

    def run_on(self, command, *paths, code=0, call=None):
        """Python 3.9 accepts the IDs only before the options."""
        words = 1 if command[0] == "decide" else 2
        ids = [self.uid(path) for path in paths]
        return (call or self.report)(*command[:words], *ids, *command[words:], code=code)

    def undo(self, batch, code=0):
        report = self.report("tag", "undo", batch, "--apply", code=code)
        return report["errors"][0]["error"] if code else report

    def state(self, *paths):
        return [self.item(path)["data"] for path in paths]

    def changes(self):
        return self.sql("SELECT count(*) FROM changes")[0][0]

    def by_earlier_pyvidsort(self, path, batch, origin="manual"):
        """Save the labels again without a difference, as every command did before."""
        item = self.item(path)
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            place = item["id"], "SHOOT", path, item["revision"] + 1
            library.write(db, *place, item["data"], item["data"], batch, origin)

    def any_status(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([*args, "--work-dir", str(self.home), "--json"])
        return code, json.loads(out.getvalue())

    def unchanged(self, report, files=1):
        """This is what a script reads if a command had nothing to do."""
        self.assertEqual(
            [report[key] for key in ("status", "files", "changed", "batch", "applied")],
            ["ok", files, 0, None, False],
        )
        self.assertEqual([item["changed"] for item in report["items"]], [False] * files)


class RepeatTests(Commands, unittest.TestCase):
    def test_repeated_command_leaves_the_undo_of_the_first_one(self):
        commands = {
            "keyword": ("tag", "add", "--tag", "harbor"),
            "another case": ("tag", "add", "--tag", "HARBOR", "--tag", "harbor"),
            "fields": ("tag", "add", "--rating", "4", "--project", "Trip", "--favorite"),
            "merge": ("tag", "merge", "--rename", "coast", "shore"),
            "release": ("tag", "release", "--apply"),
            "keep": ("decide", "--keep", "--reason", "calm"),
            "protected": ("decide", "--protect"),
            "later": ("decide", "--later", "--remind", "2027-01-20"),
            "reject": ("decide", "--reject", "--acknowledge-unique"),
        }
        for name in commands:
            (self.root / f"{name}.mp4").write_bytes(name.encode() * 10)
        self.ready()
        for name, command in commands.items():
            with self.subTest(name):
                path = f"{name}.mp4"
                self.run_on(("tag", "add", "--tag", "coast"), path)
                if name == "release":
                    self.run_on(("tag", "add", "--in", "1", "--out", "2"), path)
                before = self.item(path)
                first = self.run_on(command, path)
                self.assertEqual((first["files"], first["changed"]), (1, 1))
                after, count = self.item(path), self.changes()
                self.assertEqual(after["revision"], before["revision"] + 1)
                for _ in range(2):
                    self.unchanged(self.run_on(command, path))
                text = self.run_on(command, path, call=self.terminal)
                self.assertTrue(text.startswith("Nothing to change\n1 matches\n"), text)
                self.assertIn(f"unchanged revision {after['revision']} seek", text)
                self.assertIn("1 of 1 stays as it is, without a new revision\n", text)
                self.assertNotIn("tag undo", text)
                self.assertEqual((self.item(path), self.changes()), (after, count))
                self.undo(first["batch"])
                self.assertEqual(self.item(path)["data"], before["data"])

    def test_only_the_changed_clips_of_a_batch_get_a_revision(self):
        self.ready()
        command = ("tag", "add", "--tag", "harbor", "--apply")
        first = self.run_on(command, "a.mp4")
        preview = self.run_on((*command[:4], "--preview"), *NAMES)
        self.assertEqual((preview["changed"], preview["applied"]), (2, False))
        text = self.run_on(command[:4], *NAMES, call=self.terminal)
        self.assertIn("Preview only", text)
        self.assertIn("1 of 3 stays as it is, without a new revision\nAfter you save it", text)
        second = self.run_on(command, *NAMES)
        self.assertEqual((second["files"], second["changed"], second["applied"]), (3, 2, True))
        rows = [(i["path"], i["changed"], i["revision"]) for i in second["items"]]
        self.assertEqual(rows, [("a.mp4", False, 1), ("b.mp4", True, 1), ("c.mp4", True, 1)])
        self.assertEqual([self.item(path)["revision"] for path in NAMES], [1, 1, 1])
        self.undo(first["batch"])
        self.assertEqual([len(d["keywords"]) for d in self.state(*NAMES)], [0, 1, 1])
        self.undo(second["batch"])
        self.assertEqual(self.state(*NAMES), [library.EMPTY] * 3)
        totals = json.loads(self.run_on((*command[:4], "--redact"), *NAMES, call=self.terminal))
        self.assertEqual((totals["files"], totals["changed"]), (3, 3))

    def test_small_difference_is_a_change(self):
        """Only the same labels are a repeat, in the same order and spelling."""
        self.ready()
        for command in (
            ("decide", "--later", "--reason", "calm", "--remind", "2027-01-20"),
            ("decide", "--later", "--reason", "Calm"),
            ("decide", "--later", "--remind", "2027-01-21"),
            ("tag", "add", "--tag", "harbor", "--tag", "coast"),
            ("tag", "merge", "--rename", "harbor", "Harbor"),
        ):
            with self.subTest(command):
                before = self.item("a.mp4")
                report = self.run_on(command, "a.mp4")
                self.assertEqual((report["changed"], report["applied"]), (1, True))
                after = self.item("a.mp4")
                self.assertEqual(after["revision"], before["revision"] + 1)
                self.assertNotEqual(after["data"], before["data"])
                self.undo(report["batch"])
                self.assertEqual(self.item("a.mp4")["data"], before["data"])
                self.run_on(command, "a.mp4")
        with (
            closing(catalog.connect(self.home)) as index,
            library.connect(self.home) as db,
        ):
            (item,) = library.records(index, db, ids=[self.uid("a.mp4")])
            other = {**item["data"], "keywords": item["data"]["keywords"][::-1]}
            report = library.save(index, self.home, db, [(item, other)], "manual")
        self.assertEqual(report["changed"], 1)
        self.assertEqual(self.state("a.mp4")[0]["keywords"], ["coast", "Harbor"])

    def test_repeat_does_not_read_the_labels_of_every_clip(self):
        """Else a repeat for thousands of clips takes a time that grows with the square."""
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        clip, steps = self.item("a.mp4"), []
        with library.connect(self.home) as db:
            db.executemany(
                "INSERT INTO library VALUES(?,'SHOOT',?,1,0,?)",
                [(f"{n:032}", f"more/{n}.mp4", json.dumps(library.EMPTY)) for n in range(5000)],
            )
            db.set_progress_handler(lambda: steps.append(1), 100)
            self.assertTrue(versions.settled(db, clip, True))
        self.assertLess(len(steps), 20)

    def test_repeated_imports(self):
        self.ready()
        span = ("--in", "1", "--out", "2", "--name", "pier")
        self.run_on(("tag", "add", "--tag", "harbor", "--rating", "3", *span), "a.mp4")
        tags = self.base / "tags.json"
        self.report("tags", "export", "--volume", "SHOOT", "--portable", "--output", tags)
        other = self.base / "OTHER"
        other.mkdir()
        for name in NAMES:
            (other / name).write_bytes((self.root / name).read_bytes())
        self.report("scan", other, "--volume", "OTHER", "--profile", "inventory")
        self.durations()

        def copies():
            return self.report("find", "--volume", "OTHER")["items"]

        words = "tags", "import", tags, "--volume", "OTHER", "--match-by-content", "--apply"
        first = self.report(*words)
        saved = copies()
        self.assertEqual([i["data"]["rating"] for i in saved], [3, 0, 0])
        for merge in ((), ("--merge", "keep-local"), ("--merge", "prefer-incoming")):
            again = self.report(*words, *merge)
            self.assertEqual((again["changed"], again["batch"], again["applied"]), (0, None, False))
            self.assertEqual(copies(), saved)
        self.undo(first["batch"])
        self.assertEqual([i["data"] for i in copies()], [library.EMPTY] * 3)
        # By clip ID, a file without a change does not touch the clip either.
        batch = self.run_on(("decide", "--keep"), "b.mp4")["batch"]
        choices = self.base / "choices.json"
        self.report("decisions", "export", "--volume", "SHOOT", "--output", choices)
        for _ in range(2):
            self.unchanged(self.report("decisions", "import", choices, "--apply"), files=3)
        self.undo(batch)
        self.assertEqual(self.state("b.mp4"), [library.EMPTY])

    def test_repeat_is_still_checked(self):
        self.ready()
        command = ("decide", "--keep")
        first = self.run_on(command, "a.mp4")
        uid = self.uid("a.mp4")
        content = (self.root / "a.mp4").read_bytes()
        (self.root / "a.mp4").write_bytes(b"another recording")
        for option in ("--preview", "--apply"):
            text = self.report("decide", uid, "--keep", option, code=2)["errors"][0]["error"]
            self.assertIn("File changed since inventory", text)
        (self.root / "a.mp4").write_bytes(content)
        self.report("decide", uid, "--keep", "--revision", "0", code=2)
        away = self.root.rename(self.base / "away")
        self.report("decide", uid, "--keep", "--preview", code=2)
        away.rename(self.root)
        self.assertIn("File changed since inventory", self.undo(first["batch"], code=2))

    def test_repeat_saves_what_identifies_the_file(self):
        """An earlier pyvidsort did not save it, and a move of the labels needs it."""
        self.ready()
        first = self.run_on(("decide", "--keep"), "a.mp4")
        self.sql("DELETE FROM versions")
        self.unchanged(self.run_on(("decide", "--keep", "--preview"), "a.mp4"))
        self.assertEqual(self.sql("SELECT * FROM versions"), [])
        self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))
        ((uid, sample),) = self.sql("SELECT id,sample FROM versions")
        self.assertEqual(uid, self.uid("a.mp4"))
        self.assertTrue(versions.is_sample(sample))
        # A clip without labels needs no evidence.
        self.unchanged(self.run_on(("decide", "--undecided"), "b.mp4"))
        self.assertEqual(len(self.sql("SELECT * FROM versions")), 1)
        self.assertEqual(self.item("b.mp4")["revision"], 0)
        self.undo(first["batch"])


class EffectTests(Commands, unittest.TestCase):
    """A repeat is saved if a scan or a suggestion can tell it from the change before it."""

    def saved(self, report):
        self.assertEqual((report["changed"], report["applied"]), (1, True))
        self.assertEqual(report["items"][0]["data"], self.item(report["items"][0]["path"])["data"])
        return report["batch"]

    def test_repeated_decision_ends_the_reminder_of_a_reject(self):
        self.ready()
        reject = ("decide", "--reject", "--acknowledge-unique")
        for path in ("a.mp4", "b.mp4"):
            self.run_on(reject, path)
        for path in ("a.mp4", "b.mp4"):
            (self.root / path).chmod(0o600)
        self.assertEqual(self.scan("--profile", "inventory")["labels"]["rejects"], 2)
        self.assertEqual(self.report("history")["files"], 2)
        self.run_on(("tag", "add", "--tag", "harbor"), "b.mp4")
        for path in ("a.mp4", "b.mp4"):
            self.saved(self.run_on(("decide", "--undecided"), path))
            self.unchanged(self.run_on(("decide", "--undecided"), path))
        self.assertEqual(self.report("history")["files"], 0)
        # The reminder ends also if nothing else needs the repeat.
        self.sql("UPDATE versions SET rejected=1 WHERE id=?", self.uid("a.mp4"))
        self.unchanged(self.run_on(("tag", "add", "--no-favorite"), "a.mp4"))
        self.assertEqual(self.report("history")["files"], 1)
        self.saved(self.run_on(("decide", "--undecided"), "a.mp4"))
        self.assertEqual(self.report("history")["files"], 0)
        # A clip with another choice needs no decision for that.
        self.run_on(("decide", "--keep"), "a.mp4")
        self.sql("UPDATE versions SET rejected=1 WHERE id=?", self.uid("a.mp4"))
        self.saved(self.run_on(("tag", "add", "--no-favorite"), "a.mp4"))
        self.assertEqual(
            self.sql("SELECT rejected FROM versions WHERE id=?", self.uid("a.mp4")), [(0,)]
        )
        self.unchanged(self.run_on(("tag", "add", "--no-favorite"), "a.mp4"))
        # A tag is no decision, so it can repeat without ending the reminder.
        self.run_on(reject, "c.mp4")
        (self.root / "c.mp4").chmod(0o600)
        self.scan("--profile", "inventory")
        self.run_on(("tag", "add", "--tag", "harbor"), "c.mp4")
        self.unchanged(self.run_on(("tag", "add", "--tag", "harbor"), "c.mp4"))
        self.assertEqual(self.report("history")["files"], 1)

    def test_decision_confirmed_after_the_file_changed(self):
        """The Keep moved here from an earlier version. The person says it again for this one."""
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        (self.root / "a.mp4").chmod(0o600)
        self.assertEqual(self.scan("--profile", "inventory")["labels"]["moved"], 1)
        batch = self.saved(self.run_on(("decide", "--keep"), "a.mp4"))
        self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))
        self.unchanged(self.run_on(("tag", "add", "--no-favorite"), "a.mp4"))
        # The undo of this confirmation is saved too, because it matters in the same way.
        self.saved(self.undo(batch))
        self.saved(self.run_on(("decide", "--keep"), "a.mp4"))

    def test_decision_confirmed_after_another_edit(self):
        """The keyword is newer than the earlier version, but the Keep is not."""
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        (self.root / "a.mp4").chmod(0o600)
        self.scan("--profile", "inventory")
        self.saved(self.run_on(("tag", "add", "--tag", "harbor"), "a.mp4"))
        self.unchanged(self.run_on(("tag", "add", "--tag", "harbor"), "a.mp4"))
        self.saved(self.run_on(("decide", "--keep"), "a.mp4"))
        self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))

    def test_edit_that_shows_the_clip_without_its_reject(self):
        """The person saw the clip as undecided after the Reject, so the Reject must not move."""
        self.ready()
        for path in ("a.mp4", "b.mp4"):
            self.run_on(("decide", "--reject", "--acknowledge-unique"), path)
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        self.saved(self.run_on(("tag", "add", "--no-favorite"), "a.mp4"))
        self.unchanged(self.run_on(("tag", "add", "--no-favorite"), "a.mp4"))
        self.assertEqual(self.scan("--profile", "inventory")["labels"]["rejects"], 1)
        self.assertEqual(
            [d["choice"] for d in self.state("a.mp4", "b.mp4")], ["undecided", "reject"]
        )

    def test_hold_set_again_after_another_version_released_it(self):
        """Without the second Keep, the next scan would follow the release and end the hold."""
        both = "a.mp4", "b.mp4"
        self.ready()
        self.run_on(("decide", "--keep", "--apply"), *both)
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        self.run_on(("decide", "--keep", "--apply"), *both)
        self.run_on(("decide", "--undecided", "--apply"), *both)
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        self.assertEqual([data["choice"] for data in self.state(*both)], ["keep", "keep"])
        self.saved(self.run_on(("decide", "--keep"), "a.mp4"))
        self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))
        self.scan("--profile", "inventory")
        self.assertEqual(self.held(), {"a.mp4"})

    def test_same_choice_for_the_new_file_at_a_path(self):
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        old = self.uid("a.mp4")
        self.replace("a.mp4", b"x" * 500_000)
        self.scan("--profile", "inventory")
        # The hold of the earlier file blocks the path, but the new clip has no choice yet.
        self.saved(self.run_on(("decide", "--undecided"), "a.mp4"))
        batch = self.saved(self.run_on(("decide", "--keep"), "a.mp4"))
        self.unchanged(self.run_on(("decide", "--keep"), "a.mp4"))
        self.report("tag", "release", old, "--earlier", "--apply")
        self.assertEqual(self.held(), {"a.mp4"})
        self.undo(batch)
        self.assertEqual(self.held(), set())

    def test_scans_do_the_same_as_with_every_repeat_saved(self):
        skipped = 0
        for seed in range(8):
            with self.subTest(seed=seed):
                skipped += self.compare_with_every_repeat(random.Random(seed))
        # Here a scan made the newest change of a clip, and that is no word of a person.
        self.compare_with_every_repeat(random.Random(1144), steps=30)
        self.assertGreater(skipped, 20)

    def compare_with_every_repeat(self, rng, steps=22):
        """Run the same steps on two catalogs. The second one saves every repeat, as before.

        Only a clip without any saved change stays without one, as if the command had not run.
        """
        settled = versions.settled

        def without_revision(db, clip, decision):
            return not clip["revision"] and settled(db, clip, decision)

        homes = self.base / f"new-{rng.random()}", self.base / f"all-{rng.random()}"
        modes = 0o600, 0o640, 0o644
        labels = [
            ("tag", "add", "--tag", "harbor"),
            ("tag", "add", "--tag", "coast"),
            ("tag", "merge", "--rename", "harbor", "coast"),
            ("tag", "add", "--rating", "1"),
            ("tag", "add", "--rating", "5"),
            ("tag", "add", "--project", "Trip", "--project-hold"),
            ("tag", "add", "--project", "", "--no-project-hold"),
            ("tag", "add", "--favorite"),
            ("tag", "add", "--no-favorite"),
            ("decide", "--keep"),
            ("decide", "--later"),
            ("decide", "--undecided"),
            ("decide", "--reject", "--acknowledge-unique"),
        ]
        plan, last = [("scan", False, False), ("change", "a.mp4", labels[0])], None
        for _ in range(steps):
            kind = rng.random()
            if kind < 0.2:
                plan.append(("scan", rng.random() < 0.5, rng.random() < 0.5, rng.choice(modes)))
            elif kind < 0.45 and last:
                plan.append(last)
            else:
                last = ("change", rng.choice(NAMES), rng.choice(labels))
                plan.append(last)
        plan += [("scan", True, False), ("scan", False, False), ("scan", True, False)]
        results, skipped = [], 0
        for home in homes:
            self.home, seen = home, []
            for path in NAMES:
                (self.root / path).chmod(0o644)
            rule = settled if home == homes[0] else without_revision
            with patch.object(versions, "settled", rule):
                for number, (action, *rest) in enumerate(plan):
                    if action == "change":
                        path, command = rest
                        words = 1 if command[0] == "decide" else 2
                        # A hold can refuse a Reject.
                        code, report = self.any_status(
                            *command[:words], self.uid(path), *command[words:]
                        )
                        skipped += report.get("changed") == 0
                        seen.append((number, code, report.get("replaced_choices")))
                        continue
                    other, unread, *mode = rest
                    if other:
                        self.other_number()
                    for value in mode:
                        (self.root / NAMES[value % 3]).chmod(value)
                    confirm = ["--confirm-root"] if other else []
                    scan = self.unread if unread else self.scan
                    report = scan("--profile", "inventory", *confirm)
                    history = self.report("history")
                    for row in history["earlier"] + history["rejects_to_review"]:
                        # A new change time gives each catalog other clip IDs.
                        for key in [key for key in row if key.endswith("id")]:
                            row[key] = bool(row[key])
                        for key in ("revision", "changed_utc", "holds"):
                            row.pop(key, None)
                    seen.append(
                        (
                            number,
                            report["labels"],
                            report["rejects_to_review"],
                            self.state(*NAMES),
                            sorted(self.held()),
                            sorted(map(json.dumps, history["earlier"])),
                            history["rejects_to_review"],
                        )
                    )
            results.append(seen)
        self.assertEqual(*results)
        return skipped


class SuggestionTests(ReviewFixture):
    """A suggestion changes also if the clip already has its keyword."""

    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)
        with library.connect(self.home) as db:
            db.executescript(suggestions.SCHEMA)
            self.ids = [item["id"] for item in library.records(self.db, db)]
        self.uid = self.ids[0]

    def clip(self):
        with library.connect(self.home) as db:
            return library.records(self.db, db, ids=[self.uid])[0]

    def suggest(self, label="harbor", pid="a" * 24):
        evidence = {"model": "m", "digest": "d", "prompt": "p"}
        evidence["moments"] = [{"source": "original", "at": 1}]
        with library.connect(self.home) as db, db:
            db.execute(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                (pid, self.uid, label, "scene", json.dumps(evidence)),
            )
        return pid

    def states(self):
        with library.connect(self.home) as db:
            return [tuple(r) for r in db.execute("SELECT state,batch FROM suggestions")]

    def edit(self, **fields):
        body = {"action": "preview", "ids": {self.uid: self.clip()["revision"]}, **fields}
        plan = self.browser.request(body)
        return plan, self.browser.request({"action": "apply", "ticket": plan["ticket"]})

    def decide(self, action, pid):
        plan = self.browser.request(
            {
                "action": "suggest",
                "decision": action,
                "clip": self.uid,
                "revision": self.clip()["revision"],
                "id": pid,
            }
        )
        return self.browser.request({"action": "apply", "ticket": plan["ticket"]})

    def undo(self, batch):
        with library.connect(self.home) as db:
            return library.undo(self.db, self.home, db, batch, True)

    def test_accepted_word_that_the_clip_already_has(self):
        _, first = self.edit(tags=["harbor"])
        accepted = self.decide("accept", self.suggest())
        self.assertEqual(self.states(), [("accepted", accepted["batch"])])
        self.assertEqual(self.clip()["revision"], 2)
        with self.assertRaisesRegex(
            Stale, f"First undo [^:]*:\n  pyvidsort tag undo {accepted['batch']} --apply$"
        ):
            self.undo(first["batch"])
        self.browser.request({"action": "undo", "batch": accepted["batch"]})
        self.assertEqual(self.states(), [("pending", None)])
        self.assertEqual(self.clip()["data"]["keywords"], ["harbor"])
        self.undo(first["batch"])
        self.assertEqual(self.clip()["data"], library.EMPTY)

    def test_dismissed_batch_names_its_command(self):
        batch = self.decide("dismiss", self.suggest())["batch"]
        with self.assertRaisesRegex(Stale, f"pyvidsort suggestions undo {batch} --apply"):
            self.undo(batch)

    def test_browser_edit_without_a_change_keeps_the_last_undo(self):
        fields = {"tags": ["harbor"], "fields": {"rating": 4}, "keep": True}
        plan, first = self.edit(**fields)
        self.assertEqual((plan["changed"], first["changed"]), (1, 1))
        plan, again = self.edit(**fields)
        self.assertEqual((plan["changed"], plan["batch"]), (0, None))
        self.assertEqual((again["changed"], again["batch"], again["applied"]), (0, None, False))
        self.assertEqual(self.clip()["revision"], 1)
        # There is nothing to undo about the repeat, so the page has no batch for it.
        with self.assertRaises(ValueError):
            self.browser.request({"action": "undo", "batch": again["batch"]})
        self.browser.request({"action": "undo", "batch": first["batch"]})
        self.assertEqual(self.clip()["data"], library.EMPTY)

    def test_browser_edit_without_a_change_keeps_a_dismissal(self):
        batch = self.decide("dismiss", self.suggest())["batch"]
        self.edit(tags=["harbor"])
        dismissed = self.decide("dismiss", self.suggest("coast", "b" * 24))["batch"]
        self.assertIsNone(self.edit(tags=["harbor"])[1]["batch"])
        self.browser.request({"action": "undo", "batch": dismissed})
        self.assertEqual(self.states(), [("dismissed", batch), ("pending", None)])

    def test_browser_choice_without_a_change_keeps_the_last_undo(self):
        source = {"path": self.target.name, "stamp": catalog.stamp(self.target.stat())}
        self.session.sources["clip"] = source
        body = {"action": "choice", "tokens": ["clip"], "choice": "keep", "revision": 0}
        first = self.browser.request(body)
        again = self.browser.request({**body, "revision": 1})
        self.assertEqual((again["changed"], again["batch"]), (0, None))
        self.assertEqual(again["items"][0]["revision"], 1)
        self.browser.request({"action": "undo-choice", "batch": first["batch"]})
        self.assertEqual(self.clip()["data"], library.EMPTY)

    def test_browser_names_the_command_for_a_change_from_the_terminal(self):
        """The person can type it in a terminal that would use another catalog."""
        self.session.place = ["--work-dir", "/my work"]
        self.browser = Library(self.session)
        self.session.sources["clip"] = {
            "path": self.target.name,
            "stamp": catalog.stamp(self.target.stat()),
        }
        body = {"action": "choice", "tokens": ["clip"], "choice": "keep", "revision": 0}
        for start, undo in (
            (lambda: self.browser.request(body), "undo-choice"),
            (lambda: self.edit(tags=["harbor"])[1], "undo"),
        ):
            with self.subTest(undo):
                batch = start()["batch"]
                with library.connect(self.home) as db:
                    item = self.clip()
                    change = item, {**item["data"], "rating": item["data"]["rating"] + 1}
                    later = library.save(self.db, self.home, db, [change], "manual")["batch"]
                line = f"pyvidsort tag undo {later} --work-dir '/my work' --apply"
                with self.assertRaises(Stale) as caught:
                    self.browser.request({"action": undo, "batch": batch})
                self.assertEqual(str(caught.exception).splitlines()[-1], "  " + line)
                self.undo(later)
                self.browser.request({"action": undo, "batch": batch})
                self.assertEqual(self.clip()["data"]["rating"], 0)

    def test_each_browser_session_knows_the_folder_that_a_person_gave(self):
        web, given = ("web", "--volume", "Test"), ["--work-dir", str(self.home)]
        # The analysis itself needs the audio extra.
        ranking = SimpleNamespace(analyze=lambda *_, **__: self.result)
        for options in ((), ("--library",), ("--workspace",)):
            for place in (given, []):
                with (
                    self.subTest(options=options, place=place),
                    patch.dict(os.environ, {"PYVIDSORT_HOME": str(self.home)}),
                    patch.dict(sys.modules, {"pyvidsort.ranking": ranking}),
                ):
                    session = run(parser().parse_args([*web, *options, *place]))
                    if "--workspace" in options:
                        session = session.library_session()
                    self.assertEqual(Library(session).place, place)


class UndoTests(Commands, unittest.TestCase):
    """Each refused undo names its reason, and the step that it names works."""

    def keyword(self, word, *paths):
        return self.run_on(("tag", "add", "--tag", word, "--apply"), *paths or ["a.mp4"])["batch"]

    def words(self, path="a.mp4"):
        return self.state(path)[0]["keywords"]

    def test_later_change_is_named_and_can_be_undone_first(self):
        self.ready()
        first = self.keyword("one", *NAMES)
        second = self.keyword("two", "a.mp4", "b.mp4")
        third = self.keyword("three", "b.mp4")
        error = self.undo(first, code=2)
        self.assertIn("'a.mp4' was changed after this batch. An undo needs all 3 clips", error)
        # The undo of the second batch is refused as well, so only the third one works now.
        self.assertIn(f"\n  pyvidsort tag undo {third} ", error)
        self.assertIn("'b.mp4' was changed after this batch.", self.undo(second, code=2))
        self.assertIn(f"\n  pyvidsort tag undo {third} ", self.undo(second, code=2))
        for batch in (third, second, first):
            self.undo(batch)
        self.assertEqual(self.state(*NAMES), [library.EMPTY] * 3)
        for batch in (first, second):
            self.assertIn("already undone for 'a.mp4'", self.undo(batch, code=2))

    def test_undo_of_an_undo(self):
        self.ready()
        first, second = self.keyword("one"), self.keyword("two")
        self.undo(second)
        earlier = self.undo(first)["batch"]
        self.assertEqual(self.words(), [])
        # It brings back the first keyword, and the second one stays away.
        redo = self.undo(earlier)["batch"]
        self.assertEqual(self.words(), ["one"])
        self.assertIn("already undone", self.undo(second, code=2))
        self.assertIn("This batch is an undo, and 'a.mp4' was", self.undo(earlier, code=2))
        self.undo(redo)
        self.undo(self.report("history", self.uid("a.mp4"))["history"][0]["batch"])
        self.undo(first)
        self.assertEqual(self.words(), [])

    def test_unknown_batch(self):
        self.ready()
        error = self.undo("nonsense", code=2)
        self.assertIn("No change has the batch ID 'nonsense'.", error)
        self.assertIn("pyvidsort history CLIP_ID", error)

    def test_drive_and_scan(self):
        self.ready()
        batch = self.keyword("one")
        away = self.root.rename(self.base / "away")
        self.assertIn("volume 'SHOOT' with 'a.mp4' is not connected", self.undo(batch, code=2))
        away.rename(self.root)
        self.sql("UPDATE roots SET complete=0", name="catalog.sqlite")
        self.assertIn("last scan of volume 'SHOOT' did not finish", self.undo(batch, code=2))
        self.sql("UPDATE roots SET complete=1", name="catalog.sqlite")
        self.undo(batch)
        self.assertEqual(self.words(), [])

    def test_replaced_and_missing_clip(self):
        self.ready()
        batch = self.run_on(("decide", "--keep"), "a.mp4")["batch"]
        other = self.keyword("one", "b.mp4", "c.mp4")
        old = self.uid("a.mp4")
        self.replace("a.mp4", b"x" * 500_000)
        (self.root / "b.mp4").unlink()
        self.scan("--profile", "inventory")
        error = self.undo(batch, code=2)
        self.assertIn("'a.mp4' was changed or replaced after this batch", error)
        self.assertIn(f"another ID: {self.uid('a.mp4')}.", error)
        self.assertIn(f"pyvidsort tag release {old} --earlier", error)
        error = self.undo(other, code=2)
        self.assertIn("'b.mp4' is not in the list of the last scan", error)
        self.assertIn("An undo needs all 2 clips of the batch.", error)
        self.sql("UPDATE clips SET stamp='x' WHERE path='a.mp4'", name="catalog.sqlite")
        self.assertIn("Damaged catalog entry of 'a.mp4'", self.undo(batch, code=2))
        self.sql("DELETE FROM roots", name="catalog.sqlite")
        self.assertIn("Volume 'SHOOT' of 'a.mp4' is not in the", self.undo(batch, code=2))

    def test_scan_that_joined_an_earlier_version(self):
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        batch = self.keyword("one")
        self.assertEqual(self.scan("--profile", "inventory")["labels"]["moved"], 1)
        self.assertIn("a scan joined 'a.mp4' with an earlier version", self.undo(batch, code=2))
        moved = self.report("history", self.uid("a.mp4"))["history"][0]["batch"]
        self.assertIn("A scan moved labels to a new clip ID", self.undo(moved, code=2))
        self.assertEqual(self.words(), ["one"])

    def test_history_that_does_not_fit(self):
        """A lost row of the history must not let an undo overwrite the labels."""
        self.ready()
        first, _ = self.keyword("one"), self.keyword("two")
        self.sql("DELETE FROM changes WHERE revision=2")
        self.assertIn("does not lead from this batch to its labels", self.undo(first, code=2))
        self.assertEqual(self.words(), ["one", "two"])

    def test_empty_revisions_of_an_earlier_pyvidsort(self):
        self.ready()
        first = self.keyword("one", "a.mp4", "b.mp4")
        for number in range(3):
            self.by_earlier_pyvidsort("a.mp4", f"empty-{number}")
        # An undo of an earlier pyvidsort was saved too.
        self.by_earlier_pyvidsort("a.mp4", "empty-undo", "undo")
        self.unchanged(self.undo("empty-1"))
        self.unchanged(self.undo("empty-0"))
        self.undo(first)
        self.assertEqual(self.state("a.mp4", "b.mp4"), [library.EMPTY] * 2)
        self.assertIn("already undone", self.undo(first, code=2))

    def test_undo_across_an_empty_revision_takes_that_back_too(self):
        """Another version of the clip makes a repeat count, but not one that is undone."""
        self.ready()
        first, second = self.keyword("one"), self.keyword("two")
        self.by_earlier_pyvidsort("a.mp4", "empty")
        self.undo(second)
        self.another_version("a.mp4")
        self.undo(first)
        self.assertEqual(self.words(), [])

    def another_version(self, path):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            data = {**library.EMPTY, "rating": 2}
            library.write(db, "x" * 32, "SHOOT", path, 1, library.EMPTY, data, "x", "manual")

    def test_batch_of_an_earlier_pyvidsort_with_an_empty_part(self):
        """A later change of a clip that the batch did not change does not matter."""
        self.ready()
        self.keyword("one", "a.mp4")
        mixed = self.keyword("one", "b.mp4", "c.mp4")
        self.by_earlier_pyvidsort("a.mp4", mixed)
        later = self.keyword("two", "a.mp4")
        report = self.undo(mixed)
        self.assertEqual([item["path"] for item in report["items"]], ["b.mp4", "c.mp4"])
        self.assertEqual([self.words(path) for path in NAMES], [["one", "two"], [], []])
        self.undo(later)

    def test_repeated_decision_with_another_version_must_be_undone_first(self):
        self.ready()
        first = self.run_on(("decide", "--keep"), "a.mp4")["batch"]
        self.by_earlier_pyvidsort("a.mp4", "again", library.DECISION)
        self.another_version("a.mp4")
        self.assertIn("\n  pyvidsort tag undo again ", self.undo(first, code=2))
        for batch in ("again", first):
            self.assertEqual(self.undo(batch)["changed"], 1)
        self.assertEqual(self.state("a.mp4"), [library.EMPTY])

    def test_keyword_sources_after_an_undo_of_an_earlier_batch(self):
        self.ready()
        uid = self.uid("a.mp4")
        tags = self.base / "tags.json"
        self.keyword("harbor")

        def sources():
            (item,) = self.report("find", "--path", "a.mp4", "--origins")["items"]
            return {e["keyword"]: (e["origin"], e["revision"]) for e in item["keyword_origins"]}

        merge = self.run_on(("tag", "merge", "--rename", "harbor", "coast"), "a.mp4")["batch"]
        self.report("tags", "export", "--clip", uid, "--output", tags)
        file = json.loads(tags.read_text())
        file["rows"][0]["keywords"] = ["harbor"]
        tags.write_text(json.dumps(file))
        later = self.report("tags", "import", tags, "--apply")["batch"]
        self.assertEqual(sources(), {"coast": ("manual", 2), "harbor": ("imported", 3)})
        self.undo(later)
        self.undo(merge)
        self.assertEqual(sources(), {"harbor": ("manual", 1)})

    def test_scan_knows_which_change_an_undo_took_back(self):
        """After both undos, no person has released the Keep of the first version."""
        self.ready()
        self.run_on(("decide", "--keep"), "a.mp4")
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        keep = self.run_on(("decide", "--keep"), "a.mp4")["batch"]
        released = self.run_on(("decide", "--undecided"), "a.mp4")["batch"]
        self.undo(released)
        self.undo(keep)
        rows = self.report("history", self.uid("a.mp4"))["history"]
        origins = [row["origin"] for row in rows]
        self.assertEqual(origins, [library.UNDO_EARLIER, "undo", *[library.DECISION] * 2])
        self.scan("--profile", "inventory")
        self.assertEqual(self.held(), {"a.mp4"})


class StepTests(Commands, unittest.TestCase):
    """A refused undo tells the truth, and each command that it prints works as it is."""

    BY_HAND = "Change the labels by hand instead, with tag, decide or the browser library."

    def setUp(self):
        super().setUp()
        self.home = self.base / "my work"

    def save(self, command, *paths):
        return self.run_on((*command, "--apply"), *paths or ["a.mp4"])["batch"]

    def step(self, batch):
        """Try an undo. Return its error, and the words of the command that the error prints."""
        code, report = self.any_status("tag", "undo", batch, "--apply")
        if not code:
            return "", None
        error = report["errors"][0]["error"]
        printed = [line for line in error.splitlines() if "--apply" in line]
        if not printed:
            return error, None
        (line,) = printed
        self.assertRegex(line, "^  pyvidsort tag undo [0-9a-z-]+ --work-dir '[^']+' --apply$")
        return error, shlex.split(line)[1:]

    def reach(self, batch):
        """Run each printed command until the undo works or no command is left. Return the error."""
        for _ in range(100):
            error, words = self.step(batch)
            if not words:
                return error
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(words), 0, error)
        self.fail("The commands do not end.")

    def stuck(self, batch, reason):
        """A refusal without a command names the later batch, and that one is refused too."""
        before = self.changes()
        error, words = self.step(batch)
        self.assertIsNone(words, error)
        self.assertEqual(error.count(self.BY_HAND), 1, error)
        self.assertIn(reason, error)
        (later,) = re.findall("The later batch ([0-9a-z-]+) cannot be undone", error)
        self.report("tag", "undo", later, code=2)
        self.assertEqual(self.changes(), before)

    def copy(self, path, name):
        (self.root / name).write_bytes((self.root / path).read_bytes())

    def test_labels_that_a_scan_moved(self):
        """The file is the same, so a refusal must not say that it was changed or replaced."""
        for how in ("device number", "folder", "change time"):
            with self.subTest(how):
                self.home = self.base / f"work for {how}"
                self.ready()
                batch, options = self.save(("decide", "--keep")), ["--confirm-root"]
                if how == "device number":
                    self.other_number()
                elif how == "folder":
                    self.root = self.root.rename(self.base / "ANOTHER PLACE")
                else:
                    options = []
                    (self.root / "a.mp4").chmod(0o600)
                scan = self.scan("--profile", "inventory", *options)
                self.assertEqual(scan["labels"]["moved"], 1)
                error, words = self.step(batch)
                current = self.uid("a.mp4")
                self.assertNotIn(
                    (current,), self.sql("SELECT id FROM changes WHERE batch=?", batch)
                )
                self.assertIsNone(words)
                self.assertNotIn("replaced", error)
                self.assertIn(f"a scan gave 'a.mp4' a new clip ID: {current}.", error)
                self.assertIn("The recording is the same, and its labels moved to this ID.", error)
                self.assertIn(self.BY_HAND, error)
                # The step that the message names works.
                self.report("decide", current, "--undecided")
                self.assertEqual((self.state("a.mp4"), self.held()), ([library.EMPTY], set()))

    def test_new_id_while_the_labels_stay(self):
        """The scan could not read the file."""
        self.ready()
        batch = self.save(("decide", "--keep"))
        self.other_number()
        self.unread("--profile", "inventory", "--confirm-root")
        ((old,),) = self.sql("SELECT id FROM changes WHERE batch=?", batch)
        current = self.uid("a.mp4")
        with patch.object(versions, "compare", side_effect=OSError("cannot read")):
            error, _ = self.step(batch)
        self.assertIn(f"a scan gave 'a.mp4' a new clip ID: {current}.", error)
        self.assertIn("pyvidsort cannot tell whether it is the same recording.", error)
        self.assertNotIn("replaced", error)
        # Now it can be read, so the labels can move. Their hold can not be released before that.
        error, _ = self.step(batch)
        self.assertIn("is the same, but its labels did not move yet. Scan the volume again", error)
        self.assertNotIn("tag release", error)
        self.report("tag", "release", old, "--earlier", code=2)
        self.assertEqual(self.scan("--profile", "inventory")["labels"]["moved"], 1)
        self.assertIn("its labels moved to this ID", self.step(batch)[0])
        # Another recording takes the place of the one that got the labels.
        self.replace("a.mp4", b"x" * 500_000)
        self.scan("--profile", "inventory")
        error, _ = self.step(batch)
        self.assertIn("'a.mp4' was changed or replaced after this batch", error)
        self.assertNotIn("the same", error)

    def test_new_id_without_labels_that_could_move(self):
        self.ready()
        self.save(("decide", "--keep"))
        for _ in range(2):
            self.other_number()
            scan = self.scan("--profile", "inventory", "--confirm-root")
            self.assertEqual(scan["labels"]["moved"], 1)
        batch = self.save(("decide", "--undecided"))
        self.other_number()
        scan = self.scan("--profile", "inventory", "--confirm-root")
        self.assertEqual(scan["labels"]["moved"], 0)
        error, words = self.step(batch)
        self.assertIsNone(words)
        self.assertIn(f"{self.uid('a.mp4')}. The recording is the same. {self.BY_HAND}", error)

    def test_command_for_the_hold_of_an_earlier_file(self):
        self.ready()
        batch, old = self.save(("decide", "--keep")), self.uid("a.mp4")
        self.replace("a.mp4", b"x" * 500_000)
        self.scan("--profile", "inventory")
        line = self.step(batch)[0].splitlines()[-1]
        self.assertEqual(line, f"  pyvidsort tag release {old} --earlier --work-dir '{self.home}'")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([*shlex.split(line)[1:], "--apply"]), 0)
        self.assertEqual(self.held(), set())
        self.assertNotIn("tag release", self.step(batch)[0])
        # Without the drive, nobody can end a hold.
        batch, old = self.save(("decide", "--keep"), "b.mp4"), self.uid("b.mp4")
        self.replace("b.mp4", b"y" * 500_000)
        self.scan("--profile", "inventory")
        self.root.rename(self.base / "away")
        error, _ = self.step(batch)
        self.assertIn("is not connected", error)
        self.assertNotIn("pyvidsort", error)

    def test_drive_with_another_device_number(self):
        """The drive is there, so the message must not send the person to look for a cable."""
        self.ready()
        batch = self.save(("decide", "--keep"))
        self.other_number()
        error, words = self.step(batch)
        self.assertNotIn("not connected", error)
        self.assertIn("volume 'SHOOT' has another device number than in the last scan", error)
        self.assertIsNone(words)

    def test_undo_that_would_reject_a_held_clip_again(self):
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        rating = self.save(("tag", "add", "--rating", "4"))
        self.save(("decide", "--reject"))
        keep = self.save(("decide", "--keep"))
        reason = "An undo would reject 'a.mp4' again, but a hold protects it."
        self.stuck(rating, reason)
        self.assertIn(reason, self.undo(keep, code=2))
        # Nobody undoes a newer edit in vain.
        self.save(("tag", "add", "--tag", "harbor"))
        self.stuck(rating, reason)
        self.report("tag", "add", self.uid("a.mp4"), "--rating", "0")
        self.report("decide", self.uid("a.mp4"), "--undecided")
        ((data),) = self.state("a.mp4")
        self.assertEqual(data, {**library.EMPTY, "keywords": ["harbor"]})

    def test_undo_that_would_reject_a_clip_with_a_hold_of_another_version(self):
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        rating = self.save(("tag", "add", "--rating", "4"))
        self.save(("decide", "--reject"))
        self.save(("decide", "--undecided"))
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            data = {**library.EMPTY, "favorite": True}
            library.write(db, "x" * 32, "SHOOT", "a.mp4", 1, library.EMPTY, data, "x", "manual")
        self.stuck(rating, "An undo would reject 'a.mp4' again, but a hold protects it.")

    def test_undo_that_would_reject_a_clip_again(self):
        """With a copy, the undo works. Without one, it needs a word that it cannot take."""
        self.copy("a.mp4", "copy.mp4")
        self.ready()
        copied, unique = [], []
        for path, batches in (("a.mp4", copied), ("b.mp4", unique)):
            batches.append(self.save(("tag", "add", "--rating", "4"), path))
            batches.append(self.save(("decide", "--reject", "--acknowledge-unique"), path))
            batches.append(self.save(("decide", "--undecided"), path))
        self.assertEqual(self.reach(copied[0]), "")
        self.assertEqual(self.state("a.mp4"), [library.EMPTY])
        reason = "An undo would reject 'b.mp4' again. Keep an exact survivor."
        self.stuck(unique[0], reason)
        self.assertIn(reason, self.undo(unique[2], code=2))
        self.assertIn("An undo cannot give it", self.undo(unique[2], code=2))
        # The copy makes the same command work.
        self.copy("b.mp4", "second.mp4")
        self.scan("--profile", "inventory")
        self.assertEqual(self.reach(unique[0]), "")
        self.assertEqual(self.state("b.mp4"), [library.EMPTY])

    def test_release_that_is_no_longer_the_newest_change(self):
        """The clip with the released hold is in the list again."""
        for edited in (False, True):
            with self.subTest(edited=edited):
                self.home = self.base / f"work {edited}"
                self.ready()
                keep, old = self.save(("decide", "--keep")), self.uid("a.mp4")
                self.other_number()
                self.unread("--profile", "inventory", "--confirm-root")
                (old,) = [row["id"] for row in self.report("history")["earlier"]]
                with patch.object(holds, "compare", return_value="unchecked"):
                    self.report("tag", "release", old, "--earlier", "--apply")
                self.other_number()
                self.unread("--profile", "inventory", "--confirm-root")
                self.assertEqual(self.item("a.mp4")["revision"], 2)
                if edited:
                    edit = self.save(("tag", "add", "--tag", "harbor"))
                    self.stuck(keep, "It ended a hold, and the clip was changed after that.")
                    self.undo(edit)
                    self.stuck(keep, "It ended a hold, and the clip was changed after that.")
                else:
                    self.assertEqual(self.reach(keep), "")
                self.assertEqual(self.state("a.mp4"), [library.EMPTY])

    def test_chain_through_other_clips(self):
        """The first command is the one that works now, also if it is for another clip."""
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        self.save(("tag", "add", "--tag", "two"), "a.mp4", "b.mp4")
        self.save(("tag", "add", "--tag", "three"), "b.mp4", "c.mp4")
        last = self.save(("tag", "add", "--tag", "four"), "c.mp4")
        self.assertEqual(self.step(first)[1][2], last)
        self.assertEqual(self.reach(first), "")
        self.assertEqual(self.state(*NAMES), [library.EMPTY] * 3)

    def test_chain_that_ends_at_another_clip(self):
        self.copy("b.mp4", "copy.mp4")
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), "a.mp4")
        both = self.save(("tag", "add", "--tag", "two"), "a.mp4", "b.mp4")
        self.save(("decide", "--reject"), "b.mp4")
        later = self.save(("decide", "--later"), "b.mp4")
        for _ in range(2):
            self.stuck(both, "An undo would reject 'b.mp4' again")
            self.stuck(first, f"The later batch {later} cannot be undone. An undo would reject 'b")
            # Nobody undoes a newer edit of the other clip in vain.
            self.save(("tag", "add", "--tag", "three"), "b.mp4")

    def test_text_of_a_refusal(self):
        self.ready()
        first = self.save(("tag", "add", "--tag", "one"), *NAMES)
        second = self.save(("tag", "add", "--tag", "two"), "b.mp4")
        text = self.terminal("tag", "undo", first, "--apply", code=2)
        self.assertEqual(
            text,
            "Error: 'b.mp4' was changed after this batch. An undo needs all 3 clips of the batch. "
            "First undo this later change:\n"
            f"  pyvidsort tag undo {second} --work-dir '{self.home}' --apply\n",
        )
        # Without the option, the person has the folder in the environment or uses the usual one.
        out = io.StringIO()
        environment = {"PYVIDSORT_HOME": str(self.home)}
        with patch.dict(os.environ, environment), redirect_stderr(out):
            self.assertEqual(main(["tag", "undo", first, "--apply"]), 2)
        self.assertTrue(out.getvalue().endswith(f":\n  pyvidsort tag undo {second} --apply\n"))

    def suggest(self):
        evidence = {"model": "m", "digest": "d", "prompt": "p"}
        evidence["moments"] = [{"source": "original", "at": 1}]
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            db.execute(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                ("a" * 24, self.uid("a.mp4"), "harbor", "scene", json.dumps(evidence)),
            )
        return "a" * 24

    def test_change_after_an_accepted_suggestion(self):
        self.ready()
        accepted = self.report("suggestions", "accept", self.suggest(), "--apply")["batch"]
        later = self.save(("tag", "add", "--tag", "coast"))
        undo = ("suggestions", "undo", accepted, "--apply")
        text = self.terminal(*undo, code=2)
        line = f"  pyvidsort tag undo {later} --work-dir '{self.home}' --apply"
        self.assertEqual(text.splitlines()[-1], line)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(shlex.split(line)[1:]), 0)
        self.report(*undo)
        self.assertEqual(self.sql("SELECT state FROM suggestions"), [("pending",)])
        self.assertEqual(self.state("a.mp4"), [library.EMPTY])

    def test_command_for_a_batch_that_only_dismissed_suggestions(self):
        self.ready()
        batch = self.report("suggestions", "dismiss", self.suggest(), "--apply")["batch"]
        text = self.terminal("tag", "undo", batch, "--apply", code=2)
        line = text.splitlines()[-1]
        self.assertEqual(
            line, f"  pyvidsort suggestions undo {batch} --work-dir '{self.home}' --apply"
        )
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(shlex.split(line)[1:]), 0)
        self.assertEqual(self.sql("SELECT state FROM suggestions"), [("pending",)])

    def test_random_commands_of_refusals_work(self):
        """Choices, rejects, tags, undos and scans in any order. The last step is a full undo."""
        counts = Counter()
        for seed in range(8):
            with self.subTest(seed=seed):
                self.home = self.base / f"work {seed}"
                self.random_steps(random.Random(seed), counts)
        self.assertGreater(counts["command"], 10)
        self.assertGreater(counts["stuck"], 5)

    def random_steps(self, rng, counts, steps=25):
        commands = [
            ("tag", "add", "--tag", "one"),
            ("tag", "add", "--rating", "3"),
            ("tag", "add", "--favorite"),
            ("tag", "add", "--no-favorite"),
            ("decide", "--keep"),
            ("decide", "--undecided"),
            ("decide", "--reject"),
            ("decide", "--reject", "--acknowledge-unique"),
        ]
        self.copy("a.mp4", "b.mp4")
        self.ready()
        batches, rejected = [], []
        for _ in range(steps):
            kind = rng.random()
            if kind < 0.65 or not batches:
                paths = rng.sample(NAMES, rng.choice((1, 1, 2, 3)))
                command = rng.choice(commands)
                if rejected and rng.random() < 0.7:
                    paths, rejected = rejected, []
                    command = "decide", rng.choice(("--keep", "--undecided"))
                elif rng.random() < 0.2:
                    # Without its holds, a clip can be rejected.
                    self.run_on(("decide", "--undecided", "--apply"), *paths)
                    self.run_on(("tag", "add", "--no-favorite", "--apply"), *paths)
                    command, rejected = commands[-1], paths
                words = 1 if command[0] == "decide" else 2
                ids = [self.uid(path) for path in paths]
                _, report = self.any_status(*command[:words], *ids, *command[words:], "--apply")
                batches += [report["batch"]] if report.get("batch") else []
            elif kind < 0.68:
                self.other_number()
                scan = self.unread if rng.random() < 0.5 else self.scan
                scan("--profile", "inventory", "--confirm-root")
            else:
                counts[self.check_step(rng.choice(batches))] += 1
        for batch in reversed(batches):
            self.reach(batch)
            counts[self.check_step(batch)] += 1

    def check_step(self, batch):
        """What a refusal says about another batch is true, and a refusal saves nothing."""
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db:
            before = list(db.iterdump())
            error, words = self.step(batch)
            if not error:
                return "undone"
            self.assertEqual(list(db.iterdump()), before)
        if words:
            self.assertEqual(self.any_status(*words[:3])[0], 0, error)
            return "command"
        found = re.findall("The later batch ([0-9a-z-]+) cannot be undone", error)
        for later in found:
            self.report("tag", "undo", later, code=2)
        return "stuck" if found else "other"


class Model:
    """What a person expects: a pile of changes for each clip. Only the top one can go."""

    def __init__(self, names):
        self.clips = {name: copy.deepcopy(library.EMPTY) for name in names}
        self.piles = {name: [] for name in names}
        self.batches = {}

    def save(self, batch, changes):
        """Save the new labels. Return the clips that really change."""
        changed = [name for name, data in changes.items() if data != self.clips[name]]
        self.batches[batch] = changed
        for name in changed:
            self.piles[name].append((batch, self.clips[name]))
            self.clips[name] = changes[name]
        return changed

    def blocked(self, batch):
        """Return the batch that the refusal names, None if the batch is undone, or False."""
        for name in sorted(self.batches[batch]):
            pile = [entry[0] for entry in self.piles[name]]
            if batch not in pile:
                return None
            if pile[-1] != batch:
                return pile[-1]
        return False

    def undo(self, batch):
        for name in self.batches[batch]:
            _, self.clips[name] = self.piles[name].pop()


class RandomTests(Commands, unittest.TestCase):
    def test_random_steps_agree_with_a_model(self):
        for seed in range(10):
            with self.subTest(seed=seed):
                self.home = self.base / f"work-{seed}"
                self.ready()
                self.compare_with_model(random.Random(seed))

    def change(self, rng, model):
        """Choose clips and a command. Return them with the labels that the model expects."""
        names = sorted(rng.sample(NAMES, rng.choice((1, 1, 2, 3))))
        after = {name: copy.deepcopy(model.clips[name]) for name in names}
        kind = rng.choice(("tag", "tag", "rating", "decide", "decide", "merge", "import"))
        if kind in ("tag", "import"):
            words = rng.sample(("one", "two", "three"), rng.choice((1, 2)))
            for data in after.values():
                data["keywords"] += [word for word in words if word not in data["keywords"]]
            command = ["tag", "add", *(part for word in words for part in ("--tag", word))]
            command = words if kind == "import" else command
        elif kind == "rating":
            value = rng.randrange(3)
            for data in after.values():
                data["rating"] = value
            command = ["tag", "add", "--rating", value]
        elif kind == "merge":
            old, new = rng.sample(("one", "two", "three"), 2)
            for data in after.values():
                words = [new if word == old else word for word in data["keywords"]]
                data["keywords"] = list(dict.fromkeys(words))
            command = ["tag", "merge", "--rename", old, new]
        else:
            choice = rng.choice(("keep", "later", "undecided"))
            for data in after.values():
                data["choice"] = choice
            command = ["decide", "--" + choice]
        return kind, names, command, after

    def import_words(self, names, words):
        """Import a tag file that has these keywords for the clips."""
        path = self.home / f"import-{len(list(self.home.glob('import-*')))}.json"
        ids = [part for name in names for part in ("--clip", self.uid(name))]
        self.report("tags", "export", *ids, "--output", path)
        file = json.loads(path.read_text())
        for row in file["rows"]:
            row.update(keywords=words, rating=0)
        path.write_text(json.dumps(file))
        return self.report("tags", "import", path, *ids, "--apply")

    def compare_with_model(self, rng, steps=25):
        model, undos = Model(NAMES), []
        self.counts = {"changed": 0, "empty": 0, "undone": 0, "refused": 0}
        for _ in range(steps):
            revisions = {name: self.item(name)["revision"] for name in NAMES}
            if model.batches and rng.random() < 0.4:
                batch = rng.choice(list(model.batches))
                blocker = model.blocked(batch)
                changed = []
                if blocker is False:
                    undos.append(self.undo(batch)["batch"])
                    model.undo(batch)
                    changed = model.batches[batch]
                    self.counts["undone"] += 1
                else:
                    error = self.undo(batch, code=2)
                    text = "is already undone for"
                    while blocker:
                        # Only the end of the chain can be undone now.
                        text = f"\n  pyvidsort tag undo {blocker} "
                        blocker = model.blocked(blocker)
                    self.assertIn(text, error)
                    self.counts["refused"] += 1
            else:
                kind, names, command, after = self.change(rng, model)
                if kind == "import":
                    report = self.import_words(names, command)
                else:
                    report = self.run_on((*command, "--apply"), *names)
                changed = model.save(report["batch"], after)
                self.assertEqual((report["changed"], report["files"]), (len(changed), len(names)))
                self.assertEqual(report["applied"], bool(changed))
                self.assertEqual(report["batch"] is None, not changed)
                if not changed:
                    del model.batches[None]
                self.counts["changed" if changed else "empty"] += 1
            for name in NAMES:
                item = self.item(name)
                self.assertEqual(item["data"], model.clips[name])
                self.assertEqual(item["revision"], revisions[name] + (name in changed))
        # Undo the rest from the top. Every step that a refusal names works.
        while True:
            left = [batch for batch in model.batches if model.blocked(batch) is not None]
            if not left:
                break
            batch = rng.choice(left)
            while model.blocked(batch):
                batch = model.blocked(batch)
            self.undo(batch)
            model.undo(batch)
        self.assertEqual(self.state(*NAMES), [library.EMPTY] * 3)


if __name__ == "__main__":
    unittest.main()
