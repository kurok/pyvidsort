import io
import json
import os
import resource
import unicodedata
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import archive, catalog, library
from pyvidsort.cli import main
from pyvidsort.review import Stale
from tests.test_inventory import snapshot
from tests.test_web import ReviewFixture


class ArchiveTests(ReviewFixture):
    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main([*map(str, args), "--work-dir", str(self.home), "--json"])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue())

    def setUp(self):
        super().setUp()
        self.dest = self.home.parent / "archive"
        self.dest.mkdir()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.args = ["archive", "--clip", self.uid, "--dest", self.dest]
        self.output = self.dest / "Test" / self.target.name

    def keep(self):
        self.invoke("decide", self.uid, "--keep", "--favorite")

    def test_preflight_excludes_unreviewed_and_blocked_paths(self):
        before = snapshot(self.root)
        self.invoke(*self.args, "--apply", code=1)
        self.keep()
        self.invoke(*self.args[:-1], self.root, code=2)
        with patch("pyvidsort.quarantine.available", return_value=100):
            self.invoke(*self.args, "--apply", code=1)
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual(list(self.dest.iterdir()), [])
        self.target.with_suffix(".lock").touch()
        self.invoke(*self.args, "--apply", code=1)
        self.assertFalse(self.output.exists())

    def test_sony_card_clip_is_refused_with_its_metadata(self):
        card = self.home.parent / "Card"
        clip = card / "PRIVATE" / "M4ROOT" / "CLIP" / "C0001.MP4"
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b"recording")
        clip.with_name("C0001M01.XML").write_text("<NonRealTimeMeta/>")
        (clip.parents[1] / "MEDIAPRO.XML").write_text("<MediaProfile/>")
        self.invoke("scan", card, "-r", "--volume", "Card")
        (item,) = self.invoke("find", "--volume", "Card")["items"]
        self.invoke("decide", item["id"], "--keep")
        args = ("archive", "--clip", item["id"], "--dest", self.dest, "--apply")
        (error,) = self.invoke(*args, code=1)["errors"]
        self.assertIn("Unsupported camera structure", error["error"])
        self.assertEqual(list(self.dest.iterdir()), [])

    def folder(self, *names):
        """Scan a normal folder with these files and mark each clip Keep. Return their IDs."""
        self.trip = self.home.parent / "Trip"
        self.trip.mkdir()
        for name in names:
            (self.trip / name).parent.mkdir(parents=True, exist_ok=True)
            (self.trip / name).write_bytes(b"content of " + name.encode())
        self.invoke("scan", self.trip, "-r", "--volume", "Trip")
        items = self.invoke("find", "--volume", "Trip")["items"]
        for item in items:
            self.invoke("decide", item["id"], "--keep")
        return {item["path"]: item["id"] for item in items}

    def copy(self, *ids, code=0):
        clips = [arg for uid in ids for arg in ("--clip", uid)]
        data = self.invoke("archive", *clips, "--dest", self.dest, "--resume", "--apply", code=code)
        return data if not code else data["errors"]

    def archived(self):
        return {p.name: p.read_bytes() for p in self.dest.rglob("*") if p.is_file()}

    def test_sony_metadata_is_copied_and_verified_with_its_clip(self):
        clips = self.folder("C0001.MP4", "C0001M01.XML", "C0011.MP4", "C0011M01.XML")
        before = snapshot(self.trip)
        data = self.copy(clips["C0001.MP4"])
        self.assertEqual(
            [(m["source"], m["status"]) for m in data["members"]],
            [("C0001.MP4", "verified"), ("C0001M01.XML", "verified")],
        )
        self.assertEqual(
            self.archived(),
            {n: (self.trip / n).read_bytes() for n in ("C0001.MP4", "C0001M01.XML")},
        )
        self.assertEqual(self.copy(*clips.values())["verified"], 4)
        self.assertEqual(self.archived(), {p.name: p.read_bytes() for p in self.trip.iterdir()})
        self.assertEqual(snapshot(self.trip), before)

    def test_bim_file_is_copied_and_verified_with_its_clip(self):
        clips = self.folder("C0001.MP4", "c0001r01.bim", "C0001M01.XML", "C0002.MP4", "C0002.BIM")
        data = self.copy(*clips.values())
        self.assertEqual((data["verified"], data["warnings"]), (5, []))
        self.assertEqual({m["status"] for m in data["members"]}, {"verified"})
        self.assertEqual(self.archived(), {p.name: p.read_bytes() for p in self.trip.iterdir()})

    def test_copied_metadata_is_archived_with_its_copy_or_named(self):
        names = (
            *("C0001.MP4", "C0001M01.XML", "C0001M01 2.XML"),
            *("C0002 2.MP4", "C0002M01 2.XML"),
            *("C0003.MP4", "C0003M01 2.XML"),
            *("C0004.MP4", "C0004R02.BIM"),
            *("a.mp4", "a.xmp", "a 2.xmp", "a copy.mp4"),
        )
        clips = self.folder(*names)
        cases = {
            "C0001.MP4": (["C0001M01.XML"], ["C0001M01 2.XML"]),
            "C0002 2.MP4": (["C0002M01 2.XML"], []),
            "C0003.MP4": ([], ["C0003M01 2.XML"]),
            "C0004.MP4": ([], ["C0004R02.BIM"]),
            "a.mp4": (["a.xmp"], ["a 2.xmp"]),
            "a copy.mp4": ([], ["a 2.xmp"]),
        }
        before = snapshot(self.trip)
        for clip, (copied, named) in cases.items():
            args = ("archive", "--clip", clips[clip], "--dest", self.dest, "--resume")
            for mode in ("--preview", "--apply"):
                with self.subTest(clip=clip, mode=mode):
                    data = self.invoke(*args, mode, code=bool(named))
                    self.assertEqual(data["status"], "partial" if named else "ok")
                    self.assertEqual(data["errors"], [])
                    self.assertEqual([m["source"] for m in data["members"]], [clip, *copied])
                    self.assertEqual(data["unmatched"], ["Trip/" + name for name in named])
                    self.assertEqual(len(data["warnings"]), len(named))
                    for name in named:
                        self.assertIn(repr("Trip/" + name), data["warnings"][0])
            self.assertEqual(data["verified"], 1 + len(copied))
        self.assertEqual(
            set(self.archived()), set(names) - {n for _, named in cases.values() for n in named}
        )
        self.assertEqual(snapshot(self.trip), before)
        # The summary counts each file once, also if it is close to two clips, and hides the names.
        ids = [arg for uid in clips.values() for arg in ("--clip", uid)]
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            args = ("archive", *ids, "--dest", self.dest, "--resume", "--work-dir", self.home)
            self.assertEqual(main([*map(str, args), "--redact"]), 1)
        data = json.loads(out.getvalue())
        self.assertEqual((data["unmatched_count"], data["warnings_count"]), (4, 1))
        self.assertNotIn("a 2.xmp", out.getvalue())

    def test_metadata_of_a_copy_in_another_language_is_named(self):
        pairs = {
            "C0002 Kopie.MP4": "C0002M01 Kopie.XML",
            "C0002 (2).MP4": "C0002R01 (2).BIM",
            "C0002\u00a0— копия.MP4": "C0002M01\u00a0— копия.XML",
        }
        for folder, names in {
            "alone": [],
            "with original": ["C0002.MP4", "C0002M01.XML"],
        }.items():
            for number, (clip, file) in enumerate(pairs.items()):
                with self.subTest(folder=folder, clip=clip):
                    trip = self.home.parent / f"{folder} {number}"
                    trip.mkdir()
                    for name in (*names, clip, file):
                        (trip / name).write_bytes(name.encode())
                    data = self.invoke("scan", trip, "--volume", trip.name)
                    self.assertEqual(data["unmatched"], [file])
                    items = self.invoke("find", "--volume", trip.name)["items"]
                    (uid,) = [i["id"] for i in items if i["path"] == clip]
                    self.invoke("decide", uid, "--keep")
                    args = ("archive", "--clip", uid, "--dest", self.dest, "--apply")
                    data = self.invoke(*args, code=1)
                    self.assertEqual((data["verified"], data["errors"]), (1, []))
                    self.assertEqual(data["unmatched"], [f"{trip.name}/{file}"])
                    self.assertIn(repr(f"{trip.name}/{file}"), data["warnings"][0])

    def test_named_files_have_their_folder_and_each_folder_is_checked_once(self):
        folders = ("Day 1/", "Day 2/Boat/", "")
        clips = self.folder(
            *(f + n for f in folders for n in ("a.mp4", "b.mp4", "c.mp4", "a 2.xmp", "b 2.xmp")),
            *("Day 1/c 2.xmp", "Day 3/a.mp4", "Day 3/a 2.xmp"),
        )
        ids = [clips[f + n] for f in folders for n in ("a.mp4", "b.mp4")]
        args = [arg for uid in ids for arg in ("--clip", uid)]
        with patch.object(archive, "unmatched", wraps=archive.unmatched) as check:
            data = self.invoke("archive", *args, "--dest", self.dest, "--preview", code=1)
        expected = [f"Trip/{f}{n} 2.xmp" for f in folders for n in "ab"]
        self.assertEqual(data["unmatched"], sorted(expected))
        self.assertEqual(check.call_count, len(folders))

    def test_own_adjacent_exports_are_neither_named_nor_copied(self):
        clips = self.folder("a.mp4", "a.xmp", "a 2.mp4")
        args = ("tags", "export", "--clip", clips["a.mp4"])
        exports = [self.trip / f"a.mp4.pyvidsort.{kind}" for kind in ("csv", "json", "xmp")]
        for file in exports:
            kind = file.suffix[1:]
            self.invoke(*args, "--adjacent", "--format", kind, "--output", file)
        self.assertEqual(self.invoke("scan", self.trip, "--volume", "Trip")["unmatched"], [])
        data = self.copy(*clips.values())
        self.assertEqual((data["status"], data["unmatched"], data["warnings"]), ("ok", [], []))
        self.assertEqual(set(self.archived()), {"a.mp4", "a.xmp", "a 2.mp4"})
        # The guide shows how to write the labels into the archive. A later resume accepts it.
        self.invoke(*args, "--portable", "--output", self.dest / "labels.json")
        self.assertEqual(self.copy(*clips.values())["verified"], 3)
        # Without its clip, the file could be all that is left of the labels.
        (self.trip / "a.mp4").unlink()
        data = self.invoke("scan", self.trip, "--volume", "Trip")
        self.assertEqual(data["unmatched"], [*(p.name for p in exports[1:]), "a.xmp"])

    def test_named_file_is_reported_until_it_has_the_matching_name_or_another_folder(self):
        clips = self.folder("a.mp4", "a.en.srt", "b.mp4", "b.en.srt")
        ids = [arg for uid in clips.values() for arg in ("--clip", uid)]
        args = ("archive", *ids, "--dest", self.dest, "--resume", "--apply")
        (warning,) = self.invoke(*args, code=1)["warnings"]
        for text in ("'Trip/a.en.srt', 'Trip/b.en.srt'", "matching name, scan again", "--resume"):
            self.assertIn(text, warning)
        self.assertIn("by hand is reported again", warning)
        # A copy by hand changes nothing.
        (self.dest / "Trip/a.en.srt").write_bytes((self.trip / "a.en.srt").read_bytes())
        self.assertEqual(self.invoke(*args, code=1)["warnings"], [warning])
        (self.trip / "a.en.srt").rename(self.trip / "a.srt")
        self.invoke("scan", self.trip, "--volume", "Trip")
        self.assertEqual(self.invoke(*args, code=1)["unmatched"], ["Trip/b.en.srt"])
        (self.trip / "Subtitles").mkdir()
        (self.trip / "b.en.srt").rename(self.trip / "Subtitles/b.en.srt")
        data = self.invoke(*args)
        self.assertEqual((data["status"], data["warnings"]), ("ok", []))
        self.assertEqual(set(self.archived()), {"a.mp4", "a.srt", "a.en.srt", "b.mp4"})

    def test_unmatched_files_of_two_volumes_are_both_named(self):
        ids = []
        for volume in ("One", "Two"):
            folder = self.home.parent / volume
            folder.mkdir()
            (folder / "a.mp4").write_bytes(volume.encode())
            (folder / "a 2.xmp").write_bytes(b"x")
            self.invoke("scan", folder, "--volume", volume)
            (item,) = self.invoke("find", "--volume", volume)["items"]
            self.invoke("decide", item["id"], "--keep")
            ids += ["--clip", item["id"]]
        data = self.invoke("archive", *ids, "--dest", self.dest, "--apply", code=1)
        self.assertEqual(data["unmatched"], ["One/a 2.xmp", "Two/a 2.xmp"])
        self.assertIn("2 files look like parts of clips", data["warnings"][0])

    def test_archive_from_before_the_sony_rule_gets_the_missing_metadata(self):
        def stop(src, out, already):
            out.write(src.read(4))
            raise OSError("simulated disconnect")

        def earlier(name):
            return {catalog.side_key(Path(name).stem)}

        # An earlier version did not name the file either.
        with (
            patch.object(catalog, "companion_keys", earlier),
            patch.object(archive, "unmatched", lambda *args: []),
        ):
            clips = self.folder("C0001.MP4", "C0001M01.XML", "C0002.MP4", "C0002M01.XML")
            done, cut = clips.values()
            self.assertEqual(self.copy(done)["verified"], 1)
            with patch.object(archive, "copy_stream", stop):
                self.copy(cut, code=1)
        before = snapshot(self.dest)
        for uid, name in ((done, "C0001M01.XML"), (cut, "C0002M01.XML")):
            (error,) = self.copy(uid, code=1)
            self.assertIn("rescan", error["error"])
            self.assertIn(name, error["error"])
        self.assertEqual(snapshot(self.dest), before)
        self.invoke("scan", self.trip, "--volume", "Trip")
        # Never replace a file that someone added to the archive by hand.
        added = self.dest / "Trip" / "C0001M01.XML"
        added.write_bytes(b"mine")
        (error,) = self.copy(done, code=1)
        self.assertIn("C0001M01.XML", error["error"])
        self.assertEqual(added.read_bytes(), b"mine")
        added.unlink()
        self.assertEqual([m["action"] for m in self.copy(done)["members"]], ["verify", "new"])
        self.assertEqual([m["action"] for m in self.copy(cut)["members"]], ["resume", "new"])
        self.assertEqual(self.archived(), {p.name: p.read_bytes() for p in self.trip.iterdir()})

    def test_metadata_that_fits_two_clips_is_refused_by_name(self):
        clips = self.folder("C0001.MP4", "C0001M01.MP4", "C0001M01.XML", "C0001M01M01.XML")
        for uid in clips.values():
            (error,) = self.copy(uid, code=1)
            self.assertIn(
                "'C0001M01.XML' can belong to 'C0001.MP4' or 'C0001M01.MP4'", error["error"]
            )
        self.assertEqual(self.archived(), {})
        # Without the other clip, both files follow the clip that ends in M01.
        (self.trip / "C0001.MP4").rename(self.home.parent / "C0001.MP4")
        self.assertEqual(self.copy(clips["C0001M01.MP4"])["verified"], 3)

    def test_metadata_that_fits_a_clip_in_another_format_is_refused(self):
        clips = self.folder(
            *("C0001.MP4", "C0001M01.MOV", "C0001M01.XML"),
            *("C0002.MOV", "C0002M01.MP4", "C0002M01.XML"),
            *("C0003.MP4", "C0003M01.MXF", "C0003M01.XML"),
        )
        for name, other in (
            ("C0001.MP4", "C0001M01.MOV"),
            ("C0002.MOV", "C0002M01.MP4"),
            ("C0003.MP4", "C0003M01.MXF"),
        ):
            with self.subTest(name=name):
                (error,) = self.copy(clips[name], code=1)
                self.assertIn(f"can belong to {name!r} or {other!r}", error["error"])
        self.assertEqual(self.archived(), {})

    def test_companion_that_disappeared_after_the_scan_is_named(self):
        clips = self.folder("C0001.MP4", "C0001M01.XML")
        (self.trip / "C0001M01.XML").unlink()
        (error,) = self.copy(clips["C0001.MP4"], code=1)
        self.assertIn("Companion set changed or unsupported: 'C0001M01.XML'", error["error"])
        self.assertEqual(self.archived(), {})

    def test_copied_metadata_that_fits_two_clips_is_refused_by_name(self):
        clips = self.folder(
            *("C0001 2.MP4", "C0001M01 2.MP4", "C0001M01 2.XML"),
            *("C0002.MP4", "C0002R01.MP4", "C0002R01.BIM"),
        )
        for name, other, file in (
            ("C0001 2.MP4", "C0001M01 2.MP4", "C0001M01 2.XML"),
            ("C0002.MP4", "C0002R01.MP4", "C0002R01.BIM"),
        ):
            for clip in (name, other):
                with self.subTest(clip=clip):
                    (error,) = self.copy(clips[clip], code=1)
                    self.assertIn(f"{file!r} can belong to {name!r} or {other!r}", error["error"])
        self.assertEqual(self.archived(), {})

    def test_unsupported_companion_is_named(self):
        clips = self.folder("C0001.MP4", "C0001.SMI", "C0001M01.XML")
        (error,) = self.copy(clips["C0001.MP4"], code=1)
        self.assertIn("Companion set changed or unsupported: 'C0001.SMI'.", error["error"])
        self.assertEqual(self.archived(), {})

    def test_refused_metadata_is_named(self):
        clips = self.folder("C0001.MP4", "C0001.MOV", "C0001M01.XML")
        errors = self.copy(*clips.values(), code=1)
        self.assertIn("C0001M01.XML", errors[0]["error"])
        self.assertEqual(self.archived(), {})
        # The MP4 and the MOV have one name, so each can take the file along.
        self.assertEqual(self.copy(clips["C0001.MOV"])["verified"], 2)
        (error,) = self.copy(clips["C0001.MP4"], code=1)
        self.assertIn("C0001M01.XML", error["error"])
        os.link(self.trip / "C0001M01.XML", self.home.parent / "linked")
        (error,) = self.copy(clips["C0001.MP4"], code=1)
        self.assertIn("linked or cross-device member: 'C0001M01.XML'", error["error"])
        self.assertEqual(set(self.archived()), {"C0001.MOV", "C0001M01.XML"})

    def test_new_companion_is_noticed_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é") for f in ("NFC", "NFD"))
        self.proxy.unlink()
        self.target = self.target.rename(self.root / (composed + ".mp4"))
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?, stamp=?, lrf=NULL WHERE path='edit.mp4'",
                (self.target.name, catalog.stamp(self.target.stat())),
            )
        (found,) = self.invoke("find", "--path", self.target.name)["items"]
        self.uid = found["id"]
        self.keep()
        with library.connect(self.home) as db:
            (item,) = library.records(self.db, db, ids=[self.uid])
        self.assertEqual(len(archive.members(self.db, item)), 1)
        (self.root / (decomposed + ".xmp")).touch()
        with self.assertRaisesRegex(Stale, "Companion set changed"):
            archive.members(self.db, item)

    def test_copy_keep_companion_and_reverify(self):
        self.keep()
        before = snapshot(self.root)
        data = self.invoke(*self.args)
        self.assertEqual(data["required_bytes"], 17)
        self.assertFalse(self.output.exists())
        data = self.invoke("archive", "--dest", self.dest, "--collection", "favorites", "--apply")
        self.assertEqual(data["verified"], 2)
        self.assertEqual(len(Path(data["manifest"]).read_text().splitlines()), 2)
        self.assertEqual(self.output.read_bytes(), self.target.read_bytes())
        self.assertEqual(
            (self.output.parent / self.proxy.name).read_bytes(), self.proxy.read_bytes()
        )
        self.invoke(*self.args, "--apply", code=1)
        result = self.invoke(*self.args, "--resume", "--apply")
        self.assertEqual(result["required_bytes"], 0)
        self.assertEqual(result["verified"], 2)
        self.assertEqual(before, snapshot(self.root))

    def test_sorted_copy_preserves_source_paths_and_companions(self):
        nested = self.root / "card" / "camera"
        nested.mkdir(parents=True)
        target = self.target.rename(nested / "edit.MP4")
        proxy = self.proxy.rename(nested / self.proxy.name)
        relative = target.relative_to(self.root)
        with self.db:
            self.db.execute(
                "UPDATE clips SET path=?, stamp=?, metadata=?, lrf=? WHERE path=?",
                (
                    str(relative),
                    catalog.stamp(target.stat()),
                    json.dumps({"created": "2024-02-29T23:45:00-03:00"}),
                    json.dumps(
                        {
                            "path": str(proxy.relative_to(self.root)),
                            "stamp": catalog.stamp(proxy.stat()),
                        }
                    ),
                    self.target.name,
                ),
            )
        self.uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == str(relative))
        self.keep()
        before = snapshot(self.root)
        dest = archive.destination(self.db, self.home, self.dest)
        with library.connect(self.home) as db:
            items = library.records(self.db, db, ids=[self.uid])
        for layout, bucket in [("date", Path("2024/02/29")), ("format", Path("mp4"))]:
            with self.subTest(layout=layout):
                output = Path("Test") / bucket / relative
                companion = output.with_name(proxy.name)
                plan = archive.prepare(self.db, self.home, items, dest, False, layout=layout)
                self.assertEqual(plan["layout"], layout)
                self.assertEqual(
                    [m["output"] for m in plan["members"]], [str(output), str(companion)]
                )
                self.assertFalse((self.dest / output).exists())
                with self.assertRaises(Stale):
                    archive.apply(
                        self.db, self.home, items, dest, False, {**plan, "layout": "source"}
                    )
                result = archive.apply(self.db, self.home, items, dest, False, plan)
                self.assertEqual(result["verified"], 2)
                self.assertEqual((self.dest / output).read_bytes(), target.read_bytes())
                self.assertEqual((self.dest / companion).read_bytes(), proxy.read_bytes())
                resumed = archive.prepare(self.db, self.home, items, dest, True, layout=layout)
                self.assertEqual(resumed["required_bytes"], 0)
                self.assertEqual([m["action"] for m in resumed["members"]], ["verify", "verify"])
        items[0]["created"] = "../../2024-02-30"
        undated = archive.prepare(self.db, self.home, items, dest, False, layout="date")
        self.assertEqual(undated["members"][0]["output"], str(Path("Test/Undated") / relative))
        self.assertEqual(before, snapshot(self.root))

    def test_interruption_resume_and_tamper(self):
        self.keep()

        def disconnect(src, out, already):
            out.write(src.read(4))
            raise OSError("simulated disconnect")

        with patch.object(archive, "copy_stream", disconnect):
            self.invoke(*self.args, "--apply", code=1)
        self.assertFalse(self.output.exists())
        part = next(self.dest.rglob("*.part"))
        self.assertEqual(part.read_bytes(), self.target.read_bytes()[:4])
        part.write_bytes(b"oops")
        self.invoke(*self.args, "--resume", "--apply", code=1)
        self.assertFalse(self.output.exists())
        part.write_bytes(self.target.read_bytes()[:4])
        result = self.invoke(*self.args, "--resume", "--apply")
        self.assertEqual(result["verified"], 2)
        self.assertEqual(result["required_bytes"], 13)
        self.assertEqual(self.output.read_bytes(), self.target.read_bytes())

    def test_resume_after_a_metadata_edit(self):
        self.keep()

        def disconnect(src, out, already):
            out.write(src.read(4))
            raise OSError("simulated disconnect")

        with patch.object(archive, "copy_stream", disconnect):
            self.invoke(*self.args, "--apply", code=1)
        self.invoke("tag", "add", self.uid, "--tag", "coast")
        plan = self.invoke(*self.args, "--resume")
        self.assertEqual([m["action"] for m in plan["members"]], ["resume", "new"])
        self.assertEqual(self.invoke(*self.args, "--resume", "--apply")["required_bytes"], 13)
        self.assertEqual(self.output.read_bytes(), self.target.read_bytes())
        self.invoke("tag", "add", self.uid, "--tag", "beach")
        self.assertEqual(self.invoke(*self.args, "--resume", "--apply")["verified"], 2)

    def test_metadata_edit_does_not_relax_other_resume_checks(self):
        self.keep()
        self.invoke(*self.args, "--apply")
        self.invoke("tag", "add", self.uid, "--tag", "coast")
        self.invoke(*self.args, "--apply", code=1)
        with closing(archive.journal(self.home)) as db:
            for target, data in db.execute("SELECT target,data FROM transfers").fetchall():
                saved = json.loads(data)
                for field in set(saved["entry"]) - {"revision"}:
                    entry = {**saved["entry"], field: "other"}
                    with self.subTest(field=field):
                        with db:
                            db.execute(
                                "UPDATE transfers SET data=? WHERE target=?",
                                (json.dumps({**saved, "entry": entry}), target),
                            )
                        (error,) = self.invoke(*self.args, "--resume", code=1)["errors"]
                        self.assertIn("original selection and sources", error["error"])
                with db:
                    db.execute("UPDATE transfers SET data=? WHERE target=?", (data, target))
        self.assertEqual(self.invoke(*self.args, "--resume", "--apply")["verified"], 2)
        self.output.write_bytes(b"tampered!!")
        self.invoke(*self.args, "--resume", "--apply", code=1)
        self.assertEqual(self.output.read_bytes(), b"tampered!!")
        self.invoke("decide", self.uid, "--undecided")
        (error,) = self.invoke(*self.args, "--resume", code=1)["errors"]
        self.assertIn("explicit whole-clip Keep", error["error"])

    def test_metadata_edit_does_not_hide_changed_files(self):
        self.keep()
        self.invoke(*self.args, "--apply")
        self.invoke("tag", "add", self.uid, "--tag", "coast")

        def refused():
            (error,) = self.invoke(*self.args, "--resume", "--apply", code=1)["errors"]
            return error["error"]

        # An identical file is still another file.
        archived = self.output.rename(self.dest / "archived")
        self.output.write_bytes(archived.read_bytes())
        self.assertIn("Archive member changed", refused())
        archived.replace(self.output)
        self.assertEqual(self.invoke(*self.args, "--resume", "--apply")["verified"], 2)
        for changed, reason in (
            (self.proxy, "Recording or LRF changed"),
            (self.target, "File changed since inventory"),
        ):
            info = changed.stat()
            changed.write_bytes(changed.read_bytes()[::-1])
            os.utime(changed, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertIn(reason, refused())

    def interrupted(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual((rc, out.getvalue()), (130, ""), err.getvalue())
        return err.getvalue()

    def test_interrupt_names_a_manifest_with_the_unfinished_file(self):
        self.keep()
        copy = archive.copy_stream

        def stop(src, out, already):
            if os.fstat(src.fileno()).st_size == 10:
                return copy(src, out, already)
            out.write(src.read(4))
            raise KeyboardInterrupt

        with patch.object(archive, "copy_stream", stop):
            message = self.interrupted(*self.args, "--apply")
        (manifest,) = self.home.glob("archive-*.jsonl")
        self.assertIn(repr(str(manifest)), message)
        rows = [json.loads(line) for line in manifest.read_text().splitlines()]
        self.assertEqual(
            [(Path(r["output"]).name, r["status"]) for r in rows],
            [(self.target.name, "verified"), (self.proxy.name, "interrupted")],
        )
        self.assertFalse((self.output.parent / self.proxy.name).exists())
        result = self.invoke(*self.args, "--resume", "--apply")
        self.assertEqual((result["verified"], result["required_bytes"]), (2, 3))
        self.assertNotEqual(result["manifest"], str(manifest))

    def test_interrupt_survives_a_manifest_that_cannot_be_written(self):
        self.keep()
        limits = resource.getrlimit(resource.RLIMIT_FSIZE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_FSIZE, limits)

        def stop(*args):
            # Writes fail from here on, also when the manifest is closed.
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, limits[1]))
            raise KeyboardInterrupt

        with patch.object(archive, "copy_stream", stop):
            message = self.interrupted(*self.args, "--apply")
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
        (manifest,) = self.home.glob("archive-*.jsonl")
        self.assertEqual(manifest.read_text(), "")
        self.assertIn(repr(str(manifest)), message)
        self.assertEqual(self.invoke(*self.args, "--resume", "--apply")["verified"], 2)

    def test_failed_manifest_write_is_still_an_error(self):
        self.keep()
        with patch.object(archive, "note", side_effect=OSError("No space left on device")):
            result = self.invoke(*self.args, "--apply", code=2)
        self.assertIn("No space left", result["errors"][0]["error"])

    def test_interrupt_message_without_a_manifest_or_with_redaction(self):
        self.keep()
        with patch.object(archive, "prepare", side_effect=KeyboardInterrupt):
            message = self.interrupted(*self.args, "--apply")
        self.assertIn("Preview with --resume", message)
        self.assertNotIn("manifest", message)
        journal = archive.journal
        opened = []

        def stop(home):
            opened.append(home)
            if len(opened) == 3:
                raise KeyboardInterrupt
            return journal(home)

        # Both checks opened the transfer log. The copy has not created its manifest yet.
        with patch.object(archive, "journal", stop):
            message = self.interrupted(*self.args, "--apply")
        self.assertEqual(list(self.home.glob("archive-*.jsonl")), [])
        self.assertNotIn("manifest", message)
        with patch.object(archive, "copy_stream", side_effect=KeyboardInterrupt):
            message = self.interrupted(*self.args, "--apply", "--redact")
        self.assertEqual(len(list(self.home.glob("archive-*.jsonl"))), 1)
        self.assertIn("Archive interrupted", message)
        self.assertNotIn(str(self.home), message)

    def test_corrupt_destination_or_link(self):
        self.keep()
        self.output.parent.mkdir()
        self.output.write_bytes(b"foreign")
        self.invoke(*self.args, "--resume", "--apply", code=1)
        self.assertEqual(self.output.read_bytes(), b"foreign")
        self.output.unlink()
        self.output.symlink_to(self.reference)
        self.invoke(*self.args, "--apply", code=1)
        self.assertTrue(self.output.is_symlink())
        self.output.unlink()
        self.invoke(*self.args, "--apply")
        self.output.write_bytes(b"tampered!!")
        self.invoke(*self.args, "--resume", "--apply", code=1)
        self.assertEqual(self.output.read_bytes(), b"tampered!!")
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_failed_verify_never_publishes(self):
        self.keep()
        proof = archive.storage.fingerprint

        def corrupt(f):
            result = proof(f)
            result[-1] = "0" * 64
            return result

        with patch.object(archive.storage, "fingerprint", corrupt):
            self.invoke(*self.args, "--apply", code=1)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_two_roots_same_name_and_symlink_parent(self):
        self.keep()
        other = self.home.parent / "Other"
        other.mkdir()
        (other / self.target.name).write_bytes(b"second")
        self.invoke("scan", other, "--volume", "Card2")
        other_id = self.invoke("find", "--volume", "Card2")["items"][0]["id"]
        self.invoke("decide", other_id, "--keep")
        self.output.parent.symlink_to(other, target_is_directory=True)
        args = [*self.args, "--clip", other_id, "--apply"]
        self.invoke(*args, code=1)
        self.assertFalse((self.dest / "Card2").exists())
        os.unlink(self.output.parent)
        self.invoke(*args)
        self.assertEqual((self.dest / "Card2" / self.target.name).read_bytes(), b"second")
        self.assertEqual(self.output.read_bytes(), self.target.read_bytes())
