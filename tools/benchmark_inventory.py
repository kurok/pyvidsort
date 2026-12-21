"""Exercise large logical copies and a 10k catalog in a fresh temporary directory."""

import json
import shutil
import tempfile
from contextlib import closing, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, media, visual
from pyvidsort.cli import parser, run
from pyvidsort.resources import Budget
from tools.fixtures import generate

GIB = 1 << 30


def invoke(work, *args, volume="Trial"):
    cmd = [*map(str, args), "--volume", volume, "--work-dir", str(work)]
    with redirect_stderr(StringIO()):
        return run(parser().parse_args(cmd))


def sparse_trial(base, size=2 * GIB):
    root, work = base / "copies", base / "copy-work"
    if shutil.disk_usage(base).free < 4 * size + (512 << 20):
        raise RuntimeError("Insufficient headroom if this filesystem allocates holes")
    keeper = "preferred/001.mov"
    for name in ("a/001.mov", "b/renamed.mov", keeper, "other/001.mov"):
        path = root / name
        path.parent.mkdir(parents=True)
        with path.open("xb") as f:
            f.write(b"start")
            f.seek(size // 2)
            f.write(b"Y" if name.startswith("other/") else b"X")
            f.seek(size - 3)
            f.write(b"end")
        if path.stat().st_blocks * 512 > size // 2:
            raise RuntimeError("Sparse files required")

    def stamps():
        return {str(p.relative_to(root)): catalog.stamp(p.stat()) for p in root.rglob("*.mov")}

    before = stamps()
    assert len({json.loads(s)[1] for s in before.values()}) == 4
    allocated = sum(p.stat().st_blocks * 512 for p in root.rglob("*.mov"))
    scanned = invoke(work, "scan", root, "-r")
    assert scanned["files"] == 4 and scanned["metrics"]["charged_bytes"] == 0
    args = ("duplicates", "--exact", "--prefer", "preferred/*")
    report = invoke(work, *args)
    assert report["complete"] and len(report["groups"]) == 1
    group = report["groups"][0]
    assert group["keeper"] == keeper and group["copies"] == ["a/001.mov", "b/renamed.mov"]
    assert report["logical_potential_bytes"] == size * 2 and stamps() == before
    offline = base / "offline"
    root.rename(offline)
    try:
        invoke(work, *args)
    except ValueError as error:
        assert "offline" in str(error)
    else:
        raise AssertionError("Disconnected volume was accepted")
    offline.rename(root)
    (root / "preferred").rename(offline)
    partial = invoke(work, *args)
    assert not partial["complete"] and partial["errors"][0]["path"] == keeper
    assert partial["logical_potential_bytes"] == size
    assert all(keeper not in [g["keeper"], *g["copies"]] for g in partial["groups"])
    offline.rename(root / "preferred")
    # Reuse the same four files in four independent, non-overlapping scan roots.
    for name in ("a", "preferred", "b", "other"):
        assert invoke(work, "scan", root / name, volume=name)["files"] == 1
    flags = (
        "duplicates",
        "--exact",
        "--keeper-volume",
        "preferred",
        "--keeper-volume",
        "b",
        "--keeper-volume",
        "other",
    )
    named = invoke(work, *flags, volume="a")
    assert named["complete"] and len(named["groups"]) == 1
    group = named["groups"][0]
    assert (group["keeper_volume"], group["keeper"]) == ("preferred", "001.mov")
    assert group["copies"] == ["001.mov"] and named["logical_potential_bytes"] == size
    assert group["retained"] == [{"volume": "b", "path": "renamed.mov"}]
    (root / "preferred").rename(offline)
    try:
        invoke(work, *flags, volume="a")
    except ValueError as error:
        assert "offline" in str(error)
    else:
        raise AssertionError("Disconnected keeper volume was accepted")
    offline.rename(root / "preferred")
    assert stamps() == before
    return {
        "logical_potential_bytes": report["logical_potential_bytes"],
        "allocated_fixture_bytes": allocated,
        "absent_keeper_logical_bytes": partial["logical_potential_bytes"],
        "comparison": report["metrics"],
        "named_keeper_logical_bytes": named["logical_potential_bytes"],
        "named_keeper_comparison": named["metrics"],
    }


def catalog_trial(base, count=10000):
    # Reuse one real probe and sample payload. Measure SQLite storage, not decoder speed.
    seed = base / "seed"
    generate(seed)
    video = seed / "a/001.mp4"
    budget = Budget(base)
    with video.open("rb") as file:
        facts = media.probe(file, "light", 1, budget)
    frames = visual.extract(
        seed, "a/001.mp4", catalog.stamp(video.stat()), float(facts["duration"]), 3, budget, False
    )
    assert len(facts["streams"]) == 2 and len(frames["coverage"]) == 3
    root, work = base / "clips", base / "index"
    root.mkdir()
    for i in range(count):
        (root / f"shot-{i:06}.mp4").write_bytes(b"x")
    scans = [invoke(work, "scan", root) for _ in range(2)]
    assert all(
        s["complete"] and s["files"] == count and s["metrics"]["charged_bytes"] == 0 for s in scans
    )
    inventory_bytes = (work / "catalog.sqlite").stat().st_size

    def probe(file, profile, threads, budget):
        budget.probes += 1
        return facts

    with (
        patch.object(media, "probe", probe),
        patch.object(visual, "extract", lambda *args: frames),
    ):
        light = invoke(work, "scan", root, "--profile", "light")
        assert light["complete"] and not light["errors"] and light["planned_probes"] == count
        first = invoke(work, "analyze")
        assert first["complete"] and len(first["coverage"]) == count
    warm = invoke(work, "analyze")
    assert warm["reused"] == count and warm["metrics"]["sampled_frames"] == 0
    with closing(catalog.connect(work)) as db:
        stats = catalog.stats(db, work)
        assert db.execute("SELECT count(*) FROM signatures").fetchone()[0] == count
    assert stats["cache_bytes"] == 0 and stats["database_bytes"] <= 5120 * count
    return {
        "clips": count,
        "inventory_bytes": inventory_bytes,
        "inventory_metrics": [s["metrics"] for s in scans],
        "database_bytes": stats["database_bytes"],
        "basic_bytes_per_clip": stats["database_bytes"] / count,
        "usable_per_clip": len(frames["usable"]),
        "cached": warm["reused"],
        "preview_bytes": stats["cache_bytes"],
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this benchmark.")
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        print(json.dumps({"copies": sparse_trial(base), "catalog": catalog_trial(base)}, indent=2))
