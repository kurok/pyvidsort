"""Keep labels with a recording when its clip ID changes.

Each clip ID is one version of a recording. A scan joins the versions on the listed clip:

- Holds: all open holds. A hold is one exact thing: a choice, the favorite mark, a project, or the
  start and end of a passage. It ends only when a person takes back this same hold, on any version,
  and no later change of a person still shows it.
- Keywords and passages: those of all versions, without the ones that a person later removed.
- Single values, such as rating, choice, project and notes: the newest change of a person, also a
  clearing. An open hold keeps its choice or project.
- A Reject moves only with an unchanged change time and without a newer change on another version.
  It never wins against an open hold.

What the listed clip cannot show stays with an earlier version, and the scan reports it. So a join
drops nothing. An undone change does not count. Decision record 0055 has the reasons.

A person can end the holds of one earlier version. This says nothing about the other versions, so
an equal hold on one of them stays. Decision record 0056 has the reasons.

Damaged labels stay as they are. Nothing joins them, and they hold their path. A damaged entry of
the history can have been any change. So it ends no hold and confirms no Reject.
"""

import copy
import hashlib
import json
import secrets
from collections import Counter, defaultdict, namedtuple
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from . import catalog, commands, flush, label_file, library, media
from .duplicates import read
from .resources import Budget, BudgetReached

PART = 64 * 1024
PARTS = 4
# Origins in the change history. The two entries of one move share a batch ID.
MOVED = "moved to a new version"
CARRIED = "earlier version"
# A person ended the holds of a version that was not in the list.
RELEASED = "released earlier version"
LEFT = {
    "changed": "the file at this path has changed or is another recording",
    "unchecked": "pyvidsort could not check that this is the same recording",
    "replaced": "the listed clip shows another value",
}
CHOICE, PROJECT, SHOWN, SET = ("choice",), ("project",), ("shown",), ("set",)
SINGLE = ("choice", "rating", "remind", *library.FIELDS)
LIMITS = {"keyword": 256, "passage": 500}
Event = namedtuple("Event", "time value row")
NEVER = Event(0, None, None)
Version = namedtuple("Version", "row labels verdict final")
# A report says this about damaged labels.
UNTOUCHED = "The scan leaves these labels as they are."
UNLISTED = "This list does not show these labels."
# Only a write creates this table. Reading works with the read-only file of an earlier pyvidsort.
TABLE = """CREATE TABLE IF NOT EXISTS versions (
  id TEXT PRIMARY KEY, folder TEXT, stamp TEXT, sample TEXT,
  reported INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID"""


def sample(root, path, stamp, budget):
    """Hash four parts of a file, from the first to the last byte. Read a small file in full."""
    size = json.loads(stamp)[2]
    if size <= PART * PARTS:
        offsets, length = [0], size
    else:
        offsets, length = [(size - PART) * i // (PARTS - 1) for i in range(PARTS)], PART
    digest = hashlib.sha256()
    with media.open_checked(Path(root["path"]), path, stamp) as f:
        for offset in offsets:
            f.seek(offset)
            digest.update(read(f, length, budget))
    return "1:" + digest.hexdigest()


def is_sample(text):
    return isinstance(text, str) and text.startswith("1:")


def put(db, uid, **values):
    """Save evidence or a mark of one clip version. Keep the columns that are not named."""
    db.execute(TABLE)
    db.execute("INSERT OR IGNORE INTO versions(id) VALUES(?)", (uid,))
    names = ",".join(f"{name}=?" for name in values)
    db.execute(f"UPDATE versions SET {names} WHERE id=?", (*values.values(), uid))


def remember(db, root, path, stamp, budget=None):
    """Save once what identifies the file of a labeled clip."""
    uid = library.clip_id(root, path, stamp)
    db.execute(TABLE)
    row = db.execute("SELECT sample FROM versions WHERE id=?", (uid,)).fetchone()
    if row and is_sample(row["sample"]):
        return
    try:
        # Without a budget, a pause file does not stop a label.
        content = sample(root, path, stamp, budget or Budget(None))
    except OSError:
        content = None
    put(db, uid, folder=str(root["inode"]), stamp=stamp, sample=content)


def used(home):
    """A scan must not add the label tables to a review database that has none."""
    label_file.check(home)
    store = home / "review.sqlite"
    if not store.exists():
        return False
    with closing(flush.connect(store, create=False)) as db:
        sql = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library'"
        return bool(db.execute(sql).fetchall())


def split(data):
    """Return each label of a clip by its name. The name of a single value has one part."""
    data = {**library.EMPTY, **data}
    labels = {(name,): data[name] for name in SINGLE if data[name] != library.EMPTY[name]}
    labels.update({("keyword", library.key(word)): word for word in data["keywords"]})
    copies = Counter()
    for part in data["ranges"]:
        words = tuple(part["keywords"])
        name = tuple(part[key] for key in ("start", "end", "name", "notes", "origin")) + words
        copies[name] += 1
        labels[("passage", *name, copies[name])] = part
    if data["range_hold"]:
        spans = [(part["start"], part["end"]) for part in data["ranges"]]
        labels.update({("hold", "range_hold", *span): True for span in spans or [()]})
    if data["favorite"]:
        labels["hold", "favorite"] = True
    if data["project_hold"]:
        labels["hold", "project_hold", data["project"]] = True
    if data["choice"] in ("keep", "protected", "later"):
        labels["hold", "choice", data["choice"]] = True
    return labels


def saved(text):
    """Return each saved label by its name, or None if the labels are damaged."""
    data = library.saved_labels(text)
    return None if data is None else split(data)


def join(labels):
    """Return the clip data that has these labels."""
    data = copy.deepcopy(library.EMPTY)
    for name, value in labels.items():
        if len(name) == 1:
            data[name[0]] = value
        elif name[0] == "keyword":
            data["keywords"].append(value)
        elif name[0] == "passage":
            data["ranges"].append(value)
        elif name[1] != "choice":
            data[name[1]] = True
    return data


def place(name):
    """Return what a label takes up. A clip shows one choice and one project, with its hold."""
    return name[1].replace("_hold", "") if name[0] == "hold" else name[0]


def held(labels):
    return any(name[0] == "hold" for name in labels)


def live(db, volume=None, *, uid=None, only_held=False):
    """Yield each clip version that has labels or that a person cleared, newest change first.

    Damaged labels are None. They count as a hold.
    """
    sql = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='versions'"
    empty = "(SELECT NULL AS id, NULL AS stamp, NULL AS sample, 0 AS reported, 0 AS rejected)"
    table = "versions" if db.execute(sql).fetchall() else empty
    # SQLite finds one clip by its ID only without a condition for the other case.
    single, values = ("", (volume,)) if uid is None else ("AND l.id=?2", (volume, uid))
    for row in db.execute(
        f"""SELECT l.id, l.volume, CAST(l.path AS TEXT) AS path, l.revision, l.held, l.data,
           typeof(l.path) AS path_type, v.stamp, v.sample, v.reported, v.rejected,
           coalesce(c.rowid, 0) AS change, c.origin, c.created
           FROM library l LEFT JOIN {table} v ON v.id=l.id
           LEFT JOIN changes c ON c.id=l.id AND c.revision=l.revision
           WHERE (?1 IS NULL OR l.volume=?1) {single}
           ORDER BY change DESC""",
        values,
    ).fetchall():
        # Nothing can join labels with a damaged path, so they count as damaged too.
        good = row["path_type"] == "text" and library.is_path(row["path"])
        labels = saved(row["data"]) if good else None
        if labels is not None:
            if only_held and not (row["held"] or held(labels)):
                continue
            if not labels and row["origin"] == MOVED:
                continue
        yield row, labels


def listed(index, root, path):
    """Return the ID and the stamp of the clip that the list has at this path."""
    clip = (
        root
        and library.is_path(path)
        and index.execute(
            "SELECT stamp FROM clips WHERE root=? AND path=?", (root["name"], path)
        ).fetchone()
    )
    return (library.clip_id(root, path, clip["stamp"]), clip["stamp"]) if clip else (None, None)


def note(home, index, root, unstored):
    """Save the file stamps of the listed clips with labels before a scan replaces the list.

    Labels of an earlier pyvidsort have no saved stamp yet. A scan can report again what it said
    about a version before it was back in the list. A change that the drive did not confirm adds to
    the list of unstored ones.
    """
    if not used(home) or not root:
        return
    with library.connect(home) as db, flush.noting(unstored), db:
        for row, _ in live(db, root["name"]):
            if catalog.saved_stamp(row["stamp"]) is None or row["reported"]:
                uid, stamp = listed(index, root, row["path"])
                if uid == row["id"]:
                    put(db, uid, folder=str(root["inode"]), stamp=stamp, reported=0)


def forecast(home, index, root):
    """Count the labeled clips of a volume, and those that have no evidence for a move."""
    clips = unchecked = 0
    if used(home):
        with library.connect(home) as db:
            for row, labels in live(db, root["name"]):
                uid, stamp = listed(index, root, row["path"])
                if uid == row["id"] and labels != {}:
                    clips += 1
                    unchecked += not is_sample(row["sample"]) and catalog.coarse_stamp(stamp)
    return clips, unchecked


def compare(root, path, row, now, budget, joined=False):
    """Say whether the file at a path is still the recording that got the labels."""
    # A damaged stamp or sample is no evidence.
    old, new = catalog.saved_stamp(row["stamp"]), json.loads(now)
    # File number, size and modification time. The device number says nothing about the file.
    match = old and old[1:4] == new[1:4]
    # Each write sets a fine change time, and no program can set it back.
    if match and old[4] == new[4] and not catalog.coarse_stamp(now):
        return "untouched"
    if joined:
        return "same"
    if old and not match:
        return "changed"
    if not old or not is_sample(row["sample"]):
        return "unchecked"
    return "same" if sample(root, path, now, budget) == row["sample"] else "changed"


def follow(rows):
    """Follow the undos of one clip version. Return its steps, and what each later undo took back.

    A step is a change with a mark whether it still counts. An undo takes back the change just
    before it, which can be an undo too. An undo of an earlier batch takes back the last step that
    counts and made a difference. The steps after it made none, so they no longer count either.
    If damaged labels hide which step it took back, it counts as a change of its own.
    """
    steps, step, taken = [], None, {}
    for row in rows:
        if row["origin"] in (MOVED, CARRIED):
            step = None
        elif row["origin"] == "undo" and step:
            step["counts"] = not step["counts"]
        elif row["origin"] == library.UNDO_EARLIER and traceable(steps, row):
            for step in reversed([step for step in steps if step["counts"]]):
                step["counts"] = False
                if differs(step["row"]) or not differs(row):
                    taken[row["revision"]] = step["row"]["revision"]
                    break
        else:
            step = {"counts": True, "row": row}
            steps.append(step)
    return steps, taken


def traceable(steps, row):
    """Say whether the history shows which step an undo of an earlier batch took back."""
    if is_damaged(row):
        return False
    counted = (step["row"] for step in reversed(steps) if step["counts"])
    # The first damaged step before it can be the one, or can have made no difference.
    step = next(filter(differs, counted), None)
    return not differs(row) or step is None or not is_damaged(step)


def both(row):
    """Return the labels before and after a change. Damaged labels are None."""
    return library.saved_labels(row["before_data"]), library.saved_labels(row["data"])


@lru_cache(maxsize=1 << 13, typed=True)
def look(before, after):
    """Say whether one of two saved texts is damaged, and whether their labels differ.

    A refused undo follows the same history again for each later change.
    """
    before, after = library.saved_labels(before), library.saved_labels(after)
    return before is None or after is None, before != after


def is_damaged(row):
    return look(row["before_data"], row["data"])[0]


def differs(row):
    """Say whether a change made a difference. Damaged labels can hide one, so they count as one."""
    return any(look(row["before_data"], row["data"]))


def others(db, clip):
    """List the other clip versions of a path. A scan can join them with this one."""
    sql = "SELECT id FROM library WHERE volume=? AND path=? AND id<>?"
    return [uid for (uid,) in db.execute(sql, (clip["volume"], clip["path"], clip["id"]))]


def settled(db, clip, decision):
    """Say whether a scan would do the same without another change that shows the same labels.

    A join compares the times of the changes. So the change matters if another version changed
    after this clip got one of its labels. It also ends the reminder of a Reject.
    """
    uid, ids, choice = clip["id"], others(db, clip), clip["data"]["choice"]
    if (decision or choice != "undecided") and any(row["rejected"] for row, _ in live(db, uid=uid)):
        return False
    if not ids:
        return True
    seen, log = history(db, [uid, *ids])
    sql = "SELECT coalesce(max(rowid), 0) FROM changes WHERE id=?"
    newest = max(db.execute(sql, (other,)).fetchone()[0] for other in seen - {uid})
    sql += " AND origin NOT IN (?,?)"
    if db.execute(sql, (uid, MOVED, CARRIED)).fetchone()[0] < newest:
        return False
    names = split(clip["data"]).keys() - {CHOICE}
    return all(last(log, name).time > newest for name in [*names, *[CHOICE] * decision])


def history(db, ids):
    """Read what persons did to a recording, on these versions and all that were joined with them.

    Return the IDs, and the changes of each label, oldest first. A removed label has the value
    None. SHOWN has the last change on a version that did not show a Reject. SET and the name of a
    hold have the changes that set this hold.
    """
    todo, seen, steps, log = list(ids), set(), [], defaultdict(list)
    while todo:
        uid = todo.pop()
        if uid in seen:
            continue
        seen.add(uid)
        person = None
        rows = db.execute(
            "SELECT rowid AS time, * FROM changes WHERE id=? ORDER BY revision", (uid,)
        ).fetchall()
        steps += follow(rows)[0]
        for row in rows:
            if row["origin"] in (MOVED, CARRIED):
                joined = db.execute("SELECT id FROM changes WHERE batch=?", (row["batch"],))
                todo += [other["id"] for other in joined]
            else:
                person = row
        if person and (saved(person["data"]) or {}).get(CHOICE) != "reject":
            log[SHOWN].append(Event(person["time"], None, person))
    for row in sorted((s["row"] for s in steps if s["counts"]), key=lambda row: row["time"]):
        if row["origin"] == RELEASED:
            # The hold is gone from this one version. An equal hold on another version stays, also
            # on the listed clip.
            continue
        before, after = (saved(row[key]) for key in ("before_data", "data"))
        if before is None or after is None:
            # This change can have set every label again, or replaced a Reject.
            for name in log.keys() - {SHOWN}:
                log[name] = [event for event in log[name] if event.value is not None]
            log[SHOWN].append(Event(row["time"], None, row))
            continue
        # The history does not tell if a person set a label again that the clip still had. In doubt
        # each change does this to the holds, and a change without a difference to all labels.
        same = before == after
        again = {name for name in after if (same or name[0] == "hold") and name != CHOICE}
        if row["origin"] == library.DECISION:
            before[CHOICE] = ""  # A repeated choice is a new one, also "undecided".
        for name in before.keys() | after.keys():
            if before.get(name) != after.get(name) or name in again:
                log[name].append(Event(row["time"], after.get(name), row))
            if name[0] == "hold" and name not in before:
                log[(*SET, *name)].append(Event(row["time"], True, row))
    log[SHOWN].sort(key=lambda event: event.time)
    return seen, log


def last(log, name):
    return log[name][-1] if log.get(name) else NEVER


def merge(own, others, log):
    """Join the labels of versions. Return the new labels of the listed clip and of the others."""

    def ended(name):
        return bool(log.get(name)) and last(log, name).value is None

    def room(kind):
        return kind not in LIMITS or sum(name[0] == kind for name in new) < LIMITS[kind]

    new, versions = {}, [own, *others]
    for labels in versions:
        for name, value in labels.items():
            if len(name) > 1 and name not in new and not ended(name) and room(name[0]):
                new[name] = value
    for name in {name for labels in versions for name in labels if len(name) == 1}:
        values = [labels[name] for labels in versions if name in labels]
        newest = last(log, name).value if log.get(name) else values[0]
        if newest is not None:
            new[name] = newest if newest in values else values[0]
    # A choice or project with an open hold wins. The clip can show only one of each.
    for name, kind in ((CHOICE, "choice"), (PROJECT, "project_hold")):
        holds = [hold for hold in new if hold[:2] == ("hold", kind)]
        if holds:
            newest = max(holds, key=lambda h: (h[2] == last(log, name).value, last(log, h).time))
            new[name] = newest[2]
            for hold in holds:
                if hold != newest:
                    del new[hold]
        elif name == CHOICE and new.get(CHOICE) != "reject":
            new.pop(CHOICE, None)
    new = split(join(new))

    def stays(labels, name):
        if name == CHOICE and labels[name] != "reject":
            name = "hold", "choice", labels[name]
        if len(name) == 1:
            return new.get(name) != labels[name]
        return name not in new and not ended(name)

    spare, *rests = ({n: labels[n] for n in labels if stays(labels, n)} for labels in versions)

    # The version that gave a new value to the listed clip has a free place for the old one. Only a
    # Reject must not get to another version. The scan asks the user about it.
    for kind in {place(name) for name in spare if spare[name] != "reject" or name != CHOICE}:
        free = next((rest for rest in rests if kind not in map(place, rest)), new)
        free.update({name: spare[name] for name in spare if place(name) == kind})
    # One passage with a hold holds all passages of a clip.
    return [split(join(labels)) for labels in (new, *rests)]


def may_reject(same, joined, left, log):
    decision = last(log, CHOICE)
    return (
        decision.value == "reject"
        and any(v.verdict == "untouched" and v.labels.get(CHOICE) == "reject" for v in same)
        and last(log, SHOWN).time < decision.time
        and not any(v.verdict == "unchecked" and v.row["change"] > decision.time for v in left)
        and not any(map(held, joined))
    )


def carry(home, index, volume, budget, fill, unstored):
    """Join the versions of each listed recording. Return the report, and a reached budget.

    The report also counts changes that the drive did not confirm. Those add to the list of
    unstored ones.
    """
    counts = {"moved": 0, "rejects": 0, **dict.fromkeys(LEFT, 0)}
    damaged = []
    report = {"labels": counts, "rejects_to_review": [], "holds_to_review": [], "damaged": damaged}
    stopped = None
    if not used(home):
        return report, stopped
    root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    with library.connect(home) as db, flush.noting(unstored), db:
        paths = defaultdict(dict)
        unread = set()
        for row, labels in live(db, volume):
            if labels is None:
                unread.add(row["id"])
                damaged.append((volume, row["path"], library.DAMAGED))
                continue
            paths[row["path"]][row["id"]] = Version(row, labels, "untouched", True)
        for path, found in paths.items():
            uid, stamp = listed(index, root, path)
            if uid is None or uid in unread:
                continue
            blank = {"sample": None, "rejected": 0}
            current = found.pop(uid, Version(blank, {}, "untouched", True))
            own = current.labels
            if fill and own:
                try:
                    remember(db, root, path, stamp, budget)
                except BudgetReached:
                    fill = False
            if not found or not (own or any(v.labels or v.row["rejected"] for v in found.values())):
                continue
            known, _ = history(db, [uid])
            same, left = [current], []
            for row, labels, *_ in found.values():
                final = True
                try:
                    verdict = compare(root, path, row, stamp, budget, row["id"] in known)
                except (OSError, BudgetReached) as exc:
                    # The next scan tries again.
                    verdict, final = "unchecked", False
                    stopped = exc if isinstance(exc, BudgetReached) else stopped
                (left if verdict in LEFT else same).append(Version(row, labels, verdict, final))
            # A version that was joined with a checked one is the same recording too.
            joined, log = history(db, [uid, *(v.row["id"] for v in same[1:])])
            same += [v for v in left if v.row["id"] in joined]
            left = [v for v in left if v.row["id"] not in joined]
            new, *rests = merge(own, [v.labels for v in same[1:]], log)
            flag = any(v.row["rejected"] for v in same) and last(log, CHOICE).value == "reject"
            reject = "reject" in (own.get(CHOICE), new.get(CHOICE))
            if reject and not may_reject(same, [new, *rests], left, log):
                flag = True
                report["rejects_to_review"].append(path)
                new = {n: new[n] for n in new if n != CHOICE or new[n] != "reject"}
            batch, changed = secrets.token_hex(12), new != own
            for (row, labels, *_), rest in zip(same[1:], rests):
                if rest != labels or not rest or row["id"] not in known:
                    changed = True
                    place = row["id"], volume, path, row["revision"] + 1
                    library.write(db, *place, join(labels), join(rest), batch, MOVED)
                    if not rest:
                        db.execute("DELETE FROM versions WHERE id=?", (row["id"],))
                reported = rest == labels and row["reported"]
                left.append(Version({**row, "reported": reported}, rest, "replaced", True))
            if changed:
                saved = db.execute("SELECT revision FROM library WHERE id=?", (uid,)).fetchone()
                place = uid, volume, path, saved["revision"] + 1 if saved else 1
                library.write(db, *place, join(own), join(new), batch, CARRIED)
                put(db, uid, folder=str(root["inode"]), stamp=stamp, rejected=int(flag))
                content = next((v.row["sample"] for v in same if is_sample(v.row["sample"])), None)
                if content:
                    put(db, uid, sample=content)
                counts["moved"] += any(own.get(name) != value for name, value in new.items())
            for row, labels, reason, final in left:
                if labels and not (final and row["reported"]):
                    counts[reason] += 1
                    if held(labels):
                        report["holds_to_review"].append(path)
                    if final:
                        put(db, row["id"], reported=1)
    counts["rejects"] = len(report["rejects_to_review"])
    report["rejects_to_review"].sort()
    report["holds_to_review"] = sorted(set(report["holds_to_review"]))
    return report, stopped


def sources(db, row, labels, log):
    """Name the version that had each label. A join can put an old value on another version."""
    had, before = [], None
    for change in db.execute("SELECT * FROM changes WHERE id=? ORDER BY revision", (row["id"],)):
        # A release sets no label, and its undo only brings back what the version had before it.
        undone = before == RELEASED and change["origin"] == "undo"
        if change["origin"] not in (MOVED, RELEASED) and not undone:
            had.append(saved(change["data"]) or {})
        before = change["origin"]
    parts = defaultdict(dict)
    for label in labels:
        # The hold of a choice or project belongs to its value.
        name = (place(label),) if (place(label),) in labels else label
        source = row
        if not any(old.get(name) == labels[name] for old in had):
            events = [event.row for event in log.get(name, ()) if event.value == labels[name]]
            source = events[-1] if events else row
        parts[source["id"], source["revision"], source["created"]][label] = labels[label]
    return parts


def overview(index, db, volume=None):
    """List the labels, choices and holds that stay with a version other than the listed clip.

    Add the listed clips whose Reject did not move, until the user decides again.
    """
    roots = {row["name"]: row for row in index.execute("SELECT * FROM roots")}
    if volume is not None and not catalog.is_known(index, volume):
        raise ValueError("Unknown volume.")
    earlier, rejects, damaged = [], [], []
    for row, labels in live(db, volume):
        if labels is None:
            damaged.append((row["volume"], row["path"], library.DAMAGED))
            continue
        uid, _ = listed(index, roots.get(row["volume"]), row["path"])
        clip = {key: row[key] for key in ("id", "volume", "path", "revision")}
        if uid == row["id"]:
            # A later choice of an earlier pyvidsort ends the reminder too.
            if row["rejected"] and (CHOICE not in labels or row["origin"] == CARRIED):
                rejects.append(clip)
            continue
        _, log = history(db, [row["id"]])
        for (source, revision, created), part in sources(db, row, labels, log).items():
            clip = {**clip, "id": source, "revision": revision, "changed_utc": created}
            state = {"held": held(part), "current_id": uid, "data": join(part)}
            # A join can leave the hold of one version on another one. A release needs that ID.
            state.update(holds=holds(part, log), release_id=row["id"] if held(part) else None)
            earlier.append({**clip, **state})
    rejects.sort(key=lambda clip: (clip["volume"], clip["path"]))
    report = {
        "files": len(earlier) + len(rejects),
        "earlier": earlier,
        "rejects_to_review": rejects,
    }
    warnings = library.describe_damaged(damaged, UNLISTED)
    return {**report, "warnings": warnings} if warnings else report


def holds(labels, log):
    """Describe the holds among these labels, with the last time that a person set each one."""
    found = {}
    for name in labels:
        if name[0] == "hold":
            kind, value = name[1], name[2:]
            hold = found.setdefault(kind, {"kind": kind, "set_utc": None})
            if kind == "range_hold":
                hold["ranges"] = hold.get("ranges", 0) + bool(value)
            elif value:
                hold["value"] = value[0]
            times = [event.row["created"] for event in log.get((*SET, *name), ())]
            hold["set_utc"] = max(filter(None, [hold["set_utc"], *times]), default=None)
    order = ("choice", "favorite", "project_hold", "range_hold")
    return [found[kind] for kind in order if kind in found]


def names(paths):
    more = f" and {len(paths) - 5} more" if len(paths) > 5 else ""
    return ", ".join(map(repr, paths[:5])) + more


def count(clips):
    return f"{clips} {'clip' if clips == 1 else 'clips'}"


def describe(report, place=()):
    """Say what happened to the labels of clips with a new ID. Empty when nothing did."""
    labels = report.get("labels")
    if not labels:
        return []
    lines = []
    if labels["moved"]:
        lines.append(
            f"Labels and choices of {count(labels['moved'])} moved to a new clip ID. The file "
            "number, size and modification time match, and so does the change time or a "
            "content sample."
        )
    if labels["rejects"]:
        lines.append(
            f"{count(labels['rejects'])} had a Reject that did not move. Check and decide again: "
            f"{names(report.get('rejects_to_review', []))}"
        )
    left = [reason for reason in LEFT if labels[reason]]
    for reason in left:
        lines.append(
            f"Labels and choices of {count(labels[reason])} stay with an earlier version: "
            f"{LEFT[reason]}."
        )
    if report.get("holds_to_review"):
        lines.append(f"Their holds stay active: {names(report['holds_to_review'])}")
    if left or labels["rejects"]:
        lines.append(f"To list these clips: {commands.history(report['volume'], place=place)}")
    return lines
