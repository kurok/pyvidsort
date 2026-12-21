"""Aggregate a private, labeled trial without printing paths, tags or model replies."""

import argparse
import json
import math
from pathlib import Path

from pyvidsort.exchange import read_file
from pyvidsort.library import key, keywords


def labels(words):
    return {key(w) for w in keywords(words)}


def score(truth, manual, assisted, review, run, manual_s, assisted_s):
    if not all(math.isfinite(t) and t >= 0 for t in (manual_s, assisted_s)):
        raise ValueError("Use nonnegative measured times.")
    gold = {
        clip["path"]: labels(clip["tags"]) for clip in truth["clips"].values() if "tags" in clip
    }
    if not gold or len(gold) != sum("tags" in clip for clip in truth["clips"].values()):
        raise ValueError("Choose unique labeled relative paths on one drive.")

    def results(export, seconds):
        if export["kind"] != "tags" or export["schema"] != 1:
            raise ValueError("Supply a JSON tag export.")
        rows = [row for row in export["rows"] if row["path"] in gold]
        actual = {row["path"]: labels(row["keywords"]) for row in rows}
        if len(rows) != len(gold) or actual.keys() != gold.keys():
            raise ValueError("Use exactly one entry per labeled clip.")
        expected = {(path, term) for path, words in gold.items() for term in words}
        observed = {(path, term) for path, words in actual.items() for term in words}
        queries = {term for _, term in expected}
        return {
            "elapsed_seconds": seconds,
            "correct": len(expected & observed),
            "wrong": len(observed - expected),
            "missed": len(expected - observed),
            "queries": len(queries),
            "exact_retrievals": sum(
                {p for p, t in observed if t == q} == {p for p, t in expected if t == q}
                for q in queries
            ),
        }

    if not run.get("analyzed") or run.get("skipped") or run.get("errors"):
        raise ValueError("No complete local inference trial. Do not infer model performance.")
    rows = [p for p in review["proposals"] if p["path"] in gold]
    if any(r["state"] == "pending" or r["evidence"]["digest"] != run["digest"] for r in rows):
        raise ValueError("Complete review for a single model version.")
    return {
        "clips": len(gold),
        "manual": results(manual, manual_s),
        "assisted": results(assisted, assisted_s),
        "accepted": sum(r["state"] == "accepted" for r in rows),
        "edited": sum(r["state"] == "renamed" for r in rows),
        "dismissed": sum(r["state"] == "dismissed" for r in rows),
        "incorrect_proposals": sum(key(r["label"]) not in gold[r["path"]] for r in rows),
        "cpu_seconds": run["metrics"]["cpu_seconds"],
        "peak_rss_bytes": run["metrics"]["peak_rss_bytes"],
        "model_bytes": run["model_bytes"],
        "review_growth_bytes": run["review_growth_bytes"],
        "gpu_usage": run.get("gpu_usage"),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    files = ("truth", "manual", "assisted", "review", "run")
    for name in files:
        p.add_argument(name, type=Path)
    p.add_argument("--manual-seconds", required=True, type=float)
    p.add_argument("--assisted-seconds", required=True, type=float)
    args = p.parse_args()
    result = score(
        *(json.loads(read_file(getattr(args, name))) for name in files),
        args.manual_seconds,
        args.assisted_seconds,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
