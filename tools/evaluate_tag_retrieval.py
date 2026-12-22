"""Measure same-clip retrieval from one fresh, private three-frame Gemma trial.

Use the JSON reports from suggest-tags --frames 3 --apply and suggestions list
--state all on the same fresh disposable home. Only aggregate counts are emitted.
"""

import argparse
import json
import re
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from pyvidsort import local_model, mlx_runtime
from pyvidsort.exchange import read_file
from pyvidsort.library import key
from tools.evaluate_accuracy import unique
from tools.evaluate_tags import completed_pass, costs, measured, require

INVALID = "Tag retrieval trial incomplete or inconsistent. Check the local reports privately."
COVERAGE = "Unscorable tag retrieval trial. Every clip needs coverage at three distinct LRF times."
INPUT_ERRORS = (
    AttributeError,
    KeyError,
    OSError,
    OverflowError,
    RecursionError,
    TypeError,
    ValueError,
)


def terms_by_clip(run, review):
    for report in (run, review):
        require(type(report["schema"]) is int and report["schema"] == 1)
    clips, expected = completed_pass(run)
    require(2 <= len(clips) <= 100)
    costs(run)
    model = run["model"]
    if model in mlx_runtime.MODELS:
        require(run["prompt_version"] == mlx_runtime.PROMPT_VERSION)
    else:
        require(re.fullmatch(r"gemma[0-9]+(?:\.[0-9]+)?:[a-zA-Z0-9_.-]+", model))
        require(
            "cloud" not in model.lower() and run["prompt_version"] == local_model.PROMPT_VERSION
        )
    require(review["command"] == "suggestions" and review["status"] == "ok")
    require(review["applied"] is False and "batch" not in review)
    rows = review["proposals"]
    require(isinstance(rows, list) and len(rows) == len(expected))

    by_clip = {clip: defaultdict(set) for clip in clips}
    labels = {clip: set() for clip in clips}
    paths = {}
    category_counts = Counter()
    for row in rows:
        clip = expected.pop(row["id"], None)
        require(clip is not None and row["clip"] == clip)
        path = row["path"]
        require(isinstance(path, str) and path and paths.setdefault(clip, path) == path)
        require(row["state"] == "pending" and row["resolved"] is None and row["batch"] is None)
        require("resolution" not in row)
        label = row["label"]
        category = row["category"]
        require(label in local_model.VOCAB[category])
        limit = local_model.SCHEMA["properties"][category]["maxItems"]
        term = key(label)
        require(term not in labels[clip])
        labels[clip].add(term)
        evidence = row["evidence"]
        require(evidence["digest"] == run["digest"] and evidence["model"] == model)
        require(evidence["prompt"] == run["prompt_version"])
        moments = evidence["moments"]
        require(isinstance(moments, list) and 1 <= len(moments) <= 3)
        seen = set()
        for moment in moments:
            require(moment["source"] == "lrf")
            at = measured(moment["at"])
            require(at not in seen)
            seen.add(at)
            frame_category = (clip, at, category)
            category_counts[frame_category] += 1
            require(category_counts[frame_category] <= limit)
            by_clip[clip][at].add(term)
    return by_clip


def score(run, review):
    """Return aggregate retrieval counts or a sanitized ValueError."""
    try:
        by_clip = terms_by_clip(run, review)
    except INPUT_ERRORS:
        raise ValueError(INVALID) from None
    if any(len(frames) != 3 for frames in by_clip.values()):
        raise ValueError(COVERAGE)

    queries = {}
    candidates = {}
    for clip, frames in by_clip.items():
        early, middle, late = sorted(frames)
        queries[clip] = frames[middle]
        candidates[clip] = frames[early] | frames[late]

    hits = ties = misses = top3 = 0
    for clip, query in queries.items():
        similarities = {
            candidate: Fraction(len(query & terms), len(query | terms))
            for candidate, terms in candidates.items()
        }
        same_clip = similarities[clip]
        if not same_clip:
            misses += 1
            continue
        better = sum(similarity > same_clip for similarity in similarities.values())
        equal = sum(similarity == same_clip for similarity in similarities.values())
        if better:
            misses += 1
        elif equal == 1:
            hits += 1
        else:
            ties += 1
        top3 += better + equal <= 3

    return {
        "candidates": len(candidates),
        "queries": len(queries),
        "strict_top1": hits,
        "top1_ties": ties,
        "top1_misses": misses,
        "strict_top3": top3,
    }


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error("Supply the run and proposal report paths.")


def main():
    parser = PrivateArgumentParser(
        prog="python -m tools.evaluate_tag_retrieval", description=__doc__
    )
    parser.add_argument("run_json", type=Path)
    parser.add_argument("proposals_json", type=Path)
    args = parser.parse_args()
    try:
        run = json.loads(read_file(args.run_json), object_pairs_hook=unique)
        review = json.loads(read_file(args.proposals_json), object_pairs_hook=unique)
    except INPUT_ERRORS:
        raise SystemExit(INVALID) from None
    try:
        result = score(run, review)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
