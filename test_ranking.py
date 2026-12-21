"""Ranking arithmetic, evidence conflicts and a synthetic single-pass scan."""

import importlib.util
import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from pyvidsort.cli import main, parser, run

if importlib.util.find_spec("numpy") and importlib.util.find_spec("silero_vad_lite"):
    from pyvidsort import ranking
else:
    ranking = None


def hold(path, sound="ambience", size=1 << 29):
    return {
        "kind": "hold",
        "path": path,
        "source": "lrf",
        "interval": [10, 30],
        "protected": False,
        "adjacent_agreement": 0.98,
        "audio": True,
        "audio_state": "analyzed",
        "audio_regions": [{"kind": sound, "start": 10, "end": 30}],
        "potential_bytes": 0,
        "potential_seconds": 0,
        "visual_bytes": size,
    }


@unittest.skipUnless(ranking, "Install the audio extra to test ranking")
class RankingTests(unittest.TestCase):
    def test_score_reasons_and_sort_ties(self):
        quiet = hold("quiet", "silence")
        quiet.update(quiet_ranges=[[13, 27]], potential_bytes=14000, potential_seconds=14)
        tone = hold("tone", "sound")
        tone["audio_regions"][0]["cue"] = "tone"
        speech = hold("speech", "speech", size=3 << 30)
        result = ranking.finish({"excluded": []}, [speech, hold("z"), tone, quiet, hold("a")])
        self.assertEqual(
            [x["path"] for x in result["queue"]], ["quiet", "a", "z", "tone", "speech"]
        )
        self.assertEqual([x["score"] for x in result["queue"]], [74, 56, 56, 36, 24])
        self.assertEqual(result["potential_bytes"], 14000)
        self.assertEqual(result["actions"], {"listen": 4, "quiet": 1})
        self.assertIn("tone", " ".join(result["queue"][3]["reasons"]))
        self.assertEqual(result["queue"][-1]["components"]["speech"], -25)

    def test_missing_evidence_and_trackless_versions(self):
        missing = {
            **hold("missing"),
            "audio_state": "no_track",
            "audio": False,
            "audio_regions": [],
        }
        version = {**missing, "kind": "repeat", "reference": {"audio": False}, "agreement": 0.97}
        unknown = {**hold("unknown"), "audio_state": "unknown"}
        ordinary = {
            **hold("matched"),
            "kind": "repeat",
            "reference": {"audio": True},
            "agreement": 0.97,
        }
        result = ranking.finish({"excluded": []}, [missing, version, unknown, ordinary])
        self.assertEqual(result["ranked"], 2)
        self.assertEqual(result["version_bytes"], 1 << 29)
        self.assertEqual(result["potential_bytes"], 0)
        self.assertEqual(len(result["excluded"]), 2)
        self.assertTrue(all(x["action"] == "compare" for x in result["queue"]))

    def test_quality_cannot_double_count_references_or_holds(self):
        reference = {**hold("master"), "interval": [0, 10]}
        review = {**hold("export"), "interval": [2, 12]}
        result = {
            "matches": [
                {
                    "reference": reference,
                    "review": review,
                    "agreement": 0.95,
                    "potential_bytes": 0,
                    "excluded_reason": "audio only on review side",
                }
            ],
            "holds": [hold("stationary"), {**hold("locked"), "protected": True}],
            "excluded": [],
        }

        def record(name):
            return {
                **hold(name),
                "segments": [
                    {
                        "state": "review",
                        "score": 18,
                        "flags": ["possible blur"],
                        "potential_bytes": 4000,
                        "start": 7,
                        "end": 13,
                    }
                ],
            }

        rows = ranking.select(
            [record(n) for n in ("master", "export", "stationary", "other")], result
        )
        self.assertEqual([x["path"] for x in rows], ["stationary", "other"])
        self.assertEqual(len(result["excluded"]), 5)
        self.assertAlmostEqual(rows[0]["defect_fraction"], 3 / 20 * 0.82)
        self.assertGreater(
            ranking.score(rows[0])["components"]["visual"],
            ranking.score(hold("plain"))["components"]["visual"],
        )
        self.assertEqual(rows[-1]["kind"], "quality")
        self.assertEqual(rows[-1]["quality_score"], 18)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_rank_uses_original_sound_and_shared_visual_cache(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "media"
            folder.mkdir()
            for name, sound in [
                ("silent", "anullsrc=r=48000:cl=mono:d=15"),
                ("audible", "sine=frequency=2400:sample_rate=48000:duration=15"),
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
                        "smptebars=size=320x180:rate=1:duration=15",
                        "-f",
                        "lavfi",
                        "-i",
                        sound,
                        "-threads",
                        "1",
                        "-g",
                        "1",
                        "-c:v",
                        "mpeg4",
                        "-c:a",
                        "aac",
                        folder / f"{name}.mp4",
                    ],
                    check=True,
                )
            for name in ("audible", "silent"):
                shutil.copyfile(folder / "silent.mp4", folder / f"{name}.lrf")
            before = {p: p.read_bytes() for p in folder.iterdir()}

            def cli(*args, output="--json", code=0):
                buf = io.StringIO()
                with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                    rc = main(
                        [
                            *args,
                            "--work-dir",
                            str(Path(tmp) / "work"),
                            "--volume",
                            "Secret",
                            *([output] if output else []),
                        ]
                    )
                self.assertEqual(rc, code, buf.getvalue()[:800])
                return json.loads(buf.getvalue()) if output else buf.getvalue()

            cli("scan", str(folder), "--profile", "light")
            self.assertEqual(cli("rank", "--max-seconds", "0", code=1)["ranked"], 0)
            fresh = cli("rank")
            self.assertEqual(fresh["sources"], {"lrf": 2})
            self.assertEqual(fresh["metrics"]["sampled_frames"], 30)
            first, second = fresh["queue"]
            self.assertEqual(first["path"], "silent.mp4")
            self.assertEqual(first["quiet_ranges"], [[3, 11]])
            self.assertEqual(second["action"], "listen")
            self.assertGreater(first["score"], second["score"])
            self.assertEqual(second["potential_bytes"], 0)
            self.assertEqual(cli("rank", "--max-bytes", "0")["queue"], fresh["queue"])
            self.assertEqual(cli("plan")["files"], 0)
            review = run(
                parser().parse_args(
                    ["web", "--volume", "Secret", "--work-dir", str(Path(tmp) / "work")]
                )
            )
            review.mark(
                {"key": next(iter(review.items)), "choice": "trim", "trim": [3, 11], "revision": 0}
            )
            preview = cli("plan", "--max-bytes", "0")
            self.assertEqual(preview["recordings"][0]["cuts"], [[3, 11]])
            self.assertEqual(preview["immediate_bytes"], 0)
            self.assertNotIn("ticket", json.dumps(preview))
            aggregate = cli("plan", output="--redact")
            self.assertEqual(aggregate["files"], 1)
            self.assertNotIn("Secret", json.dumps(aggregate))
            self.assertNotIn(".mp4", json.dumps(aggregate))
            self.assertIn("0 freed now", cli("plan", output=None))
            self.assertEqual(cli("quality", "--segments", "--max-bytes", "0")["reused"], 2)
            self.assertEqual(
                cli("redundancy", "--audio", "--max-bytes", "0")["audio_summary"]["reused"], 2
            )
            self.assertEqual(
                cli("rank", "--originals", "--clip", "audible.mp4")["sources"], {"original": 1}
            )
            aggregate = cli("rank", output="--redact")
            self.assertNotIn("Secret", json.dumps(aggregate))
            self.assertNotIn(".mp4", json.dumps(aggregate))
            self.assertEqual(aggregate["ranked"], 2)
            self.assertNotIn("#2 ", cli("rank", "--limit", "1", output=None))
            self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, before)
            (folder / "silent.mp4").write_bytes(b"changed")
            invalid = cli("rank", code=1)
            self.assertEqual(invalid["potential_bytes"], 0)
