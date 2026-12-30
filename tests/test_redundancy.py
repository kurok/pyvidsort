"""Content repetition, evidence boundaries and private CLI reports."""

import importlib.util
import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort.cli import main
from pyvidsort.resources import Budget

if importlib.util.find_spec("numpy"):
    import numpy as np

    from pyvidsort import redundancy
else:
    redundancy = None


def frames(count):
    # High-contrast changing patterns survive rescaling and video compression.
    grid = np.random.default_rng(42).integers(12, 205, (count, 12, 16), dtype=np.uint8)
    return grid.repeat(15, axis=1).repeat(20, axis=2)


def clip(name, codes, **options):
    return {
        "path": name,
        "source": "lrf",
        "protected": False,
        "audio": False,
        "frames": list(enumerate(codes)),
        "size": 1000 * len(codes),
        "duration": len(codes),
        **options,
    }


@unittest.skipUnless(redundancy, "Install the quality extra to test redundancy")
class RedundancyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.codes = [redundancy.fingerprint(frame) for frame in frames(16)]

    def summarize(self, *records):
        return redundancy.summarize(records, {"warnings": [], "complete": True}, Budget(self.home))

    def test_keep_blocks_estimates_when_reusing_observations(self):
        from pyvidsort import visual

        root = self.home / "input"
        root.mkdir()
        (root / "loop.mp4").write_bytes(b"synthetic")
        self.cli("scan", str(root))
        (item,) = self.cli("find")["items"]
        args = ["decide", item["id"], "--keep", "--work-dir", str(self.home / "work")]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 0)

        def records(*args, **options):
            return [clip("loop.mp4", self.codes * 2)], {"warnings": [], "complete": True}

        with patch.object(visual, "collect_features", records):
            report = self.cli("redundancy")
        self.assertEqual(report["matches_bytes"], 0)
        self.assertEqual(report["matches_seconds"], 0)
        self.assertTrue(report["matches"][0]["review"]["protected"])

    def test_shifted_excerpt_preserves_high_bitrate_source(self):
        graded = [redundancy.fingerprint(f + 25) for f in frames(16)[3:13]]
        result = self.summarize(clip("export", graded), clip("master", self.codes, size=50000))
        self.assertEqual(len(result["matches"]), 1)
        match = result["matches"][0]
        self.assertEqual(match["reference"]["interval"], [3, 12])
        self.assertEqual(match["review"]["interval"], [0, 9])
        self.assertEqual(match["agreement"], 1)
        self.assertEqual(match["trim_range"], [0.5, 8.5])
        self.assertEqual(result["matches_bytes"], 8000)
        self.assertEqual(result["unmatched"]["master"], [[0, 3], [12, 16]])
        self.assertFalse(match["audio_verified"])

    def test_inserted_shot_separates_two_unique_runs(self):
        export = self.codes[:8] + [None] * 3 + self.codes[8:]
        result = self.summarize(clip("long", self.codes, protected=True), clip("edit", export))
        self.assertEqual(len(result["matches"]), 2)
        self.assertEqual(result["unmatched"]["edit"], [[7, 11], [18, 19]])
        self.assertEqual(result["matches_seconds"], 12)

    def test_repeat_inside_one_clip_and_no_double_count(self):
        result = self.summarize(clip("loop", self.codes * 2))
        (first,) = result["matches"]
        self.assertEqual(first["reference"]["interval"], [0, 15])
        self.assertEqual(first["review"]["interval"], [16, 31])
        self.assertEqual(result["matches_seconds"], 14)
        result = self.summarize(*(clip(name, self.codes) for name in ("a", "b", "c")))
        self.assertEqual(result["matches_bytes"], 14000)
        self.assertEqual(len(result["matches"]), 1)

    def test_no_estimate_for_protected_target_or_audio_only_in_export(self):
        for field, reason in [("audio", "audio only on review side"), ("protected", "protected")]:
            result = self.summarize(
                clip("a", self.codes, protected=True), clip("b", self.codes, **{field: True})
            )
            (match,) = result["matches"]
            self.assertEqual(match["excluded_reason"], reason)
            self.assertNotIn("trim_range", match)
            self.assertEqual(result["matches_bytes"], 0)

    def test_hold_and_flat_frames_never_imply_replay(self):
        blank = redundancy.fingerprint(np.full((180, 320), 15, dtype=np.uint8))
        self.assertIsNone(blank)
        static = [self.codes[0]] * 16
        result = self.summarize(
            clip("a", static), clip("b", static, protected=True), clip("dark", [blank] * 18)
        )
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["insufficient"], ["dark"])
        self.assertEqual(result["holds"][0]["trim_range"], [3, 12])
        self.assertEqual(result["holds_bytes"], 9000)
        self.assertEqual(len(result["holds"]), 2)

    def test_missing_observations_and_disordered_samples(self):
        for codes in (
            self.codes[:6],
            self.codes[::-1],
            self.codes[:5] + [None] * 6 + self.codes[11:],
        ):
            result = self.summarize(clip("source", self.codes), clip("partial", codes))
            self.assertFalse(result["matches"])

    def test_weak_offset_evidence_and_candidate_cap(self):
        # Even with a candidate offset, identical static layouts lack temporal evidence.
        with patch.object(redundancy, "candidates", return_value=[(1, [(0, 0)], 3, 25)]):
            static = [self.codes[0]] * 10
            result = self.summarize(clip("a", static), clip("b", static))
        self.assertFalse(result["matches"])
        self.assertEqual(result["dropped_offsets"], 3)
        self.assertFalse(result["complete"])
        self.assertTrue(result["warnings"])

    def cli(self, *args, output="--json", code=0):
        text = io.StringIO()
        with redirect_stdout(text), redirect_stderr(io.StringIO()):
            status = main(
                [
                    *args,
                    "--volume",
                    "private",
                    "--work-dir",
                    str(self.home / "work"),
                    *([output] if output else []),
                ]
            )
        self.assertEqual(status, code, text.getvalue())
        return json.loads(text.getvalue()) if output else text.getvalue()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_preview_and_original_reencode(self):
        root = self.home / "input"
        root.mkdir()
        source = root / "master.mp4"
        proxy = root / "master.lrf"
        export = root / "alternate.mp4"

        def encode(path, data, width):
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-s",
                    "320x180",
                    "-r",
                    "1",
                    "-i",
                    "pipe:0",
                    "-vf",
                    f"scale={width}:-2",
                    "-c:v",
                    "mpeg4",
                    "-threads",
                    "1",
                    "-g",
                    "1",
                    path,
                ],
                input=data.tobytes(),
                check=True,
            )

        data = frames(16)
        encode(source, data, 320)
        encode(export, data[3:13] + 25, 240)
        shutil.copyfile(source, proxy)
        before = {p: p.read_bytes() for p in root.iterdir()}
        self.cli("scan", str(root), "--profile", "light")
        first = self.cli("redundancy")
        self.assertEqual(first["sources"], {"lrf": 1, "original": 1})
        self.assertEqual(first["matches"][0]["reference"]["interval"], [3, 12])
        self.assertIn("1 repeated sequence · ", self.cli("redundancy", output=None))
        warm = self.cli("redundancy", "--max-bytes", "0", output="--redact")
        self.assertEqual(warm["matches_count"], 1)
        self.assertEqual(warm["reused"], 2)
        self.assertEqual(warm["metrics"]["sampled_frames"], 0)
        for secret in ("master", "alternate", "private"):
            self.assertNotIn(secret, json.dumps(warm))
        self.assertFalse(self.cli("redundancy", "--force", "--max-bytes", "0", code=1)["complete"])
        self.assertEqual(self.cli("redundancy", "--max-seconds", "0", code=1)["matches_bytes"], 0)
        original = self.cli("redundancy", "--originals")
        self.assertEqual(original["sources"], {"original": 2})
        self.assertEqual(original["reused"], 0)
        self.assertEqual(self.cli("redundancy", "--clip", source.name)["matches"], [])
        self.assertEqual({p: p.read_bytes() for p in root.iterdir()}, before)
        proxy.write_bytes(b"changed")
        fallback = self.cli("redundancy")
        self.assertIn(source.name, fallback["fallbacks"])
        self.assertEqual(fallback["sources"], {"original": 2})
        source.write_bytes(b"replaced")
        self.assertFalse(self.cli("redundancy", code=1)["matches"])
