"""Copy reviewed keepers and their known companions. Never open source media for writing."""

import errno
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from . import catalog, flush, library, media, searches, wording
from . import quarantine as storage
from .commands import command
from .holds import brief
from .options import HELP
from .review import RECONNECT, Stale, overlapping
from .scan import COMPANIONS, SIDECARS, VIDEO, describe_unmatched, unmatched

# The clips that a person marked as favorites.
FAVORITES = {"favorite": True}
# The others are previews, or need the other files of a camera card.
SUPPORTED = SIDECARS - {".lrv", ".smi", ".cpi"}
BLOCK = 1024 * 1024
OVERLAP = "Volume {} can overlap the archive folder."
UNCHANGED = " Nothing was copied."
OTHERS = " To copy only the clips of another volume, use --volume with its name."
UNMATCHED = (
    " To copy such a file with its clip, give it the matching name, scan again and repeat the "
    "archive, in the terminal with --resume. A file that you copy by hand is reported again."
)


class Interrupted(KeyboardInterrupt):
    """Ctrl-C after the manifest was created. Carries its path to the terminal message."""

    def __init__(self, manifest):
        super().__init__()
        self.manifest = manifest


def add_command(commands, common):
    p = commands.add_parser(
        "archive",
        parents=[common],
        allow_abbrev=False,
        help="copy reviewed keepers and verified companions",
    )
    p.add_argument("--volume", help=f"{HELP['only_volume']}. {HELP['search_volume']}")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "--clip", action="append", help=HELP["clip_id"] + ". It must have the choice Keep"
    )
    choice.add_argument(
        "--collection",
        metavar="NAME",
        help="saved search. The name favorites means the clips that you marked as favorites. If a "
        "saved search has this name too, use --favorite or --saved-search",
    )
    choice.add_argument(
        "--favorite", action="store_true", help="the clips that you marked as favorites"
    )
    choice.add_argument(
        "--saved-search", metavar="NAME", help="saved search, also one with the name favorites"
    )
    p.add_argument(
        "--dest",
        required=True,
        type=Path,
        help="existing folder for the copies, outside every scanned folder",
    )
    p.add_argument(
        "--resume",
        action="store_true",
        help="continue an interrupted archive or add clips to a finished one, and check the copies "
        "that are there",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help=HELP["preview"])
    mode.add_argument(
        "--apply",
        action="store_true",
        help="write the copies and read each one back. If a selected clip does not have the choice "
        "Keep, nothing is copied",
    )


def destination(index, home, path):
    if path.is_symlink():
        raise Stale("Choose a real archive directory.")
    path = wording.real_folder(path.expanduser())
    if catalog.inside(path, home) or catalog.inside(home, path):
        raise Stale("Archive and source or work folders must be separate.")
    scanned = [
        f"volume {name!r} at {str(folder)!r}"
        for name, folder in overlapping(index, path, OVERLAP, both=True)
    ]
    if scanned:
        raise Stale(
            f"The destination overlaps a scanned folder: {', '.join(scanned)}. Choose a new "
            "folder outside every scanned folder. Files that are already in the destination "
            "stay as they are."
        )
    device, inode = catalog.identity(path)
    dest = SimpleNamespace(directory=path, root={"device": device, "inode": str(inode)})
    with storage.directory(dest) as fd:
        storage.require_moves(fd)
        if not os.access(".", os.W_OK, dir_fd=fd):
            raise Stale("Archive directory is not writable.")
    return dest


def archive_prefix(item, path, layout):
    prefix = Path(storage.component(item["volume"]))
    if layout == "date":
        created = item.get("created")
        if isinstance(created, str):
            if created.endswith("Z"):
                created = created[:-1] + "+00:00"
            try:
                date = datetime.fromisoformat(created)
            except ValueError:
                pass
            else:
                return prefix / f"{date.year:04d}" / f"{date.month:02d}" / f"{date.day:02d}"
        return prefix / "Undated"
    if layout == "format":
        ext = catalog.suffix(path)[1:]
        return prefix / (ext.lower() if ext.isascii() and ext.isalnum() else "other")
    return prefix


class Listing:
    """The names in one folder, sorted by the side keys of the recordings."""

    def __init__(self, names):
        self.names = names
        self.held = False
        self.companions = defaultdict(list)
        self.videos = defaultdict(list)
        for name in names:
            if name.casefold() in catalog.HOLD_MARKERS:
                self.held = True
            suffix = catalog.suffix(name).casefold()
            if suffix in COMPANIONS or suffix == ".lrf":
                for key in catalog.companion_keys(name):
                    self.companions[key].append(name)
            if suffix in VIDEO:
                self.videos[catalog.side_key(catalog.stem(name))].append(name)


def listed(folder, place, listings, live):
    """List a folder, and sort its names only once. Thousands of clips can share one folder.

    A preview also reads the folder only once. With live, each call reads it again.
    """
    saved = listings.get(place)
    if saved and not live:
        return saved
    names = os.listdir(folder)
    if not saved or saved.names != names:
        saved = listings[place] = Listing(names)
    return saved


def check_owner(name, videos):
    """Refuse a file that differently named recordings can claim, such as C0001M01.XML."""
    owners = catalog.companion_keys(name) & videos.keys()
    if len(owners) > 1:
        found = sorted(video for key in owners for video in videos[key])
        raise Stale(
            f"{name!r} can belong to {' or '.join(map(repr, found))}. Copy these files yourself."
        )


def members(index, item, layout="source", folders=None, listings=None, live=True):
    if item["data"]["choice"] != "keep":
        raise Stale("Archive needs an explicit whole-clip Keep decision.")
    if set(item["protections"]) - {"companion"}:
        raise Stale("Unsupported camera structure, recording lock or protected media.")
    root = library.checked(index, item)
    source = SimpleNamespace(directory=Path(root["path"]), root=root)
    path = Path(item["path"])
    prefix = archive_prefix(item, path, layout)
    row = index.execute(
        "SELECT companions,lrf FROM clips WHERE root=? AND path=?", (item["volume"], item["path"])
    ).fetchone()
    expected = set(json.loads(row["companions"]))
    proxy = json.loads(row["lrf"]) if row["lrf"] else None
    keys = {catalog.side_key(catalog.stem(path)), catalog.side_key(path.name)}
    if proxy:
        proxy_name = Path(proxy["path"]).name
        expected.add(proxy_name)
        keys.add(catalog.side_key(proxy_name))
    files = []
    with storage.directory(source, path.parent) as folder:
        place = Path(item["volume"]) / path.parent
        listing = listed(folder, place, {} if listings is None else listings, live)
        if listing.held:
            raise Stale("Folder is marked as protected media. Inspect and rescan.")
        found = {s for key in keys for s in listing.companions.get(key, ()) if s != path.name}
        wrong = found ^ expected | {
            s for s in found if catalog.suffix(s).casefold() not in SUPPORTED
        }
        if wrong:
            raise Stale(
                f"Companion set changed or unsupported: {', '.join(map(repr, sorted(wrong)))}. "
                "Inspect and rescan."
            )
        for name in sorted(found):
            check_owner(name, listing.videos)
        if folders is not None:
            _, clips = folders.setdefault(place, (listing.names, []))
            clips.append(path.name)
        for name in [path.name, *sorted(found)]:
            info = storage.info_at(folder, name)
            if (
                not info
                or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_dev != root["device"]
            ):
                raise Stale(f"Missing, linked or cross-device member: {name!r}.")
            relative = path.parent / name
            stamp = catalog.stamp(info)
            if (
                name == path.name
                and stamp != item["stamp"]
                or proxy
                and str(relative) == proxy["path"]
                and stamp != proxy["stamp"]
            ):
                raise Stale("Recording or LRF changed.")
            target = prefix / relative
            files.append(
                {
                    "id": item["id"],
                    "revision": item["revision"],
                    "volume": item["volume"],
                    "source": str(relative),
                    "output": str(target),
                    "stamp": stamp,
                    "size": info.st_size,
                }
            )
    return files


def journal(home):
    db = flush.connect(home / "archive.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS transfers (target TEXT PRIMARY KEY, data TEXT)")
    return db


def key(dest, entry):
    return json.dumps([str(dest.directory), dest.root, entry["output"]])


def save(db, dest, entry, record):
    with db:
        db.execute(
            "INSERT OR REPLACE INTO transfers VALUES(?,?)", (key(dest, entry), json.dumps(record))
        )


def load(db, dest, entry):
    row = db.execute(
        "SELECT CAST(data AS BLOB) FROM transfers WHERE target=?", (key(dest, entry),)
    ).fetchone()
    if row is None:
        return None
    try:
        record = json.loads(row[0])
        identity, temp = record["identity"], record["temp"]
        good = (
            isinstance(record["entry"], dict)
            and isinstance(temp, str)
            and re.fullmatch(r"\.pyvidsort-[0-9a-f]{32}\.part", temp)
            and isinstance(identity, list)
            and len(identity) == 2
            and all(type(n) is int and n >= 0 for n in identity)
        )
        if good and "verified" in record:
            proof = record["verified"]
            good = (
                isinstance(proof, list)
                and len(proof) == 5
                and all(type(n) is int for n in proof[:4])
                and proof[:2] == identity
                and proof[2] >= 0
                and isinstance(proof[4], str)
                and re.fullmatch("[0-9a-f]{64}", proof[4])
            )
        if good:
            return record
    except (ValueError, TypeError, LookupError, RecursionError):
        pass
    raise Stale(
        f"Found a damaged archive transfer record for {entry['output']!r}. "
        "Inspect the destination and archive.sqlite."
    )


def same_transfer(saved, entry):
    # A tag or a note changes only the revision. members() checks Keep and the source again.
    return {**saved, "revision": None} == {**entry, "revision": None}


def existing(db, dest, entry, resume):
    target = Path(entry["output"])
    record = load(db, dest, entry)
    try:
        with storage.directory(dest, target.parent) as folder:
            info = storage.info_at(folder, target.name)
            if record is None:
                if info:
                    raise Stale(f"An untracked archive destination exists: {entry['output']!r}.")
                return "new", 0
            same = same_transfer(record["entry"], entry)
            if same and not resume:
                raise Stale(
                    f"Tracked destination {entry['output']!r}. Repeat the command with --resume "
                    "to check or complete this copy and to add new clips."
                )
            if not same:
                raise Stale(
                    f"Tracked destination {entry['output']!r}. "
                    "Resume requires the original selection and sources."
                )
            temp = storage.info_at(folder, record["temp"])
            if bool(temp) == bool(info):
                raise Stale("Missing or ambiguous archive data. Inspect the destination.")
            obj = temp or info
            if (
                not stat.S_ISREG(obj.st_mode)
                or obj.st_nlink != 1
                or [obj.st_dev, obj.st_ino] != record["identity"]
                or obj.st_size > entry["size"]
            ):
                raise Stale("Archive member changed or linked.")
            if info and not record.get("verified"):
                raise Stale("An unverified file occupies the destination.")
            return ("verify" if info else "resume"), obj.st_size
    except FileNotFoundError:
        if record:
            raise Stale("Archive directory missing.") from None
        return "new", 0


def prepare(index, home, items, dest, resume, *, layout="source", live=False):
    """Plan the copies. Directly before a copy, live reads the source folder for each clip."""
    if layout not in ("source", "date", "format"):
        raise ValueError("Archive layout must be source, date or format.")
    if not items:
        raise ValueError("Select reviewed keepers.")
    files = []
    errors = []
    seen = set()
    folders = {}
    listings = {}
    required = 0
    with closing(journal(home)) as db, storage.directory(dest) as fd:
        free = storage.available(fd)
        for item in items:
            try:
                for entry in members(index, item, layout, folders, listings, live):
                    normalized = library.key(entry["output"])
                    if normalized in seen:
                        raise Stale(f"Overlapping archive names: {entry['output']!r}.")
                    seen.add(normalized)
                    state, done = existing(db, dest, entry, resume)
                    files.append({**entry, "action": state, "copied_bytes": done})
                    required += entry["size"] - done
            except (OSError, Stale) as exc:
                errors.append({"path": item["path"], "error": wording.plain(exc)})
    if required and free < required + storage.RESERVE:
        errors.append({"error": "Insufficient destination space including the safety reserve."})
    loose = sorted(
        (folder / name).as_posix()
        for folder, (names, clips) in folders.items()
        for name in unmatched(names, clips)
    )
    return {
        **({"layout": layout} if layout != "source" else {}),
        "destination": str(dest.directory),
        "identity": dest.root,
        "members": files,
        "files": len(files),
        "required_bytes": required,
        "free_bytes": free,
        "unmatched": loose,
        "warnings": [line + UNMATCHED for line in describe_unmatched(loose)],
        "errors": errors,
        "applied": False,
    }


def parents(dest, target):
    """Create the folders above a file. Return False if a refusal leaves one unconfirmed."""
    synced = True
    rel = Path(".")
    for part in target.parent.parts:
        with storage.directory(dest, rel) as fd:
            info = storage.info_at(fd, part)
            if not info:
                os.mkdir(part, 0o700, dir_fd=fd)
                os.fsync(fd)
            elif not stat.S_ISDIR(info.st_mode):
                raise Stale("Destination component is not a directory.")
            else:
                # The run that created it can have been killed before this step.
                synced = flush.sync(fd) and synced
        rel /= part
    return synced


def copy_stream(src, out, already):
    """Never append to an unverified prefix, even on an interrupted transfer."""
    digest = hashlib.sha256()
    remaining = already
    while remaining:
        count = min(remaining, BLOCK)
        chunk = src.read(count)
        if len(chunk) != count or out.read(count) != chunk:
            raise Stale("Partial copy does not match the source.")
        remaining -= count
        digest.update(chunk)
    while block := src.read(BLOCK):
        if out.write(block) != len(block):
            raise OSError("Short archive write")
        digest.update(block)
    out.flush()
    os.fsync(out.fileno())
    out.seek(0)
    proof = storage.fingerprint(out)
    if proof[-1] != digest.hexdigest():
        raise Stale("Destination readback differs.")
    return proof


def transfer(db, index, home, dest, entry, resume):
    """Copy or verify one file. Return its status and if the drive confirmed that it is stored."""
    target = Path(entry["output"])
    root = index.execute("SELECT * FROM roots WHERE name=?", (entry["volume"],)).fetchone()
    if not catalog.online(root):
        raise Stale("Source disconnected.")
    synced = parents(dest, target)
    state, done = existing(db, dest, entry, resume)
    with storage.directory(dest, target.parent) as fd:
        storage.require_moves(fd)
        if entry["size"] > done and storage.available(fd) < entry["size"] - done + storage.RESERVE:
            raise Stale("Destination space fell below the reserve.")
        with media.open_checked(Path(root["path"]), entry["source"], entry["stamp"]) as src:
            if state == "new":
                temp = ".pyvidsort-" + secrets.token_hex(16) + ".part"
                outfd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600, dir_fd=fd)
                info = os.fstat(outfd)
                record = {"entry": entry, "temp": temp, "identity": [info.st_dev, info.st_ino]}
            else:
                record = load(db, dest, entry)
                temp = record["temp"]
                if state == "verify":
                    storage.verify(fd, target.name, record["verified"])
                    if storage.fingerprint(src)[-1] != record["verified"][-1]:
                        raise Stale("Archive no longer matches the source.")
                    # The run that copied it can have stopped before the drive stored it.
                    synced = flush.sync(fd) and synced
                    return "reverified", flush.store(fd) and synced
                outfd = os.open(
                    storage.component(temp), os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
                )
            with os.fdopen(outfd, "r+b") as out:
                info = os.fstat(outfd)
                if (
                    [info.st_dev, info.st_ino] != record["identity"]
                    or info.st_size != done
                    or info.st_nlink != 1
                ):
                    raise Stale("Staging identity changed.")
                # A record without its file blocks every later run, so store the file first.
                os.fsync(fd)
                flush.store(fd)
                save(db, dest, entry, record)
                proof = copy_stream(src, out, done)
                if proof[2] != entry["size"]:
                    raise Stale("Unexpected archive length.")
                # On macOS fsync alone can leave the contents in the drive's cache.
                # Store them before the final name can survive a power loss. Linux
                # already waited for the file in copy_stream.
                if flush.whole_volume():
                    synced = flush.store(out.fileno()) and synced
        if not catalog.online(root):
            raise Stale("Source disconnected during transfer.")
        record["verified"] = proof
        save(db, dest, entry, record)
        # A file under its final name without this record blocks every later run. The first
        # record can get lost without harm, so it does not wait for the computer's drive.
        flush.store_folder(home)
        with storage.directory(dest, target.parent) as current:
            if not os.path.samestat(os.fstat(current), os.fstat(fd)):
                raise Stale("Destination directory changed.")
            storage.verify(fd, temp, proof)
            # The report and the manifest say next that this file is in place. The log needs no
            # further record, because a resume looks for the file under both names. Earlier
            # versions added "published" to the record, and nothing has ever read it.
            stored = storage.move(fd, temp, fd, target.name) and synced
            storage.verify(fd, target.name, proof)
        return "verified", stored


def note(out, dest, member, errors):
    out.write(json.dumps({**member, "destination": str(dest.directory), "errors": errors}) + "\n")
    out.flush()
    os.fsync(out.fileno())


def problem(dest, exc):
    """Name a lost drive. macOS reports only "Bad file descriptor" for it."""
    advice = "again, then repeat the archive, in the terminal with --resume."
    try:
        with storage.directory(dest):
            pass
    except PermissionError:
        return wording.plain(exc)
    except (OSError, Stale):
        return (
            f"The destination drive at {str(dest.directory)!r} was disconnected or replaced. "
            f"Connect it {advice}"
        )
    if isinstance(exc, OSError) and exc.errno == errno.EBADF:
        return (
            f"The source drive or the destination drive at {str(dest.directory)!r} was "
            f"disconnected. Connect both {advice}"
        )
    return wording.plain(exc)


def apply(index, home, items, dest, resume, plan):
    layout = plan.get("layout", "source")
    fresh = prepare(index, home, items, dest, resume, layout=layout, live=True)
    if fresh["errors"] or fresh["members"] != plan["members"] or plan["errors"]:
        raise Stale("Archive plan changed or blocked. Preview again.")
    report = {**fresh, "applied": True, "verified": 0}
    manifest = home / ("archive-" + secrets.token_hex(12) + ".jsonl")
    report["manifest"] = str(manifest)
    stopped = False
    try:
        with closing(journal(home)) as db, manifest.open("x", encoding="utf-8") as out:
            for member in report["members"]:
                entry = {k: v for k, v in member.items() if k not in ("action", "copied_bytes")}
                try:
                    status, stored = transfer(db, index, home, dest, entry, resume)
                    member.update(status=status, drive_confirmed=stored)
                    if not stored:
                        report["unconfirmed"] = flush.UNCONFIRMED
                    report["verified"] += 1
                except (OSError, Stale, sqlite3.Error) as exc:
                    member["status"] = "failed"
                    report["errors"].append({"path": entry["output"], "error": problem(dest, exc)})
                except KeyboardInterrupt:
                    stopped = True
                    note(out, dest, {**member, "status": "interrupted"}, report["errors"])
                    raise
                note(out, dest, member, report["errors"])
                if report["errors"]:
                    break
    except (KeyboardInterrupt, OSError) as exc:
        # A full disk must not hide the interrupt. The transfer log is enough to resume.
        if isinstance(exc, OSError) and not stopped:
            raise
        raise Interrupted(manifest if manifest.exists() else None) from exc
    return report


def selected(db, args):
    """Return the filters that the options of archive stand for."""
    if args.clip:
        return {}
    if args.saved_search is not None:
        return searches.collection(db, args.saved_search, args.volume)
    if not args.favorite:
        # Upper and lower case do not matter in the name of a saved search.
        if library.key(args.collection) != "favorites":
            return searches.collection(db, args.collection, args.volume)
        for row in searches.load(db):
            if library.key(row.name) == "favorites":
                raise Stale(
                    "The name favorites has two meanings here, so nothing was copied. For the "
                    "clips that you marked as favorites, use --favorite. For your saved search, "
                    f"use --saved-search {brief(row.name)}."
                )
    return dict(FAVORITES)


def execute(index, home, args):
    dest = destination(index, home, args.dest)
    with library.connect(home) as db:
        q = selected(db, args)
        others = "" if searches.has_volume(args, q) else OTHERS
        q["include_offline"] = True
        if args.volume:
            q["volume"] = args.volume
        volume = q.get("volume")
        favorites = {**q, "volume": None} == {**FAVORITES, "include_offline": True, "volume": None}
        # Without --resume, a second run stops at the copies of the first one. A copy must not leave
        # out a clip because its volume did not answer.
        step = library.Step(
            "then repeat this command with --resume", RECONNECT + UNCHANGED + others
        )
        items, damaged = library.selection(index, db, q, args.clip, step=step)
        if args.clip and len(items) != len(args.clip):
            raise Stale("Unknown or repeated keeper." + library.hidden_id(index, args.volume))
        if favorites and not items:
            where = f" on the volume {volume!r}" if volume else ""
            raise Stale(
                f"No clip{where} is marked as a favorite, so there is nothing to copy. To mark one: "
                + command("decide", "CLIP_ID", "--keep", "--favorite")
            )
        plan = prepare(index, home, items, dest, args.resume)
        if args.apply and not plan["errors"]:
            plan = apply(index, home, items, dest, args.resume, plan)
        plan["warnings"] += damaged
        return plan
