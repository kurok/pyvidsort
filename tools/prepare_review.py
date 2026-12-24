"""Check two complete local light scans before a private creator review."""

import argparse
import json
import os
import sqlite3
from collections import defaultdict
from contextlib import closing
from fractions import Fraction
from pathlib import Path

from pyvidsort import catalog, duplicates
from pyvidsort.exchange import MAX_FILE
from pyvidsort.library import clip_id
from pyvidsort.resources import WORKER, Budget, BudgetReached, media_job
from tools.benchmark_readonly import within_source
from tools.evaluate_review import require, seconds


def profile(data):
    streams = []
    for stream in data["streams"]:
        kind = stream["codec_type"]
        codec = stream["codec_name"]
        require(codec and kind in ("video", "audio"))
        if kind == "video":
            rate = Fraction(stream["avg_frame_rate"])
            require(rate > 0 and stream["width"] > 0 and stream["height"] > 0)
            streams.append((kind, codec, stream["width"], stream["height"], rate))
        else:
            rate = int(stream["sample_rate"])
            require(rate > 0 and stream["channels"] > 0)
            streams.append((kind, codec, stream["channels"], rate))
    require(data["container"] and any(s[0] == "video" for s in streams))
    return data["container"], tuple(sorted(streams))


def inventory(db, root, profiles, budget):
    clips = {}
    files = []
    for row in db.execute("SELECT * FROM clips WHERE root=? ORDER BY path", (root["name"],)):
        budget.check()
        require(row["generation"] == root["generation"] and not row["failure"])
        require(row["size"] > 0 and not json.loads(row["protections"]))
        data = json.loads(row["metadata"])
        duration = seconds(float(data["duration"]))
        require(duration > 0)
        path = row["path"]
        clips[path] = {
            "id": clip_id(root, path, row["stamp"]),
            "bytes": row["size"],
            "duration": duration,
            "format": profiles.setdefault(profile(data), len(profiles) + 1),
        }
        files.append(
            duplicates.Clip(Path(root["path"]), path, row["stamp"], row["size"], root["name"])
        )
    require(1 <= len(clips) <= 10000)
    return clips, files


def shared_groups(groups, budget):
    # Compare one representative per byte-identical group. Skip sizes unique to a set.
    sizes = defaultdict(list)
    for files, copies in groups:
        for clip in files:
            if clip.path not in copies:
                sizes[clip.size].append(clip)
    shared = 0
    errors = []
    for bucket in sizes.values():
        budget.check()
        if len({c.volume for c in bucket}) == 1:
            continue
        target = bucket[0].volume

        def relevant(clips, target=target):
            return any(c.volume == target for c in clips)

        options = {"cross": True, "relevant": relevant}
        for group in duplicates.candidates(bucket, budget, errors, **options):
            for matched in duplicates.partition(group, budget, errors, **options):
                shared += any(c.volume != target for c in matched)
    require(not errors)
    return shared


def inspect(db, roots, budget):
    result = {"schema": 1, "command": "review-sets"}
    profiles, groups = {}, []
    identities = set()
    for mode, root in zip(("manual", "assisted"), roots):
        clips, files = inventory(db, root, profiles, budget)
        for clip in files:
            identity = tuple(json.loads(clip.stamp)[:2])
            require(identity not in identities)
            identities.add(identity)
        before = budget.metrics()
        report = duplicates.duplicates(db, root["name"], budget, include_ids=True)
        require(report["complete"] and not report["errors"] and not report["excluded"])
        after = budget.metrics()
        metrics = {
            k: round(after[k] - before[k], 4) for k in ("cpu_seconds", "measured_read_bytes")
        }
        exact = {**report, "schema": 1, "command": "duplicates", "status": "ok", "metrics": metrics}
        result[mode] = {"clips": clips, "exact": exact}
        groups.append((files, {path for g in report["groups"] for path in g["copies"]}))
    reads = budget.read_bytes
    result["shared_groups"] = shared_groups(groups, budget)
    result["cross_read_bytes"] = budget.read_bytes - reads
    for files, _ in groups:
        for clip in files:
            budget.check()
            with clip.open():
                pass
    require(all(catalog.online(r) for r in roots))
    budget.check()
    result["metrics"] = budget.metrics()
    return result


def prepare(home, names, output, *, max_bytes=128 << 30, max_seconds=90):
    require(len(names) == 2 and max_bytes > 0 and max_seconds > 0)
    home = home.resolve(strict=True)
    index = home / "catalog.sqlite"
    require(not index.is_symlink() and index.is_file())
    folder = output.parent.resolve(strict=True)
    require(not within_source(Path(__file__).resolve().parents[1], folder))
    target = folder / output.name
    if target.exists() or target.is_symlink():
        raise FileExistsError
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        roots = duplicates.checked_roots(db, names)
        for row in db.execute("SELECT path FROM roots"):
            registered = Path(row["path"])
            require(not folder.is_relative_to(registered))
            if registered.is_dir():
                require(not within_source(registered, folder))
        for root in roots:
            for path in (home, WORKER.parent.resolve(strict=True)):
                require(not within_source(Path(root["path"]), path))
        with media_job():
            report = inspect(db, roots, Budget(home, max_bytes=max_bytes, seconds=max_seconds))
    raw = json.dumps(report, allow_nan=False).encode()
    require(len(raw) <= MAX_FILE)
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(raw)
    return {k: report[k] for k in ("shared_groups", "cross_read_bytes", "metrics")}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("manual", help="volume name for manual scrubbing")
    parser.add_argument("assisted", help="volume name for assisted review")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-bytes", type=int, default=128 << 30)
    parser.add_argument("--max-seconds", type=int, default=90)
    args = parser.parse_args()
    try:
        result = prepare(
            args.work_dir,
            (args.manual, args.assisted),
            args.output,
            max_bytes=args.max_bytes,
            max_seconds=args.max_seconds,
        )
    except (
        BudgetReached,
        OSError,
        sqlite3.Error,
        ArithmeticError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        RuntimeError,
    ):
        raise SystemExit(
            "No complete comparison. Check both fresh light scans, budgets and private output location."
        ) from None
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
