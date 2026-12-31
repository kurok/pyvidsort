"""Opt-in private read-only measurements. Emit aggregate counters only."""

import argparse
import glob
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr
from importlib.util import find_spec
from pathlib import Path

from pyvidsort import catalog, media, needs
from pyvidsort.cli import parser, run
from pyvidsort.duplicates import EDGE
from pyvidsort.resources import (
    BYTES_REACHED,
    TIME_REACHED,
    WORKER,
    Budget,
    BudgetReached,
    media_job,
)
from pyvidsort.review import Stale
from pyvidsort.scan import IGNORE
from pyvidsort.suggestions import picture
from tools.device_reads import DeviceReads, Unavailable
from tools.trial_memory import observe_memory, require_sampler

CHECKOUT = Path(__file__).resolve().parents[1]
GIB = 1 << 30
EXACT_GIB = 1
EXACT_MAX_GIB = 128
EXACT_SECONDS = 90
EXACT_MAX_SECONDS = 600


class TrialDirectoryError(ValueError):
    """Path-free diagnostic for an unsafe or unavailable scratch directory."""


class PrivateFileError(ValueError):
    """Path-free diagnostic for a private file in a place where it can be shared or lost."""


def within_source(root, folder):
    # Compare identities as well as spelling on case-insensitive filesystems.
    if folder.is_relative_to(root):
        return True
    source = root.stat()
    return any(os.path.samestat(source, p.stat()) for p in (folder, *folder.parents))


def private_target(path, *sources):
    """Return where to write a new private file, outside the checkout and the clip folders."""
    folder = path.parent.resolve(strict=True)
    if not folder.is_dir():
        raise NotADirectoryError
    if within_source(CHECKOUT, folder):
        raise PrivateFileError(
            "The private file would be inside the source checkout, where it can be committed "
            "by mistake. Choose a folder outside the checkout."
        )
    if any(within_source(source, folder) for source in sources):
        raise PrivateFileError(
            "The private file would be inside a folder with the clips. "
            "Choose a folder outside the folders with the clips."
        )
    target = folder / path.name
    if target.exists() or target.is_symlink():
        raise FileExistsError
    return target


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


def execute(home, command, *params, sample_storage=False, seconds=90):
    # No arbitrary CLI flags or media operations can enter from a manifest.
    if command not in {"scan", "duplicates", "analyze", "rank"}:
        raise ValueError("Read-only checks only.")
    args = parser().parse_args(
        [
            command,
            *params,
            "--work-dir",
            str(home),
            "--volume",
            "Trial",
            "--max-seconds",
            str(seconds),
        ]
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
        **({"sampled_memory": data["sampled_memory"]} if "sampled_memory" in data else {}),
        **({"device_read_bytes": data["device_read_bytes"]} if "device_read_bytes" in data else {}),
        "metrics": data["metrics"],
        "errors": len(data.get("errors", [])),
        "warnings": len(data.get("warnings", [])),
        "complete": data["complete"],
        "catalog_bytes": (home / "catalog.sqlite").stat().st_size,
        "cache_bytes": data["cache_bytes"],
        "reused": data.get("reused", data.get("reused_probes", 0)),
    }


def stage_readings(stats):
    """Extract aggregate measurements, including optional per-stage samples."""
    metrics = stats.get("metrics", stats)  # First JPEG metrics are already at the top level.
    peaks = stats.get("storage", {}).get("peak_bytes", {})
    return {
        "elapsed_seconds": metrics.get("elapsed_seconds"),
        "cpu_seconds": metrics.get("cpu_seconds"),
        "measured_read_bytes": metrics.get("measured_read_bytes"),
        "catalog_bytes": stats.get("catalog_bytes"),
        "cache_bytes": stats.get("cache_bytes"),
        "device_read_bytes": stats.get("device_read_bytes"),
        "sampled_peak_rss_bytes": stats.get("sampled_memory", {}).get("peak_rss_bytes"),
        "sampled_peak_cache_bytes": peaks.get("cache"),
        "sampled_peak_temporary_bytes": peaks.get("temporary"),
    }


def repeat_cost_delta(cold, warm):
    """Subtract the measurements the two passes have in common."""
    first = stage_readings(cold)
    delta = {}
    for key, repeated in stage_readings(warm).items():
        initial = first[key]
        value = repeated - initial if initial is not None and repeated is not None else None
        delta[key] = round(value, 4) if value is not None and key.endswith("_seconds") else value
    return delta


def exact_estimate(clips, excluded):
    """Estimate reads for same-size clips, assuming every one is an identical copy."""
    sizes = Counter(c["size"] for c in clips if c["size"] and c["path"] not in excluded)
    amount = candidates = 0
    for size, count in sizes.items():
        if count < 2:
            continue
        candidates += count
        amount += count * min(size, 2 * EDGE) + 2 * size * (count - 1)
        if count > 8 and size > 2 * EDGE:
            amount += count * size  # The comparison first hashes a large candidate group.
    return candidates, amount


def exact_report(home, data, clips, max_gib, seconds):
    """Keep an unfinished comparison distinct from a complete one without duplicates."""
    found = {
        "groups": len(data["groups"]),
        "logical_potential_bytes": data["logical_potential_bytes"],
    }
    excluded = data.get("excluded", {})
    candidates, estimate = exact_estimate(clips, excluded)
    report = {
        **totals(home, data),
        "limits": {"max_bytes": max_gib * GIB, "max_seconds": seconds},
        "candidate_clips": candidates,
        "protected_clips": len(excluded),  # Never compared, even in a complete run.
        "estimated_read_bytes": estimate,
    }
    if data["complete"]:
        return {**report, **found}
    # A lower bound must never be read as the number of duplicates in the sample.
    report.update(dict.fromkeys(found), verified_before_stop=found)
    reasons = {error.get("error") for error in data["errors"]}
    gib, longest = max_gib, seconds
    if BYTES_REACHED in reasons:
        report["stopped_by"] = "read limit"
        limit = f"{max_gib} GiB read limit"
        # Clips that differ late can need more than the estimate, so always move up.
        gib = min(max(2 * max_gib, -(-estimate // GIB)), EXACT_MAX_GIB)
    elif TIME_REACHED in reasons:
        report["stopped_by"] = "time limit"
        limit = f"{seconds} s time limit"
        longest = EXACT_MAX_SECONDS
    else:
        report["stopped_by"] = "error"
        report["retry"] = (
            "Exact comparison is incomplete. Duplicates are unknown. "
            "Check the source privately and rerun."
        )
        return report
    # Repeat a limit that was already raised, or the retry would fall back to its default.
    steps = []
    if gib != EXACT_GIB:
        steps.append(f"--exact-gib {gib}")
    if longest != EXACT_SECONDS:
        steps.append(f"--exact-seconds {longest}")
    if (gib, longest) == (max_gib, seconds):
        steps.append("a smaller --limit")
    report["retry"] = (
        f"Exact comparison reached its {limit}. Duplicates are unknown. "
        f"Rerun with {' and '.join(steps)}."
    )
    return report


def roster(root):
    """Stamp every entry in the folders that the scanner can enter."""
    device = root.stat().st_dev
    # Check both master and companion entries. Do not read full media to build the snapshot.
    result = {}

    def fail(error):
        raise error

    for folder, dirs, files, fd in os.fwalk(root, onerror=fail):
        dirs[:] = [
            d
            for d in dirs
            if d.casefold() not in IGNORE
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


def collect_system_info():
    """Return only allowlisted labels and valid OS or Python measurements."""
    os_family = {"darwin": "macos", "linux": "linux", "win32": "windows"}.get(sys.platform)
    try:
        machine = os.uname().machine.lower()
    except (AttributeError, OSError):
        machine = None
    cpu_architecture = {
        "arm64": "arm64",
        "aarch64": "arm64",
        "armv7l": "arm",
        "amd64": "x86_64",
        "x86_64": "x86_64",
        "i386": "x86",
        "i686": "x86",
        "ppc64le": "ppc64le",
        "riscv64": "riscv64",
        "s390x": "s390x",
    }.get(machine)
    cpu_count = os.cpu_count()
    memory = None
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):
        pass  # Some systems do not report physical memory via sysconf.
    else:
        if type(pages) is int and type(page_size) is int and pages > 0 and page_size > 0:
            memory = pages * page_size
    return {
        "os_family": os_family,
        "cpu_architecture": cpu_architecture,
        "logical_cpu_count": cpu_count if type(cpu_count) is int and cpu_count > 0 else None,
        "physical_memory_bytes": memory,
    }


def measure(
    root,
    folder,
    count,
    rank=False,
    sample_storage=False,
    *,
    device_reads=False,
    sample_memory=False,
    system_info=False,
    scans_only=False,
    usb_trial=False,
    exact_gib=EXACT_GIB,
    exact_seconds=EXACT_SECONDS,
):
    if sample_memory:
        require_sampler()
    if usb_trial:
        scans_only = device_reads = True
    if (
        type(exact_gib) is not int
        or type(exact_seconds) is not int
        or not EXACT_GIB <= exact_gib <= EXACT_MAX_GIB
        or not EXACT_SECONDS <= exact_seconds <= EXACT_MAX_SECONDS
        or (scans_only and (exact_gib, exact_seconds) != (EXACT_GIB, EXACT_SECONDS))
    ):
        raise ValueError("Use bounded exact limits with a run that compares files.")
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
        def perform():
            with observe_memory(sample_memory) as memory:
                result = operation()
            if result is not None and memory is not None:
                result["sampled_memory"] = memory
            return result

        # Leave any subprocesses used to read disk counters outside the memory sample.
        return counter.measure(perform) if counter else perform()

    def stage(home, *args, **options):
        return observed(lambda: execute(home, *args, sample_storage=sample_storage, **options))

    changed_coverage = set()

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
        repeat_costs = {}
        for name in ("inventory", "light", "deep", "analyze", "rank"):
            cold, warm = f"{name}_cold", f"{name}_warm"
            if cold in stages and warm in stages:
                repeat_costs[name] = (
                    None
                    if name in changed_coverage or cold in incomplete or warm in incomplete
                    else repeat_cost_delta(stages[cold], stages[warm])
                )
        report["repeat_costs"] = repeat_costs
        report["incomplete_stages"] = incomplete
        report["complete"] = not incomplete
        report["source_stat_changes"] = 0
        if counter:
            report["device_reads"] = counter.summary()
        if system_info:
            report["system_info"] = collect_system_info()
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
        probe_coverage = []
        for attempt in ("cold", "warm"):
            data = stage(home, "scan", str(root), "-r", "--details", "--profile", profile, *exclude)
            if not data["complete"] or {c["path"] for c in data["clips"]} != selected:
                raise ValueError("Incomplete or inconsistent roster.")
            if profile == "inventory" and any(
                data["metrics"][k]
                for k in ("probes", "sampled_frames", "measured_read_bytes", "charged_bytes")
            ):
                raise ValueError("Unexpected media work during inventory.")
            if profile != "inventory":
                probed = {c["path"] for c in data["clips"] if c["metadata"] is not None}
                probe_coverage.append(probed)
                if usb_trial:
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
        if probe_coverage and probe_coverage[0] != probe_coverage[1]:
            changed_coverage.add(profile)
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
    copies = stage(
        home,
        "duplicates",
        "--exact",
        "--skip-excluded",
        "--max-bytes",
        str(exact_gib * GIB),
        seconds=exact_seconds,
    )
    report["exact"] = exact_report(home, copies, clips, exact_gib, exact_seconds)
    coverage = {}
    for command in ["analyze", "rank"] if rank else ["analyze"]:
        work_coverage = []
        for attempt in ("cold", "warm"):
            data = stage(home, command, "--max-bytes", str(128 << 30))
            stats = totals(home, data)
            stats["sources"] = dict(data["sources"])
            if command == "analyze":
                stats["insufficient"] = len(data["insufficient"])
                # Ranking has separate coverage and can omit a rejected LRF.
                # Only the visual pass can establish its eligibility here.
                coverage = data["coverage"]
                outcome = (
                    {
                        path: (entry["source"], entry.get("usable"))
                        for path, entry in coverage.items()
                    },
                    set(data["insufficient"]),
                )
            else:
                stats["ranked"] = outcome = data["ranked"]
            work_coverage.append((stats["sources"], set(data.get("skipped", {})), outcome))
            report[command + "_" + attempt] = stats
            check()
        if work_coverage[0] != work_coverage[1]:
            changed_coverage.add(command)
    report["first_jpeg"] = observed(lambda: first_preview(home, root, clips, initial, coverage))
    return finish()


_SCAN_LABELS = (("inventory", "Inventory"), ("light", "Light"), ("deep", "Deep"))
_ANALYSIS_LABELS = (("analyze", "Analyze"), ("rank", "Rank"))
_TIMING_FIELDS = (
    ("elapsed_seconds", "elapsed", ".4f", "s"),
    ("cpu_seconds", "CPU", ".4f", "s"),
    ("measured_read_bytes", "measured reads", ",d", "B"),
    ("device_read_bytes", "device reads", ",d", "B"),
)
_PEAK_FIELDS = (
    ("sampled_peak_rss_bytes", "sampled RSS peak", ",d", "B"),
    ("sampled_peak_cache_bytes", "sampled cache peak", ",d", "B"),
    ("sampled_peak_temporary_bytes", "sampled temp peak", ",d", "B"),
)


def format_readings(readings, fields, *, sign=""):
    return ", ".join(
        f"{label} {value:{sign}{fmt}} {unit}"
        for key, label, fmt, unit in fields
        if (value := readings.get(key)) is not None
    )


def benchmark_summary(report):
    """Format only fixed stage labels and aggregate numbers from a finished report."""
    state = "complete" if report["complete"] else "incomplete"
    lines = [f"Sampled {report['selected']} of {report['inventory_count']} clips ({state})"]
    incomplete = report["incomplete_stages"]
    fields = (
        *_TIMING_FIELDS,
        ("catalog_bytes_per_clip", "catalog", ",.2f", "B/clip"),
        *_PEAK_FIELDS,
    )

    def append_stage(key, label, stats):
        readings = {
            **stage_readings(stats),
            "catalog_bytes_per_clip": stats.get("catalog_bytes_per_clip"),
        }
        state = " (incomplete)" if key in incomplete else ""
        lines.append(f"{label}{state}  {format_readings(readings, fields)}")

    def append_pairs(stages, labels):
        for key, label in labels:
            for suffix, pass_label in (("cold", "first"), ("warm", "repeat")):
                pass_key = f"{key}_{suffix}"
                if pass_key in stages:
                    append_stage(pass_key, f"{label} {pass_label}", stages[pass_key])

    append_pairs(report["scans"], _SCAN_LABELS)
    if "exact" in report:
        append_stage("exact", "Exact comparison", report["exact"])
    append_pairs(report, _ANALYSIS_LABELS)
    jpeg = report.get("first_jpeg")
    if jpeg is not None and jpeg.get("elapsed_seconds") is not None:
        append_stage("first_jpeg", "First JPEG", jpeg)
    elif "first_jpeg" in incomplete:
        lines.append("First JPEG (incomplete)")

    delta_fields = (
        *_TIMING_FIELDS,
        ("catalog_bytes", "catalog", ",d", "B"),
        ("cache_bytes", "ending cache", ",d", "B"),
        *_PEAK_FIELDS,
    )
    comparisons = [
        f"{label}  {format_readings(cost, delta_fields, sign='+')}"
        for key, label in (*_SCAN_LABELS, *_ANALYSIS_LABELS)
        if (cost := report["repeat_costs"].get(key)) is not None
    ]
    if comparisons:
        lines.extend(("Repeat minus first", *comparisons))
    return "\n".join(lines)


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error("Invalid measurement input or options. Use --help for usage.")


def main():
    p = PrivateArgumentParser(prog="python -m tools.benchmark_readonly", description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--limit", type=int, choices=range(1, 21), metavar="1-20", default=16)
    p.add_argument("--summary", action="store_true", help="print an aggregate summary to stderr")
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
        "--sample-memory",
        action="store_true",
        help="sample resident memory of the trial and its descendants per stage (needs psutil)",
    )
    p.add_argument(
        "--sample-storage", action="store_true", help="sample private work files every 10 ms"
    )
    p.add_argument(
        "--system-info",
        action="store_true",
        help="include reported OS family, architecture, logical CPU count and physical memory",
    )
    p.add_argument(
        "--exact-gib",
        type=int,
        choices=range(EXACT_GIB, EXACT_MAX_GIB + 1),
        metavar=f"{EXACT_GIB}-{EXACT_MAX_GIB}",
        default=EXACT_GIB,
        help="read limit for the exact comparison in GiB (default %(default)s)",
    )
    p.add_argument(
        "--exact-seconds",
        type=int,
        choices=range(EXACT_SECONDS, EXACT_MAX_SECONDS + 1),
        metavar=f"{EXACT_SECONDS}-{EXACT_MAX_SECONDS}",
        default=EXACT_SECONDS,
        help="time limit for the exact comparison in seconds (default %(default)s)",
    )
    args = p.parse_args()
    if (args.scans_only or args.usb_trial) and (args.exact_gib, args.exact_seconds) != (
        EXACT_GIB,
        EXACT_SECONDS,
    ):
        p.error("exact limits need a comparison")
    # Ranking runs late, so a missing package would discard the results of the stages before it.
    # Only look for the packages. Importing them here would hide that cost from the rank stage.
    if args.rank and not all(map(find_spec, ("numpy", "silero_vad_lite"))):
        raise SystemExit(
            "--rank needs the audio extra. No scan was started. " + needs.install_extra("audio")
        )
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
                sample_memory=args.sample_memory,
                system_info=args.system_info,
                scans_only=args.scans_only,
                usb_trial=args.usb_trial,
                exact_gib=args.exact_gib,
                exact_seconds=args.exact_seconds,
            )
        print(json.dumps(report, indent=2))
        if retry := report.get("exact", {}).get("retry"):
            print(retry, file=sys.stderr)
        if args.summary:
            print(benchmark_summary(report), file=sys.stderr)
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
