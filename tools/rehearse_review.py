"""Rehearse matched exact-copy reviews on two private, pre-staged video sets."""

import json
import os
from functools import partial
from pathlib import Path

from tools.benchmark_readonly import PrivateArgumentParser, trial_directory
from tools.evaluate_review import count, require
from tools.observe_review import EVIDENCE, MODES, trial


def reference(sets, goal_bytes, max_byte_difference, max_duration_difference_ms):
    """Create version-bound synthetic roles from the checked inventory."""
    labels = {
        "schema": 2,
        "goal_bytes": goal_bytes,
        "max_byte_difference": max_byte_difference,
        "max_duration_difference_ms": max_duration_difference_ms,
    }
    for mode in MODES:
        clips = sets[mode]["clips"]
        exact = sets[mode]["exact"]
        require(exact["excluded"] == {} and 2 <= len(clips) <= 20)
        keys = {path: f"clip-{i}" for i, path in enumerate(sorted(clips), 1)}
        expected, grouped, keepers = [], set(), set()
        for group in exact["groups"]:
            paths = sorted([group["keeper"], *group["copies"]])
            members = set(paths)
            require(members <= clips.keys() and not grouped & members)
            preferred = paths[0]
            expected.append(
                {
                    "members": [keys[p] for p in paths],
                    "preferred": keys[preferred],
                    "bytes": group["size"],
                }
            )
            grouped.update(members)
            keepers.add(preferred)
        roles = {}
        for path, clip in clips.items():
            control = path not in grouped
            length = min(clip["duration"], 2)
            roles[keys[path]] = {
                "path": path,
                "version": clip["id"],
                "protected": control or path in keepers,
                "good_seconds": [[length / 8, length / 4]] if control else [],
            }
        labels[mode] = {"volume": mode, "clips": roles, "expected_exact": expected}
    return labels


def seek(page, at):
    page.evaluate("at => { player.currentTime = at; }", at)
    page.wait_for_function("() => !player.seeking && player.readyState >= 2")


def replay(labels, page, items, clips):
    by_path = {role["path"]: role for role in labels["clips"].values()}
    keepers = {labels["clips"][g["preferred"]]["path"] for g in labels["expected_exact"]}
    buttons = {f"clip{i}": i for i in range(len(items))}
    order = page.locator("#list button").evaluate_all("buttons => buttons.map(b => b.id)")
    require(len(order) == len(buttons) and set(order) == buttons.keys())
    for position, button in enumerate(order):
        i = buttons[button]
        item, clip = items[i], clips[i]
        path = item["path"]
        role = by_path[path]
        require(role["version"] == item["id"])
        marks = role["good_seconds"]
        choice = "keep" if path in keepers else ("protected" if marks else "reject")
        if position:
            page.click(f"#{button}")
        page.wait_for_function(
            """([i, url]) => current === i && player.currentSrc.endsWith(url) &&
                !player.onloadedmetadata && !player.seeking && player.readyState >= 2""",
            arg=[i, clip["url"]],
        )
        # Establish the playback baseline after any assisted seek has settled.
        if page.evaluate("() => player.currentTime >= player.duration"):
            seek(page, 0)
        start = page.evaluate("() => player.currentTime")
        page.evaluate("() => player.play()")
        page.wait_for_function(
            """start => !player.seeking && player.currentTime > start &&
                player.played.length > 0 && player.played.end(player.played.length - 1) > start""",
            arg=start,
        )
        page.evaluate("() => player.pause()")
        if marks:
            page.click("button[data-choice=protected]")
            seek(page, 0)
            page.click("#markIn")
            seek(page, 2 * marks[0][1])
            page.click("#markOut")
        else:
            page.click(f"button[data-choice={choice}]")
    page.click("#claim")


def rehearse(
    base,
    browser,
    roots,
    *,
    goal_bytes,
    max_byte_difference,
    max_duration_difference_ms,
    first="manual",
    limit=600,
    usb_reads=False,
    evidence="auto",
):
    require(count(goal_bytes) > 0)
    count(max_byte_difference)
    count(max_duration_difference_ms)
    build = partial(
        reference,
        goal_bytes=goal_bytes,
        max_byte_difference=max_byte_difference,
        max_duration_difference_ms=max_duration_difference_ms,
    )
    report = trial(
        base,
        browser,
        None,
        roots,
        first,
        limit,
        usb_reads,
        scripted=True,
        evidence=evidence,
        rehearsal=(build, replay),
    )
    for mode in MODES:
        arm = report[mode]
        require(
            arm["end"] == "claimed"
            and arm["clips_loaded"] == arm["clips"]
            and arm["first_preview_seconds"] is not None
            and arm["reviewed_logical_bytes"] == arm["eligible_logical_bytes"] >= goal_bytes
            and not any(
                arm[k]
                for k in (
                    "protected_rejections",
                    "uncredited_rejections",
                    "moments_without_full_mark",
                    "rescued",
                    "suggestions_reviewed",
                    "wrong_suggestions",
                )
            )
        )
    return report


def main():
    parser = PrivateArgumentParser(description=__doc__, allow_abbrev=False)
    for mode in MODES:
        parser.add_argument(mode, type=Path)
    parser.add_argument("--goal-bytes", type=int, required=True)
    parser.add_argument("--max-byte-difference", type=int, required=True)
    parser.add_argument("--max-duration-difference-ms", type=int, required=True)
    parser.add_argument("--first", choices=MODES, default="manual")
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--usb-reads", action="store_true")
    parser.add_argument("--evidence", choices=EVIDENCE, default="auto")
    args = parser.parse_args()
    if args.goal_bytes <= 0 or min(args.max_byte_difference, args.max_duration_difference_ms) < 0:
        parser.error("Use a positive byte goal and nonnegative matching tolerances.")
    if not 10 <= args.seconds <= 3600:
        parser.error("Use a time limit from 10 to 3600 seconds.")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Install Playwright in the browser test environment.") from None
    try:
        roots = {mode: getattr(args, mode).resolve(strict=True) for mode in MODES}
        with trial_directory(*roots.values()) as folder, sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=os.getenv("CHROME_PATH"))
            try:
                report = rehearse(
                    Path(folder),
                    browser,
                    roots,
                    goal_bytes=args.goal_bytes,
                    max_byte_difference=args.max_byte_difference,
                    max_duration_difference_ms=args.max_duration_difference_ms,
                    first=args.first,
                    limit=args.seconds,
                    usb_reads=args.usb_reads,
                    evidence=args.evidence,
                )
            finally:
                browser.close()
        output = json.dumps(report, indent=2, allow_nan=False)
    except Exception:  # noqa: BLE001 - keep private source and browser details local
        raise SystemExit(
            "No result. Check set matching, goal, drive and playback locally."
        ) from None
    print(output)


if __name__ == "__main__":
    main()
