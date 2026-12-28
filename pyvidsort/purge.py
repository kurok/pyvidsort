"""Independent, short-lived approvals for permanent removal from quarantine."""

import copy
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from . import catalog, commands, flush, library, media, retire
from . import quarantine as storage
from .cleanup import exclusive
from .library import check_hold
from .review import CleanupGuards, Stale, is_gone, moved_states
from .scan import COMPANIONS
from .survivors import live_path

TTL = 300
MAX_BATCH = 32


def describe(record):
    """Only two journaled objects can ever be targets. Derive their names locally."""
    live_path(record["path"])
    if not storage.is_layout(record):
        raise Stale("Unexpected recovery layout.")
    state = record["state"]
    if state == "purging":
        state = record["purge"]["prior"]
    if state == "applied":
        return state, record["stored"], record["original"]
    if state == "restored" and record["output"]:
        return state, "edit.mp4", record["edited"]
    raise Stale("Only completed quarantines or superseded edits can be purged.")


def paired_records(session, record):
    """The preview has its own recovery ID and never inherits a master purge."""
    peer_id = record.get("master_id") or record.get("preview_id")
    if not peer_id:
        return None
    rows = storage.Journal(session).records()
    peer = next((r for r in rows if r["id"] == peer_id), None)
    if not peer:
        raise Stale("Missing paired operation. Inspect recovery.")
    if peer.get("damaged"):
        raise Stale(peer["damaged"])
    master, preview = (peer, record) if record.get("master_id") else (record, peer)
    if (
        master.get("preview_id") != preview["id"]
        or preview.get("master_id") != master["id"]
        or master["path"] != preview["master_path"]
        or master["batch"] != preview["batch"]
        or master["whole"] != preview["whole"]
        or not master["survivor"]
        or not preview["survivor"]
    ):
        raise Stale("Inconsistent paired operations.")
    storage.check_pair(master["path"], preview["path"])
    storage.check_pair(master["survivor"]["path"], preview["survivor"]["path"])
    if record is preview:
        if master["state"] not in ("purged", "missing"):
            raise Stale(
                "Review and purge the master separately before its LRF, or restore the pair."
            )
    elif preview["state"] != "applied":
        raise Stale("The paired LRF is no longer quarantined. Restore and review again.")
    return master, preview


def check_archive(folder):
    if any(n.casefold().endswith((".keep", ".protect", ".lock")) for n in os.listdir(folder)):
        raise Stale("Hold present in the quarantine folder.")


class PurgePaths:
    """Keep only metadata for dependencies checked before other files were read."""

    def __init__(self):
        self.folders = {}
        self.files = {}

    def watch(self, relative, folder):
        relative = Path(relative)
        stamp = catalog.stamp(os.fstat(folder))
        if self.folders.setdefault(relative, stamp) != stamp:
            raise Stale("Folder changed during purge checks. Inspect recovery.")

    def recheck(self, session):
        session.check_volume()
        for relative in self.folders:
            with storage.directory(session, relative) as folder:
                if relative.parts and relative.parts[0] == storage.VAULT:
                    check_archive(folder)
                self.watch(relative, folder)
        for path, stamp in self.files.items():
            with storage.directory(session, path.parent) as folder:
                check_stamp(folder, path.name, stamp)


def rejected(review, root, path, stamp):
    uid = library.clip_id(root, path, stamp)
    saved = review.execute("SELECT path,data FROM library WHERE id=?", (uid,)).fetchone()
    labels = library.saved_row(saved) if saved else library.EMPTY
    if labels is None:
        raise Stale(library.damaged_labels([path]))
    return labels["choice"] == "reject"


def verify_pair(session, record, db, paths):
    pair = paired_records(session, record)
    if not pair:
        return
    master, preview = pair
    if record is master:
        archived_state(session, preview, preview["state"])
    keeper, proxy = master["survivor"], preview["survivor"]
    row = db.execute(
        "SELECT lrf FROM clips WHERE root=? AND generation=? AND path=? AND stamp=? AND failure IS NULL",
        (session.root["name"], session.root["generation"], keeper["path"], keeper["stamp"]),
    ).fetchone()
    live = json.loads(row[0]) if row and row[0] else None
    if not live or live["path"] != proxy["path"] or live["stamp"] != proxy["stamp"]:
        raise Stale("The catalogued LRF pairing changed. Review recovery.")
    with library.connect(session.home) as review:
        if rejected(review, session.root, keeper["path"], keeper["stamp"]):
            raise Stale("The paired keeper is now rejected.")
    for member in pair:
        path = live_path(member["path"])
        check_hold(session.home, session.root["name"], path)
        with storage.directory(session, path.parent) as folder:
            paths.watch(path.parent, folder)
            if storage.info_at(folder, path.name):
                raise Stale("A paired live path has been reused.")
        survivor = member["survivor"]
        storage.check_proof(session, survivor)
        paths.files[live_path(survivor["path"])] = survivor["stamp"]
    if record is preview:
        # Another volume can protect the master by its path. The LRF then stays too. Only a purge
        # proves that the master is gone. A missing one can be anywhere, also on this drive.
        CleanupGuards(session, "Restore the LRF first.", "").check(
            master["path"], master["original"], [], purge=True, gone=is_gone(master)
        )
        with media.open_checked(session.directory, keeper["path"], keeper["stamp"]) as f:
            if storage.fingerprint(f)[-1] != master["original"][-1]:
                raise Stale("Master survivor changed since its purge.")
        with storage.directory(session, master["archive"]) as folder:
            paths.watch(master["archive"], folder)
            check_archive(folder)
    else:
        with storage.directory(session, preview["archive"]) as folder:
            paths.watch(preview["archive"], folder)
            archived = Path(preview["archive"]) / storage.component(preview["stored"])
            paths.files[archived] = storage.verify(folder, archived.name, preview["original"])
            check_archive(folder)
        with media.open_checked(session.directory, proxy["path"], proxy["stamp"]) as f:
            if storage.fingerprint(f)[-1] != preview["original"][-1]:
                raise Stale("Paired LRF survivor changed.")


def archived_state(session, record, prior):
    """Return the state of the file that a purge removes. Without the file, say what to do.

    Check this first. A new clip can have the number of a file that is gone, and all other
    checks would then speak of that clip.
    """
    _, name, target = describe(record)
    with storage.directory(session, record["archive"]) as vault:
        info = storage.info_at(vault, locate(vault, record, name))
    if info:
        return json.loads(catalog.stamp(info))
    if prior != "applied":
        raise Stale(
            f"The archived edit of {record['path']!r} is not in its quarantine folder any more. "
            "The original is restored, and this entry blocks nothing."
        )
    text = f"{record['path']!r} is not in its quarantine folder any more"
    found = CleanupGuards(session).find(record["path"], target)
    if found == record["path"]:
        raise Stale(f"{text}. It is back at its old path. Restore it to end this entry.")
    place = f". It is now {found!r}." if found else ". Find the file."
    raise Stale(f"{text}{place} " + storage.missing_file_advice(storage.restore_path(record)))


def purge_target(record):
    """Return the state of an entry before its purge, and the path and identity of the target."""
    state = record["purge"]["prior"] if record["state"] == "purging" else record["state"]
    if state == "restored":
        return state, record["output"], record["edited"]
    return state, record["path"], record["original"]


def earlier_states(record, now):
    """Return the earlier states that a hold or mark under another path can name.

    Its state now is another one, because each move changes the change time. A state without
    this time stands for all of them. None is a damaged state.
    """
    state, _, identity = purge_target(record)
    if state == "restored":
        # A restore refuses an edit with a new name, so only a second mount gives it another path.
        return [identity[:4]]
    found = list(moved_states(record))
    # The stored state can name an alias marked in quarantine before a metadata change.
    # When it is still current, passing it twice would look like a move kept the change time.
    stored = found[-1] if "stored_stamp" in record else None
    if stored == now:
        found.pop()
    if record["state"] == "purging":
        # An earlier version did not save this one before it gave the file a hidden name.
        before = catalog.saved_stamp(record["purge"].get("stamp")) or identity[:4]
        if before != now and before != stored:
            found.append(before)
    return found


def is_held_elsewhere(guards, record, path, master=None):
    """Say whether a hold at another path names exactly the file of an entry, as in check_holds.

    A hold on the recording also blocks its LRF file. Return None if the entry is damaged.
    """
    if master and any(
        guards.held_elsewhere(
            [(master["path"], master["original"])],
            purge=True,
            gone=is_gone(master),
            only=path,
        )
    ):
        return True
    state, target, known = purge_target(record)
    try:
        found = archived_state(guards.session, record, state)
        known = found if found[:4] == known[:4] else known
    except (OSError, Stale):
        pass  # The journal still knows the file of an interrupted operation.
    states = [known, *earlier_states(record, known)]
    if None in states:
        return None
    files = [(target, known) for known in states]
    return any(guards.held_elsewhere(files, purge=True, only=path))


def unknown_states(guards, record, identity):
    """Refuse a purge that could miss a protection. Name what is known, and each safe step."""
    volume = guards.session.root["name"]
    found = guards.protections_of(record["path"], identity)
    known = (
        f"It is protected by {', '.join(found)}, and there can be more."
        if found
        else "pyvidsort finds no protection under another path, but there can be one."
    )
    volume_option, place = commands.option("--volume", volume), commands.place(guards.session.home)
    clip, pair = record["path"], ""
    if record.get("master_path"):
        # An LRF has no clip ID. Its clip protects both.
        clip = record["master_path"]
        pair = f"It belongs to {clip!r}. If that clip is in quarantine too, restore it as well. "
    return commands.Lines(
        f"The journal entry of {record['path']!r} has a damaged file state, so its "
        f"protections cannot be checked. {known} Restore it first:",
        "  " + commands.command("restore", record["id"], *volume_option, "--apply", *place),
        f"{pair}Then scan volume {volume!r} again. If you reject the clip after that, a "
        "protection can be lost without another warning. So decide first whether you want to keep "
        "it. To protect it, find its clip ID and use it in place of CLIP_ID:",
        "  " + commands.command("find", *volume_option, f"--path={clip}", *place),
        "  " + commands.command("decide", "CLIP_ID", "--protect", *place),
    )


def check_holds(session, record, prior, db):
    paths = PurgePaths()
    session.check_volume()
    state = archived_state(session, record, prior)
    target = record["path"] if prior == "applied" else record["output"]
    check_hold(session.home, session.root["name"], target)
    identity = record["original"] if prior == "applied" else record["edited"]
    cuts = record["cuts"] if prior == "applied" and record["output"] else []
    guards = CleanupGuards(session)
    earlier = earlier_states(record, state)
    if prior == "applied":
        # After an interrupted purge, the last one is the state before the hidden name.
        states = [*moved_states(record), *earlier]
        if None in states or any(known[:4] != identity[:4] for known in states):
            raise Stale(unknown_states(guards, record, identity))
    else:
        blocks, copy = ", and it blocks nothing", record["archive"]
        if record["state"] == "purging":
            blocks = ". Its purge has started, and until it ends, no clip can move to quarantine"
            # The name can be a hidden one, so give all of it.
            with storage.directory(session, copy) as vault:
                copy += "/" + locate(vault, record, "edit.mp4")
        guards = CleanupGuards(
            session,
            f"Restore cannot bring back this archived edit{blocks}. To keep it, copy it from "
            f"{copy!r} to another place first.",
            "",
        )
    guards.check(
        target,
        state if state[:4] == identity[:4] else identity,
        cuts,
        lrf=record.get("companion"),
        purge=True,
        earlier=earlier,
    )
    if not session.root["complete"]:
        raise Stale("Complete the scan before purging.")
    if prior == "applied":
        verify_pair(session, record, db, paths)
        if record.get("last_copy"):
            raise Stale("A last-copy isolation cannot be purged. Restore and review again.")
        marks = record.get("decisions")
        if record.get("whole"):
            with library.connect(session.home) as review:
                row = review.execute(
                    "SELECT revision,path,data FROM library WHERE id=?", (record["whole"]["id"],)
                ).fetchone()
                if (
                    not row
                    or row["revision"] != record["whole"]["revision"]
                    or (library.saved_row(row) or library.UNREAD)["choice"] != "reject"
                ):
                    raise Stale("The whole-clip rejection changed. Restore and review again.")
        elif not marks or not any(d["choice"] in ("trim", "delete") for d in marks.values()):
            raise Stale("Missing decision history. Restore and review this original first.")
        if session.store.read(marks) != marks or any(d["choice"] == "keep" for d in marks.values()):
            raise Stale(
                "A Keep mark or changed decision protects the original of "
                f"{record['path']!r}. Restore it, scan the volume and review it again."
            )
    with storage.directory(session, record["archive"]) as vault:
        storage.require_moves(vault)
        paths.watch(record["archive"], vault)
        check_archive(vault)
    path = live_path(record["path"] if prior == "applied" else record["output"])
    row = db.execute(
        "SELECT protections, companions, failure FROM clips WHERE root=? AND path=?",
        (session.root["name"], str(path)),
    ).fetchone()
    # A damaged entry counts as protected.
    if row and (catalog.saved_protections(row[0]) or catalog.saved_names(row[1]) != [] or row[2]):
        raise Stale("Catalog protection or companion blocks purge.")
    with storage.directory(session, path.parent) as folder:
        paths.watch(path.parent, folder)
        if storage.info_at(folder, path.name):
            raise Stale("The former live path has been reused.")
        companion = (
            record.get("companion") if prior == "applied" and not record.get("preview_id") else None
        )
        names = {catalog.side_key(path.name), catalog.side_key(catalog.stem(path))}
        if companion:
            check_hold(session.home, session.root["name"], companion["path"])
            names.add(catalog.side_key(Path(companion["path"]).name))
            storage.check_proof(session, companion)
            paths.files[live_path(companion["path"])] = companion["stamp"]
        if record.get("master_path"):
            names.add(catalog.side_key(Path(record["master_path"]).name))
        if record.get("preview_id"):
            names.add(catalog.side_key(Path(record["companion"]["path"]).name))
        for name in os.listdir(folder):
            if name.casefold() in catalog.HOLD_MARKERS:
                raise Stale(f"Folder hold at the former path: {str(path.with_name(name))!r}.")
            if names.isdisjoint(catalog.companion_keys(name)):
                continue
            if catalog.suffix(name).casefold() in COMPANIONS:
                raise Stale("Companion or hold present at the former path.")
            if catalog.suffix(name).casefold() == ".lrf" and (
                not companion or name != Path(companion["path"]).name
            ):
                raise Stale("Unexpected LRF at the former path.")
    return paths


def exact_survivor(session, record, db):
    """Require a distinct catalogued live file with a fresh full-content match."""
    original = record["original"]
    if record.get("master_id"):
        proof = record["survivor"]
        with media.open_checked(session.directory, proof["path"], proof["stamp"]) as stream:
            candidate = storage.fingerprint(stream)
        if candidate[2] != original[2] or candidate[-1] != original[-1]:
            raise Stale("No exact LRF survivor was verified.")
        return proof["path"], candidate, proof["stamp"]
    rows = db.execute(
        """SELECT path,stamp FROM clips WHERE root=? AND generation=? AND size=?
         AND path<>? AND failure IS NULL ORDER BY path""",
        (session.root["name"], session.root["generation"], original[2], record["path"]),
    )
    frozen = record.get("survivor")
    unread = []
    with library.connect(session.home) as review:
        for path, stamp in rows:
            if frozen and (path != frozen["path"] or stamp != frozen["stamp"]):
                continue
            try:
                if rejected(review, session.root, path, stamp):
                    continue
            except Stale:
                unread.append(path)
                continue
            try:
                live_path(path)
                with media.open_checked(session.directory, path, stamp) as f:
                    candidate = storage.fingerprint(f)
                if (
                    candidate[0] == session.root["device"]
                    and candidate[:2] != original[:2]
                    and candidate[2] == original[2]
                    and candidate[-1] == original[-1]
                ):
                    return path, candidate, stamp
            except (OSError, ValueError):
                continue
    if unread:
        # One of these can be a copy that is rejected too.
        raise Stale("No independent copy was verified. " + library.damaged_labels(unread))
    raise Stale("No independent byte-identical survivor was verified. Restore or rescan.")


def staged_name(record):
    staged = record["purge"]["staged"]
    if not re.fullmatch(r"\.purge-[0-9a-f]{32}", staged):
        raise Stale("Invalid interrupted operation.")
    return staged


def locate(folder, record, name):
    if record["state"] != "purging":
        return name
    staged = staged_name(record)
    a, b = storage.info_at(folder, name), storage.info_at(folder, staged)
    if a and b:
        raise Stale("Interrupted purge has conflicting media. Inspect the journal manually.")
    if not a and not b:
        raise Stale(
            "The file is missing after an interrupted purge. Inspect the quarantine folder, "
            "then use purge --close-missing in a terminal."
        )
    return name if a else staged


def next_step(session, record):
    """Explain an interrupted operation and name the command that fits. This only looks."""
    run = record["id"]
    history = ("restore", "--history")
    if record.get("damaged"):
        return "quarantine folder or journal entry not usable", history
    try:
        with storage.directory(session, record["archive"]) as vault:
            if record["state"] != "purging":
                step = "restore" if record["state"] == "restoring" else "move to quarantine"
                return f"{step} stopped", ("restore", run, "--preview")
            prior, name, _ = describe(record)
            found = [n for n in (name, staged_name(record)) if storage.info_at(vault, n)]
    except (OSError, ValueError, KeyError, TypeError):
        return "quarantine folder or journal entry not usable", history
    step = "purge" if prior == "applied" else "purge of its edited copy"
    if len(found) > 1:
        return f"{step} stopped, two files claim this entry", history
    if not found:
        return f"{step} stopped, file missing", ("purge", run, "--close-missing", "--preview")
    if prior == "applied":
        return f"{step} stopped, file still there", ("restore", run, "--preview")
    # The original is back already. Nothing can restore its archived edit, only the purge can end.
    return f"{step} stopped. --apply permanently deletes that copy", ("purge", run, "--preview")


def recover_pending(session, record, journal, *, keep_both=False):
    """Cancel an interrupted purge before Undo. Only the verified original may move."""
    prior, name, expected = describe(record)
    if prior != "applied":
        raise Stale("A restored edit has no original to recover.")
    with storage.directory(session, record["archive"]) as vault:
        found = locate(vault, record, name)
        stamp = storage.verify(vault, found, session.live(expected))
        # A collision after confirmation must not move a staged original or
        # change the pending operation to applied. Restore checks again.
        path = storage.restore_path(record, keep_both)
        storage.check_original_folder(session, record, path)
        with storage.directory(session, path.parent) as parent:
            storage.check_restore_target(session, record, parent, path, True, keep_both)
        session.check_volume()
        current = storage.info_at(vault, found)
        if not current or catalog.stamp(current) != stamp:
            raise Stale("Staged original changed during recovery.")
        if found != name:
            storage.check_folder(session, record["archive"], vault)
            storage.require_moves(vault)
            storage.move(vault, found, vault, name)
        else:
            storage.store_names(vault)
    record.pop("purge")
    journal.save(record, prior)


def inspect(session, record):
    if record.get("damaged"):
        raise Stale(record["damaged"])
    storage.refuse_damaged(storage.Journal(session).records())
    prior, name, target = describe(record)
    retire.check_purge(session, record, prior)
    risk = prior == "applied" and bool(record["output"])
    exact_original = None
    with closing(
        sqlite3.connect((session.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as db:
        paths = check_holds(session, record, prior, db)
        if risk:
            if record.get("survivor"):
                # The retained edit and the independent original must both survive.
                exact_original, _, original_stamp = exact_survivor(session, record, db)
                paths.files[live_path(exact_original)] = original_stamp
            kind = "retained edit"
            survivor, expected = record["output"], record["edited"]
        elif prior == "restored":
            kind = "restored original"
            survivor, expected = str(storage.restore_path(record)), record["original"]
        else:
            kind = "exact copy"
            survivor, expected, keeper_stamp = exact_survivor(session, record, db)
    if (
        target[0] != session.root["device"]
        or expected[0] != target[0]
        or target[:2] == expected[:2]
    ):
        raise Stale("The survivor must be a distinct file on this volume.")
    live = live_path(survivor)
    if kind != "exact copy":
        with storage.directory(session, live.parent) as folder:
            keeper_stamp = storage.verify(folder, live.name, expected)
    with storage.directory(session, record["archive"]) as vault:
        located = locate(vault, record, name)
        stamp = storage.verify(vault, located, target)
        info = storage.info_at(vault, located)
        if not info or catalog.stamp(info) != stamp:
            raise Stale("Quarantined file changed.")
        allocated = info.st_blocks * 512
    paths.files[live] = keeper_stamp
    paths.recheck(session)
    return {
        "id": record["id"],
        "path": record["path"],
        "target": record["archive"] + "/" + located,
        "name": located,
        "stamp": stamp,
        "keeper_stamp": keeper_stamp,
        "survivor": survivor,
        "kind": kind,
        "survivor_bytes": expected[2],
        "exact_original": exact_original,
        "logical_bytes": target[2],
        "allocated_bytes": allocated,
        "earlier_marks": earlier_marks(session, record) if prior == "applied" else [],
        "cuts": record["cuts"] if risk else [],
        "ack": ("LOSE " + record["id"][:8]) if risk else None,
    }


def earlier_marks(session, record):
    """Name the marks that a move or a restore took away from this file. They stop nothing."""
    guards = CleanupGuards(session)
    guards.refresh()
    return [
        f"A {role} range names this file as {path!r}. It no longer stops the purge."
        for role, path in guards.marks_left_behind(record["path"], record["original"])
    ]


def public(item):
    return {k: v for k, v in item.items() if k not in ("stamp", "keeper_stamp", "name")}


def check_stamp(folder, name, stamp):
    info = storage.info_at(folder, name)
    if not info or catalog.stamp(info) != stamp:
        raise Stale("A checked file changed. Purge stopped.")


def recheck_master(session, record, item):
    """Recheck the exact master choice even when the file being purged is an LRF."""
    if record.get("master_id"):
        master, _ = paired_records(session, record)
        proof = master["survivor"]
        path, stamp = proof["path"], proof["stamp"]
    elif item["exact_original"]:
        proof = record["survivor"]
        storage.check_proof(session, proof)
        path, stamp = proof["path"], proof["stamp"]
    elif item["kind"] == "exact copy":
        path, stamp = item["survivor"], item["keeper_stamp"]
    else:
        return
    with library.connect(session.home) as review:
        if rejected(review, session.root, path, stamp):
            raise Stale("The exact keeper is now rejected.")


def remove(session, journal, record, item):
    """Record intent, isolate the checked name, then revalidate before unlink."""
    prior, name, target = describe(record)
    with storage.directory(session, record["archive"]) as vault:
        before = storage.available(vault)
        staged = (
            record["purge"]["staged"]
            if record["state"] == "purging"
            else ".purge-" + secrets.token_hex(16)
        )
        # The new name changes the state of the file. A hold at another path can name this one.
        stamp = record["purge"].get("stamp") if item["name"] == staged else item["stamp"]
        record["purge"] = {
            "prior": prior,
            "staged": staged,
            "stamp": stamp,
            "survivor": item["survivor"],
            "kind": item["kind"],
            "before_bytes": before,
            "logical_bytes": target[2],
            "folder": folder_id(vault),
        }
        journal.save(record, "purging")
        session.check_volume()
        storage.check_folder(session, record["archive"], vault)
        storage.require_moves(vault)
        check_stamp(vault, item["name"], item["stamp"])
        if item["name"] != staged:
            # The entry has both names, so either one can be on the drive after a power loss. The
            # request before the removal stores the new one too.
            storage.move(vault, name, vault, staged, False)
        # A crash here leaves a journaled name, never an untracked deletion.
        stamp = storage.verify(vault, staged, target)
        live = live_path(item["survivor"])
        for path in filter(None, (item["survivor"], item["exact_original"])):
            storage.sync_file(session, live_path(path))
        # Without this, a power loss could keep the removal and lose a survivor that another
        # program has just written.
        flush.store(vault)
        with (
            storage.directory(session, live.parent) as parent,
            storage.directory(session, record["archive"]) as current,
            closing(
                sqlite3.connect((session.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
            ) as db,
        ):
            if not os.path.samestat(os.fstat(vault), os.fstat(current)):
                raise Stale("Quarantine directory changed.")
            paths = check_holds(session, record, prior, db)
            recheck_master(session, record, item)
            paths.recheck(session)
            # The pinned directories may still be open after a rename or remount.
            storage.check_folder(session, live.parent, parent)
            storage.check_folder(session, record["archive"], current)
            storage.require_moves(current)
            check_stamp(parent, live.name, item["keeper_stamp"])
            check_stamp(current, staged, stamp)
            os.unlink(staged, dir_fd=current)
            storage.store_names(current)
        after = storage.available(vault)
        record["purge"].update(after_bytes=after, delta_bytes=after - before)
        journal.save(record, "purged")
        return record["purge"]


def folder_id(folder):
    info = os.fstat(folder)
    return [info.st_dev, info.st_ino]


def known_id(vault, target):
    """Ask macOS for a file ID. This also finds a file in the Trash or an unreadable folder."""
    try:
        if not os.path.samestat(os.stat("/.vol/{}/{}".format(*folder_id(vault))), os.fstat(vault)):
            return None
    except OSError:
        return None  # Other systems need a folder walk.
    try:
        os.stat(f"/.vol/{target[0]}/{target[1]}")
    except FileNotFoundError:
        return False
    except PermissionError:
        pass
    return True


def check_gone(session, vault, target):
    """Refuse a file that still exists under any name. Its absence cannot say who removed it."""
    known = known_id(vault, target)
    if known is False:
        return "filesystem", 0
    unread = []
    for folder, _, names in os.walk(session.directory, onerror=unread.append):
        for name in names:
            path = os.path.join(folder, name)
            info = os.lstat(path)
            # A moved file can have a new modification time. A reused inode also blocks here.
            if [info.st_dev, info.st_ino, info.st_size] == target[:3]:
                raise Stale(
                    f"A file with the ID and size of the quarantined file exists at {path!r}. "
                    "Return it to its quarantine folder, or replace it with a new copy."
                )
    if known:
        raise Stale("The quarantined file still exists elsewhere on this drive. Check the Trash.")
    return "folder", len(unread)


def read_manifest(vault):
    """Return what recovery.json in a quarantine folder says, or None."""
    try:
        fd = os.open("recovery.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=vault)
        with os.fdopen(fd, "rb") as stream:
            return json.loads(stream.read(16 << 20))
    except (OSError, ValueError, RecursionError):
        return None


def check_manifest(vault, record):
    """Match the folder to its journal entry. The manifest can only block, never authorize."""
    saved = read_manifest(vault)
    # Only these fields are added after the manifest was written.
    added = ("state", "purge", "restore_target", "stored_stamp")
    if saved != {k: v for k, v in record.items() if k not in added}:
        raise Stale("The recovery manifest is missing or differs from the journal.")


def remaining(session, record, prior, db):
    """Verify every survivor again. Another exact copy can replace a keeper that moved."""
    kept = []
    if prior == "restored" or record["output"]:
        path, expected = (
            (record["output"], record["edited"])
            if prior == "applied"
            else (str(storage.restore_path(record)), record["original"])
        )
        live = live_path(path)
        with storage.directory(session, live.parent) as folder:
            storage.verify(folder, live.name, expected)
        kept.append(path)
    if prior == "applied" and (not record["output"] or record.get("survivor")):
        peer = record if record.get("master_id") else {**record, "survivor": None}
        kept.append(exact_survivor(session, peer, db)[0])
    return kept


def roles(record, prior, survivors):
    """Name the missing file and each survivor for a person. This is a text, never evidence.

    The words for survivors are those of the purge preview. None stands for a role that is not
    known, because the entry contradicts itself.
    """
    path = record["path"]
    if prior == "restored":
        missing, path, kind = "archived edit", record["output"], "restored original"
    elif record["output"]:
        missing, kind = "original after a cut", "retained edit"
    else:
        missing, kind = "paired LRF" if record.get("master_id") else "whole recording", "exact copy"
    is_lrf = catalog.suffix(record["path"]).casefold() == ".lrf"
    # The purge saved the kind of its survivor. An entry without it is still clear.
    if record["purge"].get("kind", kind) != kind or is_lrf != bool(record.get("master_id")):
        return {
            "missing_role": None,
            "missing_name": None,
            "survivor_roles": [None] * len(survivors),
        }
    # Only a retained edit has a second survivor.
    kinds = [kind, "exact original"][: len(survivors)]
    return {"missing_role": missing, "missing_name": path, "survivor_roles": kinds}


def inspect_missing(session, record):
    """Collect evidence for a purge that lost its file. Never move or remove anything."""
    if record.get("damaged"):
        raise Stale(record["damaged"])
    if record["state"] != "purging":
        raise Stale("Only an interrupted purge can be closed as missing.")
    prior, name, target = describe(record)
    staged = staged_name(record)
    session.check_volume()
    try:
        with closing(
            sqlite3.connect((session.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as db:
            survivors = remaining(session, record, prior, db)
        for path in survivors:
            storage.sync_file(session, live_path(path))
    except OSError as exc:
        raise Stale("The surviving file is unavailable. Return it to its recorded path.") from exc
    try:
        with storage.directory(session, record["archive"]) as vault:
            # Older entries have no folder ID and rely on the manifest.
            if record["purge"].get("folder", folder_id(vault)) != folder_id(vault):
                raise Stale("The quarantine folder was replaced. Return the original folder.")
            names = set(os.listdir(vault)) - {".DS_Store"}
            if names & {name, staged}:
                raise Stale("The quarantined file is present. Preview purge or restore instead.")
            check_manifest(vault, record)
            if names != {"recovery.json"}:
                raise Stale("Unexpected files or a hold in the quarantine folder. Inspect them.")
            searched, unread = check_gone(session, vault, target)
            storage.check_folder(session, record["archive"], vault)
            # A later power loss must not bring back a file recorded as missing.
            storage.store_names(vault)
    except FileNotFoundError as exc:
        raise Stale("The quarantine folder is missing or changing. Inspect the drive.") from exc
    session.check_volume()
    return {
        "id": record["id"],
        "path": record["path"],
        "missing": f"{record['archive']}/{staged}",
        "logical_bytes": target[2],
        "survivors": survivors,
        **roles(record, prior, survivors),
        "searched": searched,
        "unreadable_folders": unread,
    }


def close_missing(session, args):
    """Record an unresolved purge after local confirmation. Never report it as a removal."""
    if len(args.ids) != 1 or args.goal_bytes:
        raise ValueError("Use --close-missing with one operation ID and no space goal.")
    journal = storage.Journal(session)

    def check():
        record = next((r for r in journal.records() if r["id"] == args.ids[0]), None)
        if not record:
            raise Stale("Unknown operation for this volume.")
        return record, inspect_missing(session, record)

    with exclusive(session):
        approved = check()
    record, item = approved
    if args.json:
        print(json.dumps(item))
        return 0
    print(f"Volume {session.root['name']!r} · interrupted purge · nothing will be removed")
    print(item["id"], repr(item["path"]))
    if item["missing_role"]:
        origin = " A cleanup generated it." if item["missing_role"] == "archived edit" else ""
        name = repr(item["missing_name"])
        print(f"  The missing file is the {item['missing_role']} {name}.{origin}")
    else:
        print("  The role of the missing file is not known.")
    print(f"  Missing {item['missing']!r} · {item['logical_bytes']:,} bytes")
    for path, role in zip(item["survivors"], item["survivor_roles"]):
        print("  Verified survivor", repr(path), "·", role or "role not known")
    if item["searched"] == "filesystem":
        print("  No file with this ID is left on the drive")
    else:
        print(
            "  Not found in the scanned folder. Locations outside it were not checked ·",
            item["unreadable_folders"],
            "unreadable folders",
        )
    print("  This cannot prove that purge removed the file. No space is credited.")
    if not args.apply:
        return 0
    started = time.monotonic()
    phrase = "MISSING " + item["id"][:8]
    try:
        answer = input(f"End recovery for this file · type {phrase} > ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer != phrase:
        wrong = "The phrase did not match, so nothing was closed. Run the command again."
        print(wrong if answer else "Cancelled.")
        return 1
    if time.monotonic() - started >= TTL:
        raise Stale("Confirmation expired. Preview again.")
    with exclusive(session), journal.attempt(item["id"], "close missing"):
        if check() != approved:
            raise Stale("The entry or its survivor changed. Preview again.")
        record["purge"]["survivor"] = item["survivors"][0]
        journal.save(record, "missing")
    print("Recorded as missing. Rescan before planning more cleanup.")
    return 0


def reason(exc):
    return (
        str(exc)
        if isinstance(exc, Stale)
        else "Media, drive or journal unavailable. Inspect before retrying."
    )


class Purge:
    """One session, one exact batch, no path arguments or automatic approval."""

    def __init__(self, session):
        self.session = session
        self.journal = storage.Journal(session)
        self.lock = threading.Lock()
        self.pending = None

    def listing(self):
        with exclusive(self.session):
            entries = []
            history = self.journal.records()
            purged = {r["id"] for r in history if r["state"] in ("purged", "missing")}
            for r in history:
                eligible = not r.get("damaged") and (
                    r["state"] in ("applied", "purging")
                    or (r["state"] == "restored" and bool(r["output"]))
                )
                waiting = bool(r.get("master_id") and r["master_id"] not in purged and eligible)
                entries.append(
                    {
                        "id": r["id"],
                        "waiting_for_master": waiting,
                        "path": r["path"],
                        "state": r["state"],
                        "output": r["output"],
                        "eligible": eligible and not waiting and not r.get("last_copy"),
                        "purge": r.get("purge"),
                        **({"damaged": r["damaged"]} if r.get("damaged") else {}),
                    }
                )
            return {"volume": self.session.root["name"], "entries": entries}

    def preview(self, body):
        with self.lock, exclusive(self.session):
            self.pending = None
            if not isinstance(body, dict) or set(body) != {"ids", "goal_bytes"}:
                raise Stale("Select explicit operation IDs and a space goal.")
            ids, goal = body["ids"], body["goal_bytes"]
            if (
                not isinstance(ids, list)
                or not 1 <= len(ids) <= MAX_BATCH
                or not all(isinstance(i, str) and re.fullmatch("[a-f0-9]{32}", i) for i in ids)
                or len(set(ids)) != len(ids)
                or type(goal) is not int
                or not 0 <= goal < 2**63
            ):
                raise Stale("Choose 1–32 distinct operations and a nonnegative byte goal.")
            records = {r["id"]: r for r in self.journal.records()}
            if any(i not in records for i in ids):
                raise Stale("Unknown operation for this volume.")
            verified, blocked = [], []
            for run in ids:
                try:
                    verified.append((records[run], inspect(self.session, records[run])))
                except (OSError, ValueError, sqlite3.Error) as exc:
                    blocked.append({"id": run, "path": records[run]["path"], "error": reason(exc)})
            result = {
                "volume": self.session.root["name"],
                "items": [public(item) for _, item in verified],
                "goal_bytes": goal,
                "blocked": blocked,
                "logical_bytes": sum(item["logical_bytes"] for _, item in verified),
                "allocated_bytes": sum(item["allocated_bytes"] for _, item in verified),
            }
            if not blocked:
                ticket = secrets.token_urlsafe(24)
                phrase = "PURGE " + secrets.token_hex(4).upper()
                approval = {
                    "ticket": ticket,
                    "confirm": phrase,
                    "acknowledgments": [item["ack"] for _, item in verified if item["ack"]],
                }
                self.pending = (time.monotonic() + TTL, approval, verified, goal)
                result.update(ticket=ticket, phrase=phrase)
            return result

    def cancel(self, body):
        with self.lock:
            if self.pending and body == {"ticket": self.pending[1]["ticket"]}:
                self.pending = None
            return {"cancelled": True}

    def commit(self, body):
        with self.lock:
            pending, self.pending = self.pending, None
            late = not pending or pending[0] <= time.monotonic()
            if late or not isinstance(body, dict) or body.get("ticket") != pending[1]["ticket"]:
                raise Stale("Purge approval missing, expired or already consumed. Preview again.")
            if body != pending[1]:
                raise Stale(
                    "The phrase did not match, so nothing was removed. Each phrase works only once. "
                    "Preview again to get a new one."
                )
            with exclusive(self.session), storage.directory(self.session) as root:
                return self._commit(pending[2], pending[3], root)

    def _commit(self, verified, goal, root):
        before = storage.available(root)
        done, errors = [], []
        for record, item in verified:
            try:
                if record not in self.journal.records() or inspect(self.session, record) != item:
                    raise Stale("The approved entry or survivor changed. Preview again.")
                change = remove(self.session, self.journal, copy.deepcopy(record), item)
                done.append({"id": record["id"], **change})
            except (OSError, ValueError, sqlite3.Error) as exc:
                errors.append({"id": record["id"], "error": reason(exc)})
                self.journal.failure(record["id"], reason(exc))
                break
        after = storage.available(root)
        return {
            "removed": done,
            "errors": errors,
            "not_attempted": len(verified) - len(done) - len(errors),
            "logical_bytes": sum(e["logical_bytes"] for e in done),
            "before_bytes": before,
            "after_bytes": after,
            "delta_bytes": after - before,
            "remaining_bytes": max(0, goal - max(0, after - before)),
        }


def terminal(session, args):
    """The CLI never accepts confirmation via flags, a pipe or a saved report."""
    import sys

    if args.at_root is not None and not args.retire:
        raise ValueError("Use --at-root with --retire. To get a clip back, use restore --at-root.")
    service = Purge(session)
    if args.redact:
        raise ValueError("Purge needs itemized local review. Use --json for a private preview.")
    if args.apply and (
        args.json or not args.ids or not sys.stdin.isatty() or not sys.stdout.isatty()
    ):
        raise ValueError("Use explicit operation IDs and an interactive terminal for purge.")
    if args.retire:
        return retire.terminal(session, args)
    if args.close_missing:
        return close_missing(session, args)
    if not args.ids:
        data = service.listing()
        if args.json:
            print(json.dumps(data))
        else:
            print("Quarantine history ·", repr(data["volume"]))
            for item in data["entries"]:
                if item.get("damaged"):
                    # The note can end with a command, so nothing may follow it.
                    print("File", repr(item["path"] or "unknown"), "·", item["damaged"])
                    continue
                print(item["id"], item["state"], repr(item["path"]))
                if item["waiting_for_master"]:
                    print("  A paired LRF needs a separate review after master purge.")
        return 0
    preview = service.preview({"ids": args.ids, "goal_bytes": args.goal_bytes})
    if args.json:
        print(json.dumps({k: v for k, v in preview.items() if k not in ("ticket", "phrase")}))
        return int(bool(preview["blocked"]))
    print(
        f"Volume {preview['volume']!r} · permanent purge preview · {preview['logical_bytes']:,} logical bytes"
    )
    for item in preview["items"]:
        print(item["id"], repr(item["path"]))
        print(f"  Remove {item['target']!r} · {item['logical_bytes']:,} bytes")
        print(
            f"  Verified {item['kind']} · {item['survivor']!r} · {item['survivor_bytes']:,} bytes"
        )
        if item["exact_original"]:
            print("  Also verified an exact original", repr(item["exact_original"]))
        for note in item["earlier_marks"]:
            print("  Check first.", note)
        if item["ack"]:
            print("  Original quality, metadata and these cuts may be lost forever", item["cuts"])
    for item in preview["blocked"]:
        print("Blocked", repr(item["path"]), item["error"])
    if preview["blocked"] or not args.apply:
        return int(bool(preview["blocked"]))
    print("Permanent removal cannot be undone. Press Enter to cancel.")
    answers = []
    try:
        for item in preview["items"]:
            if item["ack"]:
                answers.append(input(f"Loss of {item['path']!r} · type {item['ack']} > "))
                if answers[-1] != item["ack"]:
                    wrong = (
                        "The phrase did not match, so nothing was removed. Run the command again."
                    )
                    print(wrong if answers[-1] else "Cancelled.")
                    return 1
        phrase = input(f"Confirm this batch · type {preview['phrase']} > ")
        if not phrase:
            print("Cancelled.")
            return 1
    except (EOFError, KeyboardInterrupt):
        print("Cancelled.")
        return 1
    result = service.commit(
        {"ticket": preview["ticket"], "confirm": phrase, "acknowledgments": answers}
    )
    print(json.dumps(result, indent=2))
    return int(bool(result["errors"]))
