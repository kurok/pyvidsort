"""The next step in a message about a damaged entry must be safe to follow and to repeat."""

import io
import json
import os
import re
import shlex
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from pyvidsort import media, suggestions
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import CleanupGuards, Session
from tests import test_damaged_state, test_purge_other_path, test_versions

EMPTY_STREAMS = '{"duration": "2.0", "streams": []}'


def wrong(position):
    """A valid state of another file."""

    def change(stamp):
        state = json.loads(stamp)
        state[position] += 1
        return json.dumps(state)

    return change


DAMAGE = {
    "lost": lambda stamp: None,
    "not a state": lambda stamp: "{",
    "other device": wrong(0),
    "other number": wrong(1),
    "other size": wrong(2),
    "other time": wrong(3),
}


class DamagedStateAdvice(unittest.TestCase):
    """A purge that cannot check the protections of a clip, and what a person does then."""

    vars().update(
        {
            name: value
            for name, value in vars(test_purge_other_path.OtherPathTests).items()
            if not name.startswith(("test", "__"))
        }
    )

    def damaged(self, kind, name="other.mp4", key="stored_stamp", damage=DAMAGE["other number"]):
        """Protect a clip in quarantine and damage its entry. Return its ID and the refusal."""
        uid = self.protect_in_quarantine(kind, name)
        self.journal(lambda entry: {**entry, key: damage(entry[key])})
        return uid, self.purge(uid)

    def printed(self, text):
        return [
            shlex.split(line)[1:] for line in re.findall("^  (pyvidsort .+)$", text, re.MULTILINE)
        ]

    def literally(self, words, code=0):
        """Run a printed command. Without its own work folder, it would use another one."""
        out = io.StringIO()
        with (
            patch.dict(os.environ, {"PYVIDSORT_HOME": str(self.home.parent / "other")}),
            redirect_stdout(out),
            redirect_stderr(out),
            patch("sys.stdin.isatty", return_value=True),
            patch.object(out, "isatty", return_value=True),
            patch("builtins.input", side_effect=lambda s: re.search("[Tt]ype (.+?) to", s)[1]),
        ):
            result = main(words)
        self.assertEqual(result, code, out.getvalue())
        return out.getvalue()

    def test_printed_steps_keep_the_clip(self):
        for kind in ("Keep segment", "protected"):
            with self.subTest(kind):
                uid, error = self.damaged(kind)
                self.assertIn("a protection can be lost without another warning", error)
                self.assertLess(error.index("Restore it first"), error.index("Then scan"))
                back, find, protect = self.printed(error)
                place = ["--work-dir", str(self.home.resolve())]
                self.assertEqual(back, ["restore", uid, "--volume", "T", "--apply", *place])
                self.literally(back)
                self.assertEqual(self.clip.read_bytes(), b"0123456789")
                # The same command again finds nothing to do.
                self.literally(back, code=2)
                self.scan()
                self.set_duration()
                (item,) = self.invoke("find", "--volume", "T", "--path=v/b.mp4")["items"]
                self.assertIn(item["id"], self.literally(find))
                self.assertEqual((item["path"], protect[1]), ("v/b.mp4", "CLIP_ID"))
                protect[1] = item["id"]
                for _ in range(2):
                    self.literally(protect)
                self.assertIn("v/b.mp4", {path for path, _ in self.held_now()})
                # Now the clip cannot get into a plan.
                self.invoke("plan", "--volume", "T", "--out", self.plan.with_name("n"), code=2)
                self.assertTrue(self.clip.exists())

    def held_now(self):
        items = self.invoke("find", "--volume", "T", "--choice", "protected")["items"]
        return [(item["path"], item["id"]) for item in items]

    def test_no_protection_is_lost_without_its_name(self):
        """A person who rejects the clip again still sees each protection before the purge."""
        for kind in ("Keep segment", "protected", "saved range"):
            for name in ("b.mp4", "other.mp4"):
                for key in ("stamp", "stored_stamp"):
                    for damage, change in DAMAGE.items():
                        with self.subTest(kind, name=name, key=key, damage=damage):
                            self.lose(kind, f"w/{name}", key, change)

    def lose(self, kind, path, key, change):
        uid, error = self.damaged(kind, path[2:], key, change)
        self.assertIn("has a damaged file state", error)
        what = "a saved Keep range" if kind == "Keep segment" else "a hold"
        self.assertIn(f"It is protected by {what} on {path!r}, and there can be more.", error)
        self.restore(uid)
        same_name = path == "w/b.mp4"
        if kind != "Keep segment" and same_name:
            self.rejected(code=2)
            return
        uid = self.rejected()
        if kind != "Keep segment":
            self.assertIn(f"is the same file as {path!r}", self.purge(uid))
            return
        # Nothing can clear this mark, so it does not stop the purge. The preview names it.
        preview = self.invoke("purge", "--volume", "T", uid)
        (note,) = preview["items"][0]["earlier_marks"]
        self.assertIn(f"A Keep range names this file as {path!r}", note)
        out = io.StringIO()
        with redirect_stdout(out):
            main(["purge", "--volume", "T", uid, "--work-dir", str(self.home)])
        self.assertIn(f"  Check first. {note}\n", out.getvalue())

    def test_clip_without_a_protection(self):
        uid = self.plain()
        self.journal(lambda entry: {**entry, "stamp": None})
        error = self.purge(uid)
        self.assertIn("finds no protection under another path, but there can be one", error)
        self.restore(uid)
        preview = self.invoke("purge", "--volume", "T", self.rejected())
        self.assertEqual(preview["items"][0]["earlier_marks"], [])

    def test_mark_at_the_present_path_is_not_an_earlier_one(self):
        self.scan()
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        state = [1, 2, 3, 4]
        marks = {tuple(state): [(0, 1, path, 1, "Keep", 0, 1) for path in ("a.mp4", "b.mp4")]}
        with patch.object(guards, "intervals", return_value=marks):
            self.assertEqual(guards.marks_left_behind("a.mp4", state), [("Keep", "b.mp4")])

    def test_damage_in_a_finished_entry_stops_no_other_clip(self):
        uid = self.protect_in_quarantine("protected", "other.mp4")
        self.restore(uid)
        # The hold names an earlier state of a file that is not this one.
        self.end_hold(self.purge(self.rejected()))
        self.sql('UPDATE operations SET data=\'{"state": "restored"}\' WHERE id=?', uid)
        self.decide("T", "v/a.mp4", "--protect")
        with patch("pyvidsort.quarantine.refuse_damaged"):
            (entry,) = Purge(Session.recovery(self.db, self.home, "T")).listing()["entries"][:1]
            self.assertIsNone(self.purge(entry["id"]))

    def test_hold_counts_after_an_entry_that_says_nothing(self):
        """The file came back by hand. Its hold names a state that only the lost entry knew."""
        for name in ("b.mp4", "other.mp4"):
            for text in ("{", '{"original": 7}', '{"state": "restored", "original": [1]}'):
                with self.subTest(name, text=text):
                    uid = self.protect_in_quarantine("protected", name)
                    self.restore(uid)
                    self.sql("UPDATE operations SET data=?, id='x'", text)
                    self.sql("CREATE TABLE IF NOT EXISTS retired (entry,id,volume,data,created)")
                    self.sql("ALTER TABLE retired ADD COLUMN reason")
                    self.sql(
                        "INSERT INTO retired SELECT rowid,id,volume,data,'now','note' "
                        "FROM operations"
                    )
                    with patch("pyvidsort.retire.retirements", return_value=[]):
                        if name == "b.mp4":
                            self.rejected(code=2)
                        else:
                            self.assertIn("is the same file as", self.purge(self.rejected()))

    def sql(self, statement, *values):
        return test_versions.VersionTests.sql(self, statement, *values, name="cleanup.sqlite")


class DamagedCatalogAdvice(unittest.TestCase):
    """Follow each message literally, then do it once more."""

    vars().update(
        {
            name: value
            for name, value in vars(test_damaged_state.DamagedStateTests).items()
            if not name.startswith(("test", "__"))
        }
    )

    def other_volume(self, metadata=True):
        """Scan a second folder with one clip that belongs to no collection."""
        other = self.base / "other"
        other.mkdir()
        (other / "z.mp4").write_bytes(b"other volume")
        self.report("scan", other, "--volume", "OTHER", "--profile", "inventory")
        if metadata:
            meta = json.dumps(test_damaged_state.META)
            self.sql("UPDATE clips SET metadata=?", meta, name="catalog.sqlite")

    def advice(self, report):
        """Do what the warning says with the volume, and return how to repeat the command."""
        (warning,) = report["warnings"]
        step = re.search(r"Scan 'SHOOT' again, then repeat this command(.*)\.$", warning)
        self.assertTrue(step, warning)
        self.scan()
        meta = json.dumps(test_damaged_state.META)
        self.sql("UPDATE clips SET metadata=?", meta, name="catalog.sqlite")
        return step[1]

    def ranges(self):
        return {i["path"]: i["data"]["ranges"] for i in self.report("find")["items"]}

    def test_passage_is_added_once(self):
        self.collect()
        self.damage("stamp", "null")
        command = ("tag", "add", "--collection", "best", "--in", "3", "--out", "3.5")
        command += ("--name", "wave", "--tag", "sea", "--notes", "n", "--apply")
        self.assertEqual(self.advice(self.report(*command, code=1)), "")
        first = self.ranges()
        self.assertEqual({path: len(found) for path, found in first.items()}, self.counts(2, 1))
        report = self.report(*command)
        self.assertEqual((report["files"], report["changed"]), (2, 1))
        second = self.ranges()
        self.assertEqual({path: len(found) for path, found in second.items()}, self.counts(2, 2))
        self.assertEqual(second["a.mp4"], first["a.mp4"])
        self.assertFalse(self.report(*command)["applied"])
        self.assertEqual(self.ranges(), second)
        # Another name, tag or note is another passage.
        self.report(*command[:-2], "other", "--apply")
        self.assertEqual(
            {path: len(found) for path, found in self.ranges().items()}, self.counts(3, 3)
        )

    def counts(self, a, b):
        return {"a.mp4": a, "b.mp4": b, "c.mp4": 0}

    def test_same_passage_holds_the_clip_again(self):
        self.collect()
        self.report("tag", "release", self.item("a.mp4")["id"], "--apply")
        self.assertFalse(self.item("a.mp4")["data"]["range_hold"])
        self.add("a.mp4", "--tag", "sunset", "--in", "1", "--out", "2")
        data = self.item("a.mp4")["data"]
        self.assertEqual((len(data["ranges"]), data["range_hold"]), (1, True))

    def test_export_goes_to_another_file(self):
        self.collect()
        for kind in ("export", "selects"), ("tags", "export"), ("decisions", "export"):
            with self.subTest(kind):
                self.damage("stamp", "null")
                first, second = (self.base / f"{kind[0]}-{n}.json" for n in "12")
                command = (*kind, "--collection", "best", "--format", "json", "--output")
                how = self.advice(self.report(*command, first, code=1))
                self.assertEqual(how, " with another file name for --output")
                content = first.read_bytes()
                self.assertEqual(self.report(*command, second)["files"], 2)
                self.assertEqual(first.read_bytes(), content)

    def test_archive_resumes(self):
        self.collect()
        dest = self.base / "archive"
        dest.mkdir()
        command = ["archive", "--collection", "best", "--dest", dest]
        for apply in ([], ["--apply"]):
            with self.subTest(apply):
                self.damage("stamp", "null")
                how = self.advice(self.report(*command, *apply, code=1))
                self.assertEqual(how, " with --resume")
                for _ in range(2):
                    report = self.report(*command, *apply, *how.split()[1:])
                    self.assertEqual((report["files"], report["errors"]), (2, []))
        self.assertEqual({p.name for p in dest.rglob("*.mp4")}, {"a.mp4", "b.mp4"})

    def test_refusals_name_the_clip_and_its_volume(self):
        self.collect()
        uid, other = self.item("b.mp4")["id"], self.item("a.mp4")["id"]
        batch = self.report("tag", "add", uid, "--tag", "night")["batch"]
        tags, decisions, dest = self.base / "t.json", self.base / "d.json", self.base / "archive"
        dest.mkdir()
        for kind, file in (("tags", tags), ("decisions", decisions)):
            self.report(kind, "export", "--clip", uid, "--output", file)
        self.save()
        commands = {
            "undo": ("tag", "undo", batch, "--apply"),
            "tags import": ("tags", "import", tags, "--apply"),
            "decisions import": ("decisions", "import", decisions, "--apply"),
            "tag": ("tag", "add", uid, "--tag", "x"),
            "two clips": ("tag", "add", uid, other, "--tag", "x", "--apply"),
            "decide": ("decide", uid, "--later"),
            "archive": ("archive", "--clip", uid, "--dest", dest),
            "export": ("export", "selects", "--clip", uid, "--output", self.base / "no.json"),
            "suggest": ("suggest-tags", "--volume", "SHOOT", "--clip", uid, "--apply"),
        }
        before = self.sql("SELECT * FROM changes")
        for column in ("stamp", "metadata", "protections"):
            for name, command in commands.items():
                with self.subTest(name, column=column):
                    self.damage(column, "null" if column != "metadata" else "{")
                    if name == "suggest":
                        command = (*command, "--model", "gemma4:test")
                    with patch.object(suggestions, "single_infer"):
                        (error,) = self.report(*command, code=2)["errors"]
                    self.assertIn("'b.mp4'", error["error"])
                    self.assertIn("'SHOOT'", error["error"])
                    self.assertRegex(error["error"], "Scan .+ again")
                    self.assertEqual(self.sql("SELECT * FROM changes"), before)
        # After the scan, the same words work.
        for name in ("tags import", "decisions import", "undo"):
            with self.subTest(name):
                self.damage("stamp", "null")
                self.scan()
                meta = json.dumps(test_damaged_state.META)
                self.sql("UPDATE clips SET metadata=?", meta, name="catalog.sqlite")
                self.report(*commands[name])

    def test_plan_and_editor_list_name_the_volume(self):
        self.equal_clips()
        self.sql(
            "UPDATE clips SET metadata=?",
            json.dumps(test_damaged_state.META),
            name="catalog.sqlite",
        )
        self.decide("b.mp4", "--reject")
        self.save()
        for column in ("stamp", "protections"):
            self.damage(column, "null")
            out = self.base / "plan.json"
            (error,) = self.report("plan", "--volume", "SHOOT", "--out", out, code=2)["errors"]
            self.assertIn("'SHOOT'", error["error"])
            self.assertIn("'b.mp4'", error["error"])
        listed = self.base / "paths.txt"
        listed.write_text("b.mp4\n")
        command = ("tag", "add", "--volume", "SHOOT", "--paths-from", listed, "--tag", "x")
        (error,) = self.report(*command, "--apply", code=1)["errors"]
        self.assertEqual((error["volume"], error["path"]), ("SHOOT", "b.mp4"))

    def test_damage_on_another_volume_changes_nothing(self):
        self.collect()
        self.other_volume()
        dest = self.base / "archive"
        dest.mkdir()
        for column in ("stamp", "protections", "metadata", "companions", "lrf"):
            for name, command in {
                "archive": ("archive", "--collection", "best", "--dest", dest),
                "tag": ("tag", "add", "--collection", "best", "--tag", "night"),
                "find": ("find", "--choice", "keep"),
                "tagged": ("find", "--tag", "sunset", "--rating-min", "0"),
            }.items():
                with self.subTest(name, column=column):
                    good = self.sql(
                        f"SELECT {column} FROM clips WHERE path='z.mp4'", name="catalog.sqlite"
                    )[0][0]
                    self.assertNotIn("warnings", self.quiet(self.report(*command)))
                    self.set_other(column, "null!")
                    self.assertNotIn("warnings", self.quiet(self.report(*command)))
                    self.set_other(column, good)

    def quiet(self, report):
        """An archive always has a list of warnings."""
        return {key: value for key, value in report.items() if key != "warnings" or value}

    def set_other(self, column, value):
        sql = f"UPDATE clips SET {column}=? WHERE path='z.mp4'"
        self.sql(sql, value, name="catalog.sqlite")

    def test_clip_that_can_belong_to_the_selection_is_named(self):
        """In doubt the report names the clip, also on another volume."""
        self.collect()
        self.other_volume()
        uid = self.report("find", "--volume", "OTHER")["items"][0]["id"]
        self.report("tag", "add", uid, "--tag", "boat", "--rating", "4", "--camera", "X")
        self.set_other("stamp", "null")
        for words, named in {
            ("--tag", "boat"): True,
            ("--tag", "boat", "--rating-min", "5"): False,
            ("--tag", "boat", "--tag", "sunset"): False,
            ("--tag", "boat", "--tag", "sunset", "--any-tag"): True,
            ("--exclude-tag", "sunset"): True,
            # The clip can also be one without labels.
            ("--exclude-tag", "boat"): True,
            ("--exclude-tag", "boat", "--min-duration", "100"): True,
            ("--rating-min", "4"): True,
            ("--camera", "x"): True,
            ("--camera", "y"): False,
            ("--choice", "undecided"): True,
            ("--choice", "keep"): False,
            # Its duration and its date are unknown.
            ("--min-duration", "100"): True,
            ("--since", "2020-01-01"): True,
            ("--search", "z.mp4"): True,
            ("--search", "sunset"): False,
            ("--volume", "SHOOT"): False,
            (): True,
        }.items():
            with self.subTest(words):
                report = self.report("find", *words, code=int(named))
                self.assertEqual("warnings" in report, named)
                if named:
                    self.assertIn("'z.mp4'", report["warnings"][0])
                    self.assertIn("'OTHER'", report["warnings"][0])
        # Labels whose path is damaged can belong to it too.
        self.report("find", "--camera", "y")
        for path in (b"z\xff.mp4", b"z.mp4"):
            self.sql("UPDATE library SET path=? WHERE id=?", path, uid)
            report = self.report("find", "--camera", "x", code=1)
            self.assertIn("'z.mp4'", report["warnings"][0])
        self.sql("UPDATE library SET path='z.mp4' WHERE id=?", uid)
        # The ID is known. Then only the present labels count.
        self.scan()
        self.report("scan", self.base / "other", "--volume", "OTHER")
        self.set_other("protections", "null")
        self.assertNotIn("warnings", self.report("find", "--exclude-tag", "boat"))
        self.report("find", "--tag", "boat", code=1)
        self.report("find", "--tag", "boat", "--min-duration", "100", code=1)

    def test_damaged_clip_beside_a_result_is_named(self):
        """Its labels do not match, but another clip of its volume is in the result."""
        self.collect()
        self.other_volume()
        (self.base / "other" / "y.mp4").write_bytes(b"second clip")
        self.report("scan", self.base / "other", "--volume", "OTHER")
        for item in self.report("find", "--volume", "OTHER")["items"]:
            self.report("tag", "add", item["id"], "--camera", item["path"][0])
        self.set_other("stamp", "null")
        for volume in ([], ["--volume", "OTHER"]):
            report = self.report("find", "--camera", "y", *volume, code=1)
            self.assertEqual([item["path"] for item in report["items"]], ["y.mp4"])
            self.assertIn("'z.mp4'", report["warnings"][0])

    def test_ordinary_scan_ends_an_empty_list_of_streams(self):
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value=test_damaged_state.META) as probe,
        ):
            self.scan("--profile", "light")
            self.save()
            self.damage("metadata", EMPTY_STREAMS)
            probe.reset_mock()
            for _ in range(2):
                self.scan("--profile", "light")
                self.assertEqual(probe.call_count, 1)
            good = json.dumps(test_damaged_state.META)
            self.assertEqual(self.clips("metadata"), [(good,)] * 3)


if __name__ == "__main__":
    unittest.main()
