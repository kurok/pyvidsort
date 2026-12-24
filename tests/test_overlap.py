"""Pair-specific uncertainty and original audio tests on disposable media."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort.cli import main
from pyvidsort.resources import TIME_REACHED, Budget, BudgetReached
from tests.test_redundancy import clip, frames, redundancy

if redundancy:
    import numpy as np

    from pyvidsort import overlap


@unittest.skipUnless(redundancy, "Requires quality extra")
class OverlapTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.data = frames(120)
        self.codes = [redundancy.fingerprint(f) for f in self.data]

    def compare(self, a, b):
        records = [clip("A", a), clip("B", b)]
        result = {"warnings": []}
        pairs = overlap.intervals(records, result, Budget(self.base))
        return pairs, overlap.describe(records, pairs)

    def test_shared_intro_and_short_excerpt(self):
        c = self.codes
        pairs, gaps = self.compare(c[:20], c[:9] + c[30:48])
        self.assertEqual(pairs[0]["confidence"], "inconclusive")
        self.assertIn("intro", pairs[0]["caution"])
        self.assertEqual(gaps, {"a": [[8, 20]], "b": [[8, 27]]})
        pairs, gaps = self.compare(c, c[73:83])
        self.assertEqual(pairs[0]["offset"], -73)
        self.assertEqual(pairs[0]["confidence"], "inconclusive")
        self.assertEqual(gaps["a"], [[0, 73], [82, 120]])
        pairs, gaps = self.compare(c[:20], c[:6])
        self.assertEqual(pairs, [])
        self.assertEqual(gaps["a"], [[0, 20]])

    def test_slate_and_insert(self):
        c = self.codes
        self.assertEqual(self.compare([c[1]] * 12, [c[1]] * 12)[0], [])
        pairs, gaps = self.compare(c[:20], c[:10] + c[70:74] + c[10:20])
        self.assertEqual([p["offset"] for p in pairs], [0, 4])
        self.assertTrue(all(p["confidence"] == "inconclusive" for p in pairs))
        self.assertIn([9, 14], gaps["b"])

    def test_repeated_slate_competing_offsets(self):
        c = self.codes
        pairs, _ = self.compare(c[:10] * 2, c[:10])
        self.assertTrue(pairs[0]["ambiguous_offset"])
        self.assertEqual(pairs[0]["confidence"], "inconclusive")

    def test_default_limits_are_local_to_compare(self):
        from pyvidsort.cli import parser

        scan = parser().parse_args(["scan", "folder"])
        self.assertIsNone(scan.max_bytes)
        self.assertIsNone(scan.max_seconds)

    def test_prefer_sound_over_bitrate(self):
        a = clip("sound", self.codes[:12], audio=True)
        b = clip("silent", self.codes[:12], size=200000)
        result = redundancy.summarize([a, b], {"warnings": []}, Budget(self.base))
        self.assertEqual(result["matches"][0]["reference"]["path"], "sound")

    def invoke(self, *args, code=0, output="--json"):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            result = main(
                [*args, "--volume", "Test", "--work-dir", str(self.base / "work"), output]
            )
        self.assertEqual(result, code, buf.getvalue())
        return json.loads(buf.getvalue())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_order_boundaries_audio_and_unchanged_media(self):
        src = self.base / "input"
        src.mkdir()
        for name, data, hz in [("wide", self.data[:16], 440), ("edit", self.data[3:13], 880)]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-s",
                    "320x180",
                    "-r",
                    "10",
                    "-i",
                    "pipe:0",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={hz}:duration={len(data)}",
                    "-threads",
                    "1",
                    "-c:v",
                    "mpeg4",
                    "-g",
                    "5",
                    "-c:a",
                    "aac",
                    src / (name + ".mp4"),
                ],
                input=np.repeat(data, 10, axis=0).tobytes(),
                check=True,
            )
        shutil.copyfile(src / "wide.mp4", src / "wide.lrf")
        before = {f: f.read_bytes() for f in src.iterdir()}
        self.invoke("scan", str(src), "--profile", "light")
        command = ["compare", "wide.mp4", "edit.mp4", "--overlap"]
        result = self.invoke(*command)
        self.assertEqual(result["sources"], {"lrf": 1, "original": 1})
        self.assertEqual(result["conclusion"], "approximate visual overlap")
        (p,) = result["matches"]
        self.assertEqual(p["offset"], -3)
        self.assertEqual(p["audio"], "unchecked")
        self.assertNotIn("trim_range", p)
        self.assertNotIn("potential_bytes", result)
        self.assertGreater(p["refined_samples"], 0)
        for key, start in [("a", 3), ("b", 0)]:
            self.assertAlmostEqual(p[key][0], start)
            self.assertLessEqual(abs(p[key][1] - start - 10), 0.11)
        reverse = self.invoke("compare", "edit.mp4", "wide.mp4", "--overlap")
        self.assertEqual(reverse["matches"][0]["offset"], 3)
        redacted = self.invoke(*command, output="--redact")
        self.assertEqual(redacted["matches_count"], 1)
        self.assertNotIn("wide", json.dumps(redacted))
        if importlib.util.find_spec("silero_vad_lite"):
            result = self.invoke(*command, "--audio")
            if shutil.which("ffplay"):
                with patch.dict("os.environ", SDL_AUDIODRIVER="dummy", SDL_VIDEODRIVER="dummy"):
                    played = self.invoke(*command, "--audition")
                self.assertEqual(played["matches"], result["matches"])
            self.assertEqual(result["matches"][0]["audio"], "possible soundtrack conflict")
        limited = self.invoke(*command, "--max-bytes", "0", code=1)
        self.assertFalse(limited["complete"])
        self.assertFalse(limited["matches"])
        self.assertEqual(before, {f: f.read_bytes() for f in src.iterdir()})
        (src / "wide.mp4").write_bytes(b"changed")
        self.assertFalse(self.invoke(*command, code=1)["matches"])

    def unheard(self, **sides):
        """Expected sound result. Two seconds are sampled in the middle of the match."""
        spans = []
        for side, (start, end) in sides.items():
            begin = (start + end) / 2 - 1
            spans.append(f"{side} at {begin:.3f}–{begin + 2:.3f} s")
        return "not compared, could not read two seconds of sound in " + " and ".join(spans)

    @unittest.skipUnless(
        shutil.which("ffmpeg")
        and shutil.which("ffprobe")
        and importlib.util.find_spec("silero_vad_lite"),
        "Requires FFmpeg and the audio extra",
    )
    def test_short_soundtrack_keeps_picture_match(self):
        from pyvidsort import audio

        src = self.base / "input"
        src.mkdir()
        for name, data, sound in [("wide", self.data[:16], 16), ("short", self.data[3:13], 3)]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-s",
                    "320x180",
                    "-r",
                    "10",
                    "-i",
                    "pipe:0",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency=440:duration={sound}",
                    "-threads",
                    "1",
                    "-c:v",
                    "mpeg4",
                    "-g",
                    "5",
                    "-c:a",
                    "aac",
                    src / (name + ".mp4"),
                ],
                input=np.repeat(data, 10, axis=0).tobytes(),
                check=True,
            )
        before = {f: f.read_bytes() for f in src.iterdir()}
        self.invoke("scan", str(src), "--profile", "light")
        command = ["compare", "wide.mp4", "short.mp4", "--overlap"]
        picture = self.invoke(*command)
        self.assertEqual(picture["conclusion"], "approximate visual overlap")
        for flag in ("--audio", "--audition"):
            with patch.object(overlap.subprocess, "run", wraps=subprocess.run) as run:
                result = self.invoke(*command, flag, code=1)
            self.assertFalse([c for c in run.call_args_list if c.args[0][0] == "ffplay"])
            self.assertEqual(result["conclusion"], picture["conclusion"])
            self.assertEqual(result["unchecked"], picture["unchecked"])
            (match,), (expected,) = result["matches"], picture["matches"]
            self.assertEqual(match["audio"], self.unheard(B=match["b"]))
            self.assertEqual({**match, "audio": "unchecked"}, expected)
            self.assertEqual([e["path"] for e in result["errors"]], ["short.mp4"])
            self.assertFalse(result["complete"])
        self.assertEqual(before, {f: f.read_bytes() for f in src.iterdir()})

        # Name the other side, or both of them.
        swapped = self.invoke("compare", "short.mp4", "wide.mp4", "--overlap", "--audio", code=1)
        (match,) = swapped["matches"]
        self.assertEqual(match["audio"], self.unheard(A=match["a"]))
        with patch.object(audio, "decode", side_effect=OSError("Incomplete audio")):
            silent = self.invoke(*command, "--audio", code=1)
        (match,) = silent["matches"]
        self.assertEqual(match["audio"], self.unheard(A=match["a"], B=match["b"]))
        self.assertEqual([e["path"] for e in silent["errors"]], ["wide.mp4", "short.mp4"])

        # A pause or a lost drive can also look like a decoding error.
        away = self.base / "away"
        pause = self.base / "work" / "pause"
        for lose, undo in (
            (pause.touch, pause.unlink),
            (lambda: src.rename(away), lambda: away.rename(src)),
        ):
            calls = []

            def decode(*args, lose=lose, calls=calls):
                calls.append(args)
                if len(calls) == 2:
                    lose()
                raise OSError("Incomplete audio")

            with patch.object(audio, "decode", side_effect=decode):
                stopped = self.invoke(*command, "--audio", code=1)
            undo()
            self.assertEqual(stopped["matches"], [])
            self.assertEqual(stopped["conclusion"], "inconclusive")

        # A spent budget or a changed file still discards the whole result.
        with patch.object(audio, "decode", side_effect=BudgetReached(TIME_REACHED)):
            stopped = self.invoke(*command, "--audio", code=1)
        self.assertEqual(stopped["matches"], [])
        self.assertEqual(stopped["conclusion"], "inconclusive")

        def change(*args):
            with (src / "short.mp4").open("ab") as f:
                f.write(b"x")
            raise OSError("Incomplete audio near 7.000s")

        with patch.object(audio, "decode", side_effect=change):
            changed = self.invoke(*command, "--audio", code=1)
        self.assertEqual(changed["matches"], [])
        self.assertIn("File changed during read", [e["error"] for e in changed["errors"]])

    def record(self, name, pictures, rate, sound, *video):
        """Write a clip with one picture per frame and a tone of the given length."""
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-s",
                "320x180",
                "-r",
                str(rate),
                "-i",
                "pipe:0",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={sound}",
                "-threads",
                "1",
                *video,
                "-c:a",
                "aac",
                self.base / "input" / (name + ".mp4"),
            ],
            input=pictures.tobytes(),
            check=True,
        )

    def text(self, *args, code=0):
        """Run without --json. Return what the user reads on both streams."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*args, "--volume", "Test", "--work-dir", str(self.base / "work")])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue(), err.getvalue()

    def excerpt(self):
        """Two recordings that share 8 s. Both edges lie between two keyframes."""
        (self.base / "input").mkdir()
        wide = np.repeat(self.data[:16], 10, axis=0)
        lead, tail = (np.repeat(self.data[k : k + 4], 10, axis=0) for k in (20, 30))
        keys = ("-c:v", "mpeg4", "-g", "5")
        self.record("wide", wide, 10, 16, *keys)
        self.record("part", np.concatenate((lead[:33], wide[43:123], tail[:27])), 10, 14, *keys)
        self.invoke("scan", str(self.base / "input"), "--profile", "light")
        return ["compare", "wide.mp4", "part.mp4", "--overlap"]

    def losses(self):
        """Yield an action for each loss that must discard a finished match."""
        src, away = self.base / "input", self.base / "away"
        pause = self.base / "work" / "pause"
        yield "Paused", pause.touch
        pause.unlink()
        yield "Drive changed", lambda: src.rename(away)
        away.rename(src)

        def change():
            with (src / "part.mp4").open("ab") as f:
                f.write(b"x")

        # Last, because the scan does not know the changed file.
        yield "File changed during read", change

    def assert_discarded(self, report, reason):
        self.assertEqual(report["matches"], [])
        self.assertEqual(report["conclusion"], "inconclusive")
        self.assertEqual(report["unchecked"], {"a": [[0, 16]], "b": [[0, 14]]})
        self.assertFalse(report["complete"])
        self.assertIn(reason, report["errors"][-1]["error"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_match_can_end_at_the_last_frame(self):
        (self.base / "input").mkdir()
        wide = np.repeat(self.data[:18], 24, axis=0)
        # The last of 254 frames is a keyframe at 10.541667 s. The sound is longer.
        gop = ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "11", "-keyint_min", "11")
        gop += ("-sc_threshold", "0", "-bf", "0")
        self.record("wide", wide, 24, 18, *gop)
        self.record("control", wide[88:342], 24, 12, *gop)
        self.record("fine", wide[88:342], 24, 12, *gop, "-video_track_timescale", "90000")
        self.invoke("scan", str(self.base / "input"), "--profile", "light")
        for order in (("wide.mp4", "{}.mp4"), ("{}.mp4", "wide.mp4")):
            control, fine = (
                self.invoke("compare", *(path.format(name) for path in order), "--overlap")
                for name in ("control", "fine")
            )
            side = "ab"[order.index("{}.mp4")]
            self.assertEqual(fine["matches"][0][side], [0, 10.5417])
            self.assertEqual(fine["conclusion"], "approximate visual overlap")
            self.assertEqual(fine["errors"], [])
            self.assertTrue(fine["complete"])
            for key in ("matches", "unchecked", "conclusion"):
                self.assertEqual(fine[key], control[key])

    def test_coarse_time_of_the_last_frame(self):
        # Some FFmpeg versions print six digits, 1234.57 for the frame at 1234.566667 s.
        last = 1234.566667
        pair = {"a": [1200, 1234.57], "b": [1200, 1234.57], "offset": 0, "refined_samples": 0}
        sources = [{"f": None, "path": k, "size": 1, "duration": 1236} for k in "ab"]

        def decode(f, start, budget):
            if start > last:
                raise OSError("Incomplete frames or missing timestamps")
            return self.data[:1], [1234.57]

        errors = []
        with patch.object(overlap.quality, "decode", side_effect=decode):
            overlap.refine(pair, sources, Budget(self.base), errors)
        self.assertEqual(errors, [])
        self.assertEqual((pair["a"], pair["b"]), ([1200, 1234.57], [1200, 1234.57]))

    def test_edge_seek_has_no_exponent(self):
        # 0.6001 - 0.6 is 9.99e-05 in Python. FFmpeg does not accept such a time.
        pair = {"a": [0.6001, 9], "b": [0.6, 9], "offset": 0, "refined_samples": 0}
        sources = [{"f": None, "path": k, "size": 1, "duration": 9} for k in "ab"]
        with patch.object(overlap.quality, "decode", return_value=(self.data[:1], [0.1])) as decode:
            overlap.refine(pair, sources, Budget(self.base), [])
        self.assertEqual([str(c.args[1]) for c in decode.call_args_list], ["0.0001", "0.0"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_failed_edge_keeps_match(self):
        command = self.excerpt()
        refined = self.invoke(*command)
        with patch.object(overlap, "refine"):
            coarse = self.invoke(*command)
        (whole,), (rough,) = refined["matches"], coarse["matches"]
        self.assertEqual((whole["a"], whole["b"]), ([4.3, 12.2], [3.3, 11.2]))
        self.assertEqual((rough["a"], rough["b"]), ([4.5, 12], [3.5, 11]))
        decode = overlap.quality.decode
        reason = "Incomplete frames or missing timestamps"
        # Edges are read in this order: start of A and B, then end of A and B.
        for failing in ({0}, {1}, {2}, {3}, {0, 1}, {1, 2}, {0, 1, 2, 3}):
            calls = []

            def broken(*args, failing=failing, calls=calls):
                calls.append(args)
                if len(calls) - 1 in failing:
                    raise OSError(reason)
                return decode(*args)

            with self.subTest(failing=failing):
                with patch.object(overlap.quality, "decode", side_effect=broken):
                    report = self.invoke(*command, code=1)
                self.assertEqual(len(calls), 4)
                (match,) = report["matches"]
                for key in "ab":
                    expected = [
                        (rough if failing & {2 * end, 2 * end + 1} else whole)[key][end]
                        for end in (0, 1)
                    ]
                    self.assertEqual(match[key], expected)
                    tail = report["sides"]["ab".index(key)]["duration"]
                    self.assertEqual(
                        report["unchecked"][key], [[0, expected[0]], [expected[1], tail]]
                    )
                self.assertEqual(
                    report["errors"],
                    [
                        {
                            "path": ("wide.mp4", "part.mp4")[k % 2],
                            "error": f"Could not refine the {('start', 'end')[k // 2]} of the match "
                            f"at {rough['ab'[k % 2]][k // 2]:.3f} s. {reason}",
                        }
                        for k in sorted(failing)
                    ],
                )
                self.assertFalse(report["complete"])
                self.assertEqual(report["status"], "partial")
                self.assertEqual(report["conclusion"], refined["conclusion"])
                self.assertEqual(match["confidence"], whole["confidence"])

        with patch.object(overlap.quality, "decode", side_effect=OSError(reason)):
            out, err = self.text(*command, code=1)
        self.assertIn("A [4.5, 12.0] · B [3.5, 11.0]", out)
        self.assertNotIn("Insufficient", out)
        self.assertIn(f"part.mp4 Could not refine the end of the match at 11.000 s. {reason}", err)

        # A loss can look like a failed decode. It still discards the match.
        for expected, lose in self.losses():
            calls = []

            def lost(*args, lose=lose, calls=calls):
                calls.append(args)
                if len(calls) == 4:
                    lose()
                    raise OSError(reason)
                return decode(*args)

            with (
                self.subTest(loss=expected),
                patch.object(overlap.quality, "decode", side_effect=lost),
            ):
                self.assert_discarded(self.invoke(*command, code=1), expected)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_failed_start_keeps_a_shared_opening_inconclusive(self):
        # Both clips share 0.8 to 8.8 s. The first saved picture of it is later than 1 s.
        (self.base / "input").mkdir()
        shared = np.repeat(self.data[:16], 10, axis=0)[:80]
        for name, k in (("first", 20), ("second", 40)):
            lead, tail = (np.repeat(self.data[j : j + 5], 10, axis=0) for j in (k, k + 10))
            cut = np.concatenate((lead[:8], shared, tail[:42]))
            self.record(name, cut, 10, 13, "-c:v", "mpeg4", "-g", "6")
        self.invoke("scan", str(self.base / "input"), "--profile", "light")
        command = ["compare", "first.mp4", "second.mp4", "--overlap"]
        whole = self.invoke(*command)
        with patch.object(overlap, "refine"):
            (rough,) = self.invoke(*command)["matches"]
        self.assertLessEqual(whole["matches"][0]["a"][0], 1)
        self.assertGreater(rough["a"][0], 1)
        self.assertEqual(whole["conclusion"], "inconclusive")
        decode = overlap.quality.decode
        for failing in ({0}, {1}, {0, 1}):
            calls = []

            def broken(*args, failing=failing, calls=calls):
                calls.append(args)
                if len(calls) - 1 in failing:
                    raise OSError("Incomplete frames or missing timestamps")
                return decode(*args)

            with (
                self.subTest(failing=failing),
                patch.object(overlap.quality, "decode", side_effect=broken),
            ):
                report = self.invoke(*command, code=1)
                (match,) = report["matches"]
                self.assertEqual(match["a"][0], rough["a"][0])
                self.assertIn("shared intro", match["caution"])
                self.assertEqual(report["conclusion"], "inconclusive")
                self.assertNotIn("start_slack", match)

        # The extended match can run into another one. Then it keeps its first edges.
        intervals = overlap.intervals

        def two(*args):
            pairs = intervals(*args)
            return [*pairs, dict(pairs[0], a=[9.5, 10.5], b=[9.5, 10.5])]

        def too_long(pair, *_):
            pair["a"][1] = 10
            pair["start_slack"] = 0.65

        with (
            patch.object(overlap, "intervals", side_effect=two),
            patch.object(overlap, "refine", side_effect=too_long),
        ):
            match = self.invoke(*command)["matches"][0]
        self.assertEqual(match["a"], rough["a"])
        self.assertIn("shared intro", match["caution"])
        self.assertNotIn("start_slack", match)

    def test_only_a_failed_start_leaves_room(self):
        sources = [{"f": None, "path": k, "size": 1, "duration": 20} for k in "ab"]
        # Both starts, then both ends. The start can move by 0.65 s, or to 0.
        for failing, start, slack in (
            ({0}, 1.2, 0.65),
            ({1}, 0.3, 0.3),
            ({2, 3}, 1.2, None),
            ((), 1.2, None),
        ):
            pair = {"a": [1.2, 9], "b": [start, 9], "offset": 0, "refined_samples": 0}
            results = [
                OSError("Incomplete frames") if k in failing else (self.data[:1], [15])
                for k in range(4)
            ]
            with (
                self.subTest(failing=failing),
                patch.object(overlap.quality, "decode", side_effect=results),
            ):
                overlap.refine(pair, sources, Budget(self.base), [])
                self.assertEqual(pair.get("start_slack"), slack)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_spent_budget_at_an_edge_discards_match(self):
        command = self.excerpt()
        with patch.object(overlap.quality, "decode", side_effect=BudgetReached(TIME_REACHED)):
            report = self.invoke(*command, code=1)
            out, err = self.text(*command, code=1)
        self.assert_discarded(report, TIME_REACHED)
        self.assertEqual(report["errors"], [{"error": TIME_REACHED}])
        # The pictures were sufficient. The comparison only did not finish.
        self.assertIn("The comparison did not finish", out)
        self.assertNotIn("Insufficient", out)
        self.assertIn(TIME_REACHED, err)

    @unittest.skipUnless(
        shutil.which("ffmpeg")
        and shutil.which("ffprobe")
        and importlib.util.find_spec("silero_vad_lite"),
        "Requires FFmpeg and the audio extra",
    )
    def test_failed_playback_keeps_report(self):
        command = self.excerpt()
        heard = self.invoke(*command, "--audio")
        self.assertEqual(
            heard["matches"][0]["audio"], "no strong spectral difference in two seconds"
        )
        tools, log = self.base / "tools", self.base / "played"
        tools.mkdir()
        for name in ("ffmpeg", "ffprobe"):
            (tools / name).symlink_to(shutil.which(name))
        player = tools / "ffplay"
        script = f"#!/bin/sh\n/bin/cat >/dev/null\necho played >>'{log}'\n"
        error = "Local audio playback failed. Check ffplay and audio output."
        # No player, one that fails at once, one that fails on the second sample.
        for body, attempts in (
            (None, 0),
            (script + "exit 1\n", 1),
            (script + f"[ $(/usr/bin/wc -l <'{log}') -lt 2 ]\n", 2),
        ):
            log.unlink(missing_ok=True)
            if body:
                player.write_text(body)
                player.chmod(0o755)
            with self.subTest(attempts=attempts), patch.dict(os.environ, PATH=str(tools)):
                self.assertEqual(shutil.which("ffplay"), str(player) if body else None)
                report = self.invoke(*command, "--audition", code=1)
                played = log.read_text().count("played") if log.exists() else 0
                self.assertEqual(played, attempts)
                for key in ("matches", "unchecked", "conclusion"):
                    self.assertEqual(report[key], heard[key])
                self.assertEqual(report["errors"], [{"error": error}])
                self.assertFalse(report["complete"])
                self.assertEqual(report["status"], "partial")
                log.unlink(missing_ok=True)
                out, err = self.text(*command, "--audition", code=1)
                self.assertIn("A [4.3, 12.2] · B [3.3, 11.2]", out)
                self.assertIn("no strong spectral difference in two seconds", out)
                self.assertNotIn("Insufficient", out)
                self.assertIn(error, err)

        player.write_text(script)
        log.unlink(missing_ok=True)
        with patch.dict(os.environ, PATH=str(tools)):
            self.assertEqual(self.invoke(*command, "--audition")["matches"], heard["matches"])
        self.assertEqual(log.read_text().count("played"), 2)

        # A loss during playback still discards the match.
        run = subprocess.run
        for expected, lose in self.losses():

            def lost(args, *rest, lose=lose, **options):
                if args[0] != "ffplay":
                    return run(args, *rest, **options)
                lose()
                raise subprocess.TimeoutExpired(args, options["timeout"])

            with (
                self.subTest(loss=expected),
                patch.object(overlap.subprocess, "run", side_effect=lost),
            ):
                self.assert_discarded(self.invoke(*command, "--audition", code=1), expected)

    def test_empty_result_says_why(self):
        data = {"conclusion": "inconclusive", "sides": [], "unchecked": {}, "matches": []}
        for errors, expected in (
            ([], "Insufficient changing, ordered samples."),
            ([{"error": TIME_REACHED}], "The comparison did not finish."),
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                overlap.display({**data, "skipped": {}, "errors": errors})
            self.assertIn(expected, buf.getvalue())
