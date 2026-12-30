"""Native macOS release checks. Accept no paths, volumes or external media."""

import errno
import io
import json
import os
import plistlib
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import ExitStack, closing, contextmanager, redirect_stdout
from functools import lru_cache, partial
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, duplicates, purge, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import parser, run
from pyvidsort.purge import Purge, terminal
from pyvidsort.review import Stale

from . import benchmark_readonly, device_reads
from .benchmark_purge import apply, benchmark, generate, marked, measure, reviewed

MIB = 1 << 20


def show(**data):
    print(json.dumps(data), flush=True)


def disk_info(path):
    return plistlib.loads(
        subprocess.check_output(
            ["/usr/sbin/diskutil", "info", "-plist", path], start_new_session=True
        )
    )


@contextmanager
def finish_image_command():
    """Deliver Ctrl-C after the image command and its state updates finish."""
    handler = signal.getsignal(signal.SIGINT)
    if not callable(handler):
        yield
        return
    interrupt = None

    def remember(number, frame):
        nonlocal interrupt
        interrupt = (number, frame)

    signal.signal(signal.SIGINT, remember)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, handler)
    if interrupt:
        handler(*interrupt)


def command(*args):
    if args[0] in ("/usr/bin/hdiutil", "/usr/sbin/diskutil"):
        with finish_image_command():
            subprocess.run(args, check=True, stdout=subprocess.DEVNULL, start_new_session=True)
        return
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)


@lru_cache(maxsize=1)
def supports_diskutil_images():
    """Select a command set before creating anything. Never retry a failed operation with another tool."""
    for verbs, flags in (
        (("create", "blank"), ("--volumeName", "--fs", "ExFAT", "APFS")),
        (("attach",), ("--nobrowse", "--readOnly", "--mountPoint", "--plist", "--noMount")),
    ):
        try:
            help_text = subprocess.check_output(
                ["/usr/sbin/diskutil", "image", *verbs, "--help"],
                start_new_session=True,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if not all(flag in help_text for flag in flags):
            return False
    return True


class Image:
    """Own a single generated image. Never force an unmount or use a caller's device."""

    def __init__(self, base, fs):
        self.fs = fs
        self.path = base / (fs + ".dmg")
        self.mount = base / fs
        self.name = "PV" + secrets.token_hex(4).upper()
        self.uuid = None
        self.attached = False
        self.attach_completed = False

    @property
    def modern(self):
        return supports_diskutil_images()

    def create_command(self, *options):
        # The flush fixtures require a specific partition map or journaled HFS+.
        if self.modern and not options and self.fs in ("APFS", "ExFAT"):
            return (
                "/usr/sbin/diskutil",
                "image",
                "create",
                "blank",
                "--size",
                str(256 * MIB),
                "--fs",
                self.fs,
                "--volumeName",
                self.name,
                self.path,
            )
        return (
            "/usr/bin/hdiutil",
            "create",
            "-size",
            "256m",
            "-fs",
            self.fs,
            "-volname",
            self.name,
            *options,
            self.path,
        )

    def create(self, *options):
        # Formatting can attach the image temporarily. Until the command succeeds,
        # callers must treat the image as possibly attached and preserve its folder.
        args = self.create_command(*options)
        with finish_image_command():
            self.attach_completed = False
            self.attached = True
            command(*args)
            self.attached = False

    def attach_command(self, readonly=False, *, plist=False):
        if self.modern:
            return (
                "/usr/sbin/diskutil",
                "image",
                "attach",
                *(("--plist",) if plist else ()),
                "--nobrowse",
                *(("--readOnly",) if readonly else ()),
                "--mountPoint",
                self.mount,
                self.path,
            )
        return (
            "/usr/bin/hdiutil",
            "attach",
            *(("-plist",) if plist else ()),
            "-nobrowse",
            "-noautoopen",
            "-readonly" if readonly else "-readwrite",
            "-mountpoint",
            self.mount,
            self.path,
        )

    def detach_command(self, device):
        if self.modern:
            return "/usr/sbin/diskutil", "eject", device
        return "/usr/bin/hdiutil", "detach", device

    def check(self, path):
        d = disk_info(path)
        if not (
            d.get("BusProtocol") == "Disk Image"
            and d["VolumeName"] == self.name
            and d["VolumeUUID"]
            and d["FilesystemType"].lower() == self.fs.lower()
            and 0 < d["TotalSize"] <= 256 * MIB
            and self.uuid in (None, d["VolumeUUID"])
        ):
            raise RuntimeError("Unexpected volume. Stopping without touching it.")
        self.uuid = d["VolumeUUID"]
        return d

    def verify(self):
        d = self.check(self.mount)
        if not self.mount.is_mount() or Path(d["MountPoint"]) != self.mount:
            raise RuntimeError("Unexpected mount point.")
        return d

    def attach(self, readonly=False):
        with finish_image_command():
            self.mount.mkdir(exist_ok=True)
            self.attach_completed = False
            self.attached = True
            command(*self.attach_command(readonly))
            self.attach_completed = True
            assert bool(self.verify()["WritableVolume"]) != readonly

    def image_device(self):
        """Find the whole device currently backed by this exact generated image."""
        report = subprocess.check_output(
            ["/usr/bin/hdiutil", "info", "-plist"], start_new_session=True
        )
        expected = os.path.abspath(self.path)
        images = [
            image
            for image in plistlib.loads(report)["images"]
            if os.path.abspath(image["image-path"]) == expected
        ]
        if not images:
            return None
        if len(images) == 1:
            entries = images[0].get("system-entities", [])
            if entries:
                device = entries[0].get("dev-entry", "")
                if re.fullmatch(r"/dev/disk[0-9]+", device):
                    return device
        raise RuntimeError(f"Cannot identify the device attached to {self.path}. See hdiutil info.")

    def detach(self):
        if not self.attached:
            return
        with finish_image_command():
            if self.mount.is_mount():
                self.verify()
            device = self.image_device()
            if device:
                command(*self.detach_command(device))
            elif not self.attach_completed:
                # A failed attach can leave DiskImages working after hdiutil exits.
                raise RuntimeError(f"Cannot confirm detachment of {self.path}. See hdiutil info.")
            if self.mount.is_mount() or self.image_device() is not None:
                raise RuntimeError(f"Image {self.path} is still attached. See hdiutil info.")
            self.attached = False

    @contextmanager
    def offline(self, *, change_mount=False):
        # Unmount the filesystem but retain the virtual device for stable identity.
        device = self.verify()["DeviceNode"]
        try:
            with finish_image_command():
                command("/usr/sbin/diskutil", "unmount", self.mount)
                assert not self.mount.is_mount()
                self.mount.mkdir(exist_ok=True)
            yield
        finally:
            with finish_image_command():
                if not self.mount.is_mount():
                    self.check(device)
                    if change_mount:
                        self.mount = self.mount.with_name(self.fs + "-new")
                    self.mount.mkdir(exist_ok=True)
                    command(
                        "/usr/sbin/diskutil",
                        "mount",
                        "-mountOptions",
                        "nobrowse",
                        "-mountPoint",
                        self.mount,
                        device,
                    )
                    self.verify()


def call(home, *args, volume="Demo"):
    return run(parser().parse_args([*args, "--volume", volume, "--work-dir", str(home)]))


def copy_pair(root, source):
    root.mkdir()
    for name in ("working.mp4", "keeper.mp4"):
        with source.open("rb") as src, (root / name).open("xb") as dst:
            shutil.copyfileobj(src, dst)
    return root / "working.mp4"


def inventory(root, home, source):
    working = copy_pair(root, source)
    protected = root / "protected.mp4"
    shutil.copyfile(source, protected)
    (root / "protected.lock").write_bytes(b"hold")
    # A different file with identical size and matching first and last 32 KiB.
    other = root / "different.mp4"
    shutil.copyfile(source, other)
    with other.open("r+b") as f:
        f.seek(other.stat().st_size // 2)
        pos = f.tell()
        changed = f.read(1)[0] ^ 1
        f.seek(pos)
        f.write(bytes([changed]))

    def state():
        return {
            p.name: (p.stat().st_mtime_ns, p.read_bytes())
            for p in root.iterdir()
            if not p.name.startswith("._")
        }

    before = state()
    for stage in ("cold", "warm", "duplicates"):
        args = (
            ["duplicates", "--prefer", "keeper.mp4"]
            if stage == "duplicates"
            else ["scan", str(root), "--profile", "light"]
        )
        report = measure(root, stage, lambda args=args: call(home, *args))
        assert report["complete"] and not report["errors"]
        show(
            stage=stage,
            catalog=(home / "catalog.sqlite").stat().st_size,
            reused=report.get("reused_probes"),
            cache=report["cache_bytes"],
            reads=report["metrics"]["measured_read_bytes"],
            charged=report["metrics"]["charged_bytes"],
        )
        if stage == "warm":
            assert report["reused_probes"] + report["metrics"]["probes"] == 3  # locked clip skipped
        if stage == "duplicates":
            assert "protected.mp4" in report["excluded"]
            assert [(g["keeper"], g["copies"]) for g in report["groups"]] == [
                ("keeper.mp4", [working.name])
            ]
            show(matches=1, wrong_matches=0, predicted=report["logical_potential_bytes"])
    assert before == state()
    return working


def read_only_profiles(base, image, root):
    """Run the same bounded scan trial without attributing image I/O to the host."""
    assert not image.verify()["WritableVolume"]
    home = base / (image.fs + "-profiles")
    home.mkdir()
    try:
        device_reads.DeviceReads(root)
    except device_reads.Unavailable:
        pass
    else:
        raise AssertionError("Unexpected physical disk attribution for a disk image")
    report = benchmark_readonly.measure(root, home, 4, scans_only=True)
    assert report["selected"] == report["inventory_count"] == 4
    assert report["source_stat_changes"] == 0
    assert "first_jpeg" not in report and "exact" not in report
    for name, stage in report["scans"].items():
        metrics = stage["metrics"]
        assert stage["complete"] and not stage["errors"] and not stage["warnings"]
        assert not metrics["sampled_frames"] and stage["cache_bytes"] == 0
        expected = 0 if name.startswith("inventory") else 3  # the locked master stays excluded
        assert metrics["probes"] + stage["reused"] == expected
        show(
            profile=name,
            probes=metrics["probes"],
            reused=stage["reused"],
            catalog=stage["catalog_bytes"],
            cpu_seconds=metrics["cpu_seconds"],
            wall_seconds=metrics["elapsed_seconds"],
        )
    show(read_only_profiles=image.fs, device_counter="unavailable", source_stat_changes=0)


def named_keeper(base, image, root):
    """Withdraw the read-only keeper image between byte verification and reporting."""
    home = base / (image.fs + "-keeper-work")
    target = base / "local"
    paths = [
        folder / name
        for folder in (target, root)
        for name in (
            "keeper.mp4",
            "working.mp4",
            "protected.mp4",
            "protected.lock",
            "different.mp4",
        )
    ]

    def snapshot():
        return [(p.stat().st_mtime_ns, p.read_bytes()) for p in paths]

    before = snapshot()
    assert call(home, "scan", str(target))["complete"]
    assert call(home, "scan", str(root), volume="Vault")["complete"]

    def compare():
        return call(home, "duplicates", "--exact", "--keeper-volume", "Vault")

    report = measure(root, "read-only keeper", compare)
    assert report["complete"] and len(report["groups"]) == 2
    # Both deliberately altered files contain the same change on the two roots.
    assert report["logical_potential_bytes"] == 3 * (target / "keeper.mp4").stat().st_size
    assert all(g["keeper_volume"] == "Vault" for g in report["groups"])
    assert sorted(g["copies"] for g in report["groups"]) == [
        ["different.mp4"],
        ["keeper.mp4", "working.mp4"],
    ]
    assert (
        "protected.mp4" in report["excluded"]
        and "protected.mp4" in report["keeper_excluded"]["Vault"]
    )
    original = duplicates.report_group
    with ExitStack() as unplugged:

        def withdraw(*args, **kwargs):
            group = original(*args, **kwargs)
            if image.mount.is_mount():
                unplugged.enter_context(image.offline())
            return group

        with patch.object(duplicates, "report_group", withdraw):
            interrupted = compare()
        assert not interrupted["complete"] and not interrupted["groups"]
        assert interrupted["logical_potential_bytes"] == 0
        try:
            compare()
        except ValueError as exc:
            assert "offline" in str(exc)
        else:
            raise AssertionError("Unexpected report with an offline keeper")
    fresh = compare()
    assert fresh["complete"] and fresh["groups"] == report["groups"]
    assert snapshot() == before
    show(
        keeper=image.fs,
        interrupted_bytes=0,
        reconnect="verified",
        untouched=len(paths),
        logical=report["logical_potential_bytes"],
        metrics=report["metrics"],
    )


def must_block(action):
    try:
        action()
    except Stale as error:
        show(refused=str(error))
    else:
        raise AssertionError("Unexpected approval")


@contextmanager
def scarce_space(image):
    image.verify()
    # Fixed upper bound even if free-space readings change. Only the image gets ballast.
    ballast = image.mount / "ballast.bin"
    chunk = os.urandom(MIB)
    stream = ballast.open("xb", buffering=0)
    try:
        with stream as f:
            for _ in range(256):
                if shutil.disk_usage(image.mount).free < 12 * MIB:
                    break
                f.write(chunk)
            os.fsync(f.fileno())
        free = shutil.disk_usage(image.mount).free
        assert free < quarantine.RESERVE
        yield free
    finally:
        image.verify()
        ballast.unlink()


def full_disk(image, file, home):
    session, service = reviewed(file, home, trim=True)
    plan = service.preview()
    with scarce_space(image) as free:
        blocked = measure(image.mount, "low space", service.preview)
        assert not blocked["files"] and blocked["blocked"]
        show(available=free, reason=blocked["blocked"][0]["reason"])
        if plan["files"]:
            must_block(lambda: apply(service, plan["files"][0]))
        assert not (session.directory / quarantine.VAULT).exists()
        assert not service.journal.records()
    if plan["files"]:
        # Model running out of space mid-encode, after a successful preflight.
        def no_space(src, dest, *args):
            dest.write(b"partial output")
            raise OSError(errno.ENOSPC, "simulated full disk")

        current = service.preview()["files"][0]
        with patch.object(quarantine, "render", no_space):
            try:
                apply(service, current)
            except OSError as error:
                assert error.errno == errno.ENOSPC
            else:
                raise AssertionError("Expected ENOSPC")
        assert file.is_file() and not list((file.parent / quarantine.VAULT).rglob("edit.mp4"))
        assert not service.journal.records()
        show(simulated_enospc="partial edit removed, original in place")

        # Fill only the generated image, immediately after the actual journal commit.
        original = file.read_bytes()
        stamp = catalog.stamp(file.stat())
        save = service.journal.save
        fresh = service.preview()["files"][0]
        with ExitStack() as stack:

            def late_space_loss(record, state):
                save(record, state)
                if state == "prepared":
                    free = stack.enter_context(scarce_space(image))
                    show(after_intent_free_bytes=free)

            with patch.object(service.journal, "save", late_space_loss):
                measure(
                    image.mount,
                    "late space loss including ballast",
                    lambda: must_block(lambda: apply(service, fresh)),
                )
            record = service.journal.records()[0]
            assert record["state"] == "prepared" and record["id"] == fresh["id"]
            assert catalog.stamp(file.stat()) == stamp and file.read_bytes() == original
            assert not (file.parent / fresh["output"]).exists()
        recovery = Cleanup(call(home, "web", "--restore-only"), restore_only=True)
        item = recovery.preview()["history"][0]
        result = measure(
            image.mount,
            "reconcile late space loss",
            lambda: recovery.commit({"ticket": item["ticket"], "confirm": "RESTORE"}),
        )
        assert result["state"] == "restored" and file.read_bytes() == original
        assert catalog.stamp(file.stat()) == stamp
        show(late_space="original in place", published_edits=0)


def interruptions(image, file, home, original):
    session, service = reviewed(file, home)
    preview = measure(image.mount, "preflight", service.preview)
    if not preview["files"]:
        assert image.fs == "ExFAT"
        assert "exclusive rename" in preview["blocked"][0]["reason"]
        show(blocked=preview["blocked"][0]["reason"], reclaimed=0)
        assert not (file.parent / quarantine.VAULT).exists()
        assert not service.journal.records()
        with image.offline():
            must_block(session.check_volume)
            file.parent.mkdir()
            try:
                assert file.parent.stat().st_dev != session.root["device"]
                must_block(session.check_volume)
            finally:
                file.parent.rmdir()
        assert file.read_bytes() == original
        return
    plan = preview["files"][0]
    with image.offline():
        must_block(lambda: apply(service, plan))
    must_block(lambda: apply(service, plan))
    assert file.read_bytes() == original
    move = quarantine.move

    def interrupt(*args):
        move(*args)
        raise InterruptedError("after exclusive move")

    for phase in ("apply", "purge"):
        session, service, plan = marked(file, home)
        if phase == "apply":
            with patch.object(quarantine, "move", interrupt):
                try:
                    apply(service, plan)
                except InterruptedError:
                    pass
                else:
                    raise AssertionError("Missing interruption")
        else:
            apply(service, plan)
            purge = Purge(session)
            batch = purge.preview({"ids": [plan["id"]], "goal_bytes": 0})
            with patch.object(quarantine, "move", interrupt):
                result = purge.commit(
                    {"ticket": batch["ticket"], "confirm": batch["phrase"], "acknowledgments": []}
                )
            assert result["errors"] and not result["removed"]
        assert not file.exists()
        with image.offline():
            must_block(session.check_volume)
        fresh = Cleanup(call(home, "web", "--restore-only"), restore_only=True)
        entry = fresh.preview()["history"][0]
        assert entry["state"] == ("prepared" if phase == "apply" else "purging")
        if phase == "purge":
            # A different take arrives after preview at the expected restore name.
            record = fresh.journal.records()[0]
            staged = session.directory / record["archive"] / record["purge"]["staged"]
            assert staged.read_bytes() == original
            with file.open("xb") as conflict:
                conflict.write(b"new arrival")
            body = {"ticket": entry["ticket"], "confirm": "RESTORE"}
            must_block(partial(fresh.commit, body))
            assert fresh.journal.records()[0] == record and staged.read_bytes() == original
            assert file.read_bytes() == b"new arrival"
            assert (file.parent / "keeper.mp4").read_bytes() == original
            file.unlink()
            must_block(partial(fresh.commit, body))
            entry = fresh.preview()["history"][0]
            show(collision="refused", staged="unchanged", recovery="new ticket")
        measure(
            image.mount,
            "recover " + phase,
            lambda fresh=fresh, entry=entry: fresh.commit(
                {"ticket": entry["ticket"], "confirm": "RESTORE"}
            ),
        )
        assert file.read_bytes() == original


def rehearse_upgrade(home):
    """Reproduce a version 2 catalog while the generated original is in quarantine."""
    with closing(sqlite3.connect(home / "catalog.sqlite")) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        roster = db.execute("SELECT * FROM clips ORDER BY path").fetchall()
        assert roster and db.execute("SELECT refresh FROM roots").fetchall() == [(0,)]
        db.executescript("""
            BEGIN;
            CREATE TABLE previous_roots (
                name TEXT PRIMARY KEY, path TEXT NOT NULL, device INTEGER NOT NULL,
                inode TEXT NOT NULL, generation INTEGER NOT NULL, complete INTEGER NOT NULL
            );
            INSERT INTO previous_roots SELECT name,path,device,inode,generation,complete FROM roots;
            DROP TABLE roots;
            ALTER TABLE previous_roots RENAME TO roots;
            PRAGMA user_version=2;
            COMMIT;
        """)
    with closing(catalog.connect(home)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert [tuple(r) for r in db.execute("SELECT * FROM clips ORDER BY path")] == roster
    show(catalog_upgrade="2 to 3", roster="preserved")


def simulated(action):
    def answer(prompt):
        return (
            prompt.split("type " if "type " in prompt else "Type ")[1]
            .split(" > ")[0]
            .split(" to confirm")[0]
        )

    stream = io.StringIO()
    with (
        redirect_stdout(stream),
        patch.object(stream, "isatty", return_value=True),
        patch("sys.stdin.isatty", return_value=True),
        patch("builtins.input", side_effect=answer),
    ):
        return action()


def cli_rehearsal(base, source, image=None):
    """Use the CLI services with simulated terminal answers on this generated pair only."""
    if image:
        image.verify()
    label = image.fs if image else "folder"
    root = (image.mount if image else base) / "cli"
    home = base / (label + "-cli-work")
    file = copy_pair(root, source)
    original = source.read_bytes()

    def invoke(*argv):
        return run(parser().parse_args([*map(str, argv), "--work-dir", str(home)]))

    def prepare(n):
        call(home, "scan", str(root), "--profile", "light")
        copies = call(home, "duplicates", "--exact", "--prefer", "keeper.mp4")
        assert copies["groups"][0]["copies"] == [file.name]
        uid = next(i["id"] for i in call(home, "find")["items"] if i["path"] == file.name)
        invoke("decide", uid, "--reject", "--reason", "generated duplicate")
        path = home / f"review-{n}.json"
        plan = call(home, "plan", "--out", str(path), "--goal", "10MiB")
        assert plan["recordings"][0]["survivor"]["path"] == "keeper.mp4"
        assert invoke("plan", "show", path)["revision"] == plan["revision"]
        return path, plan

    if label == "ExFAT":
        measure(root, "cli exFAT refusal", lambda: must_block(lambda: prepare(1)))
        assert not (root / quarantine.VAULT).exists()
        assert file.read_bytes() == (root / "keeper.mp4").read_bytes() == original
        return

    for n in (1, 2, 3):
        path, plan = measure(root, f"cli plan {n}", lambda n=n: prepare(n))
        run_id = plan["recordings"][0]["id"]

        def quarantine_copy(path=path, plan=plan):
            approved = simulated(lambda: invoke("quarantine", "--plan", path, "--approve"))
            assert approved["approved_revision"] == plan["revision"]
            return invoke(
                "quarantine", "--plan", path, "--apply", "--approved-revision", plan["revision"]
            )

        result = measure(root, f"cli quarantine {n}", quarantine_copy)
        assert result["immediate_bytes"] == 0 and not result["errors"] and not file.exists()
        if n == 2:
            args = parser().parse_args(
                ["purge", run_id, "--volume", "Demo", "--apply", "--work-dir", str(home)]
            )
            vault = root / quarantine.VAULT / run_id
            hold = vault / "review.keep"
            check = purge.check_holds

            def late_hold(session, record, prior, db, check=check, hold=hold):
                paths = check(session, record, prior, db)
                if record["state"] == "purging":
                    hold.touch(exist_ok=False)
                return paths

            with patch.object(purge, "check_holds", late_hold):
                status = measure(
                    root,
                    "cli late hold",
                    lambda args=args: simulated(lambda: terminal(run(args), args)),
                )
            assert status == 1 and hold.exists() and not file.exists()
            (staged,) = vault.glob(".purge-*")
            assert staged.read_bytes() == original
            recovered = measure(
                root,
                "cli recover late hold",
                lambda run_id=run_id: simulated(lambda: call(home, "restore", run_id, "--apply")),
            )
            assert recovered["applied"] and not recovered["errors"]
            assert file.read_bytes() == original and hold.exists() and not staged.exists()
        elif n == 1:
            rehearse_upgrade(home)
            if image:
                with image.offline():
                    must_block(lambda run_id=run_id: call(home, "restore", run_id))
            undo = measure(
                root,
                "cli restore",
                lambda run_id=run_id: simulated(lambda: call(home, "restore", run_id, "--apply")),
            )
            assert undo["applied"] and not undo["errors"] and file.read_bytes() == original
        else:
            args = parser().parse_args(
                ["purge", run_id, "--volume", "Demo", "--apply", "--work-dir", str(home)]
            )

            def remove(args=args):
                return simulated(lambda: terminal(run(args), args))

            assert measure(root, "cli purge", remove) == 0
            assert not (root / plan["recordings"][0]["archive"]).exists()
            show(
                cli_volume=label,
                cli_projected=plan["projected_bytes"],
                restore="verified",
                purge="verified",
            )
        assert (root / "keeper.mp4").read_bytes() == original


def paired_rehearsal(base, image, source):
    """Disconnect between a generated master and its LRF, then remount elsewhere."""
    image.verify()
    root = image.mount / "paired"
    working = copy_pair(root, source)
    command(
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-n",
        "-threads",
        "1",
        "-i",
        source,
        "-an",
        "-vf",
        "scale=320:-2",
        "-threads",
        "1",
        "-c:v",
        "libx264",
        "-f",
        "mp4",
        root / "keeper.LRF",
    )
    preview = (root / "keeper.LRF").read_bytes()
    working.with_suffix(".LRF").write_bytes(preview)
    original = source.read_bytes()
    home = base / "paired-work"

    def prepare(home, folder):
        scan = call(home, "scan", str(folder), "--profile", "light")
        assert scan["lrf"]["paired"] == 2
        uid = next(i["id"] for i in call(home, "find")["items"] if i["path"] == working.name)
        run(parser().parse_args(["decide", uid, "--reject", "--work-dir", str(home)]))
        return call(home, "plan", "--out", str(home / "pair.json"), "--with-lrf")

    def apply_pair(home):
        args = parser().parse_args(
            ["quarantine", "--plan", str(home / "pair.json"), "--apply", "--work-dir", str(home)]
        )
        return simulated(lambda: run(args))

    plan = prepare(home, root)
    real = quarantine.move

    def stop(*args):
        real(*args)
        raise OSError("Injected interruption after moving the master")

    with patch.object(quarantine, "move", stop):
        partial = measure(root, "pair interrupted", lambda: apply_pair(home))
        assert partial["errors"] and not working.exists()
        assert working.with_suffix(".LRF").read_bytes() == preview
    with image.offline(change_mount=True):
        must_block(lambda: call(home, "restore", "--batch", plan["revision"]))
    new_root = image.mount / "paired"
    assert new_root != root and not root.exists()
    must_block(lambda: call(home, "restore", "--batch", plan["revision"]))
    args = ["restore", "--batch", plan["revision"], "--at-root", str(new_root)]
    inspection = call(home, *args, "--preview")
    assert len(inspection["entries"]) == 2
    assert {r["state"] for r in inspection["entries"]} == {"prepared"}
    restored = measure(
        new_root,
        "pair restore changed mount",
        lambda: simulated(lambda: call(home, *args, "--apply")),
    )
    assert restored["applied"] and not restored["errors"]
    for stem in ("working", "keeper"):
        assert (new_root / (stem + ".mp4")).read_bytes() == original
        assert (new_root / (stem + ".LRF")).read_bytes() == preview

    fresh = base / "paired-recheck"
    current = prepare(fresh, new_root)
    before = shutil.disk_usage(new_root).free
    moved = measure(new_root, "pair quarantine", lambda: apply_pair(fresh))
    assert moved["immediate_bytes"] == 0 and not moved["errors"]
    assert [m["path"] for m in moved["entries"]] == ["working.mp4", "working.LRF"]
    entry = current["recordings"][0]
    pair = entry["paired_lrf"]
    for row, label in ((entry, "master"), (pair, "LRF")):
        args = parser().parse_args(
            ["purge", row["id"], "--volume", "Demo", "--apply", "--work-dir", str(fresh)]
        )

        def remove(args=args):
            return simulated(lambda: terminal(run(args), args))

        assert measure(new_root, "pair purge " + label, remove) == 0
        assert not (new_root / row["archive"]).exists()
        if label == "master":
            assert (new_root / pair["archive"]).read_bytes() == preview
        assert (new_root / "keeper.mp4").read_bytes() == original
        assert (new_root / "keeper.LRF").read_bytes() == preview
    show(
        pair_projected=current["projected_bytes"],
        preview_bytes=len(preview),
        pair_net=shutil.disk_usage(new_root).free - before,
        remounted="verified",
    )


def main():
    if sys.platform != "darwin" or not __debug__ or len(sys.argv) != 1:
        raise SystemExit("Run without arguments on macOS with assertions enabled.")
    base = Path(tempfile.mkdtemp(prefix="pyvidsort-macos-", dir="/private/tmp"))
    source = base / "fixture.mp4"
    generate(source)
    show(volume="local")
    inventory(base / "local", base / "local-scan", source)
    local = base / "local-flow"
    local.mkdir()
    benchmark(local, base / "local-journal")
    cli_rehearsal(base, source)
    for fs in ("ExFAT", "APFS"):
        show(volume=fs)
        image = Image(base, fs)
        image.create()
        try:
            image.attach()
            root = image.mount / "clips"
            home = base / (fs + "-work")
            file = inventory(root, home, source)
            original = source.read_bytes()
            protected = (root / "protected.mp4").read_bytes()
            full_disk(image, file, home)
            interruptions(image, file, base / (fs + "-restart"), original)
            if fs == "APFS":
                flow = image.mount / "flow"
                flow.mkdir()
                benchmark(flow, base / "image-flow")
            cli_rehearsal(base, source, image)
            assert (root / "protected.mp4").read_bytes() == protected == original
            assert (root / "keeper.mp4").read_bytes() == file.read_bytes() == original
            if fs == "APFS":
                paired_rehearsal(base, image, source)
                root = image.mount / "clips"
                file = root / file.name
                assert (root / "protected.mp4").read_bytes() == protected == original
            image.detach()
            image.attach(readonly=True)
            _, service = reviewed(file, base / (fs + "-readonly"))
            plan = service.preview()
            assert not plan["files"] and "read-only" in plan["blocked"][0]["reason"]
            assert file.read_bytes() == original
            show(read_only="blocked", protected="unchanged", survivor="verified")
            read_only_profiles(base, image, root)
            named_keeper(base, image, root)
        finally:
            if image.attached:
                image.detach()
    # Only remove the generated directory after every image has been detached.
    shutil.rmtree(base)


if __name__ == "__main__":
    main()
