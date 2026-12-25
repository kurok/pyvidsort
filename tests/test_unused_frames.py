"""Saved reference frames that no listed clip uses, with generated recordings."""

import io
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, previews, references, unused_frames
from pyvidsort.cli import main
from tools.fixtures import generate

NAMES = ("changed.mp4", "gone.mp4", "stays.mp4")


def contents(folder):
    return {path.name: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@unittest.skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg"), "Requires FFmpeg")
class UnusedFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        generate(Path(temp.name) / "card")
        cls.clip = (Path(temp.name) / "card/a/001.mp4").read_bytes()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home, self.previews = self.base / "work", self.base / "work/previews"
        self.root = self.card("USB", *NAMES)
        self.ids = self.listed()
        self.frames = {name: self.save(name) for name in NAMES}

    def card(self, volume, *names):
        root = self.base / volume
        root.mkdir()
        for name in names:
            (root / name).write_bytes(self.clip)
        self.scan(root, volume)
        return root

    def terminal(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(result, code, (out.getvalue(), err.getvalue()))
        return out.getvalue() + err.getvalue()

    def cli(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            result = main([*map(str, args), "--work-dir", str(self.home), "--json"])
        self.assertEqual(result, code, out.getvalue())
        return json.loads(out.getvalue())

    def scan(self, root=None, volume="USB", *args, code=0):
        command = ["scan", root or self.root, "-r", "--volume", volume, "--profile", "light"]
        return self.cli(*command, *args, code=code)

    def listed(self):
        items = self.cli("find", "--include-offline")["items"]
        return {item["path"]: item["id"] for item in items}

    def save(self, name, uid=None):
        uid = uid or self.listed()[name]
        return Path(self.cli("reference", uid, "--at", 1)["reference"])

    def unsign(self, frame):
        """Turn a frame into one of an earlier pyvidsort, which did not name the clip."""
        with patch.object(unused_frames, "sign", lambda jpeg, item, root: jpeg):
            self.save(None, frame.name[len("reference-") : -len(".preview")])
        self.assertNotIn(unused_frames.MARK, frame.read_bytes())

    def edit(self):
        """Change one clip and delete another one, then scan."""
        with (self.root / "changed.mp4").open("ab") as f:
            f.write(b"edited")
        (self.root / "gone.mp4").unlink()
        self.scan()

    def preview(self, *args):
        return self.cli("cache", "prune", "--unused-frames", *args)

    def apply(self, revision, code=0):
        args = ["--apply", "--approved-revision", revision]
        return self.cli("cache", "prune", "--unused-frames", *args, code=code)

    def names(self, report):
        return {Path(frame["file"]).name for frame in report["frames"]}

    def test_changed_and_deleted_clips(self):
        before = self.cli("catalog", "stats")
        self.assertEqual([before[key] for key in unused_frames.FIELDS], [0] * 5)
        self.assertEqual(self.preview()["frames"], [])
        self.edit()
        size = sum(self.frames[name].stat().st_size for name in ("changed.mp4", "gone.mp4"))
        stats = self.cli("catalog", "stats")
        self.assertEqual([stats[key] for key in unused_frames.FIELDS], [2, size, 0, 0, 0])
        self.assertEqual(stats["saved_frames"], 3)
        text = self.terminal("catalog", "stats")
        self.assertIn(f"Of these, frames that no listed clip uses: 2, {size:,} bytes", text)
        redacted = self.terminal("catalog", "stats", "--redact")
        self.assertEqual(json.loads(redacted)["unused_frame_bytes"], size)

        videos, pictures = contents(self.root), contents(self.previews)
        report = self.preview("--preview")
        self.assertEqual((report["applied"], report["unused_frame_bytes"]), (False, size))
        found = {frame["path"]: frame for frame in report["frames"]}
        self.assertEqual(set(found), {"changed.mp4", "gone.mp4"})
        self.assertEqual({frame["volume"] for frame in report["frames"]}, {"USB"})
        self.assertEqual(found["changed.mp4"]["current_id"], self.listed()["changed.mp4"])
        self.assertIsNone(found["gone.mp4"]["current_id"])
        self.assertEqual(found["gone.mp4"]["file"], str(self.frames["gone.mp4"]))
        text = self.terminal("cache", "prune", "--unused-frames")
        self.assertIn(f"Found 2 saved reference frames that no listed clip uses, {size:,}", text)
        self.assertIn("'changed.mp4' on 'USB': another version or another clip is now", text)
        # The copied commands must work on the same catalog.
        save = f"pyvidsort reference {self.listed()['changed.mp4']} --work-dir {self.home}"
        self.assertIn("For a new frame: " + save, text)
        self.assertIn("'gone.mp4' on 'USB': not in the list", text)
        self.assertIn("Nothing was deleted. To delete exactly these: pyvidsort cache prune", text)
        self.assertIn(f"--apply --approved-revision {report['revision']}", text)
        self.assertIn(f"--unused-frames --work-dir {self.home} --apply", text)
        self.assertEqual(contents(self.previews), pictures)

        # A look at the frames does not make them the ones that a person viewed last.
        os.utime(self.frames["gone.mp4"], (1000, 1000))
        self.preview()
        self.assertEqual(self.frames["gone.mp4"].stat().st_atime, 1000)

        review = (self.home / "review.sqlite").read_bytes()
        done = self.apply(report["revision"])
        self.assertEqual((done["pruned_frames"], done["pruned_bytes"]), (2, size))
        self.assertEqual((done["unused_frames"], done["saved_frames"]), (0, 1))
        self.assertEqual(list(contents(self.previews)), [self.frames["stays.mp4"].name])
        self.assertEqual(
            self.frames["stays.mp4"].read_bytes(), pictures[self.frames["stays.mp4"].name]
        )
        self.assertEqual(contents(self.root), videos)
        self.assertEqual((self.home / "review.sqlite").read_bytes(), review)

    def test_apply_needs_the_preview_and_text_says_what_was_deleted(self):
        self.edit()
        for args in (
            ["--apply"],
            ["--approved-revision", "a"],
            ["--preview", "--approved-revision", "a"],
        ):
            with self.subTest(args=args):
                self.cli("cache", "prune", "--unused-frames", *args, code=2)
        # A revision alone is refused also if it is the right one.
        right = ["--approved-revision", self.preview()["revision"]]
        report = self.cli("cache", "prune", "--unused-frames", *right, code=2)
        self.assertIn("Use --apply together with", report["errors"][0]["error"])
        # Without the option, these words must not start the other prune.
        for args in (
            ["--preview"],
            ["--apply"],
            ["--approved-revision", "a"],
            ["--same-recording"],
        ):
            with self.subTest(args=args):
                self.cli("cache", "prune", *args, code=2)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            main(["cache", "prune", "--unused-frames", "--max-mib", "0"])
        self.assertEqual(len(contents(self.previews)), 3)
        code = self.preview()["revision"]
        args = ["--unused-frames", "--apply", "--approved-revision", code]
        text = self.terminal("cache", "prune", *args)
        self.assertIn("Deleted 2 saved reference frames that no listed clip uses", text)
        self.assertNotIn("Nothing was deleted", text)
        self.assertEqual(len(contents(self.previews)), 1)

    def test_disconnected_drive(self):
        other = self.card("Other", "away.mp4")
        frame = self.save("away.mp4")
        self.unsign(frame)
        self.edit()
        other.rename(self.base / "unplugged")
        self.root.rename(self.base / "unplugged too")
        report = self.preview()
        self.assertEqual({row["path"] for row in report["frames"]}, {"changed.mp4", "gone.mp4"})
        self.apply(report["revision"])
        self.assertTrue(frame.exists())
        self.assertTrue(self.frames["stays.mp4"].exists())
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            found = self.cli("find", "--offline-only", "--references")["items"]
        self.assertEqual({i["path"] for i in found if "reference" in i}, {"away.mp4", "stays.mp4"})

    def test_a_scan_that_did_not_finish_proves_nothing(self):
        self.edit()
        with patch("pyvidsort.scan.inventory", side_effect=OSError("unplugged")):
            self.scan(code=1)
        report = self.preview()
        self.assertEqual((report["frames"], report["unclear_frames"]), ([], 2))
        self.assertIn("did not finish. Scan it again", report["kept"][0]["reason"])
        self.assertNotIn("revision", report)
        self.assertEqual(self.cli("catalog", "stats")["unclear_frames"], 2)
        self.assertIn("Kept 2 frames", self.terminal("cache", "prune", "--unused-frames"))
        # Another volume says nothing about a frame that names its clip.
        self.scan()
        self.card("Other", "away.mp4")
        self.save("away.mp4")
        (self.base / "Other/away.mp4").unlink()
        self.scan(self.base / "Other", "Other")
        with patch("pyvidsort.scan.inventory", side_effect=OSError("unplugged")):
            self.scan(self.base / "Other", "Other", code=1)
        report = self.preview()
        self.assertEqual({row["path"] for row in report["frames"]}, {"changed.mp4", "gone.mp4"})
        self.assertEqual(report["unclear_frames"], 1)

    def test_retired_volume(self):
        """Its drive is gone, so the advice must not ask for a scan now."""
        away = self.base / "away"
        self.root.rename(away)
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch("builtins.input", return_value="RETIRE USB"),
        ):
            words = ["catalog", "retire", "--volume", "USB", "--apply"]
            self.assertEqual(main([*words, "--work-dir", str(self.home)]), 0, out.getvalue())
        report = self.preview()
        self.assertEqual((report["frames"], report["unclear_frames"]), ([], 3))
        reasons = {row["reason"] for row in report["kept"]}
        self.assertEqual(reasons, {unused_frames.RETIRED.format("'USB'")})
        shown = self.terminal("cache", "prune", "--unused-frames")
        self.assertNotIn("Scan that drive again", shown)
        # The advice works. The frames belong to listed clips again.
        away.rename(self.root)
        self.scan()
        report = self.preview()
        self.assertEqual((report["frames"], report["unclear_frames"]), ([], 0))

    def test_lost_catalog(self):
        self.cli("tag", "add", self.ids["gone.mp4"], "--tag", "boat")
        self.unsign(self.frames["stays.mp4"])
        (self.home / "catalog.sqlite").unlink()
        report = self.preview()
        self.assertEqual((report["frames"], report["unclear_frames"]), ([], 2))
        self.assertEqual(report["unnamed_frames"], 1)
        # Another drive comes back first. Nobody knows yet what is on the first one.
        self.card("Other", "away.mp4")
        report = self.preview()
        self.assertEqual(report["frames"], [])
        reasons = {row["reason"] for row in report["kept"]}
        self.assertEqual(reasons, {unused_frames.UNNAMED, unused_frames.UNKNOWN.format("'USB'")})
        self.scan()
        report = self.preview()
        self.assertEqual((report["frames"], report["kept"]), ([], []))

    def test_lost_catalog_with_frames_that_name_no_clip(self):
        """The frames that people have today are like this."""
        for labeled in (False, True):
            with self.subTest(labeled=labeled):
                name = f"Other {labeled}"
                other = self.card(name, "away.mp4")
                away = self.save("away.mp4")
                for frame in (away, *self.frames.values()):
                    if frame.exists():
                        self.unsign(frame)
                if labeled:
                    self.cli("tag", "add", self.ids["stays.mp4"], "--tag", "boat")
                (self.home / "catalog.sqlite").unlink()
                unplugged = other.rename(self.base / "unplugged")
                self.scan()
                report = self.preview()
                self.assertEqual((report["frames"], report["unnamed_frames"]), ([], 1))
                self.assertEqual(report["unnamed_frame_bytes"], away.stat().st_size)
                self.assertEqual(self.cli("catalog", "stats")["unnamed_frames"], 1)
                text = self.terminal("cache", "prune", "--unused-frames")
                self.assertIn("do not say which clip they show", text)
                self.assertIn(f"pyvidsort cache prune --max-mib 0 --work-dir {self.home}", text)
                self.assertNotIn("--apply", text)
                unplugged.rename(other)
                self.scan(other, name)
                self.assertEqual(self.preview()["kept"], [])
                found = self.cli("find", "--references")["items"]
                self.assertIn(str(away), {item.get("reference") for item in found})
                away.unlink()
                (self.home / "catalog.sqlite").unlink()
                self.scan()

    def test_damaged_catalog_entry(self):
        self.edit()
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE clips SET stamp='[1' WHERE path='stays.mp4'")
        report = self.preview()
        self.assertEqual({row["path"] for row in report["frames"]}, {"changed.mp4", "gone.mp4"})
        self.assertIn("'stays.mp4' is damaged. Scan 'USB'", report["kept"][0]["reason"])
        self.scan()
        self.assertEqual(self.preview()["unclear_frames"], 0)
        self.assertEqual(self.listed()["stays.mp4"], self.ids["stays.mp4"])

    def test_frames_of_an_earlier_version(self):
        self.cli("tag", "add", self.ids["gone.mp4"], "--tag", "boat")
        for name in ("changed.mp4", "gone.mp4"):
            self.unsign(self.frames[name])
        self.edit()
        # Only the labels prove which clip a frame shows.
        report = self.preview()
        self.assertEqual([row["path"] for row in report["frames"]], ["gone.mp4"])
        self.assertEqual((report["unnamed_frames"], report["unclear_frames"]), (1, 0))
        with patch.object(unused_frames.versions, "used", side_effect=sqlite3.DatabaseError):
            broken = self.preview()
        self.assertEqual((broken["frames"], broken["unclear_frames"]), ([], 2))
        self.assertEqual(broken["kept"][0]["reason"], unused_frames.NO_LABELS)
        # Labels of an even earlier version do not say which file they belong to.
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            saved = db.execute("SELECT * FROM versions").fetchall()
            db.execute("DROP TABLE versions")
        report = self.preview()
        self.assertEqual((report["frames"], report["unclear_frames"]), ([], 1))
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.execute(unused_frames.versions.TABLE)
            db.executemany("INSERT INTO versions VALUES (?,?,?,?,?,?)", saved)
        report = self.apply(self.preview()["revision"])
        self.assertEqual((report["pruned_frames"], report["unnamed_frames"]), (1, 1))
        self.assertTrue(self.frames["changed.mp4"].exists())

    def test_lost_labels(self):
        """Without the labels, a frame that does not name its clip stays. Nothing else stops."""
        clip = self.ids["changed.mp4"]
        self.unsign(self.frames["changed.mp4"])
        self.cli("decide", clip, "--protect")
        self.edit()
        labels = self.home / "review.sqlite"
        good = labels.read_bytes()
        for loss in ("missing", "empty"):
            with self.subTest(loss):
                labels.unlink(missing_ok=True)
                if loss == "empty":
                    labels.touch()
                stats = self.cli("catalog", "stats")
                self.assertEqual((stats["unused_frames"], stats["unclear_frames"]), (1, 1))
                report = self.preview()
                self.assertEqual(self.names(report), {self.frames["gone.mp4"].name})
                (kept,) = report["kept"]
                self.assertEqual(kept["reason"], unused_frames.NO_LABELS)
                self.assertEqual(labels.exists() and labels.read_bytes(), loss == "empty" and b"")
        self.apply(report["revision"])
        self.assertTrue(self.frames["changed.mp4"].exists())
        self.assertFalse(self.frames["gone.mp4"].exists())
        labels.write_bytes(good)
        self.assertEqual(self.cli("catalog", "stats")["unclear_frames"], 0)

    def test_clip_with_a_new_id_for_the_same_recording(self):
        uid = self.ids["stays.mp4"]
        self.cli("tag", "add", uid, "--tag", "boat")
        # Without a name in the frame, only the moved labels prove which clip it shows.
        self.unsign(self.frames["stays.mp4"])
        # A permission change gives a new change time, and so a new ID. The labels move.
        (self.root / "stays.mp4").chmod(0o600)
        self.assertEqual(self.scan()["labels"]["moved"], 1)
        new = self.listed()["stays.mp4"]
        self.assertNotEqual(new, uid)
        (frame,) = self.preview()["frames"]
        self.assertEqual((frame["path"], frame["current_id"]), ("stays.mp4", new))
        # The recording is there for certain, so there is nothing to warn about.
        self.assertEqual((frame["same_recording"], frame["warning"]), (True, None))
        text = self.terminal("cache", "prune", "--unused-frames")
        self.assertIn("'stays.mp4' on 'USB': now in the list with another ID", text)
        self.assertNotIn("can still exist", text)
        fresh = self.save("stays.mp4")
        self.apply(self.preview()["revision"])
        self.assertFalse(self.frames["stays.mp4"].exists())
        self.assertTrue(fresh.exists())
        (item,) = self.cli("find", "--tag", "boat")["items"]
        self.assertEqual(item["id"], new)

    def test_clip_that_returns_with_the_same_id(self):
        self.scan(None, "USB", "--exclude", "gone.mp4")
        report = self.preview()
        self.assertEqual([row["path"] for row in report["frames"]], ["gone.mp4"])
        self.assertIn("--exclude", self.terminal("cache", "prune", "--unused-frames"))
        self.scan()
        self.assertEqual(self.listed(), self.ids)
        self.apply(report["revision"], code=2)
        self.assertEqual(self.preview()["frames"], [])
        self.assertTrue(self.frames["gone.mp4"].exists())

    def test_volume_name_that_leads_to_another_folder(self):
        # The first drive is only away, so the list of the other one proves nothing.
        other = self.base / "wrong"
        other.mkdir()
        (other / "gone.mp4").write_bytes(self.clip)
        self.scan(other, "USB", "--confirm-root")
        report = self.preview()
        self.assertEqual((report["frames"], report["unclear_frames"]), ([], 3))
        self.assertEqual(
            {row["reason"] for row in report["kept"]}, {unused_frames.OTHER.format("'USB'")}
        )
        self.scan(self.root, "USB", "--confirm-root")
        self.assertEqual(self.listed(), self.ids)
        self.assertEqual(self.preview()["kept"], [])

    def test_swapped_cards_with_the_same_numbers(self):
        """macOS can give two cards the same device and folder number."""
        number = self.root.stat().st_ino
        away = self.root.rename(self.base / "ejected")
        self.root.mkdir()
        (self.root / "gone.mp4").write_bytes(self.clip + b"other card")
        self.scan(None, "USB", "--confirm-root")
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE roots SET inode=?", (str(number),))
        report = self.preview()
        self.assertEqual({row["path"] for row in report["frames"]}, set(NAMES))
        # Both cards have a clip with this name, so a clip in the list proves nothing.
        self.assertEqual([r["path"] for r in report["frames"] if r["current_id"]], ["gone.mp4"])
        for row in report["frames"]:
            self.assertEqual(row["warning"], unused_frames.MAYBE_ELSEWHERE)
            self.assertIs(row["same_recording"], False)
        text = self.terminal("cache", "prune", "--unused-frames")
        self.assertEqual(text.count("The clip can still exist, see the warning"), 3)
        warning = "Warning for 3 of these frames: This clip can still exist: on another card"
        self.assertLess(text.index(warning), text.index("To delete exactly these"))
        self.assertIn("--same-recording", text)
        self.assertEqual(self.preview("--same-recording")["frames"], [])
        shutil.rmtree(self.root)
        away.rename(self.root)
        self.scan()
        self.assertEqual(self.listed(), self.ids)
        self.assertEqual(self.preview()["frames"], [])

    def test_labels_that_moved_to_a_version_that_is_gone(self):
        self.cli("tag", "add", self.ids["stays.mp4"], "--tag", "boat")
        self.unsign(self.frames["stays.mp4"])
        moved = self.root.rename(self.base / "USB-1")
        self.assertEqual(self.scan(moved, "USB", "--confirm-root")["labels"]["moved"], 1)
        rows = {row["path"]: row for row in self.preview("--same-recording")["frames"]}
        self.assertIn("stays.mp4", rows)
        # Another clip takes the place of the one that got the labels.
        other = self.base / "other"
        other.mkdir()
        (other / "stays.mp4").write_bytes(self.clip + b"other")
        self.scan(other, "USB", "--confirm-root")
        self.assertEqual(self.preview("--same-recording")["frames"], [])
        kept = {Path(row["file"]).name: row["reason"] for row in self.preview()["kept"]}
        name = self.frames["stays.mp4"].name
        self.assertEqual(kept[name], unused_frames.OTHER.format("'USB'"))
        moved.rename(self.root)
        self.scan(self.root, "USB", "--confirm-root")
        self.assertEqual(self.listed(), self.ids)

    def test_same_file(self):
        old = [1, 2, 3, 4, 5, 1]
        for place, same in enumerate((True, False, False, False, True, True)):
            with self.subTest(place=place):
                now = [value + (index == place) for index, value in enumerate(old)]
                found = unused_frames.same_file(json.dumps(old), json.dumps(now))
                self.assertIs(found, same)
        self.assertIs(unused_frames.same_file(json.dumps(old), None), False)
        self.assertIs(unused_frames.same_file(None, None), False)

    def test_approval_depends_on_the_warnings(self):
        (self.root / "stays.mp4").chmod(0o600)
        self.scan()
        (row,) = self.preview()["frames"]
        self.assertIsNone(row["warning"])
        code = self.preview()["revision"]
        # The same frame, approved with and without the option.
        only = self.preview("--same-recording")["revision"]
        self.assertNotEqual(only, code)
        self.apply(only, code=2)
        with (self.root / "stays.mp4").open("ab") as f:
            f.write(b"edited")
        self.scan()
        (row,) = self.preview()["frames"]
        self.assertIsNotNone(row["warning"])
        self.assertIn("Nothing was deleted", self.apply(code, code=2)["errors"][0]["error"])
        self.assertTrue(self.frames["stays.mp4"].exists())

    def test_only_frames_of_the_same_recording(self):
        (self.root / "changed.mp4").chmod(0o600)
        (self.root / "gone.mp4").unlink()
        self.scan()
        everything = self.preview()
        same = {row["path"]: row["same_recording"] for row in everything["frames"]}
        self.assertEqual(same, {"changed.mp4": True, "gone.mp4": False})
        report = self.preview("--same-recording")
        self.assertEqual([row["path"] for row in report["frames"]], ["changed.mp4"])
        self.assertEqual((report["unused_frames"], report["not_shown"]), (2, 1))
        text = self.terminal("cache", "prune", "--unused-frames", "--same-recording")
        self.assertIn("Not shown because of --same-recording: 1 other", text)
        self.assertIn(f"--unused-frames --same-recording --work-dir {self.home} --apply", text)
        only = ["cache", "prune", "--unused-frames", "--same-recording", "--apply"]
        self.cli(*only, "--approved-revision", everything["revision"], code=2)
        self.assertEqual(len(contents(self.previews)), 3)
        done = self.cli(*only, "--approved-revision", report["revision"])
        self.assertEqual((done["pruned_frames"], done["unused_frames"]), (1, 1))
        self.assertTrue(self.frames["gone.mp4"].exists())
        self.assertFalse(self.frames["changed.mp4"].exists())

    def test_drive_with_another_device_number(self):
        """The same file has the other numbers. For a missing clip, nothing proves the drive."""
        root = {"inode": self.root.stat().st_ino}
        for uid, name in (("a" * 32, "stays.mp4"), ("b" * 32, "gone.mp4")):
            stamp = json.loads(catalog.stamp((self.root / name).stat()))
            stamp[0] += 1
            item = {"id": uid, "volume": "USB", "path": name, "stamp": json.dumps(stamp)}
            jpeg = unused_frames.sign(self.frames[name].read_bytes()[:2] + b"\xff\xd9", item, root)
            (self.previews / references.filename(uid)).write_bytes(jpeg)
        self.edit()
        report = self.preview()
        self.assertEqual({row["path"] for row in report["frames"]}, set(NAMES))
        (kept,) = report["kept"]
        self.assertIn("b" * 32, kept["file"])
        self.assertEqual(kept["reason"], unused_frames.OTHER.format("'USB'"))

    def test_foreign_files_and_links(self):
        self.edit()
        jpeg = self.frames["gone.mp4"].read_bytes()
        own = self.previews / ("sample-" + "b" * 64 + ".preview")
        partial = self.previews / ("c" * 32 + ".partial.preview")
        for path in (own, partial, self.previews / "holiday.jpg", self.previews / "my.preview"):
            path.write_bytes(jpeg)
        fake = self.previews / references.filename("d" * 32)
        fake.write_bytes(b"notes of a person")
        large = self.previews / references.filename("e" * 32)
        large.write_bytes(jpeg[:-2] + bytes(previews.MAX_JPEG) + jpeg[-2:])
        target = self.base / "private.jpg"
        target.write_bytes(jpeg)
        (self.previews / references.filename("1" * 32)).symlink_to(target)
        os.link(target, self.previews / references.filename("2" * 32))
        (self.previews / references.filename("3" * 32)).mkdir()
        kept = {p.name for p in self.previews.iterdir()}
        kept -= {self.frames["changed.mp4"].name, self.frames["gone.mp4"].name}
        report = self.preview()
        self.assertEqual({row["path"] for row in report["frames"]}, {"changed.mp4", "gone.mp4"})
        self.assertEqual(
            {(Path(row["file"]).name, row["reason"]) for row in report["kept"]},
            {(fake.name, unused_frames.NOT_OURS), (large.name, unused_frames.NOT_OURS)},
        )
        self.apply(report["revision"])
        self.assertEqual({p.name for p in self.previews.iterdir()}, kept)
        self.assertEqual(target.read_bytes(), jpeg)

    def test_unreadable_frame(self):
        self.edit()
        real, name = unused_frames.read, self.frames["gone.mp4"].name

        def read(folder, file, info):
            if file == name:
                raise PermissionError(13, "Permission denied")
            return real(folder, file, info)

        with patch.object(unused_frames, "read", read):
            stats = self.cli("catalog", "stats")
            report = self.preview()
        self.assertEqual((stats["unused_frames"], stats["unclear_frames"]), (1, 1))
        self.assertEqual([row["path"] for row in report["frames"]], ["changed.mp4"])
        self.assertEqual(report["kept"][0]["reason"], unused_frames.UNREAD)

    def test_linked_folder(self):
        self.edit()
        outside = self.previews.rename(self.base / "elsewhere")
        self.previews.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.preview()["frames"], [])
        self.assertEqual(self.cli("catalog", "stats")["unused_frames"], 0)
        self.assertEqual(len(contents(outside)), 3)

    def test_change_between_preview_and_removal(self):
        self.edit()
        code = self.preview()["revision"]
        frame = self.frames["gone.mp4"]
        jpeg = frame.read_bytes()
        # Same size and time, other content.
        info = frame.stat()
        frame.write_bytes(jpeg[:-3] + bytes([jpeg[-3] ^ 1]) + jpeg[-2:])
        os.utime(frame, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertIn("Nothing was deleted", self.apply(code, code=2)["errors"][0]["error"])
        self.assertEqual(len(contents(self.previews)), 3)
        frame.write_bytes(jpeg)
        self.assertEqual(self.preview()["revision"], code)
        # One more unused frame than in the preview.
        (self.root / "stays.mp4").unlink()
        self.scan()
        self.apply(code, code=2)
        self.assertEqual(len(contents(self.previews)), 3)

    def test_change_during_the_removal(self):
        self.edit()
        code = self.preview()["revision"]
        victim, other = self.frames["gone.mp4"], self.frames["changed.mp4"]
        delete = unused_frames.delete

        def swap(folder, frame):
            if frame.name == victim.name:
                (self.base / "new").write_bytes(b"other")
                (self.base / "new").replace(victim)
            delete(folder, frame)

        with patch.object(unused_frames, "delete", swap):
            report = self.apply(code, code=1)
        self.assertEqual(victim.read_bytes(), b"other")
        self.assertFalse(other.exists())
        self.assertEqual((report["status"], report["pruned_frames"]), ("partial", 1))
        self.assertEqual([error["path"] for error in report["errors"]], [str(victim)])
        self.assertEqual(
            {row["path"]: row["deleted"] for row in report["frames"]},
            {"gone.mp4": False, "changed.mp4": True},
        )

    def test_interruption_reports_what_was_deleted(self):
        self.edit()
        code = self.preview()["revision"]
        delete = unused_frames.delete

        def press(folder, frame):
            signal.raise_signal(signal.SIGINT)
            delete(folder, frame)

        handler = signal.getsignal(signal.SIGINT)
        with patch.object(unused_frames, "delete", press):
            report = self.apply(code, code=130)
        self.assertEqual(signal.getsignal(signal.SIGINT), handler)
        self.assertEqual((report["pruned_frames"], report["unused_frames"]), (1, 1))
        self.assertEqual([row["deleted"] for row in report["frames"]], [True, False])
        for row in report["frames"]:
            self.assertEqual(Path(row["file"]).exists(), not row["deleted"])
        self.assertIn("Interrupted. 1 unused", report["errors"][0]["error"])
        with patch.object(unused_frames, "delete", press):
            args = ["--unused-frames", "--apply", "--approved-revision", self.preview()["revision"]]
            text = self.terminal("cache", "prune", *args, code=130)
        self.assertIn("Deleted 1 saved reference frame that", text)
        self.assertIn("Interrupted. 0 unused", text)
        self.assertNotIn("probe", text)

    def test_interruption_outside_the_removal(self):
        with patch.object(catalog, "connect", side_effect=KeyboardInterrupt):
            text = self.terminal("cache", "prune", "--unused-frames", code=130)
        self.assertIn("Some pictures can be deleted already", text)
        handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            with unused_frames.interrupts():
                self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGINT, handler)

    def test_failed_count_after_the_removal(self):
        self.edit()
        code = self.preview()["revision"]
        with patch.object(catalog, "cache", side_effect=OSError("lost")):
            report = self.apply(code, code=1)
        self.assertEqual((report["pruned_frames"], len(contents(self.previews))), (2, 1))
        self.assertIn("Could not count the saved pictures", report["errors"][0]["error"])

    def test_read_refuses_another_file(self):
        frame = self.frames["gone.mp4"]
        jpeg, info = frame.read_bytes(), frame.stat()
        with unused_frames.opened(self.home) as folder:
            self.assertEqual(unused_frames.read(folder, frame.name, info)[0], jpeg)
            frame.write_bytes(jpeg)
            os.utime(frame, (1, 1))
            with self.assertRaisesRegex(OSError, "changed during the check"):
                unused_frames.read(folder, frame.name, info)
            # A link to the very file that was checked.
            target = frame.rename(self.base / "target")
            info = target.stat()
            frame.symlink_to(target)
            with self.assertRaises(OSError):
                unused_frames.read(folder, frame.name, info)
            frame.unlink()
            os.mkfifo(frame)
            handler = signal.signal(signal.SIGALRM, lambda *_: self.fail("The open waits."))
            signal.alarm(5)
            try:
                with self.assertRaisesRegex(OSError, "changed during the check"):
                    unused_frames.read(folder, frame.name, info)
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, handler)

    def test_revision_covers_names_and_contents(self):
        frame = unused_frames.Frame("a", None, "1", "USB", "a.mp4", None, False)
        codes = {
            unused_frames.revision(frames)
            for frames in ([], [frame], [frame._replace(name="b")], [frame._replace(digest="2")])
        }
        self.assertEqual(len(codes), 4)

    def test_other_commands_keep_unused_frames(self):
        self.edit()
        volume = ["--volume", "USB", "--cache-mib", 0]
        self.scan(None, "USB", "--cache-mib", "0")
        for command in (["duplicates", *volume], ["analyze", *volume]):
            with self.subTest(command=command[0]):
                self.cli(*command)
                self.assertEqual(self.cli("catalog", "stats")["unused_frames"], 2)
        self.save("stays.mp4")
        self.assertEqual(len(contents(self.previews)), 3)

    def test_picture_names_its_clip_and_stays_a_picture(self):
        frame = self.frames["gone.mp4"]
        jpeg, uid = frame.read_bytes(), self.ids["gone.mp4"]
        self.assertEqual(unused_frames.signed(jpeg, uid)[:2], ("USB", "gone.mp4"))
        stamp = catalog.stamp((self.root / "gone.mp4").stat())
        self.assertIsNone(unused_frames.signed(jpeg, "a" * 32))
        self.unsign(frame)
        plain = frame.read_bytes()
        item = {"id": uid, "volume": "USB", "path": "gone.mp4", "stamp": stamp}
        root = {"inode": self.root.stat().st_ino}
        self.assertEqual(unused_frames.sign(plain, item, root), jpeg)
        self.assertIsNone(unused_frames.signed(plain, uid))
        # The first part of the file, with the format, stays the first one.
        self.assertEqual(jpeg[:11], plain[:11])
        pixels = []
        for data in (plain, jpeg):
            path = self.base / "picture.jpg"
            path.write_bytes(data)
            pixels.append(self.decode(path))
        self.assertEqual(*pixels)
        self.assertTrue(pixels[0])
        for text in (b"\xff", b"[]", b'{"id":"%s"}' % uid.encode()):
            part = unused_frames.MARK + text
            broken = b"\xff\xd8\xff\xfe" + (len(part) + 2).to_bytes(2, "big") + part + b"\xff\xd9"
            self.assertIsNone(unused_frames.signed(broken, uid))
        self.assertIsNone(unused_frames.signed(b"\xff\xd8\xff\xfe\0\0\xff\xd9", uid))
        self.assertEqual(unused_frames.sign(plain, {**item, "path": "x" * 70_000}, root), plain)

    def decode(self, path):
        command = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-"]
        return subprocess.run(command, check=True, capture_output=True).stdout
