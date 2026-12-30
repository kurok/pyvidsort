"""Cut the power at every step, with everything that the two drives can have stored by then.

A command runs once on generated files, while the test notes each change, each os.fsync and each
request to store everything. From these notes it works out what the drives can hold after a power
loss at each step. It then puts the files and the journal into each of these states and recovers.

The rules are stricter than a real drive. Each file, name and folder is stored on its own, so a
later change can be there without an earlier one of another file. New content can be missing under
a stored name. Only two things are taken for granted: a rename is there or not, but never half,
and SQLite never keeps a later commit without an earlier one.
"""

import io
import itertools
import json
import linecache
import os
import sys
from collections import namedtuple
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pyvidsort import archive, catalog, flush, media, plans, purge, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import main
from pyvidsort.purge import Purge
from pyvidsort.review import Session, Stale
from tests import test_plans
from tests.test_purge import confirmation
from tests.test_web import ReviewFixture

SOURCES = {quarantine.__file__, purge.__file__, archive.__file__}
# Functions that only pass a request on. The one that calls them says what it is for.
HELPERS = {"store", "store_folder", "store_names", "move", "save", "save_all"}
LOST = (b"", 0)

# What a drive holds: the folder, name and content of each file or folder, by its inode.
Entry = namedtuple("Entry", "parent name content")


def request_site():
    """Name the line in archive, quarantine or purge that led to this request, if any."""
    frame = sys._getframe(2)
    while frame.f_code.co_filename not in SOURCES or frame.f_code.co_name in HELPERS:
        frame = frame.f_back
        if frame is None:
            return None
    line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
    return f"{frame.f_code.co_name}: {line}"


class Recorder:
    """Note what one drive with files and one database go through."""

    # Make the requests that only a Mac needs, on every system. Both kinds of drives are checked.
    mac = True

    def __init__(self, root, database):
        self.root, self.database = root, database
        self.limbo = root.with_name("limbo")
        self.limbo.mkdir(exist_ok=True)
        self.start()

    def start(self, fresh=()):
        """Begin with stored files. Another program has just written the fresh ones."""
        self.events, self.versions, self.stop = [], [], None
        self.fresh = {path.stat().st_ino for path in fresh}
        self.look()

    def tree(self, top=None):
        found = {}
        for folder, folders, names in os.walk(top or self.root):
            parent = os.stat(folder).st_ino
            for name in folders + names:
                path = Path(folder, name)
                info = path.lstat()
                content = None if path.is_dir() else (path.read_bytes(), info.st_mtime_ns)
                found[info.st_ino] = Entry(parent, name, content)
        return found

    def look(self):
        data = self.database.read_bytes() if self.database.exists() else None
        if not self.versions or self.versions[-1] != data:
            self.versions.append(data)
        self.events.append(("look", self.tree(), len(self.versions) - 1))
        if self.stop and self.stop():
            self.stop = None
            raise KeyboardInterrupt

    def note(self, *event):
        self.look()
        self.events.append(event)

    @contextmanager
    def watch(self):
        """Nothing is really synced here, so this is fast."""
        unlink = os.unlink
        save = archive.save
        note = archive.note

        def remove(name, *, dir_fd=None):
            if dir_fd is None:
                return unlink(name)
            # Keep the file, because a drive that lost the removal still has it.
            number = os.stat(name, dir_fd=dir_fd).st_ino
            os.rename(name, self.limbo / str(number), src_dir_fd=dir_fd)
            self.look()

        def store(fd):
            # The labels in the work folder have requests of their own.
            if site := request_site():
                own = os.path.samestat(os.fstat(fd), self.database.parent.stat())
                self.note("store", os.fstat(fd).st_ino, own, site)
            return True

        def saved(*args):
            save(*args)
            self.look()

        def noted(out, dest, member, errors):
            if member["status"] in ("verified", "reverified"):
                self.note("claim", member["output"])
            note(out, dest, member, errors)

        with (
            quick(),
            patch.object(os, "fsync", lambda fd: self.note("sync", os.fstat(fd).st_ino)),
            patch.object(os, "unlink", remove),
            patch.object(flush, "store", store),
            patch.object(flush, "whole_volume", lambda: self.mac),
            patch.multiple(archive, save=saved, note=noted),
        ):
            yield

    def states(self, mac=True, without=None):
        """Return each state after a power loss: the entries, the journal and what was reported.

        On a Mac, os.fsync only hands a change to the drive, and a request stores what was handed
        over. On Linux, os.fsync stores it. Leave out the requests of one line, if it is given.
        """
        places, contents, reported, found = {}, {}, set(), {}
        tree, journal, stored = None, 0, 0

        def emit():
            choices = []
            for number, chain in places.items():
                kept = [entry for entry, _ in chain.left()]
                data = [content for content, _ in contents[number].left()]
                choices.append([(number, a, b) for a in kept for b in (data if a else [None])])
            for entries in itertools.product(*choices):
                entries = frozenset(entry for entry in entries if entry[1])
                for version in range(stored, journal + 1):
                    found[entries, version, frozenset(reported)] = None

        for kind, *event in self.events:
            if kind == "look":
                new, journal = event
                known = tree or {}
                for number in known.keys() | new.keys():
                    old, now = known.get(number), new.get(number)
                    # Everything that was there at the start is stored, except the fresh files.
                    first = tree is None and number not in self.fresh
                    if number not in places:
                        places[number], contents[number] = Chain(None), Chain(LOST)
                    before, after = old and old[:2], now and now[:2]
                    if before != after:
                        folders = {entry[0] for entry in (before, after) if entry}
                        places[number].add(after, folders, first)
                    if now and (not old or old.content != now.content):
                        contents[number].add(now.content, {number}, first or now.content is None)
                tree = new
            elif kind == "sync" or kind == "store" and not mac and not event[1]:
                for chain in (*places.values(), *contents.values()):
                    chain.sync(event[0], stored=not mac)
            elif kind == "claim":
                reported.add(event[0])
            elif event[2] == without:
                continue
            elif event[1]:
                stored = journal
            else:
                for chain in (*places.values(), *contents.values()):
                    chain.store()
            emit()
        return found

    def requests(self):
        """List the lines of code that led to a request."""
        return list(dict.fromkeys(event[3] for event in self.events if event[0] == "store"))

    def put(self, entries, version):
        """Give the drive exactly these entries, with the same files and folders as before."""
        wanted = {number: (place, content) for number, place, content in entries}
        limbo = self.limbo.stat().st_ino
        now = {**self.tree(), **self.tree(self.limbo)}
        paths = {self.root.stat().st_ino: self.root, limbo: self.limbo}

        def path(number):
            if number in paths:
                return paths[number]
            return path(now[number].parent) / now[number].name

        for number, entry in list(now.items()):
            place = wanted.get(number, (None,))[0]
            if entry.parent != limbo and entry[:2] != place:
                os.rename(path(number), self.limbo / str(number))
                now[number] = Entry(limbo, str(number), entry.content)
        left = {number for number in wanted if now[number][:2] != wanted[number][0]}
        while left:
            # A folder comes before its files. Without its folder, a file is lost too.
            ready = {n for n in left if self.reaches(wanted[n][0][0], now)}
            if not ready:
                break
            for number in ready:
                parent, name = wanted[number][0]
                os.rename(path(number), path(parent) / name)
                now[number] = Entry(parent, name, now[number].content)
            left -= ready
        for number, (_, content) in wanted.items():
            if content != now[number].content:
                path(number).write_bytes(content[0])
                os.utime(path(number), ns=(content[1],) * 2)
        self.database.unlink(missing_ok=True)
        if self.versions[version] is not None:
            self.database.write_bytes(self.versions[version])

    def reaches(self, number, now):
        root = self.root.stat().st_ino
        while number != root:
            if number not in now:
                return False
            number = now[number].parent
        return True


class Chain:
    """The versions of one name or content, and from which one on the drive can have any."""

    def __init__(self, value):
        self.versions = [[value, set()]]
        self.stored = 0

    def add(self, value, needs, stored):
        """Keep the files or folders that must be synced for this version."""
        self.versions.append([value, set() if stored else needs])
        if stored:
            self.stored = len(self.versions) - 1

    def sync(self, number, stored):
        for version in self.versions:
            version[1].discard(number)
        if stored:
            self.store()

    def store(self):
        self.stored = max(i for i, (_, needs) in enumerate(self.versions) if not needs)

    def left(self):
        return self.versions[self.stored :]


def plain_stamp(info):
    """Leave out the change time, because putting a file back into a state changes it."""
    return json.dumps([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, 0, info.st_nlink])


@contextmanager
def quick():
    """Let the databases skip their own syncs. The order of commits is taken for granted here."""
    connect = flush.connect

    def fast(*args, **kw):
        db = connect(*args, **kw)
        db.execute("PRAGMA synchronous=OFF")
        return db

    with (
        patch.object(flush, "connect", fast),
        patch.object(quarantine.Journal, "connect", lambda self: fast(self.path)),
    ):
        yield


class PowerLoss(ReviewFixture):
    def setUp(self):
        same = plans.is_unchanged
        for change in (
            patch.object(catalog, "stamp", plain_stamp),
            patch.object(media, "stamp", plain_stamp),
            patch.object(plans, "is_unchanged", lambda path, state: same(path, state[:3])),
        ):
            change.start()
            self.addCleanup(change.stop)
        super().setUp()

    def problems(self, states):
        """Return what goes wrong, for each of the states that was not checked before."""
        for entries, version, reported in states:
            key = entries, version
            if key not in self.checked:
                self.recorder.put(entries, version)
                with (
                    quick(),
                    patch.object(os, "fsync", lambda fd: None),
                    patch.object(flush, "store", lambda fd: True),
                    # A Mac finds a removed file in the limbo by its ID. Let purge search the
                    # folders of the volume instead.
                    patch.object(purge, "known_id", return_value=None),
                ):
                    try:
                        self.checked[key] = self.recover()
                    except (AssertionError, OSError, ValueError) as exc:
                        self.checked[key] = f"{type(exc).__name__}: {exc}"
            problem = self.checked[key] or self.untrue(entries, version, reported)
            if problem:
                yield problem

    def check(self, spare=()):
        """Find no problem in any state, but at least one without the request of any single line.

        The spare lines are not needed for what this test runs. It names each of them.
        """
        recorder, self.checked = self.recorder, {}
        self.assertEqual(list(self.problems(recorder.states())), [])
        self.assertEqual(list(self.problems(recorder.states(mac=False))), [])
        unnoticed = []
        for line in recorder.requests():
            if not next(self.problems(recorder.states(without=line)), None):
                unnoticed.append(line)
        self.assertEqual(unnoticed, list(spare))


BEFORE_REMOVAL = "remove: flush.store(vault)"
CANCELED = "recover_pending: journal.save(record, prior)"
RESTORING = 'reconcile: journal.save(record, "restoring")'


class CleanupTests(PowerLoss):
    """No original gets lost, and the journal never says something that is not true."""

    invoke, approve = test_plans.PlanTests.invoke, test_plans.PlanTests.approve
    prepare_pair, freeze = test_plans.PlanTests.prepare_pair, test_plans.PlanTests.freeze

    def setUp(self):
        super().setUp()
        self.original = self.target.read_bytes()
        self.reference.write_bytes(self.original)
        self.inventory()
        self.originals = {self.target.name: self.original}
        # What must stay when an original is removed
        self.survivors = {self.target.name: (self.reference, self.original)}
        self.recoverable = True
        self.recorder = Recorder(self.root, self.home / "cleanup.sqlite")

    def service(self):
        return Cleanup(Session.recovery(self.db, self.home, "Test"), restore_only=True)

    def quarantine(self, interval=(0, 7)):
        self.row["interval"] = list(interval)
        self.session = Session(self.db, self.home, self.result)
        key = next(iter(self.session.items))
        revision = self.session.snapshot()["items"][0]["decision"]["revision"]
        self.session.mark(dict(self.body, key=key, revision=revision, choice="delete"))
        cleanup = Cleanup(self.session, True)
        (row,) = cleanup.preview()["files"]
        meta = {"duration": 5, "streams": [{"codec_type": "video"}, {"codec_type": "audio"}]}

        def encode(args, **kw):
            os.write(int(args[-2]), b"edited")

        with (
            patch.object(quarantine.subprocess, "run", encode),
            patch.object(media, "probe", return_value=meta),
        ):
            cleanup.commit({"ticket": row["ticket"], "confirm": "APPLY"})
        if row["output"]:
            self.survivors[self.target.name] = self.root / row["output"], b"edited"
        return row["id"]

    def quarantine_pair(self, stop=None):
        self.file = self.home / "review.json"
        self.plan = ["plan", "--volume", "Test", "--out", self.file, "--goal", "1GiB"]
        self.show, self.q = ["plan", "show", self.file], ["quarantine", "--plan", self.file]
        self.prepare_pair()
        self.originals[self.proxy.name] = b"preview"
        self.survivors[self.proxy.name] = self.paired_keeper, b"preview"
        self.freeze()
        self.approve(*self.q, "--approve")
        self.recorder.start()
        self.recorder.stop = stop
        with self.recorder.watch(), redirect_stderr(io.StringIO()):
            code = 130 if stop else 0
            self.approve(*self.q, "--apply", "--approved-revision", self.rev, code=code)
            if not stop:
                self.done()
        return self.entry["id"], self.entry["paired_lrf"]["id"]

    def restore(self):
        """Restore everything that the journal offers."""
        service = self.service()
        while tickets := [row["ticket"] for row in service.preview()["history"] if "ticket" in row]:
            service.commit({"ticket": tickets[0], "confirm": "RESTORE"})

    def purge(self, run):
        service = Purge(Session.recovery(self.db, self.home, "Test"))
        body = confirmation(service.preview({"ids": [run], "goal_bytes": 0}))
        self.assertEqual(service.commit(body)["errors"], [])

    def done(self):
        """The command reports success now, so its last journal state must stay."""
        self.recorder.look()
        self.recorder.note("claim", len(self.recorder.versions) - 1)

    @contextmanager
    def killed(self, when):
        """End a command directly after a change, before anything is synced."""
        self.recorder.stop = when
        with self.assertRaises(KeyboardInterrupt):
            yield
        self.recorder.look()

    def untrue(self, entries, version, reported):
        if any(version < last for last in reported):
            return "A command reported success, but the journal has an older state."

    def content(self, path):
        return path.read_bytes() if path.is_file() else None

    def recover(self):
        journal = quarantine.Journal(self.service().session)
        records, events = journal.records(), journal.events()
        kept = {n: self.content(path) == data for n, (path, data) in self.survivors.items()}
        for name, data in self.originals.items():
            entries = [r for r in records if r["path"] == name]
            if not entries and self.content(self.root / name) != data:
                return f"{name} is not in place, and no entry knows it."
            for record in entries:
                if problem := self.untrue_entry(record, data, events[record["id"]], kept[name]):
                    return f"{name}, {record['state']}: {problem}"
        if not self.recoverable:
            return None
        for record in [r for r in records if r["state"] == "purging"]:
            missing = not any(self.files(record))
            if missing and kept[record["path"]]:
                purge.inspect_missing(self.service().session, record)
            if missing or record["purge"]["prior"] == "restored":
                return None
        self.restore()
        for record in journal.records():
            data = self.originals[record["path"]]
            if record["state"] not in quarantine.FINISHED:
                return f"The entry of {record['path']} stays {record['state']}."
            if record["state"] == "restored" and self.content(self.root / record["path"]) != data:
                return f"{record['path']} was not restored."

    def files(self, record):
        """Return the content under each name that a file in quarantine can have."""
        change = record.get("purge", {"prior": None})
        names = ["edit.mp4" if change["prior"] == "restored" else record["stored"]]
        names += [change["staged"]] if "staged" in change else []
        return [self.content(self.root / record["archive"] / n) for n in names]

    def untrue_entry(self, record, data, events, kept):
        state, live = record["state"], self.content(self.root / record["path"])
        purged = record.get("purge", {}).get("prior")
        output = record["output"] and self.content(self.root / record["output"])
        if state == "applied" and (self.files(record)[0] != data or live is not None):
            return "The original is not in quarantine."
        if state == "applied" and record["output"] and output != b"edited":
            return "The edit is not in place."
        if "restored" in (state, purged) and live != data:
            return "The original is not back."
        edit = self.root / record["archive"] / "edit.mp4"
        if state == "restored" and record["output"] and self.content(edit) != b"edited":
            return "The edit is not in quarantine."
        if "Original is restored" in events[-1]["state"] and live != data:
            return "The history says that the original is restored."
        found = [content for content in self.files(record) if content is not None]
        if state in ("purged", "missing") and found:
            return "The removed file is back."
        if live is None and not found and not kept:
            return "The original is gone, and what should stay is not there."

    def test_clip(self):
        with self.recorder.watch():
            self.quarantine()
            self.done()
        self.check()

    def test_restore(self):
        self.quarantine()
        self.recorder.start()
        with self.recorder.watch():
            with self.killed(lambda: self.target.exists()):
                self.restore()
            self.restore()
            self.done()
        self.check()

    def test_restore_without_interruption(self):
        self.quarantine()
        self.recorder.start()
        with self.recorder.watch():
            self.restore()
            self.done()
        self.check()

    def test_trim(self):
        with self.recorder.watch():
            self.quarantine((1, 3))
            self.done()
        self.check()

    def test_restore_of_a_trim(self):
        self.quarantine((1, 3))
        self.recorder.start()
        with self.recorder.watch():
            self.restore()
            self.done()
        # The next test needs this request.
        self.check(spare=["reconcile: move(vault, name, parent, path.name)"])

    def test_restore_of_a_trim_with_a_changed_edit(self):
        """The error says that the original is restored, and the history keeps this text."""
        self.quarantine((1, 3))
        edit, _ = self.survivors[self.target.name]
        self.recorder.start()
        locations = quarantine.check_locations

        def change(*args, **kw):
            locations(*args, **kw)
            if self.target.exists():
                os.utime(edit, (1, 1))

        with (
            self.recorder.watch(),
            patch.object(quarantine, "check_locations", change),
            self.assertRaisesRegex(Stale, "Original is restored"),
        ):
            self.restore()
        self.recorder.look()
        # A restore refuses the changed edit until a person has looked at it.
        self.recoverable = False
        self.check()

    def test_restore_of_a_trim_that_stopped_between_its_moves(self):
        """The drive was not asked to store the first move yet."""
        # The entry stays "prepared", which allows both places like "restoring" does.
        with self.recorder.watch():
            with self.killed(lambda: not self.target.exists()):
                self.quarantine((1, 3))
            self.restore()
            self.done()
        self.check(spare=[RESTORING])

    def test_pair(self):
        self.quarantine_pair()
        self.check()

    def test_restore_of_a_pair_that_stopped_between_its_moves(self):
        self.quarantine_pair(stop=lambda: not self.target.exists())
        with self.recorder.watch():
            self.restore()
            self.done()
        # The LRF never left its place, so there is nothing to store for it.
        self.check(spare=[RESTORING, "reconcile: store_names(parent, vault)"])

    def test_purge(self):
        run = self.quarantine()
        self.recorder.start(fresh=[self.reference])
        with self.recorder.watch():
            self.purge(run)
            self.done()
        self.check()

    def staged(self):
        return any(self.root.glob("*/*/.purge-*"))

    def test_purge_that_is_repeated(self):
        run = self.quarantine()
        self.recorder.start(fresh=[self.reference])
        with self.recorder.watch():
            with self.killed(self.staged):
                self.purge(run)
            self.purge(run)
            self.done()
        self.check()

    def test_purge_that_is_canceled(self):
        run = self.quarantine()
        self.recorder.start(fresh=[self.reference])
        with self.recorder.watch():
            with self.killed(self.staged):
                self.purge(run)
            self.restore()
            self.done()
        # The entry goes on to "restoring" at once, and that request covers this state too.
        self.check(spare=[CANCELED])

    def test_purge_that_is_canceled_twice(self):
        run = self.quarantine()
        self.recorder.start(fresh=[self.reference])
        with self.recorder.watch():
            with self.killed(self.staged):
                self.purge(run)
            # The first restore gives the file its old name in quarantine, and ends there.
            with self.killed(lambda: not self.staged()):
                self.restore()
            self.restore()
            self.done()
        self.check(spare=[CANCELED])

    def test_purge_whose_file_is_missing(self):
        run = self.quarantine()
        self.recorder.start(fresh=[self.reference])
        with self.recorder.watch():
            with self.killed(lambda: not any(self.root.glob("*/*/[.o][pr]*"))):
                self.purge(run)
            words = ("purge", run, "--volume", "Test", "--close-missing", "--apply")
            with patch.object(purge, "known_id", return_value=None):
                self.approve(*words, answers=[f"MISSING {run[:8]}"])
            self.done()
        self.check()

    def test_purge_of_a_trimmed_original(self):
        run = self.quarantine((1, 3))
        self.recorder.start(fresh=[self.reference])
        with self.recorder.watch():
            self.purge(run)
            self.done()
        # The quarantine has stored the edit already.
        self.check(spare=[BEFORE_REMOVAL])

    def test_purge_of_an_edit(self):
        run = self.quarantine((1, 3))
        self.restore()
        self.survivors[self.target.name] = self.target, self.original
        self.recorder.start()
        with self.recorder.watch():
            self.purge(run)
            self.done()
        # The restore has stored the original already.
        self.check(spare=[BEFORE_REMOVAL])

    def test_purge_of_a_pair(self):
        runs = self.quarantine_pair()
        self.recorder.start(fresh=[path for path, _ in self.survivors.values()])
        with self.recorder.watch():
            for run in runs:
                self.purge(run)
            self.done()
        self.check()

    def test_restore_of_a_pair(self):
        self.quarantine_pair()
        self.recorder.start()
        with self.recorder.watch():
            self.restore()
            self.done()
        self.check()


class ArchiveTests(PowerLoss):
    """A file that was reported is there, and a resume always completes the archive."""

    invoke = test_plans.PlanTests.invoke

    def setUp(self):
        super().setUp()
        self.dest = self.home.parent / "archive"
        self.dest.mkdir()
        uid = self.invoke("find")["items"][0]["id"]
        self.invoke("decide", uid, "--keep")
        self.args = ["archive", "--clip", uid, "--dest", self.dest, "--resume", "--apply"]
        self.copies = {f"Test/{f.name}": f.read_bytes() for f in (self.target, self.proxy)}
        self.recorder = Recorder(self.dest, self.home / "archive.sqlite")

    def untrue(self, entries, version, reported):
        """Check what the manifest says. The drive with it can have stored each line at once."""
        held = {number: (place, content) for number, place, content in entries}
        top = self.dest.stat().st_ino
        folders = {n for n, (place, _) in held.items() if place == (top, "Test")}
        for output in reported:
            place = {(folder, Path(output).name) for folder in folders}
            if not any(p in place and c[0] == self.copies[output] for p, c in held.values() if c):
                return f"{output} was reported, but it is not on the drive."

    def recover(self):
        copies = [self.dest / name for name in self.copies]
        if any(copy.exists() and not copy.read_bytes() for copy in copies):
            # A resume refuses such a file, so its content must be stored before its final name.
            return "A final name was stored before its content."
        data = self.invoke(*self.args)
        files = {f.relative_to(self.dest).as_posix(): f for f in self.dest.rglob("*")}
        for name, content in self.copies.items():
            if name not in files or files[name].read_bytes() != content:
                return f"{name} is not complete after a resume."
        if data["verified"] != len(self.copies):
            return "A copy was not verified."

    def part(self):
        return any(self.dest.rglob("*.part"))

    def test_archive(self):
        with self.recorder.watch():
            self.invoke(*self.args)
        self.check()

    def test_resume_after_an_interruption_at_each_name(self):
        """The first run ends after it created the part file, the second after the final name."""
        copied = self.dest / "Test" / self.target.name
        with self.recorder.watch():
            for when in (lambda: len(self.recorder.versions) > 2 and self.part(), copied.exists):
                self.recorder.stop = when
                self.assertEqual(self.interrupted(), 130)
                self.recorder.look()
            self.assertTrue(copied.exists())
            self.invoke(*self.args)
        self.check()

    def interrupted(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([*map(str, self.args), "--work-dir", str(self.home)])


class LinuxArchiveTests(ArchiveTests):
    """Linux skips the requests that only a Mac needs, so they must not hide a missing one."""

    def setUp(self):
        super().setUp()
        self.recorder.mac = False

    def check(self):
        self.checked = {}
        self.assertEqual(list(self.problems(self.recorder.states(mac=False))), [])
