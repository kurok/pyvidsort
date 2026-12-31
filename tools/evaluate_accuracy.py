"""Check a private worksheet against a fresh read-only trial. Print aggregate results only."""

import argparse
import glob
import hashlib
import io
import itertools
import json
import os
from contextlib import closing, redirect_stderr
from pathlib import Path

from pyvidsort import catalog
from pyvidsort.cli import parser, run
from pyvidsort.edit_windows import SOFTWARE, VIDEOTOOLBOX
from pyvidsort.exchange import read_json
from tools import accuracy_comparison, trial_memory
from tools.benchmark_readonly import (
    PrivateFileError,
    TrialDirectoryError,
    private_target,
    roster,
    sample_paths,
    trial_directory,
    within_source,
)
from tools.trial_report import run_with_report

SIGNALS = (
    "underexposure",
    "overexposure",
    "near blank",
    "low contrast or detail",
    "possible blur",
    "possible shake",
    "static or frozen",
)


def require(condition):
    if not condition:
        raise ValueError("Missing or inconsistent trial evidence.")


def counts(universe, expected, observed):
    require(expected <= universe and observed <= universe)
    hits = len(observed & expected)
    negatives = len(universe - expected)
    false = len(observed - expected)
    return {
        "evaluated": len(universe),
        "positives": len(expected),
        "hits": hits,
        "false_positives": false,
        "misses": len(expected - observed),
        "precision": hits / len(observed) if observed else None,
        "recall": hits / len(expected) if expected else None,
        "false_positive_rate": false / negatives if negatives else None,
    }


def available(signal, window):
    if signal == "possible shake":
        return window["shake"] is not None
    if signal == "possible blur":
        return window["detail"] >= 4 and window["contrast"] >= 6
    if signal == "static or frozen":
        return window["frames"] >= 5 and window["change"] is not None
    return True


def technical(labels, quality):
    clips = {c["path"]: c["windows"] for c in quality["clips"]}
    require(clips.keys() == labels.keys() and len(clips) == len(quality["clips"]))
    require(all(clips.values()))
    observed = {}
    for path, windows in clips.items():
        observed[path] = {signal for w in windows for signal in w["penalties"]}
        require(observed[path] <= set(SIGNALS))
    result = {}
    for signal in SIGNALS:
        known = {p for p, c in labels.items() if c["flags"].get(signal) is not None}
        measured = {p for p in known if any(available(signal, w) for w in clips[p])}
        expected = {p for p in measured if labels[p]["flags"][signal]}
        actual = {p for p in measured if signal in observed[p]}
        result[signal] = {
            **counts(measured, expected, actual),
            "unlabeled": len(labels) - len(known),
            "unmeasured": len(known - measured),
        }
    return result


def score(labels, exact, visual, quality):
    """Evaluate unordered pairs once. Exclude true byte copies from picture metrics."""
    universe = set(itertools.combinations(sorted(labels), 2))
    truth = {(a, b) for a, b in universe if labels[a]["exact"] == labels[b]["exact"]}
    pictures = {(a, b) for a, b in universe if labels[a]["picture"] == labels[b]["picture"]}
    require(truth <= pictures)
    excluded = set(exact["excluded"])
    require(excluded <= labels.keys())
    eligible = {(a, b) for a, b in universe if a not in excluded and b not in excluded}
    verified = set()
    seen = set()
    for group in exact["groups"]:
        require(group["verification"] == "full byte comparison" and group["copies"])
        members = [group["keeper"], *group["copies"]]
        require(len(set(members)) == len(members) and not seen.intersection(members))
        seen.update(members)
        verified.update(itertools.combinations(sorted(members), 2))
    exact_stats = counts(eligible, truth & eligible, verified)
    exact_stats.update(excluded_clips=len(excluded), excluded_positive_pairs=len(truth - eligible))

    require(not visual["truncated"] and visual["coverage"].keys() == labels.keys())
    insufficient = set(visual["insufficient"])
    require(insufficient <= labels.keys())

    def pairs(key):
        found = {tuple(sorted(p["paths"])) for p in visual[key]}
        require(found <= universe and len(found) == len(visual[key]))
        require(not any(insufficient.intersection(pair) for pair in found))
        return found - truth

    primary, weak = pairs("pairs"), pairs("weak_pairs")
    require(not primary & weak)
    visual_universe = universe - truth
    expected = pictures - truth
    visual_stats = counts(visual_universe, expected, primary)
    combined = primary | weak
    combined_stats = counts(visual_universe, expected, combined)
    combined_stats.update(
        review_pairs=len(combined),
        extra_false_positives=combined_stats["false_positives"] - visual_stats["false_positives"],
    )

    missed = expected - primary
    weak_only = missed & weak
    insufficient_pairs = {pair for pair in missed if insufficient.intersection(pair)}
    return {
        "clips": len(labels),
        "exact": exact_stats,
        "exact_agreement": verified == truth and not excluded,
        "visual": visual_stats,
        "weak": counts(visual_universe, expected, weak),
        "visual_misses": {
            "weak_only": len(weak_only),
            "insufficient": len(insufficient_pairs),
            "unreported": len(missed - weak_only - insufficient_pairs),
        },
        "visual_with_weak": combined_stats,
        "insufficient": len(insufficient),
        "signals": technical(labels, quality),
    }


class Interrupted(ValueError):
    """Safe diagnostics for an unfinished stage, without source paths or media metadata."""


def invoke(home, *args, seconds=90, sample_memory=False):
    # The command and its options are fixed here. The worksheet never supplies CLI flags.
    options = parser().parse_args(
        [
            *map(str, args),
            "--work-dir",
            str(home),
            "--volume",
            "Trial",
            "--max-seconds",
            str(seconds),
            "--max-bytes",
            str(128 << 30),
        ]
    )
    with redirect_stderr(io.StringIO()), trial_memory.observe_memory(sample_memory) as memory:
        data = run(options)
    if not data["complete"] or data["errors"]:
        stage = "visual" if "--similar" in args else str(args[0])
        elapsed = data.get("metrics", {}).get("elapsed_seconds", 0)
        reason = "time limit reached" if elapsed >= seconds else "check inputs and decoder support"
        raise Interrupted(
            f"{stage} stopped after {elapsed:.2f} s with {len(data['errors'])} errors. {reason.capitalize()}."
        )
    if memory is not None:
        data["metrics"]["sampled_memory"] = memory
    return data


def snapshot(home, entries):
    with closing(catalog.connect(home)) as db:
        head = db.execute("SELECT * FROM roots WHERE name='Trial'").fetchone()
        require(head and head["complete"] and catalog.online(head))
        result = {}
        for row in db.execute("SELECT * FROM clips WHERE root='Trial'"):
            require(row["generation"] == head["generation"])
            identity = [
                head["path"],
                head["device"],
                head["inode"],
                row["path"],
                row["stamp"],
                row["lrf"],
                row["companions"],
                row["protections"],
            ]
            # The catalog stores sidecar names only. Bind their observed stamps
            # without changing the worksheet format or tokens for other clips.
            # Refuse a scanned clip outside the roster, or an edit could go unnoticed.
            require(row["path"] in entries)
            for name in json.loads(row["companions"]):
                sibling = Path(row["path"]).with_name(name).as_posix()
                require(sibling in entries)
                identity.append(entries[sibling])
            result[row["path"]] = {
                "version": hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
                "bytes": row["size"],
            }
        return result


def prepare(path, inventory):
    clips = {
        name: {**item, "exact": None, "picture": None, "flags": dict.fromkeys(SIGNALS)}
        for name, item in inventory.items()
        if item["bytes"]
    }
    require(2 <= len(clips) <= 10000)
    text = json.dumps({"schema": 1, "clips": clips}, indent=2)
    require(len(text.encode()) <= 16 << 20)
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8"
    ) as f:
        f.write(text)
    return {"prepared": len(clips)}


class Unfilled(ValueError):
    """Safe diagnostic for a worksheet with blank groups. Contains only their count."""


def read_sheet(path):
    """Read a worksheet before the scan and refuse blank groups. Blank flags mean unknown."""
    doc = read_json(path)
    require(doc.keys() == {"schema", "clips"} and type(doc["schema"]) is int and doc["schema"] == 1)
    clips = doc["clips"]
    require(isinstance(clips, dict))
    for clip in clips.values():
        require(clip.keys() == {"version", "bytes", "exact", "picture", "flags"})
    blank = sum(c[key] in (None, "") for c in clips.values() for key in ("exact", "picture"))
    if blank:
        raise Unfilled(
            f"The worksheet has {blank} unfilled label{'s' if blank > 1 else ''}. "
            "Fill in exact and picture for each clip, or remove the clip."
        )
    return clips


def read_labels(clips, inventory):
    require(2 <= len(clips) <= 64 and clips.keys() <= inventory.keys())
    groups = {}
    for name, clip in clips.items():
        require(type(clip["bytes"]) is int and clip["bytes"] > 0)
        require(all(clip[k] == v for k, v in inventory[name].items()))
        for key in ("exact", "picture"):
            group = clip[key]
            require(isinstance(group, str) and group.strip() == group and 1 <= len(group) <= 80)
        expected = (clip["bytes"], clip["picture"])
        require(groups.setdefault(clip["exact"], expected) == expected)
        require(clip["flags"].keys() <= set(SIGNALS))
        require(all(v is None or type(v) is bool for v in clip["flags"].values()))
    return clips


def require_edit_coverage(visual, *, adaptive):
    edits = visual["edit_checks"]
    require(visual["aligned"])
    if not adaptive:
        require(edits["checked_clips"] == edits["candidate_clips"])
        return
    require(edits["adaptive"] is True)
    participants = set()
    compatible = set()
    for pair in itertools.chain(visual["pairs"], visual["weak_pairs"]):
        check = pair.get("edit_check")
        if check is None:
            continue
        participants.update(pair["paths"])
        if (
            check["status"] == "inconclusive"
            and check.get("reason_code") == "incompatible_timeline"
        ):
            continue
        compatible.update(pair["paths"])
    require(
        len(participants) == edits["candidate_clips"] and len(compatible) == edits["checked_clips"]
    )


def _score_source(
    home, labels, scan, exact, *, originals, aligned, check_edits, adaptive, seconds, sample_memory
):
    options = ["--originals"] if originals else []
    sampling = ["--aligned"] if aligned else []
    if adaptive:
        sampling.append("--adaptive")
    elif check_edits:
        sampling.append("--check-edits")
    visual = invoke(
        home,
        "duplicates",
        "--similar",
        *sampling,
        *options,
        seconds=seconds,
        sample_memory=sample_memory,
    )
    if check_edits or adaptive:
        require_edit_coverage(visual, adaptive=adaptive)
    quality = invoke(home, "quality", *options, seconds=seconds, sample_memory=sample_memory)
    result = score(labels, exact, visual, quality)
    if check_edits or adaptive:
        edits = visual["edit_checks"]
        result["edit_checks"] = {
            "changed_pairs": edits["changed_pairs"],
            "inconclusive_pairs": edits["inconclusive_pairs"],
            "checked_clips": edits["checked_clips"],
            "reused_clips": edits["reused_clips"],
            "sources": {
                key: edits["sources"][key] for key in ("lrf", "original") if key in edits["sources"]
            },
        }
        if adaptive:
            if edits.get("decoder_request") in (SOFTWARE, VIDEOTOOLBOX):
                result["edit_checks"]["decoder_request"] = edits["decoder_request"]
            result["edit_checks"].update(
                (key, edits[key])
                for key in (
                    "adaptive",
                    "screen_hz",
                    "rate_hz",
                    "sampled_seconds",
                    "refined_seconds",
                )
            )
    stages = {"scan": scan, "exact": exact, "visual": visual, "quality": quality}
    result.update(
        mode=visual["mode"],
        aligned=visual["aligned"],
        max_seconds_per_stage=seconds,
        sources={key: dict(stages[key]["sources"]) for key in ("visual", "quality")},
        fallbacks={key: len(stages[key]["fallbacks"]) for key in ("visual", "quality")},
        comparisons=visual["comparisons"],
        metrics={key: stage["metrics"] for key, stage in stages.items()},
        catalog_bytes=(home / "catalog.sqlite").stat().st_size,
        cache_bytes=quality["cache_bytes"],
    )
    return result, visual, quality


def measure(
    root,
    path,
    *,
    create=False,
    originals=False,
    compare_sources=False,
    aligned=False,
    check_edits=False,
    adaptive=False,
    seconds=90,
    limit=None,
    sample_memory=False,
):
    require(limit is None or (create and type(limit) is int and 2 <= limit <= 64))
    require(not (create and (check_edits or adaptive or sample_memory)))
    require(not compare_sources or not (create or originals))
    require(type(seconds) is int and 1 <= seconds <= 600)
    if sample_memory:
        trial_memory.require_sampler()
    require(not root.is_symlink() and not path.is_symlink())
    root = root.resolve(strict=True)
    require(root.is_dir())
    if create:
        path = private_target(path, root)
    else:
        path = path.parent.resolve(strict=True) / path.name
        require(not within_source(root, path.parent))
    with trial_directory(root) as tmp:
        base = Path(tmp)
        sheet = None if create else read_sheet(path)
        scout = base / "scout"
        initial = roster(root)
        invoke(scout, "scan", root, "-r", seconds=seconds)
        inventory = snapshot(scout, initial)
        if create:
            require(not originals and not aligned)
            require(roster(root) == initial)
            if limit is not None:
                names = sample_paths((p for p, c in inventory.items() if c["bytes"]), limit)
                inventory = {p: inventory[p] for p in names}
            return prepare(path, inventory)

        labels = read_labels(sheet, inventory)
        selected = {p: inventory[p] for p in labels}
        exclude = ["--exclude=" + glob.escape(p) for p in inventory if p not in labels]

        def scan_subset(home):
            scan = invoke(
                home,
                "scan",
                root,
                "-r",
                "--profile",
                "light",
                *exclude,
                seconds=seconds,
                sample_memory=sample_memory,
            )
            require(snapshot(home, initial) == selected and scan["files"] == len(labels))
            return scan

        home = base / "trial"
        scan = scan_subset(home)
        exact = invoke(
            home,
            "duplicates",
            "--exact",
            "--skip-excluded",
            seconds=seconds,
            sample_memory=sample_memory,
        )
        settings = {
            "aligned": aligned,
            "check_edits": check_edits,
            "adaptive": adaptive,
            "seconds": seconds,
            "sample_memory": sample_memory,
        }
        result, visual, quality = _score_source(
            home, labels, scan, exact, originals=originals, **settings
        )
        if compare_sources:
            other = base / "originals"
            original_scan = scan_subset(other)
            original_result, original_visual, original_quality = _score_source(
                other, labels, original_scan, exact, originals=True, **settings
            )
            expected_alignment = bool(aligned or check_edits or adaptive)
            require(visual["mode"] == quality["mode"] == "auto")
            require(original_visual["mode"] == original_quality["mode"] == "original")
            require(visual["aligned"] == original_visual["aligned"] == expected_alignment)
            original_stages = [original_visual, original_quality]
            if check_edits or adaptive:
                original_stages.append(original_visual["edit_checks"])
            require(all(not stage["sources"].get("lrf") for stage in original_stages))

        # Also check files outside the catalog, including unpaired previews and notes.
        invoke(scout, "scan", root, "-r", seconds=seconds)
        final = roster(root)
        require(final == initial and snapshot(scout, final) == inventory)
        if not compare_sources:
            result["source_stat_changes"] = 0
            return result

        require(snapshot(home, final) == selected and snapshot(other, final) == selected)
        shared = {}
        for key in ("clips", "exact", "exact_agreement", "max_seconds_per_stage"):
            shared[key] = result.pop(key)
            original_result.pop(key)
        shared["exact_metrics"] = result["metrics"].pop("exact")
        original_result["metrics"].pop("exact")
        comparison = accuracy_comparison.compare_sources(
            labels,
            result,
            original_result,
            visual,
            original_visual,
            quality,
            original_quality,
            available,
        )
        return {
            **shared,
            "automatic": result,
            "originals": original_result,
            "comparison": comparison,
            "source_stat_changes": 0,
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("worksheet", type=Path)
    p.add_argument(
        "--max-seconds",
        type=int,
        choices=range(1, 601),
        metavar="1-600",
        default=90,
        help="time limit for each stage in seconds (default 90)",
    )
    p.add_argument(
        "--aligned",
        action="store_true",
        help="decode to the requested timestamps for visual comparison",
    )
    p.add_argument(
        "--check-edits",
        action="store_true",
        help="check aligned visual candidates for short edits and report aggregate counts",
    )
    p.add_argument(
        "--adaptive",
        action="store_true",
        help="screen throughout visual candidates, refine possible edits and report aggregate counts",
    )
    p.add_argument(
        "--limit",
        type=int,
        choices=range(2, 65),
        metavar="2-64",
        help="with --prepare, select evenly spaced clips as in the read-only benchmark",
    )
    options = p.add_mutually_exclusive_group()
    options.add_argument(
        "--prepare",
        action="store_true",
        help="create a private worksheet outside the source and checkout",
    )
    options.add_argument("--originals", action="store_true", help="bypass LRF sampling")
    options.add_argument(
        "--compare-sources",
        action="store_true",
        help="compare automatic LRF preference with originals-only sampling",
    )
    p.add_argument("--report", type=Path, help="save the score to a new private JSON file")
    p.add_argument(
        "--sample-memory",
        action="store_true",
        help="sample process-tree memory during scoring stages (requires psutil)",
    )
    args = p.parse_args()
    if args.prepare and args.adaptive:
        p.error("--adaptive cannot be used with --prepare")
    if args.prepare and args.check_edits:
        p.error("--check-edits cannot be used with --prepare")
    if args.prepare and args.report is not None:
        p.error("--report cannot be used with --prepare")
    if args.prepare and args.sample_memory:
        p.error("--sample-memory cannot be used with --prepare")

    def evaluate():
        return measure(
            args.root,
            args.worksheet,
            create=args.prepare,
            originals=args.originals,
            compare_sources=args.compare_sources,
            aligned=args.aligned,
            check_edits=args.check_edits,
            adaptive=args.adaptive,
            seconds=args.max_seconds,
            limit=args.limit,
            sample_memory=args.sample_memory,
        )

    try:
        result = run_with_report(args.report, folders=(args.root,), run=evaluate)
    except (Interrupted, PrivateFileError, TrialDirectoryError, Unfilled) as exc:
        raise SystemExit(f"No score. {exc}") from None
    except Exception as exc:  # noqa: BLE001 - keep paths, labels and decoder diagnostics private.
        raise SystemExit(
            "No score. Check the worksheet, input versions, budgets and decoder support privately. "
            + type(exc).__name__
        ) from None
    print(json.dumps(result, indent=2, allow_nan=False))
    if "exact" in result and (result["exact"]["false_positives"] or result["exact"]["misses"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
