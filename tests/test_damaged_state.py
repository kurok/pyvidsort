"""One damaged entry of the catalog affects one clip, and a scan repairs it."""

import json
import os
import tempfile
import unittest
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import (
    batch,
    catalog,
    failures,
    inspection,
    library,
    library_web,
    media,
    quarantine,
    suggestions,
    versions,
)
from pyvidsort.cli import parser
from pyvidsort.plans import saved_preview
from pyvidsort.resources import Budget
from pyvidsort.review import CleanupGuards, Session, Stale, protection
from pyvidsort.workspace import Workspace
from tests import test_plans, test_versions

DEEP = "[" * 100_000
META = {"duration": "7", "streams": [{"codec_type": "video", "width": 64, "height": 48}]}
# Damaged in every column.
ANY = (
    "",
    "null",
    "5",
    '"text"',
    "not json",
    "{",
    b"\x00\xff",
    DEEP,
    DEEP + "]" * 100_000,
    "[" + "9" * 5000 + "]",
    "[null]",
    "[[]]",
    "[1e999, NaN]",
)
DAMAGED = {
    "stamp": (
        *ANY,
        "[]",
        "{}",
        "[1, 2, 3, 4, 5]",
        "[1, 2, 3, 4, 5, 6, 7]",
        '[1, 2, 3, 4, 5, "6"]',
        "[1, 2, 3.0, 4, 5, 6]",
        "[1, 2, 3, 4, 5, true]",
        "[1, 2, 3, 4, " + "9" * 400 + ", 1]",
        f"[1, 2, 3, 4, {2**96}, 1]",
    ),
    "companions": (*ANY, "{}", '["a.xml", 5]'),
    "protections": (*ANY, "{}", '["hard link", 5]'),
    "metadata": (
        *ANY,
        "[]",
        '{"other": []}',
        '{"duration": "x"}',
        '{"duration": [1]}',
        '{"duration": NaN}',
        '{"duration": ' + "9" * 400 + "}",
        '{"duration": 7, "created": 5}',
        '{"duration": 7, "streams": 5}',
        '{"duration": 7, "streams": [5]}',
        '{"duration": 7, "streams": [{}]}',
        '{"duration": 7, "streams": [{"codec_type": 5}]}',
        '{"duration": 7, "streams": [{"codec_type": "video", "width": "x"}]}',
        '{"duration": 7, "streams": [{"codec_type": "video", "tags": 5}]}',
    ),
    "lrf": (
        *ANY,
        "[]",
        "{}",
        '{"path": 5, "size": 5, "stamp": "[1, 2, 3, 4, 5, 6]"}',
        '{"path": "b.lrf", "size": "5", "stamp": "[1, 2, 3, 4, 5, 6]"}',
        '{"path": "b.lrf", "size": 5, "stamp": "null"}',
        '{"path": "b.lrf", "size": 5}',
    ),
}


# Readable, but no probe saves a result without a list of streams.
PARTIAL = ("{}", '{"duration": "2.0"}')
# The list itself can lack the video.
NO_VIDEO = (
    '{"duration": "2.0", "streams": []}',
    '{"duration": "2.0", "streams": [{"codec_type": "audio"}]}',
)
PROBE_FAILED = "probe failed or changed"


class DamagedStateTests(unittest.TestCase):
    setUp = test_versions.VersionTests.setUp
    terminal = test_versions.VersionTests.terminal
    report = test_versions.VersionTests.report
    scan = test_versions.VersionTests.scan
    item = test_versions.VersionTests.item
    tag = test_versions.VersionTests.tag
    add = test_versions.VersionTests.add
    decide = test_versions.VersionTests.decide
    tagged = test_versions.VersionTests.tagged
    labels = test_versions.VersionTests.labels
    sql = test_versions.VersionTests.sql
    held = test_versions.VersionTests.held

    def prepare(self):
        """List three clips. The second has a tag, a Keep and a probe result."""
        self.scan()
        self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
        self.tag("b.mp4")
        self.decide("b.mp4", "--keep")
        self.save()

    def read(self, name):
        return (self.home / name).read_bytes()

    def save(self):
        names = "catalog.sqlite", "review.sqlite", "label-record.sqlite"
        self.files = {self.home / n: self.read(n) for n in names if (self.home / n).exists()}

    def damage(self, column, value, table="clips"):
        """Damage one column of the second clip only."""
        # The saved state can be from before the first label. Then it has no record of labels.
        (self.home / "label-record.sqlite").unlink(missing_ok=True)
        for path, content in self.files.items():
            path.write_bytes(content)
        if table == "clips":
            sql = f"UPDATE clips SET {column}=? WHERE path='b.mp4'"
            self.sql(sql, value, name="catalog.sqlite")
        else:
            self.sql(f"UPDATE versions SET {column}=?", value)

    def each(self, check, *columns):
        """Damage one column after the other in every way, and check the result each time."""
        for column in columns or DAMAGED:
            for value in DAMAGED[column]:
                with self.subTest(column=column, value=repr(value)[:60]):
                    self.damage(column, value)
                    check(column)

    def clips(self, columns="path,stamp,protections,companions,lrf,failure"):
        return self.sql(f"SELECT {columns} FROM clips ORDER BY path", name="catalog.sqlite")

    def test_scan_repairs_the_clip_and_keeps_its_labels(self):
        self.prepare()
        before, uid = self.clips(), self.item("b.mp4")["id"]

        def check(column):
            report = self.scan()
            self.assertEqual((report["files"], report["complete"]), (3, True))
            self.assertEqual(self.clips(), before)
            self.labels(report)
            item = self.item("b.mp4")
            self.assertEqual((item["id"], item["data"]["choice"]), (uid, "keep"))
            self.assertEqual(self.tagged(), ["b.mp4"])

        self.each(check)

    def test_other_clips_keep_their_saved_result(self):
        self.prepare()
        good = json.dumps(META)

        def check(column):
            self.scan()
            # A scan without a probe cannot read the damaged result again, so it has none.
            changed = None if column in ("metadata", "stamp") else good
            self.assertEqual(self.clips("metadata"), [(good,), (changed,), (good,)])

        self.each(check)

    def test_every_kind_of_scan_goes_on(self):
        self.prepare()

        def force(column):
            self.assertEqual(self.scan("--force", "--details")["files"], 3)

        def leave(column):
            report = self.scan("--exclude", "b.mp4")
            self.assertEqual(report["files"], 2)
            # The clip leaves the list. The report must not say that it has no labels.
            self.assertEqual(report["unlisted"]["exclude"], {"clips": 1, "labeled": 1})

        self.each(force)
        self.each(leave)
        (self.root / "b.mp4").rename(self.root / "d.mp4")
        self.each(lambda column: self.assertEqual(self.scan()["files"], 3))

    def test_labels_of_a_changed_clip_are_reported(self):
        self.prepare()
        (self.root / "b.mp4").write_bytes(b"another recording")

        def check(column):
            self.labels(self.scan(), changed=1)
            self.assertEqual(self.tagged(), [])
            self.assertEqual(self.held(), {"b.mp4"})
            (left,) = self.report("history")["earlier"]
            self.assertEqual((left["path"], left["held"]), ("b.mp4", True))

        self.each(check)

    def test_labels_follow_a_clip_with_other_permissions(self):
        self.prepare()
        (self.root / "b.mp4").chmod(0o600)

        def check(column):
            self.labels(self.scan(), moved=1)
            self.assertEqual(self.tagged(), ["b.mp4"])

        self.each(check)

    def test_find_names_the_clip(self):
        self.prepare()

        def check(column):
            report = self.report("find", code=1)
            self.assertEqual([i["path"] for i in report["items"]], ["a.mp4", "b.mp4", "c.mp4"])
            self.assertEqual([i["complete"] for i in report["items"]], [True, False, True])
            self.assertIn(catalog.DAMAGED, report["items"][1]["protections"])
            (warning,) = report["warnings"]
            self.assertIn("damaged catalog entry: 'b.mp4'", warning)
            self.assertIn("Scan 'SHOOT' again", warning)
            # A search by label does not hide that it can miss the clip.
            report = self.report("find", "--tag", "sunset", code=1)
            self.assertEqual(report["warnings"], [warning])
            found = [] if column == "stamp" else ["b.mp4"]
            self.assertEqual([i["path"] for i in report["items"]], found)

        self.each(check)
        self.damage("stamp", "null")
        text = self.terminal("find", code=1)
        self.assertIn("scan incomplete", text)
        self.assertIn("damaged catalog entry", text)
        self.scan()
        self.assertNotIn("warnings", self.report("find"))

    def test_history_and_library_work(self):
        self.prepare()
        uid = self.item("b.mp4")["id"]

        def find():
            with closing(catalog.connect(self.home)) as db:
                page = library_web.Library(Session.recovery(db, self.home, "SHOOT"))
                return page.request({"action": "find"})

        def check(column):
            self.assertEqual(self.report("history", uid)["files"], 2)
            self.report("history", "--volume", "SHOOT")
            found = find()
            self.assertEqual([i["complete"] for i in found["items"]], [True, False, True])
            self.assertIn("'b.mp4'", found["warnings"][0])

        self.assertEqual(find()["warnings"], [])
        self.each(check)

    def test_labels_of_a_damaged_clip_cannot_change(self):
        self.prepare()

        def check(column):
            (_, item, _) = self.report("find", code=1)["items"]
            error = self.report("decide", item["id"], "--reject", code=2)["errors"][0]["error"]
            self.assertIn("Damaged catalog entry of 'b.mp4'", error)

        self.each(check)

    def collect(self):
        """Save two Keep clips with a passage in the collection "best"."""
        self.scan()
        self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
        for name in ("a.mp4", "b.mp4"):
            self.add(name, "--tag", "sunset", "--in", "1", "--out", "2")
            self.decide(name, "--keep")
        self.assertEqual(self.report("find", "--choice", "keep", "--save-as", "best")["files"], 2)
        self.save()
        return {column: ("null", "", "not json", DEEP) for column in DAMAGED}

    def named(self, report):
        (warning,) = report["warnings"]
        self.assertIn("1 clip has a damaged catalog entry: 'b.mp4'", warning)
        self.assertIn("leaves out such a clip", warning)
        self.assertIn("Scan 'SHOOT' again, then repeat this command", warning)
        self.assertEqual(report["status"], "partial")

    def test_export_of_a_collection_names_the_clip_that_it_lacks(self):
        values = self.collect()
        out = self.base / "out.json"
        for kind in ("export", "selects"), ("tags", "export"), ("decisions", "export"):
            command = (*kind, "--collection", "best", "--format", "json", "--output", out)
            self.assertNotIn("warnings", self.report(*command))
            self.assertIn("b.mp4", out.read_text())
            for column, value in ((c, v) for c in values for v in values[c]):
                with self.subTest(kind=kind, column=column, value=value[:60]):
                    out.unlink()
                    self.damage(column, value)
                    report = self.report(*command, code=1)
                    self.assertEqual(report["files"], 1)
                    self.named(report)
                    self.assertNotIn("b.mp4", out.read_text())
            out.unlink()
            text = self.terminal(*command, code=1)
            self.assertIn("1 row saved", text)
            self.assertIn("damaged catalog entry: 'b.mp4'", text)
            out.unlink()
            uid = self.report("find", code=1)["items"][1]["id"]
            error = self.report(*kind, "--clip", uid, "--output", out, code=2)["errors"][0]["error"]
            self.assertIn("Damaged catalog entry of 'b.mp4'", error)
            # Another clip that the user names is complete.
            uid = self.report("find", code=1)["items"][0]["id"]
            self.report(*kind, "--clip", uid, "--output", out)
            out.unlink()
            self.sql("UPDATE clips SET stamp='null'", name="catalog.sqlite")
            error = self.report(*command, code=2)["errors"][0]["error"]
            self.assertIn("3 clips have a damaged catalog entry", error)
            self.assertFalse(out.exists())
            self.damage("stamp", "null")
            self.scan()
            self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
            self.assertEqual(self.report(*command)["files"], 2)
            out.unlink()

    def test_edit_of_a_collection_names_the_clip_that_it_leaves_out(self):
        values = self.collect()
        edit = ("tag", "add", "--collection", "best", "--tag", "night")
        listed = self.base / "paths.txt"
        for column, value in ((c, v) for c in values for v in values[c]):
            with self.subTest(column=column, value=value[:60]):
                self.damage(column, value)
                preview = self.report(*edit, code=1)
                self.assertEqual((preview["files"], preview["applied"]), (1, False))
                self.named(preview)
                report = self.report(*edit, "--apply", code=1)
                self.assertEqual((report["files"], report["applied"]), (1, True))
                self.named(report)
                listed.write_text("a.mp4\nb.mp4\n")
                command = ("tag", "add", "--volume", "SHOOT", "--paths-from", listed, "--tag", "x")
                report = self.report(*command, "--apply", code=1)
                self.assertEqual((report["files"], report["applied"]), (0, False))
                (error,) = report["errors"]
                self.assertEqual((error["path"], error["error"]), ("b.mp4", catalog.DAMAGED))
                self.scan()
                night = self.report("find", "--tag", "night")["items"]
                self.assertEqual([i["path"] for i in night], ["a.mp4"])
                self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
                self.assertEqual(self.report(*edit, "--apply")["files"], 2)

    def test_choice_for_a_collection_names_the_clip_that_it_leaves_out(self):
        self.collect()
        self.damage("stamp", "null")
        command = ("decide", "--collection", "best", "--later")
        text = self.terminal(*command, code=1)
        self.assertIn("1 existing choice will be replaced: 1 keep", text)
        self.assertIn("damaged catalog entry: 'b.mp4'", text)
        for apply in (), ("--apply",):
            report = self.report(*command, "--only-undecided", *apply, code=1)
            self.assertEqual((report["files"], report["skipped_choices"]), (0, {"keep": 1}))
            self.named(report)
        report = self.report(*command, "--apply", code=1)
        self.assertEqual((report["files"], report["replaced_choices"]), (1, {"keep": 1}))
        self.named(report)

    def test_archive_of_a_collection_names_the_clip_that_it_lacks(self):
        values = self.collect()
        for number, column in enumerate(values):
            dest = self.base / f"archive {number}"
            dest.mkdir()
            command = ("archive", "--collection", "best", "--dest", dest)
            for value in values[column]:
                with self.subTest(column=column, value=value[:60]):
                    self.damage(column, value)
                    preview = self.report(*command, code=1)
                    self.assertEqual((preview["files"], preview["errors"]), (1, []))
                    self.named(preview)
            report = self.report(*command, "--apply", code=1)
            self.assertEqual((report["verified"], report["errors"]), (1, []))
            self.named(report)
            self.assertEqual([p.name for p in dest.rglob("*.mp4")], ["a.mp4"])
            self.scan()
            report = self.report(*command, "--apply", "--resume")
            self.assertEqual(report["verified"], 2)
            self.assertEqual({p.name for p in dest.rglob("*.mp4")}, {"a.mp4", "b.mp4"})
        self.sql("UPDATE clips SET stamp='null'", name="catalog.sqlite")
        error = self.report(*command, code=2)["errors"][0]["error"]
        self.assertIn("damaged catalog entry: 'a.mp4', 'b.mp4', 'c.mp4'", error)

    def test_suggestions_name_the_clip_that_they_lack(self):
        self.collect()
        suggest = ("suggest-tags", "--model", "gemma4:test", "--volume", "SHOOT", "--apply")
        with patch.object(suggestions, "single_infer") as infer:
            self.assertNotIn("warnings", self.report(*suggest))
            self.assertEqual([i["path"] for i in infer.call_args[0][4]], ["a.mp4", "b.mp4"])
            for path, name in (("a.mp4", "1"), ("b.mp4", "2")):
                sql = (
                    "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,'x','y',?)"
                )
                moments = [{"source": "original", "at": 1}]
                evidence = {"model": "m", "digest": "d", "prompt": "p", "moments": moments}
                self.sql(sql, name, self.item(path)["id"], json.dumps(evidence))
            self.save()
            self.damage("stamp", "null")
            self.named(self.report(*suggest, code=1))
            self.assertEqual([i["path"] for i in infer.call_args[0][4]], ["a.mp4"])
        report = self.report("suggestions", "list", code=1)
        self.named(report)
        self.assertEqual([row["path"] for row in report["proposals"]], ["a.mp4"])
        error = self.report("suggestions", "accept", "2", "--apply", code=2)["errors"][0]["error"]
        self.assertIn("damaged catalog entry: 'b.mp4'", error)
        # A suggestion that the user names is complete.
        self.assertNotIn("warnings", self.report("suggestions", "accept", "1", "--apply"))
        report = self.report("suggestions", "clear", "--volume", "SHOOT", "--apply", code=1)
        self.named(report)
        self.assertEqual(self.sql("SELECT id FROM suggestions"), [("2",)])

    def test_stamp_of_a_version_is_repaired(self):
        self.prepare()
        (self.root / "b.mp4").chmod(0o600)
        for value in DAMAGED["stamp"]:
            with self.subTest(value=repr(value)[:60]):
                self.damage("stamp", value, "versions")
                self.labels(self.scan(), moved=1)
                self.assertEqual(self.tagged(), ["b.mp4"])

    def test_sample_of_a_version_is_repaired(self):
        self.prepare()
        ((sample,),) = self.sql("SELECT sample FROM versions")
        uid = self.item("b.mp4")["id"]
        repairs = {
            "scan": lambda: self.scan("--profile", "light"),
            "tag": lambda: self.report("tag", "add", uid, "--tag", "night"),
        }
        for value in ANY:
            for name, repair in repairs.items():
                with (
                    self.subTest(value=repr(value)[:60], repair=name),
                    patch.object(media, "tool", return_value="version fd"),
                    patch.object(media, "probe", return_value=META),
                ):
                    self.damage("sample", value, "versions")
                    repair()
                    self.assertEqual(self.sql("SELECT sample FROM versions"), [(sample,)])
        # Without a scan in between, nothing shows that this is the same recording.
        (self.root / "b.mp4").chmod(0o600)
        for value in ANY:
            with self.subTest(value=repr(value)[:60]):
                self.damage("sample", value, "versions")
                self.labels(self.scan(), unchecked=1)
                self.assertEqual(self.held(), {"b.mp4"})

    def test_damaged_sample_does_not_get_to_a_new_version(self):
        self.prepare()
        ((good,),) = self.sql("SELECT sample FROM versions")
        self.root = self.root.rename(self.base / "moved")
        for value in (good, *ANY):
            with self.subTest(value=repr(value)[:60]):
                self.damage("sample", value, "versions")
                with patch.object(catalog, "coarse_stamp", return_value=True):
                    # The refusal says for how many clips nothing can show the same recording.
                    (error,) = self.scan(code=2)["errors"]
                self.assertEqual((error["labeled"], error["unchecked"]), (1, int(value != good)))
                self.labels(self.scan("--confirm-root"), moved=1)
                kept = good if value == good else None
                self.assertEqual(self.sql("SELECT sample FROM versions"), [(kept,)])

    def test_damaged_evidence_is_no_evidence(self):
        good = "[1, 9, 7, 50, 60, 1]"
        cases = [(stamp, "1:x") for stamp in DAMAGED["stamp"]]
        cases += [("[1, 9, 7, 50, 61, 1]", sample) for sample in ANY]
        for stamp, sample in cases:
            with (
                self.subTest(stamp=repr(stamp)[:60], sample=repr(sample)[:60]),
                patch.object(versions, "sample", return_value=sample),
            ):
                row = {"stamp": stamp, "sample": sample}
                self.assertEqual(versions.compare({}, "b", row, good, None), "unchecked")
        for stamp in DAMAGED["stamp"]:
            with self.subTest(stamp=repr(stamp)[:60]):
                self.assertEqual(catalog.same_files([("a", stamp), ("b", stamp)]), [])
                self.assertTrue(catalog.coarse_stamp(stamp))

    def test_failed_probe_stays_known(self):
        """An inventory scan keeps the protection of a clip whose last probe failed."""
        self.prepare()
        for value in DAMAGED["protections"]:
            for failure, key, expected in (
                ("broken", None, [PROBE_FAILED]),
                (None, "3:light", [PROBE_FAILED]),
                (None, None, []),
            ):
                with self.subTest(value=repr(value)[:60], failure=failure, key=key):
                    self.damage("protections", value)
                    sql = "UPDATE clips SET failure=?,probe_key=?,metadata=NULL WHERE path='b.mp4'"
                    self.sql(sql, failure, key, name="catalog.sqlite")
                    self.scan()
                    protections, saved = self.clips("protections,failure")[1]
                    self.assertEqual((json.loads(protections), saved), (expected, failure))

    def probes(self, failing=()):
        """Let ffprobe refuse the clips with this size, and accept all others."""

        def probe(file, *args, **kwargs):
            if os.fstat(file.fileno()).st_size in failing:
                raise media.UnsupportedMedia("Unreadable or unsupported video")
            return META

        tool = patch.object(media, "tool", return_value="version fd")
        return tool, patch.object(media, "probe", side_effect=probe)

    def every_protection(self):
        """List a clip for each reason to protect it that needs no second mount of a folder."""
        for number, name in enumerate(
            ("marker.mp4", "marker.keep", "record.mp4", "record.mp4.part", "span.mts", "raw.braw")
            + ("link.mp4", "two.mp4", "two.mov", "two.lrf", "broken.mp4", "side.mp4", "side.xmp")
        ):
            (self.root / name).write_bytes(b"x" * (number + 1))
        os.link(self.root / "link.mp4", self.root / "other link.mp4")
        (self.root / "empty.mp4").touch()
        size = (self.root / "broken.mp4").stat().st_size
        tool, probe = self.probes({size})
        with tool, probe:
            report = self.scan("--profile", "light", code=1)
        self.assertEqual(
            {reason for reasons in report["protected"].values() for reason in reasons},
            {
                *("companion", "hold marker", "possible active recording", "camera original"),
                *("camera structure or possible span", "hard link", "ambiguous LRF", "empty"),
                PROBE_FAILED,
            },
        )
        self.assertEqual(report["protected"]["broken.mp4"], [PROBE_FAILED])
        self.save()
        return report

    def test_repair_keeps_every_protection(self):
        found = self.every_protection()
        before = self.clips("path,stamp,protections,companions,lrf,failure")

        def damage(columns, value):
            for path, content in self.files.items():
                path.write_bytes(content)
            for column in columns:
                self.sql(f"UPDATE clips SET {column}=?", value, name="catalog.sqlite")

        cases = [((column,), value) for column in DAMAGED for value in DAMAGED[column]]
        cases += [(tuple(DAMAGED), value) for value in ANY]
        for columns, value in cases:
            # Without ffprobe, a light scan measures as little as an inventory scan.
            for args in ((), ("--force",), ("--profile", "light")):
                with (
                    self.subTest(columns=columns, value=repr(value)[:60], args=args),
                    patch.object(media, "tool", return_value=""),
                ):
                    damage(columns, value)
                    report = self.scan(*args, code=int("light" in args))
                    self.assertEqual(
                        self.clips("path,stamp,protections,companions,lrf,failure"), before
                    )
                    for key in ("protected", "recording_issues"):
                        self.assertEqual(report[key], found[key])

    def test_probe_of_a_repaired_clip_decides_again(self):
        self.every_protection()
        size = (self.root / "broken.mp4").stat().st_size
        for column in ("stamp", "protections", "metadata"):
            for failing in ({size}, ()):
                with self.subTest(column=column, failing=bool(failing)):
                    for path, content in self.files.items():
                        path.write_bytes(content)
                    self.sql(f"UPDATE clips SET {column}='null'", name="catalog.sqlite")
                    tool, probe = self.probes(failing)
                    with tool, probe:
                        # A new version of ffprobe also repeats the failed probe.
                        tool.kwargs["return_value"] = "other fd"
                        report = self.scan("--profile", "light", "--force", code=int(bool(failing)))
                    self.assertEqual("broken.mp4" in report["protected"], bool(failing))
                    self.assertEqual("broken.mp4" in report["recording_issues"], bool(failing))

    def test_saved_failure_is_not_probed_again(self):
        """A failed probe has no streams either, but it is a finished one."""
        found = self.every_protection()
        size = (self.root / "broken.mp4").stat().st_size
        tool, probe = self.probes({size})
        with tool, probe as called, patch.object(catalog, "coarse_stamp", return_value=False):
            for _ in range(2):
                report = self.scan("--profile", "light", code=1)
                self.assertEqual(report["protected"], found["protected"])
                self.assertEqual(report["recording_issues"], found["recording_issues"])
            called.reset_mock()
            self.scan("--profile", "light", code=1)
            called.assert_not_called()

    def test_changed_size_ends_an_old_failure(self):
        """A file with another size is another recording, also if its stamp is damaged."""
        self.every_protection()
        for content in (b"another recording", b""):
            for value in (None, *DAMAGED["stamp"]):
                with self.subTest(size=len(content), value=repr(value)[:60]):
                    for path, saved in self.files.items():
                        path.write_bytes(saved)
                    (self.root / "broken.mp4").write_bytes(content)
                    if value is not None:
                        sql = "UPDATE clips SET stamp=? WHERE path='broken.mp4'"
                        self.sql(sql, value, name="catalog.sqlite")
                    report = self.scan()
                    # Nobody has checked the new recording, and the earlier one was not readable.
                    self.assertEqual(
                        report["protected"]["broken.mp4"], [PROBE_FAILED] if content else ["empty"]
                    )
                    self.assertEqual(
                        report["recording_issues"]["broken.mp4"],
                        failures.NOT_CHECKED if content else "Empty",
                    )

    def test_unreadable_clip_stays_out_of_a_plan_after_the_repair(self):
        plan = self.base / "plan.json"
        order = ("plan", "--volume", "SHOOT", "--out", plan)
        for copies in (1, 2):
            for name in "abc":
                content = b"x" * 1000 if name < "abc"[copies] else name.encode() * 900
                (self.root / f"{name}.mp4").write_bytes(content)
            self.scan()
            self.decide("a.mp4", "--reject", *(["--acknowledge-unique"] if copies == 1 else []))
            tool, probe = self.probes({1000})
            with tool, probe:
                self.scan("--profile", "light", code=1)
            for column in ("stamp", "protections"):
                with self.subTest(copies=copies, column=column):
                    sql = f"UPDATE clips SET {column}='null' WHERE path='a.mp4'"
                    self.sql(sql, name="catalog.sqlite")
                    error = self.report(*order, code=2)["errors"][0]["error"]
                    self.assertIn("Damaged catalog entry of 'a.mp4'", error)
                    self.assertEqual(self.scan()["protected"]["a.mp4"], [PROBE_FAILED])
                    error = self.report(*order, code=2)["errors"][0]["error"]
                    self.assertIn(f"'a.mp4' · protected: {PROBE_FAILED}", error)
                    self.assertFalse(plan.exists())
            self.decide("a.mp4", "--undecided")
            # Only a scan that reads the clip ends its protection for the next round.
            tool, probe = self.probes()
            with tool, probe:
                self.assertEqual(self.scan("--profile", "light", "--force")["protected"], {})

    def test_entry_of_a_new_scan_is_never_damaged(self):
        """File systems with 64-bit times can go far beyond the year 2554."""
        largest = {
            "st_dev": 2**64 - 1,
            "st_ino": 2**64 - 1,
            "st_size": 2**63 - 1,
            "st_nlink": 2**64 - 1,
        }
        for seconds in (2**34, 2**63 - 1, -(2**63)):
            time = seconds * 10**9 + 999_999_999
            info = SimpleNamespace(**largest, st_mtime_ns=time, st_ctime_ns=time)
            with self.subTest(seconds=seconds):
                state = catalog.saved_stamp(catalog.stamp(info))
                self.assertEqual(state[:3] + state[5:], list(largest.values()))
                self.assertEqual(state[3:5], [time, time])

    @unittest.skipUnless(Path("/dev/shm").is_dir(), "Requires a Linux memory drive")
    def test_file_with_a_date_after_2554(self):
        folder = tempfile.TemporaryDirectory(dir="/dev/shm")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for name in ("a.mp4", "b.mp4"):
            (self.root / name).write_bytes(b"0123456789")
        os.utime(self.root / "b.mp4", (2**35, 2**35))
        self.assertGreater((self.root / "b.mp4").stat().st_mtime_ns, 2**64)
        for _ in range(2):
            self.scan()
            self.assertNotIn("warnings", self.report("find"))
        self.decide("b.mp4", "--reject")
        # The memory drive of a container is too small for the reserve of a plan.
        with patch.object(quarantine, "available", return_value=1 << 40):
            self.report("plan", "--volume", "SHOOT", "--out", self.base / "plan.json")

    def test_light_scan_repeats_a_result_without_streams(self):
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value=META) as probe,
        ):
            self.scan("--profile", "light")
            self.files = {self.home / "catalog.sqlite": self.read("catalog.sqlite")}
            for value in PARTIAL:
                with self.subTest(value=value):
                    self.damage("metadata", value)
                    self.assertNotIn("warnings", self.report("find"))
                    # An inventory scan reads no video, so it keeps what is there.
                    self.scan()
                    self.assertEqual(self.clips("metadata")[1], (value,))
                    probe.reset_mock()
                    self.scan("--profile", "light")
                    self.assertEqual(probe.call_count, 1)
                    self.assertEqual(self.clips("metadata")[1], (json.dumps(META),))
                    self.scan("--profile", "light")
                    self.assertEqual(probe.call_count, 1)

    def test_light_scan_reads_only_the_damaged_clip_again(self):
        columns = "path,stamp,protections,companions,probe_key,metadata,lrf,failure"
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value={**META, "created": None}) as probe,
        ):
            self.scan("--profile", "light")
            self.assertEqual(probe.call_count, 3)
            before = self.clips(columns)
            self.files = {self.home / "catalog.sqlite": self.read("catalog.sqlite")}

            def check(column):
                probe.reset_mock()
                self.scan("--profile", "light")
                again = column in ("metadata", "stamp", "missing result")
                self.assertEqual(probe.call_count, int(again))
                self.assertEqual(self.clips(columns), before)

            self.each(check)
            self.damage("metadata", None)
            check("missing result")

    def test_damaged_entry_counts_as_protected(self):
        clip = {"protections": "[]", "companions": "[]", "failure": None}
        self.assertEqual(protection(clip), [])
        for column in ("protections", "companions"):
            for value in DAMAGED[column]:
                with self.subTest(column=column, value=repr(value)[:60]):
                    self.assertEqual(protection({**clip, column: value}), [catalog.DAMAGED])
        self.assertIsNone(saved_preview("V", None))
        for value in DAMAGED["lrf"]:
            with self.subTest(lrf=repr(value)[:60]), self.assertRaisesRegex(Stale, "^Volume 'V' "):
                saved_preview("V", value)

    def equal_clips(self):
        for name in "abc":
            (self.root / f"{name}.mp4").write_bytes(b"0123456789" * 100)
        self.scan()

    def test_plan_refuses_the_clip_and_allows_the_others(self):
        self.equal_clips()
        plan = self.base / "plan.json"

        def refusal(code, *args):
            plan.unlink(missing_ok=True)
            report = self.report("plan", "--volume", "SHOOT", "--out", plan, *args, code=code)
            self.assertEqual(plan.exists(), not code)
            return report["errors"][0]["error"] if code else None

        def rejected(column):
            self.assertRegex(refusal(2), "[Dd]amaged catalog entry")
            self.assertRegex(refusal(2, "--clip", "b.mp4"), "[Dd]amaged catalog entry")
            self.scan()
            refusal(0)

        def unknown(column):
            self.assertIn("Volume 'SHOOT' has a damaged catalog entry", refusal(2))

        self.decide("b.mp4", "--reject")
        self.save()
        self.each(rejected)
        self.scan()
        self.decide("b.mp4", "--undecided")
        self.decide("c.mp4", "--reject")
        self.save()
        self.each(lambda column: refusal(0), "companions", "protections", "metadata")
        # The other clip can be the same file, so its state must be known.
        self.each(unknown, "stamp")
        for value in ("", "null", "not json", DEEP, '{"path": "b.lrf", "stamp": "null"}'):
            self.damage("lrf", value)
            unknown("lrf")

    def test_other_reports_go_on(self):
        self.equal_clips()
        self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
        self.save()
        options = ["web", "--workspace", "--volume", "SHOOT", "--work-dir", str(self.home)]
        options = parser().parse_args(options)
        queue = ("review", "--list", "--volume", "SHOOT", "--evidence", "exact")

        def check(column):
            # The report opens a clip with a damaged stamp, and names it as changed.
            code = int(column == "stamp")
            report = self.report("duplicates", "--volume", "SHOOT", code=code)
            (group,) = report["groups"]
            equal = {"a.mp4", "c.mp4"}
            # Damage of the other columns says nothing about the content.
            if column in ("companions", "metadata", "lrf"):
                equal.add("b.mp4")
            self.assertEqual({group["keeper"], *group["copies"]}, equal)
            rows = self.report(*queue, code=code)["queue"]
            self.assertEqual(len(rows), 1)
            self.assertNotEqual(rows[0]["clip"]["path"], "b.mp4")
            with closing(catalog.connect(self.home)) as db, library.connect(self.home) as review:
                self.assertEqual(Workspace(db, self.home, options).summary["files"], 3)
                for item in library.records(db, review, {"volume": "SHOOT"}):
                    inspection.card(db, item, "token")
                self.assertIsNone(batch.stamp(self.home, "SHOOT"))

        self.assertIsNotNone(batch.stamp(self.home, "SHOOT"))
        self.each(check)

    def test_workspace_size_uses_the_file_stamp_if_the_catalog_size_is_damaged(self):
        self.scan()
        options = parser().parse_args(["web", "--workspace", "--volume", "SHOOT"])
        size = sum(path.stat().st_size for path in self.root.iterdir())
        for damaged in ("bad size", -1):
            with self.subTest(damaged=damaged):
                self.sql(
                    "UPDATE clips SET size=? WHERE path='b.mp4'", damaged, name="catalog.sqlite"
                )
                with closing(catalog.connect(self.home)) as db:
                    self.assertEqual(Workspace(db, self.home, options).summary["bytes"], size)
        self.sql("UPDATE clips SET stamp='null' WHERE path='b.mp4'", name="catalog.sqlite")
        with closing(catalog.connect(self.home)) as db:
            self.assertIsNone(Workspace(db, self.home, options).summary["bytes"])

    @unittest.skipUnless(find_spec("numpy"), "Requires the quality extra")
    def test_visual_reports_go_on(self):
        from pyvidsort import quality, visual

        self.equal_clips()
        self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
        self.save()
        reads = {
            "similar": lambda db: visual.collect_features(
                db,
                "SHOOT",
                Budget(self.home),
                samples=1,
                extractor=None,
                namespace="",
                version_prefix="",
            )[1],
            "quality": lambda db: quality.quality(db, "SHOOT", Budget(self.home)),
        }

        def check(column):
            for name, read in reads.items():
                with (
                    self.subTest(report=name),
                    closing(catalog.connect(self.home)) as db,
                    patch.object(media, "tool", return_value="version fd"),
                    patch.object(media, "open_checked", side_effect=OSError("not read")),
                ):
                    report = read(db)
                    skipped = {"b.mp4"} if column == "metadata" else set()
                    failed = {error["path"] for error in report["errors"]}
                    self.assertEqual(set(report["skipped"]), skipped)
                    self.assertEqual(failed, {"a.mp4", "b.mp4", "c.mp4"} - skipped)
                    if column == "metadata":
                        self.assertIn("scan --profile light", report["warnings"][0])

        self.each(check)
        for value in PARTIAL + NO_VIDEO:
            with self.subTest(value=value):
                self.damage("metadata", value)
                check("metadata" if value in PARTIAL else "")

    @unittest.skipUnless(find_spec("numpy"), "Requires the quality extra")
    def test_edit_of_a_possible_hard_link_frees_nothing(self):
        from pyvidsort import quality, segments, visual

        self.equal_clips()
        self.sql("UPDATE clips SET metadata=?", json.dumps(META), name="catalog.sqlite")
        self.save()
        size = (self.root / "b.mp4").stat().st_size
        found = {"frames": [], "source": "original", "fallback": None}

        def summarize(windows, duration, size):
            keys = ("potential_seconds", "review_count", "sampled_seconds")
            return {"potential_bytes": size, "segments": [], **dict.fromkeys(keys, 0)}

        for value in ("[]", '["camera original"]', '["hard link"]', *DAMAGED["protections"]):
            with (
                self.subTest(value=repr(value)[:60]),
                patch.object(media, "tool", return_value="version fd"),
                patch.object(visual, "features", return_value=(found, False)),
                patch.object(segments, "summarize", side_effect=summarize),
            ):
                self.damage("protections", value)
                with closing(catalog.connect(self.home)) as db:
                    report = quality.quality(db, "SHOOT", Budget(self.home), timeline=True)
                sizes = {clip["path"]: clip["potential_bytes"] for clip in report["clips"]}
                known = value in ("[]", '["camera original"]')
                self.assertEqual(
                    sizes, {"a.mp4": size, "b.mp4": size if known else 0, "c.mp4": size}
                )
        self.damage("protections", "[]")
        for value in NO_VIDEO:
            with (
                self.subTest(value=value),
                patch.object(media, "tool", return_value="version fd"),
                patch.object(visual, "features", return_value=(found, False)),
                patch.object(segments, "summarize", side_effect=summarize),
            ):
                self.damage("metadata", value)
                with closing(catalog.connect(self.home)) as db:
                    report = quality.quality(db, "SHOOT", Budget(self.home), timeline=True)
                self.assertEqual((report["errors"], len(report["clips"])), ([], 3))

    def test_only_a_readable_copy_allows_a_reject(self):
        self.equal_clips()
        (self.root / "c.mp4").unlink()
        self.scan()
        uid = self.item("a.mp4")["id"]
        reject = ("decide", uid, "--reject")
        self.save()

        def refused(column):
            for args in ((), ("--acknowledge-unique",)):
                error = self.report(*reject, *args, code=2)["errors"][0]["error"]
                if column == "stamp":
                    self.assertEqual(error, "File changed since inventory")
                else:
                    self.assertIn("Keep an exact survivor. ", error)
                    self.assertIn("Damaged catalog entry of 'b.mp4'", error)

        # The copy can be rejected too, or be a hard link. Only its own entry tells.
        self.each(refused, "protections", "stamp")
        for column in ("companions", "metadata", "lrf"):
            self.damage(column, "null")
            self.report(*reject)
        self.damage("protections", "[]")
        self.report(*reject)
        self.damage("protections", "[]")
        self.decide("b.mp4", "--reject")
        self.save()
        self.each(refused, "protections", "stamp")
        self.damage("protections", "[]")
        error = self.report(*reject, "--acknowledge-unique", code=2)["errors"][0]["error"]
        self.assertIn("Keep an exact survivor", error)

    def test_reject_with_another_copy_or_without_any(self):
        self.equal_clips()
        uid = self.item("a.mp4")["id"]
        self.save()
        # A third clip is an exact copy with a readable entry.
        self.each(lambda column: self.report("decide", uid, "--reject"), "protections")
        self.damage("protections", "[]")
        # The damaged clip has the same size, but another content.
        for name in "bc":
            (self.root / f"{name}.mp4").write_bytes(name.encode() * 1000)
        self.scan()
        self.save()
        for value in DAMAGED["protections"]:
            with self.subTest(value=repr(value)[:60]):
                self.damage("protections", value)
                self.report("decide", uid, "--reject", code=2)
                self.report("decide", uid, "--reject", "--acknowledge-unique")

    def test_hold_with_a_damaged_state_blocks_its_path(self):
        self.prepare()
        states = dict(self.clips("path,stamp"))
        for value in DAMAGED["stamp"]:
            with self.subTest(value=repr(value)[:60]):
                self.damage("stamp", value, "versions")
                with closing(catalog.connect(self.home)) as db:
                    guards = CleanupGuards(Session.recovery(db, self.home, "SHOOT"))
                    guards.refresh()
                    root = dict(db.execute("SELECT * FROM roots").fetchone())
                    self.assertTrue(guards.held_there(root, "b.mp4", states["b.mp4"]))
                    # Another place of the drive gives another ID, so only the state can match.
                    moved = {**root, "path": "/elsewhere"}
                    with self.assertRaisesRegex(Stale, "hold on 'b.mp4' is damaged.*Scan volume"):
                        guards.held_there(moved, "b.mp4", states["b.mp4"])
                    self.assertFalse(guards.held_there(moved, "a.mp4", states["a.mp4"]))
                    # Plan and purge ask for a file with the same name in another folder.
                    other = [7, 7, 7, 7, 7, 1]
                    for purge in (False, True):
                        with self.assertRaisesRegex(Stale, "hold on 'b.mp4' is damaged"):
                            guards.held_as(root, [("day/b.mp4", other)], purge)
                    # The ID of the hold names the clip in the list, so no other name stops.
                    self.assertEqual(guards.held_as(root, [("day/x.mp4", other)], True), set())

    def test_damaged_labels_do_not_stop_a_scan(self):
        self.prepare()
        (self.root / "b.mp4").chmod(0o600)
        for value in ANY:
            with self.subTest(value=repr(value)[:60]):
                for path, content in self.files.items():
                    path.write_bytes(content)
                self.sql("UPDATE library SET data=?", value)
                report = self.scan(code=1)
                self.assertEqual((report["files"], set(report["labels"].values())), (3, {0}))
                self.assertIn("damaged labels: ", report["warnings"][0])
                self.assertIn("'b.mp4'", report["warnings"][0])
                self.assertIn("review.sqlite from your backup", report["warnings"][0])

    def test_damaged_catalog_file_stays_an_error(self):
        self.prepare()
        (self.home / "catalog.sqlite").write_bytes(b"damaged" * 10_000)
        for args in (("find",), ("history", "--volume", "SHOOT")):
            self.assertIn("not a database", self.report(*args, code=2)["errors"][0]["error"])
        self.assertIn("not a database", self.scan(code=2)["errors"][0]["error"])


class DamagedPreviewTests(test_plans.ReviewFixture):
    """A plan compares the LRF preview of a clip with the reviewed one and with other volumes."""

    invoke = test_plans.PlanTests.invoke

    def setUp(self):
        super().setUp()
        self.file = self.home / "plan.json"
        self.plan = ("plan", "--volume", "Test", "--out", self.file)
        ((self.saved,),) = self.db.execute("SELECT lrf FROM clips WHERE lrf NOT NULL").fetchall()

    def change(self, value):
        self.file.unlink(missing_ok=True)
        with self.db:
            sql = "UPDATE clips SET lrf=? WHERE path=?"
            self.db.execute(sql, (value, self.target.name))

    def test_review_page_shows_a_clip_without_a_known_video_stream(self):
        for value in NO_VIDEO:
            with self.subTest(value=value):
                with self.db:
                    self.db.execute("UPDATE clips SET metadata=?", (value,))
                (item,) = Session(self.db, self.home, self.result).snapshot()["items"]
                self.assertIsNone(item["cards"][0]["codec"])

    def test_marked_clip_needs_the_reviewed_preview(self):
        self.session.mark({**self.body, "choice": "trim", "trim": [1.5, 3]})
        self.invoke(*self.plan)
        lrf = json.loads(self.saved)
        changed = [
            json.dumps({**lrf, "path": "other.LRF"}),
            json.dumps({**lrf, "stamp": "[1, 2, 3, 4, 5, 1]"}),
            None,
        ]
        for value in (*changed, *DAMAGED["lrf"]):
            with self.subTest(value=repr(value)[:60]):
                self.change(value)
                error = self.invoke(*self.plan, code=2)["errors"][0]["error"]
                self.assertRegex(
                    error,
                    "^Reviewed source, LRF or reference changed"
                    if value in changed
                    else "^Volume 'Test' has a damaged catalog entry",
                )
                self.assertFalse(self.file.exists())
        self.change(self.saved)
        self.invoke(*self.plan)

    def test_preview_of_a_rejected_clip_is_compared_with_other_volumes(self):
        uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == self.target.name)
        self.invoke("decide", uid, "--reject", "--acknowledge-unique")
        with patch.object(CleanupGuards, "check", autospec=True) as check:
            self.invoke(*self.plan)
        (call,) = [call for call in check.call_args_list if call[0][1] == self.target.name]
        self.assertEqual(call[1]["lrf"], json.loads(self.saved))
        for value in DAMAGED["lrf"]:
            with self.subTest(value=repr(value)[:60]):
                self.change(value)
                self.assertIn(
                    "amaged catalog entry", self.invoke(*self.plan, code=2)["errors"][0]["error"]
                )
                self.assertFalse(self.file.exists())


if __name__ == "__main__":
    unittest.main()
