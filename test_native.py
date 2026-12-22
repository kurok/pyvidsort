"""Synthetic parity checks for the optional Rust matcher and luminance signatures."""

import os
import random
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import adaptive, edits, native, visual


def clip(name, values, length=5.0):
    return (
        length,
        name,
        [(i + 0.25, f"{x:064x}") for i, x in enumerate(values)],
        0,
        "lrf",
    )


class ComparisonTests(unittest.TestCase):
    def test_optional_module_loading(self):
        module = SimpleNamespace(API_VERSION=1)
        with patch.dict(os.environ, PYVIDSORT_NATIVE="1"):
            with patch.dict(sys.modules, pyvidsort_native=None):
                self.assertIsNone(native._load())
            with patch.dict(sys.modules, pyvidsort_native=module):
                self.assertIs(native._load(), module)
                with patch.dict(os.environ, PYVIDSORT_NATIVE="0"):
                    self.assertIsNone(native._load())
                module.API_VERSION = 2
                self.assertIsNone(native._load())

    def test_rejects_bad_fingerprints_in_both_modes(self):
        for backend in (native.backend, None):
            with patch.object(native, "backend", backend), self.assertRaises(ValueError):
                visual.match_pairs([clip("bad", [1 << 256, 0, 0])], 3)

    def test_distance_cutoff_and_skipped_anchor(self):
        a = clip("a", [0, 0, 0])
        b = clip("b", [(1 << 40) - 1, (1 << 41) - 1, 0])
        self.assertEqual(visual.match_pairs([a, b], 3), ([], 1, 0))
        pairs, tested, dropped = visual.match_pairs([b, a], 3, check_edits=True)
        self.assertEqual((tested, dropped), (1, 0))
        self.assertEqual(pairs[0]["evidence"], [[0.25, 0.25, 0.844], [2.25, 2.25, 1.0]])

    def test_extra_samples_from_library_callers_use_python(self):
        records = [clip(name, range(17), length=20) for name in ("a", "b")]
        pairs, tested, _ = visual.match_pairs(records, 17)
        self.assertEqual((pairs[0]["matched"], tested), (17, 1))

    def test_packed_signatures_match_scalar_at_rounding_ties(self):
        grids = [bytes([base, base + 1]) * 32 for base in range(255)] + [bytes(range(64))]
        data = b"".join(grids)
        expected = b"".join(edits.signature(grid) for grid in grids)
        self.assertEqual(edits.signatures(data), expected)
        with patch.object(native, "backend", None):
            self.assertEqual(edits.signatures(data), expected)
        for bad in (data[:-1], data + bytes(64)):
            with self.assertRaises(ValueError):
                edits.signatures(bad)

    def test_no_reference_reuse_and_exact_time_boundary(self):
        left = clip("left", [0, 0, 0])
        right = (5.0, "right", [(t, "0" * 64) for t in (0.75, 1.25, 2.25)], 0, "original")
        pairs, _, _ = visual.match_pairs([left, right], 3)
        self.assertEqual(pairs[0]["matched"], 3)
        right[2][0] = (0.751, "0" * 64)
        self.assertEqual(visual.match_pairs([left, right], 3)[0], [])

    @unittest.skipUnless(native.backend, "optional Rust extension")
    def test_complete_match_reports_agree_across_window_evictions(self):
        rng = random.Random(81402)
        for n in (3, 4, 5):
            records = []
            for i in range(160):
                length = 12 + (i // 82) * 3 + 0.001 * (i % 4)
                codes = [rng.getrandbits(256) for _ in range(n)]
                if i and i % 8 == 1:
                    codes = [int(v, 16) for _, v in records[-1][2]]
                    if i % 16 == 1:
                        codes[1] ^= (1 << 41) - 1
                if i % 23 == 0:
                    codes = codes[1:]
                records.append(clip(f"{i:03}", codes, length))
            for extra in (False, True):
                with self.subTest(n=n, check_edits=extra):
                    actual = visual.match_pairs(records, n, check_edits=extra)
                    with patch.object(native, "backend", None):
                        expected = visual.match_pairs(records, n, check_edits=extra)
                    self.assertTrue(expected[0])
                    self.assertGreater(expected[2], 0)
                    self.assertEqual(actual, expected)

    @unittest.skipUnless(native.backend, "optional Rust extension")
    def test_every_grid_and_slice_boundary_agree(self):
        rng = random.Random(808)
        data = rng.randbytes(256 * 64)
        self.assertEqual(
            edits.signatures(data),
            b"".join(edits.signature(data[i : i + 64]) for i in range(0, len(data), 64)),
        )

        def report():
            comparison = adaptive.Comparison(32, 32)
            for start, index in ((0, 255), (16, 0)):
                altered = bytearray(data)
                altered[index * 64 : (index + 1) * 64] = bytes(64)
                comparison.compare(start, adaptive.Slice(data, 16), adaptive.Slice(altered, 16))
            return comparison.report({"matched": 3, "samples": 3})

        actual = report()
        with patch.object(native, "backend", None):
            self.assertEqual(report(), actual)
        self.assertEqual(actual["ranges"], [{"start": 15.9375, "end": 16.0625, "samples": 2}])
