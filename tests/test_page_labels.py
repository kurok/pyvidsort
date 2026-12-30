"""The texts of the browser pages say what happened, and the main action is easy to see."""

import copy
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from html.parser import HTMLParser
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pyvidsort import (
    catalog,
    cleanup,
    holds,
    incomplete,
    library,
    marks,
    plans,
    priority,
    purge,
    references,
    retire,
    undo_trial,
    web,
)
from pyvidsort.commands import PLACE, Lines, shell
from pyvidsort.resources import BudgetReached
from pyvidsort.review import CleanupGuards, Session, Stale
from tests import test_plan_refusals as refusals
from tests import test_purge
from tests.test_cleanup_page import BATCH, Pages, browser_only

ONLY = "It may be the only copy."
UNCHECKED = "Whole timeline unchecked"
MATCH = "Every byte is the same."
# The mark in this name reverses the text after it, if the page does not write it out.
TRICK, SHOWN = "ab\u202egnp.mp4", "ab\\u202egnp.mp4"
# A refusal of the server: a line for each command, and a name that tries to add a line.
LINES = ["Ended marks a\\u000ab " + SHOWN + ":", "pyvidsort tag release mark-1", "The next line."]
MARKED = Lines(
    "Ended marks a\nb " + TRICK + ":", "  pyvidsort tag release mark-1", "The next line."
)
REFUSAL = web.for_page(MARKED)
ADVICE = "Check recovery history before retrying."
JPEG = b"\xff\xd8 picture \xff\xd9"
# The contrast of the text of an element with its own background, and the look of its edge.
LOOK = """e => {
  const rgb = (c) => (c.match(/[\\d.]+/g) || []).map(Number);
  const light = ([r, g, b]) => [r, g, b].map((v) => v / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const style = getComputedStyle(e), back = rgb(style.backgroundColor);
  const [a, b] = [light(rgb(style.color)), light(back)].sort((x, y) => y - x);
  return {
    filled: back.length === 3 || back[3] === 1, contrast: (a + 0.05) / (b + 0.05),
    background: style.backgroundColor, opacity: Number(style.opacity),
    outline: style.outlineStyle === "none" ? 0 : parseFloat(style.outlineWidth),
  };
}"""


class Labels(Pages):
    def measured(self):
        """Give each clip a duration, as a light scan does. The files hold no real video."""
        streams = [{"codec_type": "video", "codec_name": "h264", "width": 160, "height": 96}]
        meta = json.dumps({"duration": "4", "streams": streams})
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE clips SET metadata=?", (meta,))

    def listen(self, page, answer=True):
        """Answer each question of the browser and keep its text."""
        self.questions = []

        def reply(dialog):
            self.questions.append(dialog.message)
            dialog.accept() if answer else dialog.dismiss()

        page.on("dialog", reply)
        return page

    def choices(self):
        rows = self.report("find", "--volume", "Test")["items"]
        return {i["path"]: i["data"]["choice"] for i in rows}

    def button(self, name, within):
        return within.get_by_role("button", name=name, exact=True)

    def says(self, page, *words):
        """Wait for the answer of the comparison and return it."""
        answer = page.locator(".pairFeedback")
        for word in words:
            answer.filter(has_text=word).wait_for()
        return answer.inner_text()

    def refuse(self, page, path, *actions, error=REFUSAL):
        """Answer these actions with a refusal that has several lines."""

        def reply(route):
            if actions and (route.request.post_data_json or {}).get("action") not in actions:
                return route.fallback()
            route.fulfill(status=409, json={"error": error})

        page.route(path, reply)

    def assert_lines(self, place, *lines):
        place.filter(has_text=lines[-1]).wait_for()
        self.assertEqual([x.strip() for x in place.inner_text().split("\n")], list(lines))

    def visible(self, page, selector="body"):
        self.assertEqual(self.problems, [])
        return page.locator(selector).inner_text()


class ClipLabels(Labels, unittest.TestCase):
    setUp, clips, reject, hold = (
        getattr(refusals.RejectedClips, name) for name in ("setUp", "clips", "reject", "hold")
    )

    def wait_players(self, page):
        """Wait until both players gave up. A preview that is still made can delay a check."""
        failed = page.locator(".pairPane span").filter(has_text="Playback failed")
        failed.nth(1).wait_for()

    def compare_exact(self, *, kind=None):
        """Compare the two files of an exact copy, from the row of the storage queue."""
        page = self.listen(self.open(path="/storage"))
        if kind:

            def other_kind(route):
                reply = route.fetch()
                data = reply.json()
                for row in data.get("queue", []):
                    row["kind"] = kind
                route.fulfill(response=reply, json=data)

            page.route("**/api/library", other_kind)
        self.button("Build queue", page).click()
        page.locator(".storageRow button").first.click()
        self.panes = page.locator(".pairPane")
        self.panes.last.wait_for()
        self.wait_players(page)
        self.names = [h.inner_text()[4:] for h in self.panes.locator("h3").all()]
        return page

    def compare_checked(self, *paths):
        """Compare two checked clips of the library. Nothing compared their bytes yet."""
        page = self.listen(self.open(path="/library"))
        for path in paths:
            page.get_by_label("Select " + path, exact=True).check()
        page.click("#pair")
        self.panes = page.locator(".pairPane")
        self.panes.last.wait_for()
        self.wait_players(page)
        return page

    @browser_only
    def test_answer_names_the_choice(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        a, b = self.panes.first, self.panes.last
        # On a phone the two clips do not fit. The answer stays in view beside the button.
        page.set_viewport_size({"width": 375, "height": 700})
        self.button("Keep A", a).click()
        self.says(page, "A is saved as Keep.", "B is unchanged.")
        answer = page.locator(".pairFeedback").bounding_box()
        self.assertLessEqual(answer["y"] + answer["height"], 700)
        self.button("Undo clip choice", page).click()
        self.says(page, "Undone. A is Undecided again.")
        for name, choice, words in (
            ("Later", "later", "until you decide"),
            ("Keep B", "keep", "leaves it alone"),
        ):
            self.button(name, b).click()
            text = self.says(page, "B is saved as " + name.split()[0] + ".")
            self.assertIn(words, text)
            self.assertIn("A is unchanged.", text)
            self.assertNotIn("Protected", text)
            self.assertEqual(self.choices()[self.names[1]], choice)
            self.button("Undo clip choice", page).click()
            self.says(page, "Undone. B is Undecided again.")
            self.assertEqual(self.choices()[self.names[1]], "undecided")
        self.button("Reject", b).click()
        self.says(page, "B is saved as Reject. No file moved. Cleanup is a separate step.")
        self.assertIn("Reject", b.locator("small").all_inner_texts())
        self.button("Protect", a).click()
        text = self.says(page, "A is saved as Protected.", "B is unchanged.")
        self.assertIn("only the terminal can end the protection", text)
        self.assertEqual(list(map(self.choices().get, self.names)), ["protected", "reject"])
        self.assertTrue(self.button("Later", a).is_disabled())

    @browser_only
    def test_preview_of_a_keep_names_the_reason_that_it_clears(self):
        self.clips("a.mp4")
        uid = self.report("find", "--search", "a.mp4")["items"][0]["id"]
        self.report("decide", uid, "--later", "--reason", "loud wind")
        page = self.open(path="/library")
        page.get_by_role("button", name="a.mp4", exact=False).first.click()
        page.wait_for_function("() => active?.data.reason === 'loud wind'")
        page.evaluate("() => { document.querySelector('#keeper').checked = true; }")
        page.evaluate("() => document.querySelector('#editor').requestSubmit()")
        page.locator("#confirm").wait_for(state="visible")
        self.assertIn(
            "Clear the reason of the earlier choice · loud wind",
            page.locator("#summary").inner_text(),
        )

    @browser_only
    def test_verified_pair_has_no_unchecked_part_and_no_only_copy(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        for pane, other in zip(self.panes.all(), "BA"):
            text = pane.inner_text()
            self.assertIn(f"Verified copy of {other}. Every byte is the same.", text)
            self.assertNotIn("nchecked", text)
        sent = []
        page.on("request", lambda request: sent.append(request.post_data_json or {}))
        self.button("Reject", self.panes.last).click()
        self.says(page, "B is saved as Reject.")
        (question,) = self.questions
        self.assertNotIn("only copy", question)
        self.assertIn("It has a verified copy: " + self.names[0] + ".", question)
        self.assertIn("No file moves now.", question)
        # The page does not vouch for the copy. The server reads both files again.
        (body,) = [b for b in sent if b.get("action") == "choice"]
        self.assertIs(body["unique"], False)

        # The last copy that is not rejected must stay, and the question says so.
        self.button("Reject", self.panes.first).click()
        self.says(page, "Not saved. No other copy of this clip is left that is not rejected.")
        self.assertIn(self.names[1] + " is rejected too. One of them must stay.", self.questions[1])
        self.assertEqual(list(map(self.choices().get, self.names)), ["undecided", "reject"])

    @browser_only
    def test_warning_stays_without_a_verified_copy(self):
        self.clips("a.mp4", "b.mp4")
        self.measured()
        # Both pairs look the same to the page. Nobody compared the files of either one.
        for pair in (("a.mp4", "b.mp4"), ("a.mp4", "x/a.mp4")):
            page = self.compare_checked(*pair)
            self.assertEqual(self.visible(page, ".pairPanes").count(UNCHECKED), 2)
            self.assertNotIn("erified copy", self.visible(page, ".pairPanes"))
            self.button("Reject", self.panes.last).click()
            self.says(page, "B is saved as Reject.")
            self.assertIn(ONLY, self.questions[0])
            self.button("Undo clip choice", page).click()
            self.says(page, "Undone.")
            page.close()

    @browser_only
    def test_only_an_exact_row_counts_as_verified(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact(kind="version")
        self.assertEqual(self.visible(page, ".pairPanes").count(UNCHECKED), 2)
        self.button("Reject", self.panes.last).click()
        self.says(page, "B is saved as Reject.")
        self.assertIn(ONLY, self.questions[0])
        # Without the ID of a version there is no pair, also if both are missing.
        found = page.evaluate(
            """() => [[undefined, undefined], ["a", undefined], ["a"]].map((ids) => {
            fullMatches.add(ids);
            return fullMatches.has([{clip: ids[0]}, {clip: ids[1]}]); })"""
        )
        self.assertEqual(found, [False, False, False])

    @browser_only
    def test_comparison_on_the_page_decides_about_the_warning(self):
        self.clips("a.mp4", "b.mp4")
        self.measured()
        page = self.compare_checked("a.mp4", "b.mp4")
        self.button("Verify bytes", page).click()
        self.says(page, "The files differ. They are not exact copies.")
        self.assertEqual(self.visible(page, ".pairPanes").count(UNCHECKED), 2)
        self.button("Reject", self.panes.last).click()
        self.says(page, "B is saved as Reject.")
        self.assertIn(ONLY, self.questions[-1])
        page.close()

        page = self.compare_checked("a.mp4", "x/a.mp4")
        self.button("Verify bytes", page).click()
        self.says(page, "Every byte is the same. A and B are verified copies. No file moved.")
        self.assertNotIn(UNCHECKED, self.visible(page, ".pairPanes"))
        self.assertIn("Verified copy of A.", self.panes.last.inner_text())
        self.button("Reject", self.panes.last).click()
        self.says(page, "B is saved as Reject.")
        self.assertNotIn(ONLY, self.questions[-1])

    @browser_only
    def test_copy_that_is_gone_brings_the_warning_back(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        copy = self.root / self.names[0]
        saved = copy.read_bytes()
        copy.write_bytes(saved[::-1])
        self.button("Reject", self.panes.last).click()
        page.wait_for_function("() => !document.querySelector('.pairPane .observed')")
        self.assertNotIn("saved as", self.says(page, ""))
        self.assertEqual(self.choices()[self.names[1]], "undecided")
        self.assertEqual(self.visible(page, ".pairPanes").count(UNCHECKED), 2)
        self.button("Reject", self.panes.last).click()
        page.wait_for_function("() => document.querySelector('.pairFeedback').textContent")
        self.assertIn(ONLY, self.questions[1])

    def refuse_once(self, page, action):
        """Answer one request as the server does for a file that changed."""
        refused = []

        def reply(route):
            if refused or route.request.post_data_json["action"] != action:
                return route.continue_()
            refused.append(action)
            route.fulfill(status=409, json={"error": "Clip changed."})

        page.route("**/api/library", reply)

    def wait_unchecked(self, page):
        """Wait until neither side claims a verified copy."""
        page.wait_for_function("() => !document.querySelector('.pairPane .observed')")
        text = self.visible(page, ".pairPanes")
        self.assertEqual(text.count(UNCHECKED), 2)
        self.assertNotIn(MATCH, text)

    def asks_the_warning(self, page, name="Reject"):
        """Choose Reject. The question must not name a copy."""
        before = len(self.questions)
        self.button(name, self.panes.last).click()
        page.wait_for_function("() => document.querySelector('.pairFeedback').textContent")
        self.assertIn(ONLY, self.questions[before])
        self.assertNotIn("verified copy", self.questions[before])

    @browser_only
    def test_failed_check_takes_the_statement_back(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        self.assertIn(MATCH, self.panes.last.inner_text())
        (self.root / self.names[0]).unlink()
        self.button("Verify bytes", page).click()
        self.wait_unchecked(page)
        self.assertNotIn(MATCH, self.says(page, "changed"))
        self.asks_the_warning(page)

    @browser_only
    def test_running_check_does_not_keep_the_old_statement(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        held = []

        def hold(route):
            if route.request.post_data_json["action"] == "verify":
                return held.append(route)
            route.continue_()

        page.route("**/api/library", hold)
        self.button("Verify bytes", page).click()
        self.says(page, "Comparing every byte")
        self.wait_unchecked(page)
        held[0].continue_()
        self.says(page, MATCH)
        self.assertEqual(self.visible(page, ".pairPanes").count(MATCH), 2)

    @browser_only
    def test_difference_takes_the_statement_back(self):
        self.clips("a.mp4")
        self.measured()
        for answer, words in (
            ({"identical": False, "read": 9}, "The files differ."),
            ({"identical": True, "read": 9, "same_file": True}, "Both names belong to one file."),
        ):
            page = self.compare_exact()

            def other(route, *, answer=answer):
                if route.request.post_data_json["action"] == "verify":
                    return route.fulfill(json=answer)
                route.continue_()

            page.route("**/api/library", other)
            self.button("Verify bytes", page).click()
            self.says(page, words)
            self.wait_unchecked(page)
            page.close()

    @browser_only
    def test_reopened_row_does_not_bring_a_statement_back(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        self.refuse_once(page, "choice")
        self.button("Reject", self.panes.last).click()
        self.wait_unchecked(page)
        self.button("Close", page.locator(".pairReview")).click()
        page.locator(".storageRow button").first.click()
        self.panes.last.wait_for()
        self.wait_unchecked(page)
        self.button("Close", page.locator(".pairReview")).click()
        # A new queue reads both files again, so it can say it again.
        self.button("Rebuild queue", page).click()
        page.locator(".storageRow button").first.click()
        self.panes.last.filter(has_text=MATCH).wait_for()

    @browser_only
    def test_row_that_does_not_open_is_forgotten(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        self.button("Close", page.locator(".pairReview")).click()
        self.refuse_once(page, "pair")
        compare = page.locator(".storageRow button").first
        compare.click()
        page.wait_for_function("() => !fullMatches.pairs.size")
        self.assertEqual(page.locator(".pairPane").count(), 0)
        compare.click()
        self.panes.last.wait_for()
        self.wait_unchecked(page)

    @browser_only
    def test_failed_rebuild_forgets_the_old_queue(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        self.button("Close", page.locator(".pairReview")).click()
        self.assertEqual(page.evaluate("fullMatches.pairs.size"), 1)
        held = []

        def hold(route):
            if route.request.post_data_json["action"] == "storage":
                return held.append(route)
            route.continue_()

        page.route("**/api/library", hold)
        self.button("Rebuild queue", page).click()
        page.wait_for_function("() => !fullMatches.pairs.size")
        held[0].abort()

    @browser_only
    def test_stopped_server_takes_the_statement_back(self):
        self.clips("a.mp4")
        self.measured()
        for name in ("Later", "Keep B", "Protect"):
            page = self.compare_exact()
            page.route("**/api/library", lambda route: route.abort())
            self.button(name, self.panes.last).click()
            self.wait_unchecked(page)
            self.asks_the_warning(page)
            page.close()

    @browser_only
    def test_player_that_fails_asks_if_the_file_is_there(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        # These files hold no real video. That alone says nothing about the copy.
        page.wait_for_load_state("networkidle")
        self.assertEqual(self.visible(page, ".pairPanes").count(MATCH), 2)
        (self.root / self.names[0]).unlink()
        self.button("Use original", self.panes.first).click()
        self.wait_unchecked(page)

    @browser_only
    def test_page_from_the_history_of_the_browser_forgets(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        show = "kept => dispatchEvent(new PageTransitionEvent('pageshow', {persisted: kept}))"
        page.evaluate(show, False)
        self.assertEqual(self.visible(page, ".pairPanes").count(MATCH), 2)
        page.evaluate(show, True)
        self.wait_unchecked(page)

    @browser_only
    def test_names_cannot_reverse_a_text(self):
        self.clips(TRICK)
        self.measured()
        page = self.compare_exact()
        self.assertNotIn("\u202e", self.visible(page))
        self.assertEqual(self.visible(page, ".pairPanes h3 >> nth=0")[-len(SHOWN) :], SHOWN)
        self.button("Protect", self.panes.first).click()
        self.says(page, "A is saved as Protected.")
        self.button("Undo clip choice", page).click()
        self.says(page, "Undone.")
        self.button("Reject", self.panes.last).click()
        self.says(page, "B is saved as Reject.")
        self.button("Reject", self.panes.first).click()
        self.says(page, "Not saved.")
        self.assertEqual([q.count(SHOWN) for q in self.questions], [1, 2, 2])
        self.assertNotIn("\u202e", "".join(self.questions))
        page.close()
        page = self.open(path="/library")
        page.locator(".clip").first.wait_for()
        page.fill("#notes", "Wide shot")
        page.click("#preview")
        page.locator("#summary div").filter(has_text="Wide shot").wait_for()
        self.assertEqual(page.locator("#summary div").inner_text().split("\n")[0], SHOWN)

    @browser_only
    def test_refusal_keeps_its_lines_in_the_library_and_the_comparison(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        self.refuse(page, "**/api/library", "verify", "later", "choice", "storage", "find")
        for name in ("Verify bytes", "Later"):
            within = page if name == "Verify bytes" else self.panes.last
            self.button(name, within).click()
            self.assert_lines(page.locator(".pairFeedback"), *LINES)
        self.button("Close", page.locator(".pairReview")).click()
        self.button("Rebuild queue", page).click()
        self.assert_lines(page.locator(".storageFeedback"), *LINES)
        page.unroute("**/api/library")

        build = priority.run

        def notes(*args):
            errors = [{"path": "x\ny", "error": MARKED}]
            return {**build(*args), "warnings": [MARKED], "errors": errors}

        with patch.object(priority, "run", notes):
            self.button("Retry", page).click()
            page.locator(".storageNotes li").nth(1).wait_for(state="attached")
        for summary in page.locator(".storageNotes:not([open]) summary").all():
            summary.click()
        items = page.locator(".storageNotes li")
        self.assert_lines(items.nth(0), "x\\u000ay · " + LINES[0], *LINES[1:])
        self.assert_lines(items.nth(1), *LINES)
        self.refuse(page, "**/api/library", "find")
        page.evaluate("() => search()")
        page.evaluate("() => document.querySelector('.storageReview').close()")
        self.assert_lines(page.locator("#status"), *LINES)
        # Nobody marked the lines of this message, so its line break can be one of a name.
        self.refuse(page, "**/api/library", "find", error="A\nBusy.")
        page.evaluate("() => search()")
        self.assert_lines(page.locator("#status"), "A\\u000aBusy.")
        page.evaluate("(text) => playbackNote(text)", REFUSAL)
        self.assert_lines(page.locator("#playback"), *LINES)
        # A name that the page adds itself has no line break of its own.
        found = page.evaluate("showMessage(document.createElement('p'), 'a\\u202eb').textContent")
        self.assertEqual(found, "a\\u202eb")

    @browser_only
    def test_parts_of_the_library_page_keep_the_lines(self):
        self.clips("a.mp4")
        page = self.open(path="/library")
        page.locator(".clip").first.wait_for()
        self.refuse(page, "**/api/library", "reference", "evidence", "origins")
        page.evaluate("() => showReference()")
        self.assert_lines(page.locator("#referenceState"), *LINES)
        page.evaluate(
            "() => { $('keywordSources').hidden = false; $('keywordSources').open = true; }"
        )
        self.assert_lines(page.locator("#origins li"), *LINES)
        answers = {
            "archive": {"errors": [{"error": REFUSAL}, {"error": "Second."}]},
            "copy": {
                "verified": 1,
                "files": 2,
                "errors": [{"error": REFUSAL}],
                "warnings": ["W."],
                "unconfirmed": None,
                "manifest": "m.json",
            },
        }
        page.route(
            "**/api/library",
            lambda route: (
                route.fulfill(json=answers[action])
                if (action := route.request.post_data_json["action"]) in answers
                else route.fallback()
            ),
        )
        page.evaluate("() => $('archive').onclick()")
        self.assert_lines(page.locator("#status"), *LINES, "Second.")
        page.evaluate("() => $('doCopy').onclick()")
        lines = ["1 of 2 files verified", *LINES, "W.", "Manifest m.json"]
        self.assert_lines(page.locator("#status"), *lines)
        # One line stays one line.
        answers["copy"].update(errors=[])
        page.evaluate("() => $('doCopy').onclick()")
        self.assert_lines(page.locator("#status"), "1 of 2 files verified · W. · Manifest m.json")

    @browser_only
    def test_refusal_keeps_its_lines_on_the_workspace_and_cleanup_pages(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        page = self.open("--allow-cleanup", path="/")
        page.locator("#files").filter(has_text="4 clips").wait_for()
        self.refuse(page, "**/api/workspace")
        page.evaluate("() => refresh()")
        self.assert_lines(page.locator("#error"), *LINES)
        page.close()
        page = self.show("/cleanup")
        self.button(BATCH, page).wait_for()
        notice = page.locator("#planNotice")
        self.refuse(page, "**/api/batch", "preview", "apply")
        page.evaluate("() => browseBatch({action: 'preview', ids: []})")
        self.assert_lines(notice, *LINES)
        page.evaluate("() => commitBatch({action: 'apply', revision: 'x'})")
        self.assert_lines(notice, *LINES, ADVICE)
        # A single line can end with a command too. The advice must not become part of it.
        page.unroute("**/api/batch")
        for error in ("Run: pyvidsort plan", "Busy."):
            self.refuse(page, "**/api/batch", "apply", error=error)
            page.evaluate("() => commitBatch({action: 'apply', revision: 'x'})")
            wanted = [error, ADVICE] if "pyvidsort" in error else [error + " " + ADVICE]
            self.assert_lines(notice, *wanted)
        errors = [{"path": TRICK, "error": REFUSAL}, {"path": "b.mp4", "error": "Changed."}]
        errors[1]["path"] = "b\nc.mp4"
        done = {"entries": [1], "free_bytes": 1024, "errors": errors}
        page.route("**/api/batch", lambda route: route.fulfill(json=done))
        page.evaluate("() => commitBatch({action: 'apply', revision: 'x'})")
        lines = ["1 quarantined. 1 KiB free.", SHOWN + " · " + LINES[0], *LINES[1:]]
        lines.append("b\\u000ac.mp4 · Changed.")
        self.assert_lines(notice, *lines)
        last = "Check recovery history. Rescan before using changed files."
        self.assert_lines(page.locator("#notice"), *lines, last)

        def blocked(route):
            data = route.fetch().json()
            data.update(trouble=[REFUSAL])
            data["rejected"].update(blocked_files=1, blocked=[{"path": TRICK, "blocked": REFUSAL}])
            route.fulfill(json=data)

        page.route("**/api/cleanup", blocked)
        page.evaluate("() => previewPlan()")
        rows = page.locator(".planList li")
        self.assert_lines(rows, SHOWN + " · " + LINES[0], *LINES[1:])
        self.assert_lines(page.locator("#basketBody .modeNote").first, *LINES)
        page.unroute("**/api/batch")

        def rows_blocked(route):
            data = route.fetch().json()
            for row in data["rows"]:
                row.update(path=TRICK, blocked=REFUSAL)
            route.fulfill(json=data)

        page.route("**/api/batch", rows_blocked)
        self.button(BATCH, page).click()
        row = page.locator(".batchEntry span").first
        row.wait_for()
        self.assertRegex(row.inner_text().split("\n")[0], rf"^{re.escape(SHOWN)} · \d+ B · Ended")
        self.assertEqual(row.inner_text().count("\n"), 2)

    @browser_only
    def test_damaged_labels_have_a_word_like_the_other_states(self):
        self.clips("a.mp4")
        page = self.open(path="/library")
        page.locator(".clip").first.wait_for()

        def damaged(route):
            data = route.fetch().json()
            for item in data.get("items", []):
                item["data"]["choice"] = "unknown"
            route.fulfill(json=data)

        page.route("**/api/library", damaged)
        page.evaluate("() => search()")
        page.locator("#state").filter(has_text="Unknown").wait_for()
        self.assertIn("· Unknown", page.locator(".clip small").first.inner_text())
        self.assertNotIn("unknown", self.visible(page))

    @browser_only
    def test_single_clip_is_named_in_the_answer(self):
        self.clips("a.mp4")
        self.measured()
        page = self.listen(self.open(path="/library"))
        page.click("#openPlayer")
        self.panes = page.locator(".pairPane")
        for name, word in (("Keep clip", "Keep"), ("Later", "Later"), ("Reject", "Reject")):
            self.button(name, self.panes).click()
            answer = self.says(page, f"This clip is saved as {word}. ")
            self.assertNotIn("unchanged", answer)
            self.button("Undo clip choice", page).click()
            self.says(page, "Undone. This clip is Undecided again.")
        self.assertIn(ONLY, self.questions[0])

    @browser_only
    def test_verified_and_unchecked_parts_have_their_own_colours(self):
        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        look = """(e) => {
          const text = getComputedStyle(e).color;
          let box = e;
          while (getComputedStyle(box).backgroundColor === "rgba(0, 0, 0, 0)") box = box.parentElement;
          const light = (c) => c.match(/[\\d.]+/g).slice(0, 3).map((v) => v / 255)
            .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
            .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
          const [a, b] = [light(text), light(getComputedStyle(box).backgroundColor)]
            .sort((x, y) => y - x);
          return [text, (a + 0.05) / (b + 0.05)];
        }"""
        verified, contrast = page.locator("small.observed").first.evaluate(look)
        self.assertGreater(contrast, 4.5)
        self.button("Later", self.panes.last).wait_for()
        status = self.panes.last.locator("small").last.evaluate(look)[0]
        self.assertNotEqual(verified, status)
        self.assertEqual(verified, page.locator(".pairFeedback").evaluate(look)[0])

    @browser_only
    def test_two_names_of_one_file_are_no_copies(self):
        (self.root / "one.mp4").write_bytes(b"recording")
        os.link(self.root / "one.mp4", self.root / "two.mp4")
        self.scan()
        self.measured()
        page = self.compare_checked("one.mp4", "two.mp4")
        self.button("Verify bytes", page).click()
        self.says(page, "Both names belong to one file. There is no second copy.")
        self.assertEqual(self.visible(page, ".pairPanes").count(UNCHECKED), 2)

    def test_server_reports_one_file_with_two_names(self):
        self.clips("a.mp4")
        os.link(self.root / "a.mp4", self.root / "two.mp4")
        self.scan()
        self.measured()
        ids = {i["path"]: i["id"] for i in self.report("find")["items"]}
        self.browse("web", "--volume", "Test", "--workspace")
        for other, same_file in (("two.mp4", True), ("x/a.mp4", None)):
            body = {"action": "pair", "ids": [ids["a.mp4"], ids[other]]}
            cards = self.post("/api/library", body)[1]["cards"]
            self.assertEqual([card["clip"] for card in cards], body["ids"])
            tokens = [card["id"] for card in cards]
            code, result = self.post("/api/library", {"action": "verify", "tokens": tokens})
            self.assertEqual((code, result["identical"]), (200, True))
            self.assertIs(result.get("same_file"), same_file)

    def assert_main(self, control):
        """A main action has a filled look that is readable, with a focus ring."""
        look = control.evaluate(LOOK)
        self.assertTrue(look["filled"], look)
        self.assertGreater(look["contrast"], 4.5)
        self.assertEqual(look["opacity"], 1)
        control.hover()
        over = control.evaluate(LOOK)
        self.assertTrue(over["filled"], over)
        self.assertGreater(over["contrast"], 4.5)
        control.page.keyboard.press("Shift")
        control.focus()
        self.assertGreaterEqual(control.evaluate(LOOK)["outline"], 2)
        return look["background"]

    @browser_only
    def test_main_actions_of_the_batch_look_like_buttons(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        page = self.open("--allow-cleanup")
        self.button(BATCH, page).click()
        verify = page.get_by_role("button", name="Verify selected")
        self.assertTrue(verify.is_disabled())
        off = verify.evaluate(LOOK)
        self.assertTrue(off["filled"])
        self.assertLess(off["opacity"], 0.6)
        cancel = self.button("Cancel batch", page).evaluate(LOOK)["background"]
        page.locator(".batchEntry input").first.check()
        self.assertNotEqual(self.assert_main(verify), cancel)
        verify.press("Enter")
        move = self.button("Quarantine selected", page)
        move.wait_for()
        self.assertTrue(move.is_disabled())
        self.assertIn("· 1 clip\n", self.visible(page, "#basketBody") + "\n")
        prompt = page.locator(".batchPrompt")
        prompt.locator("input").fill(prompt.locator("code").inner_text())
        self.assertNotEqual(self.assert_main(move), cancel)
        move.press("Enter")
        page.locator("#planNotice").filter(has_text="1 quarantined.").wait_for()

    def frame(self, uid, data=JPEG):
        folder = self.home / "previews"
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / references.filename(uid)
        path.write_bytes(data)
        return path

    @browser_only
    def test_saved_frame_button_needs_a_saved_frame(self):
        self.clips("a.mp4")
        ids = {i["path"]: i["id"] for i in self.report("find")["items"]}
        path = self.frame(ids["a.mp4"])
        page = self.open(path="/library")
        view = self.button("View saved frame", page)
        view.wait_for()
        page.locator(".clip button").filter(has_text="x/a.mp4").click()
        page.locator("#title").filter(has_text="x/a.mp4").wait_for()
        self.assertTrue(self.button("Save offline frame", page).is_visible())
        self.assertFalse(view.is_visible())
        # Somebody can remove a frame while the page is open.
        path.unlink()
        page.locator(".clip button").first.click()
        view.click()
        page.locator("#referenceState").filter(has_text="gone or damaged").wait_for()
        self.assertFalse(view.is_visible())
        # A frame that was just saved can be viewed at once, and after another clip was open.
        picture = page.screenshot(type="jpeg")

        def save(route):
            if route.request.post_data_json["action"] != "save-reference":
                return route.continue_()
            self.frame(ids["a.mp4"], picture)
            route.fulfill(json={"at": 1.5, "cache_bytes": 2048})

        page.route("**/api/library", save)
        page.evaluate("() => showReference(true)")
        page.locator("#still").wait_for()
        state = page.locator("#referenceState").inner_text()
        self.assertEqual(state, "Saved at 1.500 s · the picture cache uses 2 KiB")
        self.assertTrue(view.is_visible())
        page.locator(".clip button").last.click()
        page.locator(".clip button").first.click()
        view.wait_for()

    def test_only_a_plain_picture_counts_as_a_saved_frame(self):
        self.clips("a.mp4", "b.mp4", "c.mp4")
        items = self.report("find")["items"]
        self.assertEqual(references.saved(self.home, items), [])
        ids = [i["id"] for i in items]
        self.frame(ids[0])
        self.frame(ids[1]).unlink()
        (self.home / "previews" / references.filename(ids[1])).symlink_to(self.root / "a.mp4")
        (self.home / "previews" / references.filename(ids[2])).mkdir()
        self.assertEqual(references.saved(self.home, items), [ids[0]])
        self.browse("web", "--volume", "Test", "--workspace")
        code, found = self.post("/api/library", {"action": "find"})
        self.assertEqual((code, found["saved_frames"]), (200, [ids[0]]))

    def test_find_filters_saved_frame_metadata_before_limit(self):
        self.clips("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4")
        rows = self.report("find", "--search", "x/", "--save-as", "All clips")["items"]
        ids = {row["path"]: row["id"] for row in rows}
        # Even damaged JPEG data counts as a saved frame. Only the entry is checked.
        frame = self.frame(ids["x/b.mp4"], b"damaged")
        self.frame(ids["x/d.mp4"])
        (frame.parent / references.filename(ids["x/c.mp4"])).symlink_to(frame)
        os.link(frame, frame.parent / references.filename(ids["x/e.mp4"]))
        self.assertEqual(self.report("find", "--saved-frame", "present")["files"], 1)
        (frame.parent / references.filename(ids["x/e.mp4"])).unlink()
        self.frame("0" * 32)
        self.browse("web", "--volume", "Test", "--workspace")
        with patch("pyvidsort.previews.read", side_effect=AssertionError("Picture read")):
            filtered = self.report(
                "find", "--collection", "All clips", "--saved-frame", "present", "--limit", "1"
            )
            self.assertEqual(filtered["files"], 2)
            self.assertEqual([row["path"] for row in filtered["items"]], ["x/b.mp4"])
            code, missing = self.post(
                "/api/library",
                {"action": "find", "collection": "All clips", "saved_frame": "missing"},
            )
        self.assertEqual(code, 200)
        self.assertEqual(
            [row["path"] for row in missing["items"]], ["x/a.mp4", "x/c.mp4", "x/e.mp4"]
        )
        self.assertEqual(missing["files"], 3)
        self.assertEqual(missing["bytes"], sum(row["bytes"] for row in missing["items"]))
        self.assertEqual(missing["saved_frames"], [])
        with_paths = self.report("find", "--saved-frame", "present", "--references")
        self.assertNotIn("reference", with_paths["items"][0])
        self.assertIn("reference", with_paths["items"][1])
        moved = frame.parent.rename(self.home / "moved-previews")
        frame.parent.symlink_to(moved, target_is_directory=True)
        self.assertEqual(self.report("find", "--saved-frame", "present")["files"], 0)

    def test_saved_frame_filter_is_temporary(self):
        self.clips("a.mp4")
        result = self.report("find", "--saved-frame", "missing", "--save-as", "Temporary", code=2)
        self.assertIn("temporary", result["errors"][0]["error"].lower())
        self.browse("web", "--volume", "Test", "--workspace")
        for invalid in (None, True, "", "available", [], {}):
            with self.subTest(invalid=invalid):
                code, _ = self.post("/api/library", {"action": "find", "saved_frame": invalid})
                self.assertEqual(code, 400)
        code, _ = self.post(
            "/api/library", {"action": "find", "saved_frame": "missing", "save": "Temporary"}
        )
        self.assertEqual(code, 400)
        code, ordinary = self.post("/api/library", {"action": "find", "saved_frame": "any"})
        self.assertEqual((code, ordinary["collections"], ordinary["files"]), (200, [], 2))

    @browser_only
    def test_saved_frame_filter_refreshes_search_membership(self):
        self.clips("a.mp4", "b.mp4")
        ids = {row["path"]: row["id"] for row in self.report("find")["items"]}
        path = self.frame(ids["x/b.mp4"])
        page = self.open(path="/library")
        page.get_by_label("Search library").fill("x/")
        page.get_by_text("More filters", exact=True).click()
        select = page.get_by_label("Saved frame", exact=True)
        save = self.button("Save search", page)
        clips = page.locator(".clip button")
        for choice, shown in (("With saved frame", "x/b.mp4"), ("Without saved frame", "x/a.mp4")):
            select.select_option(label=choice)
            self.assertTrue(save.is_disabled())
            self.button("Find", page).click()
            page.locator('#count:text-is("1")').wait_for()
            clips.filter(has_text=shown).wait_for()
            self.assertEqual(clips.count(), 1)
        path.unlink()
        self.assertEqual(clips.count(), 1)
        self.button("Find", page).click()
        clips.filter(has_text="x/b.mp4").wait_for()
        self.assertEqual(clips.count(), 2)
        select.select_option(label="Any")
        self.assertTrue(save.is_enabled())
        self.assertEqual(self.problems, [])

    @browser_only
    def test_suggestion_shows_the_file_and_the_action_on_two_lines(self):
        self.clips("a.mp4")
        page = self.open(path="/library")
        page.locator(".clip").first.wait_for()
        plan = {"ticket": "t", "proposals": [{"label": "sea", "resolution": "sea"}]}
        page.route("**/api/library", lambda route: route.fulfill(json=plan))
        page.evaluate(
            """() => showProposals(active, [{id: 1, label: "sea", category: "place",
            evidence: {model: "m", prompt: "p", digest: "d", moments: []}}])"""
        )
        for name, action in (("Accept", "Add keyword sea"), ("Dismiss", "Dismiss sea")):
            self.button(name, page.locator(".proposal")).click()
            summary = page.locator("#summary div").filter(has_text=action)
            summary.wait_for()
            self.assertEqual(summary.inner_text(), "a.mp4\n" + action)
            page.click("#cancel")
        plan["proposals"] = [{"path": "a\nb.mp4", "evidence": None}]
        page.evaluate(
            """() => { active.pending = [{ id: 1, label: "sea" }]; selected.add(active.id);
            groupReview(); return $("dismissGroup").onclick(); }"""
        )
        row = page.locator("#summary div")
        self.assertEqual(row.inner_text(), "a\\u000ab.mp4\nDamaged suggestion")

    @browser_only
    def test_one_clip_is_singular(self):
        self.clips("a.mp4")
        self.measured()
        uid = {i["path"]: i["id"] for i in self.report("find")["items"]}["a.mp4"]
        self.terminal("tag", "add", uid, "--tag", "sea", "--in", 1, "--out", 2)
        page = self.open(path="/library")
        row = page.locator(".clip").first.locator("small").first
        self.assertIn(" · 1 saved range", row.inner_text())
        self.assertNotIn("1 saved ranges", row.inner_text())
        page.get_by_label("Select x/a.mp4", exact=True).check()
        self.assertEqual(page.locator("#editHeading").inner_text(), "Edit 1 checked clip")
        page.fill("#notes", "Wide shot")
        page.click("#preview")
        page.click("#apply")
        page.locator("#status").filter(has_text="Saved changes to 1 clip.").wait_for()
        page.locator("#checkPage").check()
        self.assertEqual(page.locator("#editHeading").inner_text(), "Edit 2 checked clips")

    @browser_only
    def test_one_function_formats_every_size(self):
        names = ("a.mp4", "x/a.mp4")
        for name in names:
            (self.root / name).write_bytes(b"recording" * 70966)
        self.scan()
        self.measured()
        self.terminal("decide", self.report("find")["items"][1]["id"], "--reject")
        size = "623.7 KiB"
        page = self.open(path="/library")
        page.locator("#facts").filter(has_text=size).wait_for()
        page.select_option("#sort", "largest")
        page.locator(".clip small").first.filter(has_text=size).wait_for()
        page.locator("#checkPage").check()
        self.assertEqual(page.locator("#checkedCount").inner_text(), "2 checked · 1.218 MiB")
        page.click("#pair")
        page.locator(".pairPane").nth(1).wait_for()
        for pane in page.locator(".pairPane").all():
            self.assertIn(size, pane.inner_text())
        page.close()
        page = self.compare_exact()
        self.assertIn(size, self.panes.last.inner_text())
        self.button("Close", page.locator(".pairReview")).click()
        self.assertEqual(self.visible(page, ".storageRow").count(size), 2)
        page.goto(self.server.origin + "/")
        page.locator("#footage").filter(has_text="1.218 MiB").wait_for()
        page = self.open("--allow-cleanup")
        self.assertEqual(self.tiles(page)["Rejected clips"][1], size + " · not in quarantine yet")
        self.button(BATCH, page).click()
        page.locator(".batchEntry").filter(has_text=size).wait_for()

    @browser_only
    def test_sizes_and_counts(self):
        self.clips("a.mp4")
        for path in ("/", "/library", "/cleanup"):
            page = self.open(path=path) if path == "/" else self.show(path)
            page.wait_for_function("() => window.formatSize")
            sizes = {
                0: "0 B",
                1: "1 B",
                1023: "1,023 B",
                1024: "1 KiB",
                638694: "623.7 KiB",
                (1 << 20) - 1: "1 MiB",
                5 * 10**9: "4.657 GiB",
                1 << 40: "1 TiB",
                (1 << 60) + 1: "1,024 PiB",
            }
            values = page.evaluate("all => all.map(formatSize)", list(sizes))
            self.assertEqual(dict(zip(sizes, values)), sizes)
            counts = page.evaluate("() => [0, 1, 2, 1000].map((n) => amount(n, 'clip'))")
            self.assertEqual(counts, ["0 clips", "1 clip", "2 clips", "1,000 clips"])

    @browser_only
    def test_playback_problem_keeps_the_answer_of_a_save(self):
        self.clips("a.mp4")
        self.measured()
        page = self.open(path="/library")
        # These files hold no video, so the player always fails.
        page.locator("#playback").filter(has_text="Choose Inspect clip").wait_for()
        self.assertFalse(page.locator("#status").is_visible())
        page.on("dialog", lambda dialog: dialog.accept("Best"))
        page.evaluate("() => { $('playback').textContent = ''; }")
        page.click("#save")
        page.locator("#playback").filter(has_text="cannot play the original").wait_for()
        self.assertIn("Collection filters saved.", self.visible(page, "#status"))
        # An edit is saved even if the clip does not open again after it.
        page.fill("#keywords", "sea")
        page.click("#preview")
        page.locator("#confirm[open]").wait_for()

        def refuse_open(route):
            if route.request.post_data_json["action"] == "open":
                return route.fulfill(status=409, json={"error": "Connect the drive."})
            return route.fallback()

        page.route("**/api/library", refuse_open)
        page.click("#apply")
        page.locator("#playback").filter(has_text="Connect the drive.").wait_for()
        page.locator("#status").filter(has_text="Saved changes to 1 clip.").wait_for()
        # The storage review and the tagging trial need to know that the clip is not open.
        self.assertFalse(page.evaluate("async () => await search()"))
        page.unroute("**/api/library", refuse_open)
        # The clip on top can change on the drive. The collection is saved in any case.
        (self.root / "a.mp4").write_bytes(b"another take")
        page.evaluate("async () => { notice(); await search('Second'); }")
        self.assertIn("Collection filters saved.", self.visible(page, "#status"))
        self.assertIn("changed", self.visible(page, "#playback"))

    @browser_only
    def test_message_stays_in_view_on_a_phone(self):
        self.clips(*[f"{n}.mp4" for n in range(8)])
        for path, name in (("/library", "#status"), ("/cleanup", "#notice")):
            page = self.open(path=path) if path == "/library" else self.show(path)
            page.set_viewport_size({"width": 375, "height": 700})
            page.wait_for_function("name => document.querySelector(name)", arg=name)
            page.evaluate(
                """name => {
                document.querySelector("dialog[open]")?.close();
                document.querySelector(name).hidden = false;
                document.querySelector(name).textContent = "Saved. ".repeat(400);
                document.body.append(Object.assign(document.createElement("div"),
                  {style: "height: 3000px; flex: none"}));
                window.scrollTo(0, 2000); }""",
                name,
            )
            self.assertGreater(page.evaluate("() => window.scrollY"), 500)
            box = page.locator(name).bounding_box()
            self.assertGreaterEqual(box["y"], 0)
            self.assertLessEqual(box["y"] + box["height"], 350)

    @browser_only
    def test_keyboard_focus_is_not_behind_a_message(self):
        """Go through the controls with the Tab key while a message stays in view."""
        look = """([name, last]) => {
            const e = document.activeElement, box = e.getBoundingClientRect();
            const message = document.querySelector(name).getBoundingClientRect();
            const covered = Math.min(box.bottom, message.bottom) - Math.max(box.top, message.top);
            return [e.id || e.textContent.trim() || e.tagName, covered > 1, e === last]; }"""

        def walk(page, key, name, last):
            seen = []
            while not (seen and seen[-1][2]) and len(seen) < 80:
                page.keyboard.press(key)
                seen.append(page.evaluate(look, [name, last.element_handle()]))
            self.assertTrue(seen[-1][2], seen)
            self.assertGreater(len(seen), 10)
            self.assertEqual([control for control, covered, _ in seen if covered], [])

        self.clips("a.mp4")
        self.measured()
        page = self.compare_exact()
        page.set_viewport_size({"width": 375, "height": 700})
        self.button("Later", self.panes.last).click()
        self.says(page, "B is saved as Later.")
        self.button("Close", page.locator(".pairReview")).focus()
        walk(page, "Tab", ".pairFeedback", self.button("Protect", self.panes.last))
        page = self.open(path="/library")
        page.set_viewport_size({"width": 375, "height": 700})
        page.locator("#playback").filter(has_text="cannot play the original").wait_for()
        page.evaluate("() => notice('Saved changes to 1 clip.')")
        page.locator("#preview").focus()
        self.assertGreater(page.evaluate("() => window.scrollY"), 500)
        walk(page, "Shift+Tab", "#status", page.locator("#search"))

    @browser_only
    def test_history_uses_plain_words(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        runs = self.quarantine()
        self.stop_purge(runs["x/a.mp4"], removed=False)
        self.terminal("restore", "--volume", "Test", runs["x/b.mp4"], "--apply")
        page = self.open("--allow-cleanup")
        cards = page.locator("article.planCard")
        titles = {
            path: cards.filter(has_text=path).locator(".eyebrow").text_content()
            for path in ("x/a.mp4", "x/b.mp4")
        }
        self.assertEqual(titles, {"x/a.mp4": "Purge not finished", "x/b.mp4": "Restored"})
        for summary in cards.locator("summary").all():
            summary.click()
        text = self.visible(page, "#basketBody")
        for words in ("Move started", "Moved to quarantine", "Purge started", "Purge failed · "):
            self.assertIn(" · " + words, text)
        for word in ("applied", "prepared", "purging"):
            self.assertNotRegex(text, rf"(?i)\b{word}\b")

    @browser_only
    def test_every_state_of_an_entry_has_a_name(self):
        self.clips("a.mp4")
        page = self.open("--allow-cleanup")
        page.wait_for_function("() => typeof stateName === 'function'")
        names = page.evaluate(
            "all => all.map((s) => [stateName(s), eventName(s)])", list(quarantine_states())
        )
        for state, pair in zip(quarantine_states(), names):
            self.assertNotIn(state, pair)
        odd = page.evaluate("() => [null, 'constructor', 'odd'].map(stateName)")
        self.assertEqual(odd, ["Unknown state", "constructor", "odd"])

    @browser_only
    def test_only_copy_warning_before_a_move_needs_a_missing_survivor(self):
        self.clips("a.mp4")
        page = self.open("--allow-cleanup")
        self.tiles(page)
        texts = page.evaluate(
            """() => [null, "x/keep.mp4"].map((survivor) => {
            planButton("Go", {ticket: "t", path: "a.mp4", survivor}, "APPLY").onclick();
            document.getElementById("authorize").close();
            return document.getElementById("authorizeInfo").textContent; })"""
        )
        self.assertIn("The original may be your only copy.", texts[0])
        self.assertNotIn("only copy", texts[1])
        self.assertIn("An exact copy stays in place: x/keep.mp4.", texts[1])

    def test_pages_use_the_words_of_the_list(self):
        """CONTRIBUTING.md has the list. Comments and names in the code may differ."""
        allowed = {"Whole recording", "Recording date", "recorded date"}
        texts = {}
        for path in sorted(web.STATIC.iterdir()):
            source = path.read_text(encoding="utf-8")
            if path.suffix == ".html":
                reader = Texts()
                reader.feed(source)
                texts[path.name] = reader.found
            elif path.suffix == ".js":
                code = re.sub(r"^\s*//.*$", "", source, flags=re.MULTILINE)
                texts[path.name] = re.findall(r'"((?:[^"\\\n]|\\.)*)"', code)
                texts[path.name] += re.findall(r"`((?:[^`\\]|\\.)*)`", code)
                if path.name != "text.js":
                    self.assertNotRegex(code, r"1e[69]\b|/ 1024\b|\b[KMGT]B\b", path.name)
        self.assertIn("text.js", texts)
        pattern = r"(?i)\b(recordings?|footage|passages?|flagged|keepers?|selects)\b"
        for name, found in texts.items():
            for text in found:
                # A word without a space or capital can be a key of the server.
                if text in allowed or not re.search(r"[A-Z ]", text):
                    continue
                self.assertNotRegex(text, pattern, name)


def quarantine_states():
    return ("prepared", "applied", "restoring", "restored", "purging", "purged", "missing")


class Texts(HTMLParser):
    """Collect what a person can read or hear on a page."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        spoken = ("placeholder", "title", "aria-label")
        self.found += [value for name, value in attrs if name in spoken]

    def handle_data(self, data):
        self.found.append(" ".join(data.split()))


class SegmentLabels(Labels, refusals.ReviewFixture):
    """The segment review has its own buttons for the whole clip."""

    def setUp(self):
        super().setUp()
        self.row.update(reasons=["Repeated picture"], project="", tags=[], score=60)
        self.row.update(visual_bytes=0, components={}, audio_regions=[], audio_seconds={})
        self.row.update(quiet_ranges=[])

    def review(self):
        self.session = Session(self.db, self.home, self.result)
        self.launch()
        page = self.listen(self.show("/"))
        page.wait_for_function("() => active?.cards.length")
        return page

    def ask(self, page, key):
        page.click(f"#{key}Clip")
        return page.locator("#clipChoice").inner_text()

    @browser_only
    def test_each_choice_has_its_own_question_and_answer(self):
        page = self.review()
        for key, name in (("keep", "Keep"), ("later", "Later")):
            question = self.ask(page, key)
            self.assertIn("Cleanup leaves the whole clip alone", question)
            self.button("Save as " + name, page).click()
            page.locator("#saved").filter(has_text=f"edit.mp4 is saved as {name}.").wait_for()
            state = page.locator("#wholeState").inner_text()
            self.assertEqual(state, f"Whole clip · {name} · held")
            page.click("#undoClip")
            page.locator("#saved").filter(has_text="edit.mp4 is Undecided again.").wait_for()
        question = self.ask(page, "protect")
        self.assertIn("only the terminal can end the protection", question)
        page.click("#clipCancel")
        question = self.ask(page, "reject")
        self.assertIn(ONLY, question)
        self.assertIn("No file moves now.", question)
        self.button("Reject even if unique", page).click()
        page.locator("#saved").filter(has_text="edit.mp4 is saved as Reject.").wait_for()
        self.assertEqual(self.choices()["edit.mp4"], "reject")

    @browser_only
    def test_verified_copy_changes_the_question(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        page = self.review()
        self.assertIn(ONLY, self.ask(page, "reject"))
        page.click("#clipCancel")
        page.click("#inspect")
        self.assertIn("Unchecked start", self.visible(page, ".pairPanes"))
        self.button("Verify bytes", page).click()
        self.says(page, "Every byte is the same.")
        text = self.visible(page, ".pairPanes")
        self.assertNotIn("nchecked", text)
        self.assertIn("Visual match", text)
        self.button("Close", page.locator(".pairReview")).click()
        question = self.ask(page, "reject")
        self.assertNotIn("only copy", question)
        self.assertIn("It has a verified copy: master.mp4.", question)
        # The page asks with the full warning again if the server finds no copy.
        self.reference.write_bytes(b"9876543210")
        self.assertEqual(page.locator("#clipConfirm").inner_text(), "Reject clip")
        sent = []
        page.on("request", lambda request: sent.append(request.post_data_json or {}))
        page.click("#clipConfirm")
        page.locator("#notice").wait_for()
        # Nobody confirmed a possible last copy, so the page must not say so to the server.
        self.assertEqual(
            [body["unique"] for body in sent if body.get("action") == "choice"], [False]
        )
        self.assertEqual(self.choices()["edit.mp4"], "undecided")
        self.assertIn(ONLY, self.ask(page, "reject"))

    @browser_only
    def test_buttons_for_the_whole_clip_have_an_edge(self):
        page = self.review()
        for name in ("protectClip", "keepClip", "laterClip", "rejectClip"):
            self.assertTrue(page.locator("#" + name).evaluate(LOOK)["filled"], name)
        self.ask(page, "keep")
        looks = [page.locator(name).evaluate(LOOK) for name in ("#clipCancel", "#clipConfirm")]
        self.assertTrue(all(look["filled"] and look["contrast"] > 4.5 for look in looks), looks)
        self.assertNotEqual(looks[0]["background"], looks[1]["background"])

    def renamed(self, page):
        """Give the two clips misleading names in the answers of the server."""

        def rename(route):
            reply = route.fetch()
            text = json.dumps(reply.json())
            for name in ("edit.mp4", "master.mp4"):
                text = text.replace(json.dumps(name), json.dumps(name[0] + TRICK))
            route.fulfill(response=reply, body=text)

        page.route("**/api/queue", rename)
        page.reload()
        page.wait_for_function("() => active?.cards.length")

    @browser_only
    def test_names_cannot_reverse_a_text(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        page = self.review()
        self.renamed(page)
        self.assertIn("e" + SHOWN, self.ask(page, "keep"))
        self.button("Save as Keep", page).click()
        saved = page.locator("#saved")
        saved.filter(has_text=f"e{SHOWN} is saved as Keep.").wait_for()
        page.click("#undoClip")
        saved.filter(has_text=f"Undone. e{SHOWN} is Undecided again.").wait_for()
        page.click("#delete")
        self.assertIn("e" + SHOWN, page.locator("#confirmText").inner_text())
        page.click("#cancel")
        page.click("#inspect")
        self.button("Verify bytes", page).click()
        self.says(page, MATCH)
        self.button("Close", page.locator(".pairReview")).click()
        question = self.ask(page, "reject")
        self.assertIn("e" + SHOWN, question)
        self.assertIn(f"It has a verified copy: m{SHOWN}.", question)
        self.assertNotIn("\u202e", self.visible(page))

    def without_list(self, page):
        """The server answers, but the page cannot load its list again."""
        page.route("**/api/queue", lambda route: route.fulfill(status=409, json={"error": "Busy."}))

    @browser_only
    def test_answer_says_that_the_earlier_reason_is_gone(self):
        uid = self.report("find", "--search", "edit.mp4")["items"][0]["id"]
        self.report("decide", uid, "--later", "--reason", "loud wind")
        page = self.review()
        gone = "The reason of the earlier choice was removed. Undo brings it back."
        self.ask(page, "keep")
        page.click("#clipConfirm")
        page.locator("#saved").filter(has_text="edit.mp4 is saved as Keep. " + gone).wait_for()
        page.click("#undoClip")
        page.locator("#saved").filter(has_text="edit.mp4 is Later again.").wait_for()
        page.click("#inspect")
        letter = (
            "A" if page.locator(".pairPane h3").first.inner_text().endswith("edit.mp4") else "B"
        )
        self.button("Keep " + letter, page).click()
        self.assertIn(gone, self.says(page, letter + " is saved as Keep."))
        self.assertNotIn("--", self.visible(page, ".pairFeedback"))

    @browser_only
    def test_saved_choice_shows_even_if_the_list_does_not_load(self):
        page = self.review()
        self.without_list(page)
        state = page.locator("#wholeState")
        for key, name, held in (("later", "Later", " · held"), ("reject", "Reject", "")):
            self.ask(page, key)
            page.click("#clipConfirm")
            page.locator("#saved").filter(has_text=f"edit.mp4 is saved as {name}.").wait_for()
            self.assertEqual(state.inner_text(), f"Whole clip · {name}{held}")
            notice = page.locator("#notice").inner_text()
            self.assertEqual(
                notice, "The list on this page is not up to date. Reload the page. Busy."
            )
            self.assertEqual(self.choices()["edit.mp4"], key)
            page.click("#undoClip")
            page.locator("#saved").filter(has_text="edit.mp4 is Undecided again.").wait_for()
            self.assertEqual(state.inner_text(), "Whole clip · Undecided")
            self.assertEqual(self.choices()["edit.mp4"], "undecided")
        page.unroute("**/api/queue")
        self.ask(page, "keep")
        page.click("#clipConfirm")
        page.locator("#saved").filter(has_text="edit.mp4 is saved as Keep.").wait_for()
        self.assertFalse(page.locator("#notice").is_visible())

    @browser_only
    def test_choice_of_the_comparison_shows_even_if_the_list_does_not_load(self):
        page = self.review()
        self.without_list(page)
        page.click("#inspect")
        self.button("Keep B", page).click()
        self.says(page, "B is saved as Keep.")
        self.button("Close", page.locator(".pairReview")).click()
        page.locator("#notice").filter(has_text="not up to date").wait_for()
        self.assertEqual(page.locator("#wholeState").inner_text(), "Whole clip · Keep · held")

    @browser_only
    def test_open_question_closes_when_the_copy_can_be_gone(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        page = self.review()
        page.click("#inspect")
        self.button("Verify bytes", page).click()
        self.says(page, MATCH)
        self.button("Close", page.locator(".pairReview")).click()
        self.assertNotIn(ONLY, self.ask(page, "reject"))
        page.evaluate("() => fullMatches.check(active.cards[1])")
        self.assertTrue(page.locator("#clipChoice").is_visible())
        self.reference.unlink()
        page.evaluate("() => fullMatches.check(active.cards[1])")
        page.locator("#notice").filter(has_text="Nothing was saved.").wait_for()
        self.assertFalse(page.locator("#clipChoice").is_visible())
        self.assertIn(ONLY, self.ask(page, "reject"))
        self.assertEqual(self.choices()["edit.mp4"], "undecided")

    @browser_only
    def test_running_save_does_not_say_that_nothing_was_saved(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        page = self.review()
        page.click("#inspect")
        self.button("Verify bytes", page).click()
        self.says(page, MATCH)
        self.button("Close", page.locator(".pairReview")).click()
        self.ask(page, "reject")
        held = []

        def hold(route):
            if (route.request.post_data_json or {}).get("action") == "choice":
                return held.append(route)
            route.continue_()

        page.route("**/api/inspect", hold)
        page.click("#clipConfirm")
        page.wait_for_function("() => recordingBusy")
        page.evaluate("() => fullMatches.clear()")
        notice = page.locator("#notice")
        notice.filter(has_text="Wait for the answer of the server.").wait_for()
        self.assertNotIn("Nothing was saved", notice.inner_text())
        self.assertFalse(page.locator("#clipChoice").is_visible())
        held[0].continue_()
        page.locator("#saved").filter(has_text="edit.mp4 is saved as Reject.").wait_for()
        self.assertFalse(notice.is_visible())

    @browser_only
    def test_ranges_of_a_verified_pair_have_the_verified_colour(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        page = self.review()
        page.click("#inspect")
        self.assertTrue(page.evaluate("() => !!fullMatches.changed"))
        # The last match keeps its colour. The parts beside it get it with the full comparison.
        look = "(all) => all.map((e) => [e.innerText.split(' · ')[0], getComputedStyle(e).color])"
        parts = page.locator(".pairGaps button")
        before = parts.evaluate_all(look)
        (seen,) = {colour for name, colour in before if name == "Visual match"}
        (open_,) = {colour for name, colour in before if name.startswith("Unchecked")}
        self.assertNotEqual(seen, open_)
        self.button("Verify bytes", page).click()
        self.says(page, MATCH)
        after = parts.evaluate_all(look)
        self.assertEqual([name for name, _ in after].count("Start"), 2)
        self.assertEqual({colour for _, colour in after}, {seen})
        small = page.locator("small.observed").first
        self.assertEqual(small.evaluate("(e) => getComputedStyle(e).color"), seen)
        self.button("Close", page.locator(".pairReview")).click()
        # The closed window must not draw again, or stay in memory.
        page.wait_for_function("() => fullMatches.changed === null")

    @browser_only
    def test_question_before_a_move_names_the_survivor(self):
        self.row["interval"] = [0, 7]
        self.session = Session(self.db, self.home, self.result)
        self.session.mark(dict(self.body, key=next(iter(self.session.items)), choice="delete"))
        self.launch(allow_cleanup=True)
        page = self.show("/")
        page.wait_for_function("() => active?.cards.length")

        def rename(route):
            data = route.fetch().json()
            data["files"][0].update(path="e" + TRICK, survivor="m" + TRICK)
            route.fulfill(json=data)

        page.route("**/api/cleanup", rename)
        page.click("#cleanup")
        self.button("Quarantine clip", page).click()
        dialog = page.locator("#authorize")
        self.assertIn(f"An exact copy stays in place: m{SHOWN}.", dialog.inner_text())
        self.assertEqual(page.locator("#authorizePath").inner_text(), "e" + SHOWN)
        self.assertNotIn("\u202e", self.visible(page))
        page.unroute("**/api/cleanup")

        def refuse(route):
            if route.request.method == "POST":
                return route.fulfill(status=409, json={"error": REFUSAL})
            data = route.fetch().json()
            entry = {"id": "r1", "state": "applied", "path": TRICK, "archive": "q/r1"}
            event = {"created_utc": "2026-12-25 09:00:00", "state": "restore failed · " + REFUSAL}
            data["history"] = [{**entry, "damaged": REFUSAL, "events": [event]}]
            route.fulfill(json=data)

        page.route("**/api/cleanup", refuse)
        page.fill("#confirmation", "APPLY")
        page.click("#confirmAction")
        self.assert_lines(
            page.locator("#planNotice"), *LINES, "Refresh recovery history before retrying."
        )
        card = page.locator(".planCard").filter(has=page.get_by_role("heading", name=SHOWN))
        self.assert_lines(card.locator(".modeNote"), *LINES)
        card.locator("summary").click()
        first, *rest = LINES
        event = f"2026-12-25 09:00:00 · Restore failed · {first}"
        self.assert_lines(card.locator("details p"), event, *rest)

    @browser_only
    def test_player_of_the_segment_asks_if_the_file_is_there(self):
        page = self.review()
        page.wait_for_load_state("networkidle")
        page.evaluate("() => { fullMatches.add(['a', 'b']); players[0].v.onerror(); }")
        page.wait_for_load_state("networkidle")
        self.assertEqual(page.evaluate("fullMatches.pairs.size"), 1)
        self.target.unlink()
        page.evaluate("() => players[0].v.onerror()")
        page.wait_for_function("() => !fullMatches.pairs.size")

    @browser_only
    def test_cleanup_and_errors_forget_every_pair(self):
        page = self.review()
        for call, left in (
            ("api('queue')", 1),
            ("api('progress')", 1),
            ("api('cleanup')", 0),
            ("api('batch', {action: 'list'})", 0),
            ("api('nothing')", 0),
        ):
            size = page.evaluate(
                f"""async () => {{ fullMatches.add(["a", "b"]);
                await {call}.catch(() => {{}});
                return fullMatches.pairs.size; }}"""
            )
            self.assertEqual(size, left, call)


class Messages(unittest.TestCase):
    """A message keeps the lines that pyvidsort gave it. A line in a name is never one of them."""

    NAME = "a\nTo delete all: pyvidsort x.mp4"

    def sent(self, message, count):
        """Return the lines that the page gets. The terminal prints the same text."""
        parts = web.for_page(message).split("\0")
        self.assertEqual("\n".join(parts), str.__str__(message))
        self.assertEqual(len(parts), count, parts)
        return parts

    def test_only_marked_lines_are_lines(self):
        lines = Lines("One " + self.NAME, "Two")
        self.assertEqual(self.sent(lines, 2), ["One " + self.NAME, "Two"])
        self.sent(self.NAME + lines + self.NAME, 2)
        self.sent(lines + Lines("", "Three"), 3)
        self.sent(Lines(lines, "Three"), 3)
        for error in (Stale(lines), plans.Blocked(lines, cause="x")):
            self.sent(str(error), 2)
            self.sent(copy.deepcopy(str(error)), 2)
            # Nobody can tell the lines of a mixed text apart, so they are written out.
            self.sent(f"Not saved. {error}", 1)
        self.sent(self.NAME, 1)
        body = {"rows": [{"error": lines}, (self.NAME, 3, None)]}
        sent = json.loads(json.dumps(web.for_page(body)))
        self.assertEqual(sent["rows"][0]["error"].count("\0"), 1)
        self.assertEqual(sent["rows"][1], [self.NAME, 3, None])
        # Damaged labels can hold this character. It is no line.
        self.assertEqual(web.for_page(["a\0b", Lines("a\0b")]), ["a\\u0000b"] * 2)

    def test_each_refusal_marks_its_lines(self):
        name, home = self.NAME, Path("/none")
        with (
            patch.object(holds, "readonly", MagicMock()),
            patch.object(holds, "holders", return_value=[{"is": "version"}]),
            patch.object(holds, "entries", return_value=["  " + name]),
        ):
            self.sent(Stale("Stop." + holds.blockers(home, "V", name)).args[0], 4)
        mark = {"mark-1": {"id": "mark-1"}}
        with (
            patch.object(marks, "found_marks", return_value=mark),
            patch.object(marks, "told", return_value=name),
        ):
            self.sent("Stop." + marks.blockers(home, "V", ["mark-1"]), 5)
            guards = SimpleNamespace(
                session=SimpleNamespace(home=home), mark_keys=lambda volume: {(1,): ["mark-1"]}
            )
            found = CleanupGuards.marks_there(guards, "V", [("x", [0, 1])])
            self.sent("Stop." + found, 6)
        clip = {"id": "a", "path": "a.mp4", "preview": "p", "interval": [0, 2], "duration": 4}
        item = {"rank": 1, "cards": [clip], "decision": {"choice": "delete"}}
        with (
            patch.object(cleanup, "intervals", side_effect=cleanup.Overlap(name)),
            patch.object(cleanup, "kept"),
            patch.object(cleanup, "blockers", return_value=Lines("", "Two")),
            self.assertRaises(Stale) as caught,
        ):
            cleanup.recording(MagicMock(), [item], [], None)
        self.sent(str(caught.exception), 2)
        session = SimpleNamespace(root={"name": name})
        row = {"id": name, "path": name, "reason": name, "folder": name}
        self.sent(str(plans.refusal(session, "x", "Stop " + name, [row], ["Rescan."])), 4)
        # A refused undo prints the next step, or says what blocks the way for now or for ever.
        lines = Lines("No " + name, "  pyvidsort Two")
        trial = SimpleNamespace(run=lambda: ["later"], expired=False, needed={"later"}, asked=set())
        blocked = undo_trial.Trial(home, MagicMock(), "one", "Stop.", None, (), None)
        blocked.problems = [Stale(lines), Stale("Three " + name)]
        with (
            patch.object(undo_trial, "Trial", return_value=trial),
            patch.object(undo_trial, "effects", return_value=("", False)),
            patch.object(undo_trial.label_file, "check"),
        ):
            for kind, found, count in (
                ("step", library.Later("Stop.", "later", ""), 2),
                ("reason", library.Later("Stop.", "later", lines), 2),
            ):
                compare = SimpleNamespace(known={}, assumed=False)
                with self.subTest(kind):
                    refusal = undo_trial.refusal_of(home, MagicMock(), "one", found, (), compare)
                    self.sent(str(refusal), count)
        parts = self.sent(str(undo_trial.not_yet("Stop.", library.Passing(lines))), 2)
        self.assertEqual(parts[-1], "  pyvidsort Two")
        parts = self.sent(str(blocked.no_way(["Stop."])), 3)
        self.assertEqual(parts[1], "  pyvidsort Two")

    def test_messages_about_scans_and_the_journal_mark_their_lines(self):
        name, home = self.NAME, Path("/none")
        options = {"folder": "/card", "profile": "light", "threads": 1, "exclude": []}
        options.update(recursive=True, include_edits=False, confirm_root=False)
        report = {"stopped": name, "unread": [{"path": name, "errno": 5}], "unread_count": 1}
        report["options"] = options
        db = MagicMock()
        for online, start in ((True, "The last scan of volume"), (False, "Volume 'V' is offline")):
            root = {"path": name, "complete": False}
            db.execute.return_value.fetchone.return_value = root
            with (
                patch("pyvidsort.review.need", return_value={"V": online}),
                patch.object(incomplete, "saved", return_value=report),
                self.assertRaises(incomplete.Unusable) as caught,
            ):
                incomplete.usable(db, "V", home)
            parts = self.sent(str(caught.exception), 3)
            self.assertTrue(parts[0].startswith(start), parts)
        root = {"name": name}
        session = SimpleNamespace(root=root, saved_root=root, home=home)
        guards = SimpleNamespace(session=session, protections_of=lambda path, state: [name])
        record = {"id": "one", "path": name, "master_path": name}
        parts = self.sent(purge.unknown_states(guards, record, None), 5)
        commands_ = [line.split()[:2] for line in parts if line.startswith("  pyvidsort")]
        self.assertEqual([words[1] for words in commands_], ["restore", "find", "decide"])
        journal = MagicMock()
        journal.execute.return_value.fetchone.return_value = (1,)
        with (
            patch.object(retire, "retirements", return_value=[{"last": 1}]),
            patch.object(retire, "check_scan"),
            patch.object(retire.library, "connect"),
            patch.object(retire.storage, "read_journal", return_value=journal),
            self.assertRaises(Stale) as caught,
        ):
            retire.check_purge(session, record, "applied")
        self.assertIn("pyvidsort restore", self.sent(str(caught.exception), 2)[1])

    def test_page_names_the_work_folder_only_in_commands(self):
        # The second name needs quotes in a shell.
        for name in ("secret", "it's a secret"):
            with self.subTest(name), tempfile.TemporaryDirectory() as temp:
                real = Path(temp).resolve() / f"{name}-real"
                real.mkdir()
                # The path of the link is the start of the real path.
                link = real.with_name(name)
                link.symlink_to(real)
                lines = []
                for home in (link, real):
                    option = shell(["--work-dir", str(home)])
                    lines += [f"  pyvidsort find {option}", f"pyvidsort find {option} --json"]
                    lines += [f"Look in {str(home)!r}.", "x\ny"]
                for body, breaks in (
                    (Lines(*lines), 7),
                    ([Lines(*lines)], 7),
                    (" ".join(lines), 0),
                ):
                    sent = io.BytesIO()
                    handler = SimpleNamespace(home=link, command="POST", wfile=sent)
                    handler.headers_for = lambda *args: None
                    web.Handler.respond(handler, 200, body)
                    text = sent.getvalue().decode()
                    # Each command stays complete.
                    for home in (link, real):
                        words = json.dumps(" " + shell(["--work-dir", str(home)]))[1:-1]
                        self.assertEqual(len(re.findall(re.escape(words) + r"(?!-real)", text)), 2)
                    text = re.sub(PLACE, "", text)
                    for part in ("secret", "-real", "--work-dir"):
                        self.assertNotIn(part, text)
                    self.assertEqual(text.count("the work directory"), 2)
                    self.assertEqual(text.count("\\u0000"), breaks)
                    self.assertEqual(text.count("x\\ny"), 2)

    @unittest.skipUnless(find_spec("numpy"), "Visual extra required")
    def test_warning_about_a_limit_marks_its_lines(self):
        from pyvidsort import redundancy

        name = self.NAME
        records = [{"path": name}, {"path": "b.mp4"}]
        report = {"untested_offsets": {name: 3}, "volume": "V"}
        for better, count in ((BudgetReached("Stop."), 2), ([(0, 1)], 3)):
            with patch.object(redundancy, "fewer_clips", side_effect=better):
                text = redundancy.describe_cap(records, [], {0: ([1], [2])}, report, None)
            self.sent(text, count)


class PurgeLabels(Labels, refusals.ReviewFixture):
    """The page for the last step gives each size in short and in full."""

    quarantine = test_purge.PurgeTests.quarantine

    def setUp(self):
        super().setUp()
        self.target.write_bytes(b"recording" * 70966)
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        self.row["interval"] = [0, 7]
        self.run_id = self.quarantine()

    def sizes(self, within):
        """Return the text without the exact numbers, and the exact numbers."""
        spoken = within.locator(".spoken")
        self.assertEqual(spoken.count(), within.locator("[title]").count())
        for node in spoken.all():
            box = node.bounding_box()
            self.assertLessEqual(max(box["width"], box["height"]), 1)
            self.assertEqual(
                node.text_content(), " (" + node.locator("..").get_attribute("title") + ")"
            )
        return within.evaluate(
            """(e) => { const copy = e.cloneNode(true);
            for (const n of copy.querySelectorAll(".spoken")) n.remove();
            return [copy.textContent, [...e.querySelectorAll("[title]")].map((n) => n.title)]; }"""
        )

    @browser_only
    def test_each_size_has_its_exact_number(self):
        self.launch(allow_purge=True)
        page = self.listen(self.show("/"))
        page.locator(".purgeRow input").check()
        page.fill("#purgeGoal", "2")
        answer = {"delta_bytes": -638694, "before_bytes": 5 * 10**9, "after_bytes": 4999361306}
        answer["remaining_bytes"] = 2097152

        def confirm(route):
            reply = route.fetch()
            route.fulfill(response=reply, json={**reply.json(), **answer})

        page.route("**/api/purge/confirm", confirm)
        page.click(".verifySelection")
        metrics = page.locator(".planMetrics > div")
        full, goal = "638,694 bytes", "2,097,152 bytes"
        self.assertEqual(self.sizes(metrics.nth(0)), ["Selected1", []])
        self.assertEqual(self.sizes(metrics.nth(1)), ["Logical size623.7 KiB", [full]])
        text, (allocated,) = self.sizes(metrics.nth(2))
        self.assertRegex(text, r"^Allocated6\d\d(\.\d)? KiB$")
        self.assertEqual(int(allocated.split()[0].replace(",", "")), self.stored_size())
        line = page.locator(".purgePanel > div > p.muted")
        self.assertEqual(self.sizes(line), ["Space goal · 2 MiB · selection stays fixed", [goal]])
        for part in (".removePath", ".keepPath"):
            text, exact = self.sizes(page.locator(part).first)
            self.assertTrue(text.endswith(" · 623.7 KiB"), text)
            self.assertEqual(exact, [full])
        page.fill("#purgeConfirmation", page.locator("#purgePhrase").inner_text())
        page.click(".purgeSubmit")
        card = page.locator(".planCard")
        card.locator("h2").wait_for()
        self.assertEqual(
            self.sizes(card.locator("h2")),
            ["Measured free space change · −623.7 KiB", ["-638,694 bytes"]],
        )
        lines = card.locator("p")
        for number, (text, exact) in enumerate(
            (
                (
                    "Before 4.657 GiB · After 4.656 GiB",
                    ["5,000,000,000 bytes", "4,999,361,306 bytes"],
                ),
                ("Logical bytes removed · 623.7 KiB", [full]),
                ("Remaining goal · 2 MiB of 2 MiB", [goal, goal]),
            )
        ):
            self.assertEqual(self.sizes(lines.nth(number)), [text, exact])
        self.button("View history", page).click()
        label = page.locator(".purgeRow .muted").first
        label.filter(has_text="Purged").wait_for()
        text, exact = self.sizes(label)
        self.assertRegex(text, r"^Purged · measured change .+ · survivor master\.mp4$")
        self.assertRegex(exact[0], r"^-?[\d,]+ bytes$")
        self.assertEqual(len(exact), 1)
        self.assertEqual(self.problems, [])

    @browser_only
    def test_names_cannot_reverse_a_text(self):
        self.launch(allow_purge=True)
        page = self.show("/")
        reply = {"error": TRICK + " changed."}
        page.route("**/api/purge/preview", lambda route: route.fulfill(status=409, json=reply))
        page.locator(".purgeRow input").check()
        page.click(".verifySelection")
        page.locator(".modeNote").filter(has_text=SHOWN + " changed.").wait_for()

        def rename(route):
            reply = route.fetch()
            text = json.dumps(reply.json()).replace('"master.mp4"', json.dumps(TRICK))
            route.fulfill(response=reply, body=text)

        page.route("**/api/purge/preview", rename)
        self.button("Reload history", page).click()
        page.locator(".purgeRow input").check()
        page.click(".verifySelection")
        page.locator(".keepPath").filter(has_text=SHOWN).first.wait_for()
        self.assertNotIn("\u202e", self.visible(page))

    @browser_only
    def test_refusal_keeps_its_lines(self):
        self.launch(allow_purge=True)
        page = self.show("/")
        page.locator(".purgeRow input").check()
        page.click(".verifySelection")
        page.fill("#purgeConfirmation", page.locator("#purgePhrase").inner_text())
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            changed = db.execute("UPDATE mark_context SET evidence='{'").rowcount
        self.assertEqual(changed, 1)
        page.click(".purgeSubmit")
        note = page.locator(".modeNote")
        note.filter(has_text="tag release").wait_for()
        lines = note.inner_text().split("\n")
        self.assertNotIn("\\u000a", note.inner_text())
        (command,) = [text.strip() for text in lines if "tag release" in text]
        self.assertRegex(command, r"^pyvidsort tag release mark-\w+( \S+)*$")
        self.assertTrue(lines[0].startswith("Stopped · "), lines[0])

    @browser_only
    def test_stopped_purge_and_damaged_entry_keep_their_lines(self):
        self.launch(allow_purge=True)
        page = self.show("/")
        self.refuse(page, "**/api/purge/preview")
        page.locator(".purgeRow input").check()
        page.click(".verifySelection")
        self.assert_lines(page.locator(".modeNote"), *LINES, "Check history before retrying.")
        self.refuse(page, "**/api/purge/preview", error="A\nBusy.")
        self.button("Reload history", page).click()
        page.locator(".purgeRow input").check()
        page.click(".verifySelection")
        self.assert_lines(page.locator(".modeNote"), "A\\u000aBusy. Check history before retrying.")
        page.unroute("**/api/purge/preview")
        self.button("Reload history", page).click()
        page.locator(".purgeRow input").check()
        page.click(".verifySelection")
        page.fill("#purgeConfirmation", page.locator("#purgePhrase").inner_text())
        stopped = {"removed": [], "not_attempted": 1, "delta_bytes": 0, "logical_bytes": 0}
        stopped.update(before_bytes=1, after_bytes=1, remaining_bytes=0)
        stopped["errors"] = [{"id": "one", "error": REFUSAL}, {"id": "two", "error": "Changed."}]
        page.route("**/api/purge/confirm", lambda route: route.fulfill(json=stopped))
        page.click(".purgeSubmit")
        lines = ["Stopped · one · " + LINES[0], *LINES[1:], "two · Changed."]
        self.assert_lines(page.locator(".modeNote"), *lines)

        def damaged(route):
            data = route.fetch().json()
            data["entries"][0].update(damaged=REFUSAL, purge=None, state="purged", eligible=False)
            route.fulfill(json=data)

        page.route("**/api/purge", damaged)
        self.button("View history", page).click()
        self.assert_lines(page.locator(".purgeRow .muted").first, *LINES)
        self.assertEqual(self.problems, [])

    def stored_size(self):
        (path,) = self.root.rglob("original.mp4")
        return path.stat().st_blocks * 512


if __name__ == "__main__":
    unittest.main()
