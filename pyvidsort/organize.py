"""Preview or copy videos into folders by modification date or format."""

import os
import secrets
import shutil
import stat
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


def difference(video, info, target, found):
    """Compare every byte. Return None for equal files, or why the target is not a copy."""
    # Scans import this module for its formats, so load the comparison on demand.
    from .catalog import stamp
    from .duplicates import Clip, identical
    from .resources import Budget

    clips = [
        Clip(path.parent.resolve(), path.name, stamp(checked), checked.st_size)
        for path, checked in ((video, info), (target, found))
    ]
    try:
        if identical(*clips, Budget(None)):
            return None
    except OSError as exc:
        # A lost card must stop the run. Its other clips would be passed over without a message.
        video.stat()
        problem = str(exc)
        if hasattr(exc, "clip"):
            problem = f"{video if exc.clip is clips[0] else target}: {exc.strerror or exc}"
        return f"but could not be compared ({problem})"
    return "with the same size but different content"


def organize(source, destination, by="date", apply=False):
    """Scan one directory, leaving original files untouched. Return the number of conflicts."""
    conflicts = 0
    compared = False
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
            found = target.lstat()
            advice = f"Compare it with {video} before deleting either."
            if not stat.S_ISREG(found.st_mode) or found.st_size != info.st_size:
                reason = "with a different size or type"
            elif os.path.samestat(info, found):
                # Some drives give two files one number, so say only what the drive reports.
                reason = "but the drive reports it as the source file itself, not a second copy"
                advice = f"Deleting it or {video} can delete both."
            elif not apply:
                print(f"Would compare {video} with {target} (same size, content not compared)")
                continue
            else:
                if not compared:
                    compared = True
                    print(
                        "Comparing existing files byte by byte. Equal files are read in full, "
                        "which can take as long as copying them.",
                        file=sys.stderr,
                    )
                reason = difference(video, info, target, found)
            if reason:
                conflicts += 1
                print(f"Not copied. {target} exists {reason}. {advice}", file=sys.stderr)
            else:
                print(f"Skipping existing {target} (same content)")
            continue
        if not apply:
            print(f"Would copy {video} -> {target}")
            continue
        copy_file(video, target)
        print(f"Copied {video} -> {target}")
    if conflicts:
        print(
            "Some clips were not copied. Check them before you erase the source. "
            "A clip with other content needs another destination folder, "
            "or another name if both clips are in the source folder.",
            file=sys.stderr,
        )
    return conflicts
