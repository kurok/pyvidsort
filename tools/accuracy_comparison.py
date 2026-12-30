"""Compare paired accuracy results without publishing clip or pair identities."""

from itertools import combinations


def _outcomes(universe, automatic, originals):
    return {
        "both": len(universe & automatic & originals),
        "automatic_only": len((universe & automatic) - originals),
        "originals_only": len((universe & originals) - automatic),
        "neither": len(universe - automatic - originals),
    }


def _visual_outcomes(labels, first, second):
    # As in per-pass scoring, all non-byte-copy pairs are eligible. Pairs
    # involving insufficient clips can still count as missed matches.
    eligible = {
        (a, b)
        for a, b in combinations(sorted(labels), 2)
        if labels[a]["exact"] != labels[b]["exact"]
    }
    expected = {(a, b) for a, b in eligible if labels[a]["picture"] == labels[b]["picture"]}
    automatic, originals = (
        {tuple(sorted(pair["paths"])) for pair in report["pairs"]} for report in (first, second)
    )
    return {
        "matches": _outcomes(expected, automatic, originals),
        "false_positives": _outcomes(eligible - expected, automatic, originals),
    }


def _signal_outcomes(labels, first, second, signal_names, available):
    first_windows = {c["path"]: c["windows"] for c in first["clips"]}
    second_windows = {c["path"]: c["windows"] for c in second["clips"]}
    result = {}
    for signal in signal_names:
        known = {path for path, label in labels.items() if label["flags"].get(signal) is not None}
        automatic, originals = (
            {path for path in known if any(available(signal, w) for w in windows[path])}
            for windows in (first_windows, second_windows)
        )
        shared = automatic & originals
        expected = {path for path in shared if labels[path]["flags"][signal]}
        automatic_flags, originals_flags = (
            {path for path in shared if any(signal in w["penalties"] for w in windows[path])}
            for windows in (first_windows, second_windows)
        )
        result[signal] = {
            "coverage": {
                **_outcomes(known, automatic, originals),
                "unlabeled": len(labels) - len(known),
            },
            "matches": _outcomes(expected, automatic_flags, originals_flags),
            "false_positives": _outcomes(shared - expected, automatic_flags, originals_flags),
        }
    return result


def compare_sources(
    labels,
    automatic,
    originals,
    first_visual,
    second_visual,
    first_quality,
    second_quality,
    available,
):
    """Summarize paired outcomes and resource differences for two scored passes."""
    stages = ("visual", "quality")
    deltas = {}
    for stage in stages:
        first = automatic["metrics"][stage]
        second = originals["metrics"][stage]
        delta = {
            key: round(first[key] - second[key], 4) for key in ("cpu_seconds", "elapsed_seconds")
        }
        if "sampled_memory" in first or "sampled_memory" in second:
            first_peak = first.get("sampled_memory", {}).get("peak_rss_bytes")
            second_peak = second.get("sampled_memory", {}).get("peak_rss_bytes")
            delta["sampled_peak_rss_bytes"] = (
                first_peak - second_peak
                if first_peak is not None and second_peak is not None
                else None
            )
        deltas[stage] = delta
    return {
        "visual": _visual_outcomes(labels, first_visual, second_visual),
        "signals": _signal_outcomes(
            labels, first_quality, second_quality, automatic["signals"], available
        ),
        "automatic_minus_originals": {
            **deltas,
            "catalog_bytes": automatic["catalog_bytes"] - originals["catalog_bytes"],
            "cache_bytes": automatic["cache_bytes"] - originals["cache_bytes"],
        },
        "lrf_used": {
            stage: {
                "automatic": automatic["sources"][stage].get("lrf", 0) > 0,
                "originals": originals["sources"][stage].get("lrf", 0) > 0,
            }
            for stage in stages
        },
    }
