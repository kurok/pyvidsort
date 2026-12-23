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

from . import catalog, library, media
from . import quarantine as storage
from .cleanup import exclusive
from .library import check_hold
from .review import CleanupGuards, Stale
from .scan import COMPANIONS
from .survivors import live_path

TTL = 300
MAX_BATCH = 32


def describe(record):
    """Only two journaled objects can ever be targets. Derive their names locally."""
    run = record["id"]
    path = live_path(record["path"])
    if (
        not re.fullmatch("[0-9a-f]{32}", run)
        or record["archive"] != f"{storage.VAULT}/{run}"
        or record["stored"] != "original" + path.suffix
        or record["output"]
        and record["output"] != str(path.with_name(f"{path.stem}.review-{run[:8]}.mp4"))
    ):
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
        if master["state"] != "purged":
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
    saved = review.execute("SELECT data FROM library WHERE id=?", (uid,)).fetchone()
    return saved is not None and json.loads(saved["data"])["choice"] == "reject"


def verify_pair(session, record, db, paths):
    pair = paired_records(session, record)
    if not pair:
        return
    master, preview = pair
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


def check_holds(session, record, prior, db):
    paths = PurgePaths()
    session.check_volume()
    target = record["path"] if prior == "applied" else record["output"]
    check_hold(session.home, session.root["name"], target)
    identity = record["original"] if prior == "applied" else record["edited"]
    cuts = record["cuts"] if prior == "applied" and record["output"] else []
    CleanupGuards(session).check(target, identity, cuts, purge=True)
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
                    "SELECT revision,data FROM library WHERE id=?", (record["whole"]["id"],)
                ).fetchone()
                if (
                    not row
                    or row["revision"] != record["whole"]["revision"]
                    or json.loads(row["data"])["choice"] != "reject"
                ):
                    raise Stale("The whole-clip rejection changed. Restore and review again.")
        elif not marks or not any(d["choice"] in ("trim", "delete") for d in marks.values()):
            raise Stale("Missing decision history. Restore and review this original first.")
        if session.store.read(marks) != marks or any(d["choice"] == "keep" for d in marks.values()):
            raise Stale("A Keep mark or changed decision protects the original.")
    with storage.directory(session, record["archive"]) as vault:
        storage.require_moves(vault)
        paths.watch(record["archive"], vault)
        check_archive(vault)
    path = live_path(record["path"] if prior == "applied" else record["output"])
    row = db.execute(
        "SELECT protections, companions, failure FROM clips WHERE root=? AND path=?",
        (session.root["name"], str(path)),
    ).fetchone()
    if row and (json.loads(row[0]) or json.loads(row[1]) or row[2]):
        raise Stale("Catalog protection or companion blocks purge.")
    with storage.directory(session, path.parent) as folder:
        paths.watch(path.parent, folder)
        if storage.info_at(folder, path.name):
            raise Stale("The former live path has been reused.")
        companion = (
            record.get("companion") if prior == "applied" and not record.get("preview_id") else None
        )
        names = {catalog.side_key(path.name), catalog.side_key(path.stem)}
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
            side = Path(name)
            if catalog.side_key(side.stem) not in names:
                continue
            if side.suffix.casefold() in COMPANIONS:
                raise Stale("Companion or hold present at the former path.")
            if side.suffix.casefold() == ".lrf" and (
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
    with library.connect(session.home) as review:
        for path, stamp in rows:
            if frozen and (path != frozen["path"] or stamp != frozen["stamp"]):
                continue
            if rejected(review, session.root, path, stamp):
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
    raise Stale("No independent byte-identical survivor was verified. Restore or rescan.")


def locate(folder, record, name):
    if record["state"] != "purging":
        return name
    staged = record["purge"]["staged"]
    if not re.fullmatch(r"\.purge-[0-9a-f]{32}", staged):
        raise Stale("Invalid interrupted operation.")
    a, b = storage.info_at(folder, name), storage.info_at(folder, staged)
    if bool(a) == bool(b):
        raise Stale(
            "Interrupted purge has missing or conflicting media. Inspect the journal manually."
        )
    return name if a else staged


def recover_pending(session, record, journal, *, keep_both=False):
    """Cancel an interrupted purge before Undo. Only the verified original may move."""
    prior, name, expected = describe(record)
    if prior != "applied":
        raise Stale("A restored edit has no original to recover.")
    with storage.directory(session, record["archive"]) as vault:
        found = locate(vault, record, name)
        stamp = storage.verify(vault, found, expected)
        # A collision after confirmation must not move a staged original or
        # change the pending operation to applied. Restore checks again.
        path = storage.restore_path(record, keep_both)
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
    record.pop("purge")
    journal.save(record, prior)


def inspect(session, record):
    prior, name, target = describe(record)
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
        "cuts": record["cuts"] if risk else [],
        "ack": ("LOSE " + record["id"][:8]) if risk else None,
    }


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
        record["purge"] = {
            "prior": prior,
            "staged": staged,
            "survivor": item["survivor"],
            "kind": item["kind"],
            "before_bytes": before,
            "logical_bytes": target[2],
        }
        journal.save(record, "purging")
        session.check_volume()
        storage.check_folder(session, record["archive"], vault)
        storage.require_moves(vault)
        check_stamp(vault, item["name"], item["stamp"])
        if item["name"] != staged:
            storage.move(vault, name, vault, staged)
        # A crash here leaves a journaled name, never an untracked deletion.
        stamp = storage.verify(vault, staged, target)
        live = live_path(item["survivor"])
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
            os.fsync(current)
        after = storage.available(vault)
        record["purge"].update(after_bytes=after, delta_bytes=after - before)
        journal.save(record, "purged")
        return record["purge"]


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
            purged = {r["id"] for r in history if r["state"] == "purged"}
            for r in history:
                eligible = r["state"] in ("applied", "purging") or (
                    r["state"] == "restored" and bool(r["output"])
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
            if not pending or pending[0] <= time.monotonic() or body != pending[1]:
                raise Stale("Purge approval missing, expired or already consumed. Preview again.")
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

    service = Purge(session)
    if args.redact:
        raise ValueError("Purge needs itemized local review. Use --json for a private preview.")
    if args.apply and (
        args.json or not args.ids or not sys.stdin.isatty() or not sys.stdout.isatty()
    ):
        raise ValueError("Use explicit operation IDs and an interactive terminal for purge.")
    if not args.ids:
        data = service.listing()
        if args.json:
            print(json.dumps(data))
        else:
            print("Quarantine history ·", repr(data["volume"]))
            for item in data["entries"]:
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
                    print("Cancelled.")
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
