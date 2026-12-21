"""Synthetic audio evidence, cache identity and savings safeguards."""

import importlib.util
import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from pyvidsort.cli import main
from pyvidsort.resources import Budget

if importlib.util.find_spec("numpy") and importlib.util.find_spec("silero_vad_lite"):
    import numpy as np

    from pyvidsort import audio
else:
    audio = None


@unittest.skipUnless(audio, "Install the audio extra for voice and sound tests")
class AudioTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.budget = Budget(self.home)

    def classify(self, pcm, scores=None):
        detectors = [Mock() for channel in pcm.T]
        for detector in detectors:
            detector.process.return_value = 0
        if scores:
            detectors[-1].process.side_effect = scores
        return audio.classify(10, list(audio.measure(pcm, detectors, self.budget)))

    def test_speech_on_second_channel_and_brief_uncertainty(self):
        pcm = np.zeros((audio.BLOCK * 3, 2), dtype=np.float32)
        regions = self.classify(pcm, [0.0] * 15 + [0.58] * 3 + [0.0] * 12 + [0.3] * 15)
        self.assertEqual([x["kind"] for x in regions], ["silence", "speech", "sound"])
        self.assertEqual(regions[1]["start"], 10.48)
        self.assertEqual(regions[1]["end"], 10.96)
        self.assertEqual(regions[2]["cue"], "possible voice")

    def test_faint_opposite_phase_tone_and_transient(self):
        t = np.arange(audio.BLOCK) / audio.RATE
        signal = (0.001 * np.sin(2 * np.pi * 4000 * t)).astype(np.float32)
        pcm = np.column_stack((signal, -signal))
        (tone,) = self.classify(pcm)
        self.assertLess(tone["max_rms_dbfs"], -50)
        self.assertEqual(tone["cue"], "tone")
        pcm[:] = 0
        pcm[100:120, 0] = 0.009
        (click,) = self.classify(pcm)
        self.assertEqual(click["kind"], "sound")
        self.assertEqual(click["cue"], "transient")

    def test_steady_background_and_silent_tail(self):
        pcm = (
            np.random.default_rng(11)
            .normal(0, 0.006, (audio.BLOCK * 6 + 432, 1))
            .astype(np.float32)
        )
        pcm[audio.BLOCK * 6 :] = 0
        ambient, quiet = self.classify(pcm)
        self.assertEqual(ambient["kind"], "ambience")
        self.assertEqual(quiet["kind"], "silence")
        self.assertEqual(quiet["end"], 12.889)

    def test_handles_and_protected_intervals(self):
        item = {
            "interval": [10, 30],
            "protected": False,
            "potential_bytes": 0,
            "potential_seconds": 0,
        }
        regions = [
            {"kind": k, "start": a, "end": b}
            for k, a, b in [
                ("silence", 10, 16),
                ("speech", 16, 17),
                ("silence", 17, 19),
                ("sound", 19, 20),
                ("silence", 20, 30),
            ]
        ]
        protected = {**item, "protected": True}
        audio.apply_evidence(item, regions, 1000)
        audio.apply_evidence(protected, regions, 1000)
        self.assertEqual(item["quiet_ranges"], [[13, 15.5], [20.5, 27]])
        self.assertEqual(item["potential_bytes"], 9000)
        self.assertEqual(protected["quiet_ranges"], [])
        self.assertEqual(protected["potential_bytes"], 0)

    def test_missing_and_discontinuous_samples(self):
        for pts, samples in [(0, 63), (10, 64)]:
            proc = Mock(
                stdout=b"\0" * 128,
                stderr=f"Parsed_ashowinfo n:0 pts:{pts} pts_time:0 channels:1 rate:48000 nb_samples:{samples}".encode(),
            )
            with (
                patch("pyvidsort.audio.subprocess.run", return_value=proc),
                self.assertRaises(OSError),
            ):
                audio.decode(Mock(), 0, 64, 1, self.budget)

    def cli(self, *args, code=0, output="--json"):
        out = io.StringIO()
        with redirect_stderr(io.StringIO()), redirect_stdout(out):
            rc = main(
                [
                    *args,
                    "--volume",
                    "private",
                    "--work-dir",
                    str(self.home / "db"),
                    *([output] if output else []),
                ]
            )
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue()) if output else out.getvalue()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_original_tone_muted_preview_cache_and_limits(self):
        folder = self.home / "input"
        folder.mkdir()
        master = folder / "shot.mp4"
        preview = folder / "shot.lrf"
        # A fixed frame with a short tone. Its same-duration preview is deliberately silent.
        for target, sound in [
            (master, "sine=frequency=3000:sample_rate=48000:duration=27"),
            (preview, "anullsrc=r=48000:cl=mono:d=27"),
        ]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "lavfi",
                    "-i",
                    "smptebars=size=320x180:rate=1:duration=27",
                    "-f",
                    "lavfi",
                    "-i",
                    sound,
                    "-af",
                    r"volume=0:enable=not(between(t\,5\,9))",
                    "-threads",
                    "1",
                    "-g",
                    "1",
                    "-c:v",
                    "mpeg4",
                    "-c:a",
                    "aac",
                    "-f",
                    "mp4",
                    target,
                ],
                check=True,
            )
        before = {p: p.read_bytes() for p in folder.iterdir()}
        self.cli("scan", str(folder), "--profile", "light")
        base = self.cli("redundancy")
        self.assertGreater(base["holds_bytes"], 0)
        args = ["redundancy", "--audio"]
        stopped = self.cli(*args, "--max-bytes", "0", code=1)
        self.assertEqual(stopped["holds_bytes"], 0)
        self.assertNotIn("trim_range", stopped["holds"][0])
        self.assertEqual(stopped["audio_summary"]["states"], {"unknown": 1})
        result = self.cli(*args)
        self.assertEqual(result["sources"], {"lrf": 1})
        (hold,) = result["holds"]
        self.assertTrue(
            any(
                r.get("cue") == "tone" and r["start"] <= 7 < r["end"] for r in hold["audio_regions"]
            )
        )
        self.assertGreater(result["holds_bytes"], 0)
        self.assertLess(result["holds_bytes"], base["holds_bytes"])
        self.assertTrue(all(a > 9 or b < 5 for a, b in hold["quiet_ranges"]))
        self.assertEqual(result["visual_holds_bytes"], base["holds_bytes"])
        self.assertEqual(hold["audio_regions"][-1]["end"], 26)
        warm = self.cli(*args, "--max-bytes", "0", output="--redact")
        self.assertEqual(warm["audio_summary"]["reused"], 1)
        self.assertNotIn("shot", json.dumps(warm))
        self.assertNotIn("private", json.dumps(warm))
        self.assertIn("Original audio", self.cli(*args, output=None))
        self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, before)
        master.write_bytes(preview.read_bytes())
        self.assertFalse(self.cli(*args, code=1)["holds"])
        self.cli("scan", str(folder), "--profile", "light")
        changed = self.cli(*args)
        self.assertEqual(changed["audio_summary"]["reused"], 0)
        self.assertEqual(changed["holds_bytes"], int((master.stat().st_size / 27) * 20))

    def test_absent_or_unchecked_track_does_not_imply_silence(self):
        db = Mock()
        row = {"metadata": json.dumps({"streams": [{"codec_type": "audio", "channels": 2}] * 2})}
        db.execute.return_value.fetchone.return_value = row
        result = {
            "holds_bytes": 400,
            "holds_seconds": 4,
            "errors": [],
            "complete": True,
            "holds": [{"path": str(i), "audio": bool(i), "trim_range": [3, 7]} for i in range(2)],
        }
        with patch("pyvidsort.audio.catalog.online", return_value=True):
            audio.review(db, "name", result, self.budget)
        self.assertEqual(result["holds_bytes"], 0)
        self.assertFalse(result["complete"])
        self.assertEqual(result["audio_summary"]["states"], {"no_track": 1, "unknown": 1})
