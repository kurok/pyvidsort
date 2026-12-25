"""Candidate-only visual edit checks on a synthetic catalog."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import catalog, media, visual
from pyvidsort.resources import Budget
from pyvidsort.scan import scan


class EditChecks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "camera"
        self.root.mkdir()
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        self.duration = 6
        self.video_end = None
        self.change = None
        self.anchor = False
        self.blank = False
        self.damaged = set()
        self.reads = []
        for name in ("a", "b", "z"):
            for ext in ("mp4", "lrf"):
                path = self.root / (name + "." + ext)
                path.write_text(path.name)
        for target, member, callback in (
            (media, "tool", lambda *args: "fake fd"),
            (
                media,
                "probe",
                lambda *args, **kwargs: {
                    "duration": self.duration,
                    "streams": [
                        {"codec_type": "video", "duration": self.video_end or self.duration}
                    ],
                },
            ),
            (visual, "sample", self.sample),
        ):
            mock = patch.object(target, member, side_effect=callback)
            mock.start()
            self.addCleanup(mock.stop)
        self.rescan()

    def rescan(self):
        scan(self.db, self.root, "cam", Budget(self.home), profile="light", force=True)

    def sample(self, f, target, budget, *, accurate, pictures):
        name = f.read().decode()
        f.seek(0)
        if self.blank and target == 3 and name.startswith("b"):
            return target, None
        factor = (
            15
            if name.startswith("z") or (self.anchor and target == 3 and name.startswith("b"))
            else 0
        )
        # Repeat a whole byte so later timestamps still yield a 256-bit fingerprint.
        return target, format((int(target * 2) ^ factor) & 0xFF, "02x") * 32

    def decode(self, f, start, end, budget):
        f.seek(0)
        name = f.read().decode()
        self.reads.append((name, start, end))
        if name in self.damaged:
            raise OSError("fixture decode failure")
        budget.check(1)
        output = []
        for i in range(round(16 * (end - start))):
            t = start + i / 16
            changed = name.startswith("b") and self.change and self.change[0] <= t < self.change[1]
            tile = [200, 50] if changed else [50, 200]
            output.append(bytes(tile * 32))
        return b"".join(output)

    def check(self, budget=None, **options):
        with patch("pyvidsort.edit_windows.decode", side_effect=self.decode):
            return visual.similar(
                self.db, "cam", budget or Budget(self.home), check_edits=True, **options
            )

    def test_only_candidate_previews_checked_and_ending_demoted_with_times(self):
        self.change = (5.875, 6)
        baseline = visual.similar(self.db, "cam", Budget(self.home), aligned=True)
        self.assertEqual(len(baseline["pairs"]), 1)
        result = self.check()
        self.assertTrue(result["aligned"])
        self.assertEqual(result["pairs"], [])
        self.assertCountEqual(self.reads, [("a.lrf", 0, 6), ("b.lrf", 0, 6)])
        (pair,) = result["weak_pairs"]
        self.assertEqual(pair["weak_reason"], "visual_edit")
        self.assertFalse(pair["audio_verified"])
        evidence = pair["edit_check"]
        self.assertEqual(evidence["status"], "changed")
        self.assertEqual(evidence["ranges"][0]["start"], 5.875)
        self.assertEqual(evidence["ranges"][0]["end"], 6)
        self.assertEqual(result["edit_checks"]["sources"], {"lrf": 2})
        self.assertNotIn("potential_bytes", result)
        self.assertEqual(
            len(visual.similar(self.db, "cam", Budget(self.home), aligned=True)["pairs"]), 1
        )
        warm = self.check(Budget(self.home, max_bytes=0))
        self.assertEqual(warm["edit_checks"]["reused_clips"], 2)
        self.assertEqual(warm["weak_pairs"], result["weak_pairs"])
        self.assertEqual(len(self.reads), 2)

    def test_relocated_detail_can_change_through_neutral_cells(self):
        from pyvidsort.edits import FRAME, different, signature

        detail = [90, 166] * 12
        flat = [128] * 40
        left = FRAME.unpack(signature(detail + flat))
        right = FRAME.unpack(signature(flat + detail))
        noisy = FRAME.unpack(signature([92, 164] * 12 + [126, 130] * 20))
        self.assertTrue(different(left, right))
        self.assertFalse(different(left, noisy))

    def test_one_mismatched_anchor_is_reviewed_without_promoting_a_weak_pair(self):
        self.anchor = True
        self.change = (3, 3.125)
        baseline = visual.similar(self.db, "cam", Budget(self.home), aligned=True)
        self.assertFalse(baseline["pairs"])
        guarded = self.check()
        (pair,) = guarded["weak_pairs"]
        self.assertEqual(pair["matched"], 2)
        self.assertEqual(pair["edit_check"]["status"], "changed")
        self.change = None
        self.assertEqual(
            self.check(force=True)["weak_pairs"][0]["edit_check"]["status"], "inconclusive"
        )

    def test_gaps_and_single_frame_are_not_silently_merged(self):
        self.duration = 40
        self.rescan()
        self.change = (39.9375, 40)
        result = self.check()
        (pair,) = result["weak_pairs"]
        self.assertEqual(pair["edit_check"]["status"], "inconclusive")
        self.assertTrue(pair["edit_check"]["ranges"])
        self.assertEqual(sum(end - start for _, start, end in self.reads), 16)
        self.assertEqual(len(pair["edit_check"]["windows"]), 3)

    def test_no_change_and_original_override_use_distinct_caches(self):
        first = self.check()
        self.assertEqual(first["pairs"][0]["edit_check"]["status"], "no_change_detected")
        self.assertFalse(first["weak_pairs"])
        self.change = (1.25, 1.375)
        again = self.check(originals=True)
        self.assertEqual(again["edit_checks"]["sources"], {"original": 2})
        self.assertEqual(again["weak_pairs"][0]["edit_check"]["status"], "changed")
        self.assertEqual(self.check()["edit_checks"]["reused_clips"], 2)
        self.assertEqual(self.check(force=True)["weak_pairs"][0]["edit_check"]["status"], "changed")

    def test_failed_or_budget_stopped_probe_cannot_leave_strong_candidate(self):
        visual.similar(self.db, "cam", Budget(self.home), aligned=True)
        stopped = self.check(Budget(self.home, max_bytes=0))
        self.assertFalse(stopped["complete"])
        self.assertFalse(stopped["pairs"])
        self.assertEqual(stopped["weak_pairs"][0]["weak_reason"], "edit_check_incomplete")
        self.damaged = {"a.lrf", "a.mp4"}
        failed = self.check()
        self.assertFalse(failed["complete"])
        self.assertTrue(failed["errors"])
        self.assertFalse(failed["pairs"])
        self.damaged.clear()
        self.assertTrue(self.check()["pairs"])

    def test_failed_second_pass_does_not_mix_sources_or_decode_large_originals(self):
        self.damaged = {"a.lrf"}
        result = self.check()
        self.assertEqual(result["edit_checks"]["sources"], {"lrf": 1})
        self.assertNotIn(("a.mp4", 0, 6), self.reads)
        self.assertFalse(result["complete"])
        self.assertFalse(result["pairs"])
        self.assertEqual(result["weak_pairs"][0]["edit_check"]["status"], "inconclusive")
        self.damaged.clear()
        self.assertTrue(self.check()["pairs"])

    def test_no_candidates_avoids_probes(self):
        self.assertFalse(self.check(clips=["a.mp4", "z.mp4"])["pairs"])
        self.assertEqual(self.reads, [])

    def test_missing_or_unmatched_anchor_stays_review_only(self):
        self.blank = True
        self.change = (3, 3.125)
        result = self.check()
        self.assertFalse(result["pairs"])
        (pair,) = result["weak_pairs"]
        self.assertEqual(pair["edit_check"]["status"], "changed")
        self.assertEqual(result["coverage"]["b.mp4"]["usable"], 2)
        self.blank = False
        self.anchor = True
        self.change = None
        result = self.check(samples=5, force=True)
        self.assertFalse(result["pairs"])
        (pair,) = result["weak_pairs"]
        self.assertEqual(pair["matched"], 4)
        self.assertEqual(pair["edit_check"]["status"], "inconclusive")

    def test_overflow_still_displays_the_last_change(self):
        from pyvidsort.edits import MAX_RANGES, compare

        x = (90, 10, 0, 0)
        y = (180, 10, 0, 0)
        a = [x] * 96
        b = ([y, y, y, x] * MAX_RANGES) + [x] * (94 - 4 * MAX_RANGES) + [y, y]
        report = compare([a], [b], [(0, 6)])
        self.assertEqual(report["omitted_ranges"], 1)
        self.assertEqual(len(report["ranges"]), MAX_RANGES)
        self.assertEqual(report["ranges"][-1]["end"], 6)

    def test_corrupt_window_cache_cannot_inflate_checked_counts(self):
        self.check()
        self.db.execute("""UPDATE signatures SET features='{"source":"lrf","frames":["!"],"fallback":null}'
                           WHERE mode LIKE 'edit-windows:%'""")
        self.reads.clear()
        result = self.check()
        # Both clips are read again, without --force.
        self.assertCountEqual(self.reads, [("a.lrf", 0, 6), ("b.lrf", 0, 6)])
        self.assertEqual(result["edit_checks"]["checked_clips"], 2)
        self.assertEqual(result["edit_checks"]["reused_clips"], 0)
        self.assertTrue(result["pairs"])
        self.assertTrue(result["complete"])
        self.assertEqual(self.check()["edit_checks"]["reused_clips"], 2)

    def test_use_the_primary_video_end_when_audio_runs_slightly_longer(self):
        self.video_end = 5.98
        self.change = (5.875, 6)
        (pair,) = self.check()["weak_pairs"]
        self.assertEqual(pair["edit_check"]["ranges"][-1]["end"], 5.98)
        self.assertEqual(pair["edit_check"]["windows"], [[0, 5.98]])
        self.video_end = 5.9
        report = self.check(force=True)
        self.assertFalse(report["pairs"])
        self.assertEqual(report["weak_pairs"][0]["edit_check"]["status"], "inconclusive")
