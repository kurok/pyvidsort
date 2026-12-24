"""Read-only exact duplicate reports. Fingerprints only narrow the search."""

import hashlib
import json
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import catalog, media
from .library import clip_id, held_paths
from .resources import BudgetReached

EDGE = 32 * 1024
BLOCK = 1024 * 1024


@dataclass(frozen=True)
class Clip:
    root: Path
    path: str
    stamp: str
    size: int
    volume: str = ""

    def label(self, cross_volume):
        return f"[{self.volume}] {self.path}" if cross_volume else self.path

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


@contextmanager
def naming(clip):
    """Note which clip of a pair failed. An error passes both open files."""
    try:
        yield
    except OSError as exc:
        if not hasattr(exc, "clip"):
            exc.clip = clip
        raise


def identical(a, b, budget):
    with naming(a), a.open() as left, naming(b), b.open() as right:
        remaining = a.size
        while remaining:
            size = min(remaining, BLOCK)
            with naming(a):
                chunk = read(left, size, budget)
            if chunk != read(right, size, budget):
                return False
            remaining -= size
    return True


def candidates(clips, budget, errors, full=False, *, target=None):
    buckets = defaultdict(list)
    for clip in clips:
        try:
            buckets[signature(clip, budget, full)].append(clip)
        except OSError as exc:
            errors.append({"path": clip.label(target is not None), "error": str(exc)})
    for group in buckets.values():
        if target is not None and not any(c.volume == target for c in group):
            continue
        if len(group) > 8 and not full and group[0].size > 2 * EDGE:
            yield from candidates(group, budget, errors, full=True, target=target)
        elif len(group) > 1:
            yield group


def partition(group, budget, errors, *, target=None):
    """Split small edge collisions using direct comparisons, without hashing whole videos.

    A clip that fails is reported and left out. The others still need a full comparison.
    """
    remaining = group
    failed = set()
    while len(remaining) >= 2:
        first, *rest = remaining
        # Target rows come first. Stop when only off-volume candidates remain.
        if target is not None and first.volume != target:
            break
        matches = [first]
        others = []
        for clip in rest:
            try:
                same = identical(first, clip, budget)
            except OSError as exc:
                errors.append({"path": exc.clip.label(target is not None), "error": str(exc)})
                failed.add(exc.clip)
                # A lost drive fails on open. A pause or a time limit must still work.
                budget.check()
                if exc.clip is first:
                    # Nothing can rest on a clip that failed. Compare the others again.
                    others = [c for c in rest if c not in failed]
                    matches = []
                    break
            else:
                (matches if same else others).append(clip)
        remaining = others
        if len(matches) > 1:
            yield matches


def report_group(group, preferred, *, target=None, keeper_volumes=()):
    def priority(clip):
        rank = (
            keeper_volumes.index(clip.volume)
            if clip.volume in keeper_volumes
            else len(keeper_volumes)
        )
        return (rank, catalog.match_rank(clip.path, preferred), clip.path)

    keeper, *others = sorted(group, key=priority)
    copies = [c.path for c in others if target is None or c.volume == target]
    reason = "first path alphabetically" if priority(keeper)[1] == 2 else "preferred path"
    extra = {}
    if target is None:
        membership = [keeper.path, *copies]
    else:
        membership = [target, [(c.volume, c.path) for c in [keeper, *others]]]
        extra["keeper_volume"] = keeper.volume
        extra["retained"] = [
            {"volume": c.volume, "path": c.path} for c in others if c.volume != target
        ]
        if keeper.volume != target:
            reason = "preferred volume, " + reason
    return {
        "group_id": hashlib.sha256(json.dumps(membership).encode()).hexdigest()[:16],
        "verification": "full byte comparison",
        "keeper": keeper.path,
        "reason": reason,
        "copies": copies,
        "size": keeper.size,
        "logical_potential_bytes": keeper.size * len(copies),
        **extra,
    }


def checked_roots(db, names):
    roots = []
    for name in names:
        row = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
        if not row or not row["complete"] or not catalog.online(row):
            raise ValueError(
                f"Unknown, incomplete or offline volume {name!r}. Rescan it before comparing."
            )
        path = Path(row["path"])
        for root in roots:
            other = Path(root["path"])
            same = (row["device"], row["inode"]) == (root["device"], root["inode"])
            if same or catalog.inside(path, other) or catalog.inside(other, path):
                raise ValueError(
                    "Choose distinct, non-overlapping scan roots for exact comparison."
                )
        roots.append(row)
    return roots


def collect(db, root, budget, backups, excluded, sizes, identities, *, peer):
    name = root["name"]
    directory = Path(root["path"])
    holds = {catalog.name_key(path) for path in held_paths(budget.home, name)}
    twice = catalog.other_paths(catalog.listed_twice(db, root))
    for row in db.execute(
        "SELECT * FROM clips WHERE root=? AND generation=? ORDER BY path",
        (name, root["generation"]),
    ):
        path = row["path"]
        reasons = catalog.saved_protections(row["protections"])
        if catalog.name_key(path) in holds:
            reasons.append("creator hold")
        if catalog.matches(path, backups):
            reasons.append("retained backup")
        if path in twice and twice[path] not in reasons:
            reasons.append(twice[path])
        if reasons:
            excluded[path] = reasons
            budget.skipped += 1
        elif peer and row["size"] not in sizes:
            budget.skipped += 1
        else:
            state = catalog.saved_stamp(row["stamp"])
            # A clip with a damaged stamp is reported when it is opened.
            if identities is not None and state:
                identity = tuple(state[:2])
                if identity in identities:
                    raise ValueError("Aliased file in comparison. Choose independent scan roots.")
                identities.add(identity)
            sizes[row["size"]].append(Clip(directory, path, row["stamp"], row["size"], name))


def duplicates(
    db,
    name,
    budget,
    *,
    prefer=(),
    backups=(),
    keeper_volumes=(),
    include_ids=False,
    progress=lambda message: None,
):
    roots = checked_roots(db, [name, *keeper_volumes])
    groups, errors, excluded = [], [], {}
    matched = []
    result = {
        "volume": name,
        "groups": groups,
        "errors": errors,
        "excluded": excluded,
        "allocation": "Logical estimate only. Shared or compressed storage may free less.",
        "complete": False,
    }
    sizes = defaultdict(list)
    target = name if keeper_volumes else None
    identities = set() if keeper_volumes else None
    collect(db, roots[0], budget, backups, excluded, sizes, identities, peer=False)
    if keeper_volumes:
        result["keeper_volumes"] = list(keeper_volumes)
        result["keeper_excluded"] = {}
        for root in roots[1:]:
            peer_excluded = result["keeper_excluded"][root["name"]] = {}
            collect(db, root, budget, backups, peer_excluded, sizes, identities, peer=True)
    try:
        for size in sorted(sizes, reverse=True):
            clips = sizes[size]
            if len(clips) < 2:
                budget.skipped += 1
                continue
            progress(f"Checking {len(clips)} candidates of {size} bytes")
            for group in candidates(clips, budget, errors, target=target):
                matched.extend(partition(group, budget, errors, target=target))
    except BudgetReached as exc:
        errors.append({"error": str(exc)})
    # A keeper can disappear while a later size bucket is being read.
    for group in matched:
        try:
            for clip in group:
                with clip.open():
                    pass
        except OSError as exc:
            errors.append({"path": clip.label(target is not None), "error": str(exc)})
            continue
        entry = report_group(group, prefer, target=target, keeper_volumes=keeper_volumes)
        if include_ids and target is None:
            # Let a private trial match exact members to decision export versions.
            entry["member_ids"] = {
                clip.path: clip_id(roots[0], clip.path, clip.stamp) for clip in group
            }
        groups.append(entry)
    for root in roots:
        if not catalog.online(root):
            groups.clear()
            errors.append(
                {"error": f"Volume {root['name']!r} disconnected. Rescan before comparing."}
            )
    result["complete"] = not errors
    result["logical_potential_bytes"] = sum(g["logical_potential_bytes"] for g in groups)
    return result
