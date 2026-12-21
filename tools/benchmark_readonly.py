"""Opt-in private read-only measurements. Emit aggregate counters only."""

import argparse
import glob
import io
import json
import os
import tempfile
from collections import Counter
from contextlib import redirect_stderr
from pathlib import Path

from pyvidsort import catalog, media
from pyvidsort.cli import parser, run
from pyvidsort.resources import Budget
from pyvidsort.suggestions import picture


def execute(home, command, *params):
    # No arbitrary CLI flags or media operations can enter from a manifest.
    if command not in {"scan", "duplicates", "analyze", "rank"}:
        raise ValueError("Read-only checks only.")
    args = parser().parse_args(
        [command, *params, "--work-dir", str(home), "--volume", "Trial", "--max-seconds", "90"]
    )
    with redirect_stderr(io.StringIO()):
        result = run(args)
    return result


def totals(home, data):
    return {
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


def measure(root, folder, count, rank=False):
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
    initial = roster(root)

    def check():
        if roster(root) != initial:
            raise ValueError("Source entries changed.")

    scout = execute(folder / "scout", "scan", str(root), "-r", "--details")
    if not scout["complete"] or scout["errors"]:
        raise ValueError("Inventory incomplete.")
    paths = sorted(row["path"] for row in scout["clips"] if row["size"] > 0)
    limit = min(len(paths), count)
    if not limit:
        raise ValueError("No videos.")
    selected = {paths[int((i + 0.5) * len(paths) / limit)] for i in range(limit)}
    exclude = [
        "--exclude=" + glob.escape(r["path"]) for r in scout["clips"] if r["path"] not in selected
    ]
    report = {"inventory_count": len(paths), "selected": limit, "scans": {}}
    for profile in ("inventory", "light", "deep"):
        home = folder / profile
        for attempt in ("cold", "warm"):
            data = execute(
                home, "scan", str(root), "-r", "--details", "--profile", profile, *exclude
            )
            if not data["complete"] or {c["path"] for c in data["clips"]} != selected:
                raise ValueError("Incomplete or inconsistent roster.")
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
    home = folder / "light"
    copies = execute(home, "duplicates", "--exact", "--max-bytes", str(1 << 30))
    report["exact"] = {
        **totals(home, copies),
        "groups": len(copies["groups"]),
        "logical_potential_bytes": copies["logical_potential_bytes"],
    }
    for command in ["analyze", "rank"] if rank else ["analyze"]:
        for attempt in ("cold", "warm"):
            data = execute(home, command, "--max-bytes", str(128 << 30))
            stats = totals(home, data)
            stats["sources"] = dict(data["sources"])
            if command == "analyze":
                stats["insufficient"] = len(data["insufficient"])
            else:
                stats["ranked"] = data["ranked"]
            report[command + "_" + attempt] = stats
            check()
    for clip in clips:
        if (
            clip.get("lrf")
            and clip.get("metadata")
            and clip["path"] not in data.get("fallbacks", {})
        ):
            proxy = clip["lrf"]
            filename = proxy["path"] if isinstance(proxy, dict) else proxy
            b = Budget(home, seconds=10)
            with media.open_checked(root, filename, initial[filename]) as f:
                _at, image = picture(f, 0, b)
                report["first_jpeg"] = {**b.metrics(), "encoded_bytes": len(image)}
                del image
            break
    check()
    report["source_stat_changes"] = 0
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--limit", type=int, choices=range(1, 21), metavar="1-20", default=16)
    p.add_argument("--rank", action="store_true")
    args = p.parse_args()
    try:
        source = args.input.expanduser()
        root = source.resolve(strict=True)
        if (
            not root.is_dir()
            or source.is_symlink()
            or Path(tempfile.gettempdir()).resolve().is_relative_to(root)
        ):
            raise ValueError("Use a dedicated input directory.")
        with tempfile.TemporaryDirectory() as temp:
            report = measure(root, Path(temp).resolve(), args.limit, args.rank)
        print(json.dumps(report, indent=2))
    except Exception as exc:  # noqa: BLE001 - suppress private media paths in diagnostics
        raise SystemExit(
            "Measurement stopped. Check scan and input privately. " + type(exc).__name__
        ) from None


if __name__ == "__main__":
    main()
