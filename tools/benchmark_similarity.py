"""Labeled visual pair and storage review trial using generated data only."""

import hashlib
import itertools
import json
import subprocess
import tempfile
from pathlib import Path

from pyvidsort.cli import parser, run


def generate(root):
    root.mkdir()

    def encode(name, inputs, output):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                *inputs,
                *output,
                "-threads",
                "1",
                str(root / name),
            ],
            check=True,
        )

    def pattern(name, video, hz, language="eng", *options):
        encode(
            name,
            ["-f", "lavfi", "-i", video, "-f", "lavfi", "-i", f"sine=frequency={hz}:duration=6"],
            [
                "-c:v",
                "libx264",
                "-g",
                "5",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-metadata:s:a:0",
                f"language={language}",
                *options,
            ],
        )

    pattern("main.mp4", "testsrc2=s=320x180:r=10:d=6", 440)
    encode(
        "small.mp4",
        ["-i", str(root / "main.mp4")],
        ["-vf", "scale=160:90", "-g", "5", "-c:v", "mpeg4", "-c:a", "copy"],
    )
    encode(
        "alternate.mp4",
        ["-i", str(root / "main.mp4"), "-f", "lavfi", "-i", "sine=frequency=880:duration=6"],
        [
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-metadata:s:a:0",
            "language=fra",
        ],
    )
    # Keep the setting fixed and move a different foreground subject through it.
    for i, y in enumerate((35, 110)):
        graph = f"smptebars=s=320x180:r=10:d=6[bg];color=white:s=40x32:r=10:d=6[fg];[bg][fg]overlay=x=42*t:y={y}"
        pattern(f"take{i}.mp4", graph, 500 + i)
    pattern("unrelated.mp4", "testsrc=s=320x180:r=10:d=6", 660)
    pattern("dark.mp4", "color=black:s=320x180:r=10:d=6", 880)
    return {
        tuple(sorted(pair))
        for pair in itertools.combinations(["main.mp4", "small.mp4", "alternate.mp4"], 2)
    }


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
