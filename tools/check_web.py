"""Opt-in browser test. Run from a checkout with python -m tools.check_web."""

import json
import os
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
from test_redundancy import frames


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
    page.click("#inspect")
    expect(page.locator(".pairPane video")).to_have_count(2)
    page.wait_for_function(
        "() => [...document.querySelectorAll('.pairPane video')].every(v=>v.readyState>=2)"
    )
    page.locator(".pairPane").first.get_by_text("Unchecked head", exact=False).first.click()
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
    page.keyboard.press("Escape")
    expect(page.locator(".pairReview")).to_have_count(0)
    page.click("#laterClip")
    page.click("#clipConfirm")
    expect(page.locator("#wholeState")).to_contain_text("later")
    expect(page.locator("#rejectClip")).to_be_disabled()
    page.click("#moreFilters summary")
    page.fill("#minimum", "100")
    expect(page.locator(".entry")).to_have_count(0)
    page.fill("#minimum", "0")
    page.select_option("#wholeFilter", "later")
    expect(page.locator(".entry")).to_have_count(1)
    page.select_option("#wholeFilter", "")
    page.click("#undoClip")
    expect(page.locator("#wholeState")).to_contain_text("undecided")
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
            expect(page.get_by_role("button", name="Pause after current recording")).to_be_visible()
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
                expect(page.locator("details[open]")).to_contain_text("prepared")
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


def check_library(browser, args):
    dest = Path(args[-1]).parent / "verified"
    dest.mkdir()
    session = run(parser().parse_args(["web", "--library", "--archive-dest", str(dest), *args]))
    # Seed a synthetic suggestion without accessing a runtime or downloading a model.
    clip = run(parser().parse_args(["find", *args]))["items"][0]["id"]
    with library.connect(session.home) as db, db:
        db.executescript(suggestions.SCHEMA)
        evidence = {
            "model": "test double",
            "prompt": "fixture",
            "digest": "0" * 64,
            "moments": [{"at": 2.0, "source": "original"}],
        }
        db.execute(
            "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
            ("a" * 24, clip, "boat", "subjects", json.dumps(evidence)),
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
            page.check("#checkPage")
            page.click("#pair")
            expect(page.get_by_label("Playback link")).to_have_value("separate")
            page.keyboard.press("Escape")
            page.uncheck("#checkPage")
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
            page.locator("#proposals button").first.click()
            expect(page.locator("video")).to_have_js_property("currentTime", 2)
            page.locator("#proposals").get_by_text("Accept", exact=True).click()
            page.click("#cancel")
            expect(page.locator("#tags")).to_be_empty()
            page.locator("#proposals").get_by_text("Accept", exact=True).click()
            page.click("#apply")
            expect(page.locator("#tags")).to_contain_text("boat")
            page.click("#undo")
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
            expect(page.locator("#status")).to_contain_text("1 of 1 files verified")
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
