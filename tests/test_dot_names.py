"""Names with only dots before the extension mean the same on every Python version.

All expected values are written out. Each test runs with both rules of pathlib, so that one
Python version finds a place that still uses Path.stem or Path.suffix.
"""

import ast
import io
import json
import unittest
from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from itertools import product
from pathlib import Path
from unittest.mock import patch

import pyvidsort
from pyvidsort import archive, catalog, priority, scan
from pyvidsort.organize import organize
from pyvidsort.review import Session
from tests import test_plan_refusals as refusals
from tests.test_damaged_journal import SPLITS, python_names
from tests.test_inventory import snapshot
from tests.test_web import ReviewFixture

NAMES = {
    "..mp4": (".", ".mp4"),
    "...mp4": ("..", ".mp4"),
    "..keep": (".", ".keep"),
    "..MP4": (".", ".MP4"),
    "..mp4.keep": ("..mp4", ".keep"),
    "._..mp4": ("._.", ".mp4"),
    ".mp4": (".mp4", ""),
    ".keep": (".keep", ""),
    ".hidden.mp4": (".hidden", ".mp4"),
    "a.mp4": ("a", ".mp4"),
    "a..mp4": ("a.", ".mp4"),
    "a.tar.mp4": ("a.tar", ".mp4"),
    "a.b.MOV": ("a.b", ".MOV"),
    "a.": ("a.", ""),
    "a..": ("a..", ""),
    "a": ("a", ""),
    "..": ("..", ""),
    "": ("", ""),
}


class Names(unittest.TestCase):
    def test_unusual_names_have_one_stem_and_extension(self):
        for name, parts in NAMES.items():
            with self.subTest(name=name):
                self.assertEqual(catalog.split_name(name), parts)
                self.assertEqual((catalog.stem(name), catalog.suffix(name)), parts)
                self.assertEqual("".join(parts), name)
                if name not in ("", ".."):
                    path = Path("x.y") / name
                    self.assertEqual((catalog.stem(path), catalog.suffix(str(path))), parts)

    def test_companions_of_a_name_with_only_dots(self):
        for split in SPLITS:
            with self.subTest(split=split.__name__), python_names(split):
                self.assertEqual(catalog.companion_keys("..KEEP"), {"."})
                self.assertEqual(catalog.companion_keys("...keep"), {".."})
                self.assertEqual(catalog.companion_keys("..mp4.keep"), {"..mp4"})
                self.assertEqual(catalog.companion_keys(".keep"), {".keep"})
                self.assertEqual(catalog.companion_keys("..M01.XML"), {"..m01", ".."})
                self.assertEqual(scan.unmatched(["..mp4", "..xmp", "...xmp"]), ["...xmp"])
                self.assertEqual(scan.unmatched(["..mp4", "..mp4.LRF"]), ["..mp4.LRF"])

    def test_no_other_code_splits_names_of_clips(self):
        """These places split other names: a job file, model files and older journal entries."""
        found = Counter()
        for path in Path(pyvidsort.__file__).parent.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr
                    in {"stem", "suffix", "suffixes", "with_stem", "with_suffix", "splitext"}
                    and not (isinstance(node.value, ast.Name) and node.value.id == "catalog")
                ):
                    found[path.name, node.attr] += 1
        self.assertEqual(
            found,
            {
                ("batch.py", "suffix"): 1,
                ("mlx_runtime.py", "suffix"): 1,
                ("quarantine.py", "splitext"): 1,
            },
        )


class Folders(refusals.Commands, unittest.TestCase):
    """Each clip NAME has an identical copy x/NAME. The tests reject the copies in x."""

    setUp, clips, reject = (
        getattr(refusals.RejectedClips, name) for name in ("setUp", "clips", "reject")
    )

    def rows(self):
        with closing(catalog.connect(self.home)) as db:
            return {
                row["path"]: (
                    json.loads(row["companions"]),
                    json.loads(row["protections"]),
                    row["lrf"] and json.loads(row["lrf"])["path"],
                )
                for row in db.execute(
                    "SELECT c.* FROM clips c JOIN roots r ON r.name=c.root "
                    "AND r.generation=c.generation WHERE c.path LIKE 'x/%'"
                )
            }

    def test_scan_finds_the_same_clips_companions_and_protections(self):
        folder = self.root / "x"
        files = ("..mp4", "..LRF", "..keep", "..LRF.lock", "...mov", "....MP4", "....xmp")
        for name in (*files, ".mp4", "a..mp4", "a.keep", "a.", "b.tar.mp4", "b.tar.srt"):
            (folder / name).write_bytes(name.encode())
        (folder / "other").mkdir()
        (folder / "other/.keep").touch()
        held = ["companion", "hold marker", "possible active recording"]
        for split in SPLITS:
            with self.subTest(split=split.__name__), python_names(split):
                self.scan()
                self.assertEqual(
                    self.rows(),
                    {
                        "x/..mp4": (["..LRF.lock", "..keep"], held, "x/..LRF"),
                        "x/...mov": ([], [], None),
                        "x/....MP4": (["....xmp"], ["companion"], None),
                        "x/a..mp4": ([], [], None),
                        "x/b.tar.mp4": (["b.tar.srt"], ["companion"], None),
                    },
                )

    def test_keep_file_protects_the_clip_on_every_version(self):
        for name, marker in (("..mp4", "..keep"), ("...mp4", "...protect"), ("..MP4", "..KEEP")):
            for scanned, used in product(SPLITS, repeat=2):
                with self.subTest(name=name, scanned=scanned.__name__, used=used.__name__):
                    with python_names(scanned):
                        self.clips(name)
                        self.reject(name)
                        self.plan()
                    hold = self.root / "x" / marker
                    hold.touch()
                    before = snapshot(self.root)
                    with python_names(used):
                        # The plan is older than the marker.
                        text = self.terminal("quarantine", "--plan", self.file, "--apply", code=2)
                        self.assertIn(f"Hold marker present: 'x/{marker}'", text)
                        self.assertIn(f"Hold marker present: 'x/{marker}'", self.refused()[0])
                        self.scan()
                        (row,) = self.refused()[1]["blocked"]
                        self.assertEqual(row["path"], f"x/{name}")
                        self.assertEqual(self.rows()[f"x/{name}"][0], [marker])
                    self.assertEqual(before, snapshot(self.root))
                    hold.unlink()
                    self.scan()
                    for path in (self.root / name, self.root / "x" / name):
                        path.unlink()
                    self.clips("other.mp4")

    def test_keep_file_at_the_former_path_stops_a_purge(self):
        self.clips("..mp4")
        self.reject("..mp4")
        run_id = self.quarantine()["x/..mp4"]
        hold = self.root / "x/..keep"
        for split in SPLITS:
            with self.subTest(split=split.__name__), python_names(split):
                hold.touch()
                (row,) = self.report("purge", "--volume", "Test", run_id, code=1)["blocked"]
                self.assertIn("Companion or hold present at the former path.", json.dumps(row))
                hold.unlink()
                self.report("purge", "--volume", "Test", run_id)
        (stored,) = self.root.rglob("original.mp4")
        self.assertEqual(stored.read_bytes(), b"recording 0")

    def test_archive_copies_the_companions(self):
        self.clips("..mp4", scan=False)
        (self.root / "x/..xmp").write_bytes(b"side")
        self.scan()
        clip = next(i["id"] for i in self.report("find")["items"] if i["path"] == "x/..mp4")
        self.terminal("decide", clip, "--keep")
        for number, split in enumerate(SPLITS):
            dest = self.home.parent / f"archive{number}"
            dest.mkdir()
            with self.subTest(split=split.__name__), python_names(split):
                self.report("archive", "--clip", clip, "--dest", dest, "--apply")
                copies = {p.name: p for p in dest.rglob("*") if p.name in ("..mp4", "..xmp")}
                self.assertEqual(set(copies), {"..mp4", "..xmp"})
                prefix = archive.archive_prefix({"volume": "Test"}, Path("x/..mp4"), "format")
                self.assertEqual(prefix, Path("Test/mp4"))
                listing = archive.Listing(["..mp4", "..xmp", "a.mp4"])
                self.assertEqual(listing.videos, {".": ["..mp4"], "a": ["a.mp4"]})
                self.assertEqual(listing.companions, {".": ["..xmp"]})

    def test_other_commands_accept_the_names(self):
        self.clips("..mp4", ".mp4")
        clip = next(i["id"] for i in self.report("find")["items"] if i["path"] == "..mp4")
        self.terminal("tag", "add", clip, "--tag", "beach")
        for number, split in enumerate(SPLITS):
            folder = self.home.parent / f"out{number}"
            folder.mkdir()
            with self.subTest(split=split.__name__), python_names(split):
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(organize(self.root, folder, "format", True), 0)
                copies = [p.relative_to(folder) for p in folder.rglob("*") if p.is_file()]
                self.assertEqual(copies, [Path("mp4/..mp4")])
                with closing(catalog.connect(self.home)) as db:
                    priority.export(db, folder / "..json", {"items": []})
                self.assertEqual(json.loads((folder / "..json").read_text()), {"items": []})
                labels = folder / "..csv"
                self.report("tags", "export", "--format", "csv", "--output", labels)
                self.report("tags", "import", labels, "--preview")
                # The names are accepted, so the next check is the one for the programs.
                with patch("pyvidsort.embed.shutil.which", return_value=None):
                    text = self.terminal(
                        "tags", "embed", clip, "--output", folder / "..mp4", "--preview", code=2
                    )
                self.assertIn("Missing exiftool.", text)


class Page(ReviewFixture):
    def test_browser_names_the_type_of_the_clip(self):
        self.target = self.target.rename(self.root / "..mp4")
        self.row["path"] = "..mp4"
        self.inventory()
        self.session = Session(self.db, self.home, self.result)
        card = self.session.snapshot()["items"][0]["cards"][0]
        self.launch()
        code, headers, _ = self.request(f"/media/{card['id']}/original")
        self.assertEqual((code, headers["Content-Type"]), (200, "video/mp4"))


if __name__ == "__main__":
    unittest.main()
