"""A report says why it leaves clips out, whether copies of them exist and what a limit cut off."""

import base64
import importlib.util
import io
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unicodedata
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import patch

from pyvidsort import batch, catalog, cli, duplicates, media, priority, scan, visual
from pyvidsort.cli import parser
from pyvidsort.resources import Budget, BudgetReached
from tests import test_plan_refusals as refusals
from tests.test_inventory import snapshot

if importlib.util.find_spec("numpy"):
    from pyvidsort import redundancy
    from tests.test_redundancy import clip, frames
else:
    redundancy = None

HOLD, CARD = "creator hold", "camera structure or possible span"
ODD_NAME = "x\x1b[31m\n\u202e.mp4"
NOTE = "do not name your work directory. Add --work-dir"
SUGGESTED = re.compile(r"pyvidsort (?:find|duplicates|redundancy) --volume.*")


class Reports(refusals.Commands):
    volume = "SHOOT"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "work"
        self.root = self.home.parent / "media"
        self.root.mkdir()

    def report(self, *args, code=0):
        """Return the report. The messages about the progress follow it."""
        words = args if "--redact" in args else (*args, "--json")
        return json.loads(self.terminal(*words, code=code).partition("\n")[0])

    def write(self, *names, data=b"clip", folder=None):
        for name in names:
            path = (folder or self.root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def volumes(self, **files):
        """Scan one folder for each volume. Its files are paths and their content."""
        roots = []
        for volume, contents in files.items():
            roots.append(self.home.parent / volume)
            for name, data in contents.items():
                self.write(name, data=data, folder=roots[-1])
            self.terminal("scan", roots[-1], "-r", "--volume", volume)
        return roots

    def keep(self, *names, volume="SHOOT"):
        for name in names:
            (item,) = self.report("find", "--volume", volume, "--path", name)["items"]
            self.terminal("decide", item["id"], "--keep")

    def exact(self, *args, volume="SHOOT", code=0):
        """Return the report and its text. Both must leave the sources as they are."""
        words = ("duplicates", "--volume", volume, *args)
        before = snapshot(self.root)
        data, text = self.report(*words, code=code), self.terminal(*words, code=code)
        self.assertEqual(snapshot(self.root), before)
        return data, text

    def assert_safe(self, data):
        """No excluded clip is in a group, and no field of the explanation counts bytes."""
        grouped = {p for g in data["groups"] for p in [g["keeper"], *g["copies"]]}
        self.assertFalse(grouped & set(data["excluded"]))
        self.assertEqual(
            data["logical_potential_bytes"],
            sum(g["logical_potential_bytes"] for g in data["groups"]),
        )
        for entry in data.get("excluded_copies", []):
            self.assertFalse([key for key in entry if "potential" in key or "bytes" in key], entry)


class ExcludedClips(Reports, unittest.TestCase):
    def test_kept_clip_leads_its_group_and_never_counts(self):
        self.write("a.mp4", "x/a.mp4", "y/a.mp4")
        self.scan()
        self.keep("a.mp4")
        data, text = self.exact()
        self.assert_safe(data)
        (group,) = data["groups"]
        self.assertEqual((group["keeper"], group["copies"]), ("x/a.mp4", ["y/a.mp4"]))
        self.assertEqual(data["logical_potential_bytes"], 4)
        self.assertEqual(data["exclusions"], {HOLD: 1})
        (entry,) = data["excluded_copies"]
        self.assertEqual(entry["excluded"], [{"path": "a.mp4", "reasons": [HOLD]}])
        self.assertEqual(entry["identical"], [{"path": "x/a.mp4"}, {"path": "y/a.mp4"}])
        self.assertEqual(entry["group_id"], group["group_id"])
        self.assertIn(
            "Keep 'a.mp4' (excluded: creator hold)\n"
            "  Identical: 'x/a.mp4' (kept, first path alphabetically)\n"
            "  Identical: 'y/a.mp4'\n"
            "  Potential bytes count 1 of these files.\n"
            "1 verified groups, 1 excluded, 4 potential bytes\n"
            "  1 excluded: creator hold\n",
            text,
        )

    def test_two_kept_clips_do_not_look_like_no_copies(self):
        self.write("a.mp4", "x/a.mp4", "y/a.mp4")
        self.write("alone.mp4", data=b"another recording")
        self.scan()
        self.keep("a.mp4", "x/a.mp4", "alone.mp4")
        data, text = self.exact()
        self.assert_safe(data)
        self.assertEqual((data["groups"], data["logical_potential_bytes"]), ([], 0))
        check = data["excluded_check"]
        self.assertEqual(check["with_copy"], ["a.mp4", "x/a.mp4"])
        self.assertEqual((check["without_copy"], check["not_compared"]), (["alone.mp4"], {}))
        self.assertIn(
            "Keep 'a.mp4' (excluded: creator hold)\n"
            "  Identical: 'x/a.mp4' (excluded: creator hold)\n"
            "  Identical: 'y/a.mp4'\n"
            "  Potential bytes count none of these files.\n"
            "0 verified groups, 3 excluded, 0 potential bytes\n"
            "  3 excluded: creator hold\n",
            text,
        )
        self.assertIn("With an identical copy on this volume: 2 of 3\n  Without one: 1\n", text)
        # The next step names the copy that has no mark yet.
        (command,) = SUGGESTED.findall(text)
        self.assertIn("'y/a.mp4'", self.follow(command, preview=False, named=False))
        # The report shows no full path, so it says once what the command needs here.
        self.assertEqual(text.count(NOTE), 1)
        self.assertNotIn("--work-dir /", text)
        self.assertNotIn(NOTE, self.exact("--skip-excluded")[1])
        self.usual = self.home
        self.assertNotIn(NOTE, self.exact()[1])

    def test_card_is_checked_against_another_volume_without_a_saving(self):
        card, _ = self.volumes(
            CARD={"DCIM/clip.mp4": b"take 1", "DCIM/left.mp4": b"take 2"},
            BACKUP={"clip.mp4": b"take 1", "else.mp4": b"take 3"},
        )
        before = snapshot(card)
        data, text = self.exact(volume="CARD")
        self.assertEqual(data["exclusions"], {CARD: 2})
        self.assertEqual(data["excluded_check"]["without_copy"], ["DCIM/clip.mp4", "DCIM/left.mp4"])
        self.assertIn("scan it and add --keeper-volume with its name", text)
        data, text = self.exact("--keeper-volume", "BACKUP", volume="CARD")
        self.assert_safe(data)
        self.assertEqual((data["groups"], data["logical_potential_bytes"]), ([], 0))
        (entry,) = data["excluded_copies"]
        self.assertEqual(
            entry["excluded"], [{"volume": "CARD", "path": "DCIM/clip.mp4", "reasons": [CARD]}]
        )
        self.assertEqual(entry["identical"], [{"volume": "BACKUP", "path": "clip.mp4"}])
        # The chosen volume has the copy to keep.
        self.assertIn(
            "Keep [BACKUP] 'clip.mp4' (preferred volume)\n"
            "  Identical: [CARD] 'DCIM/clip.mp4' (excluded: camera structure or possible span)\n"
            "  Potential bytes count none of these files.\n",
            text,
        )
        self.assertNotIn("Keep [CARD]", text)
        self.assertEqual(snapshot(card), before)

    def check(self, *args, volume="CARD", keeper="VAULT", code=0):
        data, text = self.exact("--keeper-volume", keeper, *args, volume=volume, code=code)
        self.assert_safe(data)
        listed = [row["path"] for row in self.report("find", "--volume", volume)["items"]]
        check = data["keeper_check"]
        parts = [check["with_copy"], check["without_copy"], list(check["not_compared"])]
        # Each video is in exactly one part.
        self.assertEqual(sorted(path for part in parts for path in part), sorted(listed))
        self.assertIn(f"copy on [{keeper}]: {len(parts[0])} of {len(listed)}\n", text)
        return data, text, parts

    def test_card_check_names_each_video_without_a_copy(self):
        for number, folder in enumerate(("DCIM", "CONTENTS/CLIPS001")):
            card, vault = f"CARD{number}", f"VAULT{number}"
            with self.subTest(folder=folder):
                self.volumes(
                    **{
                        card: {f"{folder}/a.mp4": b"take 1", "loose.mp4": b"another take"},
                        vault: {"a.mp4": b"take 1"},
                    }
                )
                words = ("duplicates", "--volume", card, "--keeper-volume", vault)
                self.assertIn("'loose.mp4'", self.terminal(*words))
                _, text, parts = self.check(volume=card, keeper=vault)
                self.assertEqual(parts, [[f"{folder}/a.mp4"], ["loose.mp4"], []])
                self.assertIn("  Without one: 1 · 'loose.mp4'\n", text)
                self.assertIn("does not mean that you can erase a card", text)
                # The other direction says what it covers, and how to check the card.
                _, text, parts = self.check(volume=vault, keeper=card)
                self.assertEqual(parts, [["a.mp4"], [], []])
                self.assertNotIn("Keep [" + vault, text)
                self.assertIn(f"This says nothing about other videos on [{card}].", text)
                (command,) = SUGGESTED.findall(text)
                self.assertEqual(text.count(NOTE), 1)
                self.assertIn(
                    "Without one: 1 · 'loose.mp4'", self.follow(command, preview=False, named=False)
                )

    def test_check_counts_ordinary_and_excluded_copies_on_both_sides(self):
        self.volumes(
            CARD={
                "DCIM/both.mp4": b"in two camera folders",
                "DCIM/lost.mp4": b"take 4",
                "group.mp4": b"in a verified group",
                "held.mp4": b"held on the other volume",
                "same size.mp4": b"take 5",
                "twice.mp4": b"two copies on the card only",
                "x/twice.mp4": b"two copies on the card only",
            },
            VAULT={
                "DCIM/both.mp4": b"in two camera folders",
                "group.mp4": b"in a verified group",
                "held.mp4": b"held on the other volume",
                "other.mp4": b"take 6",
            },
        )
        self.keep("held.mp4", volume="VAULT")
        data, text, parts = self.check()
        self.assertEqual(parts[0], ["DCIM/both.mp4", "group.mp4", "held.mp4"])
        self.assertEqual(parts[1], ["DCIM/lost.mp4", "same size.mp4", "twice.mp4", "x/twice.mp4"])
        self.assertEqual(len(data["groups"]), 2)
        self.assertIn("Keep [VAULT] 'held.mp4' (preferred volume, excluded: creator hold)", text)

    def test_long_list_of_videos_without_a_copy_is_shortened_in_the_text_only(self):
        names = [f"{n:02}.mp4" for n in range(14)]
        self.volumes(CARD={name: name.encode() for name in names}, VAULT={"a.mp4": b"take"})
        _, text, parts = self.check()
        self.assertEqual(parts, [[], names, []])
        self.assertIn("  Without one: 14 · '00.mp4', '01.mp4'", text)
        self.assertIn("'09.mp4' and 4 more\n", text)
        words = ("duplicates", "--volume", "CARD", "--keeper-volume", "VAULT", "--redact")
        shown = self.report(*words)
        self.assertEqual(
            shown["keeper_check"], {"with_copy": 0, "without_copy": 14, "not_compared": 0}
        )
        self.assertNotIn("CARD", json.dumps(shown))

    def test_video_that_was_not_compared_never_counts_as_copied(self):
        card, vault = self.volumes(
            CARD={
                "DCIM/live.mp4": b"grows",
                "DCIM/live.mp4.part": b"",
                "gone.mp4": b"alone, and gone since the scan",
                "new.mp4": b"alone, and changed since the scan",
                "a.mp4": b"take 1",
                "b.mp4": b"a second take",
            },
            VAULT={"a.mp4": b"take 1", "b.mp4": b"a second take"},
        )
        (card / "gone.mp4").unlink()
        (card / "new.mp4").write_bytes(b"new")
        (vault / "b.mp4").write_bytes(b"changed")
        data, text, parts = self.check(code=1)
        self.assertEqual(parts[:2], [["a.mp4"], []])
        self.assertEqual(
            data["keeper_check"]["not_compared"],
            {
                "DCIM/live.mp4": "possible active recording",
                "b.mp4": "a file of the same size was not compared",
                "gone.mp4": "could not be read",
                "new.mp4": "could not be read",
            },
        )
        self.assertEqual(
            {error["path"] for error in data["errors"]},
            {"[VAULT] b.mp4", "[CARD] gone.mp4", "[CARD] new.mp4"},
        )
        self.assertIn("  Not compared, so a copy is not certain: 4 (", text)

    def reads(self, *words, then=None, at=0, code=0):
        """Return the report and the number of reads. Change the drive after one of the reads."""
        read, count = duplicates.read, 0

        def counting(*args):
            nonlocal count
            data = read(*args)
            count += 1
            if then and count == at:
                then()
            return data

        with patch.object(duplicates, "read", counting):
            return self.report(*words, code=code), count

    def alter(self, file, content):
        file.unlink() if content is None else file.write_bytes(content)

    def each_change(self, changes, words, check):
        """Change one file after each single read of the comparison, and check the report.

        A long read gives the same time to a person or to another program.
        """
        base = self.home.parent
        reads = self.reads(*words)[1]
        self.assertGreater(reads, 4)
        for volume, name in changes:
            file = base / volume / name
            data = file.read_bytes()
            for change in ("removed", "overwritten"):
                content = None if change == "removed" else data[::-1]
                for at in range(1, reads + 1):
                    with self.subTest(file=f"{volume}/{name}", change=change, at=at):
                        then = partial(self.alter, file, content)
                        check(volume, name, self.reads(*words, then=then, at=at, code=1)[0])
                    file.write_bytes(data)
                    self.terminal("scan", base / volume, "-r", "--volume", volume)

    def test_file_that_changes_during_the_comparison_never_counts_as_copied(self):
        self.volumes(
            CARD={"a.mp4": b"take 1", "DCIM/b.mp4": b"a second take", "c.mp4": b"alone"},
            VAULT={"a.mp4": b"take 1", "b.mp4": b"a second take"},
        )

        def check(volume, name, data):
            clip, other = "a.mp4", "DCIM/b.mp4"
            if name != "a.mp4":
                clip, other = other, clip
            check = data["keeper_check"]
            self.assertEqual((check["with_copy"], check["without_copy"]), ([other], ["c.mp4"]))
            self.assertEqual(list(check["not_compared"]), [clip])
            self.assertEqual([e["path"] for e in data["errors"]], [f"[{volume}] {name}"])
            grouped = other == "a.mp4"
            self.assertEqual(len(data["groups"]), grouped)
            self.assertEqual(data["logical_potential_bytes"], 6 * grouped)
            self.assertEqual(len(data["excluded_copies"]), not grouped)
            self.assertFalse(data["complete"])

        files = {"VAULT": ("a.mp4", "b.mp4"), "CARD": ("a.mp4", "DCIM/b.mp4")}
        changes = [(volume, name) for volume, names in files.items() for name in names]
        words = ("duplicates", "--volume", "CARD", "--keeper-volume", "VAULT")
        self.each_change(changes, words, check)

    def test_change_during_the_comparison_of_one_volume_ends_its_group(self):
        self.volumes(
            SHOOT={
                "a.mp4": b"take 1",
                "x/a.mp4": b"take 1",
                "y/a.mp4": b"take 1",
                "b.mp4": b"a second take",
                "x/b.mp4": b"a second take",
            }
        )
        self.keep("y/a.mp4", "x/b.mp4")

        def check(volume, name, data):
            self.assertEqual((data["groups"], data["logical_potential_bytes"]), ([], 0))
            self.assertEqual([e["path"] for e in data["errors"]], [name])
            # The other two files are still identical, but the report cannot always know this.
            self.assertEqual(data["excluded_check"]["without_copy"], [])
            self.assertIn("x/b.mp4", data["excluded_check"]["with_copy"])
            for entry in data["excluded_copies"]:
                self.assertNotIn("group_id", entry)
                self.assertNotIn(name, [clip["path"] for clip in entry["identical"]])

        changes = [("SHOOT", "x/a.mp4"), ("SHOOT", "a.mp4")]
        self.each_change(changes, ("duplicates", "--volume", "SHOOT"), check)

    def test_copy_that_is_left_after_a_change_still_counts(self):
        self.volumes(
            CARD={"a.mp4": b"take 1", "x/a.mp4": b"take 1", "DCIM/b.mp4": b"a second take"},
            VAULT={"a.mp4": b"take 1", "x/a.mp4": b"take 1", "b.mp4": b"a second take"},
        )
        words = ("duplicates", "--volume", "CARD", "--keeper-volume", "VAULT")
        reads = self.reads(*words)[1]
        vault = self.home.parent / "VAULT"
        data, _ = self.reads(*words, then=(vault / "a.mp4").unlink, at=reads, code=1)
        self.assertEqual(data["groups"], [])
        self.assertEqual(data["keeper_check"]["with_copy"], ["DCIM/b.mp4", "a.mp4", "x/a.mp4"])

        def remove():
            (vault / "x/a.mp4").unlink()
            (self.home.parent / "CARD/x/a.mp4").unlink()

        self.write("a.mp4", data=b"take 1", folder=vault)
        self.terminal("scan", vault, "-r", "--volume", "VAULT")
        data, _ = self.reads(*words, then=remove, at=reads, code=1)
        self.assertEqual(data["keeper_check"]["with_copy"], ["DCIM/b.mp4", "a.mp4"])
        self.assertEqual(data["keeper_check"]["not_compared"], {"x/a.mp4": "could not be read"})

    def test_file_that_stands_for_others_leaves_no_statement_if_it_fails(self):
        # One path is read for all paths of a file, and one file for a verified group.
        card, vault = self.volumes(
            CARD={"f.mp4": b"take 1", "DCIM/h.mp4": b"a second take", "i.mp4": b"a second take"},
            VAULT={"DCIM/e.mp4": b"take 1", "i.mp4": b"a second take"},
        )
        os.link(vault / "DCIM/e.mp4", card / "g.mp4")
        for root in (card, vault):
            self.terminal("scan", root, "-r", "--volume", root.name)
        os.utime(vault / "DCIM/e.mp4", ns=(1, 1))
        data, _, parts = self.check(code=1)
        self.assertEqual(parts, [["DCIM/h.mp4", "i.mp4"], [], ["f.mp4", "g.mp4"]])
        self.assertEqual(data["keeper_check"]["not_compared"]["g.mp4"], "could not be read")
        # The second comparison starts after the group of i.mp4 is known.
        for root in (card, vault):
            self.terminal("scan", root, "-r", "--volume", root.name)
        progress = duplicates.File.__init__
        changed = []

        def change(*args):
            if not changed:
                changed.append(os.utime(card / "i.mp4", ns=(1, 1)))
            progress(*args)

        with patch.object(duplicates.File, "__init__", change):
            data = self.report("duplicates", "--volume", "CARD", "--keeper-volume", "VAULT", code=1)
        self.assertTrue(changed)
        check = data["keeper_check"]
        self.assertEqual((check["with_copy"], check["without_copy"]), (["f.mp4"], ["g.mp4"]))
        self.assertEqual(
            check["not_compared"],
            {
                "DCIM/h.mp4": "a file of the same size was not compared",
                "i.mp4": "could not be read",
            },
        )

    def test_excluded_clip_that_disappeared_is_named_without_another_volume(self):
        self.write("held.mp4", data=b"the only one of this size")
        self.write("a.mp4", "b.mp4")
        self.scan()
        self.keep("held.mp4")
        self.assertEqual(self.exact()[0]["excluded_check"]["without_copy"], ["held.mp4"])
        (self.root / "held.mp4").unlink()
        data, text = self.exact(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["held.mp4"])
        self.assertEqual(data["excluded_check"]["without_copy"], [])
        self.assertEqual(data["excluded_check"]["not_compared"], {"held.mp4": "could not be read"})
        self.assertIn("Not compared, so they can have one: 1 (could not be read: 1)", text)
        self.assertEqual(len(data["groups"]), 1)
        self.exact("--skip-excluded")

    def test_skipped_clip_that_disappeared_is_an_error_only_if_it_would_count(self):
        clips = {"DCIM/same.mp4": b"take 1", "DCIM/other.mp4": b"the only one of this size"}
        card, _ = self.volumes(CARD=clips, VAULT={"same.mp4": b"take 1"})
        self.assertEqual(self.check("--skip-excluded")[2], [[], ["DCIM/other.mp4"], [*clips][:1]])
        (card / "DCIM/same.mp4").unlink()
        data, _, parts = self.check("--skip-excluded")
        self.assertEqual((data["errors"], parts[2]), ([], ["DCIM/same.mp4"]))
        (card / "DCIM/other.mp4").unlink()
        data, _, parts = self.check("--skip-excluded", code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["[CARD] DCIM/other.mp4"])
        self.assertEqual(parts, [[], [], ["DCIM/other.mp4", "DCIM/same.mp4"]])

    def test_limit_and_skipped_clips_make_no_statement_about_copies(self):
        self.volumes(
            CARD={"DCIM/a.mp4": b"take 1", "b.mp4": b"a second take", "c.mp4": b"alone"},
            VAULT={"a.mp4": b"take 1", "b.mp4": b"a second take"},
        )
        whole = self.check()[2]
        self.assertEqual(whole, [["DCIM/a.mp4", "b.mp4"], ["c.mp4"], []])
        data, _, parts = self.check("--max-bytes", "0", code=1)
        self.assertEqual(parts, [[], ["c.mp4"], ["DCIM/a.mp4", "b.mp4"]])
        self.assertEqual(
            set(data["keeper_check"]["not_compared"].values()), {"the comparison stopped"}
        )
        data, text, parts = self.check("--skip-excluded")
        self.assertEqual(parts, [["b.mp4"], ["c.mp4"], ["DCIM/a.mp4"]])
        self.assertIn("(left out by --skip-excluded: 1) · 'DCIM/a.mp4'", text)
        # The normal comparison is complete here. Only the excluded clips are left.
        self.write("d.mp4", data=b"right", folder=self.home.parent / "VAULT")
        self.terminal("scan", self.home.parent / "VAULT", "-r", "--volume", "VAULT")
        limit = self.check("--skip-excluded")[0]["metrics"]["measured_read_bytes"]
        parts = self.check("--max-bytes", limit, code=1)[2]
        self.assertEqual(parts, [["b.mp4"], ["c.mp4"], ["DCIM/a.mp4"]])
        # A limit that ends the last check leaves no statement about the other videos.
        data = {"volume": "CARD", "keeper_volumes": ["VAULT"], "groups": [], "errors": []}
        data.update(excluded={"DCIM/a.mp4": [CARD]}, keeper_excluded={"VAULT": {}})
        with closing(catalog.connect(self.home)) as db:
            duplicates.check_copies(db, Budget(self.home, seconds=0), data, excluded=False)
        self.assertEqual(data["keeper_check"]["with_copy"], [])
        self.assertEqual(data["keeper_check"]["not_compared"]["c.mp4"], "the comparison stopped")
        self.assertEqual(len(data["errors"]), 1)
        self.assertFalse(data["complete"])

    def test_lost_volume_leaves_no_statement_about_copies(self):
        self.volumes(CARD={"a.mp4": b"take", "b.mp4": b"alone"}, VAULT={"a.mp4": b"take"})
        online = iter([True, True, True, True])
        with patch.object(catalog, "online", lambda root: next(online, False)):
            data = self.report("duplicates", "--volume", "CARD", "--keeper-volume", "VAULT", code=1)
        self.assertEqual(
            data["keeper_check"],
            {
                "with_copy": [],
                "without_copy": [],
                "not_compared": dict.fromkeys(["a.mp4", "b.mp4"], "a volume disconnected"),
            },
        )

    def test_volume_that_is_lost_at_the_end_gives_one_error_for_a_clip(self):
        clips = {f"DCIM/{n}.mp4": b"x" * n for n in range(1, 7)}
        card, vault = self.volumes(CARD=clips, VAULT={**clips, "else.mp4": b"another recording"})
        words = ("duplicates", "--volume", "CARD", "--keeper-volume", "VAULT")
        reads = self.reads(*words)[1]
        away = vault.with_name("away")
        lost = partial(vault.rename, away)
        shown = [self.reads(*words, then=lost, at=reads, code=1)[0]]
        # Without a match, only the last check opens the clips of the card.
        away.rename(vault)
        shutil.rmtree(vault / "DCIM")
        self.terminal("scan", vault, "-r", "--volume", "VAULT")
        finish = duplicates.finish

        def unplug(result, roots):
            left = finish(result, roots)
            if card.exists():
                card.rename(card.with_name("gone"))
            return left

        with patch.object(duplicates, "finish", unplug):
            shown.append(self.report(*words, code=1))
        for data in shown:
            self.assertEqual((data["groups"], data["excluded_copies"]), ([], []))
            self.assertEqual(set(data["keeper_check"]["not_compared"]), set(clips))
            self.assertEqual(sum("path" in error for error in data["errors"]), 1)
            self.assertEqual(len(data["errors"]), 2)

    def test_hard_link_on_the_other_volume_is_no_copy(self):
        card, vault = self.volumes(CARD={"a.mp4": b"take"}, VAULT={"else.mp4": b"another"})
        os.link(card / "a.mp4", vault / "a.mp4")
        for root in (card, vault):
            self.terminal("scan", root, "-r", "--volume", root.name)
        _, text, parts = self.check()
        self.assertEqual(parts, [[], ["a.mp4"], []])
        # A real copy on the card does not change this. Only that one has a copy on the vault.
        self.write("c.mp4", data=b"take", folder=card)
        self.terminal("scan", card, "-r", "--volume", "CARD")
        _, text, parts = self.check()
        self.assertEqual(parts, [["c.mp4"], ["a.mp4"], []])
        (card / "c.mp4").unlink()
        self.write("b.mp4", data=b"take", folder=vault)
        for root in (card, vault):
            self.terminal("scan", root, "-r", "--volume", root.name)
        data, text, parts = self.check()
        self.assertEqual(parts, [["a.mp4"], [], []])
        (entry,) = data["excluded_copies"]
        self.assertEqual(
            [(c["volume"], c.get("same_file_as")) for c in entry["excluded"]],
            [("VAULT", None), ("CARD", "[VAULT] a.mp4")],
        )
        self.assertIn("  Same file as '[VAULT] a.mp4': [CARD] 'a.mp4' (excluded: hard link)", text)

    def test_preferred_path_leads_on_the_chosen_volume(self):
        self.volumes(CARD={"DCIM/a.mp4": b"take"}, VAULT={"a.mp4": b"take", "best/a.mp4": b"take"})
        self.assertIn("Keep [VAULT] 'a.mp4' (preferred volume)", self.check()[1])
        text = self.check("--prefer", "best/*")[1]
        self.assertIn("Keep [VAULT] 'best/a.mp4' (preferred volume)", text)

    def test_held_clip_leads_the_other_excluded_ones(self):
        self.write("DCIM/a.mp4", "z.mp4", "b.mp4", "c.mp4")
        self.scan()
        self.keep("z.mp4")
        data, text = self.exact()
        (entry,) = data["excluded_copies"]
        self.assertEqual([c["path"] for c in entry["excluded"]], ["z.mp4", "DCIM/a.mp4"])
        self.assertIn("Keep 'z.mp4' (excluded: creator hold)\n  Identical: 'DCIM/a.mp4' (", text)

    def test_unreadable_excluded_clip_is_named_and_changes_the_status(self):
        self.write("held.mp4", "a.mp4")
        self.scan()
        self.keep("held.mp4")
        self.write("held.mp4", data=b"another content")
        data, text = self.exact(code=1)
        (error,) = data["errors"]
        self.assertEqual(error["path"], "held.mp4")
        self.assertIn("held.mp4 " + error["error"], text)
        self.assertEqual(data["excluded_check"]["not_compared"], {"held.mp4": "could not be read"})
        self.exact("--skip-excluded")

    def test_copy_on_the_same_volume_is_no_copy_on_another_one(self):
        self.volumes(
            CARD={"DCIM/a.mp4": b"take 1", "DCIM/b.mp4": b"take 1"}, BACKUP={"c.mp4": b"take 2"}
        )
        parts = self.check(keeper="BACKUP")[2]
        self.assertEqual(parts, [[], ["DCIM/a.mp4", "DCIM/b.mp4"], []])
        data, _ = self.exact(volume="CARD")
        self.assertEqual(data["excluded_check"]["with_copy"], ["DCIM/a.mp4", "DCIM/b.mp4"])

    def test_excluded_copy_of_a_group_on_another_volume_is_named(self):
        self.volumes(SHOOT={"a.mp4": b"take", "b.mp4": b"take"}, VAULT={"v.mp4": b"take"})
        self.keep("b.mp4")
        data, text = self.exact("--keeper-volume", "VAULT")
        self.assert_safe(data)
        self.assertEqual(data["groups"][0]["copies"], ["a.mp4"])
        self.assertEqual(data["logical_potential_bytes"], 4)
        self.assertIn("  Identical: [SHOOT] a.mp4\n", text)
        self.assertIn(
            "  Also identical, not counted: [SHOOT] 'b.mp4' (excluded: creator hold)\n", text
        )

    def test_unfinished_and_backup_clips_are_not_compared(self):
        self.write("a.mp4", "saved/a.mp4", "live.mp4")
        self.write("live.mp4.part", data=b"")
        self.scan()
        self.keep("a.mp4")
        data, text = self.exact("--backup", "saved/*")
        self.assertIn("possible active recording", data["excluded"]["live.mp4"])
        self.assertEqual(data["excluded_copies"], [])
        self.assertEqual(data["metrics"]["measured_read_bytes"], 0)
        self.assertEqual(
            data["excluded_check"]["not_compared"],
            {
                "a.mp4": "a file of the same size was not compared",
                "live.mp4": "possible active recording",
                "saved/a.mp4": "retained backup",
            },
        )
        self.assertIn("Not compared, so they can have one: 3 (", text)
        self.assertIn("retained backup: 1", text)
        self.assertIn("finish recording or copying and scan again", text)
        self.assertIn("leave out this option", text)

    def test_second_path_of_one_file_is_no_copy(self):
        self.write("a.mp4")
        os.link(self.root / "a.mp4", self.root / "b.mp4")
        self.scan()
        data, _ = self.exact()
        self.assertEqual(data["excluded_copies"], [])
        self.assertEqual(data["excluded_check"]["without_copy"], ["a.mp4", "b.mp4"])
        self.write("c.mp4")
        self.scan()
        data, text = self.exact()
        (entry,) = data["excluded_copies"]
        self.assertEqual([c.get("same_file_as") for c in entry["excluded"]], [None, "a.mp4"])
        self.assertEqual(entry["identical"], [{"path": "c.mp4"}])
        self.assertIn("  Same file as 'a.mp4': 'b.mp4' (excluded: hard link)\n", text)

    def test_limit_keeps_the_groups_and_makes_no_statement_about_copies(self):
        self.write("a.mp4", "b.mp4", "c.mp4")
        self.scan()
        self.keep("c.mp4")
        alone = self.exact("--skip-excluded")[0]
        limit = alone["metrics"]["measured_read_bytes"]
        data, text = self.exact("--max-bytes", limit, code=1)
        self.assertEqual(data["groups"], alone["groups"])
        self.assertEqual(data["logical_potential_bytes"], 4)
        (error,) = data["errors"]
        self.assertIn("Some excluded clips were not compared.", error["error"])
        self.assertEqual(data["excluded_check"]["with_copy"], [])
        self.assertEqual(data["excluded_check"]["without_copy"], [])
        self.assertEqual(
            data["excluded_check"]["not_compared"], {"c.mp4": "the comparison stopped"}
        )
        self.assertIn("(the comparison stopped: 1)", text)
        # A limit in the normal comparison ends the reading of excluded clips too.
        data, _ = self.exact("--max-bytes", "0", code=1)
        self.assertEqual(len(data["errors"]), 1)
        self.assertEqual(
            data["excluded_check"]["not_compared"], {"c.mp4": "the comparison stopped"}
        )

    def test_unread_file_is_no_statement_about_copies(self):
        self.write("a.mp4", "b.mp4", "c.mp4")
        self.scan()
        self.keep("a.mp4", "b.mp4", "c.mp4")
        broken = (self.root / "b.mp4").stat().st_ino
        read = duplicates.read

        def failing(f, *args):
            if os.fstat(f.fileno()).st_ino == broken:
                raise OSError("Short read")
            return read(f, *args)

        with patch.object(duplicates, "read", failing):
            data, _ = self.exact(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["b.mp4"])
        self.assertEqual(data["excluded_check"]["with_copy"], ["a.mp4", "c.mp4"])
        self.assertEqual(data["excluded_check"]["not_compared"], {"b.mp4": "could not be read"})

    def test_changed_copy_or_lost_volume_leaves_no_match(self):
        self.write("a.mp4", "b.mp4")
        self.scan()
        self.keep("a.mp4")
        partition = duplicates.partition

        def remove(*args, **options):
            yield from partition(*args, **options)
            (self.root / "b.mp4").unlink()

        with patch.object(duplicates, "partition", remove):
            data = self.report("duplicates", "--volume", "SHOOT", code=1)
        self.assertEqual(data["excluded_copies"], [])
        self.assertEqual(
            data["excluded_check"]["not_compared"], {"a.mp4": "its copy could not be read"}
        )
        self.write("b.mp4")
        self.scan()
        online = iter([True, True, False])
        with patch.object(catalog, "online", lambda root: next(online, False)):
            data = self.report("duplicates", "--volume", "SHOOT", code=1)
        self.assertEqual((data["excluded_copies"], data["complete"]), ([], False))
        self.assertEqual(data["excluded_check"]["not_compared"], {"a.mp4": "a volume disconnected"})

    def test_known_differences_are_not_read_again(self):
        # Three clips of one size. The normal check already found that two of them differ.
        size = 4 * duplicates.EDGE
        for name, middle in (("a.mp4", b"1"), ("b.mp4", b"2"), ("held.mp4", b"2")):
            data = bytearray(b"x" * size)
            data[size // 2 : size // 2 + 1] = middle
            self.write(name, data=bytes(data))
        self.scan()
        self.keep("held.mp4")
        with patch.object(duplicates, "identical", wraps=duplicates.identical) as compare:
            data = self.report("duplicates", "--volume", "SHOOT")
        pairs = [{call.args[0].path, call.args[1].path} for call in compare.call_args_list]
        self.assertEqual(pairs.count({"a.mp4", "b.mp4"}), 1)
        self.assertIn({"b.mp4", "held.mp4"}, pairs)
        self.assertEqual(data["excluded_copies"][0]["identical"], [{"path": "b.mp4"}])

    def test_skip_excluded_reads_nothing_and_says_so(self):
        self.write("a.mp4", "b.mp4")
        self.scan()
        self.keep("a.mp4")
        data, text = self.exact("--skip-excluded")
        self.assertEqual(data["metrics"]["measured_read_bytes"], 0)
        self.assertFalse({"excluded_copies", "excluded_check", "keeper_check"} & set(data))
        self.assertEqual(data["exclusions"], {HOLD: 1})
        self.assertIn("because of --skip-excluded. They can have identical copies.", text)
        self.report("duplicates", "--volume", "SHOOT", "--similar", "--skip-excluded", code=2)
        # A batch job keeps its limits for its own stages.
        self.assertIn("--skip-excluded", batch.STAGES["exact"])

    def test_reasons_are_counted_without_names_in_a_redacted_report(self):
        self.write("DCIM/secret.mp4", "DCIM/other.mp4", "b.mp4")
        self.scan()
        self.keep("DCIM/secret.mp4")
        data = self.report("duplicates", "--volume", "SHOOT", "--redact")
        self.assertEqual(data["exclusions"], {CARD: 2, HOLD: 1})
        self.assertEqual(
            data["excluded_check"], {"with_copy": 2, "without_copy": 0, "not_compared": 0}
        )
        self.assertEqual((data["excluded_count"], data["excluded_copies_count"]), (2, 1))
        with patch.object(duplicates, "count_reasons", return_value={"seen in secret.mp4": 2}):
            other = self.report("duplicates", "--volume", "SHOOT", "--redact")
        self.assertEqual(other["exclusions"], {"other": 2})
        for name in ("secret", "other.mp4", "b.mp4", "SHOOT", "DCIM"):
            self.assertNotIn(name, json.dumps([data, other]))

    def test_each_reason_of_the_program_can_be_shown(self):
        source = Path(scan.__file__).read_text(encoding="utf-8")
        found = set(re.findall(r'reasons\.append\("([^"]+)"\)', source))
        self.assertIn("hold marker", found)
        self.assertLessEqual(found | {catalog.DAMAGED}, set(duplicates.REASONS))
        counted = duplicates.count_reasons({"a": ["same file as 'b'"], "b": ["same file as 'a'"]})
        self.assertEqual(counted, {duplicates.SAME_FILE: 2})

    @unittest.skipIf(os.name == "nt", "Windows refuses such names")
    def test_odd_names_are_printed_safely(self):
        self.write(ODD_NAME, "a.mp4")
        self.scan()
        (item,) = [
            i for i in self.report("find", "--volume", "SHOOT")["items"] if i["path"] != "a.mp4"
        ]
        self.terminal("decide", item["id"], "--keep")
        _, text = self.exact()
        self.assertIn("Keep 'x\\x1b[31m\\n\\u202e.mp4' (excluded: creator hold)", text)
        self.assertFalse(set("\x1b\u202e") & set(text))


class ProtectedSpellings(Reports, unittest.TestCase):
    """A mark is on a path. It counts for each spelling that leads the drive to the same file."""

    def test_renamed_clip_keeps_its_mark_only_where_the_drive_ignores_case(self):
        self.write("Clip.mp4", "a.mp4", "b.mp4")
        self.scan()
        self.keep("Clip.mp4")
        (self.root / "Clip.mp4").rename(self.root / "clip.mp4")
        ignores = (self.root / "CLIP.MP4").exists()
        self.scan()
        data, _ = self.exact()
        self.assertEqual(data["excluded"], {"clip.mp4": [HOLD]} if ignores else {})
        self.assertEqual(data["groups"][0]["copies"], ["b.mp4"] + ["clip.mp4"] * (not ignores))
        self.assert_safe(data)

    def test_drive_that_ignores_case_is_asked_about_each_spelling(self):
        # The drive decides, not the name. This drive answers that both spellings are one file.
        self.write("clip.mp4", "a.mp4", "b.mp4")
        self.scan()
        with (
            patch.object(duplicates, "held_paths", return_value={"CLIP.mp4"}),
            patch.object(catalog, "same_place", side_effect=lambda root, a, b: True) as asked,
        ):
            data = self.report("duplicates", "--volume", "SHOOT")
        self.assertEqual(data["excluded"], {"clip.mp4": [HOLD]})
        self.assertEqual(
            {call.args[1:] for call in asked.call_args_list}, {("clip.mp4", "CLIP.mp4")}
        )

    def test_two_files_that_differ_only_in_case_stay_separate(self):
        self.write("A.mp4", "a.mp4", "b.mp4", "c.mp4")
        if len(list(self.root.iterdir())) < 4:
            self.skipTest("Requires a file system that observes case")
        self.scan()
        self.keep("A.mp4")
        data, _ = self.exact()
        self.assertEqual(data["excluded"], {"A.mp4": [HOLD]})
        self.assertEqual(data["groups"][0]["keeper"], "a.mp4")

    def test_mark_counts_in_either_unicode_form(self):
        composed, decomposed = (unicodedata.normalize(f, "é.mp4") for f in ("NFC", "NFD"))
        self.write(decomposed, "a.mp4", "b.mp4")
        self.scan()
        with patch.object(duplicates, "held_paths", return_value={composed}):
            data = self.report("duplicates", "--volume", "SHOOT")
        self.assertEqual(data["excluded"], {decomposed: [HOLD]})


class StorageQueue(Reports, unittest.TestCase):
    words = ("review", "--volume", "SHOOT", "--list", "--goal", "1GiB", "--evidence", "exact")

    def test_queue_reads_no_excluded_clip_and_names_the_command(self):
        self.write("a.mp4", "x/a.mp4", "y/a.mp4", "z/a.mp4")
        self.write("alone.mp4", data=b"another recording")
        self.scan()
        self.keep("a.mp4", "x/a.mp4", "alone.mp4")
        needed = self.exact("--skip-excluded")[0]["metrics"]
        # The limit is enough for the queue, so the status stays 0.
        limit = ("--max-bytes", needed["charged_bytes"])
        data = self.report(*self.words, *limit)
        for key in ("measured_read_bytes", "charged_bytes"):
            self.assertEqual(data["metrics"][key], needed[key])
        self.assertEqual((data["verified_bytes"], data["excluded_not_compared"]), (4, 3))
        text = self.terminal(*self.words, *limit)
        self.assertIn("Excluded 'a.mp4' creator hold\n", text)
        self.assertIn("3 excluded clips were not compared with other files", text)
        (command,) = SUGGESTED.findall(text)
        self.assertEqual(command, data["compare_command"])
        self.assertEqual(text.count(NOTE), 1)
        self.assertIn(
            "Keep 'a.mp4' (excluded: creator hold)",
            self.follow(command, preview=False, named=False),
        )

    def test_queue_gives_no_command_that_cannot_help(self):
        self.write("a.mp4", "live.mp4")
        self.write("live.mp4.part", data=b"")
        self.scan()
        text = self.terminal(*self.words)
        self.assertIn("1 excluded clip was not compared with other files", text)
        self.assertEqual(SUGGESTED.findall(text), [])
        text = self.terminal(*self.words, "--backup", "a.mp4")
        (command,) = SUGGESTED.findall(text)
        self.assertNotIn("retained backup", self.follow(command, preview=False, named=False))
        (self.root / "live.mp4.part").unlink()
        self.scan()
        self.assertNotIn("not compared", self.terminal(*self.words))

    def test_queue_checks_its_clips_after_the_last_evidence(self):
        self.write("a.mp4", "b.mp4")
        self.write("c.mp4", data=b"another recording")
        self.scan()
        words = (*self.words[:-1], "all")
        steps = {"pairs": [], "errors": [], "warnings": []}

        def evidence(*args, **options):
            (self.root / name).unlink()
            return steps

        with patch.object(media, "missing_duration", return_value=(None, "")):
            for name in ("a.mp4", "b.mp4"):
                with (
                    self.subTest(name=name),
                    patch.object(priority, "detail", self.timed(priority.detail)),
                    patch.object(visual, "similar", side_effect=evidence) as similar,
                ):
                    self.assertIn("No such file", self.terminal(*words, code=2))
                    similar.assert_called_once()
                self.write("a.mp4", "b.mp4")
                self.scan()

    @staticmethod
    def timed(detail):
        return lambda *args: {**detail(*args), "duration": 1}


def observation(path, codes, states=(), duration=30, rate="24/1"):
    samples = [{"state": state} for state in states or ["used"] * len(codes)]
    return {
        "path": path,
        "source": "original",
        "duration": duration,
        "size": 1000,
        "streams": [{"codec_type": "video", "avg_frame_rate": rate}],
        "audio": 0,
        "lrf": None,
        "frames": {"usable": [[n, code] for n, code in enumerate(codes)], "coverage": samples},
    }


class SimilarLimits(Reports, unittest.TestCase):
    def similar(self, observations, *args, code=0):
        """Compare prepared pictures. Return the report, its text and the redacted report."""

        def collect(db, name, budget, *, clips, **options):
            chosen = [dict(o) for o in observations if not clips or o["path"] in clips]
            report = {"volume": name, "sources": {"original": len(chosen)}, "reused": 0}
            report.update(skipped={}, errors=[], warnings=[], fallbacks={}, complete=True)
            return chosen, report

        if not self.home.exists():
            self.write("a.mp4")
            self.scan()
        words = ["duplicates", "--volume", "SHOOT", "--similar", *args]
        with patch.object(visual, "collect_features", collect):
            data, text = self.report(*words, code=code), self.terminal(*words, code=code)
            redacted = self.terminal(*words, "--redact", code=code)
        return data, text, redacted

    def test_clip_with_few_keyframes_is_named_with_the_option_that_helps(self):
        few = ["used", "repeated timestamp", "repeated timestamp"]
        clips = [
            observation("export.mp4", ["0f"], few),
            observation("dark.mp4", ["0f"], ["used", "low detail", "low detail"]),
            observation("short.mp4", ["0f"], few, duration=0.2),
        ]
        data, text, redacted = self.similar(clips, "--samples", "3")
        self.assertEqual(data["insufficient"], ["export.mp4", "dark.mp4", "short.mp4"])
        self.assertEqual(
            data["insufficient_reasons"]["export.mp4"],
            {
                "usable": 1,
                "needed": 3,
                "causes": ["few complete pictures (keyframes)"],
                "aligned_can_help": True,
            },
        )
        self.assertFalse(data["insufficient_reasons"]["dark.mp4"]["aligned_can_help"])
        self.assertFalse(data["insufficient_reasons"]["short.mp4"]["aligned_can_help"])
        self.assertEqual(text.count(NOTE), 1)
        helped, rest = text.split("too few different pictures:")
        self.assertIn("  'export.mp4' · 1 usable, 3 needed · few complete pictures", helped)
        self.assertNotIn("dark.mp4", helped)
        self.assertIn("  'dark.mp4' · 1 usable, 3 needed · too dark or too even", rest)
        self.assertIn("Compare these clips yourself.", rest)
        (command,) = SUGGESTED.findall(text)
        self.assertEqual(
            command, "pyvidsort duplicates --volume SHOOT --similar --aligned --samples=3"
        )
        self.assertNotIn(".mp4", redacted)
        # The option is on already, so it is no advice any more.
        data, text, _ = self.similar(clips[:1], "--aligned")
        self.assertFalse(data["insufficient_reasons"]["export.mp4"]["aligned_can_help"])
        self.assertEqual(SUGGESTED.findall(text), [])

    def test_long_list_names_the_first_clips_and_counts_the_others(self):
        clips = [observation(f"c{n:02}.mp4", [], ["low detail"] * 3) for n in range(14)]
        clips[0]["path"] = ODD_NAME
        data, text, _ = self.similar(clips)
        self.assertEqual(len(data["insufficient_reasons"]), 14)
        self.assertIn("'x\\x1b[31m\\n\\u202e.mp4' · 0 usable", text)
        self.assertFalse(set("\x1b\u202e") & set(text))
        self.assertIn("'c09.mp4'", text)
        self.assertNotIn("c10.mp4", text)
        self.assertIn("  4 more. --json lists all of them.", text)
        self.assertNotIn(NOTE, text)

    def test_redundancy_says_once_that_its_command_needs_the_work_folder(self):
        args = parser().parse_args(
            ["redundancy", "--volume", "SHOOT", "--work-dir", str(self.home)]
        )
        for command, count in (("pyvidsort redundancy --volume SHOOT --clip a.mp4", 1), ("", 0)):
            err = io.StringIO()
            with (
                self.subTest(count=count),
                patch.object(cli, "display_redundancy"),
                redirect_stderr(err),
                redirect_stdout(io.StringIO()) as out,
            ):
                cli.display(args, {"warnings": ["Limit reached. " + command]}, "complete")
            self.assertEqual(err.getvalue().count(NOTE), count)
            self.assertNotIn(NOTE, out.getvalue())

    def test_window_limit_names_clips_and_a_pair_that_was_not_compared(self):
        clips = [observation(f"c{n:02}.mp4", [f"{n:032x}"] * 3) for n in range(67)]
        data, text, redacted = self.similar(clips, code=1)
        self.assertEqual((data["truncated"], data["errors"]), (2, []))
        self.assertEqual(data["untested_clips"], ["c65.mp4", "c66.mp4"])
        (warning,) = data["warnings"]
        self.assertIn("The pairs shown are still valid.", warning)
        self.assertIn("'c65.mp4', 'c66.mp4'", warning)
        self.assertNotIn(".mp4", redacted)
        (command,) = SUGGESTED.findall(warning)
        self.assertIn(warning, text)
        chosen = shlex.split(command)[5:]
        self.assertEqual(chosen, ["--clip", "c00.mp4", "--clip", "c65.mp4"])
        data, _, _ = self.similar(clips, *chosen)
        self.assertEqual((data["comparisons"], data["warnings"]), (1, []))

    def test_command_is_left_out_if_a_name_cannot_be_typed(self):
        self.assertIsNone(visual.command("redundancy", "SHOOT", clips=["a.mp4", ODD_NAME]))
        words = shlex.split(visual.command("redundancy", "-V", "--similar", clips=["-a 'b'.mp4"]))
        self.assertEqual(words[2:], ["--volume=-V", "--similar", "--clip=-a 'b'.mp4"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_suggested_option_compares_a_real_export(self):
        source = ["-f", "lavfi", "-i", "testsrc2=s=160x96:r=24:d=12"]
        for name, gop in (("master.mp4", "24"), ("export.mp4", "480")):
            command = ["ffmpeg", "-nostdin", "-v", "error", *source, "-c:v", "libx264", "-g", gop]
            subprocess.run([*command, "-threads", "1", self.root / name], check=True)
        self.terminal("scan", self.root, "--volume", "SHOOT", "--profile", "light")
        text = self.terminal("duplicates", "--volume", "SHOOT", "--similar")
        self.assertIn("  'export.mp4' · 1 usable", text)
        self.assertIn("0 candidate pairs", text)
        (command,) = SUGGESTED.findall(text)
        self.assertIn("1 candidate pairs", self.follow(command, preview=False, named=False))


@unittest.skipUnless(redundancy, "Install the quality extra to test redundancy")
class RepeatLimits(Reports, unittest.TestCase):
    def summarize(self, *records):
        report = {"warnings": [], "complete": True, "volume": "SHOOT", "mode": "auto"}
        return redundancy.summarize(records, report, Budget(self.home))

    def looped(self, name, loops, **options):
        codes = [redundancy.fingerprint(frame) for frame in frames(16)]
        return clip(name, codes * loops, **options)

    def test_single_clip_at_the_limit_is_named_without_a_false_promise(self):
        with patch.object(redundancy, "OFFSET_LIMIT", 2):
            result = self.summarize(self.looped("long.mp4", 5))
        self.assertGreater(len(result["matches"]), 0)
        untested = result["untested_offsets"]
        self.assertEqual(untested, {"long.mp4": result["dropped_offsets"]})
        (warning,) = result["warnings"]
        self.assertTrue(
            warning.startswith("Candidate cap reached. The matches shown are still valid")
        )
        self.assertIn("a repeat can be missing", warning)
        count = untested["long.mp4"]
        self.assertIn(f"  'long.mp4': {count} of {count + 2} not tested", warning)
        self.assertIn(
            "No option raises the limit of 2. Watch for repeats in 'long.mp4' yourself.", warning
        )
        self.assertNotIn("another pair", warning)
        self.assertNotIn("fewer clips", warning)

    def shifts(self, records, name):
        """Return the time shifts of one clip that a run with these clips tests."""
        timelines = [
            [(t, int.from_bytes(base64.b64decode(code), "big")) for t, code in r["frames"]]
            for r in records
        ]
        paths = [r["path"] for r in records]
        runs = dict(run[:2] for run in redundancy.candidates(timelines, Budget(self.home)))
        return {(paths[j], shift) for j, shift in runs[paths.index(name)]}

    def assert_advice(self, records):
        """Each run that the warning names must test more, and it must name each clip it can help."""
        (warning,) = self.summarize(*records)["warnings"]
        helped = re.search(r"fewer clips tests more time shifts for (.*), for example:", warning)
        helped = set(re.findall(r"'([^']+)'", helped[1])) if helped else set()
        yourself = re.search(r"Watch for repeats in (.*) yourself", warning)
        yourself = set(re.findall(r"'([^']+)'", yourself[1])) if yourself else set()
        self.assertFalse(helped & yourself)
        # The program tries each clip alone and one pair. For more than two clips, it says so.
        self.assertEqual("another pair can test more" in warning, len(records) > 2)
        for name in helped | yourself:
            before = self.shifts(records, name)
            others = [r for r in records if r["path"] != name]
            more = False
            for count in range(len(others)):
                for some in itertools.combinations(others, count):
                    fewer = sorted(
                        [*some, *(r for r in records if r["path"] == name)],
                        key=lambda r: r["path"],
                    )
                    more = more or bool(self.shifts(fewer, name) - before)
            self.assertEqual(more, name in helped, warning)
        commands = SUGGESTED.findall(warning)
        self.assertEqual(len(commands), bool(helped))
        for command in commands:
            words = shlex.split(command)
            self.assertEqual(words[:4], shlex.split("pyvidsort redundancy --volume SHOOT"))
            chosen = words[5::2]
            fewer = [r for r in records if r["path"] in chosen]
            name = next(n for n in chosen[::-1] if n in helped)
            self.assertTrue(self.shifts(fewer, name) - self.shifts(records, name))
        return helped, yourself, commands

    def test_run_with_fewer_clips_is_named_if_it_tests_more(self):
        # The shifts between the clips take the room of the shifts inside a clip.
        records = [self.looped(f"{name}.mp4", loops) for name, loops in zip("abc", (5, 6, 7))]
        with patch.object(redundancy, "OFFSET_LIMIT", 4):
            helped, yourself, _ = self.assert_advice(records)
        self.assertEqual((helped, yourself), ({"b.mp4", "c.mp4"}, set()))

    def test_pair_is_suggested_if_one_clip_alone_tests_nothing_more(self):
        records = [self.looped(f"{name}.mp4", 2) for name in "abc"]
        with patch.object(redundancy, "OFFSET_LIMIT", 3):
            helped, _, (command,) = self.assert_advice(records)
        self.assertIn("c.mp4", helped)
        self.assertEqual(command.count("--clip"), 2)

    def test_run_without_any_gain_is_not_suggested(self):
        # The other clip has other pictures, so it takes no room from this one.
        other = [redundancy.fingerprint(frame) for frame in frames(40)[24:]]
        records = [self.looped("a.mp4", 5), clip("b.mp4", other)]
        with patch.object(redundancy, "OFFSET_LIMIT", 2):
            helped, yourself, commands = self.assert_advice(records)
        self.assertEqual((helped, yourself, commands), (set(), {"a.mp4"}, []))

    def test_forgotten_pictures_of_a_long_run_count_too(self):
        # A long run forgets the oldest pictures of a common kind. A clip alone keeps its own.
        records = [self.looped(f"{name}.mp4", loops) for name, loops in zip("abc", (6, 6, 6))]
        with (
            patch.object(redundancy, "OFFSET_LIMIT", 3),
            patch.object(redundancy, "BUCKET_LIMIT", 5),
        ):
            result = self.summarize(*records)
            self.assertGreater(result["bucket_evictions"], 0)
            (warning,) = result["warnings"]
            for command in SUGGESTED.findall(warning):
                chosen = shlex.split(command)[5::2]
                fewer = [r for r in records if r["path"] in chosen]
                name = chosen[-1]
                self.assertTrue(self.shifts(fewer, name) - self.shifts(records, name), warning)

    def test_limit_during_the_advice_keeps_the_matches(self):
        records = [self.looped(f"{name}.mp4", loops) for name, loops in zip("abc", (5, 6, 7))]
        with patch.object(redundancy, "OFFSET_LIMIT", 4):
            whole = self.summarize(*records)
            with patch.object(redundancy, "more_shifts", side_effect=BudgetReached("Time")):
                result = self.summarize(*records)
        self.assertEqual(result["matches"], whole["matches"])
        (warning,) = result["warnings"]
        self.assertNotIn("fewer clips", warning)
        self.assertNotIn("No option", warning)
        self.assertIn("'c.mp4': ", warning)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_suggested_run_tests_more_of_real_clips(self):
        for seconds in (100, 110, 120):
            source = ["-f", "lavfi", "-i", f"testsrc=s=160x96:r=24:d={seconds}"]
            command = ["ffmpeg", "-nostdin", "-v", "error", *source, "-c:v", "libx264", "-g", "12"]
            target = self.root / f"{seconds}.mp4"
            subprocess.run([*command, "-preset", "ultrafast", "-threads", "1", target], check=True)
        self.terminal("scan", self.root, "--volume", "SHOOT", "--profile", "light")
        tested, run = [], redundancy.candidates

        def record(timelines, budget, capped=None):
            for row in run(timelines, budget, capped):
                if capped is not None:
                    tested.append((len(timelines), row[0], set(row[1])))
                yield row

        with patch.object(redundancy, "candidates", record):
            text = self.terminal("redundancy", "--volume", "SHOOT", code=1)
            self.assertIn("tests more time shifts for ", text)
            self.assertIn("'110.mp4'", text.partition("tests more time shifts for ")[2])
            self.terminal("redundancy", "--volume", "SHOOT", "--clip", "110.mp4", code=1)
        before = {shift for j, shift in tested[1][2] if j == 1}
        self.assertEqual(tested[-1][:2], (1, 0))
        self.assertTrue({shift for _, shift in tested[-1][2]} - before)

    def test_long_list_names_the_worst_clips_and_counts_the_others(self):
        records = [self.looped(f"{n:02}.mp4", 3) for n in range(13)]
        records[12]["path"] = ODD_NAME
        with patch.object(redundancy, "OFFSET_LIMIT", 1):
            result = self.summarize(*records)
        (warning,) = result["warnings"]
        self.assertEqual(len(result["untested_offsets"]), 13)
        self.assertEqual(warning.count(" not tested"), 10)
        self.assertIn("  3 more clips", warning)
        self.assertIn("'x\\x1b[31m\\n\\u202e.mp4': ", warning)
        self.assertFalse(set("\x1b\u202e") & set(warning))

    def test_clip_with_too_few_pictures_is_named_with_its_cause(self):
        codes = [redundancy.fingerprint(frame) for frame in frames(16)]
        result = self.summarize(
            clip("dark.mp4", codes[:3] + [None] * 13),
            clip("few.mp4", codes[:3], duration=60),
            clip("short.mp4", codes[:4], duration=4),
        )
        self.assertEqual(result["insufficient"], ["dark.mp4", "few.mp4", "short.mp4"])
        causes = {path: info["causes"] for path, info in result["insufficient_reasons"].items()}
        self.assertEqual(causes["dark.mp4"], ["too dark or too even"])
        self.assertEqual(causes["few.mp4"], ["few complete pictures (keyframes)"])
        self.assertEqual(causes["short.mp4"], ["shorter than 6 seconds"])

    def test_command_shows_the_limit_and_keeps_its_status(self):
        self.write("a.mp4")
        self.scan()
        records = [self.looped("long.mp4", 5), clip("dark.mp4", [None] * 16)]
        report = {"volume": "SHOOT", "mode": "auto", "sources": {}, "reused": 0, "skipped": {}}
        report.update(errors=[], fallbacks={}, complete=True)

        def collect(*args, **options):
            return [dict(r, streams=[]) for r in records], {**report, "warnings": []}

        words = ("redundancy", "--volume", "SHOOT")
        with (
            patch.object(visual, "collect_features", collect),
            patch.object(redundancy, "OFFSET_LIMIT", 2),
        ):
            data, text = self.report(*words, code=1), self.terminal(*words, code=1)
            redacted = self.terminal(*words, "--redact", code=1)
        # A script can tell a limit from a failure.
        self.assertEqual((data["status"], data["complete"]), ("partial", False))
        self.assertEqual(data["errors"], [])
        self.assertGreater(data["dropped_offsets"], 0)
        self.assertEqual(list(data["untested_offsets"]), ["long.mp4"])
        self.assertIn("'long.mp4': ", text)
        self.assertIn("  'dark.mp4' · 0 usable, 7 needed · too dark or too even", text)
        self.assertNotIn(".mp4", redacted)


if __name__ == "__main__":
    unittest.main()
