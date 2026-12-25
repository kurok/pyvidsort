"""Preview or copy videos into folders by modification date or format."""

import errno
import os
import secrets
import shutil
import stat
import sys
from contextlib import closing, contextmanager, suppress
from datetime import datetime

from . import catalog
from .flush import UNCONFIRMED, store, sync, whole_volume
from .wording import safe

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


# The start of an AppleDouble file: its magic number and version 2.
APPLE_DOUBLE = bytes.fromhex("0005160700020000")

# FAT32 stores a file date in steps of two seconds.
DATE_STEP = 2 * 10**9
# What a drive or system reports that cannot store a date, access rights or flags.
UNSUPPORTED = {
    errno.EACCES,
    errno.EINVAL,
    errno.ENOSYS,
    errno.ENOTSUP,
    errno.EOPNOTSUPP,
    errno.EPERM,
}

NOT_STORED = (
    "The last copied clips can be missing, because the destination drive did not confirm that it "
    "stored them. Run the same command again. It copies what is missing."
)

# Opens a folder that can be written but not read. Linux and macOS name it differently.
SEARCH = getattr(os, "O_PATH", None) or getattr(os, "O_SEARCH", os.O_RDONLY)


def open_folder(path, dir_fd=None):
    try:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY, dir_fd=dir_fd)
    except PermissionError:
        return os.open(path, SEARCH | os.O_DIRECTORY, dir_fd=dir_fd)


@contextmanager
def opened(path):
    fd = open_folder(path)
    try:
        yield fd
    finally:
        # On exFAT and FAT32 this fails for a lost drive, and would hide the message about it.
        with suppress(OSError):
            os.close(fd)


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
        self.top = self.base
        self.changed = set()
        self.synced = True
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
                f"The {self.name} folder {safe(self.path)} was disconnected, moved or replaced "
                "during the run. Check that the right drive is connected."
            )

    def make(self, folder):
        """Create a folder below the open one, never at the empty place of a lost drive."""
        if self.base != self.path:
            self._make(self.path)
            old = self.fd
            # Hold the new folder first. After Ctrl-C, close() must not close the old one again.
            self.fd, self.base = open_folder(self.path.relative_to(self.base), old), self.path
            with suppress(OSError):
                os.close(old)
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
                    if exc.errno == errno.EEXIST:
                        raise OSError(
                            f"The copies need the folder {exc.filename!r}, but a file has this name. "
                            f"Rename the file, or choose another destination. ({exc.strerror})"
                        ) from exc
                    raise

    def reported(self, folder, synced=True):
        """Remember a folder with a reported clip, and the new folders that lead to it."""
        self.synced = self.synced and synced
        for path in (folder, *folder.parents):
            if path == self.top or self.top in path.parents:
                self.changed.add(path)

    def outer(self):
        """List the folders above that an earlier run can have created and never synced.

        It created them only if this account can write to the folder that holds the first one.
        """
        device = os.fstat(self.fd).st_dev
        for folder in self.top.parents:
            if os.stat(folder).st_dev != device or not os.access(folder, os.W_OK):
                break
            yield folder

    def store(self):
        """Ask the drive to store the reported clips. Return if it confirmed this."""
        folders, self.changed = self.changed, set()
        if not folders:
            return True
        try:
            return self._store(folders)
        except KeyboardInterrupt:
            # Not asked to the end, so the next call has to ask again.
            self.changed = folders
            raise

    def _store(self, folders):
        """A linked folder can be on another drive, so ask once for each volume."""
        self.check()
        if not whole_volume():
            folders = folders.union(self.outer())
        volumes = {}
        confirmed = [self.synced]
        try:
            for path in sorted(folders):
                with opened(path) as fd:
                    confirmed.append(sync(fd))
                    volumes[os.fstat(fd).st_dev] = path
            for path in volumes.values():
                with opened(path) as fd:
                    confirmed.append(store(fd))
        except OSError:
            self.check()
            raise
        self.check()
        return all(confirmed)


def is_helper(path, folder=None):
    """Recognize a file that macOS adds on drives such as exFAT. A clip can have such a name.

    organize and scan must both use this rule. A scan gives its open folder and a name in it.
    """
    if not os.path.basename(path).startswith("._"):
        return False
    if not stat.S_ISREG(os.stat(path, dir_fd=folder, follow_symlinks=False).st_mode):
        return False
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        return os.read(fd, len(APPLE_DOUBLE)) == APPLE_DOUBLE
    finally:
        os.close(fd)


def find_clips(source):
    """List the clips in one folder and count the helper files of macOS.

    A file that cannot be checked is reported later.
    """
    clips = []
    helpers = 0
    for path in sorted(source.iterdir()):
        if catalog.suffix(path).lower() not in FORMATS:
            continue
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            if is_helper(path):
                helpers += 1
                continue
        except OSError:
            pass
        clips.append(path)
    return clips, helpers


def publish(partial, target):
    """Give a finished copy its final name without replacing another file."""
    try:
        os.link(partial, target)
    except FileExistsError:
        raise
    except OSError:
        # exFAT and FAT32 have no hard links.
        if os.path.lexists(target):
            raise FileExistsError(f"{safe(target)} appeared during the copy") from None
        os.rename(partial, target)
    else:
        os.unlink(partial)


def copy_file(video, target, destination, check):
    """Keep an incomplete copy under a hidden name that scans and reruns ignore.

    Return the error if the drive or system does not support an attribute of the source.
    """
    destination.make(target.parent)
    partial = target.parent / f".pyvidsort-{secrets.token_hex(16)}.part"
    try:
        with video.open("rb") as original, partial.open("xb") as copy:
            before = os.fstat(original.fileno())
            shutil.copyfileobj(original, copy)
            copy.flush()
            # The source can be lost after the final name, so set the date before it. Not every
            # drive can store a date. The caller checks the result.
            with suppress(OSError):
                os.utime(copy.fileno(), ns=(before.st_atime_ns, before.st_mtime_ns))
            os.fsync(copy.fileno())
            after = os.fstat(original.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or (
                os.fstat(copy.fileno()).st_size != before.st_size
            ):
                raise OSError(f"{safe(video)} changed during the copy. Rerun to try again.")
        check()
        publish(partial, target)
        destination.reported(target.parent)
    finally:
        partial.unlink(missing_ok=True)
    # The path of a lost drive can lead to a file of another one.
    check()
    # A locked source passes its flag on, so the staging file must be gone by now.
    try:
        shutil.copystat(video, target)
    except OSError as exc:
        if exc.errno not in UNSUPPORTED:
            raise
        return exc
    return None


def other_date(video, info, target, found):
    """Say so if a copy has another file date. A person can want this, so never change it."""
    if abs(info.st_mtime_ns - found.st_mtime_ns) <= DATE_STEP:
        return False
    dates = [
        datetime.fromtimestamp(item.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        for item in (found, info)
    ]
    print(
        f"The file date of {safe(target)} is {dates[0]}, but {safe(video)} has {dates[1]}.",
        file=sys.stderr,
    )
    return True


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
            problem = f"{safe(video if exc.clip is clips[0] else target)}: {exc.strerror or exc}"
        return f"but could not be compared ({problem})"
    return "with the same size but different content"


def known_helper(path, check):
    """Recognize a helper file at the destination. One that cannot be read can be a video."""
    try:
        return is_helper(path)
    except OSError as exc:
        # A lost drive must stop the run. One unreadable file must not.
        check()
        print(f"{safe(path)} could not be read ({exc.strerror or exc}).", file=sys.stderr)
        return False


def shared_name(video, target, check):
    """Return a video and the clip for which macOS would treat it as a helper file, or None.

    On drives such as exFAT, macOS replaces, moves and deletes ._clip.mp4 together with clip.mp4.
    It does not look at the content first, so a real video with such a name would be lost.
    """
    if video.name.startswith("._"):
        for path in (video, target):
            clip = path.with_name(video.name[2:])
            if os.path.lexists(clip):
                return video, clip
    hidden = target.with_name(f"._{video.name}")
    if os.path.lexists(hidden) and not known_helper(hidden, check):
        return hidden, target
    return None


def helper_note(count):
    return (
        f"Helper files of macOS left out: {count}. "
        'Their names start with "._" and they are not videos.'
    )


def copy_clips(clips, helpers, destination, by, apply, check):
    copied = same = dates = failed = 0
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
                print(f"Not copied. {safe(video)} {problem}.", file=sys.stderr)
                continue
            folder = catalog.suffix(video).lower()[1:]
            if by == "date":
                folder = datetime.fromtimestamp(info.st_mtime).strftime("%Y/%m")
            target = destination.path / folder / video.name
            exists = os.path.lexists(target)
            # A lost drive looks like a destination without this file, and another card can
            # hold a clip with this name. So check both folders after looking at the files.
            check()
            # In a rerun, the helper file of clip.mp4 has the name of the refused ._clip.mp4.
            if exists and not (known_helper(target, check) and shared_name(video, target, check)):
                found = target.lstat()
                advice = f"Compare it with {safe(video)} before deleting either."
                if not stat.S_ISREG(found.st_mode) or found.st_size != info.st_size:
                    reason = "with a different size or type"
                elif os.path.samestat(info, found):
                    # Some drives give two files one number, so say only what the drive reports.
                    reason = "but the drive reports it as the source file itself, not a second copy"
                    advice = f"Deleting it or {safe(video)} can delete both."
                elif not apply:
                    print(
                        f"Would compare {safe(video)} with {safe(target)} (same size, content not compared)"
                    )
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
                    if not reason:
                        # Another program can have copied it a moment ago.
                        with open(target, "rb") as copy:
                            synced = sync(copy.fileno())
                        destination.reported(target.parent, synced)
                if reason:
                    failed += 1
                    print(f"Not copied. {safe(target)} exists {reason}. {advice}", file=sys.stderr)
                else:
                    same += 1
                    print(f"Skipping existing {safe(target)} (same content)")
                    dates += other_date(video, info, target, found)
                continue
            if shared := shared_name(video, target, check):
                failed += 1
                print(
                    f"Not copied. {safe(video)} is not safe to copy. On drives such as exFAT, macOS can "
                    f"replace or delete {safe(shared[0])} together with {safe(shared[1])}. "
                    f"Give {safe(shared[0])} another name.",
                    file=sys.stderr,
                )
                continue
            if not apply:
                print(f"Would copy {safe(video)} -> {safe(target)}")
                continue
            problem = copy_file(video, target, destination, check)
            info, found = video.lstat(), target.lstat()
            copied += 1
            print(f"Copied {safe(video)} -> {safe(target)}")
            if other_date(video, info, target, found):
                dates += 1
            elif problem:
                print(
                    f"{safe(target)} has the file date of {safe(video)}, but not all of its other attributes "
                    f"({problem.strerror or problem}).",
                    file=sys.stderr,
                )
        except OSError:
            print(
                f"The {'copy' if apply else 'preview'} is not complete. "
                f"It stopped at clip {number} of {len(clips)}, {safe(video)}. "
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
    try:
        confirmed = destination.store()
    except OSError:
        print(
            "The copy is not complete. The destination drive did not store all clips, so the "
            "last copied clips can be missing. Solve the problem below and connect the drive "
            "again. Then run the same command again. It copies what is missing.",
            file=sys.stderr,
        )
        raise
    if helpers:
        print(helper_note(helpers), file=sys.stderr)
    if failed:
        print(
            "The copy is not complete. Some clips were not copied. "
            "Check them before you erase the source. "
            "A clip with other content needs another destination folder, "
            "or another name if both clips are in the source folder. "
            "For any other problem, solve it and run the same command again.",
            file=sys.stderr,
        )
    elif apply:
        print(
            f"Clips: {len(clips)}. Copied: {copied}. Already there with the same content: {same}."
            + (f" With another file date: {dates}." if dates else ""),
            file=sys.stderr,
        )
    if not confirmed:
        print(UNCONFIRMED, file=sys.stderr)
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
            clips, helpers = find_clips(source)
            if not clips:
                with os.scandir(source) as entries:
                    folders = sum(entry.is_dir(follow_symlinks=False) for entry in entries)
        except OSError:
            card.check()
            raise
        if not clips:
            card.check()
            print(
                f"Nothing to copy. {safe(source)} holds no video file in a supported format. "
                f"Only this folder was read. Subfolders that were not read: {folders}.",
                file=sys.stderr,
            )
            if helpers:
                print(helper_note(helpers), file=sys.stderr)
            return 0
        try:
            return copy_clips(clips, helpers, drive, by, apply, check)
        except BaseException as problem:
            # The clips before the stop are reported as copied. The first problem matters more.
            try:
                if not drive.store():
                    print(UNCONFIRMED, file=sys.stderr)
            except (OSError, KeyboardInterrupt) as exc:
                # The message about a lost destination drive says this already.
                if isinstance(exc, KeyboardInterrupt) or str(exc) != str(problem):
                    print(NOT_STORED, file=sys.stderr)
            raise
