import io
import json
import unicodedata
from contextlib import redirect_stdout
from unittest.mock import patch

from pyvidsort import library
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main
from pyvidsort.review import Stale
from test_web import ReviewFixture


class LibraryTests(ReviewFixture):
    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            status = main([*map(str, args), "--work-dir", str(self.home), "--json"])
        self.assertEqual(status, code, out.getvalue())
        return json.loads(out.getvalue())

    def setUp(self):
        super().setUp()
        self.clips = self.invoke("find")["items"]
        self.ids = [item["id"] for item in self.clips]

    def test_overlapping_selects_and_protection(self):
        uid = self.ids[0]
        self.session.mark(dict(self.body, choice="delete"))
        cleanup = Cleanup(self.session, True)
        ticket = cleanup.preview()["files"][0]["ticket"]
        for start in [1, 2]:
            self.invoke(
                "tag",
                "add",
                uid,
                "--in",
                start,
                "--out",
                5,
                "--name",
                "飛行",
                "--tag",
                "Café",
                "--tag",
                "CAFE\u0301",
                "--notes",
                "personal",
            )
        entry = self.invoke("find", "--tag", "CAFÉ", "--search", "飛行")["items"][0]
        self.assertEqual(len(entry["data"]["ranges"]), 2)
        self.assertEqual(entry["seek"], 1)
        self.assertEqual(entry["data"]["ranges"][0]["keywords"], ["Café"])
        self.assertTrue(cleanup.preview()["blocked"])
        with self.assertRaises(Stale):
            cleanup.commit({"ticket": ticket, "confirm": "APPLY"})
        self.assertFalse((self.root / ".pyvidsort-quarantine").exists())
        self.invoke("tag", "add", uid, "--in", 3, "--out", 8, code=2)
        self.assertFalse(self.invoke("tag", "release", uid)["applied"])
        self.invoke("tag", "release", uid, "--apply")
        self.assertTrue(cleanup.preview()["files"])

    def test_bulk_merge_undo_revision(self):
        self.assertFalse(self.invoke("tag", "add", *self.ids, "--tag", "sunset")["applied"])
        self.assertFalse(self.invoke("find", "--tag", "sunset")["items"])
        batch = self.invoke(
            "tag", "add", *self.ids, "--tag", "sunset", "--project", "旅", "--apply"
        )["batch"]
        self.assertEqual(self.invoke("find", "--project", "旅", "--save-as", "Trip")["files"], 2)
        rename = self.invoke(
            "tag", "merge", "--rename", "Sunset", "horizon", "--collection", "trip", "--apply"
        )
        self.assertEqual(self.invoke("find", "--tag", "horizon")["files"], 2)
        self.invoke("tag", "undo", batch, "--apply", code=2)
        self.invoke("tag", "undo", rename["batch"], "--apply")
        self.assertEqual(self.invoke("find", "--tag", "sunset")["files"], 2)
        self.invoke("tag", "add", self.ids[0], "--rating", 3, "--revision", 0, code=2)
        self.assertEqual(len(self.invoke("history", self.ids[0])["history"]), 3)

    def test_offline_text_only_and_changed_source(self):
        self.invoke(
            "tag",
            "add",
            self.ids[0],
            "--tag",
            "wide",
            "--rating",
            4,
            "--camera",
            "Osmo",
            "--favorite",
        )
        moved = self.root.rename(self.home.parent / "disconnected")
        self.assertEqual(self.invoke("find")["files"], 0)
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            result = self.invoke(
                "find", "--tag", "wide", "--camera", "osmo", "--rating-min", 4, "--include-offline"
            )
        self.assertFalse(result["items"][0]["online"])
        self.invoke("decide", self.ids[0], "--later", code=2)
        moved.rename(self.root)
        self.target.write_bytes(b"replacement")
        self.invoke("decide", self.ids[0], "--keep", code=2)
        self.inventory()
        self.assertEqual(self.invoke("find", "--tag", "wide")["files"], 0)
        with self.assertRaises(Stale):
            library.check_hold(self.home, "Test", "edit.mp4")

    def test_incomplete_scan_invalidates_an_open_cleanup_preview(self):
        self.session.mark(dict(self.body, choice="delete"))
        cleanup = Cleanup(self.session, True)
        ticket = cleanup.preview()["files"][0]["ticket"]
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.invoke("scan", self.root, "--volume", "Test", "--max-seconds", "0", code=1)
        with self.assertRaises(Stale):
            cleanup.commit({"ticket": ticket, "confirm": "APPLY"})
        self.assertNotIn(ticket, cleanup.tickets)
        self.assertEqual(self.invoke("find", "--offline-only")["files"], 2)
        self.invoke("plan", "--volume", "Test", "--out", self.home / "trial.json", code=2)
        self.assertFalse((self.home / "trial.json").exists())
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_reject_needs_ack_and_exact_survivor(self):
        self.invoke("decide", self.ids[0], "--reject", code=2)
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        ids = [item["id"] for item in self.invoke("find")["items"]]
        self.invoke("decide", *ids, "--reject", "--apply", "--acknowledge-unique", code=2)
        self.invoke("decide", ids[0], "--reject")
        self.invoke("decide", ids[1], "--reject", "--acknowledge-unique", code=2)
        self.assertEqual(self.target.read_bytes(), self.reference.read_bytes())

    def test_editor_list_matches_accents_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é.mp4") for f in ("NFC", "NFD"))
        self.reference = self.reference.rename(self.root / decomposed)
        self.inventory()
        editor = self.home / "project.txt"
        for listed in (composed, decomposed, str(self.root / composed)):
            editor.write_text(listed, encoding="utf-8")
            result = self.invoke(
                "decide", "--volume", "Test", "--paths-from", editor, "--protect", "--preview"
            )
            self.assertEqual([i["path"] for i in result["items"]], [decomposed])

    def test_editor_list_refuses_a_name_used_twice(self):
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=? WHERE path=?",
                (f"B/{self.target.name}", self.reference.name),
            )
        editor = self.home / "project.txt"
        editor.write_text(self.target.name)
        result = self.invoke(
            *("decide", "--volume", "Test", "--paths-from", editor, "--protect", "--preview"),
            code=1,
        )
        self.assertEqual(result["errors"][0]["error"], "ambiguous")

    def test_editor_list_reminder_and_resume(self):
        editor = self.home / "project.txt"
        editor.write_text("edit.mp4\nmissing.mp4")
        self.invoke(
            "decide", "--volume", "Test", "--paths-from", editor, "--protect", "--apply", code=1
        )
        self.assertEqual(self.invoke("review", "--resume")["files"], 2)
        editor.write_text(str(self.target))
        self.invoke("decide", "--volume", "Test", "--paths-from", editor, "--protect", "--apply")
        self.invoke("decide", self.ids[0], "--reject", "--acknowledge-unique", code=2)
        self.invoke("decide", self.ids[1], "--later", "--remind", "2000-01-01")
        self.assertEqual(self.invoke("review", "--due")["files"], 1)
        self.assertEqual(self.invoke("review", "--resume")["files"], 0)
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_interactive_pause_and_resume(self):
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", side_effect=["k", "select", "q"]),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(["review", "--interactive", "--work-dir", str(self.home)]), 0)
        self.assertEqual(self.invoke("review", "--resume")["files"], 1)
        self.assertEqual(
            self.invoke("find", "--choice", "keep")["items"][0]["data"]["reason"], "select"
        )

    def test_browser_revisions_and_session_limits(self):
        self.launch(library_only=True)
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}

        def send(body, status=200):
            response, _, data = self.request("/api/library", headers, json.dumps(body), "POST")
            self.assertEqual(response, status, data)
            return json.loads(data)

        self.assertEqual(self.request("/api/cleanup", self.auth)[0], 403)
        self.assertEqual(self.request("/api/library", self.auth, "{}", "POST")[0], 403)
        send({"action": "open", "id": "../outside"}, 409)
        listing = send({"action": "find", "save": "Test search"})
        self.assertEqual(listing["collections"], ["test search"])
        self.assertEqual(send({"action": "find", "collection": "TEST SEARCH"})["files"], 2)
        uid = self.ids[0]
        proposal = {"action": "preview", "ids": {uid: 0}, "tags": ["sunset"]}
        send({**proposal, "fields": {"choice": "reject"}}, 400)
        preview = send(proposal)
        self.invoke("tag", "add", uid, "--tag", "manual")
        apply = {"action": "apply", "ticket": preview["ticket"]}
        send(apply, 409)
        send(apply, 409)
        send(proposal, 409)
        self.assertEqual(self.invoke("find", "--tag", "sunset")["files"], 0)
        self.root.rename(self.home.parent / "offline")
        self.assertFalse(send({"action": "find"})["items"][0]["editable"])
        send({"action": "open", "id": uid}, 409)

    def test_find_names_different_drives_and_filters(self):
        from pyvidsort import catalog

        other = self.home.parent / "second volume"
        other.mkdir()
        (other / "edit.mp4").write_bytes(b"video")
        self.invoke("scan", other, "--volume", "Second")
        other_id = self.invoke("find", "--volume", "Second")["items"][0]["id"]
        self.assertNotEqual(other_id, self.ids[0])
        self.invoke("tag", "add", other_id, "--tag", "wide", "--tag", "sunset")
        self.invoke("tag", "add", self.ids[0], "--tag", "wide")
        self.root.rename(self.home.parent / "disconnected")
        other.rename(self.home.parent / "disconnected2")
        both = self.invoke("find", "--tag", "wide", "--offline-only")
        self.assertEqual({i["volume"] for i in both["items"]}, {"Second", "Test"})
        self.assertEqual(
            self.invoke("find", "--tag", "wide", "--tag", "sunset", "--include-offline")["files"], 1
        )
        self.assertEqual(
            self.invoke(
                "find",
                "--tag",
                "sunset",
                "--tag",
                "wide",
                "--any-tag",
                "--exclude-tag",
                "sunset",
                "--include-offline",
            )["files"],
            1,
        )
        self.assertFalse(catalog.online(self.session.root))
