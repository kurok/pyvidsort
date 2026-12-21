"""Sequential workers and per-run budgets for media reads."""

import resource
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path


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
    home: Path
    max_bytes: int = None
    seconds: float = None
    reserve: int = 0
    duty: int = 100

    def __post_init__(self):
        self.start = time.monotonic()
        self.cpu = usage()[0]
        self.sampled = self.charged = self.read_bytes = self.probes = self.skipped = 0
        self.pause = self.home / "pause"

    def check(self, amount=0):
        if self.pause.exists():
            raise BudgetReached("Paused. Remove the work directory's pause file and rerun.")
        if self.seconds is not None and time.monotonic() - self.start >= self.seconds:
            raise BudgetReached("Time budget reached")
        if self.max_bytes is not None and self.charged + amount > self.max_bytes:
            raise BudgetReached("Media byte budget reached")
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
