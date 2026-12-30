"""Let a person end a damaged journal entry. Nothing here moves or removes a file."""

import json
import os
import secrets
import sqlite3
import stat
import time
from contextlib import closing

from . import catalog, commands, flush, library, purge, versions, wording
from . import quarantine as storage
from .cleanup import exclusive
from .commands import Lines
from .review import CleanupGuards, Stale

TTL = 300
LISTED = 10
# These can stay in the folder. Every other name can be a clip or a hold.
LEFTOVERS = {"recovery.json", ".DS_Store"}
# The first scan after an entry was retired adds a row with its token. It has the last change and
# the last revision of each mark at that time. The table is in review.sqlite. So an older copy of
# that file has no such row, and needs a new scan.
STARTS = """CREATE TABLE IF NOT EXISTS review_starts (
    token TEXT PRIMARY KEY, change INTEGER, marks TEXT) WITHOUT ROWID"""


def told(session, name, *words):
    """Return a command that works for this volume and work folder, also at a new path."""
    volume = commands.option("--volume", session.root["name"])
    root = commands.option("--at-root", str(session.directory)) if moved(session) else []
    if name not in ("restore", "purge"):
        root = []
    if name == "decide":
        volume = []
    return commands.command(name, *volume, *words, *root, *commands.place(session.home))


def moved(session):
    """Say whether the person named another place of the drive with --at-root."""
    return session.saved_root is not session.root


def find(journal, handle):
    """Return the damaged entry with this ID or number, and what its text still says."""
    records = (r for r in journal.records() if handle in (r["id"], r.get("handle")))
    record = next(records, None)
    # Damage can leave an empty ID. An empty argument must not select that entry.
    if not record or not handle.strip():
        raise Stale("Unknown operation for this volume.")
    if not record.get("damaged"):
        raise Stale(
            f"Journal entry {handle} is not damaged, so it cannot be retired. Restore or purge it."
        )
    if record["state"] == storage.RETIRED:
        raise Stale(record["damaged"])
    saved = storage.saved_entries(journal.path, journal.volume)
    return record, next(text for _, text, number, _ in saved if number == record["number"])


def fingerprint(db, record):
    """Return the exact entry. Two damaged texts can say the same and still be different."""
    sql = "SELECT typeof(id),hex(id),typeof(data),hex(data) FROM operations WHERE rowid=?"
    return db.execute(sql, (record["number"],)).fetchone()


def names_in(session, folder):
    """List what is in a quarantine folder, except what pyvidsort and the Finder keep there."""
    with storage.directory(session, folder) as vault:
        return sorted(set(os.listdir(vault)) - LEFTOVERS)


def other_ids(journal, record):
    """Return the IDs of all other entries, including ones on other volumes."""
    with closing(storage.read_journal(journal.path)) as db:
        db.text_factory = lambda raw: raw.decode(errors="replace")
        return {
            str(run)
            for (run,) in db.execute(
                "SELECT CAST(id AS TEXT) FROM operations WHERE rowid!=?", (record["number"],)
            )
        }


def claimed_folder(session, name, ids):
    """Say whether another entry's ID claims this folder, also by a different case."""
    if name in ids:
        return True
    aliases = [run for run in ids if run.lower() == name]
    if not aliases:
        return False
    with storage.directory(session, storage.VAULT) as vault:
        folder = storage.info_at(vault, name)
        return folder is not None and any(
            alias is not None and os.path.samestat(folder, alias)
            for alias in (storage.info_at(vault, run) for run in aliases)
        )


def check_folders(session, journal, record):
    """Return the files of the entry that are still in quarantine, and why it cannot end yet."""
    folder, files, blocked = record["archive"], [], []
    if reason := other_drive(session, journal, record):
        blocked.append(reason)
    ids = other_ids(journal, record)
    folders = {
        r["archive"].rpartition("/")[2]
        for r in journal.records()
        if r.get("number") != record["number"]
    }
    name = folder.rpartition("/")[2]
    try:
        if folder != storage.VAULT:
            if claimed_folder(session, name, ids):
                blocked.append(
                    f"{folder!r} is claimed by the ID of another journal entry. "
                    "Leave this folder and the journal unchanged."
                )
                return names_in(session, folder), blocked
            if name in folders:
                blocked.append(
                    f"{folder!r} is named by another journal entry. "
                    "Leave this folder and the journal unchanged."
                )
                return names_in(session, folder), blocked
            files = names_in(session, folder)
            if files:
                blocked.append(
                    f"{folder!r} still has {listing(files)}. Copy each file to a safe place and "
                    "play the copy. Then move the file out of this folder into a new empty folder "
                    "outside quarantine. Names that start with a dot are hidden in Finder."
                )
        # A folder that was renamed, or one whose entry does not say its name.
        others = ids | folders | {name}
        for name in names_in(session, storage.VAULT):
            if name in others:
                continue
            place = f"{storage.VAULT}/{name}"
            with storage.directory(session, storage.VAULT) as vault:
                info = storage.info_at(vault, name)
            if info and stat.S_ISDIR(info.st_mode):
                left = names_in(session, place)
            else:
                left = [name]
            if left:
                files += [f"{place}/{name}" for name in left]
                blocked.append(
                    f"No journal entry names {place!r}, and it has {listing(left)}. This can be "
                    "the file of the damaged entry. Copy it to a safe place and play the copy. "
                    "Then move it out of the quarantine folder."
                )
    except FileNotFoundError:
        blocked.append(
            f"The quarantine folder {folder!r} is missing, so pyvidsort cannot tell where its file "
            "is. If someone moved the folder, put it back."
        )
    except OSError as exc:
        blocked.append(
            f"The quarantine folder {folder!r} cannot be read: {exc.strerror}. Check its access "
            "rights and the drive."
        )
    return files, blocked


def listing(names):
    more = f" and {len(names) - LISTED} more" if len(names) > LISTED else ""
    return ", ".join(map(repr, names[:LISTED])) + more


def check_partner(session, journal, record):
    """Return why another clip in quarantine still needs this entry. Empty if none does."""
    folder = record["archive"].rpartition("/")[2]
    records = journal.records()
    known = {r["id"] for r in records}
    for other in records:
        peer = other.get("master_id") or other.get("preview_id")
        if other["state"] in storage.FINISHED or not peer:
            continue
        # An entry without a readable ID can be the missing one.
        if peer == folder or folder == storage.VAULT and peer not in known:
            command = told(session, "restore", other["id"], "--apply")
            reason = f"{other['path']!r} is still in quarantine and belongs to this entry."
            return [Lines(f"{reason} Restore it first:", f"  {command}")]
    return []


def shows_drive(session, folder):
    """Say whether this quarantine folder is on this drive, with the recovery.json of its ID.

    The name of the folder is random, so a folder with this name alone can be made by hand.
    """
    try:
        with storage.directory(session, folder) as vault:
            saved = purge.read_manifest(vault)
    except (OSError, ValueError):
        return False
    run = folder.rpartition("/")[2]
    return isinstance(saved, dict) and (saved.get("id"), saved.get("archive")) == (run, folder)


def lost_folders(journal):
    """Return the folders that entries without a readable ID can have had, or None if unknown.

    The events of an entry still have its ID. If more entries than IDs are damaged, one of them
    can be on another drive without a trace.
    """
    with closing(storage.read_journal(journal.path)) as db:
        db.text_factory = lambda raw: raw.decode(errors="replace")
        ids = [run for (run,) in db.execute("SELECT id FROM operations")]
        seen = {run for (run,) in db.execute("SELECT id FROM events") if storage.is_run(run)}
    lost = sorted(seen.difference(run for run in ids if storage.is_run(run)))
    unreadable = sum(not storage.is_run(run) for run in ids)
    return [f"{storage.VAULT}/{run}" for run in lost] if len(lost) >= unreadable else None


def other_drive(session, journal, record):
    """Say why this can be another drive than the one of the entry. None if it is the right one.

    Another drive can have the same path and numbers, and also files of other entries. The file
    would then still be in quarantine on the real drive. So only the entry's own folder counts.
    """
    named = record["archive"] != storage.VAULT
    folders = [record["archive"]] if named else lost_folders(journal)
    start = (
        "Nothing on this drive shows that it is the one of this entry, so the file can still be in "
        "quarantine on another drive. "
    )
    if not folders:
        return start + "The journal does not say which quarantine folder the entry had."
    missing = [folder for folder in folders if not shows_drive(session, folder)]
    if not missing:
        return None
    # Nobody knows which of these folders belongs to which entry, so each must be here.
    which = "" if named else "The entry has no readable ID, but it can be one of these. "
    return (
        f"{start}{which}Connect the right drive. If this is the right one, put back the quarantine "
        f"folder with its own recovery.json: {listing(missing)}"
    )


def at_old_path(session, record, original):
    """Say what is at the old path now. The size alone does not prove that it is the same file."""
    if not record["path"] or not storage.is_path(record["path"]):
        return "unknown"
    try:
        info = os.lstat(session.directory / record["path"])
    except FileNotFoundError:
        return "no file"
    except OSError:
        return "cannot be read"
    if not original:
        return "a file, but its earlier size is unknown"
    same = info.st_size == original[2]
    return "a file of the same size" if same else "a file of another size"


def protections(session, record, original):
    """Name the holds and marks that can belong to the clip of a damaged entry."""
    volume, path = session.root["name"], record["path"]
    found = []
    if path and storage.is_path(path):
        found = [f"a hold on {held!r}" for held in library.held_paths(session.home, volume, path)]
    # Damaged labels can hide a hold. If their path is damaged too, they can be of any clip.
    place = catalog.side_key(path or "")
    found += [
        f"damaged labels of {name!r}, which count as protected"
        for name in library.damaged_paths(session.home, volume)
        if not library.is_path(name) or not path or catalog.side_key(name) == place
    ]
    guards = CleanupGuards(session)
    guards.refresh()
    if original and path:
        found += guards.protections_of(path, original)
    if not original or not found:
        # Each of these lost its clip. That can be the one of this entry.
        found += [f"a hold on {held!r}" for held in guards.unlisted_holds(session.root)]
    return sorted(set(found))


def inspect(session, journal, handle):
    """Collect what is known, and every reason against the end of the entry. This only looks.

    Return the entry, its fingerprint and the report.
    """
    record, saved = find(journal, handle)
    with closing(storage.read_journal(journal.path)) as db:
        exact = fingerprint(db, record)
    files, blocked = check_folders(session, journal, record)
    original = saved.get("original")
    original = original if storage.is_identity(original) else None
    waiting = [
        r["path"]
        for r in journal.records()
        if not r.get("damaged") and r["state"] not in storage.FINISHED
    ]
    return (
        record,
        exact,
        {
            "id": record["handle"],
            "path": record["path"],
            "state": record["state"],
            "damaged": record["damaged"],
            "folder": record["archive"],
            "files": files,
            "bytes": original[2] if original else None,
            "old_path": at_old_path(session, record, original),
            "events": journal.events().get(record["id"], []) if record["id"] else [],
            "protections": protections(session, record, original),
            "in_quarantine": waiting,
            "blocked": blocked + check_partner(session, journal, record),
        },
    )


def show(session, item):
    print(f"Volume {session.root['name']!r} · damaged journal entry · no file is moved or removed")
    print(item["id"], repr(item["path"]) if item["path"] else "unknown file")
    print("  Last state:", wording.safe(item["state"] or "unknown"))
    for event in item["events"]:
        print(f"  {wording.safe(event['created_utc'])} UTC · {wording.safe(event['state'])}")
    print("  Size:", "unknown" if item["bytes"] is None else f"{item['bytes']:,} bytes")
    print("  At its old path now:", item["old_path"])
    left = listing(item["files"]) if item["files"] else "no file found"
    print(f"  In {item['folder']!r}: {left}")
    if item["protections"]:
        names = item["protections"]
        more = f" and {len(names) - LISTED} more" if len(names) > LISTED else ""
        print("  Can belong to this clip:", ", ".join(names[:LISTED]) + more)
    print("If you retire this entry:")
    print("  It no longer blocks plans and purges. Its text stays in the journal with your note.")
    print("  pyvidsort can never restore its file. Check that you have the file and can play it.")
    print("  pyvidsort cannot tell all protections that the clip had. Protect it again to keep it.")
    print("  You must scan and review again. A decision from before does not count for cleanup.")
    if item["in_quarantine"]:
        count = len(item["in_quarantine"])
        clips = "1 other file" if count == 1 else f"{count} other files"
        print(f"  {clips} in quarantine can then only be restored, not purged.")
    for reason in item["blocked"]:
        print("Not possible yet.", reason)


def terminal(session, args):
    """Show one damaged entry. With --apply, end it after a typed note and a typed phrase."""
    if len(args.ids) != 1 or args.goal_bytes or args.close_missing:
        raise ValueError("Use --retire with one operation ID and no other option.")
    journal = storage.Journal(session)
    if args.at_root is not None:
        session.attach(args.at_root.expanduser().absolute())
    elif not catalog.online(session.root):
        raise Stale(
            "The drive is offline, or it has another path or device number now. Connect it. If it "
            "is the same drive, repeat this command with --at-root and its folder."
        )
    with exclusive(session):
        approved = inspect(session, journal, args.ids[0])
    record, exact, item = approved
    if args.json:
        print(json.dumps(item))
        return int(bool(item["blocked"]))
    show(session, item)
    if item["blocked"] or not args.apply:
        return int(bool(item["blocked"]))
    started = time.monotonic()
    phrase = "RETIRE " + (record["id"][:8] if storage.is_run(record["id"]) else record["handle"])
    try:
        reason = input("Where is the file now, and why do you retire the entry? Type a note > ")
        reason = library.text(reason, 500)
        answer = input(f"End this entry for good · type {phrase} > ") if reason else ""
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer != phrase:
        print("Cancelled.")
        return 1
    if time.monotonic() - started >= TTL:
        raise Stale("Confirmation expired. Preview again.")
    with exclusive(session):
        if inspect(session, journal, args.ids[0]) != approved:
            raise Stale("The entry or its folder changed. Preview again.")
        save(session, journal, record, exact, reason)
    again = " with --confirm-root, at its folder now" if moved(session) else ""
    print(f"Retired. No file was moved or removed. Now scan the volume again{again}.")
    print("Find the recovered clip by its current path. Another file may have its old name.")
    print("To protect the recovered clip, use its ID in place of CLIP_ID.")
    print("  " + told(session, "find"))
    print("  " + told(session, "decide", "CLIP_ID", "--protect"))
    print("After that, review the clips again before you plan a cleanup.")
    return 0


def save(session, journal, record, exact, reason):
    """Copy the entry to the list of retired ones in a single step. It stays in the journal too."""
    with closing(journal.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if fingerprint(db, record) != exact:
            raise Stale("The entry changed. Preview again.")
        db.execute(storage.RETIRED_TABLE)
        added = db.execute(
            """INSERT INTO retired(entry,id,volume,data,reason,token,last)
               SELECT rowid,id,volume,data,?,?,(SELECT MAX(rowid) FROM operations)
               FROM operations WHERE rowid=? AND volume=?""",
            (reason, secrets.token_hex(16), record["number"], journal.volume),
        ).rowcount
        if added != 1:
            raise Stale("The entry changed. Preview again.")
        db.execute(
            "INSERT INTO events(id,state) SELECT id,? FROM operations WHERE rowid=?",
            ("retired · " + reason, record["number"]),
        )
    flush.store_folder(journal.path.resolve().parent)


def retirements(home, volume):
    """Read which entries of this volume were retired, also at an earlier place of the drive."""
    path = home / "cleanup.sqlite"
    if not path.exists():
        return []
    prefix = json.dumps([volume])[:-1] + ","
    with closing(storage.read_journal(path)) as db:
        if not storage.has_retired(db):
            return []
        db.row_factory = sqlite3.Row
        sql = "SELECT token,last FROM retired WHERE substr(volume,1,?)=?"
        return db.execute(sql, (len(prefix), prefix)).fetchall()


def has_table(db, name):
    sql = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?"
    return bool(db.execute(sql, (name,)).fetchone()[0])


def start_of(db, token):
    """Return the last change and the marks from before a review, or None without a good row."""
    if not has_table(db, "review_starts"):
        return None
    row = db.execute("SELECT change,marks FROM review_starts WHERE token=?", (token,)).fetchone()
    marks = catalog.saved(row["marks"]) if row else None
    good = isinstance(marks, dict) and all(type(number) is int for number in marks.values())
    return (row["change"], marks) if good and type(row["change"]) is int else None


def start_review(home, volume):
    """After a complete scan, note which decisions are from before it. Newer ones can count."""
    tokens = [row["token"] for row in retirements(home, volume)]
    if not tokens:
        return
    with library.connect(home) as db:
        waiting = [token for token in tokens if start_of(db, token) is None]
        if not waiting:
            return
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(STARTS)
            (change,) = db.execute("SELECT coalesce(max(rowid),0) FROM changes").fetchone()
            marks = {}
            if has_table(db, "marks"):
                marks = dict(
                    db.execute(
                        "SELECT segment,MAX(revision) FROM marks GROUP BY segment"
                    ).fetchall()
                )
            db.executemany(
                "INSERT OR REPLACE INTO review_starts VALUES(?,?,?)",
                [(token, change, json.dumps(marks)) for token in waiting],
            )


def check_scan(session, db, ended):
    """Return what each review started with. Refuse without a scan since an entry was retired."""
    starts = [start_of(db, row["token"]) for row in ended]
    if None in starts:
        raise Stale(
            "A damaged journal entry was retired after the last scan, or review.sqlite is older "
            f"than that. Scan volume {session.root['name']!r} again, then review its clips again."
        )
    return starts


def is_new_reject(db, uid, change):
    """Say whether a person rejected this recording after a change.

    The clip ID can be new since then. So follow the recording through every scan that moved its
    labels. An undo or an import brings back an earlier decision, so it is not a new one.
    """
    _, log = versions.history(db, [uid])
    event = versions.last(log, versions.CHOICE)
    return (
        event.value == "reject"
        and event.time > change
        and event.row["origin"] in (library.DECISION, library.BROWSER)
    )


def check_decisions(session, clips):
    """Refuse a cleanup of clips that nobody has scanned and reviewed since an entry was retired.

    The entry could have protected any of them, so an older decision does not count.
    """
    ended = retirements(session.home, session.root["name"])
    if not ended:
        return
    rows = []
    with library.connect(session.home) as db:
        starts = check_scan(session, db, ended)
        change = max(start[0] for start in starts)
        for path, stamp in clips:
            uid = library.clip_id(session.root, path, stamp)
            sql = "SELECT path,data FROM library WHERE id=?"
            found = db.execute(sql, (uid,)).fetchone()
            labels = library.saved_row(found) if found else library.EMPTY
            if labels is None:
                raise Stale(library.damaged_labels([path]))
            keys = [k for k, i in session.items.items() if i["cards"][0]["path"] == path]
            marks = session.store.read(keys)
            reason = "decided before a damaged journal entry was retired"
            if labels["choice"] == "reject" and not is_new_reject(db, uid, change):
                command = told(session, "decide", uid, "--undecided")
            elif any(
                m["choice"] in ("trim", "delete")
                and any(m["revision"] <= known.get(k, 0) for _, known in starts)
                for k, m in marks.items()
            ):
                command = told(session, "web", "--workspace")
            else:
                continue
            rows.append({"id": uid, "path": path, "reason": reason, "command": command})
    if rows:
        from .plans import refusal

        advice = (
            "Clear each old decision with its command, or clear the marks in the segment review "
            "that it opens. Then look at the clip and decide again."
        )
        raise refusal(
            session,
            "retired",
            f"Review these clips again: {len(rows)}. Their decisions are too old for a cleanup.",
            rows,
            [advice],
        )


def check_purge(session, record, prior):
    """Refuse to purge what was quarantined before an entry was retired. It can be restored."""
    ended = retirements(session.home, session.root["name"])
    if not ended:
        return
    with library.connect(session.home) as db:
        check_scan(session, db, ended)
    if prior != "applied":
        return  # The original is back, and only its archived edit would go.
    with closing(storage.read_journal(session.home / "cleanup.sqlite")) as db:
        (number,) = db.execute(
            "SELECT rowid FROM operations WHERE id=?", (record["id"],)
        ).fetchone()
    if any(number <= row["last"] for row in ended):
        raise Stale(
            Lines(
                f"{record['path']!r} was quarantined before a damaged journal entry was retired. "
                "Restore it, scan the volume and review the clip again:",
                "  " + told(session, "restore", record["id"], "--apply"),
            )
        )
