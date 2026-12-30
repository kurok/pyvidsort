"""Offline creator observations without any physical drive or participant."""

import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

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

    def test_scripted_lookup_uses_the_unique_rendered_match(self):
        page = MagicMock()
        page.locator.return_value.inner_text.return_value = "Keyword “longer” · about 8 s"
        page.locator.return_value.count.return_value = 3
        with patch.object(
            lookup, "read_saved_match", side_effect=[False, True, False, True]
        ) as read:
            lookup.scripted_lookup(page, 3)
        page.fill.assert_called_once_with("#filterTags", "longer")
        self.assertEqual([call.args[1] for call in read.call_args_list], [0, 1, 2, 1])
        self.assertIn(("#confirmLookup",), [call.args for call in page.click.call_args_list])

    def test_scripted_lookup_rejects_unverified_matches(self):
        for frames in ([False, False], [True, True], [True, None], [False, True, False]):
            with self.subTest(frames=frames):
                page = MagicMock()
                page.locator.return_value.inner_text.return_value = "Keyword “shorter” · about 8 s"
                page.locator.return_value.count.return_value = 2
                with (
                    patch.object(lookup, "read_saved_match", side_effect=frames),
                    self.assertRaises(ValueError),
                ):
                    lookup.scripted_lookup(page, 2)
                self.assertNotIn(
                    ("#confirmLookup",), [call.args for call in page.click.call_args_list]
                )

    def test_scripted_lookup_requires_every_filtered_result(self):
        page = MagicMock()
        page.locator.return_value.inner_text.return_value = "Keyword “longer” · about 8 s"
        page.locator.return_value.count.return_value = 1
        with (
            patch.object(lookup, "read_saved_match", return_value=True),
            self.assertRaises(ValueError),
        ):
            lookup.scripted_lookup(page, 2)

    def test_preserves_attached_image_even_when_mountpoint_is_offline(self):
        for failure in ("attach", "remount"):
            with self.subTest(failure=failure):
                self.check_preserved_image(failure)

    def check_preserved_image(self, failure):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "trial"
            base.mkdir()
            backing_file = base / "APFS.dmg"
            playwright = SimpleNamespace(sync_playwright=MagicMock())
            image = SimpleNamespace(
                name="test",
                path=backing_file,
                mount=base / "APFS",
                attached=False,
                create=backing_file.touch,
            )

            def attach():
                image.attached = True
                if failure == "attach":
                    raise RuntimeError("attach left the device without a verified mount")

            @contextmanager
            def offline():
                yield
                raise RuntimeError("remount failed")

            def exercise(folder, browser, sources, apfs, scripted, *, image):
                with lookup.drive(folder, apfs, image=image) as (_, disconnect), disconnect():
                    pass

            image.attach = attach
            image.offline = offline
            image.detach = MagicMock(side_effect=RuntimeError("offline"))
            macos = SimpleNamespace(Image=MagicMock(return_value=image), command=MagicMock())
            with (
                patch("sys.argv", ["observe_lookup", "--check", "--apfs"]),
                patch.dict(
                    "sys.modules",
                    {"playwright.sync_api": playwright, "tools.benchmark_macos": macos},
                ),
                patch("sys.platform", "darwin"),
                patch.object(lookup.tempfile, "mkdtemp", return_value=str(base)),
                patch.object(lookup, "generate"),
                patch.object(lookup, "inputs"),
                patch.object(lookup, "trial", side_effect=exercise),
                patch.object(Path, "is_mount", return_value=False),
                self.assertRaisesRegex(SystemExit, "detachment unverified"),
            ):
                lookup.main()

            image.detach.assert_called_once_with()
            self.assertTrue(backing_file.exists())

    @patch("sys.argv", ["observe_lookup", "--check", "some.mp4"])
    def test_check_mode_never_accepts_a_private_file(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as exc:
            lookup.main()
        self.assertEqual(exc.exception.code, 2)
