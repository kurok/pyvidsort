"""Reversible, same-filesystem moves and checked edit generation."""

import ctypes
import hashlib
import json
import os
import sqlite3
import stat
import struct
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

from . import catalog, media
from .resources import Budget
from .review import Stale

VAULT = ".pyvidsort-quarantine"
RESERVE = 64 << 20
# Entries that no longer need recovery. "missing" is a file that vanished during a purge.
FINISHED = frozenset({"restored", "purged", "missing"})


def component(name):
    if not name or name in (".", "..") or "/" in name:
        raise Stale("Unsafe file name.")
    return name


@contextmanager
def directory(session, relative=".", create=False):
    """Open beneath the pinned volume without following links or crossing devices."""
    root = session.root
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(session.directory, flags)
    try:
        info = os.fstat(fd)
        if (info.st_dev, str(info.st_ino)) != (root["device"], root["inode"]):
            raise Stale("Source drive changed.")
        for part in Path(relative).parts:
            component(part)
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    if part != VAULT:
                        raise Stale("Quarantine destination already exists.") from None
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if os.fstat(fd).st_dev != root["device"]:
                raise Stale("Cross-device operation blocked.")
        yield fd
    finally:
        os.close(fd)


def info_at(folder, name):
    try:
        return os.stat(component(name), dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None


def check_folder(session, relative, pinned):
    # A descriptor can still be usable after its directory has been renamed.
    with directory(session, relative) as current:
        if not os.path.samestat(os.fstat(current), os.fstat(pinned)):
            raise Stale("Recording or quarantine folder changed. Inspect recovery.")


def check_locations(session, path, parent, record, vault, *, applying=False):
    session.check_volume()
    check_folder(session, path.parent, parent)
    check_folder(session, record["archive"], vault)
    require_moves(parent)
    if applying and available(parent) < RESERVE:
        raise Stale("Free space fell below the reserve. Inspect recovery.")


def check_proof(session, proof):
    """Reopen a previously hashed dependency after the journal commit."""
    with media.open_checked(session.directory, proof["path"], proof["stamp"]):
        pass


def check_staged_edit(vault, stamp):
    edit = info_at(vault, "edit.mp4")
    if not edit or catalog.stamp(edit) != stamp:
        raise Stale("Staged edit changed. Inspect recovery.")


def require_moves(folder):
    """Check without writing a probe file. The actual move must still be exclusive."""
    if os.fstatvfs(folder).f_flag & os.ST_RDONLY:
        raise Stale("The volume is read-only.")
    if sys.platform != "darwin":
        return
    # Darwin sys/attr.h: attrlist with ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES.
    # The result is a byte length, four capability words and four validity words.
    attrs = struct.pack("=HH5I", 5, 0, 0, 0x80000000 | 0x00020000, 0, 0, 0)
    result = (ctypes.c_uint32 * 9)()
    query = getattr(ctypes.CDLL(None, use_errno=True), "fgetattrlist", None)
    if (
        query is None
        or query(folder, attrs, result, ctypes.sizeof(result), 0)
        or result[0] != ctypes.sizeof(result)
    ):
        raise Stale("Cannot verify exclusive rename support on this Mac. No move allowed.")
    # VOL_CAPABILITIES_INTERFACES is word 1 of each array. Require a known positive.
    rename_excl = 0x00080000
    if not (result[2] & result[6] & rename_excl):
        raise Stale("This volume lacks verified exclusive rename support. Review only.")


def move(src, name, dst, target):
    """Use kernel-level no-replace. A preflight followed by ordinary rename can clobber."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        method, flag = "renameatx_np", 4  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        method, flag = "renameat2", 1  # RENAME_NOREPLACE
    else:
        raise Stale("Exclusive rename unavailable on this platform.")
    rename = getattr(libc, method, None)
    if rename is None:
        raise Stale("Exclusive rename unavailable. No fallback is permitted.")
    if rename(src, os.fsencode(component(name)), dst, os.fsencode(component(target)), flag):
        raise Stale("Exclusive move failed. Check the drive and destination, then review Undo.")
    os.fsync(dst)
    os.fsync(src)


def fingerprint(stream):
    before = os.fstat(stream.fileno())
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise Stale("A single-link regular recording is required.")
    stream.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    if catalog.stamp(before) != catalog.stamp(os.fstat(stream.fileno())):
        raise Stale("File changed while verifying content.")
    # Renaming changes ctime, so recovery uses content plus stable identity fields.
    return [before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, digest.hexdigest()]


def verify(folder, name, expected):
    fd = os.open(component(name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        if fingerprint(stream) != expected:
            raise Stale("File identity or contents changed. Operation stopped.")
        stamp = catalog.stamp(os.fstat(fd))
        current = info_at(folder, name)
        if not current or catalog.stamp(current) != stamp:
            raise Stale("File moved during verification.")
        return stamp


def render(src, dest, plan, home, limit):
    """Encode only retained intervals. Proxies never supply output pixels or sound."""
    if limit <= 0:
        raise Stale("No space above the safety reserve.")
    filters, pads = [], []
    audio = plan["audio"]
    for i, (a, b) in enumerate(plan["retain"]):
        span = f"start={a:.9f}:end={b:.9f}"
        filters.append(f"[0:V:0]trim={span},setpts=PTS-STARTPTS[v{i}]")
        pads.append(f"[v{i}]")
        if audio:
            filters.append(f"[0:a:0]atrim={span},asetpts=PTS-STARTPTS[a{i}]")
            pads.append(f"[a{i}]")
    filters.append(
        "".join(pads)
        + f"concat=n={len(plan['retain'])}:v=1:a={int(audio)}[v]"
        + ("[a]" if audio else "")
    )
    src.seek(0)
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-threads",
        "1",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(src.fileno()),
        "-i",
        "fd:",
        "-filter_complex_threads",
        "1",
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-threads:v",
        "1",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
    ]
    if audio:
        args += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    args += [
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-fs",
        str(limit),
        "-f",
        "mp4",
        "-fd",
        str(dest.fileno()),
        "fd:",
    ]
    try:
        subprocess.run(
            args,
            pass_fds=(src.fileno(), dest.fileno()),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=6 * 3600,
        )
        os.fsync(dest.fileno())
        dest.seek(0)
        meta = media.probe(dest, "deep", 1, Budget(home))
        expected = sum(b - a for a, b in plan["retain"])
        if (
            os.fstat(dest.fileno()).st_size >= limit
            or abs(float(meta["duration"] or 0) - expected) > min(0.25, expected * 0.1)
            or any(s["codec_type"] == "audio" for s in meta["streams"]) != audio
        ):
            raise Stale("Edited file failed duration or audio checks. Original untouched.")
    except (subprocess.SubprocessError, OSError) as exc:
        raise Stale("Could not encode or verify the edit. Original untouched.") from exc


def journal_volume(root):
    return json.dumps([root[k] for k in ("name", "path", "device", "inode")])


def operations(path, volume):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for row in db.execute(
            "SELECT data FROM operations WHERE volume=? ORDER BY rowid DESC", (volume,)
        ):
            yield json.loads(row[0])


def edit_identities(home, root):
    """Inventory hints only. Recovery still verifies the full content digest."""
    return {
        (r["output"], *r["edited"][:4])
        for r in operations(home / "cleanup.sqlite", journal_volume(root))
        if r.get("output") and r.get("edited")
    }


class Journal:
    """Only the local work directory is authoritative for restore, never a media manifest."""

    def __init__(self, session):
        self.path = session.home / "cleanup.sqlite"
        self.volume = journal_volume(session.root)

    def records(self):
        return list(operations(self.path, self.volume))

    def events(self):
        if not self.path.exists():
            return {}
        history = {}
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            for run, state, created in db.execute(
                """SELECT e.id, e.state, e.created FROM events e
                   JOIN operations o ON o.id=e.id WHERE o.volume=? ORDER BY e.rowid""",
                (self.volume,),
            ):
                history.setdefault(run, []).append({"state": state, "created_utc": created})
        return history

    def failure(self, run, reason, action="purge"):
        if not self.path.exists():
            return
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """INSERT INTO events(id,state) SELECT id,? FROM operations
                   WHERE id=? AND volume=?""",
                (action + " failed · " + reason, run, self.volume),
            )

    @contextmanager
    def attempt(self, run, action):
        try:
            yield
        except (ValueError, OSError, sqlite3.Error, KeyboardInterrupt) as exc:
            # Preserve the operation state for reconciliation, even if the log disk filled up.
            reason = (
                str(exc)
                if isinstance(exc, Stale)
                else "Interrupted or unavailable. Inspect recovery."
            )
            try:
                self.failure(run, reason, action)
            except (OSError, sqlite3.Error):
                pass
            raise

    def save(self, record, state):
        self.save_all([record], state)

    def save_all(self, records, state):
        """Persist both sides of a paired operation in a single local transaction."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY,volume TEXT,data TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS events (id TEXT,state TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            for record in records:
                record["state"] = state
                db.execute(
                    "INSERT INTO operations VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                    (record["id"], self.volume, json.dumps(record)),
                )
                db.execute("INSERT INTO events(id,state) VALUES(?,?)", (record["id"], state))


def check_neighbors(parent, path, lrf):
    from .scan import COMPANIONS

    # Companions and recording locks can appear after the initial inventory.
    for name in os.listdir(parent):
        entry = Path(name)
        keys = catalog.companion_keys(name)
        if (
            lrf
            and catalog.side_key(Path(lrf).name) in keys
            and entry.suffix.casefold() in COMPANIONS
        ):
            raise Stale("Hold or companion on the paired LRF.")
        if keys.isdisjoint({catalog.side_key(path.name), catalog.side_key(path.stem)}):
            continue
        if lrf and name != path.name and entry.suffix.casefold() in {".mp4", ".mov"}:
            raise Stale("Another master could use this LRF. Rescan.")
        if name != path.name and entry.suffix.casefold() in COMPANIONS:
            raise Stale("Companion file or recording lock present. Rescan.")
        if entry.suffix.casefold() == ".lrf" and (not lrf or name != Path(lrf).name):
            raise Stale("Unrecognized LRF companion. Rescan.")


def check_pair(master, companion):
    primary, preview = Path(master), Path(companion)
    if (
        primary.parent != preview.parent
        or primary.suffix.casefold() not in {".mp4", ".mov"}
        or preview.suffix.casefold() != ".lrf"
        or catalog.side_key(preview.stem) != catalog.side_key(primary.stem)
    ):
        raise Stale("Expected a single matching LRF beside the recording.")


def manifest(vault, entry):
    with os.fdopen(
        os.open("recovery.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=vault), "w"
    ) as f:
        json.dump(entry, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.fsync(vault)


def proof_id(proof):
    return [*json.loads(proof["stamp"])[:4], proof["sha256"]]


def check_pair_progress(session, parent, keepers, moved):
    """Reopen both keepers and check each completed move after the last long read."""
    for keeper in keepers:
        check_proof(session, keeper)
    for member, vault, stamp in moved:
        check_folder(session, member["archive"], vault)
        stored = info_at(vault, member["stored"])
        if not stored or catalog.stamp(stored) != stamp:
            raise Stale("Quarantined file changed. Inspect recovery.")
        if info_at(parent, Path(member["path"]).name):
            raise Stale("Recording path reused. Inspect recovery.")


def execute_pair(session, plan, journal, recheck, progress, entry):
    """Prepare two independent restores before either member leaves its live path."""
    from .library import check_hold

    pair = plan["paired_lrf"]
    source = plan["companion"]
    master, lrf = Path(plan["path"]), Path(source["path"])
    check_pair(master, lrf)
    check_pair(plan["survivor"]["path"], pair["survivor"]["path"])
    if plan["output"] or not plan["whole"] or plan["last_copy"]:
        raise Stale("Only verified whole duplicates can include a paired LRF.")
    entry.update(original=proof_id(plan["original"]), preview_id=pair["id"])
    preview = {
        **entry,
        "id": pair["id"],
        "master_id": entry["id"],
        "master_path": str(master),
        "path": str(lrf),
        "original": proof_id(source),
        "archive": f"{VAULT}/{pair['id']}",
        "stored": "original" + lrf.suffix,
        "survivor": pair["survivor"],
        "companion": None,
    }
    preview.pop("preview_id")
    with (
        directory(session, master.parent) as parent,
        directory(session, entry["archive"], True) as main_vault,
        directory(session, preview["archive"], True) as lrf_vault,
    ):
        progress("Verifying both recordings and both previews")
        recheck()
        verify(parent, master.name, entry["original"])
        if available(main_vault) < RESERVE:
            raise Stale("Insufficient reserve for the pair.")
        manifest(main_vault, entry)
        manifest(lrf_vault, preview)
        journal.save_all([entry, preview], "prepared")
        keepers = (plan["survivor"], pair["survivor"])
        moved = []
        for member, proof, vault in (
            (entry, plan["original"], main_vault),
            (preview, source, lrf_vault),
        ):
            progress("Moving verified master" if member is entry else "Moving verified LRF")
            if member is entry:
                recheck(prepared=True)
                check_folder(session, preview["archive"], lrf_vault)
            if member is preview:
                if info_at(parent, master.name):
                    raise Stale("Recording path reused. Inspect recovery.")
                for keeper in keepers:
                    path = Path(keeper["path"])
                    with directory(session, path.parent) as folder:
                        if verify(folder, path.name, proof_id(keeper)) != keeper["stamp"]:
                            raise Stale("Paired survivor changed. Inspect recovery.")
            check_locations(session, master, parent, member, vault, applying=True)
            check_hold(session.home, session.root["name"], master)
            check_hold(session.home, session.root["name"], lrf)
            check_neighbors(parent, master, lrf)
            if member is preview:
                check_pair_progress(session, parent, keepers, moved)
            name = Path(member["path"]).name
            current = info_at(parent, name)
            if not current or catalog.stamp(current) != proof["stamp"]:
                raise Stale("Pair changed before the move. Inspect recovery.")
            move(parent, name, vault, member["stored"])
            stamp = verify(vault, member["stored"], member["original"])
            moved.append((member, vault, stamp))
        session.check_volume()
        check_folder(session, master.parent, parent)
        check_pair_progress(session, parent, keepers, moved)
        journal.save_all([entry, preview], "applied")
    return entry


def execute(session, plan, journal, recheck, progress):
    with journal.attempt(plan["id"], "quarantine"):
        return execute_recording(session, plan, journal, recheck, progress)


def execute_recording(session, plan, journal, recheck, progress):
    path = Path(plan["path"])
    run = plan["id"]
    archive = f"{VAULT}/{run}"
    entry = {
        "id": run,
        "path": str(path),
        "output": plan["output"],
        "archive": archive,
        "cuts": plan["cuts"],
        "batch": plan.get("batch"),
        "whole": plan.get("whole"),
        "last_copy": plan.get("last_copy", False),
        "companion": session.sources[plan["source"]].get("companion"),
        "survivor": plan.get("survivor"),
        "stored": "original" + path.suffix,
        "decisions": session.store.read(
            key for key, row in session.items.items() if row["cards"][0]["path"] == str(path)
        ),
    }
    if plan.get("paired_lrf"):
        return execute_pair(session, plan, journal, recheck, progress, entry)
    with directory(session, path.parent) as parent, directory(session, archive, True) as vault:
        with session.opened(plan["source"]) as src:
            progress("Checking original content")
            entry["original"] = fingerprint(src)
            if plan.get("original") and entry["original"][-1] != plan["original"]["sha256"]:
                raise Stale("The source differs from its frozen plan.")
            if plan["output"]:
                progress("Encoding and verifying retained ranges")
                fd = os.open(
                    "edit.mp4",
                    os.O_EXCL | os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=vault,
                )
                with os.fdopen(fd, "w+b") as dest:
                    try:
                        render(src, dest, plan, session.home, available(vault) - RESERVE)
                        entry["edited"] = fingerprint(dest)
                        edit_stamp = catalog.stamp(os.fstat(fd))
                    except Exception:
                        # Only our failed staging file can be discarded. No original has moved.
                        current = info_at(vault, "edit.mp4")
                        if current and os.path.samestat(current, os.fstat(fd)):
                            os.unlink("edit.mp4", dir_fd=vault)
                        raise
        progress("Rechecking the plan and saving recovery information")
        recheck()
        if available(vault) < RESERVE:
            raise Stale("Free space fell below the safety reserve. Original untouched.")
        manifest(vault, entry)
        journal.save(entry, "prepared")
        progress("Moving original to quarantine")
        recheck(prepared=True)
        check_locations(session, path, parent, entry, vault, applying=True)
        if plan["output"]:
            check_staged_edit(vault, edit_stamp)
        current = info_at(parent, path.name)
        if not current or catalog.stamp(current) != session.sources[plan["source"]]["stamp"]:
            raise Stale("Original changed before the move. Check recovery history.")
        move(parent, path.name, vault, entry["stored"])
        if plan["output"]:
            check_locations(session, path, parent, entry, vault, applying=True)
            if info_at(parent, path.name):
                raise Stale("Source path reused. Inspect recovery.")
            check_staged_edit(vault, edit_stamp)
            move(vault, "edit.mp4", parent, Path(plan["output"]).name)
        journal.save(entry, "applied")
    return entry


def available(fd):
    statv = os.fstatvfs(fd)
    return statv.f_bavail * statv.f_frsize


def restore_path(record, keep_both=False):
    path = Path(record["path"])
    if not keep_both and not record.get("restore_target"):
        return path
    run = record.get("master_id") or record["id"]
    target = path.with_name(f"{path.stem}.recovered-{run}{path.suffix}")
    if record.get("restore_target", str(target)) != str(target):
        raise Stale("Unrecognized recovery destination.")
    return target


def restore(session, record, journal, progress, *, preview=False, keep_both=False):
    """Reconcile either side of each move, including interruption during Undo."""
    if preview:
        return reconcile(session, record, journal, progress, preview, keep_both)
    with journal.attempt(record["id"], "restore"):
        return reconcile(session, record, journal, progress, preview, keep_both)


def check_restore_target(session, record, parent, path, original, keep_both):
    in_place = info_at(parent, path.name)
    if keep_both and not record.get("restore_target"):
        occupied = info_at(parent, Path(record["path"]).name)
        if not original or not occupied or not stat.S_ISREG(occupied.st_mode) or in_place:
            raise Stale("Keep both requires an occupied regular file and a free recovery name.")
        if occupied.st_nlink != 1 or occupied.st_dev != session.root["device"]:
            raise Stale("Inspect the linked or cross-device conflict manually.")
    if bool(original) == bool(in_place):
        raise Stale("Original path occupied or missing. Resolve the conflict before Undo.")


def reconcile(session, record, journal, progress, preview, keep_both):
    path = restore_path(record, keep_both)
    with directory(session, path.parent) as parent, directory(session, record["archive"]) as vault:
        progress("Verifying original and edited content")
        expected = session.live(record["original"])
        name = record["stored"]
        if preview and record["state"] == "purging":
            from .purge import locate

            name = locate(vault, record, name)
        original = info_at(vault, name)
        check_restore_target(session, record, parent, path, original, keep_both)
        original_fd, original_name = (vault, name) if original else (parent, path.name)
        original_stamp = verify(original_fd, original_name, expected)
        published = False
        if record["output"]:
            output = Path(record["output"]).name
            published = bool(info_at(parent, output))
            if published == bool(info_at(vault, "edit.mp4")):
                raise Stale("Edited copy missing or ambiguous. Check both locations.")
            if published:
                edit_stamp = verify(parent, output, session.live(record["edited"]))
            else:
                verify(vault, "edit.mp4", session.live(record["edited"]))
        session.check_volume()
        if original or published:
            require_moves(parent)
        if preview:
            return record
        if keep_both:
            record["restore_target"] = str(path)
        journal.save(record, "restoring")
        progress("Restoring the original without overwriting")
        if original or published:
            check_locations(session, path, parent, record, vault)
        if original:
            if catalog.stamp(os.stat(name, dir_fd=vault, follow_symlinks=False)) != original_stamp:
                raise Stale("Quarantined original changed.")
            move(vault, name, parent, path.name)
        verify(parent, path.name, expected)
        if published:
            check_locations(session, path, parent, record, vault)
            if catalog.stamp(os.stat(output, dir_fd=parent, follow_symlinks=False)) != edit_stamp:
                raise Stale("Edit changed. Original is restored. Review the edited copy.")
            move(parent, output, vault, "edit.mp4")
        journal.save(record, "restored")
    return record
