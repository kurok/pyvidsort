"""Local catalog. A scan generation is usable only after successful traversal."""

import errno
import json
import math
import os
import re
import sqlite3
import stat
import sys
import unicodedata
from collections import OrderedDict, defaultdict
from fnmatch import fnmatchcase
from pathlib import Path

from . import flush, wording

SCHEMA = """
CREATE TABLE roots (
    name TEXT PRIMARY KEY, path TEXT NOT NULL, device INTEGER NOT NULL,
    inode TEXT NOT NULL, generation INTEGER NOT NULL, complete INTEGER NOT NULL
);
CREATE TABLE clips (
    root TEXT NOT NULL, path TEXT NOT NULL, generation INTEGER NOT NULL,
    size INTEGER NOT NULL, stamp TEXT NOT NULL, protections TEXT NOT NULL,
    companions TEXT NOT NULL, probe_key TEXT, metadata TEXT,
    PRIMARY KEY(root, path)
) WITHOUT ROWID;
CREATE INDEX by_size ON clips(root, generation, size);
PRAGMA user_version=1;
"""


def name_key(name):
    """Compare names by content. macOS returns decomposed accents from exFAT, FAT32 and HFS+."""
    return unicodedata.normalize("NFC", name)


def side_key(name):
    """Pair a recording with companions, ignoring case and the form of accents."""
    # Fold the decomposed form. Some composed letters fold differently from their capitals.
    return name_key(unicodedata.normalize("NFD", name).casefold())


def split_name(name):
    """Split off the extension as Python before 3.14 did.

    Use this rule for every clip and its companions. For "..mp4", Path.suffix depends on the
    Python version, and os.path.splitext finds no extension.
    """
    dot = name.rfind(".")
    return (name[:dot], name[dot:]) if 0 < dot < len(name) - 1 else (name, "")


def stem(path):
    return split_name(os.path.basename(path))[0]


def suffix(path):
    return split_name(os.path.basename(path))[1]


# Sony writes more files for C0001.MP4 or C0001.MXF: C0001M01.XML, C0001R01.BIM, C0001I01.PPN
# and C0001M02.KLV. Add only names from a public source, and write it to the applicability log.
SONY = {".xml": "m01", ".bim": "r01", ".ppn": "i01", ".klv": "m02"}
HOLD_MARKERS = {".keep", ".protect"}
# These companions carry recording data. LRF previews have separate pairing rules.
SIDECARS = {*SONY, ".xmp", ".srt", ".thm", ".wav", ".aac", ".lrv", ".smi", ".cpi", ".json", ".lrf"}
MARKED_SIDECARS = SIDECARS - {".lrf"}
COMPANIONS = MARKED_SIDECARS | HOLD_MARKERS | {".lock", ".tmp", ".part"}
# Finder names a copy "clip 2", "clip copy" or "clip copy 2".
COPIED = re.compile(r"(?: copy| [0-9]+)*$")


def companion_keys(name):
    """Return the side keys of the recordings that a neighboring file can belong to.

    The scan, archives, quarantine and purge must all use this rule.
    """
    base, ext = split_name(os.path.basename(name))
    key, ext = side_key(base), ext.casefold()
    tag = SONY.get(ext)
    if ext in HOLD_MARKERS and suffix(base).casefold() in MARKED_SIDECARS:
        # A marker can name a companion even when the companion is absent.
        return {key} | companion_keys(base)
    end = COPIED.search(key).start()
    if tag and key[:end].endswith(tag):
        # C0001M01 2.XML belongs to C0001 2.MP4, never to C0001.MP4.
        return {key, key[: end - len(tag)] + key[end:]}
    return {key}


def match_rank(path, patterns):
    """Return 0 for the exact spelling, 1 for the same text in another form, 2 for no match."""
    if any(fnmatchcase(path, pattern) for pattern in patterns):
        return 0
    path = name_key(path)
    return 1 if any(fnmatchcase(path, name_key(pattern)) for pattern in patterns) else 2


def matches(path, patterns):
    return match_rank(path, patterns) < 2


def resolve_paths(db, volume, paths):
    """Return the exact catalog spelling of typed paths. Leave unknown ones for the caller."""
    stored = {row[0] for row in db.execute("SELECT path FROM clips WHERE root=?", (volume,))}
    forms = {}
    for path in stored:
        forms.setdefault(name_key(path), []).append(path)
    result = []
    for path in paths:
        found = [path] if path in stored else forms.get(name_key(path), [])
        result.append(found[0] if len(found) == 1 else path)
    return result


def connect(home):
    wording.work_folder(home)
    db = flush.connect(home / "catalog.sqlite")
    try:
        return upgrade(db)
    except BaseException:
        db.close()
        raise


def upgrade(db):
    """Bring an open catalog to the current version."""
    db.row_factory = sqlite3.Row
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        db.executescript("BEGIN;\n" + SCHEMA + "\nCOMMIT;")
        version = 1
    if version == 1:
        db.executescript("""
        BEGIN;
        ALTER TABLE clips ADD COLUMN lrf TEXT;
        ALTER TABLE clips ADD COLUMN failure TEXT;
        UPDATE clips SET metadata=NULL, probe_key=NULL;
        CREATE TABLE signatures (
            root TEXT NOT NULL, path TEXT NOT NULL, mode TEXT NOT NULL,
            cache_key TEXT NOT NULL, features TEXT NOT NULL,
            PRIMARY KEY(root,path,mode)
        ) WITHOUT ROWID;
        PRAGMA user_version=2;
        COMMIT;
        """)
        version = 2
    if version == 2:
        db.executescript("""
        BEGIN;
        ALTER TABLE roots ADD COLUMN refresh INTEGER NOT NULL DEFAULT 0;
        PRAGMA user_version=3;
        COMMIT;
        """)
    elif version != 3:
        raise ValueError(f"Unsupported catalog version {version}. Use a newer pyvidsort.")
    return db


def identity(path):
    info = path.stat()
    if not path.is_dir():
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(path))
    return info.st_dev, info.st_ino


def numbers(folder):
    """Return the device and file number, or None for a folder that cannot be read."""
    try:
        info = folder.stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino


def ignores_case(folder):
    """Say whether a folder finds its files in another case too, or None if nobody can tell.

    Ask for a name that is there. The file in question can be in quarantine.
    """
    told = None
    if sys.platform == "darwin":
        try:
            # This is _PC_CASE_SENSITIVE of unistd.h.
            told = {0: True, 1: False}.get(os.pathconf(folder, 11))
        except (OSError, ValueError):
            pass
        if told:
            # Another program can replace a file during the check below, so do not ask twice.
            return True
    try:
        for name in os.listdir(folder):
            other = "".join(c.swapcase() if c.isascii() else c for c in name)
            if other == name:
                continue
            try:
                found = (folder / other).lstat()
            except FileNotFoundError:
                found = None
            try:
                info = (folder / name).lstat()
            except FileNotFoundError:
                continue  # It disappeared during the check.
            return found is not None and os.path.samestat(found, info)
    except (OSError, ValueError):
        return None
    return told


def same_name(folder, first, second):
    """Say whether two names in a folder lead to the same file. In doubt they do."""
    if name_key(first) == name_key(second):
        return True
    return side_key(first) == side_key(second) and ignores_case(folder) is not False


def same_place(folder, first, second):
    """Say whether two paths below a folder lead to the same file. In doubt they do."""
    first, second = Path(first).parts, Path(second).parts
    if len(first) != len(second):
        return False
    for one, two in zip(first, second):
        if not same_name(folder, one, two):
            return False
        folder /= one
    return True


DATA_VOLUME = Path("/System/Volumes/Data")


def folder_chain(path, read=numbers):
    """Identify a path and its parents. Text can differ by case, accents or a firmlink."""
    # A file that exists has reachable parents. Skip only missing folders below them.
    found = {read(folder): folder for folder in (path, *path.parents)}
    found.pop(None, None)
    # On macOS, /Users and /private belong to the data volume, but their parent is /.
    try:
        info = DATA_VOLUME.stat()
    except OSError:
        return found
    if any(device == info.st_dev for device, _ in found):
        found[info.st_dev, info.st_ino] = DATA_VOLUME
    return found


def inside(path, folder):
    """Check whether a path is a folder or lies below it, under any spelling."""
    if path.is_relative_to(folder):
        return True
    found = numbers(folder)
    return found is not None and found in folder_chain(path)


def same_folder(first, second):
    try:
        return identity(first) == identity(second)
    except OSError:
        return False


def stamp(info):
    # Inode values on removable or mounted filesystems can exceed signed int64.
    return json.dumps(
        [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink]
    )


# Shown as a protection. What the damaged entry said is unknown, so cleanup leaves the clip alone.
DAMAGED = "damaged catalog entry, scan again"


def saved(text):
    """Return a saved JSON value, or None if the text is damaged."""
    try:
        return json.loads(text) if isinstance(text, str) else None
    except (ValueError, RecursionError):
        return None


def number(value, low=0, high=1e12):
    """Tell if a saved value is a number within these limits. NaN is outside of all limits."""
    return type(value) in (int, float) and low <= value <= high


def saved_result(db, key):
    """Return the text of one saved analysis result, or None. The caller must check the text.

    SQLite refuses a text with a damaged character, so read the bytes.
    """
    sql = """SELECT CAST(features AS BLOB) FROM signatures
        WHERE root=? AND path=? AND mode=? AND cache_key=?"""
    row = db.execute(sql, key).fetchone()
    return row and row[0].decode(errors="replace")


def saved_stamp(text):
    """Return the six numbers of a saved stamp, or None if it is damaged."""
    state = saved(text)
    good = isinstance(state, list) and [type(value) for value in state] == [int] * 6
    # A time is up to 2**63 seconds, saved in nanoseconds. No drive gives a larger number.
    return state if good and all(abs(value) < 2**96 for value in state) else None


def saved_names(text):
    """Return saved protections or companions, or None if the list is damaged."""
    names = saved(text)
    good = isinstance(names, list) and all(isinstance(name, str) for name in names)
    return names if good else None


def saved_protections(text):
    names = saved_names(text)
    return [DAMAGED] if names is None else names


def saved_metadata(text):
    """Return a saved probe result, or None if there is none or if it is damaged."""
    data = saved(text)
    try:
        good = math.isfinite(float(data.get("duration") or 0))
        good = good and isinstance(data.get("created") or "", str)
        good = good and all(
            isinstance(stream["codec_type"], str)
            and isinstance(stream.get("tags", {}), dict)
            and {type(stream.get("width", 0)), type(stream.get("height", 0))} == {int}
            for stream in data.get("streams", [])
        )
    except (TypeError, ValueError, LookupError, AttributeError, OverflowError):
        return None
    known = {"duration", "created", "streams"}.intersection(data)
    return data if good and (known or not data) else None


def is_whole(metadata):
    """Tell a complete probe result from a part of one. Every probe lists the streams."""
    return "streams" in (metadata or {})


def is_finished(metadata):
    """Say whether a scan can keep a saved probe result. No probe saves one without video."""
    streams = (metadata or {}).get("streams", [])
    return any(stream["codec_type"] == "video" for stream in streams)


def saved_probe(text):
    """Return a complete saved probe result, or an empty one if a light scan must repeat it."""
    data = saved_metadata(text)
    return data if is_whole(data) else {}


def saved_lrf(text):
    """Return the saved LRF preview, or None for a clip without one. Refuse a damaged one."""
    if text is None:
        return None
    lrf = saved(text)
    if (
        not isinstance(lrf, dict)
        or not isinstance(lrf.get("path"), str)
        or type(lrf.get("size", 0)) is not int
        or saved_stamp(lrf.get("stamp")) is None
    ):
        raise ValueError("Damaged catalog entry. Scan its volume again.")
    return lrf


def saved_clip(row):
    """Return the protections and the metadata of a clip. Any damage protects the clip."""
    protections, metadata = saved_names(row["protections"]), saved_metadata(row["metadata"])
    try:
        saved_lrf(row["lrf"])
        good = (
            protections is not None
            and saved_names(row["companions"]) is not None
            and saved_stamp(row["stamp"]) is not None
            and (metadata is not None or row["metadata"] is None)
        )
    except ValueError:
        good = False
    return [*(protections or ()), *([] if good else [DAMAGED])], metadata or {}


def coarse_stamp(stamp):
    # Whole seconds and clocks rounded to 10 ms can hide same-size replacements. So can damage.
    state = saved_stamp(stamp)
    return state is None or state[3] % 10_000_000 == state[4] % 10_000_000 == 0


def same_files(rows):
    """Group the paths of each file that has more paths than links.

    A folder that is mounted twice shows each of its files twice. A hard link does so too, but
    the file counts its links, and the scan protects it. If the drive does not count them, a
    hard link looks like a second mount.
    """
    files = defaultdict(list)
    for path, stamp in rows:
        # The command that reads a clip with a damaged stamp reports it.
        state = saved_stamp(stamp)
        # A drive can give every empty file the same number.
        if state and state[2]:
            files[tuple(state[:4])].append((path, state[5]))
    return [
        sorted(path for path, _ in paths)
        for paths in files.values()
        # Some file systems report no links.
        if len(paths) > max(1, *(links for _, links in paths))
    ]


def repeated_bytes(groups, stamps):
    """Return the size that a total of all listed paths counts too often."""
    total = 0
    for group in groups:
        _, _, size, _, _, links = json.loads(stamps[group[0]])
        total += (len(group) - max(1, links)) * size
    return total


def other_paths(groups):
    """Say for each path which others lead to the same file."""
    return {
        path: "same file as " + ", ".join(repr(other) for other in group if other != path)
        for group in groups
        for path in group
    }


def listed_twice(db, root):
    """Find such paths in the last scan. A list of an earlier version does not mark them."""
    return same_files(
        db.execute(
            "SELECT path,stamp FROM clips WHERE root=? AND generation=?",
            (root["name"], root["generation"]),
        )
    )


def second_paths(db, root, clips=()):
    """Say why an analysis leaves a path out. It reads each file under one path only."""
    found = {}
    for group in listed_twice(db, root):
        first, *others = [path for path in group if not clips or path in clips] or [None]
        found.update(dict.fromkeys(others, f"same file as {first!r}"))
    return found


# Volumes that a person retired, because their drives are gone. Their holds and marks still protect
# the same files on other volumes, so the rows stay, also if a volume with the name returns. An
# earlier pyvidsort ignores both tables, so the version of the catalog stays the same.
RETIRED_TABLE = """CREATE TABLE IF NOT EXISTS retired_volumes (
    number INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, device INTEGER NOT NULL,
    inode TEXT NOT NULL, generation INTEGER NOT NULL, refresh INTEGER NOT NULL,
    clips INTEGER NOT NULL, scanned TEXT, twin TEXT, files TEXT NOT NULL, list TEXT NOT NULL,
    retired TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"""
SCANS_TABLE = """CREATE TABLE IF NOT EXISTS last_scans (
    root TEXT PRIMARY KEY, finished TEXT NOT NULL) WITHOUT ROWID"""


def has_table(db, name):
    sql = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?"
    return bool(db.execute(sql, (name,)).fetchone()[0])


def retired(db, name):
    """Return the last retirement of a volume name, or None."""
    return next(iter(retirements(db, name)), None)


def retirements(db, name):
    """Return every retirement of a volume name, the last one first."""
    if not has_table(db, "retired_volumes"):
        return []
    sql = "SELECT * FROM retired_volumes WHERE name=? ORDER BY number DESC"
    return db.execute(sql, (name,)).fetchall()


def is_retired(db, name):
    """Say whether a volume was retired and has no new list under its name."""
    listed = db.execute("SELECT 1 FROM roots WHERE name=?", (name,)).fetchone()
    return not listed and retired(db, name) is not None


def is_known(db, name):
    """Say whether a volume is in the list or was retired. Its labels exist in both cases."""
    known = db.execute("SELECT 1 FROM roots WHERE name=?", (name,)).fetchone()
    return bool(known or retired(db, name))


def note_scan(db, name):
    """Save when the last complete scan ended. Call it in the transaction of the scan."""
    db.execute(SCANS_TABLE)
    db.execute("INSERT OR REPLACE INTO last_scans VALUES(?,CURRENT_TIMESTAMP)", (name,))


def last_scan(db, name):
    """Return the time in UTC, or None if only an earlier pyvidsort scanned the volume."""
    if not has_table(db, "last_scans"):
        return None
    row = db.execute("SELECT finished FROM last_scans WHERE root=?", (name,)).fetchone()
    return row and row[0]


class Moved(ValueError):
    """The folder of a volume has another path or identity than in the catalog."""


def begin(db, name, path, confirm, *, force=False, check_remap=None, expected_root=None):
    device, inode = identity(path)
    if expected_root is not None and (path, device, inode) != expected_root:
        raise ValueError("The authorized scan folder changed. Reconnect and restart the workspace.")
    old = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    # The labels of a retired volume belong to its name, so this name needs the same confirmation.
    known = [old] if old else retirements(db, name)
    remap = bool(known) and (str(path), device, inode) not in [
        (row["path"], row["device"], int(row["inode"])) for row in known
    ]
    if remap and not confirm:
        raise Moved(
            f"{name!r} changed location or identity. Check the drive, "
            "then use --confirm-root or choose a new --volume name."
        )
    if old and remap and check_remap:
        check_remap(old)
    # A retired volume counts on. An open page or a plan of before must not fit the new list.
    before = next(iter(known), None)
    generation = before["generation"] + 1 if before else 1
    refresh = before["refresh"] if before else 0
    with db:
        if force or remap:
            refresh += 1
            # Invalidate the entire volume before traversal, even if the scan is interrupted.
            db.execute("UPDATE clips SET probe_key=NULL, metadata=NULL WHERE root=?", (name,))
            db.execute("DELETE FROM signatures WHERE root=?", (name,))
        # Existing clip IDs and recovery records still belong to the published mapping.
        db.execute(
            """INSERT INTO roots VALUES (?,?,?,?,?,0,?)
               ON CONFLICT(name) DO UPDATE SET generation=excluded.generation,
                   complete=0, refresh=excluded.refresh""",
            (name, str(path), device, str(inode), generation, refresh),
        )
    return generation, device, inode, remap


def online(root):
    try:
        path = Path(root["path"])
        return path.resolve(strict=True) == path and identity(path) == (
            root["device"],
            int(root["inode"]),
        )
    except OSError:
        return False


def renumbered(root):
    """Check for the same folder number under another device number. Alone it proves nothing."""
    try:
        path = Path(root["path"])
        device, inode = identity(path)
        return (
            path.resolve(strict=True) == path
            and inode == int(root["inode"])
            and device != root["device"]
        )
    except OSError:
        return False


# Reserve exact managed names only, including interrupted reference writes.
PREVIEW = re.compile(
    r"(?:reference-[0-9a-f]{32}|sample-[0-9a-f]{64}|[0-9a-f]{32}\.partial)\.preview"
)


def managed_preview(name, info):
    return bool(PREVIEW.fullmatch(name) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def saved_frame(name):
    """A person saved this picture on purpose. All other managed names are temporary."""
    return name.startswith("reference-")


class PreviewIndex:
    """One eviction order per locked job, including any new samples."""

    def __init__(self, directory):
        self.directory = directory
        entries = []
        for name in os.listdir(directory):
            if not name.endswith(".preview"):
                continue
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if managed_preview(name, info):
                entries.append((info.st_atime_ns, name, info))
        self.entries = OrderedDict((name, info) for _, name, info in sorted(entries))
        self.size = sum(info.st_size for info in self.entries.values())
        self.removed = 0
        self.evicted = {True: 0, False: 0}

    def evict(self, name):
        info = self.entries[name]
        current = os.stat(name, dir_fd=self.directory, follow_symlinks=False)
        if stamp(current) != stamp(info) or current.st_atime_ns != info.st_atime_ns:
            raise OSError("Preview changed during pruning. Retry the operation.")
        os.unlink(name, dir_fd=self.directory)
        del self.entries[name]
        self.size -= info.st_size
        self.removed += info.st_size
        self.evicted[saved_frame(name)] += 1

    def prune(self, maximum, frames=False):
        """Evict temporary pictures first. Saved frames follow only on explicit request."""
        while self.size > maximum and self.entries:
            name = next((n for n in self.entries if not saved_frame(n)), None)
            if name is None and frames:
                name = next(iter(self.entries))
            if name is None:
                break
            self.evict(name)

    def report(self):
        frames = [info.st_size for name, info in self.entries.items() if saved_frame(name)]
        return {
            "cache_bytes": self.size,
            "pruned_bytes": self.removed,
            "saved_frames": len(frames),
            "saved_frame_bytes": sum(frames),
            "pruned_frames": self.evicted[True],
            "pruned_samples": self.evicted[False],
        }


CACHE_FIELDS = (
    "cache_bytes",
    "pruned_bytes",
    "saved_frames",
    "saved_frame_bytes",
    "pruned_frames",
    "pruned_samples",
)


def cache(home, max_bytes=None, frames=False):
    folder = home / "previews"
    if not folder.is_dir() or folder.is_symlink():
        return dict.fromkeys(CACHE_FIELDS, 0)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        index = PreviewIndex(directory)
        if max_bytes is not None:
            index.prune(max_bytes, frames)
        return index.report()
    finally:
        os.close(directory)


def stats(db, home):
    from .mounts import Drives
    from .review import still_waiting

    roots, listed = [], db.execute("SELECT * FROM roots ORDER BY name").fetchall()
    connected = Drives(home).connected(listed, still_waiting)
    for root in listed:
        count, size = db.execute(
            "SELECT count(*), coalesce(sum(size),0) FROM clips WHERE root=?", (root["name"],)
        ).fetchone()
        stamps = dict(db.execute("SELECT path,stamp FROM clips WHERE root=?", (root["name"],)))
        size -= repeated_bytes(same_files(stamps.items()), stamps)
        state = {None: "did not answer", False: "offline"}.get(
            connected[root["name"]], "complete" if root["complete"] else "incomplete"
        )
        roots.append(
            {
                "volume": root["name"],
                "path": root["path"],
                "state": state,
                "catalog_entries": count,
                "logical_bytes": size,
            }
        )

    def size_of(pattern):
        return sum(p.stat().st_size for p in home.glob(pattern) if p.is_file())

    return dict(
        roots=roots,
        database_bytes=size_of("catalog.sqlite"),
        review_bytes=size_of("review.sqlite"),
        cleanup_bytes=size_of("cleanup.sqlite"),
        plan_bytes=size_of("plans.sqlite"),
        batch_bytes=size_of("batches.sqlite"),
        archive_bytes=size_of("archive.sqlite") + size_of("archive-*.jsonl"),
        journal_bytes=size_of("*.sqlite-*"),
        temp_bytes=size_of("*.tmp"),
        **cache(home),
    )
