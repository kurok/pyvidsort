"""Aggregate a private, labeled trial without printing paths, tags or model replies."""

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path

from pyvidsort.exchange import read_file
from pyvidsort.library import key, keywords, tagset


def require(ok):
    if not ok:
        raise ValueError("Incomplete or inconsistent tagging trial.")


def measured(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0)
    return value


def runtime_memory(run):
    if "runtime_memory" not in run:
        return None  # Earlier reports recorded only per-process high-water marks.
    stats = run["runtime_memory"]
    require(isinstance(stats, dict) and stats.get("limit_exceeded") is False)
    samples, peak, limit = stats.get("samples"), stats.get("peak_rss_bytes"), run.get("max_mib")
    require(type(samples) is int and samples > 0)
    require(type(limit) is int and type(peak) is int and 0 < peak <= limit * (1 << 20))
    return {"samples": samples, "peak_rss_bytes": peak, "max_mib": limit}


def labels(words):
    return {key(w) for w in keywords(words)}


def roster(export, gold):
    require(export["kind"] == "tags" and type(export["schema"]) is int and export["schema"] == 1)
    rows = export["rows"]
    require(isinstance(rows, list) and len(rows) == len(gold))
    require(len({r["volume"] for r in rows}) == 1)
    identities = {}
    whole = {}
    searchable = {}
    for row in rows:
        uid, path = row["id"], row["path"]
        require(re.fullmatch("[0-9a-f]{32}", uid) and uid not in identities)
        require(path in gold and path not in whole)
        require(type(row["bytes"]) is int and row["bytes"] > 0)
        identities[uid] = (row["volume"], path, row["bytes"])
        whole[path] = labels(row["keywords"])
        # The library index also includes keywords on saved ranges.
        ranges = row.get("ranges", [])
        require(isinstance(ranges, list) and len(ranges) <= 500)
        for saved in ranges:
            require(isinstance(saved, dict))
            keywords(saved.get("keywords"))
        searchable[path] = tagset({"keywords": row["keywords"], "ranges": ranges})
    return identities, whole, searchable


def checked_proposals(review, run, identities, assisted):
    """Match the exact proposal IDs saved by a single, fresh inference pass."""
    require(run["command"] == "suggest-tags" and run["status"] == "ok")
    require(run["applied"] is True and run["fits"] is True and not run.get("skipped"))
    require(all(type(run[k]) is int for k in ("reused", "selected", "analyzed", "proposed")))
    require(run["errors"] == [] and run["reused"] == 0)
    require(run["analyzed"] == run["selected"] == len(identities))
    require(re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", run["digest"]))
    require(all(isinstance(run[k], str) and run[k] for k in ("model", "prompt_version")))
    analyzed = run["analyzed_clips"]
    require(isinstance(analyzed, list) and len(analyzed) == len(identities))
    require({c["id"] for c in analyzed} == identities.keys())
    expected = {}
    for clip in analyzed:
        require(isinstance(clip["proposal_ids"], list))
        for uid in clip["proposal_ids"]:
            require(re.fullmatch("[0-9a-f]{24}", uid) and uid not in expected)
            expected[uid] = clip["id"]
    require(review["command"] == "suggestions" and review["status"] == "ok")
    rows = review["proposals"]
    require(isinstance(rows, list) and len(rows) == run["proposed"] == len(expected))
    for row in rows:
        clip = expected.pop(row["id"], None)
        require(clip is not None and row["clip"] == clip and row["path"] == identities[clip][1])
        require(row["state"] in ("accepted", "renamed", "dismissed"))
        require(isinstance(row["label"], str) and key(row["label"]))
        if row["state"] == "dismissed":
            require(row["resolved"] is None)
        else:
            require(isinstance(row["resolved"], str) and key(row["resolved"]))
            # A pre-review export can have the same clip identity and size.
            # Confirm the decision is present on this clip, including corrections.
            require(key(row["resolved"]) in assisted[row["path"]])
            if row["state"] == "accepted":
                require(key(row["label"]) == key(row["resolved"]))
        evidence = row["evidence"]
        require(evidence["digest"] == run["digest"] and evidence["model"] == run["model"])
        require(evidence["prompt"] == run["prompt_version"])
        moments = evidence["moments"]
        require(isinstance(moments, list) and 1 <= len(moments) <= 3)
        for moment in moments:
            require(moment["source"] in ("original", "lrf"))
            measured(moment["at"])
    return rows


def results(gold, whole, searchable, seconds):
    def by_term(data):
        index = defaultdict(set)
        for path, terms in data.items():
            for term in terms:
                index[term].add(path)
        return index

    def exact(index):
        return sum(index.get(term) == paths for term, paths in expected.items())

    expected = by_term(gold)
    observed = by_term(whole)
    correct = sum(len(paths & observed.get(term, set())) for term, paths in expected.items())
    return {
        "elapsed_seconds": measured(seconds),
        "correct": correct,
        "wrong": sum(map(len, whole.values())) - correct,
        "missed": sum(map(len, gold.values())) - correct,
        "queries": len(expected),
        "exact_retrievals": exact(by_term(searchable)),
        "whole_clip_exact_retrievals": exact(observed),
    }


def reference(truth):
    labeled = [clip for clip in truth["clips"].values() if "tags" in clip]
    gold = {clip["path"]: labels(clip["tags"]) for clip in labeled}
    require(0 < len(gold) == len(labeled) <= 100)
    return gold


def manual_baseline(truth, manual, seconds):
    gold = reference(truth)
    _, baseline, searchable = roster(manual, gold)
    require(measured(seconds) > 0)
    return {"clips": len(gold), "manual": results(gold, baseline, searchable, seconds)}


def score(truth, manual, assisted, review, run, manual_s, assisted_s):
    if not run.get("analyzed") or run.get("skipped") or run.get("errors"):
        raise ValueError("No complete local inference trial. Do not infer model performance.")
    gold = reference(truth)
    identities, baseline, manual_search = roster(manual, gold)
    compared, assisted_labels, assisted_search = roster(assisted, gold)
    require(identities == compared)
    rows = checked_proposals(review, run, identities, assisted_labels)
    runtime = measured(run["metrics"]["elapsed_seconds"])
    require(measured(manual_s) > 0 and measured(assisted_s) > 0 and assisted_s >= runtime)
    require(type(run["model_bytes"]) is int and run["model_bytes"] > 0)
    require(type(run["review_growth_bytes"]) is int)
    gpu = run.get("gpu_usage")
    return {
        "clips": len(gold),
        "manual": results(gold, baseline, manual_search, manual_s),
        "assisted": results(gold, assisted_labels, assisted_search, assisted_s),
        "inference_elapsed_seconds": runtime,
        "seconds_saved": round(manual_s - assisted_s, 4),
        "accepted": sum(r["state"] == "accepted" for r in rows),
        "edited": sum(r["state"] == "renamed" for r in rows),
        "dismissed": sum(r["state"] == "dismissed" for r in rows),
        "incorrect_proposals": sum(key(r["label"]) not in gold[r["path"]] for r in rows),
        "cpu_seconds": measured(run["metrics"]["cpu_seconds"]),
        "peak_rss_bytes": measured(run["metrics"]["peak_rss_bytes"]),
        "runtime_memory": runtime_memory(run),
        "model_bytes": run["model_bytes"],
        "review_growth_bytes": run["review_growth_bytes"],
        "gpu_usage": None if gpu is None else measured(gpu),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    files = ("truth", "manual", "assisted", "review", "run")
    for name in files[:2]:
        p.add_argument(name, type=Path)
    for name in files[2:]:
        p.add_argument(name, type=Path, nargs="?")
    p.add_argument(
        "--manual-only",
        action="store_true",
        help="score only the timed manual tag export without inference",
    )
    p.add_argument("--manual-seconds", required=True, type=float)
    p.add_argument("--assisted-seconds", type=float)
    args = p.parse_args()
    extra = [args.assisted, args.review, args.run, args.assisted_seconds]
    if args.manual_only:
        if any(v is not None for v in extra):
            p.error("Use only the reference, manual export and manual timing with --manual-only.")
    elif any(v is None for v in extra):
        p.error("Supply all comparison reports and both timings or use --manual-only.")
    try:
        paths = files[:2] if args.manual_only else files
        reports = [json.loads(read_file(getattr(args, name))) for name in paths]
        if args.manual_only:
            result = manual_baseline(*reports, args.manual_seconds)
        else:
            result = score(*reports, args.manual_seconds, args.assisted_seconds)
    except (
        OSError,
        ValueError,
        AttributeError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        raise SystemExit(
            "Trial incomplete or inputs inconsistent. Check local reports privately."
        ) from None
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
