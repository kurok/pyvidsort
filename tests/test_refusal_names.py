"""A refused cleanup names the clip, the file and a step that works."""

import hashlib
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import unittest
from contextlib import closing, nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import (
    cleanup,
    cli,
    commands,
    holds,
    library,
    plans,
    quarantine,
    scan,
    survivors,
    web,
)
from pyvidsort.cli import main
from pyvidsort.commands import ONLY_OTHERS, PAGE_WORDS, shell
from pyvidsort.review import Session, Stale
from tests import test_marks, test_plan_refusals

A = "x/a.mp4"
# A page has none of these.
OPTIONS = "--clip PATH", "--with-lrf", "--json", "--exclude", "--out", "file name"


def on_page(home, message):
    """Return a message as the server sends it to a page."""
    out = io.BytesIO()
    handler = SimpleNamespace(home=home, command="POST", wfile=out)
    handler.headers_for = lambda *args: None
    web.Handler.respond(handler, 409, {"error": message})
    return json.loads(out.getvalue())["error"]


def watch(case):
    """Check each refusal of a command in this test as a page would show it too."""
    run = cli.run

    def check(text):
        lines = getattr(text, "lines", [text])
        # A page writes out any other line break. All names are escaped, so there is none.
        case.assertFalse([line for line in lines if "\n" in line])
        sent = on_page(case.home, text)
        case.assertEqual(sent.count("\0"), len(lines) - 1)
        # Only a command may show where the work folder is.
        shown = sent.replace(" " + shell(["--work-dir", str(case.home.resolve())]), "")
        for word in (*OPTIONS, str(case.home), str(case.root)):
            case.assertNotIn(word, shown)
        # Nothing follows a command on its line.
        for line in sent.split("\0"):
            if line.startswith(("  pyvidsort", "    pyvidsort")):
                case.assertNotRegex(line, r"\. [A-Z]")
        case.seen.append(sent)

    def checked(args):
        try:
            data = run(args)
        except Stale as exc:
            check(str(exc))
            raise
        for error in data.get("errors", ()) if isinstance(data, dict) else ():
            check(error["error"])
        return data

    case.seen = []
    patcher = patch.object(cli, "run", checked)
    patcher.start()
    case.addCleanup(patcher.stop)


class Clips(test_plan_refusals.Commands, unittest.TestCase):
    """Each clip NAME has an identical copy x/NAME. The tests reject the copies in x."""

    def setUp(self):
        test_plan_refusals.RejectedClips.setUp(self)
        watch(self)

    clips = test_plan_refusals.RejectedClips.clips
    reject = test_plan_refusals.RejectedClips.reject

    def again(self):
        """Start with an empty volume and an empty catalog."""
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.root)
        (self.root / "x").mkdir(parents=True)

    def write(self, name, data=b"side"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def previews(self, *folders):
        for folder in folders:
            self.write(folder + "a.LRF", b"preview")

    def id(self, path):
        return {i["path"]: i["id"] for i in self.report("find")["items"]}[path]

    def planned(self, *args):
        return [r["path"] for r in self.plan(*args)["recordings"]]

    # Each case ends just before the plan and returns the options of the plan.
    def new_companion(self, name="x/a.xmp"):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4", "b.mp4")
        self.write(name)
        return ()

    def new_hold_on_the_lrf(self):
        self.clips("a.mp4", scan=False)
        self.previews("", "x/")
        self.scan()
        self.reject("a.mp4")
        self.write("x/a.LRF.keep")
        return ()

    def second_master(self):
        self.clips("a.mp4", scan=False)
        self.previews("", "x/")
        self.scan()
        self.reject("a.mp4")
        self.write("x/a.mov")
        return ()

    def new_lrf(self, name="x/a.LRF", clip="a.mp4"):
        self.clips(clip)
        self.reject(clip)
        self.write(name)
        return ()

    def wrong_lrf(self):
        return self.new_lrf("x/a.mp4.LRF")

    def lrf_of_another_type(self):
        return self.new_lrf("x/a.LRF", "a.mkv")

    def second_lrf(self):
        self.clips("a.mp4", scan=False)
        self.previews("", "x/")
        self.scan()
        self.reject("a.mp4")
        self.write("x/a.mp4.LRF")
        return ()

    def survivor(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.quarantine()
        self.scan()
        self.terminal("decide", self.id("a.mp4"), "--reject", "--acknowledge-unique")
        return ()

    def last_copy_after_a_quarantine(self):
        self.clips("a.mp4")
        self.write("y.mp4", (self.root / "a.mp4").read_bytes())
        self.scan()
        self.reject("a.mp4")
        (entry,) = self.quarantine().values()
        self.scan()
        with closing(sqlite3.connect(self.home / "cleanup.sqlite")) as db:
            data = json.loads(db.execute("SELECT data FROM operations").fetchone()[0])
        kept = data["survivor"]["path"]
        (self.root / kept).unlink()
        self.scan()
        self.left = {"a.mp4": "y.mp4", "y.mp4": "a.mp4"}[kept]
        self.entry = entry
        self.terminal("decide", self.id(self.left), "--reject", "--acknowledge-unique")
        return ()

    def unknown_selection(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        return ("--clip", A, "--clip", "x/b.mp4", "--clip", "x/none.mp4")

    def no_lrf(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        return ("--with-lrf",)

    def no_pair(self):
        self.clips("a.mp4", scan=False)
        self.previews("x/")
        self.scan()
        self.reject("a.mp4")
        return ("--with-lrf",)

    def changed_copy(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.write("a.mp4", b"recording 9")
        return ()

    def missing_copy(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (self.root / "a.mp4").unlink()
        return ()

    def linked_copy(self):
        self.clips("a.mp4", scan=False)
        os.link(self.root / "a.mp4", self.root / "link.mp4")
        self.scan()
        self.terminal("decide", self.id(A), "--reject", "--acknowledge-unique")
        return ()

    def changed_lrf(self):
        self.clips("a.mp4", scan=False)
        self.previews("", "x/")
        self.scan()
        self.reject("a.mp4")
        self.write("x/a.LRF", b"another")
        return ()

    # The case, and a part of the text from before the clips had a name in it.
    CASES = (
        (new_companion, "Companion file or recording lock present"),
        (new_hold_on_the_lrf, "old "),
        (second_master, "Another master could use"),
        (new_lrf, "Unrecognized LRF companion"),
        (wrong_lrf, "Unrecognized LRF companion"),
        (lrf_of_another_type, "Unrecognized LRF companion"),
        (second_lrf, "Unrecognized LRF companion"),
        (survivor, "survivor for an earlier quarantine"),
        (last_copy_after_a_quarantine, "No independent live survivor would remain"),
        (unknown_selection, "Use distinct relative paths with pending reviewed decisions."),
        (no_lrf, "Select only rejected whole recordings with one paired LRF."),
        (no_pair, "No independent exact master and LRF pair was verified"),
        (changed_copy, "hanged"),
        (missing_copy, ""),
        (linked_copy, "ingle-link regular recording is required."),
        (changed_lrf, "hanged"),
    )

    def test_same_cases_as_before_are_refused(self):
        for case, part in self.CASES:
            with self.subTest(case.__name__):
                self.again()
                args = case(self)
                out = "--out", self.home / "no.json"
                text = self.terminal("plan", "--volume", "Test", *out, *args, code=2)
                self.assertIn(part, text)
                self.assertFalse((self.home / "no.json").exists())

    def names(self, *args, clip=A, file=None, cause):
        """Return the text of a refused plan. It must name the clip and the file that causes it."""
        text, error = self.refused(*args)
        self.assertEqual((error["cause"], error.get("path")), (cause, clip))
        self.assertEqual(error.get("file"), file)
        for name in filter(None, (clip, file)):
            self.assertIn(repr(name), text)
        return text, error

    def away(self, name):
        """Move a file to another folder of the volume, as a refusal says."""
        (self.root / "other").mkdir(exist_ok=True)
        path = self.root / name
        path.rename(self.root / "other" / path.name)

    def end(self, error):
        for row in error["blocked"]:
            self.assertIn("    " + row["command"] + "\n", error["error"])
        self.follow(error["blocked"][0]["command"], preview="--preview" in error["error"])

    TAKES = "The plan can then take the clip."
    ENDS = "this protection ends, and the next plan can take the clip."

    def aside(self, name):
        """Move a file to a new empty folder. Like mv, this replaces a file without a question."""
        folder = self.root / f"new {len(list(self.root.glob('new *')))}"
        folder.mkdir()
        os.replace(self.root / name, folder / Path(name).name)

    def step(self, text, error):
        """Do what a refusal says, word for word, and nothing else."""
        file = error.get("file")
        if match := re.search("rename it to '(.+?)'", text):
            os.replace(self.root / file, (self.root / file).with_name(match[1]))
        elif match := re.search("preview of the clip: (.+?)\\. Look", text):
            for name in re.findall("'(.+?)'", match[1])[1:]:
                self.aside(name)
        elif "Copy this file to a new empty folder." in text:
            copy = self.root / "copied"
            copy.mkdir()
            shutil.copyfile(self.root / file, copy / "copy")
            self.aside(file)
            os.replace(copy / "copy", self.root / file)
        elif "to a new empty folder" in text and ("scan leaves" not in text or text in self.told):
            # A scan comes first, and only the same message after it asks for a move.
            self.aside(file)
        self.told.append(text)
        if (
            re.search("[Ss]can (the volume|volume 'Test') again", text)
            and "still be writing" not in text
        ):
            self.scan()

    def next_plan(self):
        out = io.StringIO()
        words = "plan", "--volume=Test", "--json", "--out", str(self.home / f"p{len(self.told)}")
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            main([*words, "--work-dir", str(self.home)])
        return json.loads(out.getvalue())

    def contents(self):
        files = [p for p in self.root.rglob("*") if p.is_file() and not p.is_symlink()]
        return {p.read_bytes() for p in files}

    def test_following_each_step_loses_no_file_and_no_protection_in_silence(self):
        both = "x/a.mp4.LRF", "x/a.LRF"
        cases = {
            "sidecar": self.new_companion,
            "marker": lambda: self.new_companion("x/a.keep"),
            "lock": lambda: self.new_companion("x/a.lock"),
            "marker of the LRF": self.new_hold_on_the_lrf,
            "second master": self.second_master,
            "new": self.new_lrf,
            "wrong name": self.wrong_lrf,
            "other type": self.lrf_of_another_type,
            "second": self.second_lrf,
            "both": lambda: self.several(*both),
            "both, other order": lambda: self.several(*both[::-1]),
            "other case": lambda: self.several("x/a.mp4.LRF", "x/a.lrf"),
            "capitals": lambda: self.several("x/a.MP4.lrf", "x/A.LRF"),
            "accents": lambda: self.several("x/e\u0301.mp4.LRF", "x/\xe9.LRF", clip="\xe9.mp4"),
            "three": lambda: self.several(*both, "x/a.MP4.LRF"),
            "folder": lambda: self.several(both[0], folder=both[1]),
            "link": lambda: self.several(both[0], link=both[1]),
            "changed": self.changed_lrf,
            "link of the copy": self.linked_copy,
        }
        for title, case in cases.items():
            with self.subTest(title):
                self.again()
                case()
                self.told = []
                before = self.contents()
                for _ in range(5):
                    report = self.next_plan()
                    if "errors" not in report or not report["errors"]:
                        break
                    (error,) = report["errors"]
                    self.step(error["error"], error)
                    self.assertLessEqual(before, self.contents(), self.told)
                self.assertFalse(report.get("errors"), self.told)
                if title not in ("changed", "link of the copy"):
                    last = self.told[-1]
                    self.assertTrue(self.TAKES in last or self.ENDS in last, last)

    def several(self, *names, clip="a.mp4", folder=None, link=None):
        """Add more than one file that can be the LRF of the clip. Only one has its name."""
        self.clips(clip)
        self.reject(clip)
        for name in names:
            self.write(name, name.encode())
        if folder:
            (self.root / folder).mkdir()
        if link:
            (self.root / link).symlink_to("nothing")

    def test_no_rename_to_a_name_that_exists(self):
        listed = os.listdir
        a, b = "x/a.mp4.LRF", "x/a.LRF"
        for names, more in (((a, b), {}), ((b, a), {}), ((a,), {"folder": b}), ((a,), {"link": b})):
            with self.subTest(names=names, more=more):
                self.again()
                self.several(*names, **more)
                texts = {self.refused()[0]}
                back = SimpleNamespace(
                    **{**vars(os), "listdir": lambda path: sorted(listed(path))[::-1]}
                )
                with patch.object(quarantine, "os", back):
                    texts.add(self.refused()[0])
                (text,) = texts
                self.assertNotIn("rename", text)
                self.assertIn(f"{b!r}, {a!r}. Look at all of them.", text)
        self.again()
        self.several(a, b)
        self.terminal("scan", self.root, "-r", "--volume=Test", "--exclude", b)
        self.assertNotIn("rename", self.refused()[0])

    def test_lrf_of_another_recording_stays(self):
        self.clips("a.mp4", scan=False)
        self.write("x/a.mp4.mov")
        self.write("x/a.mp4.LRF")
        self.scan()
        self.reject("a.mp4")
        text, _ = self.names(file="x/a.mp4.LRF", cause="LRF")
        self.assertIn("it is the preview of 'x/a.mp4.mov'. Leave all of them in place", text)
        self.assertNotIn("rename", text)
        self.assertNotIn("folder", text)
        self.assertEqual(scan.unmatched(["a.mp4", "a.mp4.mov", "a.mp4.LRF"]), [])

    def test_clip_name_with_control_characters_in_a_failed_step(self):
        name = "a\x1b[31m\nb.mp4"
        self.clips(name)
        self.reject(name)
        self.plan()
        apply = "quarantine", "--plan", self.file, "--apply"
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            texts = [self.terminal(*apply, code=1)]
        (run,) = [r["id"] for r in self.pending()]
        self.terminal("restore", "--volume", "Test", run, "--apply")
        self.again()
        self.clips(name)
        self.reject(name)
        (run,) = self.quarantine().values()
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            texts.append(self.terminal("restore", "--volume", "Test", run, "--apply", code=1))
        for text in texts:
            self.assertTrue(all(line.isprintable() for line in text.splitlines()), text)
            self.assertIn(repr("x/" + name), text)

    def test_history_keeps_the_lines_of_a_failed_step(self):
        name = "a\n  pyvidsort purge.mp4"
        self.clips(name)
        self.reject(name)
        (run,) = self.quarantine().values()
        session = Session.recovery(self.catalog(), self.home, "Test")
        journal = quarantine.Journal(session)
        text = commands.Lines(f"{name!r} stays. {ONLY_OTHERS}", "  pyvidsort later", "Then wait.")
        with self.assertRaises(Stale), journal.attempt(run, "restore"):
            raise Stale(text)
        journal.failure(run, "plain " + name)
        journal.failure(run, commands.Lines("a\0b", "c"))
        (row,) = cleanup.Cleanup(session, restore_only=True).preview()["history"]
        *_, failed, plain, odd = (web.for_page(e["state"]) for e in row["events"])
        self.assertEqual(failed.count("\0"), 2)
        self.assertNotIn("\n", failed)
        self.assertNotIn("--clip", failed)
        self.assertEqual(plain, "purge failed · plain " + name)
        self.assertEqual(odd, "purge failed · a\\u0000b\0c")
        # The terminal gets the same text as before.
        (entry,) = self.report("restore", "--volume", "Test", "--history")["entries"]
        self.assertEqual(entry["events"][-3]["state"], "restore failed · " + text)
        self.assertNotIn("\0", json.dumps(entry))

    def test_damaged_lrf_entry_names_its_clip(self):
        self.clips("a.mp4", "b.mp4", scan=False)
        self.previews("", "x/")
        self.write("x/b.LRF")
        self.scan()
        self.reject("a.mp4")
        for text in ("{", "[]", '{"path": 3}'):
            with self.subTest(text):
                with closing(self.catalog()) as db, db:
                    db.execute("UPDATE clips SET lrf=? WHERE path='x/b.mp4'", (text,))
                self.assertIn("'x/b.mp4'", self.refused("--clip", A)[0])

    def test_restore_names_a_file_at_the_new_name(self):
        """With a new name in the journal, no command can find a third one."""
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.quarantine()
        (record,) = self.journal()
        session = Session.recovery(self.catalog(), self.home, "Test")
        record["restore_target"] = "x/new.mp4"
        self.write("x/new.mp4", b"another")
        with (
            quarantine.directory(session, Path("x")) as parent,
            self.assertRaises(Stale) as caught,
        ):
            quarantine.check_restore_target(session, record, parent, Path("x/new.mp4"), True, False)
        text = str(caught.exception)
        self.assertIn("Move that file to a new empty folder, then restore again.", text)
        self.assertIn("Its labels, choices and holds stay with the old path.", text)
        self.assertNotIn("--keep-both", text)

    def test_purged_copy_is_not_named_as_a_way_back(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (run,) = self.quarantine().values()
        session = Session.recovery(self.catalog(), self.home, "Test")
        for step, rows in ((None, [A]), ("purge", [])):
            if step:
                self.terminal(step, "--volume", "Test", run, "--apply")
            (record,) = self.journal()
            original = {"path": "a.mp4", "bytes": record["original"][2]}
            original["sha256"] = record["original"][-1]
            error = survivors.Survivors(session, [record]).no_survivor(original)
            self.assertEqual([r["path"] for r in error.details["blocked"]], rows)
            self.assertEqual("Restore first" in str(error), bool(rows))

    def test_restore_first_never_stands_above_a_purge(self):
        restore = {"command": "pyvidsort restore --volume 'a purge b' 1 --preview"}
        purge = {"command": "pyvidsort purge --volume Test 1 --preview"}
        self.assertTrue(survivors.restore_first([restore]).startswith("Restore first: "))
        for rows in ([purge], [restore, purge]):
            text = survivors.restore_first(rows)
            self.assertNotIn("Restore first", text)
            self.assertIn("A purge permanently deletes the file in quarantine", text)

    def test_earlier_hold_starts_on_its_own_line(self):
        command = "    pyvidsort tag add 1 --no-favorite"
        with (
            patch.object(library, "held_paths", return_value=[A]),
            patch.object(holds, "own", return_value=commands.Lines(" Take back:", command)),
            patch.object(holds, "blockers", return_value=commands.Lines(" Earlier:", "  2")),
            self.assertRaises(Stale) as caught,
        ):
            library.check_hold(self.home, "Test", A)
        self.assertIn(command, str(caught.exception).lines)

    def test_lrf_of_a_watched_clip_is_named(self):
        """The person watched the LRF, so that file and not the recording is the changed one."""
        session = SimpleNamespace(
            sources={"s": {"path": A, "lrf": {"path": "x/a.LRF"}}},
            check_target=lambda source: None,
            check_volume=lambda: None,
            root={"name": "Test"},
        )

        def opened(source, preview=False):
            if preview:
                raise FileNotFoundError(2, "gone")
            return nullcontext()

        session.opened = opened
        card = {"id": "s", "path": A, "interval": [0, 1], "preview": True}
        decision = {"choice": "delete", "trim": None}
        item = {"key": "k", "rank": 1, "cards": [card], "decision": decision}
        with self.assertRaises(Stale) as caught:
            cleanup.recording(session, [item], [], "1")
        self.assertEqual(caught.exception.details["file"], "x/a.LRF")

    def test_new_companion(self):
        for name, kind, part in (
            ("x/a.xmp", "Companion file or recording lock", "It can hold data of the clip"),
            ("x/a.keep", "Hold marker", "This marker protects the clip."),
            ("x/a.protect", "Hold marker", "This marker protects the clip."),
            ("x/a.mp4.part", "Companion file or recording lock", "still be writing the clip"),
        ):
            with self.subTest(name):
                self.again()
                self.new_companion(name)
                text, _ = self.names(file=name, cause="companion")
                self.assertIn(f"{kind} present: {name!r}.", text)
                self.assertIn(part, text)
                self.assertIn(self.ENDS, text)
                # Each of the three ways out works without the others.
                self.assertEqual(self.planned("--clip", "x/b.mp4"), ["x/b.mp4"])
                self.away(name)
                self.assertEqual(self.planned(), [A, "x/b.mp4"])
                (self.root / "other" / Path(name).name).rename(self.root / name)
                self.terminal("decide", self.id(A), "--undecided")
                self.assertEqual(self.planned(), ["x/b.mp4"])

    def test_new_hold_on_the_paired_lrf(self):
        self.new_hold_on_the_lrf()
        text, _ = self.names(file="x/a.LRF.keep", cause="companion")
        self.assertIn("Hold marker on the paired LRF 'x/a.LRF': 'x/a.LRF.keep'.", text)
        self.assertIn(self.ENDS, text)
        self.away("x/a.LRF.keep")
        self.assertEqual(self.planned(), [A])

    def test_second_master_of_an_lrf(self):
        self.second_master()
        text, _ = self.names(file="x/a.mov", cause="ambiguous LRF")
        self.assertIn("'x/a.LRF' belongs to", text)
        self.assertIn("Its labels, choices and holds stay with the old path.", text)
        self.aside("x/a.mov")
        self.scan()
        self.assertEqual(self.planned(), [A])

    def test_new_lrf_needs_only_a_scan(self):
        self.new_lrf()
        text, _ = self.names(file="x/a.LRF", cause="LRF")
        self.assertIn("Scan the volume again, then make a new plan.", text)
        self.scan()
        self.assertEqual(self.planned(), [A])

    def test_lrf_that_the_scan_leaves_out(self):
        self.new_lrf()
        exclude = "--exclude", "x/a.LRF"
        self.terminal("scan", self.root, "-r", "--volume=Test", *exclude)
        text, _ = self.names(file="x/a.LRF", cause="LRF")
        self.assertIn("If this message comes back", text)
        self.away("x/a.LRF")
        self.assertEqual(self.planned(), [A])

    def test_lrf_with_a_name_that_no_scan_pairs(self):
        self.wrong_lrf()
        text, _ = self.names(file="x/a.mp4.LRF", cause="LRF")
        self.assertIn("A new scan alone does not help", text)
        self.scan()
        self.assertEqual(self.refused()[0], text)
        (self.root / "x/a.mp4.LRF").rename(self.root / "x" / re.search("to '(.+?)'", text)[1])
        self.scan()
        self.assertEqual(self.planned(), [A])
        self.again()
        self.wrong_lrf()
        self.away("x/a.mp4.LRF")
        self.assertEqual(self.planned(), [A])

    def test_lrf_beside_a_clip_that_cannot_have_one(self):
        self.lrf_of_another_type()
        text, _ = self.names(clip="x/a.mkv", file="x/a.LRF", cause="LRF")
        self.scan()
        self.assertEqual(self.refused()[0], text)
        self.assertIn("Only an MP4 or MOV recording can have an LRF", text)
        self.away("x/a.LRF")
        self.assertEqual(self.planned(), ["x/a.mkv"])

    def test_second_lrf(self):
        self.second_lrf()
        text, _ = self.names(file="x/a.mp4.LRF", cause="LRF")
        self.assertIn("The clip already has 'x/a.LRF'.", text)
        self.away("x/a.mp4.LRF")
        self.assertEqual(self.planned(), [A])

    def test_scan_names_an_lrf_that_no_scan_pairs(self):
        found = ["b.mp4.LRF", "a.LRF", "a.mp4", "b.mp4", "c.LRF"]
        self.assertEqual(scan.unmatched(found), ["b.mp4.LRF"])
        self.assertEqual(scan.unmatched(found, ["b.mp4"]), ["b.mp4.LRF"])
        self.assertEqual(scan.unmatched(found, ["a.mp4"]), [])

    def test_survivor_names_the_clip_in_quarantine(self):
        self.survivor()
        _, error = self.names(clip="a.mp4", cause="survivor")
        (row,) = error["blocked"]
        self.assertEqual((row["path"], row["reason"]), (A, "in quarantine"))
        self.end(error)
        self.scan()
        self.assertEqual(self.planned(), ["a.mp4"])
        self.again()
        self.survivor()
        self.terminal("decide", self.id("a.mp4"), "--undecided")
        self.assertIn("No pending reviewed", self.refused()[0])

    def test_survivor_lrf_names_the_recording_too(self):
        self.clips("a.mp4", scan=False)
        self.previews("", "x/")
        self.scan()
        self.reject("a.mp4")
        self.plan("--with-lrf")
        self.terminal("quarantine", "--plan", self.file, "--apply")
        self.scan()
        service = survivors.Survivors(
            Session.recovery(self.catalog(), self.home, "Test"), self.journal()
        )
        for path in ("a.mp4", "a.LRF"):
            row = quarantine.catalog.stamp((self.root / path).stat())
            clip = "a.mp4" if path == "a.LRF" else None
            with self.assertRaises(Stale) as caught:
                service.check_target(path, row, clip)
            details = caught.exception.details
            self.assertEqual((details["path"], details.get("file")), ("a.mp4", clip and path))
            self.assertIn(repr(path), str(caught.exception))
            wanted = "x/a.LRF" if clip else A
            self.assertEqual([r["path"] for r in details["blocked"]], [wanted])

    def catalog(self):
        db = quarantine.catalog.connect(self.home)
        self.addCleanup(db.close)
        return db

    def journal(self):
        return quarantine.Journal(Session.recovery(self.catalog(), self.home, "Test")).records()

    def test_last_copy_after_a_quarantine(self):
        self.last_copy_after_a_quarantine()
        _, error = self.names(clip=self.left, cause="no survivor")
        rows = {r["path"]: r for r in error["blocked"]}
        self.assertEqual(list(rows), [self.left, A])
        self.follow(rows[A]["command"])
        self.scan()
        self.assertEqual(self.planned(), [self.left])

    def test_selection_without_a_decision(self):
        args = self.unknown_selection()
        text, error = self.refused(*args)
        self.assertEqual(
            {r["path"]: r["reason"] for r in error["blocked"]},
            {"x/b.mp4": "no reject and no cut", "x/none.mp4": plans.NOT_LISTED},
        )
        self.assertIn("'x/b.mp4'", self.follow(text.splitlines()[-1].strip(), preview=False))
        self.assertEqual(self.planned(*args[:2]), [A])
        _, error = self.refused("--clip", A, "--clip", A)
        self.assertEqual(error["blocked"][0]["reason"], "named more than once")
        self.quarantine()
        _, error = self.refused("--clip", A)
        self.assertEqual(error["blocked"][0]["reason"], "already in quarantine")

    def test_plan_with_lrf(self):
        self.names(*self.no_lrf(), cause="LRF")
        self.assertEqual(self.planned(), [A])
        self.again()
        text, _ = self.names(*self.no_pair(), cause="LRF")
        self.assertIn("without --with-lrf", text)
        self.assertEqual(self.planned(), [A])

    def test_copy_or_lrf_changed_after_the_scan(self):
        for case, file, reason in (
            (self.changed_copy, "a.mp4", "changed after the last scan."),
            (self.missing_copy, "a.mp4", "is missing."),
            (self.changed_lrf, "x/a.LRF", "changed after the last scan."),
        ):
            with self.subTest(case.__name__):
                self.again()
                case()
                text, _ = self.names(file=file, cause="file")
                self.assertIn(f"{file!r} {reason}", text)
                self.scan()
                self.assertEqual(self.planned(), [A])

    def test_link_and_folder_without_access(self):
        self.changed_copy()
        (self.root / "a.mp4").unlink()
        (self.root / "a.mp4").symlink_to(self.root / A)
        self.assertIn("is a link now", self.names(file="a.mp4", cause="file")[0])

    @unittest.skipIf(os.geteuid() == 0, "root can read and write everything")
    def test_no_access(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        folder = self.root / "x"
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        text, _ = self.names(cause="read-only")
        self.assertIn("write access to folder 'x'", text)
        folder.chmod(0o700)
        self.assertEqual(self.planned(), [A])
        copy = self.root / "a.mp4"
        copy.chmod(0)
        self.scan()
        text = self.terminal("plan", "--volume", "Test", "--out", self.home / "no", code=2)
        self.assertIn("'a.mp4' cannot be read, because you have no access to it.", text)
        copy.chmod(0o600)
        self.scan()
        self.assertEqual(self.planned(), [A])

    def test_copy_with_a_hard_link(self):
        self.linked_copy()
        text, _ = self.names(file="a.mp4", cause="hard link")
        self.scan()
        self.assertEqual(self.refused()[0], text)
        copy = self.root / "new"
        shutil.copyfile(self.root / "a.mp4", copy)
        self.away("a.mp4")
        copy.rename(self.root / "a.mp4")
        self.scan()
        self.assertEqual(self.planned(), [A])

    def test_file_that_changes_while_the_program_reads_it(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        sha256, clip = hashlib.sha256, self.root / A

        class Changing:
            """Change the time of the file after each part, so this needs no second program."""

            def __init__(self):
                self.digest = sha256()

            def update(self, block):
                self.digest.update(block)
                os.utime(clip, ns=(1, 1))

            def hexdigest(self):
                return self.digest.hexdigest()

        out = "--out", self.home / "no.json"
        with patch.object(quarantine, "hashlib", SimpleNamespace(sha256=Changing)):
            text = self.terminal("plan", "--volume", "Test", *out, code=2)
        self.assertIn("'x/a.mp4' changed while pyvidsort read it. Wait until no program", text)
        self.scan()
        self.reject("a.mp4")
        self.assertEqual(self.planned(), [A])

    def test_lost_drive_is_not_a_changed_file(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        opened = survivors.media.open_checked

        def unplug(*args):
            if self.root.exists():
                self.root.rename(self.root.with_name("gone"))
            return opened(*args)

        with patch.object(survivors.media, "open_checked", unplug):
            text = self.terminal("plan", "--volume", "Test", "--out", self.home / "no", code=2)
        self.assertIn("Drive offline", text)
        self.assertNotIn("scan", text.casefold())

    def test_source_and_edit_checks_name_the_clip(self):
        """A plan finds these cases earlier, but a file can change between two checks."""
        self.clips("a.mp4")
        session = Session.recovery(self.catalog(), self.home, "Test")
        self.write("x/edit.mp4")
        for change, output, words in (
            (lambda: None, "x/edit.mp4", "'x/edit.mp4' is the name for the edit of 'x/a.mp4'"),
            (lambda: os.link(self.root / A, self.root / "l"), None, "has another hard link"),
            ((self.root / A).unlink, None, "'x/a.mp4' is missing"),
        ):
            change()
            with self.assertRaisesRegex(Stale, words) as caught:
                cleanup.check_path(session, Path(A), output, None)
            self.assertEqual(caught.exception.details["path"], A)

    def test_outdated_plan_names_what_is_new(self):
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        self.plan()
        self.reject("b.mp4")
        (error,) = self.report("quarantine", "--plan", self.file, code=2)["errors"]
        self.assertEqual(
            (error["cause"], [r["path"] for r in error["blocked"]]), ("outdated", ["x/b.mp4"])
        )
        self.assertIn("Make a new plan with a new file name.", error["error"])
        self.terminal("decide", self.id(A), "--reject", "--reason", "blurred")
        self.assertEqual(self.planned(), [A, "x/b.mp4"])

    def test_copy_lost_after_the_journal_has_the_entry(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.plan()
        save = quarantine.Journal.save_all

        def lose(journal, records, state):
            save(journal, records, state)
            (self.root / "a.mp4").unlink(missing_ok=True)

        with patch.object(quarantine.Journal, "save_all", lose):
            text = self.terminal("quarantine", "--plan", self.file, "--apply", code=1)
        self.assertIn("'x/a.mp4' cannot move now. Its surviving copy 'a.mp4' is missing.", text)
        self.assertIn("The next plan names this operation", text)
        _, error = self.refused()
        self.follow(error["blocked"][0]["command"])
        self.assertTrue((self.root / A).exists())

    def test_error_of_the_drive_names_the_clip(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        self.plan()
        with patch.object(quarantine, "move", side_effect=OSError("unplug")):
            text = self.terminal("quarantine", "--plan", self.file, "--apply", code=1)
        self.assertIn("Stopped at 'x/a.mp4'. unplug", text)

    def test_survivor_of_an_lrf_that_waits_after_its_recording_is_gone(self):
        self.clips("a.mp4", scan=False)
        self.previews("", "x/")
        self.scan()
        self.reject("a.mp4")
        self.plan("--with-lrf")
        self.terminal("quarantine", "--plan", self.file, "--apply")
        rows = self.report("restore", "--volume", "Test")["entries"]
        runs = {r["path"]: r["id"] for r in rows}
        self.terminal("purge", "--volume", "Test", runs[A], "--apply")
        self.scan()
        self.terminal("decide", self.id("a.mp4"), "--reject", "--acknowledge-unique")
        _, error = self.names(clip="a.mp4", cause="survivor")
        (row,) = error["blocked"]
        self.assertEqual((row["id"], row["path"]), (runs["x/a.LRF"], "x/a.LRF"))
        self.follow(row["command"])
        self.scan()
        self.assertEqual(self.planned(), ["a.mp4"])

    def test_restore_names_the_file_that_is_in_the_way(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (uid,) = self.quarantine().values()
        self.write(A, b"another recording")
        words = "restore", "--volume", "Test", uid, "--preview"
        (error,) = self.report(*words, code=2)["errors"]
        self.assertEqual((error["path"], error["file"]), (A, A))
        self.assertEqual(self.terminal(*words, code=2), f"Error: {error['error']}\n")
        self.follow(re.search("  (pyvidsort .+)", error["error"])[1])
        self.assertEqual((self.root / A).read_bytes(), b"another recording")
        self.assertEqual(len(list((self.root / "x").iterdir())), 2)

    def test_restore_names_the_clip_of_a_changed_file(self):
        self.clips("a.mp4")
        self.reject("a.mp4")
        (uid,) = self.quarantine().values()
        (stored,) = self.root.glob(f"*/{uid}/original.mp4")
        stored.write_bytes(b"changed")
        (error,) = self.report("restore", "--volume", "Test", uid, "--preview", code=2)["errors"]
        self.assertEqual(error["path"], A)
        self.assertIn("'x/a.mp4' cannot be restored now. ", error["error"])

    def test_pair_check_names_both_files(self):
        with self.assertRaises(Stale) as caught:
            quarantine.check_pair(A, "x/b.LRF")
        self.assertEqual(caught.exception.details["file"], "x/b.LRF")
        self.assertIn("'x/b.LRF' does not match 'x/a.mp4'", str(caught.exception))

    def test_redacted_output_names_nothing(self):
        for case, _ in self.CASES:
            with self.subTest(case.__name__):
                self.again()
                args = case(self)
                words = "plan", "--volume", "Test", "--redact"
                outputs = [self.terminal(*words, "--out", self.home / "no", *args, code=2)]
                if not args:
                    out, code = io.StringIO(), None
                    with redirect_stdout(out), redirect_stderr(out):
                        code = main([*words, "--work-dir", str(self.home)])
                    self.assertIn(code, (0, 1, 2))
                    outputs.append(out.getvalue())
                for out in outputs:
                    json.loads(out)
                    for word in ("a.m", "x/", "LRF", str(self.root), str(self.home)):
                        self.assertNotIn(word, out)

    def test_control_characters_are_escaped(self):
        name = "a\x1b[2J\n\u202e.mp4"
        self.clips(name)
        self.reject(name)
        side = Path(name).with_suffix(".xmp").name
        self.write("x/" + side)
        self.write("x/" + name + ".LRF")
        for file in (side, name + ".LRF"):
            text, _ = self.refused()
            self.assertTrue(all(line.isprintable() for line in text.splitlines()), text)
            self.assertIn(repr("x/" + name), text)
            self.away("x/" + (side if repr(side)[1:-1] in text else name + ".LRF"))
        self.assertEqual(self.planned(), ["x/" + name])

    def test_browser_shows_the_same_text(self):
        self.new_companion()
        text, _ = self.refused()
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
        rows = self.post("/api/batch", {"action": "list"})[1]["rows"]
        ids = [r["id"] for r in rows if r["path"] == A]
        code, reply = self.post("/api/batch", {"action": "preview", "ids": ids})
        self.assertEqual(code, 409)
        shown = text.replace(ONLY_OTHERS, PAGE_WORDS[ONLY_OTHERS])
        self.assertNotEqual(shown, text)
        self.assertEqual(f"Error: {reply['error']}\n", shown)

    def test_list_escapes_a_name_and_keeps_its_lines(self):
        name = "a\x1b[2J\n  pyvidsort purge.mp4"
        self.clips("b.mp4", name)
        self.reject("b.mp4")
        text, error = self.refused("--clip", "x/" + name, "--clip", "x/b.mp4")
        self.assertEqual([r["path"] for r in error["blocked"]], ["x/" + name])
        self.assertIn(repr("x/" + name), text)
        self.assertTrue(all(line.isprintable() for line in text.splitlines()), text)
        self.assertEqual(len(text.splitlines()), 4)
        self.assertEqual(self.seen[-1].count("\0"), 3)


B = test_marks.B


class Marked(unittest.TestCase):
    """Marks on the clips v/a.mp4, v/b.mp4 and v/c.mp4. Every plan is for v/b.mp4."""

    for name in (
        *("start", "set_duration", "seen_scan", "mark", "decide", "invoke", "approve", "queue"),
        *("freeze", "begin", "scan", "follow", "commands", "change", "saved"),
        *("sql", "listed", "refused", "reject", "kept", "mark_range", "reject_segment"),
    ):
        locals()[name] = getattr(test_marks.MarkTests, name)
    del name

    def setUp(self):
        test_marks.MarkTests.setUp(self)
        watch(self)

    def details(self):
        self.refused()
        (error,) = self.freeze(code=2)["errors"]
        return error

    def end(self, text):
        for command in self.commands(text):
            self.follow(command, "--apply")

    def test_changed_file_of_a_mark(self):
        other = test_marks.C
        self.kept("delete", test_marks.A, other, changed=other)
        error = self.details()
        wanted = {"path": test_marks.A, "file": other, "reason": "changed"}
        self.assertEqual((error["cause"], error["blocked"]), ("marks", [wanted]))
        self.assertIn(f"  Mark on {test_marks.A!r} needs {other!r} · changed\n", error["error"])
        self.assertIn("This stops every plan of the volume, also for other clips.", error["error"])
        self.end(error["error"])
        self.freeze()
        # A file under another name is the reason why the check covers the whole volume.
        self.begin()
        self.mark("delete", test_marks.A, other)
        (self.root / other).rename(self.root / "v/d.mp4")
        self.scan()
        self.reject()
        error = self.details()
        self.assertEqual(error["blocked"], [{**wanted, "reason": plans.NOT_LISTED}])
        self.end(error["error"])
        self.freeze()

    def test_changed_lrf_of_a_mark(self):
        lrf = self.root / "v/a.LRF"

        def replaced():
            lrf.unlink()
            lrf.with_suffix(".lrf").write_bytes(b"preview")

        for before, change, reason in (
            (False, lambda: lrf.write_bytes(b"preview"), "added"),
            (True, lambda: lrf.write_bytes(b"another"), "changed"),
            (True, lrf.unlink, plans.NOT_LISTED),
            (True, replaced, "replaced by 'v/a.lrf'"),
        ):
            with self.subTest(reason):
                self.begin()
                if before:
                    lrf.write_bytes(b"preview")
                    self.scan()
                self.mark("keep", test_marks.A)
                change()
                self.scan()
                self.reject()
                error = self.details()
                self.assertEqual(
                    error["blocked"], [{"path": test_marks.A, "file": "v/a.LRF", "reason": reason}]
                )
                self.end(error["error"])
                self.freeze()

    def test_many_changed_marks_are_counted(self):
        for start in range(plans.LISTED + 1):
            interval = [start, start + 1]
            other = test_marks.C
            self.mark_range("delete", interval, test_marks.A, (other, interval))
        self.change(other)
        self.scan()
        self.reject()
        error = self.details()
        self.assertEqual(len(error["blocked"]), plans.LISTED + 1)
        self.assertEqual(error["error"].count("  Mark on "), plans.LISTED)
        self.assertIn("  1 more. --json lists all of them.\n", error["error"])

    def test_reject_against_a_mark(self):
        for end_mark in (True, False):
            with self.subTest(end_mark):
                self.begin()
                self.kept(changed=None)
                error = self.details()
                self.assertEqual(error["cause"], "conflict")
                self.assertEqual([r["path"] for r in error["blocked"]], [B])
                self.assertIn(f"Clips: {B!r}.", error["error"])
                (command,) = re.findall("  (pyvidsort decide .+)", error["error"])
                self.assertIn(error["blocked"][0]["id"], command)
                if end_mark:
                    self.end(error["error"])
                    self.freeze()
                    continue
                self.terminal(*shlex.split(command)[1:])
                (error,) = self.freeze(code=2)["errors"]
                self.assertIn("pending reviewed decisions", error["error"])

    def test_clip_that_another_mark_needs(self):
        self.reject_segment()
        self.mark("delete", test_marks.A, B)
        error = self.details()
        self.assertEqual((error["cause"], error["blocked"][0]["path"]), ("reference", B))
        self.assertIn(f"Marks on other passages use {B!r}.", error["error"])
        self.end(error["error"])
        self.freeze()

    def test_cuts_that_cannot_work(self):
        def patched(duration):
            check = cleanup.intervals
            return patch.object(cleanup, "intervals", lambda c, _, keep: check(c, duration, keep))

        for words, duration in (
            ("Unknown recording duration.", 0),
            ("A cut falls outside the recording.", 1),
        ):
            with self.subTest(words):
                self.begin()
                self.reject_segment()
                with patched(duration):
                    error = self.details()
                self.assertTrue(error["error"].startswith(f"{words} Clip: {B!r}."), error)
                self.assertEqual(error["path"], B)
                self.end(error["error"])
                self.assertEqual(self.listed(), [])

    def test_overlap_names_the_clip(self):
        self.reject_segment()
        self.mark("keep", B)
        error = self.details()
        self.assertIn(f"reference range. Clip: {B!r}.", error["error"])
        self.assertEqual((error["cause"], error["path"]), ("marks", B))

    def test_short_fragment(self):
        self.mark_range("delete", [0.05, 7])
        error = self.details()
        self.assertIn(f"Adjust the cut. Clip: {B!r}.", error["error"])
        self.end(error["error"])
        self.reject_segment()
        self.freeze()

    def test_trim_outside_its_passage(self):
        with patch.object(Session, "mark", autospec=True) as saved:
            self.mark("keep", B)
        ((session, body), _) = saved.call_args
        session.mark({**body, "choice": "trim", "trim": [1.2, 1.8]})
        self.sql("UPDATE marks SET start=0.5")
        error = self.details()
        self.assertIn(f"its reviewed segment. Clip: {B!r}. End this mark", error["error"])
        self.end(error["error"])
        self.assertEqual(self.listed(), [])

    def test_hold_names_the_clip_and_its_command(self):
        self.reject_segment()
        uid = self.invoke("find", "--volume", "T", "--path", B)["items"][0]["id"]
        for add in ("--favorite", "--project-hold"):
            with self.subTest(add):
                self.invoke("tag", "add", uid, add)
                error = self.freeze(code=2)["errors"][0]
                self.assertEqual((error["cause"], error["path"]), ("hold", B))
                self.assertIn(f"{B!r} is on hold.", error["error"])
                (command,) = re.findall("    (pyvidsort tag add .+)", error["error"])
                self.assertEqual(self.seen[-1], error["error"].replace("\n", "\0"))
                self.follow(command)
                self.freeze()

    def test_every_copy_in_one_plan(self):
        clips = [test_marks.A, B, test_marks.C]
        for path in clips:
            self.mark_range("delete", [0, 7], path)
        plan = "plan", "--volume", "T", "--out", self.plan
        (error,) = self.invoke(*plan, code=2)["errors"]
        self.assertEqual((error["cause"], error["path"]), ("no survivor", clips[0]))
        self.assertEqual([r["path"] for r in error["blocked"]], clips)
        self.assertIn("Keep one of these recordings", error["error"])
        for row in error["blocked"]:
            self.assertIn(f"    {row['command']}\n", error["error"])
        self.sql("UPDATE marks SET choice=NULL WHERE segment=(SELECT min(segment) FROM marks)")
        self.assertEqual(self.invoke(*plan)["files"], 2)

    def preview(self):
        session = self.queue(B)
        (item,) = session.snapshot()["items"]
        session.mark({**test_marks.CLEAR, "key": item["key"], "revision": 0, "choice": "delete"})
        return cleanup.Cleanup(session).preview_locked()

    def test_preview_of_a_cleanup(self):
        (self.root / "v/b.xmp").touch()
        data = self.preview()
        (row,) = data["blocked"]
        self.assertEqual(row["path"], B)
        self.assertIn("lock present: 'v/b.xmp'.", row["reason"])
        lists = {name: [] for name in ("errors", "warnings", "skipped", "excluded")}
        counts = {"files": 0, "analyzed": 0, "reused": 0, "ranked": 0}
        name = "v/b\x1b[2J.mp4"
        data = {**data, **lists, **counts, "recordings": [], "complete": True}
        data["metrics"] = {"cpu_seconds": 0, "elapsed_seconds": 0}
        data["blocked"] = [{**row, "path": name}]
        with patch.object(cli, "run", return_value=data):
            text = self.terminal("plan", "--volume", "T", code=None)
            hidden = self.terminal("plan", "--volume", "T", "--redact", code=None)
        self.assertIn(f"Blocked {name!r} ", text)
        self.assertNotIn("\x1b", text)
        self.assertEqual(json.loads(hidden)["blocked_count"], 1)
        for word in ("v/", "b.xmp", str(self.root)):
            self.assertNotIn(word, hidden)

    def terminal(self, *args, code=0):
        """Run a command. Without a code, only its text counts."""
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = main([*map(str, args), "--work-dir", str(self.home)])
        if code is not None:
            self.assertEqual(result, code, out.getvalue())
        return out.getvalue()
