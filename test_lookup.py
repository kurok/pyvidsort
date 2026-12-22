"""Offline creator observations without any physical drive or participant."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import observe_lookup as lookup


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.clips = {str(i): {"start": 5, "end": 8} for i in range(3)}
        self.answer = {"selected": "1", "elapsed": 1.5, "helped": ["filter", "thumbnail"]}

    def test_misses_and_failed_replay_stay_separate(self):
        for choice, at, correct, replay in (
            ("1", 5, True, True),
            ("1", 7.99, True, True),
            ("1", 8, True, False),
            ("1", None, True, False),
            ("0", 6, False, False),
            (None, None, False, False),
        ):
            with self.subTest(choice=choice, at=at):
                result = lookup.outcome(self.clips, "1", {**self.answer, "selected": choice}, at)
                self.assertEqual(result["correct_clip"], correct)
                self.assertEqual(result["replayed_in_range"], replay)
                self.assertTrue(result["helped"]["thumbnail"])
                self.assertFalse(result["helped"]["keyword"])
                self.assertNotIn("elapsed", result)
                self.assertIs(type(result["selected"]), bool)

    def test_unexpected_values_cannot_enter_observations(self):
        for bad in (
            {"selected": "other"},
            {"helped": ["private"]},
            {"helped": ["filter", "filter"]},
            {"elapsed": True},
            {"elapsed": float("nan")},
            {"elapsed": 0},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lookup.outcome(self.clips, "1", {**self.answer, **bad}, None)
        clean = lookup.outcome(self.clips, "1", {**self.answer, "private": "name.mp4"}, 5)
        self.assertNotIn("name.mp4", json.dumps(clean))

    def test_requires_separate_bounded_regular_files(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            files = [base / f"clip-{i}.LRF" for i in range(3)]
            for path in files:
                path.write_bytes(b"shot")
            self.assertEqual(len(lookup.inputs(files)), 3)
            link = base / "link.mp4"
            link.symlink_to(files[0])
            alias = base / "alias.mp4"
            os.link(files[0], alias)
            for invalid in (
                files[:2],
                files + [files[1]],
                files + [link],
                files + [alias],
                files * 3,
            ):
                with self.assertRaises(ValueError):
                    lookup.inputs(invalid)
            with patch.object(lookup, "LIMIT", 11), self.assertRaises(ValueError):
                lookup.inputs(files)
            sources = lookup.inputs(files)
            files[0].write_bytes(b"different")
            with self.assertRaises(OSError):
                lookup.prepare(sources, base / "copies", base / "home")
            self.assertFalse((base / "home").exists())
            self.assertEqual(files[0].read_bytes(), b"different")

    def test_offline_folder_returns_even_on_cancel(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            lookup.drive(Path(folder), False) as (root, disconnect),
        ):
            root.mkdir()
            (root / "clip.mp4").write_bytes(b"copy")
            with self.assertRaises(KeyboardInterrupt), disconnect():
                self.assertFalse(root.exists())
                raise KeyboardInterrupt()
            self.assertEqual((root / "clip.mp4").read_bytes(), b"copy")

    @patch("sys.argv", ["observe_lookup", "--check", "some.mp4"])
    def test_check_mode_never_accepts_a_private_file(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as exc:
            lookup.main()
        self.assertEqual(exc.exception.code, 2)
