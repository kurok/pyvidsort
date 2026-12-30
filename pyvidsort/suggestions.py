"""Private optional proposals with explicit human acceptance and independent undo."""

import hashlib
import json
import math
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from . import catalog, flush, library, media, mlx_runtime, needs, previews, routing, visual, wording
from . import local_model as model
from .commands import Lines, command, work_dir
from .options import HELP
from .resources import TIME_REACHED, Budget, BudgetReached
from .review import Stale, damaged_entry, need

SCHEMA = """
CREATE TABLE IF NOT EXISTS suggestions (
    id TEXT PRIMARY KEY, clip TEXT NOT NULL, label TEXT NOT NULL, category TEXT NOT NULL,
    evidence TEXT NOT NULL, state TEXT DEFAULT 'pending', resolved TEXT, batch TEXT,
    UNIQUE(clip,label)
);
CREATE TABLE IF NOT EXISTS model_runs (clip TEXT, signature TEXT, PRIMARY KEY(clip,signature));
"""
COMMANDS = ("suggest-tags", "suggestions")


def add_commands(commands, common):
    suggest = commands.add_parser(
        "suggest-tags",
        parents=[common],
        allow_abbrev=False,
        help="optional offline suggestions for reviewed Keep clips",
    )
    suggest.add_argument(
        "--model",
        required=True,
        help="installed Ollama tag or local MLX alias gemma4-fast, gemma4 or gemma4-auto",
    )
    suggest.add_argument(
        "--auto-policy",
        choices=routing.POLICIES,
        help=f"routing policy for gemma4-auto (default {routing.POLICY})",
    )
    suggest.add_argument(
        "--mlx-python",
        type=Path,
        help=f"local Python with mlx-vlm installed, default {mlx_runtime.PYTHON}",
    )
    weights = mlx_runtime.WEIGHTS
    suggest.add_argument(
        "--mlx-model-dir",
        type=Path,
        help=f"local Gemma 4 MLX weights directory, default the one of the model in {weights}",
    )
    suggest.add_argument(
        "--mlx-review-dir",
        type=Path,
        help="local 31B weights for gemma4-auto, default "
        f"{weights}/{mlx_runtime.MODELS[routing.SLOW]}",
    )
    suggest.add_argument(
        "--limit", type=int, default=10, help="maximum new clips in this run, 1 to 100, default 10"
    )
    suggest.add_argument(
        "--frames",
        type=int,
        default=2,
        choices=[1, 2, 3],
        help="pictures per clip for the model, 1 to 3, default 2",
    )
    suggest.add_argument(
        "--max-seconds",
        type=int,
        default=120,
        help=HELP["max_seconds"].format("120, at most 3600"),
    )
    suggest.add_argument(
        "--max-mib",
        type=int,
        default=6144,
        help="limit estimated model memory and sampled server group RSS (default 6144 MiB)",
    )
    suggest.add_argument("--max-bytes", type=int, help=HELP["max_bytes"].format("no limit"))
    review = commands.add_parser(
        "suggestions",
        parents=[common],
        allow_abbrev=False,
        help="review pending labels independently of manual tags",
    )
    review.add_argument(
        "action",
        choices=["list", "accept", "rename", "dismiss", "undo", "clear"],
        help="list suggestions, accept, rename or dismiss some, undo one saved change, or clear all "
        "of a volume or clip. Accepted keywords stay",
    )
    review.add_argument(
        "ids", nargs="*", help="suggestion ID from list, or several. For undo the batch ID"
    )
    review.add_argument(
        "--state",
        choices=["pending", "accepted", "renamed", "dismissed", "all"],
        default="pending",
        help="with list: only suggestions in this state, default pending",
    )
    review.add_argument(
        "--as", dest="rename", help="with rename: the corrected keyword, without a comma"
    )
    for p in (suggest, review):
        kept = ". Only clips with the choice Keep are used" if p is suggest else ""
        p.add_argument("--volume", help=HELP["only_volume"] + kept)
        p.add_argument("--clip", action="append", help=HELP["clip_id"] + kept)
        m = p.add_mutually_exclusive_group()
        checks = ". It checks the model and the memory, but sends no pictures"
        m.add_argument(
            "--preview",
            action="store_true",
            help=HELP["preview"] + (checks if p is suggest else ""),
        )
        m.add_argument(
            "--apply",
            action="store_true",
            help="ask the model and save its suggestions, which you then review"
            if p is suggest
            else "save the change. Not with list",
        )


def candidates(index, db, args, warnings):
    q = {"volume": args.volume}
    if args.command == "suggest-tags":
        q["choice"] = "keep"
    else:
        q["include_offline"] = True
    # A review of saved suggestions works from the catalog, so it needs no drive.
    look = args.command == "suggest-tags"
    items, damaged = library.selection(index, db, q, args.clip, look=look)
    warnings += damaged
    if args.clip and len(items) != len(args.clip):
        raise Stale(
            "Unknown, repeated or ineligible clip. Inference requires online Keep decisions."
            + library.hidden_id(index, args.volume)
        )
    return items


def sample_points(index, item, source, frames, proxy):
    targets = [round((i + 0.5) * item["duration"] / frames, 6) for i in range(frames)]
    return saved_points(index, item, source, targets, proxy)


def made_from(cache_key, item, preview):
    """Tell if visual.features() saved a result for this state of the clip and its LRF."""
    key = catalog.saved(cache_key)
    return (
        isinstance(key, list)
        and len(key) == 5
        and str(key[0]).startswith("2:")
        and key[2:] == [item["stamp"], preview, item["duration"]]
    )


def saved_points(index, item, source, targets, proxy):
    """Choose times with a saved picture. Damaged samples cost new pictures, not the clip."""
    # Keep each checksum paired with its exact decoded time and source.
    frames = len(targets)
    time_only = None
    for cached in index.execute(
        # SQLite refuses a text with a damaged character, so read the bytes.
        """SELECT mode,CAST(cache_key AS BLOB) cache_key,CAST(features AS BLOB) features
           FROM signatures WHERE root=? AND path=? AND mode IN ('auto','original') ORDER BY mode""",
        (item["volume"], item["path"]),
    ):
        cache_key, features = (
            cached[name].decode(errors="replace") for name in ("cache_key", "features")
        )
        entry = visual.saved_entry(features, {source}, visual.readable, item["duration"])
        if entry and made_from(cache_key, item, proxy if cached["mode"] == "auto" else None):
            points = entry["frames"]["usable"]
            key = (item["volume"], item["path"], cached["mode"], cache_key)
            digests = previews.checksums(index, key, features)
            if len(digests) != len(points):
                digests = [None] * len(points)
            if len(points) >= frames:
                selected = [int((i + 0.5) * len(points) / frames) for i in range(frames)]
                choices = [(points[i][0], digests[i]) for i in selected]
                if any(digests):
                    return choices
                # A later original-only pass can supply the actual pictures.
                if time_only is None:
                    time_only = choices
                continue
            if any(digests):
                # Keep sparse samples and fill the largest uncovered gaps.
                selected = {row[0]: digest for row, digest in zip(points, digests)}
                while len(selected) < frames:
                    candidates = set(targets) - selected.keys()
                    if not candidates:
                        break
                    point = max(candidates, key=lambda p: (min(abs(p - t) for t in selected), -p))
                    selected[point] = None
                return sorted(selected.items())
    return time_only or [(target, None) for target in targets]


def picture(f, target, budget):
    budget.check(f.seek(0, 2))
    f.seek(0)
    command = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-copyts",
        "-start_at_zero",
        "-ss",
        str(target),
        "-noaccurate_seek",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(f.fileno()),
        "-i",
        "fd:",
        "-map",
        "0:V:0",
        "-an",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-frames:v",
        "1",
        "-vf",
        f"select=gte(t\\,{target}),scale=320:320:force_original_aspect_ratio=decrease,showinfo",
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
    try:
        p = subprocess.run(
            command,
            capture_output=True,
            pass_fds=(f.fileno(),),
            timeout=budget.timeout(6),
            check=True,
        )
    except subprocess.SubprocessError:
        raise Stale("Could not decode the sampled picture within the time budget.") from None
    except FileNotFoundError as exc:
        raise Stale(needs.explain(exc)) from None
    match = re.search(rb"Parsed_showinfo[^\n]+?\bpts_time:([0-9.eE+-]+)", p.stderr)
    if not match or not p.stdout.startswith(b"\xff\xd8") or len(p.stdout) > 512 * 1024:
        raise Stale("Missing timestamp or invalid image.")
    budget.sampled += 1
    return float(match[1]), p.stdout


def images(index, item, proxy, count, budget, report):
    root = library.checked(index, item)
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as original:

        def extract(f, source):
            seen = set()
            result = []
            hits = []
            validated = False
            for point, digest in sample_points(index, item, source, count, proxy):
                budget.check()
                image = previews.read(budget.home, previews.sample_name(digest), digest)
                cached = image is not None
                if cached:
                    at = point
                else:
                    if source == "lrf" and not validated:
                        visual.validate_preview(f, item["duration"], budget)
                        validated = True
                    at, image = picture(f, point, budget)
                if not math.isfinite(at) or not 0 <= at <= item["duration"] + 0.1:
                    raise Stale("Invalid image time.")
                if at not in seen:
                    result.append((source, at, image))
                    seen.add(at)
                    if cached:
                        hits.append(len(image))
            return result, hits

        extracted = None
        if proxy:
            try:
                with media.open_checked(Path(root["path"]), proxy["path"], proxy["stamp"]) as f:
                    extracted = extract(f, "lrf")
            except (ValueError, OSError):
                extracted = None
        if extracted is None:
            extracted = extract(original, "original")
    result, hits = extracted
    report["reused_frames"] += len(hits)
    report["reused_frame_bytes"] += sum(hits)
    return result


def check_sources(index, item, preview):
    """A slow model request can outlive the files used to extract its pictures."""
    root = library.checked(index, item)
    if preview:
        try:
            with media.open_checked(Path(root["path"]), preview["path"], preview["stamp"]):
                pass
        except OSError:
            raise Stale("The paired LRF changed or disappeared. Rescan before retrying.") from None


AUTO_SIGNATURE = "auto:"


def signature(*values):
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def catalog_entry(index, item):
    """Return the catalog row of a clip. It can change or disappear during a job."""
    row = index.execute(
        "SELECT * FROM clips WHERE root=? AND path=?", (item["volume"], item["path"])
    ).fetchone()
    if row is None:
        raise Stale("The clip left the catalog. Rescan before retrying.")
    if catalog.DAMAGED in catalog.saved_clip(row)[0]:
        raise Stale(damaged_entry([item["path"]], item["volume"]))
    return row


def clip_proxy(index, item):
    return catalog.saved_lrf(catalog_entry(index, item)["lrf"])


def saved_evidence(text):
    """Return the model, the prompt and the moments behind a suggestion, or None if damaged."""
    evidence = catalog.saved(text)
    try:
        # A damaged character can still be in valid JSON. Nothing can print it.
        json.dumps(evidence, ensure_ascii=False).encode()
        good = (
            all(isinstance(evidence[name], str) for name in ("model", "digest", "prompt"))
            and isinstance(evidence["moments"], list)
            and all(
                isinstance(moment["source"], str)
                and isinstance(moment.get("prompt", ""), str)
                and catalog.number(moment["at"])
                for moment in evidence["moments"]
            )
        )
    except (TypeError, ValueError, LookupError, RecursionError):
        return None
    return evidence if good else None


def pending(db, uid):
    """Return the ID and the evidence of each pending suggestion of a clip."""
    sql = "SELECT id,evidence FROM suggestions WHERE clip=? AND state='pending'"
    return [(row["id"], saved_evidence(row["evidence"])) for row in db.execute(sql, (uid,))]


def use_run(db, uid, key):
    run = db.execute("SELECT 1 FROM model_runs WHERE clip=? AND signature=?", (uid, key)).fetchone()
    return run is not None and all(evidence for _, evidence in pending(db, uid))


def use_auto_run(db, uid, inputs):
    # A completion generation ties restored proposals to the exact run that made them.
    row = db.execute(
        "SELECT signature FROM model_runs WHERE clip=? AND signature LIKE ?",
        (uid, inputs + ":%"),
    ).fetchone()
    return row is not None and all(
        evidence and evidence.get("signature") == row["signature"]
        for _, evidence in pending(db, uid)
    )


def store_frames(scratch, frames):
    replay = []
    for source, at, image in frames:
        if not 0 < len(image) <= previews.MAX_JPEG:
            raise Stale("Invalid staged picture size.")
        offset = scratch.tell()
        scratch.write(image)
        replay.append((source, at, offset, len(image), hashlib.sha256(image).digest()))
    return replay


def replay_frames(scratch, replay):
    for source, at, offset, size, digest in replay:
        scratch.seek(offset)
        image = scratch.read(size)
        if len(image) != size or hashlib.sha256(image).digest() != digest:
            raise Stale("A staged picture changed during tagging.")
        yield source, at, image


def predict_frames(runtime, alias, frames, check):
    predictions = []
    found = {}
    for source, at, image in frames:
        check()
        predicted = runtime.predict(alias, image)
        predictions.append(predicted)
        for label, category in predicted.items():
            found.setdefault((label, category), []).append({"source": source, "at": at})
    check()
    return predictions, found


def combined_terms(runtime, alias, frames, predictions, check):
    """Recheck selected pictures only after v3 has determined the final worker."""
    found = {}
    checked = 0
    if len(frames) != len(predictions):
        raise ValueError("Each picture needs one primary prediction.")
    for (source, at, image), primary in zip(frames, predictions):
        terrain = {}
        if routing.needs_terrain(primary):
            check()
            runtime.prompt_version = mlx_runtime.TERRAIN_PROMPT_VERSION
            try:
                terrain = runtime.predict(alias, image)
            finally:
                runtime.prompt_version = mlx_runtime.EVIDENCE_PROMPT_VERSION
            checked += 1
        for label, (category, prompt) in routing.combine_frame(primary, terrain).items():
            found.setdefault((label, category), []).append(
                {"source": source, "at": at, "prompt": prompt}
            )
    check()
    return found, checked


def publish(db, item, key, found, evidence, check, created):
    """Save the suggestions of a clip and add their IDs to the given list."""
    uid = item["id"]
    words = {library.key(word) for word in item["data"]["keywords"]}
    with db:
        if key.startswith(AUTO_SIGNATURE):
            db.execute("DELETE FROM suggestions WHERE clip=? AND state='pending'", (uid,))
            db.execute("DELETE FROM model_runs WHERE clip=?", (uid,))
        else:
            damaged = [(number,) for number, saved in pending(db, uid) if saved is None]
            db.executemany("DELETE FROM suggestions WHERE id=?", damaged)
            # Another model can have made a damaged one. Then it must analyze the clip again too.
            runs = "" if damaged else " AND signature LIKE 'auto:%'"
            db.execute("DELETE FROM model_runs WHERE clip=?" + runs, (uid,))
        for (label, category), moments in found.items():
            if library.key(label) in words:
                continue
            proposal_id = secrets.token_hex(12)
            inserted = db.execute(
                """INSERT INTO suggestions
                (id,clip,label,category,evidence) VALUES(?,?,?,?,?)
                ON CONFLICT(clip,label) DO NOTHING""",
                (proposal_id, uid, label, category, json.dumps({**evidence, "moments": moments})),
            )
            if inserted.rowcount:
                created.append(proposal_id)
        db.execute("INSERT INTO model_runs VALUES(?,?)", (uid, key))
        check()


def save(report, db, item, *result, terrain=0, **routing_details):
    """Save the result of a clip, then count the clip as analyzed."""
    created = []
    try:
        publish(db, item, *result, created)
    except flush.Unstored:
        # The suggestions are saved. Only the drive did not confirm it, so the job stops.
        completed(report, item["id"], created, terrain, **routing_details)
        raise
    completed(report, item["id"], created, terrain, **routing_details)


def completed(report, uid, created, terrain, **routing_details):
    if terrain:
        report["terrain_frames"] += terrain
    report["analyzed_clips"].append({"id": uid, "proposal_ids": created, **routing_details})
    report["proposed"] += len(created)
    report["analyzed"] += 1


def reused(report, uid):
    report["reused_clips"].append(uid)
    report["reused"] += 1


def failed(report, budget, uid, exc):
    report["errors"].append({"clip": uid, "error": wording.clip(exc)})
    # The deadline can cut a read short. Stop here, so that the report names the limit too.
    budget.check()


def unfinished(items, limit, report):
    """List the clips that this job had to look at but has no result for."""
    tried = {clip["id"] for clip in report["analyzed_clips"]}
    tried.update(error["clip"] for error in report["errors"] if "clip" in error)
    left = [i["id"] for i in items if i["id"] not in tried.union(report["reused_clips"])]
    # Clips over the limit belong to the next job. A reused clip does not count.
    return left[: limit - len(tried)]


@contextmanager
def auto_stage(home, deadline, args, report, alias, installation):
    stage = {"clips": 0, "runtime_released": False}
    try:
        with mlx_runtime.local(home, deadline, args, stage, installation=installation) as runtime:
            runtime.prompt_version = (
                mlx_runtime.EVIDENCE_PROMPT_VERSION
                if report["policy"] == routing.COMBINED_POLICY
                else report["prompt_version"]
            )
            report["stages"][alias] = stage
            yield runtime, stage
    finally:
        stages = report["stages"].values()
        report["runtime_released"] = bool(stages) and all(s["runtime_released"] for s in stages)
        memory = [s["runtime_memory"] for s in stages if "runtime_memory" in s]
        if memory:
            peaks = [m["peak_rss_bytes"] for m in memory if m["peak_rss_bytes"] is not None]
            report["runtime_memory"] = {
                "samples": sum(m["samples"] for m in memory),
                "peak_rss_bytes": max(peaks, default=None),
                "limit_exceeded": any(m["limit_exceeded"] for m in memory),
            }
        peaks = [s["mlx_peak_bytes"] for s in stages if "mlx_peak_bytes" in s]
        if peaks:
            report["mlx_peak_bytes"] = max(peaks)


def check_eligible(index, db, item, proxy):
    """Both kinds of job refuse a clip that a scan or a person changed after the selection."""
    row = catalog_entry(index, item)
    if protections := catalog.saved_protections(row["protections"]):
        raise Stale(
            "Clip eligibility or source changed. The clip is now protected: "
            f"{', '.join(protections)}."
        )
    if row["stamp"] != item["stamp"] or catalog.saved_lrf(row["lrf"]) != proxy:
        raise Stale("Clip eligibility or source changed. Rescan before retrying.")
    query = "SELECT revision,path,data FROM library WHERE id=?"
    state = db.execute(query, (item["id"],)).fetchone()
    labels = state and library.saved_row(state)
    if state and labels is None:
        raise Stale(library.damaged_labels([item["path"]]))
    if state is None or labels["choice"] != "keep":
        raise Stale("The clip is no longer marked Keep.")
    if state["revision"] != item["revision"]:
        raise Stale("Review state changed during tagging. Retry with current decisions.")


def check_auto_sources(index, db, item, proxy):
    check_eligible(index, db, item, proxy)
    check_sources(index, item, proxy)


def over_limit(info):
    """Say why the model was not admitted, and what a person can do."""
    text = "Model and estimated working memory exceed the admission limit."
    needed, limit, available = map(info.get, ("estimated_mib", "max_mib", "available_mib"))
    if needed is None or limit is None:
        return text
    text += f" The job needs about {needed} MiB, and --max-mib allows {limit}."
    if available is not None and needed > available:
        return f"{text} This computer reports only {available} MiB. Choose a smaller model."
    return f"{text} If this computer has enough free memory, add: --max-mib {needed}"


def auto_infer(index, db, home, args, items, budget, report):
    deadline = budget.start + args.max_seconds
    fast, slow = mlx_runtime.prepare_pair(args)
    policy = report["policy"]

    def check(runtime, item, proxy):
        budget.check()
        fast.verify()
        slow.verify()
        check_auto_sources(index, db, item, proxy)
        runtime.check_memory()

    def process_clip(runtime, alias, item, proxy, inputs, frames, reasons=None):
        verify = partial(check, runtime, item, proxy)
        predictions, found = predict_frames(runtime, alias, frames, verify)
        checked = 0
        report["stages"][alias]["clips"] += 1
        if alias == routing.FAST:
            reasons = routing.reasons(predictions, policy=policy)
            if reasons:
                report["escalated"] += 1
                replay = store_frames(scratch, frames)
                escalations.append((item, proxy, inputs, replay, reasons))
                return

        if policy == routing.COMBINED_POLICY:
            found, checked = combined_terms(runtime, alias, frames, predictions, verify)
        key = inputs + ":" + secrets.token_hex(12)
        evidence = {
            "model": alias,
            "digest": report["digests"][alias],
            "prompt": report["prompt_version"],
            "policy": policy,
            "signature": key,
        }
        result = key, found, evidence, verify
        save(report, db, item, *result, terrain=checked, producer=alias, reasons=reasons)

    # Hold at most 100 × 3 bounded JPEGs in a file with no directory entry.
    with tempfile.TemporaryFile(dir=home) as scratch:
        escalations = []
        with auto_stage(home, deadline, args, report, routing.FAST, fast) as (runtime, stage):
            first = runtime.inspect(routing.FAST, args.max_mib)
            second = mlx_runtime.describe(
                routing.SLOW,
                slow.inventory,
                first["runtime_version"],
                args.max_mib,
                slow.metal_buffer_mib,
            )
            digests = {routing.FAST: first["digest"], routing.SLOW: second["digest"]}
            stage["digest"] = first["digest"]
            report.update(
                first,
                model=routing.AUTO,
                digest=routing.digest(digests, policy=policy),
                digests=digests,
                model_bytes=first["model_bytes"] + second["model_bytes"],
                estimated_mib=max(first["estimated_mib"], second["estimated_mib"]),
                fits=first["fits"] and second["fits"],
            )
            if not report["fits"]:
                report["skipped"] = over_limit(report)
                return
            runtime.monitor(args.max_mib, stage)
            fast.verify()
            slow.verify()
            budget.check()
            if not args.apply:
                return
            report["applied"] = True
            attempted = 0
            for item in items:
                if attempted >= args.limit:
                    break
                uid = item["id"]
                attempted += 1
                try:
                    proxy = clip_proxy(index, item)
                    key = AUTO_SIGNATURE + signature(
                        report["digest"],
                        args.frames,
                        proxy,
                        sorted(library.key(w) for w in item["data"]["keywords"]),
                    )
                    check(runtime, item, proxy)
                    if use_auto_run(db, uid, key):
                        reused(report, uid)
                        attempted -= 1
                        continue
                    frames = images(index, item, proxy, args.frames, budget, report)
                    process_clip(runtime, routing.FAST, item, proxy, key, frames)
                except model.Unavailable:
                    raise
                except (ValueError, OSError) as exc:
                    failed(report, budget, uid, exc)

        if not escalations:
            return
        budget.check()
        fast.verify()
        with auto_stage(home, deadline, args, report, routing.SLOW, slow) as (runtime, stage):
            info = runtime.inspect(routing.SLOW, args.max_mib)
            stage["digest"] = info["digest"]
            if info["digest"] != second["digest"] or not info["fits"]:
                raise model.Unavailable("MLX review runtime no longer matches preflight admission.")
            runtime.monitor(args.max_mib, stage)
            for item, proxy, key, replay, reasons in escalations:
                try:
                    frames = replay_frames(scratch, replay)
                    if policy == routing.COMBINED_POLICY:
                        frames = list(frames)
                    process_clip(runtime, routing.SLOW, item, proxy, key, frames, reasons)
                except model.Unavailable:
                    raise
                except (ValueError, OSError) as exc:
                    failed(report, budget, item["id"], exc)


def infer(index, db, home, args, review_before):
    auto = args.model == routing.AUTO
    mlx = auto or args.model in mlx_runtime.MODELS
    policy = getattr(args, "auto_policy", None)
    if not auto and policy is not None:
        raise ValueError("--auto-policy requires --model gemma4-auto.")
    if not auto and getattr(args, "mlx_review_dir", None):
        raise ValueError("--mlx-review-dir requires --model gemma4-auto.")
    if not mlx and (args.mlx_python or args.mlx_model_dir):
        raise ValueError("MLX options require --model gemma4-fast, gemma4 or gemma4-auto.")
    if (
        not (mlx or re.fullmatch(r"gemma[0-9]+(?:\.[0-9]+)?:[a-zA-Z0-9_.-]+", args.model))
        or "cloud" in args.model.lower()
        or not 1 <= args.limit <= 100
        or not 1 <= args.max_seconds <= 3600
        or args.max_mib < 1
        or args.max_bytes is not None
        and args.max_bytes < 0
    ):
        raise ValueError("Specify a local Gemma tag, 1–100 clips and positive resource limits.")
    budget = Budget(home, args.max_bytes, args.max_seconds)
    report = {
        "selected": 0,
        "analyzed": 0,
        "analyzed_clips": [],
        "reused": 0,
        "reused_clips": [],
        "reused_frames": 0,
        "reused_frame_bytes": 0,
        "proposed": 0,
        "prompt_version": mlx_runtime.PROMPT_VERSION if mlx else model.PROMPT_VERSION,
        "applied": False,
        "errors": [],
    }
    if auto:
        policy = routing.resolve_policy(policy)
        if policy == routing.COMBINED_POLICY:
            report["terrain_frames"] = 0
        report.update(
            model=routing.AUTO,
            runtime="mlx-vlm",
            policy=policy,
            prompt_version=routing.prompt_version(policy),
            stages={},
            escalated=0,
            runtime_released=False,
        )
    damaged = []
    items = [
        i
        for i in candidates(index, db, args, damaged)
        if i["duration"] and i["complete"] and not i["protections"]
    ]
    if damaged:
        report["warnings"] = damaged
    report["selected"] = min(len(items), args.limit)
    if not items:
        # Nothing failed, so the status stays 0. The terminal still shows the reason.
        keep = command("decide", "CLIP_ID", "--keep", *work_dir(args))
        return {
            **report,
            "skipped": Lines(
                "No eligible online Keep clips with duration. Mark each clip to tag Keep, "
                f"for example with: {keep}",
                "If the clips are already marked Keep, connect their drive and check that they are "
                f"not protected. {media.DURATION_HELP}",
            ),
        }
    try:
        if auto:
            auto_infer(index, db, home, args, items, budget, report)
        else:
            single_infer(index, db, home, args, items, budget, report, mlx)
    except (model.Unavailable, OSError, sqlite3.Error, BudgetReached) as exc:
        report["skipped"] = wording.plain(exc)
        if isinstance(exc, (BudgetReached, flush.Unstored)):
            report["errors"].append({"error": wording.plain(exc)})
        elif time.monotonic() - budget.start >= args.max_seconds:
            # The deadline also ends a running request, which then reports a failed runtime.
            report["errors"].append({"error": TIME_REACHED})
        elif args.apply and report.get("fits") and unfinished(items, args.limit, report):
            # The model was admitted, so the job began. It must not look complete.
            report["errors"].append({"error": wording.plain(exc)})
    if args.apply:
        report["unfinished_clips"] = unfinished(items, args.limit, report)
    if (
        "skipped" in report
        and not report["errors"]
        and (report["unfinished_clips"] if args.apply else True)
    ):
        # Without a usable model, the job did not do its work. It must not look complete.
        report["warnings"] = [*report.get("warnings", ()), report["skipped"]]
    reasons = Counter(error["error"] for error in report["errors"] if "clip" in error)
    if reasons:
        report["left_out"] = {"clips": sum(reasons.values()), "reasons": dict(reasons)}
    report["metrics"] = budget.metrics()
    report["review_growth_bytes"] = (home / "review.sqlite").stat().st_size - review_before
    report["gpu_usage"] = None
    return report


def single_infer(index, db, home, args, items, budget, report, mlx):
    deadline = budget.start + args.max_seconds
    service = (
        mlx_runtime.local(home, deadline, args, report) if mlx else model.local(home, deadline)
    )
    with service as runtime:
        info = runtime.inspect(args.model, args.max_mib)
        report.update(info)
        if not info["fits"]:
            report["skipped"] = over_limit(info)
        else:
            runtime.monitor(args.max_mib, report)
        if info["fits"] and args.apply:
            report["applied"] = True
            for item in items:
                if report["analyzed"] + len(report["errors"]) >= args.limit:
                    break
                budget.check()
                uid = item["id"]
                try:
                    proxy = clip_proxy(index, item)
                    key = signature(
                        args.model, info["digest"], report["prompt_version"], args.frames, proxy
                    )
                    check_eligible(index, db, item, proxy)
                    if use_run(db, uid, key):
                        check_sources(index, item, proxy)
                        reused(report, uid)
                        continue
                    frames = images(index, item, proxy, args.frames, budget, report)
                    sampled_lrf = proxy if any(s == "lrf" for s, _, _ in frames) else None

                    def recheck(item=item, proxy=proxy, sampled_lrf=sampled_lrf):
                        check_eligible(index, db, item, proxy)
                        check_sources(index, item, sampled_lrf)
                        runtime.check_memory()

                    def check(recheck=recheck):
                        budget.check()
                        runtime.verify_identity(info)
                        recheck()

                    _, found = predict_frames(runtime, args.model, frames, check)
                    evidence = {
                        "model": args.model,
                        "digest": info["digest"],
                        "prompt": report["prompt_version"],
                    }
                    # The last check is inside the transaction that saves the suggestions.
                    save(report, db, item, key, found, evidence, recheck)
                except model.Unavailable:
                    raise
                except (ValueError, OSError) as exc:
                    failed(report, budget, uid, exc)


def review(index, db, home, args, *, expected=None, place=()):
    action = args.action
    if (action == "rename") != (args.rename is not None) or (
        action == "rename" and not library.text(args.rename, 100)
    ):
        raise ValueError("Use --as LABEL only with rename.")
    if action == "undo":
        if len(args.ids) != 1 or args.clip or args.volume:
            raise ValueError("Specify one suggestion review batch.")
        batch = args.ids[0]
        rows = db.execute("SELECT * FROM suggestions WHERE batch=?", (batch,)).fetchall()
        if not rows:
            raise Stale("No current review batch.")
        if any(r["state"] != "dismissed" for r in rows):
            return library.undo(index, home, db, batch, args.apply, place=place)
        if args.apply:
            with db:
                db.execute(
                    "UPDATE suggestions SET state='pending',batch=NULL WHERE batch=?", (batch,)
                )
        return {"restored": len(rows), "applied": args.apply}
    damaged = []
    items = {i["id"]: i for i in candidates(index, db, args, damaged)}
    warnings = {"warnings": damaged} if damaged else {}
    if action == "clear":
        if args.ids or not (args.volume or args.clip):
            raise ValueError("Scope clear with --clip or --volume. Manual tags will remain.")
        count = 0
        with db:
            for uid in items:
                count += db.execute(
                    "SELECT COUNT(*) FROM suggestions WHERE clip=?", (uid,)
                ).fetchone()[0]
                if args.apply:
                    db.execute("DELETE FROM suggestions WHERE clip=?", (uid,))
                    db.execute("DELETE FROM model_runs WHERE clip=?", (uid,))
        return {"proposals": count, "applied": args.apply, **warnings}
    ids = set(args.ids)
    rows = []
    # A browser review is bounded to one page. Fetch only those proposals.
    if 1 <= len(ids) <= 100:
        placeholders = ",".join("?" for _ in ids)
        selected = db.execute(
            f"SELECT * FROM suggestions WHERE id IN ({placeholders}) ORDER BY clip,label",
            tuple(ids),
        )
    else:
        selected = db.execute("SELECT * FROM suggestions ORDER BY clip,label")
    for row in selected:
        if row["clip"] not in items or ids and row["id"] not in ids:
            continue
        if args.state != "all" and row["state"] != args.state:
            continue
        rows.append(
            {
                **dict(row),
                "path": items[row["clip"]]["path"],
                "evidence": saved_evidence(row["evidence"]),
            }
        )
    if args.ids and len(rows) != len(args.ids):
        raise ValueError(" ".join(["Unknown, repeated or already reviewed suggestion.", *damaged]))
    unread = sorted({row["path"] for row in rows if row["evidence"] is None})
    names = ", ".join(map(repr, unread[:5])) + (" and more" if len(unread) > 5 else "")
    if unread and action in ("accept", "rename"):
        raise Stale(f"Damaged suggestion of {names}. Run suggest-tags again for this clip first.")
    if unread:
        count = "1 clip has" if len(unread) == 1 else f"{len(unread)} clips have"
        damaged.append(
            f"{count} a damaged suggestion: {names}. The list shows it without the model and the "
            "moments. Run suggest-tags again to replace a pending one."
        )
        warnings = {"warnings": damaged}
    result = {"proposals": rows, "applied": False}
    if action == "list":
        if args.apply:
            raise ValueError("List is read-only.")
        return {**result, **warnings}
    if not ids or args.state != "pending":
        raise ValueError("Select specific pending suggestion IDs.")
    state = {"accept": "accepted", "rename": "renamed", "dismiss": "dismissed"}[action]
    updates = {}
    for row in rows:
        row["resolution"] = (
            None if action == "dismiss" else library.keywords([args.rename or row["label"]])[0]
        )
        if action != "dismiss":
            updates.setdefault(row["clip"], []).append(row["resolution"])

    if expected is not None and rows != expected:
        raise Stale("Suggestion details changed. Preview this group again.")

    def mark(store, batch):
        store.executemany(
            "UPDATE suggestions SET state=?,resolved=?,batch=? WHERE id=?",
            [(state, r["resolution"], batch, r["id"]) for r in rows],
        )

    if updates:
        volumes = {items[uid]["volume"] for uid in updates}
        need(index, home, volumes, "This changes a clip of volume {}.")
        changes = [
            (items[uid], library.edit(items[uid], {}, words)) for uid, words in updates.items()
        ]
        saved = library.save(
            index,
            home,
            db,
            changes,
            "confirmed suggestion",
            apply=args.apply,
            on_commit=mark,
            # The suggestion changes, also if the clip already has the keyword.
            always=True,
        )
        result["batch"] = saved["batch"]
    elif args.apply:
        result["batch"] = secrets.token_hex(12)
        with db:
            mark(db, result["batch"])
    result["applied"] = args.apply
    return result


def correct(store, clip, old, new):
    """Follow a keyword correction in the reviewed suggestions that supplied the keyword.

    Pending suggestions and other decisions stay as they are. Return the changed
    rows before and after, so that an undo can restore them.
    """
    if not store.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='suggestions'"
    ).fetchone():
        return []
    changed = []
    for row in store.execute(
        "SELECT id,label,state,resolved FROM suggestions "
        "WHERE clip=? AND state IN ('accepted','renamed')",
        (clip,),
    ).fetchall():
        if library.key(row["resolved"]) != library.key(old):
            continue
        if new is None:
            after = ("dismissed", None)
        elif library.key(new) == library.key(row["label"]):
            after = ("accepted", new)
        else:
            after = ("renamed", new)
        changed.append((row["id"], (row["state"], row["resolved"]), after))
    move(store, [(uid, before, after) for uid, before, after in changed])
    return changed


def move(store, rows):
    """Change reviewed suggestions only if they still have the expected decision."""
    for uid, before, after in rows:
        count = store.execute(
            "UPDATE suggestions SET state=?,resolved=? WHERE id=? AND state=? AND resolved IS ?",
            (*after, uid, *before),
        ).rowcount
        if count != 1:
            raise Stale("A suggestion decision changed. Refresh the library.")


def execute(index, home, args):
    if args.redact:
        raise ValueError("Suggestion evidence needs a private local review.")
    store = home / "review.sqlite"
    before = store.stat().st_size if store.exists() else 0
    with library.connect(home) as db:
        db.executescript(SCHEMA)
        if args.command == "suggest-tags":
            return infer(index, db, home, args, before)
        return review(index, db, home, args, place=work_dir(args))
