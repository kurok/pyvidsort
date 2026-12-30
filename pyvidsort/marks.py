"""List, end and restore single marks of the segment review.

A mark belongs to the exact files that a person saw, so it never moves to a changed clip. The
review then does not show it, but a Keep mark or a reference can still block cleanup. Here a person
can end one such mark, as Clear does in the review. Nothing else ends a mark.
"""

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing

from . import catalog, commands, wording
from .commands import Lines, command, history
from .holds import brief, readonly
from .mounts import Drives
from .review import CleanupGuards, Decisions, Session, Stale, saved_evidence, still_waiting
from .versions import names

PREFIX = "mark-"
UNREADABLE = (sqlite3.Error, LookupError, TypeError, ValueError, AttributeError, RecursionError)
ACTIVE = """SELECT m.*, c.volume, c.evidence FROM marks m
    LEFT JOIN mark_context c ON c.segment=m.segment
    WHERE m.revision=(SELECT MAX(revision) FROM marks WHERE segment=m.segment)"""
# What the last scan says about the files of a mark. Only the first state shows it in the review.
STATES = {
    "shown": "The files of this mark have not changed. The segment review can clear it too.",
    "details": "The file details of this clip changed after the mark, so the segment review does "
    "not show it.",
    "changed": "The file at this path has changed or is another recording. The segment review does "
    "not show this mark.",
    "missing": "The last scan did not list a clip at this path.",
    "root": "The folder of this volume has another place or device number now, or the volume is not "
    "in the catalog. The segment review does not show this mark.",
    "entry": "The list has a damaged entry for this clip. Scan the volume again.",
    "reference": "The clip has not changed, but its reference or an LRF file has. No plan of this "
    "volume works until you end this mark.",
    "damaged": "This mark is damaged, so pyvidsort cannot tell what it protects. No cleanup of "
    "any volume works until you end it.",
    "unmapped": "An earlier pyvidsort saved this mark without its clip, so pyvidsort cannot tell "
    "what it protects. No cleanup works until you end it or open its ranked review again.",
}


def seconds(interval):
    start, end = map(float, interval)
    return f"{start:.3f}–{end:.3f} s"


def name_of(segment):
    """Return the ID of a mark. A damaged key gets one that a person can type too."""
    name = str(segment)
    if not re.fullmatch("[0-9a-f]{32,}", name):
        name = hashlib.sha256(name.encode(errors="backslashreplace")).hexdigest()
    return PREFIX + name[:32]


def read(row):
    """Return what a mark says. One without readable evidence names no clip."""
    mark = {
        "id": name_of(row["segment"]),
        "volume": row["volume"],
        "path": None,
        "choice": str(row["choice"]),
        "range": None,
        "references": [],
        "revision": row["revision"],
        "set_utc": str(row["created"]),
    }
    if row["evidence"] is None:
        return mark, None
    try:
        data = saved_evidence(row["evidence"])
        first, *others = [
            {"path": data["sources"][card["id"]]["path"], "range": card["interval"]}
            for card in data["item"]["cards"]
        ]
        cut = [row["start"], row["end"]] if row["choice"] == "trim" else first["range"]
        seconds(cut)
    except UNREADABLE:
        return mark, None
    mark.update(path=first["path"], range=cut, references=others)
    return mark, data


def told(mark):
    """Name a mark in one line: its clip, what it says and when a person set it."""
    # A damaged mark can have control characters in each saved word.
    choice, when = map(wording.safe, (mark["choice"].capitalize(), mark["set_utc"]))
    if mark["path"] is None:
        return f"Unknown clip · {choice}, set {when} UTC"
    text = f"{brief(mark['path'])} · {choice} {seconds(mark['range'])}"
    for side in mark["references"]:
        text += f", reference {brief(side['path'])} {seconds(side['range'])}"
    return f"{text}, set {when} UTC"


def listing(volume, place=()):
    return history(volume, "--marks", place=place)


def found_marks(home, keys):
    """Read only the marks with these keys. The refusal stands, also if nobody can read them."""
    found = {}
    if not keys:
        return found
    try:
        with closing(readonly(home / "review.sqlite")) as db:
            for key in dict.fromkeys(keys):
                row = db.execute(f"{ACTIVE} AND m.segment=?", (key,)).fetchone()
                if row and row["choice"]:
                    found[key] = read(row)[0]
    except UNREADABLE:
        return {}
    return found


def blockers(home, volume, keys):
    """Name the marks behind a refusal, each with the command that shows it and can end it."""
    place = commands.place(home)
    keys = list(dict.fromkeys(keys))
    found = found_marks(home, keys[:3])
    if not found:
        return ""
    lines = [""]
    for mark in found.values():
        lines += ["  " + told(mark), "    " + command("tag", "release", mark["id"], *place)]
    if keys[3:]:
        lines.append(f"  {len(keys) - 3} more.")
    lines.append("The command shows the mark and changes nothing. With --apply, it ends the mark.")
    lines.append(f"To list all marks: {listing(volume, place)}")
    return Lines(*lines)


def on_page(home, blocked):
    """Say for each clip which mark blocks it, in one line that ends with a command.

    The page can have many clips, so take the keys of all of them and read the marks once.
    """
    found = found_marks(home, [keys[0] for keys in blocked.values()])
    lines, place = {}, commands.place(home)
    for clip, keys in blocked.items():
        mark, count = found.get(keys[0]), len(set(keys))
        if not mark:
            show = listing(None, place)
            lines[clip] = f"Blocked by an earlier mark. To list all marks, run: {show}"
            continue
        more = f" This is 1 of {count:,} such marks." if count > 1 else ""
        lines[clip] = (
            f"Blocked by an earlier mark: {told(mark)}.{more} To look at this mark and end it, "
            f"run: {command('tag', 'release', mark['id'], *place)}"
        )
    return lines


def state_of(index, root, mark, data):
    """Compare the files of a mark with the list, as a plan does when it opens the mark again."""
    if data is None:
        return "unmapped" if mark["volume"] is None else "damaged"
    if not root or any(root[k] != v for k, v in data["root"].items()):
        return "root"
    fits = []
    for card in data["item"]["cards"]:
        source = data["sources"][card["id"]]
        row = index.execute(
            "SELECT stamp,lrf FROM clips WHERE root=? AND path=?", (root["name"], source["path"])
        ).fetchone()
        now = catalog.saved_stamp(row["stamp"]) if row else None
        if fits:  # The clip itself has not changed.
            pass
        elif not row:
            return "missing"
        elif now is None:
            return "entry"
        elif row["stamp"] != source["stamp"]:
            old = catalog.saved_stamp(source["stamp"])
            return "details" if old[:4] == now[:4] else "changed"
        try:
            same = row and catalog.saved_lrf(row["lrf"]) == source.get("companion")
        except ValueError:
            return "entry"
        fits.append(bool(same) and row["stamp"] == source["stamp"])
    return "shown" if all(fits) else "reference"


def protected_by(index, guards):
    """Return by key the listed clips that a mark keeps out of cleanup, as a plan finds them.

    Return None if a mark or the journal is damaged, or if the volume does not answer. Then nobody
    knows, and every cleanup stops.
    """
    found = defaultdict(list)
    try:
        guards.refresh()
        marked = guards.intervals()
        for path, stamp in index.execute(
            "SELECT path,stamp FROM clips WHERE root=? ORDER BY path",
            (guards.session.root["name"],),
        ).fetchall():
            state = catalog.saved_stamp(stamp)
            if state and tuple(state[:4]) in marked:
                for key, *_ in guards.marks_on(path, [(path, state)], []):
                    if path not in found[key]:
                        found[key].append(path)
    except UNREADABLE:
        return None
    return found


def with_lrf(path, state, lrf):
    """Return the files that move together with a clip, as the check gets them."""
    files = [(path, state)]
    if lrf:
        files.append((lrf["path"], json.loads(lrf["stamp"])))
    return files


def is_kept_by(guards, root, key, path, files, purge=False, gone=False):
    """Say whether a plan or purge refuses a file and names this mark of another volume."""
    keys = guards.mark_keys(root["name"])
    if not any(key in keys.get(tuple(state[1:4]), ()) for _, state in files):
        return False
    # The mark of a retired volume needs no folder of it.
    if any(volume["name"] == root["name"] for volume in guards.retired()):
        return True
    return guards.overlaps(root, path, files, guards.chain(path), purge, gone)


def protected_elsewhere(index, home, volumes, drives):
    """Return by key the clips of other volumes that the marks of these volumes keep.

    The same files can be in two volumes, for example with a second mount. Return None if a
    damaged entry or mark hides this, or if a volume does not answer.
    """
    found = defaultdict(list)
    names = [name for (name,) in index.execute("SELECT name FROM roots ORDER BY name")]
    if not names or not set(volumes) - {names[0]} and len(names) < 2:
        return found
    try:
        first = CleanupGuards(Session.recovery(index, home, names[0]), drives=drives)
        first.refresh()
        states = {volume: first.mark_keys(volume) for volume in volumes}
        for name in names:
            guards = None
            for path, stamp, lrf in index.execute(
                "SELECT path,stamp,lrf FROM clips WHERE root=? ORDER BY path", (name,)
            ).fetchall():
                state = catalog.saved_stamp(stamp)
                if state is None:
                    return None
                files = with_lrf(path, state, catalog.saved_lrf(lrf))
                same = [tuple(state[1:4]) for _, state in files]
                for volume, keys in states.items():
                    marked = [key for state in same for key in keys.get(state, ())]
                    if volume == name or not marked:
                        continue
                    if not guards:
                        guards = CleanupGuards(Session.recovery(index, home, name), drives=drives)
                        guards.refresh()
                        roots = {root["name"]: root for root in guards.other_roots()}
                    # The mark of a retired volume needs no folder of it.
                    if any(retired["name"] == volume for retired in guards.retired()) or (
                        guards.overlaps(
                            roots[volume], path, files, guards.chain(path), False, False
                        )
                    ):
                        for key in dict.fromkeys(marked):
                            found[key].append({"volume": name, "path": path})
    except UNREADABLE:
        return None
    return found


def active(index, home, db, volume=None, elsewhere=False, drives=None):
    """Yield the key of each mark that nobody cleared, and what it says and does now."""
    drives = drives or Drives(home)
    roots = {row["name"]: row for row in index.execute("SELECT * FROM roots")}
    protects = {}
    # A mark without its clip stops the cleanup of every volume.
    rows = [
        row
        for row in db.execute(ACTIVE).fetchall()
        if row["choice"] and (volume is None or row["volume"] in (volume, None))
    ]
    others = {}
    if elsewhere:
        volumes = {row["volume"] for row in rows if row["volume"]}
        volumes = {name for name in volumes if name in roots or catalog.retired(index, name)}
        others = protected_elsewhere(index, home, volumes, drives)
    for row in rows:
        mark, data = read(row)
        root = roots.get(mark["volume"])
        if root and root["name"] not in protects:
            guards = CleanupGuards(Session.recovery(index, home, root["name"]), drives=drives)
            protects[root["name"]] = protected_by(index, guards)
        known = protects[root["name"]] if root else {}
        mark["state"] = state_of(index, root, mark, data)
        # None means that a damaged mark hides what the marks of this volume protect.
        unknown = data is None or known is None
        mark["protects"] = None if unknown else known.get(row["segment"], [])
        if elsewhere:
            unknown = unknown or others is None
            mark["protects_elsewhere"] = None if unknown else others.get(row["segment"], [])
        if unknown and data is not None:
            tell_silent(mark, drives, roots.values())
        yield row["segment"], mark


def tell_silent(mark, drives, roots):
    """Add the volumes that did not answer, because they can hide what a mark protects."""
    if names := drives.missed(roots):
        mark["unanswered"] = names


def overview(index, home, db, volume=None, place=()):
    """List all marks that nobody cleared. Those that the review does not show come first."""
    Decisions(home)
    if volume is not None and not catalog.is_known(index, volume):
        raise ValueError("Unknown volume.")
    marks = [mark for _, mark in active(index, home, db, volume, elsewhere=True)]
    for mark in marks:
        mark["command"] = command("tag", "release", mark["id"], *place)
    marks.sort(key=lambda m: (m["state"] == "shown", m["volume"] or "", m["path"] or "", m["id"]))
    return {"files": len(marks), "marks": marks}


def find(db, uid):
    """Return the saved row of a mark ID, and the revision that a batch ID adds to it."""
    name, number = re.fullmatch(PREFIX + r"(.*?)(?:-([0-9]{1,9}))?", uid, re.DOTALL).groups()
    keys = [
        key
        for (key,) in db.execute("SELECT DISTINCT segment FROM marks")
        if name and name_of(key) == PREFIX + name
    ]
    if len(keys) != 1:
        raise Stale(
            f"{'More than one mark has' if keys else 'No mark has'} the ID {brief(uid)}. "
            f"{listing(None)} lists them."
        )
    row = db.execute(f"{ACTIVE} AND m.segment=?", keys).fetchone()
    return row, number and int(number)


def quarantine_mark(guards, root, key, target, files, cuts, gone=False):
    """Check for one mark, using the purge rules for its volume and the target's volume."""
    if guards.session.root["name"] == root["name"]:
        found = guards.marks_on(target, files, cuts, purge=True, gone=gone)
        return any(k == key for k, *_ in found)
    return is_kept_by(guards, dict(root), key, target, files, purge=True, gone=gone)


def in_quarantine(index, home, root, key, drives):
    """Return the quarantine entries whose purge a mark blocks, those that it is part of, and
    whether all of them could be read."""
    from .purge import archived_state, earlier_states, purge_target
    from .quarantine import FINISHED, damaged_dependencies, journal_volume, operations
    from .review import is_gone

    blocks, part, checked = [], [], True
    # The same files can be in quarantine of another volume.
    for place in index.execute("SELECT * FROM roots ORDER BY name").fetchall():
        own = place["name"] == root["name"]
        guards = CleanupGuards(Session.recovery(index, home, place["name"]), drives=drives)
        try:
            guards.refresh()
            records = list(operations(home / "cleanup.sqlite", journal_volume(place)))
            masters = {r["id"]: r for r in records if not r.get("damaged")}
            if damaged_dependencies(records):
                checked = False
            connected = None

            for record in records:
                edit = record["state"] == "restored" and record.get("output")
                if record["state"] in FINISHED and not edit:
                    continue
                if record.get("damaged"):
                    checked = False
                    continue
                state, target, known = purge_target(record)
                if state == "applied" and key in (record.get("decisions") or ()):
                    part.append(record["id"])
                master = masters.get(record.get("master_id"))
                if record.get("master_id") and not master:
                    checked = False
                if master and master["state"] in ("missing", "purged"):
                    path, identity = master["path"], master["original"]
                    if quarantine_mark(
                        guards, root, key, path, [(path, identity)], [], gone=is_gone(master)
                    ):
                        blocks.append(record["id"])
                        continue
                cuts = record["cuts"] if state == "applied" and record["output"] else []
                if own:
                    marked = guards.intervals(by_number=True).get(tuple(known[:2]), ())
                    candidate = any(k == key for k, *_ in marked)
                else:
                    keys = guards.mark_keys(root["name"])
                    candidate = any(
                        key in keys.get(tuple(proof[1:4]), ())
                        for _, proof in with_lrf(target, known, record.get("companion"))
                    )
                if not candidate:
                    continue
                if connected is None:
                    connected = drives.connected([place], still_waiting)[place["name"]]
                    if connected is None:
                        checked = False
                        connected = False
                if connected and state in ("applied", "restored"):
                    try:
                        live = archived_state(guards.session, record, state)
                        if live[:4] == known[:4]:
                            known = live
                    except (OSError, Stale):
                        # The saved state is still evidence if the operation was interrupted.
                        checked = False
                files = with_lrf(target, known, record.get("companion"))
                earlier = earlier_states(record, known)
                if None in earlier or any(old[:4] != known[:4] for old in earlier if old):
                    checked = False
                    earlier = [old for old in earlier if old and old[:4] == known[:4]]
                files[1:1] = [(target, old) for old in earlier]
                if quarantine_mark(guards, root, key, target, files, cuts):
                    blocks.append(record["id"])
        except (*UNREADABLE, Stale):
            checked = False
    return blocks, part, checked


def release(index, home, db, uid, *, revision=None, apply=False, place=()):
    """End one mark, as Clear does in the review. Its history and all other marks stay."""
    store = Decisions(home)
    row, number = find(db, uid)
    if number is not None:
        raise Stale(f"{brief(uid)} is a batch ID. Use it with tag undo.")
    if not row["choice"]:
        undo = command("tag", "undo", f"{uid}-{row['revision']}", *place, "--apply")
        raise Stale(Lines("This mark has ended already. To undo this:", f"  {undo}"))
    if revision is not None and revision != row["revision"]:
        raise Stale("Refresh the stale revision.")
    key = row["segment"]
    drives = Drives(home)
    marks = active(index, home, db, elsewhere=True, drives=drives)
    mark = next(mark for found, mark in marks if found == key)
    root = index.execute("SELECT * FROM roots WHERE name=?", (mark["volume"],)).fetchone()
    known = root or mark["volume"] and catalog.retired(index, mark["volume"])
    blocks, part, checked = [], [], True
    if known:
        blocks, part, checked = in_quarantine(index, home, known, key, drives)
        if not checked:
            tell_silent(mark, drives, index.execute("SELECT * FROM roots ORDER BY name"))
    mark.update(
        action="end",
        online=bool(root) and drives.connected([root], still_waiting)[root["name"]],
        quarantine=blocks,
        quarantine_decisions=part,
        quarantine_checked=checked,
    )
    if apply:
        store.save(key, row["revision"], None, None)
        batch = f"{mark['id']}-{row['revision'] + 1}"
        mark["command"] = command("tag", "undo", batch, *place, "--apply")
        return {"files": 1, "applied": True, "batch": batch, "mark": mark}
    words = ("--revision", str(row["revision"]), *place, "--apply")
    mark["command"] = command("tag", "release", mark["id"], *words)
    return {"files": 1, "applied": False, "batch": None, "mark": mark}


def undo(index, home, db, batch, *, apply=False, place=()):
    """Set a mark again that a person ended. Its evidence did not change, so it says the same."""
    store = Decisions(home)
    row, number = find(db, batch)
    former = db.execute(
        "SELECT * FROM marks WHERE segment=? AND revision=?", (row["segment"], (number or 0) - 1)
    ).fetchone()
    if number is None or not former or not former["choice"]:
        raise Stale(f"No release of a mark has the batch ID {brief(batch)}.")
    if row["revision"] != number or row["choice"]:
        raise Stale(f"This mark changed after the release. {listing(None)} lists it if it is set.")
    trim = [former["start"], former["end"]] if former["choice"] == "trim" else None
    if apply:
        store.save(row["segment"], number, former["choice"], trim)
        found = active(index, home, db, elsewhere=True)
        mark = next(mark for key, mark in found if key == row["segment"])
        mark["command"] = command("tag", "release", mark["id"], *place)
    else:
        mark, _ = read({**{k: row[k] for k in ("volume", "evidence")}, **dict(former)})
        mark["command"] = command("tag", "undo", batch, *place, "--apply")
    mark["action"] = "undo"
    saved = f"{mark['id']}-{number + 1}" if apply else None
    return {"files": 1, "applied": apply, "batch": saved, "mark": mark}


def unclear(mark, what, damage):
    """Say why nobody knows something about a mark: a volume did not answer, or the damage."""
    if silent := mark.get("unanswered"):
        return f"  No answer came from {names(silent)}, so pyvidsort cannot tell {what}."
    return "  " + damage


def describe(mark):
    """Say what a mark does now."""
    lines = ["  " + STATES[mark["state"]]]
    if mark["protects"]:
        lines.append(f"  It blocks the cleanup of: {names(mark['protects'])}")
    elif mark["protects"] is None and mark["state"] not in ("damaged", "unmapped"):
        lines.append(
            unclear(
                mark,
                "which clips this mark protects",
                "Another mark or the journal is damaged, so pyvidsort cannot tell which clips this "
                "one protects.",
            )
        )
    if mark["protects_elsewhere"]:
        lines.append(f"  It blocks cleanup in other volumes too: {clips(mark)}")
    elif mark["protects_elsewhere"] is None and mark["protects"] is not None:
        lines.append(
            unclear(
                mark,
                "whether this mark blocks cleanup in other volumes",
                "A damaged entry or mark hides whether this one blocks cleanup in other volumes.",
            )
        )
    return lines


def clips(mark):
    """Name the clips of other volumes that a mark keeps."""
    found = mark["protects_elsewhere"]
    more = f" and {len(found) - 5} more" if found[5:] else ""
    return ", ".join(f"{clip['path']!r} of {clip['volume']!r}" for clip in found[:5]) + more


def display(data):
    """Print a list of marks, or the end or the return of one."""
    for mark in data.get("marks", []):
        print(mark["id"], brief(mark["volume"]) if mark["volume"] else "any volume", told(mark))
        print("\n".join(describe(mark)))
        print("  To look at it and end it:", mark["command"])
    if "mark" not in data:
        return
    mark, applied = data["mark"], data["applied"]
    if mark["action"] == "undo":
        print(f"  {'Set' if applied else 'Sets'} again: {told(mark)}")
        print("To look at it and end it again:" if applied else "To set it again:", mark["command"])
        return
    print(f"  {'Ended' if applied else 'Ends'}: {told(mark)}")
    if applied:
        if mark["protects"]:
            print("  It no longer blocks the cleanup of:", names(mark["protects"]))
        if mark["protects_elsewhere"]:
            print("  It no longer blocks cleanup in other volumes:", clips(mark))
    else:
        print("\n".join(describe(mark)))
        if not mark["online"]:
            state = "did not answer" if mark["online"] is None else "is not connected"
            print(f"  The drive {state}, so this is what the last scan found.")
    if mark["choice"] == "keep" or mark["references"]:
        print(
            "  If the recording comes back, for example from quarantine or from a backup, this mark "
            "no longer protects it."
        )
    if mark["choice"] != "keep" and mark["state"] in ("shown", "reference"):
        print("  The cut that this mark asks for ends too. No video file changes.")
    if mark["quarantine"]:
        verb = "blocked" if applied else "blocks"
        print(f"  It {verb} the purge from quarantine of: {', '.join(mark['quarantine'])}")
    if mark["quarantine_decisions"]:
        print(
            "  It is the decision behind these clips in quarantine:",
            ", ".join(mark["quarantine_decisions"]),
        )
        print("  Without this decision, you can only restore them. An undo does not change this.")
    if not mark["quarantine_checked"]:
        print(
            unclear(
                mark,
                "whether a clip in quarantine needs this mark",
                "A damaged entry hides whether a clip in quarantine needs this mark.",
            )
        )
    print("  All other marks and holds stay.")
    print("To undo:" if applied else "To end this mark:", mark["command"])


def standing(home, index, volume):
    """Return what each mark of a volume does now, by key. Never create the file of the marks."""
    path = home / "review.sqlite"
    if not path.exists():
        return {}
    with closing(readonly(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='mark_context'").fetchone():
            return {}
        marks = active(index, home, db, volume)
        return {key: mark for key, mark in marks if mark["volume"] == volume}


def left_behind(home, index, volume, before):
    """List the marks that a scan put out of sight or that protect less after it.

    A cleanup that carried out a mark has told the person already.
    """
    from .cleanup import carried_out
    from .quarantine import journal_volume, operations

    if not before:
        return []
    root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    done = carried_out(operations(home / "cleanup.sqlite", journal_volume(root)))
    found = []
    for key, mark in standing(home, index, volume).items():
        old = before.get(key)
        if not old or key in done:
            continue
        lost = []
        if mark["protects"] is not None:
            lost = sorted(set(old["protects"] or ()) - set(mark["protects"]))
        if lost or old["state"] == "shown" and mark["state"] != "shown":
            entry = {k: mark[k] for k in ("id", "path", "choice", "state", "protects")}
            found.append({**entry, "no_longer_protects": lost})
    return sorted(found, key=lambda mark: (mark["path"], mark["id"]))


def describe_scan(report, place=()):
    """Say after a scan which marks no longer fit their clips, and what this changes."""
    found = report.get("marks_to_review", [])
    if found is None:
        return ["Could not read the saved marks, so this scan cannot say whether they still fit."]
    if not found:
        return []
    paths = names(sorted({mark["path"] for mark in found}))
    fits, shown = "1 saved mark does", "it"
    if len(found) > 1:
        fits, shown = f"{len(found)} saved marks do", "them"
    text = f"{fits} not fit the listed files any more, and the segment review does not show {shown}"
    lines = [f"{text}: {paths}"]
    held = sorted({path for mark in found for path in mark["protects"] or ()})
    if held:
        lines.append(f"Such a mark still blocks the cleanup of: {names(held)}")
    lost = sorted({path for mark in found for path in mark["no_longer_protects"]} - set(held))
    if lost:
        lines.append(f"Such a mark does not protect the file at this path any more: {names(lost)}")
    lines.append(f"To list all marks and end one: {listing(report['volume'], place)}")
    return lines
