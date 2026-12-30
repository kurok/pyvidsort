"""Opt-in, two-recording overlap measurements. No decisions or storage estimates."""

import base64
import re
import signal
import subprocess
import time
from pathlib import Path

import numpy as np

from . import catalog, media, quality, redundancy, visual, wording
from .resources import BudgetReached

MAX_RUNS = 8
REFINE_RUNS = 2
PLAYBACK_FAILED = "Local audio playback failed. Check ffplay and audio output."
# ffplay ends with 123 after Ctrl-C or a request to end.
STOPPED = (123, -signal.SIGINT, -signal.SIGTERM)
# The sound clock in the status line of ffplay. It needs an open device, but runs on
# without a message if the output fails later.
CLOCK = re.compile(rb"(-?\d+\.\d+) M-A:")
UNOPENED = re.compile(rb"audio open failed|Could not initialize SDL|Failed to open file")
CAUSE = re.compile(rb"(?:SDL_OpenAudio \([^)\r\n]*\):|Could not initialize SDL -)([^\r\n]*)")


def intervals(records, result, budget):
    timelines = [
        [(t, int.from_bytes(base64.b64decode(code), "big")) for t, code in r["frames"] if code]
        for r in records
    ]
    result.update(bucket_evictions=0, dropped_offsets=0)
    raw = redundancy.repeated(timelines, budget, result)
    pairs = []
    for left, right, a, b, agreement, hits in sorted(
        raw, key=lambda row: (-(row[2][1] - row[2][0]) * row[4], row[2])
    ):
        if left == right:
            continue
        conflicts = [
            p for p in pairs if redundancy.overlap(a, p["a"]) or redundancy.overlap(b, p["b"])
        ]
        if conflicts:
            for p in conflicts:
                if abs(b[0] - a[0] - p["offset"]) > 0.7:
                    p["ambiguous_offset"] = True
            continue
        if len(pairs) == MAX_RUNS:
            result["warnings"].append(
                f"Only {MAX_RUNS} matching ranges can be reviewed per comparison. "
                "More matches remain unchecked. Review both clips before trimming."
            )
            break
        pairs.append(
            {
                "a": list(a),
                "b": list(b),
                "offset": round(b[0] - a[0], 4),
                "agreement": agreement,
                "hits": hits,
                "refined_samples": 0,
            }
        )
    if result["dropped_offsets"] or result["bucket_evictions"]:
        result["warnings"].append("Repetitive content limited candidate coverage.")
    return pairs


def boundary(f, size, start, budget):
    budget.check(size)
    frames, pts = quality.decode(f, start, budget)
    samples = []
    for frame, t in zip(frames, pts):
        value = redundancy.fingerprint(frame)
        if value:
            samples.append((float(t), int.from_bytes(base64.b64decode(value), "big")))
    return samples


def refine(pair, sources, budget, errors):
    # Extend only by positively matched observations just outside a coarse boundary.
    for end in (0, 1):
        edge = [pair[k][end] for k in ("a", "b")]
        room = min(c["duration"] - t if end else t for c, t in zip(sources, edge))
        if room < 0.08:
            continue
        # An observed time is rounded and can be later than its frame. Begin early
        # enough to decode that frame again, even if it is the last one.
        delta = -0.01 if end else -min(room, 0.6)
        samples = []
        for c, t in zip(sources, edge):
            try:
                samples.append(boundary(c["f"], c["size"], round(t + delta, 4), budget))
            except OSError as exc:
                # The match stands without this extra step. Keep the observed edge.
                # The caller still checks the budget, both files and the drive.
                name = "end" if end else "start"
                if not end:
                    # The match can begin earlier by as much as this step can add.
                    pair["start_slack"] = min(0.65, room)
                errors.append(
                    {
                        "path": c["path"],
                        "error": f"Could not refine the {name} of the match at {t:.3f} s. "
                        + wording.clip(exc),
                    }
                )
        if len(samples) < 2:
            continue
        a, b = samples
        hits = []
        for t, x in a:
            for u, y in b:
                moves = [(p - q) * (1 if end else -1) for p, q in zip((t, u), edge)]
                if (
                    0.001 < min(moves)
                    and max(moves) <= min(0.65, room)
                    and abs(t + pair["offset"] - u) <= 0.055
                    and redundancy.distance(x, y) <= 0.11
                ):
                    hits.append((t, u))
                    break
        if hits:
            pair["refined_samples"] += len(hits)
            t, u = (max if end else min)(hits)
            pair["a"][end], pair["b"][end] = round(t, 4), round(u, 4)


def describe(records, pairs):
    gaps = {}
    for key, record in zip(("a", "b"), records):
        cursor = 0
        gaps[key] = []
        for start, end in sorted(p[key] for p in pairs):
            if start > cursor:
                gaps[key].append([cursor, start])
            cursor = max(cursor, end)
        if cursor < record["duration"]:
            gaps[key].append([cursor, record["duration"]])
    for p in pairs:
        span = min(p[k][1] - p[k][0] for k in ("a", "b"))
        slack = p.pop("start_slack", 0)
        intro = all(
            p[k][0] - slack <= 1 and r["duration"] - p[k][1] > 2
            for k, r in zip(("a", "b"), records)
        )
        if p.get("ambiguous_offset"):
            reason = "Multiple plausible offsets. Check for repeated slates"
        elif intro:
            reason = "Possible shared intro or slate with unchecked endings"
        elif span < 0.2 * max(r["duration"] for r in records):
            reason = "Short common passage or repeated slate"
        elif len(pairs) > 1 and any(abs(p["offset"] - q["offset"]) > 0.35 for q in pairs):
            reason = "Different offsets across sections. Inspect inserts or repeated material"
        else:
            reason = ""
        p["confidence"] = "inconclusive" if reason else "ordered visual overlap"
        p["caution"] = reason or "Check sound, framing and all unchecked intervals"
    return gaps


def sound(pcm):
    # Preserve anti-phase stereo. Compare spectral energy over a brief aligned window.
    power = np.abs(np.fft.rfft(pcm.reshape(20, -1, pcm.shape[1]), axis=1)) ** 2
    spectrum = np.sqrt(power.sum(axis=(0, 2)))
    return spectrum / max(float(np.linalg.norm(spectrum)), 1e-12)


def plain(message):
    """Shorten one line of another program. Return nothing if it can contain a path."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", message.decode("utf-8", "replace"))
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    # A relative path can look like two words with a slash, so only this text is known.
    if re.search(r"[/\\~]", re.sub(r"(^|: )Input/output error$", "", text)):
        return ""
    return text if len(text) <= 100 else text[:99] + "…"


def listen(pcm, rate, budget):
    """Play one sample. Return what is known about it, and the problem if it failed."""
    try:
        done = subprocess.run(
            [
                "ffplay",
                "-nodisp",
                "-autoexit",
                # The reason for a device that cannot be opened is only a warning.
                "-v",
                "warning",
                "-stats",
                "-f",
                "f32le",
                "-ar",
                str(rate),
                "-ch_layout",
                "mono" if pcm.shape[1] == 1 else "stereo",
                "-i",
                "pipe:0",
            ],
            input=pcm.astype("<f4").tobytes(),
            check=False,
            timeout=budget.timeout(6),
            capture_output=True,
        )
    except KeyboardInterrupt:
        # The player has no window, so Ctrl-C is the way to stop listening.
        return "stopped early", None
    except subprocess.TimeoutExpired:
        return "failed", PLAYBACK_FAILED + " It did not finish in time."
    except (OSError, subprocess.SubprocessError):
        return "failed", PLAYBACK_FAILED
    if done.returncode in STOPPED:
        return "stopped early", None
    unopened = UNOPENED.search(done.stderr)
    if not done.returncode:
        # Status 0 also comes from a player that could not open the sound device.
        clock = max(map(float, CLOCK.findall(done.stderr)), default=0)
        # The last status line comes up to a few tenths of a second before the end.
        if clock > 0 and clock >= len(pcm) / rate - 0.5:
            return "played", None
        if not unopened:
            return "not known", None
    if not unopened:
        return "failed", PLAYBACK_FAILED
    cause = CAUSE.search(done.stderr)
    cause = plain(cause[1]) if cause else ""
    problem = PLAYBACK_FAILED + " ffplay could not open the sound output"
    return "failed", f"{problem}: {cause}" if cause else problem + "."


def soundtrack(pair, records, sources, budget, playback, errors):
    from . import audio

    if not all(r["audio"] for r in records):
        return "different track counts" if any(r["audio"] for r in records) else "no audio streams"
    layouts = [
        next(s for s in r["streams"] if s["codec_type"] == "audio").get("channels") for r in records
    ]
    if any(channels not in (1, 2) for channels in layouts):
        return "unsupported channel count"
    snippets = []
    times = []
    missing = []
    for key, record, source, channels in zip(("a", "b"), records, sources, layouts):
        start = round(sum(pair[key]) / 2 - 1, 4)
        times.append(start)
        budget.check(source["size"])
        tick = time.monotonic()
        try:
            snippets.append(audio.decode(source["f"], start, 2 * audio.RATE, channels, budget))
        except OSError as exc:
            # A short or damaged soundtrack leaves the picture evidence intact.
            # The caller still checks the budget, both files and the drive.
            errors.append({"path": record["path"], "error": wording.clip(exc)})
            missing.append(f"{key.upper()} at {start:.3f}–{start + 2:.3f} s")
        budget.throttle(tick)
    if missing:
        return "not compared, could not read two seconds of sound in " + " and ".join(missing)
    pair["audition_starts"] = times
    if playback:
        for key, pcm in zip(("a", "b"), snippets):
            budget.check()
            playback[key], problem = listen(pcm, audio.RATE, budget)
            if problem:
                # Listening is optional. The decoded samples can still be compared.
                errors.append({"error": problem})
            if playback[key] in ("failed", "stopped early"):
                break
    if records[0]["audio"] != records[1]["audio"] or snippets[0].shape != snippets[1].shape:
        return "different audio layout"
    quiet = [np.max(np.abs(pcm)) < 0.001 for pcm in snippets]
    if all(quiet):
        return "both samples quiet"
    if any(quiet) or np.dot(sound(snippets[0]), sound(snippets[1])) < 0.7:
        return "possible soundtrack conflict"
    return "no strong spectral difference in two seconds"


def compare(
    db,
    name,
    budget,
    *,
    clips,
    originals=False,
    force=False,
    audio=False,
    audition=False,
    progress=None,
):
    if len(clips) != 2 or len(set(clips)) != 2:
        raise ValueError("Choose two different catalog paths.")
    records, result = visual.collect_features(
        db,
        name,
        budget,
        samples=redundancy.CHUNK,
        extractor=redundancy.extract,
        check=redundancy.readable,
        namespace="redundancy:",
        version_prefix="r1:",
        originals=originals,
        force=force,
        clips=clips,
        progress=progress or (lambda msg: None),
    )
    records.sort(key=lambda r: clips.index(r["path"]))
    for r in records:
        r["side"] = "ab"[clips.index(r["path"])]
    result.update(
        analyzed=len(records),
        matches=[],
        unchecked={},
        conclusion="inconclusive",
        sides=[
            {
                k: r[k]
                for k in ("side", "path", "duration", "source", "streams", "size", "protected")
            }
            for r in records
        ],
    )
    if audition:
        result["playback"] = {"a": "not played", "b": "not played"}
    if len(records) != 2:
        result["complete"] = False
        result["warnings"].append("Need timed observations from both clips.")
        return result
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    directory = Path(root["path"])

    def master(record):
        return db.execute(
            "SELECT stamp FROM clips WHERE root=? AND path=?", (name, record["path"])
        ).fetchone()[0]

    a, b = records
    result["unchecked"] = describe(records, [])
    try:
        with (
            media.open_checked(directory, a["path"], master(a)) as fa,
            media.open_checked(directory, b["path"], master(b)) as fb,
        ):
            sources = [
                {"f": f, "path": r["path"], "size": r["size"], "duration": r["duration"]}
                for f, r in zip((fa, fb), records)
            ]
            pairs = intervals(records, result, budget)
            for i, p in enumerate(pairs):
                p["audio"] = "unchecked"
                if i < REFINE_RUNS:
                    trial = dict(p, a=p["a"][:], b=p["b"][:])
                    refine(trial, sources, budget, result["errors"])
                    p["start_slack"] = trial.pop("start_slack", 0)
                    if not any(
                        redundancy.overlap(trial[k], q[k])
                        for q in pairs
                        if q is not p
                        for k in ("a", "b")
                    ):
                        p.update(trial)
                if i == 0 and (audio or audition):
                    p["audio"] = soundtrack(
                        p, records, sources, budget, result.get("playback"), result["errors"]
                    )
            gaps = describe(records, pairs)
            budget.check()
        if not catalog.online(root):
            raise OSError("Drive changed during comparison.")
        result.update(matches=pairs, unchecked=gaps)
        if (
            pairs
            and all(p["confidence"] != "inconclusive" for p in pairs)
            and not result["warnings"]
        ):
            result["conclusion"] = "approximate visual overlap"
    except (BudgetReached, OSError) as exc:
        result["errors"].append({"error": wording.plain(exc)})
    result["complete"] = not (result["errors"] or result["warnings"])
    return result


def display(data):
    print(data["conclusion"], "· visual observations only · no equality or cleanup decision")
    for row in data["sides"]:
        key = row["side"]
        print(key.upper(), repr(row["path"]), row["source"], row["duration"], "s")
        for start, end in data["unchecked"].get(key, []):
            print(f"  Unchecked {start:.3f}–{end:.3f} s")
    for pair in data["matches"]:
        print(
            f"A {pair['a']} · B {pair['b']} · B−A {pair['offset']:+.3f} s · {pair['hits']} samples · {pair['agreement']:.1%}"
        )
        print(pair["confidence"], "·", pair["caution"], "·", pair["audio"])
    if "playback" in data:
        print("Playback · A {a} · B {b}".format(**data["playback"]))
    for path, reason in data["skipped"].items():
        print("Skipped", repr(path), reason)
    if not data["matches"]:
        reason = (
            "The comparison did not finish"
            if data["errors"]
            else "Insufficient changing, ordered samples"
        )
        print(f"{reason}. Check both recordings manually.")
