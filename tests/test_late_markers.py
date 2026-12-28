"""Marker files added to a live folder protect its recordings without a new scan."""

from collections import Counter
from unittest.mock import patch

from pyvidsort import quarantine, scan
from pyvidsort.cleanup import Cleanup
from pyvidsort.purge import Purge
from pyvidsort.resources import Budget
from pyvidsort.review import Session, Stale
from tests import test_purge, test_web


class LateMarkers(test_web.ReviewFixture):
    markers = (".keep", ".PrOtEcT", "edit.xmp.keep", "EDIT.MP4.XMP.PROTECT")

    def prepare_cleanup(self):
        self.original = self.target.read_bytes()
        self.reference.write_bytes(self.original)
        self.inventory()
        self.row["interval"] = [0, 7]
        self.session = Session(self.db, self.home, self.result)
        self.session.mark(dict(self.body, key=next(iter(self.session.items)), choice="delete"))
        return Cleanup(self.session, True)

    def add_unrelated_markers(self):
        (self.root / "other").mkdir()
        for path in ("other/.keep", "different.xmp.protect", "edit.txt.keep"):
            (self.root / path).touch()

    def test_late_markers_block_cleanup_preview_and_approved_move(self):
        service = self.prepare_cleanup()
        self.add_unrelated_markers()
        for name in self.markers:
            with self.subTest(marker=name):
                (row,) = service.preview()["files"]
                marker = self.root / name
                marker.touch()
                try:
                    with self.assertRaisesRegex(Stale, "Hold marker present"):
                        service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
                    preview = service.preview()
                    self.assertEqual(preview["files"], [])
                    self.assertTrue(preview["blocked"])
                    self.assertEqual(self.target.read_bytes(), self.original)
                    self.assertEqual(service.journal.records(), [])
                finally:
                    marker.unlink()

    def test_late_markers_block_purge_preview_and_approved_unlink(self):
        service = self.prepare_cleanup()
        (row,) = service.preview()["files"]
        service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        stored = self.root / quarantine.VAULT / row["id"] / "original.mp4"
        purge = Purge(self.session)
        selection = {"ids": [row["id"]], "goal_bytes": 0}
        self.add_unrelated_markers()
        for name in self.markers:
            with self.subTest(marker=name):
                permit = test_purge.confirmation(purge.preview(selection))
                marker = self.root / name
                marker.touch()
                try:
                    (error,) = purge.commit(permit)["errors"]
                    self.assertIn("former path", error["error"])
                    preview = purge.preview(selection)
                    self.assertNotIn("ticket", preview)
                    self.assertTrue(preview["blocked"])
                    self.assertEqual(stored.read_bytes(), self.original)
                finally:
                    marker.unlink()

    def test_marker_added_after_the_prepared_recheck_prevents_the_move(self):
        service = self.prepare_cleanup()
        (row,) = service.preview()["files"]
        marker = self.root / "edit.xmp.keep"
        check = quarantine.check_locations

        def check_and_add_marker(*args, **kwargs):
            check(*args, **kwargs)
            if kwargs.get("applying"):
                marker.touch()

        with (
            patch.object(quarantine, "check_locations", check_and_add_marker),
            self.assertRaisesRegex(Stale, "Hold marker present"),
        ):
            service.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        self.assertTrue(marker.is_file())
        self.assertEqual(self.target.read_bytes(), self.original)
        (record,) = service.journal.records()
        self.assertEqual(record["state"], "prepared")

    def test_inventory_records_folder_and_named_marker_protection(self):
        for folder in ("held", "directory", "named", "plain"):
            (self.root / folder).mkdir()
            for name in ("a.mp4", "b.mp4"):
                (self.root / folder / name).write_bytes(b"recording")
        (self.root / "held/.KEEP").touch()
        (self.root / "directory/.PROTECT").mkdir()
        (self.root / "named/A.XmP.PROTECT").touch()
        (self.root / "plain/a.txt.keep").touch()
        info = self.root.stat()
        rows = scan.inventory(
            self.root, info.st_dev, info.st_ino, True, [], [], Budget(self.home), Counter(), []
        )
        protected = {path for path, _, reasons, _, _ in rows if "hold marker" in reasons}
        self.assertEqual(
            protected,
            {"held/a.mp4", "held/b.mp4", "directory/a.mp4", "directory/b.mp4", "named/a.mp4"},
        )
