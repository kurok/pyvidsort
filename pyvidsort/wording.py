"""Write counts and system errors in plain words. The text of the system itself comes last."""

import errno
import json
import os
import stat

from . import needs
from .commands import Lines

DENIED = (errno.EACCES, errno.EPERM)
FULL = (errno.ENOSPC, errno.EDQUOT)
GONE = (errno.ENOENT, errno.ENOTDIR, errno.ELOOP)


def count(number, one, many=None):
    """Return a number with its noun, in the singular for exactly one."""
    return f"{number} {one if number == 1 else many or one + 's'}"


def safe(value):
    """Return a value from a file or a saved text for a terminal, without control characters."""
    if isinstance(value, Lines):
        # pyvidsort wrote these lines. Only a break inside of one can come from a name.
        return Lines(*map(safe, value.lines))
    text = str(value)
    return text if text.isprintable() else repr(text)


def record(value, indent=None):
    """Return JSON for a terminal. It still means the same, because only escapes of JSON are new."""
    text = json.dumps(value, ensure_ascii=False, indent=indent)
    # A real line break is never part of a value.
    return "".join(c if c.isprintable() or c == "\n" else json.dumps(c)[1:-1] for c in text)


def problem(exc):
    """Say what happened to a file or folder that a person named, and what to do next."""
    code = exc.errno
    if path := getattr(exc, "clip_path", None):
        what, advice = clip_problem(exc)
        return f"{path!r}: {what}", advice
    known = isinstance(exc.filename, (str, bytes, os.PathLike))
    name = repr(os.fsdecode(exc.filename)) if known else ""
    it, drive = name or "A file or folder", f"The drive of {name}" if name else "The drive"
    if code == errno.ENOENT:
        return f"{it} does not exist.", (
            "Check the path. If it is on another drive, connect that drive."
        )
    if code == errno.EEXIST:
        return f"{it} already exists, and pyvidsort does not replace it.", "Choose another name."
    if code == errno.ENOTDIR:
        return f"{it} is not a folder.", "Choose a folder."
    if code == errno.EISDIR:
        return f"{it} is a folder, not a file.", "Choose the name of a file."
    if code in DENIED:
        return f"This account has no access to {name or 'a file or folder'}.", (
            "Change the access rights, or choose another place."
        )
    if code in FULL:
        return f"{drive} is full.", "Free some space on it, then try again."
    if code == errno.EROFS:
        return f"{drive} is read-only.", "Choose a place where you can write."
    if code in (errno.EAGAIN, errno.EWOULDBLOCK):
        return f"{it} is in use by another program.", "Wait until it has finished, then try again."
    about = f" with {name}" if name else ""
    return f"The system reported a problem{about}.", "Check the drive, then try again."


def clip_problem(exc):
    """Say what happened to a clip of the last scan. Its path is beside the text already."""
    if exc.errno in GONE and not os.path.isabs(os.fsdecode(exc.filename or "")):
        return (
            "The file was moved, renamed, replaced or deleted since the last scan.",
            "Scan the volume again.",
        )
    if exc.errno in GONE:
        # Only the folder of the volume is opened by its full path.
        return f"The folder {os.fsdecode(exc.filename)!r} cannot be reached.", "Connect its drive."
    if exc.errno in DENIED:
        return (
            "This account has no access to the file.",
            "Change its access rights, then try again.",
        )
    return problem(OSError(exc.errno, exc.strerror))


def described(exc, find, step=True):
    """Join what happened, the next step and the text of the system. A step can be given."""
    if not isinstance(exc, OSError) or exc.errno is None:
        return " ".join([str(exc).rstrip(".") + ".", step]) if isinstance(step, str) else str(exc)
    if isinstance(exc, FileNotFoundError) and exc.filename in needs.FFMPEG:
        return needs.program(exc.filename)
    what, advice = find(exc)
    advice = step if isinstance(step, str) else advice
    return " ".join([what, *([advice] if step else []), f"({safe(exc.strerror)})"])


def plain(exc):
    """Return the text of an error. One that pyvidsort wrote itself stays as it is."""
    return described(exc, problem)


def clip(exc, step=True):
    """Return the same for a clip, whose path is beside the text.

    With a text as the step, it replaces the usual advice. Without a step, there is no advice.
    """
    return described(exc, clip_problem, step)


def new_file(path):
    """Open a new private file for writing. Never replace a file that is there."""
    try:
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileNotFoundError as exc:
        raise missing_folder(os.path.dirname(path)) from exc
    except NotADirectoryError as exc:
        exc.filename = os.path.dirname(path)
        raise


def input_file(path):
    """Raise the plain error for a file that a command must read, if it is missing or a folder."""
    try:
        mode = os.lstat(path).st_mode
    except NotADirectoryError as exc:
        exc.filename = os.path.dirname(path)
        raise
    if stat.S_ISDIR(mode):
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), os.fspath(path))


def work_folder(home):
    """Create the private work directory if it does not exist."""
    try:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
    except FileExistsError as exc:
        code = errno.ENOTDIR
        raise NotADirectoryError(code, os.strerror(code), exc.filename) from exc


def real_folder(path):
    """Return the real path of a folder that must exist."""
    try:
        return path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise missing_folder(path) from exc


def missing_folder(path):
    """Return the error for a folder that a person must make. It can also be on a lost drive."""
    return FileNotFoundError(
        f"The folder {os.fspath(path)!r} does not exist. If it is on another drive, connect that "
        "drive. If not, create the folder first. Then try again."
    )
