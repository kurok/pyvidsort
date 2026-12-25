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
from .resources import BudgetReached
from .review import Stale
from .scan import IGNORE

NO_SURVIVOR = "No independent live survivor would remain. Restore an exact copy first."


def live_path(value):
    path = Path(value)
    if (
        not path.name
        or path.is_absolute()
        or ".." in path.parts
        or any(p.casefold() in IGNORE for p in path.parts)
    ):
        raise Stale("Invalid live path in recovery journal.")
    return path


def evidence(session, path, stamp, budget):
    live_path(path)
    with media.open_checked(session.directory, path, stamp) as src:
        info = os.fstat(src.fileno())
        if info.st_dev != session.root["device"]:
            raise Stale("Unexpected device.")
        if budget:
            budget.check(info.st_size)
        start = time.monotonic()
        proof = storage.fingerprint(src)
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

    def check_target(self, path, stamp):
        from . import retire  # That module imports this one through cleanup.

        storage.refuse_damaged(self.history)
        retire.check_decisions(self.session, [(str(path), stamp)])
        if str(path) in self.pinned or tuple(json.loads(stamp)[:4]) in self.identities:
            raise Stale(
                "This recording is a survivor for an earlier quarantine. Check recovery history."
            )

    def proof(self, path, stamp):
        if path not in self.proofs:
            self.proofs[path] = evidence(self.session, path, stamp, self.budget)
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
                other = self.proof(path, stamp)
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

    def no_survivor(self, original, text):
        found = self.unread_copies(original)
        return Stale(" ".join([text, *([library.damaged_labels(found)] if found else [])]))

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
        raise self.no_survivor(original, NO_SURVIVOR)
