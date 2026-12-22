"""Opt-in private read-only measurements. Emit aggregate counters only."""

import argparse
import glob
import io
import json
import os
import stat
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr
from pathlib import Path

from pyvidsort import catalog, media
from pyvidsort.cli import parser, run
from pyvidsort.resources import WORKER, Budget, BudgetReached, media_job
from pyvidsort.review import Stale
from pyvidsort.suggestions import picture
from tools.device_reads import DeviceReads, Unavailable


class TrialDirectoryError(ValueError):
    """Path-free diagnostic for an unsafe or unavailable scratch directory."""


def within_source(root, folder):
    # Compare identities as well as spelling on case-insensitive filesystems.
    if folder.is_relative_to(root):
        return True
    source = root.stat()
    return any(os.path.samestat(source, p.stat()) for p in (folder, *folder.parents))


def trial_directory(root, *other_roots):
    """Choose a private parent without tempfile's create-and-unlink discovery probe."""
    location = os.getenv("TMPDIR") or os.getenv("TEMP") or os.getenv("TMP") or "/tmp"
    try:
        parent = Path(location).resolve(strict=True)
        worker = WORKER.parent.resolve(strict=True)
        if any(
            within_source(source, parent) or within_source(source, worker)
            for source in (root, *other_roots)
        ):
            raise TrialDirectoryError(
                "Keep temporary files and the worker lock outside the video source."
            )
        return tempfile.TemporaryDirectory(prefix="pyvidsort-check-", dir=parent)
    except (OSError, RuntimeError):
        raise TrialDirectoryError(
            "Set TMPDIR to a writable directory outside the video source."
        ) from None


def sample_paths(paths, count):
    """Select the midpoint of each equally sized slice of sorted nonempty paths."""
    paths = sorted(paths)
    limit = min(len(paths), count)
    return [paths[((2 * i + 1) * len(paths)) // (2 * limit)] for i in range(limit)]


def storage(home):
    """Count regular files in just the current, disposable profile."""
    sizes = {"database": 0, "journal": 0, "cache": 0, "other": 0}

    def fail(error):
        if not isinstance(error, FileNotFoundError):
            raise error

    for folder, _, files, fd in os.fwalk(home, onerror=fail):
        for name in files:
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue  # SQLite removed a transient file before stat.
            if not stat.S_ISREG(info.st_mode):
                continue
            category = "other"
            if Path(folder) == home / "previews" and catalog.managed_preview(name, info):
                category = "cache"
            elif Path(folder) == home:
                if name.endswith(".sqlite"):
                    category = "database"
                elif ".sqlite-" in name:
                    category = "journal"
            sizes[category] += info.st_size
    sizes["temporary"] = sizes["journal"] + sizes["other"]
    sizes["total"] = sizes["database"] + sizes["cache"] + sizes["temporary"]
    return sizes


@contextmanager
def observe_storage(home):
    """Sample logical file lengths. Short-lived files may fall between observations."""
    home.mkdir(mode=0o700, exist_ok=True)
    stop = threading.Event()
    peaks = {}
    result = {"interval_ms": 10, "samples": 0, "peak_bytes": peaks}

    def sample():
        for category, size in storage(home).items():
            peaks[category] = max(peaks.get(category, 0), size)
        result["samples"] += 1

    def monitor():
        start = time.thread_time()
        while not stop.wait(result["interval_ms"] / 1000):
            sample()
        result["monitor_cpu_seconds"] = round(time.thread_time() - start, 6)

    sample()
    with ThreadPoolExecutor(max_workers=1) as worker:
        future = worker.submit(monitor)
        try:
            yield result
        finally:
            stop.set()
            future.result()  # Never report a partial result after a sampling error.
            sample()


def execute(home, command, *params, sample_storage=False):
    # No arbitrary CLI flags or media operations can enter from a manifest.
    if command not in {"scan", "duplicates", "analyze", "rank"}:
        raise ValueError("Read-only checks only.")
    args = parser().parse_args(
        [command, *params, "--work-dir", str(home), "--volume", "Trial", "--max-seconds", "90"]
    )
    with redirect_stderr(io.StringIO()):
        if not sample_storage:
            return run(args)
        with observe_storage(home) as observation:
            result = run(args)
    result["storage"] = observation
    return result


def totals(home, data):
    return {
        **({"storage": data["storage"]} if "storage" in data else {}),
        **({"device_read_bytes": data["device_read_bytes"]} if "device_read_bytes" in data else {}),
        "metrics": data["metrics"],
        "errors": len(data.get("errors", [])),
        "warnings": len(data.get("warnings", [])),
        "complete": data["complete"],
        "catalog_bytes": (home / "catalog.sqlite").stat().st_size,
        "cache_bytes": data["cache_bytes"],
        "reused": data.get("reused", data.get("reused_probes", 0)),
    }


def roster(root):
    device = root.stat().st_dev
    # Check both master and companion entries. Do not read full media to build the snapshot.
    result = {}

    def fail(error):
        raise error

    for folder, dirs, files, fd in os.fwalk(root, onerror=fail):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and not os.path.ismount(Path(folder) / d)
            and os.stat(d, dir_fd=fd, follow_symlinks=False).st_dev == device
        ]
        for name in files:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            result[str((Path(folder) / name).relative_to(root))] = catalog.stamp(info)
    return result


@media_job()
def first_preview(home, root, clips, initial, coverage):
    b = Budget(home, seconds=10)
    # Try validated companions first. Never change a clip's selected source.
    for selected in ("lrf", "original"):
        for clip in clips:
            observed = coverage.get(clip["path"], {}).get("source")
            if not clip.get("metadata") or observed != selected:
                continue
            name = clip.get("lrf") if selected == "lrf" else clip["path"]
            if not name:
                continue
            try:
                with media.open_checked(root, name, initial[name]) as f:
                    _at, image = picture(f, 0, b)
            except Stale:
                continue
            except BudgetReached:
                return None
            return {
                **b.metrics(),
                "source": "lrf" if selected == "lrf" else "master",
                "encoded_bytes": len(image),
            }
    return None


class USBTrialError(ValueError):
    """A fixed, path-free diagnostic for a requested USB comparison."""


def measure(
    root,
    folder,
    count,
    rank=False,
    sample_storage=False,
    *,
    device_reads=False,
    scans_only=False,
    usb_trial=False,
):
    if usb_trial:
        scans_only = device_reads = True
    if rank and scans_only:
        raise ValueError("Choose scans only or ranking.")
    if root.is_symlink() or folder.is_symlink() or not 1 <= count <= 20:
        raise ValueError("Use dedicated directories and a bounded sample.")
    root = root.resolve(strict=True)
    folder = folder.resolve(strict=True)
    if (
        not root.is_dir()
        or root.is_relative_to(folder)
        or folder.is_relative_to(root)
        or any(folder.iterdir())
    ):
        raise ValueError("Supply a fresh, separate work directory.")
    counter = DeviceReads(root) if device_reads else None
    if usb_trial and counter.connection != "usb":
        raise USBTrialError("USB trial requires a verified USB disk. No scan was started.")
    initial = roster(root)

    def check():
        if roster(root) != initial:
            raise ValueError("Source entries changed.")

    def observed(operation):
        return counter.measure(operation) if counter else operation()

    def stage(home, *args):
        return observed(lambda: execute(home, *args, sample_storage=sample_storage))

    def finish():
        check()
        stages = dict(report["scans"])
        for key in ("exact", "analyze_cold", "analyze_warm", "rank_cold", "rank_warm"):
            if key in report:
                stages[key] = report[key]
        incomplete = []
        for key, stats in stages.items():
            stats["catalog_bytes_per_clip"] = round(stats["catalog_bytes"] / limit, 2)
            if not stats["complete"] or stats["errors"] or stats["warnings"]:
                incomplete.append(key)
        if not scans_only and report["first_jpeg"] is None:
            incomplete.append("first_jpeg")
        report["incomplete_stages"] = incomplete
        report["complete"] = not incomplete
        report["source_stat_changes"] = 0
        if counter:
            report["device_reads"] = counter.summary()
        return report

    scout = execute(folder / "scout", "scan", str(root), "-r", "--details")
    if not scout["complete"] or scout["errors"]:
        raise ValueError("Inventory incomplete.")
    paths = [row["path"] for row in scout["clips"] if row["size"] > 0]
    selected = set(sample_paths(paths, count))
    limit = len(selected)
    if not limit:
        raise ValueError("No videos.")
    exclude = [
        "--exclude=" + glob.escape(r["path"]) for r in scout["clips"] if r["path"] not in selected
    ]
    report = {"inventory_count": len(paths), "selected": limit, "scans": {}}
    metadata_paths = None
    for profile in ("inventory", "light", "deep"):
        home = folder / profile
        for attempt in ("cold", "warm"):
            data = stage(home, "scan", str(root), "-r", "--details", "--profile", profile, *exclude)
            if not data["complete"] or {c["path"] for c in data["clips"]} != selected:
                raise ValueError("Incomplete or inconsistent roster.")
            if profile == "inventory" and any(
                data["metrics"][k]
                for k in ("probes", "sampled_frames", "measured_read_bytes", "charged_bytes")
            ):
                raise ValueError("Unexpected media work during inventory.")
            if usb_trial and profile != "inventory":
                probed = {c["path"] for c in data["clips"] if c["metadata"] is not None}
                if data["errors"] or data["warnings"] or not probed:
                    raise USBTrialError(
                        "USB trial needs successful metadata probes. Check ffprobe and inputs."
                    )
                if metadata_paths is None:
                    metadata_paths = probed
                elif probed != metadata_paths:
                    raise USBTrialError("USB trial metadata coverage changed between scans.")
            report["scans"][profile + "_" + attempt] = totals(home, data)
            check()
        if profile == "light":
            clips = data["clips"]
            report["master_bytes"] = data["logical_bytes"]
            report["paired_previews"] = data["lrf"]["paired"]
            report["formats"] = dict(
                Counter(
                    s.get("codec_name", "unknown")
                    for c in clips
                    for s in (c["metadata"] or {}).get("streams", [])
                    if s.get("codec_type") == "video"
                )
            )
    if usb_trial:
        report["usb_trial"] = {
            "metadata_clips": len(metadata_paths),
            "without_metadata": limit - len(metadata_paths),
        }
    if scans_only:
        return finish()
    home = folder / "light"
    copies = stage(home, "duplicates", "--exact", "--max-bytes", str(1 << 30))
    report["exact"] = {
        **totals(home, copies),
        "groups": len(copies["groups"]),
        "logical_potential_bytes": copies["logical_potential_bytes"],
    }
    coverage = {}
    for command in ["analyze", "rank"] if rank else ["analyze"]:
        for attempt in ("cold", "warm"):
            data = stage(home, command, "--max-bytes", str(128 << 30))
            stats = totals(home, data)
            stats["sources"] = dict(data["sources"])
            if command == "analyze":
                stats["insufficient"] = len(data["insufficient"])
                # Ranking has separate coverage and can omit a rejected LRF.
                # Only the visual pass can establish its eligibility here.
                coverage = data["coverage"]
            else:
                stats["ranked"] = data["ranked"]
            report[command + "_" + attempt] = stats
            check()
    report["first_jpeg"] = observed(lambda: first_preview(home, root, clips, initial, coverage))
    return finish()


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error("Invalid measurement input or options. Use --help for usage.")


def main():
    p = PrivateArgumentParser(prog="python -m tools.benchmark_readonly", description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--limit", type=int, choices=range(1, 21), metavar="1-20", default=16)
    stages = p.add_mutually_exclusive_group()
    stages.add_argument("--rank", action="store_true")
    stages.add_argument(
        "--scans-only",
        action="store_true",
        help="stop after cold and warm inventory, light and deep scans",
    )
    stages.add_argument(
        "--usb-trial",
        action="store_true",
        help="compare six scans on a verified USB disk with matching metadata coverage and read counters",
    )
    p.add_argument(
        "--device-reads",
        action="store_true",
        help="measure whole-disk read counters around each stage",
    )
    p.add_argument(
        "--sample-storage", action="store_true", help="sample private work files every 10 ms"
    )
    args = p.parse_args()
    try:
        source = args.input.expanduser()
        root = source.resolve(strict=True)
        if not root.is_dir() or source.is_symlink():
            raise ValueError("Use a dedicated input directory.")
        with trial_directory(root) as temp:
            report = measure(
                root,
                Path(temp).resolve(),
                args.limit,
                args.rank,
                args.sample_storage,
                device_reads=args.device_reads,
                scans_only=args.scans_only,
                usb_trial=args.usb_trial,
            )
        print(json.dumps(report, indent=2))
        if not report["complete"]:
            raise SystemExit(1)
    except USBTrialError as exc:
        raise SystemExit(str(exc)) from None
    except Unavailable:
        if args.usb_trial:
            raise SystemExit(
                "USB trial stopped. A stable physical disk read counter is required."
            ) from None
        raise SystemExit(
            "Disk read counter unavailable, reset or replaced. Check the source disk. "
            "Omit --device-reads to run without disk counters."
        ) from None
    except TrialDirectoryError as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - suppress private media paths in diagnostics
        raise SystemExit(
            "Measurement stopped. Check scan and input privately. " + type(exc).__name__
        ) from None


if __name__ == "__main__":
    main()
