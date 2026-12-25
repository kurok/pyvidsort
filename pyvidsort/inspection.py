"""Versioned whole-clip choices and verified pair checks for private review."""

import shutil

from . import catalog, library
from .duplicates import Clip, identical
from .resources import Budget, BudgetReached
from .review import Stale


def details(item):
    data = item["data"]
    return {
        # The ID belongs to this version of the file. The page remembers a full comparison by it.
        "clip": item["id"],
        "revision": item["revision"],
        "choice": data["choice"],
        "project": data["project"],
        "location": data["location"],
        "tags": data["keywords"],
        "held": library.held(data) or bool(item["protections"]),
    }


def queue(session, snapshot):
    from contextlib import closing

    size = shutil.disk_usage(session.directory)
    snapshot.update(free=size.free, total=size.total)
    if not snapshot["items"]:
        return snapshot
    with closing(catalog.connect(session.home)) as index, library.connect(session.home) as db:
        volume = session.root["name"]
        paths = {s["path"] for s in session.sources.values()}
        known = {
            i["path"]: details(i)
            for i in library.records(index, db, {"volume": volume})
            if i["path"] in paths
        }
        for row in snapshot["items"]:
            row["cards"] = [dict(card, **known[card["path"]]) for card in row["cards"]]
    session.check_volume()
    return snapshot


def selection(session, index, db, tokens):
    if (
        not isinstance(tokens, list)
        or not 1 <= len(tokens) <= 2
        or not all(isinstance(t, str) for t in tokens)
    ):
        raise ValueError("Choose one or two clips.")
    ids = []
    for token in tokens:
        src = session.sources[token]
        ids.append(library.clip_id(session.root, src["path"], src["stamp"]))
    volume = session.root["name"]
    records = {r["id"]: r for r in library.records(index, db, {"volume": volume}, ids)}
    if len(records) != len(set(ids)):
        raise Stale("Clip changed. Restart review.")
    for item in records.values():
        library.checked(index, item)
    return [records[uid] for uid in ids]


def verify(session, index, db, tokens):
    a, b = selection(session, index, db, tokens)
    if a["id"] == b["id"]:
        raise Stale("Choose two different clips to compare.")
    if not a["bytes"] or a["bytes"] != b["bytes"]:
        return {"identical": False, "read": 0}
    pair = [Clip(session.directory, r["path"], r["stamp"], r["bytes"]) for r in (a, b)]
    budget = Budget(session.home, max_bytes=16 << 30, seconds=60)
    try:
        match = identical(*pair, budget)
        budget.check()
    except BudgetReached as exc:
        raise Stale("Byte comparison incomplete. Use the CLI with a larger budget.") from exc
    session.check_volume()
    result = {"identical": match, "read": budget.read_bytes}
    if pair[0].place == pair[1].place:
        # Two names of one file are no copies. Without this file, both are gone.
        result["same_file"] = True
    return result


def decide(session, index, db, body):
    (item,) = selection(session, index, db, body.get("tokens"))
    choice = body.get("choice")
    if (
        choice not in ("protected", "keep", "later", "reject")
        or type(body.get("revision")) is not int
    ):
        raise ValueError("Invalid whole-clip choice.")
    if item["revision"] != body["revision"]:
        raise Stale("This choice changed. Reload before deciding.")
    if item["data"]["choice"] == "protected" and choice != "protected":
        raise Stale("This clip is protected. Only the terminal can end the protection.")
    changes = [(item, library.edit(item, {"choice": choice}))]
    unique = body.get("unique") is True
    try:
        return library.save(index, session.home, db, changes, library.BROWSER, acknowledge=unique)
    except library.Unacknowledged as exc:
        raise Stale(
            "Not saved. All other copies of this clip are rejected, so this one must stay."
            if unique
            else "Not saved. No other copy of this clip is left that is not rejected."
        ) from exc


def card(index, item, token):
    meta = index.execute(
        "SELECT metadata FROM clips WHERE root=? AND path=?", (item["volume"], item["path"])
    ).fetchone()
    streams = (catalog.saved_metadata(meta[0]) or {}).get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    return {
        "id": token,
        "path": item["path"],
        "duration": item["duration"],
        "size": item["bytes"],
        "width": item["width"],
        "height": item["height"],
        "fps": item["fps"],
        "codec": video.get("codec_name"),
        "tracks": [s for s in streams if s["codec_type"] == "audio"],
        **details(item),
    }
