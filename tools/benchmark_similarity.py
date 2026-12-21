"""Labeled visual pair and storage review trial using generated data only."""

import hashlib
import json
import tempfile
from pathlib import Path

from pyvidsort.cli import parser, run
from tools.fixtures import generate_pairs as generate


def state(root):
    return {
        p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in root.iterdir()
    }


def main():
    if not __debug__:
        raise SystemExit("Use assertions for this benchmark.")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d).resolve()
        root = base / "media"
        work = base / "work"
        truth = generate(root)
        before = state(root)

        def invoke(*args):
            report = run(
                parser().parse_args([*map(str, args), "--volume", "Trial", "--work-dir", str(work)])
            )
            assert not report["errors"], report["errors"]
            return report

        invoke("scan", root, "--profile", "light")
        exact = invoke("duplicates", "--exact")
        assert not exact["groups"]
        cold = invoke("duplicates", "--similar")
        warm = invoke("analyze", "--profile", "light")
        assert warm["metrics"]["sampled_frames"] == 0 and warm["reused"] == len(before)
        assert cold["coverage"] == warm["coverage"]
        found = {tuple(sorted(r["paths"])) for r in cold["pairs"]}
        assert all(not p["audio_verified"] for p in cold["pairs"])
        queue = invoke(
            "review",
            "--list",
            "--goal",
            "20GiB",
            "--evidence",
            "all",
            "--valuable-audio",
            "alternate.mp4",
        )
        assert queue["verified_bytes"] == 0 and queue["remaining_bytes"] == 20 << 30
        assert before == state(root)
        print(
            json.dumps(
                {
                    "clips": len(before),
                    "comparisons": cold["comparisons"],
                    "insufficient": cold["insufficient"],
                    "true_pairs": sorted(found & truth),
                    "weak_pairs": [p["paths"] for p in cold["weak_pairs"]],
                    "false_positives": sorted(found - truth),
                    "missed_pairs": sorted(truth - found),
                    "precision": len(found & truth) / len(found) if found else None,
                    "recall": len(found & truth) / len(truth),
                    "cold": cold["metrics"],
                    "warm": warm["metrics"],
                    "queue": queue["metrics"],
                    "review_order": [(r["kind"], r["clip"]["path"]) for r in queue["queue"]],
                    "catalog_bytes": (work / "catalog.sqlite").stat().st_size,
                    "cache_bytes": cold["cache_bytes"],
                    "source_changes": 0,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
