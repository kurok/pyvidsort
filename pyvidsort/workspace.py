"""Drive-scoped browser workflow. Filesystem authority comes only from launch options."""

import copy
import secrets
import shutil
import sqlite3
import threading
from collections import Counter
from contextlib import closing, contextmanager

from . import archive, catalog, cleanup, flush, incomplete, label_file, library, needs, plans
from .commands import Lines, work_dir
from .quarantine import Journal
from .resources import BudgetReached
from .review import Session, Stale
from .scan import describe_unlisted, describe_unmatched


def configure_library(session, args):
    session.place = work_dir(args)
    session.reference_cap = args.cache_mib << 20
    session.workspace_limits = {
        "max_bytes": args.max_bytes,
        "max_seconds": args.max_seconds,
        "duty": args.duty,
    }


class Workspace:
    def __init__(self, index, home, args):
        self.home = home
        self.args = args
        self.volume = args.volume
        self.folder = None
        self.dest = (
            archive.destination(index, home, args.archive_dest) if args.archive_dest else None
        )
        if args.scan_folder:
            folder = args.scan_folder.expanduser()
            if folder.is_symlink():
                raise ValueError("Choose a real scan folder.")
            self.folder = folder.resolve(strict=True)
            if self.folder.parent == self.folder:
                raise ValueError("Choose a video folder or mounted volume.")
            for other in [home] + ([self.dest.directory] if self.dest else []):
                if catalog.inside(other, self.folder) or catalog.inside(self.folder, other):
                    raise ValueError("Keep work, archive and source folders separate.")
            self.identity = catalog.identity(self.folder)
        self.lock = threading.Lock()
        self.readers = 0
        self.busy = self.message = self.error = ""
        self.ranked = False
        self.current = None
        row = index.execute("SELECT * FROM roots WHERE name=?", (self.volume,)).fetchone()
        if row:
            self.current = self.saved(index)
        elif not self.folder:
            raise ValueError("New volume. Supply --scan-folder with the video folder to scan.")
        self.summary = self.counts()

    def saved(self, index):
        session = Session.recovery(index, self.home, self.volume)
        if self.folder and (
            session.directory,
            session.root["device"],
            int(session.root["inode"]),
        ) != (self.folder, *self.identity):
            raise Stale("The catalog points to another drive. Restart the workspace.")
        if session.root["complete"]:
            with library.connect(self.home) as db:
                try:
                    plans.bind_marks(index, session, db)
                except Stale as exc:
                    # Never use a partially rebuilt queue for an edit.
                    if not cleanup.damaged_entries(index, db, self.volume).stops:
                        self.error = str(exc)
                    session.items.clear()
                    session.sources.clear()
                    return session
            # Saved evidence can outlive the private browser link. Never reuse its media URLs.
            tokens = {key: secrets.token_urlsafe(24) for key in session.sources}
            session.sources = {tokens[key]: source for key, source in session.sources.items()}
            for item in session.items.values():
                for card in item["cards"]:
                    card["id"] = tokens[card["id"]]
        return session

    def library_session(self):
        # Library playback has an independent 32-entry cache. Evicting a library
        # preview must never remove a source token from an active review.
        session = copy.copy(self.current)
        session.sources = {}
        session.items = {}
        configure_library(session, self.args)
        session.archive_dest = self.dest
        return session

    @contextmanager
    def using_session(self):
        with self.lock:
            if self.busy or self.current is None:
                raise Stale("Return to the workspace and finish scanning or analyzing first.")
            self.readers += 1
        try:
            yield
        finally:
            with self.lock:
                self.readers -= 1

    def counts(self):
        session = self.current
        choices = Counter()
        damage = cleanup.Damage([], False, set())
        files = size = held = rejected = cuts = quarantined = 0
        free = total = None
        state = "new"
        if not session and self.folder:
            try:
                if (
                    self.folder.resolve(strict=True) == self.folder
                    and catalog.identity(self.folder) == self.identity
                ):
                    usage = shutil.disk_usage(self.folder)
                    free, total = usage.free, usage.total
            except OSError:
                pass
        if session:
            root = session.root
            state = "offline"
            if catalog.online(root):
                state = "online" if root["complete"] else "incomplete"
                usage = shutil.disk_usage(session.directory)
                free, total = usage.free, usage.total
            with closing(catalog.connect(self.home)) as index, library.connect(self.home) as review:
                session.check_generation()
                records = Journal(session).records()
                done = cleanup.carried_out(records)
                damage = cleanup.damaged_entries(index, review, self.volume)
                damaged = {*damage.paths, *damage.labels}
                # Stream metadata only. No video opens, thumbnails or measurements.
                decisions = {
                    row["id"]: (library.saved_choice(row["data"]), row["held"])
                    for row in review.execute(
                        "SELECT id,data,held FROM library WHERE volume=?", (self.volume,)
                    )
                }
                for row in index.execute(
                    "SELECT path,stamp,size,protections FROM clips WHERE root=?", (self.volume,)
                ):
                    files += 1
                    if size is not None:
                        clip_size = row["size"]
                        if type(clip_size) is not int or clip_size < 0:
                            stamp = catalog.saved_stamp(row["stamp"])
                            clip_size = stamp[2] if stamp and stamp[2] >= 0 else None
                        size = None if clip_size is None else size + clip_size
                    uid = library.clip_id(root, row["path"], row["stamp"])
                    choice, hold = decisions.get(uid, ("undecided", False))
                    choices[choice] += 1
                    rejected += choice == "reject" and uid not in done
                    held += bool(
                        hold
                        or row["path"] in damaged
                        or catalog.saved_protections(row["protections"])
                    )
                try:
                    cuts = cleanup.count_cuts(index, review, root, done)
                except Stale:
                    # Unknown is not zero. The cleanup page gives the reason.
                    cuts = None
            quarantined = cleanup.quarantined(records)["files"]
        # Unknown is not zero, and a number without the damaged clips could be too low.
        choices = {
            name: None if name in damage.unknown else choices[name]
            for name in ("keep", "reject", "later", "undecided")
        }
        return {
            **choices,
            "volume": self.volume,
            "state": state,
            "can_scan": bool(self.folder),
            "allow_cleanup": self.args.allow_cleanup,
            "archive": bool(self.dest),
            "files": files,
            "bytes": size,
            "free": free,
            "total": total,
            "held": held,
            "rejected": None if "reject" in damage.unknown else rejected,
            "cuts": cuts,
            "quarantined": quarantined,
            "damaged": cleanup.describe_blocked(self.volume, damage),
            "ranked": self.ranked,
            "segments": len(session.items) if session else 0,
            "rank_needs": needs.ranking(),
        }

    def request(self, server, body=None):
        with self.lock:
            if body is not None:
                if self.busy or self.readers:
                    raise Stale("The workspace is busy. Close active playback or wait and retry.")
                if not isinstance(body, dict):
                    raise ValueError("Expected a job.")
                action = body.get("action")
                if (
                    action == "scan"
                    and set(body) == {"action", "profile"}
                    and body["profile"] in ("inventory", "light", "deep")
                ):
                    if (
                        not self.folder
                        or self.folder.resolve(strict=True) != self.folder
                        or catalog.identity(self.folder) != self.identity
                    ):
                        raise Stale(
                            "No authorized scan folder is connected. Check the original drive."
                        )
                elif body == {"action": "rank"}:
                    if not self.current or not self.current.root["complete"]:
                        raise Stale("Finish scanning first.")
                    self.current.check_volume()
                else:
                    raise ValueError("Unknown workspace job.")
                self.message = self.error = ""
                self.busy = action
                threading.Thread(target=self.work, args=(server, body), daemon=True).start()
            elif not self.busy:
                self.summary = self.counts()
            return {**self.summary, "busy": self.busy, "error": self.error, "message": self.message}

    def work(self, server, body):
        from .cli import parser, run

        scan = body["action"] == "scan"
        try:
            if scan:
                job = parser().parse_args(
                    [
                        "scan",
                        str(self.folder),
                        "--recursive",
                        "--profile",
                        body["profile"],
                        "--volume=" + self.volume,
                    ]
                )
                for name in (
                    "work_dir",
                    "work_dir_given",
                    "max_bytes",
                    "max_seconds",
                    "min_free_mib",
                    "duty",
                    "cache_mib",
                ):
                    setattr(job, name, getattr(self.args, name))
                job.expected_root = (self.folder, *self.identity)
                result = run(job)
                self.message = (
                    f"{'Scanned' if result['complete'] else 'Incomplete scan. Found'} "
                    f"{result['files']} clips. {len(result['errors'])} errors and "
                    f"{len(result['warnings'])} warnings. {result['lrf']['paired']} paired previews."
                )
                unlisted = describe_unlisted(result, work_dir(self.args))
                for line in describe_unmatched(result["unmatched"]) + unlisted:
                    self.message += Lines("", line)
                if any(e["error"] == flush.UNSTORED for e in result["errors"]):
                    self.error = flush.UNSTORED
                if not result["complete"]:
                    self.error = "Scan incomplete. " + incomplete.cause(result["incomplete"])
            else:
                job = copy.copy(self.args)
                job.workspace = False
                job.bound_session = self.current
                job.scan_folder = job.archive_dest = None
                session = run(job)
                session.check_volume()
                if session.root != self.current.root:
                    raise Stale("Drive changed.")
                self.current = session
                self.ranked = True
                count = len(session.items)
                self.message = f"Found {count} {'segment' if count == 1 else 'segments'} to review."
                if not session.summary["complete"]:
                    self.error = session.summary.get(
                        "review_hint", "Partial analysis. Check the scan and source files."
                    )
        except (OSError, ValueError, sqlite3.Error, BudgetReached) as exc:
            self.error = (
                str(exc)
                if isinstance(exc, (needs.Missing, flush.Unstored))
                else "Job stopped. Check the drive, available space, limits and other running jobs."
            )
        finally:
            with self.lock:
                try:
                    if scan:
                        self.current = None
                        self.ranked = False
                        with closing(catalog.connect(self.home)) as index:
                            if index.execute(
                                "SELECT 1 FROM roots WHERE name=?", (self.volume,)
                            ).fetchone():
                                self.current = self.saved(index)
                    server.install_workspace()
                    self.summary = self.counts()
                except (OSError, ValueError, sqlite3.Error) as exc:
                    self.current = None
                    server.install_workspace()
                    self.summary = self.counts()
                    self.error = (
                        str(exc)
                        if isinstance(exc, label_file.Lost)
                        else "Could not reopen this volume. Check its identity and restart the "
                        "workspace" + flush.damaged(exc, self.home) + "."
                    )
                finally:
                    self.busy = ""
