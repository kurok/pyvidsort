import errno
import glob
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unicodedata
import unittest
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from fnmatch import fnmatchcase
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import (
    catalog,
    duplicates,
    library,
    media,
    native,
    needs,
    plans,
    references,
    scan,
)
from pyvidsort.cli import main
from pyvidsort.duplicates import Clip, report_group
from pyvidsort.organize import is_helper
from pyvidsort.quarantine import check_neighbors, check_pair
from pyvidsort.resources import Budget, BudgetReached
from pyvidsort.review import Stale
from pyvidsort.scan import COMPANIONS, unmatched
from pyvidsort.workspace import Workspace
from tools.fixtures import generate, labeled

# What macOS writes beside a clip with an extended attribute on a drive such as exFAT.
HELPER = bytes.fromhex("0005160700020000") + b"Mac OS X        " + bytes.fromhex("0002")
HELPER = HELPER.ljust(4096, b"\0")


def snapshot(folder):
    return {
        p.relative_to(folder): (catalog.stamp(p.stat()), p.read_bytes())
        for p in folder.rglob("*")
        if p.is_file()
    }


@contextmanager
def before_ppn_and_klv():
    """Work like a version that did not know the PPN and KLV files of Sony."""
    sony = {suffix: catalog.SONY[suffix] for suffix in (".xml", ".bim")}
    with (
        patch.object(catalog, "SONY", sony),
        patch.object(scan, "COMPANIONS", scan.COMPANIONS - {".ppn", ".klv"}),
        patch.object(scan, "SIDECARS", scan.SIDECARS - {".ppn", ".klv"}),
    ):
        yield


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "旅 shoot"
        self.root.mkdir()
        self.work = self.home / "work"

    def video(self, name, content=b"clip"):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content)
        return path

    def invoke(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        fmt = [] if "--redact" in args else ["--json"]
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*map(str, args), "--work-dir", str(self.work), *fmt])
        self.assertEqual(result, code, (out.getvalue(), err.getvalue()))
        data = json.loads(out.getvalue())
        self.assertEqual(data["schema"], 1)
        return data

    def scan(self, *args, code=0):
        return self.invoke("scan", self.root, "-r", "--volume", "USB", *args, code=code)

    def duplicates(self, *args, code=0):
        return self.invoke("duplicates", "--volume", "USB", "--exact", *args, code=code)

    def test_read_only_inventory(self):
        self.video("-a 🎞.mov")
        self.video("a/ABC.MP4")
        self.video("b/ABC.MP4")
        self.video("skip/ignore.mp4")
        self.video(".pyvidsort-quarantine/q.mp4")
        self.video("ignore.txt")
        (self.root / "alias").symlink_to(self.root / "a", target_is_directory=True)
        (self.root / "link.mp4").symlink_to(self.root / "a/ABC.MP4")
        before = snapshot(self.root)
        self.root.chmod(0o555)
        try:
            with (
                patch.object(media, "tool", side_effect=AssertionError),
                patch.object(media, "open_checked", side_effect=AssertionError),
            ):
                data = self.scan("--exclude", "skip", "--details")
            self.assertEqual(data["files"], 3)
            self.assertEqual(data["folders"], {".": 4, "a": 4, "b": 4})
            self.assertEqual(data["metrics"]["charged_bytes"], 0)
            report = self.duplicates("--prefer", "b/*")
            self.assertEqual(report["groups"][0]["keeper"], "b/ABC.MP4")
            self.assertEqual(report["logical_potential_bytes"], 8)
            self.assertEqual(snapshot(self.root), before)
        finally:
            self.root.chmod(0o755)

    def test_sample_exclusions_match_literals_once_and_preserve_preview_rules(self):
        omitted = [f"camera/take[{i}]?*.mp4" for i in range(32)]
        for path in omitted:
            self.video(path)
        for path in (
            "camera/take1A.mp4",
            "camera/take1A.LRF",
            "camera/tuck.mp4",
            "camera/safe[1].mov",
            "camera/safe[1].lrf",
            "camera/safe[1].lrf.keep",
            "skip/foo.mp4",
        ):
            self.video(path)
        flags = [
            "--exclude=" + glob.escape(p)
            for p in [*omitted, "camera/TUCK.mp4", "camera/take1A.LRF", "skip"]
        ]
        with patch("pyvidsort.scan.fnmatchcase", wraps=fnmatchcase) as compare:
            result = self.scan(*flags, "--details")
        self.assertTrue(result["complete"])
        clips = {clip["path"]: clip for clip in result["clips"]}
        self.assertEqual(set(clips), {"camera/take1A.mp4", "camera/tuck.mp4", "camera/safe[1].mov"})
        self.assertIsNone(clips["camera/take1A.mp4"]["lrf"])
        self.assertEqual(clips["camera/safe[1].mov"]["lrf"], "camera/safe[1].lrf")
        self.assertIn("hold marker", result["protected"]["camera/safe[1].mov"])
        self.assertEqual(compare.call_count, 0)

    def test_mixed_exclusions_keep_case_sensitive_glob_semantics(self):
        names = ["abc.mp4", "abc[1].mp4", "abc1.mp4", "abc?.mp4", "abc*.mp4", "xyz.mov"]
        for name in names:
            self.video(name)
        for pattern in ("abc[12].mp4", "abc[[]?].mp4", "ab[!x]*", "abc[?].*", "*.[mM]ov", "["):
            with self.subTest(pattern=pattern):
                rules = [pattern, glob.escape("abc*.mp4")]
                result = self.scan("--details", *("--exclude=" + p for p in rules))
                self.assertEqual(
                    {clip["path"] for clip in result["clips"]},
                    {name for name in names if not any(fnmatchcase(name, p) for p in rules)},
                )

    def test_folders_are_compared_by_identity(self):
        child = self.root / "a" / "b"
        child.mkdir(parents=True)
        (self.home / "again").symlink_to(self.root, target_is_directory=True)
        similar = self.home / (self.root.name + "2")
        similar.mkdir()
        for path in (child, child / "missing" / "file.json", self.root):
            self.assertTrue(catalog.inside(path, self.root))
            self.assertTrue(catalog.inside(path, self.home / "again"))
        self.assertFalse(catalog.inside(similar, self.root))
        self.assertFalse(catalog.inside(self.root, child))
        self.assertFalse(catalog.inside(self.root, self.home / "missing"))

    @unittest.skipUnless(Path("/System/Volumes/Data").is_dir(), "Requires a macOS data volume")
    def test_data_volume_contains_folders_reached_through_a_firmlink(self):
        if self.root.stat().st_dev != catalog.DATA_VOLUME.stat().st_dev:
            self.skipTest("Requires a temporary folder on the data volume")
        self.assertTrue(catalog.inside(self.root, catalog.DATA_VOLUME))
        self.assertTrue(catalog.inside(self.home / "missing", catalog.DATA_VOLUME))
        self.assertFalse(catalog.inside(catalog.DATA_VOLUME, self.root))
        self.refused("non-overlapping work and source", "scan", catalog.DATA_VOLUME)

    def other_case(self):
        path = self.root.with_name(self.root.name.upper())
        if path == self.root or not path.exists():
            self.skipTest("Requires a file system that ignores case")
        return path

    def refused(self, message, *args):
        result = self.invoke(*args, code=2)
        self.assertIn(message, result["errors"][0]["error"])

    def test_case_variant_cannot_place_private_files_among_sources(self):
        self.video("a/one.mov")
        self.video("b/one.mov")
        other = self.other_case()
        self.work = other / "work"
        self.refused("non-overlapping work and source", "scan", self.root)
        self.assertFalse(self.work.exists())
        self.work = self.home / "work"
        self.scan()
        volume = ("--volume", "USB")
        inside = other / "a"
        self.refused(
            "outside source roots",
            *("review", *volume, "--list", "--evidence", "exact", "--output", inside / "out.csv"),
        )
        self.refused(
            "separate output directory",
            *("export", "selects", *volume, "--output", inside / "out.csv"),
        )
        self.refused(
            f"overlaps a scanned folder: volume 'USB' at {str(self.root)!r}",
            *("archive", "--collection", "favorites", "--dest", inside),
        )
        with closing(catalog.connect(self.work)) as db:
            with self.assertRaisesRegex(Stale, "outside source folders"):
                plans.write(db, None, inside / "plan.json", {})
            args = SimpleNamespace(volume="New", archive_dest=None, scan_folder=other)
            with self.assertRaisesRegex(ValueError, "Keep work, archive and source"):
                Workspace(db, self.root / "work", args)
        self.assertEqual(sorted(p.name for p in (self.root / "a").iterdir()), ["one.mov"])

    def test_case_variant_cannot_place_batch_files_among_sources(self):
        self.video("a/one.mov")
        other = self.other_case()
        job = self.home / "job.json"
        job.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "roots": [{"name": "USB", "path": self.root.name}],
                    "stages": ["scan"],
                }
            )
        )
        report = other / "a/report.json"
        self.refused("reports outside", "batch", "run", job, "--report", report)
        self.assertFalse(report.exists())
        self.work = other / "a"
        self.refused("work directory separate", "batch", "run", job)

    def test_case_variant_of_a_nested_root_is_not_a_keeper(self):
        self.video("a/same.mov")
        other = self.other_case()
        self.scan()
        self.invoke("scan", other / "a", "--volume", "Nested")
        self.refused(
            "non-overlapping scan roots",
            *("duplicates", "--volume", "USB", "--exact", "--keeper-volume", "Nested"),
        )

    def test_legacy_launcher_and_scan_flags(self):
        self.video("a.mp4")
        dest = self.home / "copies"
        subprocess.run(
            [sys.executable, "pyvidsort.py", self.root, dest], check=True, capture_output=True
        )
        self.assertFalse(dest.exists())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["scan", str(self.root), "--apply"])
        self.work = self.root / "no"
        self.scan(code=2)
        self.assertFalse(self.work.exists())

    def test_protected_and_retained(self):
        original = self.video("original.mp4")
        os.link(original, self.root / "alias.mp4")
        for path in [
            "clip.mp4",
            "clip.mp4.xmp",
            "DCIM/test.mov",
            "PRIVATE/AVCHD/clip.mts",
            "cam.braw",
            "taking.mp4",
            "taking.lock",
            "audio.mov",
            "audio.wav",
            "backup/test.mp4",
            "kept.mp4",
        ]:
            self.video(path)
        self.video("empty.mp4", b"")
        data = self.scan("--details")
        self.assertEqual(len(data["protected"]), 9)
        self.assertIn("possible active recording", data["protected"]["taking.mp4"])
        self.assertEqual(self.duplicates("--backup", "backup/*")["groups"], [])

    def test_card_layouts_with_ordinary_video_files_are_protected(self):
        cards = [
            "sony/PRIVATE/M4ROOT/CLIP/C0001.MP4",
            "sony/PRIVATE/M4ROOT/SUB/C0001S03.MP4",
            "sony/MP_ROOT/100ANV01/MAH00001.MP4",
            "lower/private/m4root/clip/c0002.mp4",
            "panasonic/PRIVATE/PANA_GRP/001RAQAM/A001C001.MOV",
            "canon/XFVC/REEL_0001/A_0001C001.MP4",
        ]
        for path in [*cards, "edit/CLIP/C0001.MP4", "copy.mp4"]:
            self.video(path)
        self.video("sony/PRIVATE/M4ROOT/CLIP/C0001M01.XML")
        self.video("sony/PRIVATE/M4ROOT/MEDIAPRO.XML")
        data = self.scan()
        expected = {p: ["camera structure or possible span"] for p in cards}
        expected["sony/PRIVATE/M4ROOT/CLIP/C0001.MP4"].insert(0, "companion")
        self.assertEqual(data["protected"], expected)
        (group,) = self.duplicates("--prefer", "copy.mp4")["groups"]
        self.assertEqual(group["copies"], ["edit/CLIP/C0001.MP4"])

    def test_each_folder_name_of_a_card_protects_its_clips(self):
        names = ["AVCHD", "BDMV", "DCIM", "PANA_PRIVATE", "PANA_GRP", "XDROOT", "BPAV"]
        names += ["CLIPINF", "M4ROOT", "MP_ROOT", "XFVC"]
        for name in names:
            self.video(f"{name}/sub/a.mp4")
        self.assertEqual(set(self.scan()["protected"]), {f"{n}/sub/a.mp4" for n in names})

    def test_exported_blu_ray_folder_is_protected_like_a_card(self):
        disc = ["BDMV/STREAM/a.mp4", "BDMV/CLIPINF/b.mp4", "export/clipinf/c.mp4"]
        # Generic names stay out of the list. Ordinary folders can have them too.
        for path in [*disc, "STREAM/a.mp4", "CONTENTS/CLIP/d.mp4"]:
            self.video(path)
        expected = {p: ["camera structure or possible span"] for p in disc}
        self.assertEqual(self.scan()["protected"], expected)

    def test_sony_metadata_protects_a_clip_outside_a_card(self):
        composed, decomposed = (unicodedata.normalize(f, "Café") for f in ("NFC", "NFD"))
        pairs = {
            "a/C0001.MP4": "C0001M01.XML",
            "b/c0002.mp4": "C0002M01.xml",
            "c/C0003.MP4": "c0003m01.XML",
            "d/709_001_01.MP4": "709_001_01M01.XML",
            f"e/{composed}.MP4": f"{decomposed}M01.XML",
            f"f/{decomposed}.MP4": f"{composed}M01.XML",
            "h/C0001.MP4": "C0001R01.BIM",
            "i/c0002.mp4": "C0002r01.bim",
            f"j/{composed}.MP4": f"{decomposed}R01.BIM",
            # The names that Finder gives to copies.
            "k/C0002 2.MP4": "C0002M01 2.XML",
            "l/c0002 COPY.mp4": "C0002m01 copy.xml",
            "m/C0002 copy 2.MP4": "C0002M01 copy 2.XML",
            "n/C0002 2.MP4": "C0002R01 2.BIM",
            f"o/{decomposed} 12.MP4": f"{composed}M01 12.XML",
            "p/709_001_01.MP4": "709_001_01I01.PPN",
            "q/c0001.mp4": "C0001i01.ppn",
            f"r/{composed}.MP4": f"{decomposed}I01.PPN",
            "s/C0001 2.MP4": "C0001I01 2.PPN",
            "t/C0001.MP4": "C0001M02.KLV",
            "u/C0001.MOV": "c0001m02.klv",
            f"v/{decomposed}.MP4": f"{composed}M02.KLV",
            "w/C0001 copy 2.MP4": "C0001M02 copy 2.KLV",
        }
        for path, name in pairs.items():
            self.video(path)
            self.video(f"{path[0]}/{name}", b"<NonRealTimeMeta/>")
        self.video("g/C0001.MP4")
        self.video("g/copy.mp4")
        before = snapshot(self.root)
        data = self.scan("--details")
        self.assertEqual(data["protected"], {path: ["companion"] for path in pairs})
        self.assertEqual(
            {c["path"]: c["companions"] for c in data["clips"] if c["companions"]},
            {path: [name] for path, name in pairs.items()},
        )
        report = self.duplicates()
        self.assertEqual(report["excluded"], data["protected"])
        (group,) = report["groups"]
        self.assertEqual([group["keeper"], *group["copies"]], ["g/C0001.MP4", "g/copy.mp4"])
        for path in pairs:
            with self.subTest(path=ascii(path)), self.assertRaisesRegex(Stale, "Companion"):
                check_neighbors(self.root / path[0], Path(path), None)
        self.assertEqual(snapshot(self.root), before)

    def test_metadata_of_another_clip_does_not_protect(self):
        self.video("C0001.MP4")
        for name in (
            "C0011M01.XML",
            "AC0001M01.XML",
            "C0001M02.XML",
            "C0001M1.XML",
            "C0001M011.XML",
            "C0001-M01.XML",
            "C0001M01.KLV",
            "C0001M01.JSON",
            "C0001M01.XML.txt",
            "._C0001M01.XML",
            "M01.XML",
            "other/C0001M01.XML",
            "C0011R01.BIM",
            "C0001R02.BIM",
            "C0001M01.BIM",
            "C0001R01.XML",
            "R01.BIM",
            "C0001M01 2.XML",
            "C0001R01 copy.BIM",
            "C0011I01.PPN",
            "AC0001I01.PPN",
            "C0001I02.PPN",
            "C0001I1.PPN",
            "C0001I011.PPN",
            "C0001-I01.PPN",
            "C0001M01.PPN",
            "C0001M02.PPN",
            "C0001İ01.PPN",
            "C0001ı01.PPN",
            "C0001I01 2.PPN",
            "C0001I01.PPN.txt",
            "._C0001I01.PPN",
            "I01.PPN",
            "other/C0001I01.PPN",
            "C0011M02.KLV",
            "C0001M03.KLV",
            "C0001M2.KLV",
            "C0001I01.KLV",
            "C0001M02 copy.KLV",
            "M02.KLV",
            "other/C0001M02.KLV",
            "C0001I01.XML",
            "C0001M02.BIM",
        ):
            self.video(name)
        self.assertEqual(self.scan()["protected"], {})
        check_neighbors(self.root, Path("C0001.MP4"), None)

    def test_copied_metadata_belongs_only_to_the_copy_with_the_same_ending(self):
        self.video("C0001 2.MP4")
        for name in ("C0001 2.MP4", "C0001 copy.MP4", "C0012.MP4", "C0001M01 2.MP4"):
            self.video("a/" + name)
        for name in (
            "C0012M01.XML",
            "C0001M01.XML",
            "C0001M01 3.XML",
            "C0001M01 2 3.XML",
            "C0001M01 copy.XML",
            "C0001M01 copy 2.XML",
            "C0001M012.XML",
            "C0001M01  2.XML",
        ):
            self.video(name)
            check_neighbors(self.root, Path("C0001 2.MP4"), None)
        for name in ("C0012M01.XML", "C0001M01 copy.XML", "C0001M01 2.XML"):
            self.video("a/" + name)
        data = self.scan("--details")
        self.assertEqual(
            {c["path"]: c["companions"] for c in data["clips"]},
            {
                "C0001 2.MP4": [],
                "a/C0001 2.MP4": ["C0001M01 2.XML"],
                "a/C0001 copy.MP4": ["C0001M01 copy.XML"],
                "a/C0012.MP4": ["C0012M01.XML"],
                # The clip has the full name of the file, so the file protects both.
                "a/C0001M01 2.MP4": ["C0001M01 2.XML"],
            },
        )

    def test_scan_names_files_that_look_like_part_of_a_clip(self):
        composed, decomposed = (unicodedata.normalize(f, "Café") for f in ("NFC", "NFD"))
        close = {
            "C0001.MP4": ["C0001M01 2.XML", "C0001M02.XML", "c0001r02.bim", "C0001M01 Kopie.XML"],
            "C0002 2.MP4": ["C0002M01.XML", "C0002M01 3.XML", "C0002.XMP"],
            "a.mp4": ["a 2.XMP", "A copy.xmp", "a-kopi.srt", "a (1).json", "a.en.srt", "a 2.LRF"],
            f"{composed}.mov": [f"{decomposed}M01 2.XML", f"{decomposed}のコピー.XMP"],
            # tags export --adjacent writes none of these names for a clip in the folder.
            "c.mp4": [
                *("c.pyvidsort.json", "c.mov.pyvidsort.json", "c 2.mp4.pyvidsort.xmp"),
                *("c.mp4.pyvidsort 2.json", "c.mp4.pyvidsort.srt", "c.mp4.pyvidsort.xmp.json"),
                *("c.mp4.pyvidsort.json.bim", "c.mp4.PYVIDSORT.xmp", "c.LRF.pyvidsort.json"),
            ],
        }
        for number, (clip, names) in enumerate(close.items()):
            for name in (clip, *names):
                self.video(f"{number}/{name}")
        # Each of these files has a clip, belongs to no clip or only marks a state.
        for name in (
            *("b.mp4", "b.xmp", "b.mp4.xmp", "b 2.mov", "b 2.xmp", "B.LRF", "b.lrf.xmp"),
            *("C0001.MP4", "C0001M01.XML", "C0001R01.BIM", "C00011.XML", "C0001M011.XML"),
            *("C0012M01.XML", "ab.xmp", "readme.json", "b 3.txt", "b 3.keep"),
            *("b 3.protect", "b 3.lock", "b 3.tmp", "b 3.part", "._b.mp4", "._b 3.xmp"),
            *("b.mp4.pyvidsort.json", "b.mp4.pyvidsort.xmp", "b.mp4.pyvidsort.csv"),
            *(f"{composed}.MOV", f"{decomposed}.mov.pyvidsort.json"),
        ):
            self.video("other/" + name)
        # The LRF file belongs to c.mp4, but it is not a clip with labels.
        self.video("4/c.LRF")
        self.video("left out/a.mp4")
        self.video("left out/a 2.xmp")
        before = snapshot(self.root)
        args = ("--exclude", "left out/*")
        data = self.scan(*args)
        expected = {f"{n}/{name}" for n, names in enumerate(close.values()) for name in names}
        self.assertEqual(set(data["unmatched"]), expected)
        self.assertEqual(len(data["unmatched"]), len(expected))
        self.assertEqual({p for p in data["protected"] if p[0].isdigit()}, set())
        self.assertEqual(data["warnings"], [])
        self.assertEqual(self.scan("--redact", *args)["unmatched_count"], len(expected))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            args = ("scan", self.root, "-r", "--volume", "USB", *args, "--work-dir", self.work)
            self.assertEqual(main([*map(str, args)]), 0)
        (line,) = [x for x in out.getvalue().splitlines() if "part" in x and "clip" in x]
        self.assertIn(f"{len(expected)} files look like parts of clips", line)
        self.assertIn("Only reported, not moved or copied: '0/C0001M01 2.XML'", line)
        self.assertEqual(line.count("'"), 2 * 5)
        self.assertIn(f" and {len(expected) - 5} more.", line)
        self.assertEqual(snapshot(self.root), before)

    def test_metadata_of_copies_in_every_language_is_named(self):
        # Finder in macOS 27.2.1 uses these forms. The last line is from Windows.
        forms = (
            *("{} 2", "{} Kopie", "{} copie 2", "{} - cópia 2", "{} (kopie 2)", "{}-kopi"),
            *("{} αντίγραφο", "{}\u00a0— копия", "{}\u00a0— копия 2", "{} копія", "{} kopyası"),
            *(
                "{}のコピー",
                "{}のコピー2",
                "{} 복사본 2",
                "{}_副本",
                "{}副本2",
                "{} สำเนา",
                "{} कॉपी",
            ),
            *(
                "Copia de {}",
                "Copia de {} 2",
                "salinan 2 {}",
                "Bản sao {}",
                "نسخة من {}",
                "עותק 2 של {}",
            ),
            *("{} (2)", "{} - Copy", "{} - Copy (2)", "{} - Kopie (3)", "Copy of {}"),
        )
        for form in forms:
            copy = form.format("C0002")
            for tag in ("M01.XML", "R01.BIM", "m02.xml", "M01.XMP", "I01.PPN", "M02.KLV"):
                side = form.format("C0002" + tag[:3]) + tag[3:]
                # A name that matches is a companion of the clip and is not in this report.
                matches = catalog.side_key(copy) in catalog.companion_keys(side)
                names = ["C0002.MP4", "C0002M01.XML", copy + ".MP4", side, "C0003.MP4"]
                with self.subTest(form=form, tag=tag):
                    for clip, file in ((copy, side), ("C0002", side), (copy, "C0002" + tag)):
                        if catalog.side_key(clip) not in catalog.companion_keys(file):
                            clip = unicodedata.normalize("NFD", clip)
                            self.assertEqual(unmatched([clip + ".MP4", file]), [file])
                    # Beside the original clip, the copy alone still names its file.
                    expected = [] if matches else [side]
                    self.assertEqual(unmatched(names, [copy + ".MP4"]), expected)
                    self.assertEqual(unmatched(names, ["C0003.MP4"]), [])

            # Without a Sony name, only words after the clip name are found.
            if form.startswith("{}"):
                for clip in ("clip", "clip 2"):
                    with self.subTest(form=form, clip=clip):
                        file = form.format(clip) + ".xmp"
                        self.assertEqual(unmatched([clip + ".mp4", file]), [file])
        # A clip name can look like a Sony name itself.
        names = ["Cam M01 C0002 Kopie.MP4", "Cam M01 C0002M01 Kopie.XML"]
        self.assertEqual(unmatched(names), names[1:])

    def test_other_files_of_a_shoot_are_not_named(self):
        for clips, others in (
            (["Harbour 2.mp4"], ["Harbour music.wav", "Harbour voice R01.wav", "Harbours.xmp"]),
            (["Море.mp4", "Θάλασσα.mp4"], ["Морена.wav", "Моревид.xmp", "Θάλασσας.wav"]),
            (["Room 1.mp4", "Roo park.mp4", "Tea time.mp4"], ["Room12.wav", "Team12.json"]),
            (["Harbour beach.mp4", "Red boat.mp4"], ["Harbour.xml", "Harbour sea.xmp", "boat.wav"]),
            (["C0001 beach.MP4"], ["C00011M01.XML", "C000M01.XML", "XC0001M01.XML", "M01.XML"]),
            (["A001_C003_0809AB.MOV"], ["A001_C004_0809AB.xml", "A001_R01.wav", "A001.wav"]),
            (["DJI_0001.MP4", "GX010001.MP4"], ["DJI_0002.SRT", "GX020001.THM", "GL010001.LRV"]),
            # The letter I counts only in the name of a PPN file.
            (["min.mp4", "tax.mp4"], ["mini12.xmp", "taxi01.xml", "mini01.klv", "minus01.ppn"]),
        ):
            with self.subTest(clips=clips):
                self.assertEqual(unmatched([*clips, *others]), [])
        # These files can still be all that came with the original of the copy.
        for clip in ("Harbour 2.mp4", "Harbour (2).mp4", "Harbour - Copy.mp4"):
            for file in ("Harbour.xml", "Harbour 3.xmp", "Harbour.en.srt", "Harbour copy.xmp"):
                with self.subTest(clip=clip, file=file):
                    self.assertEqual(unmatched([clip, file, "Harbour music.wav"]), [file])
        # A clip that got a new name leaves its Sony file behind.
        self.assertEqual(unmatched(["C0001 beach.MP4", "C0001M01.XML"]), ["C0001M01.XML"])

    def test_clip_name_that_ends_like_sony_metadata(self):
        clip, other = "C0001.MP4", "C0001M01.MP4"
        cases = {
            "none": {clip: [], other: []},
            "same": {other: ["C0001M01.XML"]},
            "sony": {other: ["C0001M01M01.XML"]},
            "both": {clip: [], other: ["C0001M01M01.XML"]},
            # Nothing shows which clip owns C0001M01.XML here, so it protects both.
            "shared": {clip: ["C0001M01.XML"], other: ["C0001M01.XML"]},
            "all": {clip: ["C0001M01.XML"], other: ["C0001M01.XML", "C0001M01M01.XML"]},
        }
        for folder, clips in cases.items():
            for name in {*clips, *(c for companions in clips.values() for c in companions)}:
                self.video(f"{folder}/{name}")
        found = {c["path"]: c["companions"] for c in self.scan("--details")["clips"]}
        for folder, clips in cases.items():
            for name, companions in clips.items():
                with self.subTest(folder=folder, name=name):
                    self.assertEqual(found[f"{folder}/{name}"], companions)
                    if companions:
                        with self.assertRaisesRegex(Stale, "Companion"):
                            check_neighbors(self.root / folder, Path(name), None)
                    else:
                        check_neighbors(self.root / folder, Path(name), None)

    def test_clip_name_that_ends_like_a_ppn_or_klv_name(self):
        for tag, suffix in (("I01", ".PPN"), ("M02", ".KLV")):
            clip, other = "C0001.MP4", f"C0001{tag}.MP4"
            file, longer = f"C0001{tag}{suffix}", f"C0001{tag}{tag}{suffix}"
            cases = {
                # Another clip is not a companion, whatever its name is.
                "clips": {clip: [], other: [], "C0001 2.MP4": []},
                "same": {other: [file]},
                "both": {clip: [], other: [longer]},
                "copy": {clip: [], other: [], "C0001 2.MP4": [f"C0001{tag} 2{suffix}"]},
                # Nothing shows which clip owns the file here, so it protects both.
                "shared": {clip: [file], other: [file]},
            }
            for folder, clips in cases.items():
                for name in {*clips, *(c for found in clips.values() for c in found)}:
                    self.video(f"{tag}/{folder}/{name}")
            found = {c["path"]: c["companions"] for c in self.scan("--details")["clips"]}
            for folder, clips in cases.items():
                for name, companions in clips.items():
                    with self.subTest(tag=tag, folder=folder, name=name):
                        self.assertEqual(found[f"{tag}/{folder}/{name}"], companions)
                        place = self.root / tag / folder
                        if companions:
                            with self.assertRaisesRegex(Stale, "Companion"):
                                check_neighbors(place, Path(name), None)
                        else:
                            check_neighbors(place, Path(name), None)

    def test_mxf_clip_lists_its_ppn_and_klv_files(self):
        names = ["C0001I01.PPN", "C0001M01.XML", "C0001M02.KLV", "C0001R01.BIM"]
        for name in ("C0001.MXF", *names, "C0002.MXF"):
            self.video(name)
        data = self.scan("--details")
        self.assertEqual([c["companions"] for c in data["clips"]], [names, []])
        self.assertEqual(data["protected"]["C0001.MXF"], ["companion", "camera original"])
        self.assertEqual(data["protected"]["C0002.MXF"], ["camera original"])

    def test_ppn_and_klv_files_that_are_only_close_to_a_clip_are_named(self):
        close = ["C0001I01 2.PPN", "C0001I02.PPN", "C0001M01.KLV", "C0001M01.PPN"]
        close.append("C0001M02 Kopie.KLV")
        for name in ("C0001.MP4", "C0001I01.PPN", "C0001M02.KLV", "C0002I01.PPN", *close):
            self.video(name)
        data = self.scan("--details")
        self.assertEqual(data["unmatched"], close)
        (clip,) = data["clips"]
        self.assertEqual(clip["companions"], ["C0001I01.PPN", "C0001M02.KLV"])

    def test_new_scan_adds_ppn_and_klv_files_to_an_older_catalog(self):
        for name in ("a/C0001.MP4", "a/C0001I01.PPN", "b/C0001.MP4", "b/C0001M02.KLV"):
            self.video(name)
        self.video("copy.mp4")
        with before_ppn_and_klv():
            data = self.scan()
            self.assertEqual((data["protected"], data["unmatched"]), ({}, []))
        self.assertEqual(self.duplicates()["logical_potential_bytes"], 8)
        expected = {"a/C0001.MP4": ["companion"], "b/C0001.MP4": ["companion"]}
        self.assertEqual(self.scan()["protected"], expected)
        report = self.duplicates()
        self.assertEqual((report["excluded"], report["groups"]), (expected, []))

    def test_recording_holds_reduce_savings_on_rescan(self):
        for name in ("a/take.mp4", "b/take.mp4", "copy.mp4", "original.mov"):
            self.video(name)
        self.scan()
        self.assertEqual(self.duplicates()["logical_potential_bytes"], 12)
        stem = self.video("a/TAKE.Keep", b"")
        full = self.video("Copy.MP4.PROTECT", b"")
        self.video("b/._take.keep")
        before = snapshot(self.root)
        scan = self.scan("--details")
        self.assertEqual(set(scan["protected"]), {"a/take.mp4", "copy.mp4"})
        report = self.duplicates()
        self.assertEqual(report["excluded"], scan["protected"])
        for reasons in report["excluded"].values():
            self.assertIn("hold marker", reasons)
        self.assertEqual(report["logical_potential_bytes"], 4)
        self.assertEqual(snapshot(self.root), before)
        stem.unlink()
        full.unlink()
        self.assertEqual(self.scan()["protected"], {})
        self.assertEqual(self.duplicates()["logical_potential_bytes"], 12)

    def test_accented_names_match_in_either_unicode_form(self):
        # exFAT, FAT32 and HFS+ return decomposed names on macOS. Typed text is composed.
        composed, decomposed = (unicodedata.normalize(f, "Café") for f in ("NFC", "NFD"))
        self.assertNotEqual(composed, decomposed)
        for on_disk, typed in ((decomposed, composed), (composed, decomposed)):
            with self.subTest(typed=ascii(typed)):
                for entry in self.root.iterdir():
                    shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
                self.video("a.mp4")
                stored = on_disk + "/x.mp4"
                self.video(stored)
                self.assertEqual(
                    {c["path"] for c in self.scan("--details", "--force")["clips"]},
                    {"a.mp4", stored},
                )
                group = self.duplicates("--prefer", typed + "/*")["groups"][0]
                self.assertEqual(group["keeper"], stored)
                self.assertEqual(group["reason"], "preferred path")
                for pattern in (typed + "/*", typed + "/x.mp4"):
                    report = self.duplicates("--prefer", "a.mp4", "--backup", pattern)
                    self.assertEqual(report["groups"], [])
                    self.assertEqual(report["excluded"], {stored: ["retained backup"]})
                review = self.invoke(
                    *("review", "--volume", "USB", "--list", "--evidence", "exact"),
                    *("--prefer", "a.mp4", "--valuable-audio", typed + "/*"),
                )
                (row,) = review["queue"]
                self.assertEqual(row["survivor"]["path"], stored)
                self.assertIn("Keep the clip that you marked for valuable sound.", row["reasons"])
                for pattern in (typed, typed + "/*.mp4"):
                    clips = self.scan("--details", "--exclude", pattern)["clips"]
                    self.assertEqual([c["path"] for c in clips], ["a.mp4"])

    def test_wildcards_still_match_part_of_a_decomposed_letter(self):
        folder = unicodedata.normalize("NFD", "Café")
        self.video("a.mp4")
        self.video(folder + "/x.mp4")
        for pattern in ("Cafe*/*", "Caf??/*", "Caf?/*"):
            with self.subTest(pattern=pattern):
                self.scan("--force")
                report = self.duplicates("--backup", pattern)
                self.assertEqual(list(report["excluded"]), [folder + "/x.mp4"])
                clips = self.scan("--details", "--exclude", pattern)["clips"]
                self.assertEqual([c["path"] for c in clips], ["a.mp4"])

    def test_preferred_path_keeps_the_exact_unicode_form(self):
        forms = [unicodedata.normalize(f, "é.mp4") for f in ("NFC", "NFD")]
        for order in (forms, forms[::-1]):
            for wanted in forms:
                group = [Clip(self.root, path, "[]", 1) for path in order]
                report = report_group(group, [wanted])
                self.assertEqual((report["keeper"], report["reason"]), (wanted, "preferred path"))

    def test_companion_names_match_like_before_or_better(self):
        # Every pair that matched by case alone must still match.
        for code in range(sys.maxunicode + 1):
            char = chr(code)
            forms = {char, char.casefold(), char.upper(), char.lower()}
            forms = {f for f in forms if f.casefold() == char.casefold()}
            forms |= {unicodedata.normalize(n, f) for n in ("NFC", "NFD") for f in forms}
            if len({catalog.side_key(f) for f in forms}) != 1:
                self.fail(ascii(char))

    def test_typed_clip_reaches_the_stored_path(self):
        composed, decomposed = (unicodedata.normalize(f, "é.mp4") for f in ("NFC", "NFD"))
        self.video("a.mp4")
        self.video(decomposed)
        self.scan()
        with patch("pyvidsort.cli.similar", return_value={"status": "ok"}) as compare:
            self.invoke(
                *("duplicates", "--volume", "USB", "--similar"),
                *("--clip", "a.mp4", "--clip", composed),
            )
        self.assertIn(
            ["a.mp4", decomposed], compare.call_args.args + tuple(compare.call_args.kwargs.values())
        )
        self.invoke(
            *("duplicates", "--volume", "USB", "--similar"),
            *("--clip", composed, "--clip", decomposed),
            code=2,
        )
        self.assertEqual(self.invoke("find", "--path", composed)["items"][0]["path"], decomposed)

    def test_typed_clip_prefers_the_exact_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é.mp4") for f in ("NFC", "NFD"))
        with catalog.connect(self.work) as db:
            db.execute("INSERT INTO roots VALUES ('USB', '/x', 1, '2', 1, 1, 0)")

            def add(path):
                db.execute(
                    "INSERT INTO clips (root,path,generation,size,stamp,protections,companions) "
                    "VALUES ('USB',?,1,1,'[]','[]','[]')",
                    (path,),
                )

            add(decomposed)
            for typed in (composed, decomposed):
                self.assertEqual(catalog.resolve_paths(db, "USB", [typed]), [decomposed])
            self.assertEqual(catalog.resolve_paths(db, "USB", ["none.mp4"]), ["none.mp4"])
            add(composed)
            for typed in (composed, decomposed):
                self.assertEqual(catalog.resolve_paths(db, "USB", [typed]), [typed])

    def test_accented_hold_markers_match_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é") for f in ("NFC", "NFD"))
        for number, (clip, marker) in enumerate(((composed, decomposed), (decomposed, composed))):
            self.video(f"stem{number}/{clip}.mp4")
            self.video(f"stem{number}/{marker}.keep", b"")
            self.video(f"full{number}/{clip}.mp4")
            self.video(f"full{number}/{marker}.mp4.protect", b"")
            self.video(f"proxy{number}/{clip}.mp4")
            self.video(f"proxy{number}/{marker}.LRF", b"low")
        scan = self.scan("--details")
        self.assertEqual(scan["lrf"]["paired"], 2)
        for number in range(2):
            for folder in ("stem", "full"):
                (reasons,) = [
                    reasons
                    for path, reasons in scan["protected"].items()
                    if path.startswith(f"{folder}{number}/")
                ]
                self.assertIn("hold marker", reasons)
        self.assertEqual(len(scan["protected"]), 4)
        for folder in ("stem", "full"):
            for number, form in enumerate((composed, decomposed)):
                with self.subTest(folder=folder, number=number), self.assertRaises(Stale):
                    check_neighbors(self.root / f"{folder}{number}", Path(form + ".mp4"), None)

    def test_accented_previews_pair_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é") for f in ("NFC", "NFD"))
        check_pair(f"b/{composed}.MP4", f"b/{decomposed}.LRF")
        check_pair(f"b/{decomposed}.MP4", f"b/{composed}.LRF")
        with self.assertRaises(Stale):
            check_pair("b/e.MP4", f"b/{composed}.LRF")

    def test_saved_decision_protects_the_path_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é.mp4") for f in ("NFC", "NFD"))
        self.work.mkdir()
        add = "INSERT INTO library VALUES (?,'USB',?,1,1,?)"
        labels = json.dumps(library.EMPTY)
        with library.connect(self.work) as db, db:
            db.execute(add, ("1", composed, labels))
        for path in (composed, decomposed):
            with self.assertRaises(Stale):
                library.check_hold(self.work, "USB", path)
        library.check_hold(self.work, "USB", "e.mp4")
        folder = [unicodedata.normalize(f, "ü") for f in ("NFC", "NFD")]
        with library.connect(self.work) as db, db:
            db.execute(add, ("2", f"{folder[1]}/{composed}", labels))
        for parent in folder:
            for path in (composed, decomposed):
                with self.assertRaises(Stale):
                    library.check_hold(self.work, "USB", f"{parent}/{path}")
        self.video("a.mp4")
        self.video(decomposed)
        self.scan()
        self.assertEqual(self.duplicates()["excluded"], {decomposed: ["creator hold"]})

    def test_paired_preview_holds_and_locks(self):
        self.video("A/take.mp4")
        self.video("A/TAKE.Lrf", b"low")
        self.video("A/take.lrf.keep", b"")
        self.video("B/take.mov")
        self.video("B/take.LRF", b"low")
        self.video("B/TAKE.lrf.LOCK", b"")
        scan = self.scan("--details")
        self.assertEqual(scan["lrf"]["paired"], 2)
        self.assertIn("hold marker", scan["protected"]["A/take.mp4"])
        self.assertIn("possible active recording", scan["protected"]["B/take.mov"])
        self.assertEqual(scan["clips"][0]["companions"], ["take.lrf.keep"])
        self.assertEqual(self.duplicates()["groups"], [])

    def test_preview_companions_follow_one_rule_in_the_scan_and_before_a_move(self):
        for folder, name in (("a", "C0001.LRF.keep"), ("b", "c0001.lrfm01.XML")):
            self.video(f"{folder}/C0001.MP4")
            self.video(f"{folder}/C0001.LRF", b"low")
            self.video(f"{folder}/{name}", b"")
            (clip,) = [
                c for c in self.scan("--details")["clips"] if c["path"] == f"{folder}/C0001.MP4"
            ]
            self.assertEqual(clip["companions"], [name])
            with self.assertRaisesRegex(Stale, "paired LRF"):
                check_neighbors(self.root / folder, Path("C0001.MP4"), "C0001.LRF")

    def test_real_video_named_like_a_helper_file_is_listed(self):
        clips = {
            "clip.mp4": b"clip",
            "._clip.mp4": b"clip",
            "a/._only.MOV": b"other",
            "a/._empty.mp4": b"",
            "a/._short.mp4": HELPER[:7],
            "a/._older.mp4": HELPER[:4] + bytes.fromhex("00010000") + HELPER[8:],
            "a/named.mp4": HELPER,
        }
        for name, content in clips.items():
            self.video(name, content)
        for name in ("a/._named.mp4", "a/._raw.BRAW", "a/._notes.txt"):
            self.video(name, HELPER)
        self.video("a/._text.txt")
        (self.root / "a/._folder.mp4").mkdir()
        (self.root / "a/._link.mp4").symlink_to(self.root / "clip.mp4")
        os.mkfifo(self.root / "a/._pipe.mp4")
        before = snapshot(self.root)
        # A list of an older version has only the names without this prefix.
        with patch("pyvidsort.scan.is_helper", return_value=True):
            self.assertEqual(self.scan()["files"], 2)
        with (
            patch.object(media, "tool", side_effect=AssertionError),
            patch.object(media, "open_checked", side_effect=AssertionError),
        ):
            data = self.scan("--details")
        self.assertEqual({c["path"] for c in data["clips"]}, set(clips))
        self.assertEqual((data["complete"], data["errors"]), (True, []))
        self.assertEqual(data["protected"], {"a/._empty.mp4": ["empty"]})
        for name in ("measured_read_bytes", "charged_bytes", "probes"):
            self.assertEqual(data["metrics"][name], 0)
        # Three helper files, a text file, the link and the pipe.
        self.assertEqual(data["metrics"]["skipped"], 6)
        (group,) = self.duplicates()["groups"]
        self.assertEqual([group["keeper"], *group["copies"]], ["._clip.mp4", "clip.mp4"])
        for name in ("._clip.mp4", "clip.mp4"):
            check_neighbors(self.root, Path(name), None)
        self.assertEqual(snapshot(self.root), before)

    def test_helper_files_are_never_sidecars_previews_or_holds(self):
        self.video("clip.mp4")
        self.video("._clip.mp4", HELPER)
        suffixes = sorted({*COMPANIONS, ".lrf"} - {".lrv"})
        for suffix in suffixes:
            self.video("._clip" + suffix, HELPER)
        with patch("pyvidsort.scan.is_helper", wraps=is_helper) as check:
            data = self.scan("--details")
        # The others matter only beside a video with such a name, so nothing opens them.
        self.assertEqual([call.args[0] for call in check.call_args_list], ["._clip.mp4"])
        (clip,) = data["clips"]
        self.assertEqual((clip["companions"], clip["lrf"]), ([], None))
        self.assertEqual((data["protected"], data["lrf"]["files"]), ({}, 0))
        check_neighbors(self.root, Path("clip.mp4"), None)

        self.video("._clip.mp4", b"video")
        data = self.scan("--details")
        self.assertEqual([c["path"] for c in data["clips"]], ["._clip.mp4", "clip.mp4"])
        self.assertEqual([c["companions"] for c in data["clips"]], [[], []])
        self.assertEqual((data["protected"], data["lrf"]["files"]), ({}, 0))
        # Before a move only the names count. That refuses the move, which is safe.
        with self.assertRaises(Stale):
            check_neighbors(self.root, Path("._clip.mp4"), None)
        check_neighbors(self.root, Path("clip.mp4"), None)

    def test_real_files_beside_a_video_named_like_a_helper_file_belong_to_it(self):
        for name in ("clip.mp4", "._clip.mp4", "._clip.xmp", "._clip.lrf", "._clip.keep"):
            self.video(name)
        self.video("b/clip.mp4")
        self.video("b/._clip.xmp")
        self.video("c/._clip.mp4")
        self.video("c/._clip.mov")
        self.video("c/._clip.lrf")
        data = self.scan("--details")
        clips = {c["path"]: c for c in data["clips"]}
        self.assertEqual(clips["._clip.mp4"]["companions"], ["._clip.keep", "._clip.xmp"])
        self.assertEqual(clips["._clip.mp4"]["lrf"], "._clip.lrf")
        self.assertEqual(
            data["protected"],
            {
                "._clip.mp4": ["companion", "hold marker"],
                "c/._clip.mov": ["ambiguous LRF"],
                "c/._clip.mp4": ["ambiguous LRF"],
            },
        )

    @unittest.skipIf(os.geteuid() == 0, "Root can read every file")
    def test_unreadable_file_named_like_a_helper_file_is_reported(self):
        self.video("clip.mp4")
        hidden = self.video("a/._clip.mp4")
        self.assertEqual(self.scan()["files"], 2)
        for content in (b"clip", HELPER):
            hidden.write_bytes(content)
            hidden.chmod(0)
            data = self.scan(code=1)
            hidden.chmod(0o600)
            (error,) = data["errors"]
            self.assertEqual(error["path"], "a/._clip.mp4")
            self.assertIn("Cannot tell a video from a helper file of macOS.", error["error"])
            self.assertIn("Permission denied", error["error"])
            self.assertEqual((data["complete"], data["files"]), (False, 1))
            self.assertEqual(data["unlisted"]["gone"]["clips"], 0)
            (root,) = self.invoke("catalog", "stats")["roots"]
            self.assertEqual((root["catalog_entries"], root["state"]), (2, "incomplete"))
            self.duplicates(code=2)
        # A sidecar matters only beside such a video. An excluded file stays closed.
        sidecar = self.video("a/._clip.xmp")
        sidecar.chmod(0)
        self.addCleanup(sidecar.chmod, 0o600)
        self.assertTrue(self.scan()["complete"])
        hidden.write_bytes(b"clip")
        self.assertEqual(self.scan(code=1)["errors"][0]["path"], "a/._clip.xmp")
        hidden.chmod(0)
        self.addCleanup(hidden.chmod, 0o600)
        self.assertTrue(self.scan("--exclude", "a/._*")["complete"])

    def test_pause_stops_the_check_of_helper_files(self):
        for number in range(3):
            self.video(f"._{number}.mp4", HELPER)

        def pause(*args):
            (self.work / "pause").touch()
            return is_helper(*args)

        with patch("pyvidsort.scan.is_helper", side_effect=pause) as check:
            self.assertIn("Paused", self.scan(code=1)["errors"][0]["error"])
        self.assertEqual(check.call_count, 1)

    def test_helper_check_stays_in_the_open_folder_and_follows_no_link(self):
        clip = self.video("a/._clip.mp4")
        other = self.video("b/._clip.mp4", HELPER)
        fd = os.open(clip.parent, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        self.assertFalse(is_helper(clip.name, fd))
        clip.parent.rename(self.root / "moved")
        other.parent.rename(clip.parent)
        self.assertFalse(is_helper(clip.name, fd))
        opened = os.listdir("/dev/fd")
        self.assertTrue(is_helper(clip))
        self.assertEqual(os.listdir("/dev/fd"), opened)
        original = os.stat

        def swap(*args, **kwargs):
            info = original(*args, **kwargs)
            (self.root / "moved/._clip.mp4").unlink()
            (self.root / "moved/._clip.mp4").symlink_to(clip)
            return info

        with patch("os.stat", swap), self.assertRaises(OSError) as caught:
            is_helper(clip.name, fd)
        self.assertEqual(caught.exception.errno, errno.ELOOP)

    def test_duplicate_middle_and_replaced_file(self):
        edge = b"a" * 32768
        self.video("one.mp4", edge + b"1" + edge)
        two = self.video("two.mov", edge + b"2" + edge)
        self.scan()
        self.assertEqual(self.duplicates()["groups"], [])
        two.write_bytes(edge + b"1" + edge)
        self.assertEqual(self.duplicates(code=1)["groups"], [])
        self.scan()
        self.assertEqual(self.duplicates("--max-bytes", "5", code=1)["groups"], [])
        self.assertEqual(self.duplicates()["logical_potential_bytes"], 65537)

    def keeper_scan(self, name, files):
        root = self.home / name
        root.mkdir()
        for path, contents in files.items():
            (root / path).write_bytes(contents)
        self.invoke("scan", root, "--volume", name)
        return root

    def test_failed_copy_is_left_out_of_an_exact_group(self):
        names = ["a.mp4", "b.mp4", "c.mp4", "d.mp4"]
        content = b"x" * (3 * duplicates.EDGE)
        files = {name: self.video(name, content) for name in names}
        other = bytearray(content)
        other[len(other) // 2] = 0
        self.video("other.mp4", bytes(other))
        self.scan()
        read = duplicates.read
        for failed in (["a.mp4"], ["b.mp4"], ["d.mp4"], ["a.mp4", "b.mp4"], names):
            damaged = {files[name].stat().st_ino for name in failed}

            def damaged_read(f, length, budget, damaged=damaged):
                # The edges can be read. Only the full comparison meets the damage.
                if length != duplicates.EDGE and os.fstat(f.fileno()).st_ino in damaged:
                    raise OSError(errno.EIO, "Input/output error")
                return read(f, length, budget)

            with self.subTest(failed=failed), patch.object(duplicates, "read", damaged_read):
                report = self.duplicates(code=1)
                self.assertEqual([e["path"] for e in report["errors"]], failed)
                self.assertFalse(report["complete"])
                healthy = [name for name in names if name not in failed]
                found = [[g["keeper"], *g["copies"]] for g in report["groups"]]
                self.assertEqual(found, [healthy] if healthy else [])

        # The first copy matches one file before it fails. Its match proves nothing.
        first, always = (files[name].stat().st_ino for name in ("a.mp4", "c.mp4"))
        reads = 0

        def failing_read(f, length, budget):
            nonlocal reads
            inode = os.fstat(f.fileno()).st_ino
            if length != duplicates.EDGE:
                reads += inode == first
                if inode == always or inode == first and reads == 3:
                    raise OSError(errno.EIO, "Input/output error")
            return read(f, length, budget)

        with patch.object(duplicates, "read", failing_read):
            report = self.duplicates(code=1)
        self.assertEqual([e["path"] for e in report["errors"]], ["c.mp4", "a.mp4"])
        (group,) = report["groups"]
        self.assertEqual([group["keeper"], *group["copies"]], ["b.mp4", "d.mp4"])

        # The first copy cannot be opened again, or changes during its comparison.
        opened = media.open_checked
        for late in (False, True):
            opens = 0

            @contextmanager
            def open_checked(root, path, stamp, late=late):
                nonlocal opens
                opens += path == "a.mp4"
                failing = path == "a.mp4" and opens == 2
                if failing and not late:
                    raise OSError("File changed since inventory")
                with opened(root, path, stamp) as f:
                    yield f
                    if failing:
                        raise OSError("File changed during read")

            with self.subTest(late=late), patch.object(media, "open_checked", open_checked):
                report = self.duplicates(code=1)
                self.assertEqual([e["path"] for e in report["errors"]], ["a.mp4"])
                (group,) = report["groups"]
                self.assertEqual([group["keeper"], *group["copies"]], names[1:])

    def test_limit_or_pause_stops_the_comparison_after_a_failed_read(self):
        """A lost drive can fail slowly, and each clip then fails before the next budget check."""
        names = ["a.mp4", "b.mp4", "c.mp4", "d.mp4"]
        for name in names:
            self.video(name)
        self.scan()
        with closing(catalog.connect(self.work)) as db:
            clips = [
                Clip(self.root, path, stamp, size, "USB")
                for path, stamp, size in db.execute(
                    "SELECT path,stamp,size FROM clips ORDER BY path"
                )
            ]
        pause = self.work / "pause"

        def expire(budget):
            budget.start -= 60

        for stop, reason in (
            (expire, "Time budget reached"),
            (lambda budget: pause.touch(), "Paused"),
            (lambda budget: None, None),
        ):
            budget, opened, errors = Budget(self.work, seconds=60), [], []

            def lost(root, path, stamp, stop=stop, budget=budget, opened=opened):
                opened.append(path)
                stop(budget)
                raise OSError(errno.EIO, "Input/output error")

            compare = duplicates.partition(clips, budget, errors)
            with self.subTest(reason), patch.object(media, "open_checked", lost):
                if reason:
                    with self.assertRaisesRegex(BudgetReached, reason):
                        list(compare)
                else:
                    self.assertEqual(list(compare), [])
                # Without a reason to stop, every clip but the last one gets its turn.
                tried = names[:1] if reason else names[:-1]
                self.assertEqual(opened, tried)
                self.assertEqual([error["path"] for error in errors], tried)
            pause.unlink(missing_ok=True)

    def test_failed_copies_on_two_volumes_are_named_with_their_volume(self):
        content = b"x" * (3 * duplicates.EDGE)
        peer = self.home / "peer"
        peer.mkdir()
        damaged = set()
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            local = self.video(name, content)
            copy = peer / name
            copy.write_bytes(content)
            damaged |= {f.stat().st_ino for f in (local, copy) if name == "a.mp4"}
        self.scan()
        self.invoke("scan", peer, "--volume", "Peer")
        read = duplicates.read

        def damaged_read(f, length, budget):
            if length != duplicates.EDGE and os.fstat(f.fileno()).st_ino in damaged:
                raise OSError(errno.EIO, "Input/output error")
            return read(f, length, budget)

        with patch.object(duplicates, "read", damaged_read):
            report = self.duplicates("--keeper-volume", "Peer", code=1)
        self.assertEqual([e["path"] for e in report["errors"]], ["[USB] a.mp4", "[Peer] a.mp4"])
        (group,) = report["groups"]
        self.assertEqual((group["keeper_volume"], group["keeper"]), ("Peer", "b.mp4"))
        self.assertEqual(group["copies"], ["b.mp4", "c.mp4"])

    def test_named_keepers_count_only_target_and_skip_unrelated_sizes(self):
        self.video("same.mov")
        self.video("also.mov")
        self.video("a.mov", b"local")
        self.video("b.mov", b"local")
        self.scan()
        a = self.keeper_scan("First", {"same.mov": b"clip", "other.mov": b"ignore"})
        b = self.keeper_scan("Second", {"alt.mov": b"clip", "other.mov": b"ignore"})
        roots = (self.root, a, b)
        before = list(map(snapshot, roots))
        args = ("--keeper-volume", "First", "--keeper-volume", "Second", "--prefer", "alt.*")
        report = self.duplicates(*args)
        self.assertTrue(report["complete"])
        self.assertEqual(report["logical_potential_bytes"], 13)
        self.assertEqual(report["metrics"]["measured_read_bytes"], 4 * 5 + 10 * 4)
        local, cross = report["groups"]
        self.assertEqual((local["keeper_volume"], local["copies"]), ("USB", ["b.mov"]))
        self.assertEqual((cross["keeper_volume"], cross["keeper"]), ("First", "same.mov"))
        self.assertEqual(cross["copies"], ["also.mov", "same.mov"])
        self.assertEqual(cross["retained"], [{"volume": "Second", "path": "alt.mov"}])
        self.assertEqual(cross["logical_potential_bytes"], 8)
        other = self.duplicates("--keeper-volume", "Second")["groups"][1]
        self.assertNotEqual(cross["group_id"], other["group_id"])
        self.assertEqual(other["keeper_volume"], "Second")
        self.assertEqual(self.duplicates()["logical_potential_bytes"], 9)
        redacted = self.duplicates(*args, "--redact")
        self.assertEqual(redacted["logical_potential_bytes"], 13)
        for text in ("First", "Second", ".mov", "USB"):
            self.assertNotIn(text, json.dumps(redacted))
        self.assertEqual(list(map(snapshot, roots)), before)

    def test_named_keepers_protections_and_ambiguous_roots(self):
        self.video("a/same.mov")
        self.scan()
        self.invoke("scan", self.root, "--volume", "Alias", "-r")
        self.invoke("scan", self.root / "a", "--volume", "Nested")
        for name in ("Alias", "Nested", "unknown", "USB"):
            self.duplicates("--keeper-volume", name, code=2)
        root = self.keeper_scan(
            "Vault",
            {"same.mov": b"clip", "same.xmp": b"side", "saved.mov": b"clip", "held.mov": b"clip"},
        )
        args = ("--keeper-volume", "Vault")
        self.duplicates(*args, *args, code=2)
        self.invoke("duplicates", "--volume", "USB", "--similar", *args, code=2)
        with patch(
            "pyvidsort.duplicates.held_paths",
            side_effect=lambda home, name: {"held.mov"} if name == "Vault" else set(),
        ):
            report = self.duplicates(*args, "--backup", "saved.*")
        self.assertEqual(report["groups"], [])
        self.assertEqual(
            set(report["keeper_excluded"]["Vault"]), {"held.mov", "saved.mov", "same.mov"}
        )
        root.rename(self.home / "offline")
        self.duplicates(*args, code=2)

    def test_keeper_disappears_during_a_later_group(self):
        self.video("first.mov", b"clip")
        self.video("last.mov", b"end")
        self.scan()
        vault = self.keeper_scan("Vault", {"first.mov": b"clip", "last.mov": b"end"})
        compare = duplicates.identical

        def withdraw(a, b, budget):
            if a.size == 3:
                (vault / "first.mov").rename(vault / "missing")
            return compare(a, b, budget)

        with patch.object(duplicates, "identical", withdraw):
            report = self.duplicates("--keeper-volume", "Vault", code=1)
        self.assertEqual(report["logical_potential_bytes"], 3)
        self.assertEqual([g["keeper"] for g in report["groups"]], ["last.mov"])
        self.assertIn("first.mov", report["errors"][0]["path"])

    def test_named_keeper_disconnected_or_changed_during_read(self):
        self.video("same.mov", b"x" * 80000)
        self.scan()
        vault = self.keeper_scan("Vault", {"same.mov": b"x" * 80000})
        args = ("--keeper-volume", "Vault")
        self.assertEqual(self.duplicates(*args, "--max-bytes", "140000", code=1)["groups"], [])

        def unplug(*a, **kw):
            group = original(*a, **kw)
            vault.rename(self.home / "offline")
            return group

        original = duplicates.report_group
        with patch.object(duplicates, "report_group", unplug):
            report = self.duplicates(*args, code=1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["logical_potential_bytes"], 0)
        self.assertEqual(report["groups"], [])
        (self.home / "offline").rename(vault)
        self.assertEqual(self.duplicates(*args)["logical_potential_bytes"], 80000)
        read = duplicates.read

        def replace(file, length, budget):
            chunk = read(file, length, budget)
            if length == 80000 and budget.read_bytes > 220000:
                (vault / "changed").write_bytes(b"y" * length)
                (vault / "changed").replace(vault / "same.mov")
            return chunk

        with patch.object(duplicates, "read", replace):
            report = self.duplicates(*args, code=1)
        self.assertIn("changed", report["errors"][0]["error"])
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["logical_potential_bytes"], 0)

    def test_three_large_copies_accounting(self):
        group = [Clip(self.root, f"{i}.mov", "", 2 << 30) for i in range(3)]
        self.assertEqual(report_group(group, [])["logical_potential_bytes"], 4 << 30)

    def test_disconnected_or_moved(self):
        self.video("one.mp4")
        self.scan()
        self.root = self.root.rename(self.home / "new")
        self.duplicates(code=2)
        self.assertEqual(self.invoke("catalog", "stats")["roots"][0]["state"], "offline")
        self.scan(code=2)
        self.scan("--confirm-root")
        with patch.object(catalog, "identity", side_effect=[catalog.identity(self.root), (0, 0)]):
            self.assertFalse(self.scan(code=1)["complete"])
        self.duplicates(code=2)

    def test_unreadable_subtree_preserves_entries(self):
        self.video("folder/old.mov")
        self.scan()

        def blocked(*args, **kwargs):
            kwargs["onerror"](PermissionError(13, "denied", "folder"))
            return iter([])

        with patch("os.fwalk", blocked):
            self.scan(code=1)
        stats = self.invoke("catalog", "stats")
        self.assertEqual(stats["roots"][0]["catalog_entries"], 1)
        self.assertEqual(stats["roots"][0]["state"], "incomplete")
        self.duplicates(code=2)

    def test_pause_and_budgets(self):
        self.video("clip.mp4")
        self.work.mkdir()
        (self.work / "pause").touch()
        self.scan(code=1)
        (self.work / "pause").unlink()
        self.scan("--max-seconds", "0", code=1)
        self.scan("--min-free-mib", str(1 << 40), code=1)
        self.scan()

    def test_no_tools_and_redaction(self):
        self.video("personal.mov")
        with patch.object(media, "tool", return_value=""):
            self.assertIsNone(self.invoke("doctor", code=1)["ffprobe"])
            self.assertEqual(self.scan("--profile", "light", code=1)["files"], 1)
        data = self.scan("--details", "--redact")
        self.assertNotIn("personal", str(data))
        self.assertNotIn(str(self.home), str(data))
        self.assertNotIn("clips", data)

    def test_doctor_redacted_reports_missing_tools(self):
        with (
            patch.object(media, "tool", return_value="") as tool,
            patch.object(native, "backend", None),
            patch.object(needs, "importable", return_value=False),
            patch("shutil.which", return_value=None),
        ):
            data = self.invoke("doctor", "--redact", code=1)
        missing = {entry["name"]: entry["needed_for"] for entry in data.pop("missing")}
        self.assertEqual(
            list(missing),
            ["ffmpeg", "ffprobe", "quality extra", "audio extra"]
            + ["exiftool", "mkvpropedit", "mkvextract", "ollama"],
        )
        self.assertTrue(all(missing.values()))
        self.assertIs(type(data.pop("free_bytes", None)), int)
        self.assertEqual(
            data,
            {
                "schema": 1,
                "command": "doctor",
                "status": "partial",
                "ffmpeg_available": False,
                "ffprobe_available": False,
                "ffmpeg_fd_input": False,
                "ffprobe_fd_input": False,
                "video_decoders_count": 0,
                "writable": True,
                "native_visual": False,
            },
        )
        self.assertCountEqual(
            [call.args for call in tool.call_args_list],
            [("ffmpeg", "-version"), ("ffprobe", "-version")],
        )

    def test_doctor_reports_only_advertised_fd_input_support(self):
        self.work = self.home / "personal work dir"
        version = " custom version with personal build path /private/example"
        reports = {
            ("ffmpeg", "-version"): version + "\nmore configuration",
            ("ffprobe", "-version"): version + "\nmore configuration",
            ("ffmpeg", "-hide_banner", "-protocols"): "Supported file protocols:\n"
            "   Input: \n  file\n\t fd   \n  Output:\n  file\n",
            ("ffprobe", "-hide_banner", "-protocols"): "Supported file protocols:\n"
            "  Input:\n  fd_extra\n  Output:\n  fd\n",
            ("ffmpeg", "-hide_banner", "-decoders"): " V..... = Video\n"
            " V..... decoder_private_one   Description with spaces\n"
            " A..... decoder_private_audio\n\tVFS..D\tdecoder_private_two\n",
        }
        with (
            patch.object(media, "tool", side_effect=lambda *args: reports[args]),
            patch.object(native, "backend", object()),
        ):
            private = self.invoke("doctor", code=1)
            redacted = self.invoke("doctor", "--redact", code=1)
        # A shared report names what is missing. The commands to install it can hold a path.
        (warning,) = private.pop("warnings")
        self.assertIn("ffprobe cannot read a file that is already open", warning)
        missing = private.pop("missing")
        self.assertEqual(missing[0]["name"], "ffprobe fd input")
        self.assertEqual(
            redacted.pop("missing"),
            [{key: entry[key] for key in ("name", "needed_for")} for entry in missing],
        )
        self.assertEqual(private["work_dir"], str(self.work))
        self.assertEqual(private["ffprobe"], version)
        self.assertEqual(private["ffmpeg"], version)
        self.assertEqual(private["video_decoders"], ["decoder_private_one", "decoder_private_two"])
        self.assertEqual(
            set(private) - {"work_dir", "ffprobe", "ffmpeg", "video_decoders"}, set(redacted)
        )
        self.assertIs(type(redacted.pop("free_bytes", None)), int)
        self.assertEqual(
            redacted,
            {
                "schema": 1,
                "command": "doctor",
                "status": "partial",
                "ffmpeg_available": True,
                "ffprobe_available": True,
                "ffmpeg_fd_input": True,
                "ffprobe_fd_input": False,
                "video_decoders_count": 2,
                "writable": True,
                "native_visual": True,
            },
        )
        for field, value in redacted.items():
            self.assertEqual(private[field], value)

    def test_doctor_redacted_omits_unexpected_fields_and_wrong_types(self):
        with patch.object(
            media,
            "doctor",
            return_value={
                "ffmpeg_available": 1,
                "ffprobe_fd_input": "personal info",
                "free_bytes": True,
                "video_decoders_count": ["personal decoder"],
                "native_visual": {"path": "personal info"},
                "warnings": ["personal info"],
                "files": "personal info from another command",
            },
        ):
            data = self.invoke("doctor", "--redact", code=1)
        self.assertEqual(data, {"schema": 1, "command": "doctor", "status": "partial"})

    def test_doctor_redacted_error_omits_work_dir_and_exception(self):
        self.work = self.home / "personal work dir"
        self.work.touch()
        private = self.invoke("doctor", code=2)
        self.assertIn(str(self.work), private["errors"][0]["error"])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(["doctor", "--work-dir", str(self.work), "--redact"]), 2)
        self.assertEqual(
            json.loads(out.getvalue()),
            {"schema": 1, "command": "doctor", "status": "error", "errors_count": 1},
        )
        self.assertEqual(err.getvalue(), "")

    def test_doctor_redacted_error_for_unknown_home(self):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "pyvidsort",
                "doctor",
                "--redact",
                "--work-dir",
                "~no_such_pyvidsort_user_9002/private_camera_work",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            json.loads(result.stdout),
            {"schema": 1, "command": "doctor", "status": "error", "errors_count": 1},
        )

    def test_probe_checkpoints_and_invalidation(self):
        self.video("one.mp4")
        self.video("two.mp4")
        with (
            patch.object(media, "tool", return_value="version 1 fd"),
            patch.object(media, "probe", wraps=media.probe),
            patch("subprocess.run") as run,
        ):
            run.return_value.stdout = b'{"streams":[{"codec_type":"video","codec_name":"test"}]}'
            self.scan("--profile", "light", "--max-bytes", "4", code=1)
            self.assertEqual(self.scan("--profile", "light")["reused_probes"], 1)
            self.assertEqual(self.scan("--profile", "light")["metrics"]["probes"], 0)
            self.video("one.mp4", b"changed")
            self.assertEqual(self.scan("--profile", "light")["metrics"]["probes"], 1)
            self.assertEqual(self.scan("--profile", "deep")["metrics"]["probes"], 2)
            self.assertEqual(self.scan("--profile", "deep", "--force")["metrics"]["probes"], 2)

    def test_catalog_migration_preserves_inventory(self):
        self.work.mkdir()
        with sqlite3.connect(self.work / "catalog.sqlite") as old:
            old.executescript(catalog.SCHEMA)
            old.execute("INSERT INTO roots VALUES('A','/missing',1,'2',7,1)")
            old.execute("INSERT INTO clips VALUES('A','a.mov',7,2,'[]','[]','[]',NULL,NULL)")
        old.close()
        for _ in range(2):
            db = catalog.connect(self.work)
            try:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT refresh FROM roots").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT path FROM clips").fetchone()[0], "a.mov")
            finally:
                db.close()

    def test_refresh_before_interruption_and_coarse_sources(self):
        self.video("one.mp4")
        self.video("one.lrf")
        self.video("two.mp4")
        self.scan()
        self.assertTrue(catalog.coarse_stamp("[1,2,3,1010000000,2110000000,1]"))
        self.assertFalse(catalog.coarse_stamp("[1,2,3,1010000001,2110000000,1]"))
        db = catalog.connect(self.work)
        self.addCleanup(db.close)

        def seed():
            with db:
                db.execute("UPDATE clips SET metadata='{}', probe_key='test'")
                for mode in ("auto", "audio"):
                    db.execute(
                        "INSERT OR REPLACE INTO signatures SELECT root,path,?,'k','{}' FROM clips",
                        (mode,),
                    )

        def cached():
            return [r[0] for r in db.execute("SELECT path FROM signatures ORDER BY path")]

        seed()
        # Only the first clip's companion clock is coarse. Its master probe remains valid.
        with patch.object(catalog, "coarse_stamp", side_effect=[False, True, False]):
            self.scan()
        self.assertEqual(cached(), ["two.mp4"] * 2)
        self.assertEqual(db.execute("SELECT count(metadata) FROM clips").fetchone()[0], 2)
        seed()
        with patch.object(catalog, "coarse_stamp", return_value=True):
            self.scan()
        self.assertEqual(cached(), [])
        self.assertEqual(db.execute("SELECT count(metadata) FROM clips").fetchone()[0], 0)
        seed()
        self.scan("--force", "--max-seconds", "0", code=1)
        self.assertEqual(cached(), [])
        self.assertEqual(db.execute("SELECT count(metadata) FROM clips").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT refresh FROM roots").fetchone()[0], 1)
        seed()
        self.root = self.root.rename(self.home / "relocated")
        self.scan("--confirm-root")
        self.assertEqual(cached(), [])

    def test_stat_only_recheck_preserves_broken_protection(self):
        self.video("bad.mp4")
        self.video("same.mov")
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", side_effect=media.UnsupportedMedia("broken")),
        ):
            self.scan("--profile", "light", code=1)
        data = self.scan("--force")
        self.assertEqual(data["recording_issues"]["bad.mp4"], "broken")
        self.assertEqual(self.duplicates()["groups"], [])
        with patch.object(media, "tool", return_value="version fd"):
            stopped = self.scan("--profile", "light", "--force", "--max-bytes", "0", code=1)
            self.assertIn("bad.mp4", stopped["protected"])
            self.duplicates(code=2)
            with patch.object(media, "probe", return_value={"duration": "5", "streams": []}):
                checked = self.scan("--profile", "light")
            self.assertEqual(checked["recording_issues"], {})
            self.assertEqual(checked["protected"], {})
            self.assertEqual(len(self.duplicates()["groups"]), 1)

    def test_cache_recent_read_and_directory_link(self):
        folder = self.work / "previews"
        folder.mkdir(parents=True)
        uid = "a" * 32
        first = folder / references.filename(uid)
        second = folder / references.filename("b" * 32)
        for index, path in enumerate((first, second)):
            path.write_bytes(b"\xff\xd8\xff\xd9")
            os.utime(path, (1000 + index, 500))
        with patch("os.utime", wraps=os.utime) as record:
            self.assertIsNotNone(references.read(self.work, uid))
            record.assert_called_once()
        self.assertEqual(first.stat().st_mtime, 500)
        self.assertGreater(first.stat().st_atime, second.stat().st_atime)
        self.assertEqual(catalog.cache(self.work, 4)["pruned_bytes"], 0)
        self.assertEqual(
            catalog.cache(self.work, 4, frames=True),
            {
                "cache_bytes": 4,
                "pruned_bytes": 4,
                "saved_frames": 1,
                "saved_frame_bytes": 4,
                "pruned_frames": 1,
                "pruned_samples": 0,
            },
        )
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        with patch("os.utime", side_effect=PermissionError):
            self.assertIsNotNone(references.read(self.work, uid))
        outside = folder.rename(self.home / "elsewhere")
        folder.symlink_to(outside, target_is_directory=True)
        self.assertIsNone(references.read(self.work, uid))
        self.assertEqual(catalog.cache(self.work, 0, frames=True)["pruned_bytes"], 0)
        self.assertTrue(first.exists())

    def test_cache_entry_replaced_before_prune(self):
        folder = self.work / "previews"
        folder.mkdir(parents=True)
        cached = folder / references.filename("a" * 32)
        cached.write_bytes(b"frame")
        replacement = folder / "incoming"
        replacement.write_bytes(b"other")
        original = os.stat

        def swap(name, *args, **kwargs):
            info = original(name, *args, **kwargs)
            if name == cached.name and replacement.exists():
                replacement.replace(cached)
            return info

        with patch("os.stat", swap), self.assertRaisesRegex(OSError, "changed during pruning"):
            catalog.cache(self.work, 0, frames=True)
        self.assertEqual(cached.read_bytes(), b"other")

    def test_saved_frames_survive_the_cache_limit_until_an_explicit_prune(self):
        self.video("clip.mp4")
        self.scan()
        folder = self.work / "previews"
        folder.mkdir()
        # Larger than the default limit of 128 MiB. The file has no blocks on disk.
        frame = folder / references.filename("a" * 32)
        with frame.open("wb") as f:
            f.truncate(129 << 20)
        sample = folder / ("sample-" + "b" * 64 + ".preview")

        def terminal(*args):
            # The sample is newer than the frame, and still goes first.
            sample.write_bytes(b"sample")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main([*map(str, args), "--work-dir", str(self.work)]), 0)
            return out.getvalue(), err.getvalue()

        for command in (
            ["scan", self.root, "-r", "--volume", "USB"],
            ["duplicates", "--volume", "USB"],
        ):
            for limit in ([], ["--cache-mib", 0]):
                with self.subTest(command=command[0], limit=limit):
                    out, err = terminal(*command, *limit)
                    self.assertTrue(frame.exists())
                    self.assertFalse(sample.exists())
                    self.assertIn("Saved reference frames use 135,266,304 bytes, more than", err)
                    self.assertIn("than the limit for saved pictures. They are kept", err)
                    # The job needs no deletion, so the note does not suggest one.
                    self.assertNotIn("prune", err)
                    self.assertNotIn("reference frames", out)
                    # Nothing to say when the frames fit.
                    self.assertNotIn("frames", "".join(terminal(*command, "--cache-mib", 200)))
        redacted = self.invoke("duplicates", "--volume", "USB", "--redact")
        self.assertEqual((redacted["saved_frames"], redacted["pruned_frames"]), (1, 0))
        out, err = terminal("cache", "prune", "--max-mib", 200)
        self.assertIn("Deleted 0 saved reference frames and 0 temporary samples, 0 bytes", out)
        self.assertIn("Kept 1 saved reference frames, 135,266,304 of 135,266,310 bytes", out)
        # Samples go first, although this one is newer than the frame.
        out, err = terminal("cache", "prune", "--max-mib", 129)
        self.assertIn("Deleted 0 saved reference frames and 1 temporary samples, 6 bytes", out)
        # Only this command deletes saved frames, also with its default limit.
        out, err = terminal("cache", "prune")
        self.assertIn("Deleted 1 saved reference frames and 1 temporary samples, 135,266,310", out)
        self.assertIn("Kept 0 saved reference frames, 0 of 0 bytes", out)
        self.assertFalse(frame.exists())

    def test_cache_reports_have_every_field_without_a_previews_folder(self):
        self.video("clip.mp4")
        self.scan()
        self.assertFalse((self.work / "previews").exists())
        for command in (
            ["cache", "prune"],
            ["catalog", "stats"],
            ["duplicates", "--volume", "USB"],
        ):
            for form in ("--json", "--redact"):
                with self.subTest(command=command[0], form=form):
                    report = self.invoke(*command, form)
                    self.assertEqual([report[k] for k in catalog.CACHE_FIELDS], [0] * 6)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["cache", "prune", "--work-dir", str(self.work)]), 0)
        self.assertIn(
            "Deleted 0 saved reference frames and 0 temporary samples, 0 bytes", out.getvalue()
        )

    def test_prune_and_catalog_version(self):
        self.video("clip.mp4")
        self.scan()
        folder = self.work / "previews"
        folder.mkdir()
        saved = folder / references.filename("a" * 32)
        staged = folder / ("b" * 32 + ".partial.preview")
        saved.write_bytes(b"xx")
        staged.write_bytes(b"xxx")
        (folder / "keep.txt").touch()
        (folder / "personal.preview").write_bytes(b"private")
        target = self.root / "clip.mp4"
        linked = folder / references.filename("c" * 32)
        linked.symlink_to(target)
        hard = folder / references.filename("d" * 32)
        os.link(target, hard)
        before = snapshot(self.root)
        stats = self.invoke("catalog", "stats")
        self.assertEqual(
            (stats["cache_bytes"], stats["saved_frames"], stats["saved_frame_bytes"]), (5, 1, 2)
        )
        # An interrupted write is temporary. Automatic trimming removes only that file.
        trimmed = self.scan("--cache-mib", "0")
        self.assertEqual((trimmed["pruned_samples"], trimmed["pruned_frames"]), (1, 0))
        self.assertTrue(saved.exists())
        staged.write_bytes(b"xxx")
        report = self.invoke("cache", "prune", "--max-mib", "0")
        self.assertEqual((report["pruned_frames"], report["pruned_samples"]), (1, 1))
        self.assertEqual(report["pruned_bytes"], 5)
        self.assertEqual(report["cache_bytes"], 0)
        self.assertFalse(saved.exists())
        self.assertFalse(staged.exists())
        self.assertTrue((folder / "keep.txt").exists())
        self.assertEqual((folder / "personal.preview").read_bytes(), b"private")
        self.assertTrue(linked.is_symlink())
        self.assertTrue(hard.samefile(target))
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.invoke("catalog", "stats")["roots"][0]["catalog_entries"], 1)
        db = sqlite3.connect(self.work / "catalog.sqlite")
        db.execute("PRAGMA user_version=999")
        db.close()
        self.scan(code=2)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_generated_videos(self):
        self.root = self.root / "generated"
        generate(self.root)
        before = snapshot(self.root)
        data = self.scan("--profile", "light", "--details", code=1)
        self.assertEqual(data["files"], 6)
        self.assertIn("broken.mov", data["protected"])
        facts = data["clips"][0]["metadata"]
        self.assertEqual(facts["streams"][0]["width"], 160)
        self.assertEqual(facts["streams"][1]["codec_type"], "audio")
        self.assertEqual(facts["creation_source"], "format")
        warm = self.scan("--profile", "light", code=1)
        self.assertEqual(warm["metrics"]["probes"], 0)
        self.assertEqual(warm["reused_probes"], 5)
        matches = self.duplicates("--prefer", "a/*")
        self.assertEqual(matches["groups"][0]["copies"], ["-renamed copy.MP4", "b/001.mp4"])
        self.assertEqual(snapshot(self.root), before)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_labeled_fixture_manifest(self):
        if "libx264" not in media.tool("ffmpeg", "-hide_banner", "-encoders"):
            self.skipTest("libx264 unavailable")
        self.root = self.root / "labeled"
        labeled(self.root)
        with self.assertRaises(FileExistsError):
            labeled(self.root)
        truth = json.loads(Path("tools/manifest.example.json").read_text())
        paths = {uid: item["path"] for uid, item in truth["clips"].items()}
        before = snapshot(self.root)
        self.assertEqual(set(map(str, before)), set(paths.values()))
        data = self.scan("--profile", "light", "--details", code=1)
        self.assertEqual(data["files"], 18)
        self.assertIn(paths["v05"], data["protected"])
        details = {r["path"]: r["metadata"] for r in data["clips"]}
        for uid, clip in truth["clips"].items():
            for start, end in clip.get("good_seconds", []) + clip.get("bad_seconds", []):
                self.assertTrue(0 <= start < end <= float(details[paths[uid]]["duration"]))
        self.assertEqual(len(details[paths["v17"]]["streams"]), 1)
        portrait = details[paths["v15"]]["streams"][0]
        self.assertGreater(portrait["height"], portrait["width"])
        groups = self.duplicates("--prefer", "a/*")["groups"]
        self.assertEqual(len(groups), len(truth["expected_exact"]))
        for group, expected in zip(groups, truth["expected_exact"]):
            self.assertEqual(group["keeper"], paths[expected["preferred"]])
            self.assertEqual(
                {group["keeper"], *group["copies"]}, {paths[k] for k in expected["members"]}
            )
        self.assertEqual(before, snapshot(self.root))

    def visual(self, *args, code=0):
        return self.invoke("duplicates", "--volume", "USB", "--similar", *args, code=code)

    def test_preview_pairing_and_ambiguity(self):
        self.video("a/movie.mp4")
        self.video("a/MOVIE.Lrf", b"low")
        self.video("b/movie.mp4")
        self.video("b/movie.mov")
        self.video("b/movie.lrf")
        self.video("c/orphan.lrf")
        self.video("d/clip.mp4")
        (self.root / "d/clip.lrf").symlink_to(self.root / "c/orphan.lrf")
        d = self.scan("--details")
        self.assertEqual(d["files"], 4)
        self.assertEqual(d["lrf"], {"files": 3, "bytes": 11, "paired": 1, "paired_bytes": 3})
        self.assertEqual(d["clips"][0]["lrf"], "a/MOVIE.Lrf")
        self.assertEqual(d["protected"]["b/movie.mov"], ["ambiguous LRF"])
        self.assertEqual(self.scan("--exclude", "a/*.Lrf")["lrf"]["paired"], 0)

    def test_thumbnail_only_and_empty(self):
        self.video("empty.mp4", b"")
        self.video("image.mp4")
        picture = {"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}}
        with patch.object(media, "tool", return_value="version fd"), patch("subprocess.run") as run:
            run.return_value.stdout = json.dumps({"streams": [picture]})
            d = self.scan("--profile", "light", code=1)
            self.assertEqual(
                d["recording_issues"], {"image.mp4": "Thumbnail only", "empty.mp4": "Empty"}
            )
            self.assertEqual(
                self.scan("--profile", "light", code=1)["recording_issues"], d["recording_issues"]
            )
            run.return_value.stdout = json.dumps(
                {"streams": [picture, {"codec_type": "video", "codec_name": "hevc"}]}
            )
            valid = self.scan("--profile", "light", "--force", "--details")
            self.assertEqual(len(valid["clips"][1]["metadata"]["streams"]), 1)

    def test_aligned_checks_selected_paths_and_separate_caches(self):
        for name in ("one.mp4", "two.mp4", "other.mp4", "one.lrf"):
            self.video(name)
        before = snapshot(self.root)
        chosen = ("--clip", "one.mp4", "--clip", "two.mp4")

        def sample(f, target, budget, *, accurate=False, pictures=None):
            budget.sampled += 1
            return (target if accurate else target - 0.5, str(int(target)) * 64)

        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value={"duration": 6, "streams": []}),
            patch("pyvidsort.visual.sample", side_effect=sample) as seek,
        ):
            self.scan("--profile", "light")
            fast = self.visual(*chosen)
            self.assertFalse(fast["aligned"])
            self.assertEqual(seek.call_count, 6)
            self.assertFalse(
                self.visual("--aligned", *chosen, "--max-bytes", "0", code=1)["complete"]
            )
            self.assertEqual(seek.call_count, 6)
            aligned = self.visual("--aligned", *chosen)
            self.assertEqual(seek.call_count, 12)
            self.assertTrue(aligned["aligned"])
            self.assertEqual(aligned["sources"], {"lrf": 1, "original": 1})
            self.assertEqual(aligned["reused"], 0)
            self.assertEqual(set(aligned["coverage"]), {"one.mp4", "two.mp4"})
            self.assertEqual(aligned["comparisons"], 1)
            self.assertEqual(len(aligned["pairs"]), 1)
            self.assertFalse(aligned["pairs"][0]["audio_verified"])
            self.assertNotIn("logical_potential_bytes", aligned)
            for entry in aligned["coverage"].values():
                for point in entry["samples"]:
                    self.assertNotIn("keyframe", point)
                    self.assertTrue(point["accurate"])
                    self.assertEqual(point["time"], point["target"])
            for opts in (("--aligned",), ()):
                stored = self.visual(*opts, *chosen, "--max-bytes", "0", "--redact")
                self.assertEqual(stored["reused"], 2)
                self.assertEqual(stored["aligned"], bool(opts))
                self.assertEqual(stored["metrics"]["sampled_frames"], 0)
                self.assertNotIn(".mp4", json.dumps(stored))
            self.assertEqual(self.visual("--aligned", "--force", *chosen)["reused"], 0)
            self.assertEqual(seek.call_count, 18)
            self.visual("--clip", "one.mp4", code=2)
            self.visual("--clip", "one.mp4", "--clip", "missing.mp4", code=2)
            self.duplicates("--aligned", code=2)
            self.duplicates(*chosen, code=2)
        self.assertEqual(before, snapshot(self.root))

    def test_aligned_missing_frames_and_timeout_remain_visible(self):
        self.video("one.mp4")
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value={"duration": 6, "streams": []}),
        ):
            self.scan("--profile", "light")
            with patch("pyvidsort.visual.sample", side_effect=OSError("timeout")):
                report = self.visual("--aligned", code=1)
                self.assertFalse(report["complete"])
                self.assertEqual(report["errors"][0]["error"], "timeout")
            with patch(
                "pyvidsort.visual.sample", side_effect=[(0, "a"), (3, None), (5, "b")]
            ) as seek:
                report = self.visual("--aligned")
                self.assertEqual(seek.call_count, 3)
                self.assertEqual(report["reused"], 0)
                self.assertEqual(report["insufficient"], ["one.mp4"])
                self.assertFalse(report["pairs"])
                points = report["coverage"]["one.mp4"]["samples"]
                self.assertEqual(
                    [p["state"] for p in points], ["before target", "low detail", "used"]
                )
                self.assertTrue(all(x.kwargs["accurate"] for x in seek.call_args_list))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_reencode_with_shifted_keyframes(self):
        a = self.root / "a.mp4"
        b = self.root / "b.mp4"
        ff = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "1"]
        opts = ["-threads", "1", "-c:v", "libx264", "-sc_threshold", "0"]
        subprocess.run(
            [
                *ff,
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=384x216:rate=24:duration=9",
                *opts,
                "-g",
                "48",
                a,
            ],
            check=True,
        )
        subprocess.run([*ff, "-i", a, "-vf", "scale=256:144", *opts, "-g", "12", b], check=True)
        before = snapshot(self.root)
        self.scan("--profile", "light")
        default = self.visual()
        self.assertEqual(default["pairs"], [])
        accurate = self.visual("--aligned")
        self.assertEqual(len(accurate["pairs"]), 1, accurate)
        self.assertFalse(accurate["pairs"][0]["audio_verified"])
        self.assertEqual(accurate["metrics"]["sampled_frames"], 6)
        for a, b, _ in accurate["pairs"][0]["evidence"]:
            self.assertAlmostEqual(a, b, places=2)
        self.assertEqual(self.visual("--aligned")["reused"], 2)
        self.assertEqual(self.visual()["pairs"], [])
        self.assertEqual(before, snapshot(self.root))

    def test_candidate_bounds_and_uninformative_frames(self):
        from pyvidsort.visual import fingerprint, match_pairs

        self.assertIsNone(fingerprint(b"\x10" * 272))
        frames = [[pos, str(i) * 64] for i, pos in enumerate([1, 3, 5])]
        different = [[1, "0" * 64], [3, "f" * 64], [5, "3" * 64]]
        pairs, tested, _ = match_pairs(
            [
                (6, "original", frames, 0, "lrf"),
                (6.01, "dubbed", frames, 1, "original"),
                (6, "other", different, 0, "original"),
                (30, "long", frames, 1, "original"),
            ],
            3,
        )
        self.assertEqual(tested, 3)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["matched"], 3)
        self.assertFalse(pairs[0]["audio_verified"])
        self.assertEqual(pairs[0]["audio_streams"], [0, 1])
        _, _, truncated = match_pairs([(6, str(i), [], 0, "lrf") for i in range(67)], 3)
        self.assertEqual(truncated, 2)

    def test_proxy_failure_and_budget(self):
        self.video("x.MP4")
        self.video("x.LRF")
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value={"duration": "5", "streams": []}),
        ):
            self.scan("--profile", "light")
            with patch("pyvidsort.visual.sample", return_value=(1, "a" * 64)):
                with patch.object(media, "probe", return_value={"duration": "50"}):
                    data = self.visual()
                    self.assertEqual(data["sources"], {"original": 1})
                    self.assertEqual(data["fallbacks"], {"x.MP4": "LRF duration mismatch"})
                    self.assertEqual(data["insufficient"], ["x.MP4"])
                self.assertFalse(self.visual("--max-bytes", "1", code=1)["complete"])
                self.assertEqual(self.visual()["sources"], {"lrf": 1})
                self.video("x.MP4", b"changed")
                self.assertEqual(self.visual(code=1)["sources"], {})

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_real_visual_reencode_and_cache(self):
        a = self.root / "a.mp4"
        b = self.root / "b.mp4"
        proxy = self.root / "a.LRF"
        ff = ["ffmpeg", "-v", "error", "-nostdin"]
        opts = ["-threads", "1", "-g", "5", "-c:v", "mpeg4", "-f", "mp4"]
        subprocess.run(
            [*ff, "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10:duration=6", *opts, a],
            check=True,
        )
        subprocess.run([*ff, "-i", a, "-vf", "scale=160:90", *opts, proxy], check=True)
        subprocess.run([*ff, "-i", a, "-vf", "scale=240:136", *opts, b], check=True)
        before = snapshot(self.root)
        self.scan("--profile", "light")
        d = self.visual()
        self.assertEqual(d["sources"], {"original": 1, "lrf": 1})
        self.assertEqual(d["metrics"]["sampled_frames"], 6)
        self.assertEqual(len(d["pairs"]), 1, d)
        self.assertEqual(len(d["pairs"][0]["evidence"]), 3)
        self.assertEqual(self.duplicates()["groups"], [])
        repeated = self.visual("--redact")
        self.assertEqual(repeated["reused"], 2)
        self.assertEqual(repeated["metrics"]["sampled_frames"], 0)
        self.assertNotIn("a.mp4", str(repeated))
        self.assertEqual(self.visual("--originals")["sources"], {"original": 2})
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual(d["preview_review_bytes"], proxy.stat().st_size)
        proxy.write_bytes(b"broken")
        self.assertEqual(self.visual()["sources"], {"original": 2})
        self.scan("--profile", "light")
        fallback = self.visual()
        self.assertEqual(fallback["reused"], 1)
        self.assertEqual(fallback["sources"], {"original": 2})
        self.assertIn("a.mp4", fallback["fallbacks"])
