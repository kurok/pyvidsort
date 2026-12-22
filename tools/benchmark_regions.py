"""Compare re-encodes and independent takes against four generated backgrounds."""

import argparse
import itertools
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from pyvidsort.cli import parser, run
from tools.benchmark_similarity import state
from tools.evaluate_accuracy import counts


def frames(scene, take, seed):
    # For each texture, move the same object on two different paths.
    rng = np.random.default_rng(seed + scene)
    tiles = rng.integers(32, 218, (18, 32, 3), dtype=np.uint8)
    backdrop = tiles.repeat(12, axis=0).repeat(12, axis=1)
    for tick in range(96):
        image = backdrop.copy()
        phase = (95 - tick if scene >= 2 else tick) / 95
        if scene % 2:
            x, y = 38 + take * 232, 4 + round(152 * phase)
        else:
            x, y = 8 + round(288 * phase), 12 + take * 132
        image[y : y + 56, x : x + 76] = (250, 245, 235)
        image[y + 9 : y + 47, x + 9 : x + 67] = (20, 25, 35)
        yield image.tobytes()


def encode(dest, *options, raw=None):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-filter_threads",
            "1",
            "-threads",
            "1",
            *options,
            "-threads",
            "1",
            "-g",
            "6",
            "-pix_fmt",
            "yuv420p",
            "-f",
            "mp4",
            str(dest),
        ],
        input=raw,
        check=True,
        timeout=30,
    )


def generate(root, seed):
    root.mkdir()
    expected = set()
    for scene, take in itertools.product(range(4), range(2)):
        original = root / f"scene{scene}-{take}.mp4"
        export = root / f"export{scene}-{take}.mp4"
        encode(
            original,
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "384x216",
            "-r",
            "12",
            "-i",
            "pipe:0",
            "-c:v",
            "libx264",
            raw=b"".join(frames(scene, take, seed)),
        )
        encode(export, "-i", str(original), "-vf", "scale=256:144", "-c:v", "mpeg4", "-q:v", "4")
        if take:
            encode(
                original.with_suffix(".LRF"),
                "-i",
                str(original),
                "-vf",
                "scale=192:108",
                "-c:v",
                "libx264",
            )
        expected.add(tuple(sorted((original.name, export.name))))
    return expected


def trial(base, samples, seed):
    root, home = base / "clips", base / "work"
    expected = generate(root, seed)
    before = state(root)
    universe = set(itertools.combinations(sorted(p.name for p in root.glob("*.mp4")), 2))

    def command(*args):
        data = run(
            parser().parse_args([*map(str, args), "--volume", "Test", "--work-dir", str(home)])
        )
        assert data["complete"] and not data["errors"]
        return data

    scan = command("scan", root, "--profile", "light")
    assert scan["files"] == 16 and scan["lrf"]["paired"] == 4
    assert not command("duplicates", "--exact")["groups"]
    results = []
    for aligned, originals in itertools.product((False, True), repeat=2):
        flags = ["duplicates", "--similar", "--samples", samples]
        if aligned:
            flags.append("--aligned")
        if originals:
            flags.append("--originals")
        report = command(*flags)
        assert not report["truncated"] and not report["fallbacks"]
        assert len(report["coverage"]) == 16 and report["sources"].get("lrf", 0) == (
            0 if originals else 4
        )
        cached = command(*flags, "--max-bytes", 0)
        assert cached["reused"] == 16 and cached["metrics"]["sampled_frames"] == 0
        for key in ("pairs", "weak_pairs"):
            assert cached[key] == report[key]
            assert all(not p["audio_verified"] for p in report[key])
        suggested = {tuple(sorted(p["paths"])) for p in report["pairs"]}
        weak = {tuple(sorted(p["paths"])) for p in report["weak_pairs"]}
        assert not suggested & weak
        results.append(
            {
                "aligned": aligned,
                "originals": originals,
                "comparisons": report["comparisons"],
                "insufficient": len(report["insufficient"]),
                "primary": counts(universe, expected, suggested),
                "weak_true": len(weak & expected),
                "weak_other": len(weak - expected),
                "cold": report["metrics"],
                "warm": cached["metrics"],
                "catalog_bytes": (home / "catalog.sqlite").stat().st_size,
            }
        )
    assert state(root) == before
    return {
        "seed": seed,
        "samples": samples,
        "clips": scan["files"],
        "source_changes": 0,
        "runs": results,
    }


def main():
    if not __debug__:
        raise SystemExit("Enable assertions to check the generated trial.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--samples", type=int, choices=(3, 4, 5), default=3)
    p.add_argument("--seed", type=int, default=771, help="first of four background seeds")
    args = p.parse_args()
    if args.seed < 0:
        p.error("Use a nonnegative seed.")
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(trial(Path(folder).resolve(), args.samples, args.seed), indent=2))


if __name__ == "__main__":
    main()
