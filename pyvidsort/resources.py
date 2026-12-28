"""Sequential workers and per-run budgets for media reads."""

import fcntl
import os
import resource
import shutil
import stat
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

# All catalogs in the same local OS account share this advisory lock. Never
# unlink it on release. Replacing the inode would split the pool of contenders.
WORKER = Path("/tmp") / f".pyvidsort-worker-{os.getuid()}"


@contextmanager
def catalog_job(home, error=ValueError, *, wait=0):
    """Give brief page requests time to finish, then name both sources of contention."""
    with (home / "worker.lock").open("a") as lock:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise error(
                        "This catalog is busy. Another command or an open browser page is using "
                        "it. Wait for the job to finish and try again."
                    ) from exc
                time.sleep(min(0.05, left))
        try:
            yield
        finally:
            # A decoder starting on another thread can briefly inherit the open file.
            # Closing just our descriptor would leave the lock with that process.
            fcntl.flock(lock, fcntl.LOCK_UN)


class MediaBusy(ValueError):
    """A separate command or browser session already has the media slot."""


@contextmanager
def media_job(*, enabled=True, wait=0):
    if not enabled:
        yield
        return
    fd = os.open(WORKER, os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
            or info.st_size
        ):
            raise ValueError("Unsafe local media worker lock.")
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise MediaBusy("Another media job is running. Wait and retry.") from exc
                time.sleep(min(remaining, 0.05))
        active = os.stat(WORKER, follow_symlinks=False)
        if active.st_nlink != 1 or not os.path.samestat(info, active):
            raise ValueError("Local media worker lock changed.")
        yield
    finally:
        os.close(fd)


TIME_REACHED = "Time budget reached"
BYTES_REACHED = "Media byte budget reached"


class BudgetReached(Exception):
    pass


def usage():
    parts = [resource.getrusage(kind) for kind in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    return (
        sum(p.ru_utime + p.ru_stime for p in parts),
        max(p.ru_maxrss for p in parts) * (1 if sys.platform == "darwin" else 1024),
    )


@dataclass
class Budget:
    home: Path  # None for a command without a work directory
    max_bytes: int = None
    seconds: float = None
    reserve: int = 0
    duty: int = 100

    def __post_init__(self):
        self.start = time.monotonic()
        self.cpu = usage()[0]
        self.sampled = self.charged = self.read_bytes = self.probes = self.skipped = 0
        self.pause = self.home and self.home / "pause"

    def check(self, amount=0):
        if self.pause and self.pause.exists():
            raise BudgetReached("Paused. Remove the work directory's pause file and rerun.")
        if self.seconds is not None and time.monotonic() - self.start >= self.seconds:
            raise BudgetReached(TIME_REACHED)
        if self.max_bytes is not None and self.charged + amount > self.max_bytes:
            raise BudgetReached(BYTES_REACHED)
        if self.reserve and shutil.disk_usage(self.home).free < self.reserve:
            raise BudgetReached("Work disk free-space floor reached")
        self.charged += amount

    def timeout(self, default):
        if self.seconds is None:
            return default
        return max(0.001, min(default, self.seconds - (time.monotonic() - self.start)))

    def throttle(self, started):
        delay = (time.monotonic() - started) * (100 / self.duty - 1)
        while delay > 0:
            self.check()
            step = min(0.25, delay)
            time.sleep(step)
            delay -= step

    def metrics(self):
        cpu, peak = usage()
        return {
            "elapsed_seconds": round(time.monotonic() - self.start, 4),
            "cpu_seconds": round(cpu - self.cpu, 4),
            "peak_rss_bytes": peak,
            "measured_read_bytes": self.read_bytes,
            "charged_bytes": self.charged,
            "probes": self.probes,
            "skipped": self.skipped,
            "sampled_frames": self.sampled,
        }
