"""Inventory by path and generation, then probe only stale metadata."""

import glob
import json
import math
import os
import re
import shutil
import sqlite3
import stat
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from pathlib import Path

from . import (
    catalog,
    failures,
    incomplete,
    label_file,
    library,
    marks,
    media,
    needs,
    versions,
    wording,
)
from .commands import history, place
from .organize import FORMATS, is_helper
from .resources import BudgetReached
from .review import Blocked

RAW = {".braw", ".r3d", ".ari", ".arx", ".crm", ".mxf", ".cine", ".mlv", ".dng"}
VIDEO = FORMATS | RAW | {".ts", ".m2v", ".vob", ".insv", ".lrv", ".mts", ".m2t", ".m2ts"}
HOLD_MARKERS = {".keep", ".protect"}
# The only list of companion types. Archives, quarantine and purge use it too.
COMPANIONS = {*HOLD_MARKERS, *catalog.SONY} | {
    ".xmp",
    ".srt",
    ".thm",
    ".wav",
    ".aac",
    ".lrv",
    ".smi",
    ".cpi",
    ".json",
    ".lock",
    ".tmp",
    ".part",
}
# These files carry data of a recording. The other companions only mark a state.
SIDECARS = COMPANIONS - HOLD_MARKERS - {".lock", ".tmp", ".part"} | {".lrf"}
# In a Sony name, this follows the clip name, before the words for a copy: C0001M01 Kopie.XML.
# An XMP file can have the same name. A sound file such as Room12.wav is something else.
# Only a PPN file has the letter I, so that mini12.xml is not a part of min.mp4.
TAG = re.compile(r"(?<=.)[imr][0-9]{2}(?![a-z0-9])")
TAGGED = {**dict.fromkeys((*catalog.SONY, ".xmp"), "mr"), ".ppn": "imr"}
# Copies end in English words or, in every language, in a number.
ENDING = re.compile(r"(?:(?: -)? copy| [0-9]+| \([0-9]+\))*$")
# The next word of a title: "Harbour music" does not belong to "Harbour 2".
WORD = re.compile(r"\s[^\W\d]")
# tags export --adjacent writes clip.mp4.pyvidsort.json. A .csv file is never a sidecar here.
EXPORTED = re.compile(r"\.pyvidsort\.(?:json|xmp)$")
# A message names this many files. JSON reports list all of them.
LISTED = 5
# Folder names from the layouts of camera cards and discs. Programs that make Blu-ray discs also
# create BDMV and CLIPINF. Do not add generic names such as CONTENTS or CLIP.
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
# Why a listed clip can be missing from the next complete scan. Each text must be true for
# every way to get there. A clip that is not found can have more causes than the scan sees.
UNLISTED = {
    "gone": "not found under the listed name, for example after a deletion, move, rename or "
    "quarantine.",
    "renamed": "probably listed under another name, folder or spelling. Labels, choices and "
    "holds stay with the old path. Play the clip to check it, then mark it again.",
    "changed_root": "not found under the listed name in the folder that --confirm-root accepted. "
    "The earlier folder can still hold such clips.",
    "subfolders": "in subfolders, which this scan did not read.",
    "exclude": "covered by --exclude.",
    "edits": "edits made by pyvidsort. Use --include-edits to list them.",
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


def exclusion_rule(exclusions):
    literals, patterns = split_exclusions(exclusions)

    def excluded(path):
        if path.name.casefold() in IGNORE:
            return True
        if not literals and not patterns:
            return False
        names = {path.as_posix(), catalog.name_key(path.as_posix())}
        return not names.isdisjoint(literals) or any(
            fnmatchcase(name, pattern) for name in names for pattern in patterns
        )

    return excluded


def left_out(db, name, recursive, exclusions):
    """Find listed clips that the options leave out, by folder. This reads only the catalog."""
    folders = defaultdict(dict)
    if recursive and not exclusions:
        return folders
    excluded = exclusion_rule(exclusions)
    hidden = {Path("."): False}

    def is_hidden(folder):
        if folder not in hidden:
            hidden[folder] = excluded(folder) or is_hidden(folder.parent)
        return hidden[folder]

    for (path,) in db.execute("SELECT path FROM clips WHERE root=?", (name,)):
        clip = Path(path)
        if is_hidden(clip.parent) or excluded(clip):
            folders[clip.parent][path] = "exclude"
        elif not recursive and clip.parent != Path("."):
            folders[clip.parent][path] = "subfolders"
    return folders


def still_there(root, folders, budget):
    """Map the clips that still exist to the reason. This reads the names in each folder once."""
    found = {}
    for folder, reasons in folders.items():
        budget.check()
        try:
            # A scan follows no links, so a linked folder cannot hold a listed clip.
            linked = any(os.path.islink(root / part) for part in (folder, *folder.parents))
            names = () if linked else os.listdir(root / folder)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            # Never call a clip gone because its folder cannot be read.
            found.update(reasons)
            continue
        names = set(map(catalog.name_key, names))
        found.update((p, r) for p, r in reasons.items() if catalog.name_key(Path(p).name) in names)
    return found


def listed_again(dropped, arrived):
    """Find dropped paths whose file is probably new at another path.

    This reads only saved stamps. A drive can give the number of a deleted file to a new one,
    so another recording with the same size and time also matches.
    """
    # Some drives give every empty file the same number.
    files = {tuple(state) for _, state in arrived if state[1]}
    # A copied folder has new file numbers, and can return accents in another form.
    names = {(catalog.name_key(path), state[1]) for path, state in arrived}
    found = set()
    for path, stamp in dropped:
        state = catalog.saved_stamp(stamp)
        if state and (tuple(state[1:4]) in files or (catalog.name_key(path), state[2]) in names):
            found.add(path)
    return found


# These need the duration of a clip.
UNTIMED = "analyze, quality, redundancy, rank, compare, suggest-tags and duplicates --similar"
# What reading the saved labels can raise, also for damaged text of one clip.
UNREADABLE = (
    OSError,
    sqlite3.Error,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RecursionError,
)


def labeled_paths(home, root, rows):
    """Return None if the labels cannot be read. A scan must still report the clips."""
    try:
        return library.labeled(home, root, rows)
    except UNREADABLE:
        return None


def lacks_duration(metadata):
    """Tell if a scan has read a clip and found no length that the visual checks can use."""
    probe = catalog.saved_probe(metadata)
    duration = float(probe.get("duration") or 0)
    return bool(probe) and not (math.isfinite(duration) and duration > 0)


def describe_untimed(paths):
    """Name the clips from which a scan got no duration, and what skips them."""
    if not paths:
        return []
    count = "1 clip has" if len(paths) == 1 else f"{len(paths)} clips have"
    skip = "it" if len(paths) == 1 else "them"
    return [
        f"{count} no duration: {incomplete.names(paths)}. {UNTIMED} skip {skip}. {media.REMUX}."
    ]


def renamed_labels(home, db, old, name, replaced, listed):
    """Find the files whose earlier path now has another recording, so their labels are not there.

    This compares only saved stamps, like listed_again().
    """
    labels = labeled_paths(home, old, list(replaced.items())) if replaced else ()
    sources = {}
    for path in sorted(replaced if labels is None else labels):
        state = catalog.saved_stamp(replaced[path])
        if state and state[2]:
            sources.setdefault(tuple(state[1:4]), path)
    if not sources:
        return []
    found = []
    for path, (stamp, _) in listed.items():
        earlier = sources.get(tuple(catalog.saved_stamp(stamp)[1:4]))
        if earlier:
            found.append((path, stamp, earlier))
    # A second name of the file can have labels of its own.
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    marked = labeled_paths(home, root, [(path, stamp) for path, stamp, _ in found]) or ()
    return [
        {"path": path, "earlier_path": earlier} for path, _, earlier in found if path not in marked
    ]


def describe_renamed(found):
    """Name such files and say what to do. Empty when there are none."""
    if not found:
        return []
    count = "1 clip was" if len(found) == 1 else f"{len(found)} clips were"
    shown = ", ".join(
        f"{clip['path']!r} (earlier {clip['earlier_path']!r})" for clip in found[:LISTED]
    )
    more = f" and {len(found) - LISTED} more" if len(found) > LISTED else ""
    return [
        (
            f"{count} probably listed under another name, which another recording has now: {shown}"
            f"{more}. Labels, choices and holds stay with the old path. Play the clip to check it, "
            "then mark it again."
        )
    ]


def count_text(clips, labeled):
    """Return the number of clips and the remark about their labels."""
    known = "labels could not be read" if labeled is None else f"{labeled} with labels or a choice"
    return f"{clips} {'clip' if clips == 1 else 'clips'}", known


def describe_same_files(groups):
    """Name two paths of one file and say what to do. Empty when each file has one path."""
    if not groups:
        return []
    count = "1 file is" if len(groups) == 1 else f"{len(groups)} files are"
    text = (
        f"{count} listed under more than one path, for example {groups[0][0]!r} and "
        f"{groups[0][1]!r}. This happens if a folder is mounted twice. Cleanup skips these "
        "clips. Leave one of the folders out with --exclude and scan again."
    )
    return [text]


def describe_unlisted(report, place=()):
    """Say how many clips left the list and why, and which labels moved. Empty when none did.

    The printed commands get the option for the work folder in place.
    """
    counts = {r: count for r, count in report.get("unlisted", {}).items() if count["clips"]}
    # Every place that shows this text needs the other remark about the list too.
    lines = [
        *incomplete.describe(report, place),
        *describe_untimed(report.get("without_duration")),
        *describe_same_files(report.get("same_files")),
    ]
    for reason, count in counts.items():
        clips, known = count_text(**count)
        lines.append(f"{clips} left the list ({known}): {UNLISTED[reason]}")
    # Without the labels, nobody can promise that they are still saved.
    known = all(count["labeled"] is not None for count in counts.values())
    if known and counts.keys() & {"subfolders", "exclude", "edits"}:
        lines.append(
            "Labels and choices stay saved. Scan with the earlier options to list the clips "
            "that are still there."
        )
    lines += describe_renamed(report.get("renamed_to_review"))
    if report.get("retired_holds"):
        from .retire_volume import describe_left

        lines += describe_left(report, place)
    return lines + versions.describe(report, place) + marks.describe_scan(report, place)


def moved_volume(home, db, old, exc):
    """Say before a confirmed scan what happens to the labels of this volume."""
    try:
        labeled, unchecked = versions.forecast(home, db, old)
    except UNREADABLE:
        text = "Its labels could not be read. Put back review.sqlite from your backup first."
        return Blocked(f"{exc} {text}", cause="moved", labeled=None, unchecked=None)
    text = "A scan with --confirm-root gives every clip a new ID."
    if labeled:
        text += (
            f" Labels and choices of {versions.count(labeled)} move to the new ID if the "
            "recording has not changed. The scan reports the others. A Reject can need a new "
            "decision."
        )
    if unchecked:
        text += (
            f" For {versions.count(unchecked)} this cannot be checked, because an earlier "
            "pyvidsort saved the labels and this drive has no exact file times. After the scan, "
            f"{history(old['name'], place=place(home))} lists these labels."
        )
    return Blocked(f"{exc} {text}", cause="moved", labeled=labeled, unchecked=unchecked)


def joined(char):
    """Tell if a character continues a word or number.

    Letters without a case do not count, because Japanese and Chinese copies have no space.
    """
    return char.isdigit() or char.islower()


def heads(name):
    """Return the starts of a name that end with a whole word, such as c0001 of "c0001 2"."""
    return {name[:i] for i in range(1, len(name) + 1) if not joined(name[i : i + 1])}


def tails(name):
    """Return the ends of a name that start with a whole word."""
    return {name[i:] for i in range(1, len(name)) if not joined(name[i - 1])}


def unmatched(names, clips=None):
    """Return the sidecar files that look like part of a clip, but fit the name of none.

    names lists one folder. clips selects some of its recordings. Nothing uses these files.
    A report only names them, so that nobody loses the metadata of a clip without knowing.
    """
    files = [Path(name) for name in sorted(names) if not name.startswith("._")]
    videos = [p for p in files if catalog.suffix(p).casefold() in VIDEO]
    previews = [p for p in files if catalog.suffix(p).casefold() == ".lrf"]
    owners = {catalog.side_key(catalog.stem(p)) for p in videos}
    stems = owners if clips is None else {catalog.side_key(catalog.stem(c)) for c in clips}
    originals = {ENDING.sub("", s) for s in stems}
    parts = {part for s in stems | originals for part in heads(s) | tails(s)}
    recordings = {catalog.side_key(p.name) for p in videos}
    owners = owners | recordings | {catalog.side_key(p.name) for p in previews}
    # An LRF pairs only by the name without the extension. So clip.mp4.LRF is not the preview of
    # clip.mp4, but it stops a cleanup of this clip.
    named = recordings if clips is None else {catalog.side_key(Path(c).name) for c in clips}
    paired = {catalog.side_key(catalog.stem(p)) for p in videos}
    result = []
    for path in files:
        if catalog.suffix(path).casefold() not in SIDECARS:
            continue
        key = catalog.side_key(catalog.stem(path))
        if catalog.suffix(path).casefold() == ".lrf" and key in named - paired:
            result.append(path.name)
            continue
        if not owners.isdisjoint(catalog.companion_keys(path.name)):
            continue
        if catalog.side_key(EXPORTED.sub("", path.name)) in recordings:
            continue
        # C0001M01.XML is close to each copy of C0001.MP4, and the other way round.
        letters = TAGGED.get(catalog.suffix(path).casefold(), "")
        sony = [key[: tag.start()] for tag in TAG.finditer(key) if tag[0][0] in letters]
        plain = ENDING.sub("", key)
        if (
            not stems.isdisjoint(heads(key))
            or any(base in parts or not stems.isdisjoint(tails(base)) for base in sony)
            or any(s in originals and not WORD.match(plain, len(s)) for s in heads(plain))
        ):
            result.append(path.name)
    return result


def describe_unmatched(paths):
    """Name the files from unmatched(). Empty when there are none."""
    if not paths:
        return []
    start = (
        "1 file looks like part of a clip, but its name does not match any clip."
        if len(paths) == 1
        else f"{len(paths)} files look like parts of clips, but their names do not match any clip."
    )
    more = f" and {len(paths) - LISTED} more" if len(paths) > LISTED else ""
    names = ", ".join(map(repr, paths[:LISTED]))
    return [f"{start} Only reported, not moved or copied: {names}{more}."]


def inventory(root, device, inode, recursive, exclusions, errors, budget, previews, loose):
    excluded = exclusion_rule(exclusions)

    denied = set()

    def failed(exc, path):
        """Note a folder or file that cannot be read, below the scanned folder."""
        if isinstance(exc, PermissionError) and path not in expected:
            # Reading the details of a file fails like this only if its folder does not allow it.
            path = path.parent
            if path in denied:
                return
            denied.add(path)
        shown = path.relative_to(root).as_posix() if path != root else str(root)
        errors.append({"path": shown, "error": wording.plain(exc), "errno": exc.errno})

    def closed(exc):
        """Name a folder that did not open. The error has only the last part of its path."""
        # The walk visits the folders in this order, and removes each one that it opens.
        same = [p for p in expected if p.name == os.path.basename(str(exc.filename))]
        folder = min(same or expected, key=lambda path: path.parts)
        failed(exc, folder)
        del expected[folder]

    def find_helpers(files, local, fd):
        """Return the names that start with "._", without those of videos and their sidecars."""
        helpers = {name for name in files if name.startswith("._")}
        # Sidecars and previews with such a name matter only beside a video with such a name.
        for kinds in (VIDEO, COMPANIONS - VIDEO | {".lrf"}):
            before = len(helpers)
            for name in sorted(helpers):
                if catalog.suffix(name).lower() not in kinds or excluded(local / name):
                    continue
                budget.check()
                try:
                    if not is_helper(name, fd):
                        helpers.remove(name)
                except OSError as exc:
                    text = "Cannot tell a video from a helper file of macOS. "
                    text += wording.plain(exc)
                    path = (local / name).as_posix()
                    errors.append({"path": path, "error": text, "errno": exc.errno})
            if len(helpers) == before:
                break
        return helpers

    # A mount can disappear and return between the two path-based root checks.
    # Bind each descent to the directory we actually selected in its parent.
    expected = {root: (device, inode)}
    for folder, dirs, files, fd in os.fwalk(root, onerror=closed, follow_symlinks=False):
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
                failed(exc, folder / d)
            dirs.remove(d)
            budget.skipped += 1
        dirs.sort()
        sidecars = defaultdict(list)
        lrfs = defaultdict(list)
        masters = Counter()
        helpers = find_helpers(files, local, fd)
        for name in files:
            if name in helpers:
                continue
            ext = catalog.suffix(name).lower()
            if ext in (".mp4", ".mov"):
                masters[catalog.side_key(catalog.stem(name))] += 1
            if ext == ".lrf" and not excluded(local / name):
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError as exc:
                    failed(exc, folder / name)
                    continue
                if stat.S_ISREG(info.st_mode) and info.st_dev == device:
                    lrfs[catalog.side_key(catalog.stem(name))].append(
                        {
                            "path": (local / name).as_posix(),
                            "size": info.st_size,
                            "stamp": catalog.stamp(info),
                        }
                    )
                    previews["files"] += 1
                    previews["bytes"] += info.st_size
            if ext in COMPANIONS:
                for key in catalog.companion_keys(name):
                    sidecars[key].append(name)
        loose.extend(
            (local / name).as_posix() for name in unmatched(files) if not excluded(local / name)
        )
        card = any(p.casefold() in CARD for p in folder.parts)
        for name in sorted(files):
            path = local / name
            ext = catalog.suffix(path).lower()
            if ext not in VIDEO or name in helpers or excluded(path):
                budget.skipped += 1
                continue
            budget.check()
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError as exc:
                failed(exc, folder / name)
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_dev != device:
                budget.skipped += 1
                continue
            stem = catalog.side_key(catalog.stem(path))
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
            suffixes = {catalog.suffix(c).casefold() for c in companions}
            if companions:
                reasons.append("companion")
            if suffixes & HOLD_MARKERS:
                reasons.append("hold marker")
            if suffixes & {".lock", ".tmp", ".part"}:
                reasons.append(failures.ACTIVE)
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


def check_new_name(name):
    if not name.strip():
        raise ValueError(
            "The name of a new volume needs more than spaces, so nothing was scanned. Give it a "
            "name with --volume NAME."
        )


def scan(
    db,
    root,
    name,
    budget,
    *,
    recursive=None,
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
    from . import retire  # That module imports this one through cleanup.

    cleanup = budget.home / "cleanup.sqlite"

    def check_remap(old):
        if cleanup.exists():
            from .quarantine import FINISHED, journal_volume, operations

            records = list(operations(cleanup, journal_volume(old)))
            if any(row["state"] not in FINISHED for row in records):
                damaged = any(r.get("damaged") and r["state"] not in FINISHED for r in records)
                raise ValueError(
                    "Recover pending quarantines before changing this volume mapping. "
                    "Use restore --at-root for the same drive, also if only its device number "
                    "changed. Choose a new volume name for another drive."
                    + (" For a damaged entry, use purge --retire --at-root." if damaged else "")
                )

    old = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    # A volume from an earlier scan can have a name of spaces. Its labels must stay in reach.
    if not old:
        check_new_name(name)
    outside = left_out(db, name, recursive, exclusions)
    skipped = {}
    # Without a confirmation, begin() must refuse another folder or drive first.
    if outside and (confirm or old["path"] == str(root) and catalog.online(old)):
        skipped = still_there(root, outside, budget)
    waiting = [path for path, reason in skipped.items() if reason == "subfolders"]
    if waiting and recursive is None:
        # A forgotten flag must not cost the list. An explicit choice may.
        rows = db.execute("SELECT path,stamp FROM clips WHERE root=?", (name,)).fetchall()
        labels = labeled_paths(budget.home, old, rows)
        labeled = None if labels is None else len(labels.intersection(waiting))
        clips, known = count_text(len(waiting), labeled)
        raise Blocked(
            f"This scan has no -r, so {clips} in subfolders would leave the list of "
            f"{name!r} ({known}). Nothing was changed. "
            "Add -r to scan the subfolders too, or --no-recursive to list only the top folder.",
            cause="subfolders",
            clips=len(waiting),
            labeled=labeled,
        )
    try:
        generation, device, inode, remap = catalog.begin(
            db,
            name,
            root,
            confirm,
            force=force,
            check_remap=check_remap,
            expected_root=expected_root,
        )
    except catalog.Moved as exc:
        if not old:
            from . import retire_volume

            raise retire_volume.name_in_use(budget.home, name, exc) from exc
        raise moved_volume(budget.home, db, old, exc) from exc
    options = {
        "folder": str(root),
        "recursive": recursive,
        "exclude": list(exclusions),
        "include_edits": bool(include_edits),
        "profile": profile,
        "threads": threads,
        "confirm_root": bool(remap),
    }
    incomplete.save(db, name, generation, options)
    known = failures.Failures(db, name)
    unstored, lost = [], []
    try:
        versions.note(budget.home, db, old, unstored)
    except label_file.Lost as exc:
        lost.append(str(exc))
    except UNREADABLE:
        pass  # The labels are read again after the scan, and it reports a second failure.
    try:
        standing = marks.standing(budget.home, db, name)
    except UNREADABLE:
        standing = None
    edits = set()
    if cleanup.exists():
        from .quarantine import edit_identities

        candidate = {"name": name, "path": str(root), "device": device, "inode": str(inode)}
        edits = edit_identities(budget.home, candidate)
    folders = Counter()
    errors, warnings, traversal_errors = [], lost, []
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
        "same_files": [],
        "reused_probes": 0,
        "excluded_edits": 0,
        "excluded_edit_bytes": 0,
        "unlisted": {reason: {"clips": 0, "labeled": 0} for reason in UNLISTED},
        "unmatched": [],
        "remapped": remap,
        "labels": None,
        "rejects_to_review": [],
        "holds_to_review": [],
        "renamed_to_review": [],
        "marks_to_review": None,
        "without_duration": [],
        "incomplete": None,
        "complete": False,
    }
    probe_key = None
    if profile != "inventory":
        version = media.tool("ffprobe", "-version").partition("\n")[0]
        if version and "fd" in media.tool("ffprobe", "-hide_banner", "-protocols").split():
            probe_key = f"3:{profile}:{threads}:{version}"
        else:
            warnings.append(
                "ffprobe with fd protocol unavailable. Only file statistics were collected. "
                + (needs.fd_input("ffprobe") if version else needs.program("ffprobe"))
            )
    replacements = False
    arrived = []
    listed = {}
    replaced = {}
    untimed = set()
    stopped = None
    try:
        result["free_bytes"] = shutil.disk_usage(root).free
        pending = []
        for path, info, reasons, companions, lrf in inventory(
            root,
            device,
            inode,
            recursive,
            exclusions,
            traversal_errors,
            budget,
            result["lrf"],
            result["unmatched"],
        ):
            if edits and (path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) in edits:
                if not include_edits:
                    budget.skipped += 1
                    result["excluded_edits"] += 1
                    result["excluded_edit_bytes"] += info.st_size
                    skipped[path] = "edits"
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
            # A damaged stamp cannot show a change, so what protects the clip stays until a probe.
            unknown = (
                prev
                and not unchanged
                and prev["size"] == info.st_size
                and catalog.saved_stamp(prev["stamp"]) is None
            )
            state = [info.st_ino, info.st_size, info.st_mtime_ns]
            if old and not unchanged:
                before = prev and catalog.saved_stamp(prev["stamp"])
                if not before or before[1:4] != state:
                    arrived.append((path, state))
                    if prev:
                        replaced[path] = prev["stamp"]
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
                probe = catalog.saved_metadata(metadata)
                failed = failures.failed_before(prev)
                # A finished probe has a video stream or an error, never both. Repeat it after any
                # other damage.
                repeat = metadata is not None or not prev["failure"]
                if catalog.is_whole(probe):
                    repeat = failed or not catalog.is_finished(probe)
                unfinished = key and key == probe_key and repeat
                if unfinished or (probe is None and metadata is not None):
                    key = metadata = None
                if not probe_key or key == probe_key:
                    failure = prev["failure"] or failure
                if key == probe_key and key and not metadata:
                    reasons.append(failures.REASON)
                    errors.append(
                        {
                            "path": path,
                            "error": failure or "Unsupported video",
                            "cached": True,
                        }
                    )
            # A damaged result without a video stream is no proof of a read.
            if key and metadata and not failed and catalog.is_finished(probe):
                known.clear(path, stamp)
            elif info.st_size and not (key and key == probe_key) and known.holds(path, stamp):
                # The error of the earlier file says nothing about a file that has changed.
                same = (unchanged or unknown) and failures.failed_before(prev)
                failure = prev["failure"] if same else None
                if not same or failure in failures.ISSUES:
                    failure = failures.issue(reasons, probe_key, profile != "inventory")
                reasons.append(failures.REASON)
            if failure:
                result["recording_issues"][path] = failure
            if reasons:
                protected[path] = reasons
            if failures.ACTIVE not in reasons and lacks_duration(metadata):
                untimed.add(path)
            if probe_key and info.st_size and failures.ACTIVE not in reasons:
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
            listed[path] = stamp, table
            result["files"] += 1
            result["logical_bytes"] += info.st_size
            folders[str(Path(path).parent)] += info.st_size
            if result["files"] % 200 == 0:
                db.commit()
                progress(f"Inventoried {wording.count(result['files'], 'video')}")
        inventory_complete = not traversal_errors
        stamps = {path: stamp for path, (stamp, _) in listed.items()}
        result["same_files"] = catalog.same_files(stamps.items())
        result["logical_bytes"] -= catalog.repeated_bytes(result["same_files"], stamps)
        for path, reason in catalog.other_paths(result["same_files"]).items():
            reasons = protected.setdefault(path, [])
            reasons.append(reason)
            db.execute(
                f"UPDATE {listed[path][1]} SET protections=? WHERE root=? AND path=?",
                (json.dumps(reasons), name, path),
            )
        result["planned_probes"] = len(pending)
        result["planned_probe_bytes"] = sum(x[2] for x in pending)
        db.commit()
        if pending:
            progress(
                f"{wording.count(len(pending), 'probe')} planned ({result['planned_probe_bytes']} input bytes)"
            )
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
            except OSError as exc:
                # An error of the drive has a number. It says nothing about this clip.
                if exc.errno is None:
                    # A failed probe read the listed file, also if its details changed meanwhile.
                    # If the path is gone, the drive can be the cause of the failure.
                    gone = not os.path.lexists(root / path)
                    known.add(path, stamp, replaced=problem is None or gone)
                raise
            # The saved result can be from a light scan or from an earlier state of the clip.
            untimed.discard(path)
            if problem is None:
                known.clear(path, stamp)
                key = probe_key
                if lacks_duration(metadata):
                    untimed.add(path)
                if failures.REASON in reasons:
                    reasons.remove(failures.REASON)
                    result["recording_issues"].pop(path, None)
                    if not reasons:
                        protected.pop(path, None)
            else:
                known.add(path, stamp)
                if isinstance(problem, media.UnsupportedMedia):
                    key = probe_key
                failure = str(problem)
                result["recording_issues"][path] = failure
                if failures.REASON not in reasons:
                    reasons.append(failures.REASON)
                protected[path] = reasons
                errors.append({"path": path, "error": failure})
            db.execute(
                f"UPDATE {table} SET probe_key=?, metadata=?, failure=?, protections=? "
                "WHERE root=? AND path=?",
                (key, metadata, failure, json.dumps(reasons), name, path),
            )
            # A failure protects the clip, so it must survive even a killed process.
            if problem or done % 25 == 0:
                db.commit()
            if done % 25 == 0:
                progress(f"Probed {wording.count(done, 'video')}")
        if catalog.identity(root) != (device, inode):
            raise OSError("Drive identity changed during scan")
        if inventory_complete:
            # Publish replacements and prune in the same transaction as completion.
            with db:
                if replacements:
                    db.execute("INSERT OR REPLACE INTO clips SELECT * FROM temp.replacements")
                dropped = db.execute(
                    "SELECT path,stamp FROM clips WHERE root=? AND generation<>?",
                    (name, generation),
                ).fetchall()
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
                catalog.note_scan(db, name)
            result["complete"] = True
            incomplete.forget(db, name)
            again = listed_again(dropped, arrived)
            labels = labeled_paths(budget.home, old, dropped)
            if labels is None:
                warnings.append("Could not read the labels of the clips that left the list.")
            for path, _ in dropped:
                missing = "changed_root" if remap else "gone"
                reason = "renamed" if path in again else skipped.get(path, missing)
                count = result["unlisted"][reason]
                count["clips"] += 1
                count["labeled"] = None if labels is None else count["labeled"] + (path in labels)
            reached = None
            try:
                labels, reached = versions.carry(
                    budget.home, db, name, budget, profile != "inventory", unstored
                )
                damaged = labels.pop("damaged")
                warnings += library.describe_damaged(damaged, versions.UNTOUCHED)
                result.update(labels)
                retire.start_review(budget.home, name)
            except UNREADABLE:
                if replacements:
                    warnings.append(
                        "Could not read the labels, so none moved to the new clip IDs. Scan again "
                        "after you put back review.sqlite."
                    )
            if catalog.retired(db, name):
                from . import retire_volume

                try:
                    left = retire_volume.left_behind(budget.home, db, name)
                    result.update({"retired_holds": left} if left else {})
                except UNREADABLE:
                    warnings.append("Could not read the holds of the retired volume of this name.")
            # Labels can have moved to a new ID of the same file before this check.
            result["renamed_to_review"] = renamed_labels(
                budget.home, db, old, name, replaced, listed
            )
            if reached:
                raise reached
    except (BudgetReached, OSError) as exc:
        if isinstance(exc, PermissionError) and str(exc.filename) == str(root):
            traversal_errors.append(
                {"path": str(root), "error": wording.plain(exc), "errno": exc.errno}
            )
        else:
            stopped = wording.plain(exc)
            errors.append({"path": str(root), "error": stopped})
    finally:
        errors.extend({k: e[k] for k in ("path", "error")} for e in traversal_errors)
        errors.extend({"path": str(root), "error": text} for text in dict.fromkeys(unstored))
        try:
            db.commit()
            if details:
                result["clips"] = _details(
                    db, name, generation, replacements and not result["complete"]
                )
        finally:
            if replacements:
                db.execute("DROP TABLE IF EXISTS temp.replacements")
    result["without_duration"] = sorted(untimed)
    result["catalog_entries"] = db.execute(
        "SELECT count(*) FROM clips WHERE root=?", (name,)
    ).fetchone()[0]
    if not result["complete"]:
        result["incomplete"] = incomplete.save(
            db, name, generation, options, stopped, traversal_errors
        )
    # An incomplete scan replaces no clip, but it can find a new LRF file of one.
    if standing is not None:
        try:
            result["marks_to_review"] = marks.left_behind(budget.home, db, name, standing)
        except UNREADABLE:
            pass
    return result
