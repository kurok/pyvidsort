"""Label a bounded sample of clips in a private browser worksheet for evaluate_accuracy."""

import glob
import os
import sys
from contextlib import nullcontext
from pathlib import Path

from tools import observe_review
from tools.benchmark_readonly import (
    PrivateArgumentParser,
    PrivateFileError,
    TrialDirectoryError,
    roster,
    sample_paths,
    trial_directory,
)
from tools.evaluate_accuracy import SIGNALS, Interrupted, invoke, read_labels, require, snapshot
from tools.label_review import Unfinished, stopped
from tools.trial_browser import add_browser_option, launch_browser
from tools.trial_report import destination

DEFAULT_LIMIT = 16
MAX_LIMIT = 20
TIMEOUT = 60 * 60


def freeze(selected, paths, answer):
    """Bind answers by playlist order using versions and sizes from the inventory."""
    require(isinstance(answer, dict))
    if answer.keys() == {"cancelled"} and answer["cancelled"] is True:
        raise Unfinished("Labeling was canceled. Nothing was saved.")
    require(answer.keys() == {"rows"})
    rows = answer["rows"]
    require(isinstance(rows, list) and len(rows) == len(paths) == len(selected))
    require(set(paths) == selected.keys())
    labels = {}
    for path, row in zip(paths, rows):
        if row is None:
            continue
        require(isinstance(row, dict) and row.keys() == {"exact", "picture", "flags"})
        flags = row["flags"]
        require(isinstance(flags, dict) and flags.keys() == set(SIGNALS))
        labels[path] = {**selected[path], **row}
    return {"schema": 1, "clips": read_labels(labels, selected)}


def exercise(page):
    """Compare and label the four generated clips. Never publish this rehearsal."""
    from playwright.sync_api import expect

    page.set_default_timeout(10000)
    save = page.locator("#save")
    confirm = page.locator("#confirm")
    flags = page.locator("#flags select")
    expect(save).to_be_disabled()
    expect(flags).to_have_count(7)

    def select(index):
        page.click(f"#clip{index}")
        expect(page.locator("#playback")).to_have_text("")

    def groups(exact, picture):
        page.fill("#exact", exact)
        page.fill("#picture", picture)

    select(0)
    expect(confirm).to_be_disabled()
    page.locator("#player").evaluate("video => { video.currentTime = 2; }")
    page.click("#pin")
    groups("A", "one")
    flags.nth(0).select_option("present")
    flags.nth(1).select_option("absent")
    confirm.click()
    select(1)
    expect(page.locator("#reference")).to_be_visible()
    expect(page.locator("#referenceStatus")).to_have_text("")
    expect(page.locator("#reference")).to_have_js_property("currentTime", 2)
    page.click("#clearPin")
    groups("A", "two")
    expect(confirm).to_be_disabled()
    groups("B", "two")
    confirm.click()
    select(2)
    groups("C", "three")
    confirm.click()
    expect(save).to_be_disabled()
    select(3)
    page.click("#skip")
    expect(save).to_be_enabled()

    # A correction invalidates the previous confirmation until the reviewer verifies it.
    select(0)
    expect(page.locator("#picture")).to_have_value("one")
    page.fill("#picture", "revised")
    expect(save).to_be_disabled()
    confirm.click()
    save.click()
    rows = page.evaluate("() => window.answer.rows")
    assert len(rows) == 4 and rows[3] is None
    assert [row["picture"] for row in rows[:3]] == ["revised", "two", "three"]
    assert sum(v is True for v in rows[0]["flags"].values()) == 1
    assert sum(v is False for v in rows[0]["flags"].values()) == 1
    assert all(v is None for v in rows[1]["flags"].values())


def collect(browser, home, initial, selected, *, scripted):
    with observe_review.player(browser, home, "Trial", page_name="label_accuracy.html") as (
        page,
        items,
        clips,
    ):
        paths = [item["path"] for item in items]
        require(len(paths) == len(selected) and set(paths) == selected.keys())
        require(all(clip.keys() == {"name", "bytes", "url"} for clip in clips))
        require(
            all(item["stamp"] == initial[item["path"]] for item in items)
            and [(item["path"], item["bytes"]) for item in items]
            == [(clip["name"], clip["bytes"]) for clip in clips]
            == [(path, selected[path]["bytes"]) for path in paths]
        )
        page.evaluate("data => begin(data)", {"clips": clips, "signals": list(SIGNALS)})
        if scripted:
            exercise(page)
        try:
            page.wait_for_selector("#done", state="visible", timeout=TIMEOUT * 1000)
        except Exception as exc:
            if type(exc).__name__ == "TimeoutError":
                raise Unfinished(
                    "The 60-minute labeling window ended. Nothing was saved."
                ) from None
            raise
        return freeze(selected, paths, page.evaluate("() => window.answer"))


def trial(base, browser, root, limit, *, scripted=False):
    """Inventory the source and probe only the sampled clips for playback."""
    require(type(limit) is int and 2 <= limit <= MAX_LIMIT)
    initial = roster(root)
    scout = base / "scout"
    invoke(scout, "scan", root, "-r")
    inventory = snapshot(scout, initial)
    names = sample_paths((name for name, clip in inventory.items() if clip["bytes"]), limit)
    if len(names) < 2:
        raise Unfinished("Choose a folder with at least two nonempty clips. Nothing was saved.")
    selected = {name: inventory[name] for name in names}
    home = base / "trial"
    exclude = ["--exclude=" + glob.escape(name) for name in inventory if name not in selected]
    scan = invoke(home, "scan", root, "-r", "--profile", "light", *exclude)
    require(scan["files"] == len(selected) and snapshot(home, initial) == selected)
    require(roster(root) == initial)
    labels = collect(browser, home, initial, selected, scripted=scripted)

    invoke(scout, "scan", root, "-r")
    final = roster(root)
    require(final == initial and snapshot(scout, final) == inventory)
    require(snapshot(home, final) == selected)
    return labels, initial, len(selected)


def source(path):
    require(not path.is_symlink())
    root = path.resolve(strict=True)
    require(root.is_dir())
    return root


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = PrivateArgumentParser(
        prog="python -m tools.label_accuracy", description=__doc__, allow_abbrev=False
    )
    add_browser_option(parser)
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("--output", type=Path, metavar="NEW.json")
    parser.add_argument(
        "--limit",
        type=int,
        choices=range(2, MAX_LIMIT + 1),
        metavar=f"2-{MAX_LIMIT}",
        help=f"maximum number of sampled clips (default {DEFAULT_LIMIT})",
    )
    parser.add_argument("--check", action="store_true", help="rehearse with generated media")
    args = parser.parse_args(argv)
    if args.check:
        if any(value is not None for value in (args.root, args.output, args.limit)):
            parser.error("Use --check without a clip folder, output file or sample limit.")
    elif args.root is None or args.output is None:
        parser.error("Choose a clip folder and a new private worksheet.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Install Playwright in the browser test environment.") from None

    try:
        if args.check:
            root = Path(__file__).resolve().parent
            output = nullcontext()
        else:
            root = source(args.root)
            identity = root.stat()
            output = destination(args.output, {"Trial": root})
        with output as publish:
            with trial_directory(root) as directory:
                base = Path(directory)
                if args.check:
                    from tools.benchmark_samples import generate

                    root = base / "generated"
                    generate(root)
                with sync_playwright() as pw:
                    browser = launch_browser(pw, args.browser, headless=args.check)
                    try:
                        labels, initial, sampled = trial(
                            base, browser, root, args.limit or DEFAULT_LIMIT, scripted=args.check
                        )
                    finally:
                        browser.close()
            labeled = len(labels["clips"])
            if args.check:
                require((sampled, labeled) == (4, 3))
            else:
                require(source(args.root) == root and os.path.samestat(identity, root.stat()))
                require(roster(root) == initial)
                publish(labels)
    except (Unfinished, PrivateFileError, TrialDirectoryError, Interrupted) as exc:
        raise SystemExit(str(exc)) from None
    except KeyboardInterrupt:
        raise SystemExit("Labeling was interrupted. Check the private output folder.") from None
    except Exception as exc:  # noqa: BLE001 - keep filenames and session URLs private.
        raise SystemExit(
            stopped(exc)
            or "Labeling did not finish cleanly. Check the private output folder, "
            "clip versions and playback locally."
        ) from None
    print(
        f"Sampled clips: {sampled}. Labeled clips: {labeled}. Skipped clips: {sampled - labeled}."
    )


if __name__ == "__main__":
    main()
