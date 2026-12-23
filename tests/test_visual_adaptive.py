"""Adaptive evidence on synthetic, checked catalog entries."""

import os
import sys
import unittest
from unittest.mock import patch

from pyvidsort import adaptive_cache, visual
from pyvidsort.resources import Budget
from tests import test_visual_edits as fixed


class AdaptiveChecks(unittest.TestCase):
    sample = fixed.EditChecks.sample
    rescan = fixed.EditChecks.rescan

    def setUp(self):
        fixed.EditChecks.setUp(self)
        self.duration = 65
        self.rescan()

    def check(self, budget=None, **kwargs):
        with patch("pyvidsort.edit_windows.decode", side_effect=self.decode):
            return visual.similar(
                self.db, "cam", budget or Budget(self.home), adaptive=True, **kwargs
            )

    def decode(self, f, start, end, budget, **options):
        return fixed.EditChecks.decode(self, f, start, end, budget)

    def test_interior_and_boundary_edits_use_each_candidate_preview_once(self):
        for t in (3.25, 15.9375, 16, 47.9375, 59.3125, 64.875):
            with self.subTest(t=t):
                self.change = (t, t + 0.125)
                self.reads.clear()
                result = self.check(force=True)
                self.assertFalse(result["pairs"])
                (pair,) = result["weak_pairs"]
                self.assertEqual(pair["weak_reason"], "visual_edit")
                self.assertEqual(
                    pair["edit_check"]["ranges"], [{"start": t, "end": t + 0.125, "samples": 2}]
                )
                self.assertFalse(pair["audio_verified"])
                info = result["edit_checks"]
                self.assertTrue(info["adaptive"])
                self.assertEqual(info["sources"], {"lrf": 2})
                self.assertEqual(info["sampled_seconds"], 130)
                self.assertTrue(0 < info["refined_seconds"] < 20)
                self.assertEqual({name for name, *_ in self.reads}, {"a.lrf", "b.lrf"})
                self.assertEqual(sum(end - start for _, start, end in self.reads), 130)

    def test_cache_needs_every_member_and_same_source(self):
        self.change = (10.25, 10.375)
        first = self.check()
        self.assertTrue(first["weak_pairs"])
        self.reads.clear()
        warm = self.check(Budget(self.home, max_bytes=0))
        self.assertEqual(warm["weak_pairs"], first["weak_pairs"])
        self.assertEqual(warm["edit_checks"]["reused_clips"], 2)
        self.assertFalse(self.reads)
        self.change = None
        self.db.execute("DELETE FROM signatures WHERE path='b.mp4'")
        fresh = self.check()
        self.assertTrue(self.reads)
        self.assertTrue(fresh["pairs"])
        self.reads.clear()
        self.check(originals=True)
        self.assertEqual({name for name, *_ in self.reads}, {"a.mp4", "b.mp4"})

    def test_only_darwin_and_exact_opt_in_can_request_videotoolbox(self):
        for platform, value, expected in (
            ("darwin", None, "software"),
            ("darwin", "enabled", "software"),
            ("linux", "1", "software"),
            ("darwin", "1", "videotoolbox"),
        ):
            with self.subTest(platform=platform, value=value):
                with patch.object(sys, "platform", platform), patch.dict(os.environ):
                    if value is None:
                        os.environ.pop("PYVIDSORT_VIDEOTOOLBOX", None)
                    else:
                        os.environ["PYVIDSORT_VIDEOTOOLBOX"] = value
                    result = self.check()
                self.assertEqual(result["edit_checks"].get("decoder_request"), expected)

    def test_decoder_request_is_captured_once_for_all_slices(self):
        requests = []
        regular_decode = self.decode

        def decode(f, start, end, budget, **options):
            requests.append(options.get("decoder_request"))
            os.environ.pop("PYVIDSORT_VIDEOTOOLBOX", None)
            return regular_decode(f, start, end, budget)

        with (
            patch.object(sys, "platform", "darwin"),
            patch.dict(os.environ, PYVIDSORT_VIDEOTOOLBOX="1"),
            patch.object(self, "decode", side_effect=decode),
        ):
            result = self.check()
        self.assertEqual(result["edit_checks"].get("decoder_request"), "videotoolbox")
        self.assertEqual(requests, ["videotoolbox"] * 10)

    def test_adaptive_cache_cannot_reuse_another_decoder_request(self):
        with patch.object(sys, "platform", "darwin"), patch.dict(os.environ):
            os.environ.pop("PYVIDSORT_VIDEOTOOLBOX", None)
            self.assertEqual(self.check()["edit_checks"]["reused_clips"], 0)
            self.assertEqual(self.check()["edit_checks"]["reused_clips"], 2)
            os.environ["PYVIDSORT_VIDEOTOOLBOX"] = "1"
            self.assertEqual(self.check()["edit_checks"]["reused_clips"], 0)
            self.assertEqual(self.check()["edit_checks"]["reused_clips"], 2)
            os.environ.pop("PYVIDSORT_VIDEOTOOLBOX")
            self.assertEqual(self.check()["edit_checks"]["reused_clips"], 0)

    def test_software_fingerprint_retains_legacy_identity(self):
        self.assertEqual(
            adaptive_cache.key({}, [], decoder_request="software"),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )

    def test_failed_decode_and_budget_stop_cannot_reuse_or_promote(self):
        self.damaged.add("b.lrf")
        result = self.check()
        self.assertFalse(result["complete"])
        self.assertTrue(result["errors"])
        self.assertFalse(result["pairs"])
        self.assertEqual(result["weak_pairs"][0]["weak_reason"], "edit_check_incomplete")
        self.assertFalse(any(name.endswith(".mp4") for name, *_ in self.reads))
        self.damaged.clear()
        result = self.check(Budget(self.home, max_bytes=0))
        self.assertFalse(result["complete"])
        self.assertFalse(result["pairs"])
        self.assertEqual(result["edit_checks"]["reused_clips"], 0)
        self.assertTrue(self.check()["pairs"])

    def test_isolated_screen_hit_is_uncertain_and_not_extended(self):
        self.change = (7.1875, 7.25)
        result = self.check()
        self.assertFalse(result["pairs"])
        self.assertEqual(result["weak_pairs"][0]["edit_check"]["status"], "inconclusive")

    def test_durations_differing_by_a_grid_cell_are_uncertain(self):
        def probe(f, *args, **kwargs):
            f.seek(0)
            return {
                "streams": [],
                "duration": self.duration - (0.0625 if f.read().startswith(b"b") else 0),
            }

        with patch("pyvidsort.media.probe", side_effect=probe):
            result = self.check()
        self.assertFalse(result["pairs"])
        self.assertEqual(result["weak_pairs"][0]["edit_check"]["status"], "inconclusive")
        self.assertFalse(self.reads)
        self.assertEqual(result["edit_checks"]["sampled_seconds"], 0)
        warm = self.check(Budget(self.home, max_bytes=0))
        self.assertTrue(warm["complete"])
        self.assertEqual(warm["weak_pairs"], result["weak_pairs"])
        self.assertEqual(warm["edit_checks"]["checked_clips"], 0)
        self.assertEqual(warm["edit_checks"]["sources"], {})
        self.assertEqual(
            warm["weak_pairs"][0]["edit_check"]["reason_code"], "incompatible_timeline"
        )

    def test_unrelated_broken_preview_does_not_discard_a_located_edit(self):
        for ext in ("mp4", "lrf"):
            path = self.root / ("zz." + ext)
            path.write_text(path.name)
        self.rescan()
        self.change = (24.125, 24.25)
        self.damaged.add("zz.lrf")
        result = self.check()
        self.assertFalse(result["complete"])
        self.assertEqual(result["errors"][0]["path"], "zz.mp4")
        self.assertFalse(result["pairs"])
        states = {tuple(p["paths"]): p["edit_check"]["status"] for p in result["weak_pairs"]}
        self.assertEqual(
            states, {("a.mp4", "b.mp4"): "changed", ("z.mp4", "zz.mp4"): "inconclusive"}
        )
        self.assertEqual(result["edit_checks"]["checked_clips"], 2)
        self.assertEqual(sum(name == "z.lrf" for name, *_ in self.reads), 1)
        self.damaged.clear()
        self.assertFalse(self.check()["edit_checks"]["reused_clips"])

    def test_a_timing_mismatch_can_share_a_warm_result_with_a_checked_pair(self):
        for ext in ("mp4", "lrf"):
            path = self.root / ("zz." + ext)
            path.write_text(path.name)
        self.rescan()

        def probe(f, *args, **kwargs):
            f.seek(0)
            end = self.duration - (0.0625 if f.read().startswith(b"zz") else 0)
            return {"duration": end, "streams": [{"codec_type": "video", "duration": end}]}

        with patch("pyvidsort.media.probe", side_effect=probe):
            first = self.check()
        self.assertEqual(len(first["pairs"]), 1)
        self.assertEqual(len(first["weak_pairs"]), 1)
        self.assertEqual({p for p, *_ in self.reads}, {"a.lrf", "b.lrf"})
        warm = self.check(Budget(self.home, max_bytes=0))
        self.assertTrue(warm["complete"])
        self.assertEqual(warm["pairs"], first["pairs"])
        self.assertEqual(warm["weak_pairs"], first["weak_pairs"])
        self.assertEqual(warm["edit_checks"]["reused_clips"], 2)
        self.assertEqual(warm["edit_checks"]["candidate_clips"], 4)

    def test_change_after_decoding_invalidates_clean_evidence(self):
        def replace(message):
            if message.startswith("Screened through 65"):
                (self.root / "b.lrf").write_bytes(b"changed")

        result = self.check(progress=replace)
        self.assertFalse(result["complete"])
        self.assertFalse(result["pairs"])
        self.assertFalse(result["edit_checks"]["checked_clips"])

    def test_cache_corruption_or_excess_size_forces_a_new_pass(self):
        self.check()
        self.db.execute("UPDATE signatures SET features='{}' WHERE mode LIKE 'adaptive:%'")
        with patch("pyvidsort.adaptive_cache.MAX_BYTES", 10):
            self.assertEqual(self.check()["edit_checks"]["reused_clips"], 0)
        self.assertEqual(self.check()["edit_checks"]["reused_clips"], 0)

    def test_a_cancelled_alternate_selection_preserves_the_last_good_check(self):
        self.assertTrue(self.check()["complete"])
        # Prime only the alternate anchors so the media limit stops a new comparison.
        visual.similar(self.db, "cam", Budget(self.home), originals=True, aligned=True)
        stopped = self.check(Budget(self.home, max_bytes=0), originals=True)
        self.assertFalse(stopped["complete"])
        resumed = self.check(Budget(self.home, max_bytes=0))
        self.assertEqual(resumed["edit_checks"]["reused_clips"], 2)

    def test_no_candidates_no_second_pass(self):
        result = self.check(clips=["z.mp4"])
        self.assertEqual(result["edit_checks"]["candidate_clips"], 0)
        self.assertFalse(self.reads)

    def test_check_uses_the_aligned_decoder_version_without_an_extra_process(self):
        from pyvidsort import media

        media.tool.reset_mock()
        self.check()
        self.assertEqual(media.tool.call_count, 2)
        with patch.object(media, "tool", return_value="updated fd"):
            self.assertFalse(self.check()["edit_checks"]["reused_clips"])

    def test_many_changes_bound_both_lists_and_keep_the_last_insert(self):
        from pyvidsort.adaptive import Comparison, Slice

        # An hour of matching pictures with one short insert in each slice.
        duration = 3600
        comparison = Comparison(duration, duration)
        original = bytes([75]) * 64 * 256
        for start in range(0, duration, 16):
            altered = bytearray(original)
            altered[64 * 103 : 64 * 105] = bytes([125]) * 128
            comparison.compare(start, Slice(original, 16), Slice(altered, 16))
        report = comparison.report({"samples": 3, "matched": 3})
        self.assertEqual(report["status"], "changed")
        self.assertEqual(len(report["ranges"]), 8)
        self.assertEqual(report["omitted_ranges"], 225 - 8)
        self.assertEqual(report["ranges"][-1]["start"], duration - 16 + 103 / 16)
        self.assertEqual(len(report["windows"]), 8)
        self.assertGreater(report["omitted_windows"], 200)
        self.assertEqual(report["windows"][-1][1], duration)
