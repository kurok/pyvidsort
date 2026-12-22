"""Review only matching pending keywords across selected browser clips."""

import json
from copy import deepcopy
from unittest.mock import patch

from pyvidsort import library, suggestions
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from test_web import ReviewFixture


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
