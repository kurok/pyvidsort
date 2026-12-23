"""Prepare a private, versioned worksheet for two matched creator review sets."""

import argparse
import json
import os
import secrets
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from pyvidsort import catalog, duplicates, library
from pyvidsort.exchange import MAX_FILE
from tools import observe_review
from tools.benchmark_readonly import roster, trial_directory, within_source
from tools.evaluate_review import count, matched_media, require, score, span

MODES = observe_review.MODES
LIMIT = 1800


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
            raise Unfinished("The labeling window was closed. Nothing was saved.") from None
        if type(exc).__name__ == "TimeoutError":
            raise Unfinished(late + " Nothing was saved.") from None
        raise


def counts(result):
    """Describe the marks and removable copies of one set without its recordings."""
    return (
        f"marked moments {result['labeled_moments']}, outside the numbered groups "
        f"{result['labeled_unique_moments']}, copies that can go {result['eligible_copies']} "
        f"({result['eligible_logical_bytes']:,} bytes)"
    )


def correction(result):
    """Explain which labels differ, or return None if both sets match."""
    if not result["mismatches"]:
        return None
    # Labels cannot change these. The media check before labeling already compares them.
    require(not {"shared_recordings", "formats", "duration"} & set(result["mismatches"]))
    first, second = (counts(result[mode]) for mode in MODES)
    return (
        f"The sets do not match yet. Set 1: {first}. This set: {second}. "
        "Correct this set and save again. Your labels are still here."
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
    labels = {
        "schema": 2,
        "goal_bytes": goal,
        "max_byte_difference": max_byte_difference,
        "max_duration_difference_ms": max_duration_difference_ms,
    }
    note = check = None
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
            marks = {uid: len(c["good_seconds"]) for uid, c in labels[mode]["clips"].items()}
            grouped = {uid for g in labels[mode]["expected_exact"] for uid in g["members"]}
            unique = sum(n for uid, n in marks.items() if uid not in grouped)
            note = (
                f"Set 1: marked moments {sum(marks.values())}, outside the numbered groups "
                f"{unique}. Mark the same numbers here."
            )

            def check(second):
                return correction(score({**labels, MODES[1]: second}, sets=sets))

    result = score(labels, sets=sets)
    require(not result["mismatches"] and result["labels_version_checked"] is True)
    recheck(home, roots, sets)
    require(all(roster(roots[mode]) == before[mode] for mode in MODES))
    return labels


def output_path(output, roots):
    folder = output.parent.resolve(strict=True)
    require(folder.is_dir())
    repo = Path(__file__).resolve().parents[1]
    require(not any(within_source(source, folder) for source in (repo, *roots.values())))
    target = folder / output.name
    if target.exists() or target.is_symlink():
        raise FileExistsError
    return target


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
    except Exception:  # noqa: BLE001 - keep study clips and session URLs private
        raise SystemExit(
            "Labeling did not finish cleanly. Check the private folder for a saved worksheet "
            "or temporary file before retrying. Verify the sets and playback."
        ) from None
    print("Organizer check passed." if args.check else "Private worksheet saved.")


if __name__ == "__main__":
    main()
