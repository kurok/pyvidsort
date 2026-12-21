"""Read-only exact duplicate reports. Fingerprints only narrow the search."""

import hashlib
import json
import time
from collections import defaultdict
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from . import catalog, media
from .library import held_paths
from .resources import BudgetReached

EDGE = 32 * 1024
BLOCK = 1024 * 1024


@dataclass(frozen=True)
class Clip:
    root: Path
    path: str
    stamp: str
    size: int

    def open(self):
        return media.open_checked(self.root, self.path, self.stamp)


def read(f, length, budget):
    budget.check(length)
    started = time.monotonic()
    data = f.read(length)
    budget.read_bytes += len(data)
    if len(data) != length:
        raise OSError("Short read")
    budget.throttle(started)
    return data


def signature(clip, budget, full=False):
    digest = hashlib.sha256()
    with clip.open() as f:
        if full or clip.size <= 2 * EDGE:
            remaining = clip.size
            while remaining:
                chunk = read(f, min(remaining, BLOCK), budget)
                digest.update(chunk)
                remaining -= len(chunk)
        else:
            digest.update(read(f, EDGE, budget))
            f.seek(-EDGE, 2)
            digest.update(read(f, EDGE, budget))
    return digest.digest()


def identical(a, b, budget):
    with a.open() as left, b.open() as right:
        remaining = a.size
        while remaining:
            size = min(remaining, BLOCK)
            if read(left, size, budget) != read(right, size, budget):
                return False
            remaining -= size
    return True


def candidates(clips, budget, errors, full=False):
    buckets = defaultdict(list)
    for clip in clips:
        try:
            buckets[signature(clip, budget, full)].append(clip)
        except OSError as exc:
            errors.append({"path": clip.path, "error": str(exc)})
    for group in buckets.values():
        if len(group) > 8 and not full and group[0].size > 2 * EDGE:
            yield from candidates(group, budget, errors, full=True)
        elif len(group) > 1:
            yield group


def partition(group, budget):
    """Split small edge collisions using direct comparisons, without hashing whole videos."""
    remaining = group
    while len(remaining) >= 2:
        first, *rest = remaining
        matches = [first]
        remaining = []
        for clip in rest:
            if identical(first, clip, budget):
                matches.append(clip)
            else:
                remaining.append(clip)
        if len(matches) > 1:
            for match in matches:
                with match.open():
                    pass  # revalidate earlier matches before counting the group
            yield matches


def report_group(group, preferred):
    def priority(clip):
        return (not any(fnmatchcase(clip.path, pattern) for pattern in preferred), clip.path)

    ordered = sorted(group, key=priority)
    keeper = ordered[0]
    paths = [c.path for c in ordered]
    return {
        "group_id": hashlib.sha256(json.dumps(paths).encode()).hexdigest()[:16],
        "verification": "full byte comparison",
        "keeper": keeper.path,
        "reason": "preferred path" if not priority(keeper)[0] else "first path alphabetically",
        "copies": paths[1:],
        "size": keeper.size,
        "logical_potential_bytes": keeper.size * (len(group) - 1),
    }


def duplicates(db, name, budget, *, prefer=(), backups=(), progress=lambda message: None):
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    if not root or not root["complete"] or not catalog.online(root):
        raise ValueError("Unknown, incomplete or offline volume. Rescan it before comparing.")
    groups, errors, excluded = [], [], {}
    result = {
        "volume": name,
        "groups": groups,
        "errors": errors,
        "excluded": excluded,
        "allocation": "Logical estimate only. Shared or compressed storage may free less.",
        "complete": False,
    }
    directory = Path(root["path"])
    holds = held_paths(budget.home, name)
    sizes = defaultdict(list)
    for row in db.execute(
        "SELECT * FROM clips WHERE root=? AND generation=? ORDER BY path",
        (name, root["generation"]),
    ):
        path = row["path"]
        reasons = json.loads(row["protections"])
        if path in holds:
            reasons.append("creator hold")
        if any(fnmatchcase(path, pattern) for pattern in backups):
            reasons.append("retained backup")
        if reasons:
            excluded[path] = reasons
            budget.skipped += 1
        else:
            sizes[row["size"]].append(Clip(directory, path, row["stamp"], row["size"]))
    try:
        for size in sorted(sizes, reverse=True):
            clips = sizes[size]
            if len(clips) < 2:
                budget.skipped += 1
                continue
            progress(f"Checking {len(clips)} candidates of {size} bytes")
            for group in candidates(clips, budget, errors):
                try:
                    for matches in partition(group, budget):
                        groups.append(report_group(matches, prefer))
                except OSError as exc:
                    errors.append({"path": [c.path for c in group], "error": str(exc)})
        result["complete"] = not errors
    except BudgetReached as exc:
        errors.append({"error": str(exc)})
    if not catalog.online(root):
        groups.clear()
        errors.append({"error": "Volume disconnected. Rescan before comparing."})
        result["complete"] = False
    result["logical_potential_bytes"] = sum(g["logical_potential_bytes"] for g in groups)
    return result
