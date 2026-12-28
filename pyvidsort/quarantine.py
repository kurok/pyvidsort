"""Reversible, same-filesystem moves and checked edit generation."""

import ctypes
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import struct
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

from . import catalog, commands, flush, media, needs
from .commands import NEW_PLAN, NO_LRF, ONLY_OTHERS, Lines
from .resources import Budget
from .review import Blocked, Stale, reading

VAULT = ".pyvidsort-quarantine"
RESERVE = 64 << 20
# A damaged entry that a person has checked and ended. No saved entry has this state.
RETIRED = "retired"
# Entries that no longer need recovery. "missing" is a file that vanished during a purge.
FINISHED = frozenset({"restored", "purged", "missing", RETIRED})
STATES = FINISHED - {RETIRED} | {"prepared", "applied", "restoring", "purging"}


def component(name):
    if not name or name in (".", "..") or "/" in name:
        raise Stale(f"Unsafe file name: {name!r}.")
    return name


@contextmanager
def directory(session, relative=".", create=False):
    """Open beneath the pinned volume without following links or crossing devices."""
    root = session.root
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    # Every open folder is in this list until it is closed, so Ctrl-C can come at any line.
    opened = []
    try:
        opened.append(os.open(session.directory, flags))
        fd = opened[0]
        info = os.fstat(fd)
        if (info.st_dev, str(info.st_ino)) != (root["device"], root["inode"]):
            raise Stale("Source drive changed.")
        for part in Path(relative).parts:
            component(part)
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    if part != VAULT:
                        raise Stale(
                            Lines(
                                f"Quarantine destination already exists: {str(relative)!r}. "
                                + NEW_PLAN
                            )
                        ) from None
                # Also for a folder that exists. The run that made it can have been killed.
                os.fsync(fd)
            opened.append(os.open(part, flags, dir_fd=fd))
            fd = opened[-1]
            os.close(opened.pop(0))
            if os.fstat(fd).st_dev != root["device"]:
                raise Stale(
                    f"Cross-device operation blocked. Folder {str(relative)!r} is on another drive."
                )
        yield fd
    finally:
        media.close_all(opened)


def info_at(folder, name):
    try:
        return os.stat(component(name), dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None


def check_folder(session, relative, pinned):
    # A descriptor can still be usable after its directory has been renamed.
    with directory(session, relative) as current:
        if not os.path.samestat(os.fstat(current), os.fstat(pinned)):
            raise Stale(
                f"Recording or quarantine folder changed: {str(relative)!r}. Inspect recovery."
            )


def check_locations(session, path, parent, record, vault, *, applying=False):
    session.check_volume()
    check_folder(session, path.parent, parent)
    check_folder(session, record["archive"], vault)
    require_moves(parent)
    if applying and available(parent) < RESERVE:
        raise Stale("Free space fell below the reserve. Inspect recovery.")


def check_proof(session, proof):
    """Reopen a previously hashed dependency after the journal commit."""
    with media.open_checked(session.directory, proof["path"], proof["stamp"]):
        pass


def check_staged_edit(vault, stamp):
    edit = info_at(vault, "edit.mp4")
    if not edit or catalog.stamp(edit) != stamp:
        raise Stale("Staged edit changed. Inspect recovery.")


def require_moves(folder):
    """Check without writing a probe file. The actual move must still be exclusive."""
    if os.fstatvfs(folder).f_flag & os.ST_RDONLY:
        raise Stale("The volume is read-only.")
    if sys.platform != "darwin":
        return
    # Darwin sys/attr.h: attrlist with ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES.
    # The result is a byte length, four capability words and four validity words.
    attrs = struct.pack("=HH5I", 5, 0, 0, 0x80000000 | 0x00020000, 0, 0, 0)
    result = (ctypes.c_uint32 * 9)()
    query = getattr(ctypes.CDLL(None, use_errno=True), "fgetattrlist", None)
    if (
        query is None
        or query(folder, attrs, result, ctypes.sizeof(result), 0)
        or result[0] != ctypes.sizeof(result)
    ):
        raise Stale("Cannot verify exclusive rename support on this Mac. No move allowed.")
    # VOL_CAPABILITIES_INTERFACES is word 1 of each array. Require a known positive.
    rename_excl = 0x00080000
    if not (result[2] & result[6] & rename_excl):
        raise Stale("This volume lacks verified exclusive rename support. Review only.")


def move(src, name, dst, target, ask=True):
    """Use kernel-level no-replace. A preflight followed by ordinary rename can clobber.

    Then ask the drive to store the new place. Without ask, the caller does that later. It must
    do so before a journal state or a message says where the file is, and before a removal.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        method, flag = "renameatx_np", 4  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        method, flag = "renameat2", 1  # RENAME_NOREPLACE
    else:
        raise Stale("Exclusive rename unavailable on this platform.")
    rename = getattr(libc, method, None)
    if rename is None:
        raise Stale("Exclusive rename unavailable. No fallback is permitted.")
    if rename(src, os.fsencode(component(name)), dst, os.fsencode(component(target)), flag):
        raise Stale("Exclusive move failed. Check the drive and destination, then review Undo.")
    if ask:
        return store_names(dst, src)
    # A later request covers only folders that were synced before it.
    for folder in (dst, src):
        os.fsync(folder)
    return False


def store_names(*folders):
    """Store the names in these folders. Return if the drive confirmed it.

    The journal must not be ahead of the drive. So call this before each state that says where
    a file is. That includes a file that an earlier run moved, because it can have been killed
    before this step.
    """
    for folder in folders:
        os.fsync(folder)
    return flush.store(folders[0])


def sync_file(session, path):
    """Sync a file and its name. Another program can have written it a moment ago."""
    with directory(session, path.parent) as folder:
        fd = os.open(
            component(path.name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder
        )
        try:
            flush.sync(fd)
        finally:
            os.close(fd)
        flush.sync(folder)


def fingerprint(stream):
    before = os.fstat(stream.fileno())
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise Stale("A single-link regular recording is required.")
    stream.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    if catalog.stamp(before) != catalog.stamp(os.fstat(stream.fileno())):
        raise Stale("File changed while verifying content.")
    # Renaming changes ctime, so recovery uses content plus stable identity fields.
    return [before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, digest.hexdigest()]


def verify(folder, name, expected):
    fd = os.open(component(name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        if fingerprint(stream) != expected:
            raise Stale(
                f"File identity or contents changed. Operation stopped. The file is {name!r}."
            )
        stamp = catalog.stamp(os.fstat(fd))
        current = info_at(folder, name)
        if not current or catalog.stamp(current) != stamp:
            raise Stale(f"File {name!r} moved during verification.")
        return stamp


def render(src, dest, plan, home, limit):
    """Encode only retained intervals. Proxies never supply output pixels or sound."""
    if limit <= 0:
        raise Stale("No space above the safety reserve.")
    filters, pads = [], []
    audio = plan["audio"]
    for i, (a, b) in enumerate(plan["retain"]):
        span = f"start={a:.9f}:end={b:.9f}"
        filters.append(f"[0:V:0]trim={span},setpts=PTS-STARTPTS[v{i}]")
        pads.append(f"[v{i}]")
        if audio:
            filters.append(f"[0:a:0]atrim={span},asetpts=PTS-STARTPTS[a{i}]")
            pads.append(f"[a{i}]")
    filters.append(
        "".join(pads)
        + f"concat=n={len(plan['retain'])}:v=1:a={int(audio)}[v]"
        + ("[a]" if audio else "")
    )
    src.seek(0)
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-threads",
        "1",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(src.fileno()),
        "-i",
        "fd:",
        "-filter_complex_threads",
        "1",
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-threads:v",
        "1",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
    ]
    if audio:
        args += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    args += [
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-fs",
        str(limit),
        "-f",
        "mp4",
        "-fd",
        str(dest.fileno()),
        "fd:",
    ]
    try:
        subprocess.run(
            args,
            pass_fds=(src.fileno(), dest.fileno()),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=6 * 3600,
        )
        os.fsync(dest.fileno())
        dest.seek(0)
        meta = media.probe(dest, "deep", 1, Budget(home))
        expected = sum(b - a for a, b in plan["retain"])
        if (
            os.fstat(dest.fileno()).st_size >= limit
            or abs(float(meta["duration"] or 0) - expected) > min(0.25, expected * 0.1)
            or any(s["codec_type"] == "audio" for s in meta["streams"]) != audio
        ):
            raise Stale("Edited file failed duration or audio checks. Original untouched.")
    except (subprocess.SubprocessError, OSError) as exc:
        cause = needs.explain(exc, "")
        message = "Could not encode or verify the edit. Original untouched."
        raise Stale(f"{message} {cause}".strip()) from exc


def journal_volume(root):
    return json.dumps([root[k] for k in ("name", "path", "device", "inode")])


def read_journal(path):
    """Open the journal for reading only.

    A process that was killed, or a power loss, during a write leaves the rollback journal of
    SQLite behind. SQLite then refuses to read until a writable connection has undone the write.
    """
    if flush.interrupted(path):
        with closing(flush.connect(path, create=False)) as db:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


# A retired entry stays as it is, so an earlier pyvidsort still stops at it. The columns have no
# type, because the copy must be equal to a damaged value of any type.
RETIRED_TABLE = """CREATE TABLE IF NOT EXISTS retired (
    entry INTEGER, id, volume, data, reason TEXT, last INTEGER,
    token TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)"""
# An entry that changed after that is another one, and it blocks again.
IS_RETIRED = "r.entry=o.rowid AND r.id IS o.id AND r.volume IS o.volume AND r.data IS o.data"


def has_retired(db):
    sql = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='retired'"
    return bool(db.execute(sql).fetchone()[0])


def saved_entries(path, volume):
    """Yield the key and the saved fields of each entry. Unreadable parts are None or empty.

    Add its number in the journal, and when and why a person retired it, or None.
    """
    if not path.exists():
        return
    with closing(read_journal(path)) as db:
        # Decode here, so that one broken text cannot end the whole query.
        db.text_factory = bytes
        last = "NULL"
        if has_retired(db):
            last = f"(SELECT MAX(r.rowid) FROM retired r WHERE {IS_RETIRED})"
        for run, data, number, ended in db.execute(
            f"SELECT o.id,o.data,o.rowid,{last} FROM operations o WHERE o.volume=? "
            "ORDER BY o.rowid DESC",
            (volume,),
        ).fetchall():
            if ended is not None:
                sql = "SELECT created,reason FROM retired WHERE rowid=?"
                ended = [
                    raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
                    for raw in db.execute(sql, (ended,)).fetchone()
                ]
            try:
                run = run.decode()
            except (AttributeError, ValueError):
                run = None
            try:
                record = json.loads(data)
            except (TypeError, ValueError, RecursionError):
                record = None
            yield run, record if isinstance(record, dict) else {}, number, ended


def is_run(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


def is_path(value):
    """Accept what a scan can record: a relative path that the catalog could store."""
    if not isinstance(value, str) or "\0" in value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    path = Path(value)
    return bool(path.name) and not path.is_absolute() and ".." not in path.parts


def is_identity(value):
    return (
        isinstance(value, list)
        and len(value) == 5
        and all(type(number) is int for number in value[:4])
        and 0 <= value[2] < 1 << 63
        and isinstance(value[4], str)
    )


def is_proof(value):
    stamp = json.loads(value["stamp"])
    return is_path(value["path"]) and len(stamp) > 4 and all(type(n) is int for n in stamp)


def name_forms(name):
    """New entries use only the first form.

    Older versions on Python 3.14 found no extension in a name like "..mp4".
    """
    return catalog.split_name(name), os.path.splitext(name)


def is_layout(record):
    """Every name in an entry follows from its ID and its path."""
    run, path = record["id"], Path(record["path"])
    if not is_run(run) or record["archive"] != f"{VAULT}/{run}":
        return False
    stems, suffixes = zip(*name_forms(path.name))
    edits = [str(path.with_name(f"{stem}.review-{run[:8]}.mp4")) for stem in stems]
    stored = ["original" + suffix for suffix in suffixes]
    return record["stored"] in stored and record["output"] in (None, *edits)


def needs_survivor(record):
    """A whole clip names the copy that must stay, unless it was the last one. A pair always does."""
    if "master_id" in record or "preview_id" in record:
        return True
    return record.get("whole") is not None and record.get("last_copy") is not True


def is_usable(run, record):
    """Check every field that recovery, purge or a page reads. A wrong type may also raise.

    Fields that older versions did not write are checked only when the entry has them.
    """
    state, output, purge = record["state"], record["output"], record.get("purge")
    whole, batch = record.get("whole"), record.get("batch")
    survivor, companion = record.get("survivor"), record.get("companion")
    last_copy = record.get("last_copy", False)
    if (
        record["id"] != run
        or "damaged" in record
        or state not in STATES
        or not is_path(record["path"])
        or not is_layout(record)
        or not is_identity(record["original"])
        or not isinstance(record["cuts"], list)
        or any(not 0 <= start < end < math.inf for start, end in record["cuts"])
        or type(last_copy) is not bool
        or batch is not None
        and not isinstance(batch, str)
        or "restore_target" in record
        and not record["restore_target"]
    ):
        return False
    # These two belong to some entries only. In any other entry they are damage.
    if ("edited" in record) != (output is not None) or output and not is_identity(record["edited"]):
        return False
    if ("purge" in record) != (state in ("purging", "purged", "missing")):
        return False
    if any(proof is not None and not is_proof(proof) for proof in (survivor, companion)):
        return False
    if whole is not None:
        if not isinstance(whole["id"], str) or type(whole["revision"]) is not int:
            return False
        # A lost survivor must not look like a last copy. Then nothing would protect the survivor.
        if (survivor is None) != last_copy:
            return False
    if whole is not None or "decisions" in record:
        choices = (None, "keep", "trim", "delete")
        for mark in record["decisions"].values():
            if mark["choice"] not in choices or type(mark["revision"]) is not int:
                return False
    pair = {"master_id", "master_path", "preview_id"} & set(record)
    if pair == {"preview_id"}:
        linked = is_run(record["preview_id"]) and companion
    elif pair:
        linked = is_run(record["master_id"]) and is_path(record["master_path"]) and len(pair) == 2
    if pair and not (linked and whole and survivor and batch):
        return False
    if "purge" in record and not is_path(purge["survivor"]):
        return False
    if state == "purged" and type(purge["delta_bytes"]) is not int:
        return False
    if state == "purging":
        folder = purge.get("folder", [0, 0])
        if (
            purge["prior"] != "applied"
            and not (purge["prior"] == "restored" and output)
            or not re.fullmatch(r"\.purge-[0-9a-f]{32}", purge["staged"])
            or [type(n) for n in folder] != [int, int]
        ):
            return False
    return bool(restore_path(record))


# A check that fails after the journal has the entry leaves it there.
STOPPED = "The next plan names this operation and the command that ends it."
# Say this wherever a damaged entry stops new work. Only a person can end it.
STAYS_BLOCKED = (
    "New plans and purges on this volume stay blocked until you retire the damaged entry. You can "
    "still scan, review and restore other clips."
)
BLOCKED_BY_LRF = (
    "New plans and purges on this volume stay blocked until you restore the LRF that belongs to "
    "the damaged entry."
)


def whereabouts(state, folder):
    """Every place where an operation in this state can have left the file."""
    stored = f'in {folder} on this volume, named "original" with its old extension'
    recovered = 'beside that path with ".recovered-" in its name'
    copy = "Copy the file by hand."
    return {
        "prepared": f"The move into quarantine did not finish. The file can still be at its old "
        f"path, or it can be {stored}. {copy}",
        "applied": f"The file can be {stored}. {copy}",
        "restoring": f"The restore did not finish. The file can be {stored}, back at its old "
        f"path, or {recovered}. {copy}",
        "purging": f"The purge did not finish. If it was the purge of an edited copy, the original "
        f"is at its old path, or {recovered}. Look in {folder} on this volume for a file named "
        '"original" or "edit" with an extension, and for a hidden file whose name starts with '
        '".purge-" and has no extension. If neither is there, the purge can have removed the file '
        f"already. {copy}",
        "restored": f"The file was restored to its old path, or {recovered}. An edited copy can "
        f"be in {folder} on this volume.",
        "purged": "A purge removed the file from quarantine for good.",
        "missing": "The file was already missing when its purge was closed.",
    }.get(
        state,
        f"It is not known how far its last operation went. The file can be at its old path, "
        f"{recovered}, or {stored}. It can also be there as a hidden file whose name starts with "
        f'".purge-" and has no extension, or a purge can have removed it. {copy}',
    )


def retire_command(home, volume, handle):
    """Return the command that shows what is known about a damaged entry. It changes nothing."""
    volume = commands.option("--volume", volume)
    place = commands.place(home)
    return commands.command("purge", *volume, handle, "--retire", "--preview", *place)


def damaged_entry(home, run, record, volume, number, ended=None):
    """Keep only what is still known. Nothing here may start or finish an operation."""

    def shown(value):
        return value if isinstance(value, str) and value.isprintable() else None

    run = shown(run)
    folders = (f"{VAULT}/{run}", str(record.get("archive")))
    layout = re.escape(VAULT) + "/[0-9a-f]{32}"
    archive = next((folder for folder in folders if re.fullmatch(layout, folder)), VAULT)
    # Trust a state only if the entry certainly belongs to this ID.
    state = shown(record.get("state")) if run and record.get("id") == run else None
    # A person can name an entry without an ID by its number.
    handle = run if is_run(run) else f"entry-{number}"
    note = f"Journal entry {run or 'without a readable ID'} is damaged."
    if ended:
        created, reason = ended
        note += f" You retired it on {created} UTC, so it blocks nothing any more. "
        note += f"Your note: {reason!r}."
        state = RETIRED
    else:
        note += (
            f" pyvidsort never restores, purges or closes it. {whereabouts(state, archive)} "
            "Do not delete anything there, and leave the journal unchanged."
        )
    if state not in FINISHED:
        note += (
            f" {STAYS_BLOCKED} To see what is known about the entry, and what to do before you "
            f"retire it: {retire_command(home, volume, handle)}"
        )
    return {
        "id": run,
        "path": shown(record.get("path")),
        "output": None,
        "state": state,
        "batch": shown(record.get("batch")),
        "archive": archive,
        "handle": handle,
        "number": number,
        **({"retired": {"created_utc": ended[0], "reason": ended[1]}} if ended else {}),
        "damaged": note,
    }


def operations(path, volume):
    """Read every entry. One that later code cannot use is replaced by a note about it."""
    name = json.loads(volume)[0]
    for run, record, number, ended in saved_entries(path, volume):
        try:
            usable = not ended and is_usable(run, record)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            usable = False
        yield record if usable else damaged_entry(path.parent, run, record, name, number, ended)


def damaged_dependencies(records):
    """Damaged entries that can still protect a file. A finished one matters only to its LRF."""
    masters = {r.get("master_id") for r in records if r["state"] not in FINISHED}
    return [
        r
        for r in records
        if r.get("damaged") and (r["state"] not in FINISHED or r["id"] in masters)
    ]


def refuse_damaged(records):
    found = damaged_dependencies(records)
    # An unfinished entry comes first, because a restored LRF cannot end its block.
    for record in sorted(found, key=lambda r: r["state"] in FINISHED):
        finished = record["state"] in FINISHED
        raise Stale(record["damaged"] + (" " + BLOCKED_BY_LRF if finished else ""))


def edit_identities(home, root):
    """Inventory hints only. Recovery still verifies the full content digest."""
    return {
        (r["output"], *r["edited"][:4])
        for _, r, *_ in saved_entries(home / "cleanup.sqlite", journal_volume(root))
        if is_path(r.get("output")) and is_identity(r.get("edited"))
    }


class Journal:
    """Only the local work directory is authoritative for restore, never a media manifest."""

    def __init__(self, session):
        self.path = session.home / "cleanup.sqlite"
        self.volume = journal_volume(session.root)

    def records(self):
        return list(operations(self.path, self.volume))

    def events(self):
        if not self.path.exists():
            return {}
        history = {}
        with closing(read_journal(self.path)) as db:
            # A broken text in the log must not hide the entries.
            db.text_factory = lambda raw: raw.decode(errors="replace")
            for run, state, created in db.execute(
                """SELECT e.id, CAST(e.state AS TEXT), CAST(e.created AS TEXT) FROM events e
                   JOIN operations o ON o.id=e.id WHERE o.volume=? ORDER BY e.rowid""",
                (self.volume,),
            ):
                # Only failure() saves this character. A line break can come from a file name.
                text = Lines(*state.split("\0")) if "\0" in (state or "") else state
                history.setdefault(run, []).append({"state": text, "created_utc": created})
        return history

    def connect(self):
        """Open the journal for a write that keeps its order, even in the memory of a drive."""
        db = flush.connect(self.path)
        db.execute("PRAGMA synchronous=FULL")
        return db

    def failure(self, run, reason, action="purge"):
        if not self.path.exists():
            return
        # Keep the real lines apart from a line break in a name, which can hold any other character.
        lines = getattr(reason, "lines", [reason])
        text = "\0".join(line.replace("\0", r"\u0000") for line in lines)
        with closing(self.connect()) as db, db:
            db.execute(
                """INSERT INTO events(id,state) SELECT id,? FROM operations
                   WHERE id=? AND volume=?""",
                (action + " failed · " + text, run, self.volume),
            )

    @contextmanager
    def attempt(self, run, action):
        try:
            yield
        except (ValueError, OSError, sqlite3.Error, KeyboardInterrupt) as exc:
            # Preserve the operation state for reconciliation, even if the log disk filled up.
            reason = (
                str(exc)
                if isinstance(exc, Stale)
                else "Interrupted or unavailable. Inspect recovery."
            )
            try:
                self.failure(run, reason, action)
            except (OSError, sqlite3.Error):
                pass
            raise

    def save(self, record, state):
        self.save_all([record], state)

    def save_all(self, records, state):
        """Persist both sides of a paired operation in a single local transaction.

        The next file step may start only after the computer's own drive has stored this.
        """
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY,volume TEXT,data TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS events (id TEXT,state TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            for record in records:
                record["state"] = state
                db.execute(
                    "INSERT INTO operations VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                    (record["id"], self.volume, json.dumps(record)),
                )
                db.execute("INSERT INTO events(id,state) VALUES(?,?)", (record["id"], state))
        # SQLite commits by deleting its rollback journal, and does not store that step. After
        # a power loss, the file can be back and undo the commit.
        flush.store_folder(self.path.resolve().parent)


def check_neighbors(parent, path, lrf):
    """Refuse a file that can belong to the clip but was not beside it at the last scan."""
    clip = str(path)

    def refuse(cause, name, reason, advice):
        file = str(path.with_name(name))
        text = Lines(f"{clip!r} cannot move now. {reason}: {file!r}. {advice} {ONLY_OTHERS}")
        raise Blocked(text, cause=cause, path=clip, file=file)

    # Companions and recording locks can appear after the initial inventory.
    names = sorted(os.listdir(parent))
    for name in names:
        if name.casefold() in catalog.HOLD_MARKERS:
            refuse(
                "companion",
                name,
                "Hold marker present",
                "This marker protects every recording in this folder. Leave it in place and take "
                "back your decision on the clip. To end the folder protection, remove the marker "
                "and make a new plan.",
            )
        entry = Path(name)
        keys = catalog.companion_keys(name)
        if (
            lrf
            and catalog.side_key(Path(lrf).name) in keys
            and catalog.suffix(entry).casefold() in catalog.COMPANIONS
        ):
            kind, advice = protects(entry, "Hold or companion")
            shown = str(path.with_name(Path(lrf).name))
            refuse("companion", name, f"{kind} on the paired LRF {shown!r}", advice)
        if keys.isdisjoint({catalog.side_key(path.name), catalog.side_key(catalog.stem(path))}):
            continue
        if lrf and name != path.name and catalog.suffix(entry).casefold() in {".mp4", ".mov"}:
            refuse(
                "ambiguous LRF",
                name,
                "Another master could use its LRF",
                f"Find out which of the two recordings {str(path.with_name(Path(lrf).name))!r} "
                "belongs to. If it belongs to this clip, move the other recording to a new empty "
                "folder. Its labels, choices and holds stay with the old path. Then scan the volume "
                f"again and make a new plan. {TAKES} {UNSURE}",
            )
        if name != path.name and catalog.suffix(entry).casefold() in catalog.COMPANIONS:
            kind, advice = protects(entry, "Companion file or recording lock")
            refuse("companion", name, f"{kind} present", advice)
        if catalog.suffix(entry).casefold() == ".lrf" and (not lrf or name != Path(lrf).name):
            advice = lrf_advice(path, name, lrf, names)
            refuse("LRF", name, "Unrecognized LRF companion", advice)


# No step may replace a file, so each one names a new empty folder. And a person must know what
# happens when a file that protects a clip goes.
TAKES = "The plan can then take the clip."
AWAY = f"move it to a new empty folder and make the plan again. {TAKES}"
UNSURE = "If you are not sure, leave all of them in place and take back your decision on the clip."


def protects(entry, other):
    """Say what a new companion is, and that the clip has no protection without it."""
    kind, suffix = other, catalog.suffix(entry).casefold()
    advice = "Leave both in place and take back your decision on the clip."
    if suffix in catalog.HOLD_MARKERS:
        kind = "Hold marker"
        advice = f"This marker protects the clip. {advice}"
    elif suffix in catalog.SIDECARS:
        advice = f"It can hold data of the clip, so it protects the clip. {advice}"
    else:
        advice = (
            "It protects the clip, because a program can still be writing the clip. Wait until the "
            "program has finished and this file is gone. Then scan the volume again. If the file "
            "stays, leave both in place and take back your decision on the clip."
        )
    return kind, (
        f"The last scan did not find it. {advice} If you move it to a new empty folder instead, this "
        "protection ends, and the next plan can take the clip."
    )


def lrf_advice(path, name, lrf, names):
    """Say what helps with an LRF that is not the saved one of a clip. Often no scan does."""
    if lrf:
        return (
            f"The clip already has {str(path.with_name(Path(lrf).name))!r}. Look at both files. If "
            f"the new one is not the preview of the clip, {AWAY} {UNSURE}"
        )
    if catalog.suffix(path).casefold() not in {".mp4", ".mov"}:
        return (
            "Only an MP4 or MOV recording can have an LRF, so a new scan does not help. Look at the "
            f"file. If you do not need it here, {AWAY} {UNSURE}"
        )
    key = catalog.side_key(catalog.stem(name))
    for other in names:
        if (
            other != path.name
            and catalog.suffix(other).casefold() in {".mp4", ".mov"}
            and catalog.side_key(catalog.stem(other)) == key
        ):
            return (
                f"By its name, it is the preview of {str(path.with_name(other))!r}. Leave all of "
                "them in place and take back your decision on this clip."
            )
    # An excluded file, a link and a folder have a name too. In doubt, two names are the same.
    fits = {catalog.side_key(path.name), catalog.side_key(catalog.stem(path))}
    found = [
        repr(str(path.with_name(other)))
        for other in names
        if catalog.suffix(other).casefold() == ".lrf"
        and catalog.side_key(catalog.stem(other)) in fits
    ]
    if len(found) > 1:
        return (
            f"Each of these can be the preview of the clip: {', '.join(found)}. Look at all of them. "
            "Move each one that is not the preview to a new empty folder of its own, so that one "
            f"stays. Then scan the volume again and make a new plan. {TAKES} {UNSURE}"
        )
    if key != catalog.side_key(catalog.stem(path)):
        wanted = catalog.stem(path) + catalog.suffix(name)
        return (
            "A new scan alone does not help, because the name does not match the clip. If it is the "
            f"preview of this clip, rename it to {wanted!r}, a name that nothing in this folder has "
            f"now, and scan the volume again. If not, {AWAY}"
        )
    return (
        "Scan the volume again, then make a new plan. If this message comes back, the scan leaves "
        f"that file out, for example because it is excluded or a link. Then {AWAY}"
    )


def check_pair(master, companion):
    primary, preview = Path(master), Path(companion)
    if (
        primary.parent != preview.parent
        or catalog.suffix(primary).casefold() not in {".mp4", ".mov"}
        or catalog.suffix(preview).casefold() != ".lrf"
        or catalog.side_key(catalog.stem(preview)) != catalog.side_key(catalog.stem(primary))
    ):
        raise Blocked(
            Lines(
                f"Expected a single matching LRF beside the recording. {str(companion)!r} does not "
                f"match {str(master)!r}. Leave both in place. {NO_LRF}"
            ),
            cause="LRF",
            path=str(master),
            file=str(companion),
        )


def manifest(vault, entry):
    with os.fdopen(
        os.open("recovery.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=vault), "w"
    ) as f:
        json.dump(entry, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.fsync(vault)
    # A journal entry follows. A drive lost after it must still have this folder.
    flush.store(vault)


def proof_id(proof):
    return [*json.loads(proof["stamp"])[:4], proof["sha256"]]


def check_pair_progress(session, parent, keepers, moved):
    """Reopen both keepers and check each completed move after the last long read."""
    clip = moved[0][0]["path"] if moved else keepers[0]["path"]
    for keeper in keepers:
        with reading(session, clip, keeper["path"], "Its surviving copy", STOPPED):
            check_proof(session, keeper)
    for member, vault, stamp in moved:
        check_folder(session, member["archive"], vault)
        stored = info_at(vault, member["stored"])
        if not stored or catalog.stamp(stored) != stamp:
            raise Stale(f"Quarantined file of {member['path']!r} changed. Inspect recovery.")
        if info_at(parent, Path(member["path"]).name):
            raise Stale(f"Recording path {member['path']!r} reused. Inspect recovery.")


def execute_pair(session, plan, journal, recheck, progress, entry):
    """Prepare two independent restores before either member leaves its live path."""
    from .library import check_hold

    pair = plan["paired_lrf"]
    source = plan["companion"]
    master, lrf = Path(plan["path"]), Path(source["path"])
    check_pair(master, lrf)
    check_pair(plan["survivor"]["path"], pair["survivor"]["path"])
    if plan["output"] or not plan["whole"] or plan["last_copy"]:
        raise Stale("Only verified whole duplicates can include a paired LRF.")
    entry.update(original=proof_id(plan["original"]), preview_id=pair["id"])
    preview = {
        **entry,
        "id": pair["id"],
        "master_id": entry["id"],
        "master_path": str(master),
        "path": str(lrf),
        "original": proof_id(source),
        "stamp": source["stamp"],
        "archive": f"{VAULT}/{pair['id']}",
        "stored": "original" + catalog.suffix(lrf),
        "survivor": pair["survivor"],
        "companion": None,
    }
    preview.pop("preview_id")
    with (
        directory(session, master.parent) as parent,
        directory(session, entry["archive"], True) as main_vault,
        directory(session, preview["archive"], True) as lrf_vault,
    ):
        progress("Verifying both recordings and both previews")
        recheck()
        verify(parent, master.name, entry["original"])
        if available(main_vault) < RESERVE:
            raise Stale("Insufficient reserve for the pair.")
        manifest(main_vault, entry)
        manifest(lrf_vault, preview)
        journal.save_all([entry, preview], "prepared")
        keepers = (plan["survivor"], pair["survivor"])
        moved = []
        for member, proof, vault in (
            (entry, plan["original"], main_vault),
            (preview, source, lrf_vault),
        ):
            progress("Moving verified master" if member is entry else "Moving verified LRF")
            if member is entry:
                recheck(prepared=True)
                check_folder(session, preview["archive"], lrf_vault)
            if member is preview:
                if info_at(parent, master.name):
                    raise Stale(f"Recording path {str(master)!r} reused. Inspect recovery.")
                for keeper in keepers:
                    path = Path(keeper["path"])
                    with directory(session, path.parent) as folder:
                        if verify(folder, path.name, proof_id(keeper)) != keeper["stamp"]:
                            raise Stale(
                                f"Paired survivor {keeper['path']!r} changed. Inspect recovery."
                            )
            check_locations(session, master, parent, member, vault, applying=True)
            check_hold(session.home, session.root["name"], master)
            check_hold(session.home, session.root["name"], lrf)
            check_neighbors(parent, master, lrf)
            if member is preview:
                check_pair_progress(session, parent, keepers, moved)
            name = Path(member["path"]).name
            current = info_at(parent, name)
            if not current or catalog.stamp(current) != proof["stamp"]:
                raise Stale(f"Pair changed before the move: {member['path']!r}. Inspect recovery.")
            # Both entries stay "prepared" until both files have moved, and that state allows
            # either place for each file. So the drive is asked once, with the last move.
            move(parent, name, vault, member["stored"], member is preview)
            stamp = verify(vault, member["stored"], member["original"])
            member["stored_stamp"] = stamp
            moved.append((member, vault, stamp))
        session.check_volume()
        check_folder(session, master.parent, parent)
        check_pair_progress(session, parent, keepers, moved)
        journal.save_all([entry, preview], "applied")
    return entry


def execute(session, plan, journal, recheck, progress):
    with journal.attempt(plan["id"], "quarantine"):
        return execute_recording(session, plan, journal, recheck, progress)


def execute_recording(session, plan, journal, recheck, progress):
    path = Path(plan["path"])
    run = plan["id"]
    archive = f"{VAULT}/{run}"
    entry = {
        "id": run,
        "path": str(path),
        "output": plan["output"],
        "archive": archive,
        "cuts": plan["cuts"],
        "batch": plan.get("batch"),
        "whole": plan.get("whole"),
        "last_copy": plan.get("last_copy", False),
        "companion": session.sources[plan["source"]].get("companion"),
        "survivor": plan.get("survivor"),
        "stored": "original" + catalog.suffix(path),
        # The state before the move. A protection at another path can name it.
        "stamp": session.sources[plan["source"]]["stamp"],
        "decisions": session.store.read(
            key for key, row in session.items.items() if row["cards"][0]["path"] == str(path)
        ),
    }
    if plan.get("paired_lrf"):
        return execute_pair(session, plan, journal, recheck, progress, entry)
    with directory(session, path.parent) as parent, directory(session, archive, True) as vault:
        with session.opened(plan["source"]) as src:
            progress("Checking original content")
            entry["original"] = fingerprint(src)
            if plan.get("original") and entry["original"][-1] != plan["original"]["sha256"]:
                raise Stale(
                    f"The source {str(path)!r} differs from its frozen plan. Scan the volume again "
                    "and review the clip again."
                )
            if plan["output"]:
                progress("Encoding and verifying retained ranges")
                fd = os.open(
                    "edit.mp4",
                    os.O_EXCL | os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=vault,
                )
                with os.fdopen(fd, "w+b") as dest:
                    try:
                        render(src, dest, plan, session.home, available(vault) - RESERVE)
                        entry["edited"] = fingerprint(dest)
                        edit_stamp = catalog.stamp(os.fstat(fd))
                    except Exception:
                        # Only our failed staging file can be discarded. No original has moved.
                        current = info_at(vault, "edit.mp4")
                        if current and os.path.samestat(current, os.fstat(fd)):
                            os.unlink("edit.mp4", dir_fd=vault)
                        raise
        progress("Rechecking the plan and saving recovery information")
        recheck()
        if available(vault) < RESERVE:
            raise Stale("Free space fell below the safety reserve. Original untouched.")
        manifest(vault, entry)
        journal.save(entry, "prepared")
        progress("Moving original to quarantine")
        recheck(prepared=True)
        check_locations(session, path, parent, entry, vault, applying=True)
        if plan["output"]:
            check_staged_edit(vault, edit_stamp)
        check_neighbors(parent, path, plan["lrf"])
        current = info_at(parent, path.name)
        if not current or catalog.stamp(current) != session.sources[plan["source"]]["stamp"]:
            raise Stale(f"Original {str(path)!r} changed before the move. Check recovery history.")
        # "prepared" allows either place for the original and for the edit. So the drive is asked
        # once, with the last move.
        move(parent, path.name, vault, entry["stored"], not plan["output"])
        if plan["output"]:
            check_locations(session, path, parent, entry, vault, applying=True)
            if info_at(parent, path.name):
                raise Stale(f"Source path {str(path)!r} reused. Inspect recovery.")
            check_staged_edit(vault, edit_stamp)
            move(vault, "edit.mp4", parent, Path(plan["output"]).name)
        # A second mount can show the file here too. A hold there names this state.
        stored = info_at(vault, entry["stored"])
        if stored:
            entry["stored_stamp"] = catalog.stamp(stored)
        journal.save(entry, "applied")
    return entry


def available(fd):
    statv = os.fstatvfs(fd)
    return statv.f_bavail * statv.f_frsize


def restore_path(record, keep_both=False):
    path = Path(record["path"])
    if not keep_both and not record.get("restore_target"):
        return path
    run = record.get("master_id") or record["id"]
    targets = [
        str(path.with_name(f"{stem}.recovered-{run}{suffix}"))
        for stem, suffix in name_forms(path.name)
    ]
    target = record.get("restore_target", targets[0])
    if target not in targets:
        raise Stale("Unrecognized recovery destination.")
    return Path(target)


def restore(session, record, journal, progress, *, preview=False, keep_both=False):
    """Reconcile either side of each move, including interruption during Undo."""
    if preview:
        return reconcile(session, record, journal, progress, preview, keep_both)
    with journal.attempt(record["id"], "restore"):
        return reconcile(session, record, journal, progress, preview, keep_both)


def missing_file_advice(path):
    return (
        f"Check the destination {str(path)!r}. Never replace another file. "
        "If it is occupied, back up both files and move the other file to a new empty folder. "
        "Move the missing file back only if the destination is empty. Then restore it."
    )


def check_restore_target(session, record, parent, path, original, keep_both):
    in_place = info_at(parent, path.name)
    if keep_both and not record.get("restore_target"):
        occupied = info_at(parent, Path(record["path"]).name)
        if not original or not occupied or not stat.S_ISREG(occupied.st_mode) or in_place:
            raise Stale(
                "Keep both requires an occupied regular file and a free recovery name. The file is "
                f"{record['path']!r}, and its recovery name is {str(path)!r}."
            )
        if occupied.st_nlink != 1 or occupied.st_dev != session.root["device"]:
            raise Stale(
                f"Inspect the linked or cross-device conflict at {record['path']!r} manually."
            )
    if not original and not in_place:
        raise Stale(
            f"{record['path']!r} is not in its quarantine folder. Find the file. "
            + missing_file_advice(path)
        )
    if original and in_place:
        text = (
            "Original path occupied or missing. Resolve the conflict before Undo. Another file is at "
            f"{str(path)!r}."
        )
        found = info_at(parent, path.name)
        single = found and stat.S_ISREG(found.st_mode) and found.st_nlink == 1
        if keep_both or record.get("restore_target") or not single:
            text += (
                " Move that file to a new empty folder, then restore again. Its labels, choices and "
                "holds stay with the old path."
            )
        else:
            from .retire import told

            command = told(session, "restore", record["id"], "--keep-both", "--preview")
            text += Lines(
                " To keep both files, look at the new name:",
                f"  {command}",
                "Then run the command with --apply instead of --preview.",
            )
        raise Blocked(text, cause="occupied", path=record["path"], file=str(path))


def check_original_folder(session, record, path):
    """Say how to go on if the folder that a clip came from is gone."""
    try:
        with directory(session, path.parent):
            pass
    except (FileNotFoundError, NotADirectoryError) as exc:
        # On a lost drive, no folder must be created.
        session.check_volume()
        folder = repr(str(session.directory / path.parent))
        if isinstance(exc, FileNotFoundError):
            step = (
                f"The original folder of {record['path']!r} is missing. Create the folder {folder}"
            )
        else:
            step = (
                f"The original folder of {record['path']!r} is not a folder any more. Move away what "
                f"has its name now, and create the folder {folder}"
            )
        text = step + " again, then restore the clip again."
        raise Blocked(text, cause="restore", path=record["path"], file=str(path.parent)) from exc


def reconcile(session, record, journal, progress, preview, keep_both):
    path = restore_path(record, keep_both)
    check_original_folder(session, record, path)
    with directory(session, path.parent) as parent, directory(session, record["archive"]) as vault:
        progress("Verifying original and edited content")
        expected = session.live(record["original"])
        name = record["stored"]
        if preview and record["state"] == "purging":
            from .purge import locate

            name = locate(vault, record, name)
        original = info_at(vault, name)
        check_restore_target(session, record, parent, path, original, keep_both)
        original_fd, original_name = (vault, name) if original else (parent, path.name)
        original_stamp = verify(original_fd, original_name, expected)
        published = False
        if record["output"]:
            output = Path(record["output"]).name
            published = bool(info_at(parent, output))
            if published == bool(info_at(vault, "edit.mp4")):
                raise Stale(
                    f"Edited copy {record['output']!r} missing or ambiguous. Check that path and "
                    f"{record['archive'] + '/edit.mp4'!r}."
                )
            if published:
                edit_stamp = verify(parent, output, session.live(record["edited"]))
            else:
                verify(vault, "edit.mp4", session.live(record["edited"]))
        session.check_volume()
        if original or published:
            require_moves(parent)
        if preview:
            return record
        if keep_both:
            record["restore_target"] = str(path)
        journal.save(record, "restoring")
        progress("Restoring the original without overwriting")
        if original or published:
            check_locations(session, path, parent, record, vault)
        if original:
            if catalog.stamp(os.stat(name, dir_fd=vault, follow_symlinks=False)) != original_stamp:
                raise Stale(f"Quarantined original of {record['path']!r} changed.")
            # This asks the drive also if the edit moves next. The journal keeps the text of an
            # error, and the one below says that the original is restored.
            move(vault, name, parent, path.name)
        verify(parent, path.name, expected)
        if not (original or published):
            store_names(parent, vault)
        if published:
            check_locations(session, path, parent, record, vault)
            if catalog.stamp(os.stat(output, dir_fd=parent, follow_symlinks=False)) != edit_stamp:
                raise Stale("Edit changed. Original is restored. Review the edited copy.")
            move(parent, output, vault, "edit.mp4")
        journal.save(record, "restored")
    return record
