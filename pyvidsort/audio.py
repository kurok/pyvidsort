"""Local sound evidence for visually quiet intervals. Only summary measurements are cached."""

import json
import math
import re
import subprocess
import time
from collections import Counter, defaultdict
from importlib.metadata import version
from pathlib import Path

import numpy as np
from silero_vad_lite import SileroVAD

from . import catalog, media, wording
from .resources import BudgetReached

RATE = 48000
FRAME = 1536  # 32 ms at 48 kHz, or 512 samples at 16 kHz
BLOCK = FRAME * 15
CHUNK = RATE * 24
MODE = "audio:holds"
# Low-pass the voice input before decimation. Use full-band signal for level measurements.
TAPS = np.sinc(np.arange(-15, 16) / 3) * np.hamming(31)
TAPS = (TAPS / TAPS.sum()).astype(np.float32)


def decode(f, start, samples, channels, budget):
    """Decode one bounded span. Reject gaps instead of synthesizing silence."""
    f.seek(0)
    # Seek a little early so AAC priming cannot discard the first requested packet.
    # Subtract the requested offset, preserving gaps in the decoded timestamps.
    preroll = min(round(start * RATE), RATE // 4)
    seek = max(0, start - preroll / RATE)
    args = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-xerror",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        *(["-ss", str(seek)] if seek else []),
        "-vn",
        "-sn",
        "-dn",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(f.fileno()),
        "-i",
        "fd:",
        "-map",
        "0:a:0",
        "-t",
        f"{samples / RATE:.8f}",
        "-af",
        (
            f"aresample={RATE},asettb=1/{RATE},atrim=start_pts={preroll},"
            f"asetpts=PTS-{preroll},ashowinfo"
        ),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            args,
            pass_fds=(f.fileno(),),
            capture_output=True,
            check=True,
            timeout=budget.timeout(30),
        )
    except subprocess.SubprocessError as exc:
        raise OSError(f"Audio decode failed near {start:.3f}s") from exc
    positions = re.findall(
        rb"Parsed_ashowinfo[^\n]*?\bpts:(-?\d+) .*?channels:(\d+) .*?nb_samples:(\d+)", proc.stderr
    )
    cursor = 0
    for pts, count, length in positions:
        if cursor >= samples:
            break
        if int(count) != channels or abs(int(pts) - cursor) > 2:
            raise OSError(f"Discontinuous audio near {start + cursor / RATE:.3f}s")
        cursor += int(length)
    if cursor < samples or len(proc.stdout) != samples * channels * 2:
        raise OSError(f"Incomplete audio near {start:.3f}s")
    return np.frombuffer(proc.stdout, "<i2").reshape(-1, channels).astype(np.float32) / 32768


WINDOW = np.hanning(FRAME).astype(np.float32)


def event(block):
    """Look for short level jumps and tones even below the quiet threshold."""
    n = len(block) // FRAME
    if not n:
        return None
    windows = block[: n * FRAME].reshape(n, FRAME, -1)
    # Compare each spectral line with its neighborhood, leaving a hole around
    # the peak. A short chirp can be far below the overall silence threshold.
    spectrum = np.abs(np.fft.rfft(windows * WINDOW[None, :, None], axis=1)).max(axis=2)
    db = 20 * np.log10(np.maximum(spectrum / (FRAME / 4), 1e-6))
    band = db[:, 20:257]
    background = (
        sum(db[:, 20 + k : 257 + k] for k in (-9, -8, -7, -6, -5, -4, 4, 5, 6, 7, 8, 9)) / 12
    )
    tones = ((band >= -78) & (band - background >= 17)).any(axis=1)
    if tones.sum() >= 2 or ((band >= -68) & (band - background >= 22)).any():
        return "tone"
    energy = np.mean(windows * windows, axis=1).max(axis=1)
    if energy.max() > max(1e-6, 10 * np.median(energy)):
        return "transient"
    return None


def measure(pcm, detectors, budget):
    """Keep the strongest channel so a stereo mix cannot hide out-of-phase sound."""
    voices = [
        np.ascontiguousarray(np.convolve(channel, TAPS, mode="same")[::3]) for channel in pcm.T
    ]
    for offset in range(0, len(pcm), BLOCK):
        budget.check()
        block = pcm[offset : offset + BLOCK]
        rms = float(np.sqrt(np.mean(block * block, axis=0).max()))
        peak = float(np.abs(block).max())
        scores = []
        for i in range(offset, offset + len(block), FRAME):
            best = 0.0
            for signal, detector in zip(voices, detectors):
                frame = signal[i // 3 : i // 3 + 512]
                if len(frame) < 512:
                    frame = np.pad(frame, (0, 512 - len(frame)))
                score = detector.process(np.clip(frame, -1, 1).tobytes())
                if not 0 <= score <= 1:
                    raise ValueError("Invalid voice detector output")
                best = max(best, score)
            scores.append(best)
        yield (
            len(block),
            20 * math.log10(max(rms, 1e-6)),
            20 * math.log10(max(peak, 1e-6)),
            max(scores),
            sum(value >= 0.55 for value in scores),
            event(block),
        )


def classify(start, blocks):
    """Group evidence without inferring the meaning or value of recorded sound."""
    floor = float(np.percentile([b[1] for b in blocks], 20))
    regions = []
    elapsed = 0
    for length, rms, peak, voice, positive, cue in blocks:
        if positive >= 3 or voice >= 0.9:
            kind = "speech"
            cue = None
        elif cue:
            kind = "sound"
        elif rms <= -50 and peak <= -36 and voice < 0.2:
            kind = "silence"
        elif peak >= -12 or rms >= -25 or rms >= floor + 10 or voice >= 0.2:
            kind = "sound"
            cue = "possible voice" if voice >= 0.2 else "prominent level"
        else:
            kind = "ambience"
        if not regions or regions[-1]["kind"] != kind or regions[-1].get("cue") != cue:
            regions.append(
                {
                    "kind": kind,
                    "start": round(start + elapsed / RATE, 4),
                    "max_rms_dbfs": -120,
                    "peak_dbfs": -120,
                    "voice_score": 0,
                }
            )
        region = regions[-1]
        if cue:
            region["cue"] = cue
        elapsed += length
        region["end"] = round(start + elapsed / RATE, 4)
        region["max_rms_dbfs"] = max(region["max_rms_dbfs"], round(rms, 1))
        region["peak_dbfs"] = max(region["peak_dbfs"], round(peak, 1))
        region["voice_score"] = max(region["voice_score"], round(voice, 3))
    return regions


def inspect(f, interval, detectors, size, budget):
    start, end = interval
    for detector in detectors:
        detector.reset()
    blocks = []
    total = round((end - start) * RATE)
    for pos in range(0, total, CHUNK):
        budget.check(size)
        began = time.monotonic()
        try:
            pcm = decode(f, start + pos / RATE, min(CHUNK, total - pos), len(detectors), budget)
            blocks.extend(measure(pcm, detectors, budget))
        finally:
            budget.throttle(began)
    return classify(start, blocks)


def covers(regions, span):
    """Tell if the regions follow each other over the whole interval, as classify() makes them."""
    start, end = span
    place = round(start, 4)
    for region in regions:
        if not (
            region["kind"] in ("speech", "sound", "silence", "ambience")
            and catalog.number(region["start"], place, place)
            and catalog.number(region["end"], place)
            and catalog.number(region["max_rms_dbfs"], -120)
            and catalog.number(region["peak_dbfs"], -120)
            and catalog.number(region["voice_score"], 0, 1)
            and isinstance(region.get("cue", ""), str)
        ):
            return False
        place = region["end"]
    return bool(regions) and abs(place - end) < 0.001


def saved_regions(text, intervals):
    """Return the saved sound of each interval, or None if the result is damaged."""
    evidence = catalog.saved(text)
    try:
        good = len(evidence) == len(intervals) and all(map(covers, evidence, intervals))
    except (TypeError, ValueError, LookupError):
        return None
    return evidence if good else None


def observations(db, directory, row, intervals, channels, tools, budget, force, mode=MODE):
    key = json.dumps(["a3", tools, row["stamp"], channels, intervals])
    params = (row["root"], row["path"], mode)
    with media.open_checked(directory, row["path"], row["stamp"]) as f:
        if not force:
            cached = saved_regions(catalog.saved_result(db, (*params, key)), intervals)
            if cached is not None:
                return cached, True
        detectors = [SileroVAD(16000) for _ in range(channels)]
        evidence = [inspect(f, span, detectors, row["size"], budget) for span in intervals]
    with db:
        db.execute(
            "INSERT OR REPLACE INTO signatures VALUES (?,?,?,?,?)",
            (*params, key, json.dumps(evidence, separators=(",", ":"))),
        )
    return evidence, False


def apply_evidence(item, regions, byte_rate, margin=3):
    """Keep visual handles plus half a second beside audible material."""
    item["audio_state"] = "analyzed"
    item["audio_regions"] = regions
    item["quiet_ranges"] = []
    if item["protected"]:
        return
    left, right = item["interval"]
    for region in regions:
        if region["kind"] != "silence":
            continue
        a = round(max(left + margin, region["start"] + 0.5), 4)
        b = round(min(right - margin, region["end"] - 0.5), 4)
        seconds = round(b - a, 4)
        if seconds >= 2:
            item["quiet_ranges"].append([a, b])
            item["potential_seconds"] = round(item["potential_seconds"] + seconds, 4)
            item["potential_bytes"] += int(byte_rate * seconds)
    if item["quiet_ranges"]:
        item.pop("excluded_reason", None)
    else:
        item["excluded_reason"] = "no sustained near-silence after handles"


def review(db, name, result, budget, force=False, extra=()):
    """Require positive evidence of quiet before reporting any hold savings."""
    started = time.monotonic()
    initial = budget.metrics()["cpu_seconds"]
    grouped = defaultdict(list)
    result["visual_holds_bytes"] = result["holds_bytes"]
    result["visual_holds_seconds"] = result["holds_seconds"]
    items = result["holds"] + list(extra)
    for index, item in enumerate(items):
        mode = MODE if index < len(result["holds"]) else "audio:rank"
        item.pop("trim_range", None)
        item.update(potential_bytes=0, potential_seconds=0, audio_state="unknown")
        if not item["audio"]:
            item["audio_state"] = "no_track"
        else:
            grouped[(mode, item["path"])].append(item)
        item.setdefault(
            "excluded_reason", "audio unverified" if item["audio"] else "no audio track"
        )
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    tools = (version("silero-vad-lite"), media.tool("ffmpeg", "-version").partition("\n")[0])
    reused = 0
    for (mode, path), holds in grouped.items():
        try:
            budget.check()
            row = db.execute("SELECT * FROM clips WHERE root=? AND path=?", (name, path)).fetchone()
            meta = json.loads(row["metadata"])
            tracks = [s for s in meta["streams"] if s["codec_type"] == "audio"]
            if len(tracks) != 1 or tracks[0].get("channels") not in (1, 2):
                raise ValueError("Audio review requires one mono or stereo track")
            intervals = [item["interval"] for item in holds]
            evidence, cached = observations(
                db,
                Path(root["path"]),
                row,
                intervals,
                tracks[0]["channels"],
                tools,
                budget,
                force,
                mode,
            )
            reused += cached * len(holds)
            for item, regions in zip(holds, evidence):
                if item.get("kind") == "repeat":
                    # Evidence on one side cannot establish soundtrack equality.
                    item.update(audio_state="analyzed", audio_regions=regions, quiet_ranges=[])
                else:
                    apply_evidence(
                        item,
                        regions,
                        row["size"] / float(meta["duration"]),
                        margin=3 if mode == MODE else 0.5,
                    )
        except BudgetReached as exc:
            result["errors"].append({"error": str(exc)})
            break
        except (OSError, ValueError, RuntimeError) as exc:
            result["errors"].append({"path": path, "error": wording.clip(exc)})
    if not catalog.online(root):
        raise ValueError("Drive disconnected during audio review. Reconnect and rescan.")
    if result["errors"]:
        result["complete"] = False
    holds = result["holds"]
    seconds = Counter()
    for item in items:
        for region in item.get("audio_regions", []):
            seconds[region["kind"]] += region["end"] - region["start"]
    result["audio_summary"] = {
        "states": dict(Counter(item["audio_state"] for item in items)),
        "reused": reused,
        "seconds": {k: round(v, 4) for k, v in seconds.items()},
        "quiet_ranges": sum(len(item.get("quiet_ranges", [])) for item in items),
        "elapsed_seconds": round(time.monotonic() - started, 4),
        "cpu_seconds": round(budget.metrics()["cpu_seconds"] - initial, 4),
    }
    result["holds_bytes"] = sum(item["potential_bytes"] for item in holds)
    result["holds_seconds"] = round(sum(item["potential_seconds"] for item in holds), 4)
    holds.sort(key=lambda item: -item["potential_bytes"])
    return result
