"""Look at other drives and network shares without waiting for one that does not answer.

A file call on such a mount can wait forever, and no time limit in this process can end it. The
system keeps its list of mounts in memory, so the list tells what can be read here. Another
process reads the rest, and this one waits for it only for a limited time.
"""

import ctypes
import errno
import json
import math
import os
import re
import select
import stat
import subprocess
import sys
import time
import weakref
from functools import cached_property
from pathlib import Path
from typing import NamedTuple

from . import catalog

# Seconds for one answer. A disk that sleeps can need some of them to start.
LIMIT = 10
# After this time, say what the command waits for.
PATIENCE = 2

# Each question has its own thread, so a drive that does not answer holds up no other one.
READER = """
import _thread, json, os, stat, sys
def read(number, line):
    try:
        path = bytes.fromhex(line)
        info = os.stat(path)
        answer = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
        answer.append(stat.S_ISDIR(info.st_mode) and os.path.realpath(path) == path)
    except OSError as exc:
        answer = exc.errno
    os.write(1, json.dumps([number, answer]).encode() + b"\\n")
for number, line in enumerate(sys.stdin):
    _thread.start_new_thread(read, (number, line))
"""

# These errors say that a path leads nowhere. Any other one leaves this open.
GONE = (errno.ENOENT, errno.ENOTDIR, errno.ELOOP)
# A share can give up by itself. Then its server did not answer.
GAVE_UP = (errno.ETIMEDOUT, errno.EHOSTDOWN, errno.EHOSTUNREACH)


class Unanswered(Exception):
    """Nobody can tell now what is at a path. The text says why."""


class Mount(NamedTuple):
    point: str
    device: int
    kind: str


class Statfs(ctypes.Structure):
    """This is struct statfs of sys/mount.h on macOS, with 64-bit file numbers."""

    _fields_ = [
        ("sizes", ctypes.c_uint32 * 2),
        ("counts", ctypes.c_uint64 * 5),
        ("device", ctypes.c_uint32),
        ("rest_of_id", ctypes.c_uint32),
        ("owner_type_flags", ctypes.c_uint32 * 4),
        ("kind", ctypes.c_char * 16),
        ("point", ctypes.c_char * 1024),
        ("source", ctypes.c_char * 1024),
        ("reserved", ctypes.c_uint32 * 8),
    ]


def prefixes(path):
    """Return the names of all folders from / to a path, and the path."""
    path = Path(path)
    return [str(folder) for folder in (*reversed(path.parents), path)]


class Mounts:
    """The mounted file systems, and which of them the way to a folder passes."""

    def __init__(self, below):
        """Take the mounts by the number of the mount that they are on, and by their folder."""
        self.below = below
        self.points = {mount.point for _, mount in below.values()}
        self.folded = {catalog.side_key(point) for point in self.points}

    @classmethod
    def ordered(cls, mounts):
        """Take a list without numbers. A later mount covers what was at its folder before."""
        found = cls({})
        for number, mount in enumerate(mounts):
            found.below[found.way(mount.point)[0], mount.point] = number, mount
        return cls(found.below)

    def way(self, path):
        """Return the number of the last mount on the way to a path, and all mounts on it."""
        number, passed = None, []
        for folder in prefixes(path):
            while (number, folder) in self.below:
                number, mount = self.below[number, folder]
                passed.append(mount)
        return number, passed

    def is_unclear(self, path):
        """Check for a mount at this folder in another spelling. The drive can ignore case."""
        return any(
            folder not in self.points and catalog.side_key(folder) in self.folded
            for folder in prefixes(path)
        )


def linux_mounts(text):
    """Read /proc/self/mountinfo. The system answers without asking any drive."""
    rows = {}
    for line in text.splitlines():
        fields = line.split(b" ")
        point = re.sub(rb"\\([0-7]{3})", lambda code: bytes([int(code[1], 8)]), fields[4])
        device = os.makedev(*map(int, fields[2].split(b":")))
        kind = fields[fields.index(b"-", 6) + 1].decode()
        rows[fields[0]] = fields[1], Mount(os.fsdecode(point), device, kind)
    return Mounts(
        {
            (parent if parent in rows and parent != number else None, mount.point): (number, mount)
            for number, (parent, mount) in rows.items()
        }
    )


def mac_mounts():
    """Read the list of macOS, the oldest mount first."""
    library = ctypes.CDLL(None, use_errno=True)
    # Only Intel Macs have the second name. There, the first one has an older structure.
    call = getattr(library, "getfsstat$INODE64", None) or library.getfsstat
    without_waiting = 2  # This is MNT_NOWAIT. The system then asks no drive.
    room = call(None, 0, without_waiting) + 16
    rows = (Statfs * max(room, 0))()
    count = call(rows, ctypes.sizeof(rows), without_waiting)
    if not 0 < count < room:
        raise OSError("The list of mounts is not complete.")
    return Mounts.ordered(
        [Mount(os.fsdecode(row.point), row.device, row.kind.decode()) for row in rows[:count]]
    )


def table():
    """Return the mounts of this computer, or None if nobody can tell."""
    try:
        if sys.platform == "darwin":
            return mac_mounts()
        return linux_mounts(Path("/proc/self/mountinfo").read_bytes())
    except (OSError, ValueError, LookupError, AttributeError):
        return None


def end(process):
    """End a reader. One that waits for a drive ends only when the system lets go of it."""
    process.kill()
    for stream in (process.stdin, process.stdout):
        try:
            stream.close()
        except OSError:
            pass
    try:
        process.wait(timeout=0.2)
    except subprocess.TimeoutExpired:
        pass


class Reader:
    """Another process that reads the state of files, all at the same time."""

    def __init__(self):
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", READER],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.end = weakref.finalize(self, end, self.process)
        self.asked = 0
        self.rest = b""
        self.answers = {}

    def ask(self, path):
        """Send a question, and return its number."""
        self.process.stdin.write(os.fsencode(path).hex().encode() + b"\n")
        self.process.stdin.flush()
        self.asked += 1
        return self.asked - 1

    def receive(self, seconds):
        """Take the answers that come within this time. Return False if none does."""
        output = self.process.stdout
        if not select.select([output], [], [], seconds)[0]:
            return False
        text = os.read(output.fileno(), 1 << 16)
        if not text:
            raise OSError("The reader ended.")
        *lines, self.rest = (self.rest + text).split(b"\n")
        self.answers.update(map(json.loads, lines))
        return True

    def wait(self, numbers, tell, limit):
        """Wait for the answers to these questions, but only for a limited time."""
        missing = set(numbers) - self.answers.keys()
        first = min(PATIENCE, limit)
        for seconds, late in ((first, tell), (limit - first, lambda: None)):
            end = time.monotonic() + seconds
            while missing and self.receive(max(0, end - time.monotonic())):
                missing -= self.answers.keys()
            if missing:
                late()


class Drives:
    """What other paths show, seen from one folder. Use it for one pass of checks.

    The file systems from / to this folder have just answered, so paths on them are read here. A
    path on another one is apart: it leads to this drive only through a link on that other file
    system. A scan saves folders without links, but a link can take the place of one later. So ask
    to be certain if anything points to this drive.

    A page checks again and again, so its reader can be lasting. Then again() does not wait another
    time for a mount that still owes an answer.
    """

    def __init__(self, folder, lasting=False):
        self.folder = folder
        self.lasting = lasting
        # The end of work with its own time limit, see within(). A question still gets half a
        # second, so a drive that answers at once does not count as silent.
        self.until = math.inf
        self.reader = None
        self.silent = {}
        self.owed = {}
        self.found = {}

    def again(self):
        """Return the same for the next pass of checks. A late answer ends the silence of a mount."""
        new = Drives(self.folder, self.lasting)
        try:
            while self.reader and self.reader.receive(0):
                pass
        except (OSError, ValueError):
            return new
        new.reader = self.reader
        for place, number in self.owed.items():
            # Another mount can have taken the place of the one that owes the answer.
            if number not in self.reader.answers and new.mount(place) == self.mount(place):
                new.owed[place], new.silent[place] = number, self.silent[place]
        return new

    def within(self, until):
        """Return the same for work in another thread, which nobody waits for after this moment.

        It has its own reader, and shares what is known about silent mounts. So neither one waits
        for a mount that did not answer the other.
        """
        new = Drives(self.folder)
        new.until, new.silent = until, self.silent
        return new

    def end(self):
        if self.reader:
            self.reader.end()
        self.reader, self.owed = None, {}

    @cached_property
    def mounts(self):
        return table()

    @cached_property
    def known(self):
        """Devices of the file systems from / to the folder, as files and as the list give them.

        These differ for Btrfs, and for / on macOS. The list of macOS has numbers without a sign.
        """
        devices = {device for device, _ in catalog.folder_chain(self.folder)}
        if sys.platform == "darwin":
            devices = {device & 0xFFFFFFFF for device in devices}
        return devices | {mount.device for mount in self.mounts.way(self.folder)[1]}

    def follow(self, path, links=40):
        """Return where a path leads without links, and whether it can be read here.

        Look for links only on file systems that have just answered.
        """
        if path not in self.found:
            at, near = path, True
            if path != path.parent:
                at, near = self.follow(path.parent, links)
                at = at and (at.parent if path.name == ".." else at / path.name)
            if near:
                passed = self.mounts.way(at)[1]
                near = bool(passed) and passed[-1].device in self.known
                near = near and not self.mounts.is_unclear(at)
            if near:
                try:
                    if stat.S_ISLNK(os.lstat(at).st_mode):
                        target = at.parent / os.readlink(at)
                        at, near = self.follow(target, links - 1) if links else (None, False)
                except OSError:
                    pass  # The drive has answered. A read gets the same error at once.
            self.found[path] = at, near
        return self.found[path]

    def is_apart(self, path):
        """Say whether the list of mounts shows that a path is not on a drive of the folder."""
        at = self.mounts and self.follow(path)[0]
        passed = at and self.mounts.way(at)[1]
        return bool(
            passed
            and passed[-1].device not in self.known
            # This one can mount any drive as soon as someone looks at it.
            and passed[-1].kind != "autofs"
            and not self.mounts.is_unclear(at)
        )

    def is_near(self, path):
        return bool(self.mounts) and self.follow(path)[1]

    def mount(self, path):
        """Identify the last mount on the way to a path. Linux gives each one a number."""
        return self.mounts and (self.mounts.way(path)[0], self.mounts.way(path)[1][-1:])

    def place(self, path):
        """Return the folder of the mount that a path is on, or the path if nobody can tell."""
        at = self.mounts and self.follow(path)[0]
        passed = at and self.mounts.way(at)[1]
        return passed[-1].point if passed else str(path)

    def answers(self, paths, tell):
        """Let another process read paths, and return the answers that come in time.

        Do not wait twice for the same mount. For a path without an answer, why() gives the reason.
        """
        asked, found = {}, {}
        places = {path: self.place(path) for path in paths}
        try:
            for path, place in places.items():
                if place not in self.silent:
                    self.reader = self.reader or Reader()
                    asked[path] = self.reader.ask(path)
            limit = min(LIMIT, max(0.5, self.until - time.monotonic()))
            if asked:
                self.reader.wait(asked.values(), tell, limit)
            for path, number in asked.items():
                if number in self.reader.answers:
                    found[path] = self.reader.answers.pop(number)
                else:
                    self.silent[places[path]] = f"no answer within {limit:.2g} seconds"
                    self.owed[places[path]] = number
            if self.owed and not self.lasting:
                self.end()
        except (OSError, ValueError):
            for place in places.values():
                self.silent.setdefault(place, "the check could not run")
            self.end()
            return {}
        return found

    def why(self, path):
        return self.silent[self.place(path)]

    def ask(self, path, tell):
        """Let another process read a path."""
        found = self.answers([path], tell)
        if found.get(path) in GAVE_UP:
            self.silent[self.place(path)] = os.strerror(found.pop(path))
        if path not in found:
            raise Unanswered(self.why(path))
        return found[path]

    def missed(self, roots):
        """Name the volumes that did not answer until now. This asks nothing."""
        return [root["name"] for root in roots if self.place(Path(root["path"])) in self.silent]

    def connected(self, roots, tell=lambda: None):
        """Say by name if the folder of each volume is in its place, as catalog.online() does.

        None means that a volume did not answer. Nobody knows then if it is connected.
        """
        near = [root for root in roots if self.is_near(Path(root["path"]))]
        found = {root["name"]: catalog.online(root) for root in near}
        apart = {root["name"]: root for root in roots if root["name"] not in found}
        paths = {name: Path(root["path"]) for name, root in apart.items()}
        answers = self.answers(dict.fromkeys(paths.values()), tell) if paths else {}
        for name, root in apart.items():
            answer = answers.get(paths[name])
            if answer in GAVE_UP:
                self.silent.setdefault(self.place(paths[name]), os.strerror(answer))
                answer = None
            there = [root["device"], int(root["inode"])]
            found[name] = (
                None
                if answer is None
                else isinstance(answer, list) and answer[5] and answer[:2] == there
            )
        return found

    def numbers(self, path, certain=False, tell=lambda: None):
        """Return the device and file number of a path, or None if it does not exist.

        None also stands for a path that is apart. To read this one too, ask to be certain.
        """
        if self.is_near(path):
            return catalog.numbers(path)
        if not certain and self.is_apart(path):
            return None
        answer = self.ask(path, tell)
        if isinstance(answer, list):
            return tuple(answer[:2])
        if answer in GONE:
            return None
        raise Unanswered(os.strerror(answer))

    def state(self, path, tell=lambda: None):
        """Return the number, size and times of a file on any drive, or None without access."""
        if not self.is_near(path):
            answer = self.ask(path, tell)
            return answer[1:5] if isinstance(answer, list) else None
        try:
            info = path.stat()
        except OSError:
            return None
        return [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
