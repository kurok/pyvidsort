"""Small disposable JPEGs. The catalog holds only timestamps and checksums."""

import hashlib
import os
import re
import time
from contextlib import contextmanager, suppress

from .catalog import PREVIEW, PreviewIndex, managed_preview, saved, saved_result, stamp

MAX_JPEG = 512 * 1024


def enough(size):
    """Name a limit that holds this size. A higher limit never costs a saved frame."""
    return f"use --cache-mib {-(-size >> 20)} or more"


def valid(data):
    return len(data) <= MAX_JPEG and data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")


def sample_key(key, features):
    # Bind positions in the digest list to this exact source and set of
    # decoded times. A separate small row avoids SQLite overflow pages.
    root, path, mode, cache_key = key
    digest = hashlib.sha256((cache_key + "\n" + features).encode()).hexdigest()
    return root, path, "pictures:" + mode, digest


def checksums(db, key, features):
    """Return the saved checksums of the pictures. A damaged list is the same as no pictures."""
    digests = saved(saved_result(db, sample_key(key, features)))
    good = isinstance(digests, list) and all(map(sample_name, digests))
    return digests if good else []


def sample_name(digest):
    if isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest):
        return f"sample-{digest}.preview"
    return None


def read(home, name, digest=None):
    if not name or not PREVIEW.fullmatch(name):
        return None
    try:
        directory = os.open(home / "previews", os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(fd)
            if not managed_preview(name, info) or info.st_size > MAX_JPEG:
                return None
            data = f.read(MAX_JPEG + 1)
            if len(data) != info.st_size or not valid(data):
                return None
            if digest is not None and hashlib.sha256(data).hexdigest() != digest:
                return None
            with suppress(OSError, NotImplementedError):
                os.utime(fd, ns=(time.time_ns(), info.st_mtime_ns))
            return data
    except OSError:
        return None


class SampleCache(PreviewIndex):
    def __init__(self, directory, cap):
        super().__init__(directory)
        self.cap = cap
        # Saved frames never make way. Only the rest is open to samples.
        self.frames = self.report()["saved_frame_bytes"]
        self.prune(cap)
        # The sizes of the pictures of this job, reused or new, with or without room for them.
        self.wanted = {}

    def count(self, frames):
        return sum(sample_name(digest) in self.entries for digest in frames.get("previews", []))

    def available(self, frames):
        return self.count(frames) == len(frames["previews"]) == len(frames["usable"])

    def use(self, frames):
        """Put reused samples behind all others, so that new ones do not push them out first."""
        for name in map(sample_name, frames["previews"]):
            info = self.entries.pop(name)
            place = {"dir_fd": self.directory, "follow_symlinks": False}
            with suppress(OSError, NotImplementedError):
                # Never touch a replaced file. Its eviction then reports the change.
                if stamp(os.stat(name, **place)) == stamp(info):
                    os.utime(name, ns=(time.time_ns(), info.st_mtime_ns), **place)
                    info = os.stat(name, **place)
            self.entries[name] = info
            self.wanted[name] = info.st_size

    def put(self, jpeg):
        if not valid(jpeg) or len(jpeg) > self.cap:
            raise OSError("Sample exceeds the preview limit or is incomplete.")
        digest = hashlib.sha256(jpeg).hexdigest()
        name = sample_name(digest)
        # Regeneration repairs an interrupted or damaged sample. Never
        # overwrite an unknown entry, symlink or multiply linked file.
        if name in self.entries:
            self.evict(name)
        self.wanted[name] = len(jpeg)
        if self.frames + len(jpeg) > self.cap:
            # Samples only save work later. Do not fail, and leave the other samples alone.
            return digest
        self.prune(self.cap - len(jpeg))
        fd = os.open(
            name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_EXCL, 0o600, dir_fd=self.directory
        )
        # Readers verify the digest, so partial files cannot be used even
        # after a crash. Include them in the shared cap until eviction.
        with os.fdopen(fd, "wb", buffering=0) as f:
            try:
                if f.write(jpeg) != len(jpeg):
                    raise OSError("Incomplete cached picture.")
            finally:
                info = os.fstat(fd)
                self.entries[name] = info
                self.size += info.st_size
        return digest

    def advice(self, missing, total):
        """Count pictures without room and those that later pictures pushed out."""
        return (
            f"{missing} of {total} pictures were not kept, because the limit for saved pictures is "
            "full. This does not change the results. A later run that saves pictures reads these "
            f"clips again. To keep their pictures, {enough(self.frames + sum(self.wanted.values()))} "
            "(cache_mib in a batch job)."
        )


@contextmanager
def samples(home, cap):
    folder = home / "previews"
    folder.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield SampleCache(directory, cap)
    finally:
        os.close(directory)
