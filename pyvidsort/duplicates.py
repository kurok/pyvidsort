"""Read-only exact duplicate reports. Fingerprints only narrow the search."""

import hashlib
import json
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import catalog, media
from .library import DAMAGED, clip_id, damaged_paths, held_paths
from .resources import BudgetReached

EDGE = 32 * 1024
BLOCK = 1024 * 1024
# The content is not final, not known or, with --backup, left out on request. Damaged labels hide
# what a person decided, so the clip never counts as a copy.
UNCOMPARED = ("empty", "possible active recording", "retained backup", catalog.DAMAGED, DAMAGED)
SAME_FILE = "same file under another path"
# Increase it if the same clips can lead to another report. A batch job repeats older results.
COMPARISON_VERSION = 2
# Why the report cannot say whether a clip has a copy.
UNREAD, STOPPED = "could not be read", "the comparison stopped"
# Each reason to exclude a clip. A report without names shows no other text.
REASONS = (
    *UNCOMPARED,
    SAME_FILE,
    "ambiguous LRF",
    "camera original",
    "camera structure or possible span",
    "companion",
    "creator hold",
    "generated review edit",
    "hard link",
    "hold marker",
    "probe failed or changed",
)


@dataclass(frozen=True)
class Clip:
    root: Path
    path: str
    stamp: str
    size: int
    volume: str = ""

    @property
    def place(self):
        """The device and file number. Two paths with the same place are one file."""
        state = catalog.saved_stamp(self.stamp)
        return tuple(state[:2]) if state else None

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


def candidates(clips, budget, errors, full=False, *, cross=False, relevant=bool):
    buckets = defaultdict(list)
    for clip in clips:
        try:
            buckets[signature(clip, budget, full)].append(clip)
        except OSError as exc:
            errors.append({"path": clip.label(cross), "error": str(exc)})
    for group in buckets.values():
        if not relevant(group):
            continue
        if len(group) > 8 and not full and group[0].size > 2 * EDGE:
            yield from candidates(group, budget, errors, True, cross=cross, relevant=relevant)
        elif len(group) > 1:
            yield group


def partition(group, budget, errors, *, cross=False, relevant=bool, compared=lambda a, b: False):
    """Split small edge collisions using direct comparisons, without hashing whole videos.

    A clip that fails is reported and left out. The others still need a full comparison.
    Clips that matter come first. Stop when the remaining ones cannot give a relevant group.
    Two clips that were compared before are different.
    """
    remaining = group
    failed = set()
    while len(remaining) >= 2 and relevant(remaining):
        first, *rest = remaining
        matches = [first]
        others = []
        for clip in rest:
            if compared(first, clip):
                others.append(clip)
                continue
            try:
                same = identical(first, clip, budget)
            except OSError as exc:
                errors.append({"path": exc.clip.label(cross), "error": str(exc)})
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


def hold_check(directory, held):
    """Return a function that says whether a held path leads to the file at a listed path.

    A drive that ignores case finds a renamed file under its earlier name too. In doubt it does.
    """
    forms = defaultdict(list)
    for path in held:
        forms[catalog.side_key(path)].append(path)

    def is_held(path):
        same = forms.get(catalog.side_key(path), ())
        return any(catalog.same_place(directory, path, other) for other in same)

    return is_held


def collect(db, root, budget, backups, excluded, sizes, identities, *, peer):
    name = root["name"]
    directory = Path(root["path"])
    is_held = hold_check(directory, held_paths(budget.home, name))
    is_damaged = hold_check(directory, damaged_paths(budget.home, name))
    twice = catalog.other_paths(catalog.listed_twice(db, root))
    for row in db.execute(
        "SELECT * FROM clips WHERE root=? AND generation=? ORDER BY path",
        (name, root["generation"]),
    ):
        path = row["path"]
        reasons = catalog.saved_protections(row["protections"])
        if is_held(path):
            reasons.append("creator hold")
        if is_damaged(path):
            reasons.append(DAMAGED)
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


def not_final(reasons):
    """Return the reason why the content of a clip is not compared, if there is one."""
    return next((reason for reason in reasons if reason in UNCOMPARED), None)


def count_reasons(excluded):
    """Count the clips for each reason, without names. A clip can have several reasons."""
    return dict(
        Counter(
            SAME_FILE if reason.startswith("same file as ") else reason
            for reasons in excluded.values()
            for reason in dict.fromkeys(reasons)
        ).most_common()
    )


def still_there(group, errors, *, cross):
    """Check a group again. A file can disappear while a later size bucket is being read."""
    try:
        for clip in group:
            with clip.open():
                pass
    except OSError as exc:
        errors.append({"path": clip.label(cross), "error": str(exc)})
        return False
    return True


def finish(result, roots):
    """Discard every match if a volume is gone, then add up the rest. Say if all are there."""
    lost = [root for root in roots if not catalog.online(root)]
    if lost:
        result["groups"].clear()
        for root in lost:
            text = f"Volume {root['name']!r} disconnected. Rescan before comparing."
            if {"error": text} not in result["errors"]:
                result["errors"].append({"error": text})
    result["complete"] = not result["errors"]
    result["logical_potential_bytes"] = sum(g["logical_potential_bytes"] for g in result["groups"])
    return not lost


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
        "comparison_version": COMPARISON_VERSION,
        "groups": groups,
        "errors": errors,
        "excluded": excluded,
        "allocation": "Logical estimate only. Shared or compressed storage may free less.",
        "complete": False,
    }
    sizes = defaultdict(list)
    target = name if keeper_volumes else None
    cross = target is not None
    identities = set() if cross else None
    # The target is collected first, so its clips lead every group.
    options = {
        "cross": cross,
        "relevant": lambda clips: not cross or any(c.volume == target for c in clips),
    }
    collect(db, roots[0], budget, backups, excluded, sizes, identities, peer=False)
    result["exclusions"] = count_reasons(excluded)
    if keeper_volumes:
        result["keeper_volumes"] = list(keeper_volumes)
        result["keeper_excluded"] = {}
        for root in roots[1:]:
            peer_excluded = result["keeper_excluded"][root["name"]] = {}
            collect(db, root, budget, backups, peer_excluded, sizes, identities, peer=True)
        result["keeper_exclusions"] = {
            peer: count_reasons(paths) for peer, paths in result["keeper_excluded"].items()
        }
    try:
        for size in sorted(sizes, reverse=True):
            clips = sizes[size]
            if len(clips) < 2:
                budget.skipped += 1
                continue
            progress(f"Checking {len(clips)} candidates of {size} bytes")
            for group in candidates(clips, budget, errors, **options):
                matched.extend(partition(group, budget, errors, **options))
    except BudgetReached as exc:
        errors.append({"error": str(exc)})
    for group in matched:
        if not still_there(group, errors, cross=cross):
            continue
        entry = report_group(group, prefer, target=target, keeper_volumes=keeper_volumes)
        if include_ids and target is None:
            # Let a private trial match exact members to decision export versions.
            entry["member_ids"] = {
                clip.path: clip_id(roots[0], clip.path, clip.stamp) for clip in group
            }
        groups.append(entry)
    finish(result, roots)
    return result


class File:
    """One file with an equal size to others: its paths in the list, or a verified group."""

    def __init__(self, paths, reasons, target):
        self.paths = paths
        excluded = [(clip.volume, clip.path) in reasons for clip in paths]
        self.excluded, self.included = any(excluded), not all(excluded)
        self.on_target = any(clip.volume == target for clip in paths)


def describe_copies(match, reasons, groups, *, peers, prefer):
    """Describe identical files. The first one is the copy to keep.

    A volume that the person chose for the copies to keep comes first, then excluded clips, and of
    these the ones with a hold.
    """
    cross = bool(peers)

    def order(clip):
        volume = peers.index(clip.volume) if clip.volume in peers else len(peers)
        found = reasons.get((clip.volume, clip.path))
        rank = catalog.match_rank(clip.path, prefer)
        return volume, found is None, "creator hold" not in (found or ()), rank, clip.path

    entry = {"verification": "full byte comparison", "size": match[0].size}
    entry.update(excluded=[], identical=[])
    places = {}
    for clip in sorted(match, key=order):
        key = (clip.volume, clip.path)
        item = {"volume": clip.volume} if cross else {}
        item["path"] = clip.path
        if key in reasons:
            item["reasons"] = list(reasons[key])
        if key in groups:
            entry["group_id"] = groups[key]
        if places.setdefault(clip.place, clip) is not clip:
            item["same_file_as"] = places[clip.place].label(cross)
        entry["excluded" if key in reasons else "identical"].append(item)
    return entry


def check_copies(db, budget, report, *, excluded=True, prefer=(), progress=lambda message: None):
    """Say which clips have an identical copy, and compare the excluded clips for this too.

    The check covers the excluded clips, because the groups show the other ones. With other volumes
    it covers each clip of the target, because a person can want to know what is only there.

    This only explains the report. It adds no group and counts no bytes, so it can neither
    propose a protected clip nor permit a cleanup. It reads only files with the size of an excluded
    clip, after the normal comparison and within the same limits. Without excluded it reads none.
    It ends a group if one of its files changed in the meantime.
    """
    target, errors = report["volume"], report["errors"]
    peers = report.get("keeper_volumes", [])
    cross = bool(peers)
    if not excluded and not cross:
        return
    roots = [
        db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
        for name in (target, *peers)
    ]
    reasons = {(target, path): found for path, found in report["excluded"].items()}
    for name, paths in report.get("keeper_excluded", {}).items():
        reasons.update({(name, path): found for path, found in paths.items()})
    groups = {}
    for group in report["groups"]:
        others = [(clip["volume"], clip["path"]) for clip in group.get("retained", ())]
        others += [(target, path) for path in group["copies"]]
        for key in [(group.get("keeper_volume", target), group["keeper"]), *others]:
            groups[key] = group["group_id"]
    sizes = defaultdict(list)
    verified = defaultdict(list)
    for root in roots:
        for row in db.execute(
            "SELECT path,size,stamp FROM clips WHERE root=? AND generation=? ORDER BY path",
            (root["name"], root["generation"]),
        ):
            clip = Clip(Path(root["path"]), row["path"], row["stamp"], row["size"], root["name"])
            sizes[clip.size].append(clip)
            if (clip.volume, clip.path) in groups:
                verified[groups[clip.volume, clip.path]].append(clip)
    failed = {error.get("path") for error in errors}
    # An error without a path ended the whole comparison, for example at a limit.
    stopped = ended = None in failed
    matched, unsure = [], {}

    def compare(files):
        """Yield the files that are equal to an excluded one. Included ones were compared before."""

        def order(clip):
            # The first clips are compared with all others.
            return not files[clip].on_target, not files[clip].excluded, clip.volume, clip.path

        def relevant(clips):
            found = [files[clip] for clip in clips]
            return any(file.on_target for file in found) and any(file.excluded for file in found)

        def compared(a, b):
            return files[a].included and files[b].included

        clips = sorted(files, key=order)
        if len(clips) < 2 or not relevant(clips):
            return
        progress(f"Checking {len(clips)} candidates of {clips[0].size} bytes, also excluded clips")
        options = {"cross": cross, "relevant": relevant}
        for group in candidates(clips, budget, errors, **options):
            for match in partition(group, budget, errors, compared=compared, **options):
                yield [path for clip in match for path in files[clip].paths]

    for size in sorted(sizes, reverse=True):
        clips = sizes[size]
        held = any((clip.volume, clip.path) in reasons for clip in clips)
        if len(clips) < 2 or not (cross or held):
            continue
        units, places, skipped = {}, {}, {}
        # One file stands for its verified group. Two paths of one file are no copies.
        for clip in sorted(clips, key=lambda clip: (clip.volume, clip.path) not in groups):
            key = (clip.volume, clip.path)
            own = reasons.get(key, ())
            if cause := not_final(own):
                skipped[clip] = cause
            elif clip.place is None or clip.label(cross) in failed:
                skipped[clip] = UNREAD
            elif own and not excluded:
                skipped[clip] = "left out by --skip-excluded"
            else:
                unit = places.setdefault(clip.place, groups.get(key, clip.place))
                units.setdefault(unit, []).append(clip)
        known = len(errors)
        if held and excluded and not stopped:
            try:
                files = {unit[0]: File(unit, reasons, target) for unit in units.values()}
                # At a limit, the matches before it stay.
                matched.extend(compare(files))
            except BudgetReached as exc:
                stopped = True
                text = str(exc).rstrip(".")
                errors.append({"error": f"{text}. Some excluded clips were not compared."})
        failed.update(error["path"] for error in errors[known:] if "path" in error)
        # One path can stand for other paths of its file or for a group, on each volume. So a
        # failed one leaves open how these compare with the rest.
        broken = {clip: UNREAD for clip in clips if clip.label(cross) in failed}
        skipped.update(broken)
        others = [clip for clip in clips if not cross or clip.volume != target]
        for clip in clips:
            # Files of another size are different, so a clip without others has no copy.
            if clip.volume != target or not others:
                continue
            if clip in skipped:
                unsure[clip.path] = skipped[clip]
            elif stopped if held else ended:
                unsure[clip.path] = STOPPED
            elif broken or any(other in skipped for other in others):
                unsure[clip.path] = "a file of the same size was not compared"
    # Nothing reads content from here on. Open each listed clip again, because the comparison can
    # take hours, and a file can change or disappear long after it was read.
    on_target = [clip for clips in sizes.values() for clip in clips if clip.volume == target]
    on_target.sort(key=lambda clip: clip.path)
    matches = [*verified.values(), *matched]
    paired = dict.fromkeys(clip for match in matches for clip in match)
    missing = []
    for clip in on_target:
        own = reasons.get((target, clip.path), ())
        if clip in paired or not cross and not own:
            continue
        if cause := not_final(own):
            unsure[clip.path] = cause
        elif clip.label(cross) in failed:
            unsure[clip.path] = UNREAD
        elif clip.path not in unsure:
            missing.append(clip)
    for index, clip in enumerate(missing):
        try:
            budget.check()
        except BudgetReached as exc:
            unsure.update({clip.path: STOPPED for clip in missing[index:]})
            if not stopped:
                errors.append({"error": str(exc)})
            break
        if not still_there([clip], errors, cross=cross):
            unsure[clip.path] = UNREAD
            if not catalog.online(roots[0]):
                break
    # A false copy can cost a recording, so this check comes last.
    good = set()
    for clip in paired:
        if clip.label(cross) in failed:
            continue
        if still_there([clip], errors, cross=cross):
            good.add(clip)
        elif not all(map(catalog.online, roots)):
            break
    found = set()
    for match in matches:
        # A match has different files. Another volume can still have a second path of the same file.
        others = [clip for clip in match if not cross or clip.volume != target]
        places = {clip.place for clip in others}
        left = {clip.place for clip in others if clip in good}
        for clip in match:
            if clip.volume != target:
                continue
            if clip not in good:
                unsure[clip.path] = UNREAD
            elif left - {clip.place}:
                found.add(clip.path)
            elif places - {clip.place}:
                unsure[clip.path] = "its copy could not be read"
    lost = {name for name, match in verified.items() if not good.issuperset(match)}
    report["groups"][:] = [group for group in report["groups"] if group["group_id"] not in lost]
    copies = [match for match in matched if good.issuperset(match)]
    names = [clip.path for clip in on_target if cross or clip.path in report["excluded"]]
    if not finish(report, roots):
        copies, found = [], set()
        unsure = dict.fromkeys(names, "a volume disconnected")
    if excluded:
        report["excluded_copies"] = [
            describe_copies(match, reasons, groups, peers=peers, prefer=prefer) for match in copies
        ]
    report["keeper_check" if cross else "excluded_check"] = {
        "with_copy": [path for path in names if path in found],
        "without_copy": [path for path in names if path not in found and path not in unsure],
        "not_compared": {
            path: unsure[path] for path in names if path not in found and path in unsure
        },
    }
