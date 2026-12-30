"""Check or prepare a disposable macOS USB trial without opening an existing catalog or trial."""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import purge, quarantine
from pyvidsort.cli import parser
from pyvidsort.resources import media_job

from . import device_reads
from .benchmark_purge import apply, reviewed
from .fixtures import generate


class Boundary(Exception):
    """Stop at a specific point in the generated operation, leaving it recoverable."""


@contextmanager
def check_drive(drive):
    """Pin a physical USB mount with the same exclusive moves as cleanup."""
    try:
        resolved = drive.resolve(strict=True)
    except RuntimeError as exc:
        # Older pathlib versions report a symlink loop as RuntimeError.
        if not str(exc).startswith("Symlink loop from "):
            raise
        raise ValueError("Use the direct absolute mount path. Found a symlink loop.") from exc
    if resolved != drive:
        raise ValueError("Use the direct absolute mount path, without symlinks.")
    fd = os.open(drive, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        try:
            _, connection, _ = device_reads.mac_reader(drive, info.st_dev)
        except (device_reads.Unavailable, KeyError, IndexError) as exc:
            raise ValueError("Cannot verify a physical USB drive.") from exc
        if connection != "usb" or not drive.is_mount() or drive.parent != Path("/Volumes"):
            raise ValueError("Choose the mount point of a disposable physical USB drive.")
        if not os.path.samestat(info, drive.lstat()):
            raise ValueError("The mount changed.")
        quarantine.require_moves(fd)
        yield info
    finally:
        os.close(fd)


def interrupt(session, operation, original, case):
    """Keep normal interactive verification. Intercept only this generated removal."""
    save = quarantine.Journal.save

    def stop_before_completion(journal, record, state):
        if record["id"] == operation and state == "purged":
            raise Boundary
        save(journal, record, state)

    def unlink(name, *, dir_fd):
        current = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        if not name.startswith(".purge-") or not os.path.samestat(original, current):
            raise ValueError("Refusing to remove anything except the generated copy.")
        if case == "trash":
            raise Boundary
        os.unlink(name, dir_fd=dir_fd)

    args = parser().parse_args(
        ["purge", operation, "--volume", "Demo", "--work-dir", str(session.home), "--apply"]
    )
    # Replace the module reference locally. Other code still uses the real os.unlink.
    private_os = SimpleNamespace(**vars(os))
    private_os.unlink = unlink
    try:
        with (
            patch.object(purge, "os", private_os),
            patch.object(quarantine.Journal, "save", stop_before_completion),
        ):
            purge.terminal(session, args)
    except Boundary:
        return
    raise ValueError("The trial did not reach its stop point. Inspect the quarantine history.")


def make_pair(root, source, identity):
    """Create the trial relative to the checked mount. Never follow a replaced name."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    drive = os.open(root.parent, flags)
    try:
        if not os.path.samestat(identity, os.fstat(drive)):
            raise ValueError("The selected drive changed before preparation.")
        os.mkdir(root.name, mode=0o700, dir_fd=drive)
        folder = os.open(root.name, flags, dir_fd=drive)
    finally:
        os.close(drive)
    try:
        for name in ("working.mp4", "keeper.mp4"):
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
            with os.fdopen(fd, "wb") as out, source.open("rb") as generated:
                shutil.copyfileobj(generated, out)
                out.flush()
                if name == "working.mp4":
                    original = os.fstat(fd)
        return os.fstat(folder), original
    finally:
        os.close(folder)


def prepare(root, local, case, identity):
    if case not in ("missing", "trash"):
        raise ValueError("Unknown trial.")
    sample = local / "sample"
    with media_job(wait=4):
        generate(sample)
        source = sample / "a/001.mp4"
        folder, original = make_pair(root, source, identity)
    target = root / "working.mp4"
    keeper = root / "keeper.mp4"

    def verify_copy():
        if not os.path.samestat(folder, root.lstat()) or not os.path.samestat(
            original, target.lstat()
        ):
            raise ValueError("The generated trial folder or copy changed.")

    verify_copy()
    session, cleanup = reviewed(target, local / "work", duration=2)
    (plan,) = cleanup.preview()["files"]
    verify_copy()
    if plan["path"] != target.name:
        raise ValueError("Unexpected quarantine target.")
    apply(cleanup, plan)
    operation = plan["id"]
    print("Operation", operation, flush=True)
    interrupt(session, operation, original, case)
    session.check_volume()
    (record,) = cleanup.journal.records()
    if record["state"] != "purging" or record["id"] != operation:
        raise ValueError("Unexpected journal state.")
    staged = root / record["archive"] / record["purge"]["staged"]
    if keeper.read_bytes() != source.read_bytes() or staged.exists() != (case == "trash"):
        raise ValueError("The survivor or staged file does not match the trial.")
    if case == "trash" and not os.path.samestat(original, staged.lstat()):
        raise ValueError("The staged file changed.")
    return session, record


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("drive", type=Path, help="mount point of a disposable USB drive")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check",
        action="store_true",
        help="verify the physical USB mount and exclusive rename capability without writing",
    )
    mode.add_argument(
        "--prepare",
        choices=("missing", "trash"),
        help="remove one generated copy or leave it staged for Finder",
    )
    args = cli.parse_args()
    if sys.platform != "darwin":
        cli.error("Use macOS for USB preflight and preparation.")
    if args.prepare and (not __debug__ or not sys.stdin.isatty() or not sys.stdout.isatty()):
        cli.error("Use an interactive macOS terminal with assertions enabled.")
    try:
        with check_drive(args.drive) as identity:
            if args.check:
                print("USB preflight passed. macOS reports exclusive rename support.")
                return
            local = Path(tempfile.mkdtemp(prefix="pyvidsort-trial-", dir="/private/tmp"))
            root = args.drive / local.name
            print("Private trial folder", repr(str(root)))
            print("Local work folder", repr(str(local / "work")), flush=True)
            if local.stat().st_dev == identity.st_dev:
                raise ValueError("The journal must stay on the Mac.")
            session, record = prepare(root, local, args.prepare, identity)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        cli.exit(1, f"Stopped. {exc}\n")
    words = [record["id"], "--volume", "Demo", "--work-dir", str(session.home)]
    if args.prepare == "trash":
        staged = root / record["archive"] / record["purge"]["staged"]
        print("In Finder, press Command-Shift-Period if needed to show hidden files.")
        print(f"Match the exact filename {staged.name!r} and move only that file to Finder Trash.")
        print("Leave recovery.json in place. Stop if Finder prompts for permanent deletion.")
        print("Do not empty the Trash.")
        print(repr(str(staged)))
    else:
        print("Eject normally, then reconnect at the same identity before previewing.")
    print(shlex.join(["pyvidsort", "purge", *words, "--close-missing", "--preview"]))
    if args.prepare == "trash":
        print("After refusal, put the file back and preview recovery.")
        print(shlex.join(["pyvidsort", "restore", *words, "--preview"]))


if __name__ == "__main__":
    main()
