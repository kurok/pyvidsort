"""Check what a scan and later commands say about clips and folders that cause trouble later."""

import contextlib
import errno
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from argparse import Namespace
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, incomplete, media, visual
from pyvidsort.cli import main
from pyvidsort.duplicates import duplicates
from pyvidsort.resources import TIME_REACHED, Budget, BudgetReached
from pyvidsort.scan import describe_unlisted
from pyvidsort.workspace import Workspace

TIMED = {"duration": "4", "streams": [{"codec_type": "video"}]}
UNTIMED = {"duration": None, "streams": [{"codec_type": "video"}]}
ESCAPE = "\x1b[31mred.mp4"


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root, self.home = self.base / "SHOOT", self.base / "work"
        self.write("a.mp4", "day/b.mp4", "day/locked/c.mp4")

    def write(self, *names, data=None):
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data or f"recording {name}".encode())

    def run_main(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([*map(str, words)])
        return code, out.getvalue(), err.getvalue()

    def invoke(self, *words, code=0, text=False):
        words = [*words, "--work-dir", self.home, *([] if text else ["--json"])]
        status, out, err = self.run_main(*words)
        self.assertEqual(status, code, out + err)
        return out + err if text else json.loads(out)

    def scan(self, *words, code=0, text=False, probe=None, root=None):
        """Scan with a probe of the test. It gets the open file."""

        def read(file, *args):
            return probe(file) if probe else TIMED

        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", side_effect=read),
        ):
            words = ["scan", root or self.root, "-r", "--volume", "SHOOT", *words]
            return self.invoke(*words, code=code, text=text)

    def refuse(self, *words, volume="SHOOT"):
        """Return the refusal of a command, in JSON and as text. Both must say the same."""
        words = [*(words or ["duplicates"]), "--volume", volume]
        (error,) = self.invoke(*words, code=2)["errors"]
        self.assertEqual(self.invoke(*words, code=2, text=True), f"Error: {error['error']}\n")
        return error

    def commands(self, text):
        found = [line[line.index("pyvidsort ") :] for line in text.splitlines() if ": pyv" in line]
        return [shlex.split(command)[1:] for command in found]

    def follow(self, command, code=0):
        """Run a printed command exactly as it is."""
        with (
            patch.object(media, "tool", return_value="version fd"),
            patch.object(media, "probe", return_value=TIMED),
        ):
            status, out, err = self.run_main(*command)
        self.assertEqual(status, code, out + err)
        return out + err

    def lock(self, name, mode=0):
        folder = self.root / name
        before = folder.stat().st_mode & 0o777
        self.addCleanup(folder.chmod, before)
        folder.chmod(mode)
        if os.access(folder, os.R_OK | os.X_OK):
            self.skipTest("This account ignores access rights")
        return lambda: folder.chmod(before)

    def pause(self):
        self.home.mkdir(exist_ok=True)
        (self.home / "pause").touch()
        return (self.home / "pause").unlink


class DurationTests(Fixture):
    def probe(self, *names):
        numbers = {(self.root / name).stat().st_ino for name in names}
        return lambda file: UNTIMED if os.fstat(file.fileno()).st_ino in numbers else TIMED

    def test_scan_names_the_clip_and_what_skips_it_with_status_0(self):
        probe = self.probe("day/b.mp4")
        text = self.scan("--profile", "light", text=True, probe=probe)
        (line,) = [line for line in text.splitlines() if "no duration" in line]
        self.assertIn("1 clip has no duration: 'day/b.mp4'. ", line)
        for command in ("analyze", "quality", "redundancy", "rank", "compare", "suggest-tags"):
            self.assertIn(command, line)
        self.assertIn("duplicates --similar skip it.", line)
        self.assertIn(media.REMUX, line)
        # The result of the first scan is saved, so later scans say it too.
        for profile in ("light", "inventory"):
            data = self.scan("--profile", profile)
            self.assertEqual(data["without_duration"], ["day/b.mp4"], profile)
            self.assertTrue(data["complete"])
            self.assertEqual((data["warnings"], data["errors"]), ([], []))
        data = json.loads(self.scan("--redact", text=True))
        self.assertEqual((data["without_duration_count"], data["status"]), (1, "ok"))
        self.assertNotIn("b.mp4", json.dumps(data))

    def test_later_probe_replaces_the_finding(self):
        def fail(_):
            raise media.UnsupportedMedia("damaged clip")

        for probe, code in ((None, 0), (fail, 1)):
            with self.subTest(code=code):
                shutil.rmtree(self.home, ignore_errors=True)
                self.scan("--profile", "light", probe=self.probe("day/b.mp4"))
                data = self.scan("--profile", "deep", probe=probe, code=code)
                self.assertEqual(data["without_duration"], [])

    def test_scan_that_stops_before_the_probe_keeps_the_finding(self):
        self.scan("--profile", "light", probe=self.probe("day/b.mp4"))

        def stop(_):
            raise BudgetReached(TIME_REACHED)

        data = self.scan("--profile", "deep", probe=stop, code=1)
        self.assertEqual(data["without_duration"], ["day/b.mp4"])

    def test_scan_is_silent_if_nothing_is_known_or_all_is_well(self):
        self.assertEqual(self.scan()["without_duration"], [])
        self.assertEqual(self.scan("--profile", "light")["without_duration"], [])
        self.assertNotIn("no duration", self.scan(text=True))

    def test_unusable_values_count_as_none_and_an_active_recording_does_not(self):
        self.write("day/b.mp4.part")
        for value in ("0", "-1", None):
            data = self.scan(
                "--profile",
                "light",
                "--force",
                probe=lambda _, value=value: {**UNTIMED, "duration": value},
            )
            self.assertEqual(data["without_duration"], ["a.mp4", "day/locked/c.mp4"], value)
        # The file of a finished copy is gone. A saved result stays out while it is there.
        (self.root / "day/b.mp4.part").unlink()
        self.assertIn(
            "day/b.mp4",
            self.scan("--profile", "light", probe=self.probe("day/b.mp4"))["without_duration"],
        )
        self.write("day/b.mp4.part")
        self.assertNotIn("day/b.mp4", self.scan("--profile", "light")["without_duration"])

    def test_long_lists_are_cut_and_names_are_escaped(self):
        self.write(ESCAPE, *(f"n{i}.mp4" for i in range(7)))
        text = self.scan("--profile", "light", text=True, probe=lambda _: UNTIMED)
        (line,) = [line for line in text.splitlines() if "no duration" in line]
        self.assertIn("11 clips have no duration: '\\x1b[31mred.mp4', 'a.mp4', ", line)
        self.assertIn(" and 6 more. ", line)
        self.assertIn("skip them.", line)
        self.assertNotIn("\x1b", line)
        self.assertEqual(len(self.scan()["without_duration"]), 11)

    def test_analyze_and_quality_name_the_clips(self):
        self.write(ESCAPE)
        self.scan("--profile", "light", probe=lambda _: UNTIMED)
        commands = ["analyze"]
        if importlib.util.find_spec("numpy"):
            commands.append("quality")
        for command in commands:
            with (
                self.subTest(command=command),
                patch.object(media, "tool", return_value="version fd"),
            ):
                data = self.invoke(command, "--volume", "SHOOT", code=1)
                (warning,) = data["warnings"]
                self.assertTrue(warning.startswith("Skipped 4 clips: '\\x1b[31mred.mp4', 'a.mp4'"))
                self.assertTrue(warning.endswith(media.REMUX))
                self.assertEqual(len(data["skipped"]), 4)
                if command == "analyze":
                    self.assertFalse(data["complete"])
                self.assertIn(warning, self.invoke(command, "--volume", "SHOOT", code=1, text=True))
                # A stop before the end must not lose the names.
                with patch.object(Budget, "check", self.stop_after(2)):
                    data = self.invoke(command, "--volume", "SHOOT", code=1)
                self.assertIn("Skipped 2 clips", data["warnings"][0])
                self.assertFalse(data["complete"])

    @staticmethod
    def stop_after(count):
        calls = []

        def check(budget, amount=0):
            calls.append(amount)
            if len(calls) > count:
                raise BudgetReached(TIME_REACHED)

        return check

    def test_each_advice_names_its_own_clips(self):
        paths = [f"{i:02}.mp4" for i in range(12)]
        lines = visual.describe_untimed({**dict.fromkeys(paths, "One"), "x.mp4": "Two"})
        self.assertEqual(lines[1], "Skipped 1 clip: 'x.mp4'. Two")
        self.assertTrue(lines[0].startswith("Skipped 12 clips: '00.mp4', "))
        self.assertTrue(lines[0].endswith("'09.mp4' and 2 more. One"))
        self.assertEqual(visual.describe_untimed({}), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg")
    def test_a_streamed_recording(self):
        source = "-f lavfi -i testsrc2=s=160x96:r=12:d=2 -c:v libx264 -f matroska -"
        stream = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", *source.split()], check=True, capture_output=True
        ).stdout
        shutil.rmtree(self.root)
        self.write("live.mkv", data=stream)
        data = self.invoke("scan", self.root, "--volume", "SHOOT", "--profile", "light")
        self.assertEqual(data["without_duration"], ["live.mkv"])
        (warning,) = self.invoke("analyze", "--volume", "SHOOT", code=1)["warnings"]
        self.assertIn("'live.mkv'", warning)


class AccessTests(Fixture):
    def test_folder_without_access_is_named_with_steps_that_work(self):
        self.scan("--profile", "light")
        unlock = self.lock("day/locked")
        data = self.scan("--profile", "light", code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["day/locked"])
        self.assertEqual(
            data["incomplete"]["unread"], [{"path": "day/locked", "errno": errno.EACCES}]
        )
        self.assertEqual((data["files"], data["catalog_entries"]), (2, 3))
        text = self.scan("--profile", "light", code=1, text=True)
        self.assertIn("SHOOT: 2 videos found in an incomplete scan, ", text)
        self.assertIn("This account has no access to 'day/locked'.", text)
        checks = [["duplicates"], ["duplicates", "--similar"], ["analyze"]]
        if importlib.util.find_spec("numpy"):
            checks += [["quality"], ["redundancy"]]
        for words in checks:
            with self.subTest(words=words):
                error = self.refuse(*words)
                self.assertEqual((error["cause"], error["volume"]), ("incomplete", "SHOOT"))
                self.assertEqual((error["unread"], error["unread_count"]), (["day/locked"], 1))
                self.assertIn("The last scan of volume 'SHOOT' is incomplete.", error["error"])
                self.assertIn("no access to 'day/locked'", error["error"])
                self.assertIn("Allow access to it, then scan again: ", error["error"])
                # The scan and the refusal give the same two steps.
                again, without = self.commands(error["error"])
                self.assertEqual(self.commands(text), [again, without])
        self.assertEqual(without, [*again[:-2], "--exclude", "day/locked", *again[-2:]])
        self.assertEqual(again[-2:], ["--work-dir", str(self.home)])
        self.follow(again, code=1)
        self.assertIn("covered by --exclude", self.follow(without))
        self.assertEqual(self.invoke("duplicates", "--volume", "SHOOT")["errors"], [])
        self.scan("--profile", "light", code=1)
        unlock()
        self.follow(again)
        self.assertEqual(self.invoke("find")["files"], 3)

    def test_commands_repeat_every_option_that_decides_what_is_listed(self):
        self.write("[x] *$'/d.mp4", "x /d.mp4", "-old/e.mp4")
        self.lock("[x] *$'")
        words = ["--exclude=-old", "--include-edits", "--threads", "2", "--profile", "deep"]
        self.scan(*words, code=1)
        again, without = self.commands(self.refuse()["error"])
        self.assertIn("--exclude=-old", again)
        self.assertIn("--include-edits", again)
        self.assertEqual(again[again.index("--threads") + 1], "2")
        self.assertEqual(again[again.index("--profile") + 1], "deep")
        self.assertIn("-r", again)
        self.follow(without)
        paths = {item["path"] for item in self.invoke("find")["items"]}
        # The pattern covers exactly the folder and not the other one that it could match.
        self.assertEqual(paths, {"a.mp4", "day/b.mp4", "day/locked/c.mp4", "x /d.mp4"})
        # An analysis needs durations, so its command does not repeat an inventory scan.
        self.scan(code=1)
        self.assertNotIn("--profile", self.commands(self.refuse()["error"])[0])
        again, _ = self.commands(self.refuse("analyze")["error"])
        self.assertEqual(again[again.index("--profile") + 1], "light")

    def test_no_recursive_and_a_missing_option_stay_as_they_were(self):
        for words in (["--no-recursive"], []):
            shutil.rmtree(self.home, ignore_errors=True)
            resume = self.pause()
            self.invoke("scan", self.root, "--volume", "SHOOT", *words, code=1)
            resume()
            (again,) = self.commands(self.refuse()["error"])
            self.assertEqual([w for w in again if "recursive" in w or w == "-r"], words)
            self.follow(again)

    def test_the_right_one_of_folders_with_the_same_name_is_named(self):
        self.write(
            "b/locked/d.mp4", "a/x/locked/d.mp4", "day/locked/locked/e.mp4", "z/locked/f.mp4"
        )
        for name in ("day/locked/locked", "z/locked"):
            self.lock(name)
        data = self.scan(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["day/locked/locked", "z/locked"])
        _, without = self.commands(self.refuse()["error"])
        self.follow(without)

    def test_a_folder_of_the_same_name_that_comes_later_is_not_named(self):
        self.write("locked/d.mp4", "a/locked/e.mp4")
        self.lock("a/locked")
        data = self.scan(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["a/locked"])
        self.assertEqual(data["folders"].keys(), {".", "day", "day/locked", "locked"})

    def test_folders_are_named_in_the_order_of_the_walk(self):
        self.write("a/a b/d.mp4", "a b/e.mp4")
        self.lock("a/a b")
        data = self.scan(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["a/a b"])

    def test_folder_that_was_replaced_is_not_named_for_another_one(self):
        self.write("z/d.mp4")
        self.lock("z")
        real = os.open

        def swap(path, *args, **options):
            if path == "day" and not (self.base / "old").exists():
                (self.root / "day").rename(self.base / "old")
                (self.root / "day").mkdir()
            return real(path, *args, **options)

        with patch.object(os, "open", swap):
            data = self.scan(code=1)
        self.assertTrue((self.base / "old").exists())
        self.assertIn("z", [e["path"] for e in data["errors"]])

    def test_folder_without_access_and_a_drive_error(self):
        self.lock("day/locked")
        self.write("z/d.mp4")
        real = os.stat

        def broken(path, *args, **options):
            if path == "z" and "dir_fd" in options:
                raise OSError(errno.EIO, os.strerror(errno.EIO), path)
            return real(path, *args, **options)

        with patch.object(os, "stat", broken):
            text = self.scan(code=1, text=True)
        self.assertIn("The scan could not read 'z', 'day/locked'.", text)
        # Only the line of this folder says so. The advice for the whole scan does not.
        self.assertEqual(text.count("This account has no access to "), 1)
        self.assertIn("day/locked This account has no access to ", text)

    def test_helper_file_without_access(self):
        self.write("day/._b.mp4")
        with patch("pyvidsort.scan.is_helper", side_effect=PermissionError(errno.EACCES, "no")):
            data = self.scan(code=1)
        self.assertEqual(
            data["incomplete"]["unread"], [{"path": "day/._b.mp4", "errno": errno.EACCES}]
        )
        self.assertIn("This account has no access to 'day/._b.mp4'.", self.refuse()["error"])

    def test_folder_that_lists_names_only_is_named_once(self):
        self.write("day/locked/d.mp4", "day/locked/e.LRF", "day/locked/sub/f.mp4")
        self.lock("day/locked", 0o400)
        data = self.scan(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], ["day/locked"])
        _, without = self.commands(self.refuse()["error"])
        self.follow(without)

    def test_scanned_folder_itself_without_access(self):
        self.scan()
        unlock = self.lock(".")
        data = self.scan(code=1)
        self.assertEqual([e["path"] for e in data["errors"]], [str(self.root)])
        error = self.refuse()
        self.assertIn(f"This account has no access to {str(self.root)!r}.", error["error"])
        # No option can leave out the folder of the scan.
        (again,) = self.commands(error["error"])
        self.assertNotIn("leave", error["error"])
        unlock()
        self.follow(again)

    def test_many_folders_are_counted(self):
        for i in range(7):
            self.write(f"f{i}/x.mp4")
            self.lock(f"f{i}")
        self.assertEqual(len(self.scan(code=1)["errors"]), 7)
        error = self.refuse()
        self.assertEqual((len(error["unread"]), error["unread_count"]), (5, 7))
        self.assertIn("'f0', 'f1', 'f2', 'f3', 'f4' and 2 more", error["error"])
        self.assertIn("Allow access to them", error["error"])
        # A command for five of seven folders would fail again.
        self.assertEqual(len(self.commands(error["error"])), 1)
        self.assertIn("Or leave folders out with --exclude.", error["error"])

    def test_name_that_cannot_be_typed_gives_no_command(self):
        self.write("\x1b[31m/x.mp4")
        self.lock("\x1b[31m")
        self.scan(code=1)
        error = self.refuse()["error"]
        self.assertNotIn("\x1b", error)
        self.assertIn("'\\x1b[31m'", error)
        self.assertEqual(len(self.commands(error)), 1)
        self.assertIn("repeat the scan and add --exclude", error)
        for line in describe_unlisted(self.scan(code=1)):
            self.assertNotIn("\x1b", line)

    def test_other_errors_do_not_ask_for_access(self):
        self.scan()
        real = os.stat
        for number, count in ((errno.EIO, 2), (errno.ENOENT, 1)):

            def broken(path, *args, number=number, **options):
                if path == "locked" and "dir_fd" in options:
                    raise OSError(number, os.strerror(number), path)
                return real(path, *args, **options)

            with self.subTest(number=number), patch.object(os, "stat", broken):
                data = self.scan(code=1)
                self.assertEqual([e["path"] for e in data["errors"]], ["day/locked"])
                error = self.refuse()["error"]
                self.assertIn("The scan could not read 'day/locked'.", error)
                self.assertIn("Check the drive, then scan again", error)
                self.assertNotIn("ccess", error)
                self.assertEqual(len(self.commands(error)), count)


class StoppedTests(Fixture):
    def test_analysis_retry_of_inventory_requests_timed_metadata(self):
        self.scan("--max-seconds", "0", code=1)
        for args in (("analyze",), ("duplicates", "--similar")):
            (again,) = self.commands(self.refuse(*args)["error"])
            self.assertIn("--profile", again)
            self.assertEqual(again[again.index("--profile") + 1], "light")

    def test_paused_scan_does_not_look_like_an_empty_drive(self):
        self.scan()
        resume = self.pause()
        text = self.scan(code=1, text=True)
        self.assertIn("SHOOT: 0 videos found in an incomplete scan, ", text)
        self.assertIn("This scan is incomplete. The scan stopped early: Paused. ", text)
        self.assertIn("does not show what the folder holds. The catalog lists 3 clips", text)
        data = self.scan(code=1)
        self.assertFalse(data["complete"])
        self.assertEqual((data["files"], data["catalog_entries"]), (0, 3))
        self.assertIn("Paused", data["incomplete"]["stopped"])
        data = json.loads(self.scan("--redact", code=1, text=True))
        self.assertEqual((data["complete"], data["files"], data["catalog_entries"]), (False, 0, 3))
        self.assertNotIn(str(self.root), json.dumps(data))
        error = self.refuse()
        self.assertEqual((error["cause"], error["unread"]), ("incomplete", []))
        self.assertIn("Paused. Remove the work directory's pause file", error["error"])
        (again,) = self.commands(error["error"])
        self.assertEqual(self.commands(text), [again])
        self.assertNotIn("--exclude", error["error"])
        resume()
        text = self.follow(again)
        self.assertIn("SHOOT: 3 videos, ", text)
        self.assertNotIn("incomplete", text)
        self.assertIsNone(self.scan()["incomplete"])
        self.assertEqual(self.invoke("duplicates", "--volume", "SHOOT")["errors"], [])

    def test_first_scan_that_stops(self):
        self.pause()
        self.assertIn("The catalog lists no clips of this volume.", self.scan(code=1, text=True))

    def test_empty_folder_is_no_incomplete_scan(self):
        shutil.rmtree(self.root)
        self.root.mkdir()
        text = self.scan(text=True)
        self.assertIn("SHOOT: 0 videos, 0 bytes", text)
        self.assertNotIn("incomplete", text)

    def test_time_limit_during_the_probes(self):
        def probe(file):
            raise BudgetReached(TIME_REACHED)

        text = self.scan("--profile", "light", code=1, text=True, probe=probe)
        self.assertIn("SHOOT: 3 videos found in an incomplete scan, ", text)
        self.assertIn("The scan stopped early: Time budget reached.", text)
        self.assertIn("The catalog lists 3 clips of this volume.", text)

    def test_canceled_or_killed_scan_leaves_a_command(self):
        for stop in (KeyboardInterrupt, SystemExit):
            with self.subTest(stop=stop):

                def probe(file, stop=stop):
                    raise stop

                with contextlib.suppress(SystemExit):
                    self.scan("--profile", "light", "--force", code=130, text=True, probe=probe)
                error = self.refuse()
                self.assertIn("is incomplete. The scan was interrupted.", error["error"])
                (again,) = self.commands(error["error"])
                self.follow(again)
                self.invoke("duplicates", "--volume", "SHOOT")

    def test_locked_folder_and_a_stop_are_both_named(self):
        report = {"unread": [{"path": "x", "errno": errno.EACCES}], "unread_count": 1}
        text = incomplete.cause({**report, "stopped": "Paused."})
        self.assertIn("no access to 'x'", text)
        self.assertIn("stopped early: Paused.", text)
        self.assertNotIn("..", text)

    def test_workspace_says_why(self):
        self.scan()
        self.pause()
        report = self.scan(code=1)
        space = Workspace.__new__(Workspace)
        space.folder, space.volume, space.home = self.root, "SHOOT", self.home
        space.identity = catalog.identity(self.root)
        limits = dict.fromkeys(("max_bytes", "max_seconds"))
        space.args = Namespace(
            work_dir=self.home, work_dir_given=True, min_free_mib=0, duty=100, cache_mib=1, **limits
        )
        space.lock, space.busy, space.message, space.error = contextlib.nullcontext(), "", "", ""
        space.saved = lambda index: None
        space.counts = dict
        server = Namespace(install_workspace=lambda: None)
        with patch("pyvidsort.cli.run", return_value=report):
            space.work(server, {"action": "scan", "profile": "light"})
        self.assertTrue(space.message.startswith("Incomplete scan. Found 0 clips."))
        self.assertIn("To finish the scan: pyvidsort scan ", space.message)
        self.assertIn("Scan incomplete. The scan stopped early: Paused.", space.error)
        self.assertNotIn("Reconnect", space.error)


class RefusalTests(Fixture):
    def test_unknown_volume(self):
        self.scan()
        for words in (["duplicates"], ["analyze"]):
            error = self.refuse(*words, volume="Shoot")
            self.assertEqual(error["cause"], "unknown")
            self.assertIn("Unknown volume 'Shoot'.", error["error"])
            self.assertNotIn("offline", error["error"])
            self.assertNotIn("incomplete", error["error"])
            (stats,) = self.commands(error["error"])
            self.assertIn("SHOOT", self.follow(stats))
        words = ["duplicates", "--volume", "SHOOT", "--keeper-volume", "BACKUP"]
        (error,) = self.invoke(*words, code=2)["errors"]
        self.assertEqual((error["cause"], error["volume"]), ("unknown", "BACKUP"))

    def test_offline_volume(self):
        self.scan()
        away = self.root.rename(self.base / "away")
        error = self.refuse()
        self.assertEqual((error["cause"], error["scan_complete"]), ("offline", True))
        self.assertIn(f"offline. Its folder {str(self.root)!r} cannot be reached", error["error"])
        self.assertNotIn("incomplete", error["error"])
        self.assertNotIn("Unknown", error["error"])
        # Both ways that the message names work.
        self.scan("--confirm-root", root=away)
        self.invoke("duplicates", "--volume", "SHOOT")
        away.rename(self.root)
        self.scan("--confirm-root")
        self.invoke("duplicates", "--volume", "SHOOT")

    def test_another_folder_at_the_path(self):
        self.scan()
        self.root.rename(self.base / "away")
        self.root.mkdir()
        error = self.refuse()
        self.assertEqual(error["cause"], "offline")
        self.assertIn(f"Another folder or drive is at {str(self.root)!r}", error["error"])
        self.assertNotIn("cannot be reached", error["error"])
        self.assertIn("--confirm-root", self.scan(code=2, text=True))

    def test_offline_and_incomplete(self):
        self.scan()
        resume = self.pause()
        self.scan(code=1)
        resume()
        away = self.root.rename(self.base / "away")
        error = self.refuse()
        self.assertEqual((error["cause"], error["scan_complete"]), ("offline", False))
        self.assertIn("its last scan is incomplete", error["error"])
        (again,) = self.commands(error["error"])
        away.rename(self.root)
        self.follow(again)

    def test_interrupted_move_to_another_folder(self):
        self.scan()
        away = self.root.rename(self.base / "away")
        resume = self.pause()
        self.scan("--confirm-root", root=away, code=1)
        error = self.refuse()
        self.assertEqual(error["cause"], "incomplete")
        (again,) = self.commands(error["error"])
        self.assertNotIn("--confirm-root", again)
        self.assertIn("Check the drive, then scan again: ", error["error"])
        self.assertIn("Add --confirm-root yourself, but only if", error["error"])
        resume()
        # The printed command checks the drive. The person confirms it.
        self.assertIn("Check the drive, then use --confirm-root", self.follow(again, code=2))
        self.follow([*again, "--confirm-root"])
        self.invoke("duplicates", "--volume", "SHOOT")

    def test_printed_command_never_accepts_another_drive(self):
        self.scan()
        away = self.root.rename(self.base / "away")
        resume = self.pause()
        text = self.scan("--confirm-root", root=away, code=1, text=True)
        resume()
        away.rename(self.base / "card1")
        away.mkdir()
        (away / "other.mp4").write_bytes(b"other card")
        before = self.invoke("find", "--offline-only")["items"]
        for shown in (text, self.refuse()["error"]):
            (again,) = self.commands(shown)
            self.assertIn("Check the drive", self.follow(again, code=2))
        self.assertEqual(self.invoke("find", "--offline-only")["items"], before)
        self.assertEqual(len(before), 3)

    def test_interrupted_move_to_a_folder_that_is_gone(self):
        self.scan()
        away = self.root.rename(self.base / "away")
        self.pause()
        self.scan("--confirm-root", root=away, code=1)
        away.rename(self.base / "card1")
        self.assertEqual(self.refuse()["cause"], "offline")

    def test_confirmation_that_changed_nothing_is_not_mentioned(self):
        self.scan()
        self.pause()
        self.scan("--confirm-root", code=1)
        error = self.refuse()["error"]
        self.assertNotIn("--confirm-root", error)
        self.assertIn("To finish the scan: ", error)

    def damage(self, how):
        with closing(catalog.connect(self.home)) as db:
            if how == "columns":
                with db:
                    db.execute("DROP TABLE incomplete")
                    db.execute("CREATE TABLE incomplete (other TEXT)")
                return
            page = db.execute(
                "SELECT rootpage FROM sqlite_master WHERE name='incomplete'"
            ).fetchone()[0]
            size = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            name = db.execute("PRAGMA database_list").fetchone()[2]
        with open(name, "r+b") as file:
            file.seek((page - 1) * size)
            file.write(b"\xff" * size)

    def test_damaged_table_stops_no_scan(self):
        for how in ("columns", "page"):
            with self.subTest(how=how):
                shutil.rmtree(self.home, ignore_errors=True)
                self.scan()
                self.damage(how)
                resume = self.pause()
                text = self.scan(code=1, text=True)
                resume()
                self.assertIn("This scan is incomplete. The scan stopped early", text)
                self.assertEqual(len(self.commands(text)), 1)
                self.assertIn("with the same options", self.refuse()["error"])
                self.write("new.mp4")
                self.assertTrue(self.scan()["complete"])
                self.assertEqual(self.invoke("find")["files"], 4)
                self.invoke("duplicates", "--volume", "SHOOT")
                (self.root / "new.mp4").unlink()

    def test_nothing_saved_can_make_an_incomplete_volume_usable(self):
        self.scan()
        self.pause()
        self.scan(code=1)
        (self.home / "pause").unlink()
        good = {"stopped": None, "unread": [], "unread_count": 0, "options": {}}
        entry = {"path": 1, "errno": 1}
        values = ["", "null", "[]", "{", json.dumps(good), json.dumps({**good, "unread": [entry]})]
        for value in values:
            with self.subTest(value=value), closing(catalog.connect(self.home)) as db:
                with db:
                    db.execute("UPDATE incomplete SET report=?", (value,))
                error = self.refuse()["error"]
                self.assertIn("is incomplete. Scan ", error)
                self.assertIn(str(self.root), error)
        for sql in ("DELETE FROM incomplete", "DROP TABLE incomplete"):
            with closing(catalog.connect(self.home)) as db, db:
                db.execute(sql)
            self.assertIn("with the same options", self.refuse()["error"])
            self.refuse("analyze")

    def test_no_cleanup_of_an_incomplete_volume(self):
        self.write("copy.mp4", data=b"recording a.mp4")
        self.scan()
        (item,) = self.invoke("find", "--path", "copy.mp4")["items"]
        self.lock("day/locked")
        self.scan(code=1)
        plan = ["plan", "--volume", "SHOOT", "--out", self.base / "plan.json"]
        self.assertIn("Incomplete scan.", self.invoke(*plan, code=2, text=True))
        self.assertFalse((self.base / "plan.json").exists())
        self.invoke("decide", item["id"], "--reject", code=2)
        words = ["duplicates", "--volume", "OTHER", "--keeper-volume", "SHOOT"]
        other = self.base / "OTHER"
        other.mkdir()
        self.invoke("scan", other, "--volume", "OTHER")
        self.assertEqual(self.invoke(*words, code=2)["errors"][0]["cause"], "incomplete")

    def test_reason_of_an_older_scan_is_not_shown(self):
        self.scan()
        self.pause()
        self.scan(code=1)
        with closing(catalog.connect(self.home)) as db, db:
            # An earlier pyvidsort changes only the number of the scan.
            db.execute("UPDATE roots SET generation=generation+1")
        self.assertNotIn("Paused", self.refuse()["error"])

    def test_complete_scan_forgets_the_reason(self):
        self.scan()
        with closing(catalog.connect(self.home)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM incomplete").fetchone()[0], 0)
            self.assertEqual(duplicates(db, "SHOOT", Budget(self.home))["errors"], [])


class RenameTests(Fixture):
    def label(self, path):
        (item,) = self.invoke("find", "--path", path)["items"]
        self.invoke("decide", item["id"], "--keep")

    def test_rename_seen_before_an_interrupted_scan(self):
        self.scan()
        self.label("a.mp4")
        (self.root / "a.mp4").rename(self.root / "new.mp4")
        unlock = self.lock("day/locked")
        self.scan(code=1)
        unlock()
        report = self.scan()
        self.assertEqual(report["unlisted"]["renamed"], {"clips": 1, "labeled": 1})
        self.assertEqual(report["unlisted"]["gone"]["clips"], 0)
        (item,) = self.invoke("find", "--path", "new.mp4")["items"]
        self.assertEqual(item["data"]["choice"], "undecided")

    def test_clip_is_named_if_another_recording_took_its_name(self):
        self.scan()
        self.label("a.mp4")
        (self.root / "a.mp4").rename(self.root / "day/new.mp4")
        self.write("a.mp4", data=b"another recording")
        before = self.scan("--redact", text=True)
        self.assertEqual(json.loads(before)["renamed_to_review_count"], 1)
        # The next scan has nothing new to say.
        self.assertEqual(self.scan()["renamed_to_review"], [])
        (item,) = self.invoke("find", "--path", "day/new.mp4")["items"]
        self.assertEqual(item["data"]["choice"], "undecided")

    def test_text_and_other_causes(self):
        self.write("b.mp4", "c.mp4", "d.mp4")
        self.scan()
        self.label("a.mp4")
        self.label("c.mp4")
        # b.mp4 has no labels, so nothing is lost with its name.
        (self.root / "a.mp4").rename(self.root / ESCAPE)
        (self.root / "b.mp4").rename(self.root / "b2.mp4")
        self.write("a.mp4", "b.mp4", data=b"another recording")
        # An edit at the same path moves nothing.
        self.write("c.mp4", data=b"longer recording than before")
        data = self.scan()
        self.assertEqual(data["renamed_to_review"], [{"path": ESCAPE, "earlier_path": "a.mp4"}])
        text = "\n".join(describe_unlisted(data))
        self.assertIn("'\\x1b[31mred.mp4' (earlier 'a.mp4')", text)
        self.assertIn("Play the clip to check it, then mark it again.", text)
        self.assertIn("Their holds stay active: 'a.mp4', 'c.mp4'", text)
        self.assertNotIn("\x1b", text)

    def test_empty_file_is_no_recording(self):
        (self.root / "a.mp4").write_bytes(b"")
        self.scan()
        self.label("a.mp4")
        (self.root / "a.mp4").rename(self.root / "b.mp4")
        self.write("a.mp4", data=b"a recording")
        self.assertEqual(self.scan()["renamed_to_review"], [])

    def test_swapped_names(self):
        self.write("b.mp4")
        self.scan()
        self.label("a.mp4")
        self.label("b.mp4")
        (self.root / "a.mp4").rename(self.base / "x")
        (self.root / "b.mp4").rename(self.root / "a.mp4")
        (self.base / "x").rename(self.root / "b.mp4")
        data = self.scan()
        self.assertEqual([c["path"] for c in data["renamed_to_review"]], ["a.mp4", "b.mp4"])

    def test_second_name_with_its_own_labels(self):
        os.link(self.root / "a.mp4", self.root / "b.mp4")
        self.scan()
        self.label("a.mp4")
        self.label("b.mp4")
        (self.root / "a.mp4").unlink()
        self.write("a.mp4", data=b"another recording")
        self.assertEqual(self.scan()["renamed_to_review"], [])

    def test_long_list_is_cut(self):
        found = [{"path": f"n{i}", "earlier_path": f"o{i}"} for i in range(7)]
        (line,) = describe_unlisted({"renamed_to_review": found})
        self.assertIn("7 clips were probably", line)
        self.assertIn("'n4' (earlier 'o4') and 2 more.", line)
        self.assertNotIn("n5", line)

    def test_unreadable_labels_do_not_hide_the_clip(self):
        self.scan()
        self.label("a.mp4")
        (self.root / "a.mp4").rename(self.root / "b.mp4")
        self.write("a.mp4", data=b"another recording")
        with patch("pyvidsort.scan.library.labeled", side_effect=OSError("damaged")):
            data = self.scan(code=1)
        self.assertEqual([c["path"] for c in data["renamed_to_review"]], ["b.mp4"])


if __name__ == "__main__":
    unittest.main()
