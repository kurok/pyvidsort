"""Check what pyvidsort does when a drive returns with another device number.

This needs macOS. It creates its own clips and two disk images in a new folder. It detaches the
images and deletes the folder at the end, also after Ctrl-C. If macOS does not release an image,
it says what to do. It accepts no folder, drive or image.
"""

import argparse
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import redirect_stdout, suppress
from pathlib import Path

from pyvidsort import catalog
from pyvidsort.cli import parser, run

from .benchmark_macos import Image, copy_pair, simulated
from .fixtures import generate

ROOT = Path(__file__).resolve().parents[1]
TEMP = "/private/tmp"
CHILD = "from tools.check_device_number import child; child()"
SECONDS = 60  # for one disk image command
COMMAND_SECONDS = 60  # for one pyvidsort command
SETTLE = 5  # seconds for the helper of macOS to finish after a disk image command was cut off
PAUSES = (0, 0.2, 1, 2, 4)  # seconds before each attempt to detach
PASSED, FAILED, UNSUPPORTED, NOT_POSSIBLE, STOPPED = 0, 1, 2, 3, 130


class Failed(Exception):
    """pyvidsort did something else than expected."""


class Refused(Exception):
    """pyvidsort refused a command. The text is its message."""


class SameNumber(Exception):
    """The image returned with its old device number."""


class Stopped(Exception):
    """Someone pressed Ctrl-C."""


class Stop:
    """Remember Ctrl-C until a check step can stop safely."""

    def __init__(self):
        self.seen = False

    def install(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, self)

    def __call__(self, number, frame):
        self.seen = True

    def check(self):
        if self.seen:
            raise Stopped


def image_command(*command):
    # A separate session keeps Ctrl-C in the terminal from reaching the command.
    program, action, *args = command
    label = f"{Path(program).name} {action}"
    if action == "image":
        label += f" {args[0]}"
    try:
        done = subprocess.run(
            list(map(str, command)),
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            start_new_session=True,
            timeout=SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{label} did not end in {SECONDS} seconds") from error
    if done.returncode:
        reason = done.stderr.decode(errors="replace").strip().rpartition("\n")[2]
        raise RuntimeError(f"{label} failed with status {done.returncode}: {reason}")
    return done.stdout


class Drive(Image):
    """One generated image. Detach only the device that hdiutil reports for this file."""

    def __init__(self, base, name, stop):
        super().__init__(base, "APFS")
        self.path = base / (name + ".dmg")
        self.mount = base / name
        self.stop = stop
        self.device = None
        self.cut_off = False

    def change(self, *command):
        """Create or attach the image. A command that fails can leave it attached."""
        self.stop.check()
        self.cut_off = True
        report = image_command(*command)
        self.cut_off = False
        return report

    def create(self):
        self.change(*self.create_command())

    def attach(self):
        self.mount.mkdir(exist_ok=True)
        command = self.attach_command(plist=True)
        report = self.change(*command)
        mounted = [
            entry.get("dev-entry")
            for entry in plistlib.loads(report)["system-entities"]
            if entry.get("mount-point") == str(self.mount)
        ]
        if len(mounted) == 1 and isinstance(mounted[0], str):
            device = mounted[0]
            if self.modern and device.startswith("disk"):
                device = f"/dev/{device}"
            if re.fullmatch(r"/dev/disk[0-9]+(?:s[0-9]+)*", device):
                self.device = device
        if not self.device:
            raise RuntimeError(f"{Path(command[0]).name} reported no device for the mount point.")
        self.verify()

    def identity(self):
        """Return the device and folder number, as pyvidsort reads them."""
        return catalog.identity(self.mount)

    def devices(self):
        """List the devices of this image file, or nothing if hdiutil does not list the file."""
        images = plistlib.loads(image_command("/usr/bin/hdiutil", "info", "-plist"))["images"]
        matches = [image for image in images if image["image-path"] == str(self.path)]
        if not matches:
            return []
        if len(matches) != 1:
            raise RuntimeError("hdiutil lists multiple attachments of the image")
        (image,) = matches
        devices = [entry.get("dev-entry") for entry in image.get("system-entities", ())]
        # macOS can list an image without its devices while it attaches or detaches.
        if not devices or any(
            not isinstance(device, str) or not re.fullmatch(r"/dev/disk[0-9]+(?:s[0-9]+)*", device)
            for device in devices
        ):
            raise RuntimeError("hdiutil lists the image without its devices")
        if self.modern and not re.fullmatch(r"/dev/disk[0-9]+", devices[0]):
            raise RuntimeError("hdiutil does not list the whole disk first for the image")
        return devices

    def detach(self):
        """Never use force. Return only when macOS no longer lists the image."""
        if self.cut_off:
            time.sleep(SETTLE)
        end = time.monotonic() + SECONDS
        for pause in PAUSES:
            time.sleep(pause)
            try:
                devices = self.devices()
                if devices:
                    self.device = self.device or devices[0]
                    if self.device not in devices:
                        raise RuntimeError("somebody else attached the image again")
                    device = devices[0] if self.modern else self.device
                    image_command(*self.detach_command(device))
                    devices = self.devices()
                if not devices and not self.mount.is_mount():
                    self.device = None
                    return
                problem = RuntimeError("the image is still attached")
            except RuntimeError as error:
                problem = error
            if time.monotonic() > end:
                break
        raise problem

    def advice(self):
        """Tell a person what to do after detach() failed. Ask macOS again for the device."""
        command = "diskutil eject" if self.modern else "hdiutil detach"
        try:
            (device, *_) = self.devices()
        except Exception:  # noqa: BLE001 - without an answer, the person must look
            return (
                f"It is not clear whether {self.path} is attached. Run hdiutil info. If it lists "
                f"exactly this path once and its first device is a whole disk (e.g. /dev/disk4), "
                f"run {command} with that device."
            )
        return f"{self.path} is still attached. Run: {command} {device}"


def clean_up(base, drives):
    """Detach the images and delete the folder. Return a sentence for everything that is left."""
    left = []
    for drive in drives:
        try:
            drive.detach()
        except Exception as error:  # noqa: BLE001 - the other image must still be detached
            left.append(f"Could not detach an image: {error}.\n{drive.advice()}")
    if left:
        left.append(f"Then delete the folder {base}. It was kept, because an image can use it.")
        return left
    try:
        shutil.rmtree(base)
    except OSError as error:
        return [f"The images are detached. Delete the folder {base} yourself: {error}."]
    return []


def answer(args, confirm):
    """Run one pyvidsort command and describe the result. Confirm its question if asked to."""
    options = parser().parse_args(args)
    try:
        report = simulated(lambda: run(options)) if confirm else run(options)
    except ValueError as error:
        return {"refused": str(error)}
    return {"report": report}


def child():
    output = sys.stdout
    with redirect_stdout(sys.stderr):
        result = answer(**json.loads(sys.argv[1]))
    json.dump(result, output)


def valid_report(command, report):
    """Validate the parts of each command's report that the check reads."""
    if not isinstance(report, dict):
        return False
    if command == "scan":
        return isinstance(report.get("complete"), bool) and isinstance(report.get("errors"), list)
    if command == "restore":
        if not isinstance(report.get("applied"), bool) or not isinstance(
            report.get("errors"), list
        ):
            return False
        # The check only reads entries after a successful restore.
        if not report["applied"] or report["errors"]:
            return True
    field = {"find": "items", "plan": "recordings", "restore": "entries"}.get(command)
    if field is None:
        return True
    rows = report.get(field)
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    (row,) = rows
    if command == "restore":
        return isinstance(row.get("device_changed", False), bool)
    return isinstance(row.get("id"), str) and (
        command != "plan" or isinstance(row.get("path"), str)
    )


def ask(args, confirm, stop):
    """Run one command in its own process. The files that it has open on an image end with it."""
    command = [sys.executable, *["-B"] * sys.dont_write_bytecode, "-c", CHILD]
    with subprocess.Popen(
        [*command, json.dumps({"args": args, "confirm": confirm})],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        end = time.monotonic() + COMMAND_SECONDS
        try:
            while True:
                stop.check()
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise Failed(
                        f"pyvidsort {args[0]} did not finish within {COMMAND_SECONDS:g} seconds. "
                        "Run the check again."
                    )
                try:
                    output, errors = process.communicate(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            # A probe can also hold the image open. The with statement reaps the command.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            raise
    if process.returncode:
        raise Failed(f"pyvidsort {args[0]} ended early:\n{errors.decode(errors='replace')}")
    invalid = f"pyvidsort {args[0]} returned an invalid response. Run the check again."
    try:
        result = json.loads(output)
    except (ValueError, RecursionError) as error:
        raise Failed(invalid) from error
    if (
        not isinstance(result, dict)
        or len(result) != 1
        or not (
            valid_report(args[0], result.get("report")) or isinstance(result.get("refused"), str)
        )
    ):
        raise Failed(invalid)
    return result


def expect(condition, message):
    if not condition:
        raise Failed(message)


def refused(action, reason):
    """Only the expected reason counts. Any other error is not the refusal that we check."""
    try:
        action()
    except Refused as error:
        if reason not in str(error):
            raise Failed(f"Expected a refusal with {reason!r}, but got: {error}") from error
    else:
        raise Failed(f"Expected a refusal with {reason!r}, but pyvidsort accepted the command.")


def contents(root):
    """Read the generated clips, without the recovery folders and the files of macOS."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for folder in ("clips", "nested")
        for path in (root / folder).glob("*.mp4")
    }


def check(home, sample, first, second, stop):
    """Run the five steps. Every command uses the private work folder."""
    root = first.mount

    def pyvidsort(*args, volume="Drive", confirm=False):
        stop.check()
        named = ("--volume", volume) if volume else ()
        result = ask([*map(str, (*args, *named, "--work-dir", home))], confirm, stop)
        if "refused" in result:
            raise Refused(result["refused"])
        return result["report"]

    def scan(folder, *options, volume="Drive"):
        report = pyvidsort("scan", folder, "-r", *options, volume=volume)
        expect(report["complete"] and not report["errors"], f"The scan of {volume} is incomplete.")

    def plan(path, name):
        """Reject one clip of the volume Drive and write a plan for it."""
        (clip,) = pyvidsort("find", "--path", path)["items"]
        pyvidsort("decide", clip["id"], "--reject", "--reason", "generated copy", volume=None)
        out = home / name
        (recording,) = pyvidsort("plan", "--clip", path, "--out", out)["recordings"]
        expect(recording["path"] == path, "The plan contains another clip.")
        return out, recording["id"]

    first.create()
    second.create()
    first.attach()
    copy_pair(root / "clips", sample / "a" / "001.mp4")
    copy_pair(root / "nested", sample / "different.mp4")
    original = contents(root)
    expect(len(original) == 4, "The generated clips are incomplete.")

    scan(root)
    file, moved = plan("clips/working.mp4", "first.json")
    pyvidsort("quarantine", "--plan", file, "--apply", volume=None, confirm=True)
    remaining = contents(root)
    expect(
        remaining == {k: v for k, v in original.items() if k != "clips/working.mp4"},
        "The quarantine did not move exactly one clip.",
    )
    scan(root / "nested", volume="Nested")
    print("1. One copy is in quarantine. A subfolder is scanned as a second volume.", flush=True)

    before = first.identity()
    first.detach()
    second.attach()
    first.attach()
    after = first.identity()
    expect(after[1] == before[1], "The folder number of the drive changed.")
    if after[0] == before[0]:
        raise SameNumber(before[0])
    print(f"2. The device number changed from {before[0]} to {after[0]}.", flush=True)

    refused(lambda: scan(root), "changed location or identity")
    refused(lambda: scan(root, "--confirm-root"), "Recover pending quarantines")
    refused(lambda: pyvidsort("restore", moved), "device number at this path changed")
    expect(contents(root) == remaining, "A refused command changed the clips.")
    print("3. The scan is refused, also with --confirm-root. Nothing changed.", flush=True)

    report = pyvidsort("restore", moved, "--at-root", root, "--apply", confirm=True)
    expect(report["applied"] and not report["errors"], "The restore reported a problem.")
    expect(report["entries"][0].get("device_changed"), "The restore missed the new number.")
    expect(contents(root) == original, "The restored clip differs from the original.")
    scan(root, "--confirm-root")
    print("4. restore --at-root returned the same bytes. scan --confirm-root works.", flush=True)

    # The same command works for a clip that no other volume covers.
    plan("clips/working.mp4", "second.json")
    refused(lambda: plan("nested/working.mp4", "third.json"), "Volume 'Nested' can hold")
    expect(contents(root) == original, "A plan changed the clips.")
    print("5. A plan for a clip in the subfolder is refused.", flush=True)


def main():
    options = argparse.ArgumentParser(
        prog="python -m tools.check_device_number",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Exit status: 0 passed, 1 failed or something is left, 2 not macOS or an unknown "
        "argument,\n3 the device number did not change, 130 stopped.",
    )
    options.parse_args()
    if sys.platform != "darwin":
        options.exit(UNSUPPORTED, "This check runs only on macOS. It needs macOS disk images.\n")
    stop = Stop()
    stop.install()
    base = Path(tempfile.mkdtemp(prefix="pyvidsort-device-", dir=TEMP))
    drives = [Drive(base, name, stop) for name in ("A", "B")]
    home = base / "home"
    result = FAILED
    try:
        # Every program of this run gets a private home. ~/.pyvidsort is never used.
        os.environ.update(HOME=str(home), PYVIDSORT_HOME=str(home / "work"))
        home.mkdir()
        generate(base / "sample")
        check(home / "work", base / "sample", *drives, stop)
        result = PASSED
        message = "Passed. Disk images are no evidence for a physical USB drive."
    except SameNumber as same:
        result = NOT_POSSIBLE
        message = (
            f"The check was not possible. The image returned with the same device number {same}. "
            "Run the command again."
        )
    except Exception as error:  # noqa: BLE001 - the cleanup follows, then the status reports it
        if stop.seen:
            result = STOPPED
            message = "Stopped. The check is not complete."
        else:
            if isinstance(error, Failed):
                print(error, file=sys.stderr)
            else:
                traceback.print_exc()
            message = "Failed. The reason is above."
    finally:
        left = clean_up(base, drives)
    # Last, so that nobody overlooks an image that is still attached.
    if left:
        print(*left, sep="\n", file=sys.stderr)
        return FAILED
    print(message, flush=True)
    return result


if __name__ == "__main__":
    sys.exit(main())
