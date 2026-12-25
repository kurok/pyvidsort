"""Random histories of names and folders, compared with a plain model of what must stay.

The model knows only files: a hold names a state, a file number, and a place below a folder. A
cleanup of any volume must refuse each file that fits one of these. The names of volumes do not
count, because a person can retire them, use them again and give one folder many names.

    PYVIDSORT_HISTORIES=2000 python -m unittest tests.test_retired_history
"""

import io
import json
import os
import random
import re
import tempfile
import unittest
from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import catalog, library
from pyvidsort.cli import main
from pyvidsort.review import CleanupGuards, Session, Stale

HISTORIES = int(os.getenv("PYVIDSORT_HISTORIES", "25"))
FIRST = int(os.getenv("PYVIDSORT_FIRST_HISTORY", "0"))
NAMES = ("ONE", "TWO", "THREE")
# The parent, the folder, two folders in it, and another card with the same names.
TOPS = ("", "card", "card/x", "card/y", "other")
FILES = ("a.mp4", "b.mp4", "x/a.mp4", "x/b.mp4", "y/a.mp4", "y/c.mp4")


def state_of(path):
    return tuple(json.loads(catalog.stamp(path.stat()))[1:4])


class History:
    def __init__(self, base, seed):
        self.random = random.Random(seed)
        self.base, self.home, self.seed = base, base / "work", seed
        self.drive, self.away = base / "drive", base / "away"
        self.grave = base / "grave"
        self.grave.mkdir()
        for card in ("card", "other"):
            for name in FILES:
                path = self.drive / card / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(f"recording {name[-5]}".encode())
        self.live, self.holds, self.log = {}, [], []
        self.counts = Counter()
        self.serial = 0

    def run(self, *words, answer=False):
        out = io.StringIO()
        typed = {"side_effect": lambda text: re.search("type (.+) > $", text)[1]}
        with (
            redirect_stdout(out),
            redirect_stderr(out),
            patch("sys.stdin.isatty", return_value=answer),
            patch.object(out, "isatty", return_value=answer),
            patch("builtins.input", **typed),
        ):
            code = main([*map(str, words), "--work-dir", str(self.home)])
        return code, out.getvalue()

    def note(self, *words):
        self.log.append(" ".join(map(str, words)))

    def scan(self, name, top):
        live = name in self.live
        words = ["scan", self.drive / top, "-r", "--volume", name, "--profile", "inventory"]
        # An old name for a new folder needs a confirmation, which shows that its holds stay.
        code, _ = self.run(*words, *([] if live else ["--confirm-root"]))
        self.note("scan", name, top or "drive", code)
        if code == 0:
            self.live[name] = top
        return code == 0

    def files(self, top):
        return sorted((self.drive / top).rglob("*.mp4"))

    def pick(self):
        name = self.random.choice(sorted(self.live))
        files = self.files(self.live[name])
        return (name, self.random.choice(files)) if files else (None, None)

    def clip_id(self, name, path):
        with closing(catalog.connect(self.home)) as db:
            root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
            row = db.execute("SELECT stamp FROM clips WHERE root=? AND path=?", (name, path))
            row = row.fetchone()
            return row and library.clip_id(root, path, row[0])

    def hold(self):
        name, path = self.pick()
        if not name or not self.scan(name, self.live[name]):
            return
        top = self.drive / self.live[name]
        below = path.relative_to(top).as_posix()
        code, _ = self.run("decide", self.clip_id(name, below), "--protect")
        self.note("protect", name, below, code)
        if code == 0:
            self.holds.append(
                SimpleNamespace(
                    volume=name,
                    path=below,
                    state=state_of(path),
                    top=top.stat().st_ino,
                    retired=False,
                    named=set(),
                    renumbered=False,
                )
            )

    def edit(self):
        """Give all copies of one name on the card the same new content, or only one file."""
        self.serial += 1
        files = self.files("card")
        chosen = self.random.choice(files)
        if self.random.random() < 0.6:
            files = [path for path in files if path.name == chosen.name]
        elif self.random.random() < 0.5:
            files = [chosen]
        replace = self.random.random() < 0.3
        for path in files:
            if replace:
                # The old file stays somewhere else, so no other file gets its number.
                path.rename(self.grave / f"{self.serial}-{path.stat().st_ino}")
            path.write_bytes(f"edit {self.serial}".encode())
        self.note("edit", *(p.relative_to(self.drive) for p in files), "new" * replace)

    def rename(self):
        path = self.random.choice(self.files("card"))
        self.serial += 1
        target = path.with_name(f"r{self.serial}.mp4")
        path.rename(target)
        self.note("rename", path.relative_to(self.drive), target.name)

    def retire(self):
        name = self.random.choice(sorted(self.live))
        words = "catalog", "retire", "--volume", name
        apart = self.random.random() < 0.7
        if apart:
            self.drive.rename(self.away)
        code, text = self.run(*words, "--json")
        if code == 0:
            report = json.loads(text)
            code, _ = self.run(*words, "--apply", answer=True)
            assert code == 0
            del self.live[name]
            for hold in self.holds:
                hold.retired |= hold.volume == name
                if hold.volume == name:
                    hold.named |= {
                        (item["volume"], item["path"]) for item in report["similar_clips"]
                    }
        if apart:
            self.away.rename(self.drive)
        self.counts["retired"] += code == 0
        self.note("retire", name, "away" * apart, code)

    def renumber(self):
        """The drive had another device number until now. A connection can change it."""
        self.serial += 1
        with closing(catalog.connect(self.home)) as db, db:
            device = 1_000_000 + self.serial
            for table in ("roots", "retired_volumes"):
                if catalog.has_table(db, table):
                    db.execute(f"UPDATE {table} SET device=?", (device,))
            for root, path, stamp in db.execute("SELECT root,path,stamp FROM clips").fetchall():
                stamp = json.dumps([device, *json.loads(stamp)[1:]])
                db.execute("UPDATE clips SET stamp=? WHERE root=? AND path=?", (stamp, root, path))
        for hold in self.holds:
            hold.renumbered = True
        self.note("renumber")
        # A scan refuses each of these volumes now.
        for _ in range(4):
            for _ in self.live:
                self.retire()
                break

    def must_stay(self, name, path):
        """Return the hold that protects a file by the model."""
        state, below = state_of(path), path.relative_to(self.drive / self.live[name]).as_posix()
        for hold in self.holds:
            place = any(
                top.stat().st_ino == hold.top and path.relative_to(top).as_posix() == hold.path
                for top in path.parents
                if top.is_relative_to(self.drive)
            )
            number = state[0] == hold.state[0]
            if hold.renumbered:
                # Another card can have the same folder number and names, but not all three.
                same = state == hold.state or place and number
                same = same and hold.retired
            elif hold.retired:
                same = place or number
            else:
                # No retirement had a part in this. A volume protects its own holds by path.
                same = place or state == hold.state and hold.volume != name
            if same and (name, below) not in hold.named:
                return hold
        return None

    def check(self):
        """Try the cleanup of each file in each volume that a scan accepts."""
        for name, top in sorted(self.live.items()):
            if not self.scan(name, top):
                continue
            with closing(catalog.connect(self.home)) as db:
                guards = CleanupGuards(Session.recovery(db, self.home, name))
                for path in self.files(top):
                    below = path.relative_to(self.drive / top).as_posix()
                    hold = self.must_stay(name, path)
                    try:
                        guards.check(below, json.loads(catalog.stamp(path.stat())), [])
                        free = not library.held_paths(self.home, name, below)
                    except Stale:
                        free = False
                    self.counts["held" if hold else "free" if free else "refused"] += 1
                    if hold and free:
                        lines = [f"history {self.seed}", *self.log, f"free: {name} {below} {hold}"]
                        raise AssertionError("\n".join(lines))

    def play(self, steps=16):
        self.scan("ONE", self.random.choice(TOPS[1:3]))
        for _ in range(steps):
            free = [name for name in NAMES if name not in self.live]
            step = self.random.choice(["hold", "edit", "rename", "retire", "retire", *["scan"] * 4])
            if self.random.random() < 0.05:
                self.renumber()
            if step == "scan" and free:
                self.scan(self.random.choice(free), self.random.choice(TOPS))
            elif step in ("edit", "rename") or self.live and step != "scan":
                getattr(self, step)()
            if step in ("retire", "scan"):
                self.check()
        # At the end only one volume is left, so no other live one can refuse for it.
        for _ in range(4):
            if len(self.live) > 1:
                self.retire()
                self.check()


class RetiredHistoryTests(unittest.TestCase):
    def test_no_held_file_becomes_free(self):
        failed, counts = [], Counter()
        for seed in range(FIRST, FIRST + HISTORIES):
            with tempfile.TemporaryDirectory() as folder:
                history = History(Path(folder).resolve(), seed)
                try:
                    history.play()
                except AssertionError as exc:
                    failed.append(str(exc))
                counts += history.counts
        print(f"{HISTORIES} histories, {len(failed)} failed, {dict(counts)}", flush=True)
        self.assertEqual(failed[:3], [], f"{len(failed)} failed")
        # Without these, the test would show nothing.
        for name in ("retired", "held", "free"):
            self.assertGreater(counts[name], HISTORIES / 2)


if __name__ == "__main__":
    unittest.main()
