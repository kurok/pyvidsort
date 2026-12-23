"""Preview or copy videos into folders by modification date or format."""

import os
import secrets
import shutil
import sys
from datetime import datetime

FORMATS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".m4v",
    ".wmv",
    ".flv",
    ".mpg",
    ".mpeg",
    ".3gp",
    ".mts",
    ".m2ts",
}


def publish(partial, target):
    """Give a finished copy its final name without replacing another file."""
    try:
        os.link(partial, target)
    except FileExistsError:
        raise
    except OSError:
        # exFAT and FAT32 have no hard links.
        if os.path.lexists(target):
            raise FileExistsError(f"{target} appeared during the copy") from None
        os.rename(partial, target)
    else:
        os.unlink(partial)


def copy_file(video, target):
    """Keep an incomplete copy under a hidden name that scans and reruns ignore."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.parent / f".pyvidsort-{secrets.token_hex(16)}.part"
    try:
        with video.open("rb") as original, partial.open("xb") as copy:
            before = os.fstat(original.fileno())
            shutil.copyfileobj(original, copy)
            copy.flush()
            os.fsync(copy.fileno())
            after = os.fstat(original.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or (
                os.fstat(copy.fileno()).st_size != before.st_size
            ):
                raise OSError(f"{video} changed during the copy. Rerun to try again.")
        publish(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    # A locked source passes its flag on, so the staging file must be gone by now.
    shutil.copystat(video, target)


def organize(source, destination, by="date", apply=False):
    """Scan one directory, leaving original files untouched. Return the number of conflicts."""
    conflicts = 0
    for video in sorted(source.iterdir()):
        extension = video.suffix.lower()
        if extension not in FORMATS or video.is_symlink() or not video.is_file():
            continue
        info = video.stat()
        folder = extension[1:]
        if by == "date":
            folder = datetime.fromtimestamp(info.st_mtime).strftime("%Y/%m")
        target = destination / folder / video.name
        if os.path.lexists(target):
            if target.is_symlink() or not target.is_file() or target.stat().st_size != info.st_size:
                conflicts += 1
                print(
                    f"Not copied. {target} exists with a different size or type. "
                    f"Compare it with {video} before deleting either.",
                    file=sys.stderr,
                )
            else:
                print(f"Skipping existing {target}")
            continue
        if not apply:
            print(f"Would copy {video} -> {target}")
            continue
        copy_file(video, target)
        print(f"Copied {video} -> {target}")
    return conflicts
