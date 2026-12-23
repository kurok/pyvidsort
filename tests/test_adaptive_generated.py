"""Exercise adaptive visual edit review on generated FFmpeg media."""

import io
import json
import shutil
import subprocess
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from pyvidsort import catalog, cli, media, visual
from pyvidsort.resources import Budget


class AdaptiveGeneratedTests(unittest.TestCase):
    def test_adaptive_finds_a_three_frame_edit_between_fixed_windows(self):
        if (
            not shutil.which("ffprobe")
            or "fd" not in media.tool("ffmpeg", "-hide_banner", "-protocols").split()
            or "libx264" not in media.tool("ffmpeg", "-hide_banner", "-encoders").split()
        ):
            self.skipTest("FFmpeg with fd and libx264 support and ffprobe are required")

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        root = base / "media"
        root.mkdir()
        work = base / "work"

        def invoke(*args):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                status = cli.main([*map(str, args), "--work-dir", str(work), "--json"])
            self.assertEqual(status, 0, out.getvalue() + err.getvalue())
            return json.loads(out.getvalue())

        # Frames 383–385 straddle 16s. The fixed middle window starts at 16.5s.
        motion = "testsrc2=size=192x108:rate=24:duration=35"
        for name, graph in (
            ("reference", motion),
            ("edited", motion + ",negate=enable='between(n,383,385)'"),
            ("unrelated", "testsrc=size=192x108:rate=24:duration=35"),
        ):
            master = root / f"{name}.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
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
                    "-pix_fmt",
                    "yuv420p",
                    str(master),
                ],
                check=True,
            )
            shutil.copyfile(master, master.with_suffix(".LRF"))
        shutil.copyfile(root / "reference.mp4", root / "identical.mp4")
        shutil.copyfile(root / "reference.LRF", root / "identical.LRF")
        before = {path: catalog.stamp(path.stat()) for path in root.iterdir()}

        invoke("scan", root, "--volume", "Test", "--profile", "light")
        command = ("duplicates", "--volume", "Test", "--similar")
        fixed = invoke(*command, "--check-edits")
        unchanged_pair = ["identical.mp4", "reference.mp4"]
        edited_pairs = [["edited.mp4", "identical.mp4"], ["edited.mp4", "reference.mp4"]]
        self.assertCountEqual(
            [pair["paths"] for pair in fixed["pairs"]], [unchanged_pair, *edited_pairs]
        )
        self.assertEqual(fixed["weak_pairs"], [])
        for pair in fixed["pairs"]:
            self.assertEqual(pair["edit_check"]["status"], "no_change_detected")

        with closing(catalog.connect(work)) as db:
            adaptive = visual.similar(db, "Test", Budget(work), adaptive=True)
        self.assertTrue(adaptive["complete"], adaptive)
        self.assertEqual([pair["paths"] for pair in adaptive["pairs"]], [unchanged_pair])
        self.assertEqual(adaptive["edit_checks"]["sources"], {"lrf": 3})
        self.assertCountEqual([pair["paths"] for pair in adaptive["weak_pairs"]], edited_pairs)
        for pair in adaptive["weak_pairs"]:
            self.assertEqual(pair["weak_reason"], "visual_edit")
            self.assertEqual(pair["edit_check"]["status"], "changed")
            (edit,) = pair["edit_check"]["ranges"]
            self.assertLess(edit["start"], 16)
            self.assertGreater(edit["end"], 16)
            self.assertLessEqual(edit["end"] - edit["start"], 0.25)

        warm = invoke(*command, "--adaptive", "--max-bytes", "0")
        self.assertTrue(warm["complete"], warm)
        self.assertEqual(warm["pairs"], adaptive["pairs"])
        self.assertEqual(warm["weak_pairs"], adaptive["weak_pairs"])
        self.assertEqual(warm["metrics"]["sampled_frames"], 0)
        self.assertEqual(warm["edit_checks"]["reused_clips"], 3)
        self.assertEqual(before, {path: catalog.stamp(path.stat()) for path in root.iterdir()})
