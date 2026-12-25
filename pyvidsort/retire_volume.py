"""Let a person retire a volume whose drive is gone. Nothing here opens or moves a media file.

The volume leaves the catalog, so its folder and its list no longer stop a cleanup. Its labels,
holds and marks stay in review.sqlite. A hold or a mark that names exactly a file still protects
this file on every other volume. One that a cleanup would find only through the list of the retired
volume must move to the other clip first. Decision record 0061 has the reasons.
"""

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import sys
import time
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from pathlib import Path

from . import catalog, commands, flush, label_file, library, marks, versions
from . import quarantine as storage
from .commands import Lines
from .failures import Failures
from .holds import blockers, brief, own
from .mounts import Drives, Unanswered
from .review import (
    Blocked,
    CleanupGuards,
    Decisions,
    Files,
    Session,
    Stale,
    protected_sides,
    protection,
    still_waiting,
    tie,
    waiting,
)

TTL = 300
LISTED = 10
COLUMNS = ("number", "name", "path", "device", "inode", "twin", "files", "list", "retired")
BACKUP = "Stop all jobs and put back your backup of the work directory."
DATABASES = ("catalog.sqlite", "review.sqlite", "cleanup.sqlite", "archive.sqlite")
STOPS = [
    "find, reports and offline search no longer list its clips. This includes saved searches.",
    "Saved plans for this volume no longer work.",
]


def saved(database):
    """Return the retired volumes from an open catalog. Their protections have no end date."""
    sql = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='retired_volumes'"
    if database.rows(sql) not in ([(1,)], [[1]]):
        return []
    rows = database.rows(f"SELECT {','.join(COLUMNS)} FROM retired_volumes ORDER BY number")
    return [dict(zip(COLUMNS, row)) for row in rows]


@contextmanager
def readable(volume):
    try:
        yield
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise Stale(
            f"The entry of the retired volume {volume['name']!r} in catalog.sqlite is damaged, "
            f"so pyvidsort cannot tell what it protects. {BACKUP}"
        ) from exc


def listed(volume):
    """Return the clips that show which folders of another volume are those of a retired one."""
    with readable(volume):
        clips = json.loads(volume["list"]).items()
        return Files([(path, state) for path, states in clips for state in states])


def top_of(session):
    """Return the folder of a volume that cannot be read now, by its saved numbers."""
    root = session.root
    return {(root["device"], int(root["inode"])): session.directory}


class Found:
    """What still protects a file, and the command that ends it."""

    def __init__(self, volume, paths=(), keys=()):
        self.volume, self.paths, self.keys = volume, sorted(paths), list(keys)

    def __str__(self):
        if self.paths:
            text = "a creator decision, favorite, project hold or saved range on "
            return text + repr(self.paths[0])
        return "a saved Keep or reference mark"

    def commands(self, home):
        """Name each hold and the command that ends it.

        If the drive came back and was scanned, a hold can be on a clip of the new list.
        """
        place = commands.place(home)
        if not self.paths:
            return marks.blockers(home, self.volume, self.keys)
        listed = own(home, self.volume, *self.paths)
        earlier = blockers(home, self.volume, *self.paths, place=place)
        # Nothing may follow a command on its line.
        text = listed + Lines("", "") + earlier if listed and earlier else listed or earlier
        return text + commands.placeholder(place) if text else ""


def is_number(text):
    return str(text).isdecimal()


def three(state):
    """Return the number, size and time of a file. A new mount and a move keep them."""
    return tuple(state[1:4])


class Kept:
    """The files that the holds and marks of a retired volume name."""

    def __init__(self, db, volume, mark_keys, rows=None):
        self.volume, self.marks = volume, mark_keys
        self.states, self.unknown, self.damaged = defaultdict(set), [], []
        self.paths, self.names, self.tops = defaultdict(set), defaultdict(set), defaultdict(set)
        with readable(volume):
            listed = {
                catalog.name_key(path): [tuple(state) for state in states]
                for path, states in json.loads(volume["files"]).items()
            }
        rows = library.held_rows(db, volume["name"]) if rows is None else rows
        for path, uid, folder, stamp in rows:
            self.paths[catalog.side_key(path)].add(path)
            self.names[catalog.side_key(path.rpartition("/")[2])].add(path)
            # A hold can be from an earlier folder of the volume.
            self.tops[path] |= {int(top) for top in (volume["inode"], folder) if is_number(top)}
            for state in listed.get(catalog.name_key(path), ()):
                self.states[state].add(path)
            state = catalog.saved_stamp(stamp)
            if state:
                self.states[three(state)].add(path)
            elif stamp is None:
                self.unknown.append((path, uid))
            else:
                self.damaged.append(path)
        self.numbers = defaultdict(set)
        for state, paths in self.states.items():
            self.numbers[state[0]] |= paths

    def by_state(self, state):
        """Return the held paths whose hold names this state of a file."""
        found = set(self.states.get(three(state), ()))
        if len(state) == 6:
            text = json.dumps([self.volume["device"], *state[1:]])
            # Labels of an earlier pyvidsort have no saved state. Only their ID names it.
            found.update(
                path
                for path, uid in self.unknown
                if library.clip_id(self.volume, path, text) == uid
            )
        return found

    def exact(self, files):
        """Look for a hold or a mark that names one of these files, whatever its path is."""
        paths = set().union(*(self.by_state(state) for _, state in files))
        keys = [key for _, state in files for key in self.marks.get(three(state), ())]
        if paths or keys:
            return Found(self.volume["name"], paths, dict.fromkeys(keys))
        return None

    def near(self, files):
        """Say whether these files have the state, name or number of a held one, as on() needs."""
        path, state = files[0]
        name = catalog.side_key(path.rpartition("/")[2])
        return bool(self.exact(files) or self.names.get(name) or self.numbers.get(state[1]))

    def by_place(self, state, session, path, chain, ties, answers):
        """Yield the held paths that can be this file, also if it has changed since the hold.

        The name of a volume says nothing here, because a later one can have it. A held path is the
        same place if the folder of the retired volume is among the parents of the file, or if an
        unchanged clip shows that two folders are the same. A file that was edited in place keeps
        its number, also under a new name.
        """
        path, number = str(path), state[1]
        folder, _, name = path.rpartition("/")
        named = self.names.get(catalog.side_key(name), set())
        numbered = self.numbers.get(number, set())
        for (device, inode), top in chain.items():
            try:
                below = (session.directory / path).relative_to(top).as_posix()
            except ValueError:
                continue
            here = {
                held
                for held in self.paths.get(catalog.side_key(below), ())
                if inode in self.tops[held]
                and (not answers or catalog.same_place(top, below, held))
            }
            if device == self.volume["device"]:
                yield from here
                yield from (held for held in numbered if inode in self.tops[held])
            else:
                # Many cards have equal folder numbers and names. An equal file number is too much.
                yield from here & numbered
        yield from (held for held in named if tie(folder, held.rpartition("/")[0]) in ties)
        if ties:
            yield from numbered
        if session.root["device"] == self.volume["device"]:
            yield from named & numbered
        if self.volume["twin"] == session.root["name"]:
            for held in self.paths.get(catalog.side_key(path), ()):
                if not answers or catalog.same_place(session.directory, path, held):
                    yield held

    def on(self, files, session, path, chain, ties, answers=True):
        """Say what protects the files of a clip, or return None.

        The chain has the folders above the file by number. Spellings of a path are compared on the
        drive. If that one does not answer, they count as the same path.
        """
        if self.damaged:
            raise Stale(
                f"The saved state of the hold on {self.damaged[0]!r} of the retired volume "
                f"{self.volume['name']!r} is damaged, so this file could be the one it protects. "
                f"{library.RESTORE}."
            )
        found = self.exact(files)
        if not found:
            state = files[0][1]
            paths = set(self.by_place(state, session, path, chain, ties, answers))
            found = Found(self.volume["name"], paths) if paths else None
        if found and session.root["name"] == self.volume["name"]:
            # The volume checks the holds at this path by itself.
            key = catalog.name_key(str(path))
            paths = [held for held in found.paths if catalog.name_key(held) != key]
            found = Found(found.volume, paths, found.keys) if paths or found.keys else None
        return found


@contextmanager
def locked(home):
    """Keep every other job out. The caller gets the open catalog."""
    with (home / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Stale("This catalog is busy. Wait for the current job.") from exc
        with closing(catalog.connect(home)) as index:
            yield index


def check_databases(home):
    """Refuse to change anything if a database is damaged. A normal read can miss that."""
    for name in DATABASES:
        path = home / name
        if not path.exists():
            continue
        try:
            with closing(storage.read_journal(path)) as db:
                good = db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
        except sqlite3.DatabaseError as exc:
            if not str(exc).endswith(flush.DAMAGED):
                raise
            good = False
        if not good:
            raise Stale(f"{name} is damaged, so no volume can be retired. {BACKUP}")


def damaged_list(volume, path):
    return Stale(
        f"The list has a damaged entry for {path!r} on volume {volume!r}, so pyvidsort cannot tell "
        f"what it protects. If you can connect the drive, scan this volume again. If not: {BACKUP}"
    )


def files_of(volume, clip):
    """Return the clip and its LRF file, each with its path and state."""
    state = catalog.saved_stamp(clip["stamp"])
    try:
        lrf = catalog.saved_lrf(clip["lrf"])
    except ValueError:
        state = None
    if state is None:
        raise damaged_list(volume, clip["path"])
    return marks.with_lrf(clip["path"], state, lrf)


def clips_of(index, volume):
    sql = "SELECT * FROM clips WHERE root=? ORDER BY path"
    return [(clip, files_of(volume, clip)) for clip in index.execute(sql, (volume,)).fetchall()]


def held_there(root):
    """Return the number of a folder that the drive shows now. Not every error means it is gone."""
    try:
        info = os.stat(root)
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not stat.S_ISDIR(info.st_mode) or not os.access(root, os.R_OK | os.X_OK):
        raise PermissionError
    return info.st_dev, info.st_ino


def look(home, root, clips, drives):
    """Say what is at the saved folder now, and give a reason and advice if this stops the end."""
    path, place = Path(root["path"]), commands.place(home)
    volume = commands.option("--volume", root["name"])
    deep = ["-r"] if any("/" in clip["path"] for clip, _ in clips) else []
    scan = commands.command("scan", root["path"], *deep, *volume, "--confirm-root", *place)

    def tell():
        waiting(root)

    try:
        if drives.is_near(path):
            found = held_there(path)
        else:
            found = drives.numbers(path, certain=True, tell=tell)
        if found is None:
            return "missing", None
        if found == (root["device"], int(root["inode"])):
            return "connected", None
        for _, files in clips:
            name, state = files[0]
            now = drives.state(path / name, tell=tell)
            if now and now[1:3] == state[2:4]:
                reason = (
                    f"The folder {root['path']!r} has another number now, but it still has clips "
                    f"of this volume, for example {name!r}. So its drive or a copy of it is "
                    "connected."
                )
                return "same clips", (reason, f"Scan it again instead: {scan}")
        return "other folder", None
    except PermissionError:
        return "unreadable", (
            f"The folder {root['path']!r} is there, but pyvidsort cannot read it.",
            "Check its access rights, then repeat this command.",
        )
    except Unanswered as exc:
        return "silent", (
            f"The folder {root['path']!r} cannot be checked: {exc}. It can still be there.",
            "Connect the drive again or eject it, then repeat this command.",
        )


def journal_keys(home, name):
    """Return the volume keys of a name in the journal, also those of an earlier place."""
    path = home / "cleanup.sqlite"
    if not path.exists():
        return []
    with closing(storage.read_journal(path)) as db:
        if not catalog.has_table(db, "operations"):
            return []
        db.text_factory = bytes
        rows = [row[0] for row in db.execute("SELECT DISTINCT volume FROM operations")]
    found = []
    for raw in rows:
        try:
            key = raw.decode()
            fields = json.loads(key)
            good = len(fields) == 4 and all(isinstance(text, str) for text in fields[:2])
        except (ValueError, TypeError, AttributeError, RecursionError):
            good = False
        if not good:
            raise Stale(
                "An entry of the recovery journal does not say its volume any more. It can belong "
                f"to {name!r} and have a file in quarantine. {BACKUP}"
            )
        if fields[0] == name:
            found.append(key)
    return found


def open_entries(home, name):
    """Yield why entries of the recovery journal stop the end, and what to do."""
    place, volume = commands.place(home), commands.option("--volume", name)
    history = commands.command("restore", *volume, "--history", *place)
    for key in journal_keys(home, name):
        records = list(storage.operations(home / "cleanup.sqlite", key))
        for record in storage.damaged_dependencies(records):
            yield "damaged journal entry", record["path"], record["damaged"], history
        for record in records:
            if record.get("damaged") or record["state"] in storage.FINISHED:
                continue
            purging = record["state"] == "purging"
            cause = "unfinished purge" if purging else "pending quarantine"
            text = "has an unfinished purge" if purging else "is still in quarantine"
            yield (
                cause,
                record["path"],
                f"{record['path']!r} {text}, and only this volume can restore it.",
                "Connect the drive. Then look at the entry and restore the clip: " + history,
            )


def open_archives(home, name, drives):
    """Yield why copies from this volume are not finished, and what to do."""
    path = home / "archive.sqlite"
    if not path.exists():
        return
    with closing(storage.read_journal(path)) as db:
        if not catalog.has_table(db, "transfers"):
            return
        rows = db.execute("SELECT CAST(target AS BLOB),CAST(data AS BLOB) FROM transfers")
        rows = rows.fetchall()
    for target, data in rows:
        try:
            folder, _, output = json.loads(target)
            record = json.loads(data)
            volume, source = record["entry"]["volume"], record["entry"]["source"]
            temp = Path(folder) / Path(output).parent / storage.component(record["temp"])
        except (ValueError, TypeError, LookupError, AttributeError, RecursionError) as exc:
            raise Stale(
                "archive.sqlite has a damaged entry, so pyvidsort cannot tell whether a copy from "
                f"{name!r} is unfinished. {BACKUP}"
            ) from exc
        if volume != name or record.get("published"):
            continue
        try:
            there = drives.numbers(Path(folder), certain=True, tell=still_waiting)
            left = there and drives.numbers(temp, certain=True, tell=still_waiting)
        except Unanswered:
            there = None
        copy = f"The copy of {source!r} to {folder!r}"
        if there is None:
            reason = f"{copy} may not be finished, and this folder cannot be checked."
            advice = "Connect the archive drive, then repeat this command."
        elif left:
            reason = f"{copy} is not finished."
            advice = (
                "Connect the drive of this volume and repeat the archive command with --resume. "
                f"Without that drive, delete the part that was copied: {str(temp)!r}"
            )
        else:
            continue
        yield "unfinished archive", source, reason, advice


def same_root(first, second):
    return [first[k] for k in ("device", "inode")] == [second[k] for k in ("device", "inode")]


class Others:
    """What the retired volume protects on the other volumes."""

    def __init__(self, index, home, root, kept, state, drives):
        self.index, self.home, self.root, self.kept = index, home, root, kept
        self.drives, self.silent = drives, None
        self.connected = state == "connected"
        self.names = kept.names
        self.twin, self.stay, self.move, self.similar = None, [], [], []
        sql = "SELECT * FROM roots WHERE name<>? ORDER BY name"
        self.roots = [dict(row) for row in index.execute(sql, (root["name"],))]
        self.guards = {}
        for other in self.roots:
            guards = CleanupGuards(Session.recovery(index, home, other["name"]))
            guards.refresh()
            self.guards[other["name"]] = guards
        self.find_twin()
        for other in self.roots:
            self.compare(other)

    def find_twin(self):
        """Find a complete volume that is the same top folder. The numbers alone do not show it."""
        for other in self.roots:
            if not other["complete"] or not same_root(self.root, other):
                continue
            if self.connected:
                try:
                    path = Path(other["path"])
                    now = self.drives.numbers(path, certain=True, tell=still_waiting)
                except Unanswered as exc:
                    self.silent = self.silent or (other, exc)
                    continue
                same = now == (other["device"], int(other["inode"]))
            else:
                # The next drive can get equal numbers. An unchanged clip shows that it is the same.
                same = ((), ()) in self.guards[other["name"]].ties(self.root["name"])
            if same:
                self.twin = other["name"]
                return

    def compare(self, other):
        volume, place = other["name"], commands.place(self.home)
        ties = self.guards[volume].ties(self.root["name"])
        own = {catalog.name_key(path) for path in library.held_paths(self.home, volume)}
        first = len(self.move)
        for uid, files in every_clip(self.index, self.home, other):
            path, state = files[0]
            item = {"volume": volume, "path": path, "id": uid}
            session = self.guards[volume].session
            if self.kept.exact(files):
                self.stay.append(item)
                continue
            folder, _, name = path.rpartition("/")
            key = catalog.name_key(path)
            named = self.names.get(catalog.side_key(name), set())
            # A file that was edited in place keeps its number, also under a new name.
            numbered = self.kept.numbers.get(state[1], set())
            similar = None
            for held in sorted(named | numbered):
                if volume == self.twin and catalog.name_key(held) == key:
                    self.stay.append(item)
                    break
                if key in own:
                    break  # It has a hold of its own.
                there = held.rpartition("/")[0]
                numbers = {s[0] for s, paths in self.kept.states.items() if held in paths}
                item = {**item, "held_path": held}
                if (
                    held in named
                    and tie(folder, there) in ties
                    or state[1] in numbers
                    and (ties or volume == self.twin)
                ):
                    words = ("decide", uid, "--protect")
                    if uid is None:
                        words = ("restore", *commands.option("--volume", volume))
                    self.move.append({**item, "command": commands.command(*words, *place)})
                    break
                if self.kept.on(files, session, path, top_of(session), ties, False):
                    self.stay.append(item)
                    break
                similar = similar or (item if state[1] in numbers else None)
            else:
                if similar:
                    self.similar.append(similar)
        if self.move[first:]:
            # Only the advice needs the drive. None means that it did not answer.
            online = self.drives.connected([other], still_waiting)[volume]
            for item in self.move[first:]:
                item["online"] = online


def protected_by_hold(index, home, db, volume, uid, drives=None):
    """Return the clips that this one hold protects because its volume was retired.

    The name can have a new list now. The hold still counts for other volumes and other paths.
    """
    decisions = [entry for entry in library.held_rows(db, volume) if entry[1] == uid]
    every = [Kept(db, dict(row), {}, decisions) for row in catalog.retirements(index, volume)]
    found, drives = {}, drives or Drives(home)
    for other in index.execute("SELECT * FROM roots ORDER BY name").fetchall():
        own = {catalog.name_key(path) for path in library.held_paths(home, other["name"])}
        session = Session.recovery(index, home, other["name"])
        guards = CleanupGuards(session, drives=drives)
        guards.refresh()
        for clip_id, files in every_clip(index, home, other):
            path = files[0][0]
            for kept in every:
                if not kept.near(files):
                    continue
                answers = bool(drives.connected([other], still_waiting)[other["name"]])
                chain = {**top_of(session), **(guards.chain(path) if answers else {})}
                ties = guards.ties_with(listed(kept.volume))
                if not kept.on(files, session, path, chain, ties, answers):
                    continue
                try:
                    is_copy = guards.came_back(kept.volume, files)
                except Stale:
                    is_copy = False  # A silent drive or damaged data. A cleanup refuses then too.
                if not is_copy:
                    found[other["name"], path, clip_id] = {
                        "volume": other["name"],
                        "path": path,
                        "id": clip_id,
                        "held": catalog.name_key(path) in own,
                    }
    return list(found.values())


def handed_on(guards, clips, connected):
    """Return the clips of a volume that earlier retired ones protect, and what to save for them.

    This volume is the last one that lists the present state of these files, and it can be the last
    link between two folders. So each earlier retirement takes over both before the list goes.
    """
    session, found, changed, chains = guards.session, [], {}, {}
    for volume in guards.retired():
        kept, ties = guards.kept(volume), guards.retired_ties(volume)
        with readable(volume):
            files, known = json.loads(volume["files"]), json.loads(volume["list"])
        same = [pair for pair, in_place in ties.items() if in_place]
        for clip, states in clips:
            path = clip["path"]
            folder = path.rpartition("/")[0]
            if folder not in chains:
                live = guards.chain(folder) if connected else {}
                chains[folder] = {**top_of(session), **live}
            chain = chains[folder]
            above = chain.get((volume["device"], int(volume["inode"])))
            hold = kept.on(states, session, path, chain, ties, connected)
            held = set(hold.paths) if hold else set()
            same_drive = session.root["device"] == volume["device"]
            if hold is None and above is None and not connected and same_drive:
                # Nobody can look at the folders above any more. In doubt, it is the same file.
                name = catalog.side_key(path.rpartition("/")[2])
                held = kept.names.get(name, set()) | kept.numbers.get(states[0][1][1], set())
            if hold or held:
                found.append({"volume": volume["name"], "path": path, "held": sorted(held)})
            for one in held:
                saved = files.setdefault(one, [])
                for _, state in states:
                    if list(three(state)) not in saved:
                        saved.append(list(three(state)))
            places = set()
            if above is not None:
                places.add((session.directory / path).relative_to(above).as_posix())
            for here, there in same:
                parts = tuple(path.split("/"))
                if parts[: len(here)] == here:
                    places.add("/".join((*there, *parts[len(here) :])))
            for place in places:
                saved = known.setdefault(place, [])
                if (state := states[0][1][1:]) not in saved:
                    saved.append(state)
        changed[volume["number"]] = json.dumps(files), json.dumps(known)
    return found, changed


def name_in_use(home, name, exc):
    """Refuse the name of a retired volume for another folder until the person confirms it."""
    held = len(library.held_paths(home, name))
    return Blocked(
        f"{exc} Volume {name!r} was retired, and its labels stay with this name. If this is the "
        "same drive at another place, use --confirm-root. For any other folder, choose a new name. "
        f"Clips with a hold: {held}. After a scan with --confirm-root, these holds still protect "
        "the same files.",
        cause="moved",
        labeled=None,
        unchecked=None,
    )


def left_behind(home, index, name):
    """Return the held paths of a retired name that the new list of this name does not have."""
    rows = index.execute("SELECT path FROM clips WHERE root=?", (name,))
    listed_paths = {catalog.name_key(path) for (path,) in rows}
    held = library.held_paths(home, name)
    return sorted(path for path in held if catalog.name_key(path) not in listed_paths)


def describe_left(report, place=()):
    """Say which holds of a retired volume are not on a clip of the new list. Empty without any."""
    paths = report.get("retired_holds")
    if not paths:
        return []
    text = "was retired before. Holds from that time are not on a clip of this list"
    return [
        f"Volume {report['volume']!r} {text}: {versions.names(paths)}.",
        "They still protect the same files.",
        f"To list them: {commands.history(report['volume'], place=place)}",
    ]


def every_clip(index, home, root):
    """Yield the ID and the files of each clip in the list, and without an ID, in quarantine."""
    for clip, files in clips_of(index, root["name"]):
        yield library.clip_id(root, clip["path"], clip["stamp"]), files
    for record in storage.operations(home / "cleanup.sqlite", storage.journal_volume(root)):
        if record["state"] not in storage.FINISHED and not record.get("damaged"):
            yield (
                None,
                marks.with_lrf(record["path"], record["original"][:4], record.get("companion")),
            )


def count(clips, index, db, root, marked):
    """Count the clips of the list by what protects them."""
    data = {
        uid: labels
        for uid, labels in db.execute(
            "SELECT id,CAST(data AS BLOB) FROM library WHERE volume=?", (root["name"],)
        )
    }
    others = {
        size for (size,) in index.execute("SELECT size FROM clips WHERE root<>?", (root["name"],))
    }
    found, listed = Counter(), set()
    for clip, files in clips:
        uid = library.clip_id(root, clip["path"], clip["stamp"])
        listed.add(uid)
        labels = library.saved_labels(data[uid]) if uid in data else library.EMPTY
        held = library.held(labels)
        on_card = bool(protection(clip))
        mark = any(three(state) in marked for _, state in files)
        found["clips"] += 1
        found["bytes"] += clip["size"]
        found["protected_clips"] += held or on_card or mark
        found["keep"] += labels["choice"] == "keep"
        found["protect"] += labels["choice"] == "protected"
        found["later"] += labels["choice"] == "later"
        found["favorite"] += bool(labels["favorite"])
        found["project_hold"] += bool(labels["project_hold"])
        found["saved_ranges"] += bool(labels["range_hold"])
        found["protected_by_scan"] += on_card
        found["labeled"] += labels != library.EMPTY
        found["possible_last_copy"] += clip["size"] not in others
    names = (
        *("clips", "bytes", "protected_clips", "keep", "protect", "later", "favorite"),
        *("project_hold", "saved_ranges", "protected_by_scan", "labeled", "possible_last_copy"),
    )
    earlier = {uid for _, uid, *_ in library.held_rows(db, root["name"])} - listed
    return {**{name: found[name] for name in names}, "earlier_holds": len(earlier)}


def unknown(index, home, name):
    before = catalog.retired(index, name)
    if before:
        history = commands.history(name, place=commands.place(home))
        text = f"Volume {name!r} was retired on {before['retired']} UTC already. Its labels stay."
        lines = Lines(f"{text} To list its earlier clips:", f"  {history}")
    else:
        stats = commands.command("catalog", "stats", *commands.place(home))
        lines = Lines(f"Unknown volume {name!r}. To list the volumes:", f"  {stats}")
    return Stale(lines + commands.placeholder(commands.place(home)))


def fingerprint(index, db, name):
    """Return a value that changes with everything that the person approves."""
    text = hashlib.sha256()
    for source, sql, values in (
        (index, "SELECT * FROM roots ORDER BY name", ()),
        (index, "SELECT * FROM retired_volumes ORDER BY number", ()),
        (index, "SELECT root,path,stamp,protections,companions,lrf FROM clips ORDER BY 1,2", ()),
        (db, "SELECT id,path,revision,held,data FROM library WHERE volume=? ORDER BY id", (name,)),
        (db, "SELECT segment,MAX(revision) FROM marks GROUP BY segment ORDER BY segment", ()),
    ):
        if "retired_volumes" in sql and not catalog.has_table(index, "retired_volumes"):
            continue
        for row in source.execute(sql, values):
            text.update(repr(tuple(row)).encode(errors="surrogatepass"))
    return text.hexdigest()


def snapshot(clips, held):
    """Save the state of each held clip and of its LRF, for holds that do not name it."""
    keys = {catalog.name_key(path) for path in held}
    return {
        clip["path"]: [three(state) for _, state in files]
        for clip, files in clips
        if catalog.name_key(clip["path"]) in keys
    }


def inspect(index, home, name):
    """Collect what the end changes, and every reason against it. This only looks.

    Return the report, the fingerprint of the state, and what to save.
    """
    row = index.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    if not row:
        raise unknown(index, home, name)
    check_databases(home)
    label_file.check(home)
    root = dict(row)
    clips = clips_of(index, name)
    Decisions(home)
    with library.connect(home) as db:
        damaged = sorted(library.damaged_paths(home, name))
        if damaged:
            raise Stale(library.damaged_labels(damaged))
        sides = protected_sides(db, name)
        held = {path for path, *_ in library.held_rows(db, name)}
        files = snapshot(clips, held)
        volume = {**root, "number": 0, "twin": None, "files": json.dumps(files)}
        volume["list"] = json.dumps({clip["path"]: [own[0][1][1:]] for clip, own in clips})
        # Any volume can read the marks of this one.
        guards = CleanupGuards(Session.recovery(index, home, name))
        guards.refresh()
        marked = guards.mark_keys(name)
        kept = Kept(db, volume, marked)
        if kept.damaged:
            raise Stale(
                f"The saved state of the hold on {kept.damaged[0]!r} is damaged, so pyvidsort "
                f"cannot tell which file it protects. {library.RESTORE}."
            )
        blocked = []

        def stop(cause, reason, advice, path=None):
            blocked.append({"cause": cause, "path": path, "reason": reason, "next": advice})

        # One pass of checks waits only once for a drive that does not answer.
        drives = Drives(home)
        state, problem = look(home, root, clips, drives)
        if problem:
            stop(state, *problem)
        others = Others(index, home, root, kept, state, drives)
        if state == "connected" and not others.twin and others.silent:
            other, why = others.silent
            stop(
                "silent",
                f"Volume {other['name']!r} can be another name of the same folder, but its folder "
                f"{other['path']!r} cannot be checked: {why}.",
                "Connect the drive of that volume again, then repeat this command.",
            )
        elif state == "connected" and not others.twin:
            stop(
                state,
                f"Its folder {root['path']!r} is connected, so the volume is not gone.",
                "Leave it in the catalog, or disconnect the drive first. Only a second name of the "
                "same top folder can be retired while it is connected, after a complete scan under "
                "the name that stays.",
            )
        archives = open_archives(home, name, drives)
        for cause, path, reason, advice in (*open_entries(home, name), *archives):
            stop(cause, reason, advice, path)
        for item in others.move:
            what = "in quarantine from" if item["id"] is None else "in the list as"
            stop(
                "protection",
                f"A hold of this volume on {item['held_path']!r} also protects a clip that is "
                f"{what} {item['path']!r} of volume {item['volume']!r}. The files differ, so this "
                "would end.",
                {
                    True: "First ",
                    False: "Connect the drive of that volume. Then ",
                    None: "That volume did not answer. Connect its drive again. Then ",
                }[item["online"]]
                + ("restore it: " if item["id"] is None else "protect that clip itself: ")
                + item["command"],
                item["path"],
            )
        earlier, changed = handed_on(guards, clips, state == "connected")
        roles = Counter(role for _, _, role, *_ in sides)
        report = {
            "volume": name,
            "folder": root["path"],
            "folder_state": state,
            "last_scan_utc": catalog.last_scan(index, name),
            "scan_complete": bool(root["complete"]),
            **count(clips, index, db, root, marked),
            "keep_marks": roles["Keep"],
            "reference_marks": roles["reference"],
            "same_folder_as": others.twin,
            "still_protects": others.stay,
            "similar_clips": others.similar,
            "protected_by_retired": earlier,
            "stops_working": STOPS,
            "blocked": blocked,
        }
        return report, fingerprint(index, db, name), (volume["files"], volume["list"], changed)


def names(items):
    text = ", ".join(f"{brief(i['path'])} of {brief(i['volume'])}" for i in items[:LISTED])
    return text + (f" and {len(items) - LISTED} more" if items[LISTED:] else "")


def show(report):
    """Print the preview."""
    folders = {
        "missing": "not there now",
        "other folder": "another folder is there now",
        "connected": "connected",
        "same clips": "there, with another number",
        "silent": "does not answer",
        "unreadable": "cannot be read",
    }
    scanned = report["last_scan_utc"]
    print(f"Volume {brief(report['volume'])} · retire · no media file is opened, moved or removed")
    print(f"  Folder: {brief(report['folder'])}, {folders[report['folder_state']]}")
    print("  Last complete scan:", f"{scanned} UTC" if scanned else "time unknown")
    if not report["scan_complete"]:
        print("  The latest scan did not finish, so this list can be incomplete.")
    print(f"  Clips: {report['clips']:,}, {report['bytes']:,} bytes")
    print(f"  Protected from cleanup: {report['protected_clips']:,}")
    print(
        f"    Keep {report['keep']:,} · Protect {report['protect']:,} · Later {report['later']:,} · "
        f"favorite {report['favorite']:,} · project hold {report['project_hold']:,} · saved ranges "
        f"{report['saved_ranges']:,} · by the scan {report['protected_by_scan']:,}"
    )
    print(
        f"  Segment marks: {report['keep_marks']:,} Keep · {report['reference_marks']:,} reference"
    )
    if report["earlier_holds"]:
        print(f"  Earlier clip versions with a hold: {report['earlier_holds']:,}")
    print(
        f"  Possibly the last known copy: {report['possible_last_copy']:,}. No other volume lists a "
        "clip of the same size. The content of the others was not compared."
    )
    print("If you retire this volume:")
    print("  It no longer blocks the cleanup of other volumes.")
    for line in report["stops_working"]:
        print("  " + line)
    print(
        f"  Labels, choices and holds stay in review.sqlite. Clips with them: "
        f"{report['labeled']:,}. If "
        "the drive comes back, scan it under the same name to find them again."
    )
    if report["protected_by_scan"]:
        print(
            "  Protections by the scan, for example for a .keep file or a camera card folder, end "
            f"with the list. Clips with them: {report['protected_by_scan']:,}. For the same clip in "
            "another volume, only the scan of that volume counts."
        )
    if report["same_folder_as"]:
        print(
            f"  {brief(report['same_folder_as'])} is the same folder. The holds of this volume also "
            "count there, by path."
        )
    if report["still_protects"]:
        print(f"  It still protects the same files: {names(report['still_protects'])}")
        if any(i["volume"] != report["same_folder_as"] for i in report["still_protects"]):
            print("  Before you edit such a file, protect it under the name that stays.")
    if report["protected_by_retired"]:
        text = ", ".join(
            f"{brief(i['path'])} (by {brief(i['volume'])})"
            for i in report["protected_by_retired"][:LISTED]
        )
        more = len(report["protected_by_retired"]) - LISTED
        print(
            "  Volumes that you retired before protect clips of this one, and this stays: "
            + text
            + (f" and {more} more" if more > 0 else "")
        )
    if report["similar_clips"]:
        print(
            "  Check these clips first. They have the file number of a held clip, but nothing "
            f"shows that they are the same recording, so no hold counts for them: "
            f"{names(report['similar_clips'])}"
        )
        print(
            "  To keep one, find its clip ID with",
            commands.command("find"),
            "and then run:",
            commands.command("decide", "ID", "--protect"),
        )
    if not report["blocked"] and not report["same_folder_as"]:
        print("  If the drive is connected at another place, scan it with --confirm-root instead.")
    for item in report["blocked"][:LISTED]:
        print("Not possible yet.", item["reason"])
        print(" ", item["next"])
    if report["blocked"][LISTED:]:
        print(f"{len(report['blocked']) - LISTED} more reasons. --json lists them all.")


def stands_for(name, place):
    """Explain the NAME in the printed commands. Empty if they show each real name."""
    volume = "" if name.isprintable() else Lines("", commands.VOLUME_NAME)
    return (volume + commands.placeholder(place)).strip()


def phrase_for(name):
    return "RETIRE " + (name if name.isprintable() and name == name.strip() else "VOLUME")


def save(index, home, report, saved_files, unstored):
    """Take the volume out of the catalog in a single step."""
    files, listing, changed = saved_files
    name = report["volume"]
    root = index.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    # The list is the last evidence of some labels and failures, so save it before the list goes.
    # Without the last step, both are only extra evidence.
    versions.note(home, index, root, unstored)
    Failures(index, name)
    with index:
        index.execute("BEGIN IMMEDIATE")
        now = index.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
        if now is None or tuple(now) != tuple(root):
            raise Stale("The volume changed. Preview again.")
        index.execute(catalog.RETIRED_TABLE)
        index.execute(
            """INSERT INTO retired_volumes
               (name,path,device,inode,generation,refresh,clips,scanned,twin,files,list)
               SELECT name,path,device,inode,generation,refresh,?,?,?,?,? FROM roots WHERE name=?""",
            (
                report["clips"],
                report["last_scan_utc"],
                report["same_folder_as"],
                files,
                listing,
                name,
            ),
        )
        for number, (states, known) in changed.items():
            sql = "UPDATE retired_volumes SET files=?,list=? WHERE number=?"
            index.execute(sql, (states, known, number))
        for table in ("clips", "signatures", "incomplete", "last_scans"):
            if catalog.has_table(index, table):
                index.execute(f"DELETE FROM {table} WHERE root=?", (name,))
        index.execute("DELETE FROM roots WHERE name=?", (name,))
    try:
        flush.store_folder((home / "catalog.sqlite").resolve().parent)
    except OSError:
        unstored.append(flush.UNSTORED)


def terminal(args):
    """Show what the end of a volume changes. With --apply, do it after a typed phrase."""
    if args.redact:
        raise ValueError(
            "A preview without names cannot be checked. Use --json for a private preview."
        )
    if args.apply and (args.json or not sys.stdin.isatty() or not sys.stdout.isatty()):
        raise ValueError("Use an interactive terminal for --apply, without --json.")
    home, name = args.work_dir.expanduser().resolve(), args.volume
    with locked(home) as index:
        approved = inspect(index, home, name)
    report, *_ = approved
    if args.json:
        status = "partial" if report["blocked"] else "ok"
        print(json.dumps({"schema": 1, "command": "catalog", "status": status, **report}))
        return int(bool(report["blocked"]))
    show(report)
    explained = stands_for(name, commands.place(home))
    if report["blocked"] or not args.apply:
        if not report["blocked"]:
            words = ("catalog", "retire", *commands.option("--volume", name), "--apply")
            print("To retire it:", commands.command(*words, *commands.place(home)))
        if explained:
            print(explained)
        return int(bool(report["blocked"]))
    started, phrase = time.monotonic(), phrase_for(name)
    try:
        answer = input(f"Take this volume out of the catalog · type {phrase} > ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer != phrase:
        wrong = "The phrase did not match, so the volume was not retired. Run the command again."
        print(wrong if answer else "Cancelled.")
        return 1
    if time.monotonic() - started >= TTL:
        raise Stale("Confirmation expired. Preview again.")
    unstored = []
    with locked(home) as index:
        if inspect(index, home, name) != approved:
            raise Stale("The volume, its labels or its drive changed. Preview again.")
        save(index, home, report, approved[2], unstored)
    print("Retired. No media file was opened, moved or removed.")
    for text in dict.fromkeys(unstored):
        print(text)
    print("To list its labels:", commands.history(name, place=commands.place(home)))
    return int(bool(unstored))
