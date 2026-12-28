"""Local decisions tied to the exact observations a reviewer saw."""

import errno
import hashlib
import json
import math
import secrets
import sqlite3
import sys
import weakref
from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
from functools import cached_property
from pathlib import Path

from . import catalog, commands, flush, media
from .commands import Lines, exact, option
from .mounts import Drives, Unanswered
from .resources import catalog_job


class Stale(ValueError):
    """The session no longer describes the files or the current decision."""


class Blocked(Stale):
    """A refusal that lists what blocks the work. JSON reports include the details."""

    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


class Unreachable(Blocked):
    """A volume does not answer now. Only this kind of Blocked can end by itself."""


def why_unread(exc):
    """Say in plain words why a file cannot be opened as the last scan saved it."""
    if isinstance(exc, FileNotFoundError):
        return "is missing."
    if isinstance(exc, PermissionError):
        return "cannot be read, because you have no access to it."
    if exc.errno == errno.ELOOP:
        return "is a link now, or it is in a linked folder."
    if exc.errno is None:
        return "changed after the last scan."
    return f"cannot be read: {exc.strerror}."


@contextmanager
def reading(session, clip, file, role, advice=None):
    """Name the clip and the file if a cleanup check cannot read what the last scan saved."""
    try:
        yield
    except OSError as exc:
        # A lost drive must not look like a changed file.
        session.check_volume()
        clip, file = str(clip), str(file)
        if not advice:
            advice = f"Scan volume {session.root['name']!r} again, then "
            if isinstance(exc, PermissionError):
                advice = "Give yourself read access to it. " + advice
            if file == clip:
                advice += "review the clip again."
            else:
                advice += (
                    "make a new plan. If that plan names a mark, end it and review the clip again."
                )
        lead = "" if file == clip else f"{clip!r} cannot move now. {role} "
        raise Blocked(
            f"{lead}{file!r} {why_unread(exc)} {advice}", cause="file", path=clip, file=file
        ) from exc


RECONNECT = "Connect it again, then repeat this step."
WAY_OUT = (
    " If you can never connect it again, disconnect it from your computer, then take its volume "
    "out of the catalog. Its holds and marks still protect the same files then."
)


def no_answer(root, reason, exc, step=RECONNECT + WAY_OUT, home=None):
    """Refuse because nobody can tell now what the folder of another volume holds.

    With the way out, print its command. It names the work folder if the caller gives that.
    """
    text = (
        f"{reason} Its folder {root['path']!r} cannot be checked: {exc}. {step} See 'Other drives "
        "and network shares' in the cleanup guide."
    )
    if WAY_OUT in step:
        place = commands.place(home) if home else []
        words = "catalog", "retire", *option("--volume", root["name"]), "--preview", *place
        text = Lines(text, "To see what that changes:", "  " + commands.command(*words))
        text += commands.placeholder(place)
        if not root["name"].isprintable():
            text += Lines("", commands.VOLUME_NAME)
    return Unreachable(
        text,
        cause="unreachable",
        volume=root["name"],
        folder=root["path"],
    )


def waiting(root):
    print(f"Waiting for volume {root['name']!r} at {root['path']!r}", file=sys.stderr)


def still_waiting(_=None):
    """Say why a command is slow, also with --redact. The result names the volume."""
    print("Waiting for a drive or network share that does not answer yet", file=sys.stderr)


def need(index, home, volumes, reason, step=RECONNECT, drives=None):
    """Stop if a volume does not answer, before a command reads its files.

    Return by name whether each one is connected. After that, it can be read here. A command that
    asks several times gives its drives, so it does not wait again for the same one.
    """
    listed = index.execute("SELECT * FROM roots ORDER BY name").fetchall()
    roots, drives = [root for root in listed if root["name"] in volumes], drives or Drives(home)
    found = drives.connected(roots, still_waiting)
    for root in roots:
        if found[root["name"]] is None:
            why = drives.why(Path(root["path"]))
            raise no_answer(root, reason.format(repr(root["name"])), why, step)
    return found


def overlapping(index, path, reason, *, both=False, tell=still_waiting, step=RECONNECT, home=None):
    """Return the name and folder of each volume that a path is in, or with both also inside it.

    Read no volume on another drive, unless its folder can be a link to the drive of the path.
    """
    drives, chain, found = Drives(path), catalog.folder_chain(path), []
    here, own = catalog.numbers(path), next(iter(chain), (None,))[0]
    for root in index.execute("SELECT name,path,device FROM roots ORDER BY name").fetchall():
        folder = Path(root["path"])

        def look(place, root=root):
            # With the number of this drive, the folder can be a link to it now.
            return drives.numbers(place, root["device"] == own, lambda: tell(root))

        try:
            inside = path.is_relative_to(folder) or look(folder) in chain
            if both and not inside:
                inside = (
                    catalog.inside(folder, path)
                    if drives.is_near(folder)
                    # A folder that does not exist yet has no number and holds no volume.
                    else here and here in [look(parent) for parent in folder.parents]
                )
        except Unanswered as exc:
            raise no_answer(root, reason.format(repr(root["name"])), exc, step, home) from exc
        if inside:
            found.append((root["name"], folder))
    return found


def protection(clip):
    """Say why the catalog keeps a recording out of cleanup. Empty when nothing does."""
    companions = catalog.saved_names(clip["companions"])
    return (
        catalog.saved_protections(clip["protections"])
        or ([catalog.DAMAGED] if companions is None else ["companion"] if companions else [])
        or (["recording issue"] if clip["failure"] else [])
    )


def damaged_entry(paths, volume):
    names = ", ".join(map(repr, paths))
    return f"Damaged catalog entry of {names} on volume {volume!r}. Scan that volume again first."


def saved_evidence(text):
    """Return what a person saw when they set a mark. Refuse one that no longer names its files."""
    data = json.loads(text)
    root, cards = data["root"], data["item"]["cards"]
    if (
        not isinstance(cards, list)
        or not cards
        or set(root) - {"path"} != {"name", "device", "inode"}
        or not isinstance(root["name"], str)
        or type(root["device"]) is not int
        or not isinstance(root["inode"], str)
        or str(int(root["inode"])) != root["inode"]
        or not isinstance(root.get("path", ""), str)
    ):
        raise ValueError("Damaged evidence.")
    for card in cards:
        source = data["sources"][card["id"]]
        path, _ = saved_file(source)
        if (
            card.get("path", path) != path
            or source.get("interval", card["interval"]) != card["interval"]
        ):
            raise ValueError("Inconsistent review evidence.")
        for label in ("companion", "lrf"):
            if source.get(label) is not None:
                saved_file(source[label])
        interval = card["interval"]
        if not isinstance(interval, list) or len(interval) != 2:
            raise ValueError("Damaged range.")
        start, end = interval
        if not catalog.number(start) or not catalog.number(end) or not start < end:
            raise ValueError("Damaged range.")
    return data


def active_marks(db, volume):
    """Latest non-cleared marks, including evidence saved by other queues."""
    rows = db.execute(
        """SELECT m.segment, CAST(m.choice AS BLOB), CAST(c.evidence AS BLOB) FROM marks m
        LEFT JOIN mark_context c ON c.segment=m.segment
        WHERE m.revision=(SELECT MAX(revision) FROM marks WHERE segment=m.segment)
        AND m.choice IS NOT NULL AND (c.volume=? OR c.volume IS NULL)""",
        (volume,),
    )
    # Close the query after an error too. An open one would lock out writers.
    with closing(rows):
        for key, choice, raw in rows:
            problem = data = None
            if raw is None:
                problem = (
                    "Unmapped older segment decision. Reopen its ranked review before cleanup."
                )
            else:
                try:
                    choice = choice.decode("ascii")
                    data = saved_evidence(raw)
                    if choice not in ("keep", "trim", "delete") or data["root"]["name"] != volume:
                        raise ValueError("Damaged mark.")
                except (ValueError, TypeError, LookupError, AttributeError, RecursionError):
                    problem = (
                        f"Volume {volume!r} has a damaged review mark. Its protections cannot be "
                        "checked."
                    )
            if problem:
                from .marks import blockers

                _, _, file = db.execute("PRAGMA database_list").fetchone()
                raise Stale(problem + blockers(Path(file).parent, volume, [key]))
            yield key, choice, data


def protected_sides(db, volume):
    """Return the key, root, role, source and interval of each saved Keep and reference."""
    sides = []
    for key, choice, data in list(active_marks(db, volume)):
        for i, card in enumerate(data["item"]["cards"]):
            if i or choice == "keep":
                role, source = "reference" if i else "Keep", data["sources"][card["id"]]
                sides.append((key, data["root"], role, source, card["interval"]))
    return sides


def is_unchanged(path, state):
    try:
        info = path.stat()
    except OSError:
        return False
    return [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns][: len(state)] == state


def file_state(stamp):
    """Return the file number, size, times and number of links of a saved stamp."""
    state = catalog.saved_stamp(stamp)
    if state is None:
        raise ValueError("Damaged stamp.")
    return state[1:]


def is_in_place(saved, state):
    """Check that a file has not been moved since it was saved.

    On APFS and Linux drives, a move gives it a new change time. Renaming its folder does not.
    HFS+, FAT32 and exFAT keep the time, so a moved file counts there too. That only refuses
    more. A file with more links can also be in another folder.
    """
    return state[4:] == [1] and saved[3:] == state[3:]


def saved_file(entry):
    """Return the path and state of a saved clip or LRF file."""
    if not isinstance(entry["path"], str):
        raise TypeError("Damaged path.")
    return entry["path"], file_state(entry["stamp"])


@contextmanager
def intact(volume, entry):
    """Name the volume when a saved entry is damaged. Its protections are then unknown."""
    try:
        yield
    except Stale:
        raise
    except (ValueError, TypeError, LookupError, AttributeError, RecursionError) as exc:
        raise Stale(f"Volume {volume!r} has a damaged {entry}") from exc


class Database:
    """Read a private database. Its results stay valid until another connection changes it."""

    def __init__(self, path):
        self.path = path
        self.db = self.file = self.version = None
        self.results = {}

    def refresh(self):
        try:
            info = self.path.stat()
        except FileNotFoundError:
            # The journal does not exist before the first quarantine.
            if self.file:
                self.file, self.results = None, {}
            return
        if self.file != (info.st_dev, info.st_ino):
            if self.db:
                self.db.close()
            # A browser session uses several threads, but only one at a time.
            uri = self.path.as_uri() + "?mode=ro"
            self.db = sqlite3.connect(uri, uri=True, check_same_thread=False)
            weakref.finalize(self, self.db.close)
            self.file, self.version = (info.st_dev, info.st_ino), None
        # SQLite changes this number after each commit by another connection.
        ((version,),) = self.db.execute("PRAGMA data_version").fetchall()
        if version != self.version:
            self.version, self.results = version, {}

    def rows(self, sql, *values):
        """Read to the end. An open query would lock out writers."""
        return self.db.execute(sql, values).fetchall() if self.file else []


class Files:
    """Saved files, found by number or by name."""

    def __init__(self, files=(), paths=()):
        self.paths = [*paths, *(path for path, _ in files)]
        self.numbers = defaultdict(list)
        for path, state in files:
            self.numbers[state[0]].append((path, state))

    @cached_property
    def names(self):
        """Paths by file name, ignoring case and the form of accents."""
        exact = defaultdict(set)
        for path in self.paths:
            exact[path.rpartition("/")[2]].add(path)
        found = defaultdict(set)
        for name, paths in exact.items():
            found[catalog.side_key(name)] |= paths
        return found

    def unchanged(self, state):
        """Return the saved entries of a file with the same number, size and time."""
        return [entry for entry in self.numbers.get(state[0], ()) if entry[1][:3] == state[:3]]


def without_device(stamp):
    """Return the text of a stamp after the device number, or None for no stamp."""
    return stamp and stamp.partition(",")[2]


def moved_states(entry):
    """Yield the state of a file before and after its move to quarantine. None is a damaged one.

    Entries of earlier versions have neither, and an interrupted one can lack the second.
    """
    for key in ("stamp", "stored_stamp"):
        if key in entry:
            yield catalog.saved_stamp(entry[key])


def is_gone(entry):
    """Say whether a purge removed the original of an entry. In doubt it still exists.

    The purge of an archived edit has the same state, but the original is back at its old path.
    """
    purge = entry.get("purge")
    purged = entry["state"] == "purged" and isinstance(purge, dict)
    return purged and purge.get("prior") == "applied"


def keeps_time(files):
    """Check for a drive on which the move to quarantine did not change the time of the file.

    Renaming does not change it there either. A protection under another name can then be one
    that a renamed clip left behind.
    """
    times = [state[4] for file, state in files if file == files[0][0] and len(state) == 6]
    return len(set(times)) < len(times)


def tie(first, second):
    """Remove equal folders from the end of two folder paths."""
    first, second = first.split("/"), second.split("/")
    while first and second and first[-1] == second[-1]:
        first.pop()
        second.pop()
    return tuple(filter(None, first)), tuple(filter(None, second))


REJECTED_AGAIN = " If you reject it again after that, this protection can be lost."


class CleanupGuards:
    """Check ambiguous roots and saved protections without adding any cuts.

    A refused purge names the way out. A restore gives the file a new state, and a protection of
    a path that is gone can name only an earlier one. So the refusal warns about a new reject.

    A list of marks also describes volumes that nobody uses now. It passes the drives as seen from
    the work folder. Then the volume of the session can be a silent one too.
    """

    def __init__(self, session, way_out="Restore it first.", warning=REJECTED_AGAIN, drives=None):
        self.session = session
        self.way_out = way_out
        self.warning = warning
        self.catalog, self.review, self.journal = session.databases
        self.distant = drives is not None
        self.drives = drives or Drives(session.directory)
        self.places = {}
        self.folders = {}
        self.slow = set()

    def other_roots(self):
        if "roots" not in self.catalog.results:
            columns = ("name", "path", "device", "inode")
            self.catalog.results["roots"] = [
                dict(zip(columns, row))
                for row in self.catalog.rows(
                    "SELECT name,path,device,inode FROM roots WHERE name<>?",
                    self.session.root["name"],
                )
            ]
        return self.catalog.results["roots"]

    def recordings_of(self, volume):
        """Return the clips of the last scan, and an index that includes their LRF files."""
        key = "recordings", volume
        if key not in self.catalog.results:
            clips, files = [], []
            with intact(volume, "catalog entry. Scan it again before cleanup."):
                for path, stamp, lrf in self.catalog.rows(
                    "SELECT path,stamp,lrf FROM clips WHERE root=?", volume
                ):
                    entry = f"catalog entry. Scan it again before cleanup. Clip: {path!r}."
                    with intact(volume, entry):
                        clips.append((path, file_state(stamp)))
                        if lrf is not None:
                            files.append(saved_file(json.loads(lrf)))
                self.catalog.results[key] = clips, Files(clips + files)
        return self.catalog.results[key]

    def readable(self, volume):
        """Return the clips of a volume with damaged entries. Only a message may leave these out."""
        rows = self.catalog.rows("SELECT path,stamp FROM clips WHERE root=?", volume)
        states = [(str(path), catalog.saved_stamp(stamp)) for path, stamp in rows]
        return [(path, state[1:] if state else [None] * 5) for path, state in states]

    def sides(self, volume):
        """Read the Keep marks and references of a volume once, until a decision changes."""
        key = "sides", volume
        if key not in self.review.results:
            self.review.results[key] = protected_sides(self.review.db, volume)
        return self.review.results[key]

    def mark_keys(self, volume):
        """Return the keys of these marks by the number, size and time of each file they name."""
        key = "mark keys", volume
        if key not in self.review.results:
            found = defaultdict(list)
            with intact(volume, "review mark. Its protections cannot be checked."):
                for mark, _, _, source, _ in self.sides(volume):
                    for file in (source, source.get("companion") or source.get("lrf")):
                        if file:
                            found[tuple(saved_file(file)[1][:3])].append(mark)
            self.review.results[key] = found
        return self.review.results[key]

    def marked(self, volume):
        """Files with a Keep mark or a reference, by the number of the volume folder then."""
        key = "marked", volume
        if key not in self.review.results:
            files = defaultdict(list)
            with intact(volume, "review mark. Its protections cannot be checked."):
                for _, root, _, source, _ in self.sides(volume):
                    for file in (source, source.get("companion") or source.get("lrf")):
                        if file:
                            files[int(root["inode"])].append(saved_file(file))
            self.review.results[key] = {inode: Files(files[inode]) for inode in files}
        return self.review.results[key]

    def held(self, volume):
        """Paths with a library hold, and by path the clip IDs and the file states of the holds.

        Add each state without its change time too, for a file whose own one is not known.
        """
        key = "held", volume
        if key not in self.review.results:
            from .library import held_rows

            ids, states = defaultdict(set), defaultdict(set)
            for path, uid, folder, stamp in held_rows(self.review.db, volume):
                ids[path].add(uid)
                state = catalog.saved_stamp(stamp)
                damaged = stamp is not None and state is None
                states[path].add(catalog.DAMAGED if damaged else (folder, without_device(stamp)))
                if state:
                    states[path].add((folder, without_device(json.dumps(state[:4]))))
            self.review.results[key] = Files(paths=ids), ids, states
        return self.review.results[key]

    def entries_of(self, volume, retired=True):
        """Read the journal entries of a volume, also from an earlier place or device number."""
        from .quarantine import IS_RETIRED, has_retired

        prefix = json.dumps([volume])[:-1] + ","
        sql = "SELECT o.data FROM operations o WHERE substr(o.volume,1,?)=?"
        if not retired and self.journal.file and has_retired(self.journal.db):
            sql += f" AND NOT EXISTS (SELECT 1 FROM retired r WHERE {IS_RETIRED})"
        return self.journal.rows(sql, len(prefix), prefix)

    def needed(self, volume):
        """Files that an unfinished quarantine or purge of the volume still needs.

        A damaged entry can lack the name of its survivor. Return the sizes of these too, because
        a survivor has the size of the original.
        """
        key = "needed", volume
        if key not in self.journal.results:
            from .quarantine import is_identity
            from .survivors import Survivors

            with intact(volume, "recovery journal entry. Check its recovery history."):
                # Nothing of a retired entry is in quarantine, so it needs no copy.
                rows = self.entries_of(volume, retired=False)
                saved = Survivors(None, [json.loads(data) for (data,) in rows])
                files = Files(
                    [(path, list(state[1:])) for state, path in saved.identities.items()],
                    saved.pinned | saved.unavailable,
                )
                _ = files.names  # Find a damaged path here, where the volume can be named.
                if not all(map(is_identity, saved.lost)):
                    raise ValueError("Damaged identity.")
            self.journal.results[key] = files, {original[2] for original in saved.lost}
        return self.journal.results[key]

    def may_need(self, root, files):
        """Check for an entry that needs a copy of this size but does not name it any more."""
        volume, device = root["name"], root["device"]
        sizes = self.needed(volume)[1]
        return any(state[2] in sizes for _, state in files) and (
            device == self.session.root["device"] or not self.is_connected(root)
        )

    def moved(self):
        """States that a restored file had before and in quarantine, by its number, size and time.

        A second mount can show the file there, and a hold that was saved through it still names
        that state. The entry under check is included. A purged file has no later state. For a
        damaged one, only the fields that a move keeps are known. The key None says that an entry
        does not even tell these, so it can be about any file.
        """
        from .quarantine import is_identity

        key = "moved"
        if key not in self.journal.results:
            states = defaultdict(list)
            for (data,) in self.entries_of(self.session.root["name"]):
                try:
                    entry = json.loads(data)
                    if is_gone(entry):
                        continue
                    if not is_identity(entry["original"]):
                        raise ValueError("Damaged identity.")
                    known = entry["original"][:4]
                    for state in moved_states(entry):
                        # A valid state of another file is damage too.
                        if state is None or state[1:4] != known[1:4]:
                            states[tuple(known[1:4])].append(known)
                        if state:
                            states[tuple(state[1:4])].append(state)
                except (ValueError, TypeError, LookupError, AttributeError, RecursionError):
                    # It stops plans and purges until a person has retired it. After that, a file
                    # that came back by hand still has its number, size and time.
                    states[None].append(None)
            self.journal.results[key] = states
        return self.journal.results[key]

    def shows_file(self, root, path, inode, certain=False):
        """Check whether this path of a volume shows the file with this number now."""
        found = self.numbers(root, Path(root["path"]) / path, certain)
        return found == (self.session.root["device"], inode)

    def edited(self, root, path, identity, gone):
        """An edit in place keeps the file number and the name. So can a clip on another card.

        After a purge, a path that shows the number of the removed file has a new file.
        """
        base = catalog.side_key(Path(path).name)
        _, files = self.recordings_of(root["name"])
        return any(
            catalog.side_key(Path(name).name) == base
            and not (gone and self.shows_file(root, name, identity[1]))
            for name, _ in files.numbers.get(identity[1], ())
        )

    def folders_of(self, volume, path):
        """Folders where the volume recorded, holds or needs a file of this name."""
        name = catalog.side_key(Path(path).name)
        return {
            saved.rpartition("/")[0]
            for files in (
                self.recordings_of(volume)[1],
                self.held(volume)[0],
                self.needed(volume)[0],
            )
            for saved in files.names.get(name, ())
        }

    def ties(self, volume):
        """Pairs of equal folders. A file that both volumes recorded unchanged shows them.

        They also show that both volumes are on one drive or on a copy of it. The value tells
        whether such a file has stayed in its folder.
        """
        key = "ties", volume
        if key not in self.catalog.results:
            self.catalog.results[key] = self.ties_with(self.recordings_of(volume)[1])
        return self.catalog.results[key]

    def ties_with(self, files):
        _, own = self.recordings_of(self.session.root["name"])
        pairs = defaultdict(bool)
        for number in own.numbers.keys() & files.numbers.keys():
            for path, state in own.numbers[number]:
                for other, saved in files.unchanged(state):
                    pair = path.rpartition("/")[0], other.rpartition("/")[0]
                    pairs[pair] |= is_in_place(saved, state)
        found = defaultdict(bool)
        for pair, in_place in pairs.items():
            found[tie(*pair)] |= in_place
        return dict(found)

    def retired_ties(self, volume):
        """Compare the list of this volume with the last one of a retired volume, as ties() does."""
        key = "retired ties", volume["number"]
        if key not in self.catalog.results:
            from .retire_volume import listed

            self.catalog.results[key] = self.ties_with(listed(volume))
        return self.catalog.results[key]

    def wait(self, root):
        """Name a volume that is slow, but not in a report without names."""
        if root["name"] not in self.slow and not getattr(self.session, "redact", False):
            waiting(root)
        self.slow.add(root["name"])

    def look(self, root, read, *args):
        """Read something of another volume. Without an answer, do not guess what is there."""
        try:
            return read(*args, tell=still_waiting if self.distant else lambda: self.wait(root))
        except Unanswered as exc:
            reason = f"Volume {root['name']!r} can hold or protect this recording too."
            raise no_answer(root, reason, exc, home=self.session.home) from exc

    def numbers(self, root, path, certain=False):
        """Read a path of a volume. This drive has just answered, but another one may never do."""
        if self.distant:
            certain = True
        elif root["name"] == self.session.root["name"]:
            return catalog.numbers(path)
        return self.look(root, self.drives.numbers, path, certain)

    def chain(self, path):
        """Identify a path of this volume and its parents."""
        root = self.session.root
        return catalog.folder_chain(
            self.session.directory / path, lambda folder: self.numbers(root, folder)
        )

    def place(self, root, folder, certain=False):
        """Read a folder once. Without need to be certain, one on another drive is None."""
        key = folder, certain and self.drives.is_apart(folder)
        if key not in self.places:
            self.places[key] = self.numbers(root, folder, certain)
        return self.places[key]

    def shows(self, root, path, chain, certain):
        """Find the target in the folder of a volume that is not among its parents by name.

        With a second mount of a subfolder, the folder of the volume is not among them by number
        either. Then read only folders where it recorded, holds or needs a file of this name.
        """
        folder = Path(root["path"])
        place = self.place(root, folder, certain)
        return place in chain or (
            place is not None
            and place[0] == self.session.root["device"]
            and any(
                self.place(root, folder / parent, certain) in chain
                for parent in self.folders_of(root["name"], path)
                if parent
            )
        )

    def protected(self, root, path, files, purge):
        """Paths where a volume protects the target, even if its last scan does not list it.

        A mark names the exact file. So does the clip ID of a library hold, while the full
        stamp is known. A renamed folder or one that is not connected can also be recognized
        by another file in it. Return with each path whether the file has stayed there or is
        there now. Then its folder was renamed, or this is another mount of it.
        """
        volume = root["name"]
        # An empty new folder and --confirm-root can release the marks of a deleted one.
        found = [
            (
                saved,
                inode == int(root["inode"])
                and is_in_place(entry, list(state[1:]))
                or self.shows_file(root, saved, state[1]),
            )
            for inode, marked in self.marked(volume).items()
            for _, state in files
            for saved, entry in marked.unchanged(list(state[1:]))
        ]
        found += [(saved, True) for saved in self.held_as(root, files, purge)]
        folder, _, name = str(path).rpartition("/")
        for other in self.folders_of(volume, path):
            in_place = self.ties(volume).get(tie(folder, other))
            if in_place is not None:
                found.append((f"{other}/{name}" if other else name, in_place))
        return found

    def held_there(self, root, path, stamp):
        """Check for a hold at this path that names exactly this state of a file."""
        from .library import clip_id

        _, ids, states = self.held(root["name"])
        # A hold moves to a new ID when the drive changes its place or device number. If the drive
        # is back at the earlier one, only the folder number and the state of the file match.
        state = str(root["inode"]), without_device(stamp)
        if clip_id(root, path, stamp) in ids[path] or state in states[path]:
            return True
        if catalog.DAMAGED in states[path]:
            from .holds import blockers

            raise Stale(
                f"The saved state of the hold on {path!r} is damaged, so this file could be the "
                f"one it protects. Scan volume {root['name']!r} again. If this message comes "
                "back, put back review.sqlite from your backup."
                + blockers(self.session.home, root["name"], path)
            )
        return False

    def unlisted_holds(self, root):
        """Paths with a hold on a clip that the last scan does not list there in this state."""
        volume = root["name"]
        held = self.held(volume)
        key = "unlisted", volume
        # The result depends on two databases.
        if key not in self.catalog.results or self.catalog.results[key][0] is not held:
            listed = {
                path
                for path, state in self.recordings_of(volume)[0]
                if len(held[1].get(path, ())) == 1
                and self.held_there(root, path, json.dumps([root["device"], *state]))
            }
            self.catalog.results[key] = held, held[1].keys() - listed
        return self.catalog.results[key][1]

    def held_as(self, root, files, purge, only=None):
        """Paths where a hold names exactly this file, also if nothing shows it there now.

        A plan compares holds of the same file name. A purge compares the others too, and looks
        at their paths. One that shows the file now needs no equal state. With a path, check only
        its holds.
        """
        file, identity = files[0]
        # A journal entry has the content of a file in place of its change time. That is no state.
        states = [state for name, state in files if name == file and len(state) != 5]
        held, ids, _ = self.held(root["name"])
        ids = ids.keys() if only is None else ids.keys() & {only}
        names, found = held.names.get(catalog.side_key(Path(file).name), set()) & ids, set()
        if purge:
            unlisted = self.unlisted_holds(root) & ids
            # Do not look at the paths where the last scan found other files.
            listed = self.recordings_of(root["name"])[1].numbers.get(identity[1], ())
            paths = unlisted | {path for path, _ in listed if path in ids}
            # Without a look, nobody can tell which file such a hold protects now.
            found = {path for path in paths if self.shows_file(root, path, identity[1], True)}
            if not keeps_time(files):
                names = names | unlisted
        # Read the journal only if a hold can need it.
        if names:
            moved = self.moved()
            states += moved.get(tuple(identity[1:4]), ())
            if None in moved:
                states.append(list(identity[:4]))
        stamps = {json.dumps([root["device"], *state[1:]]) for state in states}
        return found | {
            saved for saved in names if any(self.held_there(root, saved, stamp) for stamp in stamps)
        }

    def leads_to(self, saved, path, inode):
        """Check whether another path of this volume shows the target now.

        A file in quarantine is at neither path. Then both folders must be the same one.
        """
        root = self.session.root
        if self.shows_file(root, saved, inode):
            return True
        saved, path = self.session.directory / saved, self.session.directory / path
        place = self.place(root, saved.parent)
        same = place is not None and place == self.place(root, path.parent)
        return same and catalog.same_name(path.parent, path.name, saved.name)

    def held_elsewhere(self, files, purge=False, gone=False, only=None):
        """Yield the other paths of this volume where a hold protects the file."""
        root, (file, identity) = self.session.root, files[0]
        exact = self.held_as(root, files, purge, only)
        if gone:
            exact = {saved for saved in exact if not self.shows_file(root, saved, identity[1])}
        same = self.held(root["name"])[0].names.get(catalog.side_key(Path(file).name), set())
        for saved in sorted(exact | (same if only is None else same & {only})):
            if catalog.name_key(saved) == catalog.name_key(file):
                continue
            # Read a listed path too. It can show another file than in the last scan.
            if saved in exact or self.leads_to(saved, file, None if gone else identity[1]):
                yield saved

    def check_paths(self, path, files, purge, gone):
        """Refuse a file that this volume lists or holds under another path too.

        A second mount below the volume folder shows each file twice, and cleanup through one
        path removes the file from both. A hard link shows it twice too, but then the file has
        as many links as paths, and the other checks refuse it.
        """
        root = self.session.root
        listed = self.recordings_of(root["name"])[1]
        # A purged file is gone from every path, and a new one can have its number.
        for file, identity in () if gone else files:
            key = catalog.name_key(file)
            paths = {
                saved
                for saved, state in listed.numbers.get(identity[1], ())
                if state[:3] == identity[1:4] or self.leads_to(saved, file, identity[1])
            }
            # A new scan does not list the path of a clip in quarantine, but still another mount
            # of the file.
            if file == str(path) and all(catalog.name_key(saved) != key for saved in paths):
                paths.add(file)
            # The number of links can be unknown. Quarantine accepts only one.
            links = max(1, identity[5]) if len(identity) == 6 else 1
            if len(paths) > links:
                # Name another path. A drive can return the accents of this one in another form.
                other = min(paths, key=lambda saved: (catalog.name_key(saved) == key, saved))
                first = f"{self.way_out} Then leave" if purge else "Leave"
                raise Stale(
                    f"{file!r} and {other!r} are two paths of the same file. {first} one of them "
                    "out with --exclude and scan again."
                )
        from .holds import blockers

        for saved in self.held_elsewhere(files, purge, gone):
            advice = f" {self.way_out}{self.warning}" if purge else ""
            raise Stale(
                f"{files[0][0]!r} is the same file as {saved!r}, and a creator decision, favorite, "
                f"project hold or saved range protects it there.{advice} See 'A folder "
                "mounted twice in one volume' in the cleanup guide."
                + blockers(self.session.home, root["name"], saved)
            )

    def has_left(self, root, path, chain):
        """Check that the target is not in the folder where a volume saved it.

        The volume must still be at its path. Otherwise that is the folder of something else.
        """
        drive = self.session.root["device"]
        other = Path(root["path"])
        if self.place(root, other) != (drive, int(root["inode"])):
            return False
        place = self.place(root, (other / path).parent)
        return place is not None and place[0] == drive and place not in chain

    def shows_state(self, root, path, state):
        found = self.look(root, self.drives.state, path)
        return found is not None and found[: len(state)] == state

    def holds(self, root, folder, fields=3):
        """Look for an unchanged recording that proves a folder still holds a volume."""
        key = (root["name"], folder, fields)
        if key not in self.folders:
            self.folders[key] = any(
                self.shows_state(root, folder / name, state[:fields])
                for name, state in self.recordings_of(root["name"])[0]
            )
        return self.folders[key]

    def is_connected(self, root):
        """Check for a drive in its own place. Then a match by number is a copy of it.

        A copy can take the place of the original and have equal numbers and times. Only the
        change time, the fourth field, is new.
        """
        path = Path(root["path"])
        found = self.place(root, path, certain=True)
        return found == (root["device"], int(root["inode"])) and self.holds(root, path, 4)

    def intervals(self, *, by_number=False):
        """Index marks by file identity. Only a live purge needs the wider alias check."""
        cache = "intervals by number" if by_number else "intervals"
        if cache not in self.review.results:
            root = self.session.root
            holds = defaultdict(list)
            with intact(root["name"], "review mark. Its protections cannot be checked."):
                for key, saved, role, source, interval in self.sides(root["name"]):
                    if any(saved[k] != root[k] for k in ("name", "device", "inode")):
                        continue
                    stamp = catalog.saved_stamp(source["stamp"])
                    if stamp is None or not isinstance(source["path"], str):
                        raise ValueError("Damaged mark.")
                    identity = tuple(stamp[:2] if by_number else stamp[:4])
                    holds[identity].append((key, source["path"], stamp[1:], role, *interval))
            self.review.results[cache] = holds
        return self.review.results[cache]

    def marks_on(self, path, files, cuts, purge=False, gone=False):
        """Yield the marks that protect a file: the key, the role, and the path if it is another.

        Without cuts, the whole file goes. A Keep also stops the purge of an original.
        """
        _, identity = files[0]
        by_number = purge and not gone
        lookup = tuple(identity[:2] if by_number else identity[:4])
        marks = self.intervals(by_number=by_number).get(lookup, ())
        for key, saved, state, role, start, end in marks:
            whole = not cuts or (purge and role == "Keep")
            if not whole and not any(a < end and b > start for a, b in cuts):
                continue
            if by_number and state[:3] != identity[1:4]:
                # Only a live alias can still identify an edited recording. Folder ties
                # alone cannot show that an old mark belongs to the same file.
                root = self.session.root
                if saved != str(path) and self.shows_file(root, saved, identity[1]):
                    yield key, role, saved
                continue
            if saved == str(path):
                yield key, role, None
                continue
            # Marks stay with the old path of a moved clip, but not with a second mount.
            renamed = purge and keeps_time(files) and Path(saved).name != Path(path).name
            in_place = not renamed and any(
                is_in_place(state, list(known[1:])) for file, known in files if file == str(path)
            )
            if in_place or self.leads_to(saved, path, None if gone else identity[1]):
                yield key, role, saved

    def overlaps(self, root, path, files, chain, purge, gone):
        """Check whether another volume can hold or protect the target."""
        volume, other, device = root["name"], Path(root["path"]), root["device"]
        drive = self.session.root["device"]
        # Another drive can be there now, or a link to this one, and a drive that comes back can
        # get any number. So leave a folder on another drive unread only if nothing that the volume
        # saved points to this drive or this clip.
        certain = device == drive or bool(self.ties(volume))
        live = (self.session.directory / path).is_relative_to(other)
        live = live or self.shows(root, path, chain, certain)
        if device == drive and (live or root["inode"] == self.session.root["inode"]):
            return True
        # A returned drive can also be mounted at another path. Find the folder by number.
        folder = chain.get((drive, int(root["inode"])))
        names = [
            saved
            for _, state in files
            for source in (self.recordings_of(volume)[1], self.needed(volume)[0])
            for saved, _ in source.unchanged(list(state[1:]))
        ]
        # A clip that moved to another folder leaves its marks and holds, as in one volume.
        names += [
            saved
            for saved, in_place in self.protected(root, path, files, purge)
            if in_place or not self.has_left(root, saved, chain)
        ]
        if gone:
            names = [saved for saved in names if not self.shows_file(root, saved, files[0][1][1])]
        if device == drive:
            return bool(
                names
                or (folder is not None and self.holds(root, folder))
                # Another drive can have an equal file number and name. Look for a sign
                # that both volumes are on this drive.
                or any(self.edited(root, file, state, gone) for file, state in files)
                and (folder is not None or self.ties(volume))
            )
        live = live or (bool(names) and self.shows(root, path, chain, True))
        # A clip directly in the volume folder has that folder among its parents. For a clip
        # in a subfolder, a second mount can hide it.
        found = any("/" in saved for saved in names) or (
            folder is not None and (names or self.holds(root, folder))
        )
        return bool(
            (live and (names or self.holds(root, other))) or (found and not self.is_connected(root))
        )

    def marks_there(self, volume, files):
        """Name the marks of another volume on this file. No scan ends them, so a person must."""
        from .marks import blockers

        try:
            found = self.mark_keys(volume)
        except Stale:
            return ""
        keys = [key for _, state in files for key in found.get(tuple(state[1:4]), ())]
        found = blockers(self.session.home, volume, keys)
        lead = "That volume also has a mark on this file. It stays until you end it:"
        return Lines("", lead) + found if found else ""

    def ambiguous(self, root, files, purge):
        """Name the volume that can hold or protect the target too, and how to look there."""
        # A scan does not see a file in quarantine, and would drop its card protection.
        advice = (
            f"{self.way_out} Then scan that volume again and check it there.{self.warning}"
            if purge
            else "Check it there. If the recording has moved, scan that volume again."
        )
        text = (
            f"Recording belongs to ambiguous volume roots. Volume {root['name']!r} can hold or "
            f"protect it too. {advice} If this message comes back, see 'Overlapping folders and "
            "copied drives' in the cleanup guide."
        )
        lines = [text, f"Volume {root['name']!r} is the folder {root['path']!r}."]
        volume = option("--volume", root["name"])
        place = commands.place(self.session.home)
        try:
            clips = self.recordings_of(root["name"])[0]
        except Stale as exc:
            lines.append(str(exc))
            clips = self.readable(root["name"])
        there = [name for name, state in clips for _, own in files if state[:3] == own[1:4]]
        words = option("--path", min(there)) if there else []
        subfolders = ["-r"] if any("/" in name for name, _ in clips) else []
        find = exact("find", *volume, *words, "--include-offline", *place)
        scan = exact("scan", root["path"], *subfolders, *volume, *place)
        if find:
            what = "this recording" if there else "its recordings"
            lines += [f"To see {what} there:", f"  {find}"]
        try:
            seen = self.place(root, Path(root["path"]), certain=True)
        except Blocked as exc:
            lines.append(
                f"This folder cannot be checked now: {exc.__cause__}. Connect it again before you "
                "scan it."
            )
            scan, seen = None, (root["device"], int(root["inode"]))
        if seen != (root["device"], int(root["inode"])):
            lines.append(
                "This folder is not there now, or its drive has another device number. Connect "
                "the drive first. The guide says when a scan needs --confirm-root."
            )
            retire = exact("catalog", "retire", *volume, "--preview", *place)
            if retire and seen is None:
                lines += ["If the drive is gone for good, this shows how to end it:", f"  {retire}"]
        elif scan:
            lines += ["To scan it again:", f"  {scan}"]
        text = Lines(*lines) + self.marks_there(root["name"], files)
        return Blocked(text, cause="overlap", volume=root["name"], folder=root["path"])

    def marks_left_behind(self, path, identity):
        """Return the marks on this file that name another path, and stop nothing any more.

        A move or a restore changes the state of the file, and then such a mark no longer holds it.
        """
        found = self.intervals().get(tuple(identity[:4]), ())
        return sorted({(role, saved) for *_, saved, _, role, _, _ in found if saved != str(path)})

    def protections_of(self, path, identity):
        """Describe what can still protect a file if the journal lost its exact states."""
        self.refresh()
        files = [(str(path), list(identity[:4]))]
        found = [f"a hold on {saved!r}" for saved in self.held_elsewhere(files, purge=True)]
        marks = self.marks_left_behind(path, identity)
        return found + [f"a saved {role} range on {saved!r}" for role, saved in marks]

    def retired(self):
        """Read the volumes that a person retired, also one that had the name of this volume."""
        key = "retired"
        if key not in self.catalog.results:
            from .retire_volume import saved

            self.catalog.results[key] = saved(self.catalog)
        return self.catalog.results[key]

    def kept(self, volume):
        """Return what the holds and marks of a retired volume still protect."""
        key = "kept", volume["number"]
        # The result depends on two databases.
        if key not in self.review.results or self.review.results[key].volume is not volume:
            from .retire_volume import Kept

            keys = self.mark_keys(volume["name"])
            if volume["name"] == self.session.root["name"]:
                # The marks of this very folder count as for any volume. See marks_on().
                root = self.session.root
                own = {
                    key
                    for key, saved, *_ in self.sides(volume["name"])
                    if all(saved[k] == root[k] for k in ("device", "inode"))
                }
                keys = {state: [k for k in found if k not in own] for state, found in keys.items()}
            self.review.results[key] = Kept(self.review.db, volume, keys)
        return self.review.results[key]

    def came_back(self, volume, files):
        """Say whether the folder of a retired volume is connected again and still has the clip.

        Then this file is a copy of it, as for every other volume. The name shows nothing, because
        a person can give it to a clone or to another drive. So the folder must have the numbers of
        the retired one and an unchanged clip of its last list. A drive with a new device number
        cannot be told from a clone. In doubt the protection stays.
        """
        root = next((r for r in self.other_roots() if r["name"] == volume["name"]), None)
        if not root or any(str(root[k]) != str(volume[k]) for k in ("device", "inode")):
            return False
        # On one drive, an equal file number is the same file and no copy.
        if root["device"] == self.session.root["device"]:
            return False
        kept, clip = self.kept(volume), files[0]
        # An equal LRF file says nothing about its clip. One that a hold names must be there too.
        needed = [clip, *(f for f in files[1:] if f[0] != clip[0] and kept.exact([f]))]
        return (
            self.is_connected(root)
            and self.is_retired_folder(root, volume)
            and all(self.has_held(root, volume, state) for _, state in needed)
        )

    def is_retired_folder(self, root, volume):
        """Look for a clip that has not changed at all since the retirement.

        The next drive can get equal numbers. A copied file has a new change time.
        """
        key = "retired", volume["number"], root["path"]
        if key not in self.folders:
            from .retire_volume import listed

            self.folders[key] = any(
                self.shows_state(root, Path(root["path"]) / name, state[:4])
                for files in listed(volume).numbers.values()
                for name, state in files
            )
        return self.folders[key]

    def has_held(self, root, volume, state):
        """Check on the drive that a volume has this file now, and that a hold or mark names it."""
        kept = self.kept(volume)
        held = {catalog.name_key(path) for paths in kept.paths.values() for path in paths}
        for path, saved in self.recordings_of(root["name"])[1].unchanged(list(state[1:])):
            named = [(path, [root["device"], *saved])]
            if catalog.name_key(path) not in held and not kept.exact(named):
                continue
            place = Path(root["path"]) / path
            # A link or a mount there can lead to the very file that a cleanup would remove.
            if self.numbers(root, place, True) == (root["device"], saved[0]) and self.shows_state(
                root, place, saved[:4]
            ):
                return True
        return False

    def check_retired(self, path, files, purge, chain, own=False):
        """Refuse a file that a retired volume protects. Its drive is not needed for this.

        If this volume has the name of a retired one, the holds at the path of the file are its own.
        """
        roots = {root["name"]: root for root in self.other_roots()}
        for volume in self.retired():
            if (volume["name"] == self.session.root["name"]) != own:
                continue
            ties = self.retired_ties(volume)
            found = self.kept(volume).on(files, self.session, path, chain, ties)
            if found and not self.came_back(volume, files):
                advice = f" {self.way_out}{self.warning}" if purge else ""
                if volume["name"] in roots:
                    # Labels of a listed volume change only while its drive is connected.
                    advice += (
                        f" Volume {volume['name']!r} has a new list now. To end the protection, "
                        f"first connect the drive of volume {volume['name']!r}."
                    )
                raise Blocked(
                    f"{str(path)!r} must stay. Volume {volume['name']!r} was retired, and {found} "
                    f"there still protects this file.{advice} See 'Retire a volume' in the cleanup "
                    "guide." + found.commands(self.session.home),
                    cause="retired_volume",
                    path=str(path),
                    **({"file": found.paths[0]} if found.paths else {}),
                    volume=volume["name"],
                    folder=volume["path"],
                )

    def refresh(self):
        for database in self.session.databases:
            database.refresh()

    def find(self, path, identity):
        """Return this path or one of the last scan, if it shows the file now."""
        self.refresh()
        root = self.session.root
        listed = self.recordings_of(root["name"])[1].unchanged(list(identity[1:]))
        for found in (path, *(saved for saved, _ in listed)):
            if catalog.numbers(self.session.directory / found) == (root["device"], identity[1]):
                return found

    def check(self, path, identity, cuts, *, lrf=None, purge=False, gone=False, earlier=()):
        """Whole removals have no retained interval. A Keep also vetoes original purge.

        A hold or a mark names the state of the file when it was saved. The move to quarantine
        changes that state. So a purge passes the state in quarantine and the earlier ones.
        """
        self.refresh()
        files = [(str(path), state) for state in (identity, *earlier)]
        if lrf:
            files.append((lrf["path"], json.loads(lrf["stamp"])))
        # Check the live folder and the saved identity. A replaced folder keeps its path, and
        # a renamed one keeps its identity. The next drive can reuse a device and folder
        # number, and a returned drive can get a new device number. Then only a recording
        # shows that it is the same folder. A second mount of a folder has other parents,
        # so the clip and its LRF must also be compared with everything the volume saved.
        roots = self.other_roots()
        chain = self.chain(path) if roots or self.retired() else {}
        for root in roots:
            if self.may_need(root, files):
                advice = f"{self.way_out} " if purge else ""
                raise Stale(
                    f"Volume {root['name']!r} has a damaged recovery journal entry that no longer "
                    f"names the copy that must stay. {str(path)!r} can be that copy. {advice}See "
                    "'A damaged journal entry' in the cleanup guide."
                )
            if self.overlaps(root, path, files, chain, purge, gone):
                raise self.ambiguous(root, files, purge)
        self.check_retired(path, files, purge, chain)
        self.check_paths(path, files, purge, gone)
        found = list(self.marks_on(path, files, cuts, purge, gone))
        if found:
            from .marks import blockers

            _, role, saved = found[0]
            there = f" under its other path {saved!r}" if saved else ""
            advice = f" {self.way_out}{self.warning}" if purge and there else ""
            raise Stale(
                f"{str(path)!r} must stay. A saved {role} range protects this recording{there}."
                + advice
                + blockers(self.session.home, self.session.root["name"], [key for key, *_ in found])
            )
        self.check_retired(path, files, purge, chain, own=True)


class Decisions:
    def __init__(self, home, create=True):
        self.path = home / "review.sqlite"
        if not create:
            return
        with self.open() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS marks (
                segment TEXT NOT NULL, revision INTEGER NOT NULL, choice TEXT,
                start REAL, end REAL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(segment, revision)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS mark_context (
                segment TEXT PRIMARY KEY, volume TEXT NOT NULL, evidence TEXT NOT NULL
            ) WITHOUT ROWID""")

    @contextmanager
    def open(self):
        from . import label_file

        recorded = label_file.check(self.path.parent)
        with closing(flush.connect(self.path, stored=True)) as db:
            label_file.adopt(db, recorded)
            yield db
            label_file.mark(db)

    @staticmethod
    def latest(db, key):
        row = db.execute(
            "SELECT revision,choice,start,end FROM marks WHERE segment=? ORDER BY revision DESC LIMIT 1",
            (key,),
        ).fetchone()
        revision, choice, start, end = row or (0, None, None, None)
        return {
            "revision": revision,
            "choice": choice,
            "trim": [start, end] if choice == "trim" else None,
        }

    def read(self, keys):
        if not keys:
            return {}
        with self.open() as db:
            return {key: self.latest(db, key) for key in keys}

    def save(self, key, revision, choice, trim, context=None):
        from .label_file import record

        with self.open() as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.latest(db, key)["revision"] != revision:
                raise Stale("This decision changed in another tab. Reload to review it.")
            record(db)
            db.execute(
                "INSERT INTO marks(segment,revision,choice,start,end) VALUES(?,?,?,?,?)",
                (key, revision + 1, choice, *(trim or (None, None))),
            )
            if context:
                db.execute(
                    "INSERT OR REPLACE INTO mark_context VALUES(?,?,?)",
                    (key, context["root"]["name"], json.dumps(context)),
                )
            return self.latest(db, key)


class Session:
    """Freeze the ranked queue. Browser inputs can select only known IDs."""

    def __init__(self, db, home, result):
        self.home = home
        root = db.execute("SELECT * FROM roots WHERE name=?", (result["volume"],)).fetchone()
        if not root:
            raise Stale("Unknown volume. Check the name and work directory.")
        self.root = dict(root)
        self.directory = Path(self.root["path"])
        self.store = Decisions(home, result.get("marks", True))
        self.sources = {}
        self.items = {}
        self.summary = {
            k: result[k]
            for k in ("volume", "analyzed", "potential_bytes", "version_bytes", "complete")
        }
        self.summary.update(
            skipped=len(result["skipped"]),
            excluded=len(result["excluded"]),
            errors=len(result["errors"]),
            warnings=len(result["warnings"]),
        )
        if any(
            error.get("error") == "Audio review requires one mono or stereo track"
            for error in result["errors"]
            if isinstance(error, dict)
        ):
            self.summary["review_hint"] = (
                "Automatic audio review needs one mono or stereo track. "
                "Use Inspect clip in the library to listen to other soundtracks."
            )
        elif any(text.endswith(media.NOT_PROBED) for text in result["warnings"]):
            self.summary["review_hint"] = "Use a light scan to collect missing clip durations."
        elif any(text.endswith(media.REMUX) for text in result["warnings"]):
            self.summary["review_hint"] = media.REMUX + "."
        for row in result["queue"]:
            sides = [row]
            if "reference" in row:
                sides.append(row["reference"])
            identity = [self.root[k] for k in ("name", "device", "inode")]
            identity.append(row["kind"])
            cards = []
            for item in sides:
                clip = db.execute(
                    "SELECT * FROM clips WHERE root=? AND path=?", (result["volume"], item["path"])
                ).fetchone()
                if not clip or clip["failure"] or (item is row and json.loads(clip["protections"])):
                    raise Stale("Queue changed. Rebuild the ranking.")
                meta = json.loads(clip["metadata"])
                video = next((s for s in meta["streams"] if s["codec_type"] == "video"), {})
                proxy = json.loads(clip["lrf"]) if item["source"] == "lrf" else None
                tracks = [s for s in meta["streams"] if s["codec_type"] == "audio"]
                token = secrets.token_urlsafe(24)
                start, end = item["interval"]
                identity.append([clip["path"], clip["stamp"], start, end])
                self.sources[token] = {
                    "path": clip["path"],
                    "stamp": clip["stamp"],
                    "lrf": proxy,
                    "companion": json.loads(clip["lrf"]) if clip["lrf"] else None,
                    "interval": item["interval"],
                    "duration": float(meta["duration"]),
                    "audio_tracks": len(tracks),
                }
                cards.append(
                    {
                        "id": token,
                        "path": item["path"],
                        "interval": item["interval"],
                        "preview": bool(proxy),
                        "size": clip["size"],
                        "duration": float(meta["duration"]),
                        "width": video.get("width"),
                        "height": video.get("height"),
                        "codec": video.get("codec_name"),
                        "fps": video.get("avg_frame_rate"),
                        "tracks": tracks,
                        "audio": bool(tracks),
                        "protected": item.get("protected", False),
                    }
                )
            key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            fields = (
                "rank",
                "kind",
                "score",
                "action",
                "reasons",
                "components",
                "audio_regions",
                "audio_seconds",
                "quiet_ranges",
                "visual_bytes",
                "version_bytes",
                "potential_bytes",
                "agreement",
            )
            self.items[key] = {
                **{k: row[k] for k in fields if k in row},
                "cards": cards,
                "key": key,
            }

        # Bind legacy decisions only when we can reconstruct their exact evidence key.
        if self.items:
            with self.store.open() as review, review:
                pending = review.execute("""SELECT DISTINCT segment FROM marks
                    WHERE segment NOT IN (SELECT segment FROM mark_context)""")
                for (key,) in pending.fetchall():
                    if key in self.items:
                        review.execute(
                            "INSERT OR IGNORE INTO mark_context VALUES(?,?,?)",
                            (key, self.root["name"], json.dumps(self.context(key))),
                        )

    def context(self, key):
        item = self.items[key]
        return {
            "root": {k: self.root[k] for k in ("name", "path", "device", "inode")},
            "item": item,
            "sources": {c["id"]: self.sources[c["id"]] for c in item["cards"]},
        }

    @classmethod
    def recovery(cls, db, home, volume, *, marks=True):
        """Open a volume without a ranking.

        A restore needs no saved marks or labels. With marks=False, it also works if review.sqlite
        is damaged. Purge and new plans must read them, so they still refuse then.
        """
        return cls(
            db,
            home,
            {
                "volume": volume,
                "marks": marks,
                "analyzed": 0,
                "potential_bytes": 0,
                "version_bytes": 0,
                "complete": True,
                "skipped": [],
                "excluded": [],
                "errors": [],
                "warnings": [],
                "queue": [],
            },
        )

    @cached_property
    def databases(self):
        """Catalog, decisions and journal for the cleanup checks, which run for every file."""
        names = ("catalog.sqlite", self.store.path.name, "cleanup.sqlite")
        return [Database(self.home / name) for name in names]

    def check_volume(self):
        if not catalog.online(self.root):
            if catalog.renumbered(self.root):
                raise Stale(
                    "The device number at this path changed. If it is the same drive, recover "
                    "pending quarantines with restore --at-root and this path, then use scan "
                    "--confirm-root. An interrupted purge that cannot be restored needs the old "
                    "device number. Otherwise reconnect the right drive."
                )
            raise Stale("Drive offline or replaced. Reconnect and restart review.")
        self.check_generation()

    @property
    def saved_root(self):
        """The mapping in the catalog. Recovery can use other live numbers."""
        return self.root

    def live(self, identity):
        """Translate a recorded file identity to the connected drive."""
        return identity

    def check_generation(self):
        saved = self.saved_root
        with closing(
            sqlite3.connect((self.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as db:
            row = db.execute(
                "SELECT generation,complete,device,inode,path FROM roots WHERE name=?",
                (saved["name"],),
            ).fetchone()
        if row != tuple(saved[k] for k in ("generation", "complete", "device", "inode", "path")):
            raise Stale("The catalog was rescanned. Restart review.")

    def check_target(self, token):
        """Read the current protection state rather than trusting the displayed row."""
        source = self.sources[token]
        with closing(
            sqlite3.connect((self.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT generation,stamp,protections,companions,failure FROM clips WHERE root=? AND path=?",
                (self.root["name"], source["path"]),
            ).fetchone()
        name = repr(source["path"])
        if (
            not row
            or row["generation"] != self.root["generation"]
            or row["stamp"] != source["stamp"]
        ):
            raise Stale(f"{name} changed since its review. Rescan, then review it again.")
        reasons = protection(row)
        if catalog.DAMAGED in reasons:
            raise Stale(damaged_entry([source["path"]], self.root["name"]))
        if reasons:
            raise Stale(
                f"{name} is protected ({', '.join(reasons)}). Change its decision before cleanup. "
                "A rescan helps only after the cause is gone."
            )

    @contextmanager
    def opened(self, token, preview=False):
        source = self.sources[token]
        self.check_volume()
        with media.open_checked(self.directory, source["path"], source["stamp"]) as original:
            if preview:
                proxy = source["lrf"]
                if not proxy:
                    raise KeyError(token)
                with media.open_checked(self.directory, proxy["path"], proxy["stamp"]) as f:
                    yield f
            else:
                yield original

    def snapshot(self):
        self.check_volume()
        states = self.store.read(self.items)
        return {
            **self.summary,
            "items": [dict(item, decision=states[key]) for key, item in self.items.items()],
        }

    def mark(self, body):
        if not isinstance(body, dict) or set(body) != {"key", "revision", "choice", "trim"}:
            raise ValueError("Malformed decision")
        key, revision, choice, trim = (body[k] for k in ("key", "revision", "choice", "trim"))
        if not isinstance(key, str) or key not in self.items:
            raise ValueError("Unknown segment")
        cards = self.items[key]["cards"]
        if (
            type(revision) is not int
            or revision < 0
            or choice not in (None, "keep", "trim", "delete")
        ):
            raise ValueError("Invalid decision")
        if choice == "trim":
            if (
                not isinstance(trim, list)
                or len(trim) != 2
                or not all(
                    type(t) in (float, int) and abs(t) < 1e10 and math.isfinite(t) for t in trim
                )
            ):
                raise ValueError("Invalid trim times")
            a, b = cards[0]["interval"]
            if not a <= trim[0] < trim[1] <= b:
                raise ValueError("Trim times must lie within this segment")
        elif trim is not None:
            raise ValueError("Unexpected trim times")
        with catalog_job(self.home, Stale):
            with ExitStack() as stack:
                for card in cards:
                    stack.enter_context(self.opened(card["id"], card["preview"]))
            return self.store.save(key, revision, choice, trim, self.context(key))
