"""Time an offline shot lookup on temporary copies. Print aggregate observations only."""

import io
import json
import os
import secrets
import shutil
import stat
import sys
import tempfile
import threading
from contextlib import contextmanager, redirect_stderr
from pathlib import Path

from pyvidsort import catalog, media, references
from pyvidsort.cli import parser, run
from pyvidsort.web import Server
from tools.benchmark_reconnect import missing
from tools.benchmark_samples import generate
from tools.benchmark_similarity import state
from tools.evaluate_review import HELPERS, require, seconds
from tools.evaluate_tags import PrivateArgumentParser
from tools.trial_browser import add_browser_option, launch_browser
from tools.trial_report import run_with_report

LIMIT = 96 << 20


def inputs(paths):
    require(3 <= len(paths) <= 8)
    sources = {}
    seen = set()
    total = 0
    for path in paths:
        info = path.lstat()
        require(path.suffix.lower() in (".mp4", ".lrf"))
        require(stat.S_ISREG(info.st_mode) and info.st_size > 0)
        total += info.st_size
        key = (info.st_dev, info.st_ino)
        require(total <= LIMIT and key not in seen)
        seen.add(key)
        sources[path] = catalog.stamp(info)
    return sources


@contextmanager
def drive(base, apfs, *, image=None):
    if not apfs:
        root = base / "clips"
        yield root, lambda: missing(root)
        return

    from tools.benchmark_macos import Image

    if image is None:
        image = Image(base, "APFS")
    image.create()
    try:
        image.attach()
        yield image.mount / "clips", image.offline
    finally:
        if image.attached:
            image.detach()


def copy_clips(sources, root):
    """Give the trial library only bounded, numbered copies."""
    root.mkdir()
    for i, (path, stamp) in enumerate(sources.items(), 1):
        with (
            media.open_checked(path.parent, path.name, stamp) as src,
            (root / f"Shot-{i:02}.mp4").open("xb") as dst,
        ):
            remaining = os.fstat(src.fileno()).st_size
            require(remaining == json.loads(stamp)[2])
            while remaining:
                block = src.read(min(remaining, 1 << 20))
                require(block)
                dst.write(block)
                remaining -= len(block)


def prepare(sources, root, home):
    copy_clips(sources, root)
    cli = parser()

    def invoke(*args):
        with redirect_stderr(io.StringIO()):
            result = run(cli.parse_args([*map(str, args), "--work-dir", str(home)]))
        if isinstance(result, dict):
            require(not result.get("errors"))
        return result

    volume = ("--volume", "Lookup")
    scan = invoke("scan", root, *volume, "--profile", "light")
    require(scan["complete"] and scan["files"] == len(sources) and not scan["protected"])
    clips = sorted(invoke("find", *volume)["items"], key=lambda c: c["duration"] or 0)
    require(len(clips) == len(sources))
    trials = {}
    pictures = set()
    for i, item in enumerate(clips):
        uid, duration = item["id"], item["duration"]
        require(duration and duration >= 4)
        start, end = round(duration * 0.5, 3), round(duration * 0.75, 3)
        group = "shorter" if i < len(clips) // 2 else "longer"
        invoke("tag", "add", uid, "--tag", group, "--in", start, "--out", end)
        saved = invoke("reference", uid, "--at", start, "--cache-mib", 4)
        require(start <= saved["at"] < end)
        picture = references.read(home, uid)
        require(picture and picture not in pictures)
        pictures.add(picture)
        trials[uid] = {
            "picture": picture,
            "duration": round(duration),
            "group": group,
            "start": start,
            "end": end,
        }
    return invoke("web", *volume, "--library"), trials


def outcome(trials, target, answer, at, first_frame_seconds=None):
    chosen = answer["selected"]
    require(chosen is None or chosen in trials)
    require(at is None or chosen is not None and seconds(at) >= 0)
    require(first_frame_seconds is None or at is not None)
    helped = answer["helped"]
    require(isinstance(helped, list) and set(helped) <= set(HELPERS))
    require(len(set(helped)) == len(helped) and seconds(answer["elapsed"]) > 0)
    correct = chosen == target
    cue = trials[target]
    return {
        "clips": len(trials),
        "offline_seconds": round(answer["elapsed"], 3),
        "replay_first_frame_seconds": (
            round(seconds(first_frame_seconds), 3) if first_frame_seconds is not None else None
        ),
        "selected": chosen is not None,
        "correct_clip": correct,
        "replayed_in_range": correct and at is not None and cue["start"] <= at < cue["end"],
        "helped": {aid: aid in helped for aid in HELPERS},
    }


def summary(report):
    """Describe the result using only completed aggregate observations."""
    first_frame = report.get("replay_first_frame_seconds")
    if not report["selected"]:
        heading = "No clip selected"
    elif not report["correct_clip"]:
        heading = "Different clip selected"
    elif report["replayed_in_range"]:
        heading = "Matching shot replayed"
    elif first_frame is not None:
        heading = "Matching clip selected, replay outside target range"
    else:
        heading = "Matching clip selected, no frame observed"

    title = "Offline lookup result"
    if report.get("scripted"):
        title += " (automated rehearsal)"
    helped = report["helped"]
    aids = ", ".join(
        label
        for key, label in (
            ("keyword", "Keyword"),
            ("filter", "Filters"),
            ("thumbnail", "Saved frame"),
            ("notes", "Notes"),
            ("other", "Other"),
        )
        if helped.get(key) is True
    )
    lines = [title, heading]
    for label, duration in (
        ("Offline lookup time", report.get("offline_seconds")),
        ("Reconnect to first observed frame", first_frame),
    ):
        value = "unavailable" if duration is None else f"{duration:g} seconds"
        lines.append(f"{label} · {value}")
    lines.append(f"Selected aids · {aids or 'none'}")
    return "\n".join(lines)


def playback(page, uid):
    # Reopen the recorded choice after remount. Fields may contain an unsubmitted filter.
    return page.locator("video").evaluate(
        """async (v, uid) => {
        if (active?.id !== uid) return null;
        const started = performance.now();
        if (!await reconnectSelected() || active?.id !== uid) return null;
        v.muted = true;
        return new Promise((resolve) => {
            const finish = value => {clearTimeout(timer); v.pause(); resolve(value)};
            const timer = setTimeout(() => finish(null), 10000);
            const play = () => v.play().then(() =>
                v.requestVideoFrameCallback((_, frame) => {
                    const elapsed = (performance.now() - started) / 1000;
                    finish([frame.mediaTime, elapsed]);
                })
            ).catch(() => finish(null));
            if (v.readyState >= 2 && !v.seeking) play();
            else v.addEventListener("seeked", play, {once:true});
        })
    }""",
        uid,
    )


def read_saved_match(page, index, *, preview_on_select=False):
    page.locator(".clip button").nth(index).click()
    if not preview_on_select:
        # Selection resets the canvas and label before a fresh cache read.
        page.wait_for_function("""() =>
            document.querySelector('#still').width === 0 &&
            !document.querySelector('#referenceState').textContent
        """)
        page.click("#readStill")
    page.wait_for_function("""() => {
        const status = document.querySelector('#referenceState').textContent;
        return status && status !== 'Opening the saved frame…';
    }""")
    return page.locator("#still").evaluate("""saved => {
        const target = document.querySelector('#targetFrame');
        const ready = canvas => canvas && !canvas.hidden && canvas.width && canvas.height &&
            canvas.getClientRects().length;
        if (!ready(target) || !ready(saved)) return null;
        const sample = document.createElement('canvas');
        sample.width = target.width;
        sample.height = target.height;
        const ctx = sample.getContext('2d');
        ctx.drawImage(saved, 0, 0, sample.width, sample.height);
        const pixels = canvas => canvas.getContext('2d')
            .getImageData(0, 0, canvas.width, canvas.height).data;
        const expected = pixels(target), actual = pixels(sample);
        const painted = bytes => bytes.some((value, i) => i % 4 === 3 && value > 0);
        if (!painted(expected) || !painted(actual)) return null;
        return expected.every((value, i) => value === actual[i]);
    }""")


def scripted_lookup(page, expected_count, *, preview_on_select=False):
    page.click("#beginLookup")
    prompt = page.locator("#lookupBar p").inner_text()
    _, opening_quote, hint = prompt.partition("“")
    keyword, closing_quote, _ = hint.partition("”")
    require(opening_quote and keyword and closing_quote)
    page.fill("#filterTags", keyword)
    page.click("#searchForm .primary")
    page.wait_for_function(
        """word => !active && items.length && items.every(i =>
            i.data.ranges.some(range => range.keywords.includes(word)))""",
        arg=keyword,
    )
    require(page.locator(".clip button").count() == expected_count)
    frames = [
        read_saved_match(page, i, preview_on_select=preview_on_select)
        for i in range(expected_count)
    ]
    require(None not in frames)
    matches = [index for index, match in enumerate(frames) if match]
    require(
        len(matches) == 1
        and read_saved_match(page, matches[0], preview_on_select=preview_on_select) is True
    )
    page.click("#confirmLookup")
    for aid in ("keyword", "filter", "thumbnail"):
        page.check(f'input[value="{aid}"]')
    page.click("#finishLookup")


def observe(
    page, server, disconnect, trials, scripted, *, preview_on_select=False, show_progress=False
):
    target = secrets.choice(list(trials))
    cue = trials[target]
    attempts = []
    offline = True

    def local(route):
        req = route.request
        if not req.url.startswith(server.origin + "/"):
            return route.abort()
        if offline and req.url.startswith(server.origin + "/media/"):
            attempts.append(True)
            return route.abort()
        if req.method == "POST":
            body = req.post_data_json
            if body.get("action") not in ("find", "reference", "open", "origins") or body.get(
                "save"
            ):
                return route.abort()
        return route.continue_()

    page.set_default_timeout(15000)
    page.route("**/*", local)
    with disconnect():
        require(not catalog.online(server.session.root))
        page.goto(f"{server.origin}/#{server.token}")
        page.wait_for_function(
            "n => items.length === n && items.every(i => !i.online && i.complete)", arg=len(trials)
        )
        program = Path(__file__).with_name("lookup.js").read_text()
        page.evaluate(
            program,
            {
                **{k: cue[k] for k in ("picture", "duration", "group")},
                "preview_on_select": preview_on_select,
                "show_progress": show_progress,
            },
        )
        if scripted:
            scripted_lookup(
                page,
                sum(v["group"] == cue["group"] for v in trials.values()),
                preview_on_select=preview_on_select,
            )
        page.wait_for_function("() => !!window.lookupAnswer", timeout=600000, polling=250)
        answer = page.evaluate("() => window.lookupAnswer")
        require(not attempts and not catalog.online(server.session.root))
    offline = False
    frame = playback(page, answer["selected"]) if answer["selected"] else None
    at, first_frame_seconds = frame if frame is not None else (None, None)
    result = outcome(trials, target, answer, at, first_frame_seconds)
    require(not attempts)
    result["offline_media_requests"] = len(attempts)
    page.evaluate("result => window.showLookupResult(result)", result)
    if scripted:
        require(result["replayed_in_range"] and result["helped"]["thumbnail"])
        page.click("#endLookup")
    page.wait_for_function("() => window.lookupDone", timeout=120000, polling=250)
    return result


def trial(
    base,
    browser,
    sources,
    apfs,
    scripted,
    *,
    image=None,
    preview_on_select=False,
    show_progress=False,
):
    with drive(base, apfs, image=image) as (root, disconnect):
        session, trials = prepare(sources, root, base / "catalog")
        before = state(root)
        with Server(session, library_only=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            page = browser.new_page(
                viewport={"width": 1200, "height": 840}, service_workers="block"
            )
            try:
                report = observe(
                    page,
                    server,
                    disconnect,
                    trials,
                    scripted,
                    preview_on_select=preview_on_select,
                    show_progress=show_progress,
                )
            finally:
                server.shutdown()
                thread.join()
                page.close()
        require(before == state(root) and sources == inputs(list(sources)))
    return {
        "scripted": scripted,
        "preview_on_select": preview_on_select,
        "show_progress": show_progress,
        "disconnect": "APFS image" if apfs else "folder rename",
        **report,
    }


def run_trial(args, sync_playwright):
    base = Path(
        tempfile.mkdtemp(
            prefix="pyvidsort-lookup-", dir="/private/tmp" if sys.platform == "darwin" else "/tmp"
        )
    )
    image = None
    try:
        if args.apfs:
            from tools.benchmark_macos import Image

            image = Image(base, "APFS")
        if args.check:
            generate(base / "generated")
            args.files = sorted((base / "generated").glob("*.LRF"))
        sources = inputs(args.files)
        with sync_playwright() as pw:
            browser = launch_browser(pw, args.browser, headless=args.check)
            try:
                report = trial(
                    base,
                    browser,
                    sources,
                    args.apfs,
                    args.check,
                    image=image,
                    preview_on_select=args.preview_on_select,
                    show_progress=args.show_progress,
                )
            finally:
                browser.close()
    finally:
        if image is not None and (image.attached or image.mount.is_mount()):
            raise SystemExit(
                "Temporary image detachment unverified. Preserved the trial directory."
            )
        shutil.rmtree(base)
    return report


def main():
    p = PrivateArgumentParser(
        prog="python -m tools.observe_lookup", description=__doc__, allow_abbrev=False
    )
    add_browser_option(p)
    p.add_argument("--report", type=Path, help="also save the aggregate JSON in a new private file")
    p.add_argument("--summary", action="store_true", help="also show the lookup result on stderr")
    p.add_argument(
        "files",
        type=Path,
        nargs="*",
        help="3–8 short, distinct MP4 or LRF test files, at most 96 MiB combined",
    )
    p.add_argument("--check", action="store_true", help="use generated files and scripted answers")
    p.add_argument(
        "--preview-on-select", action="store_true", help="open the saved frame on a clip name click"
    )
    p.add_argument(
        "--show-progress", action="store_true", help="track saved frames viewed during the lookup"
    )
    p.add_argument(
        "--apfs", action="store_true", help="unmount and remount only a new disposable macOS image"
    )
    args = p.parse_args()
    if not __debug__ or args.apfs and sys.platform != "darwin":
        p.usage_error("Use assertions and request APFS only on macOS.")
    if args.check == bool(args.files):
        p.usage_error("Supply test files or use --check without media.")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Install Playwright in the browser test environment.") from None

    try:
        report = run_with_report(
            args.report, files=args.files, run=lambda: run_trial(args, sync_playwright)
        )
    except Exception:  # noqa: BLE001 - never expose media paths or the session link
        raise SystemExit(
            "No result. Check media, browser, drive and report folder privately."
        ) from None
    print(json.dumps(report, indent=2, allow_nan=False))
    if args.summary:
        print(summary(report), file=sys.stderr)


if __name__ == "__main__":
    main()
