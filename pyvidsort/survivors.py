"""Keep a live recording available across independent cleanup operations."""

import json
import os
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from . import label_file, library, media
from . import quarantine as storage
from .commands import NO_LRF, Lines
from .resources import BudgetReached
from .review import Blocked, Stale, reading
from .scan import IGNORE


def restore_first(rows):
    """Say how a person ends the entries in a refusal with the printed commands."""
    if not all("--preview" in row["command"] for row in rows):
        return "Look in the history, and inspect the quarantine folder by hand."
    if any(row["command"].startswith("pyvidsort purge ") for row in rows):
        return (
            "End these entries first: read the preview of each entry, then run its command with "
            "--apply instead of --preview. A restore brings a file back. A purge permanently deletes "
            "the file in quarantine, or with --close-missing records that it is missing. Then scan "
            "the volume again and make a new plan."
        )
    return (
        "Restore first: read the preview of the entry, then run its command with --apply instead of "
        "--preview. Then scan the volume again and make a new plan."
    )


def live_path(value):
    path = Path(value)
    if (
        not path.name
        or path.is_absolute()
        or ".." in path.parts
        or any(p.casefold() in IGNORE for p in path.parts)
    ):
        raise Stale(f"Invalid live path in recovery journal: {value!r}.")
    return path


def evidence(session, path, stamp, budget, clip=None, role="The file"):
    """Read a file in full. A refusal names it and the clip that a person wants to clean up."""
    live_path(path)
    clip = str(clip or path)
    lead = "" if clip == path else f"{clip!r} cannot move now. {role} "
    with (
        reading(session, clip, path, role),
        media.open_checked(session.directory, path, stamp) as src,
    ):
        info = os.fstat(src.fileno())
        if info.st_dev != session.root["device"]:
            raise Stale(f"Unexpected device of {path!r}.")
        if budget:
            budget.check(info.st_size)
        if info.st_nlink != 1:
            raise Blocked(
                f"{lead}{path!r} has another hard link. A single-link regular recording is "
                "required. Copy this file to a new empty folder. Move the linked one to a second new "
                "empty folder, and then move the copy to its old place. Then scan the volume again. "
                "The copy is a new clip, so check its labels and choices. The scan no longer protects "
                "it for its link. If a plan names a mark after that, end it and review the clip "
                "again.",
                cause="hard link",
                path=clip,
                file=path,
            )
        start = time.monotonic()
        try:
            proof = storage.fingerprint(src)
        except Stale as exc:
            raise Blocked(
                f"{lead}{path!r} changed while pyvidsort read it. Wait until no program writes to "
                "it. Then scan the volume again and review the clip again.",
                cause="file",
                path=clip,
                file=path,
            ) from exc
        if budget:
            budget.read_bytes += info.st_size
            budget.throttle(start)
    return {
        "path": path,
        "stamp": stamp,
        "sha256": proof[-1],
        "bytes": proof[2],
        "allocated_bytes": info.st_blocks * 512,
    }


class Survivors:
    """One locked planning pass. Rebuild before committing a browser ticket."""

    def __init__(self, session, history, budget=None):
        self.session = session
        self.budget = budget
        self.proofs = {}
        self.pinned = set()
        self.identities = {}
        self.archived = defaultdict(set)
        self.unavailable = set()
        self.lost = []
        self.unread = {}
        self.history = history
        # What a damaged entry protects is unknown. check_target refuses every target then.
        history = [r for r in history if not r.get("damaged")]
        pending = [r for r in history if r["state"] not in storage.FINISHED]
        # A preview still depends on the master keeper after its master purge.
        paired = {r["master_id"] for r in pending if r.get("master_id")}
        for row in history:
            if row["state"] in storage.FINISHED and row["id"] not in paired:
                continue
            keeper = row.get("survivor")
            if keeper:
                self.pinned.add(keeper["path"])
                self.identities[tuple(json.loads(keeper["stamp"])[:4])] = keeper["path"]
            elif keeper is not None or storage.needs_survivor(row):
                self.lost.append(row["original"])
            if row["state"] == "purging":
                self.pinned.add(row["purge"]["survivor"])
        for row in pending:
            self.unavailable.add(row["path"])
            if row["output"]:
                self.unavailable.add(row["output"])
                self.pinned.add(row["output"])
            if not row.get("master_id"):
                original = row["original"]
                self.archived[original[2]].add(original[-1])

    def check_target(self, path, stamp, clip=None):
        """Refuse a file that an entry still needs. For an LRF, clip names its recording."""
        from . import retire  # That module imports this one through cleanup.

        storage.refuse_damaged(self.history)
        retire.check_decisions(self.session, [(str(path), stamp)])
        if str(path) in self.pinned or tuple(json.loads(stamp)[:4]) in self.identities:
            raise self.pinned_by(str(path), stamp, clip)

    def dependents(self, path, stamp):
        """Return the entries that a person must end before this file can move."""
        identity = tuple(json.loads(stamp)[:4])
        history = [r for r in self.history if not r.get("damaged")]
        previews = {
            r["master_id"]: r
            for r in history
            if r.get("master_id") and r["state"] not in storage.FINISHED
        }
        found = {}
        for row in history:
            # The entry of a purged recording has ended. Only its LRF still waits.
            waits = previews.get(row["id"]) if row["state"] in storage.FINISHED else row
            if not waits:
                continue
            keeper = row.get("survivor")
            if (
                keeper
                and (keeper["path"] == path or tuple(json.loads(keeper["stamp"])[:4]) == identity)
                or row["state"] == "purging"
                and row["purge"]["survivor"] == path
                or waits is row
                and row["output"] == path
            ):
                found[waits["id"]] = waits
        return list(found.values())

    def entry(self, row, reason):
        """Describe an entry in a refusal, with the command that ends it."""
        from .plans import suggested
        from .purge import next_step

        step = "restore", row["id"], "--preview"
        if row["state"] != "applied":
            reason, step = next_step(self.session, row)
        return {
            **{k: row[k] for k in ("id", "path", "state")},
            "reason": reason,
            "command": suggested(self.session, *step),
        }

    def pinned_by(self, path, stamp, clip=None):
        from .plans import refusal

        rows = [
            self.entry(row, "its edited copy" if row["output"] == path else "in quarantine")
            for row in self.dependents(path, stamp)
        ]
        lead = f"{clip!r} cannot move now. Its LRF" if clip else "This recording"
        return refusal(
            self.session,
            "survivor",
            f"{lead} is a survivor for an earlier quarantine: {path!r}. It must stay for:",
            rows,
            [restore_first(rows), "Or keep this recording, and take back your decision on it."],
            path=clip or path,
            **({"file": path} if clip else {}),
        )

    def proof(self, path, stamp, clip=None, role="Its possible copy"):
        if path not in self.proofs:
            self.proofs[path] = evidence(self.session, path, stamp, self.budget, clip, role)
        return self.proofs[path]

    def matches_archive(self, original):
        return original["sha256"] in self.archived.get(original["bytes"], ())

    def alternatives(self, original, excluded):
        """Yield verified peers without counting another target or an archived path.

        If the caller finds none, unread names the copies with damaged labels.
        """
        unread = self.unread[original["path"]] = []
        root = self.session.root
        catalog = self.session.home / "catalog.sqlite"
        # Without the labels, another rejected copy would count as a survivor.
        label_file.check(self.session.home)
        with (
            closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db,
            closing(
                sqlite3.connect(self.session.store.path.as_uri() + "?mode=ro", uri=True)
            ) as review,
        ):
            db.row_factory = sqlite3.Row
            choices = review.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library'"
            ).fetchone()
            rows = db.execute(
                """SELECT path,stamp,lrf FROM clips WHERE root=? AND generation=? AND size=?
                AND path<>? AND failure IS NULL ORDER BY path""",
                (root["name"], root["generation"], original["bytes"], original["path"]),
            )
            for row in rows:
                path, stamp = row["path"], row["stamp"]
                if path in excluded or path in self.unavailable:
                    continue
                if choices:
                    uid = library.clip_id(root, path, stamp)
                    sql = """SELECT CASE typeof(path) WHEN 'text' THEN CAST(data AS BLOB) END
                        FROM library WHERE id=?"""
                    saved = review.execute(sql, (uid,)).fetchone()
                    choice = library.saved_choice(saved[0]) if saved else "undecided"
                    # Damaged labels can hide a rejection.
                    if choice == library.UNKNOWN:
                        unread.append((path, stamp))
                    if choice in ("reject", library.UNKNOWN):
                        continue
                if json.loads(stamp)[:2] == json.loads(original["stamp"])[:2]:
                    continue
                other = self.proof(path, stamp, original["path"])
                if other["sha256"] == original["sha256"]:
                    yield row, other

    def unread_copies(self, original):
        """Return the identical copies that do not count because of damaged labels."""
        found = []
        for path, stamp in self.unread.get(original["path"], ()):
            try:
                if json.loads(stamp)[:2] == json.loads(original["stamp"])[:2]:
                    continue
                if self.proof(path, stamp)["sha256"] == original["sha256"]:
                    found.append(path)
            except (OSError, ValueError, BudgetReached):
                continue  # The message only explains. Without this copy it is still true.
        return found

    def no_survivor(self, original, rows=()):
        """Refuse to move every copy. The rows name those that are in the same plan."""
        from .plans import refusal

        size, digest = original["bytes"], original["sha256"]
        archived = [
            self.entry(row, "same content, in quarantine")
            for row in self.history
            if not row.get("damaged")
            and row["state"] not in storage.FINISHED
            and not row.get("master_id")
            and [row["original"][2], row["original"][-1]] == [size, digest]
        ]
        advice = []
        if rows:
            advice.append(
                "Keep one of these recordings: take back your decision on it, then make a new plan. "
                "Clear segment marks under Preview cleanup."
            )
        if archived:
            advice += [
                *(["Or end the entries in quarantine."] if rows else []),
                restore_first(archived),
            ]
        if found := self.unread_copies(original):
            advice.append(library.damaged_labels(found))
        return refusal(
            self.session,
            "no survivor",
            f"No independent live survivor would remain for {original['path']!r}.",
            [*rows, *archived],
            advice,
            path=original["path"],
        )

    def no_pair(self, original):
        """Refuse to move an LRF without an exact copy beside an exact copy of its recording."""
        text = (
            f"No independent exact master and LRF pair was verified for {original['path']!r}. Leave "
            f"previews in place. {NO_LRF}"
        )
        found = self.unread_copies(original)
        text = " ".join([text, *([library.damaged_labels(found)] if found else [])])
        return Blocked(Lines(text), cause="LRF", path=original["path"])

    def protect_single(self, plan, stamp, selected):
        """Single-recording previews normally need no additional payload reads."""
        self.check_target(plan["path"], stamp)
        if json.loads(stamp)[2] not in self.archived:
            return
        original = self.proof(plan["path"], stamp)
        if not self.matches_archive(original):
            return
        for _, keeper in self.alternatives(original, selected):
            plan.update(original=original, survivor=keeper)
            return
        raise self.no_survivor(original)
