"""Preview or copy videos into folders by modification date or format."""

import os
import secrets
import shutil
import stat
import sys
from contextlib import closing, suppress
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


# Opens a folder that can be written but not read. Linux and macOS name it differently.
SEARCH = getattr(os, "O_PATH", None) or getattr(os, "O_SEARCH", os.O_RDONLY)


def open_folder(path, dir_fd=None):
    try:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY, dir_fd=dir_fd)
    except PermissionError:
        return os.open(path, SEARCH | os.O_DIRECTORY, dir_fd=dir_fd)


class HeldFolder:
    """Keep a folder open and check that its path still leads to it.

    Another card at the same path can have the same device and folder numbers. Only the
    open folder shows that the first one was disconnected. For a folder that does not
    exist yet, keep the nearest existing one above it.
    """

    def __init__(self, path, name, create=False):
        self.path = self.base = path
        self.name = name
        found = None
        # From the top down. If the drive is lost meanwhile, another folder is opened below.
        for folder in (*reversed(path.parents), path) if create else (path,):
            try:
                found = os.stat(folder)
            except OSError:
                break
            self.base = folder
        self.fd = open_folder(self.base)
        try:
            self.check(found)
        except OSError:
            self.close()
            raise

    def close(self):
        # On exFAT and FAT32 this fails for a lost drive, and would hide the message about it.
        with suppress(OSError):
            os.close(self.fd)

    def check(self, found=None):
        try:
            same = os.path.samestat(os.fstat(self.fd), found or os.stat(self.base))
        except OSError:
            same = False
        if not same:
            raise OSError(
                f"The {self.name} folder {self.path} was disconnected, moved or replaced "
                "during the run. Check that the right drive is connected."
            )

    def make(self, folder):
        """Create a folder below the open one, never at the empty place of a lost drive."""
        if self.base != self.path:
            self._make(self.path)
            fd = open_folder(self.path.relative_to(self.base), self.fd)
            self.close()
            self.fd, self.base = fd, self.path
        self._make(folder)
        self.check()

    def _make(self, folder):
        relative = folder.relative_to(self.base)
        for part in [relative, *relative.parents][-2::-1]:
            try:
                os.mkdir(part, dir_fd=self.fd)
            except OSError as exc:
                # For an existing folder, a drive can also report another error than EEXIST.
                if not os.path.isdir(self.base / part):
                    exc.filename = str(self.base / part)
                    raise


def find_clips(source):
    """List the clips in one folder. A file that cannot be checked is reported later."""
    clips = []
    for path in sorted(source.iterdir()):
        if path.suffix.lower() not in FORMATS:
            continue
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
        except OSError:
            pass
        clips.append(path)
    return clips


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


def copy_file(video, target, destination, check):
    """Keep an incomplete copy under a hidden name that scans and reruns ignore."""
    destination.make(target.parent)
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
        check()
        publish(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    # The path of a lost drive can lead to a file of another one.
    check()
    # A locked source passes its flag on, so the staging file must be gone by now.
    shutil.copystat(video, target)


def difference(video, info, target, found, check):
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
        # A lost drive must stop the run. One damaged file must not.
        check()
        problem = str(exc)
        if hasattr(exc, "clip"):
            problem = f"{video if exc.clip is clips[0] else target}: {exc.strerror or exc}"
        return f"but could not be compared ({problem})"
    return "with the same size but different content"


def copy_clips(clips, destination, by, apply, check):
    failed = 0
    compared = False
    for number, video in enumerate(clips, 1):
        try:
            problem = None
            try:
                info = video.lstat()
            except OSError as exc:
                # With a lost card, every clip disappears. Report the card, not each clip.
                check()
                problem = "disappeared during the run"
                if not isinstance(exc, FileNotFoundError):
                    problem = f"could not be checked ({exc.strerror or exc})"
            else:
                if not stat.S_ISREG(info.st_mode):
                    check()
                    problem = "is no longer a file"
            if problem:
                failed += 1
                print(f"Not copied. {video} {problem}.", file=sys.stderr)
                continue
            folder = video.suffix.lower()[1:]
            if by == "date":
                folder = datetime.fromtimestamp(info.st_mtime).strftime("%Y/%m")
            target = destination.path / folder / video.name
            exists = os.path.lexists(target)
            # A lost drive looks like a destination without this file, and another card can
            # hold a clip with this name. So check both folders after looking at the files.
            check()
            if exists:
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
                    reason = difference(video, info, target, found, check)
                if reason:
                    failed += 1
                    print(f"Not copied. {target} exists {reason}. {advice}", file=sys.stderr)
                else:
                    print(f"Skipping existing {target} (same content)")
                continue
            if not apply:
                print(f"Would copy {video} -> {target}")
                continue
            copy_file(video, target, destination, check)
            print(f"Copied {video} -> {target}")
        except OSError:
            print(
                f"The {'copy' if apply else 'preview'} is not complete. "
                f"It stopped at clip {number} of {len(clips)}, {video}. "
                + (
                    "If the destination drive was lost, the last copied clips can be missing too. "
                    if apply
                    else ""
                )
                + "Solve the problem below, then run the same command again."
                + (" It copies what is missing." if apply else ""),
                file=sys.stderr,
            )
            check()
            raise
    if failed:
        print(
            "The copy is not complete. Some clips were not copied. "
            "Check them before you erase the source. "
            "A clip with other content needs another destination folder, "
            "or another name if both clips are in the source folder. "
            "For any other problem, solve it and run the same command again.",
            file=sys.stderr,
        )
    return failed


def organize(source, destination, by="date", apply=False):
    """Copy the clips of one folder. Return how many could not be copied. Originals stay."""
    # Hold both folders before the first look at the drives. Listing a card can take a while.
    with (
        closing(HeldFolder(source, "source")) as card,
        closing(HeldFolder(destination, "destination", create=True)) as drive,
    ):

        def check():
            card.check()
            drive.check()

        try:
            clips = find_clips(source)
        except OSError:
            card.check()
            raise
        if not clips:
            card.check()
            print(
                f"Nothing to copy. {source} holds no video file in a supported format. "
                "Files in its subfolders are not copied.",
                file=sys.stderr,
            )
            return 0
        return copy_clips(clips, drive, by, apply, check)
