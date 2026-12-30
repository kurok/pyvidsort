"""Counts for the cleanup page, and in-memory, single-use approvals for reviewed batches."""

import os
import secrets
import shutil
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import closing
from functools import cache

from . import catalog, cleanup, failures, library, marks, plans
from .commands import command, place
from .holds import held_versions, holders, release_command, told
from .review import CleanupGuards, Session, Stale, is_unchanged
from .survivors import Survivors

WHOLE = "Whole recording"
# The page names this many blocked clips. The batch list has all of them.
NAMED = 5


def incomplete(volume):
    return (
        f"Incomplete scan. No file can move to quarantine now. {cleanup.rescan(volume)} After the "
        "scan, open this page again."
    )


def own_holds(data):
    """Name what holds a clip, in the words of the library guide."""
    names = {"favorite": "favorite", "project_hold": "project hold", "range_hold": "saved range"}
    found = [name for key, name in names.items() if data[key]]
    return ", ".join(found) or f"the decision {data['choice']}"


def earlier_holds(found, home, where="by an earlier file with this name"):
    """Name the newest hold that an earlier file has left, and how to end it."""
    found = [hold for hold in found if hold["is"] != "listed"]
    if not found:
        return ""
    unread = [holder["path"] for holder in found if holder["is"] == "unread"]
    if unread:
        return f"Held {where}. {library.damaged_labels(unread[:1])}"
    what = ", ".join(map(told, found[0]["holds"]))
    more = f" This is 1 of {len(found):,} such holds." if len(found) > 1 else ""
    release = release_command(found[0]["id"], place(home))
    return f"Held {where}: {what}.{more} To look at this hold and end it, run: {release}"


def other_path(guards, holders_of, path, stamp):
    """Say why a plan refuses a clip because of another path of the same file."""
    files = [(path, stamp)]
    try:
        for saved in guards.held_elsewhere(files):
            where = f"for the same file under its other path {saved!r}"
            if reason := earlier_holds(holders_of(saved), guards.session.home, where):
                return reason
        guards.check_paths(path, files, False, False)
    except Stale as exc:
        return str(exc)
    return ""


def reviewed(index, review, session, records, *, whole_only=False):
    """One row for each reviewed clip outside quarantine, with the reason if a batch refuses it."""
    done = cleanup.carried_out(records)
    reserved = cleanup.reserved_paths(records)
    survivors = Survivors(session, records, None)
    stopped = cleanup.recovery_blockers(records)
    damaged = {r["path"] for r in stopped if r.get("damaged")}
    selected, keep, _ = cleanup.groups(session)
    references = plans.referenced_recordings(session)
    volume = session.root["name"]
    held = defaultdict(set)
    for path, *_ in library.held_rows(review, volume):
        held[catalog.side_key(path)].add(path)
    versions = cache(lambda: held_versions(index, review, volume))

    def holders_of(*paths):
        return holders(index, review, volume, *paths, held=versions())

    guards = CleanupGuards(session)
    guards.refresh()
    try:
        guards.recordings_of(volume)
    except Stale:
        guards = None  # No clip can move before a scan, and the page says so once.
    try:
        if guards:
            guards.intervals()
        known = bool(guards)
    except Stale:
        known = False  # A damaged mark stops every clip, and the page says so once.
    # The keys of the marks that block a whole clip but are not in this review, by row.
    earlier = {}
    rows = []
    filters = {"volume": volume, "include_offline": True}
    for item in library.records(index, review, filters):
        path = item["path"]
        # A clip with damaged labels can be a rejected one, so the list names it too.
        reject = item["data"]["choice"] in ("reject", library.UNKNOWN)
        if whole_only and not reject:
            continue
        # A drive that ignores case finds the clip under the held name too, as check_hold does.
        same = held.get(catalog.side_key(path), ())
        same = [name for name in same if catalog.same_place(session.directory, path, name)]
        used = {item["id"]} if reject else {mark["key"] for mark in selected.get(path, ())}
        if not used or used & done:
            continue
        reservation = cleanup.reservation(session.directory, reserved, path)
        if cleanup.quarantined_version(item, reservation):
            continue
        live = session.directory / path
        blocked = ""
        # The library page can undo only the last choice, so name the command. It ends the text,
        # because a full stop after it would be copied too.
        undo = "To keep it, " + (
            f"run: {command('decide', item['id'], '--undecided', *place(session.home))}"
            if reject
            else "clear its marks in the segment review."
        )
        if catalog.DAMAGED in item["protections"]:
            # Nobody can change the decision before the scan, and the scan can change the ID.
            blocked = "Damaged catalog entry. Scan again."
        elif library.DAMAGED in item["protections"]:
            blocked = library.damaged_labels([path])
        elif item["protections"]:
            reasons = ", ".join(item["protections"])
            how = " with --profile light" if failures.REASON in item["protections"] else ""
            blocked = f"Protected: {reasons}. If the cause is gone, scan again{how}. {undo}"
        elif library.held(item["data"]):
            blocked = f"Held by {own_holds(item['data'])}. To clean it up, end the hold. {undo}"
        elif same:
            blocked = earlier_holds(holders_of(*same), session.home) or (
                "An earlier file with this name has a hold. To list it, run: "
                + command("history", *place(session.home))
            )
        elif reject and (path in keep or path in selected):
            blocked = (
                "Conflicting marks or reference. To clean it up, clear the marks that use this clip "
                "in the segment review, or end them in the terminal. "
                f"{marks.listing(None, place(session.home))} lists them. {undo}"
            )
        elif path in damaged:
            blocked = "Recovery history has a damaged entry for this file name. Follow its note."
        elif reservation:
            blocked = "A clip in quarantine needs this file name. Restore or purge that clip first."
        elif not is_unchanged(live, catalog.saved_stamp(item["stamp"])[1:5]):
            blocked = (
                "Changed since the scan. Scan again, then review it again."
                if os.path.lexists(live)
                else "Missing or no access. Scan again."
            )
        elif path in references:
            blocked = str(plans.reference_refusal(session, {path: item}, {path}))
        elif guards and not stopped and session.root["complete"]:
            stamp = catalog.saved_stamp(item["stamp"])
            blocked = other_path(guards, holders_of, path, stamp)
            if known and not blocked:
                try:
                    survivors.check_target(path, item["stamp"])
                    if reject:
                        keys = [key for key, *_ in guards.marks_on(path, [(path, stamp)], [])]
                        if keys:
                            earlier[len(rows)] = keys
                        else:
                            row = index.execute(
                                "SELECT lrf FROM clips WHERE root=? AND path=?", (volume, path)
                            ).fetchone()
                            lrf = catalog.saved_lrf(row["lrf"])
                            guards.check(path, stamp, [], lrf=lrf)
                    else:
                        cleanup.recording(
                            session,
                            selected[path],
                            keep[path],
                            secrets.token_hex(16),
                            guards=guards,
                        )
                except Stale as exc:
                    blocked = str(exc)
                except OSError:
                    blocked = "Recording, folder or preview unavailable. Scan again."
        rows.append(
            {
                "path": path,
                "blocked": blocked,
                "bytes": item["bytes"],
                "action": WHOLE if reject else "Segment edits",
            }
        )
    for number, text in marks.on_page(session.home, earlier).items():
        rows[number]["blocked"] = text
    # A lost drive must not look like missing files.
    session.check_volume()
    return rows


def overview(service):
    """Count what waits for cleanup and what is in quarantine, for the first view of the page.

    A part that cannot be read is None and has a reason in "trouble". It is never shown as 0.
    """
    home, root = service.session.home, service.session.root
    records = service.journal.records()
    report = {"quarantine": cleanup.quarantined(records)}
    if service.restore_only:
        return report
    report.update(rejected=None, cuts=None, trouble=[])
    try:
        with closing(catalog.connect(home)) as index, library.connect(home) as review:
            session = Session.recovery(index, home, root["name"])
            if not root["complete"]:
                report["trouble"].append(incomplete(root["name"]))
            stopped = cleanup.recovery_blockers(records)
            if stopped and not (
                report["quarantine"]["interrupted"] or report["quarantine"]["damaged"]
            ):
                report["trouble"].append(str(plans.interrupted(session, stopped)))
            damage = cleanup.damaged_entries(index, review, root["name"])
            if damage.paths or damage.labels:
                report["trouble"].append(cleanup.describe_blocked(root["name"], damage))
            try:
                done = cleanup.carried_out(records)
                report["cuts"] = cleanup.count_cuts(index, review, root, done)
                plans.bind_marks(index, session, review)
            except Stale as exc:
                # A batch refuses for the same reason. The rejected clips are still known.
                if not damage.stops:
                    report["trouble"].append(str(exc))
            if "reject" in damage.unknown:
                return report
            rows = reviewed(index, review, session, records, whole_only=True)
    except (LookupError, TypeError, ValueError, OSError, sqlite3.Error) as exc:
        report["trouble"].append(
            str(exc)
            if isinstance(exc, Stale)
            else "The catalog or the saved decisions cannot be read."
        )
        return report
    blocked = [{k: r[k] for k in ("path", "blocked")} for r in rows if r["blocked"]]
    report["rejected"] = {
        "files": len(rows),
        "bytes": sum(r["bytes"] for r in rows),
        "blocked_files": len(blocked),
        "blocked": blocked[:NAMED],
    }
    return report


class Basket:
    def __init__(self, service, *, preview_only=False):
        self.service = service
        self.preview_only = preview_only
        self.session = service.session
        self.offer = None
        self.ticket = None
        self.running = None

    def request(self, body):
        if self.service.restore_only or not isinstance(body, dict):
            raise Stale("A write-enabled cleanup session is required.")
        action = body.get("action")
        if self.preview_only:
            if action not in ("list", "preview", "cancel"):
                raise Stale("This session can only preview a batch.")
        elif not self.service.enabled:
            raise Stale("A write-enabled cleanup session is required.")
        if action == "pause":
            current = self.running
            if not current or current[0] != body.get("revision"):
                raise Stale("No such running plan.")
            current[1].set()
            return {"pausing": True}
        if not self.service.lock.acquire(blocking=False):
            raise Stale("An operation is in progress. Refresh recovery history.")
        try:
            # Consume before checking the volume, including failed and offline attempts.
            ticket, self.ticket = self.ticket, None
            offer, self.offer = self.offer, None
            if action == "cancel":
                return {"cancelled": True}
            self.service.progress = "Checking reviewed recordings"
            with (
                cleanup.exclusive(self.session),
                closing(catalog.connect(self.session.home)) as index,
            ):
                if action == "list":
                    return self.listing(index)
                if action == "preview":
                    return self.preview(index, body, offer)
                if action == "apply":
                    return self.apply(index, body, ticket)
                raise ValueError("Unknown batch request.")
        finally:
            self.running = None
            self.service.progress = ""
            self.service.lock.release()

    def listing(self, index):
        root = self.session.root
        volume = root["name"]
        session = Session.recovery(index, self.session.home, volume)
        if not session.root["complete"]:
            raise Stale(incomplete(volume))
        records = self.service.journal.records()
        if stopped := cleanup.recovery_blockers(records):
            raise plans.interrupted(session, stopped)
        with library.connect(self.session.home) as review:
            damage = cleanup.damaged_entries(index, review, volume)
            if damage.stops:
                raise Stale(cleanup.describe_blocked(volume, damage))
            plans.bind_marks(index, session, review)
            rows = reviewed(index, review, session, records)
            snapshot = plans.snapshot(index, session, review)
        choices = {}
        for row in rows:
            row["id"] = secrets.token_urlsafe(16)
            if not row["blocked"]:
                choices[row["id"]] = row["path"]
        self.offer = (time.monotonic() + plans.TTL, choices, snapshot)
        return {"volume": volume, "rows": rows}

    def preview(self, index, body, offer):
        ids = body.get("ids")
        with_lrf = body.get("with_lrf", False)
        if type(with_lrf) is not bool or set(body) - {"action", "ids", "with_lrf"}:
            raise Stale("Choose recordings and an optional paired LRF move.")
        if (
            not offer
            or time.monotonic() >= offer[0]
            or not isinstance(ids, list)
            or not 1 <= len(ids) <= 32
            or not all(isinstance(i, str) and i in offer[1] for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise Stale("Select 1–32 distinct pending recordings from a fresh list.")
        paths = [offer[1][i] for i in ids]
        plan, _, _ = plans.freeze(
            index, self.session.home, self.session.root["name"], 0, paths=paths, with_lrf=with_lrf
        )
        if plan["snapshot"] != offer[2]:
            raise Stale("Catalog or decisions changed. Select again.")
        if not self.preview_only:
            self.ticket = (time.monotonic() + plans.TTL, plan)
        fields = (
            "id",
            "path",
            "archive",
            "output",
            "retain",
            "cuts",
            "last_copy",
            "projected_bytes",
            "extra_bytes",
        )
        rows = []
        for item in plan["recordings"]:
            row = {k: item[k] for k in fields}
            row.update(
                reason=item.get("whole", {}).get("reason", ""),
                original_bytes=item["original"]["bytes"],
                references=[r["path"] for r in item["references"]],
                companion=item["companion"]["path"] if item["companion"] else None,
                survivor=item["survivor"]["path"] if item["survivor"] else None,
            )
            if item.get("unread_copies"):
                row["unread_copies"] = library.damaged_labels(item["unread_copies"])
            if item.get("paired_lrf"):
                pair = item["paired_lrf"]
                row["paired_lrf"] = {
                    "archive": pair["archive"],
                    "survivor": pair["survivor"]["path"],
                    "bytes": item["companion"]["bytes"],
                }
            rows.append(row)
        totals = {
            k: plan[k]
            for k in (
                "revision",
                "volume",
                "free_bytes",
                "extra_bytes",
                "projected_bytes",
                "immediate_bytes",
                "unmatched",
            )
        }
        if self.preview_only:
            totals.pop("revision")
            totals["preview_only"] = True
        return {**totals, "recordings": rows}

    def apply(self, index, body, ticket):
        if not ticket or time.monotonic() >= ticket[0]:
            raise Stale("Approval expired or already used. Review the selection again.")
        expiry, stored = ticket
        revision = stored["revision"]
        expected = {
            r["id"]: "ISOLATE " + r["id"][:8] for r in stored["recordings"] if r["last_copy"]
        }
        if (
            set(body) != {"action", "revision", "confirm", "unique"}
            or body["revision"] != revision
            or body["unique"] != expected
            or body["confirm"] != "QUARANTINE " + revision[:8]
        ):
            raise Stale("Confirm the current revision and each possible last copy.")
        self.service.tickets.clear()
        stop = threading.Event()
        self.running = (revision, stop)
        self.service.progress = "Rechecking the batch before moving files"
        plan, session, pending = plans.freeze(
            index, self.session.home, stored["volume"], 0, previous=stored
        )
        if time.monotonic() >= expiry:
            raise Stale("Approval expired while verifying. Review again.")
        result = plans.apply(
            index, session, pending, plan, stopped=stop.is_set, progress=self.service._progress
        )
        # Avoid sending local paths from OS errors through the HTTP API.
        for error in result["errors"]:
            error["path"] = next(r["path"] for r in pending if r["id"] == error["id"])
            error["error"] = (
                "Stopped during verification or move. Check recovery history before retrying."
            )
        result["free_bytes"] = shutil.disk_usage(session.directory).free
        return result
