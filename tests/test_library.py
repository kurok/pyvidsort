import io
import json
import os
import unicodedata
from contextlib import redirect_stdout
from unittest import skipUnless
from unittest.mock import patch

from pyvidsort import archive, library, suggestions
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main, parser, run
from pyvidsort.review import Stale
from tests.test_web import ReviewFixture

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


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
