"""Check on generated disk images that a power loss leaves every saved label readable.

The work directory is on the image. After each saved change, and also during the write, the image
file is cloned while it is attached. Each clone must open with all changes that were reported. The
other databases must open too, but they can lack the last change.
"""

import io
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path

from pyvidsort import flush
from pyvidsort.cli import main as cli
from pyvidsort.review import Decisions

from .benchmark_macos import copy_pair, show
from .benchmark_purge import generate
from .check_flush import CLEANUP, Drive

DURING = 3  # clones to check from the time of each write
PAUSE = 0.004  # seconds between two clones


def content(path):
    """Read everything that is saved. SQLite first undoes a write that was interrupted."""
    with closing(sqlite3.connect(path)) as db:
        found = [row[0] for row in db.execute("PRAGMA integrity_check")]
        if found != ["ok"]:
            raise sqlite3.DatabaseError(f"{len(found)} problems, first: {found[0]}")
        # A new empty table is no change that a person made.
        return [line for line in db.iterdump() if line.startswith("INSERT")]


class Labels(Drive):
    """The drive of a work directory that loses power."""

    def __init__(self, base, fs):
        super().__init__(base, fs)
        self.home = self.root / "work"
        self.steps = []

    def change(self, name, action):
        """Run one change. Clone the drive while it runs, and at once after its success."""
        database = self.home / "review.sqlite"
        before = content(database)
        during, done = [], threading.Event()

        def watch():
            while not done.is_set():
                during.append(f"{name}-{len(during)}")
                self.clone(during[-1])
                time.sleep(PAUSE)

        watcher = threading.Thread(target=watch)
        watcher.start()
        started = time.perf_counter()
        try:
            result = action()
        finally:
            seconds = time.perf_counter() - started
            done.set()
            watcher.join()
        self.clone(name)
        after = content(database)
        assert before != after, f"{name} saved nothing."
        for number in range(DURING):
            step = during[len(during) * number // DURING]
            self.steps.append((step, (before, after)))
        self.steps.append((name, (after,)))
        show(drive=self.fs, change=name, seconds=round(seconds, 4), clones=len(during))
        return result

    def check(self):
        """Attach each clone in place of the image. Report all of them before failing."""
        self.image.detach()
        states = {}
        for step, allowed in self.steps:
            self.image.path = self.clones[step]
            self.image.attach()
            path = self.home / "review.sqlite"
            try:
                states[step] = "ok" if content(path) in allowed else "lost"
                for path in sorted(self.home.glob("*.sqlite")):
                    content(path)
            except sqlite3.Error as exc:
                states[step] = f"{path.name} is damaged: {exc}"
            self.image.detach()
        bad = {step: state for step, state in states.items() if state != "ok"}
        show(drive=self.fs, checked=len(states), readable_and_complete=len(states) - len(bad))
        for step, state in bad.items():
            show(drive=self.fs, step=step, state=state)
        return not bad


def run(home, *args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        status = cli([*map(str, args), "--work-dir", str(home), "--json"])
    assert status == 0, out.getvalue()
    return json.loads(out.getvalue().splitlines()[-1])


def changes(drive, clips):
    """Make each kind of change that only a person can make again."""
    home = drive.home

    def save(name, *args):
        return drive.change(name, lambda: run(home, *args))

    scan = "scan", clips, "--volume", "Clips", "--profile", "light"
    run(home, *scan)
    items = run(home, "find", "--volume", "Clips")["items"]
    first, second = (item["id"] for item in items)
    marks = Decisions(home)
    # Everything before the first change is on the drive.
    assert flush.store_folder(home)
    save(
        "label", "tag", "add", first, second, "--tag", "harbor", "--notes", "calm " * 40, "--apply"
    )
    save("hold", "tag", "add", first, "--favorite", "--apply")
    save("range", "tag", "add", first, "--in", "0", "--out", "1", "--apply")
    batch = save("rating", "tag", "add", first, second, "--rating", "4", "--apply")["batch"]
    save("undo", "tag", "undo", batch, "--apply")
    save("decision", "decide", first, "--keep", "--apply")
    save("release", "tag", "release", first, "--apply")
    save("search", "find", "--tag", "harbor", "--save-as", "Harbor")
    drive.change("mark", lambda: marks.save("segment", 0, "keep", None))
    # A new clip ID. The scan replaces the list of clips and moves the labels.
    for clip in clips.glob("*.mp4"):
        clip.chmod(0o600)
    save("scan", *scan)
    # The next drive starts with the same clips.
    for clip in clips.glob("*.mp4"):
        clip.chmod(0o644)


def main():
    if sys.platform != "darwin" or not __debug__ or len(sys.argv) != 1:
        raise SystemExit("Run without arguments on macOS with assertions enabled.")
    base = Path(tempfile.mkdtemp(prefix="pyvidsort-labels-", dir="/private/tmp"))
    generate(base / "fixture.mp4")
    clips = base / "clips"
    copy_pair(clips, base / "fixture.mp4")
    passed = []
    for fs in CLEANUP:
        drive = Labels(base / fs.replace("+", ""), fs)
        try:
            drive.image.attach()
            changes(drive, clips)
            passed.append(drive.check())
        finally:
            if drive.image.attached:
                drive.image.detach()
    # Only remove the generated directory after every image has been detached.
    shutil.rmtree(base)
    if not all(passed):
        raise SystemExit("A power loss can damage or lose saved labels.")


if __name__ == "__main__":
    main()
