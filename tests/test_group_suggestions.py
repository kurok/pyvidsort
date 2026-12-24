"""Review only matching pending keywords across selected browser clips."""

import json
from copy import deepcopy
from unittest.mock import patch

from pyvidsort import library, suggestions
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_web import ReviewFixture


class GroupSuggestionTests(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)
        self.call = self.browser.request
        rows = self.call({"action": "find"})["items"]
        self.ids = [row["id"] for row in rows]
        self.rows = [
            {"clip": uid, "id": char * 24, "revision": 0} for uid, char in zip(self.ids, "ab")
        ]
        self.before = [f.read_bytes() for f in (self.target, self.proxy, self.reference)]
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            for i, (uid, code, term) in enumerate(
                [(self.ids[0], "a", "boat"), (self.ids[1], "b", "boat"), (self.ids[1], "c", "tree")]
            ):
                evidence = {
                    "model": "fixture",
                    "digest": "d" * 64,
                    "prompt": "v1",
                    "moments": [{"at": i + 1, "source": "lrf" if i == 0 else "original"}],
                }
                db.execute(
                    "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                    (code * 24, uid, term, "subjects", json.dumps(evidence)),
                )

    def request(self, action="accept", **values):
        return self.call(
            {
                "action": "suggest",
                "decision": action,
                "targets": self.rows,
                "label": "boat",
                **values,
            }
        )

    def apply(self, plan):
        return self.call({"action": "apply", "ticket": plan["ticket"]})

    def tags(self):
        return [i["data"]["keywords"] for i in self.call({"action": "find"})["items"]]

    def pending(self, **values):
        return self.call({"action": "find", "pending": True, **values})

    def test_filter_does_not_promote_a_proposal_into_search_or_a_saved_collection(self):
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            unfiltered = self.call({"action": "find"})
            self.assertEqual(unfiltered["pending_clips"], 2)
            self.assertNotIn("pending", unfiltered["items"][0])
            self.assertEqual(self.pending(tags=["boat"])["files"], 0)
            self.assertEqual(self.pending(search="tree")["files"], 0)
            self.assertEqual(self.pending(search="edit.mp4")["files"], 1)
            self.assertEqual([len(i["pending"]) for i in self.pending()["items"]], [1, 2])
            self.assertNotIn("moments", json.dumps(self.pending()))
            with self.assertRaises(ValueError):
                self.pending(save="machine")
            self.assertNotIn("machine", self.call({"action": "find"})["collections"])
            moved = self.root.rename(self.root.with_name("offline"))
            self.assertTrue(all(not row["editable"] for row in self.pending()["items"]))
            with self.assertRaises(ValueError):
                self.request()
            moved.rename(self.root)

    def test_group_preview_apply_undo_and_existing_manual_keyword(self):
        manual = self.call(
            {"action": "preview", "ids": {self.ids[0]: 0}, "tags": ["Boat", "manual"]}
        )
        self.apply(manual)
        self.rows[0]["revision"] = 1
        plan = self.request()
        self.assertEqual(len(plan["proposals"]), 2)
        self.assertEqual({r["evidence"]["moments"][0]["at"] for r in plan["proposals"]}, {1, 2})
        self.assertEqual(self.tags(), [["Boat", "manual"], []])
        changed = self.apply(plan)
        self.assertEqual(changed["files"], 2)
        self.assertEqual(self.tags(), [["Boat", "manual"], ["boat"]])
        self.assertEqual(self.pending()["files"], 1)
        self.assertEqual(self.pending(offset=100)["items"][0]["id"], self.ids[1])
        self.assertEqual(self.call({"action": "find", "tags": ["boat"]})["files"], 2)
        with self.assertRaises(Stale):
            self.apply(plan)
        self.call({"action": "undo", "batch": changed["batch"]})
        self.assertEqual(self.tags(), [["Boat", "manual"], []])
        self.assertEqual(self.pending()["files"], 2)
        self.assertEqual(
            [f.read_bytes() for f in (self.target, self.proxy, self.reference)], self.before
        )

    def test_rename_dismiss_and_clear_part_of_a_dismissed_batch(self):
        dismissed = self.apply(self.request("dismiss"))
        self.assertEqual(self.tags(), [[], []])
        self.assertEqual(self.pending()["files"], 1)
        self.call({"action": "undo", "batch": dismissed["batch"]})
        self.assertEqual(self.pending()["files"], 2)
        corrected = self.apply(self.request("rename", rename="Sailboat"))
        self.assertEqual(self.tags(), [["Sailboat"], ["Sailboat"]])
        self.call({"action": "undo", "batch": corrected["batch"]})
        for target in self.rows:
            target["revision"] = 2
        dismissed = self.apply(self.request("dismiss"))
        with library.connect(self.home) as db, db:
            db.execute("DELETE FROM suggestions WHERE id=?", ("a" * 24,))
        with self.assertRaises(Stale):
            self.call({"action": "undo", "batch": dismissed["batch"]})
        self.assertEqual([r["label"] for r in self.pending()["items"][0]["pending"]], ["tree"])

    def test_typed_comma_is_refused_in_every_browser_edit(self):
        self.add(0, "wrong")
        (a, b), clips = self.rows, self.call({"action": "find"})["items"]
        a["revision"] = 1
        ids = {clips[0]["id"]: 1}
        for word in ("harbor, boat", "harbor,", "港，船"):
            for body in (
                {"action": "suggest", "decision": "rename", "rename": word, **a},
                {
                    "action": "suggest",
                    "decision": "rename",
                    "rename": word,
                    "targets": [a, b],
                    "label": "boat",
                },
                {"action": "preview", "ids": ids, "rename": ["wrong", word]},
                {"action": "preview", "ids": ids, "tags": ["fine", word]},
                {"action": "preview", "ids": ids, "tags": [word], "start": 1, "end": 2},
                {
                    "action": "preview",
                    "ids": ids,
                    "correct": {"keyword": "wrong", "replacement": word},
                },
            ):
                with (
                    self.subTest(body=body),
                    self.assertRaisesRegex(Stale, "^Enter one keyword without commas.$"),
                ):
                    self.call(body)
        self.assertEqual(self.call({"action": "find"})["items"], clips)
        self.assertEqual(self.pending()["files"], 2)

    def test_long_keyword_is_refused_with_the_limit(self):
        self.add(0, "wrong")
        (a, b), clips = self.rows, self.call({"action": "find"})["items"]
        a["revision"] = 1
        ids = {clips[0]["id"]: 1}
        rename = {"action": "suggest", "decision": "rename"}
        # Emoji, separate accents and spaces at the ends count one by one.
        for word in ("x" * 101, "\U0001f600" * 101, "e\u0301" * 50 + "x", " " + "x" * 99 + " "):
            for body in (
                {**rename, "rename": word, **a},
                {**rename, "rename": word, "targets": [a, b], "label": "boat"},
                {"action": "preview", "ids": ids, "rename": ["wrong", word]},
                {"action": "preview", "ids": ids, "rename": [word, "right"]},
                {"action": "preview", "ids": ids, "tags": ["fine", word]},
                {
                    "action": "preview",
                    "ids": ids,
                    "correct": {"keyword": "wrong", "replacement": word},
                },
                {"action": "find", "tags": ["fine", word]},
                {"action": "find", "exclude": [word]},
            ):
                with (
                    self.subTest(body=body),
                    self.assertRaisesRegex(
                        Stale, "^A keyword can have up to 100 characters, not 101.$"
                    ),
                ):
                    self.call(body)
        self.assertEqual(self.call({"action": "find"})["items"], clips)
        self.assertEqual(self.pending()["files"], 2)
        # The same words fit without the last character.
        for word in ("x" * 100, "\U0001f600" * 100, "e\u0301" * 50):
            self.call({**rename, "rename": word, "targets": [a, b], "label": "boat"})

    def test_saved_keyword_with_a_comma_stays_until_it_is_corrected(self):
        old = "Salt, Pepper"
        with library.connect(self.home) as db:
            item = library.records(self.db, db, ids=[self.ids[0]])[0]
            data = {**item["data"], "keywords": [old, "wide"]}
            library.save(self.db, self.home, db, [(item, data)], "tags import")
        self.assertEqual(self.tags()[0], [old, "wide"])
        self.add(0, "coast")
        self.rows[0]["revision"] = 2
        self.apply(self.request("rename", rename="ferry"))
        self.assertEqual(self.tags()[0], [old, "wide", "coast", "ferry"])
        for edit in (
            {"rename": ["salt, pepper", "salt"]},
            {"correct": {"keyword": "salt, pepper", "replacement": "salt"}},
        ):
            with self.subTest(edit=edit):
                row = self.call({"action": "find"})["items"][0]
                ids = {row["id"]: row["revision"]}
                saved = self.apply(self.call({"action": "preview", "ids": ids, **edit}))
                self.assertEqual(self.tags()[0], ["salt", "wide", "coast", "ferry"])
                self.call({"action": "undo", "batch": saved["batch"]})
                self.assertEqual(self.tags()[0], [old, "wide", "coast", "ferry"])

    def test_stale_revision_proposal_or_evidence_stops_entire_group(self):
        for statement in (
            "UPDATE suggestions SET state='dismissed'",
            "UPDATE suggestions SET evidence='{}'",
            "UPDATE suggestions SET label='other'",
        ):
            plan = self.request()
            with library.connect(self.home) as db, db:
                old = dict(
                    db.execute("SELECT * FROM suggestions WHERE id=?", ("b" * 24,)).fetchone()
                )
                db.execute(statement + " WHERE id=?", ("b" * 24,))
            with self.assertRaises(ValueError):
                self.apply(plan)
            self.assertEqual(self.tags(), [[], []])
            with library.connect(self.home) as db, db:
                db.execute(
                    "UPDATE suggestions SET state=:state,evidence=:evidence,label=:label WHERE id=:id",
                    old,
                )
            with self.assertRaises(Stale):
                self.apply(plan)
        plan = self.request()
        other = Library(self.session)
        ticket = other.request({"action": "preview", "ids": {self.ids[1]: 0}, "tags": ["added"]})
        other.request({"action": "apply", "ticket": ticket["ticket"]})
        with self.assertRaises(Stale):
            self.apply(plan)
        self.assertEqual(self.tags(), [[], ["added"]])

    def test_replaced_second_clip_cancels_dismissal(self):
        plan = self.request("dismiss")
        self.reference.write_bytes(b"changed")
        with self.assertRaises((OSError, Stale)):
            self.apply(plan)
        self.assertEqual(self.pending()["files"], 2)

    def test_reject_crossed_ids_mixed_words_duplicates_and_unknown_scope(self):
        a, b = self.rows
        for targets in (
            [],
            None,
            [a] * 101,
            [a, a],
            [a, dict(b, id=a["id"])],
            [dict(a, id=b["id"]), dict(b, id=a["id"])],
            [dict(a, revision=True), b],
            [dict(a, revision=2), b],
            [a, dict(b, id="c" * 24)],
            [a, dict(b, clip="f" * 32)],
            [a, {}],
        ):
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                self.request(targets=deepcopy(targets))
        with self.assertRaises(ValueError):
            self.request(label="tree")
        self.assertEqual(self.tags(), [[], []])
        self.assertEqual(self.pending()["files"], 2)

    def correction(self, index, keyword, replacement=None, **extra):
        row = self.call({"action": "find"})["items"][index]
        return self.call(
            {
                "action": "preview",
                "ids": {row["id"]: row["revision"]},
                "correct": {"keyword": keyword, "replacement": replacement},
                **extra,
            }
        )

    def decisions(self):
        with library.connect(self.home) as db:
            return [
                tuple(r) for r in db.execute("SELECT state,resolved FROM suggestions ORDER BY id")
            ]

    def add(self, index, *tags):
        row = self.call({"action": "find"})["items"][index]
        return self.apply(
            self.call({"action": "preview", "ids": {row["id"]: row["revision"]}, "tags": [*tags]})
        )

    def test_correct_an_earlier_clip_after_saving_another(self):
        self.add(0, "coast", "Wrong", "wide")
        self.add(1, "Wrong", "city")
        other = self.call({"action": "find"})["items"][1]
        plan = self.correction(0, "wrong", "harbor")
        self.assertEqual(plan["items"][0]["data"]["keywords"], ["coast", "harbor", "wide"])
        self.assertEqual(self.tags()[0], ["coast", "Wrong", "wide"])
        saved = self.apply(plan)
        self.assertEqual(self.tags(), [["coast", "harbor", "wide"], ["Wrong", "city"]])
        self.assertEqual(self.call({"action": "find"})["items"][1], other)
        self.assertEqual(self.call({"action": "find", "tags": ["wrong"]})["files"], 1)
        self.assertEqual(self.call({"action": "find", "tags": ["harbor"]})["files"], 1)
        self.assertEqual(self.pending()["files"], 2)
        self.call({"action": "undo", "batch": saved["batch"]})
        self.assertEqual(self.tags()[0], ["coast", "Wrong", "wide"])
        self.apply(self.correction(0, "WRONG"))
        self.assertEqual(self.tags(), [["coast", "wide"], ["Wrong", "city"]])
        # Replacing a word with one already present keeps a single keyword.
        self.apply(self.correction(0, "wide", "Coast"))
        self.assertEqual(self.tags()[0], ["coast"])
        self.assertEqual(self.decisions(), [("pending", None)] * 3)

    def test_correction_updates_only_the_decision_that_supplied_the_keyword(self):
        self.apply(self.request())
        self.add(1, "city")
        accepted, tree = ("accepted", "boat"), ("pending", None)
        for word, decision, tags in (
            ("ferry", ("renamed", "ferry"), ["ferry"]),
            (None, ("dismissed", None), []),
        ):
            with self.subTest(word=word):
                saved = self.apply(self.correction(0, "Boat", word))
                self.assertEqual(self.decisions(), [decision, accepted, tree])
                self.assertEqual(self.tags(), [tags, ["boat", "city"]])
                self.call({"action": "undo", "batch": saved["batch"]})
                self.assertEqual(self.decisions(), [accepted, accepted, tree])
                self.assertEqual(self.tags(), [["boat"], ["boat", "city"]])
        self.apply(self.correction(0, "boat", "ferry"))
        self.apply(self.correction(0, "ferry", "BOAT"))
        self.assertEqual(self.decisions()[0], ("accepted", "BOAT"))

    def test_changed_decision_stops_undo_without_a_partial_restore(self):
        self.apply(self.request())
        saved = self.apply(self.correction(0, "boat"))
        with library.connect(self.home) as db, db:
            db.execute("DELETE FROM suggestions WHERE id=?", ("a" * 24,))
        with self.assertRaises(Stale):
            self.call({"action": "undo", "batch": saved["batch"]})
        self.assertEqual(self.tags(), [[], ["boat"]])

    def test_later_edit_does_not_repeat_an_abandoned_correction(self):
        self.apply(self.request())
        self.correction(0, "boat")
        self.add(0, "coast")
        self.assertEqual(self.tags()[0], ["boat", "coast"])
        self.assertEqual(self.decisions()[0], ("accepted", "boat"))

    def test_undo_of_a_later_edit_keeps_an_earlier_correction(self):
        self.apply(self.request())
        self.apply(self.correction(0, "boat", "ferry"))
        later = self.add(1, "city")
        self.call({"action": "undo", "batch": later["batch"]})
        self.assertEqual(self.tags(), [["ferry"], ["boat"]])
        self.assertEqual(self.decisions()[0], ("renamed", "ferry"))

    def test_correction_needs_no_suggestion_table(self):
        self.add(0, "wrong")
        with library.connect(self.home) as db, db:
            db.execute("DROP TABLE suggestions")
        self.apply(self.correction(0, "wrong", "right"))
        self.assertEqual(self.tags()[0], ["right"])

    def test_reject_ambiguous_or_stale_corrections(self):
        self.add(0, "wrong")
        first, second = self.call({"action": "find"})["items"]
        good = {"keyword": "wrong", "replacement": "right"}
        both = {first["id"]: first["revision"], second["id"]: second["revision"]}
        for ids, change, extra in (
            (both, good, {}),
            ({first["id"]: 0}, good, {}),
            ({first["id"]: 1}, good, {"tags": ["added"]}),
            ({first["id"]: 1}, good, {"keep": True}),
            ({first["id"]: 1}, None, {}),
            ({first["id"]: 1}, {"keyword": "wrong"}, {}),
            ({first["id"]: 1}, {**good, "keyword": "missing"}, {}),
            ({first["id"]: 1}, {**good, "keyword": None}, {}),
            ({first["id"]: 1}, {**good, "replacement": " WRONG "}, {}),
            ({first["id"]: 1}, {**good, "replacement": "  "}, {}),
            ({first["id"]: 1}, {**good, "replacement": "a" * 101}, {}),
        ):
            with self.subTest(change=change, extra=extra), self.assertRaises(ValueError):
                self.call({"action": "preview", "ids": ids, "correct": change, **extra})
        self.assertEqual(self.tags(), [["wrong"], []])
