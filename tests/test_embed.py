import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

from pyvidsort import embed
from pyvidsort.cli import main
from tests.test_inventory import snapshot

TOOLS = all(
    shutil.which(tool) for tool in ("exiftool", "mkvpropedit", "mkvextract", "ffprobe", "ffmpeg")
)
SHORT_TRACK_UIDS = (0x7CF7F9BF8633B6, 0x3456789ABCDEFA)


class EmbedTests(unittest.TestCase):
    def test_only_matching_padded_tag_targets_can_change_display(self):
        # A numeric-looking hexadecimal value, an internal NUL, and a full-width UID.
        uids = (0x123456, 0xAB00CD, 0xFEDCBA9876543210)
        tags = [
            f"<Tag><Targets><TrackUID>{uid}</TrackUID></Targets></Tag>".encode() for uid in uids
        ]

        def report(*values, title="Example"):
            fields = [("Matroska:TagTrackUID", json.dumps(value)) for value in values]
            fields.append(("Matroska:Title", json.dumps(title)))
            return {}, sorted(fields), tags

        full = "fedcba9876543210"
        old = report("", "", full)
        new = report(123456, "ab", full)
        self.assertTrue(embed.same_metadata(old, new))
        self.assertFalse(embed.same_metadata(new, old))
        for changed in (
            report(123456, "ac", full),
            report(123456, "ab"),
            report(123456, "ab", full, title="Other"),
            ({"duration": 9}, new[1], tags),
            ({}, new[1], tags[:-1]),
            ({}, new[1], None),
        ):
            self.assertFalse(embed.same_metadata(old, changed))
        self.assertFalse(embed.same_metadata(report("", "", ""), new))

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

    def mkv_tags(self, source):
        return ET.fromstring(subprocess.check_output(["mkvextract", str(source), "tags"]))

    def set_fixture_track_uids(self, source):
        targets = self.mkv_tags(source).findall("Tag/Targets/TrackUID")
        self.assertEqual(len(targets), len(SHORT_TRACK_UIDS))
        data = source.read_bytes()
        for target, uid in zip(targets, SHORT_TRACK_UIDS):
            old = int(target.text).to_bytes(8, "big")
            new = uid.to_bytes(8, "big")
            # FFmpeg encodes both unsigned UID elements with an eight-byte payload.
            # The replacement preserves element sizes and puts a NUL before each UID.
            for header in (b"\x73\xc5\x88", b"\x63\xc5\x88"):
                self.assertEqual(data.count(header + old), 1)
                data = data.replace(header + old, header + new, 1)
        source.write_bytes(data)

    def prepare(self, ext="mp4", *extra, real=True, short_track_uids=False):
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
                    *(("-write_crc32", "0") if short_track_uids else ()),
                    *extra,
                    str(source),
                ],
                check=True,
            )
        else:
            source.write_bytes(b"untouched")
        if short_track_uids:
            self.set_fixture_track_uids(source)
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
        # Only a tag file can bring in a keyword with a comma.
        labels = self.root.parent / "labels.json"
        self.invoke("tags", "export", "--clip", self.args[2], "--output", labels)
        data = json.loads(labels.read_text())
        data["rows"][0]["keywords"].append("salt,pepper")
        labels.write_text(json.dumps(data))
        self.invoke("tags", "import", labels, "--merge", "prefer-incoming", "--apply")
        self.assertIn("commas", str(self.invoke(*self.args, "--apply", code=2)))
        self.prepare("mxf", real=False)
        self.assertIn("derivative", str(self.invoke(*self.args, "--apply", code=2)))
        self.assertEqual(self.before, snapshot(self.root))

    @unittest.skipUnless(TOOLS, "optional metadata test image")
    def test_verified_matrix_and_rescan(self):
        for ext in ("mov", "mp4", "mkv"):
            with self.subTest(ext=ext):
                src = self.prepare(ext, short_track_uids=ext == "mkv")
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
                if ext == "mkv":
                    self.assertCountEqual(
                        [
                            int(target.text)
                            for target in self.mkv_tags(self.target).findall("Tag/Targets/TrackUID")
                        ],
                        SHORT_TRACK_UIDS,
                    )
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
    def test_mkv_rejects_changed_track_target(self):
        self.prepare("mkv", short_track_uids=True)
        original = embed.write_keywords

        def retarget(folder, name, *args):
            original(folder, name, *args)
            tags = self.mkv_tags(folder / name)
            targets = tags.findall("Tag/Targets/TrackUID")
            self.assertCountEqual([int(target.text) for target in targets], SHORT_TRACK_UIDS)
            targets[0].text = targets[1].text
            ET.ElementTree(tags).write(folder / "tags.xml", encoding="utf-8")
            embed.run(
                ["mkvpropedit", name, "--disable-language-ietf", "--tags", "all:tags.xml"],
                cwd=folder,
            )
            rewritten = self.mkv_tags(folder / name).findall("Tag/Targets/TrackUID")
            self.assertEqual([target.text for target in rewritten], [targets[1].text] * 2)

        with patch.object(embed, "write_keywords", retarget):
            self.assertIn("changed", str(self.invoke(*self.args, "--apply", code=2)))
        self.assertEqual(self.before, snapshot(self.root))
        self.assertEqual(list(self.dest.iterdir()), [])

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
