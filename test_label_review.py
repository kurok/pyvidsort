"""Organizer workflow checks without personal footage."""

import errno
import io
import json
import os
import stat
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import Mock, patch

from tools import label_review as organizer


def comparison(mode="manual", first_id=1):
    clips = {
        name: {"id": str(i) * 32, "duration": 4, "bytes": 10, "format": 1}
        for i, name in enumerate(("a.mp4", "b.mp4", "c.mp4"), first_id)
    }
    return {
        "clips": clips,
        "exact": {
            "schema": 1,
            "command": "duplicates",
            "volume": mode,
            "status": "ok",
            "complete": True,
            "errors": [],
            "groups": [
                {
                    "verification": "full byte comparison",
                    "keeper": "a.mp4",
                    "copies": ["b.mp4"],
                    "size": 10,
                    "logical_potential_bytes": 10,
                    "member_ids": {path: clips[path]["id"] for path in ("a.mp4", "b.mp4")},
                }
            ],
            "logical_potential_bytes": 10,
            "metrics": {"cpu_seconds": 0, "measured_read_bytes": 0},
        },
    }


def finished():
    return {
        "end": "claimed",
        "failed": False,
        "picks": [
            {"viewed": True, "choice": "later", "ranges": []},
            {"viewed": True, "choice": "keep", "ranges": []},
            {"viewed": True, "choice": "protected", "ranges": [[1, 3]]},
        ],
    }


class OrganizerTests(unittest.TestCase):
    def test_freeze_uses_human_preference_and_versions_for_all_paths(self):
        source = comparison()
        labels = organizer.freeze("manual", source, list(source["clips"]), finished())
        ids = {clip["path"]: uid for uid, clip in labels["clips"].items()}
        self.assertEqual(
            labels["expected_exact"],
            [{"members": [ids["a.mp4"], ids["b.mp4"]], "preferred": ids["b.mp4"], "bytes": 10}],
        )
        self.assertEqual(labels["clips"][ids["c.mp4"]]["version"], "3" * 32)
        self.assertEqual(labels["clips"][ids["c.mp4"]]["good_seconds"], [[1, 3]])
        self.assertTrue(labels["clips"][ids["b.mp4"]]["protected"])
        self.assertFalse(labels["clips"][ids["a.mp4"]]["protected"])

    def test_freeze_rejects_stops_incomplete_choices_and_ranges(self):
        source = comparison()
        for change in ({"end": "stopped"}, {"end": "timeout"}, {"failed": True}, {"picks": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                organizer.freeze("manual", source, list(source["clips"]), {**finished(), **change})
        for i, change in (
            (0, {"viewed": False}),
            (0, {"choice": "keep"}),
            (0, {"choice": "reject"}),
            (0, {"ranges": [[1, 3]]}),
            (1, {"choice": "protected"}),
            (2, {"choice": "keep"}),
            (2, {"ranges": []}),
            (2, {"ranges": [[1, 5]]}),
            (2, {"ranges": [[2, 2]]}),
            (2, {"ranges": [[1, float("nan")]]}),
        ):
            with self.subTest(index=i, change=change), self.assertRaises(ValueError):
                answer = finished()
                answer["picks"][i].update(change)
                organizer.freeze("manual", source, list(source["clips"]), answer)

    def test_collect_sends_no_preferred_identity_or_cues(self):
        source = comparison()
        items = [{"path": path, **clip} for path, clip in source["clips"].items()]
        clips = [
            {"name": path, "url": f"/media/{i}", "bytes": 10}
            for i, path in enumerate(source["clips"])
        ]
        page = Mock()
        page.evaluate.side_effect = [None, None, finished()]
        with patch.object(
            organizer.observe_review, "player", return_value=nullcontext((page, items, clips))
        ):
            organizer.collect(None, None, "manual", 1, source, 10)
        intro, playlist, answer = page.evaluate.call_args_list
        self.assertEqual(
            intro.args[1], {"mode": "reference", "set": 1, "limit": 1800, "count": 3, "goal": 10}
        )
        self.assertEqual(
            playlist.args[1],
            {
                "clips": [{**clip, "group": group} for clip, group in zip(clips, (1, 1, None))],
                "cues": [],
                "elapsed": 0,
            },
        )
        self.assertEqual(answer.args, ("() => window.answer",))

    def test_trial_validates_goal_formats_and_final_rosters(self):
        sets = {
            "schema": 1,
            "command": "review-sets",
            "shared_groups": 0,
            "manual": comparison(),
            "assisted": comparison("assisted", 4),
        }

        def collect(browser, home, mode, number, source, goal, scripted):
            return organizer.freeze(mode, source, list(source["clips"]), finished())

        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            roots = {mode: base / mode for mode in organizer.MODES}
            for root in roots.values():
                root.mkdir()
            with (
                patch.object(organizer.observe_review, "scan_sets", return_value=sets),
                patch.object(organizer, "collect", side_effect=collect) as played,
                patch.object(organizer, "recheck") as recheck,
            ):
                labels = organizer.trial(base, None, roots, 10, 0, 0)
                self.assertEqual(labels["schema"], 2)
                self.assertEqual([call.args[3] for call in played.call_args_list], [1, 2])
                recheck.assert_called_once_with(base / "preflight", roots, sets)
                played.reset_mock()
                with self.assertRaises(ValueError):
                    organizer.trial(base, None, roots, 11, 0, 0)
                with (
                    patch.dict(sets["assisted"]["clips"]["c.mp4"], {"format": 2}),
                    self.assertRaises(ValueError),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                with (
                    patch.dict(sets["assisted"]["clips"]["c.mp4"], {"duration": 5}),
                    self.assertRaises(ValueError),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                with (
                    patch.dict(sets["assisted"]["exact"], {"groups": []}),
                    self.assertRaises(ValueError),
                ):
                    organizer.trial(base, None, roots, 10, 0, 0)
                played.assert_not_called()
                recheck.side_effect = lambda *args: (roots["manual"] / "changed").touch()
                with self.assertRaises(ValueError):
                    organizer.trial(base, None, roots, 10, 0, 0)

    def test_output_is_private_and_exclusive(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            root = base / "source"
            root.mkdir()
            roots = {"manual": root}
            alias = base / "alias"
            alias.symlink_to(root, target_is_directory=True)
            repo = Path(organizer.__file__).resolve().parents[1]
            for output in (alias / "labels.json", repo / "labels.json"):
                with self.assertRaises(ValueError):
                    organizer.output_path(output, roots)
            target = organizer.output_path(base / "labels.json", roots)
            with organizer.destination(target, roots) as publish:
                publish({"schema": 2})
            self.assertEqual(set(base.iterdir()), {root, alias, target})
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(json.loads(target.read_text()), {"schema": 2})
            with (
                self.assertRaises(FileExistsError),
                organizer.destination(target, roots) as publish,
            ):
                publish({"schema": 1})
            self.assertEqual(json.loads(target.read_text()), {"schema": 2})
            dangling = base / "dangling"
            dangling.symlink_to(root / "outside")
            with self.assertRaises(FileExistsError):
                organizer.output_path(dangling, roots)
            self.assertFalse((root / "outside").exists())

    def test_destination_refuses_redirected_or_replaced_ancestor(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            roots = {"manual": base / "source"}
            roots["manual"].mkdir()
            (roots["manual"] / "private").mkdir()
            ancestor = base / "reports"
            parent = ancestor / "private"
            parent.mkdir(parents=True)
            target = parent / "labels.json"
            for redirect in (True, False):
                with (
                    self.subTest(redirect=redirect),
                    organizer.destination(target, roots) as publish,
                ):
                    moved = base / "moved"
                    ancestor.rename(moved)
                    if redirect:
                        ancestor.symlink_to(roots["manual"], target_is_directory=True)
                    else:
                        parent.mkdir(parents=True)
                    with self.assertRaises((OSError, ValueError)):
                        publish({"schema": 2})
                    self.assertFalse(target.exists())
                    self.assertFalse((moved / "private" / "labels.json").exists())
                    if redirect:
                        ancestor.unlink()
                    else:
                        parent.rmdir()
                        ancestor.rmdir()
                    moved.rename(ancestor)

    def test_failed_partial_write_leaves_no_worksheet_or_staging_file(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            target = base / "labels.json"

            def partial_write(data):
                fd = staged.call_args.args[0]
                organizer.os.write(fd, data[:5])
                raise OSError(errno.ENOSPC, "disk is full")

            with (
                organizer.destination(target, {}) as publish,
                patch.object(organizer.os, "fdopen") as staged,
                self.assertRaises(OSError) as error,
            ):
                staged.return_value.__enter__.return_value.write.side_effect = partial_write
                publish({"schema": 2})
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            self.assertEqual(list(base.iterdir()), [])

    def test_fsync_failure_leaves_no_worksheet_or_staging_file(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            with (
                organizer.destination(base / "labels.json", {}) as publish,
                patch.object(organizer.os, "fsync", side_effect=OSError(errno.EIO, "sync failed")),
                self.assertRaises(OSError),
            ):
                publish({"schema": 2})
            self.assertEqual(list(base.iterdir()), [])

    def test_parent_change_after_write_prevents_publication(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            parent = base / "reports"
            parent.mkdir()
            target = parent / "labels.json"
            moved = base / "moved"

            def replace_parent(fd):
                parent.rename(moved)
                parent.mkdir()

            with (
                organizer.destination(target, {}) as publish,
                patch.object(organizer.os, "fsync", side_effect=replace_parent),
                self.assertRaises(ValueError),
            ):
                publish({"schema": 2})
            self.assertEqual(list(parent.iterdir()), [])
            self.assertEqual(list(moved.iterdir()), [])

    def test_worksheet_created_during_publication_is_preserved(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            target = base / "labels.json"
            link = os.link

            def install_competing_file(src, dst, **kwargs):
                target.write_bytes(b"another worksheet")
                link(src, dst, **kwargs)

            with (
                organizer.destination(target, {}) as publish,
                patch.object(organizer.os, "link", side_effect=install_competing_file),
                self.assertRaises(FileExistsError),
            ):
                publish({"schema": 2})
            self.assertEqual(target.read_bytes(), b"another worksheet")
            self.assertEqual(list(base.iterdir()), [target])

    def test_replacement_staging_file_is_neither_published_nor_removed(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            target = base / "labels.json"
            staged = base / ".worksheet-test.tmp"

            def replace_staged(fd):
                staged.unlink()
                staged.write_bytes(b"unrelated file")

            with (
                organizer.destination(target, {}) as publish,
                patch.object(organizer.secrets, "token_hex", return_value="test"),
                patch.object(organizer.os, "fsync", side_effect=replace_staged),
                self.assertRaises(ValueError),
            ):
                publish({"schema": 2})
            self.assertEqual(staged.read_bytes(), b"unrelated file")
            self.assertEqual(list(base.iterdir()), [staged])

    def test_cli_defaults_and_generated_check_publishes_nothing(self):
        playwright = ModuleType("playwright")
        sync_api = ModuleType("playwright.sync_api")
        pw = Mock()
        sync_api.sync_playwright = lambda: nullcontext(pw)
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            roots = {mode: base / mode for mode in organizer.MODES}
            for root in roots.values():
                root.mkdir()
            target = base / "labels.json"
            args = ["label_review", str(roots["manual"]), str(roots["assisted"])]
            args.extend(["--goal-bytes", "10", "--output", str(target)])
            modules = {"playwright": playwright, "playwright.sync_api": sync_api}
            with (
                patch.dict("sys.modules", modules),
                patch.object(organizer, "trial_directory", return_value=nullcontext(base)),
                patch.object(organizer, "trial", return_value={"schema": 2}) as trial,
                patch("sys.argv", args),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                organizer.main()
                self.assertEqual(trial.call_args.args[-3:], (10, 0, 0))
                self.assertEqual(stdout.getvalue(), "Private worksheet saved.\n")
                self.assertEqual(json.loads(target.read_text()), {"schema": 2})
                with (
                    patch("sys.argv", ["label_review", "--check"]),
                    patch.object(
                        organizer.observe_review,
                        "example",
                        return_value=({"goal_bytes": 10, "max_byte_difference": 0}, roots),
                    ),
                    patch.object(organizer, "save") as save,
                ):
                    organizer.main()
                    self.assertTrue(trial.call_args.kwargs["scripted"])
                    save.assert_not_called()
                with (
                    patch("sys.argv", ["label_review", "--check", "--max-byte-difference", "0"]),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    organizer.main()
