"""Small disposable JPEGs. The catalog holds only timestamps and checksums."""

import hashlib
import json
import os
import re
import time
from contextlib import contextmanager, suppress

from .catalog import PREVIEW, PreviewIndex, managed_preview

MAX_JPEG = 512 * 1024


def valid(data):
    return len(data) <= MAX_JPEG and data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")


def sample_key(key, features):
    # Bind positions in the digest list to this exact source and set of
    # decoded times. A separate small row avoids SQLite overflow pages.
    root, path, mode, cache_key = key
    digest = hashlib.sha256((cache_key + "\n" + features).encode()).hexdigest()
    return root, path, "pictures:" + mode, digest


def checksums(db, key, features):
    row = db.execute(
        "SELECT features FROM signatures WHERE root=? AND path=? AND mode=? AND cache_key=?",
        sample_key(key, features),
    ).fetchone()
    return json.loads(row[0]) if row else []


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
        self.prune(cap)

    def count(self, frames):
        return sum(sample_name(digest) in self.entries for digest in frames.get("previews", []))

    def available(self, frames):
        return self.count(frames) == len(frames["usable"])

    def put(self, jpeg):
        if not valid(jpeg) or len(jpeg) > self.cap:
            raise OSError("Sample exceeds the preview limit or is incomplete.")
        digest = hashlib.sha256(jpeg).hexdigest()
        name = sample_name(digest)
        # Regeneration repairs an interrupted or damaged sample. Never
        # overwrite an unknown entry, symlink or multiply linked file.
        if name in self.entries:
            self.evict(name)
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


@contextmanager
def samples(home, cap):
    folder = home / "previews"
    folder.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield SampleCache(directory, cap)
    finally:
        os.close(directory)
