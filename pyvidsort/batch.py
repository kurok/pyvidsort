"""Versioned read-only analysis jobs with a private checkpoint per root and stage."""

import fcntl
import hashlib
import json
import os
import sqlite3
import time
import zlib
from contextlib import closing
from pathlib import Path

from . import catalog, duplicates, edit_windows, flush, label_file, visual, wording
from .exchange import read_file
from .library import damaged_paths, held_paths
from .resources import BudgetReached, usage

STAGES = {
    "scan": ["scan"],
    "cache-samples": ["analyze", "--cache-samples"],
    # Copies of excluded clips only explain a report. Reading them could use up the job's limits.
    "exact": ["duplicates", "--exact", "--skip-excluded"],
    "similar": ["duplicates", "--similar"],
    "aligned": ["duplicates", "--similar", "--aligned"],
    "check-edits": ["duplicates", "--similar", "--check-edits"],
    "adaptive": ["duplicates", "--similar", "--adaptive"],
    "quality": ["quality"],
    "segments": ["quality", "--segments"],
    "redundancy": ["redundancy"],
    "audio": ["redundancy", "--audio"],
    "rank": ["rank"],
    "tags": ["find"],
}
STATES = ("running", "skipped", "partial", "ok", "error", "interrupted")
BUDGETS = {"max_bytes", "max_seconds", "min_free_mib", "duty", "cache_mib"}


def add_command(commands, common):
    p = commands.add_parser(
        "batch", parents=[common], allow_abbrev=False, help="run or inspect a local analysis job"
    )
    p.add_argument(
        "operation",
        choices=("run", "status"),
        help="run the job, or show the state of its steps",
    )
    p.add_argument("job", type=Path, help="job file in JSON, or in TOML with Python 3.11 or newer")
    p.add_argument(
        "--resume",
        action="store_true",
        help="with run: reuse finished analysis steps of an unchanged volume. Without it, run "
        "discards the saved steps of this job",
    )
    p.add_argument("--report", type=Path, help="write a new private JSON report outside all roots")


def object_fields(data, allowed):
    if not isinstance(data, dict) or set(data) - set(allowed):
        raise ValueError("Unknown or unsafe job fields.")


def load(path):
    source = read_file(path)
    if path.suffix.lower() == ".toml":
        try:
            import tomllib
        except ImportError as exc:
            raise ValueError(
                "TOML jobs require Python 3.11+. JSON works on older versions."
            ) from exc
        spec = tomllib.loads(source)
    else:
        spec = json.loads(source)
    object_fields(spec, ("schema", "stages", "roots", "budget", "retries", "redact"))
    if (
        type(spec.get("schema")) is not int
        or spec["schema"] != 1
        or type(spec.get("redact", False)) is not bool
    ):
        raise ValueError("Expected version 1 job.")
    stages = spec.get("stages", ["scan", "exact"])
    if (
        not isinstance(stages, list)
        or not stages
        or stages[0] != "scan"
        or not all(isinstance(s, str) and s in STAGES for s in stages)
        or len(set(stages)) != len(stages)
    ):
        raise ValueError("Use scan first and distinct analysis stages only.")
    if type(spec.get("retries", 0)) is not int or not 0 <= spec.get("retries", 0) <= 3:
        raise ValueError("Use 0–3 retries.")
    budgets = spec.get("budget", {})
    object_fields(budgets, BUDGETS)
    if (
        not all(type(n) is int and 0 <= n < 2**63 for n in budgets.values())
        or not 1 <= budgets.get("duty", 100) <= 100
    ):
        raise ValueError("Invalid job budget.")
    if "cache-samples" in stages and budgets.get("cache_mib") == 0:
        raise ValueError("The cache-samples stage requires a positive cache_mib budget.")
    roots = spec.get("roots")
    if not isinstance(roots, list) or not 1 <= len(roots) <= 100:
        raise ValueError("Expected 1–100 named roots.")
    names = set()
    locations = set()
    for entry in roots:
        object_fields(entry, ("name", "path", "profile", "recursive", "exclude", "include_edits"))
        name = entry.get("name")
        filters = entry.get("exclude", [])
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in names
            or not isinstance(entry.get("path"), str)
            or type(entry.get("recursive", True)) is not bool
            or type(entry.get("include_edits", False)) is not bool
            or not isinstance(filters, list)
            or not all(isinstance(x, str) for x in filters)
            or entry.get("profile", "inventory") not in ("inventory", "light", "deep")
        ):
            raise ValueError("Invalid or repeated root.")
        if not all(text.strip() for text in (entry["path"], *filters)):
            raise ValueError(
                f"The path or an exclude pattern of {name!r} in the job is empty, so the job did "
                "nothing. In path, a dot is the folder of the job file."
            )
        for stage in ("cache-samples", "aligned", "check-edits", "adaptive"):
            if stage in stages and entry.get("profile", "inventory") == "inventory":
                raise ValueError(f"Use light or deep inventory for the {stage} stage.")
        media = path.parent / entry["path"]
        if media.is_symlink():
            raise ValueError("Use distinct real roots.")
        # Another spelling has the same number. A folder that is missing has only its text.
        places = {media.resolve(), catalog.numbers(media)} - {None}
        if places & locations:
            raise ValueError("Use distinct real roots.")
        names.add(name)
        locations |= places
        entry["path"] = str(media.absolute())
    spec["stages"] = stages
    return spec


def stamp(home, volume):
    h = hashlib.sha256()
    with closing(catalog.connect(home)) as db:
        root = db.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
        if not root or not root["complete"] or not catalog.online(root):
            raise ValueError("Volume offline or scan incomplete.")
        h.update(json.dumps([root[k] for k in ("device", "path", "inode", "refresh")]).encode())
        for row in db.execute(
            "SELECT path,stamp,lrf,protections,companions,metadata,probe_key,failure FROM clips WHERE root=? ORDER BY path",
            (volume,),
        ):
            h.update(json.dumps(list(row), default=repr).encode())
            if catalog.DAMAGED in catalog.saved_clip(row)[0] or catalog.coarse_stamp(row["stamp"]):
                return None
            if row["lrf"] and catalog.coarse_stamp(json.loads(row["lrf"])["stamp"]):
                return None
    h.update(json.dumps(sorted(held_paths(home, volume))).encode())
    if damaged := damaged_paths(home, volume):
        # A hold can have been readable before. The reports name the damage.
        h.update(json.dumps(sorted(damaged)).encode())
    return h.hexdigest()


def save(db, job, name, stage, version, result):
    data = zlib.compress(json.dumps(result, allow_nan=False).encode())
    with db:
        db.execute(
            "INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)", (job, name, stage, version, data)
        )


def saved_step(payload, root, stage):
    """Return the saved result of one stage, or None if it is damaged. Then the stage runs again."""
    try:
        result = catalog.saved(zlib.decompress(payload).decode())
        good = (
            (result["volume"], result["stage"]) == (root, stage)
            and result["state"] in STATES
            # A finished stage has a report. Another one can lack it.
            and isinstance(result["report"] if result["state"] in ("ok", "partial") else {}, dict)
        )
    except (TypeError, ValueError, LookupError, zlib.error):
        return None
    return result if good else None


def status(db, job):
    current = {}
    decoder_request = edit_windows.adaptive_decoder_request()
    for root, stage, version, payload in db.execute(
        "SELECT root,stage,version,data FROM steps WHERE job=? ORDER BY rowid", (job,)
    ):
        result = saved_step(payload, root, stage)
        if result is None:
            continue
        # Match policy can change independently of the stored frame fingerprints. An older exact
        # report could list a clip with a hold as a copy.
        if (
            stage in ("exact", "similar", "aligned", "check-edits", "adaptive")
            and "report" in result
            and result["report"].get("comparison_version")
            != (duplicates if stage == "exact" else visual).COMPARISON_VERSION
        ):
            continue
        # Older estimates could include recordings that the creator chose to keep.
        if (
            stage in ("redundancy", "audio", "rank")
            and "report" in result
            and result["report"].get("creator_holds_checked") is not True
        ):
            continue
        if stage == "adaptive" and "report" in result:
            checks = result["report"].get("edit_checks")
            checks = checks if isinstance(checks, dict) else {}
            if checks.get("decoder_request", edit_windows.SOFTWARE) != decoder_request:
                continue
        current[root, stage] = (version, result)
    return current


def invocation(parser, home, entry, stage, budget):
    flags = STAGES[stage] + ["--volume=" + entry["name"], "--work-dir", str(home)]
    if stage == "scan":
        flags.extend([entry["path"], "--profile", entry.get("profile", "inventory")])
        # A job file names its scope. A repeated run must not stop to ask about it.
        flags.append("-r" if entry.get("recursive", True) else "--no-recursive")
        if entry.get("include_edits"):
            flags.append("--include-edits")
        flags.extend("--exclude=" + pattern for pattern in entry.get("exclude", []))
    if stage != "tags":
        flags.extend("--" + name.replace("_", "-") + "=" + str(n) for name, n in budget.items())
    return parser().parse_args(flags)


def perform(db, job, spec, home, args, parser, run):
    previous = status(db, job)
    if args.operation == "status":
        return [
            previous.get(
                (e["name"], s), (None, {"volume": e["name"], "stage": s, "state": "pending"})
            )[1]
            for e in spec["roots"]
            for s in spec["stages"]
        ]
    # Invalidate old checkpoints for a new run. A crash must not present old work as fresh.
    if not args.resume:
        with db:
            db.execute("DELETE FROM steps WHERE job=?", (job,))
    remaining = dict(spec.get("budget", {}))
    start = time.monotonic()
    results = []
    for entry in spec["roots"]:
        volume = entry["name"]
        ready = True
        version = None
        for stage in spec["stages"]:
            result = {"volume": volume, "stage": stage, "state": "running", "attempts": 0}
            prior = previous.get((volume, stage))
            if not ready:
                result["state"] = "skipped"
            elif (
                args.resume
                # Pictures may have been evicted since a successful checkpoint.
                and stage not in ("scan", "tags", "cache-samples")
                and version
                and prior
                and prior[0] == version
                and prior[1]["state"] == "ok"
            ):
                result = {**prior[1], "resumed": True, "attempts": 0}
            else:
                save(db, job, volume, stage, version, result)
                for attempt in range(spec.get("retries", 0) + 1):
                    result["attempts"] += 1
                    try:
                        if "max_seconds" in remaining:
                            remaining["max_seconds"] = spec["budget"]["max_seconds"] - int(
                                time.monotonic() - start
                            )
                            if remaining["max_seconds"] <= 0:
                                raise BudgetReached("Job deadline reached")
                        if (home / "pause").exists():
                            raise BudgetReached("Paused")
                        data = run(invocation(parser, home, entry, stage, remaining))
                        if "max_bytes" in remaining:
                            remaining["max_bytes"] = max(
                                0,
                                remaining["max_bytes"]
                                - data.get("metrics", {}).get("charged_bytes", 0),
                            )
                        ready = data.get("complete", True) if stage == "scan" else ready
                        partial = not data.get("complete", True) or bool(
                            data.get("errors") or data.get("warnings")
                        )
                        if stage == "scan" and ready:
                            try:
                                version = stamp(home, volume)
                            except label_file.Lost as exc:
                                # The scan is complete. A stage that needs the labels refuses.
                                partial = True
                                result["error"] = str(exc)
                        result.update(state="partial" if partial else "ok", report=data)
                        break
                    except (ValueError, OSError, sqlite3.Error, BudgetReached) as exc:
                        if isinstance(exc, OSError) and attempt < spec.get("retries", 0):
                            time.sleep(0.1 * (attempt + 1))
                            continue
                        result.update(state="error", error=flush.explain(exc, home))
                        ready = False
                        break
                    except KeyboardInterrupt:
                        save(db, job, volume, stage, version, {**result, "state": "interrupted"})
                        raise
            save(db, job, volume, stage, version, result)
            results.append(result)
    return results


def execute(args, home, parser, run):
    path = args.job.expanduser().absolute()
    spec = load(path)
    if args.operation == "status" and args.resume:
        raise ValueError("Use --resume with batch run.")
    for e in spec["roots"]:
        root = Path(e["path"]).resolve()
        if catalog.inside(home, root) or catalog.inside(root, home):
            raise ValueError("Keep the work directory separate from every root.")
        if args.report and catalog.inside(args.report.resolve(), root):
            raise ValueError("Keep reports outside the media tree.")
    if args.report and (args.report.exists() or args.report.is_symlink()):
        raise ValueError(
            f"{str(args.report)!r} already exists, and pyvidsort does not replace it. Choose a new "
            "report path."
        )
    wording.work_folder(home)
    # Increment the key when checkpoint semantics or report structure changes.
    job = hashlib.sha256(json.dumps(["batch-v1", spec], sort_keys=True).encode()).hexdigest()
    start = time.monotonic()
    cpu = usage()[0]
    with (
        (home / "batch.lock").open("a") as lock,
        closing(flush.connect(home / "batches.sqlite")) as db,
    ):
        if args.operation == "run":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.execute("""CREATE TABLE IF NOT EXISTS steps (
             job TEXT,root TEXT,stage TEXT,version TEXT,data BLOB, PRIMARY KEY(job,root,stage))""")
        results = perform(db, job, spec, home, args, parser, run)
    failed = [r for r in results if r["state"] != "ok"]
    report = {
        "schema": 1,
        "command": "batch",
        "status": "partial" if failed else "ok",
        "stages": results,
        "errors": [{"stage": r["stage"], "error": r.get("error", r["state"])} for r in failed],
        "elapsed_seconds": round(time.monotonic() - start, 4),
        "cpu_seconds": round(usage()[0] - cpu, 4),
    }
    if args.redact or spec.get("redact"):
        report["stages"] = [
            {k: r[k] for k in ("stage", "state", "resumed", "attempts") if k in r} for r in results
        ]
        report["errors"] = [{"stage": r["stage"], "error": r["state"]} for r in failed]
    if args.report:
        with os.fdopen(wording.new_file(args.report), "w") as out:
            json.dump(report, out)
            out.flush()
            os.fsync(out.fileno())
    return report
