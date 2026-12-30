"""Commands other than cleanup while the network share of a volume does not answer.

The share is the one of test_other_volumes: any file call on it in this process fails the test.
"""

import errno
import io
import json
import os
import re
import shlex
import time
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from pyvidsort import archive, catalog, library, mounts, review, suggestions
from pyvidsort.cli import main, parser
from pyvidsort.library_web import Library
from pyvidsort.review import Blocked, Session, Stale
from tests import test_marks, test_other_volumes
from tests.test_other_volumes import SHARE, Share

SILENT = "no answer within 0.5 seconds"
WAITING = "Waiting for a drive or network share that does not answer yet\n"
EVIDENCE = json.dumps({"model": "m", "digest": "d" * 64, "prompt": "v1", "moments": []})
KEEP = {"choice": "keep", "favorite": True, "keywords": ["sea"]}


class ShareCase(Share, unittest.TestCase):
    """T has clips in x and y. NAS is a share with the clip day/z.mp4, which has labels."""

    base = test_other_volumes.OtherVolumeTests
    invoke, decide, move = base.invoke, base.decide, base.move
    scan, link, move_root = base.scan, base.link, base.move_root
    relate, stamp = base.relate, base.stamp
    del base

    def setUp(self):
        test_other_volumes.OtherVolumeTests.setUp(self)
        self.dest = self.home.with_name("archive")
        self.dest.mkdir()
        self.z = self.label("NAS", "day/z.mp4", KEEP)
        self.a = self.label("T", "y/a.mp4", KEEP)
        self.b = self.label("T", "y/b.mp4", {})
        self.saved = self.rows()
        self.addCleanup(lambda: self.assertEqual(self.rows(), self.saved, "saved data changed"))
        # Close the reader of the page before the end of mounted().
        self.page = None

    def label(self, volume, path, data):
        """Save labels without a look at the drive. Return the clip ID."""
        root = self.db.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
        sql = "SELECT stamp FROM clips WHERE root=? AND path=?"
        (stamp,) = self.db.execute(sql, (volume, path)).fetchone()
        uid = library.clip_id(root, path, stamp)
        if data:
            with library.connect(self.home) as db, db:
                labels = {**library.EMPTY, **data}
                library.write(db, uid, volume, path, 1, library.EMPTY, labels, "f" * 24, "manual")
        return uid

    def rows(self):
        """Everything that is saved about the share."""
        with library.connect(self.home) as db:
            db.row_factory = None
            found = db.execute("SELECT * FROM library WHERE volume='NAS'").fetchall()
        for table, column in (("roots", "name"), ("clips", "root")):
            sql = f"SELECT * FROM {table} WHERE {column}='NAS'"
            found += [tuple(row) for row in self.db.execute(sql)]
        return found

    def text(self, *words, code=0):
        """Run a command as a person does. Return what it prints, and its notes and errors."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main([*map(str, words), "--work-dir", str(self.home)])
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        return out.getvalue(), err.getvalue()

    def paths(self, *words, code=0):
        report = self.invoke("find", *words, code=code)
        found = [(item["volume"], item["path"], item["online"]) for item in report["items"]]
        return sorted(found, key=lambda row: row[:2])

    def named(self, text):
        """The text must name the volume and the reason, and never call it disconnected."""
        self.assertIn("'NAS'", text)
        self.assertIn(repr(str(self.other)), text)
        self.assertIn(SILENT, text)
        for word in ("isconnected", "not connected", "missing", "offline clip"):
            self.assertNotIn(word, text)
        return text

    def refused(self, *words):
        report = self.invoke(*words, code=2)
        (error,) = report["errors"]
        self.assertEqual((error["cause"], error["volume"]), ("unreachable", "NAS"))
        # Only a refused cleanup can need the way without the share.
        self.assertNotIn("--confirm-root", error["error"])
        return self.named(error["error"])


class SilentVolumeTests(ShareCase):
    def test_analysis_checks_the_requested_volume_before_reading(self):
        for words in (
            ("analyze", "--volume", "NAS"),
            ("duplicates", "--volume", "NAS"),
            ("duplicates", "--volume", "T", "--keeper-volume", "NAS"),
        ):
            with self.subTest(words=words), self.mounted(), redirect_stderr(io.StringIO()):
                self.refused(*words)

    def test_stats(self):
        def states(answer):
            with self.mounted(answer), redirect_stderr(io.StringIO()):
                report = self.invoke("catalog", "stats")
            self.assertEqual([row["catalog_entries"] for row in report["roots"]], [1, 6])
            return [row["state"] for row in report["roots"]]

        self.assertEqual(states("wait"), ["did not answer", "complete"])
        self.assertEqual(states(None), ["complete", "complete"])
        self.assertEqual(states(errno.ENOENT), ["offline", "complete"])
        with self.db:
            self.db.execute("UPDATE roots SET complete=0")
        self.assertEqual(states("wait"), ["did not answer", "incomplete"])
        self.assertEqual(states(None), ["incomplete", "incomplete"])
        with self.db:
            self.db.execute("UPDATE roots SET complete=1")

    def test_share_that_gives_up_by_itself(self):
        """It did not answer. Any other error is an answer, as for a drive of this computer."""
        for code in (errno.ETIMEDOUT, errno.EHOSTDOWN, errno.EHOSTUNREACH):
            with self.subTest(code), self.mounted(code):
                report = self.invoke("find", "--tag", "sea", "--include-offline", code=1)
                states = {item["volume"]: item["online"] for item in report["items"]}
                self.assertEqual(states, {"NAS": None, "T": True})
                self.assertIn(f"did not answer: {os.strerror(code)}.", report["warnings"][0])
                # A check that protects clips must not take this for a missing file.
                for name, more in (("state", {}), ("numbers", {"certain": True})):
                    with self.assertRaisesRegex(mounts.Unanswered, os.strerror(code)):
                        getattr(mounts.Drives(self.root), name)(self.other, **more)
        for code in (errno.ENOENT, errno.EACCES):
            with self.subTest(code), self.mounted(code):
                expected = [("NAS", "day/z.mp4", False), ("T", "y/a.mp4", True)]
                self.assertEqual(self.paths("--tag", "sea", "--include-offline"), expected)

    def test_search(self):
        near, share = ("T", "y/a.mp4", True), ("NAS", "day/z.mp4", None)
        with self.mounted(), redirect_stderr(io.StringIO()):
            for words, expected in (
                (["--tag", "sea"], [near]),
                (["--tag", "sea", "--include-offline"], [share, near]),
                (["--offline-only"], []),
                (["--offline-only", "--include-offline"], [share]),
                (["--volume", "NAS"], []),
            ):
                with self.subTest(words):
                    self.assertEqual(self.paths(*words, code=1), expected)
            out, err = self.text("find", "--tag", "sea", code=1)
            self.assertIn("\n1 match\n", "\n" + out)
            self.assertTrue(err.startswith(WAITING), err)
            self.assertIn(" did not answer: ", self.named(err))
            self.assertIn("leaves out its clips", err)
            out, err = self.text("find", "--tag", "sea", "--include-offline", code=1)
            self.assertIn("'NAS' 'day/z.mp4' did not answer revision 1", out)
            self.assertIn("shown as in the last scan", self.named(err))

    def test_redacted_search_shows_no_name(self):
        with self.mounted():
            out, err = self.text("find", "--redact", code=1)
        self.assertEqual(err, WAITING)
        for name in ("NAS", "nas", "footage", "z.mp4"):
            self.assertNotIn(name, out)

    def test_connected_share(self):
        """The other process must find the same as catalog.online()."""
        near, share = ("T", "y/a.mp4", True), ("NAS", "day/z.mp4", True)
        with self.mounted(None):
            self.assertEqual(self.paths("--tag", "sea"), [share, near])
            self.assertEqual(self.paths("--tag", "sea", "--offline-only"), [])
            self.assertEqual(len(self.started), 2)
        away = self.other.with_name("away")
        for name, change in (
            ("another folder", lambda: self.other.mkdir()),
            ("a file", lambda: self.other.write_bytes(b"x")),
            ("a link to the folder", lambda: self.other.symlink_to(away)),
            ("nothing", lambda: None),
        ):
            with self.subTest(name):
                self.other.rename(away)
                change()
                with self.mounted(None):
                    self.assertEqual(self.paths("--tag", "sea"), [near])
                    self.assertEqual(
                        self.paths("--tag", "sea", "--offline-only"), [(*share[:2], False)]
                    )
                if name == "another folder":
                    self.other.rmdir()
                elif name != "nothing":
                    self.other.unlink()
                away.rename(self.other)

    def test_file_with_the_number_of_the_folder_is_offline(self):
        drives, clip = mounts.Drives(self.root), self.other / "day" / "z.mp4"
        number = clip.parent.stat().st_ino
        root = {"name": "NAS", "path": str(clip), "device": SHARE, "inode": clip.stat().st_ino}
        with self.mounted(None):
            self.assertEqual(drives.connected([root]), {"NAS": False})
            root.update(path=str(clip.parent), inode=number)
            self.assertEqual(drives.connected([root]), {"NAS": True})
            drives.end()

    def test_answer_in_two_parts(self):
        """The system can cut the text of an answer anywhere."""
        read = os.read
        with self.mounted(None), patch.object(os, "read", lambda fd, _: read(fd, 7)):
            found = self.paths("--tag", "sea")
        self.assertEqual(found, [("NAS", "day/z.mp4", True), ("T", "y/a.mp4", True)])

    def test_reader_that_fails_is_ended(self):
        drives = mounts.Drives(self.root)
        with self.mounted(), patch.object(mounts.Reader, "receive", side_effect=OSError):
            root = {"name": "NAS", "path": str(self.other), "device": SHARE, "inode": 1}
            self.assertEqual(drives.connected([root]), {"NAS": None})
            self.assertEqual(drives.why(self.other), "the check could not run")
            self.assertIsNone(drives.reader)
            self.started[0].kill.assert_called()
            self.started[0].wait.assert_called()

    def test_another_device_number_is_offline(self):
        self.move_root(SHARE + 1)
        with self.mounted(None):
            words = "--volume", "NAS"
            self.assertEqual(self.paths(*words), [])
            self.assertEqual(self.paths(*words, "--offline-only"), [("NAS", "day/z.mp4", False)])
        self.move_root(SHARE)

    def test_interrupted_scan_needs_no_look(self):
        with self.db:
            self.db.execute("UPDATE roots SET complete=0 WHERE name='NAS'")
        with self.mounted():
            found = self.paths("--volume", "NAS", "--include-offline")
            self.assertEqual(found, [("NAS", "day/z.mp4", False)])
            self.assertEqual(self.started, [])
        with self.db:
            self.db.execute("UPDATE roots SET complete=1 WHERE name='NAS'")

    def test_commands_that_do_not_need_the_share(self):
        """They must not even ask it, so they also do not wait."""
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            db.executemany(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,'x','s',?)",
                [("1", self.z, EVIDENCE), ("2", self.a, EVIDENCE)],
            )
        out = self.home.with_name("out")
        out.mkdir()
        with self.mounted():
            for words in (
                ("find", "--volume", "T"),
                ("find", "--path", "y/a.mp4"),
                ("find", "--search", "y/a"),
                ("decide", self.b, "--later"),
                ("tag", "add", self.b, "--tag", "boat"),
                ("suggestions", "list", "--volume", "T"),
                ("tags", "export", "--volume", "T", "--output", out / "t.json"),
                ("tags", "export", "--clip", self.a, "--output", out / "a.json"),
                (
                    "review",
                    "--volume",
                    "T",
                    "--list",
                    "--evidence",
                    "exact",
                    "--output",
                    out / "r.csv",
                ),
                ("archive", "--favorite", "--volume", "T", "--dest", self.dest, "--preview"),
                ("archive", "--clip", self.a, "--dest", self.dest, "--apply"),
            ):
                with self.subTest(words[:2]):
                    self.invoke(*words)
                    self.assertEqual(self.started, [])
            # The review of saved suggestions does not use the drives at all.
            found = self.invoke("suggestions", "list")["proposals"]
            self.assertEqual({row["path"] for row in found}, {"day/z.mp4", "y/a.mp4"})
            self.assertEqual(self.started, [])
        self.assertEqual((self.dest / "T" / "y" / "a.mp4").read_bytes(), b"a" * 10)
        self.assertEqual(len(list(out.iterdir())), 3)

    def test_undo_needs_only_its_own_volume(self):
        with self.mounted():
            batch = self.invoke("decide", self.b, "--later")["batch"]
            self.assertEqual(self.invoke("tag", "undo", batch, "--apply")["changed"], 1)
            self.assertEqual(self.started, [])
            text = self.invoke("tag", "undo", "f" * 24, code=2)["errors"][0]["error"]
            self.named(text)

    def test_undo_for_a_volume_with_an_interrupted_scan(self):
        """The search does not look at such a volume, but the reason for the refusal does."""
        batch, words = "f" * 24, ("incomplete", "unlisted")
        for case in words:
            with self.db:
                self.db.execute("UPDATE roots SET complete=? WHERE name='NAS'", (case != words[0],))
                if case == "unlisted":
                    self.db.execute("DELETE FROM clips WHERE root='NAS'")
            self.saved = self.rows()
            for more in ((), ("--apply",)):
                with self.subTest(case, more=more), self.mounted():
                    self.assertIn("undo needs", self.refused("tag", "undo", batch, *more))
            with self.subTest(case, more="earlier"), self.mounted():
                text = self.refused("tag", "release", self.z, "--earlier", "--apply")
                self.assertIn("still there", text)

    def test_import_needs_only_volumes_that_can_have_a_clip(self):
        exported = self.home / "t.json"
        self.invoke("tags", "export", "--volume", "T", "--portable", "--output", exported)
        words = "tags", "import", exported, "--match-by-content", "--preview"
        # One clip of T and the one of NAS have equal sizes, and no clip has this content.
        lost = json.loads(exported.read_text())
        row = next(row for row in lost["rows"] if row["path"] == "y/a.mp4")
        row.update(id="0" * 32, sha256="0" * 64)
        with self.db:
            self.db.execute("UPDATE roots SET complete=0 WHERE name='NAS'")
        self.saved = self.rows()
        with self.mounted():
            self.invoke(*words)
            exported.write_text(json.dumps(lost))
            (found,) = self.invoke(*words, code=1)["unclear"]
            self.assertEqual((found["reason"], found["not_connected"]), ("not connected", ["NAS"]))
            self.assertEqual(self.started, [])
            # Such a volume has to be there if a person names it.
            self.assertIn("import needs", self.refused(*words, "--volume", "NAS"))
        with self.db:
            self.db.execute("UPDATE roots SET complete=1 WHERE name='NAS'")
        self.saved = self.rows()
        self.invoke("find", "--path", "y/a.mp4", "--save-as", "one")
        with self.mounted():
            text = self.refused(*words, "--collection", "one")
            self.assertIn("Volume 'NAS' can have the clip of a row.", text)
            row["bytes"], lost["rows"] = 11, [row]
            exported.write_text(json.dumps(lost))
            self.started.clear()
            (found,) = self.invoke(*words, "--collection", "one", code=1)["unclear"]
            self.assertEqual((found["reason"], self.started), ("no match", []))

    def test_keyword_suggestions_leave_out_the_share(self):
        """The model needs the pictures, so a look at the drives comes first."""
        warnings = []
        args = Namespace(command="suggest-tags", volume=None, clip=None)
        with self.mounted(), library.connect(self.home) as db:
            items = suggestions.candidates(self.db, db, args, warnings)
            self.assertEqual([(i["volume"], i["path"]) for i in items], [("T", "y/a.mp4")])
            self.assertIn("leaves out its clips", self.named(warnings[0]))

    def test_commands_that_need_the_share(self):
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            db.execute(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES('1',?,'x','s',?)",
                (self.z, EVIDENCE),
            )
        exported = self.home / "t.json"
        with self.mounted():
            self.invoke("tags", "export", "--volume", "T", "--output", exported)
            for words in (
                ("decide", self.z, "--later"),
                ("tag", "add", self.z, "--tag", "boat"),
                ("tags", "export", "--clip", self.z, "--output", self.home / "z.json"),
                ("tags", "import", exported, "--apply"),
                ("review", "--volume", "NAS", "--list"),
                ("suggestions", "accept", "1", "--apply"),
            ):
                with self.subTest(words[:2]):
                    self.refused(*words)
            self.assertIn("--volume", self.refused("tags", "import", exported, "--preview"))
        self.assertFalse((self.home / "z.json").exists())
        with library.connect(self.home) as db:
            self.assertEqual(db.execute("SELECT state FROM suggestions").fetchone()[0], "pending")

    def test_archive_copies_everything_or_nothing(self):
        with self.mounted():
            for words in (
                ("--favorite",),
                ("--clip", self.z),
                ("--clip", self.a, "--clip", self.z),
            ):
                for mode in ("--preview", "--apply"):
                    with self.subTest(words, mode=mode):
                        text = self.refused("archive", *words, "--dest", self.dest, mode)
                        self.assertIn("Nothing was copied.", text)
                        self.assertIn("use --volume with its name", text)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(list(self.home.glob("archive-*")), [])

    def test_export_names_what_it_leaves_out(self):
        target = self.home / "t.json"
        with self.mounted():
            report = self.invoke("tags", "export", "--output", target, code=1)
            self.assertIn("leaves out its clips", self.named(report["warnings"][0]))
            self.assertEqual(
                {row["volume"] for row in json.loads(target.read_text())["rows"]}, {"T"}
            )
            # Without any row, the share can be the reason.
            words = "export", "selects", "--output", self.home / "s.csv"
            text = self.invoke(*words, code=2)["errors"][0]["error"]
            self.assertIn("Nothing else matched", self.named(text))
        with self.mounted(None):
            text = self.invoke(*words, code=2)["errors"][0]["error"]
            self.assertEqual(text, "Nothing matched the selection.")

    def test_all_shares_together_need_one_wait(self):
        two = self.nas / "two"
        two.mkdir()
        listed = [*self.table().below.values()]
        points = [mount for _, mount in listed] + [mounts.Mount(str(two), SHARE + 1, "nfs")]
        self.table = lambda: mounts.Mounts.ordered(points)
        with self.db:
            self.db.execute("INSERT INTO roots VALUES('TWO',?,?,'5',1,1,0)", (str(two), SHARE + 1))
        with self.mounted(limit=2):
            began = time.monotonic()
            out, err = self.text("catalog", "stats")
            self.assertLess(time.monotonic() - began, 3.5)
            self.assertEqual(len(self.started), 1)
        self.assertEqual(out.count("did not answer"), 2)
        self.assertEqual(err, WAITING)

    def test_silent_share_does_not_hide_a_good_one(self):
        """One other process asks both. The share that answers must count as connected."""
        good = self.home.with_name("good")
        good.mkdir()
        info = good.stat()
        points = [mount for _, mount in self.table().below.values()]
        points.append(mounts.Mount(str(good), 5, "nfs"))
        self.table = lambda: mounts.Mounts.ordered(points)
        roots = [
            {"name": "NAS", "path": str(self.other), "device": SHARE, "inode": "1"},
            {"name": "GOOD", "path": str(good), "device": info.st_dev, "inode": str(info.st_ino)},
        ]
        with self.mounted():
            drives = mounts.Drives(self.home)
            self.assertEqual(drives.connected(roots), {"NAS": None, "GOOD": True})
            self.assertEqual(drives.why(self.other), SILENT)
            self.assertEqual(sorted(self.asked()), sorted([str(self.other), str(good)]))


class DamagedShareTests(ShareCase):
    """The only clip of the share has a damaged catalog entry. Does a command need the share?"""

    def damage(self, column="metadata"):
        """Only a damaged stamp hides the ID of the clip."""
        with self.db:
            self.db.execute(f"UPDATE clips SET {column}='null' WHERE root='NAS'")
        self.saved = self.rows()

    def collect(self, name, *words):
        with library.connect(self.home) as db, db:
            filters = {"tag": ["sea"], **dict(words)}
            db.execute("INSERT INTO collections VALUES(?,?)", (name, json.dumps(filters)))

    def test_share_is_needed_only_if_its_damaged_clip_can_match(self):
        self.damage("stamp")
        for words, needed in {
            ("--tag", "sea"): True,
            ("--choice", "keep"): True,
            ("--tag", "sea", "--min-duration", "0"): True,
            ("--exclude-tag", "sea"): True,
            ("--choice", "reject"): False,
            ("--tag", "sea", "--camera", "x"): False,
            ("--search", "a.mp4"): False,
            ("--volume", "T"): False,
        }.items():
            with self.subTest(words):
                with self.mounted(), redirect_stderr(io.StringIO()):
                    self.started.clear()
                    report = self.invoke("find", *words, code=int(needed))
                    self.assertEqual(len(self.started), int(needed))
                    self.assertEqual("warnings" in report, needed)
                    if needed:
                        (warning,) = report["warnings"]
                        self.assertIn("leaves out its clips", self.named(warning))
                with self.mounted(None):
                    report = self.invoke("find", *words, code=int(needed))
                    self.assertEqual("warnings" in report, needed)
                    if needed:
                        self.assertIn("damaged catalog entry: 'day/z.mp4'", report["warnings"][0])
                # As before, a search leaves out a drive that is not connected.
                with self.mounted(errno.ENOENT):
                    self.assertNotIn("warnings", self.invoke("find", *words))

    def test_last_scan_of_the_share_names_the_damage_too(self):
        self.damage()
        with self.mounted():
            for words in ("--include-offline",), ("--offline-only",):
                report = self.invoke("find", "--tag", "sea", *words, code=1)
                text = " ".join(report["warnings"])
                self.assertIn("did not answer", text)
                if words[0] == "--include-offline":
                    self.assertIn("damaged catalog entry: 'day/z.mp4'", text)
                    self.assertIn(
                        ("day/z.mp4", None), [(i["path"], i["online"]) for i in report["items"]]
                    )
        with self.mounted(None):
            # A connected clip does not belong to this search.
            report = self.invoke("find", "--tag", "sea", "--offline-only")
            self.assertEqual((report["items"], "warnings" in report), ([], False))
        with self.mounted(errno.ENOENT):
            report = self.invoke("find", "--tag", "sea", "--offline-only", code=1)
            self.assertIn("damaged catalog entry: 'day/z.mp4'", report["warnings"][0])

    def test_named_clip(self):
        """It must be readable, also if another filter would leave it out."""
        self.damage()
        self.collect("wet", ("camera", "x"))
        words = "tags", "export", "--output", self.home / "t.json", "--clip", self.z
        for more in (), ("--collection", "wet"):
            with self.subTest(more):
                with self.mounted():
                    self.refused(*words, *more)
                with self.mounted(None):
                    text = self.invoke(*words, *more, code=2)["errors"][0]["error"]
                    self.assertIn("Damaged catalog entry of 'day/z.mp4' on volume 'NAS'", text)
        self.assertFalse((self.home / "t.json").exists())

    def test_archive(self):
        self.damage()
        self.collect("near", ("search", "a.mp4"))
        self.collect("sea")
        words = "archive", "--dest", self.dest, "--apply"
        with self.mounted():
            text = self.refused(*words, "--saved-search", "sea")
            self.assertIn("Nothing was copied.", text)
            self.started.clear()
            self.invoke(*words, "--saved-search", "near")
            self.assertEqual(self.started, [])
        self.assertEqual([path.name for path in self.dest.rglob("*.mp4")], ["a.mp4"])
        with self.mounted(None):
            report = self.invoke(*words, "--saved-search", "sea", "--resume", code=1)
        (warning,) = [line for line in report["warnings"] if "'day/z.mp4'" in line]
        self.assertTrue(warning.endswith("then repeat this command with --resume."), warning)

    def test_export_says_how_to_repeat_it(self):
        self.collect("sea")
        words = "tags", "export", "--collection", "sea", "--output"
        again = "then repeat this command with another file name for --output."
        with self.mounted():
            (warning,) = self.invoke(*words, self.home / "1.json", code=1)["warnings"]
            self.assertTrue(self.named(warning).endswith("Connect it again, " + again), warning)
        self.damage()
        with self.mounted(None):
            (warning,) = self.invoke(*words, self.home / "2.json", code=1)["warnings"]
            self.assertTrue(warning.endswith("Scan 'NAS' again, " + again), warning)


class SelectionTests(ShareCase):
    """A saved search has clips of both volumes, and one of them cannot be read."""

    collect, damage = DamagedShareTests.collect, DamagedShareTests.damage

    def revisions(self):
        with library.connect(self.home) as db:
            return [tuple(row) for row in db.execute("SELECT * FROM library ORDER BY id")]

    def test_change_of_a_selection_is_never_partial(self):
        self.collect("sea")
        before = self.revisions()
        for words in (
            ("tag", "add", "--tag", "q"),
            ("tag", "merge", "--rename", "sea", "lake"),
            ("tag", "release"),
            ("decide", "--later"),
        ):
            for more in ("--apply", "--preview"):
                with self.subTest(words, more=more), self.mounted():
                    text = self.refused(*words, "--collection", "sea", more)
                    self.assertIn("Connect it again", text)
                    self.assertIn("Nothing was changed.", text)
                    self.assertIn("use --volume with its name", text)
                    self.assertEqual(self.revisions(), before)
        add = "tag", "add", "--tag", "q", "--collection", "sea", "--apply"
        with self.mounted():
            self.started.clear()
            report = self.invoke(*add, "--volume", "T")
            self.assertEqual((report["changed"], self.started), (1, []))

    def test_saved_volume_gets_no_advice_that_is_refused(self):
        """Another --volume is refused for this search, so the text must not ask for one."""
        self.collect("nas", ("volume", "NAS"))
        exported = self.home / "t.json"
        self.invoke("tags", "export", "--volume", "T", "--output", exported)
        for words, nothing in {
            ("tag", "add", "--tag", "q", "--apply", "--collection", "nas"): "Nothing was changed.",
            ("decide", "--later", "--apply", "--collection", "nas"): "Nothing was changed.",
            ("tags", "import", exported, "--apply", "--collection", "nas"): "Connect it again",
            ("archive", "--dest", self.dest, "--saved-search", "nas"): "Nothing was copied.",
            ("archive", "--dest", self.dest, "--collection", "nas"): "Nothing was copied.",
        }.items():
            for more in ((), ("--volume", "NAS")):
                with self.subTest(words, more=more), self.mounted():
                    text = self.refused(*words, *more)
                    self.assertIn(nothing, text)
                    self.assertNotIn("--volume with its name", text)

    def test_empty_result_names_every_reason(self):
        self.collect("sea")
        self.collect("z", ("search", "z.mp4"))
        self.collect("all", ("tag", []))
        target = self.home / "t.json"
        words = "tags", "export", "--output", target, "--collection"

        def reasons(name):
            text = self.invoke(*words, name, code=2)["errors"][0]["error"]
            self.assertTrue(text.startswith("Nothing else matched the selection. "), text)
            self.assertFalse(target.exists())
            # Without a file, the same name works again.
            self.assertNotIn("another file name", text)
            return "did not answer" in text, "damaged catalog entry" in text

        with self.mounted():
            self.assertEqual(reasons("z"), (True, False))
            with self.db:
                self.db.execute("UPDATE clips SET metadata='null' WHERE path='y/a.mp4'")
            self.assertEqual(reasons("sea"), (True, True))
            # The other clips match, but they have no ranges.
            ranges = "export", "selects", "--output", target, "--collection", "all"
            text = self.invoke(*ranges, code=2)["errors"][0]["error"]
            self.assertIn("did not answer", text)
            self.assertIn("damaged catalog entry", text)
        self.damage()
        with self.mounted(None):
            self.assertEqual(reasons("z"), (False, True))

    def test_saved_search_with_the_clips_of_the_last_scan(self):
        self.collect("all", ("include_offline", True))
        target = self.home / "t.json"
        with self.mounted():
            report = self.invoke(
                "tags", "export", "--collection", "all", "--output", target, code=1
            )
        (warning,) = report["warnings"]
        self.assertIn("Its clips are shown as in the last scan", self.named(warning))
        self.assertNotIn("leaves out", warning)
        rows = json.loads(target.read_text())["rows"]
        self.assertEqual({row["volume"] for row in rows}, {"NAS", "T"})

    def test_named_clip_that_a_search_for_other_drives_leaves_out(self):
        self.damage()
        self.collect("away", ("offline_only", True))
        words = "--collection", "away", "--clip", self.z, "--output", self.home / "t.json"
        with self.mounted(None):
            text = self.invoke("tags", "export", *words, code=2)["errors"][0]["error"]
        self.assertIn("Damaged catalog entry of 'day/z.mp4' on volume 'NAS'", text)

    def test_damage_that_the_search_does_not_match(self):
        with self.db:
            self.db.execute("UPDATE clips SET metadata='null' WHERE path='y/b.mp4'")
        with self.mounted():
            # Another clip of the volume is in the result, so the list can lack this one.
            report = self.invoke("find", "--choice", "keep", "--volume", "T", code=1)
            self.assertIn("damaged catalog entry: 'y/b.mp4'", report["warnings"][0])
            self.assertNotIn("warnings", self.invoke("find", "--camera", "x", "--volume", "T"))
            # Damaged labels can say anything, so they count without a result too.
            with library.connect(self.home) as db, db:
                db.execute("UPDATE library SET data='null' WHERE id=?", (self.a,))
            report = self.invoke("find", "--camera", "x", "--volume", "T", code=1)
            self.assertEqual(report["items"], [])
            self.assertIn("damaged labels: 'y/a.mp4'", report["warnings"][0])


class MarkTests(ShareCase):
    """Marks are about saved files, so they stay in reach while a share does not answer."""

    def mark(self, volume, path, state, saved=None):
        """Save a Keep mark on a file. The path can differ from the one in the list."""
        root = self.db.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
        key = f"{path}{volume}".encode().hex().ljust(64, "0")[:64]
        evidence = {
            "root": {k: root[k] for k in ("name", "path", "device", "inode")},
            "item": {"cards": [{"id": "c", "interval": [0, 1]}]},
            "sources": {"c": {"path": saved or path, "source": "original", "stamp": state}},
        }
        review.Decisions(self.home)
        with library.connect(self.home) as db, db:
            db.execute("INSERT INTO marks(segment,revision,choice) VALUES(?,1,'keep')", (key,))
            context = key, volume, json.dumps(evidence)
            db.execute("INSERT INTO mark_context VALUES(?,?,?)", context)
        return "mark-" + key[:32]

    def shown(self, *words):
        """Run a command for people. It must name the share and not wait twice."""
        self.started.clear()
        text, _ = self.text(*words)
        self.assertLessEqual(len(self.started), 1)
        self.assertNotIn("not connected", text)
        self.assertNotIn("damaged", text)
        return text

    def test_mark_on_the_share_under_another_path(self):
        # The saved state differs from the one in the catalog, so only a look at the drive helps.
        state = json.loads(self.stamp(SHARE))
        state[4] -= 1
        uid = self.mark("NAS", "day/z.mp4", json.dumps(state), "old/z.mp4")
        unknown = "No answer came from 'NAS', so pyvidsort cannot tell which clips this mark"
        with self.mounted():
            self.assertIn(unknown, self.shown("history", "--marks"))
            text = self.shown("tag", "release", uid)
            self.assertIn(unknown, text)
            self.assertIn("The drive did not answer, so this is what the last scan found.", text)
            (mark,) = self.invoke("history", "--marks")["marks"]
            self.assertEqual((mark["protects"], mark["unanswered"]), (None, ["NAS"]))
            mark = self.invoke("tag", "release", uid, "--apply")["mark"]
            self.assertIsNone(mark["online"])
            self.assertEqual(self.invoke("history", "--marks")["marks"], [])
            batch = shlex.split(mark["command"])[3]
            self.assertIn("Set again", self.shown("tag", "undo", batch, "--apply"))
        with self.mounted(None):
            (mark,) = self.invoke("history", "--marks")["marks"]
            self.assertEqual(mark["protects"], [])
            self.assertNotIn("unanswered", mark)
            self.assertIs(self.invoke("tag", "release", uid)["mark"]["online"], True)
        with self.mounted(errno.ENOENT):
            self.assertIs(self.invoke("tag", "release", uid)["mark"]["online"], False)

    def test_mark_of_this_drive_on_a_file_that_the_share_lists(self):
        self.relate()
        self.saved = self.rows()
        state = catalog.stamp((self.root / "x" / "a.mp4").stat())
        uid = self.mark("T", "x/a.mp4", state)
        with self.mounted():
            text = self.shown("tag", "release", uid)
            self.assertIn("cannot tell whether this mark blocks cleanup in other volumes", text)
            self.assertIn("It blocks the cleanup of: 'x/a.mp4'", text)
        with self.mounted(None):
            (mark,) = self.invoke("history", "--marks")["marks"]
            self.assertEqual(mark["protects_elsewhere"], [])

    def test_quarantine_of_the_share(self):
        """The journal entry of NAS names the file of the mark, so the check has to look."""
        state = catalog.stamp((self.root / "x" / "a.mp4").stat())
        uid = self.mark("T", "x/a.mp4", state)
        record = {"state": "applied", "id": "e" * 32, "cuts": [], "output": None}
        target = "applied", "day/copy.mp4", json.loads(self.stamp(SHARE, self.root / "x" / "a.mp4"))
        entries = lambda _, place: [record] if place["name"] == "NAS" else []
        with (
            patch("pyvidsort.quarantine.journal_volume", lambda root: root),
            patch("pyvidsort.quarantine.operations", entries),
            patch("pyvidsort.purge.purge_target", return_value=target),
            patch("pyvidsort.purge.earlier_states", return_value=[]),
            self.mounted(),
        ):
            text = self.shown("tag", "release", uid)
            self.assertIn("cannot tell whether a clip in quarantine needs this mark", text)
            self.assertNotIn("in other volumes", text)


class OutputFolderTests(ShareCase):
    """A new file must not land in a volume. Look at a share only if it can be this drive."""

    def overlapping(self, path, **options):
        found = review.overlapping(self.db, path, "Volume {} can contain it.", **options)
        return [name for name, _ in found]

    def test_folders_of_this_drive(self):
        with self.mounted():
            for both in (False, True):
                self.assertEqual(self.overlapping(self.root / "x" / "new", both=both), ["T"])
                self.assertEqual(self.overlapping(self.dest, both=both), [])
            self.assertEqual(self.overlapping(self.root.parent), [])
            # The share is mounted below this folder.
            self.assertEqual(self.overlapping(self.root.parent, both=True), ["NAS", "T"])
            self.assertEqual(self.started, [])

    def test_name_alone_is_enough(self):
        """A folder that is away has no number, and without a list of mounts it is not read here."""
        self.root.rename(self.root.with_name("away"))
        with self.mounted():
            self.assertEqual(self.overlapping(self.root / "new"), ["T"])
        self.root.with_name("away").rename(self.root)
        with (
            patch.object(mounts, "table", lambda: None),
            patch.object(mounts, "Reader", side_effect=OSError),
        ):
            with self.db:
                self.db.execute("UPDATE roots SET name='A' WHERE name='T'")
            with self.assertRaisesRegex(Blocked, "Volume 'NAS' can contain it"):
                self.overlapping(self.root / "x")

    def test_link_on_the_share_to_this_drive(self):
        """The volume saved the number of this drive, so its folder can be a link to it."""
        self.link(self.home.with_name("work"))
        own = os.lstat(self.home).st_dev
        self.move_root(own)
        words = "tags", "export", "--volume", "T", "--output", self.home / "t.json"
        with self.mounted(None):
            self.assertEqual(self.overlapping(self.home / "new"), ["NAS"])
            text = self.invoke(*words, code=2)["errors"][0]["error"]
            self.assertIn("Use a separate output directory", text)
        with self.mounted():
            (error,) = self.invoke(*words, code=2)["errors"]
            self.assertIn("Volume 'NAS' can contain the folder", self.named(error["error"]))
            words = "archive", "--clip", self.a, "--dest", self.dest
            (error,) = self.invoke(*words, code=2)["errors"]
            self.assertIn("Volume 'NAS' can overlap the archive", self.named(error["error"]))
            args = ["review", "--volume", "T", "--list", "--evidence", "exact", "--output"]
            (error,) = self.invoke(*args, self.home / "r.json", code=2)["errors"]
            self.assertIn("contain the folder of the report", self.named(error["error"]))
        self.assertFalse((self.home / "t.json").exists() or (self.home / "r.json").exists())
        self.move_root(SHARE)

    def test_archive_folder_above_a_volume_under_another_path(self):
        """A second mount shows the parent of the volume. Only the numbers show the overlap."""
        top, second = self.home.with_name("top"), self.home.with_name("second")
        (top / "drive").mkdir(parents=True)
        second.symlink_to(top)
        for path in (top, second):
            with self.db:
                self.db.execute("UPDATE roots SET path=? WHERE name='T'", (str(path / "drive"),))
            with self.subTest(path.name), self.mounted():
                self.assertEqual(self.overlapping(top, both=True), ["T"])
                self.assertEqual(self.overlapping(top), [])
                with self.assertRaisesRegex(Stale, "'T' at "):
                    archive.destination(self.db, self.home, top)

    def test_archive_refuses_a_scanned_folder(self):
        with self.mounted():
            for folder in (self.root / "x", self.root.parent):
                with self.subTest(folder.name), self.assertRaisesRegex(Stale, "overlap|separate"):
                    archive.destination(self.db, self.home, folder)
            self.assertEqual(
                archive.destination(self.db, self.home, self.dest).directory, self.dest
            )
            self.assertEqual(self.started, [])

    def test_web_with_an_archive_folder(self):
        from pyvidsort.cli import run

        for mode in ("--library", "--workspace"):
            with self.subTest(mode), self.mounted():
                words = ["web", "--volume", "T", mode, "--archive-dest", str(self.dest)]
                run(parser().parse_args([*words, "--work-dir", str(self.home)]))
                self.assertEqual(self.started, [])


class PageTests(ShareCase):
    def open(self, volume="T"):
        with redirect_stderr(io.StringIO()):
            self.page = Library(Session.recovery(self.db, self.home, volume))
        return self.page

    def request(self, action, **fields):
        self.errors = io.StringIO()
        with redirect_stderr(self.errors):
            return self.page.request({"action": action, **fields})

    def states(self, **fields):
        result = self.request("find", all=True, **fields)
        self.warnings = result["warnings"]
        return {(i["volume"], i["online"], i["editable"]) for i in result["items"]}

    def test_other_volumes_stay_usable(self):
        with self.mounted():
            self.open()
            self.request("find")
            self.assertEqual(self.started, [])
            silent = {("T", True, True), ("NAS", None, False)}
            self.assertEqual(self.states(), silent)
            self.named(self.warnings[0])
            self.assertIn("shown as in the last scan", self.warnings[0])
            # The next searches do not wait again, and ask nothing new.
            with patch.object(mounts, "LIMIT", 60), patch.object(mounts, "PATIENCE", 30):
                began = time.monotonic()
                for _ in range(3):
                    self.assertEqual(self.states(), silent)
                    self.named(self.warnings[0])
                self.assertIn("image", self.request("reference", id=self.z))
                self.request("origins", id=self.z, revision=1)
                card = self.request("open", id=self.a)["card"]
                self.assertEqual(card["path"], "y/a.mp4")
                self.assertLess(time.monotonic() - began, 5)
            self.assertEqual((len(self.started), len(self.asked())), (1, 1))
            self.page = None

    def test_share_that_comes_back(self):
        """The late answer ends the silence. The page then asks again."""
        with self.mounted(1.0, limit=0.3):
            self.open()
            self.assertIn(("NAS", None, False), self.states())
            self.assertIn(("NAS", None, False), self.states())
            time.sleep(1.2)
            with patch.object(mounts, "LIMIT", 10):
                self.assertIn(("NAS", True, False), self.states())
            self.assertEqual(self.warnings, [])
            self.assertEqual((len(self.started), len(self.asked())), (1, 2))
            self.page = None

    def test_new_mount_at_the_same_path(self):
        """After umount -l, the old mount never answers. The page must see the new one."""
        with self.mounted():
            self.open()
            self.assertIn(("NAS", None, False), self.states())
            old, count = mounts.table, len(self.asked())
            points = [mount for _, mount in self.table().below.values()]
            points += [mounts.Mount(str(self.nas), SHARE, "nfs")]
            with patch.object(mounts, "table", lambda: mounts.Mounts.ordered(points)):
                self.states()
                self.assertEqual(len(self.asked()), count + 1)
                # This one is silent too, so again only one search waits.
                self.states()
                self.assertEqual(len(self.asked()), count + 1)
            self.assertIs(mounts.table, old)
            self.page = None

    def test_reader_that_ended_is_replaced(self):
        with self.mounted():
            self.open()
            self.states()
            self.started[0].kill()
            self.started[0].wait()
            self.assertEqual(self.states(), {("T", True, True), ("NAS", None, False)})
            self.assertEqual(len(self.started), 2)
            self.page = None

    def test_page_of_the_silent_volume_itself(self):
        with self.mounted():
            self.open("NAS")
            result = self.request("find")
            self.assertEqual([i["online"] for i in result["items"]], [None])
            for action, fields in (
                ("open", {"id": self.z}),
                ("choice", {}),
                ("storage", {"goal": "1", "evidence": "exact"}),
                ("find", {"resume": {"id": self.z, "revision": 1, "seek": 0}}),
            ):
                with self.subTest(action), self.assertRaises(Blocked) as caught:
                    self.request(action, **fields)
                self.named(str(caught.exception))
            caught = None
            self.page = None


class RefusalTests(unittest.TestCase):
    """T contains the folder v, and N is this folder. N has a mark on the clip v/b.mp4."""

    base = test_marks.MarkTests
    for name in ("start", "set_duration", "seen_scan", "mark", "decide", "invoke", "queue"):
        locals()[name] = getattr(base, name)
    for name in ("begin", "scan", "terminal", "freeze", "sql", "setUp"):
        locals()[name] = getattr(base, name)
    del base, name

    def overlap(self):
        self.invoke("scan", self.root / "v", "--volume", "N", "--profile", "inventory")
        self.mark("keep", "b.mp4", volume="N")
        self.decide("T", "v/b.mp4", "--reject")

    def error(self):
        (error,) = self.freeze(code=2)["errors"]
        self.assertEqual(
            (error["cause"], error["volume"], error["folder"]),
            ("overlap", "N", str(self.root / "v")),
        )
        return error["error"]

    def test_every_printed_command_names_the_work_folder(self):
        self.overlap()
        text = self.error()
        self.assertIn("That volume also has a mark on this file.", text)
        lines = [line for line in text.splitlines() if "pyvidsort " in line]
        self.assertEqual(len(lines), 4, text)
        for line in lines:
            words = shlex.split(line[line.index("pyvidsort ") :])
            self.assertEqual(words[-2:], ["--work-dir", str(self.home)], line)
        self.assertNotIn("Add the --work-dir option", text)
        release = next(line for line in lines if "tag release" in line)
        self.assertIn("Ends: ", self.terminal(*shlex.split(release)[1:]))

    def test_damaged_entry_of_the_other_volume(self):
        """It must not hide the overlap, the mark and the clip that both volumes list."""
        self.overlap()
        whole = self.error()
        for path, change in (
            ("a.mp4", "stamp='broken'"),
            ("a.mp4", "stamp=X'FF'"),
            ("b.mp4", "stamp='broken'"),
        ):
            with self.subTest(path, change=change):
                kept = self.db.execute("SELECT * FROM clips WHERE root='N'").fetchall()
                with self.db:
                    self.db.execute(f"UPDATE clips SET {change} WHERE root='N' AND path=?", (path,))
                text = self.error()
                self.assertIn("Volume 'N' has a damaged catalog entry. Scan it again", text)
                self.assertIn("That volume also has a mark on this file.", text)
                self.assertEqual("--path b.mp4" in text, path != "b.mp4")
                self.assertIn(f"  pyvidsort scan {self.root / 'v'} ", text)
                with self.db:
                    self.db.execute("DELETE FROM clips WHERE root='N'")
                    marks = ",".join("?" * len(kept[0]))
                    self.db.executemany(f"INSERT INTO clips VALUES({marks})", map(tuple, kept))
        self.assertEqual(self.error(), whole)

    def test_damaged_entry_keeps_the_subfolders_of_the_scan(self):
        """Without -r, the printed scan would stop, because clips would leave the list."""
        self.overlap()
        (self.root / "v" / "deep").mkdir()
        (self.root / "v" / "deep" / "d.mp4").write_bytes(b"deep")
        self.invoke("scan", self.root / "v", "-r", "--volume", "N", "--profile", "inventory")
        with self.db:
            self.db.execute("UPDATE clips SET stamp='' WHERE root='N' AND path='deep/d.mp4'")
        self.assertIn(f"  pyvidsort scan {self.root / 'v'} -r --volume N", self.error())

    def test_damaged_mark_of_the_other_volume(self):
        """The refusal stays the one about the overlap, only without the mark."""
        self.overlap()
        self.sql("UPDATE mark_context SET evidence='{}'")
        text = self.error()
        self.assertIn("Volume 'N' can hold or protect it too.", text)
        self.assertNotIn("a mark on this file", text)

    def test_only_the_same_clip_is_looked_up(self):
        """Another clip of the other volume comes first in the alphabet."""
        self.overlap()
        (find,) = re.findall("pyvidsort find .*", self.error())
        self.assertIn("--path b.mp4", find)

    def test_way_without_the_share(self):
        text = str(review.no_answer({"name": "N", "path": "/n"}, "Reason.", "no answer"))
        for part in ("disconnect it", "pyvidsort catalog retire", "holds and marks still protect"):
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
