"""Score two private decision exports against a labeled storage goal. Never open footage."""

import argparse
import json
import math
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


def evaluate(labels, log, rows, goal):
    clips = labels["clips"]
    require(isinstance(clips, dict) and 1 <= len(clips) <= 10000)
    names = {clip["path"]: uid for uid, clip in clips.items()}
    require(len(rows) == len(names) == len(clips))
    require(all(r["volume"] == labels["volume"] for r in rows))
    decisions = {names[r["path"]]: r for r in rows}
    require(decisions.keys() == clips.keys())
    require(all(row["choice"] in CHOICES for row in rows))
    require(all(type(c["protected"]) is bool for c in clips.values()))
    require(all(isinstance(c.get("good_seconds", []), list) for c in clips.values()))
    require(all(isinstance(r["evidence"], list) for r in rows))
    kept = {uid for uid, r in decisions.items() if r["choice"] in KEPT}
    rejected = {uid for uid, r in decisions.items() if r["choice"] == "reject"}
    protected = {uid for uid, c in clips.items() if c["protected"]}
    marked = {uid: [span(s) for s in r["evidence"]] for uid, r in decisions.items()}
    require(not any(marked[uid] for uid in rejected))
    moments = [(uid, *span(s)) for uid, c in clips.items() for s in c.get("good_seconds", [])]
    protected.update(uid for uid, _, _ in moments)
    confirmed = possible = 0
    credited = set()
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
        eligible = members - protected
        possible += size * len(eligible)
        if preferred in kept:
            credited.update(eligible & rejected)
            confirmed += size * len(eligible & rejected)
    require(possible >= goal)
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
    return {
        "clips": len(clips),
        "review_seconds": elapsed,
        "seconds_to_goal": elapsed if reached else None,
        "eligible_logical_bytes": possible,
        "reviewed_logical_bytes": confirmed,
        "shortfall_bytes": max(goal - confirmed, 0),
        "protected_rejections": len(unsafe),
        "uncredited_rejections": len(rejected - credited),
        "labeled_moments": len(moments),
        "moments_in_rejected_clips": sum(uid in rejected for uid, _, _ in moments),
        "moments_without_full_mark": sum(
            not any(x <= a and b <= y for x, y in marked[uid]) for uid, a, b in moments
        ),
        "rescued": len(rescued),
        "suggestions_reviewed": reviewed,
        "wrong_suggestions": wrong,
        "retrieval": retrieval,
    }


def score(labels, observations, manual, assisted):
    require(count(labels["schema"]) == count(observations["schema"]) == 1)
    goal = count(labels["goal_bytes"])
    require(goal > 0 and observations["first"] in ("manual", "assisted"))
    require(len(manual) == len(assisted))
    require(not observations["manual"]["suggestions"])
    require(not {r["id"] for r in manual} & {r["id"] for r in assisted})
    require(
        not {(r["volume"], r["path"]) for r in manual}
        & {(r["volume"], r["path"]) for r in assisted}
    )
    results = {
        mode: evaluate(labels[mode], observations[mode], rows, goal)
        for mode, rows in (("manual", manual), ("assisted", assisted))
    }
    times = [results[mode]["seconds_to_goal"] for mode in ("manual", "assisted")]
    return {
        "goal_bytes": goal,
        "first": observations["first"],
        **results,
        "seconds_saved": round(times[0] - times[1], 4) if None not in times else None,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("labels", "observations", "manual", "assisted"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    try:
        result = score(
            json.loads(read_file(args.labels)),
            json.loads(read_file(args.observations)),
            load(args.manual, "decisions", "json"),
            load(args.assisted, "decisions", "json"),
        )
    except (OSError, ValueError, IndexError, TypeError, KeyError, OverflowError, RecursionError):
        raise SystemExit(
            "Trial incomplete or inputs inconsistent. Check local reports privately."
        ) from None
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
