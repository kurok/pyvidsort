"""Out-of-sample signal checks. Use only generated patterns and a disposable catalog."""

import argparse
import itertools
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from pyvidsort.cli import parser, run
from tools.benchmark_similarity import state

# Fixed labels for the first run. Group by picture, independent of soundtrack or codec.
SAME = ("master", "copy", "recode", "dub")
EXACT = {("copy", "master")}
VISUAL = set(itertools.combinations(sorted(SAME), 2)) - EXACT
PROXIES = ("recode", "upper", "jitter", "late")
CASES = (
    "upper",
    "lower",
    "night",
    "tripod",
    "covered",
    "white",
    "jitter",
    "smear",
    "late",
    "silent",
    "pan",
    "freeze",
)
# Physical conditions present in at least one full sampling window, including intentional ones.
BLANK = {"covered", "white", "late"}
SIGNALS = {
    "underexposure": {"night", "covered", "late"},
    "overexposure": {"white"},
    "near blank": BLANK,
    "low contrast or detail": BLANK,
    "possible blur": {"smear"},
    "possible shake": {"jitter"},
    "static or frozen": BLANK | {"tripod", "freeze"},
}
# The brief asks for the night scene, locked-off composition and separate sound.
# Dark opening from 0–3 s, then a useful moving subject for the rest of the shot.
FAULTS = BLANK | {"jitter", "smear", "freeze"}
RETAIN = {"late": (3, 8), "covered": (0, 8), "dub": (0, 8), "night": (0, 8), "tripod": (0, 8)}


def frames(case, seed):
    """Make a moving subject on a textured backdrop, with known physical perturbations."""
    rng = np.random.default_rng(16 if case in ("upper", "lower") else seed)
    tiles = rng.integers(50, 211, (24, 40, 3), dtype=np.uint8)
    scene = tiles.repeat(12, axis=0).repeat(12, axis=1)
    for i in range(96):
        tick = 0 if case == "tripod" else min(i, 32) if case == "freeze" else i
        x, y = 48, 36
        if case == "jitter":
            x += (0, 16, -12, 6)[i % 4]
            y += (0, -8, 10, 2)[i % 4]
        elif case == "pan":
            x = i
        img = scene[y : y + 216, x : x + 384].copy()
        top = 24 if case == "upper" else 144 if case == "lower" else 72
        left = 8 + 3 * tick
        img[top : top + 48, left : left + 72] = (238, 234, 238)
        img[top + 8 : top + 40, left + 8 : left + 64] = (28, 40, 68)
        if case == "night":
            img //= 3
        if case == "covered" or (case == "late" and i < 36):
            img.fill(0)
        if case == "white":
            img.fill(255)
        yield img.tobytes()


def generate(root):
    root.mkdir()

    def encode(target, *args, raw=None):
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
                *args,
                "-threads",
                "1",
                str(root / target),
            ],
            input=raw,
            check=True,
            timeout=40,
        )

    def sine(hz):
        return ["-f", "lavfi", "-i", f"sine=frequency={hz}:duration=8"]

    for seed, case in enumerate(("master", *CASES), start=100):
        video = [
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            "384x216",
            "-framerate",
            "12",
            "-i",
            "pipe:0",
        ]
        audio = [] if case == "silent" else sine(seed * 5)
        # Smooth across the direction of travel for a deliberately smeared picture.
        filters = ["-vf", "avgblur=sizeX=13:sizeY=3"] if case == "smear" else []
        encode(
            case + ".mp4",
            *video,
            *audio,
            *filters,
            "-c:v",
            "libx264",
            "-g",
            "6",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            raw=b"".join(frames(case, seed)),
        )
    master = str(root / "master.mp4")
    shutil.copyfile(master, root / "copy.mp4")
    encode(
        "dub.mp4",
        "-i",
        master,
        *sine(1300),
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
    )
    encode(
        "recode.mp4",
        "-i",
        master,
        "-vf",
        "scale=256:144",
        "-c:v",
        "mpeg4",
        "-g",
        "6",
        "-c:a",
        "copy",
    )
    for name in PROXIES:
        encode(
            name + ".LRF",
            "-i",
            str(root / (name + ".mp4")),
            "-an",
            "-vf",
            "scale=192:108",
            "-g",
            "6",
            "-c:v",
            "libx264",
            "-f",
            "mp4",
        )


def compare(actual, expected):
    hits = len(actual & expected)
    return {
        "hits": hits,
        "false_positives": sorted(actual - expected),
        "misses": sorted(expected - actual),
        "precision": hits / len(actual) if actual else None,
        "recall": hits / len(expected) if expected else None,
    }


def pair(names):
    return tuple(sorted(Path(path).stem for path in names))


def run_cases(base, *, aligned=False):
    root, work = base / "media", base / "work"
    generate(root)
    before = state(root)

    def invoke(*args):
        report = run(
            parser().parse_args([*map(str, args), "--volume", "Trial", "--work-dir", str(work)])
        )
        assert report["complete"] and not report["errors"], report["errors"]
        return report

    scan = invoke("scan", root, "--profile", "light")
    assert scan["files"] == 16 and scan["lrf"]["paired"] == len(PROXIES)
    exact = invoke("duplicates", "--exact")
    found = {
        pair(p)
        for group in exact["groups"]
        for p in itertools.combinations([group["keeper"], *group["copies"]], 2)
    }
    assert found == EXACT, compare(found, EXACT)
    trials = {}
    for mode, options in (("auto", []), ("originals", ["--originals"])):
        alignment = ["--aligned"] if aligned else []
        similar = invoke("duplicates", "--similar", *alignment, *options)
        assert similar["aligned"] is aligned
        quality = invoke("quality", *options)
        assert quality["scored"] == len(SAME) + len(CASES)
        expected_lrf = set() if options else set(PROXIES)
        for items in (
            quality["clips"],
            ({"path": key, **v} for key, v in similar["coverage"].items()),
        ):
            assert {Path(c["path"]).stem for c in items if c["source"] == "lrf"} == expected_lrf
        assert not similar["truncated"] and not similar["fallbacks"] and not quality["fallbacks"]
        assert all(not r["audio_verified"] for r in similar["pairs"])
        candidates = {pair(p["paths"]) for p in similar["pairs"]} - EXACT
        observed = {
            Path(c["path"]).stem: {k for w in c["windows"] for k in w["penalties"]}
            for c in quality["clips"]
        }
        assert set(observed) == set(SAME) | set(CASES)
        assert not set().union(*observed.values()) - set(SIGNALS)
        signals = {
            k: compare({name for name, values in observed.items() if k in values}, expected)
            for k, expected in SIGNALS.items()
        }
        trials[mode] = {
            "sources": quality["sources"],
            "comparisons": similar["comparisons"],
            "insufficient": similar["insufficient"],
            "visual": compare(candidates, VISUAL),
            "weak": sorted(pair(p["paths"]) for p in similar["weak_pairs"]),
            "signals": signals,
            "review": compare({name for name, flags in observed.items() if flags}, FAULTS),
            "worst_at": {Path(c["path"]).stem: c["worst_at"] for c in quality["clips"]},
            "visual_cost": similar["metrics"],
            "quality_cost": quality["metrics"],
        }
    ranked = invoke("rank")
    risks = []
    versions = []
    for row in ranked["queue"]:
        name = Path(row["path"]).stem
        if name in RETAIN:
            start, end = RETAIN[name]
            if row["version_bytes"] and max(start, row["interval"][0]) < min(
                end, row["interval"][1]
            ):
                versions.append(name)
            for a, b in row["quiet_ranges"]:
                if max(a, start) < min(b, end):
                    risks.append([name, a, b])
    assert before == state(root)
    return {
        "clips": scan["files"],
        "aligned": aligned,
        "exact": compare(found, EXACT),
        "trials": trials,
        "ranked": ranked["ranked"],
        "review_intervals": [
            [r["path"], r["interval"], r["action"], r["audio_seconds"]] for r in ranked["queue"]
        ],
        "version_estimates_on_retained_material": versions,
        "potential_bytes": ranked["potential_bytes"],
        "version_bytes": ranked["version_bytes"],
        "rank_cost": ranked["metrics"],
        "quiet_ranges_on_retained_material": risks,
        "source_changes": 0,
        "catalog_bytes": (work / "catalog.sqlite").stat().st_size,
    }


def main():
    if not __debug__:
        raise SystemExit("Use assertions for this trial.")
    flags = argparse.ArgumentParser(description=__doc__)
    flags.add_argument(
        "--aligned", action="store_true", help="test forward decoding in the visual pass"
    )
    args = flags.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(run_cases(Path(directory).resolve(), aligned=args.aligned), indent=2))


if __name__ == "__main__":
    main()
