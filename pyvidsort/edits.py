"""Look for brief differences within the candidates from aligned sampling."""

import base64
import math
import struct
from collections import Counter

from . import catalog, edit_windows, media, native, visual
from .resources import BudgetReached

# The two bit masks distinguish bright and dark regions. Ignore pixels near
# the mean, where tiny encoding changes often reverse an edge.
FRAME = struct.Struct(">BBQQ")
RATE = edit_windows.RATE
MAX_RANGES = 8


def signature(grid):
    mean = round(sum(grid) / 64)
    spread = round(sum(abs(y - mean) for y in grid) / 64)
    bright = dark = 0
    for y in grid:
        bright = (bright << 1) | (y > mean + 5)
        dark = (dark << 1) | (y < mean - 5)
    return FRAME.pack(mean, spread, bright, dark)


def signatures(data):
    """Encode one bounded batch of complete 8×8 grids in the existing cache format."""
    size = edit_windows.FRAME_BYTES
    if len(data) % size or len(data) > edit_windows.SLICE_SECONDS * RATE * size:
        raise ValueError("Expected at most one slice of complete edit frames")
    if native.backend is not None:
        return native.backend.edit_signatures(bytes(data))
    return b"".join(signature(data[i : i + size]) for i in range(0, len(data), size))


def picture_duration(f, duration, budget):
    # Audio and still cover art can extend the container beyond the
    # moving picture. Never pad the ending with a copy of the last frame.
    meta = media.probe(f, "light", 1, budget, stream_duration=True)
    video = next((s for s in meta["streams"] if s["codec_type"] == "video"), {})
    length = float(video.get("duration") or meta.get("duration") or 0)
    if not math.isfinite(length) or length <= 0 or abs(length - duration) > 1 / RATE:
        raise OSError("Video and catalog durations differ by more than one edit sample")
    return length


def extract(directory, path, stamp, duration, samples, budget, preview):
    """One compact set of features per participating clip, never per pair."""
    result = []
    with media.open_checked(directory, path, stamp) as f:
        length = picture_duration(f, duration, budget)
        for start, end in edit_windows.windows(length):
            frames = edit_windows.decode(f, start, end, budget)
            codes = signatures(frames)
            result.append(base64.b64encode(codes).decode("ascii"))
    return {"duration": length, "blocks": result}


def unpack(record):
    duration = record["frames"]["duration"]
    if abs(duration - record["duration"]) > 1 / RATE:
        raise ValueError("Unexpected video duration")
    windows = edit_windows.windows(duration)
    payload = record["frames"]["blocks"]
    if not isinstance(payload, list) or len(payload) != len(windows):
        raise ValueError("Incomplete edit coverage")
    blocks = []
    for (start, end), encoded in zip(windows, payload):
        raw = base64.b64decode(encoded, validate=True)
        expected = max(1, math.ceil((end - start) * RATE - 1e-8))
        if len(raw) != expected * FRAME.size:
            raise ValueError("Incorrect edit sample count")
        blocks.append(list(FRAME.iter_unpack(raw)))
    return blocks


def readable(frames, duration):
    """Check what extract() saves."""
    record = {"frames": frames, "duration": duration}
    return catalog.number(frames["duration"]) and bool(unpack(record))


def different(left, right):
    mean, contrast, bright, dark = left
    other, spread, light, shade = right
    # Signed cells have three states. Crossing the neutral band costs two
    # steps. Moving detail into or out of a neutral area costs one.
    steps = visual.popcount(bright ^ light) + visual.popcount(dark ^ shade)
    return abs(mean - other) >= 20 or abs(contrast - spread) >= 18 or steps >= 24


def compare(left, right, windows):
    """Return runs without interpolating across unobserved gaps."""
    ranges = []
    for (start, end), a, b in zip(windows, left, right):
        first = None
        for index, (x, y) in enumerate(zip(a, b)):
            if different(x, y):
                if first is None:
                    first = index
                continue
            if first is not None:
                ranges.append((start, end, first, index))
                first = None
        if first is not None:
            ranges.append((start, end, first, min(len(a), len(b))))
    # A single divergent sample could reflect a cut timed a frame apart.
    # Keep the longest evidence and the ending when the display is full.
    longest = sorted(ranges, key=lambda r: (r[3] - r[2], r[0] + r[2] / RATE), reverse=True)
    visible = longest[:MAX_RANGES]
    if ranges and ranges[-1] not in visible:
        visible[-1] = ranges[-1]
    return {
        "windows": [list(window) for window in windows],
        "ranges": [
            {"start": start + i / RATE, "end": min(end, start + j / RATE), "samples": j - i}
            for start, end, i, j in sorted(visible)
        ],
        "omitted_ranges": max(0, len(ranges) - MAX_RANGES),
    }


def assess(pair, records, blocks):
    a, b = pair["paths"]
    missing = {"status": "inconclusive", "ranges": [], "windows": []}
    if a not in blocks or b not in blocks:
        return {**missing, "reason": "Missing or incomplete window evidence"}
    if [records[p]["source"] for p in (a, b)] != pair["sources"]:
        return {**missing, "reason": "The source changed between the two passes"}
    durations = [records[p]["frames"]["duration"] for p in (a, b)]
    left, right = blocks[a], blocks[b]
    if abs(durations[0] - durations[1]) > 1 / RATE or list(map(len, left)) != list(map(len, right)):
        return {**missing, "reason": "Durations or window lengths differ"}
    report = compare(left, right, edit_windows.windows(min(durations)))
    return classify(pair, report)


def classify(pair, report):
    if any(r["samples"] >= 2 for r in report["ranges"]):
        return {**report, "status": "changed"}
    if report["ranges"]:
        return {**report, "status": "inconclusive", "reason": "Isolated frame differences"}
    if pair["matched"] < pair["samples"]:
        return {
            **report,
            "status": "inconclusive",
            "reason": "Missing or differing aligned samples",
        }
    return {**report, "status": "no_change_detected"}


def check(db, name, budget, result, *, force, progress):
    pairs = result["pairs"]
    paths = sorted({p for pair in pairs for p in pair["paths"]})
    summary = result["edit_checks"] = {
        "rate_hz": RATE,
        "candidate_clips": len(paths),
        "checked_clips": 0,
        "reused_clips": 0,
        "sampled_seconds": 0,
        "sources": {},
        "fallbacks": {},
        "changed_pairs": 0,
        "inconclusive_pairs": 0,
    }
    if not paths:
        return
    rows, detail = visual.collect_features(
        db,
        name,
        budget,
        samples=RATE,
        extractor=extract,
        check=readable,
        namespace="edit-windows:",
        version_prefix="2:",
        clips=paths,
        required_sources={p: result["coverage"][p]["source"] for p in paths},
        force=force,
        progress=progress,
    )
    summary["fallbacks"] = detail["fallbacks"]
    result["errors"].extend(detail["errors"])
    result["warnings"].extend(detail["warnings"])
    result["complete"] &= detail["complete"]
    records = {row["path"]: row for row in rows}
    blocks = {}
    seconds = 0.0
    for path, row in records.items():
        try:
            blocks[path] = unpack(row)
            seconds += sum(b - a for a, b in edit_windows.windows(row["frames"]["duration"]))
        except (ValueError, TypeError, KeyError):
            result["errors"].append(
                {"path": path, "error": "Invalid edit evidence. Retry with --force."}
            )
            result["complete"] = False
    summary.update(
        checked_clips=len(blocks),
        reused_clips=sum(records[p]["reused"] for p in blocks),
        sources=Counter(records[p]["source"] for p in blocks),
        sampled_seconds=round(seconds, 6),
    )
    publish(result, budget, lambda pair: assess(pair, records, blocks))


def publish(result, budget, evaluate):
    summary = result["edit_checks"]
    strong = []
    stopped = False
    for pair in result["pairs"]:
        if not stopped:
            try:
                budget.check()
            except BudgetReached as exc:
                stopped = True
                if not result["errors"]:
                    result["errors"].append({"error": str(exc)})
                result["complete"] = False
        evidence = pair["edit_check"] = assess(pair, {}, {}) if stopped else evaluate(pair)
        status = evidence["status"]
        if status == "no_change_detected":
            pair["uncertainty"] = (
                "No change detected in the sampled windows. Check both originals and audio."
            )
            strong.append(pair)
            continue
        if status == "changed":
            summary["changed_pairs"] += 1
            pair["weak_reason"] = "visual_edit"
            pair["uncertainty"] = (
                "Possible unique footage. Compare both originals at the reported times."
            )
        else:
            summary["inconclusive_pairs"] += 1
            pair["weak_reason"] = "edit_check_incomplete"
            pair["uncertainty"] = evidence["reason"] + ". Inspect both originals."
        result["weak_pairs"].append(pair)
    result["pairs"] = strong
