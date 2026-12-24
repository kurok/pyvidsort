"""Ask a drive to store files before a command reports success."""

import errno
import fcntl
import os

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
