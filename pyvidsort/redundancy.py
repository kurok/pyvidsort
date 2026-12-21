"""Time-aligned visual repetition. Evidence for review only."""

import base64
import json
import math
from bisect import bisect_left
from collections import Counter, defaultdict

import numpy as np

from . import media, visual
from .resources import BudgetReached
from .segments import CHUNK, MAX_GAP, decode_chunk


def fingerprint(frame):
    """Record relative brightness and edge directions, resilient to grade changes."""
    grid = frame.reshape(12, 15, 16, 20).mean(axis=(1, 3))
    x = np.diff(grid, axis=1)
    y = np.diff(grid, axis=0)
    if grid.std() < 6 or (np.sum(np.abs(x) >= 3) + np.sum(np.abs(y) >= 3)) < 30:
        return None
    bits = np.concatenate(((grid > grid.mean()).ravel(), (x > 0).ravel(), (y > 0).ravel()))
    return base64.b64encode(np.packbits(bits)).decode("ascii")


def extract(directory, path, stamp, duration, samples, budget, preview):
    observations = []
    with media.open_checked(directory, path, stamp) as f:
        if preview:
            visual.validate_preview(f, duration, budget)
        budget.check(json.loads(stamp)[2])
        for offset in range(0, math.ceil(duration), CHUNK):
            budget.check()
            frames, times = decode_chunk(f, offset, budget)
            for frame, pts in zip(frames, times):
                if offset <= pts < min(offset + CHUNK, duration):
                    observations.append([round(float(pts), 4), fingerprint(frame)])
    if not observations:
        raise OSError("No timed frames for redundancy analysis")
    return observations


BITS = 548  # 192 brightness + 180 horizontal + 176 vertical comparisons
BANDS = 10
BUCKET_LIMIT = 32
OFFSET_LIMIT = 128
MIN_REPEAT = 6.0


def distance(a, b):
    xor = a ^ b
    return (xor.bit_count() if hasattr(xor, "bit_count") else bin(xor).count("1")) / BITS


def bands(frames):
    """Make small deterministic candidate keys from dispersed fingerprint bits."""
    raw = np.frombuffer(b"".join(code.to_bytes(69, "big") for _, code in frames), dtype=np.uint8)
    bits = np.unpackbits(raw.reshape(-1, 69), axis=1)
    # A fixed permutation makes all platforms use the same 14 bits per band.
    positions = (np.arange(BANDS * 14) * 197 + 13) % BITS
    packed = np.packbits(bits[:, positions].reshape(len(frames), BANDS, 14), axis=-1)
    return (packed[:, :, 0].astype(np.uint16) * 256 + packed[:, :, 1]).tolist()


def candidates(timelines, budget):
    """Vote for time offsets, not individual coincident stills."""
    buckets = defaultdict(list)
    saturated = 0
    for i, frames in enumerate(timelines):
        votes = Counter()
        for index, ((t, code), keys) in enumerate(zip(frames, bands(frames))):
            if index % 128 == 0:
                budget.check()
            # A paused camera can otherwise dominate the vote with many offsets.
            if not any(
                0 <= k < len(frames)
                and abs(frames[k][0] - t) <= 4
                and distance(code, frames[k][1]) >= 0.08
                for k in (index - 3, index + 3)
            ):
                continue
            hits = set()
            observation = (i, index)
            for band, key in enumerate(keys):
                bucket = buckets[band * 65536 + key]
                hits.update(bucket)
                if len(bucket) == BUCKET_LIMIT:
                    saturated += 1
                    del bucket[0]
                bucket.append(observation)
            for j, k in hits:
                u, other = timelines[j][k]
                if i == j and t - u <= MIN_REPEAT:
                    continue
                if distance(code, other) <= 0.13:
                    votes[(j, round((t - u) * 2))] += 1
        offsets = [pair for pair, count in votes.most_common() if count >= 4]
        yield i, offsets[:OFFSET_LIMIT], max(0, len(offsets) - OFFSET_LIMIT), saturated
        saturated = 0


def aligned(left, right, offset):
    """Verify a candidate on ordered full signatures with no reuse of an observation."""
    times = [x[0] for x in right]
    cursor = 0
    run = []
    for t, code in left:
        goal = t + offset
        idx = bisect_left(times, goal, lo=cursor)
        nearby = [
            k for k in (idx - 1, idx) if cursor <= k < len(times) and abs(times[k] - goal) <= 0.36
        ]
        if not nearby:
            continue
        diff, k = min((distance(code, right[k][1]), k) for k in nearby)
        if diff > 0.16:
            continue
        u = times[k]
        cursor = k + 1
        if run and (t - run[-1][0] > MAX_GAP or u - run[-1][1] > MAX_GAP):
            yield run
            run = []
        run.append((t, u, diff, code, right[k][1]))
    if run:
        yield run


def repeated(timelines, budget, result):
    matches = []
    for i, offsets, dropped, saturated in candidates(timelines, budget):
        result["dropped_offsets"] += dropped
        result["bucket_evictions"] += saturated
        for j, half_offset in offsets:
            budget.check()
            for run in aligned(timelines[j], timelines[i], half_offset / 2):
                if i == j:
                    # A loop can repeat three or more times. Stop at the second copy.
                    run = [hit for hit in run if hit[0] < run[0][1]]
                start, end = run[0], run[-1]
                if len(run) < 7 or min(end[0] - start[0], end[1] - start[1]) < MIN_REPEAT:
                    continue
                mean = sum(hit[2] for hit in run) / len(run)
                # A static composition alone is not evidence of a replay.
                if mean > 0.10:
                    continue
                # Moving the alignment three samples either way must make it worse.
                shifted = sum(
                    distance(a[3], b[4]) + distance(b[3], a[4]) for a, b in zip(run, run[3:])
                ) / (2 * (len(run) - 3))
                if shifted < mean + 0.05:
                    continue
                matches.append(
                    (j, i, (start[0], end[0]), (start[1], end[1]), round(1 - mean, 4), len(run))
                )
    return matches


def steady(frames):
    """Long holds with little change, including pauses within longer shots."""
    start = 0
    drift = []
    for index in range(1, len(frames) + 1):
        if index < len(frames):
            t, h = frames[index]
            prev, prior = frames[index - 1]
            change = distance(prior, h)
            if t - prev <= MAX_GAP and change <= 0.10 and distance(frames[start][1], h) <= 0.14:
                drift.append(change)
                continue
        if drift and frames[index - 1][0] - frames[start][0] >= 10:
            yield (frames[start][0], frames[index - 1][0]), round(1 - sum(drift) / len(drift), 4)
        start = index
        drift = []


def overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def summarize(records, result, budget):
    timelines = [
        [(t, int.from_bytes(base64.b64decode(s), "big")) for t, s in c["frames"] if s]
        for c in records
    ]
    result.update(
        bucket_evictions=0,
        dropped_offsets=0,
        matches=[],
        unmatched={},
        holds=[],
        insufficient=[c["path"] for c, t in zip(records, timelines) if len(t) < 7],
    )
    occupied = [[] for _ in records]

    def details(i, span):
        c = records[i]
        return {
            "path": c["path"],
            "interval": list(span),
            "source": c["source"],
            "audio": bool(c["audio"]),
            "protected": c["protected"],
        }

    def estimate(i, span, margin, reference=None):
        a, b = span[0] + margin, span[1] - margin
        c = records[i]
        if c["protected"] or (
            reference is not None and c["audio"] and not records[reference]["audio"]
        ):
            reason = "protected" if c["protected"] else "audio only on review side"
            return {"potential_bytes": 0, "potential_seconds": 0, "excluded_reason": reason}
        return {
            "trim_range": [round(a, 4), round(b, 4)],
            "potential_bytes": int(c["size"] * (b - a) / c["duration"]),
            "potential_seconds": round(b - a, 4),
        }

    def keep_rank(i):
        c = records[i]
        return (c["protected"], c["size"] / c["duration"], c["duration"])

    matches = repeated(timelines, budget, result)
    for j, i, left, right, similarity, hits in sorted(
        matches, key=lambda m: -(m[2][1] - m[2][0]) * m[4]
    ):
        if any(overlap(left, r) for r in occupied[j]) or any(
            overlap(right, r) for r in occupied[i]
        ):
            continue
        if keep_rank(i) > keep_rank(j):
            i, j, left, right = j, i, right, left
        occupied[j].append(left)
        occupied[i].append(right)
        result["matches"].append(
            {
                "reference": details(j, left),
                "review": details(i, right),
                "agreement": similarity,
                "hits": hits,
                "audio_verified": False,
                **estimate(i, right, 0.5, reference=j),
            }
        )
    for i, frames in enumerate(timelines):
        budget.check()
        if occupied[i]:
            # Preserve the unchecked head, gaps and tail of each matched file.
            gaps = []
            cursor = 0.0
            for start, end in sorted(occupied[i]):
                if cursor < start:
                    gaps.append([cursor, start])
                cursor = end
            if cursor < records[i]["duration"]:
                gaps.append([cursor, records[i]["duration"]])
            result["unmatched"][records[i]["path"]] = gaps
        for span, agreement in steady(frames):
            if any(overlap(span, r) for r in occupied[i]):
                continue
            result["holds"].append(
                {**details(i, span), "adjacent_agreement": agreement, **estimate(i, span, 3.0)}
            )
    for key in ("matches", "holds"):
        result[key].sort(key=lambda item: -item["potential_bytes"])
        result[key + "_bytes"] = sum(item["potential_bytes"] for item in result[key])
        result[key + "_seconds"] = round(sum(item["potential_seconds"] for item in result[key]), 4)
    if result["dropped_offsets"]:
        result["complete"] = False
        result["warnings"].append("Candidate cap reached. Some offsets went untested.")
    return result


def analyze(db, name, budget, **kwargs):
    records, result = visual.collect_features(
        db,
        name,
        budget,
        samples=CHUNK,
        extractor=extract,
        namespace="redundancy:",
        version_prefix="r1:",
        **kwargs,
    )
    result["analyzed"] = len(records)
    try:
        return summarize(records, result, budget)
    except BudgetReached as exc:
        result.update(
            complete=False,
            matches=[],
            unmatched={},
            holds=[],
            matches_bytes=0,
            holds_bytes=0,
            matches_seconds=0,
            holds_seconds=0,
        )
        if not result["errors"]:
            result["errors"].append({"error": str(exc)})
        return result
