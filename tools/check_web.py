"""Opt-in browser test. Run from a checkout with python -m tools.check_web."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from pyvidsort import library, quarantine, suggestions
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import parser, run
from pyvidsort.web import Server
from tests.test_redundancy import frames


def fixture(root):
    video = frames(24)
    for name, pictures, tone in (
        ("master.mp4", video, 440),
        ("edit.mp4", video[3:20] + 20, 660),
    ):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-s",
                "320x180",
                "-r",
                "1",
                "-i",
                "pipe:0",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={tone}:duration={len(pictures)}",
                *(
                    [
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=frequency=880:duration=24",
                        "-map",
                        "0:v",
                        "-map",
                        "1:a",
                        "-map",
                        "2:a",
                        "-metadata:s:a:0",
                        "language=eng",
                        "-metadata:s:a:1",
                        "language=fra",
                    ]
                    if name == "master.mp4"
                    else []
                ),
                "-vf",
                "fps=12",
                "-c:v",
                "libx264",
                "-crf",
                "16" if name == "master.mp4" else "32",
                "-pix_fmt",
                "yuv420p",
                "-threads",
                "1",
                "-g",
                "12",
                "-sc_threshold",
                "0",
                "-c:a",
                "aac",
                root / name,
            ],
            input=pictures.tobytes(),
            check=True,
        )


def check(page, server):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{server.origin}/#{server.token}")
    page.select_option("#kind", "repeat")
    videos = page.locator("video")
    expect(videos).to_have_count(2)
    page.click("#play")
    page.wait_for_function(
        "() => [...document.querySelectorAll('video')].every(v => v.currentTime > 1 && !v.paused)"
    )
    positions = videos.evaluate_all("vs => vs.map(v => v.currentTime)")
    assert abs(positions[0] - positions[1] - 3) < 0.2, positions
    assert videos.evaluate_all("vs => vs.map(v => v.muted)") == [True, False]
    page.select_option("#audio", index=1)
    assert videos.evaluate_all("vs => vs.map(v => v.muted)") == [False, True]
    page.click("#play")
    soundtrack = page.get_by_label("Reference soundtrack")
    expect(soundtrack).to_contain_text("Track 2 · fra")
    soundtrack.select_option("2")
    page.wait_for_function(
        "() => [...document.querySelectorAll('video')].some(v=>v.src.endsWith('/clip/0/track/2') && v.readyState>=2 && !v.muted)"
    )
    soundtrack.select_option("0")
    page.click("#inspect")
    expect(page.locator(".pairPane video")).to_have_count(2)
    page.wait_for_function(
        "() => [...document.querySelectorAll('.pairPane video')].every(v=>v.readyState>=2)"
    )
    page.locator(".pairPane").first.get_by_text("Unchecked start", exact=False).first.click()
    expect(page.get_by_label("Playback link")).to_have_value("separate")
    page.locator(".pairPane").first.get_by_text("Next frame").click()
    page.wait_for_function(
        "() => Math.abs(document.querySelector('.pairPane video').currentTime - 1/12) < 0.002"
    )
    page.get_by_role("button", name="Align here").click()
    expect(page.get_by_label("Playback link")).to_have_value("linked")
    page.get_by_label("Playback link").select_option("A")
    page.locator(".pairReview").get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('.pairPane video')].map(v=>v.paused).join() === 'false,true'"
    )
    page.locator(".pairReview").get_by_role("button", name="Pause", exact=True).click()
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator(".pairReview").get_by_text("Verify bytes").click()
    expect(page.locator(".pairFeedback")).to_contain_text("differ")
    page.locator(".pairPane").first.get_by_text("Compatible", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('.pairPane video').src.includes('/context/') && document.querySelector('.pairPane video').readyState>=2"
    )
    page.get_by_label("A soundtrack").select_option("2")
    page.wait_for_function(
        "() => [...document.querySelectorAll('.pairPane video')].some(v=>v.src.endsWith('/context/0/track/2') && v.readyState>=2)"
    )
    expect(page.get_by_label("Pair audio")).to_have_value("A")
    page.keyboard.press("Escape")
    expect(page.locator(".pairReview")).to_have_count(0)
    page.click("#laterClip")
    page.click("#clipConfirm")
    expect(page.locator("#wholeState")).to_contain_text("Later")
    output = server.session.home / "after-choice.json"
    run(
        parser().parse_args(
            [
                "decisions",
                "export",
                "--volume",
                "Demo",
                "--work-dir",
                str(server.session.home),
                "--output",
                str(output),
            ]
        )
    )
    rows = json.loads(output.read_text())["rows"]
    assert [row["path"] for row in rows if row["choice"] == "later"] == ["edit.mp4"]
    expect(page.locator("#rejectClip")).to_be_disabled()
    page.click("#moreFilters summary")
    page.fill("#minimum", "100")
    expect(page.locator(".entry")).to_have_count(0)
    page.fill("#minimum", "0")
    page.select_option("#wholeFilter", "later")
    expect(page.locator(".entry")).to_have_count(1)
    page.select_option("#wholeFilter", "")
    page.click("#undoClip")
    expect(page.locator("#wholeState")).to_contain_text("Undecided")
    page.click("#moreFilters summary")
    page.select_option("#source", "clip")
    page.wait_for_function("""() => [...document.querySelectorAll('video')]
        .every(v => v.readyState >= 3 && v.src.endsWith('clip/0'))""")
    page.locator("#seek").evaluate("""e => {
        e.value = 11.7; e.dispatchEvent(new Event('input'));
    }""")
    page.click("#play")
    page.wait_for_function("""() => [...document.querySelectorAll('video')]
        .every(v => v.src.endsWith('clip/1') && !v.paused && v.currentTime > 0.3)""")
    page.click("#keep")
    expect(page.locator("#mark")).to_have_text("Keep")
    page.reload()
    expect(page.locator("#mark")).to_have_text("Keep")
    page.click("#trim")
    page.fill("#from", "1.125")
    page.fill("#to", "3.25")
    page.click("#saveMark")
    expect(page.locator("#mark")).to_contain_text("Trim")
    page.click("#delete")
    page.click("#saveMark")
    expect(page.locator("#mark")).to_have_text("Delete")
    page.click("#undo")
    expect(page.locator("#mark")).to_contain_text("Trim")
    with page.expect_download() as download:
        page.click("#export")
    marks = json.loads(download.value.path().read_text())["marks"]
    assert len(marks) == 1 and marks[0]["trim"] == [1.125, 3.25], marks
    page.click("#clear")
    expect(page.locator("#mark")).to_have_text("Unmarked")
    page.click("#delete")
    page.click("#saveMark")
    expect(page.locator("#mark")).to_have_text("Delete")
    page.click("#cleanup")
    apply = page.get_by_role("button", name="Apply cuts", exact=True)
    page.get_by_role("button", name="Play retained ranges", exact=True).click()
    page.wait_for_function("() => document.querySelector('.audition video')?.currentTime >= 15")
    apply.click()
    expect(page.locator("#confirmAction")).to_be_disabled()
    page.click("#cancelAction")
    apply.click()
    page.fill("#confirmation", "APPLY")
    page.press("#confirmation", "Enter")
    expect(page.locator("#planNotice")).to_contain_text("Applied.", timeout=30000)
    page.reload()
    page.click("#cleanup")
    page.get_by_role("button", name="Undo cleanup", exact=True).click()
    page.fill("#confirmation", "RESTORE")
    page.press("#confirmation", "Enter")
    expect(page.locator("#planNotice")).to_contain_text("Original restored.", timeout=30000)
    assert not errors, errors


def reload_between_moves(page, prompt, media):
    """Hold the worker after its first real rename while the reviewer reloads."""
    reached, release = threading.Event(), threading.Event()
    move = quarantine.move

    def wait_after_master(*args):
        move(*args)
        if not reached.is_set():
            reached.set()
            if not release.wait(45):
                raise OSError("Browser refresh timed out")

    with patch.object(quarantine, "move", wait_after_master):
        try:
            prompt.press("Enter")
            assert reached.wait(20), "The first move never occurred"
            assert not (media / "a.mp4").exists()
            assert (media / "a.LRF").is_file()
            assert (media / "b.mp4").is_file()
            page.reload()
            cleanup_button = page.get_by_role("button", name="Cleanup", exact=True)
            expect(cleanup_button).to_be_enabled()
            cleanup_button.press("Enter")
            expect(page.get_by_role("button", name="Pause after current clip")).to_be_visible()
            expect(page.get_by_role("button", name="Undo cleanup", exact=True)).to_have_count(0)
        finally:
            release.set()
        expect(page.get_by_role("button", name="Undo cleanup", exact=True)).to_have_count(
            4, timeout=20000
        )


def check_missing_keeper(browser, trial, media):
    """Withdraw the generated keeper after preview, before a real browser confirmation."""
    vault = media / quarantine.VAULT
    before = {p: p.read_bytes() for p in vault.glob("*/original.*")}
    assert len(before) == 4
    keeper = media / "keeper.mp4"
    offline = media.parent / "withheld.mp4"
    session = run(parser().parse_args(["web", "--allow-purge", *trial]))
    with Server(session, allow_purge=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page = browser.new_page()
            page.goto(f"{server.origin}/#{server.token}")
            choices = page.locator(".purgeRow input:enabled")
            expect(choices).to_have_count(2)
            expect(page.locator(".purgeRow input:disabled")).to_have_count(2)
            expect(page.locator(".purgeRow input:checked")).to_have_count(0)
            choices.first.press("Space")
            page.locator(".verifySelection").press("Enter")
            expect(page.locator(".keepPath")).to_contain_text("keeper.mp4")
            prompt = page.locator("#purgeConfirmation")
            prompt.fill(page.locator("#purgePhrase").inner_text())
            keeper.rename(offline)
            try:
                prompt.press("Enter")
                expect(page.locator(".purgePanel")).to_contain_text("0 permanently removed")
                expect(page.locator(".purgePanel")).to_contain_text("Stopped")
                expect(page.locator(".purgePanel")).to_contain_text("Logical bytes removed · 0 B")
                assert before == {p: p.read_bytes() for p in vault.glob("*/original.*")}
                assert not list(vault.rglob(".purge-*"))
                assert not keeper.exists()
            finally:
                offline.rename(keeper)
            page.close()
        finally:
            server.shutdown()
            thread.join()


def check_batch(browser, source, *, refresh=False):
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        media = base / "media"
        media.mkdir()
        raw = source.read_bytes()
        preview = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-threads",
                "1",
                "-i",
                source,
                "-an",
                "-vf",
                "scale=160:-2",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-movflags",
                "frag_keyframe+empty_moov",
                "-f",
                "mp4",
                "pipe:1",
            ]
        )
        for name in ("a.mp4", "b.mp4", "keeper.mp4"):
            (media / name).write_bytes(raw)
            (media / name).with_suffix(".LRF").write_bytes(preview)
        common = ["--work-dir", str(base / "work")]
        trial = ["--volume", "Batch", *common]
        run(parser().parse_args(["scan", str(media), "--profile", "light", *trial]))
        clips = run(parser().parse_args(["find", *trial]))["items"]
        reject = [i["id"] for i in clips if i["path"] != "keeper.mp4"]
        run(parser().parse_args(["decide", *reject, "--reject", "--apply", *common]))
        session = run(parser().parse_args(["web", "--allow-cleanup", *trial]))
        with Server(session, allow_cleanup=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                page = browser.new_page()
                page.goto(f"{server.origin}/#{server.token}")
                page.click("#cleanup")
                for cancel in (True, False):
                    page.get_by_role("button", name="Review batch and whole-clip rejects").press(
                        "Enter"
                    )
                    boxes = page.locator(".batchEntry input")
                    expect(boxes).to_have_count(3)
                    expect(boxes.last).not_to_be_checked()
                    expect(boxes.first).not_to_be_checked()
                    verify = page.get_by_role("button", name="Verify selected")
                    expect(verify).to_be_disabled()
                    for box in boxes.all()[:2]:
                        box.press("Space")
                    if not cancel:
                        boxes.last.press("Space")
                    verify.press("Enter")
                    expect(page.locator(".batchApproval")).to_contain_text(
                        "Verified exact survivor · keeper.mp4"
                    )
                    expect(page.locator(".batchApproval button")).to_be_disabled()
                    if not cancel:
                        expect(page.locator(".batchApproval")).to_contain_text(
                            "Verified LRF survivor · keeper.LRF"
                        )
                    if cancel:
                        expect(page.locator(".batchApproval")).to_contain_text(
                            "LRF remains in place"
                        )
                        page.get_by_role("button", name="Cancel batch").press("Enter")
                        expect(page.locator("#planNotice")).to_contain_text("canceled")
                        # A refusal lists one blocked clip or operation per line.
                        expect(page.locator("#planNotice")).to_have_css("white-space", "pre-line")
                        assert (media / "a.mp4").read_bytes() == raw
                prompt = page.locator(".batchPrompt input")
                prompt.fill(page.locator(".batchPrompt code").inner_text())
                if refresh:
                    reload_between_moves(page, prompt, media)
                    check_missing_keeper(browser, trial, media)
                else:
                    prompt.press("Enter")
                    expect(page.locator("#planNotice")).to_contain_text(
                        "4 quarantined", timeout=20000
                    )
                assert (media / "keeper.mp4").read_bytes() == raw
                assert not (media / "a.mp4").exists() and not (media / "b.mp4").exists()
                assert not (media / "a.LRF").exists() and not (media / "b.LRF").exists()
                assert (media / "keeper.LRF").read_bytes() == preview
                page.reload()
                page.click("#cleanup")
                restore = page.get_by_role("button", name="Undo cleanup", exact=True)
                history = page.get_by_text("Operation history · UTC", exact=True)
                expect(history).to_have_count(4)
                history.first.press("Enter")
                expect(page.locator("details[open]")).to_contain_text("Move started")
                for remaining in (4, 3, 2, 1):
                    expect(restore).to_have_count(remaining)
                    restore.first.press("Enter")
                    page.fill("#confirmation", "RESTORE")
                    page.press("#confirmation", "Enter")
                    expect(page.locator("#planNotice")).to_contain_text("Original restored.")
                assert all((media / i["path"]).read_bytes() == raw for i in clips)
                assert all(
                    (media / i["path"]).with_suffix(".LRF").read_bytes() == preview for i in clips
                )
                page.close()
            finally:
                server.shutdown()
                thread.join()


def check_purge(browser, args, root, retained):
    session = run(parser().parse_args(["web", "--allow-purge", *args]))
    with Server(session, allow_purge=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page = browser.new_page()
            page.goto(f"{server.origin}/#{server.token}")
            select = page.locator(".purgeRow input:enabled")
            expect(select).to_have_count(1)
            verify = page.locator(".verifySelection")
            expect(verify).to_be_disabled()
            select.check()
            verify.click()
            expect(page.locator(".keepPath")).to_contain_text("Verified")
            expect(page.locator(".purgeSubmit")).to_be_disabled()
            page.get_by_role("button", name="Cancel", exact=True).click()
            expect(verify).to_be_disabled()
            select.check()
            page.fill("#purgeGoal", "10")
            verify.click()
            page.fill("#purgeConfirmation", page.locator("#purgePhrase").inner_text())
            if retained:
                expect(page.locator(".purgeSubmit")).to_be_disabled()
                ack = page.locator(".ackLoss")
                ack.fill(ack.get_attribute("data-expected"))
            page.click(".purgeSubmit")
            expect(page.locator(".purgePanel h2")).to_contain_text("Measured free space change")
            expect(page.locator(".purgePanel")).to_contain_text("Remaining goal")
            assert not list((root / ".pyvidsort-quarantine").rglob("*.mp4"))
            assert not list((root / ".pyvidsort-quarantine").rglob(".purge-*"))
            page.close()
        finally:
            server.shutdown()
            thread.join()


def check_keyword_groups(page):
    # A pending term does not match the approved keyword filter.
    page.fill("#filterTags", "boat")
    page.locator("#searchForm .primary").click()
    expect(page.locator("#count")).to_have_text("0")
    page.fill("#filterTags", "")
    page.locator("#searchForm .primary").click()
    expect(page.locator("#pendingCount")).to_have_text("2 clips")
    page.check("#pendingOnly")
    expect(page.locator(".clip small").first).to_contain_text("pending")
    expect(page.locator("#save")).to_be_disabled()

    def select():
        expect(page.locator("#count")).to_have_text("2")
        page.check("#checkPage")
        expect(page.locator("#groupScope")).to_contain_text("2 of 2")
        expect(page.locator("#groupTerm")).to_have_value("boat")

    select()
    page.select_option("#groupTerm", "tree")
    expect(page.locator("#groupScope")).to_contain_text("1 of 2")
    page.click("#dismissGroup")
    expect(page.locator("#summary div")).to_have_count(1)
    expect(page.locator("#summary")).to_contain_text("master.mp4")
    expect(page.locator("#summary")).to_contain_text("stay unchanged")
    page.click("#cancel")
    for term, moments in (
        ("water", "LRF 2.00 s · v3 · LRF 3.00 s · v4"),
        ("landscape", "LRF 4.00 s · v3 + v4"),
    ):
        page.select_option("#groupTerm", term)
        page.click("#dismissGroup")
        expect(page.locator("#summary div")).to_contain_text(moments)
        page.click("#cancel")
    page.select_option("#groupTerm", "boat")
    for button in ("acceptGroup", "renameGroup", "dismissGroup"):
        if button == "renameGroup":
            page.once("dialog", lambda dialog: dialog.accept("Sailboat"))
        page.click("#" + button)
        expect(page.locator("#summary div")).to_have_count(2)
        for text in (
            "edit.mp4",
            "master.mp4",
            "ORIGINAL 2.12 s · v3",
            "LRF 3.00 s test double · visible-mlx-v3",
        ):
            expect(page.locator("#summary")).to_contain_text(text)
        if button == "renameGroup":
            expect(page.locator("#summary")).to_contain_text("Sailboat")
        page.click("#apply")
        expect(page.locator("#count")).to_have_text("1")
        expect(page.locator("#title")).to_have_text("master.mp4")
        if button == "dismissGroup":
            expect(page.locator("#tags")).to_be_empty()
        else:
            expect(page.locator("#tags")).to_contain_text(
                "boat" if button == "acceptGroup" else "Sailboat"
            )
        page.click("#undo")
        expect(page.locator("#count")).to_have_text("2")
        expect(page.locator("#tags")).to_be_empty()
        if button != "dismissGroup":
            select()
    page.uncheck("#pendingOnly")
    expect(page.locator(".clip small").first).not_to_contain_text("pending")
    expect(page.locator("#save")).to_be_enabled()


def check_library(browser, args):
    dest = Path(args[-1]).parent / "verified"
    dest.mkdir()
    session = run(parser().parse_args(["web", "--library", "--archive-dest", str(dest), *args]))
    # Seed synthetic suggestions without accessing a runtime or downloading a model.
    clips = run(parser().parse_args(["find", *args]))["items"]
    with library.connect(session.home) as db, db:
        db.executescript(suggestions.SCHEMA)
        evidence = {
            "model": "test double",
            "prompt": "visible-mlx-v3+v4",
            "digest": "0" * 64,
            "moments": [{"at": 2.123, "source": "original", "prompt": "visible-mlx-v3"}],
        }
        second = {
            **evidence,
            "prompt": "visible-mlx-v3",
            "moments": [{"at": 3.0, "source": "lrf"}],
        }
        water = {
            **evidence,
            "moments": [
                {"at": 2.0, "source": "lrf", "prompt": "visible-mlx-v3"},
                {"at": 3.0, "source": "lrf", "prompt": "visible-mlx-v4"},
            ],
        }
        landscape = {
            **evidence,
            "moments": [{"at": 4.0, "source": "lrf", "prompt": "visible-mlx-v3+v4"}],
        }
        db.executemany(
            "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
            [
                ("a" * 24, clips[0]["id"], "boat", "subjects", json.dumps(evidence)),
                ("b" * 24, clips[1]["id"], "boat", "subjects", json.dumps(second)),
                ("c" * 24, clips[1]["id"], "tree", "subjects", json.dumps(second)),
                ("d" * 24, clips[1]["id"], "water", "subjects", json.dumps(water)),
                ("e" * 24, clips[1]["id"], "landscape", "shot_type", json.dumps(landscape)),
            ],
        )
    with Server(session, library_only=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page = browser.new_page()
            page.on(
                "pageerror", lambda error: print("Library page error", error.message, flush=True)
            )
            page.goto(f"{server.origin}/#{server.token}")
            page.locator("#status:not([hidden]), .clip").first.wait_for(timeout=5000)
            assert page.locator("#status").is_hidden(), page.locator("#status").inner_text()
            expect(page.locator(".clip")).to_have_count(2)
            check_keyword_groups(page)
            page.check("#checkPage")
            page.click("#pair")
            expect(page.get_by_label("Playback link")).to_have_value("separate")
            page.keyboard.press("Escape")
            page.uncheck("#checkPage")
            page.locator(".clip button").filter(has_text="master.mp4").click()
            expect(page.locator("#proposals button").first).to_have_text("LRF · 3.00 s")
            for label in ("LRF · 2.00 s · v3", "LRF · 3.00 s · v4", "LRF · 4.00 s · v3 + v4"):
                expect(page.get_by_role("button", name=label, exact=True)).to_be_visible()
            expect(page.locator("#openPlayer")).to_be_visible()
            page.locator("#openPlayer").press("Enter")
            expect(page.locator(".pairPane video")).to_have_count(1)
            expect(page.get_by_role("button", name="Verify bytes")).to_have_count(0)
            page.get_by_label("Clip soundtrack").select_option("2")
            page.wait_for_function(
                "() => document.querySelector('.pairPane video').src.endsWith('/context/0/track/2') && document.querySelector('.pairPane video').readyState>=2"
            )
            page.keyboard.press("Escape")
            page.locator(".clip button").filter(has_text="edit.mp4").click()
            page.wait_for_function("() => document.querySelector('video').readyState >= 1")
            page.click("#storeStill")
            expect(page.locator("#referenceState")).to_contain_text("Saved at")
            expect(page.locator("#still")).to_be_visible()
            page.click("#technical summary")
            page.click("#checkSound")
            expect(page.locator("#findings")).to_contain_text("Technical score v1")
            expect(page.locator("#findings")).to_contain_text("original first track")
            page.click("#technical summary")
            expect(page.locator("#proposals")).to_contain_text("boat")
            page.get_by_role("button", name="ORIGINAL · 2.12 s · v3", exact=True).click()
            expect(page.locator("video")).to_have_js_property("currentTime", 2.123)
            page.locator("#proposals").get_by_text("Accept", exact=True).click()
            page.click("#cancel")
            expect(page.locator("#tags")).to_be_empty()
            page.locator("#proposals").get_by_text("Accept", exact=True).click()
            page.click("#apply")
            expect(page.locator("#tags")).to_contain_text("boat")
            page.click("#keywordSources summary")
            expect(page.locator("#origins")).to_contain_text("boat · Approved model suggestion")
            page.click("#undo")
            expect(page.locator("#keywordSources")).to_be_hidden()
            expect(page.locator("#proposals")).to_contain_text("boat")
            page.locator("#proposals").get_by_text("Dismiss", exact=True).click()
            page.click("#apply")
            expect(page.locator("#suggestions")).to_be_hidden()
            page.click("#undo")
            expect(page.locator("#proposals")).to_contain_text("boat")
            page.wait_for_function("() => document.querySelector('video').readyState >= 1")
            page.evaluate("document.querySelector('video').currentTime = 1")
            page.keyboard.press("i")
            page.evaluate("document.querySelector('video').currentTime = 3")
            page.keyboard.press("o")
            page.check("#keeper")
            page.fill("#name", "Golden hour")
            page.fill("#keywords", "sunset, café")
            page.click("#preview")
            expect(page.locator("#summary")).to_contain_text("Golden hour")
            page.click("#cancel")
            page.click("#preview")
            page.click("#apply")
            expect(page.locator("#selects")).to_contain_text("Golden hour")
            page.fill("#filterTags", "CAFÉ")
            page.locator("#searchForm .primary").click()
            expect(page.locator(".clip")).to_have_count(1)
            expect(page.locator("video")).to_have_js_property("currentTime", 1)
            with page.expect_download() as download:
                page.click("#exportSelects")
            assert "Golden hour" in download.value.path().read_text()
            page.click("#archive")
            expect(page.locator("#doCopy")).to_be_disabled()
            page.click("#dismissArchive")
            assert not list(dest.iterdir())
            page.click("#archive")
            page.fill("#archiveText", "COPY")
            page.click("#doCopy")
            expect(page.locator("#status")).to_contain_text("1 of 1 file verified")
            assert (dest / "Demo" / "edit.mp4").read_bytes() == (
                dest.parent / "media" / "edit.mp4"
            ).read_bytes()
            page.click("#undo")
            expect(page.locator("#count")).to_have_text("0")
            page.fill("#filterTags", "")
            page.locator("#searchForm .primary").click()
            expect(page.locator(".clip")).to_have_count(2)
            page.check("#checkPage")
            page.fill("#keywords", "bulk")
            page.click("#preview")
            expect(page.locator("#summary div")).to_have_count(2)
            page.click("#apply")
            expect(page.locator("#tags")).to_contain_text("bulk")
            page.click("#keywordSources summary")
            expect(page.locator("#origins")).to_contain_text("bulk · Manual")
            page.click("#undo")
            expect(page.locator("#tags")).to_be_empty()
            page.fill("#keywords", "Sea")
            page.click("#preview")
            page.click("#apply")
            expect(page.locator("#tags")).to_contain_text("Sea")
            page.click("#mergePanel summary")
            page.fill("#oldKeyword", "sea")
            page.fill("#newKeyword", "Ocean")
            page.click("#merge")
            expect(page.locator("#summary")).to_contain_text("Ocean")
            page.click("#apply")
            expect(page.locator("#tags")).to_contain_text("Ocean")
            page.click("#undo")
            expect(page.locator("#tags")).to_contain_text("Sea")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.close()
        finally:
            server.shutdown()
            thread.join()


def check_workspace(browser, original):
    """A new catalog, an exact pair, explicit rejection and a read-only cleanup plan."""
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        root = base / "clips"
        root.mkdir()
        for name in ("a.mp4", "b.mp4"):
            shutil.copyfile(original, root / name)
        args = parser().parse_args(
            [
                "web",
                "--workspace",
                "--volume",
                "Trial",
                "--scan-folder",
                str(root),
                "--work-dir",
                str(base / "db"),
            ]
        )
        with Server(run(args)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            page = browser.new_page()
            page.set_default_timeout(8000)
            try:
                page.goto(f"{server.origin}/#{server.token}")
                page.click("#scan")
                expect(page.locator("#files")).to_have_text("2 clips", timeout=15000)
                page.click("#library")
                page.select_option("#sort", "largest")
                expect(page.locator(".clip button")).to_have_count(2)
                page.check("#checkPage")
                expect(page.locator("#checkedCount")).to_contain_text("2 checked")
                page.click("#clearChecked")
                page.click(".workspaceHome")
                page.click("#storage")
                page.get_by_role("button", name="Build queue").click()
                expect(page.locator(".storageRow")).to_have_count(1)
                page.get_by_role("button", name="Compare clips").click()
                candidate = page.locator(".pairPane").last
                page.once("dialog", lambda prompt: prompt.accept())
                candidate.get_by_role("button", name="Reject").click()
                expect(page.locator(".pairFeedback")).to_contain_text("B is saved as Reject")
                page.locator(".pairReview").get_by_role("button", name="Close").click()
                expect(page.locator(".storageRow")).to_contain_text("Reject")
                page.locator(".storageReview").get_by_role("button", name="Close").click()
                page.click(".workspaceHome")
                expect(page.locator("#reject")).to_have_text("1")
                page.click("#cleanup")
                page.get_by_text("Review batch and whole-clip rejects").click()
                page.locator(".batchEntry input").first.check()
                page.get_by_role("button", name="Verify selected").click()
                expect(page.locator("#basketBody")).to_contain_text("Verified exact survivor")
                expect(page.locator("#basketBody")).to_contain_text("Preview only")
                expect(page.get_by_role("button", name="Quarantine selected")).to_have_count(0)
                assert all(
                    (root / name).read_bytes() == original.read_bytes()
                    for name in ("a.mp4", "b.mp4")
                )
            finally:
                page.close()
                server.shutdown()
                thread.join()


def check_reconnect(browser, original, *, pick_range=False):
    """Restore the selected range without opening an unrelated result."""
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        root = base / "clips"
        root.mkdir()
        for name in ("first.mp4", "selected.mp4"):
            shutil.copyfile(original, root / name)

        def invoke(*cmd):
            return run(
                parser().parse_args([*cmd, "--volume", "Trial", "--work-dir", str(base / "db")])
            )

        invoke("scan", str(root), "--profile", "light")
        frame_paths = {}
        for clip in invoke("find")["items"]:
            invoke("tag", "add", clip["id"], "--tag", "sun", "--in", "1", "--out", "2")
            invoke("tag", "add", clip["id"], "--tag", "sea", "--in", "4", "--out", "6")
            if not pick_range:
                at = "1" if clip["path"] == "first.mp4" else "4"
                result = run(
                    parser().parse_args(
                        ["reference", clip["id"], "--at", at, "--work-dir", str(base / "db")]
                    )
                )
                frame_paths[clip["path"]] = Path(result["reference"])
        with Server(invoke("web", "--library"), library_only=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            page = browser.new_page()
            opened = []
            sheets = []
            previews = []

            def track(req):
                if "/media/" in req.url:
                    opened.append(req.url)
                elif req.url.endswith("/api/library") and req.method == "POST":
                    body = req.post_data_json
                    if body["action"] == "reference-sheet":
                        sheets.append(body["ids"])
                    elif body["action"] == "reference":
                        previews.append(body["id"])

            page.on("request", track)
            try:
                away = root.rename(base / "away")
                page.goto(f"{server.origin}/#{server.token}")
                expect(page.locator(".clip button")).to_have_count(2)
                page.fill("#filterTags", "sea")
                page.click("#options summary")
                page.locator("#offlineOnly").check()
                if pick_range:
                    same = page.get_by_role("checkbox", name="Match within one saved range")
                    expect(same).to_be_visible(timeout=1500)
                    same.check()
                    expect(page.locator("#save")).to_be_disabled()
                    page.fill("#filterTags", "sun, sea")
                    page.click("#searchForm .primary")
                    expect(page.locator("#clips")).to_contain_text("No matches")
                    same.uncheck()
                    expect(page.locator("#save")).to_be_enabled()
                    page.click("#searchForm .primary")
                    expect(page.locator(".clip button")).to_have_count(2)
                    same.check()
                    page.fill("#filterTags", "sea")
                page.click("#searchForm .primary")
                page.wait_for_function("() => active?.seek === 4")
                expect(page.locator(".clip button").last).to_contain_text("Match · 4–6 s · sea")
                page.locator(".clip button").last.click()
                expect(page.locator("#title")).to_have_text("selected.mp4")
                if not pick_range:
                    expect(page.locator(".clip button").last).to_contain_text("Saved frame")
                    pin = page.locator("#pinStill")
                    unpin = page.get_by_role("button", name="Unpin frame", exact=True)
                    still = page.locator("#still")
                    pinned = page.get_by_label("Pinned saved frame", exact=True)
                    caption = page.locator("#pinnedFrame").get_by_text(
                        "Trial · selected.mp4", exact=True
                    )
                    auto = page.get_by_role("checkbox", name="Preview on offline selection")
                    expect(auto).not_to_be_checked(timeout=1500)
                    assert not previews
                    expect(pin).to_be_hidden()
                    page.click("#readStill")
                    expect(still).to_be_visible()
                    expect(pin).to_have_text("Pin saved frame")
                    pin.click()
                    expect(pinned).to_be_visible()
                    expect(caption).to_be_visible()
                    snapshot = still.evaluate("(canvas) => canvas.toDataURL()")
                    assert pinned.evaluate("(canvas) => canvas.toDataURL()") == snapshot

                    browse = page.get_by_role("button", name="Browse saved frames")
                    sheet = page.get_by_role("dialog", name="Saved frames on this page")
                    expect(browse).to_be_visible()
                    expect(sheet).to_be_hidden()
                    assert not sheets
                    browse.click()
                    expect(sheet.locator("canvas:visible")).to_have_count(2)
                    expect(sheet.get_by_role("button", name="Trial · first.mp4")).to_contain_text(
                        "4–6 s"
                    )
                    assert len(sheets) == 1 and len(sheets[0]) == 2
                    page.keyboard.press("Escape")
                    expect(sheet).to_be_hidden()
                    expect(browse).to_be_focused()
                    assert page.locator("#savedFrameSheet canvas").count() == 0

                    frame = frame_paths["first.mp4"]
                    withheld = frame.rename(base / "withheld-frame")
                    browse.click()
                    missing = sheet.get_by_role("button", name="Trial · first.mp4")
                    expect(missing).to_contain_text("Frame unavailable")
                    expect(sheet.locator("canvas:visible")).to_have_count(1)
                    missing.click()
                    expect(sheet).to_be_hidden()
                    expect(page.locator("#title")).to_have_text("first.mp4")
                    assert pinned.evaluate("(canvas) => canvas.toDataURL()") == snapshot
                    assert not opened
                    withheld.rename(frame)

                    auto.check()
                    assert len(previews) == 1
                    page.fill("#search", "first.mp4")
                    page.click("#searchForm .primary")
                    expect(page.locator(".clip button")).to_have_count(1)
                    expect(page.locator("#title")).to_have_text("first.mp4")
                    expect(caption).to_be_visible()
                    expect(pin).to_be_hidden()
                    expect(still).to_be_hidden()
                    assert len(previews) == 1
                    page.locator(".clip button").first.click()
                    expect(still).to_be_visible()
                    assert len(previews) == 2 and previews[0] != previews[1]
                    expect(pin).to_have_text("Replace pinned frame")
                    second_frame = still.evaluate("(canvas) => canvas.toDataURL()")
                    assert second_frame != snapshot
                    assert pinned.evaluate("(canvas) => canvas.toDataURL()") == snapshot
                    pin.click()
                    expect(page.locator("#pinnedName")).to_have_text("Trial · first.mp4")
                    assert pinned.evaluate("(canvas) => canvas.toDataURL()") == second_frame
                    unpin.click()
                    expect(pinned).to_be_hidden()
                    expect(pinned).to_have_js_property("width", 0)
                    expect(page.locator("#pinnedName")).to_be_empty()
                    expect(still).to_be_visible()
                    assert not opened
                    auto.uncheck()
                    page.fill("#search", "")
                    page.click("#searchForm .primary")
                    expect(page.locator(".clip button")).to_have_count(2)
                    page.locator(".clip button").last.click()
                    expect(still).to_be_hidden()
                    assert len(previews) == 2
                reconnect = page.locator("#reconnect")
                expect(reconnect).to_be_visible(timeout=2000)
                position = page.locator("#reconnectRange")
                if pick_range:
                    expect(position).to_be_visible(timeout=2000)
                    expect(position.locator('option[value="0"]')).to_contain_text("1–2 s · sun")
                    position.select_option("0")
                    page.locator(".clip button").first.click()
                    expect(position).to_have_value("")
                    page.locator(".clip button").last.click()
                    position.select_option("0")
                reconnect.click()
                expect(page.locator("#status")).to_be_visible()
                expect(reconnect).to_be_enabled()
                expect(position).to_have_value("0" if pick_range else "")
                assert not opened
                away.rename(root)
                page.fill("#filterTags", "an unsubmitted edit")
                reconnect.click()
                expect(page.locator("video")).to_have_js_property(
                    "currentTime", 1 if pick_range else 4
                )
                expect(page.locator("video")).to_have_js_property("paused", True)
                expect(position).to_be_hidden()
                expect(page.locator(".clip button").last).to_contain_text("Match · 4–6 s · sea")
                expect(page.locator("#title")).to_have_text("selected.mp4")
                expect(page.locator("#offlineOnly")).not_to_be_checked()
                expect(reconnect).to_be_hidden()
                expect(page.locator("#selects button")).to_have_count(2)
                assert opened
            finally:
                page.close()
                server.shutdown()
                thread.join()


def check_frame_groups(browser, original):
    """Only the latest visible group loads after a pending sheet request."""
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        root = base / "clips"
        root.mkdir()
        for i in range(10):
            shutil.copyfile(original, root / f"clip-{i}.mp4")

        def invoke(*cmd):
            return run(parser().parse_args([*cmd, "--work-dir", str(base / "db")]))

        invoke("scan", str(root), "--volume", "Trial", "--profile", "light")
        ids = [clip["id"] for clip in invoke("find", "--volume", "Trial")["items"]]
        for uid in ids:
            invoke("reference", uid, "--at", "1")
        with Server(invoke("web", "--volume", "Trial", "--library"), library_only=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            page = browser.new_page()
            # Record dispatch synchronously while Playwright holds the first request.
            page.add_init_script("""
                window.sheetLoads = [];
                const fetchLibrary = window.fetch;
                window.fetch = (url, options) => {
                  if (url === "/api/library") {
                    const body = JSON.parse(options.body);
                    if (body.action === "reference-sheet") window.sheetLoads.push(body.ids);
                  }
                  return fetchLibrary(url, options);
                };
            """)
            held = []

            def delay_first(route):
                if route.request.post_data_json["action"] == "reference-sheet" and not held:
                    held.append(route)
                else:
                    route.continue_()

            page.route("**/api/library", delay_first)
            try:
                page.goto(f"{server.origin}/#{server.token}")
                browse = page.get_by_role("button", name="Browse saved frames")
                sheet = page.get_by_role("dialog", name="Saved frames on this page")
                next_group = sheet.get_by_role("button", name="Next group")
                last = sheet.get_by_role("button", name="Trial · clip-9.mp4")
                browse.click()
                next_group.click()
                expect(last).to_be_visible()
                sheet.get_by_role("button", name="Previous group").click()
                page.keyboard.press("Escape")
                browse.click()
                next_group.click()
                expect(last).to_be_visible()
                assert page.evaluate("window.sheetLoads") == [ids[:9]]
                expect(last).to_be_disabled()
                held[0].continue_()
                expect(sheet.locator("canvas")).to_have_count(1)
                expect(last).to_be_enabled()
                assert page.evaluate("window.sheetLoads") == [ids[:9], ids[9:]]
                last.click()
                expect(sheet).to_be_hidden()
                expect(page.locator("#title")).to_have_text("clip-9.mp4")
                page.wait_for_function(
                    "() => document.querySelector('video').currentSrc.includes('/media/')"
                )
            finally:
                page.close()
                server.shutdown()
                thread.join()


def check_incomplete_scan(browser, original):
    """An unfinished scan leaves text and saved moments available without playback."""
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder).resolve()
        root = home / "clips"
        root.mkdir()
        shutil.copyfile(original, root / "take.mp4")
        args = ["--volume", "Trial", "--work-dir", str(home / "work")]

        def invoke(*cmd):
            return run(parser().parse_args([*cmd, *args]))

        invoke("scan", str(root), "--profile", "light")
        uid = invoke("find")["items"][0]["id"]
        invoke("tag", "add", uid, "--in", "1", "--out", "2", "--tag", "coast")
        assert not invoke("scan", str(root), "--max-seconds", "0")["complete"]

        def visit(online):
            with Server(invoke("web", "--library"), library_only=True) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                page = browser.new_page()
                requested = []
                page.on(
                    "request",
                    lambda req: requested.append(req.url) if "/media/" in req.url else None,
                )
                try:
                    page.goto(f"{server.origin}/#{server.token}")
                    if online:
                        expect(page.locator(".clip small")).to_contain_text("Online")
                        page.fill("#filterTags", "coast")
                        page.locator("#searchForm .primary").click()
                        expect(page.locator("video")).to_have_js_property("currentTime", 1)
                        page.locator("#selects button").click()
                        page.wait_for_function(
                            "() => document.querySelector('video').currentTime > 1"
                        )
                        assert requested
                        return
                    expect(page.locator(".clip small")).to_contain_text("Scan incomplete")
                    expect(page.locator(".clip input")).to_be_disabled()
                    expect(page.locator("#offline")).to_contain_text("finish a scan")
                    expect(page.locator("#reconnect")).to_be_hidden()
                    expect(page.locator("#selects button")).to_contain_text("coast")
                    expect(page.locator("#selects button")).to_be_disabled()
                    expect(page.locator("#editor")).to_be_hidden()
                    expect(page.locator("#openPlayer")).to_be_hidden()
                    assert not requested
                finally:
                    page.close()
                    server.shutdown()
                    thread.join()

        visit(False)
        assert invoke("scan", str(root))["complete"]
        (match,) = invoke("find", "--tag", "coast")["items"]
        assert match["online"] and match["id"] == uid and match["seek"] == 1
        visit(True)


def check_takes(browser, original):
    """Two-at-a-time review of three related takes, damaged media and intentional darkness."""
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        root = base / "examples"
        root.mkdir()
        for name, effect in [
            ("left", "drawbox=x=10:y=40:w=60:h=60:color=white:t=fill:enable='gte(t,3)'"),
            ("right", "drawbox=x=230:y=40:w=60:h=60:color=black:t=fill:enable='gte(t,3)'"),
            ("crop", "crop=256:144"),
        ]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-v",
                    "error",
                    "-n",
                    "-threads",
                    "1",
                    "-i",
                    original,
                    "-t",
                    "6",
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:1" if name == "crop" else "0:a:0",
                    "-vf",
                    effect,
                    "-c:v",
                    "libx264",
                    "-threads",
                    "1",
                    "-c:a",
                    "copy",
                    root / (name + ".mp4"),
                ],
                check=True,
                timeout=30,
            )
        message = "Keep this recording for the interview and listen to the closing line"
        filters = subprocess.check_output(["ffmpeg", "-hide_banner", "-filters"], timeout=10)
        if b" flite " in filters:
            sound = ["-f", "lavfi", "-i", "flite=text=" + message]
            print("Synthetic dialogue via FFmpeg flite", flush=True)
        elif shutil.which("say"):
            voice = base / "line.aiff"
            subprocess.run(["say", "-o", voice, message], check=True, timeout=30)
            sound = ["-i", voice]
            print("Synthetic dialogue via local speech synthesis", flush=True)
        else:
            print("Speech synthesis unavailable. Tone-only rehearsal.", flush=True)
            sound = ["-f", "lavfi", "-i", "sine=frequency=440:duration=5"]
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-v",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=320x180:r=12:d=6",
                *sound,
                "-t",
                "6",
                "-af",
                "apad",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                root / "dark.mp4",
            ],
            check=True,
            timeout=30,
        )
        (root / "damaged.mp4").write_bytes(b"truncated")
        before = {p: p.read_bytes() for p in root.iterdir()}

        def invoke(*cmd):
            return run(parser().parse_args([*cmd, "--work-dir", str(base / "work")]))

        scan = invoke("scan", str(root), "--profile", "light", "--volume", "Takes")
        assert scan["complete"] and set(scan["recording_issues"]) == {"damaged.mp4"}
        ids = {item["path"]: item["id"] for item in invoke("find")["items"]}
        invoke("decide", ids["left.mp4"], "--protect")
        invoke("tag", "add", ids["dark.mp4"], "--in", "0", "--out", "1", "--name", "Opening")
        invoke("tag", "add", ids["dark.mp4"], "--in", "2", "--out", "4", "--notes", "Final line")
        with Server(invoke("web", "--library", "--volume", "Takes"), library_only=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(f"{server.origin}/#{server.token}")
                expect(page.locator(".clip")).to_have_count(5)
                page.locator(".clip button").filter(has_text="damaged.mp4").click()
                expect(page.locator("#facts")).to_contain_text("damaged, unsupported, not readable")
                expect(page.locator("#openPlayer")).to_be_hidden()
                page.locator(".clip button").filter(has_text="dark.mp4").click()
                expect(page.locator("#openPlayer")).to_be_visible()
                page.click("#technical summary")
                page.click("#checkSound")
                expect(page.locator("#findings")).to_contain_text("underexposure", timeout=20000)
                expect(page.locator("#findings")).to_contain_text("sound present")
                page.locator("#findings button").filter(has_text="sound present").first.press(
                    "Enter"
                )
                page.wait_for_function("() => !document.querySelector('video').paused")

                def select(name):
                    return page.get_by_label("Select " + name + ".mp4", exact=True)

                for name in ("left", "right", "crop"):
                    select(name).check()
                expect(page.locator("#pair")).to_be_disabled()
                select("crop").uncheck()
                page.locator("#pair").press("Enter")
                expect(page.locator(".pairPane").first).to_contain_text("Protected")
                expect(page.get_by_label("Playback link")).to_have_value("separate")
                expect(page.locator(".pairGaps").first).to_contain_text("unchecked")
                page.get_by_label("Position A").press("End")
                page.get_by_label("Position B").press("End")
                page.once("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button", name="Verify bytes").press("Enter")
                expect(page.locator(".pairFeedback")).to_contain_text("differ")
                page.keyboard.press("Escape")
                select("right").uncheck()
                select("crop").check()
                page.locator("#pair").press("Enter")
                expect(page.locator(".pairPane").last).to_contain_text("256×144")
                page.get_by_role("button", name="Keep B").press("Enter")
                expect(page.locator(".pairFeedback")).to_contain_text("B is saved as Keep")
                page.keyboard.press("Escape")
                page.reload()
                expect(page.locator(".clip button").filter(has_text="crop.mp4")).to_contain_text(
                    "Keep"
                )
                page.fill("#search", "final line")
                page.locator("#searchForm .primary").click()
                expect(page.locator(".clip")).to_have_count(1)
                expect(page.locator("#title")).to_have_text("dark.mp4")
                expect(page.locator("video")).to_have_js_property("currentTime", 2)
                assert not errors, errors
                page.close()
            finally:
                server.shutdown()
                thread.join()
        assert {p: p.read_bytes() for p in root.iterdir()} == before
        results = {r["path"]: r["data"]["choice"] for r in invoke("find")["items"]}
        assert results["left.mp4"] == "protected" and results["crop.mp4"] == "keep"
        assert results["right.mp4"] == "undecided"


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        root = Path(folder) / "media"
        root.mkdir()
        fixture(root)
        before = {p: p.read_bytes() for p in root.iterdir()}
        args = ["--volume", "Demo", "--work-dir", str(root.parent / "work")]
        run(parser().parse_args(["scan", str(root), "--profile", "light", *args]))
        session = run(parser().parse_args(["web", *args]))
        with Server(session, allow_cleanup=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = playwright.chromium.launch(executable_path=os.getenv("CHROME_PATH"))
                check_batch(browser, root / "master.mp4")
                check_batch(browser, root / "master.mp4", refresh=True)
                check_takes(browser, root / "master.mp4")
                check_incomplete_scan(browser, root / "master.mp4")
                check_reconnect(browser, root / "master.mp4")
                check_reconnect(browser, root / "master.mp4", pick_range=True)
                check_frame_groups(browser, root / "master.mp4")
                check_workspace(browser, root / "master.mp4")
                check_library(browser, args)
                check(browser.new_page(), server)
            finally:
                server.shutdown()
                thread.join()
        assert before == {p: p.read_bytes() for p in root.iterdir() if p.is_file()}
        check_purge(browser, args, root, False)
        assert before == {p: p.read_bytes() for p in root.iterdir() if p.is_file()}
        run(parser().parse_args(["scan", str(root), "--profile", "light", *args]))
        session = run(parser().parse_args(["web", *args]))
        key = next(key for key, item in session.items.items() if item["kind"] == "repeat")
        session.mark({"key": key, "revision": 0, "choice": "trim", "trim": [1, 3]})
        service = Cleanup(session, True)
        file = service.preview()["files"][0]
        service.commit({"ticket": file["ticket"], "confirm": "APPLY"})
        edited = root / file["output"]
        expected = edited.read_bytes()
        check_purge(browser, args, root, True)
        assert edited.read_bytes() == expected
        assert (root / "master.mp4").read_bytes() == before[root / "master.mp4"]
        browser.close()
    print("Browser review, recovery and purge checks passed.")


if __name__ == "__main__":
    main()
