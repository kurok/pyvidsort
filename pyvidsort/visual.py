"""Advisory visual matches using a bounded set of timestamped difference hashes."""

import json
import math
import os
import re
import shlex
import subprocess
import time
from collections import Counter, defaultdict, deque
from contextlib import ExitStack
from fractions import Fraction
from functools import partial
from pathlib import Path

from . import catalog, incomplete, media, previews, wording
from .resources import BudgetReached


def fingerprint(gray):
    """Compare horizontal neighbors in a 17x16 luminance grid. Reject flat frames."""
    if len(gray) != 272:
        raise OSError("No complete video frame")
    if max(gray) - min(gray) < 22:
        return None
    bits = 0
    texture = 0
    for i, value in enumerate(gray):
        if i % 17:
            diff = value - gray[i - 1]
            bits = (bits << 1) | (diff > 0)
            texture += abs(diff) >= 4
    return f"{bits:064x}" if texture >= 20 else None


def sample(f, target, budget, *, accurate=False, pictures=None):
    # A fresh seek per timestamp avoids decoding everything between samples.
    f.seek(0)
    args = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-filter_threads",
        "1",
        "-copyts",
        "-start_at_zero",
        "-ss",
        str(target),
        "-noaccurate_seek",
        *([] if accurate else ["-skip_frame", "nokey"]),
        "-threads",
        "1",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(f.fileno()),
        "-i",
        "fd:",
    ]
    select = f"select=gte(t\\,{target})," if accurate else ""
    grid = "scale=17:16:flags=area,format=gray,showinfo"
    raw = ["-frames:v", "1", "-threads", "1", "-f", "rawvideo"]
    started = time.monotonic()
    try:
        with ExitStack() as pipes:
            fds = [f.fileno()]
            if pictures is None:
                args += ["-map", "0:V:0", "-vf", select + grid, *raw, "pipe:1"]
            else:
                # Exactly one 272-byte grid fits in a pipe without a reader.
                # The larger JPEG and diagnostics drain through communicate().
                reader, writer = os.pipe()
                pipes.callback(os.close, reader)
                pipes.callback(os.close, writer)
                fds.append(writer)
                graph = (
                    f"[0:V:0]{select}trim=end_frame=1,split[g][c];[g]{grid}[hash];"
                    "[c]scale=320:320:force_original_aspect_ratio=decrease[image]"
                )
                args += [
                    "-filter_complex_threads",
                    "1",
                    "-filter_complex",
                    graph,
                    "-map",
                    "[hash]",
                    *raw,
                    f"pipe:{writer}",
                    "-map",
                    "[image]",
                    "-frames:v",
                    "1",
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    "-threads",
                    "1",
                    "-q:v",
                    "5",
                    "-c:v",
                    "mjpeg",
                    "-f",
                    "image2pipe",
                    "pipe:1",
                ]
            output = subprocess.run(
                args,
                pass_fds=fds,
                capture_output=True,
                timeout=budget.timeout(3 if accurate else 6),
                check=True,
            )
            gray = output.stdout
            if pictures is not None:
                os.set_blocking(reader, False)
                gray = os.read(reader, 273)
    except subprocess.SubprocessError as exc:
        raise OSError("Frame decode failed or timed out") from exc
    finally:
        budget.throttle(started)
    found = re.search(rb"Parsed_showinfo[^\n]+?\bpts_time:([0-9.eE+-]+)", output.stderr)
    if not found or len(gray) != 272:
        raise OSError("Missing frame or presentation timestamp")
    budget.sampled += 1
    at = float(found[1])
    code = fingerprint(gray)
    if pictures is not None and code:
        pictures.setdefault((at, code), output.stdout)
    return at, code


def validate_preview(f, duration, budget):
    meta = media.probe(f, "light", 1, budget)
    length = float(meta.get("duration") or 0)
    if (
        length <= 0
        or not math.isfinite(length)
        or abs(length - duration) > max(0.15, min(1, duration * 0.01))
    ):
        raise OSError("LRF duration mismatch")


def extract(
    directory, path, stamp, duration, samples, budget, preview, *, pictures=None, aligned=False
):
    size = json.loads(stamp)[2]
    frames = []
    attempts = []
    retries = 0
    with media.open_checked(directory, path, stamp) as f:
        if preview:
            validate_preview(f, duration, budget)
        for index in range(samples):
            budget.check(size)
            target = round(duration * (index + 0.5) / samples, 6)
            pts, code = sample(f, target, budget, accurate=aligned, pictures=pictures)
            report = {"target": target, "time": pts}
            if aligned:
                report["accurate"] = True
            else:
                report["keyframe"] = pts
            attempts.append(report)
            # Re-seeking to one sync frame says nothing about motion between requests.
            if (
                not aligned
                and retries < 2
                and 0 < target - pts <= 4
                and (not code or any(pts <= old[0] for old in frames))
            ):
                retries += 1
                budget.check(size)
                try:
                    pts, code = sample(f, target, budget, accurate=True, pictures=pictures)
                    report.update(time=pts, accurate=True)
                except OSError as exc:
                    report["retry_error"] = str(exc)
            if not math.isfinite(pts):
                raise OSError("Invalid presentation timestamp")
            if aligned and pts < target - 0.001:
                report["state"] = "before target"
            elif not 0 <= pts <= duration + 0.1:
                report["state"] = "outside duration"
            elif not code:
                report["state"] = "low detail"
            elif any(pts <= old[0] for old in frames):
                report["state"] = "repeated timestamp"
            elif any(code == old[1] for old in frames):
                report["state"] = "repeated fingerprint"
            else:
                report["state"] = "used"
                frames.append([pts, code])
    return {"usable": frames, "coverage": attempts}


def complete(attempt):
    return (
        (attempt["state"] == "used" or attempt["state"] in CAUSES)
        and catalog.number(attempt["target"])
        # A first picture can have a time just below zero.
        and catalog.number(attempt["time"], -1e12)
        and catalog.number(attempt.get("keyframe", 0), -1e12)
        and attempt.get("accurate", True) is True
        and isinstance(attempt.get("retry_error", ""), str)
    )


def readable(frames, duration):
    """Check what extract() saves: each used time with a fingerprint, and all attempts."""
    usable, attempts = frames["usable"], frames["coverage"]
    times = [at for at, _ in usable]
    return (
        all(catalog.number(at, 0, duration + 0.1) for at in times)
        and times == sorted(set(times))
        and times == [a["time"] for a in attempts if a["state"] == "used"]
        and all(re.fullmatch("[0-9a-f]{64}", code) for _, code in usable)
        and all(map(complete, attempts))
    )


def saved_entry(text, sources, check, duration):
    """Return a saved analysis result, or None if it is damaged. Then analyze the clip again.

    Each kind of analysis has its own check, next to the code that makes the result.
    """
    entry = catalog.saved(text)
    try:
        good = (
            entry["source"] in sources
            and entry["fallback"] is None
            and check(entry["frames"], duration)
        )
    except (TypeError, ValueError, LookupError):
        return None
    return entry if good else None


def features(
    db,
    directory,
    row,
    duration,
    samples,
    budget,
    mode,
    version,
    force,
    *,
    extractor=extract,
    check=readable,
    namespace="",
    secondary=None,
    sample_cache=None,
):
    """Read a feature set or a pair produced by one decoder pass.

    Paired reads must agree on the source. Rebuild both on any miss and
    store them under their existing independent keys.
    """
    proxy = catalog.saved_lrf(row["lrf"]) if mode in ("auto", "lrf") else None
    if mode == "lrf" and not proxy:
        raise OSError("Missing LRF from the aligned pass")
    specs = [(namespace, samples, version, check)]
    if secondary:
        specs.append(secondary)
    keys = [
        (
            row["root"],
            row["path"],
            prefix + mode,
            json.dumps([ver, count, row["stamp"], proxy, duration], default=repr),
        )
        for prefix, count, ver, _ in specs
    ]
    sources = {"lrf"} if mode == "lrf" else {"original", "lrf"} if proxy else {"original"}
    existing = []
    if not force:
        for key, (*_, usable) in zip(keys, specs):
            text = catalog.saved_result(db, key)
            entry = saved_entry(text, sources, usable, duration)
            if entry is None:
                break
            if sample_cache is not None:
                entry["frames"]["previews"] = previews.checksums(db, key, text)
                if not sample_cache.available(entry["frames"]):
                    break
            existing.append(entry)
    with media.open_checked(directory, row["path"], row["stamp"]):
        if len(existing) == len(keys) and len({item["source"] for item in existing}) == 1:
            cached = existing[0]
            if secondary:
                cached["frames"] = (cached["frames"], existing[1]["frames"])
            if cached["source"] == "original":
                return cached, True
            try:
                with media.open_checked(directory, proxy["path"], proxy["stamp"]):
                    return cached, True
            except OSError:
                # Retry validation below and fall back if the LRF was moved or replaced.
                pass
        fallback = None
        frames = None
        pictures = {}
        options = {"pictures": pictures} if sample_cache is not None else {}
        if proxy:
            try:
                frames = extractor(
                    directory,
                    proxy["path"],
                    proxy["stamp"],
                    duration,
                    samples,
                    budget,
                    True,
                    **options,
                )
            except (OSError, ValueError) as exc:
                if mode == "lrf":
                    raise
                fallback = str(exc)
                if getattr(exc, "errno", None) is not None:
                    fallback = "The LRF preview cannot be used. " + wording.clip(exc, step=False)
        source = "lrf"
        if frames is None:
            source = "original"
            pictures.clear()
            frames = extractor(
                directory, row["path"], row["stamp"], duration, samples, budget, False, **options
            )
    data = {"source": source, "frames": frames, "fallback": fallback}
    if not fallback and not (
        isinstance(frames, dict) and any("retry_error" in a for a in frames.get("coverage", []))
    ):
        for key, batch in zip(keys, frames if secondary else (frames,)):
            payload = json.dumps({**data, "frames": batch})
            if sample_cache is not None:
                # Only retain successful, distinct frames after source checks.
                digests = []
                for point, code in frames["usable"]:
                    budget.check()
                    digests.append(sample_cache.put(pictures[(point, code)]))
                db.execute(
                    "INSERT OR REPLACE INTO signatures VALUES (?,?,?,?,?)",
                    (*previews.sample_key(key, payload), json.dumps(digests)),
                )
                frames["previews"] = digests
            elif key[2] in ("auto", "original"):
                db.execute(
                    "DELETE FROM signatures WHERE root=? AND path=? AND mode=?",
                    (*key[:2], "pictures:" + key[2]),
                )
            db.execute(
                "INSERT OR REPLACE INTO signatures VALUES (?,?,?,?,?)",
                (*key, payload),
            )
    return data, False


# Each horizontal difference fingerprint is a 16 by 16 grid of edge directions.
COMPARISON_VERSION = 2
GRID = (1 << 256) - 1
# Keep compatibility with Python 3.9.
popcount = getattr(int, "bit_count", lambda value: bin(value).count("1"))
FIRST_COLUMN = int("8000" * 16, 16)
LAST_COLUMN = int("0001" * 16, 16)


def neighbours(bits):
    """Include the eight adjacent cells without crossing a row or grid boundary."""
    rows = bits | ((bits & ~FIRST_COLUMN) << 1) | ((bits & ~LAST_COLUMN) >> 1)
    return (rows | (rows >> 16) | (rows << 16)) & GRID


def change_regions(aligned):
    """Check the locations of changes on directly matched frames only."""
    transitions = []
    for i, ((a, b), (c, d)) in enumerate(zip(aligned, aligned[1:])):
        left, right = a ^ c, b ^ d
        size_a, size_b = popcount(left), popcount(right)
        if min(size_a, size_b) >= 8:
            transitions.append((i, left, right, size_a, size_b, popcount(left & right)))
    shared = [row[-1] for row in transitions]
    # Weight intervals by the number of locations that could coincide. A
    # few incidental matches can cluster in one interval on a noisy preview.
    possible = sum(min(x, y) for _, _, _, x, y, _ in transitions)
    if len(shared) < 2 or sum(shared) * 8 > possible:
        return shared, None, []
    # Preserve the strict disjoint case. When a few edge locations coincide,
    # give nearby movement the benefit of the doubt for shifted encodes.
    disjoint = not any(shared)
    evidence = []
    for i, left, right, x, y, common in transitions:
        nearby_a = popcount(left & neighbours(right))
        nearby_b = popcount(right & neighbours(left))
        if not disjoint and (nearby_a * 2 >= x or nearby_b * 2 >= y):
            return shared, None, []
        evidence.append(
            {
                "from_match": i,
                "changed": [x, y],
                "shared": common,
                "nearby": [nearby_a, nearby_b],
            }
        )
    return shared, "disjoint_changes" if disjoint else "separate_regions", evidence


# A report names this many clips and counts the others.
NAMED = 10


def names(paths):
    """List clips safely, the first ones by name."""
    from .holds import brief

    shown = ", ".join(map(brief, paths[:NAMED]))
    return shown + (f" and {len(paths) - NAMED} more" if len(paths) > NAMED else "")


def describe_untimed(untimed):
    """Name the clips that were skipped without a duration, once for each advice."""
    groups = defaultdict(list)
    for path, advice in untimed.items():
        groups[advice].append(path)
    return [
        f"Skipped {'1 clip' if len(paths) == 1 else f'{len(paths)} clips'}: {names(paths)}. {advice}"
        for advice, paths in groups.items()
    ]


def option(flag, value):
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def command(name, volume, *words, clips=()):
    """Quote a command for the terminal, or return None if a name in it cannot be typed."""
    parts = ["pyvidsort", name, *option("--volume", volume), *words]
    parts += [word for path in clips for word in option("--clip", path)]
    return shlex.join(parts) if all(map(str.isprintable, parts)) else None


CAUSES = {
    "repeated timestamp": "few complete pictures (keyframes)",
    "low detail": "too dark or too even",
    "repeated fingerprint": "the picture does not change",
    "outside duration": "no picture at the checked time",
    "before target": "no picture at the checked time",
}


def shortage(samples, duration, rate, needed, *, aligned):
    """Say why a clip has too few different pictures, and whether --aligned can find more."""
    states = Counter(sample["state"] for sample in samples)
    used = states.pop("used", 0)
    try:
        pictures = duration * Fraction(rate or 0)
    except (TypeError, ValueError, ArithmeticError):
        pictures = 0
    # Exact positions find another picture only if the clip has one after each position.
    more = states["repeated timestamp"] if pictures >= 2 * len(samples) else 0
    return {
        "usable": used,
        "needed": needed,
        "causes": list(dict.fromkeys(CAUSES[state] for state, _ in states.most_common())),
        "aligned_can_help": not aligned and used + more >= needed,
    }


def minimum_matches(samples, check_edits):
    # One anchor can fall inside an edit or become unusable. The extra
    # candidates require a second pass and can only appear in review.
    return samples - 1 if check_edits else max(3, math.ceil(samples * 0.8))


def _python_matches(previous, frames, length, tolerance, minimum):
    for index, (_, _, reference, _, _) in enumerate(previous):
        hits = []
        first = 0
        for current, (_, position, code) in enumerate(frames):
            needed = minimum - len(hits)
            if len(frames) - current < needed or len(reference) - first < needed:
                break
            for other in range(first, len(reference)):
                _, when, other_code = reference[other]
                if abs(position - when) * length > tolerance:
                    continue
                distance = popcount(code ^ other_code)
                if distance <= 40:
                    hits.append((other, current, distance))
                    first = other + 1
                    break
        if len(hits) >= minimum:
            yield index, hits


def match_pairs(records, samples, *, check_edits=False, untested=None):
    """Use a sliding duration window with bounded work, never a dense pair matrix.

    Add one pair that was not tested to the given list for each clip with too many neighbors.
    """
    from . import native

    window = native.backend.Window() if native.backend is not None else None
    previous = deque(maxlen=65)
    pairs = []
    tested = truncated = 0
    minimum = minimum_matches(samples, check_edits)
    for length, path, frames, audio, source in sorted(records):
        tolerance = max(0.35, length * 0.03)
        while previous and length - previous[0][0] > tolerance:
            previous.popleft()
        if len(previous) > 64:
            truncated += 1
            if untested is not None:
                untested.append((previous[0][1], path))
            previous.popleft()
        tested += len(previous)
        frames = [(t, t / length, int(code, 16)) for t, code in frames]
        if any(not 0 <= code <= GRID or not math.isfinite(time) for _, time, code in frames):
            raise ValueError("Invalid visual fingerprint or timestamp")
        delta = min(2, max(0.5, length * 0.04))
        # The CLI requests 3–5 anchors. Wider library inputs can keep using
        # the same Python history for this and all subsequent comparisons.
        if len(frames) > 16 or not 1 <= minimum <= 16:
            window = None
        if window is None:
            matches = _python_matches(previous, frames, length, delta, minimum)
        else:
            packed = [(time, code.to_bytes(32, "big")) for _, time, code in frames]
            matches = window.push(len(previous), packed, length, delta, minimum)
        for index, positions in matches:
            _, label, reference, other_audio, other_source = previous[index]
            hits = [
                [reference[r][0], frames[c][0], round(1 - distance / 256, 3)]
                for r, c, distance in positions
            ]
            aligned = [(reference[r][2], frames[c][2]) for r, c, _ in positions]
            changes, reason, movement = change_regions(aligned)
            pairs.append(
                {
                    "paths": [label, path],
                    "sources": [other_source, source],
                    "matched": len(hits),
                    "samples": samples,
                    "disjoint_changes": reason == "disjoint_changes",
                    "shared_edge_changes": changes,
                    "mean_similarity": round(sum(h[2] for h in hits) / len(hits), 3),
                    "evidence": hits,
                    "audio_streams": [other_audio, audio],
                    "audio_verified": False,
                }
            )
            if reason:
                pairs[-1].update(weak_reason=reason, change_evidence=movement)
        previous.append((length, path, frames, audio, source))
    return sorted(pairs, key=lambda p: -p["mean_similarity"]), tested, truncated


def collect_features(
    db,
    name,
    budget,
    *,
    samples,
    extractor,
    namespace,
    version_prefix,
    check=readable,
    secondary=None,
    sample_cache=None,
    originals=False,
    required_sources=None,
    force=False,
    clips=(),
    progress=lambda message: None,
):
    """Collect checked visual observations without retaining decoded media."""
    root = incomplete.usable(db, name, budget.home, "light")
    version = media.require_ffmpeg()
    mode = "original" if originals else "auto"
    if secondary:
        prefix, count, revision, usable = secondary
        secondary = (prefix, count, revision + version, usable)
    result = {
        "volume": name,
        "mode": mode,
        "sources": Counter(),
        "reused": 0,
        "skipped": {},
        "errors": [],
        "warnings": [],
        "fallbacks": {},
        "complete": False,
    }
    records = []
    untimed = {}
    wanted = set(clips)
    second = catalog.second_paths(db, root, wanted)
    try:
        for row in db.execute(
            "SELECT * FROM clips WHERE root=? AND generation=? ORDER BY path",
            (name, root["generation"]),
        ):
            path = row["path"]
            if clips and path not in wanted:
                continue
            wanted.discard(path)
            budget.check()
            if path in second:
                result["skipped"][path] = second[path]
                budget.skipped += 1
                continue
            meta = catalog.saved_probe(row["metadata"])
            duration = float(meta.get("duration") or 0)
            reasons = catalog.saved_protections(row["protections"])
            reason = row["failure"]
            if "possible active recording" in reasons:
                reason = "possible active recording"
            if reason or not math.isfinite(duration) or duration <= 0:
                missing, advice = media.missing_duration(meta)
                result["skipped"][path] = reason or missing
                if not reason:
                    untimed[path] = advice
                budget.skipped += 1
                continue
            try:
                data, reused = features(
                    db,
                    Path(root["path"]),
                    row,
                    duration,
                    samples,
                    budget,
                    required_sources[path] if required_sources is not None else mode,
                    version_prefix + version,
                    force,
                    extractor=extractor,
                    check=check,
                    namespace=namespace,
                    secondary=secondary,
                    sample_cache=sample_cache,
                )
            except (OSError, ValueError) as exc:
                result["errors"].append({"path": path, "error": wording.clip(exc)})
                continue
            result["sources"][data["source"]] += 1
            result["reused"] += reused
            if reused and sample_cache is not None:
                sample_cache.use(data["frames"])
            if data["fallback"]:
                result["fallbacks"][path] = data["fallback"]
            records.append(
                {
                    "path": path,
                    "source": data["source"],
                    "duration": duration,
                    "size": row["size"],
                    "stamp": row["stamp"],
                    "ffmpeg_version": version,
                    "protected": bool(reasons),
                    "streams": meta["streams"],
                    "audio": sum(s.get("codec_type") == "audio" for s in meta["streams"]),
                    "frames": data["frames"],
                    "lrf": json.loads(row["lrf"]) if data["source"] == "lrf" else None,
                    "reused": reused,
                }
            )
            if len(records) % 10 == 0:
                db.commit()
                progress(f"Analyzed {len(records)} clips")
        if wanted:
            raise ValueError("Unknown catalog path. Use --clip with an exact relative path.")
        result["complete"] = not (result["errors"] or untimed)
    except BudgetReached as exc:
        result["errors"].append({"error": str(exc)})
    finally:
        result["warnings"] += describe_untimed(untimed)
        db.commit()
    if not catalog.online(root):
        raise ValueError("Drive disconnected. Reconnect and rescan.")
    return records, result


def similar(
    db,
    name,
    budget,
    *,
    samples=3,
    originals=False,
    force=False,
    clips=(),
    compare=True,
    sample_cache=None,
    aligned=False,
    check_edits=False,
    adaptive=False,
    progress=lambda message: None,
):
    check_edits = check_edits or adaptive
    aligned = aligned or check_edits
    observations, result = collect_features(
        db,
        name,
        budget,
        samples=samples,
        extractor=partial(extract, aligned=True) if aligned else extract,
        sample_cache=sample_cache,
        namespace="aligned:" if aligned else "",
        version_prefix="2:",
        clips=clips,
        originals=originals,
        force=force,
        progress=progress,
    )
    result.update(
        samples=samples,
        aligned=aligned,
        insufficient=[],
        insufficient_reasons={},
        preview_bytes_used=0,
        preview_review_bytes=0,
    )
    if sample_cache is not None:
        # Count at the end, because later pictures can push out earlier ones.
        total = sum(len(item["frames"].get("previews", [])) for item in observations)
        result["cached_samples"] = sum(sample_cache.count(item["frames"]) for item in observations)
        result["missing_samples"] = total - result["cached_samples"]
        if result["missing_samples"]:
            result["samples_advice"] = sample_cache.advice(result["missing_samples"], total)
    records = []
    streams = {}
    result["coverage"] = {}
    for item in observations:
        path = item["path"]
        video = next((s for s in item["streams"] if s.get("codec_type") == "video"), {})
        streams[path] = {
            "duration": item["duration"],
            "video": {
                k: video.get(k)
                for k in (
                    "codec_name",
                    "width",
                    "height",
                    "avg_frame_rate",
                    "rotation",
                    "color_transfer",
                    "color_primaries",
                )
            },
            "audio": [
                {
                    "codec": s.get("codec_name"),
                    "channels": s.get("channels"),
                    "language": s.get("tags", {}).get("language"),
                }
                for s in item["streams"]
                if s.get("codec_type") == "audio"
            ],
        }
        info = item["frames"]
        result["coverage"][path] = {
            "source": item["source"],
            "rotation": video.get("rotation"),
            "color_transfer": video.get("color_transfer"),
            "usable": len(info["usable"]),
            "samples": info["coverage"],
        }
        if any("retry_error" in a for a in info["coverage"]):
            result["warnings"].append(
                "Some bounded frame retries failed. Inspect coverage before relying on matches."
            )
            result["complete"] = False
        item["frames"] = info["usable"]
        lrf = item["lrf"]
        if lrf:
            result["preview_bytes_used"] += lrf["size"]
            # Logical upper bound only. Never count previews with another link.
            if json.loads(lrf["stamp"])[-1] == 1:
                result["preview_review_bytes"] += lrf["size"]
        needed = minimum_matches(samples, check_edits)
        if len(item["frames"]) < needed:
            result["insufficient"].append(path)
            result["insufficient_reasons"][path] = shortage(
                info["coverage"],
                item["duration"],
                video.get("avg_frame_rate"),
                needed,
                aligned=aligned,
            )
        else:
            records.append(
                (item["duration"], item["path"], item["frames"], item["audio"], item["source"])
            )
    result["eligible"] = len(records)
    if not compare:
        return result
    result["comparison_version"] = COMPARISON_VERSION
    untested = []
    result["pairs"], result["comparisons"], result["truncated"] = match_pairs(
        records, samples, check_edits=check_edits, untested=untested
    )
    for pair in result["pairs"]:
        a, b = [streams[path] for path in pair["paths"]]
        pair["media"] = [a, b]
        pair["differences"] = [field for field in ("duration", "audio") if a[field] != b[field]]
        pair["differences"].extend(k for k, v in a["video"].items() if b["video"][k] != v)
        pair["uncertainty"] = (
            "Only sampled pictures matched. Audio, edits between frames and unique endings are unverified."
        )
    result["weak_pairs"] = [p for p in result["pairs"] if p.get("weak_reason")]
    for pair in result["weak_pairs"]:
        pair["uncertainty"] = "Sampled changes have little overlap. These may be separate takes."
    result["pairs"] = [p for p in result["pairs"] if not p.get("weak_reason")]
    if adaptive:
        from . import adaptive as screening

        screening.check(db, name, budget, result, observations, force=force, progress=progress)
    elif check_edits:
        from . import edits

        edits.check(db, name, budget, result, force=force, progress=progress)
    if result["truncated"]:
        result["untested_clips"] = [path for _, path in untested]
        text = (
            "Candidate window exceeded 64. The pairs shown are still valid. These clips were not "
            f"compared with every clip of similar length: {names(result['untested_clips'])}."
        )
        checks = "--adaptive" if adaptive else "--check-edits" if check_edits else "--aligned"
        words = ["--similar", *([checks] if aligned else [])]
        words += [f"--samples={samples}"] if samples != 3 else []
        words += ["--originals"] if originals else []
        # The limit counts clips, so two clips on their own never reach it.
        if direct := command("duplicates", name, *words, clips=untested[0]):
            text += f" To compare two of them directly, name both, for example: {direct}"
        result["warnings"].append(text)
    return result
