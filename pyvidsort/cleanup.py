"""Plan from reviewed decisions only. Bind each single-use approval to one recording."""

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
from typing import NamedTuple

from . import catalog, library, media
from . import quarantine as storage
from .commands import UNPROTECTED, VOLUME_NAME, command, option
from .library import check_hold
from .marks import blockers
from .resources import catalog_job, media_job
from .review import Blocked, CleanupGuards, Stale, active_marks, reading
from .survivors import Survivors


def rescan(volume):
    """Say how to scan a volume again. A page shows no folder of a volume, so the person adds it."""
    scan = command("scan", "FOLDER", "-r", *option("--volume", volume))
    text = (
        "First scan the whole folder again, with Rescan drive in the workspace or "
        f"{scan} in the terminal. FOLDER stands for the folder of this volume."
    )
    return text if volume.isprintable() else f"{text} {VOLUME_NAME}"


class Overlap(Stale):
    """A cut would remove a part that another mark protects."""


@contextmanager
def exclusive(session):
    with media_job(wait=1), catalog_job(session.home, Stale):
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
            raise Overlap("A cut overlaps a Keep mark or a reference range.")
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
            folder = "the folder of the volume"
            if path.parent.name:
                folder = f"folder {str(path.parent)!r}"
            raise Blocked(
                f"The recording folder or volume is read-only. {str(path)!r} cannot move now. This "
                "protects every file there. If you want to end that, give yourself write access to "
                f"{folder}, or check the write protection of the drive. Then make the plan again.",
                cause="read-only",
                path=str(path),
            )
        info = storage.info_at(parent, path.name)
        if not info or info.st_nlink != 1 or info.st_dev != session.root["device"]:
            state = "is missing"
            if info:
                state = "has another hard link" if info.st_nlink != 1 else "is on another drive"
            raise Blocked(
                f"Source is missing, linked or on another drive. {str(path)!r} {state}. Scan the "
                "volume again, then review the clip again.",
                cause="file",
                path=str(path),
            )
        if output and storage.info_at(parent, Path(output).name):
            raise Blocked(
                f"The proposed edited file already exists. {output!r} is the name for the edit of "
                f"{str(path)!r}. Make a new plan, which uses another name.",
                cause="edit",
                path=str(path),
                file=output,
            )
        storage.check_neighbors(parent, path, lrf)


def recording(session, items, keep, operation, *, guards=None):
    card = items[0]["cards"][0]
    session.check_target(card["id"])
    path = Path(card["path"])
    marks = []

    def refuse(reason, keys=None, advice=""):
        """Name the clip, and the marks that a person can end. Without keys, these are all."""
        if keys is None:
            keys = [item["key"] for item in items]
        text = f"{reason} Clip: {str(path)!r}.{advice} {UNPROTECTED}"
        text += blockers(session.home, session.root["name"], keys)
        return Blocked(text, cause="marks", path=str(path))

    for item in items:
        primary = item["cards"][0]
        decision = item["decision"]
        bounds = decision["trim"] if decision["choice"] == "trim" else primary["interval"]
        if (
            not bounds
            or not primary["interval"][0] <= bounds[0] < bounds[1] <= primary["interval"][1]
        ):
            raise refuse(
                "A decision no longer fits its reviewed segment.",
                [item["key"]],
                " End this mark, then review the passage again.",
            )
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
            saved = session.sources[side["id"]]
            role = "The recording" if side is primary else "Its reference"
            with reading(session, path, saved["path"], role), session.opened(side["id"]):
                pass
            if side["preview"]:
                file = (saved["lrf"] or saved)["path"]
                with reading(session, path, file, "The LRF"), session.opened(side["id"], True):
                    pass
    marks.sort(key=lambda mark: mark["range"])
    try:
        removed, retained = intervals([m["range"] for m in marks], card["duration"], keep)
    except Overlap as exc:
        cuts = [m["range"] for m in marks]
        raise refuse(str(exc), kept(session, path, cuts)) from exc
    except Stale as exc:
        raise refuse(str(exc), advice=" End these marks, then review the clip again.") from exc
    source = session.sources[card["id"]]
    (guards or CleanupGuards(session)).check(
        path, json.loads(source["stamp"]), removed, lrf=source["companion"]
    )
    if retained and any(b - a < 0.1 for a, b in retained):
        raise refuse(
            "A retained fragment is shorter than 0.1 seconds. Adjust the cut.",
            advice=" End the mark next to this fragment and mark the passage again, longer or shorter.",
        )
    stem, suffix = catalog.split_name(path.name)
    output = str(path.with_name(f"{stem}.review-{operation[:8]}.mp4")) if retained else None
    proxy = source["companion"]
    if proxy and not card["preview"]:
        with (
            reading(session, path, proxy["path"], "Its LRF"),
            media.open_checked(session.directory, proxy["path"], proxy["stamp"]),
        ):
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


def kept(session, path, cuts):
    """Return the keys of the Keep marks and references of a clip that one of these cuts removes."""
    found = []
    for item in session.snapshot()["items"]:
        cards = item["cards"]
        for card in cards if item["decision"]["choice"] == "keep" else cards[1:]:
            start, end = card["interval"]
            if card["path"] == str(path) and any(a < end and b > start for a, b in cuts):
                found.append(item["key"])
    return found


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


def reserved_paths(records):
    """Index the source and edit names still needed to recover an operation."""
    names = defaultdict(dict)
    for record in records:
        if record.get("damaged") or record["state"] in storage.FINISHED:
            continue
        for path in (record["path"], record["output"]):
            if path:
                names[catalog.side_key(path)][path] = record
    return names


def reservation(folder, names, path):
    """Find the operation reserving this path, using the folder's name rules."""
    matching = names.get(catalog.side_key(path), {})
    if path in matching:
        return matching[path]
    return next(
        (record for name, record in matching.items() if catalog.same_place(folder, path, name)),
        None,
    )


def quarantined_version(item, record):
    """Tell a stale catalog row for a moved original from a new file at that path."""
    if not record or catalog.side_key(item["path"]) != catalog.side_key(record["path"]):
        return False
    if (record.get("whole") or {}).get("id") == item["id"]:
        return True
    saved = catalog.saved_stamp(record.get("stamp"))
    return saved is not None and saved == catalog.saved_stamp(item["stamp"])


def recovery_blockers(records):
    """Find the interruptions and damaged dependencies that stop a new plan."""
    damaged = {record["id"] for record in storage.damaged_dependencies(records)}
    return [
        record
        for record in records
        if record["state"] in {"prepared", "restoring", "purging"} or record["id"] in damaged
    ]


def carried_out(records):
    """Return the clip IDs and mark keys that an entry of the journal has carried out.

    The catalog lists such a clip until the next scan. An ID or a key belongs to one version of
    a file and includes its change time. A copy from a backup is another clip, even if it gets
    the old file number. A damaged entry names no decision, so its clip still counts as waiting.
    """
    done = set()
    for record in records:
        # An LRF entry names the ID of its recording, which can be back already.
        if record.get("damaged") or record["state"] == "restored" or "master_id" in record:
            continue
        # The purge of an edited copy leaves the restored original in place.
        if "purge" in record and record["purge"].get("prior") != "applied":
            continue
        done.update(record.get("decisions") or ())
        if record.get("whole"):
            done.add(record["whole"]["id"])
    return done


class Damage(NamedTuple):
    """What damaged catalog entries hide until a scan repairs them, and what damaged labels hide."""

    paths: list  # Every clip with a damaged entry. It counts as protected.
    stops: bool  # Any clip can be the same file as one of these, so no clip can move.
    unknown: set  # The choices that nobody can count.
    labels: list = ()  # Every clip with damaged labels. It counts as protected.


def damaged_entries(index, review, volume):
    """Find the clips with a damaged catalog entry.

    The ID of a clip includes its stamp. If that is damaged, the ID leads to no decision. Then
    each choice that was ever saved for this path can be the current one, or none of them.
    """
    paths, stops, unknown = [], False, set()
    for row in index.execute("SELECT * FROM clips WHERE root=? ORDER BY path", (volume,)):
        if catalog.DAMAGED not in catalog.saved_clip(row)[0]:
            continue
        paths.append(row["path"])
        if catalog.saved_stamp(row["stamp"]) is None:
            stops = True
            saved = review.execute(
                "SELECT data FROM library WHERE volume=? AND path=?", (volume, row["path"])
            )
            choices = {library.saved_choice(data) for (data,) in saved}
            if choices - {"undecided"}:
                unknown |= choices | {"undecided"}
        else:
            try:
                catalog.saved_lrf(row["lrf"])
            except ValueError:
                stops = True
    root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    unread = {
        row["id"]
        for row in review.execute("SELECT id,path,data FROM library WHERE volume=?", (volume,))
        if library.saved_row(row) is None
    }
    # The path of the labels can be damaged too, so find the clip by its ID.
    clips = "SELECT path,stamp FROM clips WHERE root=? ORDER BY path"
    labels = [
        path
        for path, stamp in (index.execute(clips, (volume,)) if unread else ())
        if library.clip_id(root, path, stamp) in unread
    ]
    if labels:
        unknown = set(library.CHOICES)
    return Damage(paths, stops, unknown, labels)


def describe_damage(volume, paths, effect):
    """Name the clips with a damaged catalog entry, what follows from it, and the way out."""
    count = "1 clip has" if len(paths) == 1 else f"{len(paths):,} clips have"
    names = ", ".join(map(repr, paths[:5]))
    more = f" and {len(paths) - 5:,} more" if len(paths) > 5 else ""
    return (
        f"{count} a damaged catalog entry: {names}{more}. Your files and saved decisions are not "
        f"affected, but {effect}. {rescan(volume)}"
    )


def describe_blocked(volume, damage):
    """Describe the damage for the cleanup page and the workspace. Empty when there is none."""
    texts = []
    if damage.paths:
        clips = "this clip" if len(damage.paths) == 1 else "these clips"
        effect = f"{clips} cannot move to quarantine now"
        if damage.stops:
            effect = "no clip can move to quarantine now, and a number can be unknown"
        texts.append(describe_damage(volume, damage.paths, effect))
    found = [(None, path, library.DAMAGED) for path in damage.labels]
    return " ".join(texts + library.describe_damaged(found, "Nobody can count the choices now."))


def count_cuts(index, review, root, done):
    """Count the clips with a saved Trim or Delete that is current and not carried out.

    Return None if a damaged catalog entry hides whether such a clip has changed.
    """
    waiting, gone, hidden = set(), set(), False
    for key, choice, data in active_marks(review, root["name"]):
        if choice == "keep" or any(root[k] != v for k, v in data["root"].items()):
            continue
        source = data["sources"][data["item"]["cards"][0]["id"]]
        clip = source["path"], source["stamp"]
        row = index.execute(
            "SELECT stamp FROM clips WHERE root=? AND path=?", (root["name"], clip[0])
        ).fetchone()
        if key in done:
            gone.add(clip)
        elif row and row[0] == clip[1]:
            waiting.add(clip)
        elif row and catalog.saved_stamp(row[0]) is None:
            hidden = True
    return None if hidden else len(waiting - gone)


def quarantined(records):
    """Add up what the journal still has in quarantine. All of it uses space on the drive.

    A damaged entry has no known size. The file of an interrupted one can be at its old place.
    """
    total = dict.fromkeys(("files", "bytes", "previews", "edits", "interrupted", "damaged"), 0)
    total["last_copies"] = []
    for record in records:
        state, damaged = record["state"], bool(record.get("damaged"))
        # A restore puts the original back and leaves the edited copy in quarantine.
        edit = not damaged and (
            state == "restored"
            and record["output"] is not None
            or state == "purging"
            and record["purge"]["prior"] == "restored"
        )
        if state in storage.FINISHED and not edit:
            continue
        total["files"] += 1
        total["damaged"] += damaged
        total["edits"] += edit
        if not damaged:
            total["bytes"] += record["edited" if edit else "original"][2]
            total["previews"] += "master_id" in record
            total["last_copies"] += [record["path"]] if record.get("last_copy") else []
            total["interrupted"] += state not in ("applied", "restored")
    return total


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
                # This module cannot import the batches at its top, because they import it.
                from .web_plans import overview

                return {**self.preview_locked(), **overview(self)}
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
