"""A folder mounted a second time has other parents. Its clips keep the protection of both volumes."""

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import catalog, library, plans
from pyvidsort.purge import Purge
from pyvidsort.review import CleanupGuards, Database, Session, Stale
from tests import test_plans
from tests.test_purge import confirmation


def on_drive(info, device):
    fields = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
    return SimpleNamespace(**{**fields, "st_dev": device})


class SecondMountTests(unittest.TestCase):
    """T is the outer folder. N is its subfolder v, seen at a mount point elsewhere."""

    invoke = test_plans.PlanTests.invoke
    approve = test_plans.PlanTests.approve

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.home = base / "work"
        self.outer = base / "outer"
        self.inner = self.outer / "v"
        self.inner.mkdir(parents=True)
        self.first, self.clip = self.inner / "a.mp4", self.inner / "b.mp4"
        self.lrf = self.inner / "b.LRF"
        for path in (self.first, self.clip):
            path.write_bytes(b"0123456789")
        # Reach the outer folder by a path that does not contain the text of the inner one.
        (base / "again").symlink_to(base, target_is_directory=True)
        self.alias = base / "again" / "outer"
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        self.plan = self.home / "n.json"

    @contextmanager
    def mounted(self, connected=True):
        """Give the inner folder other parents, as a mount point has."""
        stat = Path.stat
        hidden = set(self.inner.parents)
        outer = catalog.identity(self.outer)

        def elsewhere(path, **options):
            if not connected and self.alias in (path, *path.parents):
                raise FileNotFoundError(str(path))
            return stat(Path("/") if path in hidden else path, **options)

        with patch.object(Path, "stat", elsewhere):
            self.assertNotIn(outer, catalog.folder_chain(self.clip))
            yield

    def scan(self, volume, folder, *options):
        self.invoke("scan", folder, "--volume", volume, "--profile", "inventory", *options)

    def scan_outer(self, *options):
        with self.db:
            self.db.execute("UPDATE roots SET path=? WHERE name='T'", (str(self.outer),))
        # Leaving the subfolders out on purpose needs a flag, or the scan stops.
        self.scan("T", self.outer, *(options or ["--no-recursive"]))

    def move_outer(self, path=None, **values):
        """Save the outer volume as if it was scanned at another place or device number."""
        values["path"] = str(path or self.alias)
        before = dict(self.db.execute("SELECT * FROM roots WHERE name='T'").fetchone())
        after = {**before, **values}
        with self.db:
            for key, value in values.items():
                self.db.execute(f"UPDATE roots SET {key}=? WHERE name='T'", (value,))
        # The ID of a decision contains the place of the volume.
        with library.connect(self.home) as review, review:
            for clip, stamp in self.db.execute("SELECT path,stamp FROM clips WHERE root='T'"):
                scanned = json.dumps([after["device"], *json.loads(stamp)[1:]])
                review.execute(
                    "UPDATE library SET id=? WHERE id=?",
                    (library.clip_id(after, clip, scanned), library.clip_id(before, clip, stamp)),
                )

    def decide(self, volume, path, *choice):
        items = self.invoke("find", "--volume", volume)["items"]
        uid = next(item["id"] for item in items if item["path"] == path)
        self.invoke("decide", uid, *choice)

    def scan_both(self, outer="--protect", inner="--reject"):
        self.scan_outer("-r")
        self.scan("N", self.inner)
        self.decide("T", "v/b.mp4", outer)
        self.decide("N", "b.mp4", inner)
        self.move_outer()

    def freeze(self, volume="N", *options, code=0):
        self.plan.unlink(missing_ok=True)
        with self.mounted():
            return self.invoke("plan", "--volume", volume, "--out", self.plan, *options, code=code)

    def blocked(self, path="b.mp4", connected=True):
        """Ask the guard only. The state of the file on disk stands for a new scan of N."""
        session = Session.recovery(self.db, self.home, "N")
        state = json.loads(catalog.stamp((self.inner / path).stat()))
        with self.mounted(connected):
            try:
                CleanupGuards(session).check(path, state, [])
            except Stale as exc:
                self.assertRegex(str(exc), "ambiguous volume roots. Volume 'T'")
                return True
        return False

    def quarantine(self, *options):
        """Quarantine as a version without this check did."""
        with patch.object(CleanupGuards, "check"):
            entry = self.freeze("N", *options)["recordings"][0]
            with self.mounted():
                self.approve("quarantine", "--plan", self.plan, "--apply")
        self.assertFalse(self.clip.exists())
        return entry

    def test_plan_through_the_mount_is_refused(self):
        self.scan_both()
        self.freeze(code=2)
        self.assertFalse(self.plan.exists())

    def test_plan_through_the_outer_folder_is_refused(self):
        self.scan_both("--reject", "--protect")
        self.move_outer(self.outer)
        with self.db:
            self.db.execute(
                "UPDATE roots SET path=? WHERE name='N'", (str(self.alias / self.inner.name),)
            )
        self.invoke("plan", "--volume", "T", "--out", self.plan, code=2)
        self.assertFalse(self.plan.exists())

    def test_quarantine_is_refused_after_the_plan(self):
        self.lrf.write_bytes(b"preview")
        self.scan("N", self.inner)
        self.decide("N", "b.mp4", "--reject")
        lrf = {"path": "v/b.LRF", "stamp": catalog.stamp(self.lrf.stat())}
        freeze = plans.freeze
        for stamp, preview in (
            (catalog.stamp(self.clip.stat()), None),
            ("[1, 2, 3, 4, 5, 1]", json.dumps(lrf)),
        ):
            with self.subTest(preview=preview):
                with self.db:
                    self.db.execute("DELETE FROM roots WHERE name='T'")
                self.freeze()
                with self.mounted():
                    self.approve("quarantine", "--plan", self.plan, "--approve")
                revision = json.loads(self.plan.read_text())["revision"]

                def scanned_meanwhile(*args, stamp=stamp, preview=preview, **options):
                    result = freeze(*args, **options)
                    catalog.begin(self.db, "T", self.home, False)
                    with self.db:
                        self.db.execute(
                            """INSERT OR REPLACE INTO clips
                            (root,path,generation,size,stamp,protections,companions,lrf)
                            VALUES('T','v/other.mp4',1,10,?,'[]','[]',?)""",
                            (stamp, preview),
                        )
                    return result

                # The recheck right before the move must also see the other volume.
                apply = ["--apply", "--approved-revision", revision]
                with self.mounted(), patch.object(plans, "freeze", scanned_meanwhile):
                    result = self.invoke("quarantine", "--plan", self.plan, *apply, code=1)
                self.assertIn("Volume 'T'", result["errors"][0]["error"])
                self.assertEqual(result["entries"], [])
                self.assertTrue(self.clip.exists())

    def test_purge_is_refused_and_restore_stays_available(self):
        self.scan_both()
        entry = self.quarantine()
        with self.mounted():
            service = Purge(Session.recovery(self.db, self.home, "N"))
            selection = {"ids": [entry["id"]], "goal_bytes": 0}
            result = service.preview(selection)
            self.assertNotIn("ticket", result)
            self.assertIn("Volume 'T'", result["blocked"][0]["error"])
            self.assertIn("Restore it first.", result["blocked"][0]["error"])
            with patch.object(CleanupGuards, "check"):
                permit = confirmation(service.preview(selection))
            self.assertTrue(service.commit(permit)["errors"])
            self.approve("restore", "--volume", "N", entry["id"], "--apply")
        self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_purge_finds_a_hold_after_a_new_scan(self):
        # The outer volume was scanned again while its protected clip was in quarantine.
        self.scan_both()
        entry = self.quarantine()
        self.scan_outer("-r")
        self.move_outer()
        selection = {"ids": [entry["id"]], "goal_bytes": 0}
        with self.mounted():
            service = Purge(Session.recovery(self.db, self.home, "N"))
            self.assertIn("Volume 'T'", service.preview(selection)["blocked"][0]["error"])
            self.approve("restore", "--volume", "N", entry["id"], "--apply")

    def mark(self, choice, path, reference=None, volume="T"):
        """Save a segment mark on a clip of the outer volume, as its ranked review does."""
        meta = {"duration": "7", "streams": [{"codec_type": "video"}]}
        with self.db:
            self.db.execute("UPDATE clips SET metadata=?", (json.dumps(meta),))
        row = {"rank": 1, "path": path, "interval": [1, 2], "kind": "quality", "source": "original"}
        if reference:
            row["reference"] = {"path": reference, "source": "original", "interval": [1, 2]}
        counts = dict.fromkeys(("analyzed", "potential_bytes", "version_bytes"), 0)
        lists = {name: [] for name in ("skipped", "excluded", "errors", "warnings")}
        result = {"volume": volume, "complete": True, "queue": [row], **counts, **lists}
        session = Session(self.db, self.home, result)
        (key,) = session.items
        revision = session.snapshot()["items"][0]["decision"]["revision"]
        session.mark({"key": key, "revision": revision, "choice": choice, "trim": None})

    def tag(self, *options):
        uid = self.invoke("find", "--volume", "T", "--path", "v/b.mp4")["items"][0]["id"]
        self.invoke("tag", "add", uid, *options)

    def keep_for_undo(self):
        """Quarantine the copy a.mp4 in T. Its survivor is b.mp4."""
        self.decide("T", "v/a.mp4", "--reject")
        plan = self.home / "t.json"
        plan.unlink(missing_ok=True)
        entry = self.invoke("plan", "--volume", "T", "--out", plan)["recordings"][0]
        self.assertEqual(entry["survivor"]["path"], "v/b.mp4")
        self.approve("quarantine", "--plan", plan, "--apply")

    def protections(self):
        """Every way to protect v/b.mp4 in T that stays saved without a recording."""
        return {
            "Keep segment": lambda: self.mark("keep", "v/b.mp4"),
            "reference segment": lambda: self.mark("delete", "v/a.mp4", "v/b.mp4"),
            "protected": lambda: self.decide("T", "v/b.mp4", "--protect"),
            "kept": lambda: self.decide("T", "v/b.mp4", "--keep"),
            "later": lambda: self.decide("T", "v/b.mp4", "--later"),
            "favorite": lambda: self.tag("--favorite"),
            "project hold": lambda: self.tag("--project-hold"),
            "saved range": lambda: self.tag("--in", "1", "--out", "2", "--name", "select"),
            "survivor": self.keep_for_undo,
        }

    def start(self, protect):
        """Three equal clips. T protects b.mp4 before N is registered."""
        with self.db:
            self.db.execute("DELETE FROM roots")
            self.db.execute("DELETE FROM clips")
        for name in ("review.sqlite", "label-record.sqlite", "cleanup.sqlite", "plans.sqlite"):
            (self.home / name).unlink(missing_ok=True)
        shutil.rmtree(self.outer)
        self.inner.mkdir(parents=True)
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            (self.inner / name).write_bytes(b"0123456789")
        self.scan("T", self.outer, "-r")
        meta = {"duration": "7", "streams": [{"codec_type": "video"}]}
        with self.db:
            self.db.execute("UPDATE clips SET metadata=?", (json.dumps(meta),))
        protect()
        self.move_outer()
        self.scan("N", self.inner)
        self.decide("N", "b.mp4", "--reject")

    def test_every_saved_protection_counts_without_a_recording(self):
        for name, protect in self.protections().items():
            for options in ((), ("-r", "--exclude", "v"), ("-r", "--exclude", "v/b.mp4")):
                with self.subTest(name, options=options):
                    self.start(protect)
                    self.scan_outer(*options)
                    self.move_outer()
                    rows = self.db.execute("SELECT path FROM clips WHERE root='T'").fetchall()
                    self.assertNotIn(("v/b.mp4",), [tuple(row) for row in rows])
                    self.assertTrue(self.blocked())
                    self.assertTrue(self.blocked(connected=False))
                    self.freeze(code=2)
        # Without a protection the same steps allow cleanup.
        self.start(lambda: None)
        self.scan_outer()
        self.move_outer()
        self.freeze()

    def test_scan_after_a_refused_purge_keeps_every_protection(self):
        for name, protect in self.protections().items():
            with self.subTest(name):
                self.start(protect)
                entry = self.quarantine()
                selection = {"ids": [entry["id"]], "goal_bytes": 0}
                service = Purge(Session.recovery(self.db, self.home, "N"))
                with self.mounted():
                    self.assertTrue(service.preview(selection)["blocked"])
                self.scan_outer("-r")
                self.move_outer()
                for connected in (True, False):
                    with self.mounted(connected):
                        (result,) = service.preview(selection)["blocked"]
                        self.assertIn("Volume 'T'", result["error"])
                with self.mounted():
                    self.approve("restore", "--volume", "N", entry["id"], "--apply")
                self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_cleared_mark_and_finished_quarantine_do_not_protect(self):
        self.start(lambda: [self.mark(choice, "v/b.mp4") for choice in ("keep", None)])
        self.scan_outer()
        self.move_outer()
        self.assertFalse(self.blocked())
        self.start(self.keep_for_undo)
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as journal, journal:
            ((data,),) = journal.execute("SELECT data FROM operations").fetchall()
            done = {**json.loads(data), "state": "restored"}
            journal.execute("UPDATE operations SET data=?", (json.dumps(done),))
        self.scan_outer()
        self.move_outer()
        self.assertFalse(self.blocked())

    def test_mark_applies_to_the_exact_file_only(self):
        # In its own volume a mark does not protect another recording at the same path either.
        self.start(lambda: self.mark("keep", "v/b.mp4"))
        self.scan_outer("-r", "--exclude", "v/b.mp4")
        self.move_outer()
        new = self.inner / "new"
        new.write_bytes(b"another file")
        new.rename(self.clip)
        self.assertFalse(self.blocked())

    def test_lrf_of_a_marked_clip_identifies_it(self):
        def protect():
            lrf = self.inner / "b.LRF"
            lrf.write_bytes(b"preview")
            self.scan("T", self.outer, "-r")
            self.mark("keep", "v/b.mp4")

        self.start(protect)
        self.scan_outer()
        self.move_outer()
        self.clip.write_bytes(b"edited in place")
        self.assertFalse(self.blocked())
        self.assertTrue(self.blocked("b.LRF"))

    def test_clip_moved_out_of_a_protected_folder(self):
        """T is a sibling folder. Its clip b.mp4 moves to N."""
        for protect in (None, "keep", "--protect"):
            with self.subTest(protect):
                self.start(lambda: None)
                sibling = self.outer.parent / "sibling"
                sibling.mkdir()
                self.clip.rename(sibling / "b.mp4")
                self.scan("T", sibling, "--confirm-root")
                if protect == "keep":
                    self.mark("keep", "b.mp4")
                elif protect:
                    self.decide("T", "b.mp4", protect)
                (sibling / "b.mp4").rename(self.clip)
                self.assertTrue(self.blocked())
                sibling.rmdir()
                self.assertTrue(self.blocked())
                # The guide advises an empty folder if the old one is gone.
                sibling.mkdir()
                self.scan("T", sibling, "--confirm-root")
                self.assertFalse(self.blocked())
                sibling.rmdir()

    def test_survivor_of_a_pending_quarantine_counts_in_any_folder(self):
        self.start(self.keep_for_undo)
        self.scan_outer()
        (self.outer / "w").mkdir()
        self.move_outer()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as journal, journal:
            ((data,),) = journal.execute("SELECT data FROM operations").fetchall()
            moved = data.replace("v/b.mp4", "w/b.mp4")
            self.assertNotEqual(moved, data)
            journal.execute("UPDATE operations SET data=?", (moved,))
        self.assertTrue(self.blocked())

    def test_replaced_survivor_keeps_its_path_protected(self):
        self.start(self.keep_for_undo)
        self.scan_outer()
        self.move_outer()
        self.clip.rename(self.inner / "old")
        self.clip.write_bytes(b"replaced")
        self.assertTrue(self.blocked())

    def test_own_quarantine_is_not_one_of_the_other_volume(self):
        sibling = self.outer.parent / "sibling"
        sibling.mkdir()
        self.scan("T", sibling)
        self.scan("N", self.inner)
        self.decide("N", "a.mp4", "--reject")
        self.freeze()
        with self.mounted():
            self.approve("quarantine", "--plan", self.plan, "--apply")
        self.assertFalse(self.blocked())

    def save_as(self, path):
        """Save the protection of v/b.mp4 in T as if the clip had been at another path."""
        root = self.db.execute("SELECT * FROM roots WHERE name='T'").fetchone()
        uid = library.clip_id(root, path, catalog.stamp(self.clip.stat()))
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("UPDATE library SET path=?, id=? WHERE volume='T'", (path, uid))
            review.execute(
                "UPDATE mark_context SET evidence=replace(evidence,'v/b.mp4',?)", (path,)
            )

    def touch_name(self):
        """Move the clip away and back. It gets a new change time, as after every move."""
        before = self.clip.stat().st_ctime_ns
        while self.clip.stat().st_ctime_ns == before:
            self.clip.rename(self.inner / "moving")
            (self.inner / "moving").rename(self.clip)

    def test_decisions_stay_with_the_old_path_of_a_moved_clip(self):
        # The same applies inside one volume. A mark or hold belongs to a path.
        for name in ("Keep segment", "reference segment", "protected"):
            with self.subTest(name):
                self.start(self.protections()[name])
                self.scan_outer()
                self.move_outer()
                self.assertTrue(self.blocked())
                (self.outer / "w").mkdir()
                self.save_as("w/b.mp4")
                # The file has not moved. So its folder v was w before, and w is a new one.
                self.assertTrue(self.blocked())
                self.touch_name()
                self.assertFalse(self.blocked())
                # Without the folder, nothing shows that the clip moved.
                counts = name != "protected"
                numbers = catalog.numbers

                def other_drive(folder, numbers=numbers):
                    found = numbers(folder)
                    return found and (found[0] + (folder.name == "w"), found[1])

                with patch.object(catalog, "numbers", other_drive):
                    self.assertEqual(self.blocked(), counts)
                (self.outer / "w").rmdir()
                self.assertEqual(self.blocked(), counts)

    def test_another_folder_at_the_path_of_the_outer_volume(self):
        other = self.outer.parent / "other"
        link = self.outer.parent / "link"
        (other / "v").mkdir(parents=True)
        link.symlink_to(other, target_is_directory=True)
        for name in ("Keep segment", "reference segment", "protected"):
            for path in (other, link):
                with self.subTest(name, path=path.name):
                    self.start(self.protections()[name])
                    self.move_outer(path)
                    with self.db:
                        self.db.execute("DELETE FROM clips WHERE root='T'")
                    self.assertTrue(self.blocked())
                    self.freeze(code=2)
                    self.touch_name()
                    with patch.object(catalog, "numbers", wraps=catalog.numbers) as numbers:
                        self.blocked()
                    self.assertEqual([call.args for call in numbers.mock_calls].count((path,)), 1)
                    # A hold names the clip version. The new change time makes another one.
                    self.assertEqual(self.blocked(), name != "protected")

    def test_new_folder_with_the_name_of_a_renamed_one(self):
        """T recorded v as w. N shows v. The clip was replaced, but a.mp4 is the same."""
        self.scan_both("--reject")
        with self.db:
            self.db.execute("UPDATE clips SET path=replace(path,'v/','w/') WHERE root='T'")
        (self.outer / "w").mkdir()
        self.clip.rename(self.inner / "old")
        self.clip.write_bytes(b"replaced")
        self.scan("N", self.inner)
        self.assertTrue(self.blocked())
        # A link to a.mp4 can also be in both folders.
        os.link(self.first, self.outer / "w" / "a.mp4")
        stamp = catalog.stamp(self.first.stat())
        with self.db:
            self.db.execute("UPDATE clips SET stamp=? WHERE path LIKE '%a.mp4'", (stamp,))
        self.assertFalse(self.blocked())

    def test_folder_moved_from_another_volume(self):
        """T is a sibling folder. Its folder day1 with the clip b.mp4 moves to N."""
        sibling = self.outer.parent / "sibling"
        old, new = sibling / "day1", self.inner / "day1"
        for choice, release in (("keep", None), ("--protect", "--undecided")):
            with self.subTest(choice):
                self.start(lambda: None)
                shutil.rmtree(sibling, ignore_errors=True)
                old.mkdir(parents=True)
                self.clip.rename(old / "b.mp4")
                self.scan("T", sibling, "-r", "--confirm-root")

                def protect(choice):
                    if choice in ("keep", None):
                        self.mark(choice, "day1/b.mp4")
                    else:
                        self.decide("T", "day1/b.mp4", choice)

                def move(source, target):
                    source.rename(target)
                    self.scan("T", sibling, "-r")
                    self.scan("N", self.inner, "-r")

                protect(choice)
                move(old, new)
                self.assertTrue(self.blocked("day1/b.mp4"))
                # A new folder of that name does not show that the clip has left it.
                old.mkdir()
                self.assertTrue(self.blocked("day1/b.mp4"))
                old.rmdir()
                # A new volume folder with an empty day1 does.
                gone = self.outer.parent / "gone"
                sibling.rename(gone)
                old.mkdir(parents=True)
                self.assertTrue(self.blocked("day1/b.mp4"))
                self.scan("T", sibling, "-r", "--confirm-root")
                self.assertFalse(self.blocked("day1/b.mp4"))
                shutil.rmtree(sibling)
                gone.rename(sibling)
                self.scan("T", sibling, "-r", "--confirm-root")
                # The other way is to take back the protection in the old place.
                move(new, old)
                protect(release)
                move(old, new)
                self.assertFalse(self.blocked("day1/b.mp4"))
                shutil.rmtree(new)

    def test_hold_uses_the_saved_device_number(self):
        self.scan_both()
        self.move_outer("/gone", device=self.outer.lstat().st_dev + 1)
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='T'")
        self.assertTrue(self.blocked())

    def test_replaced_clip_in_a_renamed_subfolder(self):
        self.scan_both("--reject")
        replaced = self.inner / "new"
        replaced.write_bytes(b"another file")
        replaced.rename(self.clip)
        self.scan("N", self.inner)
        self.assertTrue(self.blocked())
        # The outer folder is connected, but v is gone there.
        with self.db:
            self.db.execute("UPDATE clips SET path=replace(path,'v/','old/') WHERE root='T'")
        self.assertTrue(self.blocked())
        # Another clip of that name on the drive does not count.
        with self.db:
            self.db.execute("UPDATE clips SET path='far/b.mp4' WHERE path='old/b.mp4'")
        self.assertFalse(self.blocked())

    def test_changed_neighbor_identifies_a_replaced_clip(self):
        self.scan_both()
        replaced = self.inner / "new"
        replaced.write_bytes(b"another file")
        replaced.rename(self.clip)
        # The neighbor has a new change time, so it could also have been moved here.
        os.utime(self.first, ns=(0, self.first.stat().st_mtime_ns))
        self.scan("N", self.inner)
        self.assertTrue(self.blocked(connected=False))

    def test_hard_linked_folders_do_not_stand_for_each_other(self):
        # A backup can hold links to unchanged files beside new versions of others.
        backup = self.outer.parent / "backup"
        backup.mkdir()
        os.link(self.first, backup / "a.mp4")
        (backup / "b.mp4").write_bytes(b"older version")
        self.scan("T", backup)
        self.scan("N", self.inner)
        self.assertTrue(self.blocked("a.mp4"))
        self.assertFalse(self.blocked())

    def test_name_in_another_case_finds_the_folder(self):
        self.scan_both()
        self.scan_outer()
        self.move_outer()
        root = self.db.execute("SELECT * FROM roots WHERE name='T'").fetchone()
        uid = library.clip_id(root, "v/B.MP4", catalog.stamp(self.clip.stat()))
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
            review.execute("UPDATE library SET path='v/B.MP4', id=? WHERE volume='T'", (uid,))
        self.assertTrue(self.blocked(connected=False))
        self.clip.write_bytes(b"edited in place")
        self.assertTrue(self.blocked())

    def test_edited_clip_with_a_name_in_another_case(self):
        self.scan_both("--reject")
        with self.db:
            # Another folder, so that only the file number and the name can show the edit.
            self.db.execute("UPDATE clips SET path='w/B.MP4' WHERE path='v/b.mp4'")
        self.clip.write_bytes(b"edited in place")
        self.scan("N", self.inner)
        self.assertTrue(self.blocked(connected=False))

    def test_shared_file_below_the_folder_of_a_replaced_clip(self):
        (self.inner / "x").mkdir()
        (self.inner / "x" / "c.mp4").write_bytes(b"0123456789")
        self.scan_both("--reject")
        self.first.unlink()
        self.clip.rename(self.inner / "old")
        self.clip.write_bytes(b"replaced")
        self.scan("N", self.inner)
        self.assertFalse(self.blocked(connected=False))
        self.scan("N", self.inner, "-r")
        self.assertTrue(self.blocked(connected=False))

    def test_edited_lrf_identifies_a_replaced_clip(self):
        self.lrf.write_bytes(b"preview")
        self.scan_both("--reject")
        replaced = self.inner / "new"
        replaced.write_bytes(b"0123456789")
        replaced.rename(self.clip)
        self.lrf.write_bytes(b"edited preview")
        # Leave only a.mp4 in common, but in another folder of T.
        with self.db:
            self.db.execute("UPDATE clips SET path='far/a.mp4' WHERE path='v/a.mp4'")
        self.scan("N", self.inner)
        self.decide("N", "b.mp4", "--reject")
        self.assertFalse(self.blocked(connected=False))
        self.move_outer(self.home.parent / "missing")
        self.freeze(code=2)

    def test_lrf_purge_checks_the_protection_of_its_master(self):
        for path in (self.first, self.clip):
            path.with_suffix(".LRF").write_bytes(b"preview")
        self.scan_both()
        entry = self.quarantine("--with-lrf")
        self.scan_outer("-r")
        self.move_outer()
        with self.mounted():
            service = Purge(Session.recovery(self.db, self.home, "N"))
            with patch.object(CleanupGuards, "check"):
                selection = {"ids": [entry["id"]], "goal_bytes": 0}
                result = service.commit(confirmation(service.preview(selection)))
                self.assertFalse(result["errors"])
            selection["ids"] = [entry["paired_lrf"]["id"]]
            (blocked,) = service.preview(selection)["blocked"]
            self.assertIn("Volume 'T'", blocked["error"])

    def test_purge_finds_a_hold_from_another_device_number(self):
        """T is listed with its new number. Its hold stayed with the first one."""
        for listed in (False, True):
            with self.subTest(listed=listed):
                self.start(lambda: self.decide("T", "v/b.mp4", "--protect"))
                self.scan_outer(*(["-r"] if listed else []))
                self.move_outer()
                entry = self.quarantine()
                root = dict(self.db.execute("SELECT * FROM roots WHERE name='T'").fetchone())
                first = {**root, "device": root["device"] + 1}
                with library.connect(self.home) as review, review:
                    ((uid, stamp),) = review.execute(
                        """SELECT l.id, v.stamp FROM library l JOIN versions v ON v.folder=?
                        WHERE l.volume='T' AND l.held=1""",
                        (str(root["inode"]),),
                    ).fetchall()
                    stamp = json.dumps([first["device"], *json.loads(stamp)[1:]])
                    new = library.clip_id(first, "v/b.mp4", stamp)
                    review.execute("UPDATE library SET id=? WHERE id=?", (new, uid))
                    review.execute("DELETE FROM versions")
                    review.execute(
                        "INSERT INTO versions(id,folder,stamp) VALUES(?,?,?)",
                        (new, str(root["inode"]), stamp),
                    )
                self.scan_outer()
                self.move_outer()
                service = Purge(Session.recovery(self.db, self.home, "N"))
                for connected in (True, False):
                    with self.mounted(connected):
                        (blocked,) = service.preview({"ids": [entry["id"]], "goal_bytes": 0})[
                            "blocked"
                        ]
                        self.assertIn("Volume 'T'", blocked["error"])
                with self.mounted():
                    self.approve("restore", "--volume", "N", entry["id"], "--apply")

    def test_new_clip_with_the_number_of_a_purged_master(self):
        """The new clip in the other volume is not the file that was purged."""
        for name in "wx":
            (self.inner / name).mkdir()
        new = self.clip.rename(self.inner / "w" / "b.mp4")
        self.scan_outer("-r")
        self.scan("N", self.inner, "-r")
        self.decide("T", "v/w/b.mp4", "--protect")
        self.move_outer()
        state = json.loads(catalog.stamp(new.stat()))
        guards = CleanupGuards(Session.recovery(self.db, self.home, "N"))
        for change in (0, 1):
            # A copy can also have the time of the purged clip.
            identity = [*state[:3], state[3] + change, "sha"]
            for path in ("x/b.mp4", "x/z.mp4"):
                with self.subTest(path, change=change), self.mounted():
                    guards.check(path, identity, [], purge=True, gone=True)
                    if path == "x/b.mp4" or not change:
                        with self.assertRaisesRegex(Stale, "Volume 'T'"):
                            guards.check(path, identity, [], purge=True)
        # The protection of the purged file itself still counts.
        with self.mounted(), self.assertRaisesRegex(Stale, "Volume 'T'"):
            guards.check("w/b.mp4", [*state[:4], "sha"], [], purge=True, gone=True)

    def test_protection_of_a_purged_master_without_its_mount(self):
        """Only a path that shows a new file is free. This one shows nothing."""
        self.scan_both()
        state = json.loads(catalog.stamp(self.clip.stat()))
        self.clip.unlink()
        # An unchanged clip would show by itself that this is the drive of T.
        for clip in self.outer.rglob("*.mp4"):
            clip.chmod(0o600)
        # The other volume can list the clip under any name, or under the same one before an edit.
        for path, change in (("x/z.mp4", 0), ("x/b.mp4", 1)):
            identity = [*state[:3], state[3] + change, "sha"]
            for connected in (True, False):
                # A guard remembers the folders that it has seen.
                guards = CleanupGuards(Session.recovery(self.db, self.home, "N"))
                with (
                    self.subTest(path, connected=connected),
                    self.mounted(connected),
                    self.assertRaisesRegex(Stale, "Volume 'T'"),
                ):
                    guards.check(path, identity, [], purge=True, gone=True)

    def lose_survivor(self, **values):
        """Damage the entry of T that must name the copy to keep. T does not list it any more."""
        self.scan_outer()
        self.move_outer()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as journal, journal:
            for uid, data in journal.execute("SELECT id,data FROM operations").fetchall():
                entry = json.loads(data)
                if entry["path"].startswith("v/a."):
                    entry.update(values)
                    entry = {key: value for key, value in entry.items() if value is not Ellipsis}
                    journal.execute(
                        "UPDATE operations SET data=? WHERE id=?", (json.dumps(entry), uid)
                    )

    def missing_survivor(self, path="b.mp4", **options):
        """Ask the guard of N. Return the text about the damaged entry of T."""
        session = Session.recovery(self.db, self.home, "N")
        state = json.loads(catalog.stamp((self.inner / path).stat()))
        lrf = options.pop("lrf", None)
        with self.mounted(options.pop("connected", True)):
            try:
                CleanupGuards(session).check(path, state, [], lrf=lrf, **options)
            except Stale as exc:
                self.assertIn("Volume 'T' has a damaged recovery journal entry", str(exc))
                self.assertIn(f"{path!r} can be that copy.", str(exc))
                return str(exc)

    def test_entry_without_its_survivor_blocks_other_volumes(self):
        for name, damage in (
            ("null", {"survivor": None}),
            ("empty", {"survivor": {}}),
            ("missing", {"survivor": Ellipsis}),
            ("older entry", {"survivor": Ellipsis, "last_copy": Ellipsis}),
            ("pair", {"survivor": None, "whole": None, "preview_id": "0" * 32}),
            # A trim can lack a survivor, but then the field is null.
            ("empty in a trim", {"survivor": {}, "whole": None}),
        ):
            for connected in (True, False):
                with self.subTest(name, connected=connected):
                    self.start(self.keep_for_undo)
                    self.lose_survivor(**damage)
                    self.assertIn("See 'A damaged", self.missing_survivor(connected=connected))
                    # The copy can have any name, but it has the size of the original.
                    self.assertTrue(self.missing_survivor("c.mp4", connected=connected))
                    (self.inner / "d.mp4").write_bytes(b"another recording")
                    self.assertIsNone(self.missing_survivor("d.mp4", connected=connected))
                    self.freeze(code=2)
        # The refusal stops one clip. Both ways out of the guide lead to a plan for the others.
        shutil.copyfile(self.inner / "d.mp4", self.inner / "e.mp4")
        self.scan("N", self.inner)
        self.decide("N", "d.mp4", "--reject")
        self.freeze(code=2)
        self.freeze("N", "--clip", "d.mp4")
        self.decide("N", "b.mp4", "--undecided")
        self.freeze()

    def test_entry_without_its_survivor_blocks_a_purge(self):
        self.start(self.keep_for_undo)
        entry = self.quarantine()
        self.lose_survivor(survivor=None)
        with self.mounted():
            service = Purge(Session.recovery(self.db, self.home, "N"))
            selection = {"ids": [entry["id"]], "goal_bytes": 0}
            (blocked,) = service.preview(selection)["blocked"]
            self.assertIn("no longer names the copy that must stay", blocked["error"])
            self.assertIn("Restore it first.", blocked["error"])
            with patch.object(CleanupGuards, "check"):
                permit = confirmation(service.preview(selection))
            self.assertTrue(service.commit(permit)["errors"])
            self.approve("restore", "--volume", "N", entry["id"], "--apply")
        self.assertEqual(self.clip.read_bytes(), b"0123456789")

    def test_entry_without_its_survivor_under_a_second_volume_name(self):
        """N is the same folder as T, or one inside it at its real path."""
        for folder, path in ((self.outer, "v/b.mp4"), (self.inner, "b.mp4")):
            with self.subTest(path):
                self.start(self.keep_for_undo)
                with self.db:
                    self.db.execute("DELETE FROM roots WHERE name='N'")
                    self.db.execute("DELETE FROM clips WHERE root='N'")
                self.lose_survivor(survivor=None)
                self.scan("N", folder, "-r")
                self.decide("N", path, "--reject")
                self.plan.unlink(missing_ok=True)
                result = self.invoke("plan", "--volume", "N", "--out", self.plan, code=2)
                self.assertIn("Volume 'T' has a damaged recovery", result["errors"][0]["error"])

    def test_entry_that_never_had_a_survivor_blocks_nothing_else(self):
        for name, values in (
            ("last copy", {"survivor": None, "last_copy": True}),
            ("trim", {"survivor": None, "whole": None}),
        ):
            for state in ("applied", "restored"):
                with self.subTest(name, state=state):
                    self.start(self.keep_for_undo)
                    self.lose_survivor(state=state, **values)
                    self.assertIsNone(self.missing_survivor())
                    self.freeze()
        # A finished entry needs no copy any more.
        self.start(self.keep_for_undo)
        self.lose_survivor(state="restored", survivor=None)
        self.assertIsNone(self.missing_survivor())

    def test_entry_without_its_survivor_on_another_drive(self):
        self.start(self.keep_for_undo)
        self.lose_survivor(survivor=None)
        # An unchanged clip proves that T is in its own place.
        self.scan_outer("-r", "--exclude", "v/b.mp4")
        old = self.outer.lstat().st_dev + 1
        self.move_outer(device=old)
        stat = Path.stat

        def own_drive(path, **options):
            info = stat(path, **options)
            return on_drive(info, old) if self.alias in (path, *path.parents) else info

        with patch.object(Path, "stat", own_drive):
            self.assertIsNone(self.missing_survivor())
            # Without an unchanged clip, T can be a copy. A new scan ends that, as the guide says.
            (self.inner / "c.mp4").chmod(0o600)
            self.assertTrue(self.missing_survivor())
            self.move_outer(self.outer, device=self.outer.lstat().st_dev)
            self.scan_outer("-r", "--exclude", "v/b.mp4")
            self.move_outer(device=old)
            self.assertIsNone(self.missing_survivor())
        # While that drive is away, its number proves nothing.
        self.assertTrue(self.missing_survivor(connected=False))

    def test_entry_without_its_survivor_and_size(self):
        """Damage can hide the size of the copy too. Then every clip can be the one."""
        for value in ([1, 2], [1, 2, "10", 4, "0" * 64], [1, 2, None, 4, "0" * 64], None):
            with self.subTest(value=value):
                self.start(self.keep_for_undo)
                self.lose_survivor(survivor=None, original=value)
                error = self.freeze(code=2)["errors"][0]["error"]
                self.assertRegex(error, "^Volume 'T' has a damaged recovery journal entry. Check")

    def test_entry_without_the_survivor_of_an_lrf(self):
        self.start(self.keep_for_undo)
        self.lose_survivor(survivor=None, original=[1, 2, 7, 4, "0" * 64])
        self.lrf.write_bytes(b"preview")
        self.assertIsNone(self.missing_survivor())
        lrf = {"path": "b.LRF", "stamp": catalog.stamp(self.lrf.stat())}
        self.assertTrue(self.missing_survivor(lrf=lrf))

    def test_damaged_entries_name_the_volume(self):
        self.scan_both("--reject")
        with self.db:
            self.db.execute("UPDATE roots SET device=1, inode='1', path='/gone' WHERE name='T'")
        lrf = {"path": "v/b.LRF", "stamp": "[1, 2, 3, 4, 5, 1]"}
        for column, value in (
            ("lrf", {"path": "v/b.LRF"}),
            ("lrf", {"stamp": lrf["stamp"]}),
            ("lrf", {**lrf, "path": 5}),
            ("lrf", {**lrf, "stamp": "[1, 2]"}),
            ("lrf", {**lrf, "stamp": '[1, "2", 3, 4, 5, 1]'}),
            ("lrf", {**lrf, "stamp": 7}),
            ("lrf", ["v/b.LRF"]),
            ("lrf", 7),
            ("lrf", "{"),
            ("lrf", "[" * 200_000),
            ("stamp", "{"),
            ("stamp", 7),
        ):
            with self.subTest(column=column, value=str(value)[:40]):
                raw = value if isinstance(value, str) else json.dumps(value)
                with self.db:
                    self.db.execute(
                        f"UPDATE clips SET {column}=? WHERE root='T' AND path='v/b.mp4'", (raw,)
                    )
                self.plan.unlink(missing_ok=True)
                error = self.freeze(code=2)["errors"][0]["error"]
                self.assertRegex(error, "^Volume 'T' has a damaged catalog entry")
                self.assertFalse(self.plan.exists())
                with self.db:
                    self.db.execute(
                        "UPDATE clips SET lrf=NULL, stamp=? WHERE root='T'", (lrf["stamp"],)
                    )
        self.freeze()

    def test_damaged_mark_or_journal_entry_names_the_volume(self):
        self.start(lambda: self.mark("keep", "v/b.mp4"))
        self.move_outer("/gone", device=1, inode="1")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review:
            for evidence in ("{", "[]", '{"root": {}, "item": {"cards": [{"id": 1}]}}'):
                with review:
                    review.execute("UPDATE mark_context SET evidence=?", (evidence,))
                error = self.freeze(code=2)["errors"][0]["error"]
                self.assertRegex(error, "^Volume 'T' has a damaged review mark")
            with review:
                review.execute("UPDATE mark_context SET volume='N'")
            guards = CleanupGuards(Session.recovery(self.db, self.home, "N"))
            guards.review.refresh()
            with self.assertRaisesRegex(Stale, "^Volume 'N' has a damaged review mark"):
                guards.intervals()
            with review:
                review.execute("DELETE FROM mark_context")
                review.execute("INSERT INTO marks(segment,revision,choice) VALUES('x',1,'keep')")
            try:
                guards.intervals()
            except Stale as exc:
                # While the error exists, an open query would lock out every writer.
                store = self.home / "review.sqlite"
                with closing(sqlite3.connect(store, timeout=0)) as other, other:
                    other.execute("DELETE FROM marks")
                self.assertIn("Unmapped older segment decision", str(exc))
            else:
                self.fail("A mark without its evidence must stop cleanup.")
        self.start(self.keep_for_undo)
        self.move_outer("/gone", device=1, inode="1")
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as journal:
            ((data,),) = journal.execute("SELECT data FROM operations").fetchall()
            for changed in ("{", "[]", json.dumps({**json.loads(data), "path": 5})):
                with journal:
                    journal.execute("UPDATE operations SET data=?", (changed,))
                error = self.freeze(code=2)["errors"][0]["error"]
                self.assertRegex(error, "^Volume 'T' has a damaged recovery journal entry")

    def test_saved_data_is_read_again_only_after_a_change(self):
        self.scan_both("--reject")
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='T'")
        self.move_outer("/gone", device=1, inode="1")
        session = Session.recovery(self.db, self.home, "N")
        state = json.loads(catalog.stamp(self.clip.stat()))
        read = Database.rows
        queries = []

        def counted(database, sql, *values):
            queries.append((database.path.name, values))
            return read(database, sql, *values)

        def check():
            queries.clear()
            CleanupGuards(session).check("b.mp4", state, [])
            return queries.count(("catalog.sqlite", ("T",)))

        with self.mounted(), patch.object(Database, "rows", counted):
            self.assertEqual([check(), check(), check()], [1, 0, 0])
            self.assertEqual(queries, [])
            with self.db:
                self.db.execute(
                    """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                    VALUES('T','v/other.mp4',1,1,'[1, 2, 3, 4, 5, 1]','[]','[]')"""
                )
            self.assertEqual([check(), check()], [1, 0])
            # The same file under another name, as after a restored backup of the work folder.
            target = self.home / "catalog.sqlite"
            copy = self.home / "copy"
            shutil.copyfile(target, copy)
            with closing(sqlite3.connect(copy)) as db, db:
                db.execute("UPDATE clips SET stamp=? WHERE root='T'", (json.dumps(state),))
            os.replace(copy, target)
            with self.assertRaisesRegex(Stale, "Volume 'T'"):
                check()
        # A journal that has been removed leaves no results.
        journal = Database(self.home / "journal")
        shutil.copyfile(target, journal.path)
        journal.refresh()
        journal.results["key"] = "saved"
        journal.path.unlink()
        journal.refresh()
        self.assertEqual((journal.results, journal.rows("SELECT 1")), ({}, []))

    def test_decision_during_a_batch_is_seen(self):
        self.scan_both("--reject")
        self.scan_outer()
        self.move_outer()
        session = Session.recovery(self.db, self.home, "N")
        state = json.loads(catalog.stamp(self.clip.stat()))
        with self.mounted():
            CleanupGuards(session).check("b.mp4", state, [])
            with closing(sqlite3.connect(self.home / "review.sqlite")) as review, review:
                review.execute("UPDATE library SET held=1 WHERE volume='T'")
            with self.assertRaisesRegex(Stale, "Volume 'T'"):
                CleanupGuards(session).check("b.mp4", state, [])

    def test_changed_files_and_missing_recordings(self):
        def edit():
            self.clip.write_bytes(b"edited in place")

        def edit_all():
            for file in (self.first, self.clip):
                file.write_bytes(b"edited in place")

        def replace():
            new = self.inner / "new"
            new.write_bytes(b"another file")
            new.rename(self.clip)

        def rename():
            self.clip.rename(self.inner / "renamed.mp4")

        def forget():
            # A scan without -r drops recordings in subfolders. The hold stays.
            self.scan_outer()

        self.scan_both("--reject")
        replace()
        self.assertTrue(self.blocked())
        for change, path, connected, offline in (
            (None, "b.mp4", True, True),
            (edit, "b.mp4", True, True),
            (rename, "renamed.mp4", True, True),
            # The unchanged clip in the same folder shows where it belongs.
            (replace, "b.mp4", True, True),
            # The ID of the hold contains the state of the file.
            (forget, "b.mp4", True, True),
            # Without the outer folder nothing ties these files to its recordings.
            (edit_all, "b.mp4", True, False),
            (lambda: (forget(), edit()), "b.mp4", True, False),
        ):
            with self.subTest(change=change and change.__name__):
                for file in self.inner.iterdir():
                    file.unlink()
                for file in (self.first, self.clip):
                    file.write_bytes(b"0123456789")
                self.scan_both()
                if change:
                    change()
                self.scan("N", self.inner)
                self.move_outer()
                self.assertEqual(self.blocked(path), connected)
                self.assertEqual(self.blocked(path, connected=False), offline)

    def test_outer_volume_with_an_old_device_number(self):
        self.scan_both()
        old = self.outer.lstat().st_dev + 1
        missing = self.home.parent / "missing"
        for path in (self.alias, missing):
            self.move_outer(path, device=old)
            self.assertTrue(self.blocked(), path)
        # An edited clip needs one unchanged recording beside it.
        self.clip.write_bytes(b"edited in place")
        self.scan("N", self.inner)
        for path in (self.alias, missing):
            self.move_outer(path, device=old)
            self.assertTrue(self.blocked(), path)
        self.first.write_bytes(b"also edited")
        self.scan("N", self.inner)
        self.move_outer(device=old)
        self.assertFalse(self.blocked())

    def test_unchanged_neighbor_that_only_the_outer_volume_lists(self):
        self.scan_both("--reject")
        self.clip.write_bytes(b"edited in place")
        self.scan("N", self.inner, "--exclude", "a.mp4")
        self.move_outer(device=self.outer.lstat().st_dev + 1)
        self.assertTrue(self.blocked())

    def test_mark_in_a_returned_volume_folder(self):
        # T is the same folder. Its drive returned with a new number at another path.
        self.scan("T", self.inner)
        self.mark("keep", "b.mp4")
        self.scan("N", self.inner)
        self.move_outer("/gone", device=self.inner.lstat().st_dev + 1)
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='T'")
        self.assertTrue(self.blocked())
        self.assertFalse(self.blocked("a.mp4"))

    def test_copy_of_a_connected_drive_is_not_a_second_mount(self):
        self.scan_both()
        old = self.outer.lstat().st_dev + 1
        self.move_outer(device=old)
        stat = Path.stat

        def own_drive(path, **options):
            info = stat(path, **options)
            return on_drive(info, old) if self.alias in (path, *path.parents) else info

        self.assertTrue(self.blocked())
        with patch.object(Path, "stat", own_drive):
            self.assertFalse(self.blocked())

    def test_other_drive_with_equal_numbers_can_be_cleaned_up(self):
        self.scan_both("--reject")
        stamp = json.loads(catalog.stamp(self.clip.stat()))
        number = str(self.inner.stat().st_ino)
        for name, state, blocked in (
            ("v/b.mp4", [stamp[0], stamp[1] + 1, *stamp[2:]], False),
            ("v/other.mp4", [*stamp[:2], 1, 1, 1, 1], False),
            ("v/b.mp4", [*stamp[:2], 1, 1, 1, 1], False),
            ("v/b.mp4", stamp, True),
        ):
            # The first drive is away. Its folder had the number of the subfolder or its own.
            for inode in (number, "1"):
                with self.subTest(name=name, state=state, inode=inode):
                    self.move_outer(self.home.parent / "missing", inode=inode)
                    with self.db:
                        self.db.execute("DELETE FROM clips WHERE root='T'")
                        self.db.execute(
                            """INSERT INTO clips
                            (root,path,generation,size,stamp,protections,companions)
                            VALUES('T',?,1,1,?,'[]','[]')""",
                            (name, json.dumps(state)),
                        )
                    # The subfolder is the volume folder of N, so its own number always blocks.
                    self.assertEqual(self.blocked(), blocked or inode == number)
        self.freeze(code=2)
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='T'")
        self.freeze()

    def test_moved_clip_is_free_after_a_new_scan(self):
        sibling = self.outer.parent / "sibling"
        sibling.mkdir()
        moved = sibling / "c.mp4"
        moved.write_bytes(b"0123456789")
        self.scan("T", sibling)
        moved.rename(self.clip)
        self.scan("N", self.inner)
        self.assertTrue(self.blocked())
        self.scan("T", sibling)
        self.assertFalse(self.blocked())

    def test_hard_link_in_another_volume_blocks_until_it_is_scanned_again(self):
        sibling = self.outer.parent / "sibling"
        sibling.mkdir()
        os.link(self.clip, sibling / "link.mp4")
        self.scan("T", sibling)
        self.scan("N", self.inner)
        self.assertTrue(self.blocked())
        (sibling / "link.mp4").unlink()
        self.assertTrue(self.blocked())
        self.scan("T", sibling)
        self.assertFalse(self.blocked())

    def test_unchanged_lrf_identifies_a_replaced_clip(self):
        for path in (self.first, self.clip):
            path.with_suffix(".LRF").write_bytes(b"preview")
        self.scan_both("--reject")
        replaced = self.inner / "new"
        replaced.write_bytes(self.clip.read_bytes())
        replaced.rename(self.clip)
        self.scan("N", self.inner)
        self.decide("N", "b.mp4", "--reject")
        self.move_outer(self.home.parent / "missing")
        with self.db:
            # The clip had another name there, so only the LRF shows that it is the same.
            self.db.execute("UPDATE clips SET path='v/other.mp4' WHERE path='v/b.mp4'")
        self.freeze(code=2)
        self.freeze("N", "--with-lrf", code=2)
        # The LRF has its own purge after that of its clip.
        self.assertTrue(self.blocked("b.LRF"))
        entry = self.quarantine("--with-lrf")
        with self.mounted():
            service = Purge(Session.recovery(self.db, self.home, "N"))
            result = service.preview({"ids": [entry["id"]], "goal_bytes": 0})
        self.assertIn("Volume 'T'", result["blocked"][0]["error"])

    def test_unrelated_drive_is_read_once_for_each_clip(self):
        self.scan_both()
        other = self.home.parent / "nas"
        other.mkdir()
        with self.db:
            self.db.execute("UPDATE clips SET stamp='[1, 2, 3, 4, 5, 1]' WHERE root='T'")
        self.move_outer(other, device=1, inode="1")
        stat = Path.stat
        read = []

        def another_drive(path, **options):
            if path == other or other in path.parents:
                read.append(path)
                return on_drive(stat(other, **options), 1)
            return stat(path, **options)

        with patch.object(Path, "stat", another_drive):
            self.assertFalse(self.blocked())
        self.assertEqual(read, [other])


if __name__ == "__main__":
    unittest.main()
