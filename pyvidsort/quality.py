"""Sample short video windows. Store measurements only, never frames or deletion decisions."""

import json
import math
import re
import subprocess
import time
from collections import Counter
from pathlib import Path

import numpy as np

from . import catalog, media, visual
from .resources import BudgetReached

WIDTH, HEIGHT = 320, 180
WINDOW = np.outer(np.hanning(HEIGHT // 2), np.hanning(WIDTH // 2)).astype(np.float32)


def starts(duration, count):
    # Use one window for very short clips. Spread the others across the recording.
    count = min(count, max(1, int(duration / 0.8)))
    return [round(max(0, (i + 0.5) * duration / count - 0.32), 6) for i in range(count)]


def decode(f, start, budget):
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
        str(start),
        "-threads",
        "1",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(f.fileno()),
        "-i",
        "fd:",
        "-map",
        "0:V:0",
        "-frames:v",
        "8",
        "-vf",
        (
            r"select=isnan(prev_selected_t)+gte(t-prev_selected_t\,0.070),"
            f"scale={WIDTH}:{HEIGHT}:flags=area,format=gray,showinfo"
        ),
        "-fps_mode",
        "passthrough",
        "-threads",
        "1",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    started = time.monotonic()
    try:
        out = subprocess.run(
            args, pass_fds=(f.fileno(),), capture_output=True, timeout=budget.timeout(8), check=True
        )
    except subprocess.SubprocessError as exc:
        raise OSError("Quality window decode failed or timed out") from exc
    finally:
        budget.throttle(started)
    pts = re.findall(rb"Parsed_showinfo[^\n]+?\bpts_time:([0-9.eE+-]+)", out.stderr)
    count, extra = divmod(len(out.stdout), WIDTH * HEIGHT)
    if not count or extra or len(pts) < count:
        raise OSError("Incomplete frames or missing timestamps")
    times = np.array([float(p) for p in pts[:count]])
    if not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise OSError("Invalid frame timestamps")
    budget.sampled += count
    return np.frombuffer(out.stdout, np.uint8).reshape(count, HEIGHT, WIDTH), times


def motion(frames, times, max_interval=0.2):
    """Phase correlation estimates translation. Measure abrupt changes, discount steady pans."""
    if len(frames) < 5:
        return None, 0
    small = frames.reshape(len(frames), HEIGHT // 2, 2, WIDTH // 2, 2).mean(axis=(2, 4))
    small -= small.mean(axis=(1, 2), keepdims=True)
    spectra = np.fft.rfft2(small * WINDOW)
    cross = spectra[1:] * spectra[:-1].conj()
    corr = np.fft.irfft2(cross / np.maximum(np.abs(cross), 1e-6), axes=(-2, -1))
    peaks = corr.reshape(len(corr), -1).argmax(axis=1)
    dy, dx = np.unravel_index(peaks, WINDOW.shape)
    shifts = np.column_stack((dy, dx)).astype(float)
    dims = np.array(WINDOW.shape)
    shifts = (shifts + dims / 2) % dims - dims / 2
    # Reject ambiguous peaks (cuts, flat frames and local subject motion).
    strength = corr.max(axis=(1, 2)) / np.maximum(corr.std(axis=(1, 2)), 1e-6)
    dt = np.diff(times)
    valid = (
        (strength >= 9)
        & (np.abs(shifts) < dims * 0.22).all(axis=1)
        & (dt > 0.01)
        & (dt <= max_interval)
    )
    valid_pairs = valid[1:] & valid[:-1]
    n = int(valid_pairs.sum())
    if n < 3:
        return None, n
    velocity = shifts / dt[:, None]
    changes = np.linalg.norm(np.diff(velocity, axis=0)[valid_pairs], axis=1)
    return round(float(np.median(changes)) / WINDOW.shape[1], 4), n


def measure(images, times, max_interval=0.2):
    gray = images.astype(np.float32)
    shake, tracked = motion(gray, times, max_interval)
    center = gray[:, 1:-1, 1:-1]
    laplace = (
        gray[:, :-2, 1:-1] + gray[:, 2:, 1:-1] + gray[:, 1:-1, :-2] + gray[:, 1:-1, 2:] - 4 * center
    )
    gradient = (gray[:, 1:-1, 2:] - gray[:, 1:-1, :-2]) ** 2 + (
        gray[:, 2:, 1:-1] - gray[:, :-2, 1:-1]
    ) ** 2
    energy = gradient.mean(axis=(1, 2))
    sharp = np.sqrt((laplace**2).mean(axis=(1, 2)) / np.maximum(energy, 0.01))
    change = np.abs(np.diff(gray, axis=0)).mean(axis=(1, 2))

    def median(values):
        return round(float(np.median(values)), 4)

    return {
        "start": float(times[0]),
        "end": float(times[-1]),
        "frames": len(times),
        "dark": median((gray <= 16).mean(axis=(1, 2))),
        "bright": median((gray >= 244).mean(axis=(1, 2))),
        "luma": median(gray.mean(axis=(1, 2))),
        "contrast": median(gray.std(axis=(1, 2))),
        "detail": median(np.sqrt(energy)),
        "sharpness": median(sharp),
        "shake": shake,
        "tracked": tracked,
        "change": median(change) if len(change) else None,
    }


def complete(w):
    """Check what measure() returns. Only shake and change can be unknown."""
    return (
        # The first picture of a clip can have a time just below zero.
        catalog.number(w["start"], -1)
        and catalog.number(w["end"], w["start"])
        and type(w["frames"]) is type(w["tracked"]) is int
        and catalog.number(w["frames"], 1)
        and catalog.number(w["tracked"])
        and all(
            catalog.number(w[name])
            for name in ("dark", "bright", "luma", "contrast", "detail", "sharpness")
        )
        and all(w[name] is None or catalog.number(w[name]) for name in ("shake", "change"))
    )


def readable(windows, duration):
    """Check what extract() saves."""
    return isinstance(windows, list) and bool(windows) and all(map(complete, windows))


def extract(directory, path, stamp, duration, samples, budget, preview):
    measurements = []
    with media.open_checked(directory, path, stamp) as f:
        if preview:
            visual.validate_preview(f, duration, budget)
        for start in starts(duration, samples):
            budget.check(json.loads(stamp)[2])
            frames, times = decode(f, start, budget)
            measurements.append(measure(frames, times))
    return measurements


def quality(
    db,
    name,
    budget,
    *,
    samples=3,
    timeline=False,
    originals=False,
    force=False,
    clips=(),
    progress=lambda message: None,
):
    if timeline:
        from . import segments
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    if not root or not root["complete"] or not catalog.online(root):
        raise ValueError("Scan the connected folder with --profile light before scoring")
    version = media.tool("ffmpeg", "-version").partition("\n")[0]
    if not version or "fd" not in media.tool("ffmpeg", "-hide_banner", "-protocols").split():
        raise ValueError("FFmpeg with fd support is required")
    directory = Path(root["path"])
    mode = "original" if originals else "auto"
    result = {
        "scoring_version": 1,
        "volume": name,
        "mode": mode,
        "samples": None if timeline else samples,
        "sources": Counter(),
        "reused": 0,
        "clips": [],
        "skipped": {},
        "recording_issues": {},
        "errors": [],
        "warnings": [],
        "fallbacks": {},
        "complete": False,
    }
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
            if row["failure"]:
                result["recording_issues"][path] = row["failure"]
                budget.skipped += 1
                continue
            protections = catalog.saved_protections(row["protections"])
            if "possible active recording" in protections:
                result["skipped"][path] = "possible active recording"
                budget.skipped += 1
                continue
            if not math.isfinite(duration) or duration <= 0:
                result["skipped"][path], advice = media.missing_duration(meta)
                if advice not in result["warnings"]:
                    result["warnings"].append(advice)
                budget.skipped += 1
                continue
            try:
                data, reused = visual.features(
                    db,
                    directory,
                    row,
                    duration,
                    segments.BIN if timeline else samples,
                    budget,
                    mode,
                    ("s1:" if timeline else "q1:") + version,
                    force,
                    extractor=segments.extract if timeline else extract,
                    check=segments.readable if timeline else readable,
                    namespace="segments:" if timeline else "quality:",
                )
            except (OSError, ValueError) as exc:
                result["errors"].append({"path": path, "error": str(exc)})
                continue
            result["sources"][data["source"]] += 1
            result["reused"] += reused
            if data["fallback"]:
                result["fallbacks"][path] = data["fallback"]
            windows = data["frames"]
            analysis = (
                segments.summarize(
                    windows,
                    duration,
                    # Unknown protections can hide a hard link. Then an edit frees nothing.
                    0 if {"hard link", catalog.DAMAGED}.intersection(protections) else row["size"],
                )
                if timeline
                else {"windows": windows, **score(windows)}
            )
            result["clips"].append(
                {
                    "path": path,
                    "duration": duration,
                    "source": data["source"],
                    "audio": any(s.get("codec_type") == "audio" for s in meta["streams"]),
                    **analysis,
                }
            )
            if len(result["clips"]) % 10 == 0:
                db.commit()
                progress(f"Scored {len(result['clips'])} clips")
        if wanted:
            raise ValueError("Unknown catalog path. Use --clip with an exact relative path.")
        result["complete"] = not result["errors"]
    except BudgetReached as exc:
        result["errors"].append({"error": str(exc)})
    finally:
        db.commit()
    if not catalog.online(root):
        raise ValueError("Drive disconnected during scoring. Reconnect and rescan.")
    if timeline:
        result["clips"].sort(key=lambda c: (-c["potential_bytes"], c["path"]))
        result["segment_states"] = Counter(
            s["state"] for clip in result["clips"] for s in clip["segments"]
        )
        result["potential_seconds"] = round(sum(c["potential_seconds"] for c in result["clips"]), 6)
        result["potential_bytes"] = sum(c["potential_bytes"] for c in result["clips"])
        result["flagged"] = sum(bool(c["review_count"]) for c in result["clips"])
    else:
        result["clips"].sort(key=lambda c: (c["score"], c["path"]))
        result["flagged"] = sum(bool(c["reasons"]) for c in result["clips"])
    result["scored"] = len(result["clips"])
    result["sampled_seconds"] = round(sum(c["sampled_seconds"] for c in result["clips"]), 3)
    return result


def ramp(value, low, high):
    return min(1.0, max(0.0, (value - low) / (high - low)))


def penalties(w):
    # Clip-level ratings never imply that a shot has no creative value.
    result = {}
    dark = max(ramp(w["dark"], 0.12, 0.82), 1 - ramp(w["luma"], 12, 60))
    bright = max(ramp(w["bright"], 0.12, 0.82), ramp(w["luma"], 202, 246))
    if max(dark, bright) > 0:
        result["underexposure" if dark > bright else "overexposure"] = round(65 * max(dark, bright))
    if w["detail"] >= 4 and w["contrast"] >= 6:
        result["possible blur"] = round(43 * (1 - ramp(w["sharpness"], 0.35, 0.95)))
    if w["contrast"] < 16 or w["detail"] < 4:
        result["low contrast or detail"] = round(
            25 * max(1 - ramp(w["contrast"], 2, 16), 1 - ramp(w["detail"], 0, 4))
        )
    if w["shake"] is not None:
        result["possible shake"] = round(40 * ramp(w["shake"], 0.09, 0.44))
    if w["frames"] >= 5 and w["change"] is not None and w["change"] < 0.15:
        result["static or frozen"] = 15
    if w["contrast"] < 4 and (w["dark"] > 0.95 or w["bright"] > 0.95):
        result["near blank"] = 100
    return {k: v for k, v in result.items() if v}


def score(windows):
    if not windows:
        raise ValueError("No evidence to score")
    for window in windows:
        costs = penalties(window)
        window["penalties"] = costs
        window["score"] = max(0, 100 - sum(costs.values()))
    values = [w["score"] for w in windows]
    worst = windows[values.index(min(values))]
    return {
        "score": round(0.65 * sum(values) / len(values) + 0.35 * min(values)),
        "worst_at": worst["start"],
        "reasons": list(worst["penalties"]),
        "motion_windows": sum(w["shake"] is not None for w in windows),
        "sampled_seconds": round(sum(w["end"] - w["start"] for w in windows), 3),
    }
