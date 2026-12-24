"""Local decisions tied to the exact observations a reviewer saw."""

import fcntl
import hashlib
import json
import math
import secrets
import sqlite3
from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
from functools import cached_property
from pathlib import Path

from . import catalog, media


class Stale(ValueError):
    """The session no longer describes the files or the current decision."""


class Blocked(Stale):
    """A refusal that lists what blocks the work. JSON reports include the details."""

    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def protection(clip):
    """Say why the catalog keeps a recording out of cleanup. Empty when nothing does."""
    return (
        json.loads(clip["protections"])
        or (["companion"] if json.loads(clip["companions"]) else [])
        or (["recording issue"] if clip["failure"] else [])
    )


def active_marks(db, volume):
    """Latest non-cleared marks, including evidence saved by other queues."""
    rows = db.execute(
        """SELECT m.segment, m.choice, c.evidence FROM marks m
        LEFT JOIN mark_context c ON c.segment=m.segment
        WHERE m.revision=(SELECT MAX(revision) FROM marks WHERE segment=m.segment)
        AND m.choice IS NOT NULL AND (c.volume=? OR c.volume IS NULL)""",
        (volume,),
    )
    for key, choice, raw in rows:
        if raw is None:
            raise Stale("Unmapped older segment decision. Reopen its ranked review before cleanup.")
        yield key, choice, json.loads(raw)


def is_unchanged(path, state):
    try:
        info = path.stat()
    except OSError:
        return False
    return [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns][: len(state)] == state


class CleanupGuards:
    """Check ambiguous roots and saved protections without adding any cuts."""

    def __init__(self, session):
        self.session = session
        self.recordings = {}
        self.folders = {}

    @cached_property
    def other_roots(self):
        root = self.session.root
        path = self.session.home / "catalog.sqlite"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(
                "SELECT name,path,device,inode FROM roots WHERE name<>?", (root["name"],)
            ).fetchall()

    def recordings_of(self, volume):
        if volume not in self.recordings:
            database = self.session.home / "catalog.sqlite"
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
                self.recordings[volume] = [
                    (name, json.loads(stamp)[1:5])
                    for name, stamp in db.execute(
                        "SELECT path,stamp FROM clips WHERE root=?", (volume,)
                    )
                ]
        return self.recordings[volume]

    def edited(self, volume, path, identity):
        """An edit in place keeps the file number and the name. So can a clip on another card."""
        base = catalog.side_key(Path(path).name)
        return any(
            state[0] == identity[1] and catalog.side_key(Path(name).name) == base
            for name, state in self.recordings_of(volume)
        )

    def holds(self, volume, folder, fields=3):
        """Look for an unchanged recording that proves a folder still holds a volume."""
        key = (volume, folder, fields)
        if key not in self.folders:
            self.folders[key] = any(
                is_unchanged(folder / name, state[:fields])
                for name, state in self.recordings_of(volume)
            )
        return self.folders[key]

    def recorded(self, volume, folder, identity):
        state = list(identity[1:4])
        return any(state == saved[:3] for _, saved in self.recordings_of(volume)) or self.holds(
            volume, folder
        )

    def is_connected(self, volume, path, device, inode):
        """Check for a drive in its own place. Then a match by number is a copy of it.

        A copy can take the place of the original and have equal numbers and times. Only the
        change time, the fourth field, is new.
        """
        try:
            found = catalog.identity(path)
        except OSError:
            return False
        return found == (device, int(inode)) and self.holds(volume, path, 4)

    @cached_property
    def intervals(self):
        # Scope the index to a single locked preview. Undo never needs this index.
        root = self.session.root
        holds = defaultdict(list)
        with closing(
            sqlite3.connect(self.session.store.path.as_uri() + "?mode=ro", uri=True)
        ) as db:
            for _, choice, data in active_marks(db, root["name"]):
                if any(data["root"][k] != root[k] for k in ("name", "device", "inode")):
                    continue
                for i, card in enumerate(data["item"]["cards"]):
                    if i == 0 and choice != "keep":
                        continue
                    source = data["sources"][card["id"]]
                    # Moving to quarantine and Undo can change ctime. Use the same
                    # stable fields as recovery. This match can only block an action.
                    identity = (source["path"], *json.loads(source["stamp"])[:4])
                    holds[identity].append(("reference" if i else "Keep", *card["interval"]))
        return holds

    def check(self, path, identity, cuts, *, purge=False):
        """Whole removals have no retained interval. A Keep also vetoes original purge."""
        target = self.session.directory / path
        # Check the live folder and the saved identity. A replaced folder keeps its path, and
        # a renamed one keeps its identity. The next drive can reuse a device and folder
        # number, and a returned drive can get a new device number. Then only a recording
        # shows that it is the same folder.
        chain = catalog.folder_chain(target) if self.other_roots else {}
        for name, other, device, inode in self.other_roots:
            other = Path(other)
            live = catalog.inside(target, other, chain)
            # A returned drive can also be mounted at another path. Find the folder by number.
            folder = chain.get((self.session.root["device"], int(inode)))
            if device == self.session.root["device"]:
                blocked = (
                    live
                    or inode == self.session.root["inode"]
                    or folder is not None
                    and (self.edited(name, path, identity) or self.recorded(name, folder, identity))
                )
            else:
                blocked = (live and self.recorded(name, other, identity)) or (
                    folder is not None
                    and self.recorded(name, folder, identity)
                    and not self.is_connected(name, other, device, inode)
                )
            if blocked:
                raise Stale("Recording belongs to ambiguous volume roots. Check the named folders.")
        for role, start, end in self.intervals.get((str(path), *identity[:4]), ()):
            if (
                not cuts
                or (purge and role == "Keep")
                or any(a < end and b > start for a, b in cuts)
            ):
                raise Stale(f"A saved {role} range protects this recording. Review its marks.")


class Decisions:
    def __init__(self, home):
        self.path = home / "review.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS marks (
                segment TEXT NOT NULL, revision INTEGER NOT NULL, choice TEXT,
                start REAL, end REAL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(segment, revision)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS mark_context (
                segment TEXT PRIMARY KEY, volume TEXT NOT NULL, evidence TEXT NOT NULL
            ) WITHOUT ROWID""")

    @staticmethod
    def latest(db, key):
        row = db.execute(
            "SELECT revision,choice,start,end FROM marks WHERE segment=? ORDER BY revision DESC LIMIT 1",
            (key,),
        ).fetchone()
        revision, choice, start, end = row or (0, None, None, None)
        return {
            "revision": revision,
            "choice": choice,
            "trim": [start, end] if choice == "trim" else None,
        }

    def read(self, keys):
        with closing(sqlite3.connect(self.path)) as db:
            return {key: self.latest(db, key) for key in keys}

    def save(self, key, revision, choice, trim, context=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.latest(db, key)["revision"] != revision:
                raise Stale("This decision changed in another tab. Reload to review it.")
            db.execute(
                "INSERT INTO marks(segment,revision,choice,start,end) VALUES(?,?,?,?,?)",
                (key, revision + 1, choice, *(trim or (None, None))),
            )
            if context:
                db.execute(
                    "INSERT OR REPLACE INTO mark_context VALUES(?,?,?)",
                    (key, context["root"]["name"], json.dumps(context)),
                )
            return self.latest(db, key)


class Session:
    """Freeze the ranked queue. Browser inputs can select only known IDs."""

    def __init__(self, db, home, result):
        self.home = home
        root = db.execute("SELECT * FROM roots WHERE name=?", (result["volume"],)).fetchone()
        if not root:
            raise Stale("Unknown volume. Check the name and work directory.")
        self.root = dict(root)
        self.directory = Path(self.root["path"])
        self.store = Decisions(home)
        self.sources = {}
        self.items = {}
        self.summary = {
            k: result[k]
            for k in ("volume", "analyzed", "potential_bytes", "version_bytes", "complete")
        }
        self.summary.update(
            skipped=len(result["skipped"]),
            excluded=len(result["excluded"]),
            errors=len(result["errors"]),
            warnings=len(result["warnings"]),
        )
        if any(
            error.get("error") == "Audio review requires one mono or stereo track"
            for error in result["errors"]
            if isinstance(error, dict)
        ):
            self.summary["review_hint"] = (
                "Automatic audio review needs one mono or stereo track. "
                "Use Inspect recording in the library to listen to other soundtracks."
            )
        elif media.NOT_PROBED in result["warnings"]:
            self.summary["review_hint"] = "Use a light scan to collect missing clip durations."
        elif media.REMUX in result["warnings"]:
            self.summary["review_hint"] = media.REMUX + "."
        for row in result["queue"]:
            sides = [row]
            if "reference" in row:
                sides.append(row["reference"])
            identity = [self.root[k] for k in ("name", "device", "inode")]
            identity.append(row["kind"])
            cards = []
            for item in sides:
                clip = db.execute(
                    "SELECT * FROM clips WHERE root=? AND path=?", (result["volume"], item["path"])
                ).fetchone()
                if not clip or clip["failure"] or (item is row and json.loads(clip["protections"])):
                    raise Stale("Queue changed. Rebuild the ranking.")
                meta = json.loads(clip["metadata"])
                video = next(s for s in meta["streams"] if s["codec_type"] == "video")
                proxy = json.loads(clip["lrf"]) if item["source"] == "lrf" else None
                tracks = [s for s in meta["streams"] if s["codec_type"] == "audio"]
                token = secrets.token_urlsafe(24)
                start, end = item["interval"]
                identity.append([clip["path"], clip["stamp"], start, end])
                self.sources[token] = {
                    "path": clip["path"],
                    "stamp": clip["stamp"],
                    "lrf": proxy,
                    "companion": json.loads(clip["lrf"]) if clip["lrf"] else None,
                    "interval": item["interval"],
                    "duration": float(meta["duration"]),
                    "audio_tracks": len(tracks),
                }
                cards.append(
                    {
                        "id": token,
                        "path": item["path"],
                        "interval": item["interval"],
                        "preview": bool(proxy),
                        "size": clip["size"],
                        "duration": float(meta["duration"]),
                        "width": video.get("width"),
                        "height": video.get("height"),
                        "codec": video.get("codec_name"),
                        "fps": video.get("avg_frame_rate"),
                        "tracks": tracks,
                        "audio": bool(tracks),
                        "protected": item.get("protected", False),
                    }
                )
            key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            fields = (
                "rank",
                "kind",
                "score",
                "action",
                "reasons",
                "components",
                "audio_regions",
                "audio_seconds",
                "quiet_ranges",
                "visual_bytes",
                "version_bytes",
                "potential_bytes",
                "agreement",
            )
            self.items[key] = {
                **{k: row[k] for k in fields if k in row},
                "cards": cards,
                "key": key,
            }

        # Bind legacy decisions only when we can reconstruct their exact evidence key.
        if self.items:
            with closing(sqlite3.connect(self.store.path)) as review, review:
                pending = review.execute("""SELECT DISTINCT segment FROM marks
                    WHERE segment NOT IN (SELECT segment FROM mark_context)""")
                for (key,) in pending.fetchall():
                    if key in self.items:
                        review.execute(
                            "INSERT OR IGNORE INTO mark_context VALUES(?,?,?)",
                            (key, self.root["name"], json.dumps(self.context(key))),
                        )

    def context(self, key):
        item = self.items[key]
        return {
            "root": {k: self.root[k] for k in ("name", "path", "device", "inode")},
            "item": item,
            "sources": {c["id"]: self.sources[c["id"]] for c in item["cards"]},
        }

    @classmethod
    def recovery(cls, db, home, volume):
        return cls(
            db,
            home,
            {
                "volume": volume,
                "analyzed": 0,
                "potential_bytes": 0,
                "version_bytes": 0,
                "complete": True,
                "skipped": [],
                "excluded": [],
                "errors": [],
                "warnings": [],
                "queue": [],
            },
        )

    def check_volume(self):
        if not catalog.online(self.root):
            if catalog.renumbered(self.root):
                raise Stale(
                    "The device number at this path changed. If it is the same drive, recover "
                    "pending quarantines with restore --at-root and this path, then use scan "
                    "--confirm-root. An interrupted purge that cannot be restored needs the old "
                    "device number. Otherwise reconnect the right drive."
                )
            raise Stale("Drive offline or replaced. Reconnect and restart review.")
        self.check_generation()

    @property
    def saved_root(self):
        """The mapping in the catalog. Recovery can use other live numbers."""
        return self.root

    def live(self, identity):
        """Translate a recorded file identity to the connected drive."""
        return identity

    def check_generation(self):
        saved = self.saved_root
        with closing(
            sqlite3.connect((self.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as db:
            row = db.execute(
                "SELECT generation,complete,device,inode,path FROM roots WHERE name=?",
                (saved["name"],),
            ).fetchone()
        if row != tuple(saved[k] for k in ("generation", "complete", "device", "inode", "path")):
            raise Stale("The catalog was rescanned. Restart review.")

    def check_target(self, token):
        """Read the current protection state rather than trusting the displayed row."""
        source = self.sources[token]
        with closing(
            sqlite3.connect((self.home / "catalog.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT generation,stamp,protections,companions,failure FROM clips WHERE root=? AND path=?",
                (self.root["name"], source["path"]),
            ).fetchone()
        name = repr(source["path"])
        if (
            not row
            or row["generation"] != self.root["generation"]
            or row["stamp"] != source["stamp"]
        ):
            raise Stale(f"{name} changed since its review. Rescan, then review it again.")
        reasons = protection(row)
        if reasons:
            raise Stale(
                f"{name} is protected ({', '.join(reasons)}). Change its decision before cleanup. "
                "A rescan helps only after the cause is gone."
            )

    @contextmanager
    def opened(self, token, preview=False):
        source = self.sources[token]
        self.check_volume()
        with media.open_checked(self.directory, source["path"], source["stamp"]) as original:
            if preview:
                proxy = source["lrf"]
                if not proxy:
                    raise KeyError(token)
                with media.open_checked(self.directory, proxy["path"], proxy["stamp"]) as f:
                    yield f
            else:
                yield original

    def snapshot(self):
        self.check_volume()
        states = self.store.read(self.items)
        return {
            **self.summary,
            "items": [dict(item, decision=states[key]) for key, item in self.items.items()],
        }

    def mark(self, body):
        if not isinstance(body, dict) or set(body) != {"key", "revision", "choice", "trim"}:
            raise ValueError("Malformed decision")
        key, revision, choice, trim = (body[k] for k in ("key", "revision", "choice", "trim"))
        if not isinstance(key, str) or key not in self.items:
            raise ValueError("Unknown segment")
        cards = self.items[key]["cards"]
        if (
            type(revision) is not int
            or revision < 0
            or choice not in (None, "keep", "trim", "delete")
        ):
            raise ValueError("Invalid decision")
        if choice == "trim":
            if (
                not isinstance(trim, list)
                or len(trim) != 2
                or not all(
                    type(t) in (float, int) and abs(t) < 1e10 and math.isfinite(t) for t in trim
                )
            ):
                raise ValueError("Invalid trim times")
            a, b = cards[0]["interval"]
            if not a <= trim[0] < trim[1] <= b:
                raise ValueError("Trim times must lie within this segment")
        elif trim is not None:
            raise ValueError("Unexpected trim times")
        with (self.home / "worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Stale("Catalog busy. Retry after the current job.") from exc
            with ExitStack() as stack:
                for card in cards:
                    stack.enter_context(self.opened(card["id"], card["preview"]))
            return self.store.save(key, revision, choice, trim, self.context(key))
