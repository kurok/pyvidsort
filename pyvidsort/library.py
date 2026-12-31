"""Private creator metadata and whole-clip choices. Media writes are outside this module."""

import copy
import datetime
import hashlib
import heapq
import json
import math
import re
import secrets
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing, contextmanager, nullcontext
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

from . import catalog, failures, flush, label_file, media
from .commands import Lines, command, placeholder
from .mounts import Drives
from .resources import Budget, BudgetReached
from .review import RECONNECT, Blocked, Stale, damaged_entry, need, no_answer, still_waiting

CHOICES = ("undecided", "keep", "protected", "later", "reject")
RANGE_KEYWORD_STATUSES = ("present", "missing")
# The origin of a change with "decide". It sets the choice, also if it stays undecided.
DECISION = "decision"
# The origin of a choice for a whole clip on the review page.
BROWSER = "browser-clip"
# The origin of an undo of a batch that is not the last change of the clip. All later changes are
# undone too, or they made no difference. An "undo" takes back the change just before it.
UNDO_EARLIER = "undo of an earlier batch"
# Parts of a refused undo.
BY_HAND = "Change the labels by hand instead, with tag, decide or the browser library."
AGAIN = "An undo would reject {} again"
HELD = ", but a hold protects it."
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
# Shown as a protection. Damaged labels can hide a hold, so nothing changes them or moves the clip.
DAMAGED = "damaged labels, put back review.sqlite from your backup"
RESTORE = "Put back review.sqlite from your backup"
# Reports show this instead of damaged labels. No choice has this name, so none can be saved.
UNKNOWN = "unknown"
UNREAD = {**EMPTY, "choice": UNKNOWN}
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


class Unacknowledged(Stale):
    """No other copy of a clip would stay, and the person did not say that this is right.

    Name the clips that are copies too, but rejected outside of this batch, and the damage of others.
    """

    def __init__(self, path, rejected, damage=""):
        reason = damage or "A unique rejection needs explicit acknowledgment."
        super().__init__(f"Keep an exact survivor. {reason}")
        self.path, self.rejected, self.damage = path, rejected, damage


class Later(Stale):
    """A later batch still counts, so an undo must take back that one first.

    With a reason, no undo can do that. The others must go too, in an order that fits.
    """

    def __init__(self, message, batch, reason, others=()):
        super().__init__(message)
        self.batch, self.reason, self.others = batch, reason, others


class NoSurvivor(Stale):
    """An undo would reject the last copy of a clip. It can work after the undo of another Reject."""

    def __init__(self, reason, rejected):
        super().__init__(f"{reason} {BY_HAND}")
        self.reason, self.rejected = reason, rejected


class Passing(Stale):
    """A cause that can end, such as a drive that is not connected. The text names the step."""


@contextmanager
def connect(home):
    recorded = label_file.check(home)
    with closing(flush.connect(home / "review.sqlite", stored=True)) as db:
        db.row_factory = sqlite3.Row
        # SQLite refuses a whole search if one text has a damaged character.
        db.text_factory = decoded
        db.executescript(SCHEMA)
        label_file.adopt(db, recorded)
        yield db
        label_file.mark(db)


def key(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def text(value, limit=250, *, label=None):
    if label and isinstance(value, str) and len(value) > limit:
        raise Stale(f"{label} can have up to {limit} characters, not {len(value)}.")
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"Expected a single line up to {limit} characters.")
    return unicodedata.normalize("NFC", value.strip())


DAY = re.compile(
    r"(\d{4})(?:-(\d\d)-(\d\d)|(\d\d)(\d\d)|-W(\d\d)(?:-(\d))?|W(\d\d)(\d)?)", re.ASCII
)


def day(value):
    """Return a date as YYYY-MM-DD.

    An earlier version saved each form that its Python accepts, such as 20261224 or 2026-W52-4.
    Python before 3.11 knows only one of them.
    """
    match = DAY.fullmatch(value)
    if not match:
        raise ValueError(f"Invalid date {value!r}. Use YYYY-MM-DD.")
    year, *parts = (int(part) for part in match.groups() if part)
    if "W" in value:
        week, weekday = parts if len(parts) == 2 else (*parts, 1)
        return datetime.date.fromisocalendar(year, week, weekday).isoformat()
    return datetime.date(year, *parts).isoformat()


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


def decoded(raw):
    return raw.decode(errors="surrogateescape")


def saved_labels(text):
    """Return the saved labels, choice and holds of a clip, or None if they are damaged."""
    text = decoded(text) if isinstance(text, bytes) else text
    data = catalog.saved(text)
    try:
        # Each version saved all fields within the same limits. Here nobody knows the duration.
        check_fields(data, math.inf)
        # A damaged character can still be in valid JSON. Nothing can print or export it.
        if not text.isascii() or "\\u" in text:
            json.dumps(data, ensure_ascii=False).encode()
    except (ValueError, OverflowError):
        return None
    return data


def saved_path(raw):
    """Return the path of saved labels as text, also if damage changed its type."""
    return decoded(raw) if isinstance(raw, bytes) else str(raw)


def is_path(value):
    """Check for text without a damaged character. No other path can lead to a clip in the list."""
    return isinstance(value, str) and not re.search("[\ud800-\udfff]", value)


def saved_row(row):
    """Return the labels of a row with its path and data, or None if one of them is damaged."""
    return saved_labels(row["data"]) if is_path(row["path"]) else None


def saved_choice(text):
    return (saved_labels(text) or UNREAD)["choice"]


def keyword_origins(db, item):
    """Recover whole-clip keyword sources on demand, including across undo."""
    from .versions import follow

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
    current, previous, saved = {}, {}, {}
    last = 0
    changes = db.execute(
        "SELECT * FROM changes WHERE id=? AND revision<=? ORDER BY revision",
        (item["id"], item["revision"]),
    ).fetchall()
    _, taken = follow(changes)
    for change in changes:
        number, labels = change["revision"], saved_labels(change["data"])
        if labels is None:
            continue  # Like a missing edit.
        if number != last + 1:
            # Missing edits could have introduced or restored any existing label.
            current, previous, saved = {}, {}, {}
            added = unknown
        else:
            source = sources.get(change["origin"])
            added = (source, number) if source else unknown
        # An undo brings back what the clip had before the change that it takes back.
        base = previous if change["origin"] == "undo" else current
        if number in taken:
            base = saved.get(taken[number] - 1, {})
        keys = map(key, labels["keywords"])
        previous, current = current, {k: base.get(k, added) for k in keys}
        saved[number] = current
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
        data["choice"] not in ("undecided", "reject")
        or data["favorite"]
        or data["project_hold"]
        or data["range_hold"]
    )


def held_rows(db, volume, name=None, *, damaged=False):
    """Return the path and clip ID of every hold, with the scanned folder and stamp if saved.

    Damaged labels count as a hold. With damaged, return only these. A name from side_key() limits
    the result to paths with it.
    Before the first decision there is no table. An earlier pyvidsort saved only the ID.
    """
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "library" not in tables:
        return []
    saved = (
        "versions" if "versions" in tables else "(SELECT NULL AS id,NULL AS folder,NULL AS stamp)"
    )
    sql = f"""SELECT CAST(l.path AS BLOB), l.id, v.folder, v.stamp, l.held, CAST(l.data AS BLOB),
        typeof(l.path) FROM library l LEFT JOIN {saved} v ON v.id=l.id WHERE l.volume=?"""
    if name is not None:
        # A plan asks for each of its clips. SQLite then reads the labels of the found rows only.
        db.create_function("is_named", 1, lambda raw: catalog.side_key(decoded(raw)) == name)
        sql += " AND is_named(CAST(l.path AS BLOB))"
    found = []
    for path, *row, mark, data, kind in db.execute(sql, (volume,)):
        path = decoded(path)
        # The mark alone is enough, and most rows of a library have none.
        if not damaged and mark == 1:
            found.append([path, *row])
            continue
        labels = saved_labels(data) if kind == "text" and is_path(path) else None
        if labels is None or not damaged and held(labels):
            found.append([path, *row])
    return found


def held_paths(home, volume, target=None, db=None):
    """Keep paths protected even when an older file version has been replaced.

    With a target, return the held paths that lead to the same file as this one. An open database
    can be a copy that is not in the work folder. The file can be gone since somebody opened it.
    """
    label_file.check(home)
    store = home / "review.sqlite"
    if db is None and not store.exists():
        return set()
    # A drive reformatted since the decision can return accents in another form. A drive that
    # ignores case finds the file under both names.
    key = None if target is None else catalog.side_key(str(target))
    with (
        nullcontext(db)
        if db
        else closing(sqlite3.connect(store.as_uri() + "?mode=ro", uri=True)) as labels
    ):
        paths = {path for path, *_ in held_rows(labels, volume, key)}
    if target is None:
        return paths
    folder = volume_folder(home, volume) if paths else None
    if folder is None:
        return paths
    return {path for path in paths if catalog.same_place(folder, str(target), path)}


def damaged_paths(home, volume):
    """Return the paths with damaged labels. Each is a held path too."""
    store = home / "review.sqlite"
    if not store.exists():
        return set()
    with closing(sqlite3.connect(store.as_uri() + "?mode=ro", uri=True)) as db:
        return {path for path, *_ in held_rows(db, volume, damaged=True)}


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
    if not rows:
        return set()
    label_file.check(home)
    if not store.exists():
        return set()
    # connect() would add the library tables, and mode=ro can fail after an interrupted edit.
    with closing(flush.connect(store, create=False)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library'"
        ).fetchone():
            return set()
        saved = {
            clip: saved_path(path)
            for clip, path, data in db.execute(
                "SELECT id,path,CAST(data AS BLOB) FROM library WHERE volume=?", (root["name"],)
            )
            if saved_labels(data) != EMPTY
        }
    paths = set(saved.values())
    return {
        path
        for path, stamp in rows
        # A damaged stamp does not lead to the labels. Then all labels of the path count.
        if clip_id(root, path, stamp) in saved
        or (path in paths and catalog.saved_stamp(stamp) is None)
    }


def check_hold(home, volume, path, db=None):
    held = held_paths(home, volume, path, db)
    if held:
        from .holds import blockers, own

        text = (
            f"{str(path)!r} is on hold. A creator decision, favorite, project hold or saved range "
            "protects this path."
        )
        listed = own(home, volume, *held, db=db)
        earlier = blockers(home, volume, *held, db=db)
        # Nothing may follow a command on its line.
        text += listed + Lines("", "") if listed and earlier else listed
        raise Blocked(text + earlier, cause="hold", path=str(path))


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
        "online": online,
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


def keyword_count_fragment(value):
    fragment = key(keyword(value))
    if not fragment:
        raise Stale("Enter text for Keyword contains.")
    return fragment


def keyword_counts(items, *, containing=None):
    """Summarize current saved keywords on the full filtered list."""
    totals = Counter()
    display = {}
    for item in items:
        if damage(item):
            continue
        data = item["data"]
        matches = item.get("matching_ranges")
        if matches is None:
            entries = [data, *data["ranges"]]
        else:
            entries = [data["ranges"][index] for index in matches]
        found = set()
        for entry in entries:
            for word in entry["keywords"]:
                normalized = key(word)
                if containing is not None and containing not in normalized:
                    continue
                found.add(normalized)
                # Choose a saved spelling independently of the result order.
                display[normalized] = min(display.get(normalized, word), word)
        totals.update(found)
    top = heapq.nsmallest(20, totals, key=lambda word: (-totals[word], word))
    return {
        "total": len(totals),
        "items": [{"keyword": display[word], "clips": totals[word]} for word in top],
    }


def selection_query(item, query):
    d = item["data"]
    keyword_status = query.get("keyword_status")
    if keyword_status:
        if damage(item):
            return False
        has_keywords = bool(d["keywords"] or any(saved["keywords"] for saved in d["ranges"]))
        if has_keywords != (keyword_status == "present"):
            return False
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
    if query.get("search") and not query.get("same_range"):
        words = [item["path"], *d["keywords"], *(d[f] for f in FIELDS)]
        for saved in d["ranges"]:
            words.extend([saved["name"], saved["notes"], *saved["keywords"]])
        if key(query["search"]) not in key(" ".join(words)):
            return False
    return True


def range_words(saved):
    return key(" ".join([saved["name"], saved["notes"], *saved["keywords"]]))


def range_length_filters(fields):
    """Read optional saved-shot length bounds in seconds."""
    bounds = {}
    for name in ("min_range_seconds", "max_range_seconds"):
        if name in fields:
            value = fields[name]
            if type(value) not in (float, int) or not 0 <= value < math.inf:
                raise Stale("Enter finite, nonnegative saved-shot lengths in seconds.")
            bounds[name] = value
    if bounds.get("min_range_seconds", 0) > bounds.get("max_range_seconds", math.inf):
        raise Stale("Minimum saved-shot length must be at most the maximum.")
    return bounds


def same_range_matches(ranges, query):
    """Yield (start, index) for each qualifying range in saved order."""
    tags = {key(tag) for tag in query.get("tag", [])}
    search = key(query.get("search") or "")
    keyword_status = query.get("range_keyword_status")
    lower = query.get("min_range_seconds")
    upper = query.get("max_range_seconds")
    lower = Fraction(str(lower)) if lower is not None else None
    upper = Fraction(str(upper)) if upper is not None else None
    for index, saved in enumerate(ranges):
        if keyword_status and bool(saved["keywords"]) != (keyword_status == "present"):
            continue
        if search and search not in range_words(saved):
            continue
        if tags:
            found = set(map(key, saved["keywords"]))
            if not (tags & found if query.get("any_tag") else tags <= found):
                continue
        if lower is not None or upper is not None:
            # Compare the saved decimal timecodes exactly, e.g. 4.3 - 4.1 is 0.2 seconds.
            length = Fraction(str(saved["end"])) - Fraction(str(saved["start"]))
            if (lower is not None and length < lower) or (upper is not None and length > upper):
                continue
        yield saved["start"], index


def playback_target(ranges, query):
    """Return the offset and, only for a text or keyword hit, the select index."""
    if not ranges:
        return 0, None
    tags = {key(tag) for tag in query.get("tag", [])}
    search = key(query.get("search") or "")
    candidates = []
    for index, saved in enumerate(ranges):
        text_match = bool(search and search in range_words(saved))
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


MISSED = "This search can miss them, or show them without their labels, choices and holds."
LEFT_OUT = "This command leaves out such a clip, also if it belongs to the selection."
NO_COPY = "This report never counts such a clip as a copy."
# Only the catalog entry is damaged then.
STILL_SAVED = {
    MISSED: "Those are still saved.",
    LEFT_OUT: "Its labels, choices and holds are still saved.",
    NO_COPY: "Its labels, choices and holds are still saved.",
}


# Say how to repeat a command after the repair. The same words again must not change anything twice.
REPEAT = "then repeat this command"


def describe_damaged(clips, result=MISSED, repeat=REPEAT):
    """Name the damaged clips from records(), in one line for each kind. Empty without any."""
    lines = []
    for kind in (catalog.DAMAGED, DAMAGED):
        found = list(dict.fromkeys(clip[:2] for clip in clips if clip[2] == kind))
        if not found:
            continue
        count = "1 clip has" if len(found) == 1 else f"{len(found)} clips have"
        names = ", ".join(repr(path) for _, path in found[:5])
        more = f" and {len(found) - 5} more" if len(found) > 5 else ""
        if kind == DAMAGED:
            what, state, step = "damaged labels", "Such a clip counts as protected.", RESTORE
        else:
            volumes = ", ".join(map(repr, sorted({volume for volume, _ in found})))
            what, state = "a damaged catalog entry", STILL_SAVED.get(result)
            step = f"Scan {volumes} again"
        after = f", {repeat}" if result == LEFT_OUT else ""
        told = " ".join(filter(None, (result, state, step)))
        lines.append(f"{count} {what}: {names}{more}. {told}{after}.")
    return lines


def damaged_labels(paths):
    names = ", ".join(map(repr, paths))
    return f"Damaged labels of {names}. Such a clip counts as protected. {RESTORE} first."


def damaged_history(paths, advice=BY_HAND):
    names = ", ".join(map(repr, paths))
    return (
        f"Damaged history entry of {names}, so this change cannot be undone. Only review.sqlite from "
        f"your backup can bring it back. {advice}"
    )


def refusal(clips):
    """Say why a command cannot go on without the damaged clips from records()."""
    entries, labels = {}, []
    for volume, path, kind in clips:
        if kind == DAMAGED:
            labels.append(path)
        else:
            entries.setdefault(volume, []).append(path)
    found = [damaged_entry(paths, volume) for volume, paths in sorted(entries.items())]
    return " ".join(found + ([damaged_labels(labels)] if labels else []))


def check_readable(item):
    """Refuse a clip with damaged labels. Every command that uses or changes labels calls this."""
    if DAMAGED in item["protections"]:
        raise Stale(damaged_labels([item["path"]]))


def possible_labels(state, row, uid):
    """Return the labels that a clip with a damaged catalog entry can have. None is unreadable."""
    if catalog.saved_stamp(row["stamp"]):
        return [saved_row(state[uid]) if uid in state else EMPTY]
    # Its ID is unknown too. Then it can have the labels of each version that was saved for its
    # path, or none. A drive can return the accents of a name in another form.
    place = catalog.side_key(row["path"])
    found = [
        saved_row(saved)
        for saved in state.values()
        if not is_path(saved["path"]) or catalog.side_key(saved["path"]) == place
    ]
    return [*found, EMPTY]


def can_match(item, versions, query):
    """Say whether a clip with a damaged catalog entry can belong to a selection.

    Its size, duration and date are unknown.
    """
    # The status filter leaves out damaged entries. They can still warrant a warning.
    unread = (
        "min_duration",
        "max_duration",
        "min_width",
        "min_height",
        "since",
        "until",
        "keyword_status",
    )
    query = {k: v for k, v in query.items() if k not in unread}
    tags, without = ({key(t) for t in query.get(k) or ()} for k in ("tag", "exclude_tag"))
    for data in versions:
        if data is None:
            return True
        found = tagset(data)
        wanted = tags & found if query.get("any_tag") else tags <= found
        labeled = (wanted or not tags) and not without & found
        if (
            labeled
            and selection_query({**item, "data": data}, query)
            and (not query.get("same_range") or any(same_range_matches(data["ranges"], query)))
        ):
            return True
    return False


def describe_silent(found, include=False):
    """Name the volumes that did not answer, one in each line."""
    effect = (
        "Its clips are shown as in the last scan"
        if include
        else "This result leaves out its clips. To list them from the last scan, use find with "
        "--include-offline"
    )
    return [
        f"Volume {root['name']!r} at {root['path']!r} did not answer: {why}. {effect}."
        for root, why in found
    ]


def home_of(db):
    """Return the work folder of an open database."""
    _, _, file = db.execute("PRAGMA database_list").fetchone()
    return Path(file).parent


def records(
    catalog_db,
    db,
    filters=None,
    ids=None,
    *,
    include_match=False,
    damaged=None,
    silent=None,
    drives=None,
    look=True,
    unanswered=RECONNECT,
    saved=False,
):
    """Look at each needed volume once. Text queries never open a recording.

    Add the volume, the path and the kind of damage of each clip with a damaged catalog entry or
    damaged labels to the given list. Leave out the damaged entries of a volume if none of its
    clips can belong to the selection.

    A volume on another drive is needed only if a clip of it fits, or a damaged one can. Add each
    one that does not answer to the list of silent ones, with the reason. Without such a list,
    refuse, and say with "unanswered" what a person does then. The "online" of its clips is None,
    because nobody knows it. It is None for all clips if nobody is to look.

    With saved, all given IDs have readable labels, so their paths are known and the rest of the
    labels is not read.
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
    away = q.get("include_offline") or q.get("offline_only")
    drives = drives or Drives(home_of(db))
    fitting, known = [], {}
    for volume, root in roots.items():
        if q.get("volume") and q["volume"] != volume:
            continue
        if not look:
            known[volume] = None
        elif not root["complete"]:
            # During an incomplete scan, even a reachable mount may contain stale entries.
            known[volume] = False
        elif drives.is_near(Path(root["path"])):
            known[volume] = catalog.online(root)
        if known.get(volume) is False and not away:
            continue
        result, broken, unread, used = [], [], [], False
        if saved:
            labeled = [db.execute("SELECT * FROM library WHERE id=?", (i,)).fetchone() for i in ids]
        else:
            labeled = db.execute("SELECT * FROM library WHERE volume=?", (volume,))
        state = {r["id"]: r for r in labeled}
        if q.get("tag") or saved:
            candidates = sorted(
                {saved_path(r["path"]) for uid, r in state.items() if uid in include}
            )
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
            left_out = (include is not None and uid not in include) or uid in exclude
            # Without a stamp, nobody knows the ID. A named clip is one with a known ID.
            has_id = catalog.saved_stamp(row["stamp"]) is not None
            if left_out and (has_id or damaged is None or ids is not None):
                continue
            item = clip_info(row, root, known.get(volume), uid)
            if damaged is not None and catalog.DAMAGED in item["protections"]:
                unread.append((volume, row["path"], catalog.DAMAGED))
                # A named clip must be readable, also if another filter would leave it out.
                used = (
                    used or ids is not None or can_match(item, possible_labels(state, row, uid), q)
                )
            if left_out:
                continue
            if uid in state:
                item["revision"] = state[uid]["revision"]
                item["data"] = saved_row(state[uid]) or copy.deepcopy(UNREAD)
                if item["data"]["choice"] == UNKNOWN:
                    item["protections"].append(DAMAGED)
            if damaged is not None and DAMAGED in item["protections"]:
                broken.append((volume, row["path"], DAMAGED))
            if q.get("range_keyword_status") and damage(item):
                continue
            if selection_query(item, q):
                ranges = item["data"]["ranges"]
                if q.get("same_range"):
                    matches = sorted(same_range_matches(ranges, q))
                    if not matches:
                        continue
                    target = matches[0]
                    item["matching_ranges"] = [index for _, index in matches]
                else:
                    target = playback_target(ranges, q)
                item["seek"], matched = target
                if include_match and matched is not None:
                    item["matched_range"] = matched
                result.append(item)
        # A damaged entry counts if it can belong to the selection, or stands beside a result.
        fitting.append((volume, result, broken, unread if used or result else []))
    needed = [name for name, *found in fitting if name not in known and any(found)]
    known.update(drives.connected([roots[name] for name in needed], still_waiting))
    items = []
    for volume, result, broken, unread in fitting:
        if not (result or broken or unread):
            continue
        online = known[volume]
        if online is None and look:
            root, why = roots[volume], drives.why(Path(roots[volume]["path"]))
            if silent is None:
                raise no_answer(root, f"This needs volume {volume!r}.", why, unanswered)
            silent.append((root, why))
            if not q.get("include_offline"):
                continue
        if online is False and not away:
            continue
        # No clip of a connected volume belongs to a search for the others.
        fits = not (online and q.get("offline_only"))
        if damaged is not None:
            damaged += broken + (unread if fits or ids is not None else [])
        for item in result:
            item["online"] = online
        if fits:
            items += result
    return items


def damage(item):
    return [kind for kind in (catalog.DAMAGED, DAMAGED) if kind in item["protections"]]


class Step(NamedTuple):
    """What a person does after a command left out something, or refused a silent volume."""

    # After the damaged entry is repaired, or the volume is there again.
    repeat: str = REPEAT
    # With this text, refuse if a volume does not answer. Without it, warn and leave out its clips.
    unanswered: str = ""


PLAIN = Step()


def selection(catalog_db, db, filters, ids=None, *, step=PLAIN, look=True, drives=None):
    """Return the records that a command saves or copies, and the warnings that name the others.

    The labels of a clip with a damaged entry are unknown, so the result would lack them. Refuse
    it if it was named, and refuse an empty result. The same is true for clips on a volume that
    does not answer.
    """
    damaged, silent = [], []
    items = records(
        catalog_db,
        db,
        filters,
        ids,
        damaged=damaged,
        silent=None if ids is not None or step.unanswered else silent,
        drives=drives,
        look=look,
        unanswered=step.unanswered or RECONNECT,
    )
    if damaged and ids is not None:
        raise Stale(refusal(damaged))
    items = [i for i in items if not damage(i)]
    if (damaged or silent) and not items:
        # Nothing was saved, so the same words work again.
        warnings = describe_silent(silent) + describe_damaged(damaged, LEFT_OUT)
        raise Stale("Nothing else matched the selection. " + " ".join(warnings))
    warnings = describe_silent(silent, (filters or {}).get("include_offline"))
    warnings = [f"{line} Connect it again, {step.repeat}." for line in warnings]
    return items, warnings + describe_damaged(damaged, LEFT_OUT, step.repeat)


def hidden_id(catalog_db, volume=None):
    """Name the clips that an unknown ID can belong to, because damage hides theirs."""
    rows = catalog_db.execute("SELECT root,path,stamp FROM clips ORDER BY root,path").fetchall()
    hidden = [
        (root, path, catalog.DAMAGED)
        for root, path, stamp in rows
        if volume in (None, root) and catalog.saved_stamp(stamp) is None
    ]
    if not hidden:
        return ""
    them = "it" if len(hidden) == 1 else "one of them"
    note = describe_damaged(hidden, f"An unknown ID can belong to {them}.")[0]
    return f" {note.rstrip('.')}, {REPEAT}."


def check_entry(item):
    """Refuse a clip whose catalog entry only a scan can repair."""
    if catalog.DAMAGED in item["protections"]:
        raise Passing(damaged_entry([item["path"]], item["volume"]))


def reachable(catalog_db, item):
    """Check the entry, the drive, the scan and the file of a clip. Its labels can be damaged."""
    from .duplicates import Clip, naming

    check_entry(item)
    root = catalog_db.execute("SELECT * FROM roots WHERE name=?", (item["volume"],)).fetchone()
    if not item["complete"] or not root or not root["complete"] or not catalog.online(root):
        raise Passing("Reconnect the same volume and finish a scan first.")
    clip = Clip(Path(root["path"]), item["path"], item["stamp"], item["bytes"])
    with naming(clip), clip.open():
        pass
    return root


def checked(catalog_db, item):
    check_readable(item)
    return reachable(catalog_db, item)


def check_fields(d, duration):
    if not isinstance(d, dict) or set(d) != set(EMPTY) or d["choice"] not in CHOICES:
        raise ValueError("Unknown clip state.")
    for field in FIELDS:
        d[field] = text(d[field], 2000 if field in ("notes", "reason") else 250)
    if type(d["rating"]) is not int or not 0 <= d["rating"] <= 5:
        raise ValueError("Rating must be 0–5.")
    if any(type(d[k]) is not bool for k in ("favorite", "project_hold", "range_hold")):
        raise ValueError("Expected a boolean.")
    if d["remind"]:
        d["remind"] = day(text(d["remind"], 10))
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


def validate(d, duration):
    check_fields(d, duration)
    # A scan that joins two versions can leave both on an earlier one, so this is no damage.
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
    if fields.get("choice", d["choice"]) != d["choice"] and "reason" not in fields:
        # The reason belongs to the choice that this ends. The history keeps it.
        fields = {**fields, "reason": ""}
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
    if start is not None or end is not None:
        # A person can repeat a command that left out some clips.
        *earlier, added = d["ranges"]
        if added in earlier:
            d["ranges"] = earlier
    return d


def edit_range_labels(item, index, name, words, notes):
    """Replace the labels of one saved range in place."""
    ranges = item["data"]["ranges"]
    if type(index) is not int or not 0 <= index < len(ranges):
        raise ValueError("Choose an existing saved range.")
    d = copy.deepcopy(item["data"])
    d["ranges"][index].update(name=name, keywords=words, notes=notes)
    validate(d, item["duration"])
    for word in d["ranges"][index]["keywords"]:
        if word not in ranges[index]["keywords"]:
            typed(word)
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


def guard_rejections(catalog_db, home, db, changes, acknowledge, compare=None):
    """Require one independently checked, non-rejected survivor of each exact group."""
    from .duplicates import Clip
    from .undo_trial import Comparison

    compare = compare or Comparison(home)
    pending = {i["id"]: d for i, d in changes}
    for item, d in changes:
        if d["choice"] != "reject" or item["data"]["choice"] == "reject":
            continue
        check_hold(home, item["volume"], item["path"], db)
        if item["protections"] or held(item["data"]):
            advice = failures.advice(item["protections"])
            # The next scan can read the clip, but only a person ends a hold.
            ends = {failures.REASON, failures.ACTIVE}.intersection(item["protections"])
            kind = Passing if ends and not held(item["data"]) else Stale
            raise kind(f"A protected or retained recording cannot be rejected. {advice}".strip())
        root = checked(catalog_db, item)
        directory = Path(root["path"])
        source = Clip(directory, item["path"], item["stamp"], item["bytes"])
        matched = False
        damaged, rejected = [], []
        for row in catalog_db.execute(
            "SELECT * FROM clips WHERE root=? AND generation=? AND size=? AND path!=?",
            (item["volume"], root["generation"], item["bytes"], item["path"]),
        ):
            reasons = catalog.saved_protections(row["protections"])
            if "hard link" in reasons:
                continue
            peer = Clip(directory, row["path"], row["stamp"], row["size"])
            if not compare(source, peer):
                continue
            # A second path of the same file is no copy.
            if json.loads(row["stamp"])[:2] == json.loads(item["stamp"])[:2]:
                continue
            if catalog.DAMAGED in reasons:
                damaged.append((item["volume"], row["path"], catalog.DAMAGED))
                continue
            uid = clip_id(root, row["path"], row["stamp"])
            prior = db.execute("SELECT data FROM library WHERE id=?", (uid,)).fetchone()
            current = pending.get(uid) or (saved_labels(prior[0]) if prior else EMPTY)
            if current is None:
                damaged.append((item["volume"], row["path"], DAMAGED))
                continue
            matched = True
            if current["choice"] != "reject":
                break
            if uid not in pending:
                rejected.append(uid)
        else:
            if damaged:
                # One of these can be a copy that is rejected too.
                # After a scan, one readable copy is enough.
                scan = any(kind == catalog.DAMAGED for *_, kind in damaged)
                kind = Passing if scan else Stale
                if rejected:
                    raise Unacknowledged(item["path"], rejected, refusal(damaged))
                raise kind("Keep an exact survivor. " + refusal(damaged))
            if matched or not acknowledge:
                raise Unacknowledged(item["path"], rejected)


def write(db, uid, volume, path, revision, before, data, batch, origin):
    """Add one revision of a clip version. The caller owns the transaction."""
    row = db.execute("SELECT data FROM library WHERE id=?", (uid,)).fetchone()
    if row and saved_labels(row[0]) is None:
        # The last check. The labels can be damaged after the caller read them.
        raise Stale(damaged_labels([path]))
    label_file.record(db)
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


def cleared_reasons(changes):
    """Name each reason that goes away together with its choice."""
    cleared = [
        {"id": i["id"], "path": i["path"], "reason": i["data"]["reason"]}
        for i, d in changes
        if i["data"]["choice"] != d["choice"] and i["data"]["reason"] and not d["reason"]
    ]
    return {"cleared_reasons": cleared} if cleared else {}


def outcome(changes, batch, same=()):
    """Report a change, and by name each choice that it replaces.

    Without a batch it is a preview, or nothing changed. The clips in "same" get no new revision.
    """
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
        "changed": sum(i["id"] not in same for i, _ in changes),
        "batch": batch,
        "applied": batch is not None,
        "items": [
            {
                "id": i["id"],
                "volume": i["volume"],
                "path": i["path"],
                "revision": i["revision"] + int(batch is not None and i["id"] not in same),
                "changed": i["id"] not in same,
                "earlier_choice": i["data"]["choice"],
                "data": d,
            }
            for i, d in changes
        ],
        "replaced_choices": dict(Counter(clip["from"] for clip in replaced)),
        "replaced": replaced[:LISTED],
    }


def save(
    catalog_db,
    home,
    db,
    changes,
    origin,
    *,
    apply=True,
    acknowledge=False,
    on_commit=None,
    always=False,
    compare=None,
):
    """Save a batch. A clip that stays as it is gets no new revision, which would block an undo.

    It still gets one if the change tells a later scan something, or with "always", if the batch
    has another effect. Without a new revision there is no batch, and on_commit does not run.
    """
    from .versions import remember, settled

    if not changes or len(changes) != len({i["id"] for i, _ in changes}):
        raise ValueError("Select distinct matching clip IDs.")
    for item, d in changes:
        checked(catalog_db, item)
        validate(d, item["duration"])
        row = db.execute("SELECT revision FROM library WHERE id=?", (item["id"],)).fetchone()
        if item["revision"] != (row[0] if row else 0):
            raise Stale("Metadata changed. Refresh before editing.")
    guard_rejections(catalog_db, home, db, changes, acknowledge, compare)
    same = {
        item["id"]
        for item, d in changes
        if not always and d == item["data"] and settled(db, item, origin == DECISION)
    }
    batch = secrets.token_hex(12) if apply and len(same) < len(changes) else None
    result = outcome(changes, batch, same)
    if origin not in ("undo", UNDO_EARLIER):
        result.update(cleared_reasons(changes))
    if apply:
        with db:
            for item, d in changes:
                root = checked(catalog_db, item)
                if item["id"] not in same or item["revision"]:
                    remember(db, root, item["path"], item["stamp"])
                if item["id"] in same:
                    continue
                if d["choice"] != "undecided" or origin == DECISION:
                    # The user decided again after a Reject that did not move.
                    db.execute("UPDATE versions SET rejected=0 WHERE id=?", (item["id"],))
                clip = (item["id"], item["volume"], item["path"], item["revision"] + 1)
                write(db, *clip, item["data"], d, batch, origin)
            if on_commit and batch:
                on_commit(db, batch)
    return result


def suggested(db, batch):
    """Say whether a suggestion got its state from this batch."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='suggestions'"
    ).fetchone():
        return False
    return bool(db.execute("SELECT 1 FROM suggestions WHERE batch=? LIMIT 1", (batch,)).fetchone())


def missing_clip(catalog_db, home, db, clip, row, drives=None):
    """Return an error that says why an undo cannot reach a clip version, and what to do."""
    from .holds import brief, shown
    from .versions import LEFT, MOVED, compare, history, live

    volume, path = brief(clip["volume"]), brief(clip["path"])
    root = catalog_db.execute("SELECT * FROM roots WHERE name=?", (clip["volume"],)).fetchone()
    if not root:
        if catalog.is_retired(catalog_db, clip["volume"]):
            return Passing(
                f"Volume {volume} of {path} was retired, so this undo is not possible now. The "
                "labels stay as they are. Only if its drive comes back, scan it under the same name "
                "and repeat the undo."
            )
        return Passing(
            f"Volume {volume} of {path} is not in the catalog. Scan it, then repeat the undo."
        )
    need(catalog_db, home, [clip["volume"]], "This undo needs volume {}.", drives=drives)
    if catalog.renumbered(root):
        return Stale(
            f"The folder of volume {volume} has another device number than in the last scan. If it "
            "is the same drive, scan it again with --confirm-root. The labels then move to new "
            "clip IDs. Change them there with tag or decide instead."
        )
    if not catalog.online(root):
        return Passing(
            f"The drive of volume {volume} with {path} is not connected in the folder of the last "
            "scan. Connect it, then repeat the undo."
        )
    if not root["complete"]:
        return Passing(
            f"The last scan of volume {volume} did not finish. Scan it, then repeat the undo."
        )
    spelled, current, stamp = shown(catalog_db, root, clip["path"])
    if current is None:
        return Stale(f"{path} is not in the list of the last scan, so this batch cannot be undone.")
    if catalog.saved_stamp(stamp) is None:
        return Passing(damaged_entry([clip["path"]], clip["volume"]))
    listed = db.execute("SELECT data FROM library WHERE id=?", (current,)).fetchone()
    if listed and saved_labels(listed["data"]) is None:
        # Nobody can change them by hand.
        return Stale(damaged_labels([spelled]))
    known = history(db, [clip["id"]])[0]
    if current in known:
        # A scan has checked the recording. It moves labels only to the same one.
        sql = "SELECT 1 FROM changes WHERE id=? AND revision>? AND origin=?"
        moved = db.execute(sql, (clip["id"], row["revision"], MOVED)).fetchone()
        same = "The recording is the same" + (
            ", and its labels moved to this ID." if moved else "."
        )
    else:
        try:
            verdicts = {
                compare(root, spelled, saved, stamp, Budget(None))
                for uid in known
                for saved, _ in live(db, uid=uid)
            }
        except OSError:
            verdicts = set()
        if verdicts - LEFT.keys():
            same = (
                "The recording is the same, but its labels did not move yet. Scan the volume again "
                "first."
            )
        elif "changed" in verdicts:
            return Stale(
                f"The file {path} was changed or replaced after this batch, so the clip in the "
                f"list has another ID: {current}. {BY_HAND}"
            )
        else:
            same = "pyvidsort cannot tell whether it is the same recording."
    return Stale(f"After this batch, a scan gave {path} a new clip ID: {current}. {same} {BY_HAND}")


def later_change(db, clip, row):
    """Say why a change of a clip in the list cannot be undone. Empty if it can.

    It can if every later change is undone or made no difference. A later change without a
    difference still counts if it accepted a suggestion, or if the clip has another version.
    If it needs the undo of later changes, return the one that must go first, and all of them.
    """
    from .holds import brief
    from .versions import CARRIED, MOVED, differs, follow, others, split

    path, number = brief(clip["path"]), row["revision"]
    if number == clip["revision"]:
        return "", None, ()
    changes = db.execute("SELECT * FROM changes WHERE id=? ORDER BY revision", (clip["id"],))
    changes = changes.fetchall()
    later = [change for change in changes if change["revision"] > number]
    if any(change["origin"] in (MOVED, CARRIED) for change in later):
        return (
            f"After this batch, a scan joined {path} with an earlier version. {BY_HAND}",
            None,
            (),
        )
    counts = {step["row"]["revision"]: step["counts"] for step in follow(changes)[0]}
    if number not in counts:
        return f"This batch is an undo, and {path} was changed after it. {BY_HAND}", None, ()
    if not counts[number]:
        return f"This batch is already undone for {path}.", None, ()
    known = others(db, clip)
    later = [
        change
        for change in later
        if counts.get(change["revision"])
        and (differs(change) or known or suggested(db, change["batch"]))
    ]
    if later:
        # Nobody should undo the newest change in vain. So first name one that must stay.
        stuck = next((change for change in later if lasting(change, clip)), later[-1])
        return f"{path} was changed after this batch.", stuck, later
    if split(clip["data"]) != split(saved_labels(row["data"])):
        return (
            f"The history of {path} does not lead from this batch to its labels. {BY_HAND}",
            None,
            (),
        )
    return "", None, ()


def release_step(catalog_db, home, db, uid, place, drives=None):
    """Name the command that ends the hold of an earlier version. Empty if it does not work now."""
    from .holds import hint, release, release_command

    volume = db.execute("SELECT volume FROM library WHERE id=?", (uid,)).fetchone()[0]
    # The end of a hold on a retired volume needs no drive. What it protects can take long to find.
    if not catalog.is_retired(catalog_db, volume):
        try:
            release(catalog_db, home, db, uid, drives=drives)
        except (OSError, ValueError, BudgetReached):
            return ""
    text = hint(catalog_db, db, [uid], place)
    return text + placeholder(place) if release_command(uid, place) in text else text


def blind(change, clip):
    """Say whether damage prevents the undo of a change.

    An undo saves the labels from before the change again. After a later change, those from after
    it must show that the history leads to the present ones. A batch ID that nobody can type is
    damaged too.
    """
    from .versions import both

    before, after = both(change)
    batch = change["batch"]
    return (
        before is None
        or after is None
        and change["revision"] != clip["revision"]
        or not (isinstance(batch, str) and batch.isprintable())
    )


def lasting(change, clip):
    """Say why a change stays even if a person undoes all later ones. Empty if it need not."""
    from .holds import brief
    from .versions import RELEASED, both

    if blind(change, clip):
        return damaged_history([clip["path"]])
    if change["origin"] == RELEASED:
        newest = change["revision"] == clip["revision"]
        return "" if newest else "It ended a hold, and the clip was changed after that."
    before, after = both(change)
    # After the newest change, the clip has these labels.
    if before["choice"] == "reject" and held(after or clip["data"]):
        return AGAIN.format(brief(clip["path"])) + HELD
    return ""


def undo(catalog_db, home, db, batch, apply, *, restore=None, place=(), drives=None):
    """Take back a batch if no later change of its clips still counts.

    A refusal prints a command if a trial of all steps reached the undo, or if the trial could not
    tell. The place is the option that names the catalog, if a person gave it. All steps ask the
    volumes through the same drives, so nobody waits twice for one that does not answer.
    """
    from .undo_trial import Comparison, refusal_of

    compare = Comparison(home, drives)
    try:
        return take_back(catalog_db, home, db, batch, apply, restore, place, compare)
    except (Later, NoSurvivor) as exc:
        if isinstance(exc, NoSurvivor) and not exc.rejected:
            raise
        error = exc
    raise refusal_of(home, db, batch, error, place, compare)


def take_back(catalog_db, home, db, batch, apply, restore, place, compare=None):
    """Undo a batch, or say why that is not possible. Later names a batch that must go first."""
    from .holds import brief, hold_again
    from .undo_trial import Comparison
    from .versions import MOVED, RELEASED, differs, others

    compare = compare or Comparison(home)
    rows = {r["id"]: r for r in db.execute("SELECT * FROM changes WHERE batch=?", (batch,))}
    accepted = suggested(db, batch)
    if not rows:
        raise Stale(
            Lines(
                "This batch only dismissed suggestions. To undo it:",
                "  " + command("suggestions", "undo", batch, *place, "--apply"),
            )
            + placeholder(place)
            if accepted
            else f"No change has the batch ID {brief(batch)}. {command('history', 'CLIP_ID')} lists them."
        )
    origins = {row["origin"] for row in rows.values()}
    if RELEASED in origins:
        # A release has one clip version, and that need not be in the list.
        return hold_again(db, *rows.values(), apply=apply)
    if MOVED in origins:
        raise Stale(
            f"A scan moved labels to a new clip ID in this batch. It cannot be undone. {BY_HAND}"
        )
    clips = {uid: db.execute("SELECT * FROM library WHERE id=?", (uid,)).fetchone() for uid in rows}
    # An earlier pyvidsort saved each repeated command. There is nothing to take back.
    empty = {
        uid for uid, row in rows.items() if not (differs(row) or accepted or others(db, clips[uid]))
    }
    wanted = sorted(rows.keys() - empty or empty, key=lambda uid: saved_path(clips[uid]["path"]))
    whole = f" An undo needs all {len(wanted)} clips of the batch." if len(wanted) > 1 else ""
    # The undo of a later change cannot repair a clip, so name the damage first.
    for say, damaged in (
        (damaged_labels, [uid for uid in wanted if saved_row(clips[uid]) is None]),
        (damaged_history, [uid for uid in wanted if blind(rows[uid], clips[uid])]),
    ):
        if damaged:
            raise Stale(say([saved_path(clips[uid]["path"]) for uid in damaged]) + whole)
    items = records(catalog_db, db, ids=wanted, saved=True, drives=compare.drives)
    if len(empty) == len(rows):
        return outcome([(i, i["data"]) for i in items], None, empty)
    found = {i["id"]: i for i in items}
    for uid in wanted:
        if uid not in found:
            reason = missing_clip(catalog_db, home, db, clips[uid], rows[uid], compare.drives)
            step = release_step(catalog_db, home, db, uid, place, compare.drives)
            raise type(reason)(str(reason) + whole + step)
        reason, later, every = later_change(db, found[uid], rows[uid])
        if later:
            others = [change["batch"] for change in reversed(every)]
            raise Later(reason + whole, later["batch"], lasting(later, found[uid]), others)
        if reason:
            raise Stale(reason + whole)
    changes = [(i, saved_labels(rows[i["id"]]["before_data"])) for i in items]
    again = [i for i, d in changes if d["choice"] == "reject" != i["data"]["choice"]]
    holds = {volume: held_paths(home, volume, db=db) for volume in {i["volume"] for i in again}}
    for item in again:
        if item["path"] in holds[item["volume"]]:
            at = item["volume"], item["path"]
            sql = "SELECT data FROM library WHERE volume=? AND path=?"
            if any(saved_labels(data) is None for (data,) in db.execute(sql, at)):
                # An earlier version at this path. Nobody can reject the clip by hand either.
                raise Stale(
                    f"{AGAIN.format(brief(item['path']))}. {damaged_labels([item['path']])}"
                )
            raise Stale(f"{AGAIN.format(brief(item['path']))}{HELD} {BY_HAND}")

    def reset(review, _):
        if accepted:
            review.execute(
                "UPDATE suggestions SET state='pending',resolved=NULL,batch=NULL WHERE batch=?",
                (batch,),
            )
        if restore:
            restore(review)

    last = all(i["revision"] == rows[i["id"]]["revision"] for i in items)
    try:
        return save(
            catalog_db,
            home,
            db,
            changes,
            "undo" if last else UNDO_EARLIER,
            apply=apply,
            on_commit=reset,
            always=True,
            compare=compare,
        )
    except Unacknowledged as exc:
        text = f"{AGAIN.format(brief(exc.path))}. "
        if exc.rejected:
            sql = "SELECT path FROM library WHERE id=?"
            paths = [db.execute(sql, (uid,)).fetchone()[0] for uid in exc.rejected]
            more = f" and {len(paths) - 5} more" if len(paths) > 5 else ""
            text += "Keep an exact survivor. "
            text += "Every other readable copy" if exc.damage else "Every other copy"
            text += " is rejected: "
            text += ", ".join(map(brief, paths[:5])) + more + "."
            text += f" {exc.damage}" if exc.damage else ""
        else:
            text += f"{exc} An undo cannot give it."
        raise NoSurvivor(text, exc.rejected) from exc
