"""Explain and end the holds of clip versions that are not in the list.

A hold belongs to the path of a file, so it blocks cleanup after another file took this path. A
person can end the holds of one such version. In doubt they stay. A release never touches the clip
in the list, its labels or another version. Decision record 0056 has the reasons.
"""

import copy
import json
import os
import secrets
import sqlite3
import stat
from collections import defaultdict
from contextlib import closing, nullcontext
from pathlib import Path

from . import catalog, commands, library
from .commands import Lines
from .resources import Budget
from .review import CleanupGuards, Session, Stale, need
from .versions import (
    LEFT,
    RELEASED,
    compare,
    history,
    holds,
    is_sample,
    listed,
    live,
    sample,
    split,
)

# What the check of a release found at the path of the earlier version.
FOUND = {
    "changed": "The file at this path has changed or is another recording.",
    "copy": "The file at this path has the same size and content sample as the recording with this "
    "hold. It can be this recording or a copy of it. Look at it before you end the hold.",
    "unchecked": "pyvidsort cannot tell whether the file at this path is the same recording. Look at "
    "it before you end the hold.",
    "replaced": "The clip in the list is the same recording. Its own choice and holds stay. This "
    "hold ends for it too.",
    "missing": "No file is at this path now.",
    "retired": "Its volume was retired, so pyvidsort cannot look at the file.",
}
# In all these cases the recording with the hold can be somewhere else.
COMES_BACK = (
    "If the recording with this hold comes back, for example from quarantine or with another card, "
    "this hold no longer protects it."
)
JOURNAL = "The recovery journal"
ON_LISTED = "If you still need the hold, set it on the listed clip."
# How to take back each hold of the clip that is in the list.
ENDS = {
    "choice": "decide {} --undecided",
    "favorite": "tag add {} --no-favorite",
    "project_hold": "tag add {} --no-project-hold",
    "range_hold": "tag release {} --apply",
}


def brief(text, limit=160):
    """Print a name safely and in one line. The end of a long path says more than its start."""
    text = str(text)
    return repr(text if len(text) <= limit else "…" + text[1 - limit :])


def told(hold):
    kind = hold["kind"]
    if kind == "choice":
        text = hold["value"].capitalize()
    elif kind == "project_hold":
        text = "project hold" + (f" {brief(hold['value'], 80)}" if hold["value"] else "")
    elif kind == "range_hold":
        count = hold["ranges"]
        text = "1 saved range" if count == 1 else f"{count or ''} saved ranges".strip()
    else:
        text = kind
    return f"{text}, set {hold['set_utc']} UTC" if hold["set_utc"] else f"{text}, date unknown"


def overview_command(volume, place=()):
    # With a name that is not safe to print, this lists all volumes.
    return commands.history(volume, place=place)


def release_command(uid, place=()):
    return commands.command("tag", "release", uid, "--earlier", *place)


def shown(index, root, path):
    """Return the clip that the list has at a path: its path, ID and stamp.

    A drive can return the accents of a name in another form than before.
    """
    path = catalog.resolve_paths(index, root["name"], [path])[0] if root else path
    return (path, *listed(index, root, path))


def held_versions(index, db, volume):
    """Group all clip versions with a hold by path. Add the path as the list writes it."""
    rows, found = list(live(db, volume, only_held=True)), defaultdict(list)
    spelled = catalog.resolve_paths(index, volume, [row["path"] for row, _ in rows])
    for (row, labels), path in zip(rows, spelled):
        found[catalog.name_key(path)].append((row, labels, path))
    return found


def holders(index, db, volume, *paths, held=None):
    """List every clip version with a hold at these paths, and what it is to the listed clip.

    For many paths, read the versions with a hold only once and pass them.
    """
    root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    held, found = held_versions(index, db, volume) if held is None else held, []
    targets = dict.fromkeys(catalog.name_key(str(path)) for path in paths)
    rows = [entry for target in targets for entry in held.get(target, ())]
    for row, labels, path in sorted(rows, key=lambda entry: -entry[0]["change"]):
        uid, stamp = listed(index, root, path)
        if uid is None:
            kind = "unlisted"
        elif catalog.saved_stamp(stamp) is None:
            kind = "damaged"
        elif uid == row["id"]:
            kind = "listed"
        else:
            kind = "version" if row["id"] in history(db, [uid])[0] else "file"
        described = [] if labels is None else holds(labels, history(db, [row["id"]])[1])
        kind = "unread" if labels is None else kind
        found.append({"id": row["id"], "path": row["path"], "is": kind, "holds": described})
    return found


def entries(found, place=()):
    """Name each earlier version with a hold, and the command that shows it and can end it.

    No command can read damaged labels.
    """
    lines = []
    for holder in found[:3]:
        path = brief(holder["path"])
        name = {
            "file": f"Earlier file at {path}",
            "version": f"Earlier version of {path}",
            "unlisted": f"{path}, not in the list of the last scan",
            "unread": f"Damaged labels of {path}",
        }[holder["is"]]
        lines.append("  " + " · ".join([name, *map(told, holder["holds"])]))
        unread = holder["is"] == "unread"
        lines.append(
            "    " + (f"{library.RESTORE}." if unread else release_command(holder["id"], place))
        )
    if len(found) > 3:
        lines.append(f"  {len(found) - 3} more.")
    return lines


def damaged_entry(volume, path):
    return (
        f"The list has a damaged entry for {brief(path)}, so pyvidsort cannot tell which file has "
        f"the hold. Scan volume {brief(volume)} again."
    )


def readonly(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def blockers(home, volume, *paths, db=None, place=()):
    """Say which decisions of earlier files hold these paths. Empty if only the listed clip does.

    An open label database can be a copy that is not in the work folder. The place is the option
    that names the work folder, if the commands need it.
    """
    try:
        with (
            closing(readonly(home / "catalog.sqlite")) as index,
            nullcontext(db) if db else closing(readonly(home / "review.sqlite")) as labels,
        ):
            found = holders(index, labels, volume, *paths)
    except (sqlite3.Error, LookupError, TypeError, ValueError, RecursionError):
        # The refusal stands, also if nobody can read the details.
        return ""
    for holder in found:
        if holder["is"] == "damaged":
            return " " + damaged_entry(volume, holder["path"])
        if holder["is"] == "unread":
            return " " + library.damaged_labels([holder["path"]])
    earlier = [holder for holder in found if holder["is"] != "listed"]
    if not earlier:
        return ""
    both = len(found) > len(earlier)
    return Lines(
        " The clip in the list has a hold, and so does another version:"
        if both
        else " This is not a decision on the clip that is in the list now:",
        *entries(earlier, place),
        "The command shows the hold and changes nothing. With --apply, it ends the hold.",
        f"To list all such holds: {overview_command(volume, place)}",
    )


def own(home, volume, *paths, db=None):
    """Name the holds of the clip in the list and how to take back each. Empty without any.

    An open label database can be a copy, as in blockers().
    """
    try:
        with (
            closing(readonly(home / "catalog.sqlite")) as index,
            nullcontext(db) if db else closing(readonly(home / "review.sqlite")) as labels,
        ):
            found = [h for h in holders(index, labels, volume, *paths) if h["is"] == "listed"]
    except (sqlite3.Error, LookupError, TypeError, ValueError, RecursionError):
        # The refusal stands, also if nobody can read the details.
        return ""
    lines = []
    for holder in found:
        for hold in holder["holds"]:
            words = ENDS[hold["kind"]].format(holder["id"]).split()
            lines.append(f"  {brief(holder['path'])} · {told(hold)}")
            lines.append("    " + commands.command(*words, *commands.place(home)))
    if not lines:
        return ""
    return Lines(" To take back a hold of the clip in the list, which ends its protection:", *lines)


def hint(index, db, ids, place=()):
    """Point to the right command for the ID of an earlier version with a hold."""
    for uid in ids:
        for row, labels in live(db, uid=uid, only_held=True):
            if labels is None:
                return " " + library.damaged_labels([row["path"]])
            root = index.execute("SELECT * FROM roots WHERE name=?", (row["volume"],)).fetchone()
            _, current, stamp = shown(index, root, row["path"]) if root else (None, uid, None)
            if catalog.is_retired(index, row["volume"]):
                current = None  # No list has it any more, but its hold still counts.
            if current and current != uid and catalog.saved_stamp(stamp) is None:
                return " " + damaged_entry(row["volume"], row["path"])
            if current != uid:
                return Lines(
                    f" {uid} is an earlier version with a hold. To look at it and end it:",
                    "  " + release_command(uid, place),
                )
    return ""


def on_disk(root, path):
    """Return the exact path and the stamp of the file that a path leads to, or no stamp.

    A drive can ignore case and the form of accents. Then the path also leads to a renamed file.
    The scan can have left the file out.
    """
    folder, names, info = Path(root["path"]), [], None
    for part in Path(path).parts:
        # A scan follows no links.
        if info and not stat.S_ISDIR(info.st_mode):
            return path, None
        try:
            info = (folder / part).lstat()
            found = os.listdir(folder)
        except (FileNotFoundError, NotADirectoryError):
            return path, None
        if part not in found:
            key = catalog.side_key(part)
            same = [name for name in found if catalog.side_key(name) == key]
            part = next((n for n in same if os.path.samestat((folder / n).lstat(), info)), part)
        names.append(part)
        folder /= part
    found = "/".join(names)
    return path if catalog.name_key(found) == catalog.name_key(path) else found, catalog.stamp(info)


def other_path(index, root, row, path):
    """Find the file of a version in the list under another path. Return this path and the clip ID.

    This happens after a rename, or if the folder is mounted twice.
    """
    saved = catalog.saved_stamp(row["stamp"])
    for clip in index.execute(
        "SELECT path,stamp FROM clips WHERE root=? AND path<>? ORDER BY path", (root["name"], path)
    ):
        if (
            catalog.saved_stamp(clip["stamp"])[1:4] == saved[1:4]
            if saved
            else library.clip_id(root, row["path"], clip["stamp"]) == row["id"]
        ):
            return clip["path"], library.clip_id(root, clip["path"], clip["stamp"])
    return None, None


def is_copy(root, path, row, now):
    """Check for the content of a version in a file with another number or time."""
    saved = catalog.saved_stamp(row["stamp"])
    if not is_sample(row["sample"]) or saved and saved[2] != json.loads(now)[2]:
        return False
    return sample(root, path, now, Budget(None)) == row["sample"]


def quarantined(index, home, root, path):
    """Return the quarantine entries whose purge the holds at a path block, and what is damaged.

    Each entry has the ID, the path of its file and whether this is the path of the holds. The
    holds also block a file that they name exactly, for example after its folder was renamed.
    """
    from .purge import is_held_elsewhere, purge_target
    from .quarantine import FINISHED, damaged_dependencies, journal_volume, operations

    found, damaged = [], None
    try:
        records = list(operations(home / "cleanup.sqlite", journal_volume(root)))
        if damaged_dependencies(records):
            damaged = JOURNAL
        guards = CleanupGuards(Session.recovery(index, home, root["name"]))
        guards.refresh()
        masters = {r["id"]: r for r in records if not r.get("damaged")}
        for record in records:
            # The edited copy of a restored clip is still in quarantine.
            edit = record["state"] == "restored" and record["output"]
            if record["state"] in FINISHED and not edit:
                continue
            target = record["path"] if record.get("damaged") else purge_target(record)[1]
            # The holds of a recording also block the purge of its LRF file.
            here = any(
                catalog.same_place(Path(root["path"]), place, path)
                for place in (target, record.get("master_path"))
                if place
            )
            held = here
            if not here and not record.get("damaged"):
                master = masters.get(record.get("master_id"))
                try:
                    held = is_held_elsewhere(guards, record, path, master)
                except Stale:
                    damaged = damaged or "A saved state"
            if held and record["id"] and not record.get("damaged"):
                found.append({"id": record["id"], "path": target, "here": here})
            elif held is None or record.get("damaged"):
                damaged = JOURNAL
    except sqlite3.Error as exc:
        if "locked" in str(exc):
            raise Stale(
                "Another program uses the recovery journal, so pyvidsort cannot tell whether this "
                "recording is in quarantine. Try again. The hold stays."
            ) from exc
        return [], JOURNAL
    return found, damaged


def range_quarantine(index, home, changes):
    """Find quarantine entries protected by the listed clips ending a saved-range hold."""
    from .purge import is_held_elsewhere, purge_target
    from .quarantine import FINISHED, damaged_dependencies, journal_volume, operations

    paths = defaultdict(lambda: defaultdict(set))
    numbers = defaultdict(lambda: defaultdict(set))
    for item, data in changes:
        if item["data"]["range_hold"] and not data["range_hold"]:
            volume, path = item["volume"], item["path"]
            paths[volume][catalog.side_key(path)].add(path)
            if stamp := catalog.saved_stamp(item["stamp"]):
                numbers[volume][tuple(stamp[:2])].add(path)
    if not paths:
        return {}

    found, checked = [], True
    for volume, names in sorted(paths.items()):
        root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
        if not root:
            checked = False
            continue
        try:
            entries = list(operations(home / "cleanup.sqlite", journal_volume(root)))
        except sqlite3.Error:
            checked = False
            continue
        if damaged_dependencies(entries):
            checked = False
        folder = Path(root["path"])
        masters = {entry["id"]: entry for entry in entries if not entry.get("damaged")}
        guards = None
        for entry in entries:
            if (
                entry.get("damaged")
                or entry["state"] in FINISHED
                and not (entry["state"] == "restored" and entry["output"])
            ):
                continue
            state, target, identity = purge_target(entry)
            held = any(
                catalog.same_place(folder, path, saved)
                for path in (target, entry.get("master_path"))
                if path
                for saved in names.get(catalog.side_key(path), ())
            )
            if not held:
                master = masters.get(entry.get("master_id"))
                aliases = numbers[volume].get(tuple(identity[:2]), set())
                if master:
                    aliases = aliases | numbers[volume].get(tuple(master["original"][:2]), set())
                for path in sorted(aliases):
                    try:
                        if guards is None:
                            guards = CleanupGuards(Session.recovery(index, home, volume))
                            guards.refresh()
                        held = is_held_elsewhere(guards, entry, path, master)
                    except (sqlite3.Error, Stale):
                        held = None
                    if held:
                        break
                    if held is None:
                        checked = False
            if held:
                found.append({"id": entry["id"], "volume": volume, "path": target, "state": state})
    return {"quarantine": found, "quarantine_checked": checked}


def is_held(db, uid):
    return uid is not None and any(live(db, uid=uid, only_held=True))


def release(index, home, db, uid, *, revision=None, apply=False, drives=None):
    """End the holds of one version that is not in the list. Leave its labels and other versions.

    In doubt the hold stays. Without its drive nobody can tell whether the clip is still there. If
    the file at the path is the same recording, a scan moves the hold to the listed clip first.
    Everything that can fail comes before the change.
    """
    saved = db.execute("SELECT * FROM library WHERE id=?", (uid,)).fetchone()
    if not saved:
        raise Stale(
            "No saved label has this clip ID. To list earlier versions with a hold: "
            + commands.command("history")
        )
    volume, path = saved["volume"], library.saved_path(saved["path"])
    before = library.saved_row(saved)
    if before is None:
        raise Stale(library.damaged_labels([path]) + " The hold stays.")
    if revision is not None and revision != saved["revision"]:
        raise Stale("Refresh the stale revision.")
    root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    if catalog.is_retired(index, volume):
        return release_retired(index, home, db, uid, before, apply, drives)
    reason = "Without volume {}, nobody can tell if this clip is still there."
    need(index, home, [volume], reason, drives=drives)
    if not root or not root["complete"] or not catalog.online(root):
        raise Stale(
            f"Connect the drive of volume {brief(volume)} and finish a scan first. Until then "
            "pyvidsort cannot tell whether this clip is still there, so its hold stays."
        )
    spelled, current, stamp = shown(index, root, path)
    for clip in index.execute(
        "SELECT path,stamp FROM clips WHERE root=? ORDER BY path<>?, path", (volume, spelled)
    ):
        # It could be the file with this hold.
        if catalog.saved_stamp(clip["stamp"]) is None:
            raise Stale(damaged_entry(volume, clip["path"]) + " The hold stays.")
    found = holders(index, db, volume, path)
    others = [holder for holder in found if holder["id"] != uid]
    own = [hold for holder in found if holder["id"] == uid for hold in holder["holds"]]
    if current == uid or not own:
        lines = [
            f"{uid} is the clip in the list at {brief(path)}. --earlier ends only holds of versions "
            "that are not in the list."
            if current == uid
            else f"{uid} has no hold."
        ]
        if own:
            lines.append("To take back the holds of this clip:")
            ends = [ENDS[hold["kind"]].format(uid).split() for hold in own]
            lines += ["  " + commands.command(*words) for words in ends]
        lines += entries([holder for holder in others if holder["is"] != "listed"])
        raise Stale(Lines(*lines))
    row, labels = next(live(db, uid=uid))
    try:
        there, now = on_disk(root, spelled)
        renamed = there != spelled
        if renamed and not current:
            spelled, current, stamp = shown(index, root, there)
        if (current or renamed) and (now != stamp or spelled != there):
            reason = "changed after" if current else "is not in the list of"
            raise Stale(
                f"The file at {brief(there)} {reason} the last scan. Scan the volume again first, "
                "with this folder. The hold stays."
            )
        if current and uid in history(db, [current])[0]:
            state = "replaced"
        elif now is None:
            state = "missing"
        else:
            state = compare(root, spelled, row, now, Budget(None))
            if state in LEFT and is_copy(root, spelled, row, now):
                state = "copy"
    except OSError as exc:
        raise Stale(
            f"Could not read the file at {brief(path)}, so pyvidsort cannot tell whether it is "
            f"the same recording. The hold stays. {exc.strerror or exc}"
        ) from exc
    if state not in FOUND:
        if spelled == path:
            raise Stale(
                f"The file at {brief(path)} is still the recording with this hold. Scan the volume "
                "again, with this folder. Then the hold is on the listed clip, and you can take it "
                "back there."
            )
        state = "replaced"
    same, same_id = other_path(index, root, row, spelled)
    elsewhere = []
    if catalog.retired(index, volume):
        from .retire_volume import protected_by_hold

        elsewhere = protected_by_hold(index, home, db, volume, uid, drives)
    entries_there, damaged = quarantined(index, home, root, path)
    after = without_holds(before, labels)
    described = {
        "action": "end",
        "holds": own,
        "file": state,
        "current_id": current,
        "current_path": spelled if current else None,
        "current_held": is_held(db, current),
        "listed_as": same,
        "listed_as_id": same_id,
        "listed_as_held": is_held(db, same_id),
        "other_paths_checked": bool(same) or catalog.saved_stamp(row["stamp"]) is not None,
        "quarantine": [entry["id"] for entry in entries_there if entry["here"]],
        "quarantine_elsewhere": [
            {key: entry[key] for key in ("id", "path")}
            for entry in entries_there
            if not entry["here"]
        ],
        "quarantine_checked": damaged is None,
        "quarantine_damage": damaged,
        "other_holds": [holder["id"] for holder in others],
        "protects_elsewhere": elsewhere,
    }
    return {**change(db, row, before, after, RELEASED, apply), "earlier_hold": described}


def without_holds(before, labels):
    """Return the labels after the end of all holds."""
    after = {**copy.deepcopy(before), "favorite": False, "project_hold": False, "range_hold": False}
    if any(name[:2] == ("hold", "choice") for name in labels):
        # The reason belongs to the choice that this ends. The history keeps it.
        after.update(choice="undecided", reason="")
    return after


def release_retired(index, home, db, uid, before, apply, drives):
    """End the holds of a clip whose volume was retired. No list and no drive can tell more."""
    from .retire_volume import protected_by_hold

    found = next(live(db, uid=uid, only_held=True), None)
    if not found:
        raise Stale(f"{uid} has no hold.")
    row, labels = found
    described = {
        "action": "end",
        "holds": holds(labels, history(db, [uid])[1]),
        "file": "retired",
        "current_id": None,
        "current_path": None,
        "current_held": False,
        "listed_as": None,
        "listed_as_id": None,
        "listed_as_held": False,
        "other_paths_checked": True,
        "quarantine": [],
        "quarantine_elsewhere": [],
        "quarantine_checked": True,
        "quarantine_damage": None,
        "other_holds": [],
        "protects_elsewhere": protected_by_hold(index, home, db, row["volume"], uid, drives),
    }
    result = change(db, row, before, without_holds(before, labels), RELEASED, apply)
    return {**result, "earlier_hold": described}


def change(db, row, before, after, origin, apply):
    """Change one version that need not be in the list. Nothing can fail after the change."""
    batch = secrets.token_hex(12) if apply else None
    item = {key: row[key] for key in ("id", "volume", "path", "revision")}
    result = library.outcome([({**item, "data": before}, after)], batch)
    if origin == RELEASED:
        result.update(library.cleared_reasons([({**item, "data": before}, after)]))
    if apply:
        with db:
            place = row["id"], row["volume"], row["path"], row["revision"] + 1
            library.write(db, *place, before, after, batch, origin)
    return result


def hold_again(db, released, apply):
    """Undo a release. This only adds a hold, so it does not need the drive."""
    row = db.execute("SELECT * FROM library WHERE id=?", (released["id"],)).fetchone()
    if row["revision"] != released["revision"]:
        raise Stale(
            "This version changed after the release, by you or by a scan that moved its labels. "
            + ON_LISTED
        )
    before, now = library.saved_labels(released["before_data"]), library.saved_labels(row["data"])
    if now is None:
        raise Stale(library.damaged_labels([row["path"]]))
    if before is None:
        raise Stale(library.damaged_history([row["path"]], ON_LISTED))
    described = holds(split(before), history(db, [row["id"]])[1])
    result = change(db, row, now, before, "undo", apply)
    return {**result, "earlier_hold": {"action": "undo", "holds": described}}


def protect(uid, held, ended):
    """Say how to keep a clip that this release can leave without a hold."""
    if held:
        return "  That clip has its own hold, which stays."
    when = "To protect that clip" if ended else "If you need that clip, first give it its own hold"
    return f"  {when}: {commands.command('decide', uid, '--keep')}"


def describe_release(data):
    """Say what a release or its undo does, what is at the path now and what comes next."""
    hold, (item,) = data["earlier_hold"], data["items"]
    command = release_command(item["id"])
    if hold["action"] == "undo":
        lines = [f"  Holds again: {told(entry)}" for entry in hold["holds"]]
        return [*lines, f"To look at it and end it again: {command}"]
    verb = "Ended" if data["applied"] else "Ends"
    lines = [f"  {verb}: {told(entry)}" for entry in hold["holds"]]
    lines.append("  " + FOUND[hold["file"]])
    if hold["current_id"]:
        # A drive that ignores case also leads to a clip that was renamed.
        renamed = catalog.name_key(hold["current_path"]) != catalog.name_key(item["path"])
        name = f" {brief(hold['current_path'])}" if renamed else ""
        lines.append(f"  Clip in the list: {hold['current_id']}{name}")
        if hold["file"] in ("copy", "unchecked", "replaced"):
            lines.append(protect(hold["current_id"], hold["current_held"], data["applied"]))
    elif hold["file"] != "retired":
        lines.append("  The last scan did not list a clip at this path.")
    for clip in hold.get("protects_elsewhere", ())[:5]:
        place = "in quarantine from " if clip["id"] is None else ""
        name = f"{place}{brief(clip['path'])} of volume {brief(clip['volume'])}"
        lines.append(
            f"  This hold {'no longer protects' if data['applied'] else 'protects'} {name}."
        )
        if clip["id"]:
            lines.append(protect(clip["id"], clip["held"], data["applied"]))
    if more := hold.get("protects_elsewhere", ())[5:]:
        lines.append(f"  {len(more)} more such clips.")
    if hold["listed_as"]:
        lines.append(
            f"  The same file is in the list as {brief(hold['listed_as'])}. A hold stays with its "
            "path, so do not rely on this one there."
        )
        lines.append(protect(hold["listed_as_id"], hold["listed_as_held"], data["applied"]))
    elif not hold["other_paths_checked"]:
        lines.append(
            "  pyvidsort cannot tell whether the recording with this hold is in the list under "
            "another path."
        )
    if hold["file"] != "replaced":
        lines.append("  " + COMES_BACK)
    if hold["quarantine"]:
        lines.append(
            f"  In quarantine from this path: {', '.join(hold['quarantine'][:3])}"
            + (f" and {len(hold['quarantine']) - 3} more" if hold["quarantine"][3:] else "")
            + ". Holds at this path also block the purge. A restore does not bring this hold back."
        )
    elsewhere = hold["quarantine_elsewhere"]
    for entry in elsewhere[:3]:
        lines.append(
            f"  The same recording is in quarantine from {brief(entry['path'])}: {entry['id']}. "
            "This hold also blocks its purge. A restore does not bring this hold back."
        )
    if elsewhere[3:]:
        lines.append(f"  {len(elsewhere) - 3} more such entries in quarantine.")
    if not hold["quarantine_checked"]:
        lines.append(
            f"  {hold['quarantine_damage']} is damaged, so pyvidsort cannot tell whether this "
            "recording is in quarantine."
        )
    if hold["other_holds"]:
        lines.append(f"  Other versions with a hold at this path: {len(hold['other_holds'])}")
    if not data["applied"]:
        lines.append(f"To end this hold: {command} --revision {item['revision']} --apply")
    return lines
