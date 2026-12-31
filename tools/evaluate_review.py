"""Score two private decision exports against a labeled storage goal. Never open footage."""

import argparse
import json
import math
import re
from pathlib import Path

from pyvidsort.exchange import load, read_json
from pyvidsort.library import CHOICES

HELPERS = ("keyword", "filter", "thumbnail", "notes", "other")
KEPT = ("keep", "protected")
ENDS = ("claimed", "stopped", "timeout")
COVERAGE = ("single_mark", "combined_marks", "partial", "no_overlap")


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
        require(isinstance(group, dict))
        require(
            group.get("verification") == "full byte comparison" and "keeper_volume" not in group
        )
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


def per_reviewed_gib(measured, credited):
    """Scale before float conversion so only the final rate can overflow."""
    if not credited:
        return None
    numerator, denominator = measured.as_integer_ratio()
    try:
        return round((numerator * 2**30) / (denominator * credited), 6)
    except OverflowError:
        return None


def resources(data, credited):
    """Keep USB counter gaps distinct from a measured zero or a logical estimate."""
    require(
        isinstance(data, dict) and set(data) == {"cpu_seconds", "catalog_bytes", "usb_read_bytes"}
    )
    cpu = seconds(data["cpu_seconds"])
    catalog = count(data["catalog_bytes"])
    reads = data["usb_read_bytes"]
    if reads is not None:
        count(reads)
    return {
        "cpu_seconds": cpu,
        "catalog_bytes": catalog,
        "usb_read_bytes": reads,
        "usb_bytes_per_reviewed_byte": (
            round(reads / credited, 6) if credited and reads is not None else None
        ),
        "cpu_seconds_per_reviewed_gib": per_reviewed_gib(cpu, credited),
        "catalog_bytes_per_reviewed_gib": per_reviewed_gib(catalog, credited),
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


def minimum_to_goal(sizes, goal):
    """Take the largest available contributions first to minimize their count."""
    for minimum, size in enumerate(sorted(sizes, reverse=True), 1):
        goal -= size
        if goal <= 0:
            return minimum
    raise ValueError("Insufficient eligible bytes for the goal.")


def reaching_goal_alone(sizes, goal):
    return sum(size >= goal for size in sizes)


def held_clips(labels):
    """Clips the organizer wants kept, by explicit hold, marked moment or keeper choice."""
    held = {
        uid
        for uid, clip in labels["clips"].items()
        if clip["protected"] or clip.get("good_seconds")
    }
    return held | {group["preferred"] for group in labels["expected_exact"]}


def classify_moments(moments, marks):
    """Classify one clip's intervals using forward scans of marks and their union."""
    marks = sorted(marks)
    merged = []
    for start, end in marks:
        if merged and start <= merged[-1][1]:
            previous_start, previous_end = merged[-1]
            merged[-1] = previous_start, max(previous_end, end)
        else:
            merged.append((start, end))

    individual = iter(marks)
    mark = next(individual, None)
    longest_end = 0
    continuous = iter(merged)
    block = next(continuous, None)
    for start, end in sorted(moments):
        # Among marks that start by this moment, only the farthest end matters.
        while mark is not None and mark[0] <= start:
            longest_end = max(longest_end, mark[1])
            mark = next(individual, None)
        if longest_end >= end:
            yield "single_mark"
            continue

        while block is not None and block[1] <= start:
            block = next(continuous, None)
        if block is None or end <= block[0]:
            yield "no_overlap"
        elif block[0] <= start and end <= block[1]:
            yield "combined_marks"
        else:
            yield "partial"


def evaluate(labels, log, rows, goal, exact):
    require(isinstance(labels, dict))
    clips = labels["clips"]
    require(isinstance(clips, dict) and 1 <= len(clips) <= 10000)
    require(all(isinstance(clip, dict) for clip in clips.values()))
    names = {clip["path"]: uid for uid, clip in clips.items()}
    require(len(names) == len(clips) and all(isinstance(p, str) and p for p in names))
    require(all(type(c["protected"]) is bool for c in clips.values()))
    require(all(isinstance(c.get("good_seconds", []), list) for c in clips.values()))
    moments = {
        uid: [span(s) for s in clip["good_seconds"]]
        for uid, clip in clips.items()
        if clip.get("good_seconds")
    }
    expected = {}
    eligible = {}
    grouped = set()
    groups = labels["expected_exact"]
    require(isinstance(groups, list) and all(isinstance(group, dict) for group in groups))
    protected = held_clips(labels)
    copies_per_group = []
    for group in groups:
        members, preferred, size = group["members"], group["preferred"], count(group["bytes"])
        require(isinstance(members, list) and len(set(members)) == len(members) >= 2 and size > 0)
        members = set(members)
        require(members <= clips.keys() and preferred in members and not grouped & members)
        grouped.update(members)
        expected[frozenset(clips[uid]["path"] for uid in members)] = size
        copies = members - protected
        copies_per_group.append(len(copies))
        for uid in copies:
            eligible[uid] = (preferred, size)
    sizes = []
    bytes_by_keeper = {}
    for keeper, size in eligible.values():
        sizes.append(size)
        bytes_by_keeper[keeper] = bytes_by_keeper.get(keeper, 0) + size
    labeled_moments = sum(map(len, moments.values()))
    unique_moments = sum(len(intervals) for uid, intervals in moments.items() if uid not in grouped)
    workload = {
        "clips": len(clips),
        "exact_groups": len(groups),
        "eligible_copies": len(eligible),
        "eligible_copies_per_group": sorted(copies_per_group, reverse=True),
        "eligible_logical_bytes": sum(sizes),
        "minimum_copies_to_goal": minimum_to_goal(sizes, goal),
        "minimum_keepers_to_goal": minimum_to_goal(bytes_by_keeper.values(), goal),
        "copies_reaching_goal_alone": reaching_goal_alone(sizes, goal),
        "groups_reaching_goal_alone": reaching_goal_alone(bytes_by_keeper.values(), goal),
        "labeled_moments": labeled_moments,
        "labeled_unique_moments": unique_moments,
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
    require(isinstance(rescued, list))
    rescued_ids = set(rescued)
    require(len(rescued_ids) == len(rescued) and rescued_ids <= kept)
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
    uncredited = rejected - credited
    end = log.get("end", "claimed")
    require(end in ENDS)
    if "end" in log:
        workload["end"] = end
    reached = end == "claimed" and confirmed >= goal and rejected <= credited
    coverage = dict.fromkeys(COVERAGE, 0)
    unique_coverage = dict.fromkeys(COVERAGE, 0)
    rescued_coverage = dict.fromkeys(COVERAGE, 0)
    rescued_unique_coverage = dict.fromkeys(COVERAGE, 0)
    rejected_moments = rejected_unique_moments = 0
    for uid, intervals in moments.items():
        unique = uid not in grouped
        was_rescued = uid in rescued_ids
        if uid in rejected:
            rejected_moments += len(intervals)
            if unique:
                rejected_unique_moments += len(intervals)
        for category in classify_moments(intervals, marked[uid]):
            coverage[category] += 1
            if unique:
                unique_coverage[category] += 1
            if was_rescued:
                rescued_coverage[category] += 1
                if unique:
                    rescued_unique_coverage[category] += 1
    if "resources" in log:
        workload["resources"] = resources(log["resources"], confirmed)
    return {
        **workload,
        "review_seconds": elapsed,
        "seconds_to_goal": elapsed if reached else None,
        "reviewed_logical_bytes": confirmed,
        "shortfall_bytes": max(goal - confirmed, 0),
        "protected_rejections": len(unsafe),
        "uncredited_rejections": len(uncredited),
        "uncredited_reasons": {
            "protected": len(unsafe),
            "outside_exact_group": len(uncredited - protected - grouped),
            "keeper_not_retained": len(uncredited & eligible.keys()),
        },
        "moment_coverage": coverage if labeled_moments else None,
        "unique_moment_coverage": unique_coverage if unique_moments else None,
        "moments_in_rejected_clips": rejected_moments,
        "moments_without_full_mark": labeled_moments - coverage["single_mark"],
        "unique_moments_in_rejected_clips": rejected_unique_moments if unique_moments else None,
        "unique_moments_without_full_mark": (
            unique_moments - unique_coverage["single_mark"] if unique_moments else None
        ),
        "rescued": len(rescued_ids),
        "moments_in_rescued_clips": sum(rescued_coverage.values()) if labeled_moments else None,
        "unique_moments_in_rescued_clips": (
            sum(rescued_unique_coverage.values()) if unique_moments else None
        ),
        "rescued_moment_coverage": rescued_coverage if labeled_moments else None,
        "rescued_unique_moment_coverage": rescued_unique_coverage if unique_moments else None,
        "suggestions_reviewed": reviewed,
        "wrong_suggestions": wrong,
        "retrieval": retrieval,
    }


def matched_media(labels, sets, exports, results, mismatches, *, versioned):
    """Check the complete preflight roster, including clips outside exact groups."""
    require(count(sets["schema"]) == 1 and sets["command"] == "review-sets")
    tolerance = count(labels.get("max_duration_difference_ms", 0))
    if count(sets["shared_groups"]):
        mismatches.append("shared_recordings")
    versions = set()
    profiles = []
    for mode, rows in zip(("manual", "assisted"), exports):
        data = sets[mode]
        clips = data.get("clips")
        paths = {c["path"]: c for c in labels[mode]["clips"].values()}
        require(isinstance(clips, dict) and clips.keys() == paths.keys())
        require(all(isinstance(clip, dict) for clip in clips.values()))
        members = set()
        for group in data["exact"]["groups"]:
            for path, uid in group["member_ids"].items():
                require(clips[path]["id"] == uid and clips[path]["bytes"] == group["size"])
                members.add(path)
        if rows is not None:
            for row in rows:
                entry = clips[row["path"]]
                require(row["id"] == entry["id"])
                require(all(end <= entry["duration"] for _, end in row["evidence"]))
        profile = {}
        for path, clip in clips.items():
            uid = clip.get("id")
            require(
                isinstance(uid, str) and re.fullmatch("[0-9a-f]{32}", uid) and uid not in versions
            )
            if versioned:
                require(paths[path].get("version") == uid)
            versions.add(uid)
            duration = seconds(clip["duration"])
            require(duration > 0 and count(clip["bytes"]) > 0 and count(clip["format"]) > 0)
            require(all(end <= duration for _, end in paths[path].get("good_seconds", [])))
            profile.setdefault((path in members, clip["format"]), []).append(duration)
        results[mode]["playback_seconds"] = round(sum(c["duration"] for c in clips.values()), 6)
        profiles.append(profile)
    left, right = profiles
    if {k: len(v) for k, v in left.items()} != {k: len(v) for k, v in right.items()}:
        mismatches.append("formats")
        return None
    largest = max(
        round(abs(a - b) * 1000, 6)
        for key in left
        for a, b in zip(sorted(left[key]), sorted(right[key]))
    )
    if largest > tolerance:
        mismatches.append("duration")
    return largest


def score(labels, observations=None, manual=None, assisted=None, *, exact=None, sets=None):
    schema = count(labels["schema"])
    require(schema in (1, 2))
    versioned = schema == 2
    require(not versioned or sets is not None)
    goal = count(labels["goal_bytes"])
    tolerance = count(labels.get("max_byte_difference", 0))
    require(goal > 0)
    modes = ("manual", "assisted")
    if sets is not None:
        require(exact is None and isinstance(sets, dict))
        require(all(isinstance(sets.get(mode), dict) for mode in modes))
        exact = [sets[mode].get("exact") for mode in modes]
    else:
        require("max_duration_difference_ms" not in labels)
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
    if not versioned:
        require("version" not in labels)
        for mode in modes:
            require("version" not in labels[mode])
            require(all("version" not in clip for clip in labels[mode]["clips"].values()))
            require(all("version" not in group for group in labels[mode]["expected_exact"]))
    if labels["manual"]["volume"] == labels["assisted"]["volume"]:
        paths = [{c["path"] for c in labels[mode]["clips"].values()} for mode in modes]
        require(not paths[0] & paths[1])
    left, right = results["manual"], results["assisted"]
    require(left["clips"] == right["clips"])
    mismatches = [
        key
        for key in (
            "exact_groups",
            "eligible_copies",
            "eligible_copies_per_group",
            "minimum_copies_to_goal",
            "minimum_keepers_to_goal",
            "copies_reaching_goal_alone",
            "groups_reaching_goal_alone",
            "labeled_moments",
            "labeled_unique_moments",
        )
        if left[key] != right[key]
    ]
    if abs(left["eligible_logical_bytes"] - right["eligible_logical_bytes"]) > tolerance:
        mismatches.append("eligible_logical_bytes")
    if sets is not None:
        largest = matched_media(
            labels, sets, (manual, assisted), results, mismatches, versioned=versioned
        )
    result = {
        "goal_bytes": goal,
        "max_byte_difference": tolerance,
        "exact_reports_checked": exact is not None,
        "media_checked": sets is not None,
        "labels_version_checked": versioned,
        "mismatches": mismatches,
        **results,
    }
    if sets is not None:
        result["max_duration_difference_ms"] = labels.get("max_duration_difference_ms", 0)
        result["largest_observed_difference_ms"] = largest
        result["shared_groups"] = sets["shared_groups"]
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
    evidence = p.add_mutually_exclusive_group()
    evidence.add_argument("--sets", type=Path, help="private comparison from tools.prepare_review")
    evidence.add_argument(
        "--exact",
        type=Path,
        nargs=2,
        metavar=("MANUAL", "ASSISTED"),
        help="private exact JSON reports from before review. Supply only labels and --exact to check sets in advance",
    )
    args = p.parse_args()
    try:
        labels = read_json(args.labels)
        reports = [read_json(path) for path in args.exact] if args.exact else None
        sets = read_json(args.sets) if args.sets else None
        require(not args.sets or isinstance(sets, dict))
        if args.observations is None:
            result = score(labels, exact=reports, sets=sets)
        else:
            require(args.manual and args.assisted)
            result = score(
                labels,
                read_json(args.observations),
                load(args.manual, "decisions", "json"),
                load(args.assisted, "decisions", "json"),
                exact=reports,
                sets=sets,
            )
    except (OSError, ValueError, IndexError, TypeError, KeyError, OverflowError, RecursionError):
        raise SystemExit(
            "Trial incomplete or inputs inconsistent. Check local reports privately."
        ) from None
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
