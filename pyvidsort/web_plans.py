"""In-memory, single-use approvals for reviewed browser batches."""

import secrets
import shutil
import threading
import time
from contextlib import closing

from . import catalog, cleanup, library, plans
from .quarantine import FINISHED
from .review import Session, Stale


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
        with library.connect(self.session.home) as review:
            plans.bind_marks(index, session, review)
            assets = library.records(index, review, {"volume": volume})
            snapshot = plans.snapshot(index, session, review)
        selected, keep, _ = cleanup.groups(session)
        active = {r["path"] for r in self.service.journal.records() if r["state"] not in FINISHED}
        choices = {}
        rows = []
        for item in assets:
            path = item["path"]
            reject = item["data"]["choice"] == "reject"
            if path in active or (not reject and path not in selected):
                continue
            blocked = ""
            if item["protections"] or library.held(item["data"]):
                blocked = "Protected or held"
            elif reject and (path in keep or path in selected):
                blocked = "Conflicting marks or reference"
            key = secrets.token_urlsafe(16)
            if not blocked:
                choices[key] = path
            rows.append(
                {
                    "id": key,
                    "path": path,
                    "blocked": blocked,
                    "bytes": item["bytes"],
                    "action": "Whole recording" if reject else "Segment edits",
                }
            )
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
