"""Read-only timeline review. All time and byte estimates refer to the original."""

import json
import math
import re
import subprocess
import time

import numpy as np

from . import media, visual
from .quality import HEIGHT, WIDTH, complete, measure, penalties

CHUNK = 60
BIN = 4
MAX_GAP = 1.25
FIELDS = (
    "start",
    "end",
    "frames",
    "dark",
    "bright",
    "luma",
    "contrast",
    "detail",
    "sharpness",
    "shake",
    "tracked",
    "change",
)


def decode_chunk(f, offset, budget):
    """Read real keyframes only. Preserve PTS across bounded, input-side seeks."""
    f.seek(0)
    args = [
        "ffmpeg",
        "-nostdin",
        "-nostats",
        "-hide_banner",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-ss",
        str(offset),
        "-copyts",
        "-start_at_zero",
        "-skip_frame",
        "nokey",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(f.fileno()),
        "-i",
        "fd:",
        "-map",
        "0:V:0",
        "-t",
        str(offset + CHUNK),
        "-frames:v",
        "136",
        "-vf",
        (
            r"select=isnan(prev_selected_t)+gte(t-prev_selected_t\,0.45),"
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
    start = time.monotonic()
    try:
        out = subprocess.run(
            args,
            pass_fds=(f.fileno(),),
            capture_output=True,
            check=True,
            timeout=budget.timeout(45),
        )
    except subprocess.SubprocessError as exc:
        raise OSError(f"Segment decode failed near {offset}s") from exc
    finally:
        budget.throttle(start)
    count, extra = divmod(len(out.stdout), WIDTH * HEIGHT)
    pts = re.findall(rb"Parsed_showinfo[^\n]+?\bpts_time:([0-9.eE+-]+)", out.stderr)
    if extra or len(pts) < count:
        raise OSError("Missing segment timestamps")
    times = np.array([float(p) for p in pts[:count]])
    if not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise OSError("Invalid segment timestamps")
    budget.sampled += count
    return np.frombuffer(out.stdout, np.uint8).reshape(count, HEIGHT, WIDTH), times


def extract(directory, path, stamp, duration, samples, budget, preview, *, fingerprint=None):
    """Optionally fingerprint the same decoded frames for the combined ranking pass."""
    windows = []
    observations = []
    with media.open_checked(directory, path, stamp) as f:
        if preview:
            visual.validate_preview(f, duration, budget)
        budget.check(json.loads(stamp)[2])
        for offset in range(0, math.ceil(duration), CHUNK):
            budget.check()
            frames, times = decode_chunk(f, offset, budget)
            valid = (times >= offset) & (times < min(offset + CHUNK, duration))
            frames, times = frames[valid], times[valid]
            if not len(times):
                continue
            if fingerprint is not None:
                observations.extend(
                    [round(float(pts), 4), fingerprint(frame)] for frame, pts in zip(frames, times)
                )
            cuts = np.flatnonzero((np.diff(times // BIN) != 0) | (np.diff(times) > MAX_GAP)) + 1
            for idx in np.split(np.arange(len(times)), cuts):
                w = measure(frames[idx], times[idx], max_interval=MAX_GAP)
                windows.append([w[k] for k in FIELDS])
    if not windows:
        raise OSError("No timed segment samples")
    return windows if fingerprint is None else (observations, windows)


def readable(windows, duration):
    """Check what extract() saves: measurements in the order of time."""
    times = [at for window in windows for at in window[:2]]
    return (
        bool(windows)
        and all(len(w) == len(FIELDS) and complete(dict(zip(FIELDS, w))) for w in windows)
        and times == sorted(times)
        and 0 <= times[0] <= times[-1] <= duration
    )


def summarize(windows, duration, size, handles=0.5):
    """Group adjacent bins. Do not extrapolate across gaps or count a whole clip."""
    segments = []
    for values in windows:
        w = dict(zip(FIELDS, values))
        costs = penalties(w)
        score = max(0, 100 - sum(costs.values()))
        state = "good" if score >= 96 else "review" if score <= 85 else "mixed"
        if w["frames"] < 2:
            state = "unknown"
        if (
            not segments
            or segments[-1]["state"] != state
            or w["start"] - segments[-1]["end"] > MAX_GAP
        ):
            segments.append(
                {
                    "state": state,
                    "start": w["start"],
                    "frames": 0,
                    "weighted": 0,
                    "flags": [],
                    "motion_bins": 0,
                    "worst_score": 101,
                }
            )
        part = segments[-1]
        part["end"] = w["end"]
        part["frames"] += w["frames"]
        part["weighted"] += score * w["frames"]
        part["motion_bins"] += int(w["shake"] is not None)
        part["flags"] = sorted(set(part["flags"]) | set(costs))
        if score < part["worst_score"]:
            part.update(worst_at=w["start"], worst_score=score)
    has_good = any(s["state"] == "good" and s["end"] - s["start"] >= 2 for s in segments)
    for s in segments:
        weighted = s.pop("weighted")
        if s["state"] == "unknown":
            s["score"] = s["worst_score"] = s["worst_at"] = None
        else:
            s["score"] = round(weighted / s["frames"])
        s["seconds"] = round(s["end"] - s["start"], 6)
        s["potential_bytes"] = 0
        if (
            size > 0
            and s["state"] == "review"
            and has_good
            and s["seconds"] >= 2
            and s["frames"] >= 3
        ):
            left, right = s["start"] + handles, s["end"] - handles
            if right > left:
                s["trim_range"] = [round(left, 6), round(right, 6)]
                s["potential_bytes"] = int(size * (right - left) / duration)
    return {
        "segments": segments,
        "potential_seconds": round(
            sum(s["trim_range"][1] - s["trim_range"][0] for s in segments if "trim_range" in s), 6
        ),
        "potential_bytes": sum(s["potential_bytes"] for s in segments),
        "sampled_seconds": round(sum(s["seconds"] for s in segments), 3),
        "review_count": sum(s["state"] == "review" for s in segments),
    }
