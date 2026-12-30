"""Notice that the labels of a person are gone, so that no cleanup takes a held clip as free.

A missing or empty review.sqlite looks like one that never had labels. So this file has an ID, and
before the first label is saved, a second small database records the ID. After this label is saved,
it records that there are labels. The labels are lost if the ID that was recorded last is not in
review.sqlite, or if the file should have labels and has none. Decision record 0058 has the reasons.
"""

import hashlib
import json
import secrets
import sqlite3
from collections import namedtuple
from contextlib import closing, suppress

from . import commands, flush
from .review import Stale

NAME = "review.sqlite"
RECORD = "label-record.sqlite"
OWN_ID = "CREATE TABLE IF NOT EXISTS label_file (one INTEGER PRIMARY KEY CHECK(one=1), id TEXT)"
RECORDED = """CREATE TABLE IF NOT EXISTS label_files (
    number INTEGER PRIMARY KEY, id TEXT NOT NULL, event TEXT NOT NULL, detail TEXT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"""
FIRST, SAVED, ACCEPTED = "first label", "labels saved", "loss accepted"
# Each of these has one row for every labeled clip or marked segment. pyvidsort never removes one.
LABELS = ("library", "marks")
# An earlier pyvidsort made no record. But a plan and a quarantine always need a decision.
EVIDENCE = {"plans.sqlite": ("plans", "a cleanup plan"), "cleanup.sqlite": ("operations", "files")}

REPLACED = f"{NAME} was removed or replaced during this command. Nothing was saved."
NO_ID = f"{NAME} could not be prepared for its first label. Nothing was saved. Repeat the command."

Found = namedtuple("Found", "id labeled")


class Lost(Stale):
    """This work directory had labels, and review.sqlite does not have them."""


def tables(db):
    return {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def has_rows(db, *names):
    return any(db.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone() for name in names)


def own_id(db):
    row = "label_file" in tables(db) and db.execute("SELECT id FROM label_file").fetchone()
    return row[0] if row else None


def labeled(db):
    return has_rows(db, *tables(db).intersection(LABELS))


def look(path, read, missing=None):
    """Read a database without making it. An interrupted write is undone first."""
    if not path.exists():
        return missing
    with closing(flush.connect(path, create=False)) as db:
        return read(db)


def history(home):
    """Return the recorded IDs with their event and time, the latest one first."""

    def read(db):
        if "label_files" not in tables(db):
            return []
        return db.execute(
            "SELECT id,event,detail,created FROM label_files ORDER BY number DESC"
        ).fetchall()

    return look(home / RECORD, read, [])


def evidence(home):
    """Say what an earlier pyvidsort left that needs a decision. None if there is nothing."""
    for name, (table, text) in EVIDENCE.items():
        if look(home / name, lambda db, table=table: table in tables(db) and has_rows(db, table)):
            return f"{name} has {text}"
    return None


def problem(home):
    """Return the latest ID with its event, what review.sqlite has, and why its labels are lost.

    The first is None without a record, and the last is None if no labels are lost.
    """
    found = look(home / NAME, lambda db: Found(own_id(db), labeled(db)))
    recorded = history(home)
    expected = recorded[0][:2] if recorded else None
    if recorded:
        # A backup from before the first label has the right ID, but not the labels.
        if found and found.id == expected[0] and (found.labeled or expected[1] != SAVED):
            return expected, found, None
        known = "this work directory had labels"
    else:
        proof = None if found and found.labeled else evidence(home)
        if proof is None:
            return expected, found, None
        known = f"{proof}, so this work directory had decisions"
    if found is None:
        state = "is missing"
    elif not found.labeled:
        state = "has no labels"
    elif found.id:
        state = "belongs to another work directory or was made later"
    else:
        state = "is not the file that was used last. It can be a backup from an earlier pyvidsort"
    return expected, found, f"{NAME} {state}, but {known}."


def check(home):
    """Refuse to go on if the labels are lost. Return the latest ID of the record with its event."""
    expected, _, reason = problem(home)
    if reason:
        raise Lost(
            f"{reason} pyvidsort cannot tell which clips you keep or protect, so the library and "
            f"the cleanup do not work. Stop all jobs and put {NAME} from your backup back into "
            f"{str(home)!r}. Changes that are newer than the backup are lost. Without a backup, "
            "all choices, holds, favorites, ratings, keywords, ranges, segment marks and saved "
            "searches are lost, and no scan can bring them back. scan and restore still work. To "
            f"see how to go on without the lost labels: {command(home)}"
        )
    return expected


def command(home, *parts):
    # Always name the folder. The person can type this much later, or in another terminal.
    return commands.command("tag", "accept-loss", *parts, "--work-dir", str(home))


def identify(db):
    """Give review.sqlite its ID before it can be recorded."""
    if own_id(db) is None:
        with db:
            db.execute("BEGIN IMMEDIATE")
            set_id(db)


def set_id(db):
    db.execute(OWN_ID)
    db.execute("INSERT OR IGNORE INTO label_file VALUES(1,?)", (secrets.token_hex(16),))
    return own_id(db)


def adopt(db, expected):
    """Prepare a checked file. A file or folder that is read-only can still be read.

    This also passes over a step that the drive did not confirm, and the next change reports it.
    """
    try:
        identify(db)
    except sqlite3.OperationalError as exc:
        # A read can still work. Report the cause only if the first write needs this ID.
        # Python before 3.11 has no sqlite_errorname.
        db.label_disk_full = (
            getattr(exc, "sqlite_errorname", None) == "SQLITE_FULL"
            or "disk is full" in str(exc).lower()
        )
    if expected:
        if own_id(db) != expected[0]:
            raise Lost(REPLACED)
        db.recorded, db.marked = True, expected[1] == SAVED


def record(db):
    """Record the ID before the first label is saved, inside the transaction of this label.

    After a power loss between the two, the ID is in both files and no label is lost. If the drive
    does not confirm the record, the commit of the label reports it.
    """
    if db.recorded:
        return
    uid = own_id(db)
    if uid is None:
        # An ID from this transaction could be undone. Then the record would name one that no file has.
        if getattr(db, "label_disk_full", False):
            raise Stale(
                "The work directory's drive is full. Nothing was saved. "
                "Free space on that drive and repeat the command."
            )
        raise Stale(NO_ID)
    note(db.home, uid, FIRST)
    db.recorded = True


def mark(db):
    """Record that this file has labels, but only after they are saved.

    Before that, a stop would look like a loss. If this fails, the labels are still saved, and the
    next command that opens the file tries again. It also records a file of an earlier pyvidsort.
    """
    if db.marked or db.in_transaction or not labeled(db):
        return
    with suppress(sqlite3.Error):
        note(db.home, own_id(db), SAVED)
        db.recorded = db.marked = True


def note(home, uid, event, detail=None, unstored=None):
    """Add an event to the record. Only an accepted loss can give it another ID.

    A first label needs no event if there is one, and saved labels need only one.
    """
    with (
        flush.noting([] if unstored is None else unstored),
        closing(flush.connect(home / RECORD, stored=True)) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        db.execute(RECORDED)
        last = db.execute(
            "SELECT id,event FROM label_files ORDER BY number DESC LIMIT 1"
        ).fetchone()
        if event != ACCEPTED and last:
            if last[0] != uid:
                raise Lost(REPLACED)
            if event == FIRST or last[1] == SAVED:
                return
        db.execute("INSERT INTO label_files(id,event,detail) VALUES(?,?,?)", (uid, event, detail))


def counts(home):
    def read(db):
        names = tables(db)
        clips = marks = 0
        if "library" in names:
            clips = db.execute("SELECT count(*) FROM library").fetchone()[0]
        if "marks" in names:
            marks = db.execute("SELECT count(DISTINCT segment) FROM marks").fetchone()[0]
        return {"clips": clips, "segments": marks}

    return look(home / NAME, read, {"clips": 0, "segments": 0})


def digest(path):
    if not path.exists():
        return None
    result = hashlib.sha256()
    with path.open("rb") as f:
        while part := f.read(1 << 20):
            result.update(part)
    return result.hexdigest()


def accept(home, codes, apply):
    """Go on with what review.sqlite has now. A person asks for this, with a code of this state."""
    expected, _, reason = problem(home)
    past = [created for _, event, _, created in history(home) if event == ACCEPTED]
    if not reason:
        raise Stale(
            f"No labels are missing in {str(home)!r}, so there is no loss to accept."
            + (f" You accepted one on {past[0]} UTC." if past else "")
        )
    left = counts(home)
    # Two backups can have the same number of labels, so the code covers the whole file.
    state = json.dumps([str(home), expected, digest(home / NAME)])
    code = hashlib.sha256(state.encode()).hexdigest()[:12]
    report = {"accepted_loss": {"reason": reason, "left": left, "code": code}, "applied": apply}
    if not apply:
        if codes:
            raise ValueError("Use the code of the preview together with --apply.")
        report["accepted_loss"]["command"] = command(home, code, "--apply")
        return report
    if codes != [code]:
        raise Stale(f"This needs the code of a current preview. First run: {command(home)}")
    unstored = []
    # Until the record has the ID too, it names the lost file, and all commands still refuse.
    with (
        closing(flush.connect(home / NAME, stored=True)) as db,
        flush.noting(unstored),
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        uid = own_id(db) or set_id(db)
    detail = json.dumps({"lost": expected and expected[0], "reason": reason, "left": left})
    note(home, uid, ACCEPTED, detail, unstored)
    if unstored:
        report["errors"] = [{"error": text} for text in dict.fromkeys(unstored)]
    return report


def describe(data):
    loss = data["accepted_loss"]
    clips, segments = loss["left"]["clips"], loss["left"]["segments"]
    text = f"""{loss["reason"]}
The file has labels or choices of {clips} clips and marks of {segments} segments.
pyvidsort goes on with these only."""
    if data["applied"]:
        return f"""{text}
You accepted the loss of all others. This is recorded. Protect your clips again before a cleanup.
A clip in quarantine cannot be purged if its decision is not in the file.
To list the clips in quarantine: {commands.command("restore", "--volume", "NAME")}"""
    return f"""{text} All others stay lost.
Clips that you kept or protected can then be rejected, quarantined and purged.
Put {NAME} back from a backup instead if you can. Nothing has changed so far.
To go on without the lost labels: {loss["command"]}"""
