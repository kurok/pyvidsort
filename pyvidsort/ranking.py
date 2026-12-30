"""Combine visual cleanup candidates and original audio into a read-only review queue."""

from collections import Counter, defaultdict
from functools import partial

from . import audio, redundancy, segments, visual
from .resources import BudgetReached


def select(records, result):
    """Reserve both sides of every match, then holds, then standalone quality issues."""
    occupied = defaultdict(list)
    holds = defaultdict(list)
    candidates = []
    excluded = result["excluded"]

    def consider(item, reason=None):
        if item["protected"] or reason:
            excluded.append(
                {
                    "path": item["path"],
                    "interval": item["interval"],
                    "reason": "protected" if item["protected"] else reason,
                }
            )
            return
        item["visual_bytes"] = item["potential_bytes"]
        candidates.append(item)

    for match in result["matches"]:
        for side in ("reference", "review"):
            target = match[side]
            occupied[target["path"]].append(target["interval"])
        consider(
            {
                **match["review"],
                "kind": "repeat",
                "agreement": match["agreement"],
                "reference": match["reference"],
                "potential_bytes": match["potential_bytes"],
            },
            match.get("excluded_reason"),
        )
    for item in result["holds"]:
        item["kind"] = "hold"
        holds[item["path"]].append(item)
        occupied[item["path"]].append(item["interval"])
        consider(item)
    for clip in records:
        path = clip["path"]
        for part in clip["segments"]:
            if part["state"] != "review":
                continue
            span = [part["start"], part["end"]]
            reason = None
            if any(redundancy.overlap(span, t) for t in occupied[path]):
                reason = "overlaps reserved footage"
                # A technical defect can strengthen a hold without suggesting
                # a second edit of the same seconds. Weight by actual overlap.
                for hold in holds[path]:
                    a, b = hold["interval"]
                    overlap = min(b, span[1]) - max(a, span[0])
                    if overlap > 0:
                        severity = overlap / (b - a) * (1 - part["score"] / 100)
                        hold["defect_fraction"] = hold.get("defect_fraction", 0) + severity
                        hold["flags"] = sorted(set(hold.get("flags", [])).union(part["flags"]))
            elif not part["potential_bytes"]:
                reason = "insufficient edit context"
            consider(
                {
                    "path": path,
                    "protected": clip["protected"],
                    "audio": bool(clip["audio"]),
                    "source": clip["source"],
                    "kind": "quality",
                    "interval": span,
                    "potential_bytes": part["potential_bytes"],
                    "quality_score": part["score"],
                    "flags": part["flags"],
                },
                reason,
            )
    return candidates


def score(item):
    """Points describe review priority. Only the separate evidence rules can count bytes."""
    a, b = item["interval"]
    kind = item["kind"]
    reasons = []
    if kind == "repeat":
        visual_points = 60 * item["agreement"]
        reasons.append(f"{item['agreement']:.1%} visual agreement. Check edits and grading.")
    elif kind == "hold":
        visual_points = 40 * item["adjacent_agreement"] + 20 * item.get("defect_fraction", 0)
        if item.get("flags"):
            reasons.append("Overlapping visual issues · " + ", ".join(item["flags"]) + ".")
        reasons.append(f"{item['adjacent_agreement']:.1%} agreement between adjacent samples.")
    else:
        visual_points = 60 * (1 - item["quality_score"] / 100)
        reasons.append(f"Visual quality {item['quality_score']}/100 · {', '.join(item['flags'])}.")
    seconds = Counter()
    cues = set()
    for region in item.get("audio_regions", []):
        seconds[region["kind"]] += region["end"] - region["start"]
        if region.get("cue") in ("tone", "transient", "possible voice"):
            cues.add(region["cue"])
    components = {
        "visual": round(visual_points),
        "quiet": round(30 * seconds["silence"] / (b - a)),
        "ambience": round(12 * seconds["ambience"] / (b - a)),
        "speech": -25 if seconds["speech"] else 0,
        "cues": -8 if cues else 0,
        "size": round(10 * min(1, item["visual_bytes"] / (1 << 30))),
    }
    if item["audio_state"] == "analyzed":
        reasons.append(
            f"{seconds['speech']:.2f}s likely speech, {seconds['sound']:.2f}s sound cues, "
            f"{seconds['ambience']:.2f}s ambience, {seconds['silence']:.2f}s near-silence."
        )
        if cues:
            reasons.append("Listen for " + ", ".join(sorted(cues)) + ".")
    else:
        reasons.append("Neither version has an audio track.")
    version_bytes = 0
    if kind == "repeat":
        action = "compare"
        if not item["audio"] and not item["reference"]["audio"]:
            version_bytes = item["visual_bytes"]
            reasons.append("Version estimate assumes the edit can be recreated.")
        else:
            reasons.append("Soundtracks have not been compared. No version bytes counted.")
    elif item["potential_bytes"]:
        action = "quiet"
        reasons.append("Only the listed near-silent ranges count after margins.")
    else:
        action = "listen"
        reasons.append("No sustained quiet range after margins.")
    return {
        "path": item["path"],
        "interval": item["interval"],
        "source": item["source"],
        "kind": kind,
        "score": max(0, min(100, sum(components.values()))),
        "components": components,
        "action": action,
        "reasons": reasons,
        "audio_state": item["audio_state"],
        "audio_seconds": {k: round(v, 4) for k, v in seconds.items()},
        "audio_regions": item.get("audio_regions", []),
        "visual_bytes": item["visual_bytes"],
        "version_bytes": version_bytes,
        "potential_bytes": item["potential_bytes"],
        "potential_seconds": item["potential_seconds"],
        "quiet_ranges": item.get("quiet_ranges", []),
        **{
            k: item[k]
            for k in (
                "reference",
                "agreement",
                "adjacent_agreement",
                "quality_score",
                "flags",
                "defect_fraction",
            )
            if k in item
        },
    }


def finish(result, candidates):
    queue = []
    for item in candidates:
        if item["audio_state"] == "unknown" or (
            item["audio_state"] == "no_track"
            and (item["kind"] != "repeat" or item["reference"]["audio"])
        ):
            result["excluded"].append(
                {"path": item["path"], "interval": item["interval"], "reason": item["audio_state"]}
            )
            continue
        queue.append(score(item))
    queue.sort(key=lambda x: (-x["score"], -x["visual_bytes"], x["path"], x["interval"]))
    for index, item in enumerate(queue, 1):
        item["rank"] = index
    result.update(
        queue=queue,
        ranked=len(queue),
        actions=Counter(x["action"] for x in queue),
        visual_bytes=sum(x["visual_bytes"] for x in queue),
        version_bytes=sum(x["version_bytes"] for x in queue),
        potential_bytes=sum(x["potential_bytes"] for x in queue),
        potential_seconds=round(sum(x["potential_seconds"] for x in queue), 4),
    )
    # Raw detector totals overlap. Only expose the queue's non-overlapping estimates.
    for key in (
        "matches",
        "holds",
        "unmatched",
        "visual_holds_seconds",
        "visual_holds_bytes",
        "holds_bytes",
        "holds_seconds",
        "matches_bytes",
        "matches_seconds",
    ):
        result.pop(key, None)
    return result


def analyze(db, name, budget, *, force=False, **options):
    records, result = visual.collect_features(
        db,
        name,
        budget,
        samples=segments.CHUNK,
        extractor=partial(segments.extract, fingerprint=redundancy.fingerprint),
        check=redundancy.readable,
        namespace="redundancy:",
        version_prefix="r1:",
        secondary=("segments:", segments.BIN, "s1:", segments.readable),
        force=force,
        **options,
    )
    redundancy.apply_holds(db, name, budget.home, records)
    result["creator_holds_checked"] = True
    result.update(scoring_version=1, analyzed=len(records), excluded=[])
    try:
        for record in records:
            budget.check()
            record["frames"], windows = record["frames"]
            record["segments"] = segments.summarize(windows, record["duration"], record["size"])[
                "segments"
            ]
        redundancy.summarize(records, result, budget)
        candidates = select(records, result)
        extra = [x for x in candidates if x["kind"] != "hold"]
        audio.review(db, name, result, budget, force=force, extra=extra)
    except BudgetReached as exc:
        result["complete"] = False
        if not result["errors"]:
            result["errors"].append({"error": str(exc)})
        candidates = []
    return finish(result, candidates)
