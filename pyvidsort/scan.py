"""Inventory by path and generation, then probe only stale metadata."""

import glob
import json
import os
import re
import shutil
import stat
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from pathlib import Path

from . import catalog, media
from .organize import FORMATS
from .resources import BudgetReached

RAW = {".braw", ".r3d", ".ari", ".arx", ".crm", ".mxf", ".cine", ".mlv", ".dng"}
VIDEO = FORMATS | RAW | {".ts", ".m2v", ".vob", ".insv", ".lrv", ".mts", ".m2t", ".m2ts"}
HOLD_MARKERS = {".keep", ".protect"}
COMPANIONS = HOLD_MARKERS | {
    ".xmp",
    ".xml",
    ".srt",
    ".thm",
    ".wav",
    ".aac",
    ".lrv",
    ".smi",
    ".bim",
    ".cpi",
    ".json",
    ".lock",
    ".tmp",
    ".part",
}
# Folder names that only cameras create. Do not add generic names such as CONTENTS or CLIP.
CARD = {
    "avchd",
    "bdmv",
    "dcim",
    "pana_private",
    "pana_grp",
    "xdroot",
    "bpav",
    "clipinf",
    "m4root",
    "mp_root",
    "xfvc",
}
IGNORE = {
    ".pyvidsort",
    ".pyvidsort-quarantine",
    ".trashes",
    ".trash",
    "$recycle.bin",
    "system volume information",
    ".spotlight-v100",
    ".fseventsd",
}


def split_exclusions(exclusions):
    """Index exact paths once, including glob.escape output from private trials."""
    literals = set()
    patterns = []
    # Keep the typed form too, so a wildcard can match part of a decomposed letter.
    for pattern in dict.fromkeys(f for e in exclusions for f in (e, catalog.name_key(e))):
        if not any(c in pattern for c in "*?["):
            literals.add(pattern)
            continue
        # A character class or wildcard must still go through fnmatchcase.
        path = re.sub(r"\[([*?\[])\]", r"\1", pattern)
        if glob.escape(path) == pattern:
            literals.add(path)
        else:
            patterns.append(pattern)
    return literals, patterns


def inventory(root, device, inode, recursive, exclusions, errors, budget, previews):
    literals, patterns = split_exclusions(exclusions)

    def failed(exc):
        errors.append({"path": str(exc.filename or root), "error": str(exc)})

    def excluded(path):
        if path.name.casefold() in IGNORE:
            return True
        if not literals and not patterns:
            return False
        names = {path.as_posix(), catalog.name_key(path.as_posix())}
        return not names.isdisjoint(literals) or any(
            fnmatchcase(name, pattern) for name in names for pattern in patterns
        )

    # A mount can disappear and return between the two path-based root checks.
    # Bind each descent to the directory we actually selected in its parent.
    expected = {root: (device, inode)}
    for folder, dirs, files, fd in os.fwalk(root, onerror=failed, follow_symlinks=False):
        budget.check()
        folder = Path(folder)
        opened = os.fstat(fd)
        if expected.pop(folder, None) != (opened.st_dev, opened.st_ino):
            raise OSError("Directory identity changed during inventory. Reconnect and rescan.")
        local = folder.relative_to(root)
        if not recursive:
            dirs.clear()
        for d in list(dirs):
            try:
                info = os.stat(d, dir_fd=fd, follow_symlinks=False)
                if (
                    stat.S_ISDIR(info.st_mode)
                    and info.st_dev == device
                    and not excluded(local / d)
                    and not os.path.ismount(folder / d)
                ):
                    expected[folder / d] = (info.st_dev, info.st_ino)
                    continue
            except OSError as exc:
                failed(exc)
            dirs.remove(d)
            budget.skipped += 1
        dirs.sort()
        sidecars = defaultdict(list)
        lrfs = defaultdict(list)
        masters = Counter()
        for name in files:
            p = Path(name)
            if name.startswith("._"):
                continue
            if p.suffix.lower() in (".mp4", ".mov"):
                masters[catalog.side_key(p.stem)] += 1
            if p.suffix.lower() == ".lrf" and not excluded(local / name):
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError as exc:
                    failed(exc)
                    continue
                if stat.S_ISREG(info.st_mode) and info.st_dev == device:
                    lrfs[catalog.side_key(p.stem)].append(
                        {
                            "path": (local / name).as_posix(),
                            "size": info.st_size,
                            "stamp": catalog.stamp(info),
                        }
                    )
                    previews["files"] += 1
                    previews["bytes"] += info.st_size
            if p.suffix.lower() in COMPANIONS:
                for key in catalog.companion_keys(name):
                    sidecars[key].append(name)
        card = any(p.casefold() in CARD for p in folder.parts)
        for name in sorted(files):
            path = local / name
            ext = path.suffix.lower()
            if ext not in VIDEO or name.startswith("._") or excluded(path):
                budget.skipped += 1
                continue
            budget.check()
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError as exc:
                failed(exc)
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_dev != device:
                budget.skipped += 1
                continue
            stem = catalog.side_key(path.stem)
            related = set(sidecars[stem] + sidecars[catalog.side_key(name)])
            related.discard(name)
            reasons = []
            lrf = None
            matches = lrfs.get(stem, [])
            if ext in (".mp4", ".mov") and matches:
                if len(matches) == 1 and masters[stem] == 1:
                    lrf = matches[0]
                    related.update(sidecars[catalog.side_key(Path(lrf["path"]).name)])
                else:
                    reasons.append("ambiguous LRF")
            companions = sorted(related)
            suffixes = {Path(c).suffix.casefold() for c in companions}
            if companions:
                reasons.append("companion")
            if suffixes & HOLD_MARKERS:
                reasons.append("hold marker")
            if suffixes & {".lock", ".tmp", ".part"}:
                reasons.append("possible active recording")
            if card or ext in {".mts", ".m2ts", ".m2t", ".ts", ".vob", ".lrv", ".insv"}:
                reasons.append("camera structure or possible span")
            if ext in RAW:
                reasons.append("camera original")
            if info.st_nlink > 1:
                reasons.append("hard link")
            if info.st_size == 0:
                reasons.append("empty")
            yield path.as_posix(), info, reasons, companions, lrf
    if expected and not errors:
        raise OSError("Inventory ended before all selected folders were visited. Rescan the drive.")


def _details(db, name, generation, staged):
    # Include the observed replacements on an interrupted scan. Offline search
    # still uses the earlier identities from the persistent catalog.
    query = "SELECT * FROM clips WHERE root=? AND generation=?"
    if staged:
        query += " UNION ALL SELECT * FROM temp.replacements"
    return [
        {
            "path": row["path"],
            "size": row["size"],
            "companions": json.loads(row["companions"]),
            "metadata": json.loads(row["metadata"] or "null"),
            "lrf": json.loads(row["lrf"])["path"] if row["lrf"] else None,
            "issue": row["failure"],
        }
        for row in db.execute(query + " ORDER BY path", (name, generation))
    ]


def scan(
    db,
    root,
    name,
    budget,
    *,
    recursive=False,
    exclusions=(),
    include_edits=False,
    profile="inventory",
    threads=1,
    force=False,
    confirm=False,
    expected_root=None,
    details=False,
    progress=lambda message: None,
):
    cleanup = budget.home / "cleanup.sqlite"

    def check_remap(old):
        if cleanup.exists():
            from .quarantine import FINISHED, journal_volume, operations

            records = operations(cleanup, journal_volume(old))
            if any(row["state"] not in FINISHED for row in records):
                raise ValueError(
                    "Recover pending quarantines before changing this volume mapping. "
                    "Use restore --at-root for the same drive, also if only its device number "
                    "changed. Choose a new volume name for another drive."
                )

    generation, device, inode, remap = catalog.begin(
        db, name, root, confirm, force=force, check_remap=check_remap, expected_root=expected_root
    )
    edits = set()
    if cleanup.exists():
        from .quarantine import edit_identities

        candidate = {"name": name, "path": str(root), "device": device, "inode": str(inode)}
        edits = edit_identities(budget.home, candidate)
    folders = Counter()
    errors, warnings, traversal_errors = [], [], []
    protected = {}
    result = {
        "volume": name,
        "root": str(root),
        "profile": profile,
        "folders": folders,
        "errors": errors,
        "warnings": warnings,
        "protected": protected,
        "recording_issues": {},
        "lrf": {"files": 0, "bytes": 0, "paired": 0, "paired_bytes": 0},
        "files": 0,
        "logical_bytes": 0,
        "reused_probes": 0,
        "excluded_edits": 0,
        "excluded_edit_bytes": 0,
        "complete": False,
    }
    probe_key = None
    if profile != "inventory":
        version = media.tool("ffprobe", "-version").partition("\n")[0]
        if version and "fd" in media.tool("ffprobe", "-hide_banner", "-protocols").split():
            probe_key = f"3:{profile}:{threads}:{version}"
        else:
            warnings.append(
                "ffprobe with fd protocol unavailable. Only file statistics were collected."
            )
    replacements = False
    try:
        result["free_bytes"] = shutil.disk_usage(root).free
        pending = []
        for path, info, reasons, companions, lrf in inventory(
            root, device, inode, recursive, exclusions, traversal_errors, budget, result["lrf"]
        ):
            if edits and (path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) in edits:
                if not include_edits:
                    budget.skipped += 1
                    result["excluded_edits"] += 1
                    result["excluded_edit_bytes"] += info.st_size
                    continue
                reasons.append("generated review edit")
            if lrf:
                result["lrf"]["paired"] += 1
                result["lrf"]["paired_bytes"] += lrf["size"]
            stamp = catalog.stamp(info)
            prev = db.execute(
                "SELECT * FROM clips WHERE root=? AND path=?", (name, path)
            ).fetchone()
            failure = "Empty" if not info.st_size else None
            key = metadata = None
            coarse = catalog.coarse_stamp(stamp)
            unchanged = prev and prev["stamp"] == stamp
            table = "clips"
            if remap or (prev and not unchanged):
                # A different root changes every clip ID. No candidate row can
                # be checkpointed under the previous mapping, even at a new path.
                if not replacements:
                    db.execute("CREATE TEMP TABLE replacements AS SELECT * FROM clips WHERE 0")
                    replacements = True
                    db.execute("CREATE UNIQUE INDEX temp.by_path ON replacements(path)")
                table = "temp.replacements"
            if prev and (not unchanged or coarse or (lrf and catalog.coarse_stamp(lrf["stamp"]))):
                db.execute("DELETE FROM signatures WHERE root=? AND path=?", (name, path))
            if unchanged and not (force or coarse):
                key, metadata = prev["probe_key"], prev["metadata"]
                if not probe_key or key == probe_key:
                    failure = prev["failure"] or failure
                if key == probe_key and key and not metadata:
                    reasons.append("probe failed or changed")
                    errors.append(
                        {
                            "path": path,
                            "error": failure or "Unsupported video",
                            "cached": True,
                        }
                    )
            if (
                unchanged
                and (not probe_key or key != probe_key)
                and "probe failed or changed" in json.loads(prev["protections"])
            ):
                failure = prev["failure"] or failure
                reasons.append("probe failed or changed")
            if failure:
                result["recording_issues"][path] = failure
            if reasons:
                protected[path] = reasons
            if probe_key and info.st_size and "possible active recording" not in reasons:
                if key == probe_key:
                    result["reused_probes"] += 1
                else:
                    pending.append((path, stamp, info.st_size, table))
            db.execute(
                f"INSERT OR REPLACE INTO {table} VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    name,
                    path,
                    generation,
                    info.st_size,
                    stamp,
                    json.dumps(reasons),
                    json.dumps(companions),
                    key,
                    metadata,
                    json.dumps(lrf) if lrf else None,
                    failure,
                ),
            )
            result["files"] += 1
            result["logical_bytes"] += info.st_size
            folders[str(Path(path).parent)] += info.st_size
            if result["files"] % 200 == 0:
                db.commit()
                progress(f"Inventoried {result['files']} videos")
        inventory_complete = not traversal_errors
        result["planned_probes"] = len(pending)
        result["planned_probe_bytes"] = sum(x[2] for x in pending)
        db.commit()
        if pending:
            progress(f"{len(pending)} probes planned ({result['planned_probe_bytes']} input bytes)")
        for done, (path, stamp, _, table) in enumerate(pending, 1):
            reasons = protected.get(path, [])
            key = metadata = failure = None
            # Exit the checked handle normally even after a decoder error so
            # a missing or changed source takes precedence over a bad clip.
            problem = None
            try:
                with media.open_checked(root, path, stamp) as f:
                    try:
                        metadata = json.dumps(media.probe(f, profile, threads, budget))
                    except (media.UnsupportedMedia, media.ProbeTimeout, ValueError) as exc:
                        problem = exc
            except media.Unreadable:
                problem = "Permission denied. Check the file's access rights and rescan."
            if problem is None:
                key = probe_key
                if "probe failed or changed" in reasons:
                    reasons.remove("probe failed or changed")
                    result["recording_issues"].pop(path, None)
                    if not reasons:
                        protected.pop(path, None)
            else:
                if isinstance(problem, media.UnsupportedMedia):
                    key = probe_key
                failure = str(problem)
                result["recording_issues"][path] = failure
                if "probe failed or changed" not in reasons:
                    reasons.append("probe failed or changed")
                protected[path] = reasons
                errors.append({"path": path, "error": failure})
            db.execute(
                f"UPDATE {table} SET probe_key=?, metadata=?, failure=?, protections=? "
                "WHERE root=? AND path=?",
                (key, metadata, failure, json.dumps(reasons), name, path),
            )
            if done % 25 == 0:
                db.commit()
                progress(f"Probed {done} videos")
        if catalog.identity(root) != (device, inode):
            raise OSError("Drive identity changed during scan")
        if inventory_complete:
            # Publish replacements and prune in the same transaction as completion.
            with db:
                if replacements:
                    db.execute("INSERT OR REPLACE INTO clips SELECT * FROM temp.replacements")
                db.execute(
                    "DELETE FROM signatures WHERE root=? AND path NOT IN "
                    "(SELECT path FROM clips WHERE root=? AND generation=?)",
                    (name, name, generation),
                )
                db.execute("DELETE FROM clips WHERE root=? AND generation<>?", (name, generation))
                db.execute(
                    "UPDATE roots SET path=?, device=?, inode=?, complete=1 WHERE name=?",
                    (str(root), device, str(inode), name),
                )
            result["complete"] = True
    except (BudgetReached, OSError) as exc:
        errors.append({"path": str(root), "error": str(exc)})
    finally:
        errors.extend(traversal_errors)
        try:
            db.commit()
            if details:
                result["clips"] = _details(
                    db, name, generation, replacements and not result["complete"]
                )
        finally:
            if replacements:
                db.execute("DROP TABLE IF EXISTS temp.replacements")
    return result
