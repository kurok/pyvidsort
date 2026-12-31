import csv
import io
import json
import os
import shutil
import subprocess
import unicodedata
from contextlib import redirect_stderr, redirect_stdout
from unittest import skipUnless
from unittest.mock import patch

from pyvidsort import archive, cli, library, suggestions
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main, parser, run
from pyvidsort.library_web import Library
from pyvidsort.review import Session, Stale
from tests.test_web import ReviewFixture

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class LibraryTests(ReviewFixture):
    def invoke(self, *args, code=0):
        self.settle()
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

    def test_find_same_range_returns_all_matching_indices_in_playback_order(self):
        clip = self.ids[0]
        self.invoke("tag", "add", clip, "--tag", "clip keyword", "--camera", "Osmo")
        for start, end in ((4, 5), (2, 3), (2, 4)):
            self.invoke(
                "tag",
                "add",
                clip,
                "--in",
                start,
                "--out",
                end,
                "--notes",
                "Café de nuit",
                "--tag",
                "night",
                "--tag",
                "wide",
            )
        self.invoke(
            "tag",
            "add",
            clip,
            "--in",
            1,
            "--out",
            2,
            "--name",
            "Café façade",
            "--tag",
            "night",
            "--tag",
            "excluded",
        )
        filters = ("--search", "CAFE\u0301", "--tag", "night", "--tag", "wide")
        (item,) = self.invoke("find", "--same-range", "--camera", "osmo", *filters)["items"]
        self.assertEqual((item["id"], item["seek"]), (clip, 2))
        self.assertEqual([r["start"] for r in item["data"]["ranges"]], [4, 2, 2, 1])
        self.assertEqual(item.get("matching_ranges"), [1, 2, 0])
        self.assertNotIn("matched_range", item)
        (item,) = self.invoke("find", "--same-range", "--any-tag", *filters)["items"]
        self.assertEqual(item["seek"], 1)
        self.assertEqual(item.get("matching_ranges"), [3, 1, 2, 0])
        (item,) = self.invoke("find", "--same-range", "--search", "wide")["items"]
        self.assertEqual(item["seek"], 2)
        self.assertEqual(item.get("matching_ranges"), [1, 2, 0])
        (item,) = self.invoke("find", "--same-range", "--search", "façade")["items"]
        self.assertEqual(item.get("matching_ranges"), [3])
        (item,) = self.invoke("find", "--same-range")["items"]
        self.assertEqual((item["id"], item["seek"]), (clip, 1))
        self.assertEqual(item.get("matching_ranges"), [3, 1, 2, 0])

        for extra in (
            ("--tag", "night", "--tag", "excluded", "--tag", "wide"),
            ("--search", "façade", "--tag", "wide"),
            ("--tag", "clip keyword", "--search", "Café"),
            ("--search", self.target.name),
            ("--camera", "other"),
            (*filters, "--exclude-tag", "excluded"),
            (*filters, "--exclude-tag", "clip keyword"),
        ):
            with self.subTest(extra=extra):
                self.assertEqual(self.invoke("find", "--same-range", *extra)["items"], [])
        (item,) = self.invoke("find", "--tag", "clip keyword", *filters)["items"]
        self.assertEqual(item["seek"], 2)
        self.assertNotIn("matching_ranges", item)

    def test_find_same_range_can_use_but_cannot_save_a_collection(self):
        self.invoke("find", "--tag", "night", "--save-as", "Night")
        self.invoke("find", "--same-range", "--save-as", "Ranges", code=2)
        self.invoke("find", "--same-range", "--save-as", "Night", "--replace", code=2)
        self.invoke(
            "tag",
            "add",
            self.ids[0],
            "--in",
            1,
            "--out",
            2,
            "--tag",
            "night",
        )
        self.invoke(
            "tag",
            "add",
            self.ids[1],
            "--in",
            2,
            "--out",
            3,
            "--tag",
            "day",
        )
        (item,) = self.invoke("find", "--collection", "Night", "--same-range")["items"]
        self.assertEqual(item["id"], self.ids[0])
        self.assertEqual(self.invoke("find", "--collection", "Night")["files"], 1)
        self.invoke("find", "--collection", "Ranges", code=2)

    def test_find_same_range_warns_if_a_damaged_catalog_entry_could_have_matched(self):
        self.invoke(
            "tag",
            "add",
            self.ids[0],
            "--in",
            1,
            "--out",
            2,
            "--name",
            "pier",
            "--tag",
            "night",
        )
        self.invoke("tag", "add", self.ids[0], "--tag", "wide")
        with self.db:
            self.db.execute("UPDATE clips SET stamp='null' WHERE path=?", (self.target.name,))
        filters = ("find", "--same-range", "--search", "pier", "--tag", "night")
        result = self.invoke(*filters, code=1)
        self.assertEqual(result["items"], [])
        self.assertIn("damaged catalog entry", result["warnings"][0])
        self.assertNotIn("warnings", self.invoke(*filters, "--tag", "wide"))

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

    def test_tag_ids_can_follow_and_surround_options(self):
        first, second = self.ids
        saved = self.invoke("tag", "add", "--tag", "wide", first)
        self.assertTrue(saved["applied"])
        saved = self.invoke("tag", "add", first, "--tag", "coast", second, "--apply")
        self.assertTrue(saved["applied"])
        self.assertEqual(self.invoke("find", "--tag", "coast")["files"], 2)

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

    def test_browser_reports_which_search_text_is_too_long(self):
        page = Library(self.session)
        for field, label in (("search", "Search text"), ("project", "Project filter")):
            with self.subTest(field=field):
                page.request({"action": "find", field: "é" * 250})
                message = f"{label} can have up to 250 characters, not 251."
                with self.assertRaisesRegex(Stale, message):
                    page.request({"action": "find", field: "é" * 251})

    def test_interrupted_browser_request_keeps_cli_json_readable(self):
        self.launch(library_only=True)
        display = cli.display
        errors = io.StringIO()

        def interrupted(*args, **kwargs):
            # A request can end while another command is printing its result.
            self.server.handle_error(None, ("127.0.0.1", 0))
            display(*args, **kwargs)

        with redirect_stderr(errors), patch.object(cli, "display", interrupted):
            self.assertEqual(self.invoke("find")["files"], 2)
        self.assertEqual(errors.getvalue(), "Local review request interrupted.\n")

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

    def saved_ranges_for_label_edit(self):
        with library.connect(self.home) as db:
            item = library.records(self.db, db, ids=[self.ids[0]])[0]
            first = library.edit(item, {"choice": "keep", "reason": "reviewed"}, ["boat"])
            first = library.edit(
                {**item, "data": first}, {"notes": "First note"}, ["wide"], 1, 2, "First"
            )
            data = library.edit(
                {**item, "data": first},
                {"notes": "Original note"},
                [],
                1,
                3,
                "Second",
                origin="imported",
            )
            data["ranges"][1]["keywords"] = ["harbor, boat", '"wide"', "\ufeffbay, shore"]
            return library.save(self.db, self.home, db, [(item, data)], "fixture")["items"][0]

    def test_browser_range_labels_api_is_scoped_and_revision_checked(self):
        before = self.saved_ranges_for_label_edit()
        server = Library(self.session)
        uid, revision, data = before["id"], before["revision"], before["data"]
        labels = {
            "index": 1,
            "name": "New name",
            "keywords": [*data["ranges"][1]["keywords"], "shore"],
            "notes": "",
        }
        body = {"action": "preview", "ids": {uid: revision}, "range_labels": labels}
        for invalid in (
            {**body, "ids": {uid: revision, self.ids[1]: 0}},
            {**body, "fields": {}},
            {**body, "range_labels": None},
            {**body, "range_labels": {**labels, "start": 1}},
            {**body, "range_labels": {**labels, "keywords": "wide"}},
            {**body, "range_labels": {**labels, "notes": None}},
            *({**body, "range_labels": {**labels, "index": i}} for i in (True, -1, 2, 1.0)),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                server.request(invalid)
        with self.assertRaisesRegex(Stale, "without commas"):
            server.request({**body, "range_labels": {**labels, "keywords": ["wide， boat"]}})
        plan = server.request(body)
        expected = {
            **data,
            "ranges": [
                data["ranges"][0],
                {**data["ranges"][1], **{k: labels[k] for k in ("name", "keywords", "notes")}},
            ],
        }
        self.assertEqual(plan["items"][0]["data"], expected)
        self.assertEqual(self.invoke("find")["items"][0]["data"], data)

        apply = {"action": "apply", "ticket": plan["ticket"]}
        result = server.request(apply)
        with self.assertRaises(Stale):
            server.request(apply)
        with self.assertRaisesRegex(Stale, "Metadata changed"):
            server.request(body)
        self.assertEqual(self.invoke("find", "--tag", "shore")["items"][0]["data"], expected)
        server.request({"action": "undo", "batch": result["batch"]})
        undone = self.invoke("find")["items"][0]
        self.assertEqual(undone["data"], data)
        plan = server.request({**body, "ids": {uid: undone["revision"]}})
        self.invoke("tag", "add", uid, "--tag", "new whole clip keyword")
        with self.assertRaisesRegex(Stale, "Metadata changed"):
            server.request({"action": "apply", "ticket": plan["ticket"]})
        self.assertEqual(self.invoke("find")["items"][0]["data"]["ranges"], data["ranges"])

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_edits_labels_of_one_saved_range(self):
        before = self.saved_ranges_for_label_edit()["data"]
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        button = page.get_by_role("button", name="Edit range labels")
        editor = page.get_by_role("dialog", name="Edit range labels")
        confirm = page.locator("#confirm")
        self.assertEqual(len(page.locator("#selects button").all()), 2)

        page.check("#checkPage")
        self.assertTrue(button.is_disabled())
        page.click("#clearChecked")
        button.click()
        editor.get_by_role("button", name="Cancel").click()
        self.assertFalse(editor.is_visible())

        def preview():
            button.click()
            target = editor.get_by_label("Saved range")
            self.assertEqual(
                target.locator("option").all_text_contents(),
                [
                    "Range 1 · 1–2 s · First",
                    "Range 2 · 1–3 s · Second",
                ],
            )
            target.select_option("1")
            self.assertEqual(editor.get_by_label("Range name").input_value(), "Second")
            keywords = editor.get_by_label("Keywords, one per line")
            original_words = 'harbor, boat\n"wide"\n\ufeffbay, shore'
            self.assertEqual(keywords.input_value(), original_words)
            keywords.fill(original_words + "\n  \n")
            self.assertEqual(editor.get_by_label("Range notes").input_value(), "Original note")
            editor.get_by_label("Range name").fill("New name")
            editor.get_by_label("Range notes").fill("none")
            editor.get_by_role("button", name="Preview range labels").click()
            confirm.wait_for()

        preview()
        summary = page.locator("#summary").inner_text()
        for content in (
            "Range 2",
            "Saved labels",
            "Proposed labels",
            'Name · "New name"',
            'Notes · "none"',
        ):
            self.assertIn(content, summary)
        confirm.get_by_role("button", name="Cancel").click()
        self.assertEqual(self.invoke("find")["items"][0]["data"], before)

        preview()
        # Modal dialogs block normal interaction, but a selection change can already be queued.
        page.evaluate("() => { $('checkPage').checked = true; $('checkPage').onchange(); }")
        page.evaluate("() => $('clearChecked').onclick()")
        page.click("#apply")
        page.locator("#status").filter(has_text="selection changed").wait_for()
        self.assertEqual(self.invoke("find")["items"][0]["data"], before)

        preview()
        page.click("#apply")
        page.locator("#status").filter(has_text="Saved changes to 1 clip").wait_for()
        after = self.invoke("find")["items"][0]["data"]
        self.assertEqual(
            after,
            {
                **before,
                "ranges": [
                    before["ranges"][0],
                    {**before["ranges"][1], "name": "New name", "notes": "none"},
                ],
            },
        )
        page.click("#undo")
        page.locator("#status").filter(has_text="Last change undone").wait_for()
        self.assertEqual(self.invoke("find")["items"][0]["data"], before)
        self.root.rename(self.home.parent / "offline")
        page.evaluate("() => search()")
        self.assertTrue(button.is_disabled())

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_refuses_a_typed_comma_and_keeps_the_text(self):
        evidence = {
            "model": "fixture",
            "digest": "d" * 64,
            "prompt": "v1",
            "moments": [{"at": 1, "source": "original"}],
        }
        self.invoke("tag", "add", self.ids[0], "--tag", "boat")
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            for uid, code in zip(self.ids, "ab"):
                db.execute(
                    "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                    (code * 24, uid, "boat", "subjects", json.dumps(evidence)),
                )
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        prompts, answers, sent = [], [], []

        def answer(dialog):
            prompts.append((dialog.message, dialog.default_value))
            text = answers.pop(0)
            if text is None:
                dialog.dismiss()
            else:
                dialog.accept(text)

        def record(request):
            if request.url.endswith("/api/library") and request.post_data_json["action"] in (
                "suggest",
                "preview",
            ):
                sent.append(request.post_data_json)

        page.on("dialog", answer)
        page.on("request", record)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.check("#pendingOnly")
        page.wait_for_function("() => items.length === 2 && !$('suggestions').hidden")
        single = page.locator(".proposal").get_by_role("button", name="Rename")
        ask = "Keyword to add instead"
        refused = "Enter one keyword without commas.\n" + ask
        for button, count in ((single, 1), (page.locator("#renameGroup"), 2)):
            with self.subTest(clips=count):
                if count == 2:
                    page.check("#checkPage")
                # Cancel after a refusal changes nothing and sends nothing.
                answers[:] = ["harbor, boat", "港，船", None]
                button.click()
                page.wait_for_function("() => !document.querySelector('dialog[open]')")
                self.assertEqual(
                    prompts, [(ask, "boat"), (refused, "harbor, boat"), (refused, "港，船")]
                )
                self.assertEqual(sent, [])
                self.assertFalse(page.locator("#confirm").is_visible())
                prompts.clear()

                answers[:] = [" harbor, boat ", "harbor"]
                button.click()
                page.locator("#confirm").wait_for(state="visible")
                self.assertEqual(prompts, [(ask, "boat"), (refused, "harbor, boat")])
                self.assertEqual([body["rename"] for body in sent], ["harbor"])
                summary = page.locator("#summary").inner_text()
                self.assertIn("harbor", summary)
                self.assertNotIn(",", summary.splitlines()[0])
                page.click("#cancel")
                prompts.clear()
                sent.clear()

        # The other two places for typed keywords keep their text as well.
        # The fixture has no decodable video. Its message must not come later.
        page.wait_for_function("() => video.error")
        page.evaluate("() => { document.querySelector('#mergePanel').open = true; }")
        page.fill("#oldKeyword", "boat")
        for button, field, text in (
            ("#merge", "#newKeyword", "harbor, boat"),
            ("#preview", "#keywords", "港，船"),
        ):
            page.fill(field, text)
            page.evaluate("() => notice()")
            page.click(button)
            page.locator("#status").filter(has_text="Enter one keyword without commas.").wait_for()
            self.assertFalse(page.locator("#confirm").is_visible())
            self.assertEqual(page.input_value(field), text)
        page.fill("#keywords", "harbor, wide")
        page.click("#preview")
        page.locator("#confirm").wait_for(state="visible")
        self.assertEqual(sent[-1]["tags"], ["harbor", "wide"])
        page.click("#apply")
        page.wait_for_function("() => active?.data.keywords.length === 3")
        self.assertEqual(page.evaluate("() => active.data.keywords"), ["boat", "harbor", "wide"])
        # Both clips still wait for a decision on the suggestion.
        self.assertEqual(page.evaluate("() => items.map(i => i.pending.length)"), [1, 1])

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_shows_a_volume_that_did_not_answer(self):
        """It is not offline, because nobody knows that."""
        self.launch(library_only=True)
        states = {}
        find = library.records

        def records(*args, **options):
            return [{**i, "online": states.get(i["id"], True)} for i in find(*args, **options)]

        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        with patch.object(library, "records", records):
            for state, shown, hint in (
                (None, "Did not answer", "Test did not answer. Check its drive or network share"),
                (False, "Offline", "Connect Test, then use Reconnect selected clip"),
            ):
                with self.subTest(shown):
                    states[self.ids[0]] = state
                    page.goto("about:blank")
                    page.goto(self.server.origin + "/#" + self.server.token)
                    page.wait_for_function("() => items.length === 2")
                    clip = page.locator(".clip button", has_text=self.clips[0]["path"])
                    self.assertIn(" · " + shown, clip.inner_text())
                    other = page.locator(".clip button", has_text=self.clips[1]["path"])
                    self.assertIn(" · Online", other.inner_text())
                    clip.click()
                    page.wait_for_function("() => !$('offline').hidden")
                    self.assertIn(hint, page.inner_text("#offline"))
                    self.assertTrue(page.is_visible("#reconnect"))

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_refuses_a_long_keyword_and_keeps_the_text(self):
        evidence = {"model": "m", "digest": "d" * 64, "prompt": "v1", "moments": []}
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            for uid, code in zip(self.ids, "ab"):
                db.execute(
                    "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                    (code * 24, uid, "boat", "subjects", json.dumps(evidence)),
                )
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        prompts, answers, sent = [], [], []

        def answer(dialog):
            prompts.append((dialog.message, dialog.default_value))
            text = answers.pop(0)
            if text is None:
                dialog.dismiss()
            else:
                dialog.accept(text)

        def record(request):
            if (
                request.url.endswith("/api/library")
                and request.post_data_json["action"] == "suggest"
            ):
                sent.append(request.post_data_json)

        page.on("dialog", answer)
        page.on("request", record)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.check("#pendingOnly")
        page.wait_for_function("() => items.length === 2 && !$('suggestions').hidden")
        single = page.locator(".proposal").get_by_role("button", name="Rename")
        ask = "Keyword to add instead"
        limit = "A keyword can have up to 100 characters, not {}.\n" + ask
        # An accent as its own character counts, and so does each emoji. Spaces at the ends do not.
        fits = ("\U0001f600" * 100, "e\u0301" * 50, "  " + "x" * 100 + " ")
        long = (("\U0001f600" * 101, 101), ("e\u0301" * 51, 102), ("x" * 99 + "  y", 102))
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}
        for button, count in ((single, 1), (page.locator("#renameGroup"), 2)):
            if count == 2:
                page.check("#checkPage")
            for text, size in long:
                with self.subTest(clips=count, refused=text):
                    answers[:] = [" " + text + " ", None]
                    button.click()
                    page.wait_for_function("() => !document.querySelector('dialog[open]')")
                    self.assertEqual(prompts, [(ask, "boat"), (limit.format(size), text)])
                    self.assertEqual(sent, [])
                    self.assertFalse(page.locator("#confirm").is_visible())
                    prompts.clear()
            for text in fits:
                with self.subTest(clips=count, accepted=text):
                    answers[:] = ["y" * 101, text]
                    button.click()
                    page.locator("#confirm").wait_for(state="visible")
                    self.assertEqual(prompts, [(ask, "boat"), (limit.format(101), "y" * 101)])
                    self.assertEqual([body["rename"] for body in sent], [text.strip()])
                    page.click("#cancel")
                    # The server refuses the same text with one more character, with the same words.
                    body = {**sent[0], "rename": text.strip() + "y"}
                    status, _, data = self.request(
                        "/api/library", headers, json.dumps(body), "POST"
                    )
                    message = limit.format(101).splitlines()[0]
                    self.assertEqual((status, json.loads(data)), (409, {"error": message}))
                    prompts.clear()
                    sent.clear()

        # A refusal that only the server can give keeps the text too.
        self.invoke("tag", "add", *self.ids, "--tag", "other", "--apply")
        stale = "Metadata changed. Refresh the library."
        for button, count in ((page.locator("#renameGroup"), 2), (single, 1)):
            with self.subTest(clips=count, refused=stale):
                if count == 1:
                    page.uncheck("#checkPage")
                page.evaluate("() => notice()")
                answers[:] = ["harbor", None]
                button.click()
                page.locator("#status").filter(has_text=stale).wait_for()
                self.assertEqual(prompts, [(ask, "boat"), (stale + "\n" + ask, "harbor")])
                self.assertFalse(page.locator("#confirm").is_visible())
                prompts.clear()

        # After a change of the clip or the checked clips, an answer is dropped. A refusal is only
        # shown, because a new question would belong to the wrong clip.
        for n, (count, moment) in enumerate(
            (count, moment) for count in (1, 2) for moment in ("answer", "refusal")
        ):
            with self.subTest(clips=count, changed_before=moment):
                page.evaluate("async () => { await search(); }")
                if count == 2:
                    page.check("#checkPage")
                self.invoke("tag", "add", *self.ids, "--tag", f"more {n}", "--apply")
                page.evaluate(
                    """([group, moment]) => {
                        const [ask, send] = [promptLabel, request];
                        const leave = () => {
                            if (group) $("clearChecked").click();
                            else active = items.find((item) => item !== active);
                        };
                        promptLabel = async (...args) => {
                            const text = await ask(...args);
                            if (moment === "answer") leave();
                            return text;
                        };
                        request = async (...args) => {
                            try {
                                return await send(...args);
                            } finally {
                                if (moment === "refusal" && args[0] === "suggest") leave();
                            }
                        };
                        window.restore = () => { [promptLabel, request] = [ask, send]; };
                        notice();
                    }""",
                    [count == 2, moment],
                )
                prompts.clear()
                sent.clear()
                answers[:] = ["harbor", None]
                button = page.locator("#renameGroup") if count == 2 else single
                button.evaluate("button => button.onclick()")
                page.evaluate("() => restore()")
                self.assertEqual(prompts, [(ask, "boat")])
                self.assertEqual(len(sent), int(moment == "refusal"))
                status = page.locator("#status").text_content()
                self.assertEqual(status, stale if moment == "refusal" else "")
                self.assertFalse(page.locator("#confirm").is_visible())

        # The other fields for keywords show the limit and keep the text as well.
        page.evaluate("async () => { await search(); }")
        page.wait_for_function("() => video.error")
        page.evaluate("() => { document.querySelector('#mergePanel').open = true; }")
        page.evaluate("() => { document.querySelector('#options').open = true; }")
        page.fill("#oldKeyword", "other")
        find = page.get_by_role("button", name="Find", exact=True)
        for button, field in (
            (page.locator("#merge"), "#newKeyword"),
            (page.locator("#preview"), "#keywords"),
            (find, "#filterTags"),
            (find, "#omitTags"),
        ):
            with self.subTest(field=field):
                page.fill(field, "x" * 134)
                page.evaluate("() => notice()")
                button.click()
                page.locator("#status").filter(has_text="up to 100 characters, not 134.").wait_for()
                self.assertFalse(page.locator("#confirm").is_visible())
                self.assertEqual(page.input_value(field), "x" * 134)
                page.fill(field, "")

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    @skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_browser_focuses_matching_shots_and_sets_offline_reconnect_start(self):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=24:duration=7",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-movflags",
                "+faststart",
                self.target,
            ],
            check=True,
        )
        self.inventory()
        clip = next(
            item["id"] for item in self.invoke("find")["items"] if item["path"] == "edit.mp4"
        )
        for start, end, name, tag in (
            (4, 5, "Late shot", "wide"),
            (1, 2, "Early shot", "wide"),
            (3, 4, "Nonmatch", "close"),
        ):
            self.invoke(
                "tag", "add", clip, "--in", start, "--out", end, "--name", name, "--tag", tag
            )
        disconnected = self.root.rename(self.home.parent / "disconnected")
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        requests = []

        def record(request):
            if request.url.endswith("/api/library") or "/media/" in request.url:
                requests.append(request.url)

        page.on("request", record)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && !$('reconnect').hidden")
        page.get_by_text("More filters", exact=True).click()
        same_range = page.get_by_label("Match within one saved range")
        same_range.check()
        page.fill("#filterTags", "wide")
        self.assertTrue(page.evaluate("() => search()"))

        focus = page.get_by_label("Show matching shots only")
        shots = page.locator("#selects button")
        menu = page.get_by_label("Start after reconnect")
        early_label = "Match · 1–2 s · Early shot · wide"
        late_label = "Match · 4–5 s · Late shot · wide"
        self.assertFalse(focus.is_checked())
        self.assertEqual(
            shots.all_text_contents(), [late_label, early_label, "3–4 s · Nonmatch · close"]
        )
        self.assertTrue(shots.first.is_disabled())

        focus.check()
        self.assertEqual(shots.all_text_contents(), [early_label, late_label])
        self.assertEqual(shots.first.get_attribute("aria-pressed"), "true")
        self.assertEqual(menu.input_value(), "")
        before = requests.copy()
        shots.last.click()
        self.assertEqual(menu.input_value(), "0")
        self.assertEqual(shots.last.get_attribute("aria-pressed"), "true")
        self.assertEqual(shots.first.get_attribute("aria-pressed"), "false")
        self.assertTrue(page.evaluate("() => video.paused && !video.hasAttribute('src')"))
        self.assertEqual(requests, before)
        focus.uncheck()
        self.assertTrue(shots.first.is_disabled())
        focus.check()
        self.assertEqual(shots.last.get_attribute("aria-pressed"), "true")

        disconnected.rename(self.root)
        page.get_by_role("button", name="Reconnect selected clip").click()
        page.wait_for_function(
            "() => video.readyState >= 1 && Math.abs(video.currentTime - 4) < 0.05"
        )
        self.assertTrue(focus.is_checked())
        self.assertEqual(shots.all_text_contents(), [early_label, late_label])
        self.assertIsNone(shots.first.get_attribute("aria-pressed"))
        page.get_by_label("Pause at range end").check()
        shots.first.click()
        page.wait_for_function("() => video.paused && Math.abs(video.currentTime - 2) < 0.05")

        same_range.uncheck()
        self.assertTrue(page.evaluate("() => search()"))
        self.assertFalse(focus.is_visible())
        self.assertEqual(
            shots.all_text_contents(),
            ["4–5 s · Late shot · wide", "1–2 s · Early shot · wide", "3–4 s · Nonmatch · close"],
        )
        same_range.check()
        self.assertTrue(page.evaluate("() => search()"))
        self.assertFalse(focus.is_checked())

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    @skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_browser_filters_saved_ranges_by_keyword_status(self):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=24:duration=7",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-movflags",
                "+faststart",
                self.target,
            ],
            check=True,
        )
        shutil.copyfile(self.target, self.reference)
        self.inventory()
        clip, other = [item["id"] for item in self.invoke("find")["items"]]
        self.invoke("tag", "add", clip, "--in", 1, "--out", 2, "--name", "Tagged", "--tag", "wide")
        self.invoke("tag", "add", clip, "--in", 3, "--out", 4, "--name", "Needs keywords")
        self.invoke("tag", "add", other, "--in", 1, "--out", 2, "--tag", "boat")
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && video.readyState >= 1")
        page.get_by_text("More filters", exact=True).click()
        status = page.locator("#rangeKeywordStatus")
        same_range = page.get_by_label("Match within one saved range")
        self.assertTrue(status.is_disabled())
        same_range.check()
        self.assertTrue(
            page.get_by_role("combobox", name="Range keywords", exact=True).is_enabled()
        )
        self.assertEqual(
            status.locator("option").all_text_contents(),
            ["Any", "With keywords", "Without keywords"],
        )
        self.assertTrue(page.locator("#save").is_disabled())

        def find():
            with page.expect_request(
                lambda req: (
                    req.url.endswith("/api/library")
                    and req.method == "POST"
                    and req.post_data_json["action"] == "find"
                )
            ) as request:
                page.evaluate("() => search()")
            return request.value.post_data_json

        self.assertNotIn("range_keyword_status", find())
        status.select_option(label="Without keywords")
        self.assertEqual(find()["range_keyword_status"], "missing")
        page.wait_for_function("() => items.length === 1 && Math.abs(video.currentTime - 3) < 0.05")
        self.assertEqual(
            page.locator("#selects button:has(strong)").all_text_contents(),
            ["Match · 3–4 s · Needs keywords"],
        )
        with page.expect_download() as download:
            page.get_by_role("button", name="Export matching ranges").click()
        selects = list(csv.DictReader(io.StringIO(download.value.path().read_text())))
        self.assertEqual([row["name"] for row in selects], ["Needs keywords"])
        status.select_option(label="With keywords")
        self.assertEqual(find()["range_keyword_status"], "present")
        self.assertEqual(
            page.locator("#selects button:has(strong)").all_text_contents(),
            ["Match · 1–2 s · Tagged · wide"],
        )
        same_range.uncheck()
        self.assertTrue(status.is_disabled())
        self.assertNotIn("range_keyword_status", find())
        self.assertEqual(page.locator("#selects button:has(strong)").count(), 0)

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_filters_find_a_saved_keyword_with_a_comma(self):
        special = (
            'say "hi", loud',
            '"both"',
            '"all, quoted"',
            '"b" roll',
            "\u201cb\u201d roll",
            "\u201csay\u201d, \u201cloud\u201d",
            "<b>bold</b>, &amp;",
            "\u05e9\u05dc\u05d5\u05dd, \u05e2\u05d5\u05dc\u05dd",
            ",start",
            "end,",
            ",",
        )
        with library.connect(self.home) as db:
            changes = [
                (item, {**item["data"], "keywords": words})
                for item, words in zip(
                    library.records(self.db, db),
                    (
                        ["harbor, boat", "wide", '6" lens', *special],
                        ["harbor", "boat", "wide", "harbor, boat, sea"],
                    ),
                )
            ]
            library.save(self.db, self.home, db, changes, "tags import")
        with_comma, apart = (item["path"] for item, _ in changes)
        both = [with_comma, apart]
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && video.error")
        address = page.url

        def find(field, text):
            page.fill(field, text)
            # Wait until the first result is open too. The catalog accepts one request at a time.
            found = page.evaluate("async () => await search() && items.map(i => i.path)")
            page.fill(field, "")
            return found

        def quoted(word):
            return '"' + word.replace('"', '""') + '"'

        page.check("#keywordCounts")
        page.evaluate("async () => { await search(); }")
        fragment = page.get_by_label("Keyword contains")
        search_number = page.evaluate("seq")
        fragment.fill('ＳＡＹ "ＨＩ",')
        self.assertEqual(page.evaluate("seq"), search_number)
        page.get_by_role("button", name="Find", exact=True).click()
        page.wait_for_function(
            "() => document.querySelector('#keywordCountStatus').textContent.includes('1 matching saved keyword')"
        )
        self.assertEqual(page.locator("#keywordCountItems button").count(), 1)
        self.assertEqual(page.evaluate("items.map(i => i.path)"), both)
        page.check("#checkPage")
        draft = 'wide, "harbor, boat"'
        page.fill("#filterTags", draft)
        search_number = page.evaluate("seq")
        chip = page.locator("#keywordCountItems").get_by_role(
            "button", name=f"{special[0]}, 1 clip", exact=True
        )
        chip.click()
        self.assertEqual(page.input_value("#filterTags"), f"{quoted(special[0])}, {draft}")
        self.assertEqual(page.evaluate("seq"), search_number)
        self.assertTrue(page.is_checked("#checkPage"))

        page.locator("#options > summary").click()
        page.check("#sameRange")
        page.uncheck("#sameRange")
        page.uncheck("#keywordCounts")
        page.fill("#filterTags", "")

        for text, found in (
            ('"harbor, boat"', [with_comma]),
            (' "HARBOR, boat" , wide ', [with_comma]),
            ('"harbor, boat, sea"', [apart]),
            ("harbor, boat", [apart]),
            ("harbor,boat,", [apart]),
            ('"harbor", "boat"', [apart]),
            ('6" lens', [with_comma]),
            ('wide, 6" lens', [with_comma]),
            ('"b" roll', [with_comma]),
            # macOS can replace straight quotation marks with curly ones.
            ("\u201charbor, boat\u201d", [with_comma]),
            ("wide , \u201eharbor, boat\u201c ", [with_comma]),
            ("\u201charbor, boat\u201d, harbor", []),
            ("\u201charbor\u201d, \u201cboat\u201d", [apart]),
            ("\u201cb\u201d roll", [with_comma]),
            ('"harbor, boat", harbor', []),
            ('"harbor, boat', []),
            *((quoted(word), [with_comma]) for word in special),
            (", ".join(map(quoted, special)), [with_comma]),
        ):
            with self.subTest(text=text):
                self.assertEqual(find("#filterTags", text), found)
                page.select_option("#match", "Any")
                either = find("#filterTags", text)
                page.select_option("#match", "All")
                # The filter that excludes reads the same text in the same way.
                self.assertEqual(find("#omitTags", text), [p for p in both if p not in either])
        # Markup in a keyword stays text.
        self.assertEqual(find("#filterTags", ""), both)
        page.locator(".clip button").filter(has_text=with_comma).click()
        page.wait_for_function("path => active.path === path && video.error", arg=with_comma)
        self.assertEqual(page.locator("#tags span").all_inner_texts()[3:], [*special])
        self.assertEqual(page.locator("#tags b").count(), 0)

        # No result for two keywords explains how to enter one with a comma.
        hint = page.locator("#clips").filter(has_text='"harbor, boat"')
        for text, shown in (
            ("nothing", 0),
            ("salt, pepper", 1),
            ('"salt, pepper', 1),
            ('salt, pepper, "harbor, boat"', 1),
            # These have correct quotation marks already.
            ('"salt, pepper"', 0),
            ('"salt, pepper", wide', 0),
            ('"salt", "pepper"', 0),
            ("\u201csalt, pepper\u201d, wide", 0),
        ):
            with self.subTest(hint=text):
                self.assertEqual(find("#filterTags", text), [])
                self.assertEqual(hint.count(), shown)

        # A saved search holds the same filters as one from the terminal, and works in both.
        page.once("dialog", lambda dialog: dialog.accept("page"))
        page.fill("#filterTags", '"harbor, boat", wide')
        page.fill("#omitTags", '"harbor, boat, sea"')
        with page.expect_response(
            lambda response: (
                response.url.endswith("/api/library")
                and response.request.post_data_json["action"] == "open"
            )
        ):
            page.click("#save")
        options = ("--tag", "harbor, boat", "--tag", "wide", "--exclude-tag", "harbor, boat, sea")
        self.invoke("find", *options, "--save-as", "terminal")
        with library.connect(self.home) as db:
            page_q, terminal_q = (
                json.loads(
                    db.execute("SELECT filters FROM collections WHERE name=?", [n]).fetchone()[0]
                )
                for n in ("page", "terminal")
            )
        for field in ("tag", "exclude_tag"):
            self.assertEqual(page_q[field], terminal_q[field])
        page.fill("#filterTags", "")
        page.fill("#omitTags", "")
        page.evaluate("async () => { await search(); }")
        for name in ("page", "terminal"):
            found = self.invoke("find", "--collection", name)["items"]
            self.assertEqual([item["path"] for item in found], [with_comma])
            page.select_option("#collection", name)
            self.assertEqual(find("#filterTags", ""), [with_comma])
        self.assertEqual(page.url, address)

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_keywords_field_saves_what_it_shows(self):
        old = ["harbor, boat", '"both"', '6" lens', "\u201ccurly\u201d"]
        with library.connect(self.home) as db:
            changes = [
                (item, {**item["data"], "keywords": old}) for item in library.records(self.db, db)
            ]
            library.save(self.db, self.home, db, changes, "tags import")
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        sent = []

        def record(request):
            if request.url.endswith("/api/library"):
                sent.append(request.post_data_json["action"])

        page.on("request", record)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && video.error")

        def saved():
            return [item["data"]["keywords"] for item in self.invoke("find")["items"]]

        def click(selector):
            # Wait until the page has handled every answer.
            page.locator(selector).evaluate("button => button.onclick()")

        def preview():
            page.evaluate(
                "async () => { notice(); await $('editor').onsubmit(new Event('submit')); }"
            )

        text = '"wide", 7" lens, \u201ccoast\u201d, "say ""hi""", "open, sea'
        added = ["wide", '7" lens', "coast", 'say "hi"', '"open', "sea"]
        for clips in (1, 2):
            with self.subTest(clips=clips):
                if clips == 2:
                    page.check("#checkPage")
                before = saved()
                # The filter takes this text. A new keyword cannot contain a comma.
                for refused in ('"harbor, boat"', "\u201charbor, boat\u201d", 'wide, ",end"'):
                    page.fill("#keywords", refused)
                    sent.clear()
                    preview()
                    message = page.locator("#status").inner_text()
                    self.assertIn("A new keyword cannot contain a comma.", message)
                    self.assertEqual(page.input_value("#keywords"), refused)
                    self.assertFalse(page.locator("#confirm").is_visible())
                    self.assertEqual(sent, [])
                page.fill("#keywords", "")

                # Without a change nothing is saved. Another edit leaves every saved keyword alone.
                preview()
                self.assertFalse(page.locator("#confirm").is_visible())
                page.select_option("#rating", str(clips))
                preview()
                self.assertTrue(page.locator("#confirm").is_visible())
                click("#apply")
                self.assertEqual(saved(), before)

                if clips == 2:
                    page.check("#checkPage")
                page.fill("#keywords", text)
                preview()
                summary = page.locator("#summary div").all_inner_texts()
                self.assertEqual(len(summary), clips)
                for entry in summary:
                    self.assertEqual(
                        entry.splitlines()[1:], [" \u00b7 ".join(["Keywords", *added])]
                    )
                click("#apply")
                self.assertEqual(saved(), [old + added] * clips + before[clips:])
                # The same text in the filter finds what it saved.
                page.fill("#filterTags", text)
                self.assertEqual(page.evaluate("async () => await search() && items.length"), clips)
                page.fill("#filterTags", "")
                page.evaluate("async () => { await search(); }")

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_corrects_one_saved_whole_clip_keyword(self):
        imported = "harbor, <boat>"
        replacement = "coast <wide>"
        self.invoke("tag", "add", self.ids[0], "--in", 1, "--out", 2, "--tag", "range only")
        with library.connect(self.home) as db:
            changes = []
            for item in library.records(self.db, db):
                data = item["data"]
                ranges = [
                    {**entry, "keywords": [*entry["keywords"], imported]}
                    for entry in data["ranges"]
                ]
                changes.append((item, {**data, "keywords": [imported, "wide"], "ranges": ranges}))
            library.save(self.db, self.home, db, changes, "tags import")
        before = self.invoke("find")["items"]
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && video.error")
        button = page.get_by_role("button", name="Correct keyword " + imported, exact=True)
        dialog = page.get_by_role("dialog", name="Correct saved keyword")
        confirm = page.locator("#confirm")

        self.assertEqual(page.locator("#tags span").all_text_contents(), [imported, "wide"])
        self.assertTrue(button.is_visible())
        self.assertFalse(page.get_by_role("button", name="Correct keyword range only").count())
        page.check("#checkPage")
        self.assertTrue(button.is_disabled())
        page.click("#clearChecked")
        page.fill("#notes", "unsaved note")
        button.click()
        dialog.get_by_role("button", name="Preview removal").click()
        confirm.wait_for(state="visible")
        self.assertIn("Remove " + imported, page.locator("#summary").inner_text())
        confirm.get_by_role("button", name="Cancel").click()
        self.assertEqual(self.invoke("find")["items"], before)
        self.assertEqual(page.input_value("#notes"), "unsaved note")

        # A different clip can finish opening while the confirmation is on screen.
        button.click()
        dialog.get_by_role("button", name="Preview removal").click()
        confirm.wait_for(state="visible")
        page.evaluate("() => choose(items[1])")
        page.click("#apply")
        page.locator("#status").filter(has_text="Nothing was corrected").wait_for()
        self.assertEqual(self.invoke("find")["items"], before)
        page.evaluate("() => choose(items[0])")
        page.fill("#notes", "unsaved note")

        button.click()
        field = dialog.get_by_role("textbox", name="Replace with")
        self.assertEqual(field.input_value(), imported)
        field.fill(replacement)
        dialog.get_by_role("button", name="Preview correction").click()
        confirm.wait_for(state="visible")
        summary = page.locator("#summary").inner_text()
        for content in (before[0]["path"], "Keywords after this change", replacement, "Unsaved"):
            self.assertIn(content, summary)
        self.assertEqual(self.invoke("find")["items"], before)
        page.click("#apply")
        page.wait_for_function("word => active.data.keywords.includes(word)", arg=replacement)
        after, other = self.invoke("find")["items"]
        self.assertEqual(after["data"], {**before[0]["data"], "keywords": [replacement, "wide"]})
        self.assertEqual(other, before[1])

        page.click("#undo")
        page.wait_for_function("word => active.data.keywords.includes(word)", arg=imported)
        self.assertEqual(self.invoke("find")["items"][0]["data"], before[0]["data"])
        self.root.rename(self.home.parent / "offline")
        page.evaluate("() => search()")
        self.assertEqual(page.locator("#tags span").all_text_contents(), [imported, "wide"])
        self.assertFalse(button.is_visible())

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_offers_no_undo_for_an_edit_without_a_change(self):
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && video.error")
        paths = page.evaluate("() => items.map(i => i.path)")
        # The fixture has no decodable video, and that message can hide the one after a save.
        page.evaluate(
            """() => { const show = notice; window.said = [];
                notice = text => { said.push(text); show(text); }; }"""
        )

        def edit(button="#preview", **fields):
            page.evaluate("() => { $('mergePanel').open = true; said.length = 0; }")
            for field, text in fields.items():
                page.fill("#" + field, text)
            # Wait until the page has handled the answer.
            page.evaluate(
                """async id => await (id === "#merge" ? $("merge").onclick()
                    : $("editor").onsubmit(new Event("submit")))""",
                button,
            )
            return page.locator("#confirm").is_visible()

        def save():
            page.evaluate("() => { said.length = 0; }")
            page.locator("#apply").evaluate("button => button.onclick()")
            return page.evaluate("() => said.filter(text => text?.startsWith('Saved'))")

        def saved():
            rows = {i["path"]: i for i in self.invoke("find")["items"]}
            return [(rows[path]["revision"], rows[path]["data"]["keywords"]) for path in paths]

        same = "Nothing to change. The clips already have these values."
        # Without an earlier edit there is nothing to undo.
        self.assertFalse(edit(notes=""))
        page.select_option("#rating", "0")
        self.assertFalse(edit())
        self.assertIn(same, page.evaluate("() => said"))
        self.assertTrue(page.locator("#undo").is_disabled())
        page.select_option("#rating", "")

        self.assertTrue(edit(keywords="harbor"))
        self.assertEqual(save(), ["Saved changes to 1 clip."])
        first = page.evaluate("() => lastBatch")
        for button, fields in (
            ("#preview", {"keywords": "harbor"}),
            ("#merge", {"oldKeyword": "harbor", "newKeyword": "harbor"}),
        ):
            with self.subTest(button):
                self.assertFalse(edit(button, **fields))
                self.assertIn(same, page.evaluate("() => said"))
                self.assertEqual(page.evaluate("() => lastBatch"), first)
        # The answer to a save can have no batch too. Then the page keeps the last undo.
        self.assertTrue(edit(keywords="coast"))
        nothing = {"files": 1, "changed": 0, "batch": None, "applied": False, "items": []}

        def answer(route):
            if route.request.post_data_json["action"] == "apply":
                route.fulfill(json=nothing)
            else:
                route.continue_()

        page.route("**/api/library", answer)
        self.assertEqual(save(), [])
        self.assertIn(same, page.evaluate("() => said"))
        self.assertEqual(page.evaluate("() => lastBatch"), first)
        page.unroute("**/api/library")
        page.evaluate("() => { $('keywords').value = ''; }")

        # Of two clips, only one changes.
        page.check("#checkPage")
        self.assertTrue(edit(keywords="harbor"))
        self.assertEqual(
            page.locator("#summary p").all_inner_texts(),
            ["Clips that have these values already and stay as they are: 1 of 2."],
        )
        self.assertEqual(page.locator("#summary div").count(), 2)
        self.assertEqual(save(), ["Saved changes to 1 clip."])
        self.assertEqual(saved(), [(1, ["harbor"]), (1, ["harbor"])])
        page.locator("#undo").evaluate("button => button.onclick()")
        self.assertEqual(saved(), [(1, ["harbor"]), (2, [])])

        # The preview of a merge names only the clip that changes.
        with library.connect(self.home) as db:
            for item in library.records(self.db, db):
                if item["path"] == paths[1]:
                    change = item, {**item["data"], "keywords": ["Harbor"]}
                    library.save(self.db, self.home, db, [change], "manual")
        page.evaluate("async () => { await search(); }")
        page.check("#checkPage")
        self.assertTrue(edit("#merge", oldKeyword="harbor", newKeyword="harbor"))
        self.assertEqual(page.locator("#summary div").all_inner_texts(), [paths[1]])
        page.click("#cancel")
        self.assertEqual(errors, [])

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_review_keeps_the_undo_of_a_real_choice(self):
        self.row.update(reasons=["Repeated picture"], project="", tags=[], score=60, visual_bytes=0)
        self.row.update(components={}, audio_regions=[], audio_seconds={}, quiet_ranges=[])
        self.session = Session(self.db, self.home, self.result)
        self.launch()
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => active?.cards.length")

        def choose(button):
            page.click(button)
            page.locator("#clipConfirm").evaluate("button => button.onclick()")

        def revisions():
            rows = self.invoke("find")["items"]
            return sorted((i["revision"], i["data"]["choice"]) for i in rows)

        choose("#keepClip")
        self.assertFalse(page.locator("#notice").is_visible())
        first = page.evaluate("() => lastClip")
        choose("#keepClip")
        page.locator("#notice").filter(has_text="The clip already has this choice.").wait_for()
        self.assertEqual(page.evaluate("() => lastClip"), first)
        self.assertEqual(revisions(), [(0, "undecided"), (1, "keep")])
        page.locator("#undoClip").evaluate("button => button.onclick()")
        self.assertTrue(page.locator("#undoClip").is_disabled())
        self.assertEqual(revisions(), [(0, "undecided"), (2, "undecided")])

        # The window for two recordings gets the same answer if the clip has the choice already.
        nothing = {"files": 1, "changed": 0, "batch": None, "applied": False, "items": []}
        page.route("**/api/inspect", lambda route: route.fulfill(json=nothing))
        page.click("#inspect")
        page.get_by_role("button", name="Keep A").click()
        page.locator(".pairFeedback").filter(has_text="already has this choice").wait_for()
        self.assertTrue(page.get_by_role("button", name="Keep A").is_enabled())

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_marks_stay_inside_the_clip(self):
        name = self.target.name
        meta = {"duration": "6.7067", "streams": [{"codec_type": "video"}]}
        with self.db:
            self.db.execute("UPDATE clips SET metadata=? WHERE path=?", (json.dumps(meta), name))
            self.db.execute("UPDATE clips SET metadata='{}' WHERE path!=?", (name,))
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        status = page.locator("#status")

        def choose(path):
            page.locator(".clip button").filter(has_text=path).click()
            # The fixture has no decodable video. Supply the playhead after it fails to load.
            page.wait_for_function("path => active?.path === path && video.error", arg=path)
            page.evaluate(
                """() => Object.defineProperties(video, {
                    duration: {value: 6.7067, configurable: true},
                    currentTime: {value: 0, writable: true, configurable: true}
                })"""
            )
            page.evaluate("() => document.activeElement.blur()")

        def mark(key, at):
            page.evaluate("at => video.currentTime = at", at)
            page.keyboard.press(key)

        def refused(start, end, message):
            page.evaluate("() => document.querySelector('#range').open = true")
            page.fill("#start", start)
            page.fill("#end", end)
            page.evaluate("() => notice()")
            page.click("#preview")
            status.filter(has_text=message).wait_for()
            self.assertFalse(page.locator("#confirm").is_visible())

        choose(name)
        mark("i", 1.23456)
        self.assertEqual(page.input_value("#start"), "1.235")
        mark("o", 6.7067)
        self.assertEqual(page.input_value("#end"), "6.7067")
        self.assertFalse(status.is_visible() and "moved back" in status.inner_text())
        mark("o", 7.9)
        self.assertEqual(page.input_value("#end"), "6.7067")
        status.filter(has_text="The mark was moved back to that time.").wait_for()
        refused("3", "6.707", "This clip ends at 6.7067 s.")
        refused("5", "4", "Set the out point after the in point.")
        refused("5", "5", "Set the out point after the in point.")
        page.evaluate("() => document.activeElement.blur()")
        mark("i", 3)
        mark("o", 6.7067)
        page.click("#preview")
        page.locator("#confirm").wait_for()
        page.click("#apply")
        page.locator("#selects").filter(has_text="3–6.7067 s").wait_for()
        # The page shows the clip before it asks for its player, and a running request keeps the
        # catalog busy for a terminal command. This text comes after the last request.
        status.filter(has_text="Saved changes to 1 clip").wait_for()
        saved = self.invoke("find", "--search", name)["items"][0]["data"]["ranges"]
        self.assertEqual([(s["start"], s["end"]) for s in saved], [(3, 6.7067)])

        choose(self.reference.name)
        refused("1", "2", "This clip has no duration. Run a light scan.")
        # A light scan in another tab counts when the clip is opened again.
        with self.db:
            self.db.execute(
                "UPDATE clips SET metadata=? WHERE path=?", (json.dumps(meta), self.reference.name)
            )
        choose(self.reference.name)
        page.evaluate("() => document.querySelector('#range').open = true")
        page.fill("#start", "1")
        page.fill("#end", "2")
        page.click("#preview")
        page.locator("#confirm").wait_for()

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_pauses_once_at_the_selected_range_end(self):
        for start, end in ((1, 2), (3, 5)):
            self.invoke("tag", "add", self.ids[0], "--in", start, "--out", end)
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => video.error")
        # The clips have no decodable video. Supply a clock and use the actual Library controls.
        page.evaluate(
            """() => {
                let paused = true;
                Object.defineProperties(video, {
                    src: {value: video.src, writable: true},
                    readyState: {value: 2},
                    currentTime: {value: 1, writable: true},
                    paused: {get: () => paused}
                });
                video.load = () => {};
                video.play = async () => { paused = false; };
                video.pause = () => {
                    if (paused) return;
                    paused = true;
                    video.dispatchEvent(new Event('pause'));
                };
            }"""
        )

        def time_update(at, event="timeupdate"):
            return page.evaluate(
                """([at, event]) => {
                    video.currentTime = at;
                    video.dispatchEvent(new Event(event));
                    return [video.paused, video.currentTime];
                }""",
                [at, event],
            )

        option = page.get_by_role("checkbox", name="Pause at range end")
        first = page.get_by_role("button", name="1–2 s", exact=True)
        second = page.get_by_role("button", name="3–5 s", exact=True)
        self.assertTrue(option.is_visible())
        self.assertFalse(option.is_checked())
        self.assertTrue(page.evaluate("() => video.paused"))
        first.click()
        self.assertEqual(time_update(2.1), [False, 2.1])
        option.check()
        self.assertEqual(time_update(2.2), [False, 2.2])

        first.click()
        self.assertEqual(page.evaluate("() => video.currentTime"), 1)
        self.assertEqual(time_update(1.9), [False, 1.9])
        self.assertEqual(time_update(2.1), [True, 2])
        page.evaluate("() => video.play()")
        self.assertEqual(time_update(2.2), [False, 2.2])

        first.click()
        second.click()
        self.assertEqual(page.evaluate("() => video.currentTime"), 3)
        self.assertEqual(time_update(4), [False, 4])
        self.assertEqual(time_update(5.1), [True, 5])
        for cancel in (lambda: time_update(0.5, "seeking"), option.uncheck):
            option.check()
            first.click()
            cancel()
            self.assertEqual(time_update(2.1), [False, 2.1])

        option.check()
        first.click()
        page.locator(".clip button", has_text=self.clips[1]["path"]).click()
        self.assertTrue(page.evaluate("() => video.paused"))
        page.evaluate("() => video.play()")
        self.assertEqual(time_update(2.1), [False, 2.1])

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_names_a_clip_with_a_damaged_entry(self):
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.wait_for_function("() => items.length === 2 && active")
        self.assertNotIn("damaged", page.locator("#status").inner_text())
        name = self.target.name
        with self.db:
            self.db.execute("UPDATE clips SET stamp='null' WHERE path=?", (name,))
        page.reload()
        warning = f"1 clip has a damaged catalog entry: '{name}'"
        page.locator("#status").filter(has_text=warning).wait_for()
        clip = page.locator(".clip").filter(has_text=name)
        clip.filter(has_text="Scan incomplete").wait_for()
        self.assertEqual(page.locator(".clip").count(), 2)

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_archive_names_files_that_look_like_part_of_a_clip(self):
        name = self.target.name
        (self.root / "editM01 2.XML").write_bytes(b"metadata")
        (self.root / "edit.mp4.pyvidsort.json").write_bytes(b"labels")
        self.invoke("decide", self.ids[[c["path"] for c in self.clips].index(name)], "--keep")
        dest = self.home.parent / "keepers"
        dest.mkdir()
        self.session.archive_dest = archive.destination(self.db, self.home, dest)
        self.launch(library_only=True)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.locator(".clip button").filter(has_text=name).click()
        page.click("#archive")
        page.locator("#archiveList p").filter(has_text="'Test/editM01 2.XML'").wait_for()
        self.assertNotIn(".pyvidsort.", page.locator("#archiveList").inner_text())
        page.fill("#archiveText", "COPY")
        with patch("pyvidsort.flush.store", return_value=False):
            page.click("#doCopy")
            status = page.locator("#status").filter(has_text="2 of 2 files verified")
            status.filter(has_text="'Test/editM01 2.XML'").wait_for()
        status.filter(has_text="could not confirm that the destination drive").wait_for()
        self.assertEqual({p.name for p in dest.rglob("*") if p.is_file()}, {name, self.proxy.name})

    @skipUnless(sync_playwright and os.environ.get("CHROME_PATH"), "Chrome and Playwright required")
    def test_browser_plan_names_files_that_look_like_part_of_a_clip(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        (self.root / "editM01 2.XML").write_bytes(b"metadata")
        (self.root / "edit.mp4.pyvidsort.json").write_bytes(b"labels")
        (item,) = self.invoke("find", "--path", self.target.name)["items"]
        self.invoke("decide", item["id"], "--reject")
        args = ["web", "--workspace", "--volume", "Test", "--work-dir", str(self.home)]
        self.session = run(parser().parse_args(args))
        self.launch()
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(headless=True, executable_path=os.environ["CHROME_PATH"])
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(self.server.origin + "/#" + self.server.token)
        page.click("#cleanup")
        page.get_by_text("Review batch and whole-clip rejects").click()
        page.locator(".batchEntry input").first.check()
        page.get_by_role("button", name="Verify selected").click()
        note = page.locator("#basketBody .modeNote").filter(has_text="They stay in place")
        note.filter(has_text="editM01 2.XML").wait_for()
        self.assertNotIn(".pyvidsort.", note.inner_text())

    def test_refused_range_names_the_problem(self):
        select = {"start": 3, "end": 5, "name": "", "keywords": [], "notes": "", "origin": "manual"}
        data = {**library.EMPTY, "ranges": [select]}
        for duration, message in (
            (None, "has no duration. Run a light scan."),
            (4.0, "within 4.0 s"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                library.validate(data, duration)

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
