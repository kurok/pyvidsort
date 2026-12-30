"""Optional per-stage sampling of resident bytes in the local trial process tree."""

import threading
from contextlib import contextmanager

INTERVAL_MS = 250


def require_sampler():
    """Check the optional dependency before a timed trial starts."""
    try:
        import psutil
    except (ImportError, OSError):
        raise SystemExit(
            "--sample-memory requires psutil. Install it with python -m pip install psutil."
        ) from None
    return psutil


def resident_bytes(backend):
    root = backend.Process()
    total = root.memory_info().rss
    for child in root.children(recursive=True):
        try:
            total += child.memory_info().rss
        except backend.NoSuchProcess:
            continue  # It finished between enumeration and the read.
    return total


@contextmanager
def observe_memory(enabled):
    """Keep only the largest observed sum. A failed reading contributes no partial sum."""
    if not enabled:
        yield None
        return

    backend = require_sampler()
    result = {
        "scope": "process_tree",
        "interval_ms": INTERVAL_MS,
        "samples": 0,
        "missed_samples": 0,
        "peak_rss_bytes": None,
    }
    stop = threading.Event()

    def sample():
        try:
            rss = resident_bytes(backend)
        except Exception:  # noqa: BLE001 - isolate diagnostics from the trial and private errors
            result["missed_samples"] += 1
        else:
            result["samples"] += 1
            result["peak_rss_bytes"] = max(rss, result["peak_rss_bytes"] or 0)

    def monitor():
        while not stop.wait(INTERVAL_MS / 1000):
            sample()

    sample()
    worker = threading.Thread(target=monitor, daemon=True)
    worker.start()
    try:
        yield result
    finally:
        stop.set()
        worker.join()
        sample()
