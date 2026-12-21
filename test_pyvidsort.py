import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime

from pyvidsort import organize


class SortTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name)
        self.dest = self.source / "sorted"
        self.video = self.source / "clip.MOV"
        self.video.write_bytes(b"video")

    def test_preview_writes_nothing(self):
        organize(self.source, self.dest)
        self.assertFalse(self.dest.exists())

    def test_date_preserves_original(self):
        organize(self.source, self.dest, apply=True)
        date = datetime.fromtimestamp(self.video.stat().st_mtime)
        target = self.dest / date.strftime("%Y/%m") / self.video.name
        self.assertEqual(target.read_bytes(), self.video.read_bytes())

    def test_format_filters_and_skips_existing(self):
        (self.source / "notes.txt").touch()
        organize(self.source, self.dest, "format", True)
        self.assertEqual(list(self.dest.iterdir()), [self.dest / "mov"])
        self.video.write_bytes(b"changed")
        organize(self.source, self.dest, "format", True)
        self.assertEqual((self.dest / "mov/clip.MOV").read_bytes(), b"video")
