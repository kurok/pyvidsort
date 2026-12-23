import io
import json
import os
import unicodedata
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import archive, catalog, library
from pyvidsort.cli import main
from pyvidsort.review import Stale
from test_inventory import snapshot
from test_web import ReviewFixture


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
