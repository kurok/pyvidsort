"""Paired trial metrics use the same labeled comparisons across sources."""

import json
import unittest

from tools.accuracy_comparison import compare_sources
from tools.evaluate_accuracy import available


def sample_pass(*, lrf, cpu, elapsed, catalog=120, cache=40):
    return {
        "signals": {"possible shake": {}},
        "metrics": {
            "visual": {"cpu_seconds": cpu[0], "elapsed_seconds": elapsed[0]},
            "quality": {"cpu_seconds": cpu[1], "elapsed_seconds": elapsed[1]},
        },
        "sources": {
            "visual": {"lrf": lrf[0], "original": 2},
            "quality": {"lrf": lrf[1], "original": 3},
        },
        "catalog_bytes": catalog,
        "cache_bytes": cache,
    }


class SourceComparisonTests(unittest.TestCase):
    def setUp(self):
        self.automatic = sample_pass(lrf=(2, 0), cpu=(3, 2), elapsed=(4, 5))
        self.originals = sample_pass(lrf=(0, 0), cpu=(1, 5), elapsed=(3, 7), catalog=100, cache=55)

    def compare(
        self, labels, first_visual=None, second_visual=None, first_quality=None, second_quality=None
    ):
        return compare_sources(
            labels,
            self.automatic,
            self.originals,
            first_visual or {"pairs": []},
            second_visual or {"pairs": []},
            first_quality or {"clips": []},
            second_quality or {"clips": []},
            available,
        )

    def test_visual_shows_changes_in_equal_totals_and_keeps_insufficient_pairs(self):
        a, b, c, d, e, f = paths = [f"/synthetic-private-root/clip-{n}.mov" for n in range(6)]
        labels = {
            path: {"picture": picture, "exact": exact, "flags": {}}
            for path, picture, exact in zip(
                paths, ("P", "P", "P", "Q", "Q", "R"), ("X", "X", "Y", "Z", "W", "V")
            )
        }
        result = self.compare(
            labels,
            first_visual={
                "pairs": [{"paths": pair} for pair in [(a, b), (c, a), (a, f), (c, f)]],
                "insufficient": [d],
            },
            second_visual={
                "pairs": [{"paths": pair} for pair in [(b, a), (b, c), (b, f), (c, f)]],
                "weak_pairs": [{"paths": (a, c)}],
                "insufficient": [e],
            },
            first_quality={"clips": [{"path": path, "windows": []} for path in paths]},
            second_quality={"clips": [{"path": path, "windows": []} for path in paths]},
        )
        self.assertEqual(
            result["visual"],
            {
                "matches": {"both": 0, "automatic_only": 1, "originals_only": 1, "neither": 1},
                "false_positives": {
                    "both": 1,
                    "automatic_only": 1,
                    "originals_only": 1,
                    "neither": 8,
                },
            },
        )
        self.assertNotIn("synthetic-private-root", json.dumps(result))

    def test_quality_compares_known_clips_with_measurements_from_both_sources(self):
        flag = "possible shake"
        labels = {
            path: {"exact": path, "picture": path, "flags": {flag: truth}}
            for path, truth in {
                "positive-flip": True,
                "positive-other-flip": True,
                "false-alarm": False,
                "clear": False,
                "automatic-only-measured": True,
                "originals-only-measured": False,
                "unmeasured": True,
                "unknown": None,
            }.items()
        }

        def report(unmeasured, flagged):
            return {
                "clips": [
                    {
                        "path": path,
                        "windows": [
                            {"shake": None, "penalties": []},
                            {
                                "shake": None if path in unmeasured else 0.25,
                                "penalties": [flag] if path in flagged else [],
                            },
                        ],
                    }
                    for path in labels
                ],
            }

        result = self.compare(
            labels,
            first_quality=report(
                {"originals-only-measured", "unmeasured"},
                {"positive-flip", "false-alarm", "automatic-only-measured", "unknown"},
            ),
            second_quality=report(
                {"automatic-only-measured", "unmeasured"},
                {"positive-other-flip", "false-alarm", "originals-only-measured"},
            ),
        )
        self.assertEqual(
            result["signals"][flag],
            {
                "coverage": {
                    "both": 4,
                    "automatic_only": 1,
                    "originals_only": 1,
                    "neither": 1,
                    "unlabeled": 1,
                },
                "matches": {"both": 0, "automatic_only": 1, "originals_only": 1, "neither": 0},
                "false_positives": {
                    "both": 1,
                    "automatic_only": 0,
                    "originals_only": 0,
                    "neither": 1,
                },
            },
        )

    def test_resources_show_signed_deltas_and_lrf_use_per_stage(self):
        result = self.compare({})
        self.assertEqual(
            result["automatic_minus_originals"],
            {
                "visual": {"cpu_seconds": 2, "elapsed_seconds": 1},
                "quality": {"cpu_seconds": -3, "elapsed_seconds": -2},
                "catalog_bytes": 20,
                "cache_bytes": -15,
            },
        )
        self.assertEqual(
            result["lrf_used"],
            {
                "visual": {"automatic": True, "originals": False},
                "quality": {"automatic": False, "originals": False},
            },
        )

    def test_sampled_peak_deltas_are_signed_and_null_for_unavailable_samples(self):
        for metrics, visual, quality in (
            (self.automatic["metrics"], 120, 100),
            (self.originals["metrics"], 100, 200),
        ):
            metrics["visual"]["sampled_memory"] = {"peak_rss_bytes": visual}
            metrics["quality"]["sampled_memory"] = {"peak_rss_bytes": quality}
        deltas = self.compare({})["automatic_minus_originals"]
        self.assertEqual(deltas["visual"]["sampled_peak_rss_bytes"], 20)
        self.assertEqual(deltas["quality"]["sampled_peak_rss_bytes"], -100)

        self.originals["metrics"]["visual"]["sampled_memory"]["peak_rss_bytes"] = None
        del self.automatic["metrics"]["quality"]["sampled_memory"]
        deltas = self.compare({})["automatic_minus_originals"]
        self.assertIsNone(deltas["visual"]["sampled_peak_rss_bytes"])
        self.assertIsNone(deltas["quality"]["sampled_peak_rss_bytes"])
