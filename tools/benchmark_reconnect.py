"""Exercise a scripted four-clip review and offline browser replay on disposable media."""

import argparse
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from pyvidsort.cli import parser, run
from pyvidsort.resources import usage
from pyvidsort.web import Server
from tools.benchmark_similarity import state

BASE = "base.mp4"
COPY = "renamed.mp4"
DUB = "dub.mp4"
OPENING = "opening.mp4"
TAG = "after-dark"
START, END = 10, 14


def encode(*args):
    subprocess.run(
        ["ffmpeg", "-nostdin", "-n", "-v", "error", "-filter_threads", "1", *args],
        check=True,
        timeout=45,
        stdout=subprocess.DEVNULL,
    )


def versions(root):
    with (root / BASE).open("rb") as master, (root / COPY).open("xb") as copy:
        shutil.copyfileobj(master, copy)
    encode(
        "-i",
        root / BASE,
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=1600:duration=20",
        "-map",
        "0:V:0",
        "-map",
        "1:a:0",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-ac",
        "2",
        "-threads",
        "1",
        "-shortest",
        root / DUB,
    )


def generate(root):
    root.mkdir()
    for name, video, duration in (
        (BASE, "testsrc2=s=384x216:r=12:d=10", 10),
        (
            OPENING,
            "color=black:s=384x216:r=12:d=8[b];testsrc2=s=384x216:r=12:d=8[v];[b][v]concat=n=2:v=1:a=0",
            16,
        ),
    ):
        encode(
            "-f",
            "lavfi",
            "-i",
            video,
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-c:v",
            "libx264",
            "-g",
            "12",
            "-sc_threshold",
            "0",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-threads",
            "1",
            root / name,
        )
    versions(root)


def stream_digest(path, selector):
    # Independent of the visual matcher. Hash the copied compressed packets.
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-threads",
            "1",
            "-i",
            path,
            "-map",
            selector,
            "-c",
            "copy",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    assert result.stdout.startswith(b"SHA256=")
    return result.stdout.strip()


def lighting(segments):
    """Two predeclared exposure checks. Unknown coverage is never a pass."""
    hits = misses = false_alarms = unknown = 0
    for at, expected in ((4.5, True), (10.5, False)):
        row = next((s for s in segments if s["start"] <= at < s["end"]), None)
        if not row or row["state"] == "unknown":
            unknown += 1
            continue
        flag = "underexposure" in row["flags"]
        hits += flag and expected
        misses += expected and not flag
        false_alarms += flag and not expected
    return {
        "checks": 2,
        "hits": hits,
        "misses": misses,
        "false_alarms": false_alarms,
        "unknown": unknown,
    }


def elapsed(start):
    return round(time.monotonic() - start, 5)


def counters(start, cpu):
    return {"wall_seconds": elapsed(start), "cpu_seconds": round(usage()[0] - cpu, 5)}


def pair_counts(pairs):
    """Keep exact and visual denominators independent. Weak pairs earn no credit."""
    actual = {tuple(sorted(p)) for p in pairs}
    exact = tuple(sorted((BASE, COPY)))
    expected = {tuple(sorted((p, DUB))) for p in (BASE, COPY)}
    actual.discard(exact)
    hits = len(actual & expected)
    return {
        "hits": hits,
        "false_positives": len(actual - expected),
        "misses": len(expected - actual),
        "precision": hits / len(actual) if actual else None,
        "recall": hits / len(expected),
    }


def prepare(invoke, root):
    start, cpu = time.monotonic(), usage()[0]
    scan = invoke("scan", root, "--profile", "light")
    assert scan["files"] == 4 and scan["complete"]
    exact = invoke("duplicates", "--exact")
    actual = {
        tuple(sorted(p))
        for g in exact["groups"]
        for p in itertools.combinations([g["keeper"], *g["copies"]], 2)
    }
    assert actual == {tuple(sorted((BASE, COPY)))} and exact["complete"]
    goal = (root / BASE).stat().st_size
    queue = invoke("review", "--list", "--goal", goal, "--prefer", BASE)
    assert queue["verified_bytes"] == goal and not queue["remaining_bytes"]
    items = {i["path"]: i["id"] for i in invoke("find")["items"]}
    invoke("decide", items[COPY], "--reject")
    invoke("decide", items[BASE], "--keep")
    decisions = {i["path"]: i["data"]["choice"] for i in invoke("find")["items"]}
    assert decisions[BASE] == "keep" and decisions[COPY] == "reject"
    decision_cost = counters(start, cpu)

    similar = invoke("duplicates", "--similar")
    assert similar["complete"] and not similar["truncated"]
    near = pair_counts([p["paths"] for p in similar["pairs"]])
    compare = invoke("compare", BASE, DUB, "--overlap", "--audio")
    assert compare["complete"]
    match = compare["matches"][0] if compare["matches"] else None
    invoke("decide", items[DUB], "--protect")
    quality = invoke("quality", "--segments")
    assert quality["complete"] and quality["scored"] == 4
    segments = next(c["segments"] for c in quality["clips"] if c["path"] == OPENING)
    invoke("decide", items[OPENING], "--keep")
    invoke("tag", "add", items[OPENING], "--tag", "opening", "--in", 0, "--out", 1)
    invoke("tag", "add", items[OPENING], "--tag", TAG, "--in", START, "--out", END)
    final = {i["path"]: i["data"] for i in invoke("find")["items"]}
    assert final[OPENING]["range_hold"]
    choices = {p: d["choice"] for p, d in final.items()}
    assert choices == {BASE: "keep", COPY: "reject", DUB: "protected", OPENING: "keep"}
    return {
        "clips": 4,
        "exact_hits": 1,
        "exact_misses": 0,
        "false_exact": 0,
        "scripted_goal": {**decision_cost, "logical_bytes": goal, "freed_bytes": 0},
        "visual": near,
        "weak_pairs": len(similar["weak_pairs"]),
        "sound": match["audio"] if match else "inconclusive",
        "overlap": match["a"] if match else None,
        "underexposure": lighting(segments),
        "opening": [
            {k: s[k] for k in ("start", "end", "flags", "state", "score")} for s in segments
        ],
        "choices": choices,
    }


def replay(browser, session, disconnect):
    from playwright.sync_api import expect

    with Server(session, library_only=True) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        page = browser.new_page()
        page.set_default_timeout(12000)
        requests = []

        def local(route):
            if not route.request.url.startswith(server.origin + "/"):
                route.abort()
                return
            if route.request.url.startswith(server.origin + "/media/"):
                requests.append(time.monotonic())
            route.continue_()

        try:
            page.route("**/*", local)
            with disconnect():
                # Open a fresh library page only after the drive is gone.
                page.goto(f"{server.origin}/#{server.token}")
                expect(page.locator(".clip")).to_have_count(4)
                page.fill("#filterTags", TAG)
                start = time.monotonic()
                page.click("#searchForm .primary")
                expect(page.locator(".clip")).to_have_count(1)
                expect(page.locator("#title")).to_have_text(OPENING)
                expect(page.locator("#offline")).to_be_visible()
                expect(page.locator("#selects button").last).to_be_disabled()
                assert not requests
                offline = elapsed(start)
            # Repeat the search in the same tab with the same tag and device.
            start = time.monotonic()
            page.click("#searchForm .primary")
            expect(page.locator("#offline")).to_be_hidden()
            page.wait_for_function(
                """start => {
                  const v = document.querySelector('video');
                  return v.readyState >= 2 && !v.seeking && Math.abs(v.currentTime-start) < 0.1
                }""",
                arg=START,
            )
            ready = elapsed(start)
            assert requests and requests[0] >= start
            video = page.locator("video")
            at = video.evaluate("v => v.currentTime")
            presented = video.evaluate(
                """async (v, target) => {
                v.muted = true
                await v.play()
                return new Promise((resolve, reject) => {
                  const timer = setTimeout(() => {v.pause(); reject(Error('Playback stalled'))}, 6000)
                  const tick = (_, frame) => {
                    if (frame.mediaTime < v.currentTime - 0.2 || frame.mediaTime < target) {
                      v.requestVideoFrameCallback(tick)
                      return
                    }
                    clearTimeout(timer)
                    v.pause()
                    resolve(frame.mediaTime)
                  }
                  v.requestVideoFrameCallback(tick)
                })
            }""",
                START + 0.4,
            )
            assert START <= at < presented < END
            return {
                "offline_search_seconds": offline,
                "offline_media_requests": 0,
                "seek_ready_seconds": ready,
                "seek_seconds": at,
                "presented_seconds": presented,
            }
        finally:
            page.close()
            server.shutdown()
            thread.join()


def trial(browser, root, home, disconnect):
    before = state(root)
    recordings = {BASE, COPY, DUB, OPENING}
    # macOS can create AppleDouble companions on exFAT even for plain byte
    # writes. Include them in the integrity check but never as recordings.
    assert recordings <= before.keys() <= recordings | {"._" + name for name in recordings}
    assert before[BASE][1] == before[COPY][1]
    assert len({before[name][1] for name in recordings}) == 3
    assert stream_digest(root / BASE, "0:V:0") == stream_digest(root / DUB, "0:V:0")
    assert stream_digest(root / BASE, "0:a:0") != stream_digest(root / DUB, "0:a:0")
    assert not home.exists()
    cli = parser()

    def invoke(*args):
        result = run(
            cli.parse_args([*map(str, args), "--work-dir", str(home), "--volume", "Trial"])
        )
        if isinstance(result, dict) and result.get("errors"):
            raise RuntimeError("Incomplete walkthrough stage.")
        return result

    start, cpu = time.monotonic(), usage()[0]
    result = prepare(invoke, root)
    result["review"] = counters(start, cpu)
    result["replay"] = replay(browser, invoke("web", "--library"), disconnect)
    assert state(root) == before
    result["source_changes"] = 0
    result["companion_checks"] = len(before) - 4
    result["catalog_bytes"] = (home / "catalog.sqlite").stat().st_size
    result["review_bytes"] = (home / "review.sqlite").stat().st_size
    return result


@contextmanager
def missing(root):
    away = root.with_name("away")
    root.rename(away)
    try:
        yield
    finally:
        away.rename(root)


def check_generated(label, report):
    """Expose the measurements even if a generated signal check fails."""
    print(json.dumps({label: report}), flush=True)
    near = report["visual"]
    assert near["hits"] == 2 and near["false_positives"] == near["misses"] == 0
    assert report["sound"] == "possible soundtrack conflict"
    exposure = report["underexposure"]
    assert exposure["hits"] == 1 and not (
        exposure["misses"] or exposure["false_alarms"] or exposure["unknown"]
    )
    assert any(
        segment["state"] == "good" and segment["start"] <= START and END <= segment["end"]
        for segment in report["opening"]
    )


def main():
    from playwright.sync_api import sync_playwright

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--images", action="store_true", help="also test generated macOS disk images")
    args = p.parse_args()
    if not __debug__ or (args.images and sys.platform != "darwin"):
        raise SystemExit("Enable assertions and use --images only on macOS.")
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        base = Path(folder).resolve()
        root = base / "media"
        generate(root)
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_PATH"))
        try:
            check_generated("folder", trial(browser, root, base / "work", lambda: missing(root)))
            if args.images:
                for fs in ("ExFAT", "APFS"):
                    check_generated(fs, image_trial(browser, root, fs))
        finally:
            browser.close()


def image_trial(browser, source, fs):
    from tools.benchmark_macos import Image, command

    # Never recurse into a mount on failure. Remove only the new, detached image tree.
    base = Path(tempfile.mkdtemp(prefix="pyvidsort-replay-", dir="/private/tmp"))
    image = Image(base, fs)
    try:
        command(
            "/usr/bin/hdiutil",
            "create",
            "-size",
            "256m",
            "-fs",
            fs,
            "-volname",
            image.name,
            image.path,
        )
        image.attach()
        root = image.mount / "clips"
        root.mkdir()
        # Write independent copies without copying extended attributes.
        for name in (BASE, COPY, DUB, OPENING):
            with (source / name).open("rb") as src, (root / name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
        return trial(browser, root, base / "work", image.offline)
    finally:
        if image.attached:
            image.detach()
        shutil.rmtree(base)


if __name__ == "__main__":
    main()
