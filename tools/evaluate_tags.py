"""Aggregate a private, labeled trial without printing paths, tags or model replies."""

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from pyvidsort import local_model, mlx_runtime, routing
from pyvidsort.exchange import read_json as read_report
from pyvidsort.library import key, keywords, tagset


def require(ok):
    if not ok:
        raise ValueError("Incomplete or inconsistent tagging trial.")


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.usage_error("Check the required arguments and options.")

    def usage_error(self, message):
        super().error(message)


def require_schema(report, *, legacy=False):
    schema = report.get("schema", 1 if legacy else None)
    require(type(schema) is int and schema == 1)


def measured(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0)
    return value


def runtime_memory(run, max_mib):
    if "runtime_memory" not in run:
        return None  # Earlier reports recorded only per-process high-water marks.
    stats = run["runtime_memory"]
    require(isinstance(stats, dict) and stats.get("limit_exceeded") is False)
    samples, peak = stats.get("samples"), stats.get("peak_rss_bytes")
    require(type(samples) is int and samples > 0)
    require(type(max_mib) is int and type(peak) is int and 0 < peak <= max_mib * (1 << 20))
    return {"samples": samples, "peak_rss_bytes": peak, "max_mib": max_mib}


def labels(words):
    return {key(w) for w in keywords(words)}


def file_hashes(rows):
    hashes = {}
    for row in rows:
        digest = row.get("sha256", "")
        if digest == "":
            continue
        require(isinstance(digest, str) and re.fullmatch("[0-9a-fA-F]{64}", digest))
        digest = digest.lower()
        require(hashes.setdefault(row["path"], digest) == digest)
    return hashes


def matching_hashes(first, second):
    """Count agreement between supplied digests for the same path."""
    shared = first.keys() & second.keys()
    require(all(first[path] == second[path] for path in shared))
    return len(shared)


def roster(export, gold):
    require_schema(export)
    require(export["kind"] == "tags")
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
    return identities, whole, searchable, file_hashes(rows)


def completed_pass(run):
    """Match the producers and exact proposal IDs saved by a fresh inference job."""
    require_schema(run, legacy=True)
    if not run.get("analyzed") or run.get("skipped") or run.get("errors"):
        raise ValueError("No complete local inference trial. Do not infer model performance.")
    require(run["command"] == "suggest-tags" and run["status"] == "ok")
    require(run["applied"] is True and run["fits"] is True)
    require(all(type(run[k]) is int for k in ("reused", "selected", "analyzed", "proposed")))
    require(run["errors"] == [] and run["reused"] == 0)
    require(1 <= run["analyzed"] == run["selected"] <= 100)
    require(re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", run["digest"]))
    require(all(isinstance(run[k], str) and run[k] for k in ("model", "prompt_version")))
    auto = run["model"] == routing.AUTO
    if auto:
        policy = run.get("policy")
        require(policy in routing.POLICIES)
        allowed_reasons = (
            routing.LEGACY_REASONS if policy == routing.LEGACY_POLICY else routing.REASONS
        )
    else:
        require(not {"policy", "digests", "stages", "escalated"}.intersection(run))
    if run.get("policy") == routing.COMBINED_POLICY:
        frames = run.get("terrain_frames")
        require(type(frames) is int and 0 <= frames <= 3 * run["analyzed"])
    else:
        require("terrain_frames" not in run)
    analyzed = run["analyzed_clips"]
    require(isinstance(analyzed, list) and len(analyzed) == run["analyzed"])
    completed = {}
    expected = {}
    for clip in analyzed:
        require(re.fullmatch("[0-9a-f]{32}", clip["id"]) and clip["id"] not in completed)
        producer = run["model"]
        if auto:
            producer, reasons = clip.get("producer"), clip.get("reasons")
            require(producer in (routing.FAST, routing.SLOW) and isinstance(reasons, list))
            require(bool(reasons) == (producer == routing.SLOW))
            require(all(reason in allowed_reasons for reason in reasons))
            require(len(reasons) == len(set(reasons)))
            # Coverage triggers are recorded alone. Disagreement triggers may coexist.
            require(
                len(reasons) <= 1 or all(reason in routing.LEGACY_REASONS for reason in reasons)
            )
        else:
            require("producer" not in clip and "reasons" not in clip)
        completed[clip["id"]] = producer
        require(isinstance(clip["proposal_ids"], list))
        for uid in clip["proposal_ids"]:
            require(re.fullmatch("[0-9a-f]{24}", uid) and uid not in expected)
            expected[uid] = clip["id"]
    require(run["proposed"] == len(expected))
    if auto:
        escalated = run.get("escalated")
        require(
            type(escalated) is int
            and escalated == sum(p == routing.SLOW for p in completed.values())
        )
    return completed, expected


def require_supported_prompt(run):
    """Validate the model and prompt pair and return whether the prompt is current."""
    model, prompt = run["model"], run["prompt_version"]
    if model == routing.AUTO:
        policy = run.get("policy")
        require(policy in routing.POLICIES and prompt == routing.prompt_version(policy))
        digests = run.get("digests")
        require(isinstance(digests, dict) and digests.keys() == {routing.FAST, routing.SLOW})
        require(
            all(isinstance(d, str) and re.fullmatch("[0-9a-f]{64}", d) for d in digests.values())
        )
        require(run["digest"] == routing.digest(digests, policy=policy))
        return True
    if model in mlx_runtime.MODELS:
        require(prompt in (mlx_runtime.PROMPT_VERSION, "visible-mlx-v1"))
        return prompt == mlx_runtime.PROMPT_VERSION
    require(re.fullmatch(r"gemma[0-9]+(?:\.[0-9]+)?:[a-zA-Z0-9_.-]+", model))
    require("cloud" not in model.lower() and prompt == local_model.PROMPT_VERSION)
    return True


def require_current_prompt(run):
    require(require_supported_prompt(run))


def proposal_moments(row, run, producer, category_counts=None):
    evidence = row["evidence"]
    digest = run["digest"]
    if run["model"] == routing.AUTO:
        digest = run["digests"][producer]
        require(evidence.get("policy") == run["policy"])
    else:
        require("policy" not in evidence)
    require(evidence["digest"] == digest and evidence["model"] == producer)
    require(evidence["prompt"] == run["prompt_version"])
    moments = evidence["moments"]
    require(isinstance(moments, list) and 1 <= len(moments) <= 3)
    combined = run.get("policy") == routing.COMBINED_POLICY
    if category_counts is not None:
        category = row.get("category")
        require(isinstance(category, str) and row["label"] in local_model.VOCAB.get(category, ()))
        limit = local_model.SCHEMA["properties"][category]["maxItems"]
    times = set()
    for moment in moments:
        source, at = moment["source"], measured(moment["at"])
        require(source in ("original", "lrf"))
        if combined:
            require(moment.keys() == {"at", "source", "prompt"})
            prompt = moment["prompt"]
            label = row["label"]
            standard = mlx_runtime.EVIDENCE_PROMPT_VERSION
            terrain = mlx_runtime.TERRAIN_PROMPT_VERSION
            if label == "landscape":
                require(prompt == routing.COMBINED_PROMPT)
                prompts = (standard, terrain)
            else:
                require(prompt == standard or (prompt == terrain and label in ("water", "trail")))
                prompts = (prompt,)
        else:
            require("prompt" not in moment)
            prompts = (run["prompt_version"],)
        if category_counts is not None:
            require(at not in times)
            times.add(at)
            for prompt in prompts:
                frame_category = (row["clip"], at, category, prompt)
                category_counts[frame_category] += 1
                require(category_counts[frame_category] <= limit)
        yield source, at


def check_combined_frames(run, rows):
    if run.get("policy") != routing.COMBINED_POLICY:
        return
    frames = defaultdict(dict)
    street_clips = set()
    for row in rows:
        clip, label = row["clip"], row["label"]
        if label == "street":
            street_clips.add(clip)
        for moment in row["evidence"]["moments"]:
            frames[clip, moment["at"]][label] = moment["prompt"]

    standard = mlx_runtime.EVIDENCE_PROMPT_VERSION
    terrain = mlx_runtime.TERRAIN_PROMPT_VERSION
    settings = set(local_model.VOCAB["setting"])
    setting_limit = local_model.SCHEMA["properties"]["setting"]["maxItems"]
    required = 0
    for (clip, _), prompts in frames.items():
        primary = {label for label, prompt in prompts.items() if prompt != terrain}
        require(not (routing.RIDER_VIEW | {"landscape"}) <= primary)
        # With a free setting slot, street may have been omitted for the whole clip.
        if clip not in street_clips and len(primary & settings) < setting_limit:
            primary.add("street")
        if any(prompt != standard for prompt in prompts.values()) or routing.needs_terrain(primary):
            required += 1
    require(required <= run["terrain_frames"])


def checked_proposals(review, run, identities, assisted):
    completed, expected = completed_pass(run)
    require(completed.keys() == identities.keys())
    require_schema(review, legacy=True)
    require(review["command"] == "suggestions" and review["status"] == "ok")
    require(review.get("applied", False) is False and "batch" not in review)
    rows = review["proposals"]
    require(isinstance(rows, list) and len(rows) == len(expected))
    # Only the original MLX reports predate the current category checks.
    current = require_supported_prompt(run)
    category_counts = Counter() if current else None
    sources = {}
    times = defaultdict(set)
    seen = set()
    for row in rows:
        clip = expected.pop(row["id"], None)
        require(clip is not None and row["clip"] == clip and row["path"] == identities[clip][1])
        require(row["state"] in ("accepted", "renamed", "dismissed"))
        require("resolution" not in row)
        if "batch" in row:
            batch = row["batch"]
            require(isinstance(batch, str) and re.fullmatch("[0-9a-f]{24}", batch))
        require(isinstance(row["label"], str) and key(row["label"]))
        proposal = (clip, key(row["label"]))
        require(proposal not in seen)
        seen.add(proposal)
        if row["state"] == "dismissed":
            require(row["resolved"] is None)
        else:
            require(isinstance(row["resolved"], str) and key(row["resolved"]))
            # A pre-review export can have the same clip identity and size.
            # Confirm the decision is present on this clip, including corrections.
            require(key(row["resolved"]) in assisted[row["path"]])
            if row["state"] == "accepted":
                require(key(row["label"]) == key(row["resolved"]))
        for source, at in proposal_moments(row, run, completed[clip], category_counts):
            if current:
                # A failed LRF extraction falls back to the original for the whole clip.
                require(sources.setdefault(clip, source) == source)
                times[clip].add(at)
                require(len(times[clip]) <= 3)
    check_combined_frames(run, rows)
    return rows


def whole_clip_scores(correct, wrong, missed):
    predicted = correct + wrong
    expected = correct + missed  # The validated reference always has at least one term.
    return {
        "correct": correct,
        "wrong": wrong,
        "missed": missed,
        "precision": correct / predicted if predicted else None,
        "recall": correct / expected,
        "f1": 2 * correct / (predicted + expected),
    }


def score_pass(gold, whole, searchable, seconds, reference_hash_matches, *, collect_errors=False):
    """Return aggregate scores and private query keys and error pairs."""

    def by_term(data):
        index = defaultdict(set)
        for path, terms in data.items():
            for term in terms:
                index[term].add(path)
        return index

    expected = by_term(gold)
    observed = by_term(whole)
    search = by_term(searchable)
    hits = set()
    retrieval_errors = {
        "missing_only": 0,
        "extra_only": 0,
        "mixed": 0,
        "missing_matches": 0,
        "extra_matches": 0,
    }
    range_retrieval = {
        "recovered_matches": 0,
        "extra_matches": 0,
        "gained_exact": 0,
        "lost_exact": 0,
    }
    error_pairs = {"missing_matches": set(), "extra_matches": set()}
    whole_clip_exact = 0
    for term, paths in expected.items():
        matches = search.get(term, set())
        whole_matches = observed.get(term, set())
        added = matches - whole_matches
        recovered = len(added & paths)
        range_retrieval["recovered_matches"] += recovered
        range_retrieval["extra_matches"] += len(added) - recovered
        exact = matches == paths
        whole_exact = whole_matches == paths
        whole_clip_exact += whole_exact
        range_retrieval["gained_exact"] += exact and not whole_exact
        range_retrieval["lost_exact"] += whole_exact and not exact
        if exact:
            hits.add(term)
            continue
        missing = paths - matches
        extra = matches - paths
        for field, clips in (("missing_matches", missing), ("extra_matches", extra)):
            retrieval_errors[field] += len(clips)
            if collect_errors:
                error_pairs[field].update((term, path) for path in clips)
        if missing and extra:
            retrieval_errors["mixed"] += 1
        elif missing:
            retrieval_errors["missing_only"] += 1
        else:
            retrieval_errors["extra_only"] += 1
    correct = sum(len(paths & observed.get(term, set())) for term, paths in expected.items())
    summary = {
        "elapsed_seconds": measured(seconds),
        "reference_hash_matches": reference_hash_matches,
        **whole_clip_scores(
            correct, sum(map(len, whole.values())) - correct, sum(map(len, gold.values())) - correct
        ),
        "queries": len(expected),
        "exact_retrievals": len(hits),
        "whole_clip_exact_retrievals": whole_clip_exact,
        "retrieval_errors": retrieval_errors,
        "range_retrieval": range_retrieval,
    }
    return summary, hits, error_pairs


def reference_data(truth):
    require_schema(truth, legacy=True)
    rows = truth["clips"].values()
    labeled = [clip for clip in rows if "tags" in clip]
    gold = {clip["path"]: labels(clip["tags"]) for clip in labeled}
    require(0 < len(gold) == len(labeled) <= 100)
    # Without a single reference term there are no retrieval queries to compare.
    require(any(gold.values()))
    return gold, file_hashes(rows)


def reference(truth):
    gold, _ = reference_data(truth)
    return gold


def manual_baseline(truth, manual, seconds):
    gold, reference_hashes = reference_data(truth)
    _, baseline, searchable, manual_hashes = roster(manual, gold)
    matches = matching_hashes(reference_hashes, manual_hashes)
    require(measured(seconds) > 0)
    summary, _, _ = score_pass(gold, baseline, searchable, seconds, matches)
    return {"clips": len(gold), "manual": summary}


def inference_cost(run):
    """Summarize only resource use for a fresh run without claiming human review."""
    completed_pass(run)
    require_supported_prompt(run)
    return costs(run)


def mlx_peak(run, max_mib):
    require(run.get("runtime_released") is True)
    peak = run.get("mlx_peak_bytes")
    require(type(peak) is int and 0 < peak <= max_mib * (1 << 20))
    return peak


def check_stage_costs(run, memory, peak):
    estimated = run.get("estimated_mib")
    limit = memory["max_mib"]
    require(type(estimated) is int and 0 < estimated <= limit)
    counts = {routing.FAST: run["analyzed"]}
    if run["escalated"]:
        counts[routing.SLOW] = run["escalated"]
    stages = run.get("stages")
    require(isinstance(stages, dict) and stages.keys() == counts.keys())
    stage_memory = []
    stage_peaks = []
    for producer, stage in stages.items():
        require(isinstance(stage, dict) and stage.get("digest") == run["digests"][producer])
        require(type(stage.get("clips")) is int and stage["clips"] == counts[producer])
        stats = runtime_memory(stage, limit)
        require(stats is not None)
        stage_memory.append(stats)
        stage_peaks.append(mlx_peak(stage, limit))
    require(memory["samples"] == sum(stats["samples"] for stats in stage_memory))
    require(memory["peak_rss_bytes"] == max(stats["peak_rss_bytes"] for stats in stage_memory))
    require(peak == max(stage_peaks))


def costs(run):
    require(type(run["model_bytes"]) is int and run["model_bytes"] > 0)
    require(type(run["review_growth_bytes"]) is int)
    gpu = run.get("gpu_usage")
    memory = runtime_memory(run, run.get("max_mib"))
    result = {
        "clips": run["analyzed"],
        "proposed": run["proposed"],
        "inference_elapsed_seconds": measured(run["metrics"]["elapsed_seconds"]),
        "cpu_seconds": measured(run["metrics"]["cpu_seconds"]),
        "peak_rss_bytes": measured(run["metrics"]["peak_rss_bytes"]),
        "runtime_memory": memory,
        "model_bytes": run["model_bytes"],
        "review_growth_bytes": run["review_growth_bytes"],
        "gpu_usage": None if gpu is None else measured(gpu),
    }
    if run.get("policy") == routing.COMBINED_POLICY:
        result["terrain_frames"] = run["terrain_frames"]
    # Ollama reports predate the MLX allocation and shutdown fields.
    auto = run["model"] == routing.AUTO
    mlx = auto or run["model"] in mlx_runtime.MODELS
    if mlx or any(name in run for name in ("runtime", "runtime_released", "mlx_peak_bytes")):
        require(mlx and run.get("runtime") == "mlx-vlm" and memory is not None)
        peak = mlx_peak(run, memory["max_mib"])
        if auto:
            check_stage_costs(run, memory, peak)
        result.update(mlx_peak_bytes=peak, runtime_released=True)
    return result


def score(truth, manual, assisted, review, run, manual_s, assisted_s):
    gold, reference_hashes = reference_data(truth)
    identities, baseline, manual_search, manual_hashes = roster(manual, gold)
    compared, assisted_labels, assisted_search, assisted_hashes = roster(assisted, gold)
    require(identities == compared)
    manual_matches = matching_hashes(reference_hashes, manual_hashes)
    assisted_matches = matching_hashes(reference_hashes, assisted_hashes)
    export_matches = matching_hashes(manual_hashes, assisted_hashes)
    rows = checked_proposals(review, run, identities, assisted_labels)
    suggested = set()
    accepted = edited = dismissed = 0
    for row in rows:
        term = key(row["label"])
        suggested.add((row["path"], term))
        if row["state"] == "dismissed":
            dismissed += 1
        elif key(row["resolved"]) == term:
            accepted += 1
        else:
            edited += 1
    usage = costs(run)
    require(measured(manual_s) > 0 and measured(assisted_s) > 0)
    require(assisted_s >= usage["inference_elapsed_seconds"])
    before, manual_hits, manual_errors = score_pass(
        gold, baseline, manual_search, manual_s, manual_matches, collect_errors=True
    )
    after, assisted_hits, assisted_errors = score_pass(
        gold, assisted_labels, assisted_search, assisted_s, assisted_matches, collect_errors=True
    )
    error_comparison = {}
    for field, manual_pairs in manual_errors.items():
        assisted_pairs = assisted_errors[field]
        shared = len(manual_pairs & assisted_pairs)
        error_comparison[field] = {
            "both": shared,
            "manual_only": len(manual_pairs) - shared,
            "assisted_only": len(assisted_pairs) - shared,
        }
    expected = {(path, term) for path, terms in gold.items() for term in terms}
    final = {(path, term) for path, terms in assisted_labels.items() for term in terms}
    correct = suggested & expected
    missing = expected - suggested
    incorrect = suggested - expected
    return {
        **usage,
        "manual": before,
        "assisted": after,
        "model_proposals": whole_clip_scores(len(correct), len(incorrect), len(missing)),
        "retrieval_comparison": {
            "both": len(manual_hits & assisted_hits),
            "manual_only": len(manual_hits - assisted_hits),
            "assisted_only": len(assisted_hits - manual_hits),
            "neither": before["queries"] - len(manual_hits | assisted_hits),
        },
        "retrieval_error_comparison": error_comparison,
        "export_hash_matches": export_matches,
        "seconds_saved": round(manual_s - assisted_s, 4),
        "accepted": accepted,
        "edited": edited,
        "dismissed": dismissed,
        "incorrect_proposals": len(incorrect),
        "missed_proposals": len(missing),
        "review_outcomes": {
            "correct_kept": len(correct & final),
            "correct_lost": len(correct - final),
            "missed_recovered": len(missing & final),
            "missed_remaining": len(missing - final),
            "incorrect_removed": len(incorrect - final),
            "incorrect_remaining": len(incorrect & final),
            "new_incorrect": len(final - expected - suggested),
        },
    }


def main():
    p = PrivateArgumentParser(prog="python -m tools.evaluate_tags", description=__doc__)
    files = ("truth", "manual", "assisted", "review", "run")
    for name in files:
        p.add_argument(name, type=Path, nargs="?")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--inference-only",
        type=Path,
        metavar="RUN",
        help="report only inference costs from a completed suggest-tags JSON report",
    )
    mode.add_argument(
        "--manual-only",
        action="store_true",
        help="score only the timed manual tag export without inference",
    )
    p.add_argument("--manual-seconds", type=float)
    p.add_argument("--assisted-seconds", type=float)
    args = p.parse_args()
    extra = [args.assisted, args.review, args.run, args.assisted_seconds]
    paths = files
    if args.inference_only:
        paths = ("inference_only",)
        if any(v is not None for v in [args.truth, args.manual, args.manual_seconds, *extra]):
            p.usage_error("Use --inference-only with just the run report.")
    elif None in (args.truth, args.manual, args.manual_seconds):
        p.usage_error("Supply the reference, manual export and --manual-seconds.")
    elif args.manual_only:
        paths = files[:2]
        if any(v is not None for v in extra):
            p.usage_error(
                "Use only the reference, manual export and manual timing with --manual-only."
            )
    elif any(v is None for v in extra):
        p.usage_error("Supply all comparison reports and both timings or use --manual-only.")
    try:
        reports = [read_report(getattr(args, name)) for name in paths]
        if args.inference_only:
            result = inference_cost(*reports)
        elif args.manual_only:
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
