import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import catalog, cli, media, visual


class EditCheckCliTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / "media"
        self.root.mkdir()
        (self.root / "first.mp4").write_bytes(b"first")
        (self.root / "second.mp4").write_bytes(b"second")
        self.work = base / "work"
        self.job = base / "job.json"
        self.target = ["duplicates", "--volume", "Test"]
        self.report = {
            "aligned": True,
            "comparison_version": visual.COMPARISON_VERSION,
            "eligible": 4,
            "insufficient": [],
            "skipped": [],
            "reused": 0,
            "sources": {"lrf": 4},
            "fallbacks": {},
            "preview_review_bytes": 0,
            "pairs": [],
            "weak_pairs": [
                {
                    "paths": ["first.mp4", "second.mp4"],
                    "weak_reason": "visual_edit",
                    "edit_check": {
                        "status": "changed",
                        "ranges": [{"start": 4.25, "end": 4.75}],
                        "windows": [[0, 2], [4, 6], [8, 12]],
                    },
                },
                {
                    "paths": ["first.mp4", "missing.mp4"],
                    "weak_reason": "edit_check_incomplete",
                    "edit_check": {"status": "inconclusive", "ranges": [], "reason": "short read"},
                },
                {
                    "paths": ["first.mp4", "separate.mp4"],
                    "weak_reason": "little_motion_overlap",
                    "change_evidence": [],
                    "uncertainty": "These may be separate takes.",
                },
            ],
            "edit_checks": {
                "candidate_clips": 5,
                "checked_clips": 4,
                "reused_clips": 1,
                "sources": {"lrf": 4},
                "changed_pairs": 1,
                "inconclusive_pairs": 1,
                "rate_hz": 16,
                "sampled_seconds": 26.5,
            },
        }

    def invoke(self, *args, code=0):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            status = cli.main([*map(str, args), "--work-dir", str(self.work)])
        self.assertEqual(status, code, output.getvalue() + errors.getvalue())
        return output.getvalue()

    def test_requires_similar(self):
        output = self.invoke(*self.target, "--exact", "--check-edits", "--json", code=2)
        self.assertIn("--check-edits requires --similar", json.loads(output)["errors"][0]["error"])
        self.assertFalse(self.work.exists())

    def test_generated_lrf_edit_is_located_and_warm_results_need_no_reads(self):
        if (
            not shutil.which("ffprobe")
            or "fd" not in media.tool("ffmpeg", "-hide_banner", "-protocols").split()
        ):
            self.skipTest("FFmpeg and ffprobe with fd support required")
        for name, change in (("first", None), ("second", 141), ("middle", 64)):
            master = self.root / (name + ".mp4")
            preview = master.with_suffix(".LRF")
            graph = "testsrc2=size=192x108:rate=24:duration=6"
            if change is not None:
                graph += f",drawbox=color=white:t=fill:enable='between(n,{change},{change + 2})'"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    graph,
                    "-threads",
                    "1",
                    "-g",
                    "24",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "12",
                    str(master),
                ],
                check=True,
            )
            shutil.copyfile(master, preview)
        before = {p: catalog.stamp(p.stat()) for p in self.root.iterdir()}
        self.invoke("scan", self.root, "--volume", "Test", "--profile", "light", "--json")
        command = [*self.target, "--similar", "--json"]
        old = json.loads(self.invoke(*command, "--aligned"))
        self.assertEqual(len(old["pairs"]), 3)
        checked = json.loads(self.invoke(*command, "--check-edits"))
        self.assertEqual(checked["pairs"], [])
        self.assertEqual(checked["edit_checks"]["sources"], {"lrf": 3})
        self.assertEqual(checked["edit_checks"]["changed_pairs"], 3)
        for pair in checked["weak_pairs"]:
            ranges = pair["edit_check"]["ranges"]
            self.assertEqual(any(r["end"] == 6 for r in ranges), "second.mp4" in pair["paths"])
            self.assertEqual(
                any(r["start"] <= 2.72 < r["end"] for r in ranges), "middle.mp4" in pair["paths"]
            )
        warm = json.loads(self.invoke(*command, "--check-edits", "--max-bytes", "0"))
        self.assertEqual(warm["weak_pairs"], checked["weak_pairs"])
        self.assertEqual(warm["metrics"]["sampled_frames"], 0)
        self.assertEqual(warm["edit_checks"]["reused_clips"], 3)
        self.assertEqual(before, {p: catalog.stamp(p.stat()) for p in self.root.iterdir()})

    def test_opt_in_passes_existing_controls_and_implies_aligned(self):
        def fake_similarity(db, volume, budget, **options):
            self.assertEqual(volume, "Test")
            self.assertEqual(budget.max_bytes, 1024)
            self.assertTrue(options["aligned"])
            self.assertTrue(options["originals"])
            self.assertTrue(options["force"])
            self.assertTrue(options["check_edits"])
            self.assertEqual(options["clips"], ["first.mp4", "second.mp4"])
            return dict(self.report)

        with patch.object(cli, "similar", side_effect=fake_similarity):
            for aligned in ([], ["--aligned"]):
                with self.subTest(aligned=aligned):
                    output = self.invoke(
                        *self.target,
                        "--similar",
                        "--check-edits",
                        *aligned,
                        "--originals",
                        "--force",
                        "--clip",
                        "first.mp4",
                        "--clip",
                        "second.mp4",
                        "--max-bytes",
                        "1024",
                        "--json",
                    )
                    self.assertEqual(json.loads(output)["weak_pairs"], self.report["weak_pairs"])

    def test_plain_text_distinguishes_edit_results_from_weak_resemblance(self):
        report = {
            **self.report,
            "edit_checks": {
                **self.report["edit_checks"],
                "fallbacks": {"fallback.mp4": "preview too short"},
            },
        }
        with patch.object(cli, "similar", return_value=report):
            output = self.invoke(*self.target, "--similar", "--check-edits")
        self.assertIn("Possible visual edit", output)
        self.assertIn("4.25–4.75s", output)
        self.assertIn("Edit check inconclusive", output)
        self.assertIn("short read", output)
        self.assertIn("Weak resemblance", output)
        self.assertIn("16", output)
        self.assertIn("gaps", output)
        self.assertIn("4 of 5", output)
        self.assertIn("26.50 seconds", output)
        self.assertIn("0.00–2.00s, 4.00–6.00s, 8.00–12.00s", output)
        self.assertIn("preview too short", output)

    def test_redaction_only_includes_aggregate_edit_evidence(self):
        report = {
            **self.report,
            "edit_checks": {
                **self.report["edit_checks"],
                "paths": ["private.mp4"],
                "sources": {"lrf": 4, "private.mp4": 1},
                "fallbacks": {"private.mp4": "private reason"},
            },
        }
        with patch.object(cli, "similar", return_value=report):
            output = self.invoke(*self.target, "--similar", "--check-edits", "--redact")
        result = json.loads(output)
        self.assertEqual(result["weak_pairs_count"], 3)
        self.assertEqual(
            result["edit_checks"],
            {**self.report["edit_checks"], "fallbacks_count": 1},
        )
        self.assertNotIn(".mp4", output)

    def test_batch_requires_probe_profile_and_invalidates_old_checkpoints(self):
        spec = {
            "schema": 1,
            "stages": ["scan", "check-edits"],
            "roots": [{"name": "Test", "path": "media"}],
        }
        command = ["batch", "run", self.job, "--json"]
        self.job.write_text(json.dumps(spec))
        rejected = self.invoke(*command, code=2)
        self.assertIn("Use light or deep inventory for the check-edits stage", rejected)
        self.assertFalse(self.work.exists())

        spec["roots"][0]["profile"] = "light"
        self.job.write_text(json.dumps(spec))

        def fake_similarity(db, volume, budget, **options):
            self.assertTrue(options["check_edits"])
            return {**self.report, "comparison_version": visual.COMPARISON_VERSION}

        with (
            patch("pyvidsort.media.tool", return_value="version fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []}),
            patch.object(catalog, "coarse_stamp", return_value=False),
            patch.object(cli, "similar", side_effect=fake_similarity),
        ):
            first = json.loads(self.invoke(*command))["stages"][1]
            self.assertEqual(first["state"], "ok")
            self.assertEqual(first["report"]["edit_checks"]["checked_clips"], 4)
            resumed = json.loads(self.invoke(*command, "--resume"))["stages"][1]
            self.assertTrue(resumed["resumed"])

            with patch.object(visual, "COMPARISON_VERSION", visual.COMPARISON_VERSION + 1):
                refreshed = json.loads(self.invoke(*command, "--resume"))["stages"][1]
                self.assertEqual(refreshed["attempts"], 1)
                self.assertNotEqual(
                    first["report"]["comparison_version"], refreshed["report"]["comparison_version"]
                )
            safe = self.invoke("batch", "run", self.job, "--resume", "--redact")
            self.assertNotIn("Test", safe)
            self.assertNotIn(".mp4", safe)
