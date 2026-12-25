"""A folder that is mounted twice below the scan folder shows each file under two paths."""

import json
import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, library, plans, visual, web_plans
from pyvidsort.duplicates import duplicates
from pyvidsort.purge import Purge
from pyvidsort.resources import Budget
from pyvidsort.review import CleanupGuards, Session, Stale
from pyvidsort.scan import describe_unlisted
from tests import test_plans, test_second_mount
from tests.test_purge import confirmation

BOTH = {"v/b.mp4": ["same file as 'w/b.mp4'"], "w/b.mp4": ["same file as 'v/b.mp4'"]}


@contextmanager
def seen_as_folder(name, device=0):
    """Let the scan see a link as a folder. Its files are then those of a second mount.

    A link with the name of a clip looks like a second mount of one file in the same way.
    """
    walk, stat = os.fwalk, os.stat

    def follow(path, *, dir_fd=None, follow_symlinks=True):
        if dir_fd is None or path != name:
            return stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        info = stat(path, dir_fd=dir_fd)
        return test_second_mount.on_drive(info, info.st_dev + device)

    def enter(top, *, follow_symlinks, **options):
        return walk(top, follow_symlinks=True, **options)

    with patch.object(os, "fwalk", enter), patch.object(os, "stat", follow):
        yield


class SameFileTests(unittest.TestCase):
    """T has the folder v. The link w stands for a second mount of v inside T."""

    invoke = test_plans.PlanTests.invoke
    approve = test_plans.PlanTests.approve
    mark = test_second_mount.SecondMountTests.mark
    decide = test_second_mount.SecondMountTests.decide

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.home, self.root, self.plan = base / "work", base / "media", base / "work" / "t.json"
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        self.start()

    def start(self, names="abc"):
        """Equal clips in v, a second mount of v at w, and no saved decisions."""
        with self.db:
            self.db.execute("DELETE FROM roots")
            self.db.execute("DELETE FROM clips")
        for name in ("review.sqlite", "label-record.sqlite", "cleanup.sqlite", "plans.sqlite"):
            (self.home / name).unlink(missing_ok=True)
        shutil.rmtree(self.root, ignore_errors=True)
        (self.root / "v").mkdir(parents=True)
        for name in names:
            (self.root / "v" / f"{name}.mp4").write_bytes(b"0123456789")
        self.clip = self.root / "v" / "b.mp4"
        self.link = self.root / "w"
        self.link.symlink_to(self.root / "v", target_is_directory=True)

    def scan(self, *options, device=0, linked="w"):
        with seen_as_folder(linked, device):
            return self.invoke(
                "scan", self.root, "-r", "--volume", "T", "--profile", "inventory", *options
            )

    def scan_before(self, *options):
        """Scan as a version that did not mark these paths."""
        with patch.object(catalog, "same_files", return_value=[]):
            report = self.scan(*options)
        self.assertNotIn("w/b.mp4", report["protected"])

    def protections(self):
        rows = self.db.execute("SELECT path,protections FROM clips")
        return {path: json.loads(reasons) for path, reasons in rows}

    def tag(self, *options, path="w/b.mp4"):
        uid = self.invoke("find", "--volume", "T", "--path", path)["items"][0]["id"]
        self.invoke("tag", "add", uid, *options)

    def kinds(self):
        """Every way to protect the path w/b.mp4."""
        return {
            "Keep segment": lambda: self.mark("keep", "w/b.mp4"),
            "reference segment": lambda: self.mark("delete", "w/a.mp4", "w/b.mp4"),
            "protected": lambda: self.decide("T", "w/b.mp4", "--protect"),
            "kept": lambda: self.decide("T", "w/b.mp4", "--keep"),
            "later": lambda: self.decide("T", "w/b.mp4", "--later"),
            "favorite": lambda: self.tag("--favorite"),
            "project hold": lambda: self.tag("--project-hold"),
            "saved range": lambda: self.tag("--in", "1", "--out", "2", "--name", "select"),
        }

    def set_duration(self):
        meta = {"duration": "7", "streams": [{"codec_type": "video"}]}
        with self.db:
            self.db.execute("UPDATE clips SET metadata=?", (json.dumps(meta),))

    def decided(self, protect=lambda: None):
        """Protect w/b.mp4 and reject v/b.mp4 in a list of an earlier version."""
        self.start()
        self.scan_before()
        self.set_duration()
        self.decide("T", "v/b.mp4", "--reject")
        with self.real_folder():
            protect()

    @contextmanager
    def real_folder(self):
        """Move v to w for a command that opens files. The files in it stay unchanged."""
        self.link.unlink()
        self.clip.parent.rename(self.link)
        yield
        self.link.rename(self.clip.parent)
        self.link.symlink_to(self.clip.parent, target_is_directory=True)

    def refusal(self, path="v/b.mp4", cuts=(), purge=False):
        """Ask the guard only. Return the text of its refusal, or None."""
        identity = json.loads(catalog.stamp((self.root / path).stat()))
        session = Session.recovery(self.db, self.home, "T")
        try:
            CleanupGuards(session).check(
                path, [*identity[:4], "sha"] if purge else identity, list(cuts), purge=purge
            )
        except Stale as exc:
            return str(exc)

    def freeze(self, code=0):
        self.plan.unlink(missing_ok=True)
        return self.invoke(
            "plan", "--volume", "T", "--clip", "v/b.mp4", "--out", self.plan, code=code
        )

    def quarantine(self):
        """Quarantine as a version without this check did."""
        with patch.object(CleanupGuards, "check"):
            entry = self.freeze()["recordings"][0]
            self.approve("quarantine", "--plan", self.plan, "--apply")
        self.assertFalse(self.clip.exists())
        return entry["id"]

    def test_scan_names_both_paths(self):
        self.start("b")
        report = self.scan()
        self.assertEqual(report["protected"], BOTH)
        self.assertEqual(self.protections(), BOTH)
        self.assertEqual(report["same_files"], [["v/b.mp4", "w/b.mp4"]])
        # A report must not look like a failed scan.
        self.assertEqual(report["warnings"], [])
        (line,) = describe_unlisted(report)
        self.assertIn("1 file is listed under more than one path", line)
        self.assertIn("'v/b.mp4' and 'w/b.mp4'", line)
        self.assertIn("--exclude", line)
        # An unchanged second scan reads the same, and one path alone is an ordinary clip.
        self.assertEqual(self.scan()["protected"], BOTH)
        report = self.scan("--exclude", "w")
        self.assertEqual((report["protected"], report["same_files"]), ({}, []))
        self.assertEqual(self.protections(), {"v/b.mp4": []})
        self.assertIsNone(self.refusal())

    def test_scan_marks_replaced_and_moved_lists(self):
        # Changed rows wait in a temporary table until the scan is complete.
        self.start("ab")
        self.scan()
        self.clip.write_bytes(b"another recording")
        self.assertEqual({k: v for k, v in self.scan()["protected"].items() if "b" in k}, BOTH)
        self.assertEqual({k: v for k, v in self.protections().items() if "b" in k}, BOTH)
        moved = self.root.with_name("moved")
        self.root.rename(moved)
        self.root, self.link = moved, moved / "w"
        self.link.unlink()
        self.link.symlink_to(moved / "v", target_is_directory=True)
        self.scan("--confirm-root")
        self.assertEqual({k: v for k, v in self.protections().items() if "b" in k}, BOTH)

    def test_scan_keeps_the_reason_after_probing(self):
        self.start("b")
        with (
            seen_as_folder("w"),
            patch("pyvidsort.scan.media.tool", return_value="ffprobe 1\nfd"),
            patch("pyvidsort.scan.media.open_checked"),
            patch("pyvidsort.scan.media.probe", return_value={}),
        ):
            options = ("--volume", "T", "--profile", "light")
            self.assertEqual(self.invoke("scan", self.root, "-r", *options)["protected"], BOTH)
        self.assertEqual(self.protections(), BOTH)

    def test_hard_links_keep_their_reason(self):
        self.start("b")
        os.link(self.clip, self.root / "v" / "c.mp4")
        report = self.scan("--exclude", "w")
        reasons = ["hard link"]
        self.assertEqual(report["protected"], {"v/b.mp4": reasons, "v/c.mp4": reasons})
        self.assertEqual(report["same_files"], [])
        self.assertIsNone(self.refusal())
        # Four paths are more than two links, so a folder is mounted twice as well.
        protected = self.scan()["protected"]
        self.assertEqual(
            protected["v/b.mp4"], ["hard link", "same file as 'v/c.mp4', 'w/b.mp4', 'w/c.mp4'"]
        )

    def test_equal_number_on_another_drive(self):
        # The scan does not enter a folder on another drive, also with an equal file number.
        self.start("b")
        report = self.scan(device=1)
        self.assertEqual((report["files"], report["protected"]), (1, {}))
        self.assertIsNone(self.refusal())
        stamps = {"v/b.mp4": [1, 7, 10, 3, 4, 1], "x/b.mp4": [2, 7, 10, 3, 4, 1]}
        rows = [(path, json.dumps(stamp)) for path, stamp in stamps.items()]
        self.assertEqual(catalog.same_files(rows), [])

    def test_only_equal_files_count(self):
        def found(*stamps):
            groups = catalog.same_files((str(i), json.dumps(s)) for i, s in enumerate(stamps))
            return {path for group in groups for path in group}

        self.assertEqual(found([1, 7, 10, 3, 4, 1], [1, 7, 10, 3, 4, 1]), {"0", "1"})
        self.assertEqual(found([1, 7, 10, 3, 4, 1], [1, 8, 10, 3, 4, 1]), set())
        self.assertEqual(found([1, 7, 10, 3, 4, 1], [1, 7, 11, 3, 4, 1]), set())
        self.assertEqual(found([1, 7, 10, 3, 4, 1], [1, 7, 10, 9, 4, 1]), set())
        self.assertEqual(found([1, 7, 0, 3, 4, 1], [1, 7, 0, 3, 4, 1]), set())
        self.assertEqual(found([1, 7, 10, 3, 4, 2], [1, 7, 10, 3, 4, 2]), set())
        self.assertEqual(found([1, 7, 10, 3, 4, 1], [1, 7, 10, 3, 4, 2]), set())
        # A damaged entry does not hide the others.
        self.assertEqual(found(None, [1, 7, 10, 3, 4, 1], [1, 7, 10, 3, 4, 1]), {"1", "2"})
        # Some file systems report no links. One path is still one path.
        self.assertEqual(found([1, 7, 10, 3, 4, 0]), set())
        self.assertEqual(found([1, 7, 10, 3, 4, 0], [1, 7, 10, 3, 4, 0]), {"0", "1"})
        # The change time can differ, for example after a new label in the file manager.
        self.assertEqual(found([1, 7, 10, 3, 4, 1], [1, 7, 10, 3, 5, 1]), {"0", "1"})

    def test_only_the_last_scan_of_this_volume_counts(self):
        self.start("b")
        self.scan_before()
        root = self.db.execute("SELECT * FROM roots WHERE name='T'").fetchone()
        self.assertEqual(catalog.listed_twice(self.db, root), [["v/b.mp4", "w/b.mp4"]])
        for change in ("generation=generation-1", "generation=generation+1, root='N'"):
            with self.db:
                self.db.execute(f"UPDATE clips SET {change} WHERE path='w/b.mp4'")
            self.assertEqual(catalog.listed_twice(self.db, root), [])

    def test_clip_without_links_has_one_path(self):
        self.scan("--exclude", "w")
        *identity, _ = json.loads(catalog.stamp(self.clip.stat()))
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        guards.check("v/b.mp4", [*identity, 0], [])

    def test_damaged_stamp_affects_one_clip(self):
        nested = "[" * 100_000
        for stamp in ("", "null", "5", "[]", '"abcdef"', '{"a": 1}', nested, '[1,2,3,4,5,"6"]'):
            with self.subTest(stamp[:20]):
                self.start()
                self.scan("--exclude", "w")
                with self.db:
                    self.db.execute("UPDATE clips SET stamp=? WHERE path='v/a.mp4'", (stamp,))
                result = duplicates(self.db, "T", Budget(self.home))
                self.assertEqual([error["path"] for error in result["errors"]], ["v/a.mp4"])
                (group,) = result["groups"]
                self.assertEqual((group["keeper"], group["copies"]), ("v/b.mp4", ["v/c.mp4"]))
                self.assertEqual(self.invoke("catalog", "stats")["roots"][0]["logical_bytes"], 30)

    def test_rejection_stops_at_a_copy_with_a_damaged_stamp(self):
        self.scan("--exclude", "w")
        uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == "v/b.mp4")
        with self.db:
            self.db.execute("UPDATE clips SET stamp='null' WHERE path='v/a.mp4'")
        error = self.invoke("decide", uid, "--reject", code=2)["errors"][0]["error"]
        self.assertEqual(error, "File changed since inventory")

    def test_totals_count_each_file_once(self):
        def totals(*options):
            sizes = self.scan(*options)["logical_bytes"]
            (root,) = self.invoke("catalog", "stats")["roots"]
            self.assertEqual(root["logical_bytes"], sizes)
            return sizes

        self.start("b")
        self.assertEqual((totals("--exclude", "w"), totals()), (10, 10))
        (self.root / "v" / "c.mp4").write_bytes(b"01234")
        self.assertEqual(totals(), 15)
        # Every hard link counts, with or without a second mount.
        os.link(self.clip, self.root / "v" / "d.mp4")
        self.assertEqual((totals("--exclude", "w"), totals()), (25, 25))
        stamps = dict.fromkeys("ab", "[1, 7, 10, 3, 4, 0]")
        self.assertEqual(catalog.repeated_bytes([["a", "b"]], stamps), 10)

    def test_plan_needs_no_new_scan(self):
        for protect in (lambda: None, *self.kinds().values()):
            self.decided(protect)
            self.freeze(code=2)
            self.assertFalse(self.plan.exists())
            for path, other in (("v/b.mp4", "w/b.mp4"), ("w/b.mp4", "v/b.mp4")):
                text = self.refusal(path)
                self.assertIn(f"{path!r} and {other!r} are two paths of the same file.", text)
                self.assertIn("Leave one of them out with --exclude", text)

    def test_plan_after_a_new_scan(self):
        self.decided()
        self.scan()
        self.freeze(code=2)
        # A new rejection is refused too.
        uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == "v/c.mp4")
        self.invoke("decide", uid, "--reject", code=2)
        self.scan("--exclude", "w")
        self.freeze()

    def test_quarantine_checks_again(self):
        self.decided()
        self.scan_before("--exclude", "w")
        self.freeze()
        self.approve("quarantine", "--plan", self.plan, "--approve")
        freeze = plans.freeze

        def scanned_meanwhile(*args, **options):
            result = freeze(*args, **options)
            with self.db:
                self.db.execute(
                    """INSERT INTO clips
                    SELECT root,'w/b.mp4',generation,size,stamp,protections,companions,
                    probe_key,metadata,lrf,failure FROM clips WHERE path='v/b.mp4'"""
                )
            return result

        revision = json.loads(self.plan.read_text())["revision"]
        apply = ("--apply", "--approved-revision", revision)
        with patch.object(plans, "freeze", scanned_meanwhile):
            result = self.invoke("quarantine", "--plan", self.plan, *apply, code=1)
        self.assertIn("two paths of the same file", result["errors"][0]["error"])
        self.assertTrue(self.clip.exists())

    def test_purge_is_refused_and_restore_stays_available(self):
        for name, protect in {"nothing": lambda: None, **self.kinds()}.items():
            for rescan in (False, True):
                with self.subTest(name, rescan=rescan):
                    self.decided(protect)
                    uid = self.quarantine()
                    if rescan:
                        self.scan()
                    service = Purge(Session.recovery(self.db, self.home, "T"))
                    selection = {"ids": [uid], "goal_bytes": 0}
                    preview = service.preview(selection)
                    if name == "nothing" and rescan:
                        # Nobody protected the clip, and the list has neither path now.
                        self.assertEqual(preview["blocked"], [])
                        continue
                    (entry,) = preview["blocked"]
                    self.assertIn("w/b.mp4", entry["error"])
                    if not rescan:
                        self.assertIn("same file. Restore it first. Then leave", entry["error"])
                    with patch.object(CleanupGuards, "check"):
                        permit = confirmation(service.preview(selection))
                    self.assertTrue(service.commit(permit)["errors"])
                    self.approve("restore", "--volume", "T", uid, "--apply")
                    self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_purge_finds_a_clip_that_is_mounted_alone(self):
        """A mount of one file still shows the clip after its move to quarantine."""
        kinds = {
            "nothing": lambda: None,
            "protected": lambda: self.decide("T", "w/b.mp4", "--protect"),
            "kept": lambda: self.decide("T", "w/b.mp4", "--keep"),
            "Keep segment": lambda: self.mark("keep", "w/b.mp4"),
        }
        for name, protect in kinds.items():
            with self.subTest(name):
                self.start()
                self.link.unlink()
                self.link.mkdir()
                self.scan("--exclude", "w")
                self.set_duration()
                self.decide("T", "v/b.mp4", "--reject")
                self.freeze()
                self.approve("quarantine", "--plan", self.plan, "--apply")
                service = Purge(Session.recovery(self.db, self.home, "T"))
                (entry,) = service.listing()["entries"]
                selection = {"ids": [entry["id"]], "goal_bytes": 0}
                self.assertEqual(service.preview(selection)["blocked"], [])
                (stored,) = self.root.glob(f"*/{entry['id']}/original.mp4")
                (self.link / "b.mp4").symlink_to(stored)
                self.scan(linked="b.mp4")
                self.assertEqual([p for p in self.protections() if "b" in p], ["w/b.mp4"])
                self.set_duration()
                # The program does not open a link. A mounted file is no link.
                with patch.object(visual.media, "open_checked", lambda *_, p=stored: p.open("rb")):
                    protect()
                service = Purge(Session.recovery(self.db, self.home, "T"))
                (blocked,) = service.preview(selection)["blocked"]
                self.assertIn("'v/b.mp4' and 'w/b.mp4' are two paths", blocked["error"])
                with patch.object(CleanupGuards, "check"):
                    permit = confirmation(service.preview(selection))
                self.assertTrue(service.commit(permit)["errors"])
                self.approve("restore", "--volume", "T", entry["id"], "--apply")
                self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_purge_finds_a_protection_in_another_case(self):
        """The clip got a new case and is in quarantine. The protection has the old spelling."""
        for kind in ("kept", "Keep segment"):
            with self.subTest(kind):
                self.start()
                self.scan_before()
                self.set_duration()
                with self.real_folder():
                    self.kinds()[kind]()
                self.clip.rename(self.root / "v" / "B.MP4")
                identity = json.loads(catalog.stamp((self.root / "v" / "B.MP4").stat()))
                counts = self.clip.exists()
                (self.root / "v" / "B.MP4").rename(self.home / "stored.mp4")
                self.scan()
                guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
                target = "v/B.MP4", [*identity[:4], "sha"], []
                if counts:
                    with self.assertRaisesRegex(Stale, "(same file as|other path) 'w/b.mp4'"):
                        guards.check(*target, purge=True)
                else:
                    guards.check(*target, purge=True)

    def test_purge_ignores_files_that_it_does_not_remove(self):
        self.scan("--exclude", "w")
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        identity = [*json.loads(catalog.stamp(self.clip.stat()))[:4], "sha"]
        # A new clip can have the number of a master that was purged before its LRF.
        guards.check("v/z.mp4", identity, [], purge=True, gone=True)
        with self.assertRaisesRegex(Stale, "'v/z.mp4' and 'v/b.mp4' are two paths"):
            guards.check("v/z.mp4", identity, [], purge=True)
        # A drive can return the accents of a name in another form. That is no second path.
        with self.db:
            self.db.execute("UPDATE clips SET path='v/e\u0301.mp4' WHERE path='v/b.mp4'")
        guards.check("v/\u00e9.mp4", identity, [], purge=True)
        # After a restore, the clip can move with its LRF. An old edit can still be purged.
        lrf = {"path": "v/z.LRF", "stamp": catalog.stamp(self.clip.stat())}
        guards.check("v/edit.mp4", [1, 2, 3, 4, "sha"], [], lrf=lrf, purge=True)

    def test_hold_on_the_clip_itself_names_no_other_path(self):
        self.start()
        self.link.unlink()
        self.scan()
        self.decide("T", "v/b.mp4", "--reject")
        self.decide("T", "v/b.mp4", "--protect")
        self.assertIsNone(self.refusal())
        self.assertIsNone(self.refusal(purge=True))

    def test_page_and_plan_refuse_a_clip_with_two_listed_paths(self):
        """An earlier version made this list, so no reason in it says that the paths are equal."""
        self.decided()
        with library.connect(self.home) as review:
            session = Session.recovery(self.db, self.home, "T")
            (row,) = web_plans.reviewed(self.db, review, session, [])
        self.assertEqual(row["path"], "v/b.mp4")
        self.assertIn("'v/b.mp4' and 'w/b.mp4' are two paths of the same file", row["blocked"])
        self.assertIn(row["blocked"], [e["error"] for e in self.freeze(code=2)["errors"]])

    def test_protected_path_that_was_mounted_after_the_scan(self):
        self.start()
        self.link.unlink()
        self.link.mkdir()
        (self.link / "b.mp4").write_bytes(b"another recording")
        self.scan()
        self.decide("T", "w/b.mp4", "--protect")
        self.decide("T", "v/b.mp4", "--reject")
        self.assertIsNone(self.refusal())
        self.link.rename(self.root.with_name("hidden"))
        self.link.symlink_to(self.clip.parent, target_is_directory=True)
        self.assertIn("'v/b.mp4' is the same file as 'w/b.mp4'", self.refusal())
        self.freeze(code=2)

    def test_protection_counts_when_the_other_path_is_not_listed(self):
        def excluded():
            self.scan("--exclude", "w")

        def not_mounted():
            self.link.unlink()
            self.link.mkdir()
            self.scan()

        def mount_point_removed():
            self.link.unlink()
            self.scan()

        for name, protect in self.kinds().items():
            for change in (excluded, not_mounted, mount_point_removed):
                with self.subTest(name, change=change.__name__):
                    self.decided(protect)
                    change()
                    self.assertNotIn("w/b.mp4", self.protections())
                    self.assertIn("w/b.mp4", self.refusal())
                    self.freeze(code=2)
        for change in (excluded, not_mounted, mount_point_removed):
            self.decided()
            change()
            self.freeze()

    def test_hold_that_moved_with_the_drive_counts_at_its_first_place(self):
        """The hold has the ID of the second place. The drive returns without the second mount."""
        first, second = self.root, self.root.with_name("elsewhere")

        def move(source, target, mounted):
            self.link.unlink()
            source.rename(target)
            self.root, self.link = target, target / "w"
            if mounted:
                self.link.symlink_to(target / "v", target_is_directory=True)
            return self.scan("--confirm-root")

        for name in ("protected", "kept", "later", "favorite", "project hold", "saved range"):
            with self.subTest(name):
                self.decided(self.kinds()[name])
                self.assertEqual(move(first, second, True)["labels"]["moved"], 2)
                move(second, first, False)
                self.set_duration()
                self.decide("T", "v/b.mp4", "--reject")
                self.assertIn("w/b.mp4", self.refusal())
                self.freeze(code=2)

    def test_protection_counts_when_the_other_path_shows_another_file(self):
        for name, protect in self.kinds().items():
            with self.subTest(name):
                self.decided(protect)
                self.link.unlink()
                self.link.mkdir()
                (self.link / "b.mp4").write_bytes(b"another recording")
                self.scan()
                self.assertIn("w/b.mp4", self.protections())
                self.assertIn("w/b.mp4", self.refusal())
                self.freeze(code=2)

    def test_changed_file_is_recognized_while_both_paths_show_it(self):
        # A restore or a tag gives the file a new change time. Its hold then names no exact file.
        for name, protect in self.kinds().items():
            with self.subTest(name):
                self.decided(protect)
                self.scan("--exclude", "w")
                before = self.clip.stat().st_ctime_ns
                while self.clip.stat().st_ctime_ns == before:
                    self.clip.chmod(0o600)
                    self.clip.chmod(0o644)
                self.assertIn("w/b.mp4", self.refusal())
                self.link.unlink()
                self.assertIsNone(self.refusal())

    def test_path_that_leads_to_the_clip(self):
        def leads(saved):
            guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
            return guards.leads_to(saved, "v/b.mp4", number)

        self.scan("--exclude", "w")
        number = self.clip.stat().st_ino
        self.assertTrue(leads("w/b.mp4"))
        self.assertFalse(leads("v/a.mp4"))
        # One file can be mounted alone, also under another name.
        (self.root / "x").mkdir()
        (self.root / "x" / "d.mp4").symlink_to(self.clip)
        self.assertTrue(leads("x/d.mp4"))
        numbers = catalog.numbers
        with patch.object(catalog, "numbers", lambda path: (numbers(path)[0] + 1, number)):
            self.assertFalse(leads("x/d.mp4"))
        # A clip in quarantine is at neither path.
        self.clip.unlink()
        self.assertTrue(leads("w/b.mp4"))
        self.assertFalse(leads("v/d.mp4"))
        shutil.rmtree(self.clip.parent)
        self.assertFalse(leads("w/b.mp4"))

    def test_list_with_an_older_state_of_the_other_path(self):
        self.decided()
        for value, blocked in (("[1, %d, 11, 3, 4, 1]", True), ("[1, 7, 10, 3, 4, 1]", False)):
            stamp = value % self.clip.stat().st_ino if "%" in value else value
            with self.db:
                self.db.execute("UPDATE clips SET stamp=? WHERE path='w/b.mp4'", (stamp,))
            self.assertEqual(bool(self.refusal()), blocked)
        # The number alone is not enough if the other path shows another file now.
        with self.db:
            self.db.execute(
                "UPDATE clips SET stamp=? WHERE path='w/b.mp4'",
                (f"[1, {self.clip.stat().st_ino}, 11, 3, 4, 1]",),
            )
        self.link.unlink()
        self.link.mkdir()
        (self.link / "b.mp4").write_bytes(b"another")
        self.assertIsNone(self.refusal())

    def test_marks_block_only_their_range(self):
        self.decided(lambda: self.mark("keep", "w/b.mp4"))
        self.scan("--exclude", "w")
        self.assertIsNone(self.refusal(cuts=[(3, 4)]))
        text = self.refusal(cuts=[(1.5, 4)])
        self.assertIn("A saved Keep range protects this recording under its other path", text)
        self.assertIn("'w/b.mp4'", text)
        self.assertIn("w/b.mp4", self.refusal(cuts=[(3, 4)], purge=True))

    def test_lrf_with_two_paths(self):
        self.start()
        (self.root / "v" / "b.LRF").write_bytes(b"preview")
        self.scan_before()
        lrf = self.db.execute("SELECT lrf FROM clips WHERE path='v/b.mp4'").fetchone()[0]
        with self.db:
            self.db.execute("UPDATE clips SET stamp='[1, 2, 3, 4, 5, 1]' WHERE path='w/b.mp4'")
        self.assertIsNone(self.refusal())
        session = Session.recovery(self.db, self.home, "T")
        identity = json.loads(catalog.stamp(self.clip.stat()))
        with self.assertRaisesRegex(Stale, "'v/b.LRF' and 'w/b.LRF' are two paths"):
            CleanupGuards(session).check("v/b.mp4", identity, [], lrf=json.loads(lrf))

    def test_moved_clip_leaves_its_protection(self):
        for name in ("Keep segment", "protected"):
            with self.subTest(name):
                self.start()
                self.link.unlink()
                self.link.mkdir()
                shutil.copyfile(self.clip, self.link / "b.mp4")
                self.scan()
                before = (self.link / "b.mp4").stat().st_ctime_ns
                self.set_duration()
                self.kinds()[name]()
                self.clip.unlink()
                (self.link / "b.mp4").rename(self.clip)
                if self.clip.stat().st_ctime_ns == before:
                    self.skipTest("This drive keeps the change time of a moved file.")
                self.scan()
                self.assertIsNone(self.refusal())

    def test_way_out_after_a_renamed_folder(self):
        # A renamed folder looks like one that is not mounted any more.
        self.start()
        self.link.unlink()
        self.scan()
        self.decide("T", "v/b.mp4", "--protect")
        (self.root / "v").rename(self.root / "x")
        self.scan()
        self.assertIn("v/b.mp4", self.refusal("x/b.mp4"))
        (self.root / "x").rename(self.root / "v")
        self.scan()
        self.decide("T", "v/b.mp4", "--undecided")
        (self.root / "v").rename(self.root / "x")
        self.scan()
        self.assertIsNone(self.refusal("x/b.mp4"))

    def test_guard_reads_only_holds_of_the_same_name(self):
        self.start("bc")
        self.link.unlink()
        for name in "xyz":
            (self.root / name).mkdir()
            for clip in "bc":
                (self.root / name / f"{clip}.mp4").write_bytes((name + clip).encode())
        self.scan()
        for name in "xyz":
            for clip in "bc":
                self.decide("T", f"{name}/{clip}.mp4", "--protect")
        with patch.object(catalog, "numbers", wraps=catalog.numbers) as numbers:
            self.assertIsNone(self.refusal())
        read = [str(call.args[0].relative_to(self.root)) for call in numbers.call_args_list]
        self.assertEqual(sorted(read), ["v", "x", "x/b.mp4", "y", "y/b.mp4", "z", "z/b.mp4"])

    def test_pair_is_no_duplicate(self):
        self.start("b")
        for scan in (self.scan, self.scan_before):
            with self.subTest(scan.__name__):
                scan()
                result = duplicates(self.db, "T", Budget(self.home))
                self.assertEqual((result["groups"], result["errors"]), ([], []))
                self.assertEqual(result["excluded"], BOTH)
                self.assertEqual(result["logical_potential_bytes"], 0)

    def test_rejection_needs_a_real_copy(self):
        self.start("b")
        self.scan_before()
        uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == "v/b.mp4")
        with patch("pyvidsort.duplicates.identical", return_value=True):
            error = self.invoke("decide", uid, "--reject", code=2)["errors"][0]["error"]
            self.assertIn("A unique rejection needs explicit acknowledgment", error)
            self.invoke("decide", uid, "--reject", "--acknowledge-unique")

    def probed(self):
        """Yield the clips to name and the path to read, for a list with and without marks."""
        self.start("b")
        for scan in (self.scan, self.scan_before):
            scan()
            self.set_duration()
            for clips, read in (((), "v/b.mp4"), (("w/b.mp4",), "w/b.mp4")):
                yield clips, read, {} if clips else {"w/b.mp4": "same file as 'v/b.mp4'"}

    def test_similar_reads_each_file_once(self):
        data = {"source": "original", "fallback": None, "frames": []}
        options = {"samples": 3, "extractor": None, "namespace": "", "version_prefix": ""}
        for clips, read, skipped in self.probed():
            with (
                patch.object(visual.media, "tool", return_value="1 fd"),
                patch.object(visual, "features", return_value=(data, False)),
            ):
                records, result = visual.collect_features(
                    self.db, "T", Budget(self.home), clips=clips, **options
                )
            self.assertEqual([record["path"] for record in records], [read])
            self.assertEqual(result["skipped"], skipped)

    @unittest.skipUnless(find_spec("numpy"), "quality scores need NumPy")
    def test_quality_reads_each_file_once(self):
        from pyvidsort import quality

        data = {"source": "original", "fallback": None, "frames": []}
        score = {"score": 1, "reasons": [], "sampled_seconds": 0}
        for clips, read, skipped in self.probed():
            with (
                patch.object(quality.media, "tool", return_value="1 fd"),
                patch.object(visual, "features", return_value=(data, False)),
                patch.object(quality, "score", return_value=score),
            ):
                result = quality.quality(self.db, "T", Budget(self.home), clips=clips)
            self.assertEqual([clip["path"] for clip in result["clips"]], [read])
            self.assertEqual(result["skipped"], skipped)


if __name__ == "__main__":
    unittest.main()
