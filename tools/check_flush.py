"""Check on generated disk images that a drive holds the files when a command reports success.

For cleanup, also check that both drives hold what each journal state says.
"""

import ctypes
import io
import json
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout, suppress
from pathlib import Path
from unittest.mock import patch

from pyvidsort import quarantine
from pyvidsort.cli import main as cli
from pyvidsort.purge import Purge

from .benchmark_macos import Image, command, copy_pair, show
from .benchmark_purge import apply, generate, marked

# Each name for hdiutil and the type that macOS reports for it.
DRIVES = {"APFS": "apfs", "HFS+J": "hfs", "ExFAT": "exfat", "MS-DOS FAT32": "msdos"}
CLEANUP = ("APFS", "HFS+J")
CLIPS = 40


def run(home, *args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        status = cli([*map(str, args), "--work-dir", str(home)] if home else [*map(str, args)])
    assert status == 0, out.getvalue()
    return out.getvalue()


def files(root, prefix=""):
    """Read every file of a drive, without the files that macOS adds."""
    found = {}
    for path in root.rglob("*"):
        name = path.relative_to(root)
        own = not name.parts[0].startswith((".f", ".S", ".T")) and not name.name.startswith("._")
        if own and name.name.startswith(prefix) and path.is_file():
            found[str(name)] = path.read_bytes()
    return found


class Drive:
    """A generated image whose file is cloned while it is still attached, like a pulled cable."""

    def __init__(self, base, fs, prefix=""):
        """With a prefix, only files with such a name have to be on the drive."""
        self.prefix = prefix
        base.mkdir(exist_ok=True)
        self.image = Image(base, fs)
        layout = "GPTSPUD" if fs in CLEANUP else "MBRSPUD"
        command(
            *("/usr/bin/hdiutil", "create", "-size", "256m", "-layout", layout, "-fs", fs),
            *("-volname", self.image.name, self.image.path),
        )
        self.fs, self.image.fs = fs, DRIVES[fs]
        self.image.attach()
        self.root = self.image.mount
        self.clones, self.expected = {}, {}

    def clone(self, name):
        """Keep the state of the image now, as a power loss would leave it."""
        clone = self.image.path.with_name(f"{self.fs}-{name}.dmg")
        library = ctypes.CDLL(None, use_errno=True)
        if library.clonefile(os.fsencode(self.image.path), os.fsencode(clone), 0):
            raise OSError(ctypes.get_errno(), "The image file cannot be cloned.")
        self.clones[name] = clone

    def pull(self, name):
        """Reading the files before the clone would give the image time."""
        self.clone(name)
        self.expected[name] = files(self.root, self.prefix)

    def compare(self):
        """Attach each clone in place of the image. A journal can need a writable drive."""
        self.image.detach()
        for name, expected in self.expected.items():
            self.image.path = self.clones[name]
            self.image.attach(readonly=self.fs != "HFS+J")
            found = files(self.root, self.prefix)
            self.image.detach()
            missing = sorted(k for k, data in expected.items() if found.get(k) != data)
            extra = sorted(set(found) - set(expected))
            place = f"{self.fs} journal" if self.prefix else self.fs
            show(drive=place, step=name, files=len(expected), missing=missing, extra=extra)
            assert not missing and not extra, f"{place}: {name} was reported too early."


def copies(drive, base):
    card = base / "card"
    if not card.exists():
        card.mkdir()
        for number in range(CLIPS):
            clip = card / f"clip-{number}.mp4"
            clip.write_bytes(os.urandom(50_000 * (number % 5 + 1)))
            os.utime(clip, (1.6e9 + number * 86400 * 20,) * 2)
    text = run(None, "organize", card, drive.root / "sorted", "--apply")
    drive.pull("organize")
    assert text.count("Copied /") == CLIPS and "Copied: 40." in text
    if drive.fs not in CLEANUP:
        return
    home, keep = base / f"{drive.fs}-archive", drive.root / "keep"
    keep.mkdir()
    media = base / "media"
    if not media.exists():
        copy_pair(media, base / "fixture.mp4")
        (media / "keeper.xmp").write_text("<x/>")
    run(home, "scan", media, "--volume", "Media")
    ids = [i["id"] for i in json.loads(run(home, "find", "--volume", "Media", "--json"))["items"]]
    run(home, "decide", *ids, "--keep", "--favorite", "--apply")
    text = run(home, "archive", "--collection", "favorites", "--dest", keep, "--apply")
    drive.pull("archive")
    assert text.count("verified '") == 3


def cleanup(drive, journal, base):
    """Pull both drives at each journal state. The last state of a command is its success."""
    root, home = drive.root / "clips", journal.root / "work"
    working = copy_pair(root, base / "fixture.mp4")
    save, states = quarantine.Journal.save_all, []

    def saved(self, records, state):
        save(self, records, state)
        states.append(state)
        step = f"{len(states)}-{state}"
        journal.pull(step)
        # This state only says that a file can be in either place.
        if state != "restoring":
            drive.pull(step)

    def killed(*folders):
        raise KeyboardInterrupt

    def restore(service):
        ticket = service.preview()["history"][0]["ticket"]
        service.commit({"ticket": ticket, "confirm": "RESTORE"})

    with patch.object(quarantine.Journal, "save_all", saved):
        session, service, plan = marked(working, home)
        apply(service, plan)
        # The first restore ends after its rename. The second only finds the file in place.
        with patch.object(quarantine, "store_names", killed), suppress(KeyboardInterrupt):
            restore(service)
        assert working.exists() and states[-1] == "restoring"
        restore(service)
        session, service, plan = marked(working, home)
        apply(service, plan)
        purge = Purge(session)
        preview = purge.preview({"ids": [plan["id"]], "goal_bytes": 0})
        body = {"ticket": preview["ticket"], "confirm": preview["phrase"], "acknowledgments": []}
        assert not purge.commit(body)["errors"]
    assert states == [
        *("prepared", "applied", "restoring", "restoring", "restored"),
        *("prepared", "applied", "purging", "purged"),
    ]


def main():
    if sys.platform != "darwin" or not __debug__ or len(sys.argv) != 1:
        raise SystemExit("Run without arguments on macOS with assertions enabled.")
    base = Path(tempfile.mkdtemp(prefix="pyvidsort-flush-", dir="/private/tmp"))
    generate(base / "fixture.mp4")
    for fs in DRIVES:
        drives = [Drive(base, fs)]
        try:
            copies(drives[0], base)
            if fs in CLEANUP:
                # The work folder has its own drive, like the internal drive of a computer.
                drives.append(Drive(base / "journal", fs, "cleanup.sqlite"))
                cleanup(*drives, base)
            for drive in drives:
                drive.compare()
        finally:
            for drive in drives:
                if drive.image.attached:
                    drive.image.detach()
    # Only remove the generated directory after every image has been detached.
    shutil.rmtree(base)


if __name__ == "__main__":
    main()
