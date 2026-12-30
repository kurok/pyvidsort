"""Remember why the last scan of a volume did not finish, and say why a volume cannot be used.

A scan saves its options before it reads the folder, so also a killed scan leaves a command that
repeats it. This only explains a refusal. The catalog alone decides whether a scan is complete.
So a damaged table never stops a scan.
"""

import errno
import glob
import json
import os
import sqlite3

from . import catalog, commands

# An earlier pyvidsort ignores this table, so the version of the catalog stays the same.
TABLE = """CREATE TABLE IF NOT EXISTS incomplete (
    root TEXT PRIMARY KEY, generation INTEGER NOT NULL, report TEXT NOT NULL
) WITHOUT ROWID"""
DENIED = (errno.EACCES, errno.EPERM)
# A message names this many folders or clips and counts the others.
NAMED = 5


class Unusable(ValueError):
    """A refusal that says why a volume cannot be used. JSON reports include the details."""

    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def names(paths, total=None):
    more = (total or len(paths)) - len(paths[:NAMED])
    return ", ".join(map(repr, paths[:NAMED])) + (f" and {more} more" if more else "")


def save(db, volume, generation, options, stopped=None, unread=()):
    """Save the options of a scan that has not finished, and what stopped it. Return them too."""
    report = {
        "options": options,
        "stopped": stopped,
        "unread": [{key: entry[key] for key in ("path", "errno")} for entry in unread[:NAMED]],
        "unread_count": len(unread),
    }
    try:
        db.execute(TABLE)
        with db:
            db.execute(
                "INSERT OR REPLACE INTO incomplete VALUES(?,?,?)",
                (volume, generation, json.dumps(report)),
            )
    except sqlite3.Error:
        pass
    return report


def forget(db, volume):
    """Call this after a scan is complete. A row that stays has no effect on a complete volume."""
    try:
        with db:
            db.execute("DELETE FROM incomplete WHERE root=?", (volume,))
    except sqlite3.Error:
        pass


def saved(db, root):
    """Return what the last scan of a volume saved, or None if nobody knows or it is damaged."""
    try:
        # An earlier pyvidsort can have scanned the volume since then.
        row = db.execute(
            "SELECT report FROM incomplete WHERE root=? AND generation=?",
            (root["name"], root["generation"]),
        ).fetchone()
    except sqlite3.Error:
        return None
    report = catalog.saved(row["report"]) if row else None
    try:
        options, unread = report["options"], report["unread"]
        good = (
            isinstance(report["stopped"], (str, type(None)))
            and type(report["unread_count"]) is int
            and all(
                isinstance(entry["path"], str) and type(entry["errno"]) in (int, type(None))
                for entry in unread
            )
            and isinstance(options["folder"], str)
            and options["profile"] in ("inventory", "light", "deep")
            and type(options["threads"]) is int
            and all(isinstance(pattern, str) for pattern in options["exclude"])
        )
        good = good and {"recursive", "include_edits", "confirm_root"} <= options.keys()
    except (TypeError, ValueError, LookupError, AttributeError):
        good = False
    return report if good else None


def repeat(volume, options, place=(), profile=None, exclude=()):
    """Return the command that repeats a scan, or None if a name in it cannot be typed.

    It never has --confirm-root. Another drive can be at the same path now, and only a person can
    tell. A device number is no proof, because it changes and another drive can get the same one.
    """
    words = ["scan", options["folder"]]
    if options["recursive"] is not None:
        words.append("-r" if options["recursive"] else "--no-recursive")
    words += commands.option("--volume", volume)
    # A check of pictures needs the durations, which an inventory scan does not read.
    chosen = options["profile"] if options["profile"] != "inventory" else profile or "inventory"
    if chosen != "inventory":
        words += ["--profile", chosen]
    if options["threads"] != 1:
        words += ["--threads", str(options["threads"])]
    for pattern in [*options["exclude"], *exclude]:
        words += commands.option("--exclude", pattern)
    words += ["--include-edits"] if options["include_edits"] else []
    return commands.exact(*words, *place)


def cause(report):
    """Say what the scan could not do."""
    parts = []
    if report["unread"]:
        found = names([entry["path"] for entry in report["unread"]], report["unread_count"])
        denied = all(entry["errno"] in DENIED for entry in report["unread"])
        parts.append(
            f"This account has no access to {found}."
            if denied
            else f"The scan could not read {found}."
        )
    if report["stopped"]:
        parts.append(f"The scan stopped early: {report['stopped'].rstrip('.')}.")
    return " ".join(parts) or "The scan was interrupted."


def steps(volume, report, place=(), profile=None):
    """Say how to finish the scan, one step in each line. Every printed command works as it is."""
    options, unread = report["options"], report["unread"]
    numbers = {entry["errno"] for entry in unread}
    paths = [entry["path"] for entry in unread]
    it, its = ("it", "Its") if report["unread_count"] == 1 else ("them", "Their")
    first = "To finish the scan"
    if numbers & {*DENIED}:
        first = f"Allow access to {it}, then scan again"
    elif unread:
        first = "Check the drive, then scan again"
    again = repeat(volume, options, place, profile)
    lines = []
    if options["confirm_root"]:
        if first == "To finish the scan":
            first = "Check the drive, then scan again"
        lines.append(
            "That scan had --confirm-root. A command below does not have it, so it stops if this is "
            "not the folder and drive in the list. Add --confirm-root yourself, but only if you are "
            "sure that this is the same drive."
        )
    lines.append(f"{first}: {again or 'repeat it with the same folder and options'}")
    # The scan needs its own folder. A path that has disappeared needs no option.
    if (
        unread
        and report["unread_count"] == len(unread)
        and options["folder"] not in paths
        and numbers != {errno.ENOENT}
    ):
        other = repeat(volume, options, place, profile, map(glob.escape, paths))
        lines.append(
            f"Or leave {it} out. {its} clips then leave the list: "
            + (other or "repeat the scan and add --exclude")
        )
    elif report["unread_count"] > len(unread):
        lines.append("Or leave folders out with --exclude. Their clips then leave the list.")
    return lines


def describe(data, place=()):
    """Say after a scan why it is not complete. Empty when it is."""
    report = data.get("incomplete")
    if not report:
        return []
    listed = data["catalog_entries"]
    clips = {0: "no clips", 1: "1 clip"}.get(listed, f"{listed} clips")
    return [
        f"This scan is incomplete. {cause(report)}",
        (
            f"It does not show what the folder holds. The catalog lists {clips} of this volume. Until "
            "a scan is complete, pyvidsort does not compare or clean up this volume."
        ),
        *steps(data["volume"], report, place),
    ]


def usable(db, volume, home, profile=None):
    """Return a volume that is connected and completely scanned. Refuse any other one."""
    place = commands.place(home) if home else []
    root = db.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    if not root:
        raise Unusable(
            f"Unknown volume {volume!r}. Check the name, or scan its folder first. To list the volumes: "
            + commands.command("catalog", "stats", *place),
            cause="unknown",
            volume=volume,
        )
    if home is None:
        online = catalog.online(root)
    else:
        from .review import need

        online = need(db, home, [volume], "Check volume {} before reading its recordings.")[volume]
    if root["complete"] and online:
        return root
    report = None if root["complete"] else saved(db, root)
    details = {"volume": volume, "folder": root["path"]}
    lines = []
    if report:
        details.update(
            stopped=report["stopped"],
            unread=[entry["path"] for entry in report["unread"]],
            unread_count=report["unread_count"],
        )
        lines = steps(volume, report, place, profile)
    # A scan with --confirm-root changes the saved folder only at its end.
    moved = report and report["options"]["confirm_root"]
    if not online and not (moved and os.path.isdir(report["options"]["folder"])):
        text = f"Volume {volume!r} is offline. "
        if os.path.isdir(root["path"]):
            text += (
                f"Another folder or drive is at {root['path']!r}, or its device number has "
                "changed. Check the drive, then scan it again. The scan says what to do next."
            )
        elif root["complete"]:
            text += (
                f"Its folder {root['path']!r} cannot be reached. Connect the drive, then repeat "
                "this command. If the folder has moved, scan it there with --confirm-root."
            )
        else:
            text += (
                f"Its folder {root['path']!r} cannot be reached, and its last scan is incomplete. "
                "Connect the drive, then finish the scan."
            )
            text = commands.Lines(f"{text} {cause(report)}" if report else text, *lines)
        raise Unusable(text, cause="offline", scan_complete=bool(root["complete"]), **details)
    text = f"The last scan of volume {volume!r} is incomplete. "
    if not report:
        text += f"Scan {root['path']!r} again with the same options."
    else:
        text = commands.Lines(text + cause(report), *lines)
    raise Unusable(text, cause="incomplete", **details)
