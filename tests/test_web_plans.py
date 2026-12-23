"""Exercise browser quarantine approvals on synthetic, temporary copies only."""

import json
import shutil
import threading
from unittest.mock import patch

from pyvidsort import catalog, library, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.purge import Purge
from pyvidsort.review import Session, Stale
from pyvidsort.web_plans import Basket
from tests.test_web import ReviewFixture


class BrowserPlans(ReviewFixture):
    def prepare(self, unique=False, two=False):
        self.original = self.target.read_bytes()
        if not unique:
            self.reference.write_bytes(self.original)
        self.inventory()
        paths = [self.target.name]
        if two:
            self.other = self.root / "second.mp4"
            shutil.copyfile(self.target, self.other)
            paths.append(self.other.name)
            with self.db:
                self.db.execute(
                    """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                    VALUES('Test',?,1,?,?, '[]','[]')""",
                    (self.other.name, len(self.original), catalog.stamp(self.other.stat())),
                )
        with library.connect(self.home) as db:
            changes = [
                (i, library.edit(i, {"choice": "reject"}))
                for i in library.records(self.db, db)
                if i["path"] in paths
            ]
            library.save(self.db, self.home, db, changes, "test", acknowledge=unique)
        self.session = Session.recovery(self.db, self.home, "Test")
        self.service = Cleanup(self.session, True)
        self.basket = Basket(self.service)

    def preview(self):
        rows = self.basket.request({"action": "list"})["rows"]
        self.assertTrue(rows)
        result = self.basket.request({"action": "preview", "ids": [row["id"] for row in rows]})
        self.assertEqual(result["immediate_bytes"], 0)
        self.assertNotIn(str(self.root), json.dumps(result))
        self.previewed = result
        rev = result["revision"]
        return {
            "action": "apply",
            "revision": rev,
            "confirm": "QUARANTINE " + rev[:8],
            "unique": {
                r["id"]: "ISOLATE " + r["id"][:8] for r in result["recordings"] if r["last_copy"]
            },
        }

    def test_pair_preview_requires_explicit_boolean_and_two_matching_survivors(self):
        self.prepare()
        for invalid in ("yes", 1, [], True):
            row = self.basket.request({"action": "list"})["rows"][0]
            with self.assertRaises(Stale):
                self.basket.request({"action": "preview", "ids": [row["id"]], "with_lrf": invalid})
        self.assertTrue(self.proxy.exists() and self.target.exists())
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def test_cancel_expiry_and_replay(self):
        self.prepare()
        for ids in ([], ["../edit.mp4"], [self.target.name]):
            self.basket.request({"action": "list"})
            with self.assertRaises(Stale):
                self.basket.request({"action": "preview", "ids": ids})
        confirm = self.preview()
        self.basket.request({"action": "cancel"})
        with self.assertRaises(Stale):
            self.basket.request(confirm)
        confirm = self.preview()
        with (
            patch("pyvidsort.web_plans.time.monotonic", return_value=1e15),
            self.assertRaises(Stale),
        ):
            self.basket.request(confirm)
        confirm = self.preview()
        with self.assertRaises(Stale):
            self.basket.request(dict(confirm, revision="wrong"))
        with self.assertRaises(Stale):
            self.basket.request(confirm)
        self.assertTrue(self.target.exists())
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def test_last_copy_and_undo(self):
        self.prepare(unique=True)
        body = self.preview()
        self.assertTrue(body["unique"])
        with self.assertRaises(Stale):
            self.basket.request(dict(body, unique={}))
        self.assertTrue(self.target.exists())
        result = self.basket.request(self.preview())
        self.assertFalse(result["errors"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.previewed["projected_bytes"], 0)
        uid = result["entries"][0]["id"]
        self.assertTrue(Purge(self.session).preview({"ids": [uid], "goal_bytes": 0})["blocked"])
        row = self.service.preview()["history"][0]
        self.service.commit({"ticket": row["ticket"], "confirm": "RESTORE"})
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_approval_lost_when_offline(self):
        self.prepare()
        body = self.preview()
        location = self.root.rename(self.root.with_name("missing"))
        with self.assertRaises(Stale):
            self.basket.request(body)
        location.rename(self.root)
        with self.assertRaises(Stale):
            self.basket.request(body)
        self.assertTrue(self.target.exists())

    def test_library_revision_and_survivor_rechecked(self):
        self.prepare()
        body = self.preview()
        with library.connect(self.home) as db:
            item = next(r for r in library.records(self.db, db) if r["path"] == self.target.name)
            library.save(
                self.db, self.home, db, [(item, library.edit(item, {"notes": "updated"}))], "test"
            )
        with self.assertRaises(Stale):
            self.basket.request(body)
        body = self.preview()
        self.reference.unlink()
        with self.assertRaises((Stale, OSError)):
            self.basket.request(body)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_batch_stops_at_first_error(self):
        self.prepare(two=True)
        body = self.preview()
        execute = quarantine.execute

        def fail_second(session, plan, *args):
            if plan["path"] == self.other.name:
                raise OSError(str(self.root))
            return execute(session, plan, *args)

        with patch.object(quarantine, "execute", side_effect=fail_second):
            result = self.basket.request(body)
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["errors"][0]["path"], self.other.name)
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertTrue(self.other.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(self.reference.read_bytes(), self.original)

    def test_refresh_and_pause_mid_move(self):
        self.prepare(two=True)
        self.launch(allow_cleanup=True)
        self.basket = self.server.basket
        body = self.preview()
        self.assertEqual(self.previewed["recordings"][0]["survivor"], self.reference.name)
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}

        def post(data):
            code, _, out = self.request("/api/batch", headers, json.dumps(data), "POST")
            return code, json.loads(out)

        reached, release = threading.Event(), threading.Event()
        move = quarantine.move

        def wait_move(*args):
            reached.set()
            if not release.wait(15):
                raise OSError("Timed out")
            return move(*args)

        replies = []
        with patch.object(quarantine, "move", side_effect=wait_move):
            worker = threading.Thread(target=lambda: replies.append(post(body)))
            worker.start()
            try:
                self.assertTrue(reached.wait(10))
                self.assertEqual(post(body)[0], 409)
                current = json.loads(self.request("/api/cleanup", self.auth)[2])
                self.assertEqual(current["batch"], body["revision"])
                self.assertEqual(post({"action": "pause", "revision": "stale"})[0], 409)
                self.assertEqual(post({"action": "pause", "revision": body["revision"]})[0], 200)
                self.assertTrue(self.target.exists())
            finally:
                release.set()
                worker.join(15)
        code, result = replies[0]
        self.assertEqual(code, 200)
        self.assertEqual(len(result["entries"]), 1)
        self.assertTrue(result["paused"])
        self.assertTrue(self.other.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(post(body)[0], 409)
        self.assertEqual(self.reference.read_bytes(), self.original)
        self.assertEqual(len(self.server.cleanup.preview()["history"]), 1)

    def test_read_only_http(self):
        self.prepare()
        self.launch()
        headers = {**self.auth, "Origin": self.server.origin, "Content-Type": "application/json"}
        self.assertEqual(self.request("/api/batch", headers, '{"action":"list"}', "POST")[0], 403)
