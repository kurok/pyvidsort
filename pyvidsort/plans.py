"""Local, single-use plans for reviewed rejects and saved segment decisions."""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import catalog, cleanup, failures, flush, library, marks, purge, retire, wording
from . import quarantine as storage
from .commands import (
    ALL_IN_JSON,
    NEW_PLAN,
    NO_LRF,
    ONLY_OTHERS,
    UNPROTECTED,
    VOLUME_NAME,
    Lines,
    command,
    option,
    place,
)
from .exchange import MAX_FILE
from .options import HELP
from .resources import Budget
from .review import (
    RECONNECT,
    WAY_OUT,
    Blocked,
    CleanupGuards,
    Session,
    Stale,
    active_marks,
    intact,
    is_unchanged,
    overlapping,
    protection,
    reading,
    waiting,
)
from .scan import describe_unmatched, unmatched
from .survivors import Survivors, evidence, live_path

TTL = 300
# A refusal names this many clips or operations. JSON reports list all of them.
LISTED = 5
SCAN_ENTRY = "catalog entry. Scan it again"
NOT_LISTED = "not in the list of the last scan"


def size(value):
    match = re.fullmatch(r"([0-9]+)([KMGT]iB|B)?", value)
    if not match:
        raise ValueError("Use a byte count or an integer followed by KiB, MiB, GiB or TiB.")
    return int(match[1]) << (10 * ("B", "KiB", "MiB", "GiB", "TiB").index(match[2] or "B"))


def commands(plan, parsers, common):
    plan.add_argument(
        "operation", choices=["show"], nargs="?", help="show checks a saved plan again"
    )
    plan.add_argument("file", type=Path, nargs="?", help="with show: the plan file")
    plan.add_argument(
        "--out",
        type=Path,
        help="write a plan with your rejected clips and marked cuts to this new file. It moves "
        "nothing",
    )
    plan.add_argument(
        "--goal", default="0", help=HELP["goal"] + ". The plan says what is missing. Needs --out"
    )
    plan.add_argument(
        "--with-lrf",
        action="store_true",
        help="also quarantine a verified duplicate LRF for each selected whole recording. Needs "
        "--out",
    )
    q = parsers.add_parser(
        "quarantine",
        parents=[common],
        allow_abbrev=False,
        help="verify or apply a locally frozen plan",
    )
    minutes = TTL // 60
    q.add_argument("--plan", type=Path, required=True, help="plan file from plan --out")
    q.add_argument(
        "--approved-revision",
        help="with --apply: use the confirmation that --approve saved for this revision, once and "
        f"within {minutes} minutes",
    )
    m = q.add_mutually_exclusive_group()
    m.add_argument("--preview", action="store_true", help=HELP["preview"])
    m.add_argument(
        "--approve",
        action="store_true",
        help=f"type the confirmation now and save it for one --apply within {minutes} minutes. That "
        "run also needs --approved-revision, or it asks again. This moves nothing",
    )
    m.add_argument(
        "--apply",
        action="store_true",
        help="move the rejected files to quarantine and make the planned cuts after a typed "
        "confirmation",
    )
    r = parsers.add_parser(
        "restore",
        parents=[common],
        allow_abbrev=False,
        help="verify and restore quarantined originals without overwriting",
    )
    r.add_argument(
        "ids",
        metavar="RUN_ID",
        nargs="*",
        help="operation ID. Without one and without --batch, list what can be restored",
    )
    r.add_argument("--volume", required=True, help=HELP["volume"])
    r.add_argument(
        "--keep-both",
        action="store_true",
        help="restore one colliding file under an unused generated sibling name",
    )
    r.add_argument("--batch", help="restore outstanding operations for a plan revision")
    r.add_argument(
        "--at-root",
        type=Path,
        help="recover the same drive at a new mount path or with a new device number",
    )
    m = r.add_mutually_exclusive_group()
    m.add_argument("--preview", action="store_true", help=HELP["preview"])
    m.add_argument(
        "--history",
        action="store_true",
        help="list local operation events, even with the drive offline",
    )
    m.add_argument(
        "--apply",
        action="store_true",
        help="move the originals back after a typed confirmation. For a cut, the edited copy moves "
        "to quarantine",
    )


def database(home):
    db = flush.connect(home / "plans.sqlite")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("""CREATE TABLE IF NOT EXISTS plans (
        digest TEXT PRIMARY KEY, revision TEXT UNIQUE, approved REAL, used INTEGER NOT NULL
    )""")
    return db


def write(index, db, output, plan, home=None):
    target = output.expanduser()
    parent = wording.real_folder(target.parent)
    reason = "Volume {} can contain the folder of the plan file."
    if overlapping(index, parent, reason, tell=waiting, step=RECONNECT + WAY_OUT, home=home):
        raise Stale("Save the private plan outside source folders.")
    data = (json.dumps(plan, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()
    if len(data) > MAX_FILE:
        raise Stale("Plan exceeds 16 MiB. Reduce the reviewed set.")
    with os.fdopen(wording.new_file(parent / target.name), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    with db:
        db.execute(
            "INSERT INTO plans VALUES(?,?,NULL,0)",
            (hashlib.sha256(data).hexdigest(), plan["revision"]),
        )


def load(db, path):
    if not path.is_file() or path.is_symlink():
        wording.input_file(path)
        raise Stale("Choose a local regular plan file.")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        raw = f.read(MAX_FILE + 1)
    row = db.execute(
        "SELECT revision,approved,used FROM plans WHERE digest=?",
        (hashlib.sha256(raw).hexdigest(),),
    ).fetchone()
    if not row or len(raw) > MAX_FILE:
        raise Stale("Unknown or modified plan. Generate a fresh plan in this catalog.")
    if row[2]:
        raise Stale("Plan consumed. Inspect restore history and rescan.")
    plan = json.loads(raw)
    if plan["revision"] != row[0] or plan["schema"] != 1:
        raise Stale("Unexpected plan version.")
    return plan, row[1]


def saved_preview(volume, text, path=None):
    what = f"catalog entry for {path!r}. Scan the volume again" if path else SCAN_ENTRY
    with intact(volume, f"{what} before cleanup."):
        return catalog.saved_lrf(text)


def lrf_change(saved, now):
    """Return the LRF that is not as it was at the review, and what happened to it."""
    if not saved:
        return now["path"], "added"
    if not now:
        return saved["path"], NOT_LISTED
    same = saved["path"] == now["path"]
    return saved["path"], "changed" if same else f"replaced by {now['path']!r}"


def bind_marks(index, session, review):
    """Reopen only saved evidence. Never score new footage into an approval."""
    changed, rows, volume = [], [], session.root["name"]
    for key, _, data in active_marks(review, session.root["name"]):
        if any(session.root[k] != v for k, v in data["root"].items()):
            continue
        item = data["item"]
        sources = data["sources"]
        primary = sources[item["cards"][0]["id"]]
        current = index.execute(
            "SELECT stamp FROM clips WHERE root=? AND path=?",
            (session.root["name"], primary["path"]),
        ).fetchone()
        if not current or current[0] != primary["stamp"]:
            continue
        for source in sources.values():
            row = index.execute(
                "SELECT stamp,lrf FROM clips WHERE root=? AND path=?",
                (session.root["name"], source["path"]),
            ).fetchone()
            same = row and row[0] == source["stamp"]
            lrf = saved_preview(volume, row[1], source["path"]) if same else None
            if not same or lrf != source["companion"]:
                changed.append(key)
                file, reason = source["path"], "changed" if row else NOT_LISTED
                if same:
                    file, reason = lrf_change(source["companion"], lrf)
                rows.append({"path": primary["path"], "file": file, "reason": reason})
                break
        else:
            session.items[key] = item
            session.sources.update(sources)
    if changed:
        title = "Reviewed source, LRF or reference changed. End these marks, then review again."
        lines = [
            f"{title} {UNPROTECTED}",
            *(
                f"  Mark on {row['path']!r} needs {row['file']!r} · {row['reason']}"
                for row in rows[:LISTED]
            ),
        ]
        if len(rows) > LISTED:
            lines.append(f"  {len(rows) - LISTED} more.{ALL_IN_JSON}")
        # A moved file gets a new change time, and then no saved state finds it any more.
        lines.append(
            "This stops every plan of the volume, also for other clips. A file that a mark needs can "
            "have another name now, so pyvidsort cannot rule out that it is a clip of this plan."
        )
        text = Lines(*lines) + marks.blockers(session.home, volume, changed)
        raise Blocked(text, cause="marks", blocked=rows)


def named_marks(session, paths, first=0):
    """Name the marks that use one of these clips, and how to end them. Skip the first cards."""
    keys = [
        key
        for key, item in session.items.items()
        if any(card["path"] in paths for card in item["cards"][first:])
    ]
    return marks.blockers(session.home, session.root["name"], keys)


def snapshot(index, session, review):
    digest = hashlib.sha256()
    volume = session.root["name"]
    for db, statement in (
        (index, "SELECT * FROM clips WHERE root=? ORDER BY path"),
        (review, "SELECT * FROM library WHERE volume=? ORDER BY id"),
    ):
        for row in db.execute(statement, (volume,)):
            digest.update(json.dumps(list(row), default=repr).encode())
    digest.update(json.dumps(session.store.read(session.items), sort_keys=True).encode())
    return digest.hexdigest()


def inspect_whole(session, item, row, run):
    source = item["id"]
    path = live_path(item["path"])
    proxy = json.loads(row["lrf"] or "null")
    session.sources[source] = {
        "path": str(path),
        "stamp": item["stamp"],
        "companion": proxy,
        "lrf": None,
    }
    session.check_target(source)
    cleanup.check_path(session, path, None, proxy["path"] if proxy else None)
    return {
        "id": run,
        "source": source,
        "path": str(path),
        "output": None,
        "archive": f"{storage.VAULT}/{run}/original{catalog.suffix(path)}",
        "cuts": [],
        "retain": [],
        "lrf": proxy["path"] if proxy else None,
        "whole": {
            "id": source,
            "revision": item["revision"],
            "choice": "reject",
            "reason": item["data"]["reason"],
        },
        "potential_bytes": item["bytes"],
        "extra_bytes": 0,
    }


def matching_preview(session, row, companion, budget, clip):
    other = json.loads(row["lrf"] or "null")
    if not other or not companion["bytes"]:
        return None
    candidate = evidence(
        session, other["path"], other["stamp"], budget, clip, "The LRF of its possible copy"
    )
    if (
        candidate["sha256"] != companion["sha256"]
        or candidate["bytes"] != companion["bytes"]
        or json.loads(candidate["stamp"])[:2] == json.loads(companion["stamp"])[:2]
    ):
        return None
    storage.check_pair(row["path"], candidate["path"])
    return candidate


def suggested(session, name, *words):
    """Quote a command for the terminal. Never print control characters from a volume name."""
    volume = option("--volume", session.root["name"])
    return command(name, *volume, *words, *place(session.home))


def refusal(session, cause, title, rows, advice, **details):
    """Name each blocker and its next step. Show the total when the text is shortened."""
    lines = [title]
    for row in rows[:LISTED]:
        name = repr(row["path"]) if row["path"] else "unknown file"
        uid = f"{row['id'] or 'unknown ID'} " if "id" in row else ""
        lines.append(f"  {uid}{name} · {row['reason']}")
        if row.get("command"):
            lines.append("    " + row["command"])
        if row.get("folder"):
            lines.append("    Quarantine folder: " + row["folder"])
    if len(rows) > LISTED:
        lines.append(f"  {len(rows) - LISTED} more.{ALL_IN_JSON}")
    named = any("--volume" in row.get("command", "") for row in rows)
    if named and not session.root["name"].isprintable():
        lines.append(VOLUME_NAME)
    return Blocked(Lines(*lines, *advice), cause=cause, blocked=rows, **details)


def take_back(session, path, item, whole):
    """Return the command that takes back a reject, or that opens the review to clear marks."""
    if path in whole:
        return command("decide", item["id"], "--undecided", *place(session.home))
    return suggested(session, "web", "--workspace")


def unusable(session, selection, targets, by_path, active):
    """Name each clip of a selection that has nothing to plan."""
    rows = []
    for path in dict.fromkeys(selection):
        item = by_path.get(path)
        if path in targets:
            if selection.count(path) == 1:
                continue
            reason = "named more than once"
        elif path in active:
            reason = "already in quarantine"
        else:
            reason = "no reject and no cut" if item else NOT_LISTED
        rows.append({**({"id": item["id"]} if item else {}), "path": path, "reason": reason})
    title = "Use distinct relative paths with pending reviewed decisions."
    advice = "Leave these out of the selection, or reject or mark them first. To see the paths of this volume:"
    return refusal(session, "selection", title, rows, [advice, "  " + suggested(session, "find")])


def reserved_refusal(session, targets, by_path, reserved, pending):
    """Name the reviewed recordings whose places are still needed for recovery."""
    rows = [
        {
            "id": by_path[path]["id"],
            "path": path,
            "reason": "file name needed by a clip in quarantine",
            "command": suggested(session, "restore", reserved[path]["id"], "--preview"),
        }
        for path in sorted(targets)
    ]
    advice = ["Restore or purge the earlier entry first, then scan and review again."]
    if pending:
        advice.append(ONLY_OTHERS)
    return refusal(
        session,
        "reserved_path",
        "A clip in quarantine needs these file names.",
        rows,
        advice,
    )


def conflicting(session, by_path, conflicts):
    """Refuse clips with a reject and a mark that wants something else."""
    names = ", ".join(map(repr, sorted(conflicts)[:LISTED]))
    title = "Whole-clip rejection conflicts with segment choices or a reviewed reference."
    lines = [f"{title} Clips: {names}. {UNPROTECTED} End the marks below, or take back the reject:"]
    lines += [
        "  " + command("decide", by_path[path]["id"], "--undecided", *place(session.home))
        for path in sorted(conflicts)[:LISTED]
    ]
    if len(conflicts) > LISTED:
        lines.append(f"  {len(conflicts) - LISTED} more.{ALL_IN_JSON}")
    text = Lines(*lines) + named_marks(session, conflicts)
    rows = [{"id": by_path[path]["id"], "path": path} for path in sorted(conflicts)]
    return Blocked(text, cause="conflict", blocked=rows)


def referenced_recordings(session):
    """Find files that another recording's marks still use."""
    return {
        side["path"]
        for item in session.items.values()
        for side in item["cards"][1:]
        if side["path"] != item["cards"][0]["path"]
    }


def reference_refusal(session, by_path, needed):
    rows = [{"id": by_path[path]["id"], "path": path} for path in sorted(needed)]
    text = (
        "A referenced recording must remain available. Marks on other passages use "
        f"{', '.join(repr(row['path']) for row in rows[:LISTED])}. End these marks first. "
        f"{UNPROTECTED}"
    )
    text += named_marks(session, needed, first=1)
    return Blocked(text, cause="reference", blocked=rows)


def outdated(session, previous, plan):
    """Name the clips that are not as in the saved plan. A change elsewhere can have no clip."""
    old, new = ({r["path"]: r for r in p["recordings"]} for p in (previous, plan))
    rows = [
        {"path": path, "reason": "not as in the plan"}
        for path in sorted(old.keys() | new.keys())
        if old.get(path) != new.get(path)
    ]
    return refusal(
        session,
        "outdated",
        "Plan, volume, decisions or survivor changed. Review again.",
        rows,
        [NEW_PLAN],
    )


def interrupted(session, records):
    rows, steps = [], []
    for record in records:
        reason, step = purge.next_step(session, record)
        steps.append(step)
        rows.append(
            {
                **{k: record.get(k) for k in ("id", "path", "state")},
                "reason": reason,
                "command": suggested(session, *step),
                **({"folder": record["archive"]} if record.get("damaged") else {}),
            }
        )
    advice = []
    damaged = [record for record in records if record.get("damaged")]
    stays_blocked = any(record["state"] not in storage.FINISHED for record in damaged)
    if damaged:
        advice.append(storage.STAYS_BLOCKED if stays_blocked else storage.BLOCKED_BY_LRF)
        ends = [
            "  " + storage.retire_command(session.home, session.root["name"], record["handle"])
            for record in damaged
            if record["state"] not in storage.FINISHED
        ]
        if ends:
            advice.append("To see what is known about an entry, and what to do before that:")
            advice += ends[:LISTED]
    if any("--history" in step for step in steps):
        advice.append("For restore --history, inspect the quarantine folder by hand first.")
    if any("--close-missing" in step for step in steps):
        advice.append(
            "For --close-missing, first look for the file in its quarantine folder, in the Trash "
            "and where you may have put it."
        )
    if any("--preview" in step for step in steps):
        advice.append("Read each preview, then run its command with --apply instead of --preview.")
    last = "Rescan before you plan again."
    if any("restore" in step and "--preview" in step for step in steps):
        last += " A restored clip can lose its decision, so review it again."
    return refusal(
        session,
        "interrupted",
        f"Recover interrupted operations first. This volume has {len(rows)}.",
        rows,
        # A new scan cannot help while a damaged entry blocks every plan.
        advice if stays_blocked else [*advice, last],
    )


def check_recordings(index, session, targets, pending, by_path, whole):
    """Name every recording that blocks this plan before reading any file in full.

    The checks of each recording still decide. This only reports their refusals together.
    """
    rows = []
    for path in sorted(targets):
        live = session.directory / path
        if not is_unchanged(live, json.loads(by_path[path]["stamp"])[1:5]):
            reason = "changed" if os.path.lexists(live) else "missing or no access"
            rows.append({"id": by_path[path]["id"], "path": path, "reason": reason})
    if rows:
        # A lost drive must not look like changed files.
        session.check_volume()
        raise refusal(
            session,
            "changed",
            f"Changed on disk since the scan: {len(rows)} of {len(targets)} recordings in this plan.",
            rows,
            [
                "Rescan, then review them again. A decision applies only to the version you reviewed."
            ],
        )
    protected = {
        clip["path"]: protection(clip)
        for clip in index.execute(
            "SELECT path,protections,companions,failure FROM clips WHERE root=?",
            (session.root["name"],),
        )
    }
    volume = session.root["name"]
    damaged = [(volume, p, k) for p in sorted(targets) for k in library.damage(by_path[p])]
    if damaged:
        raise Stale(library.refusal(damaged))
    for path in sorted(targets):
        if not protected[path]:
            continue
        uid = by_path[path]["id"]
        rows.append(
            {
                "id": uid,
                "path": path,
                "reason": "protected: " + ", ".join(protected[path]),
                "decision": "reject" if path in whole else "segments",
                "command": take_back(session, path, by_path[path], whole),
            }
        )
    if rows:
        advice = ["Change these decisions."]
        if any(row["decision"] == "segments" for row in rows):
            advice = ["Change these decisions. Clear segment marks under Preview cleanup."]
        if any(not protected[path] for path in pending):
            advice.append(ONLY_OTHERS)
        advice.append("A rescan helps only after the cause of the protection is gone.")
        advice += sorted({failures.advice(protected[path]) for path in targets} - {""})
        raise refusal(
            session,
            "protected",
            f"Protected since the review: {len(rows)} of {len(targets)} recordings in this plan.",
            rows,
            [" ".join(advice)],
        )


def freeze(index, home, volume, goal, *, previous=None, budget=None, paths=None, with_lrf=False):
    session = Session.recovery(index, home, volume)
    session.check_volume()
    root = session.root
    if not root["complete"]:
        raise Stale("Incomplete scan. Finish scanning before cleanup.")
    history = storage.Journal(session).records()
    if stopped := cleanup.recovery_blockers(history):
        raise interrupted(session, stopped)
    reserved_names = cleanup.reserved_paths(history)
    with library.connect(home) as review:
        bind_marks(index, session, review)
        version = snapshot(index, session, review)
        unread = []
        items = library.records(index, review, {"volume": volume}, damaged=unread)
    selected, keep, _ = cleanup.groups(session)
    by_path = {i["path"]: i for i in items}
    whole = {i["path"] for i in items if i["data"]["choice"] == "reject"}
    reviewed = whole | set(selected)
    selection = previous["selection"] if previous else sorted(paths or [])
    reserved = {
        path: entry
        for path in reviewed.union(selection)
        if (entry := cleanup.reservation(session.directory, reserved_names, path))
    }
    waiting = {
        path
        for path in reviewed
        if not cleanup.quarantined_version(by_path[path], reserved.get(path))
    }
    targets = waiting
    if unread and (not targets or not targets.issuperset(selection)):
        # The decisions of these clips cannot be found until a scan repairs the entries.
        raise Stale(library.refusal(unread))
    if selection:
        if len(set(selection)) != len(selection) or not set(selection).issubset(targets):
            raise unusable(session, selection, targets, by_path, reserved)
        targets = set(selection)
    # Nobody can tell whether a person rejected these clips. A list of clips leaves them out on
    # purpose, but a plan for the volume must say so.
    session.left_out = [] if selection else [c for c in unread if c[2] == library.DAMAGED]
    if not targets:
        raise Stale("No pending reviewed rejects or segment cuts on this volume.")
    if blocked := targets.intersection(reserved):
        raise reserved_refusal(session, blocked, by_path, reserved, waiting - reserved.keys())
    if conflicts := (targets & whole).intersection(set(selected) | set(keep)):
        raise conflicting(session, by_path, conflicts)
    if needed := targets.intersection(referenced_recordings(session)):
        raise reference_refusal(session, by_path, needed)
    if len(targets) > 32:
        raise Stale("Select up to 32 recordings per confirmation with repeated --clip paths.")
    revision = previous["revision"] if previous else secrets.token_hex(16)
    runs = {r["path"]: r["id"] for r in previous["recordings"]} if previous else {}
    paired = {}
    if previous:
        paired = {
            r["path"]: r["paired_lrf"]["id"] for r in previous["recordings"] if r.get("paired_lrf")
        }
        with_lrf = bool(paired)
    survivors = Survivors(session, history, budget)

    def verify(path, clip=None):
        return survivors.proof(path, by_path[path]["stamp"], clip, "Its reference")

    pending = []
    with storage.directory(session) as folder:
        storage.require_moves(folder)
        free = storage.available(folder)
        vault = storage.info_at(folder, storage.VAULT)
        if vault:
            with storage.directory(session, storage.VAULT):
                pass
    retire.check_decisions(session, [(path, by_path[path]["stamp"]) for path in sorted(targets)])
    check_recordings(index, session, targets, waiting - reserved.keys(), by_path, whole)
    guards = CleanupGuards(session)
    for path in sorted(targets):
        item = by_path[path]
        survivors.check_target(path, item["stamp"])
        run = runs.get(path) or secrets.token_hex(16)
        if path in whole:
            row = index.execute(
                "SELECT lrf FROM clips WHERE root=? AND path=?", (volume, path)
            ).fetchone()
            lrf = catalog.saved_lrf(row["lrf"])
            guards.check(path, json.loads(item["stamp"]), [], lrf=lrf)
            p = inspect_whole(session, item, row, run)
        else:
            p = cleanup.recording(session, selected[path], keep[path], run, guards=guards)
        p["batch"] = revision
        p["original"] = verify(path)
        proxy = session.sources[p["source"]]["companion"]
        p["companion"] = (
            evidence(session, proxy["path"], proxy["stamp"], budget, path, "Its LRF")
            if proxy
            else None
        )
        if with_lrf:
            if not p.get("whole") or not p["companion"]:
                reason = "has no paired LRF" if p.get("whole") else "has cuts and no reject"
                raise Blocked(
                    Lines(
                        "Select only rejected whole recordings with one paired LRF. "
                        f"{path!r} {reason}. {NO_LRF} {ONLY_OTHERS}"
                    ),
                    cause="LRF",
                    path=path,
                )
            storage.check_pair(path, p["companion"]["path"])
            survivors.check_target(p["companion"]["path"], p["companion"]["stamp"], path)
            library.check_hold(home, volume, p["companion"]["path"])
        p["references"] = [
            verify(ref, path)
            for ref in sorted({m["reference"] for m in p.get("marks", []) if m["reference"]})
        ]
        pending.append(p)

    # Include original bytes from trims, even though each trim leaves a new edit.
    counts = Counter(p["original"]["sha256"] for p in pending)
    for p in pending:
        path = p["path"]
        original = p["original"]
        shared = counts[original["sha256"]] > 1 or survivors.matches_archive(original)
        p["survivor"] = None
        if not p["output"] or shared:
            for row, candidate in survivors.alternatives(original, reviewed):
                if with_lrf:
                    keeper = matching_preview(session, row, p["companion"], budget, path)
                    if not keeper:
                        continue
                    preview_id = paired.get(path) or secrets.token_hex(16)
                    suffix = catalog.suffix(p["lrf"])
                    p["paired_lrf"] = {
                        "id": preview_id,
                        "survivor": keeper,
                        "archive": f"{storage.VAULT}/{preview_id}/original{suffix}",
                    }
                p["survivor"] = candidate
                break
        if shared and not p["survivor"]:
            rows = [
                {
                    "id": by_path[p["path"]]["id"],
                    "path": p["path"],
                    "reason": "same content, in this plan",
                    "command": take_back(session, p["path"], by_path[p["path"]], whole),
                }
                for p in pending
                if p["original"]["sha256"] == original["sha256"]
            ]
            raise survivors.no_survivor(original, rows)
        if with_lrf and not p.get("paired_lrf"):
            raise survivors.no_pair(original)
        p["last_copy"] = not p["output"] and not p["survivor"]
        unread_copies = survivors.unread_copies(original) if p["last_copy"] else []
        if unread_copies:
            p["unread_copies"] = unread_copies
        p["projected_bytes"] = (
            0 if p["last_copy"] else min(p["original"]["allocated_bytes"], p["potential_bytes"])
        )
        if with_lrf:
            p["projected_bytes"] += min(p["companion"]["allocated_bytes"], p["companion"]["bytes"])
    projected = sum(p["projected_bytes"] for p in pending)
    extra = sum(p["extra_bytes"] for p in pending)
    if free < storage.RESERVE + extra:
        raise Stale("Insufficient staging space and reserve.")
    if budget:
        budget.check()
    loose = []
    folders = {}
    for p in pending:
        path = Path(p["path"])
        folders.setdefault(path.parent, []).append(path.name)
    for parent, clips in folders.items():
        with storage.directory(session, parent) as folder:
            names = os.listdir(folder)
        loose.extend((parent / name).as_posix() for name in unmatched(names, clips))
    public = [{k: v for k, v in p.items() if k != "source"} for p in pending]
    plan = {
        "schema": 1,
        "revision": revision,
        "selection": selection,
        "volume": volume,
        "root": root,
        "snapshot": version,
        "recordings": public,
        "unmatched": sorted(loose),
        "files": len(public),
        "free_bytes": free,
        "immediate_bytes": 0,
        "guaranteed_bytes": 0,
        "extra_bytes": extra,
        "projected_bytes": projected,
        "goal_bytes": goal,
        "remaining_bytes": max(0, goal - projected),
    }
    if previous and {**plan, "free_bytes": previous["free_bytes"]} != previous:
        raise outdated(session, previous, plan)
    return plan, session, pending


def show(plan):
    print(
        f"Revision {plan['revision']} · volume {plan['volume']!r} · {plan['free_bytes']:,} bytes free"
    )
    for item in plan["recordings"]:
        print(item["id"], repr(item["path"]), item["original"]["bytes"], "bytes")
        print("  Quarantine", repr(item["archive"]))
        if item.get("whole"):
            print("  Reject", repr(item["whole"]["reason"]))
        for mark in item.get("marks", []):
            print(" ", mark["choice"], mark["range"], repr(mark["reason"]), repr(mark["reference"]))
        if item.get("paired_lrf"):
            pair = item["paired_lrf"]
            print(
                "  Also quarantine",
                repr(item["lrf"]),
                item["companion"]["bytes"],
                "bytes",
                pair["id"],
            )
            print("  LRF destination", repr(pair["archive"]))
            print(
                "  Exact LRF survivor",
                repr(pair["survivor"]["path"]),
                "· separate restore and purge ID",
            )
        elif item["companion"]:
            print("  Leave companion in place", repr(item["companion"]["path"]))
        if item["last_copy"]:
            print("  LAST COPY · reversible isolation only · no eligible purge")
            if item.get("unread_copies"):
                print("  A copy does not count.", library.damaged_labels(item["unread_copies"]))
        elif item["output"]:
            print("  Encode", repr(item["output"]), "retaining", item["retain"])
        if item["survivor"]:
            print("  Verified survivor", repr(item["survivor"]["path"]))
    for line in describe_unmatched(plan["unmatched"]):
        print(line)
    print("Quarantine frees 0 bytes. Estimated staging", plan["extra_bytes"], "bytes.")
    print(
        "Projected after separate purge",
        plan["projected_bytes"],
        "bytes. Unmet goal",
        plan["remaining_bytes"],
        "bytes. Guaranteed 0.",
    )


def interactive(args):
    if args.json or not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Stale("Approval requires a local interactive terminal.")


def confirm(phrase):
    try:
        answer = input(f"Type {phrase} to confirm or press Enter to cancel > ")
    except EOFError:
        answer = ""
    if answer != phrase:
        wrong = "The phrase did not match, so nothing was moved. Run the command again."
        raise Stale(wrong if answer else "Cancelled.")


def stopped_at(item, exc):
    """Name the clip in an error. The checks of one file do not know its clip."""
    name, text = repr(item["path"]), wording.plain(exc)
    text = text if name in text else f"Stopped at {name}. " + text
    return {"id": item["id"], "path": item["path"], "error": text}


def apply(index, session, pending, plan, *, stopped=None, progress=None):
    journal = storage.Journal(session)
    result = {"revision": plan["revision"], "entries": [], "errors": [], "immediate_bytes": 0}
    for position, item in enumerate(pending, 1):
        if stopped and stopped():
            result["paused"] = True
            break

        def update(message, position=position):
            if progress:
                progress(f"{position} of {len(pending)} · {message}")

        try:
            update("Rechecking decisions and survivors")

            def recheck(item=item, *, prepared=False):
                session.check_volume()
                session.check_target(item["source"])
                # An intent is not an earlier quarantine of its own source.
                history = journal.records()
                if prepared:
                    own = {item["id"]}
                    if item.get("paired_lrf"):
                        own.add(item["paired_lrf"]["id"])
                    history = [r for r in history if r["id"] not in own]
                survivors = Survivors(session, history)
                survivors.check_target(item["path"], item["original"]["stamp"])
                if survivors.matches_archive(item["original"]) and not item["survivor"]:
                    raise Stale(
                        "A new quarantine requires a verified survivor. Rebuild the plan. A copy of "
                        f"{item['path']!r} is in quarantine now."
                    )
                CleanupGuards(session).check(
                    item["path"],
                    json.loads(item["original"]["stamp"]),
                    item["cuts"],
                    lrf=item["companion"],
                )
                cleanup.check_path(session, Path(item["path"]), item["output"], item["lrf"])
                with library.connect(session.home) as db:
                    if snapshot(index, session, db) != plan["snapshot"]:
                        raise Stale(Lines(f"Catalog or decisions changed. {NEW_PLAN}"))
                proofs = [
                    ("Its LRF", item["companion"]),
                    ("Its surviving copy", item["survivor"]),
                    *(("Its reference", proof) for proof in item["references"]),
                ]
                if item.get("paired_lrf"):
                    survivors.check_target(item["lrf"], item["companion"]["stamp"], item["path"])
                    library.check_hold(session.home, session.root["name"], item["lrf"])
                    proofs.append(("The LRF of its surviving copy", item["paired_lrf"]["survivor"]))
                clip = item["path"]
                for role, proof in proofs:
                    if not proof:
                        continue
                    file = proof["path"]
                    if prepared:
                        with reading(session, clip, file, role, storage.STOPPED):
                            storage.check_proof(session, proof)
                    elif evidence(session, file, proof["stamp"], None, clip, role) != proof:
                        raise Stale(
                            f"A survivor, reference or companion changed. {clip!r} needs {file!r}. "
                            "Scan the volume again, then make a new plan."
                        )

            recheck()
            with storage.directory(session) as fd:
                if storage.available(fd) < storage.RESERVE + item["extra_bytes"]:
                    raise Stale("Insufficient free space.")
            entry = storage.execute(session, item, journal, recheck, update)
            result["entries"].append(
                {"id": entry["id"], "state": entry["state"], "path": entry["path"]}
            )
            if item.get("paired_lrf"):
                result["entries"].append(
                    {"id": item["paired_lrf"]["id"], "state": entry["state"], "path": item["lrf"]}
                )
        except (OSError, ValueError, sqlite3.Error) as exc:
            result["errors"].append(stopped_at(item, exc))
            break
    return result


def quarantine(index, db, home, args):
    if args.approved_revision and not args.apply:
        raise ValueError("Use --approved-revision with --apply only.")
    stored, approved = load(db, args.plan)
    saved = args.approved_revision
    if saved:
        if saved != stored["revision"] or approved is None or not 0 <= time.time() - approved < TTL:
            raise Stale("No matching unexpired approval.")
        # Consume before touching either drive. An offline attempt needs fresh review.
        with db:
            db.execute("UPDATE plans SET used=1 WHERE revision=?", (saved,))
    plan, session, pending = freeze(
        index, home, stored["volume"], stored["goal_bytes"], previous=stored
    )
    if not (args.approve or args.apply):
        return plan
    if not saved:
        interactive(args)
        show(plan)
        started = time.monotonic()
        for item in pending:
            if item["last_copy"]:
                confirm("ISOLATE " + item["id"][:8])
        confirm("QUARANTINE " + plan["revision"][:8])
        if time.monotonic() - started >= TTL:
            raise Stale("Confirmation expired.")
        if args.approve:
            with db:
                db.execute(
                    "UPDATE plans SET approved=? WHERE revision=?", (time.time(), plan["revision"])
                )
            return {
                "approved_revision": plan["revision"],
                "expires_in_seconds": TTL,
                "immediate_bytes": 0,
            }
        with db:
            db.execute("UPDATE plans SET used=1 WHERE revision=?", (plan["revision"],))
        plan, session, pending = freeze(
            index, home, stored["volume"], stored["goal_bytes"], previous=stored
        )
    if saved and not 0 <= time.time() - approved < TTL:
        raise Stale("Approval expired while verifying the plan.")
    return apply(index, session, pending, plan)


class RemountedRecovery(Session):
    """Verify a temporary restore path or a new device number.

    The catalog and the journal keep the saved mapping.
    """

    def attach(self, directory):
        self.mapping = self.root
        self.directory = directory
        try:
            device = catalog.identity(directory)[0]
        except OSError as exc:
            raise Stale("Recovery requires the scanned folder at a real path.") from exc
        if catalog.inside(directory, self.home) or catalog.inside(self.home, directory):
            raise Stale("Recovery and private work directories must be separate.")
        self.renumbered = device != self.mapping["device"]
        self.root = {**self.mapping, "device": device}

    @property
    def saved_root(self):
        return self.mapping

    def live(self, identity):
        same = identity[0] == self.mapping["device"]
        return [self.root["device"], *identity[1:]] if same else identity

    def check_volume(self):
        old = Path(self.mapping["path"])
        if self.directory == old and not self.renumbered:
            raise Stale(
                "The old root is still present with its saved device number. "
                "Use the command without --at-root."
            )
        if self.directory != old:
            try:
                old.lstat()
            except FileNotFoundError:
                pass
            else:
                raise Stale(
                    "The old root is still present or has been reused. Inspect both locations."
                )
        if not catalog.online({**self.root, "path": str(self.directory)}):
            raise Stale("Recovery requires the same directory identity at a real path.")
        self.check_generation()

    def check_entry(self, record):
        """Without the device number, only its recovery folder ties an entry to this drive."""
        try:
            with storage.directory(self, record["archive"]) as vault:
                purge.check_manifest(vault, record)
        except FileNotFoundError as exc:
            raise Stale("The recovery folder is missing. This can be another drive.") from exc


def restore(index, home, args):
    if args.history:
        if args.keep_both or args.at_root or args.ids or args.batch:
            raise Stale("Use --history with a volume name only.")
        session = Session.recovery(index, home, args.volume, marks=False)
        journal = storage.Journal(session)
        events = journal.events()
        return {
            "volume": args.volume,
            "entries": [
                {
                    **{k: r.get(k) for k in ("id", "state", "batch", "path", "restore_target")},
                    "events": events.get(r["id"], []),
                    **(
                        {k: r[k] for k in ("archive", "damaged", "handle", "retired") if k in r}
                        if r.get("damaged")
                        else {}
                    ),
                }
                for r in journal.records()
            ],
        }
    if args.keep_both and (len(args.ids) != 1 or args.batch):
        raise Stale("Resolve a conflict for one explicit operation ID at a time.")
    if args.at_root is not None:
        session = RemountedRecovery.recovery(index, home, args.volume, marks=False)
        journal = storage.Journal(session)
        session.attach(args.at_root.expanduser().absolute())
    else:
        session = Session.recovery(index, home, args.volume, marks=False)
        journal = storage.Journal(session)
    renumbered = args.at_root is not None and session.renumbered
    session.check_volume()
    rows = journal.records()
    if args.batch and args.ids or len(set(args.ids)) != len(args.ids):
        raise Stale("Choose distinct operation IDs or one batch revision.")

    damaged = [r for r in rows if r.get("damaged")]
    for row in damaged:
        if row["id"] in args.ids or row["handle"] in args.ids:
            raise Stale(row["damaged"])
    # Nobody has to do anything about a retired one.
    damaged = [r for r in damaged if r["state"] != storage.RETIRED]

    def can_restore(row):
        return not row.get("damaged") and (
            row["state"] in {"prepared", "restoring", "applied"}
            or (row["state"] == "purging" and row["purge"]["prior"] == "applied")
        )

    def unavailable(rows):
        """Name damaged entries without stopping the work on the others."""
        return [
            {**{k: r[k] for k in ("id", "state", "path", "archive") if r[k]}, "error": r["damaged"]}
            for r in rows
        ]

    selected = [
        r
        for r in rows
        if can_restore(r) and (r["id"] in args.ids or args.batch and r.get("batch") == args.batch)
    ]
    if args.ids and len(selected) != len(args.ids) or (args.batch or args.apply) and not selected:
        raise Stale("Choose outstanding recovery IDs or a pending plan revision.")

    def summary(r):
        item = {k: r.get(k) for k in ("id", "batch", "state", "path", "output", "archive")}
        if args.keep_both or r.get("restore_target"):
            item["restore_target"] = str(storage.restore_path(r, args.keep_both))
        if r.get("master_id") or r.get("preview_id"):
            item["related_id"] = r.get("master_id") or r["preview_id"]
        if args.at_root is not None:
            item["recovery_root"] = str(session.directory)
        if renumbered:
            item["device_changed"] = True
        return item

    def listed(r):
        item = summary(r)
        if renumbered:
            try:
                session.check_entry(r)
                item["recovery_folder_matches"] = True
            except (OSError, ValueError):
                item["recovery_folder_matches"] = False
        return item

    if not (args.ids or args.batch):
        entries = [listed(r) for r in rows if can_restore(r)]
        return {"entries": entries, **({"errors": unavailable(damaged)} if damaged else {})}
    for row in selected:
        if renumbered:
            session.check_entry(row)
        try:
            storage.restore(
                session, row, journal, lambda message: None, preview=True, keep_both=args.keep_both
            )
        except Blocked:
            raise
        except Stale as exc:
            # The checks of one file do not know which clip it is.
            text = f"{row['path']!r} cannot be restored now. " + str(exc)
            raise Blocked(text, cause="restore", path=row["path"]) from exc
    result = {"entries": [summary(r) for r in selected], "applied": False, "errors": []}
    if args.batch:
        # Only an entry with another readable revision is certainly not part of this plan.
        result["errors"] = unavailable(
            r
            for r in damaged
            if r["state"] not in storage.FINISHED and r["batch"] in (None, args.batch)
        )
    if not args.apply:
        return result
    interactive(args)
    if args.at_root is not None:
        print("Restore at verified alternate root", repr(str(session.directory)))
    for row in selected:
        target = str(storage.restore_path(row, args.keep_both))
        print(row["id"], "Restore", repr(target), "Archive edit", repr(row["output"]))
        if target != row["path"]:
            print("  Leave existing path untouched", repr(row["path"]))
    if renumbered:
        print("The device number of this drive changed. Its recovery folders match the journal.")
    if args.at_root is not None:
        print("A clone or copy of the drive can look the same. Disconnect it before you continue.")
    started = time.monotonic()
    confirm(("SAME DRIVE " if renumbered else "") + "RESTORE " + str(len(selected)))
    if time.monotonic() - started >= TTL:
        raise Stale("Restore confirmation expired.")
    result["entries"] = []
    for row in selected:
        try:
            session.check_volume()
            if row not in journal.records():
                raise Stale("Recovery record changed.")
            if renumbered:
                session.check_entry(row)
            if row["state"] == "purging":
                purge.recover_pending(session, row, journal, keep_both=args.keep_both)
            storage.restore(session, row, journal, lambda message: None, keep_both=args.keep_both)
            result["entries"].append(summary(row))
            result["applied"] = True
        except (OSError, ValueError, sqlite3.Error) as exc:
            result["errors"].append(stopped_at(row, exc))
            break
    if result["applied"]:
        print(
            "Labels, choices and holds stay with the old name."
            if args.keep_both
            else "Scan again. If the clip has a new ID, the scan moves its tags, ratings, ranges and "
            "notes, but not a Reject. It reports labels that cannot move."
        )
    return result


def warned(plan, session):
    # The file of this plan exists now, and it stays as it is.
    repeat = "then make a new plan with a new file name"
    warnings = library.describe_damaged(session.left_out, library.LEFT_OUT, repeat)
    return {**plan, "warnings": warnings} if warnings else plan


def execute(index, home, args):
    if args.redact:
        raise Stale("Use itemized local review for cleanup plans.")
    if args.command == "restore":
        return restore(index, home, args)
    with closing(database(home)) as db:
        if args.command == "quarantine":
            return quarantine(index, db, home, args)
        budget = Budget(home, args.max_bytes, args.max_seconds, args.min_free_mib << 20, args.duty)
        if args.operation and args.clip or args.force or args.originals:
            raise Stale("Use the full volume and saved decisions for a frozen plan.")
        if args.operation:
            if not args.file or args.out or args.volume or args.goal != "0" or args.with_lrf:
                raise Stale("Use plan show FILE.")
            stored, _ = load(db, args.file)
            plan, session, _ = freeze(
                index, home, stored["volume"], stored["goal_bytes"], previous=stored, budget=budget
            )
            return warned(plan, session)
        if not args.volume or not args.out or args.file:
            raise Stale("Use plan --volume NAME --out FILE.")
        plan, session, _ = freeze(
            index,
            home,
            args.volume,
            size(args.goal),
            budget=budget,
            paths=args.clip,
            with_lrf=args.with_lrf,
        )
        write(index, db, args.out, plan, home)
        return warned(plan, session)
