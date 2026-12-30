"""One optional local JPEG per clip version, in the disposable preview cache."""

import base64
import errno
import math
import os
import re
import secrets
import stat
from pathlib import Path

from . import catalog, library, media, previews, unused_frames
from .review import Stale
from .suggestions import picture

MAX_JPEG = previews.MAX_JPEG


def filename(uid):
    if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{32}", uid):
        raise Stale("Invalid catalog ID.")
    return f"reference-{uid}.preview"


def read(home, uid):
    data = previews.read(home, filename(uid))
    return base64.b64encode(data).decode("ascii") if data else None


def saved(home, items, *, strict=False):
    """Return the IDs of the clips that have a saved frame. No picture is read."""
    found = []
    if not items:
        return found
    try:
        directory = os.open(home / "previews", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for item in items:
                name = filename(item["id"])
                try:
                    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                except OSError:
                    if strict:
                        raise
                    continue
                if catalog.managed_preview(name, info):
                    found.append(item["id"])
        finally:
            os.close(directory)
    except OSError as exc:
        if strict and exc.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
            raise Stale("Unable to check saved-frame availability in the preview cache.") from exc
    return found


def filter_saved(home, items, availability):
    """Filter by cache metadata while preserving the order of the search."""
    available = set(saved(home, items, strict=True))
    want_present = availability == "present"
    return [item for item in items if (item["id"] in available) == want_present]


def refuse(others, new):
    raise Stale(
        "Saved reference frames leave no room for another one. They are kept. "
        f"To save this frame, {previews.enough(others + new)}."
    )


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
        raise Stale("Select a time inside a clip with a known duration.")
    # A full limit needs no decoding to refuse. The exact size is checked again below.
    saved = catalog.cache(home)["saved_frame_bytes"]
    if saved >= cap and not (home / "previews" / name).exists():
        refuse(saved, MAX_JPEG)
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as f:
        pts, jpeg = picture(f, at, budget)
    jpeg = unused_frames.sign(jpeg, item, root)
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
        # Other saved frames stay, so refuse before touching anything if they fill the cap.
        others = catalog.cache(home)["saved_frame_bytes"] - (current.st_size if current else 0)
        if others + len(jpeg) > cap:
            refuse(others, len(jpeg))
        # Evict temporary pictures before staging the new frame.
        trimmed = catalog.cache(home, cap - len(jpeg))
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
        **{key: trimmed[key] for key in trimmed if key.startswith("pruned_")},
    }


def command(index, home, args, budget):
    with library.connect(home) as db:
        items = library.records(index, db, ids=[args.id])
        if len(items) != 1:
            raise Stale("Reconnect the expected volume and use an online ID from find.")
        return save(index, items[0], home, args.at, budget, args.cache_mib << 20)
