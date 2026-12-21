"""Timeline evidence, conservative estimates and read-only media integration."""

import importlib.util
import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from pyvidsort.cli import main

if importlib.util.find_spec("numpy"):
    from pyvidsort.segments import summarize
else:
    summarize = None


def window(start, end, dark=False, frames=4):
    # Synthetic measurements in the on-disk order defined by segments.FIELDS.
    return [
        start,
        end,
        frames,
        int(dark),
        0,
        0 if dark else 115,
        0 if dark else 40,
        0 if dark else 20,
        1.1,
        None,
        0,
        8,
    ]


@unittest.skipIf(summarize is None, "Install the quality extra to test segments")
class SegmentTests(unittest.TestCase):
    def test_merge_handles_and_conservative_savings(self):
        data = summarize(
            [window(0, 3), window(4, 7, True), window(8, 11, True), window(12, 15)], 16, 16000
        )
        self.assertEqual([s["state"] for s in data["segments"]], ["good", "review", "good"])
        self.assertEqual(data["segments"][1]["trim_range"], [4.5, 10.5])
        self.assertEqual(data["potential_bytes"], 6000)
        self.assertEqual(data["potential_seconds"], 6)
        self.assertEqual(data["segments"][1]["score"], 0)
        self.assertEqual(data["segments"][0]["motion_bins"], 0)

    def test_never_assume_missing_material_is_bad(self):
        data = summarize(
            [window(0, 0, True, 1), window(2, 5, True), window(11, 14, True)], 16, 16000
        )
        self.assertEqual(len(data["segments"]), 3)
        self.assertIsNone(data["segments"][0]["score"])
        self.assertEqual(data["potential_bytes"], 0)
        self.assertEqual(data["review_count"], 2)
        self.assertEqual(
            summarize([window(0, 3), window(4, 5, True, 2)], 7, 7000)["potential_bytes"], 0
        )
        self.assertEqual(
            summarize([window(0, 3), window(4, 7, True)], 8, 0)["potential_seconds"], 0
        )

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_generated_timeline(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "media"
            root.mkdir()
            source = root / "test.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=320x180:rate=5:duration=68",
                    "-vf",
                    r"drawbox=c=black:t=fill:enable=between(t\,60\,63.9)",
                    "-threads",
                    "1",
                    "-g",
                    "5",
                    "-c:v",
                    "mpeg4",
                    source,
                ],
                check=True,
            )
            proxy = root / "test.lrf"
            shutil.copyfile(source, proxy)
            initial = source.read_bytes()

            def run(*args, redact=False, code=0):
                output = io.StringIO()
                with redirect_stderr(io.StringIO()), redirect_stdout(output):
                    rc = main(
                        [
                            *args,
                            "--volume",
                            "S",
                            "--work-dir",
                            str(Path(tmp) / "work"),
                            "--redact" if redact else "--json",
                        ]
                    )
                self.assertEqual(rc, code, output.getvalue())
                return json.loads(output.getvalue())

            run("scan", str(root), "--profile", "light")
            args = ["quality", "--segments"]
            d = run(*args)
            self.assertEqual(d["sources"], {"lrf": 1})
            self.assertEqual(d["segment_states"], {"good": 2, "review": 1})
            self.assertEqual(d["clips"][0]["segments"][1]["trim_range"], [60.5, 62.5])
            self.assertEqual(d["potential_bytes"], int(len(initial) * 2 / 68))
            cached = run(*args, redact=True)
            self.assertNotIn("test.mp4", json.dumps(cached))
            self.assertEqual(cached["metrics"]["sampled_frames"], 0)
            self.assertEqual(cached["reused"], 1)
            self.assertFalse(run(*args, "--max-bytes", "0", "--force", code=1)["complete"])
            self.assertEqual(run("quality")["reused"], 0)
            self.assertEqual(run(*args, "--originals")["sources"], {"original": 1})
            self.assertEqual(source.read_bytes(), initial)
            self.assertEqual(proxy.read_bytes(), initial)
