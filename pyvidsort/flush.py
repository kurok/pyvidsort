"""Ask a drive to store files and saved changes before a command reports success."""

import errno
import fcntl
import os
import re
import sqlite3
from contextlib import closing, contextmanager, suppress

from . import wording

# What a drive or system reports that has no such call, or a drive that is read-only. Any
# other error can be a lost drive. macOS then reports EBADF for F_FULLFSYNC, but no error
# for os.fsync.
REFUSED = {
    errno.EACCES,
    errno.EINVAL,
    errno.ENOSYS,
    errno.ENOTSUP,
    errno.ENOTTY,
    errno.EOPNOTSUPP,
    errno.EROFS,
}
# Linux cannot sync a folder that this account can write but not read. It syncs a read-only
# drive without an error. ext4 reports EROFS only after a failure of the drive.
REFUSED_ON_LINUX = REFUSED - {errno.EROFS} | {errno.EBADF}

UNCONFIRMED = (
    "pyvidsort could not confirm that the destination drive has stored every file. "
    "Eject an external drive before you unplug it."
)
UNSTORED = (
    "The change was saved, but the drive with the work directory did not confirm that it stored "
    "it. A power loss could still undo it. Check the drive, then look whether the change is there. "
    "Do not put back an older file."
)
# What SQLite says about a file that it cannot use
DAMAGED = "disk image is malformed", "file is not a database"
# A statement that ends a transaction without saving it
UNDO = re.compile(r"(\s|--.*\n|/\*(?s:.*?)\*/)*ROLLBACK\b", re.IGNORECASE)


def whole_volume():
    """Say if one call can store everything on a volume. Linux can only sync single files."""
    return hasattr(fcntl, "F_FULLFSYNC")


def sync(fd):
    """Hand a file or folder to the drive. Return False if a refusal leaves it unconfirmed.

    On Linux, os.fsync also makes the drive store it. On macOS, the drive can still keep it in
    its own memory. Only store() can confirm it there, so a refusal of os.fsync says nothing.
    """
    full = whole_volume()
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (REFUSED if full else REFUSED_ON_LINUX):
            raise
        return full
    return True


def store(fd):
    """Ask the drive to store everything that was synced before. Return if it confirmed this.

    On macOS, one call covers the whole volume. Linux has only os.fsync, which covers one file
    or folder, so there the results of sync() for all others count too.
    """
    if not whole_volume():
        return sync(fd)
    try:
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    except OSError as exc:
        if exc.errno not in REFUSED:
            raise
        return False
    return True


def store_folder(path):
    """Store a folder that is not open, with the names in it."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        synced = sync(fd)
        return store(fd) and synced
    finally:
        os.close(fd)


class Unstored(sqlite3.OperationalError):
    """The change was saved, but the drive did not confirm it. This is no failed change."""


@contextmanager
def noting(problems):
    """Go on after such a change, and add the message to the list of problems."""
    try:
        yield
    except Unstored as exc:
        problems.append(str(exc))


class Stored(sqlite3.Connection):
    """A database with the work of a person. A commit ends after the drive has stored it.

    SQLite commits by deleting its rollback journal and does not store that step, also with
    PRAGMA synchronous=EXTRA on macOS. After a power loss the file can be back, and then it
    undoes the change.
    """

    folder = None
    # The work directory, and if label_file.py has recorded the ID of this file and its labels
    home = None
    recorded = marked = False

    def store(self):
        try:
            store_folder(self.folder)
        except OSError as exc:
            raise Unstored(UNSTORED) from exc

    def commit(self):
        changed = self.in_transaction
        super().commit()
        if changed:
            self.store()

    # A COMMIT as a statement does not call commit().
    def execute(self, *args):
        open_before = self.in_transaction
        cursor = super().execute(*args)
        if open_before and not self.in_transaction and not UNDO.match(args[0]):
            self.store()
        return cursor

    def executescript(self, script):
        # The script can commit an earlier transaction, or make its own changes.
        open_before, changes = self.in_transaction, self.total_changes
        cursor = super().executescript(script)
        if not self.in_transaction and (open_before or self.total_changes != changes):
            self.store()
        return cursor

    def __exit__(self, kind, value, trace):
        # Since Python 3.10, the method of sqlite3 does not call commit().
        if kind is None:
            try:
                self.commit()
            except BaseException:
                self.rollback()
                raise
        else:
            self.rollback()
        return False


def connect(path, *, stored=False, create=True, timeout=5):
    """Open a private database so that a power loss cannot damage it.

    Every connection that can write needs this, also one that only reads, because it undoes a
    write that was interrupted. A power loss can still take back the last change. With stored, it
    cannot. Without create, a missing file is an error and not an empty database.
    """
    name = path if create else path.as_uri() + "?mode=rw"
    kind = Stored if stored else sqlite3.Connection
    db = sqlite3.connect(name, timeout=timeout, uri=not create, factory=kind)
    if stored:
        # SQLite keeps its rollback journal beside the real file, not beside a link to it.
        db.folder = path.resolve().parent
        db.home = path.parent
    # macOS otherwise lets the drive reorder the writes of a commit. This must come first: other
    # statements read the file, and that already undoes an interrupted write. It covers every
    # sync of SQLite, so checkpoint_fullfsync would add nothing.
    db.execute("PRAGMA fullfsync=ON")
    return db


def settle(path):
    """Undo a write that a power loss or a killed process interrupted.

    A connection for reading only cannot do that, so SQLite refuses to read until then.
    """
    if interrupted(path):
        # The command that needs a damaged or locked file says so itself. A lock means that the
        # write still runs, so there is nothing to wait for.
        with suppress(sqlite3.Error), closing(connect(path, create=False, timeout=0)) as db:
            db.execute("SELECT count(*) FROM sqlite_master").fetchall()


def interrupted(path):
    """Say if a rollback journal is beside a database. For a link, it is beside the real file."""
    path = path.resolve()
    return path.with_name(path.name + "-journal").exists()


def explain(exc, home):
    """Return the text of an error, with its real lines. If a database is damaged, add which one."""
    return wording.plain(exc) + damaged(exc, home)


def damaged(exc, home):
    """Name the damaged databases if this is the cause of an error, or return an empty text."""
    if home is None or not isinstance(exc, sqlite3.Error) or not str(exc).endswith(DAMAGED):
        return ""
    names = []
    for path in sorted(home.expanduser().glob("*.sqlite")):
        try:
            uri = path.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, timeout=0, uri=True)) as db:
                if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                    names.append(path.name)
        except sqlite3.Error as problem:
            if str(problem).endswith(DAMAGED):
                names.append(path.name)
    return f". Damaged in the work directory: {', '.join(names)}" if names else ""
