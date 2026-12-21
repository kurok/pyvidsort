"""Opt-in browser test. Run from a checkout with python -m tools.check_web."""

import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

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
                check(browser.new_page(), server)
                browser.close()
            finally:
                server.shutdown()
                thread.join()
        assert before == {p: p.read_bytes() for p in root.iterdir() if p.is_file()}
    print("Browser review checks passed.")


if __name__ == "__main__":
    main()
