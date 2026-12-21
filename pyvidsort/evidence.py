"""Explain individual sampled concerns and remember scoped dismissals."""

import hashlib
import json
import time
from pathlib import Path

from . import library, media
from .resources import BudgetReached
from .review import Stale

ADVICE = {
    "underexposure": "Night footage and silhouettes may be intentional.",
    "overexposure": "Check lights, snow and flashes against the original.",
    "possible blur": "Check focus on the subject. A soft background can be intentional.",
    "low contrast or detail": "Fog or a flat camera profile can hide useful detail.",
    "possible shake": "Check the action and whether stabilization could help.",
    "static or frozen": "A locked-off interview or tripod shot can be valuable.",
    "near blank": "Listen for speech and inspect the rest of the recording.",
}


def flags(item, clip, version):
    groups = {}
    for w in clip["windows"]:
        for name, cost in w["penalties"].items():
            groups.setdefault(name, []).append(
                {"start": w["start"], "end": w["end"], "points": cost}
            )
    result = []
    for name, times in groups.items():
        key = json.dumps(
            [item["id"], version, clip["source"], name, clip["windows"]], sort_keys=True
        )
        result.append(
            {
                "id": hashlib.sha256(key.encode()).hexdigest()[:24],
                "signal": name,
                "observations": times,
                "advice": ADVICE[name],
            }
        )
    return result


def ignored(db):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ignored_flags'"
    ).fetchone():
        return set()
    return {r[0] for r in db.execute("SELECT id FROM ignored_flags")}


def for_queue(db, items, report):
    hidden = ignored(db)
    if not hidden:
        return report["clips"]
    output = []
    for clip in report["clips"]:
        all_flags = flags(items[clip["path"]], clip, report["scoring_version"])
        visible = [f for f in all_flags if f["id"] not in hidden]
        if len(visible) == len(all_flags):
            output.append(clip)
            continue
        if visible:
            worst = max((o for f in visible for o in f["observations"]), key=lambda o: o["points"])
            output.append(
                {**clip, "reasons": [f["signal"] for f in visible], "worst_at": worst["start"]}
            )
    return output


def audio_samples(index, item, budget, windows):
    try:
        from . import audio
    except ModuleNotFoundError as exc:
        raise Stale("Install the audio extra to check original sound.") from exc
    root = library.checked(index, item)
    row = index.execute(
        "SELECT metadata FROM clips WHERE root=? AND path=?", (item["volume"], item["path"])
    ).fetchone()
    tracks = [s for s in json.loads(row[0])["streams"] if s["codec_type"] == "audio"]
    if not tracks:
        return {"status": "no audio stream", "samples": []}
    channels = tracks[0].get("channels")
    if channels not in (1, 2):
        return {"status": "unsupported channel layout", "samples": []}
    results = []
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as f:
        for w in windows:
            start = w["start"]
            length = min(audio.RATE // 2, int((item["duration"] - start) * audio.RATE))
            if length <= 0:
                continue
            budget.check(item["bytes"])
            tick = time.monotonic()
            try:
                pcm = audio.decode(f, start, length, channels, budget)
            except OSError:
                results.append({"start": start, "status": "incomplete"})
                continue
            finally:
                budget.throttle(tick)
            peak = max(abs(float(pcm.max())), abs(float(pcm.min())))
            full = int(((pcm >= 32767 / 32768) | (pcm <= -1)).sum())
            results.append(
                {
                    "start": start,
                    "end": start + length / audio.RATE,
                    "peak": round(peak, 6),
                    "full_scale_samples": full,
                    "status": "possible clipping"
                    if full >= 3
                    else "near silence"
                    if peak < 0.001
                    else "sound present",
                }
            )
    return {"status": "original first track", "tracks": len(tracks), "samples": results}


def inspect(index, db, uid, budget, *, audio=False, originals=False, dismiss=None, restore=None):
    try:
        from .quality import quality
    except ModuleNotFoundError as exc:
        raise Stale("Install the quality extra for technical evidence.") from exc
    if dismiss is not None and restore is not None:
        raise Stale("Choose one flag operation at a time.")
    if not isinstance(uid, str):
        raise Stale("Use a clip ID from find.")
    rows = library.records(index, db, ids=[uid])
    if len(rows) != 1:
        raise Stale("Unknown, replaced or offline clip. Reconnect and search again.")
    item = rows[0]
    library.checked(index, item)
    data = quality(
        index, item["volume"], budget, samples=2, clips=[item["path"]], originals=originals
    )
    if not data["clips"]:
        if dismiss or restore:
            raise Stale("No current evidence to update.")
        reason = next(iter(data["recording_issues"].values()), None) or next(
            iter(data["skipped"].values()), None
        )
        return {**data, "score": None, "flags": [], "reason": reason or "No complete sample."}
    clip = data["clips"][0]
    findings = flags(item, clip, data["scoring_version"])
    sound = {"status": "unchecked", "samples": []}
    if audio:
        try:
            sound = audio_samples(index, item, budget, clip["windows"])
        except BudgetReached as exc:
            raise Stale("Audio check exceeded its budget. Try picture evidence alone.") from exc
    hidden = ignored(db)
    if dismiss is not None or restore is not None:
        selected = dismiss if dismiss is not None else restore
        if (
            not isinstance(selected, str)
            or selected not in {f["id"] for f in findings}
            or (selected in hidden) != (restore is not None)
        ):
            raise Stale("Unknown or outdated flag. Inspect the current clip first.")
        library.checked(index, item)
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS ignored_flags(id TEXT PRIMARY KEY)")
            if restore is not None:
                db.execute("DELETE FROM ignored_flags WHERE id=?", (selected,))
                hidden.remove(selected)
            else:
                db.execute("INSERT INTO ignored_flags VALUES(?)", (selected,))
                hidden.add(selected)
    for f in findings:
        f["dismissed"] = f["id"] in hidden
    return {
        **data,
        "score": clip["score"],
        "flags": findings,
        "sound": sound,
        "coverage": {
            "windows": len(clip["windows"]),
            "frames": sum(w["frames"] for w in clip["windows"]),
            "motion_windows": clip["motion_windows"],
            "duration": clip["duration"],
        },
    }


def display(data):
    if data["score"] is None:
        print("Unscored ·", data["reason"])
        return
    c = data["coverage"]
    print(
        f"Technical score v{data['scoring_version']} · {data['score']}/100 · {data['clips'][0]['source']} · {c['frames']} frames in {c['windows']} windows"
    )
    print(f"Motion measured in {c['motion_windows']} windows. Other moments are unchecked.")
    for f in data["flags"]:
        status = "dismissed" if f["dismissed"] else "review"
        print(f["id"], status, f["signal"], len(f["observations"]), "of", c["windows"], "windows")
        for o in f["observations"]:
            print(f"  {o['start']:.3f}–{o['end']:.3f} s · −{o['points']} points")
        print(" ", f["advice"])
    print("Sound ·", data["sound"]["status"])
    for s in data["sound"]["samples"]:
        print(f"  {s['start']:.3f} s · {s['status']}")
