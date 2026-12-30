"""A mark whose clip changed stays in force until a person ends exactly this one."""

import io
import json
import os
import shlex
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from functools import partial
from unittest.mock import Mock, patch

from pyvidsort import catalog, library, marks, review, versions, web_plans
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main, parser
from pyvidsort.purge import Purge
from pyvidsort.review import CleanupGuards, Decisions, Session
from pyvidsort.scan import describe_unlisted
from pyvidsort.workspace import Workspace
from tests import test_purge_other_path, test_second_mount
from tests.test_commands import read_by_shells

B, A, C = "v/b.mp4", "v/a.mp4", "v/c.mp4"
CLEAR = {"choice": None, "trim": None}


class MarkTests(unittest.TestCase):
    """T has equal clips in the folder v."""

    start = test_purge_other_path.OtherPathTests.start
    set_duration = test_purge_other_path.OtherPathTests.set_duration
    seen_scan = test_purge_other_path.OtherPathTests.scan
    mark = test_purge_other_path.OtherPathTests.mark
    decide = test_purge_other_path.OtherPathTests.decide
    invoke = test_purge_other_path.OtherPathTests.invoke
    approve = test_purge_other_path.OtherPathTests.approve
    queue = test_purge_other_path.OtherPathTests.queue
    purge = test_purge_other_path.OtherPathTests.purge
    restore = test_purge_other_path.OtherPathTests.restore
    freeze = test_purge_other_path.OtherPathTests.freeze
    interrupt = test_purge_other_path.OtherPathTests.interrupt
    journal = test_purge_other_path.OtherPathTests.journal

    def setUp(self):
        test_purge_other_path.OtherPathTests.setUp(self)
        self.begin()

    def begin(self):
        self.start()
        self.link.unlink()
        self.scan()

    def scan(self, *options, code=0):
        report = self.invoke(
            *("scan", self.root, "-r", "--volume", "T", "--profile", "inventory", *options),
            code=code,
        )
        self.set_duration()
        return report

    def terminal(self, *args, code=0):
        """Run a command as a person does. Return its text."""
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = main([*map(str, args), "--work-dir", str(self.home)])
        self.assertEqual(result, code, out.getvalue())
        return out.getvalue()

    def follow(self, command, *more):
        """Run a printed command with this work folder, as a shell would read it."""
        program, *words = shlex.split(command)
        self.assertEqual(program, "pyvidsort")
        for name, result in read_by_shells(command).items():
            self.assertEqual(result, (words, b""), (name, command))
        return self.terminal(*words, *more)

    def commands(self, text):
        """Return the printed commands without the option for the work folder that each needs."""
        place = f" --work-dir {self.home.resolve()}"
        found = [line.strip() for line in text.splitlines() if "  pyvidsort tag release" in line]
        self.assertEqual([line for line in found if not line.endswith(place)], [])
        return [line[: -len(place)] for line in found]

    def change(self, path=B):
        """Change the permissions of a clip. Its content, size and time stay the same."""
        clip = self.root / path
        clip.chmod(0o600 if clip.stat().st_mode & 0o77 else 0o644)

    def replace(self, path=B, data=b"another recording"):
        (self.root / path).write_bytes(data)

    def saved(self):
        """Return the marks, their evidence, the labels and the history of the labels."""
        with library.connect(self.home) as db:
            db.row_factory = None
            tables = ("marks", "mark_context", "library", "changes")
            return [db.execute(f"SELECT * FROM {name} ORDER BY 1,2").fetchall() for name in tables]

    def sql(self, statement, *values):
        with closing(sqlite3.connect(self.home / "review.sqlite")) as db, db:
            return db.execute(statement, values).fetchall()

    def listed(self, *options):
        report = self.invoke("history", "--marks", *options)
        self.assertEqual(report["files"], len(report["marks"]))
        return report["marks"]

    def refused(self, code=2):
        """Return the text of a refused plan. It changes nothing."""
        before = self.saved()
        text = self.freeze(code=code)["errors"][0]["error"]
        self.assertEqual(self.saved(), before)
        # Only a command may show where the work folder is.
        shown = text.replace(f" --work-dir {self.home.resolve()}", "")
        self.assertNotIn(str(self.home), shown)
        return text

    def reject(self, path=B):
        self.decide("T", path, "--reject")

    def kept(self, choice="keep", path=B, reference=None, changed=B):
        """Mark a clip, change a file, scan and reject the clip B. Return the scan."""
        self.mark(choice, path, reference)
        if changed:
            self.change(changed)
        report = self.scan()
        self.reject()
        return report

    def clear_in_review(self, path=B):
        """Press Clear in the review of the listed clip."""
        session = self.queue(path)
        (item,) = session.snapshot()["items"]
        self.assertIsNone(item["decision"]["choice"])
        session.mark({"key": item["key"], "revision": item["decision"]["revision"], **CLEAR})

    def quarantine(self):
        self.freeze()
        self.approve("quarantine", "--plan", self.plan, "--apply")
        self.assertFalse(self.clip.exists())
        return self.invoke("restore", "--volume", "T")["entries"][0]["id"]

    def mark_range(self, choice, interval, path=B, reference=None):
        """Mark another passage than from 1 to 2 seconds. A reference is a path and a range."""
        queue = test_purge_other_path.OtherPathTests.queue
        with patch.object(test_purge_other_path, "Session") as made:
            queue(self, path)
        ((_, _, result), _) = made.call_args
        result["queue"][0]["interval"] = interval
        if reference:
            side = {"path": reference[0], "source": "original", "interval": reference[1]}
            result["queue"][0]["reference"] = side
        session = Session(self.db, self.home, result)
        (item,) = session.snapshot()["items"]
        revision = item["decision"]["revision"]
        session.mark({"key": item["key"], "revision": revision, "choice": choice, "trim": None})
        return "pyvidsort tag release mark-" + item["key"][:32]

    def reject_segment(self):
        """Mark all of B as Delete. The cleanup then moves the file and encodes nothing."""
        return self.mark_range("delete", [0, 7])

    def test_keep_and_references_name_a_command_that_clears_them(self):
        """Keep, and a clip that is the reference of each kind of mark."""
        cases = {
            "Keep": ("keep", B, None),
            "reference of Keep": ("keep", A, B),
            "reference of Trim": ("trim", A, B),
            "reference of Delete": ("delete", A, B),
        }
        for name, (choice, path, reference) in cases.items():
            for changed in (B, A):
                with self.subTest(name, changed=changed):
                    self.begin()
                    if choice == "trim":
                        self.trim(path, reference)
                        self.change(changed)
                        self.scan()
                        self.reject()
                    else:
                        self.kept(choice, path, reference, changed)
                    text = self.refused()
                    (mark,) = self.listed("--volume", "T")
                    self.assertIn(f"  {path!r} · {choice.capitalize()} ", text)
                    self.assertIn(f"set {mark['set_utc']} UTC", text)
                    if reference:
                        self.assertIn(f"reference {reference!r} 1.000–2.000 s", text)
                    self.assertIn("--work-dir", text)
                    # The review cannot clear a mark of an earlier version.
                    if path == changed == B:
                        self.clear_in_review()
                        self.assertEqual(self.refused(), text)
                    (command,) = self.commands(text)
                    before = self.saved()
                    preview = self.follow(command)
                    self.assertEqual(self.saved(), before)
                    self.assertIn("Preview only", preview)
                    self.assertIn("Ends: " + repr(path), preview)
                    self.follow(command, "--apply")
                    self.assertEqual(self.listed(), [])
                    self.assertIsNone(self.freeze().get("errors"))

    def trim(self, path, reference=None):
        """Trim 1.2 to 1.8 seconds in the reviewed passage."""
        with patch.object(Session, "mark", autospec=True) as saved:
            self.mark("keep", path, reference)
        ((session, body), _) = saved.call_args
        session.mark({**body, "choice": "trim", "trim": [1.2, 1.8]})

    def test_own_cut_of_an_earlier_version_blocks_nothing(self):
        """An old Trim or Delete never becomes a cut of the changed file."""
        for choice in ("trim", "delete"):
            with self.subTest(choice):
                self.begin()
                self.trim(B) if choice == "trim" else self.mark("delete", B)
                self.change()
                report = self.scan()
                (mark,) = report["marks_to_review"]
                self.assertEqual((mark["path"], mark["protects"]), (B, []))
                (mark,) = self.listed()
                self.assertEqual((mark["choice"], mark["state"]), (choice, "details"))
                self.assertEqual(mark["range"], [1.2, 1.8] if choice == "trim" else [1, 2])
                self.plan.unlink(missing_ok=True)
                text = self.error("plan", "--volume", "T", "--out", self.plan)
                self.assertIn("No pending reviewed rejects or segment cuts", text)
                self.reject()
                (entry,) = self.freeze()["recordings"]
                self.assertEqual((entry["cuts"], entry["output"]), ([], None))
                self.follow(mark["command"], "--apply")
                self.assertEqual(self.listed(), [])
                batch = f"{mark['id']}-{mark['revision'] + 1}"
                self.terminal("tag", "undo", batch, "--apply")
                (again,) = self.listed()
                self.assertEqual(again["range"], mark["range"])
                self.assertEqual(again["state"], "details")

    def test_changed_reference_of_another_clip_stops_every_plan_until_the_mark_ends(self):
        self.kept("delete", A, C, changed=C)
        text = self.refused()
        self.assertTrue(text.startswith("Reviewed source, LRF or reference changed."), text)
        self.assertIn(f"{A!r} · Delete 1.000–2.000 s, reference {C!r}", text)
        (mark,) = self.listed()
        self.assertEqual(mark["state"], "reference")
        (command,) = self.commands(text)
        self.assertIn("No plan of this volume works until you end this mark", self.follow(command))
        self.follow(command, "--apply")
        self.freeze()

    def test_plan_names_all_marks_with_a_changed_reference(self):
        self.mark("delete", A, C)
        self.mark("keep", B, C)
        self.change(C)
        self.scan()
        self.reject()
        commands = self.commands(self.refused())
        self.assertEqual(len(set(commands)), 2)
        self.follow(commands[0], "--apply")
        self.assertEqual(self.commands(self.refused()), commands[1:])

    def test_mark_of_the_listed_clip_names_its_command_too(self):
        for choice, path, reference in (("keep", B, None), ("delete", A, B), ("delete", B, None)):
            with self.subTest(choice, reference=reference):
                self.begin()
                self.kept(choice, path, reference, changed=None)
                text = self.refused()
                self.assertIn("conflicts with segment choices or a reviewed reference.", text)
                (command,) = self.commands(text)
                preview = self.follow(command)
                self.assertIn("The segment review can clear it too.", preview)
                note = "The cut that this mark asks for ends too."
                self.assertEqual(note in preview, choice == "delete")
                self.follow(command, "--apply")
                self.freeze()

    def test_cut_of_a_part_that_an_earlier_version_keeps(self):
        self.mark("keep", B)
        self.change()
        self.scan()
        self.mark("delete", B)
        text = self.refused()
        self.assertIn("A saved Keep range protects this recording.", text)
        self.assertIn(f"{B!r} · Keep", text)
        self.follow(self.commands(text)[0], "--apply")
        (cut,) = self.freeze()["recordings"][0]["marks"]
        self.assertEqual((cut["choice"], cut["range"]), ("delete", [1, 2]))

    def test_cut_that_overlaps_another_mark_of_this_version(self):
        """The refusal names only what blocks the cut, and never the cut itself."""
        for first, choice, path in (
            ("A cut overlaps a Keep mark or a reference range.", "keep", B),
            ("A referenced recording must remain available.", "delete", A),
        ):
            with self.subTest(first):
                self.begin()
                self.reject_segment()
                self.mark(choice, path, None if path == B else B)
                text = self.refused()
                self.assertTrue(text.startswith(first), text)
                (command,) = self.commands(text)
                self.assertIn(f"{path!r} · {choice.capitalize()} 1.000–2.000 s", text)
                self.follow(command, "--apply")
                (entry,) = self.freeze()["recordings"]
                self.assertEqual(entry["marks"][0]["range"], [0, 7])

    def test_cut_names_only_the_marks_that_it_overlaps(self):
        self.mark_range("delete", [1, 3])
        wanted = {
            self.mark_range("keep", [2.5, 4]),
            self.mark_range("keep", [5, 6], B, (B, [0, 1.5])),
        }
        for choice, interval, path, reference in (
            ("keep", [3, 4], B, None),  # It starts where the cut ends.
            ("keep", [0, 1], B, None),
            ("keep", [1, 3], A, None),  # Another clip has the same passage.
            ("delete", [1, 2], B, (B, [4, 5])),
            ("delete", [1, 2], B, (C, [1, 2])),  # Another cut, with a reference elsewhere.
        ):
            self.mark_range(choice, interval, path, reference)
        text = self.refused()
        self.assertTrue(text.startswith("A cut overlaps a Keep mark"), text)
        self.assertEqual(set(self.commands(text)), wanted)

    def test_refusal_names_three_marks_and_counts_the_others(self):
        named = [self.mark_range("keep", [i, i + 1]) for i in range(5)]
        self.reject()
        with patch.object(marks, "read", wraps=marks.read) as read:
            text = self.refused()
        self.assertEqual(read.call_count, 3)
        self.assertEqual(len(set(self.commands(text)) & set(named)), 3)
        self.assertIn("\n  2 more.\n", text)

    def test_only_the_named_mark_ends(self):
        """A hold, a mark of another clip and another mark of this clip stay."""
        self.mark("keep", A, B)
        self.mark("keep", C)
        self.decide("T", C, "--keep")
        self.change(A)
        self.kept()
        text = self.refused()
        commands = self.commands(text)
        self.assertEqual(len(commands), 2)
        first = next(m for m in self.listed() if m["path"] == B)
        others = [m for m in self.listed() if m["path"] != B]
        before = self.saved()
        (own,) = [command for command in commands if first["id"] in command]
        self.follow(own, "--apply")
        after = self.saved()
        self.assertEqual(after[1:], before[1:])
        (added,) = [row for row in after[0] if row not in before[0]]
        self.assertEqual(added[1:5], (first["revision"] + 1, None, None, None))
        self.assertEqual([m for m in self.listed()], others)
        # The reference in the mark of the other clip still blocks.
        text = self.refused()
        self.assertEqual(self.commands(text), [c for c in commands if c != own])
        self.assertIn("A saved reference range protects this recording.", text)
        with self.assertRaises(ValueError):
            library.check_hold(self.home, "T", C)

    def test_preview_and_undo(self):
        self.kept()
        (mark,) = self.listed()
        before = self.saved()
        for words in ((), ("--preview",)):
            report = self.invoke("tag", "release", mark["id"], *words)
            self.assertEqual((report["applied"], report["batch"]), (False, None))
        text = self.terminal("tag", "release", mark["id"])
        self.assertIn("The file details of this clip changed after the mark", text)
        self.assertIn(f"It blocks the cleanup of: {B!r}", text)
        self.assertIn("this mark no longer protects it", text)
        self.assertNotIn("The cut", text)
        (line,) = [line for line in text.splitlines() if line.startswith("To end this mark: ")]
        self.assertEqual(self.saved(), before)
        self.assertIn(f" --revision {mark['revision']} ", line)
        self.assertTrue(line.endswith(" --apply"), line)
        text = self.follow(line.partition(": ")[2])
        self.assertIn(f"It no longer blocks the cleanup of: {B!r}", text)
        self.freeze()
        undo = text.rpartition("To undo: ")[2].strip()
        ended = self.saved()
        report = self.invoke(*shlex.split(undo.replace(" --apply", ""))[1:])
        self.assertEqual((report["applied"], self.saved()), (False, ended))
        self.assertIn("Set again: " + repr(B), self.follow(undo))
        # The undo is a new revision, and the mark protects as before.
        (again,) = self.listed()
        same = ("id", "path", "choice", "range", "references", "state", "protects")
        self.assertEqual({k: again[k] for k in same}, {k: mark[k] for k in same})
        self.assertEqual(again["revision"], mark["revision"] + 2)
        self.assertIn("A saved Keep range protects this recording.", self.refused())
        self.assertIn("changed after the release", self.error("tag", "undo", *undo.split()[3:]))

    def error(self, *words):
        """A refused command changes nothing."""
        before = self.saved()
        text = self.invoke(*words, code=2)["errors"][0]["error"]
        self.assertEqual(self.saved(), before)
        return text

    def test_command_of_a_preview_ends_only_what_it_showed(self):
        """Somebody can end the mark and set it again after the preview."""
        self.kept()
        (mark,) = self.listed()
        shown = self.invoke("tag", "release", mark["id"])["mark"]["command"]
        undo = self.invoke("tag", "release", mark["id"], "--apply")["mark"]["command"]
        self.invoke(*shlex.split(undo)[1:])
        self.assertIn("stale revision", self.error(*shlex.split(shown)[1:]))
        self.assertEqual(len(self.listed()), 1)

    def test_refused_commands_change_nothing(self):
        self.kept()
        (mark,) = self.listed()
        uid, listed = mark["id"], self.invoke("find")["items"][0]["id"]
        for words, reason in (
            (("release", uid, "--revision", "9"), "stale revision"),
            (("release", "mark-" + "0" * 32), "No mark has the ID"),
            (("release", "mark-"), "No mark has the ID"),
            (("release", uid + "-2"), "Use it with tag undo"),
            (("undo", uid), "No release of a mark has the batch ID"),
            (("undo", uid + "-1"), "No release of a mark has the batch ID"),
            (("undo", uid + "-7"), "No release of a mark has the batch ID"),
            (("release", uid, listed), "one ID and no other changes"),
            (("release", uid, uid), "one ID and no other changes"),
            (("release", uid, "--favorite"), "one ID and no other changes"),
            (("release", uid, "--volume", "T"), "one ID and no other changes"),
            (("add", uid, "--tag", "x"), "one ID and no other changes"),
            (("release", uid, "--earlier"), "without --earlier"),
        ):
            with self.subTest(words):
                self.assertIn(reason, self.error("tag", *words, "--apply"))
        self.assertIn("without a clip ID", self.error("history", listed, "--marks"))
        self.assertIn("Unknown volume", self.error("history", "--marks", "--volume", "X"))
        self.terminal("tag", "release", uid, "--apply")
        text = self.error("tag", "release", uid, "--apply")
        self.assertIn("has ended already", text)
        self.follow(text.splitlines()[-1].strip())
        self.assertEqual(self.listed()[0]["id"], uid)

    def test_ambiguous_id_ends_nothing(self):
        self.kept()
        (mark,) = self.listed()
        ((key,),) = self.sql("SELECT DISTINCT segment FROM marks")
        twin = key[:32] + "f" * 32
        self.sql("INSERT INTO marks(segment,revision,choice) VALUES(?,1,'keep')", twin)
        self.assertIn("More than one mark", self.error("tag", "release", mark["id"], "--apply"))

    def test_scan_reports_a_mark_once_and_never_ends_it(self):
        self.mark("keep", B)
        self.mark("delete", A, C)
        before = self.saved()[:2]
        self.assertEqual(self.scan()["marks_to_review"], [])
        self.change()
        report = self.scan()
        (mark,) = report["marks_to_review"]
        self.assertEqual((mark["path"], mark["state"]), (B, "details"))
        self.assertEqual((mark["protects"], mark["no_longer_protects"]), ([B], []))
        text = "\n".join(describe_unlisted(report))
        self.assertIn(
            "1 saved mark does not fit the listed files any more, and the segment review does not "
            f"show it: {B!r}",
            text,
        )
        self.assertIn(f"still blocks the cleanup of: {B!r}", text)
        command = text.rpartition(": ")[2]
        self.assertIn(f"{B!r} · Keep", self.follow(command))
        self.assertEqual(self.scan()["marks_to_review"], [])
        # Another recording takes the path. The mark stays, but it protects nothing now.
        self.replace()
        report = self.scan()
        (mark,) = report["marks_to_review"]
        self.assertEqual((mark["state"], mark["no_longer_protects"]), ("changed", [B]))
        text = "\n".join(describe_unlisted(report))
        self.assertIn(f"does not protect the file at this path any more: {B!r}", text)
        self.assertNotIn("still blocks", text)
        (self.root / C).unlink()
        report = self.scan()
        self.assertEqual([m["path"] for m in report["marks_to_review"]], [A])
        self.assertIn(repr(C), "\n".join(describe_unlisted(report)))
        self.assertEqual(self.saved()[:2], before)
        self.assertEqual(
            {m["path"]: m["state"] for m in self.listed()}, {B: "changed", A: "reference"}
        )

    def printed(self, *words):
        """Run a command as it is printed, without another option for the work folder."""
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(main([*map(str, words)]), 0, out.getvalue())
        return out.getvalue()

    def test_commands_after_a_scan_name_the_work_folder(self):
        """They run as printed, also for the clips whose labels stay behind."""
        self.mark("keep", B)
        self.reject()
        self.change()
        words = ("scan", self.root, "-r", "--volume", "T", "--profile", "inventory")
        spec = {"schema": 1, "roots": [{"name": "T", "path": str(self.root)}], "stages": ["scan"]}
        job = self.home.with_name("job.json")
        job.write_text(json.dumps(spec))
        args = ("web", "--workspace", "--volume", "T", "--scan-folder", str(self.root))

        def in_browser():
            options = parser().parse_args([*args, "--work-dir", str(self.home)])
            session = Workspace(self.db, self.home, options)
            session.work(Mock(), {"action": "scan", "profile": "inventory"})
            self.assertEqual(session.error, "")
            return session.message

        for number, scan in enumerate(
            (lambda: self.terminal(*words), lambda: self.terminal("batch", "run", job), in_browser)
        ):
            with self.subTest(number):
                if number:
                    self.set_duration()
                    self.mark("keep", B)
                    self.reject()
                    self.change()
                lines = [line.strip() for line in scan().splitlines() if "To list" in line]
                labels, listed = [line.partition(": ")[2] for line in lines]
                self.assertIn(f"{B!r} · Keep", self.printed(*shlex.split(listed)[1:]))
                self.assertIn("v/b.mp4", self.printed(*shlex.split(labels)[1:]))
                self.assertIn("history --volume T --work-dir", labels)

    def test_command_after_a_scan_with_a_name_that_nobody_can_type(self):
        report = {"volume": "\x1b[2J", "marks_to_review": [], "labels": None}
        moved = {"moved": 0, "rejects": 1, **dict.fromkeys(versions.LEFT, 0)}
        entry = {"path": B, "protects": [], "no_longer_protects": []}
        lines = describe_unlisted({**report, "labels": moved, "marks_to_review": [entry]})
        self.assertTrue(lines[1].endswith(": pyvidsort history"), lines)
        self.assertTrue(lines[-1].endswith(": pyvidsort history --marks"), lines)
        report = {**report, "volume": "-b", "labels": moved, "marks_to_review": [entry]}
        lines = describe_unlisted(report)
        self.assertTrue(lines[1].endswith(" history --volume=-b"), lines)
        self.assertTrue(lines[-1].endswith(" history --marks --volume=-b"), lines)

    def test_scan_says_that_a_new_device_number_ends_the_protection(self):
        with self.db:
            # The list and the mark have the number that the drive had before.
            self.db.execute("UPDATE roots SET device=device+1")
            for path, stamp in self.db.execute("SELECT path,stamp FROM clips").fetchall():
                device, *rest = json.loads(stamp)
                stamp = json.dumps([device + 1, *rest])
                self.db.execute("UPDATE clips SET stamp=? WHERE path=?", (stamp, path))
        with patch.object(Session, "opened"), patch.object(Session, "check_volume"):
            self.mark("keep", B)
        self.assertEqual(self.listed()[0]["state"], "shown")
        report = self.scan("--confirm-root")
        self.assertTrue(report["remapped"])
        (mark,) = report["marks_to_review"]
        self.assertEqual((mark["state"], mark["no_longer_protects"]), ("root", [B]))
        (mark,) = self.listed()
        self.assertEqual((mark["state"], mark["protects"]), ("root", []))
        self.follow(mark["command"], "--apply")
        self.assertEqual(self.listed(), [])

    def test_scan_after_an_interrupted_one_reports_the_mark(self):
        self.mark("keep", B)
        self.change()
        with patch.object(catalog, "same_files", side_effect=OSError("lost")):
            report = self.scan(code=1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["marks_to_review"], [])
        self.assertEqual([m["path"] for m in self.scan()["marks_to_review"]], [B])

    def test_scan_without_readable_marks_says_so(self):
        self.mark("keep", B)
        with patch.object(marks, "standing", side_effect=sqlite3.DatabaseError):
            report = self.scan()
        self.assertIsNone(report["marks_to_review"])
        self.assertIn("Could not read the saved marks", "\n".join(describe_unlisted(report)))

    def test_scan_does_not_report_a_cut_that_a_cleanup_carried_out(self):
        self.reject_segment()
        run = self.quarantine()
        self.assertEqual(self.scan()["marks_to_review"], [])
        self.restore(run)
        self.assertEqual(self.scan()["marks_to_review"], [])
        (mark,) = self.listed()
        self.assertEqual((mark["state"], mark["protects"]), ("details", []))

    def test_scan_does_not_create_the_file_of_the_marks(self):
        (self.home / "review.sqlite").unlink(missing_ok=True)
        self.assertEqual(self.scan()["marks_to_review"], [])
        self.assertFalse((self.home / "review.sqlite").exists())
        self.assertEqual(self.listed(), [])

    def test_mark_does_not_move_to_a_changed_clip(self):
        """Labels move, because a person gave them to the recording. A mark names what one saw."""
        self.mark("keep", B)
        self.decide("T", B, "--later")
        self.change()
        report = self.scan()
        self.assertEqual(report["labels"]["moved"], 1)
        ((key,),) = self.sql("SELECT DISTINCT segment FROM marks")
        (item,) = self.queue(B).snapshot()["items"]
        self.assertNotEqual(item["key"], key)
        self.assertIsNone(item["decision"]["choice"])

    def test_quarantine_that_a_mark_blocks_or_belongs_to(self):
        self.reject_segment()
        (cut,) = self.listed()
        run = self.quarantine()
        text = self.terminal("tag", "release", cut["id"])
        self.assertIn(f"It is the decision behind these clips in quarantine: {run}", text)
        self.assertIn("you can only restore them", text)
        self.terminal("tag", "release", cut["id"], "--apply")
        text = self.purge(run)
        self.assertIn(f"changed decision protects the original of {B!r}", text)
        self.assertIn("Restore it, scan the volume and review it again.", text)
        self.restore(run)
        self.scan()
        self.reject_segment()
        run = self.quarantine()
        self.assertIsNone(self.purge(run))

    def test_quarantine_after_an_interrupted_purge(self):
        """The entry still needs its decision, and a mark still blocks the rest of the purge."""
        self.mark_range("keep", [3, 4])
        (kept,) = self.listed()
        self.terminal("tag", "release", kept["id"], "--apply")
        cut = self.reject_segment()
        run = self.quarantine()
        self.interrupt(run)
        self.terminal("tag", "undo", f"{kept['id']}-{kept['revision'] + 1}", "--apply")
        self.assertIn(
            f"It is the decision behind these clips in quarantine: {run}", self.follow(cut)
        )
        text = self.terminal("tag", "release", kept["id"])
        self.assertIn(f"It blocks the purge from quarantine of: {run}", text)
        self.assertNotIn("It is the decision", text)
        self.assertNotIn("A damaged entry hides", text)
        (command,) = self.commands(self.purge(run))
        self.assertIn(
            f"It blocked the purge from quarantine of: {run}", self.follow(command, "--apply")
        )
        self.assertIsNone(self.purge(run))
        self.assertNotIn(run, self.follow(cut))

    def test_quarantine_that_a_mark_of_another_path_blocks(self):
        """The mark names the state before the move to quarantine and a second mount of the clip."""
        paths = test_purge_other_path.OtherPathTests("decided")
        paths.setUp()
        self.addCleanup(paths.doCleanups)
        paths.decided(lambda: paths.mark("keep", "w/b.mp4"))
        run = paths.quarantine()
        run = run if isinstance(run, str) else run["id"]
        paths.link.unlink()
        paths.scan()
        self.home = paths.home
        (command,) = self.commands(paths.purge(run))
        self.assertIn(f"It blocks the purge from quarantine of: {run}", self.follow(command))

    def test_quarantine_with_a_damaged_journal(self):
        cut = self.reject_segment()
        run = self.quarantine()
        self.assertNotIn("A damaged entry hides", self.follow(cut))
        self.journal(lambda entry: {k: v for k, v in entry.items() if k != "original"})
        text = self.follow(cut)
        self.assertIn("A damaged entry hides whether a clip in quarantine needs this mark.", text)
        self.assertNotIn(run, text)
        (self.home / "cleanup.sqlite").write_bytes(b"no database" * 100)
        self.assertIn("A damaged entry hides", self.follow(cut))

    def test_state_of_a_mark_with_an_lrf_file(self):
        lrf = self.root / "v" / "b.LRF"
        lrf.write_bytes(b"preview")
        self.scan()
        self.mark("keep", B)
        self.assertEqual(self.listed()[0]["state"], "shown")
        for step in (lambda: lrf.write_bytes(b"new preview"), lrf.unlink):
            step()
            (mark,) = self.scan()["marks_to_review"] or self.listed()
            self.assertEqual((mark["state"], mark["protects"]), ("reference", [B]))
            self.reject(A)
            text = self.refused()
            self.assertIn("Reviewed source, LRF or reference changed.", text)
            self.assertEqual(self.commands(text), ["pyvidsort tag release " + mark["id"]])
        self.assertIn("its reference or an LRF file has", self.terminal("history", "--marks"))

    def test_other_states_of_a_mark(self):
        self.mark("keep", B)
        with self.db:
            self.db.execute("UPDATE clips SET stamp='[1]' WHERE path=?", (B,))
        self.assertEqual(self.listed()[0]["state"], "entry")
        self.scan()
        self.clip.unlink()
        self.scan()
        (mark,) = self.listed()
        self.assertEqual((mark["state"], mark["protects"]), ("missing", []))
        with self.db:
            self.db.execute("DELETE FROM roots")
        (mark,) = self.listed()
        self.assertEqual((mark["state"], mark["protects"]), ("root", []))
        self.follow(mark["command"], "--apply")
        self.assertEqual(self.listed(), [])

    def test_purge_names_a_keep_mark_and_its_command(self):
        self.mark("keep", B)
        (mark,) = self.listed()
        self.terminal("tag", "release", mark["id"], "--apply")
        self.reject()
        run = self.quarantine()
        self.terminal("tag", "undo", f"{mark['id']}-{mark['revision'] + 1}", "--apply")
        text = self.purge(run)
        self.assertIn(f"{B!r} must stay. A saved Keep range protects this recording.", text)
        (command,) = self.commands(text)
        self.assertIn(f"It blocks the purge from quarantine of: {run}", self.follow(command))
        self.follow(command, "--apply")
        self.assertIsNone(self.purge(run))

    def test_mark_without_its_clip_can_end(self):
        for evidence, state in ((None, "unmapped"), ("{", "damaged"), ('{"root": {}}', "damaged")):
            with self.subTest(evidence=evidence):
                self.begin()
                self.mark("keep", B)
                if evidence:
                    self.sql("UPDATE mark_context SET evidence=?", evidence)
                else:
                    self.sql("DELETE FROM mark_context")
                self.reject(A)
                text = self.refused()
                self.assertIn("pyvidsort history --marks", text)
                (mark,) = self.listed("--volume", "T")
                self.assertEqual((mark["state"], mark["path"]), (state, None))
                self.assertIsNone(mark["protects"])
                self.assertIn("Unknown clip · Keep", self.terminal("history", "--marks"))
                self.assertEqual(self.commands(text), ["pyvidsort tag release " + mark["id"]])
                shown = self.follow(mark["command"])
                self.assertIn("cannot tell what it protects", shown)
                # It stops the other volumes too.
                self.assertRegex(shown, "No cleanup (of any volume )?works until you end it")
                self.assertNotIn("this volume works", shown)
                self.follow(mark["command"], "--apply")
                self.plan.unlink(missing_ok=True)
                self.invoke("plan", "--volume", "T", "--clip", A, "--out", self.plan)

    def test_list_works_beside_a_damaged_mark_and_without_the_drive(self):
        self.mark("keep", B)
        self.mark("keep", A)
        ((key,),) = self.sql("SELECT segment FROM mark_context WHERE evidence LIKE '%v/a.mp4%'")
        self.sql("UPDATE mark_context SET evidence='[]' WHERE segment=?", key)
        self.root.rename(self.root.with_name("away"))
        states = {m["state"]: m for m in self.listed()}
        self.assertEqual(set(states), {"shown", "damaged"})
        self.assertIsNone(states["shown"]["protects"])
        text = self.terminal("history", "--marks")
        self.assertIn("Another mark or the journal is damaged", text)
        self.assertIn(
            "The drive is not connected", self.terminal("tag", "release", states["shown"]["id"])
        )

    def test_list_puts_hidden_marks_first_and_hides_nothing(self):
        self.mark("keep", A)
        self.mark("delete", C)
        self.mark("keep", B)
        self.change()
        self.scan()
        self.assertEqual([m["path"] for m in self.listed()], [B, A, C])
        # The plain history lists clip versions, and its report did not change.
        self.assertEqual(self.invoke("history"), self.invoke("history", "--volume", "T"))
        self.assertNotIn("marks", self.invoke("history"))
        text = self.terminal("history", "--marks", "--redact")
        self.assertNotIn("mp4", text)

    def test_page_names_an_earlier_mark_on_a_rejected_clip(self):
        self.kept()
        service = Cleanup(Session.recovery(self.db, self.home, "T"), enabled=True)
        (row,) = web_plans.overview(service)["rejected"]["blocked"]
        self.assertEqual(row["path"], B)
        self.assertIn(f"Blocked by an earlier mark: {B!r} · Keep 1.000–2.000 s", row["blocked"])
        self.follow(row["blocked"].partition(" run: ")[2], "--apply")
        self.assertEqual(web_plans.overview(service)["rejected"]["blocked"], [])

    def reads(self, times):
        """Open the cleanup page. Count how often it reads the marks, not how long this takes."""
        service = Cleanup(Session.recovery(self.db, self.home, "T"), enabled=True)
        with (
            patch.object(marks, "readonly", wraps=marks.readonly) as single,
            patch.object(review, "active_marks", wraps=review.active_marks) as every,
        ):
            report = web_plans.overview(service)
        self.assertEqual((single.call_count, every.call_count), (times, 1))
        return report

    def test_page_reads_the_marks_once(self):
        clips = [B, A, C, *(f"v/n{i}.mp4" for i in range(5))]
        for path in (*clips[3:], "v/z.mp4"):  # The last one is the copy that stays.
            self.replace(path, b"0123456789")
        self.scan()
        for path in clips:
            self.mark("delete", path)
            self.change(path)
        self.scan()
        for path in clips:
            self.reject(path)
        # An old cut blocks no clip, so there is no mark to name.
        self.assertEqual(self.reads(0)["rejected"]["blocked_files"], 0)
        for path in clips:
            self.mark("keep", path)
        self.mark_range("keep", [3, 4])
        for path in clips:
            self.change(path)
        self.scan()
        for path in clips:
            self.reject(path)
        with patch.object(web_plans, "NAMED", 99):
            rows = {row["path"]: row["blocked"] for row in self.reads(1)["rejected"]["blocked"]}
        self.assertEqual(rows.keys(), set(clips))
        for path, text in rows.items():
            self.assertIn(f"Blocked by an earlier mark: {path!r} · Keep", text)
            self.assertEqual("This is 1 of 2 such marks." in text, path == B)
        # No result lasts longer than one page.
        uid = shlex.split(rows[A].partition(" run: ")[2])[3]
        self.terminal("tag", "release", uid, "--apply")
        self.assertEqual(self.reads(1)["rejected"]["blocked_files"], len(clips) - 1)

    def test_page_does_not_read_a_damaged_mark_for_each_clip(self):
        self.replace("v/z.mp4", b"0123456789")
        self.scan()
        self.mark("keep", A)
        for path in (A, B, C):
            self.reject(path)
        self.sql("UPDATE mark_context SET evidence='{'")
        service = Cleanup(Session.recovery(self.db, self.home, "T"), enabled=True)
        with patch.object(review, "active_marks", wraps=review.active_marks) as every:
            report = web_plans.overview(service)
        self.assertEqual(every.call_count, 1)
        self.assertEqual(len(report["trouble"]), 1)
        self.assertIn("damaged review mark", report["trouble"][0])

    def test_active_marks_refuse_a_damaged_choice_or_protection(self):
        self.mark("keep", A)
        ((saved,),) = self.sql("SELECT evidence FROM mark_context")
        for part in (
            "choice",
            "range",
            "number",
            "volume",
            "companion",
            "inode",
            "spelling",
            "path",
            "interval",
        ):
            with self.subTest(part=part):
                data = json.loads(saved)
                card = data["item"]["cards"][0]
                if part == "range":
                    card["interval"] = [5, 2]
                elif part == "number":
                    card["interval"] = [0, 10**400]
                elif part == "volume":
                    data["root"]["name"] = "elsewhere"
                elif part == "inode":
                    data["root"]["inode"] = int(data["root"]["inode"])
                elif part == "spelling":
                    data["root"]["inode"] = "0" + data["root"]["inode"]
                elif part == "path":
                    card["path"] = "other.mp4"
                elif part == "interval":
                    data["sources"][card["id"]]["interval"] = [123, 124]
                elif part == "companion":
                    data["sources"][card["id"]]["companion"] = {"stamp": "null"}
                self.sql("UPDATE marks SET choice=?", "?" if part == "choice" else "keep")
                self.sql("UPDATE mark_context SET evidence=?", json.dumps(data))
                with (
                    library.connect(self.home) as db,
                    self.assertRaisesRegex(review.Stale, "damaged review mark"),
                ):
                    list(review.active_marks(db, "T"))

    def test_page_does_not_hide_a_block_that_it_cannot_describe(self):
        self.kept()
        service = Cleanup(Session.recovery(self.db, self.home, "T"), enabled=True)
        with patch.object(marks, "readonly", side_effect=sqlite3.DatabaseError):
            (row,) = web_plans.overview(service)["rejected"]["blocked"]
        self.assertIn("Blocked by an earlier mark. To list all marks", row["blocked"])
        self.assertIn(f"{B!r} · Keep", self.follow(row["blocked"].partition(" run: ")[2]))

    def test_workspace_names_a_mark_with_a_changed_reference(self):
        """The review opens no mark then, so the page must say what to do."""
        self.kept("delete", A, C, changed=C)
        words = ("web", "--volume", "T", "--workspace", "--work-dir", str(self.home))
        workspace = Workspace(self.db, self.home, parser().parse_args(words))
        self.assertEqual(workspace.current.items, {})
        (command,) = self.commands(workspace.error)
        self.follow(command, "--apply")
        self.assertEqual(Workspace(self.db, self.home, parser().parse_args(words)).error, "")

    def test_names_cannot_reach_the_terminal_as_control_characters(self):
        name = "v/\x1b[31mb.mp4"
        (self.root / name).write_bytes(b"0123456789")
        self.scan()
        self.mark("keep", name)
        (self.root / name).chmod(0o600)
        self.scan()
        text = self.terminal("history", "--marks")
        self.assertNotIn("\x1b", text)
        self.assertIn("\\x1b[31mb.mp4", text)

    def test_damaged_words_cannot_reach_the_terminal(self):
        """The mark can still end with the printed command."""
        bad = "\x1b[2J\n"
        for column, value in (
            ("choice", bad),
            ("choice", b"\x1b"),
            ("created", bad),
            ("created", 7),
            ("segment", bad),
            ("segment", bad.encode()),
        ):
            for evidence in (True, False):
                with self.subTest(column, value=value, evidence=evidence):
                    self.begin()
                    self.mark("keep", A, B)
                    self.sql(f"UPDATE marks SET {column}=?", value)
                    if column == "segment":
                        self.sql("UPDATE mark_context SET segment=?", value)
                    if not evidence:
                        self.sql("UPDATE mark_context SET evidence='{'")
                    self.change()
                    self.scan()
                    self.reject()
                    service = Cleanup(Session.recovery(self.db, self.home, "T"), enabled=True)
                    page = json.dumps(web_plans.overview(service), ensure_ascii=False)
                    texts = [page, self.refused(), self.terminal("history", "--marks")]
                    (mark,) = self.listed()
                    self.assertRegex(mark["id"], "^mark-[0-9a-f]{32}$")
                    texts.append(self.follow(mark["command"]))
                    texts.append(self.follow(mark["command"], "--apply"))
                    for text in texts:
                        self.assertTrue(text.replace("\n", "").isprintable(), text)
                        self.assertNotIn("[2J\n", text)
                    self.assertEqual(self.listed(), [])
                    self.freeze()

    def test_usual_work_folder_needs_no_remark(self):
        self.kept()
        plan, out = ["plan", "--volume", "T", "--out", str(self.plan)], io.StringIO()
        with (
            patch.dict(os.environ, PYVIDSORT_HOME=str(self.home)),
            redirect_stdout(out),
            redirect_stderr(out),
        ):
            self.assertEqual(main(plan), 2)
        self.assertIn("pyvidsort tag release mark-", out.getvalue())
        self.assertNotIn("--work-dir", out.getvalue())
        text = self.terminal("history", "--marks")
        self.assertIn(f"--work-dir {self.home}", text)

    def test_list_and_guard_agree(self):
        """The list says that a mark protects a clip exactly if the check refuses this clip."""
        self.mark("keep", B)
        self.mark("delete", A, C)
        for step in (lambda: None, self.change, lambda: self.replace(C)):
            step()
            self.scan()
            told = {path for mark in self.listed() for path in mark["protects"]}
            refused = set()
            for path in (A, B, C):
                (stamp,) = self.db.execute(
                    "SELECT stamp FROM clips WHERE path=?", (path,)
                ).fetchone()
                guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
                try:
                    guards.check(path, json.loads(stamp), [])
                except ValueError:
                    refused.add(path)
            self.assertEqual(told, refused)

    def test_clear_in_the_review_can_be_undone_too(self):
        self.mark("keep", B)
        (mark,) = self.listed()
        ((key,),) = self.sql("SELECT DISTINCT segment FROM marks")
        Decisions(self.home).save(key, mark["revision"], None, None)
        self.terminal("tag", "undo", f"{mark['id']}-{mark['revision'] + 1}", "--apply")
        self.assertEqual(self.listed()[0]["path"], B)


class OtherVolumeTests(unittest.TestCase):
    """T has the folder v and a mark on v/b.mp4. N is a second mount of v."""

    setUp = test_second_mount.SecondMountTests.setUp
    mounted = test_second_mount.SecondMountTests.mounted
    start = test_second_mount.SecondMountTests.start
    scan = test_second_mount.SecondMountTests.scan
    scan_outer = test_second_mount.SecondMountTests.scan_outer
    move_outer = test_second_mount.SecondMountTests.move_outer
    decide = test_second_mount.SecondMountTests.decide
    freeze = test_second_mount.SecondMountTests.freeze
    mark = test_second_mount.SecondMountTests.mark
    invoke = test_second_mount.SecondMountTests.invoke
    terminal = MarkTests.terminal
    follow = MarkTests.follow
    commands = MarkTests.commands
    listed = MarkTests.listed
    sql = MarkTests.sql
    quarantine = test_second_mount.SecondMountTests.quarantine
    approve = test_second_mount.SecondMountTests.approve

    def test_list_and_preview_name_clips_of_other_volumes(self):
        """The list names a clip of N exactly if a plan of N refuses it because of the mark."""
        there = [{"volume": "N", "path": "b.mp4"}]
        line = "in other volumes too: 'b.mp4' of 'N'"
        for choice, path, reference, found in (
            ("keep", "v/b.mp4", None, there),
            ("delete", "v/a.mp4", "v/b.mp4", there),
            ("delete", "v/b.mp4", None, []),
        ):
            with self.subTest(choice, reference=reference):
                self.start(partial(self.mark, choice, path, reference))
                self.scan_outer()
                self.move_outer()
                with self.mounted():
                    (mark,) = self.listed()
                    self.assertEqual((mark["protects"], mark["protects_elsewhere"]), ([], found))
                    self.assertEqual(self.listed("--volume", "T"), [mark])
                    self.assertEqual(self.listed("--volume", "N"), [])
                    texts = [self.terminal("history", "--marks"), self.follow(mark["command"])]
                self.assertEqual([line in text for text in texts], [bool(found)] * 2)
                self.freeze(code=2 if found else 0)
                with self.mounted():
                    text = self.follow(mark["command"], "--apply")
                    self.assertEqual(
                        "It no longer blocks cleanup in other volumes: 'b.mp4' of 'N'" in text,
                        bool(found),
                    )
                    undo = text.rpartition("To undo: ")[2].strip()
                    report = self.invoke(*shlex.split(undo)[1:])
                    self.assertEqual(report["mark"]["protects_elsewhere"], found)

    def test_mark_on_a_clip_that_both_volumes_list(self):
        self.start(partial(self.mark, "keep", "v/b.mp4"))
        with self.mounted():
            (mark,) = self.listed()
        self.assertEqual(mark["protects"], ["v/b.mp4"])
        self.assertEqual(mark["protects_elsewhere"], [{"volume": "N", "path": "b.mp4"}])

    def test_clip_of_another_volume_with_the_lrf_file_of_a_mark(self):
        """The LRF file moves with the clip, so its mark blocks the clip too."""

        def protect():
            self.lrf.write_bytes(b"preview")
            self.scan("T", self.outer, "-r")
            with self.db:
                meta = json.dumps({"duration": "7", "streams": [{"codec_type": "video"}]})
                self.db.execute("UPDATE clips SET metadata=?", (meta,))
            self.mark("keep", "v/b.mp4")
            for clip in (self.first, self.clip):
                clip.write_bytes(b"another recording")

        self.start(protect)
        self.scan_outer()
        self.move_outer()
        with self.mounted():
            (mark,) = self.listed()
        self.assertEqual(mark["protects_elsewhere"], [{"volume": "N", "path": "b.mp4"}])
        (command,) = self.commands(self.freeze(code=2)["errors"][0]["error"])
        self.follow(command, "--apply")
        self.freeze()

    def test_mark_of_an_equal_copy_on_another_drive_blocks_nothing(self):
        """The numbers and times are equal, but the drive with the mark is connected."""
        self.start(partial(self.mark, "keep", "v/b.mp4"))
        self.scan_outer()
        self.move_outer()
        with self.mounted(), patch.object(CleanupGuards, "overlaps", return_value=False):
            self.assertEqual(self.listed()[0]["protects_elsewhere"], [])

    def test_quarantine_of_another_volume(self):
        self.start(partial(self.mark, "keep", "v/b.mp4"))
        self.scan_outer()
        self.move_outer()
        entry = self.quarantine()
        with self.mounted():
            (mark,) = self.listed()
            text = self.follow(mark["command"])
            self.assertIn(f"It blocks the purge from quarantine of: {entry['id']}", text)
            service = Purge(Session.recovery(self.db, self.home, "N"))
            selection = {"ids": [entry["id"]], "goal_bytes": 0}
            (blocked,) = service.preview(selection)["blocked"]
            (command,) = self.commands(blocked["error"])
            self.follow(command, "--apply")
            self.assertEqual(service.preview(selection)["blocked"], [])

    def test_damage_that_hides_other_volumes(self):
        """Then the list says that it does not know, and never that the mark blocks nothing."""
        for damage in ("stamp='[1]'", "lrf='{'"):
            with self.subTest(damage):
                self.start(partial(self.mark, "keep", "v/b.mp4"))
                self.scan_outer()
                self.move_outer()
                with self.db:
                    self.db.execute(f"UPDATE clips SET {damage} WHERE root='N' AND path='a.mp4'")
                with self.mounted():
                    (mark,) = self.listed()
                    self.assertIsNone(mark["protects_elsewhere"])
                    self.assertIn("hides whether this one blocks", self.follow(mark["command"]))

    def test_page_of_blocked_purges_reads_the_other_marks_once(self):
        self.start(partial(self.mark, "keep", "v/b.mp4"))
        self.scan_outer()
        self.move_outer()
        state = json.loads(catalog.stamp(self.clip.stat()))
        guards = CleanupGuards(Session.recovery(self.db, self.home, "N"))
        with (
            self.mounted(),
            patch.object(review, "protected_sides", wraps=review.protected_sides) as every,
        ):
            for _ in range(3):
                with self.assertRaisesRegex(ValueError, "pyvidsort tag release mark-"):
                    guards.check("b.mp4", state, [])
        self.assertEqual([call.args[1] for call in every.call_args_list], ["T"])

    def test_mark_of_another_volume_names_its_command(self):
        for choice, path, reference in (
            ("keep", "v/b.mp4", None),
            ("delete", "v/a.mp4", "v/b.mp4"),
        ):
            with self.subTest(choice):
                self.start(partial(self.mark, choice, path, reference))
                # T does not list the clip any more, so only the mark still names it.
                self.scan_outer()
                self.move_outer()
                text = self.freeze(code=2)["errors"][0]["error"]
                self.assertIn("ambiguous volume roots. Volume 'T'", text)
                self.assertIn(f"{path!r} · {choice.capitalize()} 1.000–2.000 s", text)
                self.assertIn("pyvidsort history --marks --volume T", text)
                (command,) = self.commands(text)
                self.follow(command)
                self.freeze(code=2)
                self.follow(command, "--apply")
                self.freeze()


if __name__ == "__main__":
    unittest.main()
