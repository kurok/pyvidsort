"""Prepare a private, versioned worksheet for two matched creator review sets."""

import argparse
import bisect
import itertools
import json
import os
import secrets
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from pyvidsort import catalog, duplicates, library
from pyvidsort.exchange import MAX_FILE
from tools import observe_review
from tools.benchmark_readonly import (
    PrivateFileError,
    private_target,
    roster,
    trial_directory,
    within_source,
)
from tools.evaluate_review import (
    count,
    matched_media,
    minimum_to_goal,
    reaching_goal_alone,
    require,
    score,
    span,
)

MODES = observe_review.MODES
LIMIT = 1800
COUNTS = {
    "labeled_moments": "Marked moments",
    "labeled_unique_moments": "Marked moments outside the numbered groups",
    "eligible_copies": "Copies that can go",
    "eligible_copies_per_group": "Copies that can go in each group, highest first",
    "minimum_copies_to_goal": "Fewest copies that reach the goal",
    "minimum_keepers_to_goal": "Fewest groups that reach the goal",
    "copies_reaching_goal_alone": "Copies that reach the goal on their own",
    "groups_reaching_goal_alone": "Groups that reach the goal on their own",
    "eligible_logical_bytes": "Bytes in copies that can go",
}
SIZES = {
    "minimum_copies_to_goal",
    "minimum_keepers_to_goal",
    "copies_reaching_goal_alone",
    "groups_reaching_goal_alone",
    "eligible_logical_bytes",
}
CLOSED = "The labeling window was closed or the browser stopped. Nothing was saved."


class Unfinished(ValueError):
    """A reason that is safe to print. It never names a recording."""


def group_paths(comparison):
    return [[g["keeper"], *g["copies"]] for g in comparison["exact"]["groups"]]


def freeze(mode, comparison, paths, answer):
    """Convert a complete organizer answer into one labeled set."""
    require(answer["end"] == "claimed" and answer["failed"] is False)
    picks = answer["picks"]
    clips = comparison["clips"]
    require(isinstance(picks, list) and len(picks) == len(paths) == len(clips))
    require(set(paths) == clips.keys())
    require(comparison["exact"]["volume"] == mode)
    groups = group_paths(comparison)
    grouped = {path for members in groups for path in members}
    keys = {path: f"clip-{i}" for i, path in enumerate(paths, 1)}
    labeled, chosen = {}, set()
    for path, pick in zip(paths, picks):
        require(pick["viewed"] is True)
        choice = pick["choice"]
        require(choice in ("keep", "protected", "later"))
        ranges = pick["ranges"]
        require(isinstance(ranges, list) and (not ranges or choice != "later"))
        if choice == "keep":
            require(path in grouped)
            chosen.add(path)
        entry = clips[path]
        require(all(span(r)[1] <= entry["duration"] for r in ranges))
        labeled[keys[path]] = {
            "path": path,
            "version": entry["id"],
            "protected": choice != "later",
            "good_seconds": ranges,
        }
    require(any(clip["good_seconds"] for clip in labeled.values()))
    expected = []
    for members, group in zip(groups, comparison["exact"]["groups"]):
        preferred = chosen.intersection(members)
        require(len(preferred) == 1)
        expected.append(
            {
                "members": [keys[path] for path in members],
                "preferred": keys[preferred.pop()],
                "bytes": group["size"],
            }
        )
    return {"volume": mode, "clips": labeled, "expected_exact": expected}


def exercise(page, clips):
    """Script choices for the generated rehearsal."""
    groups = set()
    for i, clip in enumerate(clips):
        group = clip["group"]
        if group is None:
            choice = "protected"
        else:
            choice = "later" if group in groups else "keep"
        page.click(f"#clip{i}")
        page.wait_for_function("i => current === i && player.readyState >= 2", arg=i)
        page.evaluate("() => player.play()")
        page.wait_for_function("() => player.currentTime > 0")
        page.evaluate("() => player.pause()")
        page.click(f"button[data-choice={choice}]")
        if group is None:
            for t, button in ((0.5, "markIn"), (3.5, "markOut")):
                page.evaluate("t => { player.currentTime = t; }", t)
                page.wait_for_function("() => !player.seeking")
                page.click("#" + button)
        groups.add(group)
    page.click("#claim")


def wait(page, expression, timeout, late):
    try:
        page.wait_for_function(expression, timeout=timeout * 1000, polling=50)
    except Exception as exc:
        if page.is_closed():
            raise Unfinished(CLOSED) from None
        if type(exc).__name__ == "TimeoutError":
            raise Unfinished(late + " Nothing was saved.") from None
        raise


def stopped(exc):
    """Give a reason if the page or the browser is gone. Return None for any other error."""
    kind, text = type(exc).__name__, str(exc)
    if kind == "TargetClosedError":
        return CLOSED
    if kind == "Error" and ("Target crashed" in text or "Page crashed" in text):
        return "The labeling page stopped unexpectedly. Nothing was saved."
    return None


def listed(value):
    return " and ".join(map(str, value)) if isinstance(value, list) else f"{value:,}"


def correction(result):
    """Name every count that differs, or return None if both sets match.

    The page shows this text until the next save, also after the labels change.
    """
    differ = set(result["mismatches"])
    if not differ:
        return None
    # Labels cannot change the others. The media check before labeling already compares them.
    require(differ <= COUNTS.keys())
    first, second = (result[mode] for mode in MODES)
    lines = [
        f"{name}: set 1 has {listed(first[key])}, this set had {listed(second[key])}."
        for key, name in COUNTS.items()
        if key in differ
    ]
    if "eligible_logical_bytes" in differ:
        lines.append(f"The allowed difference is {result['max_byte_difference']:,} bytes.")
    if differ <= SIZES:
        lines.append("Hold copies in other groups.")
    lines.append("Correct this set and save again. Your labels are still here.")
    return " ".join(["The sets did not match at your last save.", *lines])


def removable(labels):
    """Count the copies that can go in each group, in the order shown on the page."""
    return [
        sum(not labels["clips"][uid]["protected"] for uid in group["members"])
        for group in labels["expected_exact"]
    ]


def summary(labels):
    """Describe what set 2 has to match, without naming a recording."""
    clips = labels["clips"]
    marks = {uid: len(clip["good_seconds"]) for uid, clip in clips.items()}
    groups = [group["members"] for group in labels["expected_exact"]]
    unique = sum(n for uid, n in marks.items() if not any(uid in group for group in groups))
    return (
        f"Set 1: marked moments {sum(marks.values())}, outside the numbered groups {unique}, "
        f"copies that can go in each group, highest first, {listed(sorted(removable(labels), reverse=True))}. Match these numbers here."
    )


def profile(copies, sizes, goal):
    """Return what the matching rules compare for the removable copies of each group."""
    single = [size for n, size in zip(copies, sizes) for _ in range(n)]
    groups = [n * size for n, size in zip(copies, sizes)]
    key = (
        tuple(sorted(copies)),
        minimum_to_goal(single, goal),
        minimum_to_goal(groups, goal),
        reaching_goal_alone(single, goal),
        reaching_goal_alone(groups, goal),
    )
    return key, sum(groups)


def holds(comparison, goal):
    """Map each profile that holds can produce to its byte totals and the copies per group."""
    groups = comparison["exact"]["groups"]
    sizes = [group["size"] for group in groups]
    options = {}
    for copies in itertools.product(*(range(len(g["copies"]) + 1) for g in groups)):
        if sum(n * size for n, size in zip(copies, sizes)) >= goal:
            key, total = profile(copies, sizes, goal)
            options.setdefault(key, {})[total] = copies
    return options


def fitting(left, right, tolerance):
    """Yield the copies per group from left that some choice of holds in right can match."""
    for key in left.keys() & right.keys():
        totals = sorted(right[key])
        for total, copies in left[key].items():
            i = bisect.bisect_left(totals, total - tolerance)
            if i < len(totals) and totals[i] <= total + tolerance:
                yield copies


def check_holds(sets, goal, tolerance):
    """Refuse sets before labeling if no choice of holds can match them."""
    left, right = (holds(sets[mode], goal) for mode in MODES)
    if any(fitting(left, right, tolerance)):
        return
    change = (
        "larger --max-byte-difference" if left.keys() & right.keys() else "smaller --goal-bytes"
    )
    raise Unfinished(
        f"No labels can match the copies in these sets. Use a {change} or other sets. "
        "Nothing was saved."
    )


def check_first(labels, sets, goal, tolerance):
    """Explain why set 2 cannot match the holds of set 1, or return None if it can.

    The page shows this text until the next save, also after the holds change.
    """
    left, right = (holds(sets[mode], goal) for mode in MODES)
    copies = removable(labels)
    sizes = [group["size"] for group in sets[MODES[0]]["exact"]["groups"]]
    key, total = profile(copies, sizes, goal)
    if any(fitting({key: {total: copies}}, right, tolerance)):
        return None
    example = max(fitting(left, right, tolerance), key=lambda option: (sum(option), option))

    def shown(values):
        return ", ".join(f"group {i}: {n}" for i, n in enumerate(values, 1))

    return (
        f"Set 2 cannot match the holds of your last save. Copies that could go then: {shown(copies)}. "
        f"Set 2 can match, for example: {shown(example)}. Change the holds and save again. "
        "Your labels are still here."
    )


def collect(
    browser, home, mode, number, comparison, goal, *, scripted=False, note=None, check=None
):
    expected = {path: clip["id"] for path, clip in comparison["clips"].items()}
    groups = {path: i for i, members in enumerate(group_paths(comparison), 1) for path in members}
    with observe_review.player(browser, home, mode) as (page, items, clips):
        require({item["path"]: item["id"] for item in items} == expected)
        paths = [item["path"] for item in items]
        playlist = [{**clip, "group": groups.get(path)} for path, clip in zip(paths, clips)]
        page.evaluate(
            "data => intro(data)",
            {
                "mode": "reference",
                "set": number,
                "limit": LIMIT,
                "count": len(paths),
                "goal": goal,
                "note": note,
            },
        )
        if scripted:
            page.click("#start")
        wait(page, "() => started", 600, "Labeling did not start within 10 minutes.")
        page.evaluate("data => begin(data)", {"clips": playlist, "cues": [], "elapsed": 0})
        if scripted:
            exercise(page, playlist)
        while True:
            late = f"The {LIMIT // 60} minutes for set {number} ended."
            wait(page, "() => !!window.answer", LIMIT + 10, late)
            answer = page.evaluate("() => window.answer")
            if answer["failed"]:
                raise Unfinished("A recording could not be played. Nothing was saved.")
            if answer["end"] == "stopped":
                raise Unfinished("Labeling was canceled. Nothing was saved.")
            labels = freeze(mode, comparison, paths, answer)
            problem = check(labels) if check else None
            if problem is None:
                return labels
            require(not scripted)
            page.evaluate("message => revise(message)", problem)


def recheck(home, roots, sets):
    """Bind both complete catalogs and every live version to the opening comparison."""
    with closing(catalog.connect(home)) as index, library.connect(home) as db:
        for mode, root in zip(MODES, duplicates.checked_roots(index, MODES)):
            require(Path(root["path"]) == roots[mode])
            items = library.records(index, db, {"volume": mode})
            expected = {path: clip["id"] for path, clip in sets[mode]["clips"].items()}
            require({item["path"]: item["id"] for item in items} == expected)
            for item in items:
                library.checked(index, item)


def check_match(sets, goal, duration_gap):
    left, right = (sets[mode] for mode in MODES)
    require(len(left["clips"]) == len(right["clips"]))
    require(len(left["exact"]["groups"]) == len(right["exact"]["groups"]))
    require(all(mode["exact"]["logical_potential_bytes"] >= goal for mode in (left, right)))

    # Check the media profile with catalog data alone, before collecting human labels.
    roster_only = {"max_duration_difference_ms": duration_gap}
    for mode in MODES:
        roster_only[mode] = {
            "clips": {
                clip["id"]: {"path": path, "version": clip["id"]}
                for path, clip in sets[mode]["clips"].items()
            }
        }
    mismatches = []
    matched_media(
        roster_only, sets, (None, None), {mode: {} for mode in MODES}, mismatches, versioned=True
    )
    require(not mismatches)


def trial(
    base, browser, roots, goal, max_byte_difference, max_duration_difference_ms, *, scripted=False
):
    require(count(goal) > 0)
    count(max_byte_difference)
    count(max_duration_difference_ms)
    require(not any(within_source(roots[a], roots[b]) for a, b in (MODES, MODES[::-1])))
    before = {mode: roster(roots[mode]) for mode in MODES}
    home = base / "preflight"
    sets = observe_review.scan_sets(home, roots, MODES)
    check_match(sets, goal, max_duration_difference_ms)
    check_holds(sets, goal, max_byte_difference)
    labels = {
        "schema": 2,
        "goal_bytes": goal,
        "max_byte_difference": max_byte_difference,
        "max_duration_difference_ms": max_duration_difference_ms,
    }
    note = None

    def check(first):
        return check_first(first, sets, goal, max_byte_difference)

    for number, mode in enumerate(MODES, 1):
        require(roster(roots[mode]) == before[mode])
        labels[mode] = collect(
            browser,
            home,
            mode,
            number,
            sets[mode],
            goal,
            scripted=scripted,
            note=note,
            check=check,
        )
        if number == 1:
            note = summary(labels[mode])

            def check(second):
                return correction(score({**labels, MODES[1]: second}, sets=sets))

    result = score(labels, sets=sets)
    require(not result["mismatches"] and result["labels_version_checked"] is True)
    recheck(home, roots, sets)
    require(all(roster(roots[mode]) == before[mode] for mode in MODES))
    return labels


def output_path(output, roots):
    return private_target(output, *roots.values())


@contextmanager
def destination(output, roots):
    output = output.absolute()
    target = output_path(output, roots)
    directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        identity = os.fstat(directory)

        def check():
            current = output_path(output, roots)
            require(current == target and os.path.samestat(identity, current.parent.stat()))

        def publish(labels):
            check()
            save(target.name, labels, directory=directory, check=check)

        check()
        yield publish
    finally:
        os.close(directory)


def save(path, labels, *, directory, check):
    raw = json.dumps(labels, indent=2, allow_nan=False).encode() + b"\n"
    require(len(raw) <= MAX_FILE)
    staging = f".worksheet-{secrets.token_hex(16)}.tmp"
    fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        identity = os.fstat(fd)

        def owned():
            try:
                current = os.stat(staging, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return False
            return os.path.samestat(identity, current)

        try:
            with os.fdopen(fd, "wb", closefd=False) as file:
                if file.write(raw) != len(raw):
                    raise OSError("Incomplete worksheet write.")
                file.flush()
                os.fsync(fd)
            check()
            require(owned())
            os.link(
                staging, path, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False
            )
        finally:
            if owned():
                try:
                    os.unlink(staging, dir_fd=directory)
                except FileNotFoundError:
                    pass
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for mode in MODES:
        parser.add_argument(mode, type=Path, nargs="?")
    parser.add_argument("--goal-bytes", type=int)
    parser.add_argument("--max-byte-difference", type=int)
    parser.add_argument("--max-duration-difference-ms", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true", help="rehearse with generated media")
    args = parser.parse_args()
    options = (
        args.manual,
        args.assisted,
        args.goal_bytes,
        args.max_byte_difference,
        args.max_duration_difference_ms,
        args.output,
    )
    if args.check and any(option is not None for option in options):
        parser.error("Use --check by itself.")
    if not args.check:
        required = (args.manual, args.assisted, args.goal_bytes, args.output)
        if any(option is None for option in required):
            parser.error("Choose two folders, the byte goal and a private output.")
        byte_gap = args.max_byte_difference or 0
        duration_gap = args.max_duration_difference_ms or 0
        if args.goal_bytes <= 0 or min(byte_gap, duration_gap) < 0:
            parser.error("Use a positive goal and nonnegative tolerances.")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Install Playwright in the browser test environment.") from None

    try:
        if args.check:
            sources = [Path(__file__).resolve().parent]
            output = nullcontext()
        else:
            sources = [args.manual.resolve(strict=True), args.assisted.resolve(strict=True)]
            require(all(source.is_dir() for source in sources))
            roots = dict(zip(MODES, sources))
            output = destination(args.output, roots)
        with output as publish, trial_directory(*sources) as directory:
            base = Path(directory)
            if args.check:
                fixture, roots = observe_review.example(base)
                goal = fixture["goal_bytes"]
                byte_gap, duration_gap = fixture["max_byte_difference"], 0
            else:
                goal = args.goal_bytes
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=args.check, executable_path=os.getenv("CHROME_PATH")
                )
                try:
                    labels = trial(
                        base, browser, roots, goal, byte_gap, duration_gap, scripted=args.check
                    )
                finally:
                    browser.close()
            if publish is not None:
                publish(labels)
    except Unfinished as exc:
        raise SystemExit(str(exc)) from None
    except PrivateFileError as exc:
        raise SystemExit(f"Nothing was saved. {exc}") from None
    except Exception as exc:  # noqa: BLE001 - keep study clips and session URLs private
        # The worksheet is written after the browser is closed, so a lost page saved nothing.
        raise SystemExit(
            stopped(exc)
            or "Labeling did not finish cleanly. Check the private folder for a saved worksheet "
            "or temporary file before retrying. Verify the sets and playback."
        ) from None
    print("Organizer check passed." if args.check else "Private worksheet saved.")


if __name__ == "__main__":
    main()
