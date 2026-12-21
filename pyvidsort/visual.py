"""Advisory visual matches using a bounded set of timestamped difference hashes."""

import json
import math
import re
import subprocess
import time
from collections import Counter, deque
from pathlib import Path

from . import catalog, media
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


def sample(f, target, budget):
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
        "-skip_frame",
        "nokey",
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
        "1",
        "-vf",
        "scale=17:16:flags=area,format=gray,showinfo",
        "-threads",
        "1",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    started = time.monotonic()
    try:
        output = subprocess.run(
            args, pass_fds=(f.fileno(),), capture_output=True, timeout=budget.timeout(6), check=True
        )
    except subprocess.SubprocessError as exc:
        raise OSError("Keyframe decode failed or timed out") from exc
    finally:
        budget.throttle(started)
    found = re.search(rb"Parsed_showinfo[^\n]+?\bpts_time:([0-9.eE+-]+)", output.stderr)
    if not found or len(output.stdout) != 272:
        raise OSError("Missing keyframe or presentation timestamp")
    budget.sampled += 1
    return float(found[1]), fingerprint(output.stdout)


def validate_preview(f, duration, budget):
    meta = media.probe(f, "light", 1, budget)
    length = float(meta.get("duration") or 0)
    if (
        length <= 0
        or not math.isfinite(length)
        or abs(length - duration) > max(0.15, min(1, duration * 0.01))
    ):
        raise OSError("LRF duration mismatch")


def extract(directory, path, stamp, duration, samples, budget, preview):
    size = json.loads(stamp)[2]
    frames = []
    with media.open_checked(directory, path, stamp) as f:
        if preview:
            validate_preview(f, duration, budget)
        for index in range(samples):
            budget.check(size)
            pts, code = sample(f, round(duration * (index + 0.5) / samples, 6), budget)
            if (
                0 <= pts <= duration + 0.1
                and code
                and all(pts > old[0] and code != old[1] for old in frames)
            ):
                frames.append([pts, code])
    return frames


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
    namespace="",
):
    proxy = json.loads(row["lrf"]) if mode == "auto" and row["lrf"] else None
    key = json.dumps([version, samples, row["stamp"], proxy, duration])
    old = db.execute(
        "SELECT features FROM signatures WHERE root=? AND path=? AND mode=? AND cache_key=?",
        (row["root"], row["path"], namespace + mode, key),
    ).fetchone()
    with media.open_checked(directory, row["path"], row["stamp"]):
        if old and not force:
            cached = json.loads(old["features"])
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
        if proxy:
            try:
                frames = extractor(
                    directory, proxy["path"], proxy["stamp"], duration, samples, budget, True
                )
            except (OSError, ValueError) as exc:
                fallback = str(exc)
        source = "lrf"
        if frames is None:
            source = "original"
            frames = extractor(
                directory, row["path"], row["stamp"], duration, samples, budget, False
            )
    data = {"source": source, "frames": frames, "fallback": fallback}
    if not fallback:
        db.execute(
            "INSERT OR REPLACE INTO signatures VALUES (?,?,?,?,?)",
            (row["root"], row["path"], namespace + mode, key, json.dumps(data)),
        )
    return data, False


def match_pairs(records, samples):
    """Use a sliding duration window with bounded work, never a dense pair matrix."""
    previous = deque(maxlen=65)
    pairs = []
    tested = truncated = 0
    minimum = max(3, math.ceil(samples * 0.8))
    for length, path, frames, audio, source in sorted(records):
        tolerance = max(0.35, length * 0.03)
        while previous and length - previous[0][0] > tolerance:
            previous.popleft()
        if len(previous) > 64:
            truncated += 1
            previous.popleft()
        for other, label, reference, other_audio, other_source in previous:
            tested += 1
            hits = []
            next_index = 0
            for t, code in frames:
                for index in range(next_index, len(reference)):
                    u, other_code = reference[index]
                    if abs(t / length - u / other) * length > min(2, max(0.5, length * 0.04)):
                        continue
                    distance = bin(int(code, 16) ^ int(other_code, 16)).count("1")
                    if distance <= 40:
                        hits.append([u, t, round(1 - distance / 256, 3)])
                        next_index = index + 1
                        break
            if len(hits) >= minimum:
                pairs.append(
                    {
                        "paths": [label, path],
                        "sources": [other_source, source],
                        "matched": len(hits),
                        "samples": samples,
                        "mean_similarity": round(sum(h[2] for h in hits) / len(hits), 3),
                        "evidence": hits,
                        "audio_streams": [other_audio, audio],
                        "audio_verified": False,
                    }
                )
        previous.append((length, path, frames, audio, source))
    return sorted(pairs, key=lambda p: -p["mean_similarity"]), tested, truncated


def similar(
    db, name, budget, *, samples=3, originals=False, force=False, progress=lambda message: None
):
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    if not root or not root["complete"] or not catalog.online(root):
        raise ValueError("Scan the connected folder with --profile light before visual comparison")
    version = media.tool("ffmpeg", "-version").partition("\n")[0]
    if not version or "fd" not in media.tool("ffmpeg", "-hide_banner", "-protocols").split():
        raise ValueError("FFmpeg with fd support is required")
    mode = "original" if originals else "auto"
    result = {
        "volume": name,
        "mode": mode,
        "samples": samples,
        "sources": Counter(),
        "reused": 0,
        "insufficient": [],
        "skipped": {},
        "fallbacks": {},
        "errors": [],
        "warnings": [],
        "preview_bytes_used": 0,
        "preview_review_bytes": 0,
        "complete": False,
    }
    records = []
    directory = Path(root["path"])
    try:
        for index, row in enumerate(
            db.execute(
                "SELECT * FROM clips WHERE root=? AND generation=? ORDER BY path",
                (name, root["generation"]),
            ),
            1,
        ):
            budget.check()
            path = row["path"]
            meta = json.loads(row["metadata"] or "{}")
            duration = float(meta.get("duration") or 0)
            reason = row["failure"]
            if "possible active recording" in json.loads(row["protections"]):
                reason = "possible active recording"
            if reason or not math.isfinite(duration) or duration <= 0:
                result["skipped"][path] = reason or "Missing duration. Scan with --profile light"
                if not reason and not result["warnings"]:
                    result["warnings"].append("Missing metadata or duration for some files")
                budget.skipped += 1
                continue
            try:
                data, reused = features(
                    db, directory, row, duration, samples, budget, mode, "1:" + version, force
                )
            except (OSError, ValueError) as exc:
                result["errors"].append({"path": path, "error": str(exc)})
                continue
            result["sources"][data["source"]] += 1
            result["reused"] += reused
            if data["source"] == "lrf":
                lrf = json.loads(row["lrf"])
                result["preview_bytes_used"] += lrf["size"]
                # Logical upper bound only. Never count previews with another link.
                if json.loads(lrf["stamp"])[-1] == 1:
                    result["preview_review_bytes"] += lrf["size"]
            if data["fallback"]:
                result["fallbacks"][path] = data["fallback"]
            if len(data["frames"]) < max(3, math.ceil(samples * 0.8)):
                result["insufficient"].append(path)
            else:
                audio = sum(s["codec_type"] == "audio" for s in meta["streams"])
                records.append((duration, path, data["frames"], audio, data["source"]))
            if index % 10 == 0:
                db.commit()
                progress(f"Checked {index} clips")
        result["complete"] = not result["errors"]
    except BudgetReached as exc:
        result["errors"].append({"error": str(exc)})
    finally:
        db.commit()
    if not catalog.online(root):
        raise ValueError("Drive disconnected during analysis. Reconnect and rescan.")
    result["eligible"] = len(records)
    result["pairs"], result["comparisons"], result["truncated"] = match_pairs(records, samples)
    if result["truncated"]:
        result["warnings"].append("Candidate window exceeded 64. Some pairs were not tested.")
    return result
