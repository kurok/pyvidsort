"""One optional local JPEG per clip version, in the disposable preview cache."""

import base64
import math
import os
import re
import secrets
import stat
import time
from contextlib import suppress
from pathlib import Path

from . import catalog, library, media
from .review import Stale
from .suggestions import picture

MAX_JPEG = 512 * 1024


def filename(uid):
    if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{32}", uid):
        raise Stale("Invalid catalog ID.")
    return f"reference-{uid}.preview"


def read(home, uid):
    name = filename(uid)
    try:
        directory = os.open(home / "previews", os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as f:
                info = os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_JPEG:
                    return None
                data = f.read(MAX_JPEG + 1)
                if (
                    len(data) == info.st_size
                    and data.startswith(b"\xff\xd8")
                    and data.endswith(b"\xff\xd9")
                ):
                    # Some mounts defer access timestamps. Refresh this checked cache
                    # descriptor only. A read-only cache can still supply the image.
                    with suppress(OSError, NotImplementedError):
                        os.utime(f.fileno(), ns=(time.time_ns(), info.st_mtime_ns))
                    return base64.b64encode(data).decode("ascii")
        finally:
            os.close(directory)
    except OSError:
        pass
    return None


def save(index, item, home, at, budget, cap):
    if cap < 1:
        raise Stale("Preview cache disabled.")
    name = filename(item["id"])
    root = library.checked(index, item)
    if at is None:
        at = item["seek"]
    if (
        type(at) not in (float, int)
        or not item["duration"]
        or not 0 <= at < item["duration"]
        or not math.isfinite(at)
    ):
        raise Stale("Select a timestamp inside a recording with a known duration.")
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as f:
        pts, jpeg = picture(f, at, budget)
    if not (
        0 <= pts < item["duration"] + 0.1
        and len(jpeg) <= min(cap, MAX_JPEG)
        and jpeg.endswith(b"\xff\xd9")
    ):
        raise Stale("Unable to cache this reference frame.")
    budget.check()
    folder = home / "previews"
    folder.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        current = None
        try:
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        if current and (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1):
            raise Stale("Unsafe reference entry.")
        # Prune before staging so even temporary JPEG space fits the cap.
        catalog.cache(home, cap - len(jpeg))
        temp = secrets.token_hex(16) + ".partial.preview"
        fd = os.open(
            temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory
        )
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(jpeg)
            library.checked(index, item)
            os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            try:
                os.unlink(temp, dir_fd=directory)
            except FileNotFoundError:
                pass
    finally:
        os.close(directory)
    return {
        "files": 1,
        "at": pts,
        "encoded_bytes": len(jpeg),
        "reference": str(folder / name),
        **catalog.cache(home),
    }


def command(index, home, args, budget):
    with library.connect(home) as db:
        items = library.records(index, db, ids=[args.id])
        if len(items) != 1:
            raise Stale("Reconnect the expected volume and use an online ID from find.")
        return save(index, items[0], home, args.at, budget, args.cache_mib << 20)
