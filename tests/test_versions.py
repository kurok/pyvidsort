"""Labels follow the same recording to a new clip ID, and never another recording."""

import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, library, versions
from pyvidsort.cli import main

NOTHING = {"moved": 0, "rejects": 0, "changed": 0, "unchecked": 0, "replaced": 0}


# How a user sets and clears each kind of label.
ACTIONS = {
    "choice": (("decide", "--keep"), ("decide", "--undecided")),
    "favorite": (("tag", "add", "--favorite"), ("tag", "add", "--no-favorite")),
    "project_hold": (("tag", "add", "--project-hold"), ("tag", "add", "--no-project-hold")),
    "range_hold": (("tag", "add", "--in", "1", "--out", "2"), ("tag", "release", "--apply")),
    "keywords": (("tag", "add", "--tag", "sunset"), None),
}


class VersionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "work"
        self.root = self.base / "SHOOT"
        self.root.mkdir()
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            (self.root / name).write_bytes(name.encode() * 100_000)

    def terminal(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue() if "--json" in args else out.getvalue() + err.getvalue()

    def report(self, *args, code=0):
        return json.loads(self.terminal(*args, "--json", code=code))

    def scan(self, *args, code=0):
        return self.report("scan", self.root, "--volume", "SHOOT", *args, code=code)

    def unread(self, *args):
        """Scan while the drive has a read error, so nobody can check an earlier version."""
        with patch.object(versions, "compare", side_effect=OSError("cannot read")):
            return self.scan(*args)

    def item(self, path):
        return self.report("find", "--path", path, "--include-offline")["items"][0]

    def tag(self, path, *args):
        self.report("tag", "add", self.item(path)["id"], "--tag", "sunset", *args)

    def decide(self, path, *args):
        self.report("decide", self.item(path)["id"], *args)

    def add(self, path, *args):
        # Python 3.9 accepts the ID only before the options.
        self.report("tag", "add", self.item(path)["id"], *args)

    def release(self, path):
        self.report("tag", "release", self.item(path)["id"], "--apply")

    def spans(self, path):
        return sorted((r["start"], r["end"]) for r in self.item(path)["data"]["ranges"])

    def earlier(self, field):
        """List one field of the labels that stay with an earlier version."""
        rows = self.report("history", "--volume", "SHOOT")["earlier"]
        return [(row["path"], row["data"][field]) for row in rows]

    def by_main(self):
        """Make the saved labels look like those of an earlier pyvidsort."""
        self.sql("DELETE FROM versions")
        self.sql("UPDATE changes SET origin='manual' WHERE origin=?", library.DECISION)

    def tagged(self):
        found = self.report("find", "--tag", "sunset", "--include-offline")["items"]
        return [item["path"] for item in found]

    def labels(self, report, **counts):
        self.assertEqual(report["labels"], {**NOTHING, **counts})

    def sql(self, statement, *values, name="review.sqlite"):
        with closing(sqlite3.connect(self.home / name)) as db, db:
            return db.execute(statement, values).fetchall()

    def held(self):
        return library.held_paths(self.home, "SHOOT")

    def other_number(self):
        """Rewrite the work directory as if the drive had another device number until now."""

        def key(device, path, stamp):
            return library.clip_id({**root, "device": device}, path, json.dumps([device, *stamp]))

        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.row_factory = sqlite3.Row
            (root,) = map(dict, db.execute("SELECT * FROM roots"))
            here, there = root["device"], root["device"] + 1
            swaps = []
            for path, stamp in db.execute("SELECT path,stamp FROM clips").fetchall():
                stamp = json.loads(stamp)[1:]
                db.execute(
                    "UPDATE clips SET stamp=? WHERE path=?", (json.dumps([there, *stamp]), path)
                )
                ids = key(here, path, stamp), key(there, path, stamp)
                swaps += [(ids[0], "swap", here), (ids[1], ids[0], here), ("swap", ids[1], there)]
            db.execute("UPDATE roots SET device=?", (there,))
        for old, new, device in swaps:
            for table in ("library", "changes", "labels", "versions"):
                self.sql(f"UPDATE {table} SET id=? WHERE id=?", new, old)
            for (stamp,) in self.sql(
                "SELECT stamp FROM versions WHERE id=? AND stamp NOT NULL", new
            ):
                stamp = json.dumps([device, *json.loads(stamp)[1:]])
                self.sql("UPDATE versions SET stamp=? WHERE id=?", stamp, new)

    def replace(self, path, content):
        """Write another recording into the same file and give it the earlier time."""
        target = self.root / path
        before = target.stat()
        self.assertEqual(len(content), before.st_size)
        target.write_bytes(content)
        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = target.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_permission_and_attribute_keep_the_labels(self):
        self.scan()
        self.tag("a.mp4", "--rating", "5", "--notes", "calm sea")
        self.tag("b.mp4")
        self.tag("c.mp4")
        old = self.item("a.mp4")
        (self.root / "a.mp4").chmod(0o600)
        if sys.platform == "darwin":
            subprocess.run(["xattr", "-w", "user.test", "1", self.root / "b.mp4"], check=True)
        else:
            (self.root / "b.mp4").chmod(0o600)
        self.labels(self.scan(), moved=2)
        self.assertEqual(self.tagged(), ["a.mp4", "b.mp4", "c.mp4"])
        new = self.item("a.mp4")
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(new["data"], old["data"])
        self.labels(self.scan())
        (self.root / "a.mp4").chmod(0o644)
        text = self.terminal("scan", self.root, "--volume", "SHOOT")
        self.assertIn("Labels and choices of 1 clip moved to a new clip ID", text)

    def test_other_recording_at_the_same_path_gets_nothing(self):
        self.scan()
        self.tag("a.mp4")
        self.decide("a.mp4", "--keep")
        self.tag("b.mp4")
        self.tag("c.mp4")
        old = self.item("a.mp4")["id"]
        self.replace("a.mp4", b"x" * 500_000)
        # Another size, and a new file with the same content, size and time.
        (self.root / "b.mp4").write_bytes(b"short")
        info = (self.root / "c.mp4").stat()
        shutil.copy2(self.root / "c.mp4", self.base / "copy")
        (self.base / "copy").replace(self.root / "c.mp4")
        os.utime(self.root / "c.mp4", ns=(info.st_atime_ns, info.st_mtime_ns))
        report = self.scan()
        self.labels(report, changed=3)
        self.assertEqual(self.tagged(), [])
        self.assertEqual(self.item("a.mp4")["data"], library.EMPTY)
        # The hold of the earlier file still blocks this path.
        self.assertEqual(self.held(), {"a.mp4"})
        error = self.report("decide", self.item("a.mp4")["id"], "--reject", code=2)
        self.assertIn("protects this path", error["errors"][0]["error"])
        self.labels(self.scan())
        listed = {row["path"]: row for row in self.report("history")["earlier"]}
        self.assertEqual(set(listed), {"a.mp4", "b.mp4", "c.mp4"})
        self.assertEqual(listed["a.mp4"]["id"], old)
        self.assertEqual(listed["a.mp4"]["data"]["keywords"], ["sunset"])
        self.assertEqual([listed[p]["held"] for p in sorted(listed)], [True, False, False])

    def test_change_in_every_part_of_the_sample_is_noticed(self):
        original = (self.root / "a.mp4").read_bytes()
        self.scan()
        self.tag("a.mp4")
        step = (len(original) - versions.PART) // 3
        for offset in (0, step, 2 * step, len(original) - 1):
            with self.subTest(offset=offset):
                changed = bytearray(original)
                changed[offset] ^= 1
                self.replace("a.mp4", bytes(changed))
                self.labels(self.scan(), **({} if offset else {"changed": 1}))
                self.assertEqual(self.tagged(), [])
        # The labels wait for the recording they belong to.
        self.replace("a.mp4", original)
        self.labels(self.scan(), moved=1)
        self.assertEqual(self.tagged(), ["a.mp4"])

    def test_changed_device_number_keeps_labels_choices_and_holds(self):
        self.scan()
        self.tag("a.mp4", "--rating", "4", "--favorite")
        self.decide("b.mp4", "--keep", "--reason", "best take")
        self.decide("c.mp4", "--reject", "--acknowledge-unique")
        self.other_number()
        before = {p: self.item(p) for p in ("a.mp4", "b.mp4", "c.mp4")}
        (error,) = self.scan(code=2)["errors"]
        self.assertEqual((error["cause"], error["labeled"], error["unchecked"]), ("moved", 3, 0))
        for words in ("every clip a new ID", "choices of 3 clips move", "Reject can need"):
            self.assertIn(words, error["error"])
        self.assertEqual(self.tagged(), ["a.mp4"])
        report = self.scan("--confirm-root")
        self.labels(report, moved=3)
        self.assertEqual(report["rejects_to_review"], [])
        for path, item in before.items():
            with self.subTest(path=path):
                self.assertNotEqual(self.item(path)["id"], item["id"])
                self.assertEqual(self.item(path)["data"], item["data"])
        self.assertEqual(self.held(), {"a.mp4", "b.mp4"})
        self.assertEqual(self.report("history")["earlier"], [])
        # The emptied versions are no newer changes. The Reject stays.
        self.labels(self.scan())
        for path, item in before.items():
            self.assertEqual(self.item(path)["data"], item["data"])

    def test_hold_moves_with_the_clip_and_can_be_released(self):
        self.scan()
        self.decide("a.mp4", "--keep")
        (self.root / "a.mp4").chmod(0o600)
        self.scan()
        self.assertEqual(self.held(), {"a.mp4"})
        self.decide("a.mp4", "--undecided")
        self.assertEqual(self.held(), set())
        self.decide("a.mp4", "--reject", "--acknowledge-unique")

    def test_reject_does_not_move_when_the_file_changed(self):
        self.scan()
        self.tag("a.mp4")
        for name in ("a.mp4", "b.mp4"):
            self.decide(name, "--reject", "--acknowledge-unique", "--reason", "shaky")
        for name in ("a.mp4", "b.mp4"):
            (self.root / name).chmod(0o600)
        report = self.scan()
        self.labels(report, moved=2, rejects=2)
        self.assertEqual(report["rejects_to_review"], ["a.mp4", "b.mp4"])
        for name in ("a.mp4", "b.mp4"):
            data = self.item(name)["data"]
            self.assertEqual((data["choice"], data["reason"]), ("undecided", "shaky"))
        self.assertEqual(self.tagged(), ["a.mp4"])
        self.labels(self.scan())
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        (self.root / "a.mp4").chmod(0o644)
        text = self.terminal("scan", self.root, "--volume", "SHOOT")
        self.assertIn("1 clip had a Reject that did not move", text)
        self.assertIn("'a.mp4'", text)

    def test_coarse_clock_needs_the_content(self):
        """FAT32 and exFAT can give another recording the same number, size and times."""
        self.scan()
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            self.tag(name)
        self.decide("c.mp4", "--reject", "--acknowledge-unique")
        self.sql(
            "UPDATE versions SET sample='1:other' WHERE stamp LIKE ?",
            f"%, {(self.root / 'b.mp4').stat().st_ino}, %",
        )
        self.other_number()
        with patch.object(catalog, "coarse_stamp", return_value=True):
            report = self.scan("--confirm-root")
        self.labels(report, moved=2, rejects=1, changed=1)
        self.assertEqual(self.tagged(), ["a.mp4", "c.mp4"])
        self.assertEqual(self.item("c.mp4")["data"]["choice"], "undecided")

    def test_labels_follow_the_drive_back_to_an_earlier_number(self):
        self.scan()
        self.tag("a.mp4")
        first = self.item("a.mp4")["id"]
        self.other_number()
        self.labels(self.scan("--confirm-root"), moved=1)
        self.assertEqual(self.item("a.mp4")["id"], first)
        self.tag("a.mp4", "--rating", "3")
        self.other_number()
        self.labels(self.scan("--confirm-root"), moved=1)
        self.assertEqual(self.item("a.mp4")["data"]["rating"], 3)
        self.assertEqual(self.item("a.mp4")["revision"], 3)

    def test_quarantined_and_restored_clip_gets_its_labels_back(self):
        for between in (False, True):
            with self.subTest(scan_during_quarantine=between):
                copy = self.root / f"copy-{between}.mp4"
                shutil.copy(self.root / "a.mp4", copy)
                self.scan()
                self.tag(copy.name, "--rating", "5", "--notes", "calm")
                self.decide(copy.name, "--reject")
                plan = self.base / f"plan-{between}.json"
                self.report("plan", "--volume", "SHOOT", "--out", plan)
                self.approve("quarantine", "--plan", plan, "--apply")
                self.assertFalse(copy.exists())
                if between:
                    self.assertEqual(self.scan()["unlisted"]["gone"], {"clips": 1, "labeled": 1})
                (entry,) = self.report("restore", "--volume", "SHOOT")["entries"]
                text = self.approve("restore", "--volume", "SHOOT", entry["id"], "--apply")
                self.assertIn("the scan moves its tags", text)
                self.assertIn("but not a Reject", text)
                self.labels(self.scan(), moved=1, rejects=1)
                data = self.item(copy.name)["data"]
                self.assertEqual(
                    (data["keywords"], data["rating"], data["notes"], data["choice"]),
                    (["sunset"], 5, "calm", "undecided"),
                )

    def test_labels_of_an_earlier_pyvidsort(self):
        self.scan()
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            self.tag(name)
        self.sql("DROP TABLE versions")
        # An exact change time is enough. A changed one needs a sample, and there is none.
        (self.root / "a.mp4").chmod(0o600)
        report = self.scan()
        self.labels(report, unchecked=1)
        self.assertEqual(self.tagged(), ["b.mp4", "c.mp4"])
        # An inventory scan opens no video for a sample. A light scan does, once.
        self.assertEqual(self.sql("SELECT count(*) FROM versions WHERE sample NOT NULL"), [(0,)])
        self.scan("--profile", "light", code=1)
        self.assertEqual(self.sql("SELECT count(*) FROM versions WHERE sample NOT NULL"), [(2,)])
        (self.root / "b.mp4").chmod(0o600)
        self.labels(self.scan(), moved=1)
        self.assertEqual(self.tagged(), ["b.mp4", "c.mp4"])

    def test_labels_that_an_earlier_pyvidsort_left_behind(self):
        self.scan()
        self.tag("a.mp4")
        (self.root / "a.mp4").chmod(0o600)
        with patch.object(versions, "used", return_value=False):
            self.scan()
        self.sql("DROP TABLE versions")
        self.labels(self.scan(), unchecked=1)
        # The stamp in the list is evidence for the listed clip only, and that has no labels.
        ids = [uid for uid, _ in self.sql("SELECT id,stamp FROM versions WHERE stamp NOT NULL")]
        self.assertEqual(ids, [])
        self.assertEqual(self.sql("SELECT count(*) FROM versions"), [(1,)])

    def test_exact_clock_is_enough_for_labels_of_an_earlier_pyvidsort(self):
        self.scan()
        self.tag("a.mp4")
        self.other_number()
        self.sql("DROP TABLE versions")
        self.labels(self.scan("--confirm-root"), moved=1)
        self.assertEqual(self.tagged(), ["a.mp4"])

    def test_number_size_and_time_must_all_match(self):
        before = [1, 9, 7, 50, 60, 1]
        for now, result in (
            ([2, 9, 7, 50, 61, 2], "same"),
            ([1, 8, 7, 50, 60, 1], "changed"),
            ([1, 9, 8, 50, 60, 1], "changed"),
            ([1, 9, 7, 51, 60, 1], "changed"),
        ):
            with self.subTest(now=now), patch.object(versions, "sample", return_value="1:x"):
                row = {"stamp": json.dumps(before), "sample": "1:x"}
                found = versions.compare({}, "a.mp4", row, json.dumps(now), None)
                self.assertEqual(found, result)

    def test_other_volumes_are_left_alone(self):
        self.scan()
        self.tag("a.mp4")
        first = self.root
        self.root = self.base / "CARD"
        shutil.copytree(first, self.root)
        self.report("scan", self.root, "--volume", "CARD")
        found = self.report("find", "--volume", "CARD", "--path", "a.mp4")["items"][0]["id"]
        self.report("tag", "add", found, "--tag", "beach")
        for folder in (first, self.root):
            (folder / "a.mp4").write_bytes(b"new")
        for folder, name in ((first, "SHOOT"), (self.root, "CARD")):
            self.labels(self.report("scan", folder, "--volume", name), changed=1)
            (row,) = self.report("history", "--volume", name)["earlier"]
            self.assertEqual(row["volume"], name)
        self.assertEqual(self.report("history")["files"], 2)

    def test_refusal_counts_labels_that_cannot_be_checked(self):
        self.scan()
        self.tag("a.mp4")
        self.tag("b.mp4")
        self.sql("UPDATE versions SET sample=NULL WHERE id=?", self.item("a.mp4")["id"])
        self.other_number()
        (error,) = self.scan(code=2)["errors"]
        self.assertEqual((error["labeled"], error["unchecked"]), (2, 0))
        self.assertNotIn("cannot be checked", error["error"])
        with patch.object(catalog, "coarse_stamp", return_value=True):
            (error,) = self.scan(code=2)["errors"]
            self.assertEqual((error["labeled"], error["unchecked"]), (2, 1))
            self.assertIn("For 1 clip this cannot be checked", error["error"])
            self.assertIn("pyvidsort history --volume SHOOT", error["error"])
            self.labels(self.scan("--confirm-root"), moved=1, unchecked=1)
        self.assertEqual(self.tagged(), ["b.mp4"])

    def test_refusal_without_labels(self):
        self.scan()
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE roots SET device=device+1")
        (error,) = self.scan(code=2)["errors"]
        self.assertEqual((error["labeled"], error["unchecked"]), (0, 0))
        self.assertNotIn("Labels", error["error"])
        self.assertFalse((self.home / "review.sqlite").exists())
        self.labels(self.scan("--confirm-root"))
        self.assertFalse((self.home / "review.sqlite").exists())

    def test_damaged_labels_are_not_called_moved(self):
        self.scan()
        self.tag("a.mp4")
        (self.home / "review.sqlite").write_bytes(b"damaged" * 1000)
        # Nothing got a new ID, so the labels are not needed.
        self.assertIsNone(self.scan()["labels"])
        self.other_catalog_number()
        (error,) = self.scan(code=2)["errors"]
        self.assertIn("Put back review.sqlite", error["error"])
        self.assertIsNone(error["labeled"])
        report = self.scan("--confirm-root", code=1)
        self.assertTrue(report["complete"])
        self.assertIsNone(report["labels"])
        self.assertIn("Could not read the labels", report["warnings"][0])

    def other_catalog_number(self):
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            db.execute("UPDATE roots SET device=device+1")

    def test_next_scan_moves_labels_after_an_error(self):
        self.scan()
        self.tag("a.mp4")
        self.decide("a.mp4", "--keep")
        (self.root / "a.mp4").chmod(0o600)
        real = library.write

        def fail(db, uid, *rest):
            if rest[-1] == versions.CARRIED:
                raise sqlite3.OperationalError("disk full")
            real(db, uid, *rest)

        with patch.object(library, "write", fail):
            report = self.scan(code=1)
        self.assertTrue(report["complete"])
        self.assertEqual(self.tagged(), [])
        # Half of a move is never saved, so the hold and the labels are still there.
        self.assertEqual(self.held(), {"a.mp4"})
        self.assertEqual(len(self.report("history")["earlier"]), 1)
        self.labels(self.scan(), moved=1)
        self.assertEqual(self.tagged(), ["a.mp4"])
        self.assertEqual(self.held(), {"a.mp4"})

    def test_labels_of_both_versions_stay(self):
        self.scan()
        self.tag("a.mp4")
        with patch.object(versions, "sample", side_effect=OSError("cannot read")):
            (self.root / "a.mp4").chmod(0o600)
            self.labels(self.scan(), unchecked=1)
            self.add("a.mp4", "--tag", "beach")
        self.labels(self.scan(), moved=1)
        self.labels(self.scan())
        self.assertEqual(sorted(self.item("a.mp4")["data"]["keywords"]), ["beach", "sunset"])
        self.assertEqual(self.report("history")["files"], 0)
        # Both histories show what each version had before.
        rows = self.sql(
            "SELECT origin,before_data,data FROM changes WHERE origin IN (?,?) ORDER BY origin",
            versions.CARRIED,
            versions.MOVED,
        )
        words = [[json.loads(data)["keywords"] for data in row[1:]] for row in rows]
        self.assertEqual(words, [[["beach"], ["beach", "sunset"]], [["sunset"], []]])

    def test_replaced_value_is_reported_and_listed(self):
        """The drive comes back with its first number. The rating of then was changed since."""
        for name in ("d.mp4", "e.mp4"):
            (self.root / name).write_bytes(name.encode())
        self.scan()
        for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4"):
            self.tag(name, "--rating", "2", "--notes", "first")
        first = {name: self.item(name)["id"] for name in ("a.mp4", "b.mp4", "c.mp4")}
        self.other_number()
        self.unread("--confirm-root")
        self.add("a.mp4", "--rating", "5")
        self.add("b.mp4", "--rating", "5")
        self.add("b.mp4", "--rating", "0")
        # The same value again replaces nothing.
        self.add("d.mp4", "--rating", "2", "--notes", "first")
        self.other_number()
        report = self.scan("--confirm-root")
        self.labels(report, moved=1, replaced=2)
        self.assertEqual(report["holds_to_review"], [])
        for _ in range(2):
            ratings = [self.item(name)["data"]["rating"] for name in ("a.mp4", "b.mp4", "c.mp4")]
            self.assertEqual(ratings, [5, 0, 2])
            self.assertEqual(self.item("a.mp4")["data"]["notes"], "first")
            self.assertEqual(self.tagged(), ["a.mp4", "b.mp4", "c.mp4", "d.mp4"])
            rows = self.report("history", "--volume", "SHOOT")["earlier"]
            rows = {row["path"]: row for row in rows}
            self.assertEqual(set(rows), {"a.mp4", "b.mp4"})
            for name, row in rows.items():
                # This is the version that had the value.
                self.assertEqual((row["id"], row["revision"]), (first[name], 1))
                self.assertEqual(row["data"], {**library.EMPTY, "rating": 2})
                self.assertFalse(row["held"])
            self.labels(self.scan())
        # The old value is no newer change on any later version.
        self.other_number()
        self.labels(self.scan("--confirm-root"), moved=4, replaced=2)
        self.assertEqual(self.item("a.mp4")["data"]["rating"], 5)
        self.assertEqual(self.item("b.mp4")["data"]["rating"], 0)
        self.assertEqual(sorted(self.earlier("rating")), [("a.mp4", 2), ("b.mp4", 2)])

    def test_reads_only_when_a_labeled_clip_changed(self):
        self.scan()
        self.tag("a.mp4")
        with patch.object(versions, "sample", side_effect=AssertionError("read")):
            self.scan()
            (self.root / "b.mp4").chmod(0o600)
            self.scan("--profile", "light", code=1)
            self.tag("a.mp4", "--rating", "2")
            self.other_number()
            self.labels(self.scan("--confirm-root"), moved=1)
        # 64 KiB from four places, or a small file as a whole.
        root = {"path": str(self.root)}
        for size, reads in ((0, [0]), (262144, [262144]), (262145, [65536] * 4)):
            with self.subTest(size=size), patch.object(versions, "read", wraps=versions.read) as r:
                (self.root / "b.mp4").write_bytes(b"x" * size)
                stamp = catalog.stamp((self.root / "b.mp4").stat())
                versions.sample(root, "b.mp4", stamp, versions.Budget(None))
                self.assertEqual([call.args[1] for call in r.call_args_list], reads)

    def test_reached_budget_moves_the_rest_later(self):
        self.scan()
        for name in ("a.mp4", "b.mp4"):
            self.tag(name)
            (self.root / name).chmod(0o600)
        # Room for one sample of 256 KiB.
        report = self.scan("--max-bytes", "300000", code=1)
        self.assertTrue(report["complete"])
        self.labels(report, moved=1, unchecked=1)
        self.assertIn("byte budget", report["errors"][0]["error"])
        self.labels(self.scan(), moved=1)
        self.assertEqual(self.tagged(), ["a.mp4", "b.mp4"])
        # A label does not wait for a pause file.
        (self.home / "pause").touch()
        self.addCleanup((self.home / "pause").unlink, missing_ok=True)
        self.tag("c.mp4")
        self.assertEqual(self.sql("SELECT count(*) FROM versions WHERE sample IS NULL"), [(0,)])

    def test_missing_samples_do_not_stop_a_scan_with_a_budget(self):
        self.scan("--profile", "light", code=1)
        self.tag("a.mp4")
        self.sql("UPDATE versions SET sample=NULL")
        report = self.scan("--profile", "light", "--max-bytes", "1", code=1)
        self.assertNotIn("byte budget", str([e for e in report["errors"] if "path" not in e]))
        self.labels(report)

    def test_history_lists_earlier_versions(self):
        self.scan()
        self.tag("a.mp4", "--rating", "5")
        self.decide("a.mp4", "--later")
        self.decide("b.mp4", "--reject", "--acknowledge-unique")
        old = self.item("a.mp4")["id"]
        self.assertEqual(self.report("history")["files"], 0)
        (self.root / "a.mp4").write_bytes(b"new")
        (self.root / "b.mp4").unlink()
        text = self.terminal("scan", self.root, "--volume", "SHOOT")
        self.assertIn("Labels and choices of 1 clip stay with an earlier version", text)
        self.assertIn("pyvidsort history --volume SHOOT", text)
        text = self.terminal("history", "--volume", "SHOOT")
        self.assertIn(f"{old} 'SHOOT' 'a.mp4'", text)
        self.assertIn(f"now {self.item('a.mp4')['id']} holds this path", text)
        self.assertIn("'b.mp4'", text)
        self.assertIn("not in the list", text)
        self.assertIn("later 5 stars ['sunset']", text)
        summary = json.loads(self.terminal("history", "--redact"))
        self.assertEqual(summary["files"], 2)
        self.assertNotIn("a.mp4", json.dumps(summary))
        self.report("history", old, "--volume", "SHOOT", code=2)
        self.report("history", "--volume", "OTHER", code=2)
        # Nothing here depends on the drive.
        self.root.rename(self.base / "away")
        self.assertEqual(self.report("history")["files"], 2)

    def test_source_and_history_of_moved_labels(self):
        self.scan()
        self.tag("a.mp4")
        old = self.item("a.mp4")["id"]
        (self.root / "a.mp4").chmod(0o600)
        self.scan()
        (item,) = self.report("find", "--tag", "sunset", "--origins")["items"]
        self.assertEqual(item["keyword_origins"][0]["origin"], "earlier version")
        (new,) = self.report("history", item["id"])["history"]
        last, first = self.report("history", old)["history"]
        self.assertEqual((new["origin"], last["origin"]), ("earlier version", versions.MOVED))
        self.assertEqual(new["batch"], last["batch"])
        self.assertEqual(new["data"], first["data"])
        # A move is not a user edit. Undo refuses it.
        self.report("tag", "undo", new["batch"], "--apply", code=2)
        self.assertEqual(self.tagged(), ["a.mp4"])

    def test_redacted_report_has_counts_only(self):
        self.scan()
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        (self.root / "a.mp4").chmod(0o600)
        text = self.terminal("scan", self.root, "--volume", "SHOOT", "--redact")
        self.assertEqual(json.loads(text)["labels"], {**NOTHING, "rejects": 1})
        self.assertNotIn("a.mp4", text)

    def test_text_names_some_rejected_clips(self):
        names = [f"{i}.mp4" for i in range(7)]
        for count, last in ((5, "'4.mp4'"), (7, "'4.mp4' and 2 more")):
            report = {
                "labels": {**NOTHING, "rejects": count},
                "rejects_to_review": names[:count],
                "volume": "SHOOT",
            }
            line, how = versions.describe(report)
            self.assertTrue(line.endswith(last), line)
            self.assertEqual(how, "To list these clips: pyvidsort history --volume SHOOT")
        self.assertEqual(versions.describe({}), [])
        self.assertEqual(versions.describe({"labels": None}), [])
        self.assertEqual(versions.describe({"labels": NOTHING}), [])

    def test_labels_of_an_unlisted_clip_are_reported_once(self):
        """The last list does not matter. Here it had no subfolders."""
        folder = self.root / "day1"
        folder.mkdir()
        (self.root / "c.mp4").rename(folder / "c.mp4")
        self.scan("-r")
        self.tag("day1/c.mp4")
        self.decide("day1/c.mp4", "--keep")
        self.labels(self.scan("--no-recursive"))
        self.assertEqual(self.report("find")["files"], 2)
        (folder / "c.mp4").write_bytes(b"another recording")
        text = self.terminal("scan", self.root, "-r", "--volume", "SHOOT")
        self.assertIn("Labels and choices of 1 clip stay with an earlier version", text)
        self.assertIn("Their holds stay active", text)
        self.labels(self.scan("-r"))
        (folder / "c.mp4").write_bytes(b"a third recording")
        self.labels(self.scan("-r"))
        (row,) = self.report("history")["earlier"]
        self.assertEqual((row["path"], row["held"]), ("day1/c.mp4", True))

    def test_labels_are_reported_again_after_they_were_back(self):
        self.scan()
        self.tag("a.mp4")
        for _ in range(2):
            with patch.object(versions, "compare", return_value="changed"):
                self.other_number()
                self.labels(self.scan("--confirm-root"), changed=1)
                self.labels(self.scan())
                self.other_number()
                self.labels(self.scan("--confirm-root"))
            self.assertEqual(self.tagged(), ["a.mp4"])

    def test_labels_of_an_earlier_pyvidsort_after_a_restore(self):
        copy = self.root / "copy.mp4"
        shutil.copy(self.root / "a.mp4", copy)
        self.scan()
        self.tag(copy.name, "--rating", "5")
        self.decide(copy.name, "--reject")
        self.sql("DROP TABLE versions")
        plan = self.base / "plan.json"
        self.report("plan", "--volume", "SHOOT", "--out", plan)
        self.approve("quarantine", "--plan", plan, "--apply")
        self.scan()
        (entry,) = self.report("restore", "--volume", "SHOOT")["entries"]
        text = self.approve("restore", "--volume", "SHOOT", entry["id"], "--apply")
        self.assertIn("It reports labels that cannot move", text)
        self.labels(self.scan(), unchecked=1)
        self.labels(self.scan())
        (row,) = self.report("history")["earlier"]
        self.assertEqual((row["data"]["keywords"], row["data"]["rating"]), (["sunset"], 5))

    @unittest.skipIf(os.geteuid() == 0, "root can write a read-only file")
    def test_read_only_review_database_of_an_earlier_pyvidsort(self):
        self.scan()
        self.tag("a.mp4")
        self.sql("DROP TABLE versions")
        store = self.home / "review.sqlite"
        store.chmod(0o400)
        self.addCleanup(store.chmod, 0o600)
        self.assertEqual(self.tagged(), ["a.mp4"])
        self.assertEqual(self.report("history")["files"], 0)
        (self.root / "a.mp4").chmod(0o600)
        report = self.scan(code=1)
        self.assertIn("Could not read the labels, so none moved", report["warnings"][0])
        # Nobody could save the evidence. The next scan says so.
        store.chmod(0o600)
        self.labels(self.scan(), unchecked=1)
        self.labels(self.scan())

    def two_versions(self, path):
        """Leave the first version of a clip behind. The user then changes the second one."""
        with patch.object(versions, "sample", side_effect=OSError("cannot read")):
            (self.root / path).chmod(0o600)
            self.labels(self.scan(), unchecked=1)
        self.decide(path, "--later")
        self.decide(path, "--undecided")
        self.assertEqual(self.item(path)["data"], library.EMPTY)

    def test_newer_undecided_wins_over_an_older_reject(self):
        self.scan()
        self.tag("a.mp4")
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        self.two_versions("a.mp4")
        self.labels(self.scan(), moved=1, replaced=1)
        for mode in (0o644, 0o600):
            (self.root / "a.mp4").chmod(mode)
            with patch.object(versions, "compare", return_value="untouched"):
                self.labels(self.scan(), moved=1)
            data = self.item("a.mp4")["data"]
            self.assertEqual((data["choice"], data["keywords"]), ("undecided", ["sunset"]))
        self.assertEqual(self.earlier("choice"), [("a.mp4", "reject")])

    def test_older_reject_of_the_listed_clip_does_not_return(self):
        """The drive comes back with the number that it had when the user rejected the clip."""
        names = ("a.mp4", "b.mp4", "c.mp4", "d.mp4")
        (self.root / "d.mp4").write_bytes(b"d")
        self.scan()
        self.tag("a.mp4")
        for name in names:
            self.decide(name, "--reject", "--acknowledge-unique")
        self.other_number()
        self.labels(self.unread("--confirm-root"), unchecked=4)
        self.decide("a.mp4", "--later")
        self.decide("a.mp4", "--undecided")
        self.decide("b.mp4", "--undecided")
        # A Reject does not return after any newer change. A tag shows that the clip matters.
        self.add("c.mp4", "--tag", "beach")
        self.decide("d.mp4", "--keep")
        self.other_number()
        report = self.scan("--confirm-root")
        self.labels(report, moved=2, rejects=4)
        self.assertEqual(report["rejects_to_review"], list(names))
        choices = [self.item(name)["data"]["choice"] for name in names]
        self.assertEqual(choices, ["undecided", "undecided", "undecided", "keep"])
        self.assertEqual((self.tagged(), self.held()), (["a.mp4"], {"d.mp4"}))
        rows = self.report("history")
        self.assertEqual([row["path"] for row in rows["rejects_to_review"]], list(names))
        # No other version ever gets the Reject.
        self.assertEqual(rows["earlier"], [])
        self.labels(self.scan())
        # The user can reject it again.
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        self.labels(self.scan())
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "reject")
        self.assertEqual(self.report("history")["files"], 3)

    def test_failed_check_stops_the_reject_of_the_listed_clip(self):
        self.scan()
        self.tag("a.mp4")
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        failed = OSError("cannot read")
        self.other_number()
        with patch.object(versions, "compare", side_effect=failed):
            self.scan("--confirm-root")
        self.decide("a.mp4", "--later")
        self.other_number()
        with patch.object(versions, "compare", side_effect=failed):
            report = self.scan("--confirm-root")
        self.labels(report, rejects=1, unchecked=1)
        self.assertEqual(report["rejects_to_review"], ["a.mp4"])
        (clip,) = self.report("history", "--volume", "SHOOT")["rejects_to_review"]
        self.assertEqual(clip["path"], "a.mp4")
        data = self.item("a.mp4")["data"]
        self.assertEqual((data["choice"], data["keywords"]), ("undecided", ["sunset"]))
        # This was not a change of the user. The newer choice still wins after a good check.
        self.labels(self.scan(), moved=1)
        data = self.item("a.mp4")["data"]
        self.assertEqual((data["choice"], data["keywords"]), ("later", ["sunset"]))
        self.assertEqual(self.report("history")["earlier"], [])

    def act(self, path, *steps):
        """Set (0) or clear (1) one kind of label. The first part of the file name says which."""
        for step in steps:
            action = ACTIONS[path.split(".")[0]][step]
            uid = self.item(path)["id"]
            if action:
                # Python 3.9 accepts the ID only before the options.
                words = 1 if action[0] == "decide" else 2
                self.report(*action[:words], uid, *action[words:])
            else:
                self.undo(path)

    def undo(self, path):
        batch = self.report("history", self.item(path)["id"])["history"][0]["batch"]
        self.report("tag", "undo", batch, "--apply")

    def shows(self, path):
        kind, data = path.split(".")[0], self.item(path)["data"]
        return data["choice"] == "keep" if kind == "choice" else bool(data[kind])

    def durations(self):
        """These files are no real videos, but a range needs a duration."""
        self.sql("UPDATE clips SET metadata='{\"duration\": 60}'", name="catalog.sqlite")

    def test_hold_ends_only_by_its_own_release(self):
        """Take the same hold back on another version, or set it again. In both orders."""
        kinds = [kind for kind in ACTIONS if kind != "keywords"]
        steps = {
            # What the user does on the first version, on the second one, and what is left.
            "older": ((0,), (), True),
            "again": ((0, 1), (0,), True),
            "ended": ((0,), (0, 1), False),
            "undone": ((0,), (0, None), True),
            "back": ((0,), (0, 1, None), True),
            "twice": ((0,), (0, 1, None, None), False),
            "blind": ((0,), ("tag",), True),
        }
        names = {f"{kind}.{case}.mp4": steps[case] for kind in kinds for case in steps}
        for name in names:
            (self.root / name).write_bytes(name.encode() * 9)

        def act(name, actions):
            for action in actions:
                if action is None:
                    self.undo(name)
                elif action == "tag":
                    self.tag(name)
                else:
                    self.act(name, action)

        self.scan()
        self.durations()
        for name, (first, _, _) in names.items():
            act(name, first)
        self.other_number()
        self.unread("--confirm-root")
        self.durations()
        for name, (_, second, _) in names.items():
            act(name, second)
        left = {name for name, (_, _, kept) in names.items() if kept}
        for confirm in (["--confirm-root"], [], ["--confirm-root"]):
            # The listed clip is the first version, and at the end the second one.
            if confirm:
                self.other_number()
            self.scan(*confirm)
            self.assertEqual(self.held(), left)
            for name in names:
                self.assertEqual(self.shows(name), name in left, name)
            self.assertEqual(self.report("history")["earlier"], [])
        # Each hold is on the listed clip, so the user can release it.
        self.durations()
        for name in left:
            self.act(name, 1)
        self.scan()
        self.assertEqual(self.held(), set())

    def test_checked_version_is_not_read_again(self):
        self.scan()
        self.add("a.mp4", "--rating", "1")
        (self.root / "a.mp4").chmod(0o600)
        self.unread()
        self.add("a.mp4", "--rating", "2")
        self.labels(self.scan(), replaced=1)
        with patch.object(versions, "sample") as read:
            self.labels(self.scan())
        read.assert_not_called()
        self.assertEqual(self.earlier("rating"), [("a.mp4", 1)])
        # For the next ID, a check of the newer version is enough for both.
        old, good = self.report("history")["earlier"][0]["id"], versions.compare

        def compare(root, path, row, *args):
            if row["id"] == old:
                raise OSError("cannot read")
            return good(root, path, row, *args)

        (self.root / "a.mp4").chmod(0o640)
        with patch.object(versions, "compare", side_effect=compare):
            self.labels(self.scan(), moved=1)
        self.assertEqual(self.earlier("rating"), [("a.mp4", 1)])

    def test_reminder_ends_with_a_decision_on_another_version(self):
        self.scan()
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        (self.root / "a.mp4").chmod(0o600)
        self.labels(self.scan(), rejects=1)
        (self.root / "a.mp4").chmod(0o640)
        self.unread()
        self.decide("a.mp4", "--undecided")
        self.scan()
        self.assertEqual(self.report("history")["files"], 0)

    def test_undo_brings_back_a_reject_that_a_scan_dropped(self):
        shutil.copy(self.root / "a.mp4", self.root / "copy.mp4")
        self.scan()
        self.decide("a.mp4", "--reject")
        self.other_number()
        self.unread("--confirm-root")
        self.add("a.mp4", "--tag", "beach")
        self.other_number()
        self.labels(self.unread("--confirm-root"), rejects=1, unchecked=1)
        self.undo("a.mp4")
        # The user saw the clip and took back what the scan did. This is the newest decision.
        self.labels(self.unread(), unchecked=1)
        self.labels(self.scan(), moved=1)
        data = self.item("a.mp4")["data"]
        self.assertEqual((data["choice"], data["keywords"]), ("reject", ["beach"]))

    def test_label_that_was_set_again_after_its_removal_stays(self):
        """The first version still shows it, so the second change of a person changes nothing."""
        kinds = [kind for kind in ACTIONS if kind != "range_hold"]
        for kind in kinds:
            (self.root / f"{kind}.mp4").write_bytes(kind.encode())
        self.scan()
        for kind in kinds:
            self.act(f"{kind}.mp4", 0)
        self.tag("a.mp4", "--rating", "5")
        self.decide("b.mp4", "--reject", "--acknowledge-unique")
        self.decide("c.mp4", "--keep")
        self.tag("c.mp4")
        self.other_number()
        self.unread("--confirm-root")
        for kind in kinds:
            path = f"{kind}.mp4"
            if kind == "keywords":
                for name in (path, "c.mp4"):
                    self.tag(name)
                    self.person(self.item(name)["id"], name, {})
            else:
                self.act(path, 0, 1)
        self.add("a.mp4", "--rating", "3")
        self.decide("b.mp4", "--undecided")
        self.decide("c.mp4", "--keep")
        self.decide("c.mp4", "--undecided")
        self.other_number()
        # An earlier pyvidsort does not join the versions.
        with patch.object(versions, "used", return_value=False):
            self.scan("--confirm-root")
        for kind in kinds:
            self.act(f"{kind}.mp4", 0)
        self.add("a.mp4", "--rating", "5")
        # The clip still shows the Keep. But a new note does not bring a removed keyword back.
        self.add("c.mp4", "--notes", "again")
        # No change at all is no new Reject.
        self.person(self.item("b.mp4")["id"], "b.mp4", self.item("b.mp4")["data"])
        self.labels(self.scan(), rejects=1, replaced=1)
        for kind in kinds:
            self.assertTrue(self.shows(f"{kind}.mp4"), kind)
        self.assertEqual(self.item("a.mp4")["data"]["rating"], 5)
        self.assertEqual(self.item("b.mp4")["data"]["choice"], "undecided")
        data = self.item("c.mp4")["data"]
        self.assertEqual((data["choice"], data["keywords"]), ("keep", []))
        self.assertEqual(self.earlier("rating"), [("a.mp4", 3)])

    def test_release_of_one_passage_leaves_the_other(self):
        """Labels of an earlier pyvidsort have no sample, so they need the same change time."""
        for old, back in ((False, False), (False, True), (True, True)):
            with self.subTest(earlier_pyvidsort=old, number_returns=back):
                name = f"{old}{back}.mp4"
                (self.root / name).write_bytes(name.encode() * 9)
                self.scan()
                self.durations()
                self.add(name, "--in", "10", "--out", "20")
                if old:
                    self.by_main()
                if back:
                    self.other_number()
                else:
                    (self.root / name).chmod(0o600)
                self.assertEqual(self.unread("--confirm-root")["holds_to_review"], [name])
                self.durations()
                self.add(name, "--in", "1", "--out", "2")
                self.release(name)
                if back:
                    self.other_number()
                self.labels(self.scan("--confirm-root"), moved=1)
                self.assertEqual(self.held(), {name})
                self.assertEqual(self.spans(name), [(1, 2), (10, 20)])
                self.durations()
                reject = "decide", self.item(name)["id"], "--reject", "--acknowledge-unique"
                self.assertIn("Release the favorite", self.terminal(*reject, code=2))
                # Now the clip shows this passage, so its release ends the hold.
                self.release(name)
                self.labels(self.scan())
                self.assertEqual(self.held(), set())
                (self.root / name).unlink()
                self.scan()

    def test_two_held_passages_and_a_double(self):
        self.scan()
        self.durations()
        self.add("a.mp4", "--in", "10", "--out", "20", "--notes", "first")
        self.add("a.mp4", "--in", "30", "--out", "40")
        self.other_number()
        self.unread("--confirm-root")
        self.durations()
        self.add("a.mp4", "--in", "1", "--out", "2")
        # The same passage is on both versions.
        self.add("a.mp4", "--in", "30", "--out", "40")
        self.other_number()
        for confirm in (["--confirm-root"], []):
            self.scan(*confirm)
            self.assertEqual(self.spans("a.mp4"), [(1, 2), (10, 20), (30, 40)])
            self.assertEqual(self.held(), {"a.mp4"})
        # A clip can also have a passage twice. A move keeps that.
        part = self.item("a.mp4")["data"]["ranges"][0]
        own = versions.split({**library.EMPTY, "ranges": [part, part]})
        (new, rest) = versions.merge({}, [own], {})
        self.assertEqual((versions.join(new)["ranges"], rest), ([part, part], {}))

    def test_hold_of_another_project_stays(self):
        self.scan()
        for name in ("a.mp4", "b.mp4", "c.mp4"):
            self.add(name, "--project", "Coast", "--project-hold")
        self.other_number()
        self.unread("--confirm-root")
        self.add("a.mp4", "--project", "Alps", "--project-hold")
        self.add("b.mp4", "--project", "Alps", "--project-hold")
        self.add("b.mp4", "--no-project-hold")
        self.add("c.mp4", "--project", "Alps")
        self.other_number()
        report = self.scan("--confirm-root")
        self.labels(report, moved=1, replaced=3)
        # A clip shows one project. A project with a hold comes first.
        projects = [self.item(name)["data"]["project"] for name in ("a.mp4", "b.mp4", "c.mp4")]
        self.assertEqual(projects, ["Alps", "Coast", "Coast"])
        self.assertEqual(report["holds_to_review"], ["a.mp4"])
        rows = sorted(self.earlier("project"))
        self.assertEqual(rows, [("a.mp4", "Coast"), ("b.mp4", "Alps"), ("c.mp4", "Alps")])
        self.assertEqual(self.held(), {"a.mp4", "b.mp4", "c.mp4"})
        text = self.terminal("history", "--volume", "SHOOT")
        self.assertRegex(text, r"holds this path\n.*\n  project_hold \n  project 'Coast'\n")
        # After a release, the next scan shows the hold that is still open.
        for left in ({"a.mp4"}, set()):
            for name in self.held():
                self.add(name, "--no-project-hold")
            self.scan()
            self.assertEqual(self.held(), left)
        projects = [self.item(name)["data"]["project"] for name in ("a.mp4", "b.mp4", "c.mp4")]
        self.assertEqual(projects, ["Alps", "Alps", "Alps"])

    def test_two_open_choices(self):
        self.scan()
        self.decide("a.mp4", "--keep")
        self.tag("a.mp4")
        self.decide("b.mp4", "--later")
        self.other_number()
        self.unread("--confirm-root")
        self.decide("a.mp4", "--later")
        self.decide("b.mp4", "--keep")
        # The same choice again is the newest one, although it changes nothing.
        self.other_number()
        self.unread("--confirm-root")
        self.decide("b.mp4", "--later")
        report = self.scan()
        self.labels(report, moved=1, replaced=2)
        self.assertEqual(report["holds_to_review"], ["a.mp4", "b.mp4"])
        choices = [self.item(name)["data"]["choice"] for name in ("a.mp4", "b.mp4")]
        self.assertEqual(choices, ["later", "later"])
        self.assertEqual(sorted(self.earlier("choice")), [("a.mp4", "keep"), ("b.mp4", "keep")])
        self.assertTrue(all(row["held"] for row in self.report("history")["earlier"]))
        for name in ("a.mp4", "b.mp4"):
            self.decide(name, "--undecided")
        self.assertEqual(self.held(), {"a.mp4", "b.mp4"})
        self.labels(self.scan(), moved=2)
        choices = [self.item(name)["data"]["choice"] for name in ("a.mp4", "b.mp4")]
        self.assertEqual(choices, ["keep", "keep"])
        for name in ("a.mp4", "b.mp4"):
            self.decide(name, "--undecided")
        self.labels(self.scan())
        self.assertEqual((self.held(), self.report("history")["earlier"]), (set(), []))

    def test_hold_of_another_recording_stays_after_a_release(self):
        self.scan()
        self.decide("a.mp4", "--keep")
        self.replace("a.mp4", b"other" * 100_000)
        report = self.scan()
        self.labels(report, changed=1)
        self.assertEqual(report["holds_to_review"], ["a.mp4"])
        self.decide("a.mp4", "--undecided")
        self.scan()
        self.assertEqual(self.item("a.mp4")["data"], library.EMPTY)
        self.assertEqual(self.held(), {"a.mp4"})

    def test_labels_of_an_earlier_pyvidsort_return_with_the_number(self):
        """The earlier version did not move the labels, and the user then added one tag."""
        self.scan()
        self.tag("a.mp4", "--tag", "boat", "--rating", "5", "--notes", "first")
        self.other_number()
        self.unread("--confirm-root")
        self.add("a.mp4", "--tag", "beach")
        self.by_main()
        self.labels(self.scan(), unchecked=1)
        self.other_number()
        self.labels(self.scan("--confirm-root"), moved=1)
        data = self.item("a.mp4")["data"]
        self.assertEqual(sorted(data["keywords"]), ["beach", "boat", "sunset"])
        self.assertEqual((data["rating"], data["notes"]), (5, "first"))
        self.assertEqual(self.report("history")["files"], 0)

    def person(self, name, path, data):
        """Save a change of a person on a version of a clip that has this ID."""
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM library WHERE id=?", (name,)).fetchone()
            before = json.loads(row["data"]) if row else library.EMPTY
            revision = row["revision"] + 1 if row else 1
            place = name, "SHOOT", path, revision
            batch = f"{name}-{revision}"
            library.write(db, *place, before, {**library.EMPTY, **data}, batch, "manual")
            stamps = self.sql("SELECT stamp FROM clips WHERE path=?", path, name="catalog.sqlite")
            versions.put(db, name, stamp=stamps[0][0])

    def test_three_versions(self):
        star, plain = {"favorite": True, "rating": 5}, {"rating": 1}
        two, one = {"keywords": ["boat", "beach"]}, {"keywords": ["boat"]}
        for number, (order, rating, words, favorite) in enumerate(
            (
                ((("listed", star), ("x", plain), ("y", two)), 1, ["beach", "boat"], True),
                # The favorite mark was taken back on the second version.
                ((("listed", star), ("x", star), ("x", {}), ("y", plain)), 1, [], False),
                (
                    (("listed", star), ("x", plain), ("x", {}), ("y", two)),
                    0,
                    ["beach", "boat"],
                    True,
                ),
                # A removed keyword stays removed until a person adds it again.
                ((("x", two), ("listed", two), ("listed", one), ("y", plain)), 1, ["boat"], False),
                (
                    (("listed", two), ("y", two), ("y", one), ("x", two)),
                    0,
                    ["beach", "boat"],
                    False,
                ),
                ((("y", star), ("x", two), ("x", {}), ("listed", plain)), 1, [], True),
                # A clip cannot have a Reject and a hold.
                ((("listed", star), ("x", {"choice": "reject"})), 5, [], True),
                ((("x", {"choice": "reject"}), ("listed", star)), 5, [], True),
            )
        ):
            with self.subTest(number=number):
                path = f"three-{number}.mp4"
                (self.root / path).write_bytes(path.encode())
                self.scan()
                uid = self.item(path)["id"]
                for name, data in order:
                    self.person(uid if name == "listed" else f"{name}-{number}", path, data)
                for _ in range(2):
                    self.scan()
                    data = self.item(path)["data"]
                    self.assertEqual((data["rating"], data["favorite"]), (rating, favorite))
                    self.assertEqual(sorted(data["keywords"]), words)
                    self.assertEqual(data["choice"], "undecided")

    def test_each_old_value_keeps_its_place(self):
        """The newest value is not on the version with the newest change."""
        self.scan()
        uid, word = self.item("a.mp4")["id"], {"keywords": ["boat"]}
        for name, data in ((uid, 1), ("x", 2), ("y", 3), ("x", {"rating": 2, **word})):
            self.person(name, "a.mp4", {"rating": data} if type(data) is int else data)
        self.labels(self.scan(), moved=1, replaced=2)
        self.assertEqual(self.item("a.mp4")["data"]["rating"], 3)
        self.assertEqual(sorted(self.earlier("rating")), [("a.mp4", 1), ("a.mp4", 2)])
        # Coast got its hold last, but the user chose Alps after Coast.
        uid, project = self.item("b.mp4")["id"], {"project": "Coast"}
        self.person(uid, "b.mp4", project)
        self.person("z", "b.mp4", {"project": "Alps", "project_hold": True})
        self.person(uid, "b.mp4", {**project, "project_hold": True})
        report = self.scan()
        self.labels(report, moved=1, replaced=1)
        self.assertEqual(report["holds_to_review"], ["b.mp4"])
        self.assertEqual(self.item("b.mp4")["data"]["project"], "Alps")

    def test_full_clip_leaves_the_rest_behind(self):
        """A clip has at most 256 keywords and 500 passages. The rest is not lost."""
        part = {"start": 0, "end": 1, "name": "", "keywords": [], "notes": "", "origin": "manual"}
        parts = [{**part, "start": n, "end": n + 1} for n in range(502)]
        words = [f"w{n}" for n in range(258)]
        own = {**library.EMPTY, "keywords": words[:255], "ranges": parts[:499]}
        other = {**library.EMPTY, "keywords": words[255:], "ranges": parts[499:]}
        other["range_hold"] = True
        labels = [versions.split(data) for data in (own, other)]
        new, rest = map(versions.join, versions.merge(labels[0], [labels[1]], {}))
        library.validate(new, 1000)
        self.assertEqual((len(new["keywords"]), len(new["ranges"])), (256, 500))
        self.assertEqual(new["keywords"] + rest["keywords"], words)
        self.assertEqual(new["ranges"] + rest["ranges"], parts)
        self.assertTrue(new["range_hold"] and rest["range_hold"])

    def test_release_is_found_behind_a_move(self):
        self.scan()
        self.decide("a.mp4", "--keep")
        (self.root / "a.mp4").chmod(0o600)
        self.unread()
        self.decide("a.mp4", "--keep")
        self.decide("a.mp4", "--undecided")
        self.tag("a.mp4")
        (self.root / "a.mp4").chmod(0o640)
        # The first check is good, so the tag moves. The check for the older Keep fails.
        good, checks = versions.compare, []

        def compare(*args):
            checks.append(args)
            if len(checks) > 1:
                raise OSError("cannot read")
            return good(*args)

        with patch.object(versions, "compare", side_effect=compare):
            self.labels(self.scan(), moved=1, unchecked=1)
        self.assertEqual(self.held(), {"a.mp4"})
        self.scan()
        self.assertEqual(self.held(), set())
        self.assertEqual(self.tagged(), ["a.mp4"])

    def test_import_of_decisions_is_no_release(self):
        """Every row of the file has a choice, also for a clip whose Keep did not move."""
        self.scan()
        self.decide("a.mp4", "--keep")
        (self.root / "a.mp4").chmod(0o600)
        self.unread()
        self.tag("a.mp4")
        file = self.base / "decisions.json"
        self.report("decisions", "export", "--volume", "SHOOT", "--output", file)
        self.report("decisions", "import", file, "--apply")
        self.scan()
        self.assertEqual(self.held(), {"a.mp4"})
        self.assertEqual(self.item("a.mp4")["data"]["choice"], "keep")

    def test_move_does_not_make_an_old_value_newer(self):
        self.scan()
        self.tag("a.mp4", "--rating", "1")
        self.person("x", "a.mp4", {"rating": 4})
        self.sql("UPDATE versions SET stamp=NULL WHERE id='x'")
        self.other_number()
        self.labels(self.scan("--confirm-root"), moved=1, unchecked=1)
        # The 4 is newer than the 1, but older than its move.
        ((stamp,),) = self.sql("SELECT stamp FROM clips WHERE path='a.mp4'", name="catalog.sqlite")
        self.sql("UPDATE versions SET stamp=? WHERE id='x'", stamp)
        self.labels(self.scan(), moved=1, replaced=1)
        data = self.item("a.mp4")["data"]
        self.assertEqual((data["rating"], data["keywords"]), (4, ["sunset"]))
        self.assertEqual(self.earlier("rating"), [("a.mp4", 1)])
        # The sample stays, although the version with the 4 had none.
        uid = self.item("a.mp4")["id"]
        self.assertTrue(self.sql("SELECT sample FROM versions WHERE id=?", uid)[0][0])

    def test_labels_move_although_the_evidence_could_not_be_saved(self):
        self.scan()
        self.tag("a.mp4")
        (self.root / "a.mp4").chmod(0o600)
        with patch.object(versions, "note", side_effect=sqlite3.OperationalError("locked")):
            report = self.scan()
        self.labels(report, moved=1)
        self.assertEqual(report["warnings"], [])

    def test_choice_of_an_earlier_pyvidsort_ends_the_reminder(self):
        self.scan()
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        (self.root / "a.mp4").chmod(0o600)
        self.labels(self.scan(), rejects=1)
        item = self.item("a.mp4")
        self.assertEqual(self.report("history")["files"], 1)
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            data = {**library.EMPTY, "choice": "keep"}
            args = (item["revision"] + 1, item["data"], data, "x", "manual")
            library.write(db, item["id"], "SHOOT", "a.mp4", *args)
        self.assertEqual(self.report("history")["files"], 0)

    def test_failed_check_of_the_newest_version_waits(self):
        self.scan()
        self.tag("a.mp4", "--rating", "1")
        with patch.object(versions, "sample", side_effect=OSError("cannot read")):
            (self.root / "a.mp4").chmod(0o600)
            self.scan()
        self.add("a.mp4", "--tag", "beach", "--rating", "2")
        (self.root / "a.mp4").chmod(0o644)
        results = [OSError("cannot read"), "untouched"]
        with patch.object(versions, "compare", side_effect=results):
            self.labels(self.scan(), moved=1, unchecked=1)
        self.assertEqual(self.item("a.mp4")["data"]["rating"], 1)
        self.labels(self.scan(), moved=1, replaced=1)
        data = self.item("a.mp4")["data"]
        self.assertEqual((sorted(data["keywords"]), data["rating"]), (["beach", "sunset"], 2))

    def test_version_without_evidence_stops_only_a_reject(self):
        self.scan()
        for name in ("a.mp4", "b.mp4"):
            self.tag(name)
        # This version is older than the Reject, so it does not matter.
        self.person("old", "c.mp4", {"rating": 4})
        self.decide("c.mp4", "--reject", "--acknowledge-unique")
        self.sql("UPDATE versions SET stamp=NULL WHERE id='old'")
        self.decide("a.mp4", "--reject", "--acknowledge-unique")
        self.decide("b.mp4", "--keep")
        # Later changes at the same paths, saved by an earlier pyvidsort.
        for name in ("a.mp4", "b.mp4"):
            with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
                data = {**library.EMPTY, "rating": 4}
                library.write(
                    db, name, "SHOOT", name, 1, library.EMPTY, data, "batch-" + name, "manual"
                )
        self.other_number()
        self.labels(self.scan("--confirm-root"), moved=3, rejects=1, unchecked=3)
        self.assertEqual(self.tagged(), ["a.mp4", "b.mp4"])
        names = ("a.mp4", "b.mp4", "c.mp4")
        choices = [self.item(name)["data"]["choice"] for name in names]
        self.assertEqual(choices, ["undecided", "keep", "reject"])

    def test_history_lists_rejects_until_the_user_decides(self):
        names = [f"{i}.mp4" for i in range(8)]
        for name in names:
            (self.root / name).write_bytes(name.encode())
        self.scan()
        for name in names:
            self.decide(name, "--reject", "--acknowledge-unique")
        for name in names:
            (self.root / name).chmod(0o600)
        self.labels(self.scan(), rejects=8)

        def listed():
            report = self.report("history", "--volume", "SHOOT")
            self.assertEqual(report["files"], len(report["rejects_to_review"]))
            return [clip["path"] for clip in report["rejects_to_review"]]

        self.assertEqual(listed(), names)
        text = self.terminal("history", "--volume", "SHOOT")
        self.assertIn(f"{self.item('7.mp4')['id']} 'SHOOT' '7.mp4' had a Reject", text)
        # Another new ID or a tag is not a decision.
        self.tag("0.mp4")
        for name in names:
            (self.root / name).chmod(0o644)
        self.labels(self.scan(), moved=1)
        self.assertEqual(listed(), names)
        self.decide("0.mp4", "--undecided")
        self.decide("1.mp4", "--reject", "--acknowledge-unique")
        self.decide("2.mp4", "--keep")
        self.decide("2.mp4", "--undecided")
        (self.root / "3.mp4").write_bytes(b"another recording")
        self.decide("4.mp4", "--undecided", "--reason", "one more look")
        self.labels(self.scan())
        self.assertEqual(listed(), names[5:])

    def test_file_that_changes_after_the_list_was_made(self):
        self.scan()
        self.tag("a.mp4")
        (self.root / "a.mp4").chmod(0o600)
        real = versions.compare

        def late(*args):
            (self.root / "a.mp4").chmod(0o640)
            return real(*args)

        with patch.object(versions, "compare", late):
            self.labels(self.scan(), unchecked=1)
        self.assertEqual(self.tagged(), [])
        self.labels(self.scan(), moved=1)

    def test_moved_version_leaves_no_evidence_behind(self):
        self.scan()
        self.tag("a.mp4")
        for mode in (0o600, 0o644, 0o600):
            (self.root / "a.mp4").chmod(mode)
            self.labels(self.scan(), moved=1)
        self.assertEqual(self.sql("SELECT id FROM versions"), [(self.item("a.mp4")["id"],)])

    def test_browser_names_every_keyword_source(self):
        script = Path(library.__file__).with_name("static") / "library.js"
        self.assertIn('"earlier version": "Earlier version of this clip"', script.read_text())

    def test_restore_beside_another_file(self):
        copy = self.root / "copy.mp4"
        shutil.copy(self.root / "a.mp4", copy)
        self.scan()
        self.tag(copy.name)
        self.decide(copy.name, "--reject")
        plan = self.base / "plan.json"
        self.report("plan", "--volume", "SHOOT", "--out", plan)
        self.approve("quarantine", "--plan", plan, "--apply")
        copy.write_bytes(b"another recording")
        (entry,) = self.report("restore", "--volume", "SHOOT")["entries"]
        args = ("restore", "--volume", "SHOOT", entry["id"], "--keep-both", "--apply")
        self.assertIn("Labels, choices and holds stay with the old name.", self.approve(*args))
        self.labels(self.scan(), changed=1)
        self.assertEqual(self.tagged(), [])
        (row,) = self.report("history")["earlier"]
        self.assertEqual((row["path"], row["data"]["choice"]), ("copy.mp4", "reject"))

    def approve(self, *args):
        """Type the phrase that a command asks for."""
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch(
                "builtins.input",
                side_effect=lambda s: re.search("[Tt]ype (.+?)(?: to confirm| >)", s)[1],
            ),
        ):
            code = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(code, 0, out.getvalue())
        return out.getvalue()
