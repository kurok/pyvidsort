"""Plan from reviewed decisions only. Bind each single-use approval to one recording."""

import fcntl
import json
import math
import os
import secrets
import shutil
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from . import media
from . import quarantine as storage
from .library import check_hold
from .resources import media_job
from .review import CleanupGuards, Stale
from .survivors import Survivors


@contextmanager
def exclusive(session):
    with media_job(wait=1), (session.home / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Stale("A catalog job is running. Wait and refresh the preview.") from exc
        session.check_volume()
        yield


def intervals(cuts, duration, keep):
    """Return disjoint removals and their exact complement in original seconds."""
    if not math.isfinite(duration) or duration <= 0:
        raise Stale("Unknown recording duration.")
    removed, retained = [], []
    for a, b in sorted(cuts):
        if not 0 <= a < b <= duration or not all(map(math.isfinite, (a, b))):
            raise Stale("A cut falls outside the recording.")
        if any(a < end and b > start for start, end in keep):
            raise Stale("A cut overlaps a Keep mark or a reference range.")
        if removed and a <= removed[-1][1]:
            removed[-1][1] = max(removed[-1][1], b)
        else:
            removed.append([a, b])
    cursor = 0
    for a, b in removed:
        if cursor < a:
            retained.append([cursor, a])
        cursor = b
    if cursor < duration:
        retained.append([cursor, duration])
    return removed, retained


def check_path(session, path, output, lrf):
    check_hold(session.home, session.root["name"], path)
    with storage.directory(session, path.parent) as parent:
        storage.require_moves(parent)
        if not os.access(".", os.W_OK, dir_fd=parent) or not os.access(session.directory, os.W_OK):
            raise Stale("The recording folder or volume is read-only.")
        info = storage.info_at(parent, path.name)
        if not info or info.st_nlink != 1 or info.st_dev != session.root["device"]:
            raise Stale("Source is missing, linked or on another drive.")
        if output and storage.info_at(parent, Path(output).name):
            raise Stale("The proposed edited file already exists.")
        storage.check_neighbors(parent, path, lrf)


def recording(session, items, keep, operation, *, guards=None):
    card = items[0]["cards"][0]
    session.check_target(card["id"])
    path = Path(card["path"])
    marks = []
    for item in items:
        primary = item["cards"][0]
        decision = item["decision"]
        bounds = decision["trim"] if decision["choice"] == "trim" else primary["interval"]
        if (
            not bounds
            or not primary["interval"][0] <= bounds[0] < bounds[1] <= primary["interval"][1]
        ):
            raise Stale("A decision no longer fits its reviewed segment.")
        reference = item["cards"][1] if len(item["cards"]) > 1 else None
        marks.append(
            {
                "rank": item["rank"],
                "choice": decision["choice"],
                "range": bounds,
                "reference": reference["path"] if reference else None,
                "reason": " ".join(item.get("reasons", [])),
            }
        )
        for side in item["cards"]:
            with session.opened(side["id"], side["preview"]):
                pass
    marks.sort(key=lambda mark: mark["range"])
    removed, retained = intervals([m["range"] for m in marks], card["duration"], keep)
    source = session.sources[card["id"]]
    (guards or CleanupGuards(session)).check(
        path, json.loads(source["stamp"]), removed, lrf=source["companion"]
    )
    if retained and any(b - a < 0.1 for a, b in retained):
        raise Stale("A retained fragment is shorter than 0.1 seconds. Adjust the cut.")
    stem, suffix = storage.split_name(path.name)
    output = str(path.with_name(f"{stem}.review-{operation[:8]}.mp4")) if retained else None
    proxy = source["companion"]
    if proxy and not card["preview"]:
        with media.open_checked(session.directory, proxy["path"], proxy["stamp"]):
            pass
    check_path(session, path, output, proxy["path"] if proxy else None)
    seconds = sum(b - a for a, b in removed)
    estimate = int(card["size"] * seconds / card["duration"]) if retained else card["size"]
    return {
        "id": operation,
        "source": card["id"],
        "path": str(path),
        "output": output,
        "archive": f"{storage.VAULT}/{operation}/original{suffix}",
        "lrf": proxy["path"] if proxy else None,
        "audio": card["audio"],
        "marks": marks,
        "cuts": removed,
        "retain": retained,
        "duration": card["duration"],
        "removed_seconds": seconds,
        "potential_bytes": estimate,
        "extra_bytes": card["size"] - estimate,
    }


def groups(session):
    snapshot = session.snapshot()
    selected, keep = defaultdict(list), defaultdict(list)
    revisions = {}
    for item in snapshot["items"]:
        card = item["cards"][0]
        revisions[item["key"]] = item["decision"]
        choice = item["decision"]["choice"]
        if choice in ("delete", "trim"):
            selected[card["path"]].append(item)
        if choice == "keep":
            keep[card["path"]].append(card["interval"])
        for ref in item["cards"][1:]:
            keep[ref["path"]].append(ref["interval"])
    return selected, keep, revisions


class Cleanup:
    def __init__(self, session, enabled=False, restore_only=False):
        self.session = session
        self.enabled = enabled
        self.restore_only = restore_only
        self.journal = storage.Journal(session)
        self.tickets = {}
        self.lock = threading.Lock()
        self.progress = ""

    def issue(self, action, plan, revisions=None):
        token = secrets.token_urlsafe(24)
        self.tickets[token] = (time.monotonic() + 600, action, plan, revisions)
        return token

    def preview(self):
        if not self.lock.acquire(blocking=False):
            return {"busy": self.progress or "Refreshing the plan"}
        try:
            with exclusive(self.session):
                return self.preview_locked()
        finally:
            self.lock.release()

    def preview_locked(self, *, budget=None):
        """Build a plan while the caller holds the shared catalog worker lock."""
        session = self.session
        session.check_volume()
        self.tickets = {k: v for k, v in self.tickets.items() if v[0] > time.monotonic()}
        if len(self.tickets) > 4096:
            self.tickets.clear()
        free = shutil.disk_usage(session.directory).free
        selected, keep, revisions = groups(session)
        files, blocked, history = [], [], []
        active = set()
        events = self.journal.events()
        records = self.journal.records()
        survivors = Survivors(session, records, budget)
        for record in records:
            if record.get("damaged"):
                history.append({**record, "events": events.get(record["id"], [])})
                continue
            entry = {k: record[k] for k in ("id", "path", "output", "state", "archive")}
            entry["events"] = events.get(record["id"], [])
            entry["edited_bytes"] = record.get("edited", [0, 0, 0])[2]
            if record.get("restore_target"):
                entry["restore_target"] = str(storage.restore_path(record))
            if record.get("master_id"):
                entry["paired_path"] = record["master_path"]
            elif record.get("preview_id"):
                entry["paired_path"] = record["companion"]["path"]
            if record["state"] in ("purged", "purging", "missing"):
                entry["purge"] = record["purge"]
                if record["state"] == "purging" and record["purge"]["prior"] == "applied":
                    active.update((record["path"], record["output"]))
                    if self.restore_only or self.enabled:
                        entry["ticket"] = self.issue("RESTORE", record)
                history.append(entry)
                continue
            if record["state"] != "restored":
                active.add(record["path"])
                if record["output"]:
                    active.add(record["output"])
                if self.enabled or self.restore_only:
                    entry["ticket"] = self.issue("RESTORE", record)
            history.append(entry)
        guards = CleanupGuards(session)
        for path, items in selected.items():
            if path in active:
                continue
            try:
                if not session.summary["complete"] or not session.root["complete"]:
                    raise Stale("Incomplete ranking or inventory. Rescan before cleanup.")
                plan = recording(session, items, keep[path], secrets.token_hex(16), guards=guards)
                survivors.protect_single(plan, session.sources[plan["source"]]["stamp"], selected)
                if free < plan["extra_bytes"] + storage.RESERVE:
                    raise Stale("Insufficient free space for this edit and safety reserve.")
                row = {k: v for k, v in plan.items() if k not in ("source", "original", "survivor")}
                if plan.get("survivor"):
                    row["survivor"] = plan["survivor"]["path"]
                if self.enabled and not self.restore_only:
                    row["ticket"] = self.issue("APPLY", plan, revisions)
                files.append(row)
            except (OSError, Stale) as exc:
                blocked.append(
                    {
                        "path": path,
                        "reason": str(exc)
                        if isinstance(exc, Stale)
                        else "Source, preview or reference changed. Rescan.",
                    }
                )
        return {
            "files": files,
            "blocked": blocked,
            "history": history,
            "enabled": self.enabled,
            "restore_only": self.restore_only,
            "volume": session.root["name"],
            "free_bytes": free,
            "immediate_bytes": 0,
            "excluded": session.summary["excluded"],
            "skipped": session.summary["skipped"],
            "potential_bytes": sum(f["potential_bytes"] for f in files),
            "extra_bytes": sum(f["extra_bytes"] for f in files),
            "removed_seconds": sum(f["removed_seconds"] for f in files),
        }

    def _progress(self, text):
        self.progress = text

    def commit(self, body):
        if not (self.enabled or self.restore_only):
            raise Stale("Preview only. Start a write-enabled session to apply or undo.")
        if (
            not isinstance(body, dict)
            or set(body) != {"ticket", "confirm"}
            or not isinstance(body["ticket"], str)
        ):
            raise Stale("Expected one preview and explicit confirmation.")
        if not self.lock.acquire(blocking=False):
            raise Stale("Another operation is running.")
        try:
            ticket = self.tickets.pop(body["ticket"], None)
            with exclusive(self.session):
                if not ticket or ticket[0] <= time.monotonic() or body["confirm"] != ticket[1]:
                    raise Stale("Confirmation invalid, used or expired. Refresh the preview.")
                _, action, plan, revisions = ticket
                self.tickets.clear()
                if action == "RESTORE":
                    if plan not in self.journal.records():
                        raise Stale("Recovery state changed. Refresh the preview.")
                    if plan["state"] == "purging":
                        from .purge import recover_pending

                        recover_pending(self.session, plan, self.journal)
                    record = storage.restore(self.session, plan, self.journal, self._progress)
                else:
                    if self.restore_only or not self.enabled:
                        raise Stale("This session only supports Undo.")

                    def recheck(*, prepared=False):
                        selected, keep, current = groups(self.session)
                        if current != revisions:
                            raise Stale("Marks changed in another tab. Refresh the plan.")
                        path = plan["path"]
                        rebuilt = recording(self.session, selected[path], keep[path], plan["id"])
                        if prepared:
                            # This intent now appears in history. Recheck the pinned
                            # keeper instead of choosing another one for our own entry.
                            if plan.get("survivor"):
                                storage.check_proof(self.session, plan["survivor"])
                            if rebuilt != {
                                k: v for k, v in plan.items() if k not in ("original", "survivor")
                            }:
                                raise Stale("Preview changed. Inspect recovery.")
                            return
                        survivors = Survivors(self.session, self.journal.records())
                        survivors.protect_single(
                            rebuilt, self.session.sources[rebuilt["source"]]["stamp"], selected
                        )
                        if rebuilt != plan:
                            raise Stale("Preview changed. Refresh before applying.")

                    recheck()
                    if (
                        shutil.disk_usage(self.session.directory).free
                        < plan["extra_bytes"] + storage.RESERVE
                    ):
                        raise Stale("Insufficient free space. Refresh the preview.")
                    record = storage.execute(
                        self.session, plan, self.journal, recheck, self._progress
                    )
                return {
                    "state": record["state"],
                    "free_bytes": shutil.disk_usage(self.session.directory).free,
                }
        finally:
            self.progress = ""
            self.lock.release()
