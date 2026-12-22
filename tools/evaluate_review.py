"""Score two private decision exports against a labeled storage goal. Never open footage."""

import argparse
import json
import math
import re
from pathlib import Path

from pyvidsort.exchange import load, read_file
from pyvidsort.library import CHOICES

HELPERS = ("keyword", "filter", "thumbnail", "notes", "other")
KEPT = ("keep", "protected")


def require(ok):
    if not ok:
        raise ValueError("Invalid or unmatched review trial.")


def seconds(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0)
    return value


def span(interval):
    require(isinstance(interval, list) and len(interval) == 2)
    start, end = (seconds(t) for t in interval)
    require(start < end)
    return start, end


def count(value):
    require(type(value) is int and value >= 0)
    return value


def check_exact(report, volume, expected, rows):
    """Bind the worksheet to single-volume byte comparisons and reviewed versions."""
    require(count(report["schema"]) == 1 and report["command"] == "duplicates")
    require(report["volume"] == volume and "keeper_volumes" not in report)
    require(report["status"] == "ok" and report["complete"] is True and report["errors"] == [])
    require(isinstance(report["groups"], list) and len(report["groups"]) == len(expected))
    versions = {row["path"]: row["id"] for row in rows} if rows is not None else None
    seen = set()
    total = 0
    for group in report["groups"]:
        require(group["verification"] == "full byte comparison" and "keeper_volume" not in group)
        copies = group["copies"]
        require(isinstance(copies, list) and copies)
        members = frozenset([group["keeper"], *copies])
        require(len(members) == len(copies) + 1 and members in expected)
        size = count(group["size"])
        require(size == expected.pop(members))
        require(count(group["logical_potential_bytes"]) == size * len(copies))
        total += size * len(copies)
        ids = group["member_ids"]
        require(isinstance(ids, dict) and ids.keys() == members)
        for path, uid in ids.items():
            require(re.fullmatch("[0-9a-f]{32}", uid) and uid not in seen)
            require(versions is None or versions[path] == uid)
            seen.add(uid)
    require(not expected and count(report["logical_potential_bytes"]) == total)
    metrics = report["metrics"]
    return {
        "cpu_seconds": seconds(metrics["cpu_seconds"]),
        "measured_read_bytes": count(metrics["measured_read_bytes"]),
    }


def resources(data, credited):
    """Keep USB counter gaps distinct from a measured zero or a logical estimate."""
    require(
        isinstance(data, dict) and set(data) == {"cpu_seconds", "catalog_bytes", "usb_read_bytes"}
    )
    reads = data["usb_read_bytes"]
    if reads is not None:
        count(reads)
    return {
        "cpu_seconds": seconds(data["cpu_seconds"]),
        "catalog_bytes": count(data["catalog_bytes"]),
        "usb_read_bytes": reads,
        "usb_bytes_per_reviewed_byte": (
            round(reads / credited, 6) if credited and reads is not None else None
        ),
    }


def resource_change(manual, assisted):
    a, b = manual.get("resources"), assisted.get("resources")
    if a is None or b is None:
        return None
    before, after = a["usb_read_bytes"], b["usb_read_bytes"]
    return {
        "cpu_seconds": round(b["cpu_seconds"] - a["cpu_seconds"], 6),
        "catalog_bytes": b["catalog_bytes"] - a["catalog_bytes"],
        "usb_read_bytes": after - before if None not in (before, after) else None,
    }


def evaluate(labels, log, rows, goal, exact):
    clips = labels["clips"]
    require(isinstance(clips, dict) and 1 <= len(clips) <= 10000)
    names = {clip["path"]: uid for uid, clip in clips.items()}
    require(len(names) == len(clips) and all(isinstance(p, str) and p for p in names))
    require(all(type(c["protected"]) is bool for c in clips.values()))
    require(all(isinstance(c.get("good_seconds", []), list) for c in clips.values()))
    protected = {uid for uid, c in clips.items() if c["protected"]}
    moments = [(uid, *span(s)) for uid, c in clips.items() for s in c.get("good_seconds", [])]
    protected.update(uid for uid, _, _ in moments)
    expected = {}
    eligible = {}
    seen = set()
    groups = labels["expected_exact"]
    require(isinstance(groups, list))
    for group in groups:
        members, preferred, size = group["members"], group["preferred"], count(group["bytes"])
        require(isinstance(members, list) and len(set(members)) == len(members) >= 2 and size > 0)
        members = set(members)
        require(members <= clips.keys() and preferred in members and not seen & members)
        seen.update(members)
        protected.add(preferred)
        expected[frozenset(clips[uid]["path"] for uid in members)] = size
        for uid in members - protected:
            eligible[uid] = (preferred, size)
    sizes = sorted((size for _, size in eligible.values()), reverse=True)
    possible = sum(sizes)
    require(possible >= goal)
    remaining = goal
    for minimum, size in enumerate(sizes, 1):
        remaining -= size
        if remaining <= 0:
            break
    workload = {
        "clips": len(clips),
        "exact_groups": len(groups),
        "eligible_copies": len(eligible),
        "eligible_logical_bytes": possible,
        "minimum_copies_to_goal": minimum,
        "labeled_moments": len(moments),
    }
    if exact is not None:
        workload["exact_check"] = check_exact(exact, labels["volume"], expected, rows)
    if rows is None:
        return workload

    require(len(rows) == len(names) and all(r["volume"] == labels["volume"] for r in rows))
    decisions = {names[r["path"]]: r for r in rows}
    require(decisions.keys() == clips.keys())
    require(all(row["choice"] in CHOICES for row in rows))
    require(all(isinstance(r["evidence"], list) for r in rows))
    kept = {uid for uid, r in decisions.items() if r["choice"] in KEPT}
    rejected = {uid for uid, r in decisions.items() if r["choice"] == "reject"}
    marked = {uid: [span(s) for s in r["evidence"]] for uid, r in decisions.items()}
    require(not any(marked[uid] for uid in rejected))
    credited = {uid for uid, (keeper, _) in eligible.items() if uid in rejected and keeper in kept}
    confirmed = sum(eligible[uid][1] for uid in credited)
    elapsed = seconds(log["elapsed_seconds"])
    require(elapsed > 0)
    rescued = log["rescued"]
    require(isinstance(rescued, list) and len(set(rescued)) == len(rescued))
    require(set(rescued) <= kept)
    reviewed, wrong = count(log["suggestions"]), count(log["wrong"])
    require(wrong <= reviewed)
    lookup = log.get("lookup")
    retrieval = None
    if lookup is not None:
        uid, index = labels["target"]
        target = span(clips[uid]["good_seconds"][count(index)])
        choice = lookup["selected"]
        require(choice is None or choice in clips)
        hints = lookup["helped"]
        require(isinstance(hints, list) and set(hints) <= set(HELPERS))
        at = lookup["replayed_at"]
        if at is not None:
            require(choice is not None)
            seconds(at)
        retrieval = {
            "offline_seconds": seconds(lookup["offline_seconds"]),
            "correct_clip": choice == uid,
            "replayed_in_range": choice == uid and at is not None and target[0] <= at < target[1],
            "helped": {h: h in hints for h in HELPERS},
        }
    unsafe = rejected & protected
    reached = confirmed >= goal and rejected <= credited
    if "resources" in log:
        workload["resources"] = resources(log["resources"], confirmed)
    return {
        **workload,
        "review_seconds": elapsed,
        "seconds_to_goal": elapsed if reached else None,
        "reviewed_logical_bytes": confirmed,
        "shortfall_bytes": max(goal - confirmed, 0),
        "protected_rejections": len(unsafe),
        "uncredited_rejections": len(rejected - credited),
        "moments_in_rejected_clips": sum(uid in rejected for uid, _, _ in moments),
        "moments_without_full_mark": sum(
            not any(x <= a and b <= y for x, y in marked[uid]) for uid, a, b in moments
        ),
        "rescued": len(rescued),
        "suggestions_reviewed": reviewed,
        "wrong_suggestions": wrong,
        "retrieval": retrieval,
    }


def score(labels, observations=None, manual=None, assisted=None, *, exact=None):
    require(count(labels["schema"]) == 1)
    goal = count(labels["goal_bytes"])
    tolerance = count(labels.get("max_byte_difference", 0))
    require(goal > 0)
    modes = ("manual", "assisted")
    if observations is None:
        require(exact is not None and manual is None and assisted is None)
    else:
        require(count(observations["schema"]) == 1 and observations["first"] in modes)
        require(len(manual) == len(assisted))
        require(not observations["manual"]["suggestions"])
        require(not {r["id"] for r in manual} & {r["id"] for r in assisted})
    if exact is not None:
        require(len(exact) == 2 and all(isinstance(report, dict) for report in exact))
    results = {
        mode: evaluate(
            labels[mode],
            observations[mode] if observations is not None else None,
            rows,
            goal,
            exact[i] if exact is not None else None,
        )
        for i, (mode, rows) in enumerate(zip(modes, (manual, assisted)))
    }
    if labels["manual"]["volume"] == labels["assisted"]["volume"]:
        paths = [{c["path"] for c in labels[mode]["clips"].values()} for mode in modes]
        require(not paths[0] & paths[1])
    left, right = results["manual"], results["assisted"]
    require(left["clips"] == right["clips"])
    mismatches = [
        key
        for key in ("exact_groups", "eligible_copies", "minimum_copies_to_goal", "labeled_moments")
        if left[key] != right[key]
    ]
    if abs(left["eligible_logical_bytes"] - right["eligible_logical_bytes"]) > tolerance:
        mismatches.append("eligible_logical_bytes")
    result = {
        "goal_bytes": goal,
        "max_byte_difference": tolerance,
        "exact_reports_checked": exact is not None,
        "mismatches": mismatches,
        **results,
    }
    if observations is not None:
        a, b = left["seconds_to_goal"], right["seconds_to_goal"]
        result["first"] = observations["first"]
        matched = not mismatches and None not in (a, b)
        result["seconds_saved"] = round(a - b, 4) if matched else None
        if "resources" in left or "resources" in right:
            result["resource_change"] = resource_change(left, right) if matched else None
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("labels", type=Path)
    for name in ("observations", "manual", "assisted"):
        p.add_argument(name, type=Path, nargs="?")
    p.add_argument(
        "--exact",
        type=Path,
        nargs=2,
        metavar=("MANUAL", "ASSISTED"),
        help="private exact JSON reports from before review. Supply only labels and --exact to check sets in advance",
    )
    args = p.parse_args()
    try:
        labels = json.loads(read_file(args.labels))
        reports = [json.loads(read_file(path)) for path in args.exact] if args.exact else None
        if args.observations is None:
            result = score(labels, exact=reports)
        else:
            require(args.manual and args.assisted)
            result = score(
                labels,
                json.loads(read_file(args.observations)),
                load(args.manual, "decisions", "json"),
                load(args.assisted, "decisions", "json"),
                exact=reports,
            )
    except (OSError, ValueError, IndexError, TypeError, KeyError, OverflowError, RecursionError):
        raise SystemExit(
            "Trial incomplete or inputs inconsistent. Check local reports privately."
        ) from None
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
