"""The macOS check of a new device number cleans up after itself. No test attaches an image."""

import io
import json
import os
import plistlib
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import catalog, quarantine
from tools import benchmark_macos
from tools import check_device_number as tool

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
FOREIGN = "/private/tmp/other-run/A.dmg"
# The statuses in docs/development/testing.md.
PASSED, FAILED, UNSUPPORTED, NOT_POSSIBLE, STOPPED = 0, 1, 2, 3, 130
# Every command of the five steps, and whether pyvidsort must refuse it.
STEPS = [
    "scan A -r --volume Drive",
    "find --path clips/working.mp4 --volume Drive",
    "decide ID --reject",
    "plan --clip clips/working.mp4 --out first.json --volume Drive",
    "quarantine --plan first.json --apply (confirmed)",
    "scan A/nested -r --volume Nested",
    "scan A -r --volume Drive REFUSED",
    "scan A -r --confirm-root --volume Drive REFUSED",
    "restore ID --volume Drive REFUSED",
    "restore ID --at-root A --apply --volume Drive (confirmed)",
    "scan A -r --confirm-root --volume Drive",
    "find --path clips/working.mp4 --volume Drive",
    "decide ID --reject",
    "plan --clip clips/working.mp4 --out second.json --volume Drive",
    "find --path nested/working.mp4 --volume Drive",
    "decide ID --reject",
    "plan --clip nested/working.mp4 --out third.json --volume Drive REFUSED",
]


class Instead:
    """Replace some names of a module for the tool only. The standard library keeps the rest."""

    def __init__(self, module, **names):
        self.module = module
        self.__dict__.update(names)

    def __getattr__(self, name):
        return getattr(self.module, name)


class FakeMac:
    """Stand in for hdiutil and diskutil. A detached image keeps its files in another folder."""

    def __init__(self, folder):
        self.store = folder / "store"
        self.store.mkdir()
        # Another program has an image with the same file name. Nobody may detach it.
        self.attached = {FOREIGN: ("/dev/disk6s1", Path("/private/tmp/other-run/A"))}
        self.names = {}
        self.calls = []
        self.children = []
        self.free = 8
        self.now = 0
        self.sleeps = []
        self.late = []  # (time, path, mount) of images that the helper of macOS attaches later
        self.partial = []  # what the next listings say about the devices of an own image
        self.busy = {}  # image name: failed attempts to detach
        self.fail = set()  # hdiutil commands that fail
        self.cut = None  # an hdiutil command that ends early while macOS goes on
        self.unreported = 0  # the attach command that does not report the mounted volume
        self.stuck = False  # detach reports success and does nothing
        self.before = self.after = lambda args: None

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        for item in [item for item in self.late if item[0] <= self.now]:
            self.late.remove(item)
            self.mount(*item[1:])

    def popen(self, *args, **options):
        assert options["start_new_session"]
        self.children.append(subprocess.Popen(*args, **options))
        return self.children[-1]

    def run(self, command, **options):
        program, *args = command
        assert program == "/usr/bin/hdiutil", command
        assert options["start_new_session"] and options["timeout"]
        # A command that still runs can have files open on the image.
        assert all(process.returncode is not None for process in self.children)
        self.calls.append(args)
        self.before(args)
        action = args[0]
        out = b""
        failed = action in self.fail
        if not failed:
            if action == "info":
                assert args == ["info", "-plist"]
                out = self.info()
            elif action == "create":
                self.create(Path(args[-1]), args[args.index("-volname") + 1])
            elif action == "attach":
                out = self.attach(args)
            else:
                failed = not self.detach(args)
        self.after(args)
        error = b"hdiutil: WARNING: deprecated\nhdiutil: Resource busy\n"
        return SimpleNamespace(returncode=16 if failed else 0, stdout=out, stderr=error)

    def cut_off(self, args, path, mount):
        if self.cut == args[0]:
            self.cut = None
            self.late.append((self.now + 4, path, mount))
            raise subprocess.TimeoutExpired(args, 60)

    def entries(self, path):
        device, mount = self.attached[path]
        disk = device.rpartition("s")[0]
        return [{"dev-entry": disk}, {"dev-entry": device, "mount-point": str(mount)}]

    def info(self):
        images = []
        for path in self.attached:
            entries = self.entries(path)
            if path != FOREIGN and self.partial:
                entries = self.partial.pop(0)
            images.append({"image-path": path, "system-entities": entries})
        return plistlib.dumps({"images": images})

    def create(self, path, name):
        assert path.is_relative_to(tool.TEMP) and not path.exists()
        self.names[path.name] = name
        path.write_bytes(b"image")
        (self.store / path.name).mkdir()
        # macOS attaches a new image for a moment to format it.
        self.cut_off(["create"], path, path.with_suffix(""))

    def attach(self, args):
        *options, mount, path = args
        path, mount = Path(path), Path(mount)
        assert options == [
            "attach",
            "-plist",
            "-nobrowse",
            "-noautoopen",
            "-readwrite",
            "-mountpoint",
        ]
        assert path.exists() and str(path) not in self.attached
        assert mount.parent == path.parent and mount.is_relative_to(tool.TEMP)
        assert mount.is_dir() and not list(mount.iterdir())
        self.cut_off(args, path, mount)
        self.mount(path, mount)
        entries = self.entries(str(path))
        if len([args for args in self.calls if args[0] == "attach"]) == self.unreported:
            entries.pop()
        return plistlib.dumps({"system-entities": entries})

    def mount(self, path, mount):
        if mount.exists():
            mount.rmdir()
        (self.store / path.name).rename(mount)
        self.attached[str(path)] = f"/dev/disk{self.free}s1", mount
        self.free += 2

    def detach(self, args):
        assert len(args) == 2, args  # no -force
        # hdiutil accepts every device of an image.
        (path,) = [
            path
            for path in self.attached
            if args[1] in [entry["dev-entry"] for entry in self.entries(path)]
        ]
        assert path != FOREIGN
        path = Path(path)
        if self.busy.get(path.name):
            self.busy[path.name] -= 1
            return False
        if self.stuck:
            return True
        _, mount = self.attached.pop(str(path))
        mount.rename(self.store / path.name)
        mount.mkdir()
        if self.cut == "detach":
            self.cut = None
            raise subprocess.TimeoutExpired(args, 60)
        return True

    def is_mount(self, path):
        return any(mount == path for _, mount in self.attached.values())

    def disk_info(self, path):
        (image,) = [p for p, (_, mount) in self.attached.items() if mount == Path(path)]
        return {
            "BusProtocol": "Disk Image",
            "VolumeName": self.names[Path(image).name],
            "VolumeUUID": Path(image).name,
            "FilesystemType": "apfs",
            "TotalSize": 1 << 28,
            "MountPoint": str(path),
        }

    def left(self):
        return sorted(set(self.attached) - {FOREIGN})

    def detached(self):
        return [args[1] for args in self.calls if args[0] == "detach"]


def generate(folder):
    (folder / "a").mkdir(parents=True)
    (folder / "a" / "001.mp4").write_bytes(b"0123456789")
    (folder / "different.mp4").write_bytes(b"0123456780")


def reconnect_only(home, sample, first, second, stop):
    """The changes of the images in the real check, without pyvidsort."""
    first.create()
    second.create()
    first.attach()
    first.detach()
    second.attach()
    first.attach()


def attach_one(home, sample, first, second, stop):
    first.create()
    first.attach()
    (first.mount / "clip.mp4").write_bytes(b"clip")


def renumber(home, root):
    """Save another device number, as if the drive had returned with a new one."""
    with closing(catalog.connect(home)) as db, db:
        old = db.execute("SELECT * FROM roots WHERE name='Drive'").fetchone()
        db.execute("UPDATE roots SET device=device+1")
        new = db.execute("SELECT * FROM roots WHERE name='Drive'").fetchone()
    with closing(sqlite3.connect(home / "cleanup.sqlite")) as db, db:
        ((uid, data),) = db.execute("SELECT id,data FROM operations").fetchall()
        row = json.loads(data)
        manifest = root / row["archive"] / "recovery.json"
        saved = json.loads(manifest.read_text())
        for entry in (row, saved):
            entry["original"][0] = new["device"]
        manifest.write_text(json.dumps(saved))
        changed = db.execute(
            "UPDATE operations SET volume=?,data=? WHERE id=? AND volume=?",
            (quarantine.journal_volume(new), json.dumps(row), uid, quarantine.journal_volume(old)),
        )
        assert changed.rowcount == 1


class CheckCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.temp = self.folder / "tmp"
        self.user = self.folder / "user"
        self.temp.mkdir()
        self.user.mkdir()
        for number in SIGNALS:
            self.addCleanup(signal.signal, number, signal.getsignal(number))
            # A signal before the tool is ready must not end the test run.
            signal.signal(number, signal.default_int_handler)
        self.mac = FakeMac(self.folder)
        fake = Instead(
            subprocess,
            run=lambda *a, **k: self.mac.run(*a, **k),
            Popen=lambda *a, **k: self.mac.popen(*a, **k),
        )
        for patcher in (
            patch.object(tool, "TEMP", str(self.temp)),
            patch.object(tool, "subprocess", fake),
            patch.object(tool, "sys", Instead(sys, platform="darwin")),
            patch.object(benchmark_macos, "supports_diskutil_images", return_value=False),
            patch.object(
                tool,
                "time",
                SimpleNamespace(sleep=lambda s: self.mac.sleep(s), monotonic=lambda: self.mac.now),
            ),
            patch.object(tool, "generate", generate),
            patch.object(benchmark_macos, "disk_info", lambda path: self.mac.disk_info(path)),
            patch.object(Path, "is_mount", lambda path: self.mac.is_mount(path)),
            patch.dict(os.environ, HOME=str(self.user)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("PYVIDSORT_HOME", None)

    def run_tool(self, *args, check=None):
        self.out, self.err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["check_device_number", *args]),
            patch.object(tool, "check", check or tool.check),
            redirect_stdout(self.out),
            redirect_stderr(self.err),
        ):
            return tool.main()

    def assert_clean(self):
        self.assertEqual(self.mac.left(), [])
        self.assertEqual(self.mac.late, [])
        self.assertEqual(list(self.temp.iterdir()), [])
        self.assertIn(FOREIGN, self.mac.attached)
        self.assertEqual(list(self.user.iterdir()), [])

    def assert_kept(self, *texts):
        """The folder still exists, and the last lines say what a person must do."""
        (base,) = self.temp.iterdir()
        self.assertTrue((base / "A.dmg").exists())
        self.assertNotIn("Passed", self.out.getvalue())
        self.assertIn(f"Then delete the folder {base}.", self.err.getvalue().splitlines()[-1])
        for text in texts:
            self.assertIn(text, self.err.getvalue())
        return base


class StepTests(CheckCase):
    """The real steps and the real pyvidsort. Only macOS is simulated."""

    def setUp(self):
        super().setUp()
        self.asked = []
        self.change = lambda command, result: result
        # Separate processes are slow. One test uses them.
        self.separate = patch.object(tool, "ask", self.ask)
        self.separate.start()
        self.addCleanup(lambda: self.separate.stop())

    def ask(self, args, confirm, stop):
        result = json.loads(json.dumps(tool.answer(args, confirm)))
        root = str(next(self.temp.iterdir()))
        words = []
        for word in args[: args.index("--work-dir")]:
            if word in ("--reason", "generated copy"):
                continue
            name = word.replace(root + "/home/work/", "").replace(root + "/", "")
            words.append("ID" if words[-1:] in (["decide"], ["restore"]) else name)
        command = " ".join(words) + (" (confirmed)" if confirm else "")
        result = self.change(command, result)
        self.asked.append(command + (" REFUSED" if "refused" in result else ""))
        return result

    def new_number(self, inode=0):
        """Give image A another device number when it is attached for the second time."""

        def identity(drive):
            device, number = catalog.identity(drive.mount)
            if len([a for a in self.mac.calls if a[0] == "attach"]) == 1:
                return device + 1, number
            renumber(drive.mount.parent / "home" / "work", drive.mount)
            return device, number + inode

        return patch.object(tool.Drive, "identity", identity)

    def run_steps(self, **options):
        self.asked.clear()
        self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
        with patch.dict(os.environ), self.new_number(**options):
            return self.run_tool()

    def assert_failed(self, message):
        self.assertIn(message, self.err.getvalue())
        self.assertIn("Failed", self.out.getvalue().splitlines()[-1])
        self.assertNotIn("Passed", self.out.getvalue())
        self.assert_clean()

    def test_all_steps_pass_with_a_new_number(self):
        self.assertEqual(self.run_steps(), PASSED, self.err.getvalue())
        self.assertEqual(self.asked, STEPS)
        lines = self.out.getvalue().splitlines()
        self.assertEqual([line[:2] for line in lines], ["1.", "2.", "3.", "4.", "5.", "Pa"])
        self.assertIn("no evidence for a physical USB drive", lines[-1])
        # B is attached between the two times that A is attached. Without it, A gets its old number.
        changes = [
            args[0] + " " + Path(args[-1]).name for args in self.mac.calls if args[0] != "info"
        ]
        self.assertEqual(
            changes,
            ["create A.dmg", "create B.dmg", "attach A.dmg", "detach disk8s1"]
            + ["attach B.dmg", "attach A.dmg", "detach disk12s1", "detach disk10s1"],
        )
        self.assert_clean()

    def test_steps_run_in_processes_of_their_own(self):
        self.separate.stop()
        try:
            self.assertEqual(self.run_steps(), PASSED, self.err.getvalue())
        finally:
            self.separate.start()
        self.assertEqual(len(self.mac.children), len(STEPS))
        self.assert_clean()

    def test_same_number_is_not_a_success(self):
        self.assertEqual(self.run_tool(), NOT_POSSIBLE)
        lines = self.out.getvalue().splitlines()
        self.assertEqual([line[:2] for line in lines[:-1]], ["1."])
        self.assertIn("not possible", lines[-1])
        self.assert_clean()

    def test_another_folder_number_fails(self):
        self.assertEqual(self.run_steps(inode=1), FAILED)
        self.assert_failed("folder number of the drive changed")

    def test_each_accepted_refusal_fails(self):
        refusals = [step for step in STEPS if step.endswith("REFUSED")]
        self.assertEqual(len(refusals), 4)
        # A plausible report of a command that pyvidsort should have refused.
        report = {"complete": True, "errors": [], "recordings": [{"path": "", "id": ""}]}
        for step in refusals:
            with self.subTest(step=step):
                before = []

                def accept(command, result, step=step, before=before):
                    if command + " REFUSED" == step and "refused" in result:
                        before.append(command)
                        path = command.split("--clip ")[-1].split()[0]
                        return {"report": {**report, "recordings": [{"path": path, "id": ""}]}}
                    return result

                self.change = accept
                self.assertEqual(self.run_steps(), FAILED)
                self.assertEqual(len(before), 1)
                self.assert_failed("but pyvidsort accepted the command")

    def test_each_refusal_needs_its_own_reason(self):
        for step in [step for step in STEPS if step.endswith("REFUSED")]:
            with self.subTest(step=step):

                def busy(command, result, step=step):
                    if command + " REFUSED" == step and "refused" in result:
                        return {"refused": "Another media job is running. Wait and retry."}
                    return result

                self.change = busy
                self.assertEqual(self.run_steps(), FAILED)
                self.assert_failed("but got: Another media job is running")

    def test_an_unexpected_refusal_fails(self):
        def refuse(command, result):
            return {"refused": "No."} if command == STEPS[4] else result

        self.change = refuse
        self.assertEqual(self.run_steps(), FAILED)
        self.assert_failed("Refused: No.")

    def test_each_wrong_report_or_file_fails(self):
        scan, _, _, plan, move, nested, *_ = STEPS
        restore = STEPS[9]

        def reported(**changes):
            return lambda root, report: report.update(changes)

        def written(path):
            return lambda root, report: (root / path).write_bytes(b"other")

        def unmarked(root, report):
            del report["entries"][0]["device_changed"]

        problem = [{"error": "problem"}]
        for step, change, message in (
            (scan, reported(complete=False), "scan of Drive is incomplete"),
            (scan, reported(errors=problem), "scan of Drive is incomplete"),
            (nested, reported(complete=False), "scan of Nested is incomplete"),
            (plan, reported(recordings=[{"path": "x", "id": ""}]), "contains another clip"),
            (move, written("clips/keeper.mp4"), "did not move exactly one clip"),
            (move, written("clips/working.mp4"), "did not move exactly one clip"),
            (STEPS[8], written("nested/keeper.mp4"), "refused command changed the clips"),
            (restore, reported(applied=False), "restore reported a problem"),
            (restore, reported(errors=problem), "restore reported a problem"),
            (restore, unmarked, "missed the new number"),
            (restore, written("clips/working.mp4"), "differs from the original"),
            (STEPS[10], reported(complete=False), "scan of Drive is incomplete"),
            (STEPS[16], written("clips/keeper.mp4"), "plan changed the clips"),
        ):
            with self.subTest(step=step, message=message):
                position = STEPS.index(step)

                def spoil(command, result, position=position, change=change):
                    if len(self.asked) == position:
                        change(next(self.temp.iterdir()) / "A", result.get("report"))
                    return result

                self.change = spoil
                self.assertEqual(self.run_steps(), FAILED)
                self.assertEqual(len(self.asked), position + 1)
                self.assert_failed(message)

    def test_missing_clips_are_not_a_success(self):
        with patch.object(tool, "contents", lambda root: {}):
            self.assertEqual(self.run_steps(), FAILED)
        self.assert_failed("generated clips are incomplete")

    def test_comparison_covers_every_clip(self):
        root = self.folder / "A"
        root.mkdir()
        generate(self.folder / "sample")
        for name in ("clips", "nested"):
            benchmark_macos.copy_pair(root / name, self.folder / "sample/a/001.mp4")
        names = {
            f"{folder}/{n}.mp4" for folder in ("clips", "nested") for n in ("keeper", "working")
        }
        self.assertEqual(tool.contents(root), dict.fromkeys(names, b"0123456789"))

    def test_ctrl_c_before_every_command_ends_the_steps(self):
        for position in range(len(STEPS)):

            def interrupt(command, result, position=position):
                if len(self.asked) == position:
                    signal.raise_signal(signal.SIGINT)
                return result

            self.change = interrupt
            status = self.run_steps()
            self.assertEqual(len(self.asked), position + 1)
            # The last command is the end of the check, so there is nothing left to stop.
            last = position == len(STEPS) - 1
            self.assertEqual(status, PASSED if last else STOPPED)
            self.assertIn("Passed" if last else "Stopped", self.out.getvalue().splitlines()[-1])
            self.assert_clean()


class CleanupTests(CheckCase):
    def test_other_systems_and_arguments_are_refused_before_any_change(self):
        for platform, args, message in (
            ("linux", (), "only on macOS"),
            ("darwin", ("/Volumes/SHOOT",), "unrecognized arguments"),
            ("darwin", ("--image", "clip.dmg"), "unrecognized arguments"),
        ):
            with self.subTest(platform=platform, args=args):
                system = patch.object(tool, "sys", Instead(sys, platform=platform))
                with system, self.assertRaises(SystemExit) as end:
                    self.run_tool(*args)
                self.assertEqual(end.exception.code, UNSUPPORTED)
                self.assertIn(message, self.err.getvalue())
                self.assertEqual(self.mac.calls, [])
                self.assert_clean()

    def test_command_line_reports_the_status(self):
        # The argument ends the command before it creates anything, also on a Mac.
        done = subprocess.run(
            [sys.executable, "-m", "tools.check_device_number", "/Volumes/SHOOT"],
            check=False,
            cwd=tool.ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, UNSUPPORTED)
        self.assertIn("unrecognized arguments", done.stderr)

    def test_detaches_only_the_reported_devices(self):
        self.assertEqual(self.run_tool(check=reconnect_only), PASSED)
        # A, B and A again got these devices, in this order.
        self.assertEqual(self.mac.detached(), ["/dev/disk8s1", "/dev/disk12s1", "/dev/disk10s1"])
        self.assert_clean()

    def test_diskutil_ejects_the_backing_disk_of_the_reported_mount(self):
        run_legacy = self.mac.run
        entries_legacy = self.mac.entries
        image_commands = []

        def entries(path):
            whole, mounted = entries_legacy(path)
            if path != FOREIGN:
                whole["dev-entry"] = "/dev/disk4"
                mounted["dev-entry"] = "/dev/disk5s1"
            return [whole, mounted]

        def run(command, **options):
            if command[0] == "/usr/bin/hdiutil":
                self.assertEqual(command[1:], ["info", "-plist"])
                image_commands.append("info")
                return run_legacy(command, **options)
            self.assertEqual(command[0], "/usr/sbin/diskutil")
            self.assertTrue(options["start_new_session"] and options["timeout"])
            args = command[1:]
            image_commands.append(args[1] if args[0] == "image" else args[0])
            out = b""
            if args[:3] == ["image", "create", "blank"]:
                path = Path(args[-1])
                name = args[args.index("--volumeName") + 1]
                self.assertEqual(
                    args[3:-1], ["--size", "268435456", "--fs", "APFS", "--volumeName", name]
                )
                self.mac.create(path, name)
            elif args[:2] == ["image", "attach"]:
                self.assertEqual(args[2:-2], ["--plist", "--nobrowse", "--mountPoint"])
                mount, path = map(Path, args[-2:])
                self.mac.mount(path, mount)
                report = [
                    {**entry, "dev-entry": entry["dev-entry"].removeprefix("/dev/")}
                    for entry in entries(str(path))
                ]
                out = plistlib.dumps({"system-entities": report})
            else:
                self.assertEqual(args, ["eject", "/dev/disk4"])
                self.assertTrue(self.mac.detach(args))
            return SimpleNamespace(returncode=0, stdout=out, stderr=b"")

        self.mac.run = run
        self.mac.entries = entries
        with patch.object(benchmark_macos, "supports_diskutil_images", return_value=True):
            self.assertEqual(self.run_tool(check=attach_one), PASSED, self.err.getvalue())
        self.assertEqual(image_commands, ["create", "attach", "info", "eject", "info", "info"])
        self.assert_clean()

    def test_commands_get_a_private_home(self):
        homes = set()
        self.mac.before = lambda args: homes.add((os.environ["HOME"], os.environ["PYVIDSORT_HOME"]))
        self.run_tool(check=reconnect_only)
        ((home, work),) = homes
        self.assertTrue(Path(home).is_relative_to(self.temp))
        self.assertTrue(Path(work).is_relative_to(home))

    def test_another_volume_at_the_mount_point_stops_the_run(self):
        info = self.mac.disk_info
        self.mac.disk_info = lambda path: {**info(path), "VolumeName": "SHOOT"}
        self.assertEqual(self.run_tool(check=attach_one), FAILED)
        self.assertIn("Unexpected volume", self.err.getvalue())
        self.assert_clean()

    def test_attach_without_a_reported_device_stops_the_run(self):
        for attach in (1, 3):
            with self.subTest(attach=attach):
                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                self.mac.unreported = attach
                self.assertEqual(self.run_tool(check=reconnect_only), FAILED)
                self.assertIn("reported no device", self.err.getvalue())
                self.assert_clean()

    def test_busy_image_is_tried_again(self):
        self.mac.busy["A.dmg"] = 4
        self.assertEqual(self.run_tool(check=attach_one), PASSED)
        # Seven seconds in all. Then follows image B, which was never attached.
        self.assertEqual(self.mac.sleeps, [0, 0.2, 1, 2, 4, 0])
        self.assert_clean()

    def test_image_that_cannot_be_detached_is_named_and_kept(self):
        def steps(home, sample, first, second, stop):
            attach_one(home, sample, first, second, stop)
            second.create()
            second.attach()
            self.mac.busy["A.dmg"] = 99

        self.assertEqual(self.run_tool(check=steps), FAILED)
        base = self.assert_kept("Resource busy")
        self.assertEqual(self.mac.left(), [str(base / "A.dmg")])
        self.assertEqual((base / "A" / "clip.mp4").read_bytes(), b"clip")
        self.assertIn(
            f"{base}/A.dmg is still attached. Run: hdiutil detach /dev/disk8\n", self.err.getvalue()
        )
        self.assertNotIn("B.dmg", self.err.getvalue())

    def test_listing_without_devices_is_asked_again(self):
        partial = [{"content-hint": "Apple_APFS"}, {"dev-entry": "/dev/disk8"}]
        for count in (1, 2, 4):
            for listing in ([], partial, partial[:1]):
                with self.subTest(count=count, listing=listing):
                    self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                    self.mac.partial = [listing] * count
                    self.assertEqual(self.run_tool(check=attach_one), PASSED)
                    self.assert_clean()

    def test_listing_that_stays_without_devices_keeps_the_folder(self):
        for listing in ([], [{"content-hint": "Apple_APFS"}]):
            with self.subTest(listing=listing):
                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                self.mac.partial = [listing] * 99
                self.assertEqual(self.run_tool(check=attach_one), FAILED)
                (base,) = self.temp.iterdir()
                self.assert_kept(
                    f"not clear whether {base}/A.dmg is attached. Run hdiutil info.",
                    "exactly this path",
                )
                self.assertEqual((base / "A" / "clip.mp4").read_bytes(), b"clip")
                base.rename(self.folder / f"seen-{len(listing)}")

    def test_keeps_the_folder_if_hdiutil_does_not_answer(self):
        def steps(*args):
            attach_one(*args)
            self.mac.fail.add("info")

        self.assertEqual(self.run_tool(check=steps), FAILED)
        self.assert_kept("not clear whether", "Run hdiutil info")
        self.assertEqual(self.mac.detached(), [])

    def test_success_of_hdiutil_is_not_enough_to_delete_the_folder(self):
        def steps(*args):
            attach_one(*args)
            self.mac.stuck = True

        self.assertEqual(self.run_tool(check=steps), FAILED)
        base = self.assert_kept("Could not detach an image: the image is still attached.")
        self.assertEqual(self.mac.left(), [str(base / "A.dmg")])

    def test_attached_image_is_kept_if_its_folder_is_not_mounted(self):
        for partial, text in (([], "is still attached"), ([[]] * 99, "not clear whether")):
            with self.subTest(text=text):

                def steps(*args, partial=partial):
                    attach_one(*args)
                    self.mac.partial = partial
                    self.mac.stuck = True
                    self.mac.is_mount = lambda path: False

                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                self.assertEqual(self.run_tool(check=steps), FAILED)
                self.assert_kept(text).rename(self.folder / f"seen-{len(partial)}")

    def test_mounted_folder_is_kept_if_hdiutil_does_not_list_the_image(self):
        def steps(*args):
            attach_one(*args)
            self.mac.info = lambda: plistlib.dumps({"images": []})

        self.assertEqual(self.run_tool(check=steps), FAILED)
        base = self.assert_kept("not clear whether")
        self.assertEqual((base / "A" / "clip.mp4").read_bytes(), b"clip")

    def test_image_attached_again_by_hand_is_left_with_its_current_device(self):
        def steps(*args):
            attach_one(*args)
            (path,) = self.mac.left()
            self.mac.attached[path] = "/dev/disk4s1", self.mac.attached[path][1]

        self.assertEqual(self.run_tool(check=steps), FAILED)
        self.assert_kept("somebody else attached", "Run: hdiutil detach /dev/disk4\n")
        self.assertNotIn("disk8", self.err.getvalue())
        self.assertEqual(self.mac.detached(), [])

    def test_waits_for_macos_after_hdiutil_was_cut_off(self):
        for action in ("create", "attach"):
            with self.subTest(action=action):
                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                self.mac.cut = action
                self.assertEqual(self.run_tool(check=attach_one), FAILED)
                self.assertIn(f"hdiutil {action} did not end", self.err.getvalue())
                # macOS attached the image after the command had ended.
                self.assertEqual(self.mac.detached(), ["/dev/disk8"])
                self.assert_clean()

    def test_asks_again_if_the_detach_itself_was_cut_off(self):
        self.mac.cut = "detach"
        self.assertEqual(self.run_tool(check=attach_one), PASSED)
        self.assert_clean()

    def test_gives_up_soon_if_hdiutil_hangs(self):
        def hang(args):
            self.mac.now += 60
            raise subprocess.TimeoutExpired(args, 60)

        def steps(*args):
            attach_one(*args)
            self.mac.before = hang

        self.assertEqual(self.run_tool(check=steps), FAILED)
        self.assert_kept("hdiutil info did not end in 60 seconds", "not clear whether")
        # Two attempts and one more question for each image.
        self.assertEqual(self.mac.now, 2 * (2 * 60 + 0.2 + 60))

    def test_does_not_wait_after_a_normal_run(self):
        self.assertEqual(self.run_tool(check=reconnect_only), PASSED)
        self.assertNotIn(tool.SETTLE, self.mac.sleeps)

    def test_folder_that_cannot_be_deleted_is_named(self):
        with patch.object(tool.shutil, "rmtree", side_effect=OSError("not permitted")):
            self.assertEqual(self.run_tool(check=attach_one), FAILED)
        (base,) = self.temp.iterdir()
        self.assertIn(f"Delete the folder {base} yourself: not permitted", self.err.getvalue())
        self.assertNotIn("Passed", self.out.getvalue())
        self.assertEqual(self.mac.left(), [])

    def test_failed_process_is_not_a_success(self):
        for code, message in (
            ("import sys; sys.exit('broken')", "broken"),
            ("import os, sys; print('{}', flush=True); os._exit(3)", "ended early"),
        ):
            with self.subTest(code=code), patch.object(tool, "CHILD", code):
                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                self.assertEqual(self.run_tool(), FAILED)
                self.assertIn(message, self.err.getvalue())
                self.assert_clean()

    def test_malformed_process_response_has_a_plain_diagnostic(self):
        for response in (b"no report", b"\xff", b"[]", b"{}", b'{"report":null}', b'{"refused":0}'):
            code = f"import sys; sys.stdout.buffer.write({response!r})"
            with self.subTest(response=response), patch.object(tool, "CHILD", code):
                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                self.assertEqual(self.run_tool(), FAILED)
                self.assertIn("pyvidsort scan returned an invalid response", self.err.getvalue())
                self.assertNotIn("Traceback", self.err.getvalue())
                self.assert_clean()

    def test_command_deadline_ends_the_process_before_the_images_are_detached(self):
        code = "import time; time.sleep(0.7); print('{\"report\":{}}')"
        with (
            patch.object(tool, "CHILD", code),
            patch.object(tool, "COMMAND_SECONDS", 0.2, create=True),
            patch.object(tool.time, "monotonic", time.monotonic),
        ):
            self.assertEqual(self.run_tool(), FAILED)
        self.assertIn("pyvidsort scan did not finish", self.err.getvalue())
        self.assertNotIn("Traceback", self.err.getvalue())
        (process,) = self.mac.children
        self.assertEqual(process.returncode, -signal.SIGKILL)
        self.assertEqual(len(self.mac.detached()), 1)
        self.assert_clean()

    def test_malformed_report_fields_name_the_command(self):
        for command, report in (
            ("scan", {}),
            ("scan", {"complete": "true", "errors": []}),
            ("scan", {"complete": True, "errors": None}),
            ("find", {"items": []}),
            ("find", {"items": [{"id": None}]}),
            ("plan", {"recordings": [{"id": "ID"}]}),
            ("restore", {"applied": True, "errors": [], "entries": [None]}),
            ("restore", {"applied": True, "errors": [], "entries": [{"device_changed": "yes"}]}),
        ):
            response = json.dumps({"report": report})
            with (
                self.subTest(command=command, report=report),
                patch.object(tool, "CHILD", f"print({response!r})"),
                self.assertRaisesRegex(
                    tool.Failed, f"pyvidsort {command} returned an invalid response"
                ),
            ):
                tool.ask([command], False, tool.Stop())

    def test_ctrl_c_ends_the_running_process_before_the_images_are_detached(self):
        code = "import time; print('started', flush=True); time.sleep(60)"
        for number in SIGNALS:
            with self.subTest(number=number), patch.object(tool, "CHILD", code):
                self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
                timer = threading.Timer(0.3, signal.raise_signal, [number])
                timer.start()
                self.assertEqual(self.run_tool(), STOPPED)
                timer.join()
                # FakeMac.run fails if a process still runs.
                (process,) = self.mac.children
                self.assertEqual(process.returncode, -signal.SIGKILL)
                self.assertEqual(len(self.mac.detached()), 1)
                self.assert_clean()

    def interrupted(self, interrupt):
        """Run the image changes once and return the status. Ctrl-C can come before the start."""
        self.mac = FakeMac(Path(tempfile.mkdtemp(dir=self.folder)))
        self.mac.before = self.mac.after = interrupt
        for number in SIGNALS:
            signal.signal(number, signal.default_int_handler)
        with patch.dict(os.environ):
            try:
                status = self.run_tool(check=reconnect_only)
            except KeyboardInterrupt:
                self.assertEqual(self.mac.calls, [])
                status = None
        self.assert_clean()
        return status

    def test_ctrl_c_during_every_hdiutil_command(self):
        for number in SIGNALS:
            statuses = []
            count = position = 0
            while count >= position:
                position += 1
                count = 0

                def interrupt(args, position=position, number=number):
                    nonlocal count
                    count += 1
                    if count == position:
                        signal.raise_signal(number)

                statuses.append(self.interrupted(interrupt))
            stopped = statuses.count(STOPPED)
            self.assertGreaterEqual(stopped, 8)
            # Later signals arrive after the last change, when the steps are complete.
            self.assertEqual(set(statuses[stopped:]), {PASSED})

    def interrupt_line(self, position):
        """Send Ctrl-C at one line of the tool, and again with each later hdiutil command."""
        count, sent = 0, False

        def trace(frame, event, arg):
            nonlocal count, sent
            if frame.f_code.co_filename != tool.__file__:
                return None
            if count == position:
                sent = True
                signal.raise_signal(signal.SIGINT)
            count += 1
            return trace

        def again(args):
            if sent:
                signal.raise_signal(signal.SIGINT)

        previous = sys.gettrace()
        sys.settrace(trace)
        try:
            return self.interrupted(again), sent
        finally:
            sys.settrace(previous)

    def test_ctrl_c_at_every_line_and_again_during_the_cleanup(self):
        statuses = []
        sent = True
        while sent:
            status, sent = self.interrupt_line(len(statuses))
            statuses.append(status)
        self.assertGreater(statuses.count(STOPPED), 100)
        self.assertEqual(set(statuses), {None, STOPPED, PASSED})


if __name__ == "__main__":
    unittest.main()
