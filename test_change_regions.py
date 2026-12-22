"""Spatial evidence for otherwise similar videos with different foreground motion."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import cli, visual


def series(first, second):
    return [0, first, first ^ second]


def match(left, right):
    def record(name, bits):
        return (
            6,
            name,
            [(2 * i + 1, format(b, "064x")) for i, b in enumerate(bits)],
            0,
            "original",
        )

    found, tested, truncated = visual.match_pairs(
        [record("a", left), record("b", right)], len(left)
    )
    assert tested == 1 and not truncated
    return found


class RegionTests(unittest.TestCase):
    def setUp(self):
        self.a = 255
        self.b = 255 << 64
        self.c = 255 << 128
        self.d = 255 << 192
        # One common edge position per transition, seven distant ones on each side.
        self.left = series(self.a, self.b)
        self.right = series((self.c ^ (1 << 128)) | 1, (self.d ^ (1 << 192)) | (1 << 64))

    def test_incidental_overlap_is_weak_and_symmetric(self):
        for left, right in ((self.left, self.right), (self.right, self.left)):
            (pair,) = match(left, right)
            self.assertEqual(pair["shared_edge_changes"], [1, 1])
            self.assertFalse(pair["disjoint_changes"])
            self.assertEqual(pair["weak_reason"], "separate_regions")
            self.assertEqual(len(pair["change_evidence"]), 2)
            for item in pair["change_evidence"]:
                self.assertEqual(item["changed"], [8, 8])
                self.assertEqual(item["shared"], 1)
                self.assertEqual(sorted(item["nearby"]), [1, 2])

    def test_shared_fraction_is_weighted_across_informative_intervals(self):
        # Two of sixteen positions coincide, both in the first interval.
        other = series((self.c & ~(3 << 128)) | 3, self.d)
        (pair,) = match(self.left, other)
        self.assertEqual(pair["shared_edge_changes"], [2, 0])
        self.assertEqual(pair["weak_reason"], "separate_regions")
        # One more coincident position exceeds the limit.
        extra = series((self.c & ~(3 << 128)) | 3, (self.d & ~(1 << 192)) | (1 << 64))
        self.assertIsNone(match(self.left, extra)[0].get("weak_reason"))

    def test_matching_motion_and_adjacent_edges_stay_candidates(self):
        close = series((self.a << 16) | 1, (self.b << 16) | (1 << 64))
        self.assertEqual(match(self.left, close)[0]["shared_edge_changes"], [1, 1])
        for other in (self.left, close, series(self.a, self.d), series(self.c, self.b)):
            self.assertIsNone(match(self.left, other)[0].get("weak_reason"))

    def test_a_single_informative_transition_and_small_changes_are_inconclusive(self):
        for other in (series(self.c, 3), series(3, 5)):
            self.assertIsNone(match(self.left, other)[0].get("weak_reason"))

    def test_grid_neighbours_stop_at_boundaries(self):
        self.assertEqual(visual.neighbours(1), 0x30003)
        self.assertEqual(visual.neighbours(1 << 255), 0xC000C000 << 224)
        self.assertEqual(visual.neighbours(1 << 15) & (1 << 16), 0)
        self.assertEqual(visual.neighbours(1 << 16) & (1 << 15), 0)
        self.assertEqual(bin(visual.neighbours(1 << 90)).count("1"), 9)

    def test_a_third_transition_with_shared_motion_overrides_two_weak_ones(self):
        a, b = self.left.copy(), self.right.copy()
        for values in (a, b):
            values.append(values[-1] ^ (63 << 32) ^ (3 << 48))
        self.assertIsNone(match(a, b)[0].get("weak_reason"))

    def test_cli_cache_and_storage_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "clips"
            root.mkdir()
            (root / "private-a.mp4").write_bytes(b"a")
            (root / "private-b.mp4").write_bytes(b"bb")

            def invoke(*args, redact=False, plain=False):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                    status = cli.main(
                        [
                            *map(str, args),
                            "--volume",
                            "Trial",
                            "--work-dir",
                            str(root.parent / "work"),
                            *(() if plain else ("--redact" if redact else "--json",)),
                        ]
                    )
                self.assertEqual(status, 0, buf.getvalue())
                return buf.getvalue() if plain else json.loads(buf.getvalue())

            def pick(f, t, budget, **kw):
                values = self.left if f.read() == b"a" else self.right
                f.seek(0)
                return t, format(values[int(t) // 2], "064x")

            with (
                patch("pyvidsort.media.tool", return_value="version fd"),
                patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []}),
                patch.object(visual, "sample", side_effect=pick) as sample,
            ):
                invoke("scan", root, "--profile", "light")
                for opts in ((), ("--aligned",)):
                    report = invoke("duplicates", "--similar", *opts)
                    self.assertEqual(report["pairs"], [])
                    self.assertEqual(len(report["weak_pairs"]), 1)
                    self.assertEqual(report["weak_pairs"][0]["weak_reason"], "separate_regions")
                    self.assertEqual(report["weak_pairs"][0]["matched"], 3)
                    self.assertFalse(report["weak_pairs"][0]["audio_verified"])
                    plain = invoke("duplicates", "--similar", *opts, "--max-bytes", "0", plain=True)
                    self.assertIn("Weak resemblance", plain)
                    self.assertIn("1.00–3.00s vs 1.00–3.00s", plain)
                    self.assertEqual(plain.count("Changed edges 8 and 8 · shared 1"), 2)
                    cached = invoke(
                        "duplicates", "--similar", *opts, "--max-bytes", "0", redact=True
                    )
                    self.assertEqual(cached["weak_pairs_count"], 1)
                    self.assertEqual(cached["pairs_count"], 0)
                    self.assertNotIn("private", json.dumps(cached))
                    self.assertNotIn("change_evidence", json.dumps(cached))
                queue = invoke("review", "--list", "--goal", "1GiB", "--evidence", "visual")
                self.assertEqual(queue["queue"], [])
                self.assertEqual(queue["verified_bytes"], 0)
                self.assertEqual(queue["remaining_bytes"], 1 << 30)
                self.assertEqual(sample.call_count, 12)
