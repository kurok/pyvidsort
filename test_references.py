"""Reference JPEG cache and exact metadata relinking with generated recordings."""

import base64
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import references
from pyvidsort.cli import main, parser, run
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tools.fixtures import generate


@unittest.skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg"), "Requires FFmpeg")
class ReferenceTests(unittest.TestCase):
    def cli(self, *args, code=0, redact=False):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = main(
                [*map(str, args), "--work-dir", str(self.home), "--redact" if redact else "--json"]
            )
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue()) if out.getvalue() else None

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name).resolve()
        self.root, self.home = self.base / "card", self.base / "work"
        generate(self.root)
        self.cli("scan", self.root / "a", "--volume", "Old", "--profile", "light")
        self.before = (self.root / "a/001.mp4").read_bytes()
        self.uid = self.cli("find")["items"][0]["id"]
        self.cli("tag", "add", self.uid, "--tag", "café", "--in", 0.5, "--out", 1.5)
        self.browser = Library(
            run(
                parser().parse_args(
                    ["web", "--library", "--volume", "Old", "--work-dir", str(self.home)]
                )
            )
        )

    def test_disconnected_reference_and_cache_prune(self):
        request = {"action": "reference", "id": self.uid}
        self.assertIsNone(self.browser.request(request)["image"])
        self.cli("reference", self.uid, "--cache-mib", 0, code=2)
        self.assertFalse((self.home / "previews").exists())
        result = self.cli("reference", self.uid, "--cache-mib", 1)
        frame = Path(result["reference"])
        self.assertGreaterEqual(result["at"], 0.5)
        self.assertTrue(frame.read_bytes().startswith(b"\xff\xd8"))
        self.assertEqual(frame.stat().st_mode & 0o077, 0)
        self.assertNotIn(self.uid, json.dumps(self.cli("reference", self.uid, redact=True)))
        moved = (self.root / "a").rename(self.base / "disconnected")
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            self.assertEqual(
                base64.b64decode(self.browser.request(request)["image"]), frame.read_bytes()
            )
            with self.assertRaises(Stale):
                self.browser.request({"action": "save-reference", "id": self.uid, "at": 0})
            found = ["find", "--offline-only", "--tag", "CAFÉ", "--references"]
            self.assertIn("reference", self.cli(*found)["items"][0])
            self.cli("cache", "prune", "--max-mib", 0)
            self.assertIsNone(self.browser.request(request)["image"])
            item = self.cli(*found)["items"][0]
            self.assertNotIn("reference", item)
            self.assertEqual(item["seek"], 0.5)
        moved.rename(self.root / "a")
        self.assertEqual((self.root / "a/001.mp4").read_bytes(), self.before)

    def test_find_matching_later_select_after_eviction_and_reconnect(self):
        self.cli("reference", self.uid, "--cache-mib", 1)
        self.cli(
            "tag",
            "add",
            self.uid,
            "--tag",
            "café",
            "--tag",
            "interview",
            "--in",
            1.25,
            "--out",
            1.75,
            "--name",
            "Final act",
            "--notes",
            "入場",
        )
        self.cli("cache", "prune", "--max-mib", 0)
        moved = (self.root / "a").rename(self.base / "disconnected")
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            found = self.cli("find", "--include-offline", "--search", "入場", "--save-as", "Doors")
            self.assertEqual(found["items"][0]["seek"], 1.25)
            self.assertFalse(found["items"][0]["online"])
            self.assertEqual(
                self.cli("find", "--include-offline", "--tag", "café", "--tag", "interview")[
                    "items"
                ][0]["seek"],
                1.25,
            )
            self.assertEqual(
                self.cli(
                    "find", "--include-offline", "--tag", "café", "--tag", "interview", "--any-tag"
                )["items"][0]["seek"],
                0.5,
            )
        moved.rename(self.root / "a")
        reopened = self.browser.request({"action": "find", "collection": "Doors"})
        self.assertTrue(reopened["items"][0]["editable"])
        self.assertEqual(reopened["items"][0]["seek"], 1.25)
        self.assertEqual(
            self.browser.request({"action": "find", "search": "FINAL ACT", "tags": ["CAFÉ"]})[
                "items"
            ][0]["seek"],
            1.25,
        )
        self.assertIsNone(self.browser.request({"action": "reference", "id": self.uid})["image"])
        self.assertEqual((self.root / "a/001.mp4").read_bytes(), self.before)

    def test_shared_cap_changed_source_and_link(self):
        previews = self.home / "previews"
        previews.mkdir()
        old = previews / references.filename("a" * 32)
        old.write_bytes(bytes(1 << 20))
        result = self.cli("reference", self.uid, "--cache-mib", 1)
        self.assertLess(result["cache_bytes"], 1 << 20)
        self.assertFalse(old.exists())
        frame = Path(result["reference"])
        frame.unlink()
        frame.symlink_to(self.root / "a/001.mp4")
        self.assertIsNone(references.read(self.home, self.uid))
        self.cli("reference", self.uid, code=2)
        self.assertEqual((self.root / "a/001.mp4").read_bytes(), self.before)
        frame.unlink()
        self.cli("reference", self.uid, "--at", "nan", code=2)
        (self.root / "a/001.mp4").write_bytes(b"changed")
        self.cli("reference", self.uid, code=2)
        self.assertFalse(frame.exists())

    def test_changed_mount_two_candidates_and_protected_destination(self):
        document = self.home / "tags.json"
        self.cli("tags", "export", "--clip", self.uid, "--portable", "--output", document)
        moved = (self.root / "a").rename(self.base / "new-mount")
        shutil.copyfile(moved / "001.mp4", moved / "duplicate.mp4")
        self.cli("scan", moved, "--volume", "New", "--profile", "light")
        incoming = ["tags", "import", document, "--volume", "New", "--match-by-content"]
        self.cli(*incoming, "--apply", code=2)
        destination = next(
            i for i in self.cli("find", "--volume", "New")["items"] if i["path"] == "001.mp4"
        )
        self.assertNotEqual(self.uid, destination["id"])
        command = [*incoming, "--clip", destination["id"]]
        self.assertFalse(self.cli(*command, "--preview")["applied"])
        self.assertFalse(self.cli("find", "--tag", "café")["items"])
        self.cli(*command, "--apply")
        result = self.cli("find", "--tag", "café")["items"]
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["seek"], 0.5)
        self.assertTrue(result[0]["data"]["range_hold"])
        self.assertEqual(result[0]["data"]["choice"], "undecided")
        self.assertEqual((moved / "001.mp4").read_bytes(), self.before)
