import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import edit_windows, media
from pyvidsort.resources import Budget, BudgetReached


class EditWindowDecoderTests(unittest.TestCase):
    def fixture(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        path = Path(home.name)
        return path, Budget(path)

    def test_videotoolbox_is_an_adaptive_input_option(self):
        home, budget = self.fixture()
        frames = bytes(64)
        diagnostics = (
            b"[Parsed_showinfo_0] config in time_base: 1/1000\n"
            b"[Parsed_showinfo_0] pts: 0 pts_time:0 duration: 1000 \n"
        )
        with (
            (home / "clip").open("w+b") as stream,
            patch.object(edit_windows, "_read", return_value=(frames, diagnostics)) as read,
        ):
            for options in (
                {},
                {"adaptive": True},
                {
                    "adaptive": True,
                    "decoder_request": "videotoolbox",
                },
            ):
                with self.subTest(options=options):
                    self.assertEqual(
                        edit_windows.decode(stream, 0, 1, budget, **options), frames * 16
                    )
                    args, fd, *_ = read.call_args.args
                    position = args.index("-i")
                    self.assertEqual(args[position + 1], "fd:")
                    self.assertEqual(fd, stream.fileno())
                    if "decoder_request" in options:
                        self.assertEqual(
                            args[position - 2 : position], ["-hwaccel", "videotoolbox"]
                        )
                    else:
                        self.assertNotIn("-hwaccel", args)

    def test_videotoolbox_failure_has_unset_hint_and_does_not_retry(self):
        home, budget = self.fixture()
        for failure in (
            FileNotFoundError("ffmpeg"),
            OSError("Edit window decode failed"),
            subprocess.TimeoutExpired("ffmpeg", 1),
            None,
        ):
            with self.subTest(failure=failure), (home / "clip").open("w+b") as stream:
                with (
                    patch.object(
                        edit_windows, "_read", side_effect=failure, return_value=(b"", b"")
                    ) as read,
                    self.assertRaisesRegex(OSError, "unset PYVIDSORT_VIDEOTOOLBOX"),
                ):
                    edit_windows.decode(
                        stream, 0, 1, budget, adaptive=True, decoder_request="videotoolbox"
                    )
                self.assertEqual(read.call_count, 1)
                self.assertEqual(budget.sampled, 0)


class EditWindowBoundsTests(unittest.TestCase):
    def test_short_clips_use_the_whole_duration(self):
        self.assertEqual(edit_windows.windows(6.25), [(0.0, 6.25)])
        self.assertEqual(edit_windows.windows(8), [(0.0, 8.0)])

    def test_long_clips_use_three_disjoint_windows(self):
        self.assertEqual(edit_windows.windows(20), [(0.0, 2.0), (9.0, 11.0), (16.0, 20.0)])
        self.assertEqual(edit_windows.windows(9), [(0.0, 2.0), (3.0, 5.0), (5.0, 9.0)])
        self.assertEqual(edit_windows.windows(8.25), [(0.0, 2.0), (2.25, 4.25), (4.25, 8.25)])


class EditWindowCoverageTests(unittest.TestCase):
    def resample(self, timestamps, start=0, end=1):
        frames = b"".join(bytes([n]) * 64 for n in range(len(timestamps)))
        diagnostics = b"[Parsed_showinfo_0] config in time_base: 1/1000\n"
        for pts, duration in timestamps:
            diagnostics += (
                f"[Parsed_showinfo_0] pts: {pts} pts_time:0 duration: {duration} \n".encode()
            )
        return edit_windows._resample(frames, diagnostics, start, end)

    def test_zero_duration_frame_cannot_replace_a_long_frame(self):
        with self.assertRaises(OSError):
            self.resample([(0, 1000), (100, 0)])

    def test_earlier_long_frame_cannot_hide_a_gap_after_its_replacement(self):
        with self.assertRaises(OSError):
            self.resample([(0, 1000), (100, 200), (400, 600)])

    def test_terminal_coverage_depends_on_last_frame(self):
        with self.assertRaises(OSError):
            self.resample([(0, 1000), (100, 800)])

    def test_contiguous_variable_frame_durations_allow_a_gap_before_the_window(self):
        gray = self.resample([(0, 100), (500, 250), (750, 500)], start=0.5, end=1.25)
        self.assertEqual(gray, bytes([1]) * (4 * 64) + bytes([2]) * (8 * 64))


class EditWindowDecodeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.path = self.directory / "source.mp4"
        self.budget = Budget(self.directory)

    def make_clip(self, duration, first, last):
        if (
            not shutil.which("ffmpeg")
            or "fd" not in media.tool("ffmpeg", "-hide_banner", "-protocols").split()
        ):
            self.skipTest("FFmpeg with fd support required")
        # One long GOP carries a brightness change in the final three frames.
        data = bytes([30] * 64) * first + bytes([200] * 64) * last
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
                "8x8",
                "-r",
                "24",
                "-i",
                "pipe:0",
                "-c:v",
                "mpeg4",
                "-threads",
                "1",
                "-g",
                "240",
                "-t",
                str(duration),
                str(self.path),
            ],
            input=data,
            check=True,
            timeout=10,
        )

    def decode(self, start, end):
        with self.path.open("rb") as source:
            return edit_windows.decode(source, start, end, self.budget)

    def test_short_clip_keeps_final_three_frame_edit(self):
        self.make_clip(6, 141, 3)
        before = self.path.stat()
        gray = self.decode(0, 6)
        self.assertEqual(len(gray), 96 * 64)
        self.assertLess(max(gray[-3 * 64 : -2 * 64]), 50)
        self.assertGreater(min(gray[-2 * 64 :]), 180)
        self.assertEqual(self.path.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(self.budget.charged, before.st_size)
        self.assertEqual(self.budget.sampled, 96)

    def test_nonzero_seek_uses_interval_timestamps(self):
        self.make_clip(12, 228, 60)
        gray = self.decode(8.75, 10.75)
        self.assertEqual(len(gray), 32 * 64)
        self.assertLess(max(gray[: 12 * 64]), 50)
        self.assertGreater(min(gray[12 * 64 :]), 180)

    def test_partial_and_missing_video_are_rejected(self):
        self.make_clip(2, 45, 3)
        for start, end in [(0, 3), (2.25, 3)]:
            with self.subTest(start=start, end=end), self.assertRaises(OSError):
                self.decode(start, end)

    def test_invalid_media_is_rejected(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("FFmpeg required")
        self.path.write_bytes(b"not a video")
        with self.assertRaises(OSError):
            self.decode(0, 1)
        self.assertEqual(self.budget.sampled, 0)

    def test_budget_rejects_seek_before_starting_ffmpeg(self):
        self.path.write_bytes(b"synthetic")
        for budget in (Budget(self.directory, max_bytes=0), Budget(self.directory, seconds=0)):
            self.budget = budget
            with patch("subprocess.Popen") as spawn, self.assertRaises(BudgetReached):
                self.decode(0, 1)
            spawn.assert_not_called()

    def test_paused_job_rejects_seek(self):
        self.path.write_bytes(b"synthetic")
        self.budget.pause.touch()
        with patch("subprocess.Popen") as spawn, self.assertRaises(BudgetReached):
            self.decode(0, 1)
        spawn.assert_not_called()

    def decoder_process(self, program):
        # Keep the real pipes and timeout behavior even on a noexec /tmp.
        popen = subprocess.Popen
        return patch(
            "subprocess.Popen",
            side_effect=lambda args, **options: popen([sys.executable, "-c", program], **options),
        )

    def test_malformed_success_output_is_rejected(self):
        self.path.write_bytes(b"synthetic")
        with (
            self.decoder_process("print('partial frame')"),
            self.assertRaisesRegex(OSError, "timestamp"),
        ):
            self.decode(0, 1)
        self.assertEqual(self.budget.sampled, 0)

    def test_oversized_decoder_output_is_rejected(self):
        self.path.write_bytes(b"synthetic")
        with (
            self.decoder_process("import sys; sys.stdout.buffer.write(bytes(65536))"),
            self.assertRaisesRegex(OSError, "output limit"),
        ):
            self.decode(0, 1)
        self.assertEqual(self.budget.sampled, 0)

    def test_timeout_uses_remaining_job_time(self):
        self.path.write_bytes(b"synthetic")
        self.budget = Budget(self.directory, seconds=0.2)
        with self.decoder_process("import time; time.sleep(5)"), self.assertRaises(BudgetReached):
            self.decode(0, 1)
        self.assertEqual(self.budget.sampled, 0)

    def test_adaptive_slice_allows_slow_original_and_respects_job_limit(self):
        self.path.write_bytes(b"synthetic")
        for adaptive, limit, expected in ((False, None, 6), (True, None, 24), (True, 3, 3)):
            budget = Budget(self.directory, seconds=limit)
            with self.subTest(adaptive=adaptive, limit=limit), self.path.open("rb") as f:
                with (
                    patch("time.monotonic", return_value=budget.start),
                    patch.object(edit_windows, "_read", side_effect=OSError("fixture")) as read,
                    self.assertRaisesRegex(OSError, "fixture"),
                ):
                    edit_windows.decode(f, 0, 16 if adaptive else 8, budget, adaptive=adaptive)
                self.assertEqual(read.call_args.args[3], budget.start + expected)
