"""Rehearse matched exact-copy reviews on two private, pre-staged video sets."""

import json
import os
from functools import partial
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from tools.benchmark_readonly import PrivateArgumentParser, roster, trial_directory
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


# Fixed crossover from the physical USB walkthrough. The first column is the
# folder assigned to manual review. Each folder plays each role in both orders.
SCHEDULE = (
    ("A", "manual", "auto"),
    ("B", "assisted", "all"),
    ("A", "manual", "all"),
    ("B", "assisted", "auto"),
    ("A", "assisted", "all"),
    ("B", "manual", "auto"),
    ("A", "assisted", "auto"),
    ("B", "manual", "all"),
)


def measured_sum(values):
    values = list(values)
    return None if None in values else sum(count(v) for v in values)


def playback_cost(passes, catalog_clips):
    """Pool costs over repeated playback, never count repeated credit as new footage."""
    resources = [arm["resources"] for arm in passes]
    peaks = [arm["storage"]["peak_bytes"] for arm in passes]
    credit = sum(arm["reviewed_logical_bytes"] for arm in passes)
    cpu = sum(r["cpu_seconds"] for r in resources)
    wall = sum(arm["scripted_seconds"] for arm in passes)
    reads = measured_sum(r["usb_read_bytes"] for r in resources)
    return {
        "passes": len(passes),
        "median_scripted_seconds": round(median(arm["scripted_seconds"] for arm in passes), 6),
        "median_cpu_seconds": round(median(r["cpu_seconds"] for r in resources), 6),
        "median_first_preview_seconds": round(
            median(arm["first_preview_seconds"] for arm in passes), 6
        ),
        "median_catalog_bytes_per_clip": median(r["catalog_bytes"] for r in resources)
        / catalog_clips,
        "peak_bytes": {k: max(p[k] for p in peaks) for k in ("total", "cache", "temporary")},
        "analysis_warnings": sum(arm["analysis_warnings"] for arm in passes),
        "usb_read_bytes": reads,
        "usb_bytes_per_reviewed_byte": round(reads / credit, 6) if reads is not None else None,
        "reviewed_bytes_per_cpu_second": round(credit / cpu) if cpu else None,
        "reviewed_bytes_per_scripted_second": round(credit / wall) if wall else None,
    }


def counterbalance(base, browser, roots, **options):
    """Compare both assignments, orders and evidence modes in isolated catalogs."""
    sources = dict(zip(("A", "B"), (roots[mode] for mode in MODES)))

    def snapshot():
        return {name: roster(root) for name, root in sources.items()}

    before = snapshot()
    credit, sizes = {}, {}
    runs = []
    groups = {name: [] for name in ("manual", *EVIDENCE)}
    for manual, first, evidence in SCHEDULE:
        require(snapshot() == before)
        assignments = {"manual": manual, "assisted": "B" if manual == "A" else "A"}
        folders = {mode: sources[name] for mode, name in assignments.items()}
        with TemporaryDirectory(dir=base) as scratch:
            pair = rehearse(
                Path(scratch), browser, folders, first=first, evidence=evidence, **options
            )
        require(snapshot() == before)
        for mode, name in assignments.items():
            arm = pair[mode]
            size = arm["clips"]
            reviewed = arm["reviewed_logical_bytes"]
            require(credit.setdefault(name, reviewed) == reviewed > 0)
            require(sizes.setdefault(name, size) == size > 0)
            groups["manual" if mode == "manual" else evidence].append(arm)
        runs.append({"manual_set": manual, **pair})

    # Both catalogs start as a backup of the same two-volume preflight.
    clips = sum(sizes.values())
    summary = {name: playback_cost(arms, clips) for name, arms in groups.items()}
    preparation = {
        key: round(sum(run["preflight_totals"][key] for run in runs), 4)
        for key in ("cpu_seconds", "elapsed_seconds")
    }
    preparation["usb_read_bytes"] = measured_sum(
        run["preflight_usb"]["usb_read_bytes"] if run["preflight_usb"] is not None else None
        for run in runs
    )
    return {
        "scripted": True,
        "reviewed_logical_bytes_by_set": credit,
        "catalog_clips": clips,
        # Process high-water marks persist between passes in this interpreter.
        "series_process_high_water_bytes": max(
            arm["process_high_water_bytes"] for arms in groups.values() for arm in arms
        ),
        "preflight": preparation,
        "total_usb_read_bytes": measured_sum(
            [
                preparation["usb_read_bytes"],
                *(entry["usb_read_bytes"] for entry in summary.values()),
            ]
        ),
        "summary": summary,
        "runs": runs,
    }


def main():
    parser = PrivateArgumentParser(description=__doc__, allow_abbrev=False)
    for mode in MODES:
        parser.add_argument(mode, type=Path)
    parser.add_argument("--goal-bytes", type=int, required=True)
    parser.add_argument("--max-byte-difference", type=int, required=True)
    parser.add_argument("--max-duration-difference-ms", type=int, required=True)
    parser.add_argument("--first", choices=MODES)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--usb-reads", action="store_true")
    parser.add_argument("--evidence", choices=EVIDENCE)
    parser.add_argument(
        "--counterbalance",
        action="store_true",
        help="run eight matched pairs across both folder assignments, starting orders and evidence modes",
    )
    args = parser.parse_args()
    if args.counterbalance and (args.first or args.evidence):
        parser.error("Counterbalanced runs choose both --first and --evidence automatically.")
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
                run = counterbalance if args.counterbalance else rehearse
                settings = (
                    {}
                    if args.counterbalance
                    else {"first": args.first or "manual", "evidence": args.evidence or "auto"}
                )
                report = run(
                    Path(folder),
                    browser,
                    roots,
                    goal_bytes=args.goal_bytes,
                    max_byte_difference=args.max_byte_difference,
                    max_duration_difference_ms=args.max_duration_difference_ms,
                    limit=args.seconds,
                    usb_reads=args.usb_reads,
                    **settings,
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
