import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import embed
from pyvidsort.cli import main
from test_inventory import snapshot

TOOLS = all(
    shutil.which(tool) for tool in ("exiftool", "mkvpropedit", "mkvextract", "ffprobe", "ffmpeg")
)


class EmbedTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.root = folder / "originals"
        self.dest = folder / "outputs"
        self.home = folder / "work"
        self.root.mkdir()
        self.dest.mkdir()

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([*map(str, args), "--json", "--work-dir", str(self.home)])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue()) if code != 130 else None

    def prepare(self, ext="mp4", *extra, real=True):
        source = self.root / ("clip." + ext)
        if real:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-n",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=128x72:r=10:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=d=1",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "1",
                    "-c:a",
                    "aac",
                    "-metadata",
                    "title=Example",
                    "-colorspace",
                    "bt709",
                    *extra,
                    str(source),
                ],
                check=True,
            )
        else:
            source.write_bytes(b"untouched")
        self.invoke("scan", self.root)
        uid = next(
            i["id"]
            for i in self.invoke("find", "--volume", "originals")["items"]
            if i["path"] == source.name
        )
        self.invoke("tag", "add", uid, "--tag", "café", "--tag", "夕日", "--notes", "private")
        self.target = self.dest / source.name
        self.args = ["tags", "embed", uid, "--output", self.target]
        self.before = snapshot(self.root)
        return source

    def test_preflight_and_no_in_place(self):
        source = self.prepare(real=False)
        with patch("pyvidsort.embed.shutil.which", return_value=None):
            self.assertIn("sidecar", str(self.invoke(*self.args, code=2)))
        with patch("pyvidsort.embed.shutil.which", return_value=True):
            self.invoke(*self.args[:-1], source, "--apply", code=2)
            self.invoke(*self.args[:-1], self.dest / "out.mov", "--apply", code=2)
            with patch("pyvidsort.quarantine.available", return_value=1024):
                self.assertIn("space", str(self.invoke(*self.args, "--apply", code=2)))
            self.target.write_bytes(b"mine")
            self.invoke(*self.args, "--apply", code=2)
            self.assertEqual(self.target.read_bytes(), b"mine")
        self.assertEqual(self.before, snapshot(self.root))

    def test_reject_delimiters_and_camera(self):
        self.prepare(real=False)
        self.invoke("tag", "add", self.args[2], "--tag", "salt,pepper")
        self.assertIn("commas", str(self.invoke(*self.args, "--apply", code=2)))
        self.prepare("mxf", real=False)
        self.assertIn("derivative", str(self.invoke(*self.args, "--apply", code=2)))
        self.assertEqual(self.before, snapshot(self.root))

    @unittest.skipUnless(TOOLS, "optional metadata test image")
    def test_verified_matrix_and_rescan(self):
        for ext in ("mov", "mp4", "mkv"):
            with self.subTest(ext=ext):
                src = self.prepare(ext)
                preview = self.invoke(*self.args, "--preview")
                self.assertFalse(preview["applied"])
                self.assertEqual(preview["streams"], ["h264", "aac"])
                self.assertFalse(self.target.exists())
                result = self.invoke(*self.args, "--apply")
                self.assertTrue(result["applied"])
                self.assertGreater(result["packets"], 10)
                self.assertNotEqual(src.read_bytes(), self.target.read_bytes())
                self.assertNotIn(b"private", self.target.read_bytes())
                self.assertEqual(self.before, snapshot(self.root))
        self.invoke("scan", self.dest)
        exported = self.invoke("find", "--volume", "outputs")["items"]
        self.assertEqual(len(exported), 3)
        for item in exported:
            self.assertEqual(item["data"]["keywords"], [])
            self.invoke("tags", "inspect", item["id"], "--apply")
            found = self.invoke("find", "--volume", "outputs", "--tag", "夕日")["items"]
            self.assertEqual(
                next(i for i in found if i["id"] == item["id"])["data"]["keywords"],
                ["café", "夕日"],
            )

    @unittest.skipUnless(TOOLS, "optional metadata test image")
    def test_single_mkv_keyword_and_space_loss(self):
        self.prepare("mkv")
        self.invoke("tag", "merge", self.args[2], "--rename", "夕日", "café", "--apply")
        with patch("pyvidsort.quarantine.available", side_effect=[2**30, 0]):
            self.assertIn("reserve", str(self.invoke(*self.args, "--apply", code=2)))
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.invoke(*self.args, "--apply")["keywords"], ["café"])
        self.assertEqual(self.before, snapshot(self.root))

    @unittest.skipUnless(TOOLS, "optional metadata test image")
    def test_cancel_corruption_and_publish_race(self):
        self.prepare()
        with patch.object(embed, "write_keywords", side_effect=KeyboardInterrupt):
            self.invoke(*self.args, "--apply", code=130)
        with patch.object(embed, "packets", side_effect=[(1, "a"), (1, "b")]):
            self.assertIn("packets changed", str(self.invoke(*self.args, "--apply", code=2)))
        with patch.object(embed, "write_keywords"):
            self.assertIn("readback", str(self.invoke(*self.args, "--apply", code=2)))
        self.assertEqual(list(self.dest.iterdir()), [])
        original = embed.write_keywords

        def collide(*args):
            original(*args)
            self.target.write_bytes(b"existing")

        def alter_title(folder, name, *args):
            original(folder, name, *args)
            embed.run(
                [*embed.EXIF, "-overwrite_original", "-ItemList:Title=Changed", name], cwd=folder
            )

        with patch.object(embed, "write_keywords", alter_title):
            self.assertIn("changed", str(self.invoke(*self.args, "--apply", code=2)))
        self.assertEqual(list(self.dest.iterdir()), [])
        with patch.object(embed, "write_keywords", collide):
            self.invoke(*self.args, "--apply", code=2)
        self.assertEqual(self.target.read_bytes(), b"existing")
        self.assertEqual(self.before, snapshot(self.root))

    @unittest.skipUnless(TOOLS, "optional metadata test image")
    def test_conflicting_tags_timecode_hdr(self):
        for ext, extra in (
            ("mp4", ("-metadata", "keywords=old")),
            ("mov", ("-timecode", "01:02:03:04")),
            ("mkv", ("-x264-params", "transfer=smpte2084:colorprim=bt2020")),
        ):
            src = self.prepare(ext, *extra)
            if ext == "mkv":
                with src.open("rb") as f:
                    info = json.loads(embed.run(embed.probe(f, "-show_streams", "-of", "json"), f))
                    self.assertEqual(info["streams"][0]["color_transfer"], "smpte2084")
            self.invoke(*self.args, "--apply", code=2)
            self.assertEqual(list(self.dest.iterdir()), [])
            self.assertEqual(self.before, snapshot(self.root))
