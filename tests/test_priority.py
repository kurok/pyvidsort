import csv
import importlib.util
import io
import json
import os
import shutil
import subprocess
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import catalog, priority
from pyvidsort.cli import main
from pyvidsort.resources import TIME_REACHED
from tests.test_inventory import snapshot


class PriorityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "work"
        self.root = self.base / "clips"
        self.root.mkdir()
        self.q = ["review", "--volume", "Demo", "--list"]

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([*map(str, args), "--json", "--work-dir", str(self.home)])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue())

    def inventory(self):
        for name, size in (
            ("a.mp4", 100),
            ("b.mp4", 100),
            ("backup.mp4", 100),
            ("locked.mp4", 400),
            ("locked.lock", 0),
            ("=sum.mov", 32),
            ("y.mov", 32),
        ):
            (self.root / name).write_bytes(b"x" * size)
        self.invoke("scan", self.root, "--volume", "Demo")
        self.q.extend(["--backup", "backup.*", "--prefer", "b*", "--goal", "101B"])

    def test_verified_first_backups_and_budget(self):
        self.inventory()
        before = snapshot(self.root)
        with patch.object(priority.visual, "similar", side_effect=AssertionError):
            data = self.invoke(*self.q)
        self.assertEqual(data["verified_bytes"], 132)
        self.assertEqual(data["review_bytes"], 0)
        self.assertEqual(data["queue"][0]["survivor"]["path"], "b.mp4")
        self.assertEqual(data["queue"][0]["remaining_bytes"], 1)
        self.assertEqual(data["remaining_bytes"], 0)
        self.assertIn("locked.mp4", data["excluded"])
        self.assertIn("retained backup", data["excluded"]["backup.mp4"])
        self.assertEqual(self.invoke(*self.q, "--max-bytes", "0", code=1)["verified_bytes"], 0)
        self.assertEqual(snapshot(self.root), before)

    def test_goal_coverage_is_the_shortest_displayed_verified_prefix(self):
        self.inventory()
        cases = (
            (None, (), None),
            ("0B", (), None),
            ("100B", (), {"rows": 1, "verified_bytes": 100, "excess_bytes": 0}),
            ("101B", (), {"rows": 2, "verified_bytes": 132, "excess_bytes": 31}),
            ("133B", (), None),
            ("101B", ("--limit", "1"), None),
        )
        for goal, limit, expected in cases:
            with self.subTest(goal=goal, limit=limit):
                target = ("--goal", goal) if goal is not None else ()
                data = self.invoke(*self.q[:-2], "--evidence", "exact", *target, *limit)
                self.assertEqual(data.get("goal_coverage", "missing"), expected)

    def test_goal_coverage_is_exported_and_shown_as_logical_potential(self):
        self.inventory()
        path = self.base / "queue.json"
        data = self.invoke(*self.q, "--output", path)
        expected = {"rows": 2, "verified_bytes": 132, "excess_bytes": 31}
        self.assertEqual(data["goal_coverage"], expected)
        self.assertEqual(json.loads(path.read_text())["goal_coverage"], expected)
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([*self.q, "--work-dir", str(self.home)])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn(
            "The first 2 exact copies total 132 B of potential savings, 31 B above the goal.",
            out.getvalue(),
        )

    def test_export_equivalence_and_shortfall(self):
        self.inventory()
        dst = self.base / "queue.csv"
        a = self.invoke(*self.q, "--limit", "1", "--output", dst)
        self.assertTrue(a["shortfall"])
        self.assertEqual(a["remaining_bytes"], 1)
        with dst.open() as f:
            row = next(iter(csv.DictReader(f)))
        self.assertEqual(json.loads(row["reasons"]), a["queue"][0]["reasons"])
        self.assertEqual(json.loads(row["clip"]), a["queue"][0]["clip"])
        self.assertEqual(row["rank"], "1")
        path = self.base / "queue.json"
        self.invoke(*self.q, "--limit", "1", "--output", path)
        self.assertEqual(
            json.loads(path.read_text())["queue"][0]["reasons"], a["queue"][0]["reasons"]
        )
        self.invoke(*self.q, "--output", dst, code=2)
        self.invoke(*self.q, "--output", self.root / "bad.csv", code=2)
        self.assertFalse((self.root / "bad.csv").exists())

    def test_conflicts_overlap_and_technical_order(self):
        def asset(path):
            return {
                "path": path,
                "bytes": 100,
                "choice": "undecided",
                "rating": 0,
                "camera_original": False,
                "preferred": False,
                "valuable_audio": False,
                "audio_tracks": 1,
                "audio_channels": [2],
                "width": 1920,
                "height": 1080,
                "fps": "24/1",
                "duration": 10,
            }

        assets = {p: asset(p) for p in "abcde"}
        assets["c"].update(valuable_audio=True, width=640, audio_tracks=2, audio_channels=[2, 2])
        assets["d"].update(camera_original=True, audio_tracks=0, audio_channels=[])
        exact = [{"keeper": "a", "copies": ["b"]}]
        pairs = [
            {"paths": list(pair), "mean_similarity": 0.9, "matched": 3, "evidence": [[1, 2, 0.9]]}
            for pair in ("ab", "cd", "ce")
        ]
        technical = [
            {"path": p, "score": 18, "reasons": ["dark"], "source": "original", "worst_at": 3.1}
            for p in "bcde"
        ]
        rows = priority.arrange(
            assets, set("abde"), exact, pairs, technical, {"c": [priority.AUDIO_HOLD]}
        )
        self.assertEqual([r["kind"] for r in rows], ["exact", "version", "technical"])
        self.assertTrue(rows[1]["conflict"])
        self.assertEqual(rows[1]["survivor"]["path"], "c")
        self.assertIn("higher resolution", str(rows[1]["reasons"]))
        self.assertIn("Soundtrack", str(rows[1]["reasons"]))
        self.assertEqual(rows[2]["seek"], 3.1)
        self.assertEqual(sum(r["verified_bytes"] for r in rows), 100)

    def test_preference_is_not_permission(self):
        self.inventory()
        self.assertEqual(
            self.invoke(*self.q, "--camera-original", "a.mp4")["queue"][0]["survivor"]["path"],
            "a.mp4",
        )
        self.assertEqual(
            self.invoke(*self.q, "--valuable-audio", "a.mp4")["queue"][0]["clip"]["path"], "b.mp4"
        )
        self.assertTrue(
            all(i["data"]["choice"] == "undecided" for i in self.invoke("find")["items"])
        )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_generated_audio_difference(self):
        for name, hz in (("vid.mp4", 880), ("sound.mp4", 440)):
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=160x96:r=10:d=4",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={hz}:duration=4",
                    "-c:v",
                    "libx264",
                    "-g",
                    "100",
                    "-threads",
                    "1",
                    "-c:a",
                    "aac",
                    str(self.root / name),
                ],
                check=True,
            )
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        before = snapshot(self.root)
        data = self.invoke(
            *self.q, "--goal", "20GiB", "--valuable-audio", "sound.mp4", "--evidence", "all"
        )
        self.assertEqual(data["queue"][0]["kind"], "version")
        self.assertEqual(data["queue"][0]["survivor"]["path"], "sound.mp4")
        self.assertEqual(data["verified_bytes"], 0)
        self.assertTrue(data["review_bytes"])
        self.assertEqual(data["remaining_bytes"], 20 << 30)
        cached = self.invoke(
            "analyze", "--volume", "Demo", "--profile", "light", "--max-bytes", "0"
        )
        self.assertEqual(cached["metrics"]["sampled_frames"], 0)
        self.assertEqual(cached["reused"], 2)
        for record in cached["coverage"].values():
            self.assertEqual(record["usable"], 3)
            self.assertEqual(sum(bool(a.get("accurate")) for a in record["samples"]), 2)
            self.assertEqual(len({a["time"] for a in record["samples"]}), 3)
        self.assertEqual(snapshot(self.root), before)

    def damaged_inventory(self):
        """Two dark clips beside one with intact headers and unreadable pictures."""
        for name, seconds in (("dark.mp4", 4), ("gloom.mp4", 7), ("broken.mp4", 11)):
            self.render(name, seconds)
        path = self.root / "broken.mp4"
        data = bytearray(path.read_bytes())
        start = data.index(b"mdat")
        length = int.from_bytes(data[start - 4 : start], "big") - 8
        data[start + 4 : start + 4 + length] = bytes(length)
        path.write_bytes(data)

    def render(self, name, seconds, extra="null"):
        dark = f"testsrc2=s=160x96:r=12:d={seconds},eq=brightness=-0.45:contrast=0.3,{extra}"
        command = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", dark]
        output = ["-c:v", "libx264", "-threads", "1", str(self.root / name)]
        subprocess.run([*command, *output], check=True)

    def kinds(self, report):
        return {(r["kind"], r["clip"]["path"]) for r in report["queue"]}

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
        "requires ffmpeg and the quality extra",
    )
    def test_damaged_clip_keeps_other_technical_rows(self):
        self.damaged_inventory()
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        before = snapshot(self.root)
        expected = {("technical", "dark.mp4"), ("technical", "gloom.mp4")}
        for evidence in ("auto", "all"):
            data = self.invoke(*self.q, "--goal", "20GiB", "--evidence", evidence, code=1)
            self.assertEqual(self.kinds(data), expected)
            self.assertEqual([e["path"] for e in data["errors"]], ["broken.mp4"])
            self.assertEqual(data["verified_bytes"], 0)
            self.assertEqual(data["remaining_bytes"], 20 << 30)
        self.assertEqual(snapshot(self.root), before)

        # An error in the exact stage also names one clip only.
        shutil.copyfile(self.root / "dark.mp4", self.root / "twin.mp4")
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        info = (self.root / "twin.mp4").stat()
        os.utime(self.root / "twin.mp4", ns=(info.st_atime_ns, info.st_mtime_ns + 10**9))
        data = self.invoke(*self.q, "--goal", "20GiB", code=1)
        self.assertEqual(self.kinds(data), expected)
        self.assertEqual([e["path"] for e in data["errors"]], ["twin.mp4", "broken.mp4"])
        self.assertEqual(data["verified_bytes"], 0)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
        "requires ffmpeg and the quality extra",
    )
    def test_spent_budget_ends_later_stages(self):
        self.damaged_inventory()
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        failed = {"path": "broken.mp4", "error": "Frame decode failed or timed out"}
        stopped = {"error": TIME_REACHED}
        report = {"pairs": [], "errors": [failed, stopped], "warnings": []}
        with (
            patch.object(priority.visual, "similar", return_value=report),
            patch("pyvidsort.quality.quality", side_effect=AssertionError),
        ):
            data = self.invoke(*self.q, "--goal", "20GiB", "--evidence", "all", code=1)
        self.assertEqual(data["errors"], [failed, stopped])
        self.assertEqual(data["queue"], [])
        exact = {"groups": [], "errors": [stopped], "excluded": {}}
        with (
            patch.object(priority, "duplicates", return_value=exact),
            patch.object(priority.visual, "similar", side_effect=AssertionError),
        ):
            data = self.invoke(*self.q, "--goal", "20GiB", "--evidence", "all", code=1)
        self.assertEqual(data["errors"], [stopped])

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("numpy"),
        "requires ffmpeg and the quality extra",
    )
    def test_damaged_clip_keeps_other_version_rows(self):
        self.damaged_inventory()
        # The same pictures again, so the pair is a possible version.
        self.render("dark small.mp4", 4, "scale=80:48")
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        for evidence in ("auto", "visual", "all"):
            data = self.invoke(*self.q, "--goal", "20GiB", "--evidence", evidence, code=1)
            (pair,) = [r for r in data["queue"] if r["kind"] == "version"]
            names = {pair["clip"]["path"], pair["survivor"]["path"]}
            self.assertEqual(names, {"dark.mp4", "dark small.mp4"})
            self.assertEqual([e["path"] for e in data["errors"]], ["broken.mp4"])
            self.assertEqual(data["verified_bytes"], 0)

    def test_lost_volume_or_pause_ends_the_report(self):
        self.inventory()
        with closing(catalog.connect(self.home)) as db, db:
            db.execute("UPDATE clips SET metadata=?", (json.dumps({"duration": 4}),))
        away = self.base / "away"
        copies = {"groups": [], "errors": [], "excluded": {}}
        pictures = {"pairs": [], "errors": [], "warnings": []}

        def disconnect(report):
            def stage(*args, **kwargs):
                self.root.rename(away)
                return report

            return stage

        q = [*self.q, "--evidence", "all"]
        with (
            patch.object(priority, "duplicates", disconnect(copies)),
            patch.object(priority.visual, "similar", side_effect=AssertionError),
        ):
            self.invoke(*q, code=2)
        away.rename(self.root)
        with (
            patch.object(priority, "duplicates", return_value=copies),
            patch.object(priority.visual, "similar", disconnect(pictures)),
        ):
            self.invoke(*q, code=2)
        away.rename(self.root)
        (self.home / "pause").touch()
        with patch.object(priority.visual, "similar", side_effect=AssertionError):
            data = self.invoke(*q, code=1)
        self.assertIn("Paused", data["errors"][0]["error"])
        self.assertEqual(data["queue"], [])

    def test_interactive_review_names_what_was_not_checked(self):
        self.inventory()
        failed = {"path": "y.mov", "error": "Short read"}
        warning = "No visual evidence for 6 clips. Missing duration. Run scan --profile light"
        for errors, answers, expected in (
            ([failed], [""] * 20, "Not checked 'y.mov' Short read\n"),
            ([failed], ["q"], "Not checked 'y.mov' Short read\n"),
            ([{"error": TIME_REACHED}], [], "Checks incomplete. Time budget reached\n"),
            ([], [], warning + "\n"),
        ):
            err = io.StringIO()
            report = {"groups": [], "errors": errors, "excluded": {}}
            with (
                self.subTest(errors=errors, answers=answers),
                patch.object(priority, "duplicates", return_value=report),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", side_effect=answers),
                redirect_stdout(io.StringIO()),
                redirect_stderr(err),
            ):
                rc = main([*self.q, "--interactive", "--work-dir", str(self.home)])
                self.assertEqual(rc, 1)
                self.assertIn(expected, err.getvalue())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_missing_duration_advice(self):
        def encode(*args):
            return subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", *map(str, args)],
                check=True,
                capture_output=True,
            ).stdout

        # A muxer that cannot seek back never writes the duration.
        streamed = self.root / "streamed.mkv"
        source = ("-f", "lavfi", "-i", "testsrc2=s=160x96:r=12:d=4", "-c:v", "libx264")
        streamed.write_bytes(encode(*source, "-g", "12", "-threads", "1", "-f", "matroska", "-"))
        second = self.root / "second.mkv"
        second.write_bytes(streamed.read_bytes() + b"\0")
        commands = [["analyze", "--volume", "Demo"]]
        if importlib.util.find_spec("numpy"):
            commands.append(["quality", "--volume", "Demo"])
            commands.append(["redundancy", "--volume", "Demo"])
            pair = ["compare", "streamed.mkv", "second.mkv", "--overlap"]
            commands.append([*pair, "--volume", "Demo"])
        for profile in ("inventory", "light"):
            self.invoke("scan", self.root, "--volume", "Demo", "--profile", profile)
            for command in (*commands, [*self.q, "--goal", "20GiB"]):
                data = self.invoke(*command, code=1)
                (advice,) = [w for w in data["warnings"] if "duration" in w]
                for text in (advice, *data.get("skipped", {}).values()):
                    if profile == "inventory":
                        self.assertIn("--profile light", text)
                    else:
                        self.assertNotIn("--profile light", text)
                        self.assertIn("records no usable duration", text)
                if profile == "light":
                    self.assertIn("ffmpeg -n -i INPUT -map 0 -c copy OUTPUT", advice)

        # The suggested step gives the copy a duration and leaves the original alone.
        second.unlink()
        before = streamed.read_bytes()
        encode("-i", streamed, "-map", "0", "-c", "copy", self.root / "remuxed.mkv")
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        data = self.invoke("analyze", "--volume", "Demo", code=1)
        self.assertEqual(list(data["skipped"]), ["streamed.mkv"])
        self.assertEqual(data["coverage"]["remuxed.mkv"]["usable"], 3)
        self.assertEqual(streamed.read_bytes(), before)

        # Several files with the same cause share one warning.
        (self.root / "other.mkv").write_bytes(before)
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        data = self.invoke("analyze", "--volume", "Demo", code=1)
        self.assertEqual(list(data["skipped"]), ["other.mkv", "streamed.mkv"])
        self.assertEqual(len(data["warnings"]), 1)

        # The storage queue names both causes, although other clips have a duration.
        (self.root / "other.mkv").unlink()
        (self.root / "new.mkv").write_bytes(before + b"\0")
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "inventory")
        for command in (["analyze", "--volume", "Demo"], [*self.q, "--goal", "20GiB"]):
            warnings = self.invoke(*command, code=1)["warnings"]
            for text in ("Run scan --profile light", "Another scan cannot add it unless"):
                self.assertEqual(sum(text in w for w in warnings), 1, warnings)

    def test_nonoverlapping_changes_are_weak(self):
        from pyvidsort.visual import match_pairs

        def frames(shift):
            return [[i, format(bits << shift, "064x")] for i, bits in enumerate([0, 255, 0xFF00])]

        pairs, _, _ = match_pairs(
            [(3, "a", frames(0), 1, "original"), (3, "b", frames(16), 1, "original")], 3
        )
        self.assertTrue(pairs[0]["disjoint_changes"])
        self.assertEqual(pairs[0]["shared_edge_changes"], [0, 0])

    def test_partial_samples_and_timeout(self):
        from pyvidsort import catalog, visual
        from pyvidsort.resources import Budget

        path = self.root / "clip.mp4"
        path.write_bytes(b"sample")
        budget = Budget(self.home)
        with patch.object(
            visual, "sample", side_effect=[(0, "1"), (0, "1"), OSError("timed out"), (4, "1")]
        ):
            data = visual.extract(
                self.root, path.name, catalog.stamp(path.stat()), 6, 3, budget, False
            )
        self.assertEqual(data["coverage"][1]["state"], "repeated timestamp")
        self.assertEqual(data["coverage"][1]["retry_error"], "timed out")
        self.assertEqual(data["coverage"][2]["state"], "repeated fingerprint")
        self.assertEqual(len(data["usable"]), 1)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_vfr_orientation_hdr_and_short_dark_leader(self):
        def encode(*args):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *args], check=True)

        encode(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x96:r=12:d=4",
            "-vf",
            r"drawbox=color=black:t=fill:enable=lt(t\,1),select=not(mod(n\,2))+not(mod(n\,3))",
            "-fps_mode",
            "vfr",
            "-g",
            "5",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-x264-params",
            "transfer=smpte2084:colorprim=bt2020",
            str(self.base / "base.mp4"),
        )
        encode(
            "-display_rotation:v:0",
            "90",
            "-i",
            str(self.base / "base.mp4"),
            "-c",
            "copy",
            str(self.root / "phone.mp4"),
        )
        encode(
            "-f",
            "lavfi",
            "-i",
            "color=black:s=160x96:r=5:d=0.4",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            str(self.root / "short.mp4"),
        )
        self.invoke("scan", self.root, "--volume", "Demo", "--profile", "light")
        report = self.invoke("analyze", "--volume", "Demo", "--samples", "3")
        self.assertIn("short.mp4", report["insufficient"])
        phone = report["coverage"]["phone.mp4"]
        self.assertEqual(phone["color_transfer"], "smpte2084")
        self.assertEqual(abs(float(phone["rotation"])), 90)
        self.assertEqual(phone["samples"][0]["state"], "low detail")
        self.assertGreater(phone["usable"], 0)
