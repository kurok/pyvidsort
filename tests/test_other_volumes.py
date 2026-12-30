"""Cleanup of one drive while other volumes are registered, also one that does not answer.

No test can mount a share. A list of mounts with one more entry stands for it, and a reader that
waits at a pipe for its answers. In this process, any file call on the share fails the test.
"""

import ctypes
import errno
import gc
import io
import json
import os
import re
import shlex
import sys
import tempfile
import time
import unittest
from collections import Counter
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pyvidsort import catalog, commands, mounts, plans, quarantine
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import Blocked, CleanupGuards, Files, Session, no_answer
from tests import test_plan_refusals, test_plans, test_saved_holds, test_second_mount
from tests.test_inventory import snapshot
from tests.test_plan_refusals import Commands
from tests.test_purge import confirmation
from tests.test_web import ReviewFixture

GUIDE = Path(__file__).parents[1] / "docs" / "guide" / "cleanup.md"
READER = mounts.READER
SHARE = 987654
AMBIGUOUS = "Recording belongs to ambiguous volume roots. Volume "


class Share:
    """A folder of this computer that looks like a mounted share."""

    def share(self, folder, kind="nfs", device=SHARE, below=(), drive=None):
        """List a mount at a folder, and more mounts of this drive at others.

        The list can have another number for this drive than its files.
        """
        self.nas = folder
        here = os.lstat("/").st_dev & 0xFFFFFFFF
        own = os.lstat(self.home).st_dev & 0xFFFFFFFF
        listed = [
            mounts.Mount("/", here, "own"),
            mounts.Mount(str(self.home.parent), drive or own, "own"),
            mounts.Mount(str(folder), device, kind),
            *(mounts.Mount(str(path), own, "own") for path in below),
        ]
        self.table = lambda: mounts.Mounts.ordered(listed)

    @contextmanager
    def mounted(self, answer="wait", limit=0.5):
        """Let the share answer in one way. Count its readers and the paths that they read.

        The way is wait, a number of seconds, an error number, or None for the real state.
        """
        pipe = self.home / "pipe"
        if not pipe.exists():
            os.mkfifo(pipe)
        action = {
            "wait": f"open({str(pipe)!r})",
            float: f"import time; time.sleep({answer})",
            int: f"raise OSError({answer}, 'x')",
        }.get(answer if answer == "wait" else type(answer), "pass")
        log, code = self.home / "asked", READER
        first = f"""    try:
        path = os.fsdecode(bytes.fromhex(line))
        print(path, file=open({str(log)!r}, "a"))
        there = (path + "/").startswith({str(self.nas) + "/"!r})
        if there: {action}
        # A link on the share can lead to a file of this drive.
        there = there and (os.path.realpath(path) + "/").startswith({str(self.nas) + "/"!r})
"""
        device = f"[{SHARE} if there else info.st_dev,"
        for old, new in (("    try:\n", first), ("[info.st_dev,", device)):
            self.assertEqual(code.count(old), 1)
            code = code.replace(old, new)
        log.write_text("")
        self.asked = lambda: log.read_text().splitlines()
        touched, started = Counter(), []
        self.started = started
        start = mounts.subprocess.Popen

        def counted(*args, **options):
            process = start(*args, **options)
            process.kill, process.wait = Mock(wraps=process.kill), Mock(wraps=process.wait)
            started.append(process)
            return process

        def watch(owner, name):
            call = getattr(owner, name)

            def watched(path, *args, **options):
                if isinstance(path, (str, bytes, os.PathLike)):
                    there = Path(os.fsdecode(path))
                    if there == self.nas or self.nas in there.parents:
                        touched[str(there)] += 1
                return call(path, *args, **options)

            return patch.object(owner, name, watched)

        with (
            patch.object(mounts, "READER", code),
            patch.object(mounts, "table", self.table),
            patch.object(mounts, "LIMIT", limit),
            patch.object(mounts, "PATIENCE", min(limit, 0.1)),
            patch.object(mounts.subprocess, "Popen", counted),
            watch(os, "stat"),
            watch(os, "lstat"),
            watch(os, "readlink"),
            watch(os, "scandir"),
            watch(os, "listdir"),
            watch(os, "open"),
            watch(Path, "stat"),
            watch(Path, "lstat"),
        ):
            try:
                yield
            finally:
                gc.collect()
                # The program waits only a moment for a reader that it killed. On a busy computer, the
                # system can need longer.
                unfinished = [p for p in started if p.returncode is None]
                left = [p for p in unfinished if not (p.kill.called and p.wait.called)]
                for process in unfinished:
                    process.kill()
                    process.wait()
        self.assertEqual(touched, {}, "a file call that could wait forever")
        self.assertEqual(left, [], "a reader is still there")


class MountTests(Share, unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home, self.drive = self.base / "work", self.base / "drive"
        for path in (self.home, self.drive, self.base / "nas" / "deep"):
            path.mkdir(parents=True)
        self.share(self.base / "nas")

    def test_list_of_linux(self):
        text = rb"""22 1 8:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw
23 22 0:21 / /proc rw - proc proc rw
30 22 0:44 / /mnt/my\040nas rw,relatime shared:7 master:1 - nfs4 host:/a\040b rw
31 30 8:2 /srv /mnt/my\040nas/local rw - ext4 /dev/sda2 rw
32 22 8:17 / /media rw - vfat /dev/sdb1 rw
33 32 8:33 / /media rw - exfat /dev/sdc1 rw
34 32 8:49 / /media/hidden rw - xfs /dev/sdd1 rw
35 22 0:50 / /mnt/\303\266\134x rw - fuse.sshfs host: rw
"""
        table = mounts.linux_mounts(text)
        for path, kinds, device in (
            ("/", ["ext4"], (8, 2)),
            ("/home/a", ["ext4"], (8, 2)),
            ("/mnt/my nas", ["ext4", "nfs4"], (0, 44)),
            ("/mnt/my nasty", ["ext4"], (8, 2)),
            ("/mnt/my nas/local/x", ["ext4", "nfs4", "ext4"], (8, 2)),
            # The second mount at a folder covers the first, and what was mounted below it.
            ("/media/hidden/x", ["ext4", "vfat", "exfat"], (8, 33)),
            ("/mnt/ö\\x/y", ["ext4", "fuse.sshfs"], (0, 50)),
        ):
            with self.subTest(path):
                passed = table.way(path)[1]
                self.assertEqual([mount.kind for mount in passed], kinds)
                self.assertEqual(passed[-1].device, os.makedev(*device))

        # In a container or after chroot, / can name itself or a mount that is not in the list.
        for parent in (b"22", b"7"):
            table = mounts.linux_mounts(b"22 " + parent + b" 8:2 / / rw - ext4 /dev/sda2 rw")
            self.assertEqual(len(table.way("/home")[1]), 1, parent)

    def test_list_in_the_order_of_mounting(self):
        rows = [("/", 1), ("/a", 2), ("/a/b", 3), ("/a", 4), ("/a/c", 5)]
        table = mounts.Mounts.ordered([mounts.Mount(point, n, "") for point, n in rows])
        for path, device in (("/x", 1), ("/a/x", 4), ("/a/b", 4), ("/a/c/d", 5)):
            self.assertEqual(table.way(path)[1][-1].device, device, path)

    def test_a_list_that_cannot_be_read(self):
        with (
            patch.object(mounts, "linux_mounts", side_effect=ValueError),
            patch.object(mounts, "mac_mounts", side_effect=OSError),
        ):
            self.assertIsNone(mounts.table())

    def test_this_computer(self):
        """The real list must describe the disk of the tests, or every check needs a reader."""
        self.assertEqual(ctypes.sizeof(mounts.Statfs), 2168)
        table = mounts.table()
        self.assertTrue(table.way("/")[1])
        drives = mounts.Drives(self.drive)
        file = self.drive / "a"
        file.write_bytes(b"x")
        with patch.object(mounts, "Reader", side_effect=AssertionError):
            info = file.stat()
            self.assertTrue(drives.is_near(file))
            self.assertFalse(drives.is_apart(file))
            self.assertEqual(drives.numbers(file), (info.st_dev, info.st_ino))
            self.assertIsNone(drives.numbers(self.drive / "missing"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_device_numbers_of_macos(self):
        for path in ("/System/Volumes/Data", "/dev"):
            mount = mounts.table().way(path)[1][-1]
            # The list has 32-bit numbers without a sign. After some starts, the highest bit is set.
            device = os.stat(path).st_dev & 0xFFFFFFFF
            self.assertEqual((mount.point, mount.device), (path, device), path)
        # Both paths show the data volume, but the files of / have another number than its mount.
        drives = mounts.Drives(Path("/Users"))
        with patch.object(mounts, "Reader", side_effect=AssertionError):
            for path in ("/", "/usr", "/System/Volumes/Data/Users"):
                self.assertEqual(drives.numbers(Path(path)), catalog.numbers(Path(path)), path)

    def seen(self, path, **options):
        """Return what a new check knows about a path. It asks a reader only if it must."""
        drives = mounts.Drives(self.drive)
        found = drives.is_near(path), drives.is_apart(path)
        self.assertLess(sum(found), 2)
        try:
            return (*found, drives.numbers(path, **options))
        except mounts.Unanswered as exc:
            return (*found, str(exc))

    def test_share_that_does_not_answer(self):
        silent = "no answer within 0.5 seconds"
        with self.mounted():
            for path in (self.nas, self.nas / "deep" / "x.mp4"):
                self.assertEqual(self.seen(path), (False, True, None))
            self.assertEqual(self.started, [])
            self.assertEqual(self.seen(self.nas, certain=True), (False, True, silent))
            # Ask only once for all paths of one mount.
            drives, began = mounts.Drives(self.drive), time.monotonic()
            for path in (self.nas, self.nas / "deep", self.nas):
                with self.assertRaisesRegex(mounts.Unanswered, silent):
                    drives.numbers(path, certain=True)
            self.assertLess(time.monotonic() - began, 1.5)
            self.assertEqual(len(self.started), 2)

    def test_whole_wait_is_not_longer_than_the_limit(self):
        silent = patch.object(mounts.select, "select", return_value=([],))
        with self.mounted(limit=0.4), silent as waits:
            self.seen(self.nas, certain=True)
        self.assertAlmostEqual(sum(call.args[3] for call in waits.mock_calls), 0.4, 2)

    def test_links(self):
        """A link of this drive can lead anywhere. Look at it here, but not behind it."""
        link, back, loop = (self.drive / name for name in ("link", "back", "loop"))
        link.symlink_to(self.nas / "deep")
        back.symlink_to("../drive/own")
        (self.drive / "up").symlink_to("../nas/deep")
        loop.symlink_to(loop)
        (self.drive / "own").mkdir()
        own = catalog.numbers(self.drive / "own")
        with self.mounted():
            self.assertEqual(self.seen(link), (False, True, None))
            self.assertEqual(self.seen(link / "x"), (False, True, None))
            self.assertEqual(self.seen(self.drive / "up"), (False, True, None))
            self.assertEqual(self.seen(back), (True, False, own))
            self.assertEqual(self.started, [])
            self.assertEqual(self.seen(loop)[2], None)

    def test_mounts_that_the_list_does_not_settle(self):
        """These can show this drive, so ask. No answer must not count as another drive."""
        silent = (False, False, "no answer within 0.5 seconds")
        local = self.nas / "local"
        cases = {
            "this drive below the share": (local, {"below": [local]}),
            "mounts itself when needed": (self.nas, {"kind": "autofs"}),
            "this drive below it in another spelling": (local, {"below": [self.nas / "Local"]}),
            "another spelling": (self.base / "NAS" / "deep", {}),
        }
        for name, (path, options) in cases.items():
            with self.subTest(name):
                self.share(self.base / "nas", **options)
                if name == "another spelling":
                    # A drive that ignores case shows the share there too.
                    with self.mounted():
                        self.assertEqual(self.seen(path)[:2], (False, False))
                        self.assertEqual(self.asked(), [str(path)])
                    continue
                with self.mounted():
                    self.assertEqual(self.seen(path), silent)
                with self.mounted(None):
                    self.assertIsNone(self.seen(path / "missing")[2])
        self.table = lambda: None
        with self.mounted():
            self.assertEqual(self.seen(self.nas), silent)
            self.assertEqual(self.seen(self.drive)[2], catalog.numbers(self.drive))

    def test_list_and_files_with_different_numbers(self):
        """Btrfs and / on macOS have this. Both numbers mean the drive of the target."""
        sub = self.base / "sub"
        sub.mkdir()
        own = os.lstat(sub).st_dev & 0xFFFFFFFF
        for drive, second in ((777, 777), (777, own)):
            listed = [mounts.Mount("/", 555, ""), mounts.Mount(str(self.base), drive, "")]
            listed.append(mounts.Mount(str(sub), second, ""))
            self.table = lambda listed=listed: mounts.Mounts.ordered(listed)
            with self.subTest(second), self.mounted():
                self.assertEqual(self.seen(sub), (True, False, catalog.numbers(sub)))
                self.assertEqual(self.started, [])

    def test_errors(self):
        for code, found in (
            (errno.EIO, os.strerror(errno.EIO)),
            (errno.ESTALE, os.strerror(errno.ESTALE)),
            (errno.EACCES, os.strerror(errno.EACCES)),
            (errno.ENOENT, None),
            (errno.ENOTDIR, None),
        ):
            with self.subTest(code), self.mounted(code):
                self.assertEqual(self.seen(self.nas, certain=True)[2], found)
        with self.mounted():
            with patch.object(mounts, "READER", "raise SystemExit"):
                self.assertEqual(self.seen(self.nas, certain=True)[2], "the check could not run")
            with patch.object(mounts.subprocess, "Popen", side_effect=OSError):
                self.assertEqual(self.seen(self.nas, certain=True)[2], "the check could not run")

    def test_interrupted_wait_ends_the_reader(self):
        with (
            self.mounted(limit=20),
            patch.object(mounts.select, "select", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.seen(self.nas, certain=True)

    def test_folder_of_this_drive_without_access(self):
        """The drive answers at once, so this is not a drive that nobody can check."""
        closed = self.drive / "closed"
        (closed / "in").mkdir(parents=True)
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        with self.mounted():
            for path in (closed / "in", closed / "in" / "a.mp4"):
                self.assertEqual(self.seen(path), (True, False, None))
            self.assertEqual(self.started, [])

    def test_names_with_any_bytes(self):
        name = os.fsdecode(b"line\nbreak \xc3\xb6")
        (self.nas / name).write_bytes(b"x")
        inode = os.lstat(self.nas / name).st_ino
        with self.mounted(None):
            self.assertEqual(self.seen(self.nas / name, certain=True)[2], (SHARE, inode))


class OtherVolumeTests(Share, unittest.TestCase):
    """T has three rejected clips in x and equal ones in y. NAS is a share with other clips."""

    invoke = test_plans.PlanTests.invoke
    approve = test_plans.PlanTests.approve
    decide = test_second_mount.SecondMountTests.decide

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.home, self.root, self.plan = base / "work", base / "drive", base / "work" / "t.json"
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        for folder in "xy":
            (self.root / folder).mkdir(parents=True)
            for name in "abc":
                (self.root / folder / f"{name}.mp4").write_bytes(name.encode() * 10)
        self.share(base / "nas")
        self.other = self.nas / "footage"
        (self.other / "day").mkdir(parents=True)
        (self.other / "day" / "z.mp4").write_bytes(b"0123456789")
        self.scan("T", self.root)
        self.scan("NAS", self.other)
        for name in "abc":
            self.decide("T", f"x/{name}.mp4", "--reject")
        self.move(SHARE)

    def scan(self, volume, folder, *options):
        words = "--volume", volume, "--profile", "inventory", "-r", *options
        self.invoke("scan", folder, *words)

    def move(self, device):
        """Save NAS as if it had been scanned with this device number."""
        with self.db:
            self.db.execute("UPDATE roots SET device=? WHERE name='NAS'", (device,))
            for path, stamp in self.db.execute(
                "SELECT path,stamp FROM clips WHERE root='NAS'"
            ).fetchall():
                stamp = json.dumps([device, *json.loads(stamp)[1:]])
                self.db.execute(
                    "UPDATE clips SET stamp=? WHERE root='NAS' AND path=?", (stamp, path)
                )

    def move_root(self, device):
        with self.db:
            self.db.execute("UPDATE roots SET device=? WHERE name='NAS'", (device,))

    def stamp(self, device, clip=None):
        info = os.stat(clip or self.other / "day" / "z.mp4")
        return json.dumps([device, *json.loads(catalog.stamp(info))[1:]])

    def relate(self, name="a", hold=False):
        """Let NAS list a clip with the number, size and time of one in T, as a copy has."""
        stamp = self.stamp(SHARE, self.root / "x" / f"{name}.mp4")
        with self.db:
            self.db.execute(
                "INSERT INTO clips(root,path,generation,size,stamp,protections,companions) "
                "VALUES('NAS','day/copy.mp4',1,10,?,'[]','[]')",
                (stamp,),
            )

    def freeze(self, *clips, code=0):
        self.plan.unlink(missing_ok=True)
        words = [word for name in clips for word in ("--clip", f"x/{name}.mp4")]
        return self.invoke("plan", "--volume", "T", "--out", self.plan, *words, code=code)

    def refusal(self, result):
        (error,) = result["errors"]
        text = error["error"]
        self.assertIn("Volume 'NAS' can hold or protect this recording too.", text)
        self.assertIn(f"Its folder {str(self.other)!r} cannot be checked: ", text)
        self.assertIn("Connect it again", text)
        self.assertEqual(
            (error["cause"], error["volume"], error["folder"]),
            ("unreachable", "NAS", str(self.other)),
        )
        return text

    def test_whole_cleanup_beside_a_share_that_does_not_answer(self):
        with self.mounted():
            self.assertEqual(len(self.freeze()["recordings"]), 3)
            self.invoke("quarantine", "--plan", self.plan)
            self.approve("quarantine", "--plan", self.plan, "--apply")
            self.assertEqual(os.listdir(self.root / "x"), [])
            entries = self.invoke("restore", "--volume", "T")["entries"]
            ids = {entry["path"]: entry["id"] for entry in entries}
            self.approve("restore", "--volume", "T", ids["x/a.mp4"], "--apply")
            service = Purge(Session.recovery(self.db, self.home, "T"))
            chosen = {"ids": [ids["x/b.mp4"], ids["x/c.mp4"]], "goal_bytes": 0}
            preview = service.preview(chosen)
            self.assertEqual(preview["blocked"], [])
            self.assertEqual(service.commit(confirmation(preview))["errors"], [])
            self.assertEqual(self.started, [])
        self.assertEqual(os.listdir(self.root / "x"), ["a.mp4"])

    def test_reads_do_not_grow_with_the_clips(self):
        """A folder of the same drive is read once in each pass, and the share never."""
        near = self.root.with_name("near")
        near.mkdir()
        (near / "n.mp4").write_bytes(b"9876543210")
        self.scan("NEAR", near)
        reads = {}
        for clips in ("a", "abc"):
            session = Session.recovery(self.db, self.home, "T")
            guards = CleanupGuards(session)
            with self.mounted():
                numbers = catalog.numbers
                with patch.object(catalog, "numbers", wraps=numbers) as calls:
                    for name in clips:
                        path = f"x/{name}.mp4"
                        state = json.loads(catalog.stamp((self.root / path).stat()))
                        guards.check(path, state, [])
                reads[clips] = Counter(call.args[0] for call in calls.mock_calls)
                self.assertEqual(self.asked(), [])
            self.assertEqual((reads[clips][near], reads[clips][self.other]), (1, 0))

    def test_related_share_is_read_once_for_all_clips(self):
        for name in "abc":
            with self.db:
                self.db.execute("DELETE FROM clips WHERE path='day/copy.mp4'")
            self.relate(name)
        with self.db:
            for name in "ab":
                self.db.execute(
                    "INSERT INTO clips(root,path,generation,size,stamp,protections,companions) "
                    "VALUES('NAS',?,1,10,?,'[]','[]')",
                    (f"day/{name}.mp4", self.stamp(SHARE, self.root / "x" / f"{name}.mp4")),
                )
        for clips in ("a", "abc"):
            guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
            with self.subTest(clips), self.mounted(None):
                for name in clips:
                    path = f"x/{name}.mp4"
                    state = json.loads(catalog.stamp((self.root / path).stat()))
                    # The share is connected and has its own files, so the match is a copy.
                    guards.check(path, state, [])
                asked = Counter(self.asked())
                self.assertEqual(asked[str(self.other)], 1)
                self.assertLess(max(asked.values()), 2)
                self.assertEqual(len(self.started), 1)
                del guards

    def test_related_share_without_an_answer_refuses(self):
        self.relate()
        before = snapshot(self.root)
        for answer, reason in (
            ("wait", "no answer within 0.5 seconds"),
            (errno.EIO, os.strerror(errno.EIO)),
        ):
            with self.subTest(reason), self.mounted(answer):
                began = time.monotonic()
                self.assertIn(reason, self.refusal(self.freeze(code=2)))
                self.assertLess(time.monotonic() - began, 5)
                # Both volumes know a file, so the share can lead to this drive.
                self.assertIn(reason, self.refusal(self.freeze("b", "c", code=2)))
                self.assertEqual(before, snapshot(self.root))
        # A share that is gone cannot show that the match is a copy.
        with self.mounted(errno.ENOENT):
            self.assertIn(AMBIGUOUS + "'NAS'", self.freeze(code=2)["errors"][0]["error"])
        with self.mounted(None):
            self.assertEqual(len(self.freeze()["recordings"]), 3)

    def test_damaged_entry_of_a_share_without_an_answer_refuses(self):
        guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
        state = json.loads(catalog.stamp((self.root / "x" / "a.mp4").stat()))
        for size, refused in ((10, True), (11, False)):
            needed = patch.object(guards, "needed", return_value=(Files(), {size}))
            with self.subTest(size), self.mounted(), needed:
                if refused:
                    with self.assertRaisesRegex(Blocked, "'NAS' .* cannot be checked"):
                        guards.check("x/a.mp4", state, [])
                else:
                    guards.check("x/a.mp4", state, [])

    def test_share_can_stop_after_the_plan(self):
        """Each recheck looks again. It must not trust what the plan saw."""
        self.relate()
        with self.mounted(None):
            self.freeze("a")
            self.invoke("quarantine", "--plan", self.plan)
        apply = plans.apply

        def stopped(*args, **options):
            with self.mounted():
                return apply(*args, **options)

        # The share answers until the person has confirmed.
        with self.mounted(None), patch.object(plans, "apply", stopped):
            self.approve("quarantine", "--plan", self.plan, "--apply", code=1)
        self.assertTrue((self.root / "x" / "a.mp4").exists())
        with self.mounted(None):
            self.freeze("a")
            self.approve("quarantine", "--plan", self.plan, "--apply")
            (entry,) = self.invoke("restore", "--volume", "T")["entries"]
        self.assertFalse((self.root / "x" / "a.mp4").exists())
        service = Purge(Session.recovery(self.db, self.home, "T"))
        chosen = {"ids": [entry["id"]], "goal_bytes": 0}
        with self.mounted(None):
            preview = service.preview(chosen)
            self.assertEqual(preview["blocked"], [])
        with self.mounted():
            (error,) = service.commit(confirmation(preview))["errors"]
            self.assertIn("Volume 'NAS' can hold or protect this recording too.", error["error"])
            (blocked,) = service.preview(chosen)["blocked"]
            self.assertIn(f"{str(self.other)!r} cannot be checked", blocked["error"])
        self.assertTrue((self.root / entry["archive"]).exists())
        # A restore brings the file back, so it needs no other volume.
        with self.mounted():
            self.approve("restore", "--volume", "T", entry["id"], "--apply")
        self.assertEqual((self.root / "x" / "a.mp4").read_bytes(), b"a" * 10)

    def test_folder_that_changes_right_before_the_move(self):
        """The check before a move must find a folder that became another path of this drive."""
        near = self.root.with_name("near")
        near.mkdir()
        (near / "n.mp4").write_bytes(b"9876543210")
        self.scan("NEAR", near)
        self.freeze("a")
        apply = plans.apply

        def changed(*args, **options):
            near.rename(near.with_name("away"))
            near.symlink_to(self.root, target_is_directory=True)
            return apply(*args, **options)

        with self.mounted(), patch.object(plans, "apply", changed):
            self.approve("quarantine", "--plan", self.plan, "--apply", code=1)
        self.assertTrue((self.root / "x" / "a.mp4").exists())
        self.assertFalse((self.root / quarantine.VAULT).exists())

    def link(self, folder):
        """Let a link to a folder of T take the place of the folder on the share."""
        self.other.rename(self.other.with_name("away"))
        self.other.symlink_to(folder, target_is_directory=True)

    def blocked(self, ids):
        """Try a purge, first with all checks and then with a preview that skipped them."""
        service = Purge(Session.recovery(self.db, self.home, "T"))
        chosen = {"ids": ids, "goal_bytes": 0}
        with self.mounted(None):
            preview = service.preview(chosen)
            self.assertNotIn("ticket", preview)
            with patch.object(CleanupGuards, "check"):
                permit = confirmation(service.preview(chosen))
            (error,) = service.commit(permit)["errors"]
        self.assertIn(AMBIGUOUS + "'NAS'", preview["blocked"][0]["error"])
        self.assertIn(AMBIGUOUS + "'NAS'", error["error"])

    def test_link_on_a_drive_that_gave_its_number_to_this_one(self):
        """After a reconnect, T has the number of NAS, and a link on NAS leads to T."""
        own = os.lstat(self.root).st_dev
        (self.other / "day" / "keep.mp4").write_bytes(b"0123456789")
        self.move(own)
        self.scan("NAS", self.other)
        self.decide("NAS", "day/keep.mp4", "--protect")
        for folder in ("card/x/footage/day", "card/y"):
            (self.root / folder).mkdir(parents=True)
            (self.root / folder / "keep.mp4").write_bytes(b"0123456789")
        target = "card/x/footage/day/keep.mp4"
        self.link(self.root / "card" / "x" / "footage")
        self.scan("T", self.root)
        self.decide("T", target, "--reject")
        words = "plan", "--volume", "T", "--out", self.plan, "--clip", target
        with self.mounted(None):
            self.assertIn(AMBIGUOUS + "'NAS'", self.invoke(*words, code=2)["errors"][0]["error"])
        with self.mounted():
            self.refusal(self.invoke(*words, code=2))
        # The number can also change later. Then the purge has to find it.
        self.move(SHARE)
        with self.mounted():
            self.invoke(*words)
            self.approve("quarantine", "--plan", self.plan, "--apply")
        (entry,) = self.invoke("restore", "--volume", "T")["entries"]
        self.move(own)
        self.blocked([entry["id"]])
        self.assertTrue((self.root / entry["archive"]).exists())

    def test_link_to_a_second_mount_of_this_drive(self):
        """The folder of NAS is not a parent of the clip by number, but one in it is."""
        view = self.root.with_name("view")
        view.mkdir()
        (view / "in").symlink_to(self.root / "x", target_is_directory=True)
        self.link(view)
        # The volume knows another clip at this path. Only the name of the clip is the same.
        with self.db:
            self.db.execute("UPDATE clips SET path='in/a.mp4' WHERE root='NAS'")
        self.move(os.lstat(self.root).st_dev)
        with self.mounted(None):
            self.assertIn(AMBIGUOUS + "'NAS'", self.freeze("a", code=2)["errors"][0]["error"])

    def test_link_that_shows_files_of_both_volumes(self):
        """T has another number, but both volumes know b.mp4. So NAS can protect a.mp4 too."""
        self.relate("b")
        with self.db:
            self.db.execute("UPDATE clips SET path='b.mp4' WHERE path='day/copy.mp4'")
        self.link(self.root / "x")
        with self.mounted(None):
            self.assertIn(AMBIGUOUS + "'NAS'", self.freeze("a", code=2)["errors"][0]["error"])

    def test_link_to_a_clip_that_only_the_other_volume_lists(self):
        """T was scanned while the clip was in quarantine, so only the journal knows it."""
        stamp = self.stamp(SHARE, self.root / "x" / "a.mp4")
        with self.mounted():
            self.freeze("a")
            self.approve("quarantine", "--plan", self.plan, "--apply")
        (entry,) = self.invoke("restore", "--volume", "T")["entries"]
        self.scan("T", self.root)
        with self.db:
            self.db.execute("UPDATE clips SET path='a.mp4',stamp=? WHERE root='NAS'", (stamp,))
        self.link(self.root / "x")
        self.blocked([entry["id"]])

    def test_hold_that_shows_the_clip_through_a_link(self):
        """The hold names an earlier state, and the last scan does not list its path."""
        self.move(os.lstat(self.other).st_dev)
        self.decide("NAS", "day/z.mp4", "--protect")
        self.move(SHARE)
        with self.db:
            self.db.execute("DELETE FROM clips WHERE root='NAS'")
        day = self.root / "card" / "day"
        day.mkdir(parents=True)
        (self.root / "x" / "a.mp4").rename(day / "z.mp4")
        self.link(day.parent)
        state = json.loads(catalog.stamp((day / "z.mp4").stat()))
        for answer, text in ((None, "ambiguous volume roots"), ("wait", "cannot be checked")):
            guards = CleanupGuards(Session.recovery(self.db, self.home, "T"))
            with self.subTest(text), self.mounted(answer):
                with self.assertRaisesRegex(Blocked, text):
                    guards.check("card/day/z.mp4", state, [], purge=True)
                del guards

    def test_drive_with_another_number_in_the_list(self):
        """Read its folders here, not in another process that has to start first."""
        near = self.root.with_name("near")
        near.mkdir()
        (near / "n.mp4").write_bytes(b"9876543210")
        self.scan("NEAR", near)
        self.share(self.nas, drive=777)
        with self.mounted():
            self.freeze("a")
            self.approve("quarantine", "--plan", self.plan, "--apply")
            self.assertEqual(self.started, [])

    def test_every_check_reads_the_list_of_mounts_again(self):
        self.freeze("a")
        table = self.table
        with self.mounted(), patch.object(mounts, "table", side_effect=table) as reads:
            self.approve("quarantine", "--plan", self.plan, "--apply")
        # Two passes for the plan and at least two before the move.
        self.assertGreaterEqual(reads.call_count, 4)

    def test_slow_share_is_named_while_cleanup_waits(self):
        self.relate()
        err = io.StringIO()
        with self.mounted(0.3, limit=10), redirect_stderr(err):
            self.assertEqual(len(self.freeze()["recordings"]), 3)
        self.assertEqual(err.getvalue(), f"Waiting for volume 'NAS' at {str(self.other)!r}\n")

    def test_without_a_list_of_mounts_nothing_is_assumed(self):
        """Then the share can be anything, also another path of this drive."""
        self.table = lambda: None
        with self.mounted():
            self.refusal(self.freeze(code=2))
        with self.mounted(None):
            self.assertEqual(len(self.freeze()["recordings"]), 3)

    def test_plan_file_beside_a_share(self):
        """The plan file must not land in a volume, also if a volume does not answer."""
        words = "plan", "--volume", "T", "--clip", "x/a.mp4", "--out"
        with self.mounted():
            result = self.invoke(*words, self.root / "t.json", code=2)
            self.assertIn("outside source folders", result["errors"][0]["error"])
        # A link can lead to the folder of the plan file. The number of the drive says so.
        own = os.lstat(self.home).st_dev
        self.link(self.home)
        self.move_root(own)
        with self.mounted(None), patch.object(CleanupGuards, "overlaps", return_value=False):
            result = self.invoke(*words, self.plan, code=2)
            self.assertIn("outside source folders", result["errors"][0]["error"])
        self.move_root(SHARE)
        inside = self.nas / "local"
        inside.mkdir()
        self.share(self.nas, below=[inside])
        with self.db:
            self.db.execute("UPDATE roots SET path=? WHERE name='NAS'", (str(inside),))
        err = io.StringIO()
        silent = patch.object(CleanupGuards, "overlaps", return_value=False)
        with self.mounted(), silent, redirect_stderr(err):
            result = self.invoke(*words, self.plan, code=2)
            self.assertEqual(err.getvalue(), f"Waiting for volume 'NAS' at {str(inside)!r}\n")
            self.assertIn(
                "Volume 'NAS' can contain the folder of the plan file. Its folder "
                f"{str(inside)!r} cannot be checked: no answer",
                result["errors"][0]["error"],
            )
            # A person who can never connect the share needs the way without it.
            self.assertIn("If you can never connect it again", result["errors"][0]["error"])
            self.assertFalse(self.plan.exists())


class DryRunTests(Share, ReviewFixture):
    """The plan without --out ranks the clips first. A saved result stands for this."""

    record = test_saved_holds.SavedHoldTests.record
    returned_drive = test_saved_holds.SavedHoldTests.returned_drive
    queue = test_saved_holds.SavedHoldTests.queue
    mark = test_saved_holds.SavedHoldTests.mark
    deletion = test_saved_holds.SavedHoldTests.deletion

    def dry_run(self, *options, code):
        out, err = io.StringIO(), io.StringIO()
        ranking = SimpleNamespace(analyze=lambda *args, **words: {**self.result, "reused": 0})
        with (
            patch.dict(sys.modules, {"pyvidsort.ranking": ranking}),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            words = ["plan", "--volume", "Test", "--work-dir", str(self.home), *options]
            self.assertEqual(main(words), code, out.getvalue() + err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_report_with_and_without_names(self):
        other = self.root.with_name("private share")
        _, stamp = self.returned_drive(self.root / "card", other)
        other.mkdir()
        row = {key: value for key, value in self.row.items() if key != "reference"}
        self.result.update(ranked=1, queue=[{**row, "interval": [0, 7], "kind": "quality"}])
        self.share(other)
        names = "Nested", "private", "edit.mp4", "card"
        for case, answer, stamps in (
            ("overlap", None, stamp),
            ("silent", "wait", stamp),
            ("slow", 0.3, stamp),
        ):
            with self.subTest(case):
                self.record("sub/edit.mp4", stamps)
                limit = 0.5 if answer == "wait" else 10
                with self.mounted(answer, limit):
                    out, err = self.dry_run("--redact", code=1)
                self.assertEqual([name for name in names if name in out + err], [])
                self.assertEqual(json.loads(out)["status"], "partial")
                with self.mounted(answer, limit):
                    out, err = self.dry_run("--json", code=1)
                (blocked,) = json.loads(out)["blocked"]
                self.assertIn("Volume 'Nested' can hold or protect", blocked["reason"])
                self.assertIn(repr(str(other)), blocked["reason"])
                waited = f"Waiting for volume 'Nested' at {str(other)!r}\n"
                self.assertEqual(err, "" if answer is None else waited)


class MessageTests(Commands, unittest.TestCase):
    """Test is a drive with three folders. INBOX is one of them, so both show its clip."""

    clips, reject = test_plan_refusals.RejectedClips.clips, test_plan_refusals.RejectedClips.reject

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.home, self.root = base / "work", base / "card" / "my card's clips"
        (self.root / "x").mkdir(parents=True)
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        self.clips("a.mp4", "b.mp4")
        self.reject("a.mp4")
        for volume, folder in (
            ("BEFORE", base / "before"),
            ("SIBLING", self.root / "z"),
            ("ZULU", base / "zulu"),
        ):
            folder.mkdir()
            (folder / "n.mp4").write_bytes(volume.encode() * 3)
            self.register(volume, folder)

    def register(self, volume, folder):
        self.terminal("scan", folder, *commands.option("--volume", volume))

    def message(self, volume, folder, path):
        place = f"--work-dir {self.home}"
        words = shlex.join(commands.option("--volume", volume))
        folder = str(folder)
        return (
            f"{AMBIGUOUS}{volume!r} can hold or protect it too. Check it there. If the recording "
            "has moved, scan that volume again. If this message comes back, see 'Overlapping "
            "folders and copied drives' in the cleanup guide.\n"
            f"Volume {volume!r} is the folder {folder!r}.\n"
            "To see this recording there:\n"
            f"  pyvidsort find {words} --path {path} --include-offline {place}\n"
            "To scan it again:\n"
            f"  pyvidsort scan {shlex.quote(folder)} {words} {place}"
        )

    def run_printed(self, text):
        """Run each command of a text as it is, and return what it printed."""
        found = []
        for line in text.splitlines():
            if line.startswith("  pyvidsort "):
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(out):
                    code = main(shlex.split(line)[1:])
                self.assertEqual(code, 0, line + out.getvalue())
                found.append(out.getvalue())
        return found

    def plan_refused(self):
        words = "plan", "--volume", "Test", "--out", self.home / "no.json"
        text = self.terminal(*words, code=2)
        (error,) = self.report(*words, code=2)["errors"]
        self.assertEqual(text, f"Error: {error['error']}\n")
        return error

    def test_right_volume_among_several(self):
        inbox = self.root / "x"
        for volume in ("INBOX", "-in 'box'"):
            with self.subTest(volume):
                with self.db:
                    self.db.execute("DELETE FROM roots WHERE path=?", (str(inbox),))
                self.register(volume, inbox)
                error = self.plan_refused()
                self.assertEqual(
                    error,
                    {
                        "error": self.message(volume, inbox, "a.mp4"),
                        "cause": "overlap",
                        "volume": volume,
                        "folder": str(inbox),
                    },
                )
                shown, scanned = self.run_printed(error["error"])
                self.assertIn("a.mp4", shown)
                self.assertNotIn("b.mp4", shown)
                self.assertIn("2 videos", scanned)
                # A scan alone does not end an overlap, so the text also names the guide.
                self.assertEqual(self.plan_refused(), error)

    def test_volume_that_does_not_list_the_clip(self):
        """Its folder contains the clip, so it can protect it. There is no path to look up."""
        outer = self.root.parent
        self.register("OUTER", outer)
        error = self.plan_refused()
        self.assertEqual((error["volume"], error["folder"]), ("OUTER", str(outer)))
        self.assertIn(
            "To see its recordings there:\n  pyvidsort find --volume OUTER --inc", error["error"]
        )
        self.run_printed(error["error"])

    def test_scan_keeps_the_subfolders(self):
        """Without -r, the printed scan would stop, because clips would leave the list."""
        outer = self.root.parent
        self.terminal("scan", outer, "-r", "--volume", "OUTER")
        text = self.plan_refused()["error"]
        self.assertIn(f"  pyvidsort scan {outer} -r --volume OUTER", text)
        self.assertIn("a.mp4", self.run_printed(text)[0])

    def test_folder_that_a_scan_would_refuse(self):
        """Print no command that fails. The folder is away, or its drive has a new number."""
        for column, value in (("path", str(self.root / "away")), ("device", SHARE)):
            with self.subTest(column):
                with self.db:
                    self.db.execute("DELETE FROM roots WHERE name='INBOX'")
                self.register("INBOX", self.root / "x")
                with self.db:
                    self.db.execute(f"UPDATE roots SET {column}=? WHERE name='INBOX'", (value,))
                error = self.plan_refused()
                self.assertEqual(error["volume"], "INBOX")
                self.assertIn("\nThis folder is not there now, or its drive has", error["error"])
                self.assertNotIn("pyvidsort scan", error["error"])
                self.assertIn("a.mp4", self.run_printed(error["error"])[0])

    def test_folder_that_does_not_answer(self):
        """Do not say that it is not there. Nobody knows this."""
        self.register("OUTER", self.root.parent)
        silent = mounts.Unanswered("no answer within 10 seconds")
        with (
            patch.object(mounts, "table", return_value=None),
            patch.object(mounts.Drives, "ask", side_effect=silent),
            self.assertRaises(Blocked) as caught,
        ):
            session = Session.recovery(self.db, self.home, "Test")
            state = json.loads(catalog.stamp((self.root / "x" / "a.mp4").stat()))
            guards = CleanupGuards(session)
            guards.refresh()
            (root,) = [r for r in guards.other_roots() if r["name"] == "OUTER"]
            with patch.object(guards, "other_roots", return_value=[root]):
                guards.check("x/a.mp4", state, [])
        text = str(caught.exception)
        self.assertIn("\nThis folder cannot be checked now: no answer within 10 seconds. ", text)
        self.assertNotIn("not there", text)
        self.assertNotIn("pyvidsort scan", text)

    def test_name_that_cannot_be_printed(self):
        self.register("in\x1b[2Jbox", self.root / "x")
        error = self.plan_refused()
        self.assertIn(r"Volume 'in\x1b[2Jbox' is the folder ", error["error"])
        self.assertNotIn("pyvidsort", error["error"])
        self.assertTrue(all(map(str.isprintable, error["error"].splitlines())))

    def test_way_of_the_guide_to_end_an_overlap(self):
        self.register("INBOX", self.root / "x")
        self.plan_refused()
        empty = self.home.with_name("empty-inbox")
        empty.mkdir()
        self.terminal("scan", empty, "-r", "--volume", "INBOX", "--confirm-root")
        self.assertEqual([r["path"] for r in self.plan()["recordings"]], ["x/a.mp4"])

    def test_default_work_folder_is_not_repeated(self):
        self.register("INBOX", self.root / "x")
        self.usual = self.home
        words = "plan", "--volume", "Test", "--out", self.home / "no.json", "--json"
        # This runs without the option.
        text = json.loads(self.terminal(*words, code=2, printed=True))["errors"][0]["error"]
        self.assertNotIn("--work-dir", text)
        with patch.dict(os.environ, {"PYVIDSORT_HOME": str(self.home)}):
            self.assertEqual(len(self.run_printed(text)), 2)

    def test_quarantine_and_purge(self):
        self.plan()
        self.register("INBOX", self.root / "x")
        text = self.terminal("quarantine", "--plan", self.file, "--apply", code=2)
        self.assertEqual(text, f"Error: {self.message('INBOX', self.root / 'x', 'a.mp4')}\n")
        with self.db:
            self.db.execute("DELETE FROM roots WHERE name='INBOX'")
        uid = self.quarantine()["x/a.mp4"]
        self.register("INBOX", self.root / "x")
        words = "purge", "--volume", "Test", uid
        text = self.terminal(*words, code=1)
        (blocked,) = self.report(*words, code=1)["blocked"]
        self.assertIn(blocked["error"], text)
        self.assertIn(
            "Volume 'INBOX' can hold or protect it too. Restore it first. Then scan that volume "
            "again and check it there. If you reject it again after that, this protection can be "
            "lost.",
            text,
        )
        self.assertIn(f"\nVolume 'INBOX' is the folder {str(self.root / 'x')!r}.\n", text)
        # Restore first, as the text says. Then its commands show the clip again.
        self.terminal("restore", "--volume", "Test", uid, "--apply")
        self.assertIn("a.mp4", self.run_printed(blocked["error"])[0])

    def test_browser_gets_the_same_text(self):
        self.register("INBOX", self.root / "x")
        self.browse("web", "--volume", "Test", "--workspace", "--allow-cleanup")
        code, answer = self.post("/api/batch", {"action": "list"})
        self.assertEqual(code, 200)
        (row,) = answer["rows"]
        self.assertEqual(row["path"], "x/a.mp4")
        text = self.message("INBOX", self.root / "x", "a.mp4")
        # Its lines have a mark that no file name can hold.
        self.assertEqual(row["blocked"], text.replace("\n", "\0"))
        code, _ = self.post("/api/batch", {"action": "preview", "ids": [row["id"]]})
        self.assertEqual(code, 409)

    def test_guide_quotes_the_texts(self):
        guide = GUIDE.read_text(encoding="utf-8")
        quoted = self.message("INBOX", "/Volumes/CARD/DCIM/INBOX", "A001.MP4")
        quoted = quoted.replace(f" --work-dir {self.home}", "")
        root = {"name": "NAS", "path": "/Volumes/NAS/footage"}
        reason = "Volume 'NAS' can hold or protect this recording too."
        silent = str(no_answer(root, reason, f"no answer within {mounts.LIMIT} seconds"))
        for text in (quoted, silent):
            self.assertTrue(f"Error: {text}\n" in guide, text)
            section = re.search("[Ss]ee '(.+?)' in the cleanup guide", text)[1]
            self.assertTrue(f"\n### {section}\n" in guide, section)


if __name__ == "__main__":
    unittest.main()
