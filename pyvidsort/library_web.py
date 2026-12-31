"""A separate searchable metadata view with private, checked playback."""

import copy
import re
import secrets
import time
from contextlib import closing
from datetime import datetime, timezone
from types import SimpleNamespace

from . import (
    archive,
    catalog,
    cleanup,
    commands,
    exchange,
    inspection,
    library,
    media,
    plans,
    priority,
    references,
    searches,
    suggestions,
)
from .commands import Lines
from .mounts import Drives
from .resources import Budget, catalog_job, media_job
from .review import RECONNECT, Stale, no_answer, still_waiting


def created_at(item):
    value = item["created"]
    if not isinstance(value, str) or not value:
        return None
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        date = datetime.fromisoformat(value)
    except ValueError:
        return None
    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


SORTS = {
    "path": (None, False),
    "largest": (lambda item: item["bytes"], True),
    "smallest": (lambda item: item["bytes"], False),
    "longest": (lambda item: item["duration"], True),
    "shortest": (lambda item: item["duration"], False),
    "newest": (created_at, True),
    "oldest": (created_at, False),
    "top-rated": (lambda item: item["data"]["rating"] or None, True),
    "undecided": (lambda item: item["data"]["choice"] == "undecided", True),
}


# The storage page shows this many rows of a list, and always the total.
SHOWN = 50


def shortened(rows):
    return {"total": len(rows), "rows": rows[:SHOWN]}


class Library:
    def __init__(self, session):
        self.session = session
        self.home = session.home
        self.pending = None
        self.last = None
        self.dismissed = set()
        self.correction = None
        self.corrected = []
        self.dest = getattr(session, "archive_dest", None)
        self.copy_ticket = None
        self.last_choice = None
        # A refused undo prints a command for the terminal. It names the folder that a person gave.
        self.place = getattr(session, "place", ())
        self.drives = Drives(self.home, lasting=True)

    def check_volume(self):
        root = self.session.root
        if self.drives.connected([root], still_waiting)[root["name"]] is None:
            why = self.drives.why(self.session.directory)
            raise no_answer(root, f"This needs volume {root['name']!r}.", why, RECONNECT)
        self.session.check_volume()

    def request(self, body):
        if not isinstance(body, dict) or "action" not in body:
            raise ValueError("Expected an object")
        analysis = body["action"] in (
            "save-reference",
            "evidence",
            "verify",
            "choice",
            "undo-choice",
            "archive",
            "copy",
            "storage",
        )
        with media_job(enabled=analysis, wait=1), catalog_job(self.home, Stale):
            action = body["action"]
            with closing(catalog.connect(self.home)) as index, library.connect(self.home) as db:
                if action == "reference-sheet":
                    return self.reference_sheet(index, db, body.get("ids"))
                if action in ("reference", "origins"):
                    uid = library.text(body["id"], 32)
                    # Both lookups use local data even if the drive is offline.
                    items = library.records(index, db, {"include_offline": True}, [uid], look=False)
                    if len(items) != 1:
                        raise Stale("Unknown clip.")
                    if action == "origins":
                        if body.get("revision") != items[0]["revision"]:
                            raise Stale("Keywords changed. Refresh the library.")
                        return {"keyword_origins": library.keyword_origins(db, items[0])}
                    return {"image": references.read(self.home, uid)}
                # A drive that still owes an answer does not hold up the page again.
                self.drives = self.drives.again()
                if action == "find":
                    return self.find(index, db, body)
                self.check_volume()
                if action == "storage":
                    return self.storage(index, db, body)
                if action == "save-reference":
                    item = self.selection(index, db, [library.text(body["id"], 32)])[0]
                    limit = getattr(self.session, "reference_cap", 128 << 20)
                    result = references.save(
                        index, item, self.home, body.get("at"), Budget(self.home, seconds=10), limit
                    )
                    return {"at": result["at"], "cache_bytes": result["cache_bytes"]}
                if action == "evidence":
                    from . import evidence

                    uid = library.text(body["id"], 32)
                    self.selection(index, db, [uid])
                    result = evidence.inspect(
                        index,
                        db,
                        uid,
                        Budget(self.home, max_bytes=128 << 30, seconds=30),
                        audio=body.get("audio") is True,
                        dismiss=body.get("dismiss"),
                        restore=body.get("restore"),
                    )
                    if result["score"] is None:
                        return {"score": None, "reason": result["reason"]}
                    return {
                        k: result[k]
                        for k in (
                            "score",
                            "flags",
                            "coverage",
                            "sound",
                            "scoring_version",
                            "sampled_seconds",
                            "sources",
                        )
                    }
                if action == "verify":
                    return inspection.verify(self.session, index, db, body.get("tokens"))
                if action == "choice":
                    result = inspection.decide(self.session, index, db, body)
                    # A choice that the clip already had leaves the undo of the one before it.
                    self.last_choice = result["batch"] or self.last_choice
                    return result
                if action == "undo-choice":
                    if not self.last_choice or self.last_choice != body.get("batch"):
                        raise Stale("No current clip decision to undo.")
                    result = library.undo(
                        index,
                        self.home,
                        db,
                        self.last_choice,
                        True,
                        place=self.place,
                        drives=self.drives,
                    )
                    self.last_choice = None
                    return result
                if action == "pair":
                    ids = body.get("ids")
                    if (
                        not isinstance(ids, list)
                        or len(ids) != 2
                        or not all(isinstance(i, str) for i in ids)
                        or len(set(ids)) != 2
                    ):
                        raise ValueError("Select two different clips.")
                    items = self.selection(index, db, ids)
                    if any(not item["duration"] for item in items):
                        raise Stale("A recording has no duration. " + media.DURATION_HELP)
                    items.sort(key=lambda item: ids.index(item["id"]))
                    return {"cards": [self.open(index, db, item["id"])["card"] for item in items]}
                if action in ("archive", "copy", "selects", "selects-matching"):
                    return self.handoff(index, db, body)
                if action == "open":
                    revision = body.get("revision")
                    if "revision" in body and (type(revision) is not int or revision < 0):
                        raise ValueError("Invalid clip revision.")
                    return self.open(index, db, library.text(body["id"], 32), revision=revision)
                if action == "suggest":
                    self.pending = None
                    return self.suggest(index, db, body)
                if action == "preview":
                    self.pending = None
                    return self.preview(index, db, body)
                if action == "undo" and self.last and body.get("batch") == self.last:
                    if self.dismissed:
                        remaining = {
                            r[0]
                            for r in db.execute(
                                "SELECT id FROM suggestions WHERE batch=? AND state='dismissed'",
                                (self.last,),
                            )
                        }
                        if remaining != self.dismissed:
                            raise Stale("This dismissal changed. Refresh the library.")
                        result = suggestions.review(
                            index,
                            db,
                            self.home,
                            SimpleNamespace(
                                action="undo",
                                ids=[self.last],
                                apply=True,
                                rename=None,
                                clip=None,
                                volume=None,
                            ),
                        )
                    else:
                        reverse = [(uid, after, before) for uid, before, after in self.corrected]
                        result = library.undo(
                            index,
                            self.home,
                            db,
                            self.last,
                            True,
                            restore=lambda store: suggestions.move(store, reverse),
                            place=self.place,
                            drives=self.drives,
                        )
                    self.last = None
                    self.corrected = []
                    self.pending = None
                    return result
                if action == "apply":
                    pending, self.pending = self.pending, None
                    if (
                        not pending
                        or pending[0] < time.monotonic()
                        or body.get("ticket") != pending[1]
                    ):
                        raise Stale("Refresh the metadata preview.")
                    corrected = []
                    if len(pending) == 4:
                        args, (targets, proposals) = pending[2:]
                        self.check_suggestions(index, db, targets)
                        args.apply = True
                        result = suggestions.review(index, db, self.home, args, expected=proposals)
                        result["files"] = len(targets)
                        self.dismissed = set(args.ids) if args.action == "dismiss" else set()
                    else:

                        def follow(store, _):
                            if self.correction:
                                corrected.extend(suggestions.correct(store, *self.correction))

                        result = library.save(
                            index, self.home, db, pending[2], "browser", on_commit=follow
                        )
                        if not result["batch"]:
                            # Nothing changed, so the last edit can still be undone.
                            return result
                        self.dismissed = set()
                    self.corrected = corrected
                    self.last = result["batch"]
                    return result
                raise ValueError("Unknown action")

    def reference_sheet(self, index, db, ids):
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 9
            or not all(isinstance(uid, str) and re.fullmatch(r"[0-9a-f]{32}", uid) for uid in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Choose one to nine distinct clip IDs.")
        # Check all versions in one catalog pass. A stale ID must never reveal an orphaned JPEG.
        items = library.records(index, db, {"include_offline": True}, ids, look=False)
        current = {item["id"] for item in items}
        return {
            "images": {
                uid: references.read(self.home, uid) if uid in current else None for uid in ids
            }
        }

    def find(self, index, db, body):
        sort = body.get("sort", "path")
        if not isinstance(sort, str) or sort not in SORTS:
            raise ValueError("Unknown library sort.")
        keyword_counts = body.get("keyword_counts", False)
        if type(keyword_counts) is not bool:
            raise ValueError("Keyword counts must be true or false.")
        fragment = None
        if "keyword_counts_containing" in body:
            fragment = library.keyword_count_fragment(body["keyword_counts_containing"])
        keyword_status = body.get("keyword_status", "any")
        if keyword_status not in ("any", "present", "missing"):
            raise ValueError("Unknown saved keyword filter.")
        if keyword_status != "any" and body.get("save"):
            raise ValueError("Saved keyword status is a temporary filter.")
        availability = body.get("saved_frame", "any")
        if availability not in ("any", "present", "missing"):
            raise ValueError("Unknown saved-frame filter.")
        if availability != "any" and body.get("save"):
            raise ValueError("Saved-frame availability is a temporary filter.")
        same_range = body.get("same_range", False)
        if type(same_range) is not bool:
            raise ValueError("Same-range search must be true or false.")
        range_lengths = library.range_length_filters(body)
        if range_lengths and not same_range:
            raise Stale("Turn on Match within one saved range to filter by saved-shot length.")
        range_keyword_status = body.get("range_keyword_status")
        if "range_keyword_status" in body:
            if range_keyword_status not in library.RANGE_KEYWORD_STATUSES:
                raise ValueError("Unknown saved range keyword filter.")
            if not same_range:
                raise ValueError(
                    "Turn on Match within one saved range to filter by range keywords."
                )
        if same_range and body.get("save"):
            raise ValueError("Same-range search is a temporary filter.")
        resume = body.get("resume")
        selected_range = None
        if "resume" in body:
            if "save" in body:
                raise ValueError("Reconnect cannot save a collection.")
            if (
                not isinstance(resume, dict)
                or set(resume) - {"range"} != {"id", "revision", "seek"}
                or not isinstance(resume["id"], str)
                or not re.fullmatch(r"[0-9a-f]{32}", resume["id"])
                or type(resume["revision"]) is not int
                or resume["revision"] < 0
                or type(resume["seek"]) not in (float, int)
                or not 0 <= resume["seek"] < float("inf")
            ):
                raise ValueError("Invalid reconnect selection.")
            if "range" in resume:
                selected_range = resume["range"]
                if (
                    not isinstance(selected_range, dict)
                    or set(selected_range) != {"index", "start", "end"}
                    or type(selected_range["index"]) is not int
                    or selected_range["index"] < 0
                    or any(
                        type(selected_range[key]) not in (int, float) for key in ("start", "end")
                    )
                    or not 0 <= selected_range["start"] < selected_range["end"] < float("inf")
                ):
                    raise ValueError("Invalid reconnect range.")
        q = {}
        if body.get("collection"):
            q = searches.collection(db, body["collection"])
            if resume and q.get("offline_only"):
                raise Stale("This is an offline-only collection. Clear it to reconnect the clip.")
        if keyword_status != "any":
            q["keyword_status"] = keyword_status
        if same_range:
            q["same_range"] = True
            q.update(range_lengths)
            if range_keyword_status:
                q["range_keyword_status"] = range_keyword_status
        if body.get("tags"):
            q["tag"] = library.keywords(body["tags"])
            q["any_tag"] = body.get("any") is True
        if body.get("exclude"):
            q["exclude_tag"] = library.keywords(body["exclude"])
        if body.get("choice"):
            if body["choice"] not in library.CHOICES:
                raise ValueError("Unknown choice.")
            q["choice"] = body["choice"]
        for key in ("min_width", "min_height", "min_duration", "max_duration"):
            value = body.get(key)
            if value is not None:
                if type(value) not in (float, int) or not 0 <= value <= 1_000_000_000:
                    raise Stale("Invalid dimension or duration.")
                q[key] = value
        for key, label in (
            ("search", "Search text"),
            ("camera", "Camera filter"),
            ("project", "Project filter"),
            ("since", "Start date"),
            ("until", "End date"),
        ):
            # The page sends every field. One with only spaces is no filter either.
            value = library.text(body.get(key) or "", label=label)
            if value:
                q[key] = value
        if body.get("offline") is True:
            if resume:
                raise Stale("Turn off Offline only to reconnect this clip.")
            q["offline_only"] = True
        if body.get("favorite"):
            q["favorite"] = True
        if body.get("rating"):
            rating = body["rating"]
            if type(rating) is not int or not 1 <= rating <= 5:
                raise ValueError("Invalid rating")
            q["rating_min"] = rating
        if body.get("all") is not True:
            q["volume"] = self.session.root["name"]
        q["include_offline"] = True
        offset = 0 if resume else body.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise ValueError("Invalid offset")
        if resume:
            self.check_volume()
        damaged, silent = [], []
        items = library.records(
            index,
            db,
            q,
            include_match=True,
            damaged=damaged,
            silent=silent,
            drives=self.drives,
        )
        if availability != "any":
            items = references.filter_saved(self.session.home, items, availability)
        # Keep pending labels out of ordinary search, saved collections and exports.
        pending = set()
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='suggestions'"
        ).fetchone():
            pending = {
                r[0]
                for r in db.execute("SELECT DISTINCT clip FROM suggestions WHERE state='pending'")
            }
        waiting = [item for item in items if item["id"] in pending]
        if body.get("pending") is True:
            if body.get("save"):
                raise ValueError("Pending suggestions are a temporary review filter.")
            items = waiting
        if (
            body.get("pending") is True
            or availability != "any"
            or keyword_status != "any"
            or range_keyword_status
        ):
            # Reviewing suggestions, changing the cache or editing keywords can shorten the list.
            offset = min(offset, max(0, (len(items) - 1) // 100 * 100))
        items.sort(key=lambda item: (item["path"], item["volume"]))
        value, reverse = SORTS[sort]
        if value:

            def sort_key(item):
                field = value(item)
                return (field is not None if reverse else field is None, field)

            items.sort(key=sort_key, reverse=reverse)
        if body.get("save"):
            searches.save(db, body["save"], q)
        if resume:
            position = next((i for i, item in enumerate(items) if item["id"] == resume["id"]), None)
            if position is None:
                raise Stale("The selected clip is missing from this search. Refresh the library.")
            item = items[position]
            if item["volume"] != self.session.root["name"]:
                raise Stale("Open a library session for the selected clip's volume.")
            if item["revision"] != resume["revision"] or item["seek"] != resume["seek"]:
                raise Stale("Clip metadata or matching range changed. Refresh the library.")
            if not item["online"]:
                raise Stale("Reconnect the same volume and finish a scan first.")
            library.checked(index, item)
            if selected_range is not None:
                ranges = item["data"]["ranges"]
                range_index = selected_range["index"]
                if range_index >= len(ranges):
                    raise Stale("The selected range changed. Refresh the library.")
                saved_range = ranges[range_index]
                if (
                    saved_range["start"] != selected_range["start"]
                    or saved_range["end"] != selected_range["end"]
                    or item["duration"] is None
                    or saved_range["end"] > item["duration"]
                ):
                    raise Stale("The selected range changed. Refresh the library.")
                item["resume_at"] = saved_range["start"]
            offset = position // 100 * 100
        extra = (
            {"keyword_counts": library.keyword_counts(items, containing=fragment)}
            if keyword_counts
            else {}
        )
        page = items[offset : offset + 100]
        if page and body.get("pending") is True:
            grouped = {item["id"]: [] for item in page}
            placeholders = ",".join("?" for _ in grouped)
            for clip, pid, label in db.execute(
                "SELECT clip,id,label FROM suggestions WHERE state='pending' "
                f"AND clip IN ({placeholders}) ORDER BY clip,label",
                tuple(grouped),
            ):
                grouped[clip].append({"id": pid, "label": label})
            for item in page:
                item["pending"] = grouped[item["id"]]
        for item in page:
            item.pop("stamp")
            item["editable"] = bool(
                item["online"]
                and item["complete"]
                and library.DAMAGED not in item["protections"]
                and item["volume"] == self.session.root["name"]
            )
        if availability == "any":
            saved_frames = references.saved(self.session.home, page)
        else:
            saved_frames = [item["id"] for item in page] if availability == "present" else []
        return {
            **extra,
            "items": page,
            "offset": offset,
            "pending_clips": len(waiting),
            "saved_frames": saved_frames,
            "archive": bool(self.dest),
            "files": len(items),
            "warnings": library.describe_silent(silent, include=True)
            + library.describe_damaged(damaged),
            "bytes": sum(item["bytes"] or 0 for item in items),
            "volume": self.session.root["name"],
            "collections": [row.name for row in searches.load(db) if row.name],
        }

    def storage(self, index, db, body):
        from . import cli

        if not self.session.root["complete"]:
            raise Stale("Finish a scan and restart the library before running Storage review.")
        if set(body) != {"action", "goal", "evidence"}:
            raise ValueError("Expected a storage goal and evidence mode.")
        goal, mode = body["goal"], body["evidence"]
        if not isinstance(goal, str) or len(goal) > 24 or not 1 <= plans.size(goal) <= 1 << 50:
            raise ValueError("Storage goal must be between 1 byte and 1 PiB.")
        if mode not in ("exact", "auto", "visual", "all"):
            raise ValueError("Unknown storage evidence mode.")
        volume = self.session.root["name"]
        args = cli.parser().parse_args(
            [
                "review",
                "--volume=" + volume,
                "--goal",
                goal,
                "--evidence",
                mode,
                "--list",
                "--limit",
                "500",
            ]
        )
        limits = getattr(self.session, "workspace_limits", {})
        args.max_bytes = limits.get("max_bytes")
        seconds = limits.get("max_seconds")
        args.max_seconds = 120 if seconds is None else seconds
        args.duty = limits.get("duty")
        report = priority.run(index, db, self.home, args, {"volume": volume})
        self.session.check_volume()

        def public(text):
            # A system error can contain a full path. The page needs only the part in the folder.
            if isinstance(text, Lines):
                return Lines(*map(public, text.lines))
            for folder in (self.session.directory, self.home):
                text = commands.hide(text, f"{folder}/", "")
                text = commands.hide(text, str(folder), "the folder")
            return text

        errors = [{"path": e.get("path"), "reason": public(e["error"])} for e in report["errors"]]
        excluded = [
            {"path": path, "reason": ", ".join(reasons)}
            for path, reasons in sorted(report["excluded"].items())
        ]
        warnings = [public(text) for text in report["warnings"]]
        damaged = [p for p, r in sorted(report["excluded"].items()) if catalog.DAMAGED in r]
        if damaged:
            effect = f"this queue can miss copies of {'it' if len(damaged) == 1 else 'them'}"
            warnings.insert(0, cleanup.describe_damage(volume, damaged, effect))
        damaged = [p for p, r in sorted(report["excluded"].items()) if library.DAMAGED in r]
        damaged = [(volume, path, library.DAMAGED) for path in damaged]
        warnings[:0] = library.describe_damaged(damaged, "This queue leaves them out.")
        return {
            **report,
            "errors": shortened(errors),
            "warnings": shortened(warnings),
            "excluded": shortened(excluded),
            "command": plans.suggested(
                self.session, "review", "--list", "--goal", goal, "--evidence", mode
            ),
        }

    def selection(self, index, db, ids):
        volume = {"volume": self.session.root["name"]}
        items = library.records(index, db, volume, ids, drives=self.drives)
        if len(items) != len(ids):
            raise Stale("Missing or changed clip. Refresh the library.")
        for item in items:
            library.check_readable(item)
        return items

    def open(self, index, db, uid, *, revision=None):
        item = self.selection(index, db, [uid])[0]
        if revision is not None and item["revision"] != revision:
            raise Stale("The selected clip's metadata changed. Refresh the library.")
        library.checked(index, item)
        token = secrets.token_urlsafe(24)
        card = inspection.card(index, item, token)
        sources = self.session.sources
        if len(sources) >= 32:
            sources.pop(next(iter(sources)))
        sources[token] = {
            "path": item["path"],
            "stamp": item["stamp"],
            "lrf": None,
            "interval": [0, item["duration"] or 0],
            "duration": item["duration"] or 0,
            "audio_tracks": len(card["tracks"]),
        }
        proposals = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='suggestions'"
        ).fetchone():
            for row in db.execute(
                "SELECT id,label,category,evidence FROM suggestions WHERE clip=? AND state='pending' ORDER BY label",
                (uid,),
            ):
                evidence = suggestions.saved_evidence(row["evidence"])
                proposals.append({**dict(row), "evidence": evidence})
        return {"media": token, "proposals": proposals, "card": card}

    def check_suggestions(self, index, db, targets):
        for item in self.selection(index, db, targets):
            if item["revision"] != targets[item["id"]][0]:
                raise Stale("Metadata changed. Refresh the library.")
            library.checked(index, item)

    def suggest(self, index, db, body):
        action = body.get("decision")
        if action not in ("accept", "dismiss", "rename"):
            raise ValueError("Unknown suggestion decision.")
        if action == "rename":
            library.typed(body.get("rename"))
        group = "targets" in body
        rows = body["targets"] if group else [body]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
            raise ValueError("Select 1–100 pending suggestions.")
        targets = {}
        for row in rows:
            if not isinstance(row, dict) or type(row.get("revision")) is not int:
                raise ValueError("Invalid suggestion revision.")
            uid = library.text(row.get("clip"), 32)
            if uid in targets:
                raise ValueError("Choose one proposal per recording.")
            targets[uid] = (row["revision"], library.text(row.get("id"), 24))
        self.check_suggestions(index, db, targets)
        args = SimpleNamespace(
            command="suggestions",
            action=action,
            clip=list(targets),
            volume=self.session.root["name"],
            ids=[pid for _, pid in targets.values()],
            state="pending",
            apply=False,
            rename=body.get("rename"),
        )
        preview = suggestions.review(index, db, self.home, args)
        proposals = preview["proposals"]
        if any(
            row["id"] != targets[row["clip"]][1] or (group and row["label"] != body.get("label"))
            for row in proposals
        ):
            raise Stale("Suggestions changed. Refresh before reviewing this group.")
        ticket = secrets.token_urlsafe(24)
        self.pending = (time.monotonic() + 300, ticket, args, (targets, copy.deepcopy(proposals)))
        return {**preview, "ticket": ticket}

    def handoff(self, index, db, body):
        action = body["action"]
        if action == "copy":
            pending, self.copy_ticket = self.copy_ticket, None
            if (
                not pending
                or pending[0] < time.monotonic()
                or body != {"action": "copy", "ticket": pending[1], "confirm": "COPY"}
            ):
                raise Stale("Archive confirmation invalid. Preview again.")
            plan, ids = pending[2:]
        else:
            ids = body.get("ids")
        if (
            not isinstance(ids, dict)
            or not 1 <= len(ids) <= 100
            or not all(type(v) is int for v in ids.values())
        ):
            raise ValueError("Choose up to 100 items.")
        items = self.selection(index, db, ids)
        if any(i["revision"] != ids[i["id"]] for i in items):
            raise Stale("Selection changed. Refresh before handoff.")
        if action == "selects":
            return {"csv": exchange.dump("selects", list(exchange.selects(items, 0)), "csv")}
        if action == "selects-matching":
            range_indices = body.get("range_indices")
            if not isinstance(range_indices, dict) or range_indices.keys() != ids.keys():
                raise ValueError("Choose matching ranges for every selected clip.")
            for item in items:
                indices = range_indices[item["id"]]
                count = len(item["data"]["ranges"])
                if (
                    not isinstance(indices, list)
                    or not 1 <= len(indices) <= count
                    or not all(type(i) is int and 0 <= i < count for i in indices)
                    or len(set(indices)) != len(indices)
                ):
                    raise ValueError("Invalid matching ranges. Refresh before handoff.")
            rows = list(exchange.selects(items, 0, range_indices=range_indices))
            return {"csv": exchange.dump("selects", rows, "csv")}
        if not self.dest:
            raise Stale("Archive disabled. Set --archive-dest when opening the library.")
        if action == "copy":
            return archive.apply(index, self.home, items, self.dest, True, plan)
        self.copy_ticket = None
        layout = body.get("layout", "source")
        if layout not in ("source", "date", "format"):
            raise ValueError("Choose a source, date or format layout.")
        plan = archive.prepare(index, self.home, items, self.dest, True, layout=layout)
        if plan["errors"]:
            return plan
        ticket = secrets.token_urlsafe(24)
        self.copy_ticket = (time.monotonic() + 300, ticket, plan, ids)
        return {**plan, "ticket": ticket}

    def preview(self, index, db, body):
        self.correction = None
        ids = body.get("ids")
        if (
            not isinstance(ids, dict)
            or not 1 <= len(ids) <= 100
            or not all(type(v) is int for v in ids.values())
        ):
            raise ValueError("Choose 1–100 clips")
        if "range_labels" in body:
            return self.preview_range_labels(index, db, body)
        if "correct" in body:
            return self.preview_correction(index, db, body)
        fields = body.get("fields", {})
        if not isinstance(fields, dict) or set(fields) - set(library.FIELDS) - {
            "rating",
            "favorite",
            "project_hold",
        }:
            raise ValueError("Unknown field")
        if body.get("keep") is True:
            fields = {**fields, "choice": "keep"}
        tags = library.keywords(body.get("tags", []))
        start, end = body.get("start"), body.get("end")
        rename = body.get("rename")
        if rename is not None:
            if (
                not isinstance(rename, list)
                or len(rename) != 2
                or tags
                or fields
                or start is not None
                or end is not None
            ):
                raise Stale("Preview a keyword merge separately from other edits.")
            rename = [library.keyword(word) for word in rename]
            if not all(rename):
                raise Stale("Use two nonempty keyword spellings.")
        if not tags and not fields and start is None and not rename:
            raise ValueError("Add a tag, rating, note or range")
        if len(ids) != 1 and (start is not None or end is not None):
            raise ValueError("Mark one source range at a time")
        changes = []
        for item in self.selection(index, db, ids):
            if ids[item["id"]] != item["revision"]:
                raise Stale("Metadata changed. Refresh the library.")
            if "choice" in fields and item["data"]["choice"] == "protected":
                raise Stale("A protected decision cannot be replaced here.")
            if rename and library.key(rename[0]) not in library.tagset(item["data"]):
                continue
            changes.append(
                (
                    item,
                    library.edit(
                        item, fields, tags, start, end, body.get("name", ""), rename=rename
                    ),
                )
            )
        if not changes:
            raise Stale("No matching spelling on the selected clips or ranges.")
        return self.freeze(index, db, changes)

    def preview_correction(self, index, db, body):
        """Preview replacing or removing one saved keyword on one clip."""
        change = body["correct"]
        if (
            set(body) != {"action", "ids", "correct"}
            or len(body["ids"]) != 1
            or not isinstance(change, dict)
            or set(change) != {"keyword", "replacement"}
        ):
            raise ValueError("Correct one keyword on one clip, separately from other edits.")
        old = library.text(change["keyword"], 100)
        new = change["replacement"]
        if new is not None:
            new = library.keywords([new])[0]
        item = self.selection(index, db, body["ids"])[0]
        if body["ids"][item["id"]] != item["revision"]:
            raise Stale("Metadata changed. Refresh the library.")
        result = self.freeze(index, db, [(item, library.correct(item, old, new))])
        self.correction = (item["id"], old, new)
        return result

    def preview_range_labels(self, index, db, body):
        ids, labels = body["ids"], body["range_labels"]
        if (
            set(body) != {"action", "ids", "range_labels"}
            or len(ids) != 1
            or not isinstance(labels, dict)
            or set(labels) != {"index", "name", "keywords", "notes"}
        ):
            raise ValueError("Edit the labels of one saved range separately from other edits.")
        item = self.selection(index, db, ids)[0]
        if ids[item["id"]] != item["revision"]:
            raise Stale("Metadata changed. Refresh the library.")
        data = library.edit_range_labels(
            item, labels["index"], labels["name"], labels["keywords"], labels["notes"]
        )
        return self.freeze(index, db, [(item, data)])

    def freeze(self, index, db, changes):
        result = library.save(index, self.home, db, changes, "browser", apply=False)
        ticket = secrets.token_urlsafe(24)
        self.pending = (time.monotonic() + 300, ticket, changes)
        return {**result, "ticket": ticket}
