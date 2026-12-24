"""Private creator metadata and whole-clip choices. Media writes are outside this module."""

import copy
import datetime
import hashlib
import json
import math
import secrets
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

from . import catalog, media
from .resources import Budget
from .review import Stale, damaged_entry

CHOICES = ("undecided", "keep", "protected", "later", "reject")
# The origin of a change with "decide". It sets the choice, also if it stays undecided.
DECISION = "decision"
# A report names this many replaced choices. The counts cover all of them.
LISTED = 20
FIELDS = ("project", "client", "location", "camera", "subject", "shot_type", "notes", "reason")
EMPTY = {
    "choice": "undecided",
    "keywords": [],
    "ranges": [],
    "range_hold": False,
    "rating": 0,
    "favorite": False,
    "project_hold": False,
    "remind": "",
    **dict.fromkeys(FIELDS, ""),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS library (
  id TEXT PRIMARY KEY, volume TEXT NOT NULL, path TEXT NOT NULL, revision INTEGER NOT NULL,
  held INTEGER NOT NULL, data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS held_paths ON library(volume,path,held);
CREATE TABLE IF NOT EXISTS changes (
  id TEXT NOT NULL, revision INTEGER NOT NULL, batch TEXT NOT NULL,
  before_data TEXT NOT NULL, data TEXT NOT NULL, origin TEXT NOT NULL,
  created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(id,revision)
);
CREATE INDEX IF NOT EXISTS library_batch ON changes(batch);
CREATE TABLE IF NOT EXISTS labels (
  label TEXT NOT NULL, id TEXT NOT NULL, PRIMARY KEY(label, id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS label_clip ON labels(id);
CREATE TABLE IF NOT EXISTS collections (name TEXT PRIMARY KEY, filters TEXT NOT NULL);
"""


@contextmanager
def connect(home):
    with closing(sqlite3.connect(home / "review.sqlite")) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        yield db


def key(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def text(value, limit=250):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"Expected a single line up to {limit} characters.")
    return unicodedata.normalize("NFC", value.strip())


def keyword(value):
    if isinstance(value, str) and len(value) > 100:
        # The page shows the text of this error class only.
        raise Stale(f"A keyword can have up to 100 characters, not {len(value)}.")
    return text(value, 100)


def keywords(values):
    if not isinstance(values, list) or len(values) > 256:
        raise ValueError("Use up to 256 keywords.")
    unique = {}
    for raw in values:
        word = keyword(raw)
        if not word:
            raise ValueError("Empty keyword.")
        unique.setdefault(key(word), word)
    return list(unique.values())


def typed(value):
    """Check one keyword that a person adds. A comma would hide a second keyword in it.

    Saved and imported keywords can contain a comma. They do not pass through here.
    """
    word = keywords([value])[0]
    if "," in key(word):
        # The page shows the text of this error class only.
        raise Stale("Enter one keyword without commas.")
    return word


def keyword_origins(db, item):
    """Recover whole-clip keyword sources on demand, including across undo."""
    words = item["data"]["keywords"]
    if not words:
        return []
    sources = {
        "manual": "manual",
        "browser": "manual",
        "xmp": "xmp",
        "embedded": "embedded",
        "tags import": "imported",
        "confirmed suggestion": "confirmed suggestion",
        "earlier version": "earlier version",
    }
    unknown = ("unknown", None)
    current, previous = {}, {}
    last = 0
    for change in db.execute(
        "SELECT revision,origin,data FROM changes WHERE id=? AND revision<=? ORDER BY revision",
        (item["id"], item["revision"]),
    ):
        number = change["revision"]
        if number != last + 1:
            # Missing edits could have introduced or restored any existing label.
            current, previous = {}, {}
            added = unknown
        else:
            source = sources.get(change["origin"])
            added = (source, number) if source else unknown
        # Undo is valid only against the immediately preceding revision.
        base = previous if change["origin"] == "undo" else current
        keys = map(key, json.loads(change["data"])["keywords"])
        previous, current = current, {k: base.get(k, added) for k in keys}
        last = number
    if last != item["revision"]:
        current = {}
    result = []
    for word in words:
        origin, revision = current.get(key(word), unknown)
        result.append({"keyword": word, "origin": origin, "revision": revision})
    return result


def held(data):
    return bool(
        data["choice"] in ("keep", "protected", "later")
        or data["favorite"]
        or data["project_hold"]
        or data["range_hold"]
    )


def held_rows(db, volume):
    """Return the path and clip ID of every hold, with the scanned folder and stamp if saved.

    Before the first decision there is no table. An earlier pyvidsort saved only the ID.
    """
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "library" not in tables:
        return []
    saved = (
        "versions" if "versions" in tables else "(SELECT NULL AS id,NULL AS folder,NULL AS stamp)"
    )
    sql = f"""SELECT l.path, l.id, v.folder, v.stamp FROM library l LEFT JOIN {saved} v ON v.id=l.id
        WHERE l.volume=? AND l.held=1"""
    return db.execute(sql, (volume,)).fetchall()


def held_paths(home, volume, target=None):
    """Keep paths protected even when an older file version has been replaced.

    With a target, return the held paths that lead to the same file as this one.
    """
    store = home / "review.sqlite"
    if not store.exists():
        return set()
    with closing(sqlite3.connect(store.as_uri() + "?mode=ro", uri=True)) as db:
        paths = {path for path, *_ in held_rows(db, volume)}
    if target is None:
        return paths
    # A drive reformatted since the decision can return accents in another form. A drive that
    # ignores case finds the file under both names.
    key = catalog.side_key(str(target))
    paths = {path for path in paths if catalog.side_key(path) == key}
    folder = volume_folder(home, volume) if paths else None
    if folder is None:
        return paths
    return {path for path in paths if catalog.same_place(folder, str(target), path)}


def volume_folder(home, volume):
    """Return the folder of a volume, or None if the catalog cannot tell."""
    try:
        uri = (home / "catalog.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute("SELECT path FROM roots WHERE name=?", (volume,)).fetchone()
    except sqlite3.Error:
        return None
    return Path(row[0]) if row else None


def labeled(home, root, rows):
    """Return the paths of the given catalog rows whose clip has labels, ranges or a choice."""
    store = home / "review.sqlite"
    if not rows or not store.exists():
        return set()
    # connect() would add the library tables, and mode=ro can fail after an interrupted edit.
    with closing(sqlite3.connect(store.as_uri() + "?mode=rw", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library'"
        ).fetchone():
            return set()
        saved = {
            clip: path
            for clip, path, data in db.execute(
                "SELECT id,path,data FROM library WHERE volume=?", (root["name"],)
            )
            if {**EMPTY, **json.loads(data)} != EMPTY
        }
    paths = set(saved.values())
    return {
        path
        for path, stamp in rows
        # A damaged stamp does not lead to the labels. Then all labels of the path count.
        if clip_id(root, path, stamp) in saved
        or (path in paths and catalog.saved_stamp(stamp) is None)
    }


def check_hold(home, volume, path):
    held = held_paths(home, volume, path)
    if held:
        from .holds import blockers

        raise Stale(
            "A creator decision, favorite, project hold or saved range protects this path."
            + blockers(home, volume, *held)
        )


def clip_id(root, path, stamp):
    fields = [root[k] for k in ("name", "path", "device", "inode")]
    # A damaged stamp can have a type that JSON does not know.
    text = json.dumps([*fields, path, stamp], default=repr)
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def clip_info(row, root, online, uid):
    protections, metadata = catalog.saved_clip(row)
    video = next((s for s in metadata.get("streams", []) if s["codec_type"] == "video"), {})
    duration = float(metadata.get("duration") or 0)
    return {
        "id": uid,
        "volume": root["name"],
        "path": row["path"],
        "bytes": row["size"],
        "stamp": row["stamp"],
        "duration": duration if math.isfinite(duration) and duration > 0 else None,
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": video.get("avg_frame_rate"),
        "created": metadata.get("created"),
        "creation_source": metadata.get("creation_source"),
        "protections": protections,
        "online": bool(online),
        "complete": bool(
            root["complete"]
            and root["generation"] == row["generation"]
            # Only a scan can repair the entry.
            and catalog.DAMAGED not in protections
        ),
        "revision": 0,
        "data": copy.deepcopy(EMPTY),
    }


def tagset(data):
    return {key(tag) for entry in [data, *data["ranges"]] for tag in entry["keywords"]}


def selection_query(item, query):
    d = item["data"]
    for field in ("project", "camera", "choice", "client", "subject", "location", "shot_type"):
        if query.get(field) and key(query[field]) != key(d[field]):
            return False
    for field, column in (
        ("rating_min", "rating"),
        ("min_duration", "duration"),
        ("min_width", "width"),
        ("min_height", "height"),
    ):
        if query.get(field) is not None and (d.get(column, item.get(column)) or 0) < query[field]:
            return False
    if query.get("favorite") and not d["favorite"]:
        return False
    if query.get("max_duration") is not None and (
        not item["duration"] or item["duration"] > query["max_duration"]
    ):
        return False
    if query.get("offline_only") and item["online"]:
        return False
    if query.get("due") and (not d["remind"] or d["remind"] > datetime.date.today().isoformat()):
        return False
    date = (item["created"] or "")[:10]
    if (
        query.get("since")
        and date < query["since"]
        or query.get("until")
        and (not date or date > query["until"])
    ):
        return False
    if query.get("search"):
        words = [item["path"], *d["keywords"], *(d[f] for f in FIELDS)]
        for saved in d["ranges"]:
            words.extend([saved["name"], saved["notes"], *saved["keywords"]])
        if key(query["search"]) not in key(" ".join(words)):
            return False
    return True


def playback_target(ranges, query):
    """Return the offset and, only for a text or keyword hit, the select index."""
    if not ranges:
        return 0, None
    tags = {key(tag) for tag in query.get("tag", [])}
    search = key(query.get("search") or "")
    candidates = []
    for index, saved in enumerate(ranges):
        words = [saved["name"], saved["notes"], *saved["keywords"]]
        text_match = bool(search and search in key(" ".join(words)))
        hits = len(tags.intersection(map(key, saved["keywords"])))
        if tags and not (hits or text_match):
            continue
        if query.get("any_tag"):
            hits = min(1, hits)
        candidates.append((not text_match, -hits, saved["start"], index))
    if not candidates:
        return 0, None
    no_text, neg_hits, start, index = min(candidates)
    return start, None if no_text and neg_hits == 0 else index


MISSED = (
    "This search can miss them, or show them without their labels, choices and holds. "
    "Those are still saved."
)
LEFT_OUT = (
    "This command leaves out such a clip, also if it belongs to the selection. "
    "Its labels, choices and holds are still saved."
)


def describe_damaged(clips, result=MISSED):
    """Name clips with a damaged entry from records(). Empty when there are none."""
    if not clips:
        return []
    count = "1 clip has" if len(clips) == 1 else f"{len(clips)} clips have"
    names = ", ".join(repr(path) for _, path in clips[:5])
    more = f" and {len(clips) - 5} more" if len(clips) > 5 else ""
    volumes = ", ".join(map(repr, sorted({volume for volume, _ in clips})))
    repeat = ", then repeat this command" if result == LEFT_OUT else ""
    return [
        f"{count} a damaged catalog entry: {names}{more}. {result} Scan {volumes} again{repeat}."
    ]


def records(catalog_db, db, filters=None, ids=None, *, include_match=False, damaged=None):
    """Check each root once. Text queries never open a recording.

    Add the volume and path of clips with a damaged catalog entry to the given list.
    """
    q = filters or {}
    for date in ("since", "until"):
        if q.get(date):
            datetime.date.fromisoformat(q[date])
    roots = {r["name"]: dict(r) for r in catalog_db.execute("SELECT * FROM roots")}
    if q.get("volume") and q["volume"] not in roots:
        raise ValueError("Unknown volume.")
    include = set(ids) if ids is not None else None
    for field in ("tag", "exclude_tag"):
        sets = [
            {r[0] for r in db.execute("SELECT id FROM labels WHERE label=?", (key(s),))}
            for s in q.get(field, [])
        ]
        if field == "exclude_tag":
            exclude = set().union(*sets)
        elif sets:
            matches = set.union(*sets) if q.get("any_tag") else set.intersection(*sets)
            include = matches if include is None else include & matches
    result = []
    for volume, root in roots.items():
        if q.get("volume") and q["volume"] != volume:
            continue
        # During an incomplete scan, even a reachable mount may contain stale entries.
        online = bool(root["complete"]) and catalog.online(root)
        if not online and not (q.get("include_offline") or q.get("offline_only")):
            continue
        state = {r["id"]: r for r in db.execute("SELECT * FROM library WHERE volume=?", (volume,))}
        if q.get("tag"):
            candidates = sorted({r["path"] for uid, r in state.items() if uid in include})
            rows = (
                catalog_db.execute(
                    "SELECT * FROM clips WHERE root=? AND path=?", (volume, p)
                ).fetchone()
                for p in candidates
            )
        else:
            rows = catalog_db.execute("SELECT * FROM clips WHERE root=? ORDER BY path", (volume,))
        wanted = q.get("path") and catalog.resolve_paths(catalog_db, volume, [q["path"]])[0]
        for row in rows:
            if row is None:
                continue
            if wanted and wanted != row["path"]:
                continue
            uid = clip_id(root, row["path"], row["stamp"])
            if (include is not None and uid not in include) or uid in exclude:
                if damaged is not None and catalog.saved_stamp(row["stamp"]) is None:
                    damaged.append((volume, row["path"]))
                continue
            item = clip_info(row, root, online, uid)
            if damaged is not None and catalog.DAMAGED in item["protections"]:
                damaged.append((volume, row["path"]))
            if uid in state:
                item["revision"] = state[uid]["revision"]
                item["data"] = json.loads(state[uid]["data"])
            if selection_query(item, q):
                item["seek"], matched = playback_target(item["data"]["ranges"], q)
                if include_match and matched is not None:
                    item["matched_range"] = matched
                result.append(item)
    return result


def selection(catalog_db, db, filters, ids=None):
    """Return the records that a command saves or copies, and the warnings that name the others.

    The labels of a clip with a damaged entry are unknown, so the result would lack them. Refuse
    it if it was named, and refuse an empty result.
    """
    damaged = []
    items = records(catalog_db, db, filters, ids, damaged=damaged if ids is None else None)
    unread = [i for i in items if catalog.DAMAGED in i["protections"]]
    if unread and ids is not None:
        raise Stale(damaged_entry([i["path"] for i in unread]))
    items = [i for i in items if catalog.DAMAGED not in i["protections"]]
    warnings = describe_damaged(damaged, LEFT_OUT)
    if warnings and not items:
        raise Stale("Nothing else matched the selection. " + warnings[0])
    return items, warnings


def checked(catalog_db, item):
    root = catalog_db.execute("SELECT * FROM roots WHERE name=?", (item["volume"],)).fetchone()
    if not item["complete"] or not root or not root["complete"] or not catalog.online(root):
        raise Stale("Reconnect the same volume and finish a scan first.")
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]):
        pass
    return root


def validate(d, duration):
    if not isinstance(d, dict) or set(d) != set(EMPTY) or d["choice"] not in CHOICES:
        raise ValueError("Unknown clip state.")
    for field in FIELDS:
        d[field] = text(d[field], 2000 if field in ("notes", "reason") else 250)
    if type(d["rating"]) is not int or not 0 <= d["rating"] <= 5:
        raise ValueError("Rating must be 0–5.")
    if any(type(d[k]) is not bool for k in ("favorite", "project_hold", "range_hold")):
        raise ValueError("Expected a boolean.")
    if d["remind"]:
        datetime.date.fromisoformat(text(d["remind"], 10))
    d["keywords"] = keywords(d["keywords"])
    if not isinstance(d["ranges"], list) or len(d["ranges"]) > 500:
        raise ValueError("Use up to 500 selects per clip.")
    for s in d["ranges"]:
        if not isinstance(s, dict) or set(s) != {
            "start",
            "end",
            "name",
            "keywords",
            "notes",
            "origin",
        }:
            raise ValueError("Invalid select.")
        if not duration:
            raise ValueError("This recording has no duration. " + media.DURATION_HELP)
        if (
            not all(type(s[f]) in (int, float) and math.isfinite(s[f]) for f in ("start", "end"))
            or not 0 <= s["start"] < s["end"] <= duration
        ):
            raise ValueError(f"The range must end after it starts and fit within {duration} s.")
        s["name"] = text(s["name"])
        s["keywords"] = keywords(s["keywords"])
        s["notes"] = text(s["notes"], 2000)
        s["origin"] = text(s["origin"])
    if d["choice"] == "reject" and held(d):
        raise ValueError("Release the favorite, project hold or saved ranges before rejecting.")


def edit(
    item,
    fields,
    tags=(),
    start=None,
    end=None,
    name="",
    rename=None,
    release=False,
    origin="manual",
):
    if set(fields) - set(EMPTY) or {"ranges", "keywords", "range_hold"}.intersection(fields):
        raise ValueError("Unknown field.")
    tags = [typed(tag) for tag in tags]
    d = copy.deepcopy(item["data"])
    if release:
        d["range_hold"] = False
    if start is not None or end is not None:
        d["range_hold"] = True
        d["ranges"].append(
            {
                "start": start,
                "end": end,
                "name": name,
                "keywords": tags,
                "notes": fields.get("notes", ""),
                "origin": origin,
            }
        )
        fields = {k: v for k, v in fields.items() if k != "notes"}
    else:
        d["keywords"].extend(tags)
    if rename:
        old, new = rename[0], typed(rename[1])
        for target in [d, *d["ranges"]]:
            target["keywords"] = [new if key(t) == key(old) else t for t in target["keywords"]]
    d.update(fields)
    validate(d, item["duration"])
    return d


def correct(item, old, new=None):
    """Replace or remove one whole-clip keyword. Leave every other label in place."""
    d = copy.deepcopy(item["data"])
    target = key(old)
    if target not in map(key, d["keywords"]):
        raise Stale("This keyword is no longer on the clip. Refresh the library.")
    if new is None:
        d["keywords"] = [word for word in d["keywords"] if key(word) != target]
    else:
        if key(new) == target:
            raise ValueError("Enter a different keyword.")
        new = typed(new)
        d["keywords"] = [new if key(word) == target else word for word in d["keywords"]]
    validate(d, item["duration"])
    return d


def guard_rejections(catalog_db, home, db, changes, acknowledge):
    """Require one independently checked, non-rejected survivor of each exact group."""
    from .duplicates import Clip, identical

    pending = {i["id"]: d for i, d in changes}
    for item, d in changes:
        if d["choice"] != "reject" or item["data"]["choice"] == "reject":
            continue
        check_hold(home, item["volume"], item["path"])
        if item["protections"] or held(item["data"]):
            raise Stale("A protected or retained recording cannot be rejected.")
        root = checked(catalog_db, item)
        directory = Path(root["path"])
        source = Clip(directory, item["path"], item["stamp"], item["bytes"])
        matched = False
        damaged = []
        for row in catalog_db.execute(
            "SELECT * FROM clips WHERE root=? AND generation=? AND size=? AND path!=?",
            (item["volume"], root["generation"], item["bytes"], item["path"]),
        ):
            reasons = catalog.saved_protections(row["protections"])
            if "hard link" in reasons:
                continue
            peer = Clip(directory, row["path"], row["stamp"], row["size"])
            if not identical(source, peer, Budget(home)):
                continue
            # A second path of the same file is no copy.
            if json.loads(row["stamp"])[:2] == json.loads(item["stamp"])[:2]:
                continue
            if catalog.DAMAGED in reasons:
                damaged.append(row["path"])
                continue
            matched = True
            uid = clip_id(root, row["path"], row["stamp"])
            prior = db.execute("SELECT data FROM library WHERE id=?", (uid,)).fetchone()
            current = pending.get(uid) or (json.loads(prior[0]) if prior else EMPTY)
            if current["choice"] != "reject":
                break
        else:
            if damaged:
                # One of these can be a copy that is rejected too.
                raise Stale("Keep an exact survivor. " + damaged_entry(damaged))
            if matched or not acknowledge:
                raise Stale(
                    "Keep an exact survivor. A unique rejection needs explicit acknowledgment."
                )


def write(db, uid, volume, path, revision, before, data, batch, origin):
    """Add one revision of a clip version. The caller owns the transaction."""
    saved = json.dumps(data, ensure_ascii=False)
    db.execute(
        "INSERT INTO changes(id,revision,batch,before_data,data,origin) VALUES(?,?,?,?,?,?)",
        (uid, revision, batch, json.dumps(before), saved, origin),
    )
    db.execute(
        "INSERT OR REPLACE INTO library VALUES(?,?,?,?,?,?)",
        (uid, volume, path, revision, int(held(data)), saved),
    )
    db.execute("DELETE FROM labels WHERE id=?", (uid,))
    db.executemany("INSERT INTO labels VALUES(?,?)", [(tag, uid) for tag in tagset(data)])


def outcome(changes, batch):
    """Report a change, and by name each choice that it replaces. Without a batch it is a preview."""
    replaced = [
        {"id": i["id"], "path": i["path"], "from": i["data"]["choice"], "to": d["choice"]}
        for i, d in changes
        if i["data"]["choice"] not in ("undecided", d["choice"])
    ]
    # Shorten the list from the end, so name first what blocks cleanup.
    order = ("protected", "keep", "later", "reject")
    replaced.sort(key=lambda clip: order.index(clip["from"]))
    return {
        "files": len(changes),
        "batch": batch,
        "applied": batch is not None,
        "items": [
            {
                "id": i["id"],
                "volume": i["volume"],
                "path": i["path"],
                "revision": i["revision"] + int(batch is not None),
                "earlier_choice": i["data"]["choice"],
                "data": d,
            }
            for i, d in changes
        ],
        "replaced_choices": dict(Counter(clip["from"] for clip in replaced)),
        "replaced": replaced[:LISTED],
    }


def save(catalog_db, home, db, changes, origin, *, apply=True, acknowledge=False, on_commit=None):
    from .versions import remember

    if not changes or len(changes) != len({i["id"] for i, _ in changes}):
        raise ValueError("Select distinct matching clip IDs.")
    for item, d in changes:
        checked(catalog_db, item)
        validate(d, item["duration"])
        row = db.execute("SELECT revision FROM library WHERE id=?", (item["id"],)).fetchone()
        if item["revision"] != (row[0] if row else 0):
            raise Stale("Metadata changed. Refresh before editing.")
    guard_rejections(catalog_db, home, db, changes, acknowledge)
    batch = secrets.token_hex(12)
    result = outcome(changes, batch if apply else None)
    if apply:
        with db:
            for item, d in changes:
                root = checked(catalog_db, item)
                remember(db, root, item["path"], item["stamp"])
                if d["choice"] != "undecided" or origin == DECISION:
                    # The user decided again after a Reject that did not move.
                    db.execute("UPDATE versions SET rejected=0 WHERE id=?", (item["id"],))
                clip = (item["id"], item["volume"], item["path"], item["revision"] + 1)
                write(db, *clip, item["data"], d, batch, origin)
            if on_commit:
                on_commit(db, batch)
    return result


def undo(catalog_db, home, db, batch, apply, *, restore=None):
    from .holds import RELEASED, hold_again

    rows = {r["id"]: r for r in db.execute("SELECT * FROM changes WHERE batch=?", (batch,))}
    if any(r["origin"] == RELEASED for r in rows.values()):
        # A release has one clip version, and that need not be in the list.
        return hold_again(db, *rows.values(), apply=apply)
    items = records(catalog_db, db, ids=rows)
    if (
        not rows
        or len(rows) != len(items)
        or any(i["revision"] != rows[i["id"]]["revision"] for i in items)
    ):
        raise Stale("Unknown, offline, replaced or superseded batch.")

    def reset(review, _):
        if review.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='suggestions'"
        ).fetchone():
            review.execute(
                "UPDATE suggestions SET state='pending',resolved=NULL,batch=NULL WHERE batch=?",
                (batch,),
            )
        if restore:
            restore(review)

    return save(
        catalog_db,
        home,
        db,
        [(i, json.loads(rows[i["id"]]["before_data"])) for i in items],
        "undo",
        apply=apply,
        on_commit=reset,
    )
