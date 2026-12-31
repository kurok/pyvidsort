"""Versioned, non-authorizing metadata interchange and edit lists."""

import copy
import csv
import hashlib
import io
import json
import math
import os
import re
import subprocess
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from xml.etree import ElementTree as ET

from . import catalog, library_cli, media, needs, searches, wording
from . import library as lib
from .commands import Lines, command, option, work_dir
from .holds import brief
from .library_cli import collection
from .options import HELP
from .review import RECONNECT, Blocked, Stale, damaged_entry, need, overlapping

COMMANDS = ("tags", "decisions", "export")
SOURCE = ("id", "volume", "path")
IDENTITY = (*SOURCE, "revision")
TAG_FIELDS = ("keywords", "rating", "ranges", "project", "camera", "subject", "shot_type")
PRIVATE = ("notes", "client", "location")
DECISIONS = ("choice", "reason", "notes", "remind", "evidence")
MAX_FILE = 16 * 1024 * 1024
DC = "{http://purl.org/dc/elements/1.1/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
XMP = "{http://ns.adobe.com/xap/1.0/}"
# Why a row of a tags file has no clip of its own. A report lists the rows in this order.
UNCLEAR = {
    "several matches": "Several clips have the same content",
    "shared match": "Another row of the file matches the same clip",
    "rejected": "The only clip with the same content is rejected",
    "damaged labels": "The only clip with the same content has damaged labels",
    "not compared": "A clip of the same size could not be read, so it can be another copy",
    "not connected": "No connected clip has the same content. A volume that is not connected, or "
    "whose scan did not finish, has a clip of this size",
    "no match": "No selected clip has the same content",
    "no checksum": "The file has no checksum for this clip. Export it with --portable",
}
RESCAN = (
    "If a clip was changed, moved or deleted, scan its volume again. If you have no access to it, "
    "change that. Then repeat the import."
)
# The text names this many clips for one row. JSON has all of them.
CANDIDATES = 5


OPERATION_HELP = {
    "tags": "export or import labels, inspect the keywords in a video, or embed yours in a new copy "
    "of it",
    "decisions": "export or import the choices with their reasons, notes and reminders",
    "export": "selects writes the saved ranges",
}
INPUT_HELP = {
    "tags": "import file, or clip ID for inspect or embed",
    "decisions": "import file",
    "export": "not used. Name the new file with --output",
}


def add_commands(commands, common):
    for name in COMMANDS:
        p = commands.add_parser(
            name,
            parents=[common],
            allow_abbrev=False,
            help={
                "tags": "exchange labels and inspect embedded keywords",
                "decisions": "exchange whole-clip decisions",
                "export": "export reusable ranges",
            }[name],
        )
        p.add_argument(
            "operation",
            choices={
                "tags": ("export", "import", "inspect", "embed"),
                "decisions": ("export", "import"),
                "export": ("selects",),
            }[name],
            help=OPERATION_HELP[name],
        )
        p.add_argument("input", nargs="?", help=INPUT_HELP[name])
        p.add_argument("--volume", help=f"{HELP['only_volume']}. {HELP['search_volume']}")
        p.add_argument("--clip", action="append", help=HELP["clip_id"])
        p.add_argument("--collection", help=HELP["search"])
        p.add_argument(
            "--output",
            type=Path,
            help="new file to write, outside your scanned folders. No file is replaced",
        )
        about = f"format of the file, default {'csv' if name == 'export' else 'json'}"
        if name != "export":
            about += " for an export and the file extension for an import"
        if name == "tags":
            about += ". xmp is only for the export of one clip"
        p.add_argument(
            "--format",
            choices=("csv", "json", "xmp") if name == "tags" else ("csv", "json"),
            help=about,
        )
        if name == "tags":
            p.add_argument(
                "--private",
                action="store_true",
                help="include notes, location and client. An export and an import leave them out "
                "by default",
            )
            p.add_argument(
                "--portable",
                action="store_true",
                help="with export: read each whole clip and save its checksum for "
                "--match-by-content",
            )
            p.add_argument(
                "--match-by-content",
                action="store_true",
                help="with import: find a clip with another ID by the checksum of its content, for "
                "example on another drive. This reads whole clips",
            )
            p.add_argument(
                "--skip-unclear",
                action="store_true",
                help="with import and --match-by-content: import the rows that match exactly one "
                "clip, and list the others",
            )
            p.add_argument(
                "--row",
                action="append",
                metavar="ID",
                help="with import and --match-by-content: use only the row of the file with this "
                "clip ID. Repeatable",
            )
            p.add_argument(
                "--merge",
                choices=("keep-local", "prefer-incoming"),
                help="with import or inspect: keep your value or take the new one if both exist and "
                "differ. By default this stops the command. Keywords and ranges are always added",
            )
            p.add_argument(
                "--adjacent",
                action="store_true",
                help="with export and one --clip: allow --output beside the clip on its drive, as "
                "CLIP.pyvidsort.FORMAT",
            )
            p.add_argument("--xmp", type=Path, help="inspect this XMP instead of embedded keywords")
        if name == "export":
            p.add_argument(
                "--handles",
                type=float,
                default=0,
                help="seconds to add at both ends of each range, within the clip, default 0",
            )
            p.add_argument(
                "--range-tag",
                action="append",
                metavar="WORD",
                help="require a keyword on the range itself. Repeat to require all of them",
            )
            p.add_argument(
                "--any-range-tag",
                action="store_true",
                help="accept any of the --range-tag keywords",
            )
            p.add_argument(
                "--range-search",
                metavar="TEXT",
                help="require text in the same range's name, notes or keywords",
            )
            library_cli.add_range_length_options(p, "before adding handles")
            library_cli.add_range_keyword_option(p, "for selects")
        else:
            mode = p.add_mutually_exclusive_group()
            mode.add_argument(
                "--preview", action="store_true", help=HELP["preview"] + ". Not with export"
            )
            saved = "save the import"
            if name == "tags":
                saved += " or the inspected keywords, or write the new copy of embed"
            mode.add_argument("--apply", action="store_true", help=saved + ". Not with export")


def digest(index, item):
    root = lib.reachable(index, item)
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def tag_row(index, item, args):
    d = item["data"]
    fields = TAG_FIELDS + (PRIVATE if args.private else ())
    result = {k: item[k] for k in IDENTITY}
    result.update({k: copy.deepcopy(d[k]) for k in fields})
    for s in result["ranges"]:
        if not args.private:
            s["notes"] = ""
    result["bytes"] = item["bytes"]
    result["sha256"] = digest(index, item) if args.portable else ""
    return result


def decision_row(item):
    d = item["data"]
    return {
        **{k: item[k] for k in IDENTITY},
        **{k: d[k] for k in DECISIONS[:-1]},
        "evidence": [[s["start"], s["end"]] for s in d["ranges"]],
    }


def selects(items, handles, *, range_indices=None):
    if not math.isfinite(handles) or handles < 0:
        raise ValueError("Handles must be finite and nonnegative.")
    for item in items:
        d = item["data"]
        included = None if range_indices is None else set(range_indices[item["id"]])
        for index, s in enumerate(d["ranges"]):
            if included is not None and index not in included:
                continue
            if not item["duration"]:
                raise Stale("A recording has no duration. " + media.DURATION_HELP)
            yield {
                **{k: item[k] for k in IDENTITY},
                "name": s["name"],
                "time_base": "seconds",
                "in": s["start"],
                "out": s["end"],
                "with_handle_in": max(0, s["start"] - handles),
                "with_handle_out": min(item["duration"], s["end"] + handles),
                "fps": item["fps"],
                "rating": d["rating"],
                "keywords": lib.keywords(d["keywords"] + s["keywords"]),
            }


def formula(s):
    return s.lstrip().startswith(("=", "+", "-", "@")) or s.startswith(("\t", "\r", "\n"))


def to_cell(v):
    if isinstance(v, str):
        return "'" + v if formula(v) or v.startswith("'") else v
    return json.dumps(v, ensure_ascii=False, allow_nan=False)


def from_cell(field, v):
    if not isinstance(v, str) or formula(v):
        raise ValueError("Malformed CSV or unescaped spreadsheet formula.")
    if field in ("schema", "revision", "bytes", "rating", "keywords", "ranges", "evidence"):
        return json.loads(v)
    if v.startswith("'") and (v.startswith("''") or formula(v[1:])):
        return v[1:]
    return v


def dump(kind, rows, fmt):
    if not rows:
        raise ValueError("Nothing matched the selection.")
    if fmt == "csv":
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, fieldnames=["schema", "kind", *rows[0]])
        writer.writeheader()
        for r in rows:
            writer.writerow({"schema": 1, "kind": kind, **{k: to_cell(v) for k, v in r.items()}})
        return out.getvalue()
    if fmt == "xmp":
        if len(rows) != 1:
            raise ValueError("XMP export needs one clip.")
        ET.register_namespace("rdf", RDF[1:-1])
        ET.register_namespace("dc", DC[1:-1])
        ET.register_namespace("xmp", XMP[1:-1])
        root = ET.Element(RDF + "RDF")
        desc = ET.SubElement(root, RDF + "Description", {RDF + "about": ""})
        ET.SubElement(desc, XMP + "Rating").text = str(rows[0]["rating"])
        bag = ET.SubElement(ET.SubElement(desc, DC + "subject"), RDF + "Bag")
        for word in rows[0]["keywords"]:
            ET.SubElement(bag, RDF + "li").text = word
        return ET.tostring(root, encoding="unicode")
    return (
        json.dumps(
            {"schema": 1, "kind": kind, "rows": rows}, ensure_ascii=False, allow_nan=False, indent=2
        )
        + "\n"
    )


def read_file(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_FILE:
        wording.input_file(path)
        raise ValueError("Use a regular local file up to 16 MiB.")
    with path.open("rb") as f:
        b = f.read(MAX_FILE + 1)
    if len(b) > MAX_FILE:
        raise ValueError("Import too large.")
    return b.decode("utf-8-sig")


def read_json(path):
    """Read a local JSON file with unique keys in every object."""

    def unique_object(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("Duplicate JSON object key.")
            obj[key] = value
        return obj

    return json.loads(read_file(path), object_pairs_hook=unique_object)


@contextmanager
def numbered(n):
    """Name a row of the file that has no usable clip ID or path yet."""
    try:
        yield
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        known = isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError)
        text = exc if known else "Invalid exchange data."
        raise ValueError(f"Nothing was imported. Row {n} of the file: {text}") from exc


def load(path, kind, fmt):
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(read_file(path), newline=""), strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Missing or duplicate CSV headings.")
        rows = []
        for n, item in enumerate(reader, 1):
            with numbered(n):
                schema, name = item.pop("schema", None), item.pop("kind", None)
                if schema != "1" or name != kind or None in item:
                    raise ValueError("Unexpected CSV columns or schema.")
                rows.append({k: from_cell(k, v) for k, v in item.items()})
    else:
        raw = read_json(path)
        if (
            not isinstance(raw, dict)
            or set(raw) != {"schema", "kind", "rows"}
            or raw["schema"] != 1
            or raw["kind"] != kind
        ):
            raise ValueError("Unknown interchange schema.")
        rows = raw["rows"]
    if not isinstance(rows, list) or not rows or len(rows) > 10000:
        raise ValueError("Supply 1–10000 rows.")
    seen = set()
    for n, row in enumerate(rows, 1):
        with numbered(n):
            if not isinstance(row, dict):
                raise TypeError("Expected a row object.")
            required = set(
                IDENTITY + (DECISIONS if kind == "decisions" else (*TAG_FIELDS, "bytes", "sha256"))
            )
            if set(row) != required and not (
                kind == "tags" and set(row) == required.union(PRIVATE)
            ):
                raise ValueError("Missing or unexpected columns.")
            uid = lib.text(row["id"], 32)
            if (
                not re.fullmatch("[0-9a-f]{32}", uid)
                or uid in seen
                or type(row["revision"]) is not int
                or row["revision"] < 0
            ):
                raise ValueError("Invalid ID, duplicate row or invalid revision.")
            if not all(isinstance(row[k], str) for k in ("path", "volume")):
                raise ValueError("Invalid source identity.")
            seen.add(uid)
    return rows


def read_xmp(path):
    data = read_file(path)
    if "<!" in data or "\x00" in data:
        raise ValueError("Only plain UTF-8 XMP without declarations or entities is accepted.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError("Malformed XMP") from e
    values = [
        v.text for v in root.findall(".//" + DC + "subject/" + RDF + "Bag/" + RDF + "li") if v.text
    ]
    rating = root.findtext(".//" + XMP + "Rating")
    if rating is None:
        rating = next((e.get(XMP + "Rating") for e in root.iter() if e.get(XMP + "Rating")), None)
    return lib.keywords(values), int(rating) if rating in ("0", "1", "2", "3", "4", "5") else 0


def embedded(index, item):
    root = lib.checked(index, item)
    with media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as f:
        try:
            p = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-probesize",
                    "524288",
                    "-analyzeduration",
                    "500000",
                    "-show_entries",
                    "format_tags=keywords,com.apple.quicktime.keywords:stream_tags=keywords",
                    "-of",
                    "json",
                    "-protocol_whitelist",
                    "fd",
                    "-fd",
                    str(f.fileno()),
                    "fd:",
                ],
                capture_output=True,
                timeout=6,
                pass_fds=(f.fileno(),),
                check=True,
            )
        except subprocess.SubprocessError as exc:
            raise ValueError("Embedded keyword read failed.") from exc
        except FileNotFoundError as exc:
            raise ValueError(needs.explain(exc)) from exc
    data = json.loads(p.stdout)
    values = []
    for part in [data.get("format", {}), *data.get("streams", [])]:
        for name, v in part.get("tags", {}).items():
            if name.lower() in ("keywords", "com.apple.quicktime.keywords"):
                values.extend(word.strip() for word in re.split("[;,]", v) if word.strip())
    return lib.keywords(values), 0


def merge_ranges(saved, selects, policy):
    """Add missing selects. A private note on a saved select follows the merge policy."""

    def same(a, b, *extra):
        return all(a[k] == b[k] for k in ("start", "end", "keywords", "name", *extra))

    # A saved select that the file also lists with the same note is not in conflict.
    rivals = [s for s in saved if not any(same(s, new, "notes") for new in selects)]
    added = False
    for select in selects:
        matches = [s for s in saved if same(s, select)]
        if matches and (not select["notes"] or any(same(s, select, "notes") for s in matches)):
            continue
        open_matches = [s for s in rivals if same(s, select)]
        target = next((s for s in open_matches if not s["notes"]), None)
        if open_matches and not target:
            if policy is None:
                raise Stale("Metadata conflict. Choose --merge keep-local or prefer-incoming.")
            if policy == "keep-local":
                continue
            # With several candidates, replacing any one could drop an unrelated note.
            target = open_matches[0] if len(open_matches) == 1 else None
        if target:
            target["notes"] = select["notes"]
            rivals = [s for s in rivals if s is not target]
        else:
            saved.append(select)
            added = True
    return added


def merge(item, source, policy, private):
    current = copy.deepcopy(item["data"])
    incoming = {
        **copy.deepcopy(lib.EMPTY),
        **{k: copy.deepcopy(source[k]) for k in TAG_FIELDS + PRIVATE if k in source},
    }
    lib.validate(incoming, item["duration"])
    current["keywords"] = lib.keywords(current["keywords"] + incoming["keywords"])
    for field in TAG_FIELDS[1:2] + TAG_FIELDS[3:] + (PRIVATE if private else ()):
        value = incoming[field]
        if not value or value == current[field]:
            continue
        if current[field] and policy is None:
            raise Stale("Metadata conflict. Choose --merge keep-local or prefer-incoming.")
        if not current[field] or policy == "prefer-incoming":
            current[field] = value
    for select in incoming["ranges"]:
        select["origin"] = "imported"
        if not private:
            select["notes"] = ""
    if merge_ranges(current["ranges"], incoming["ranges"], policy):
        current["range_hold"] = True
    return current


def not_taken(item, source, policy, private):
    """List each value that a merge leaves out, with the one that wins."""
    if not policy:
        return []
    found, entry = [], {k: item[k] for k in SOURCE}
    keep = policy == "keep-local"
    for field in TAG_FIELDS[1:2] + TAG_FIELDS[3:] + (PRIVATE if private else ()):
        ours, theirs = item["data"][field], source.get(field)
        if ours and theirs and ours != theirs:
            left, taken = (theirs, ours) if keep else (ours, theirs)
            found.append({**entry, "field": field, "not_taken": left, "taken": taken})
    if not private:
        return found
    saved = item["data"]["ranges"]
    incoming = {**copy.deepcopy(lib.EMPTY), "ranges": copy.deepcopy(source["ranges"])}
    lib.validate(incoming, item["duration"])

    def notes(ranges, like):
        same = ("start", "end", "keywords", "name")
        return [s["notes"] for s in ranges if all(s[k] == like[k] for k in same)]

    after = merge(item, source, policy, private)["ranges"]
    for s in [*incoming["ranges"], *saved]:
        if s["notes"] and s["notes"] not in notes(after, s):
            taken = next(filter(None, notes(after, s)), "")
            field = f"notes of the range {s['start']}–{s['end']} s"
            found.append({**entry, "field": field, "not_taken": s["notes"], "taken": taken})
    return found


def private_values(rows):
    """Count the private values in checked rows of labels, also the notes of ranges."""
    return sum(
        sum(bool(row.get(field)) for field in PRIVATE)
        + sum(bool(s.get("notes")) for s in row["ranges"])
        for row in rows
    )


def private_note(hidden):
    return f"{wording.count(hidden, 'private field')} left out. Use --private to include them."


def labels_of(row, private):
    """Return the checked labels of a row, also if no clip gets them. Its duration is unknown."""
    fields = {k: copy.deepcopy(row[k]) for k in TAG_FIELDS + PRIVATE if k in row}
    labels = {**copy.deepcopy(lib.EMPTY), **fields}
    lib.validate(labels, math.inf)
    return labels if private else {**labels, **dict.fromkeys(PRIVATE, "")}


def describe_row(row, private):
    labels = labels_of(row, private)
    shown = {k: labels[k] for k in TAG_FIELDS if labels[k]}
    if labels["ranges"]:
        shown["ranges"] = len(labels["ranges"])
    return {**{k: row[k] for k in SOURCE}, "labels": shown}


def describe_clip(item, row, args):
    """Say what a clip has of a row: all labels if an import would change nothing, and the hold.

    An import adds only the ranges that are missing. It never holds a released range again. Nobody
    knows what a clip with damaged labels has.
    """
    try:
        has_labels = not lib.damage(item) and merge(item, row, None, args.private) == item["data"]
    except ValueError:
        has_labels = False
    try:
        held = merge(item, row, args.merge or "keep-local", args.private)["range_hold"]
    except ValueError:
        held = True
    return {
        **{k: item[k] for k in IDENTITY},
        "choice": item["data"]["choice"],
        "has_labels": has_labels,
        "hold_released": bool(row["ranges"]) and not held,
    }


def barred(item, row, args):
    """Say whether the hold of new saved ranges is impossible, because the clip is rejected."""
    if item["data"]["choice"] != "reject":
        return False
    try:
        return merge(item, row, args.merge, args.private)["range_hold"]
    except ValueError:
        return False


OTHERS = " To use only the clips of another volume, add --volume with its name."


def away(root):
    """Say why no clip of a volume can be compared. Empty if it is connected and scanned."""
    if not catalog.online(root):
        return f"Volume {brief(root['name'])} is not connected. Connect the drive"
    return "" if root["complete"] else f"The last scan of {brief(root['name'])} did not finish"


def stop_if_away(index, volume):
    root = index.execute("SELECT * FROM roots WHERE name=?", (volume,)).fetchone()
    if away(root):
        raise Stale(away(root) + ". Scan the volume again, then repeat this command.")


def compare(index, items, rows, args, filled):
    """Read each clip that can match a row once. Return the checksums, and the clips without one.

    A clip that cannot be read stops the import only if a row with labels could need it.
    """
    ids = {i["id"] for i in items}
    named = {row["id"]: row["sha256"] for row in rows if row["id"] in ids}
    sizes = {row["bytes"] for row in rows if row["sha256"] and row["id"] not in ids}
    opened = [i for i in items if i["id"] in named or i["bytes"] in sizes]
    hashed = [i for i in opened if named.get(i["id"]) or i["bytes"] in sizes]
    needed = filled | {row["bytes"] for row in rows if row["id"] in filled - ids and row["sha256"]}
    sums, unread = {}, {}
    # Open all of them first. That is quick, and reading a whole drive can take hours.
    for step, clips in ((lib.reachable, opened), (digest, hashed)):
        for item in clips:
            if item["id"] in unread:
                continue
            try:
                sums[item["id"]] = step(index, item)
            except (OSError, ValueError) as exc:
                stop_if_away(index, item["volume"])
                damaged = catalog.DAMAGED in item["protections"]
                error = catalog.DAMAGED if damaged else wording.clip(exc, step=False)
                unread[item["id"]] = {**{k: item[k] for k in SOURCE}, "error": error}
        lost = [
            unread[i["id"]] for i in opened if i["id"] in unread and needed & {i["id"], i["bytes"]}
        ]
        if lost and not args.skip_unclear:
            count = "1 clip" if len(lost) == 1 else f"{len(lost)} clips"
            lines = [f"{count} could not be read and compared, so nothing was imported."]
            lines += unread_lines(lost)
            lines.append(RESCAN)
            lines.append("To import the rows of other sizes: " + again(args, "--skip-unclear"))
            lines += explain(args, lines)
            raise Blocked(Lines(*lines), not_compared=lost)
    return sums, unread


def settled(copies):
    """Return the rows that keep a copy of their own, however the copies are shared out.

    The argument has the copies with the labels of each row. One copy can settle one row only. If
    several rows compete for too few copies, none of these rows is settled, in any order.
    """
    owner, own, lost, dead = {}, {}, set(), set()
    for start in copies:
        via, queue, free = {}, [start], None
        for row in queue:
            for clip in copies[row]:
                if clip in via or clip in dead:
                    continue
                via[clip] = row
                if clip not in owner:
                    free = clip
                    break
                queue.append(owner[clip])
            if free:
                break
        else:
            # Each of these rows can take the place of another one, so one is always left over.
            lost.update(queue)
            dead.update(via)
        while free:
            row = via[free]
            owner[free] = row
            own[row], free = free, own.get(row)
    return copies.keys() - lost


def match(index, home, items, rows, args, volume):
    """Find the clip of each row: the clip with its ID, or the only one with the same content.

    If several clips fit a row, or one clip fits several rows with labels, a person must decide.
    Return the clear pairs, a report about the other rows, and whether this is a partial import.
    """
    # Check every row before the first clip is read.
    filled = set()
    for row in rows:
        with naming(row):
            if type(row["bytes"]) is not int or not isinstance(row["sha256"], str):
                raise ValueError("Invalid recording size or digest.")
            if labels_of(row, args.private) != lib.EMPTY:
                filled.add(row["id"])
    if volume:
        need(index, home, [volume], "This import needs volume {}.")
        stop_if_away(index, volume)
    sums, unread = compare(index, items, rows, args, filled)
    by_id, by_size, elsewhere = {i["id"]: i for i in items}, {}, {}
    for item in items:
        by_size.setdefault(item["bytes"], []).append(item)
    found = []
    for row in sorted(rows, key=lambda row: [row[k] for k in ("volume", "path", "id")]):
        own = by_id.get(row["id"])
        peers = [own] if own else by_size.get(row["bytes"], []) if row["sha256"] else []
        clips = [i for i in peers if i["id"] in sums and (own or sums[i["id"]] == row["sha256"])]
        if own and clips and row["sha256"] and sums[own["id"]] != row["sha256"]:
            with naming(row, own):
                raise Stale(
                    "Portable content check failed. The clip has other content than the file says."
                )
        found.append((row, clips, [unread[i["id"]] for i in peers if i["id"] in unread]))
    if not (volume or args.clip):
        # Look only at volumes that can have a clip for a row without one.
        sizes = {
            row["bytes"] for row, clips, lost in found if row["sha256"] and not (clips or lost)
        }
        there = index.execute(
            "SELECT DISTINCT root,size,complete FROM clips JOIN roots ON name=root ORDER BY root"
        ).fetchall()
        there = [row for row in there if row["size"] in sizes]
        scanned = {row["root"] for row in there if row["complete"]}
        reason = "Volume {} can have the clip of a row."
        connected = need(index, home, scanned, reason, RECONNECT + OTHERS)
        for row in there:
            if not connected.get(row["root"]):
                elsewhere.setdefault(row["size"], []).append(row["root"])
    alone = [
        (row["id"], clips[0]["id"]) for row, clips, lost in found if len(clips) == 1 and not lost
    ]
    wanted = Counter(clip for uid, clip in alone if uid in filled)
    claimed = Counter(clip for _, clip in alone)
    clear = {uid: clip for uid, clip in alone if (wanted if uid in filled else claimed)[clip] == 1}
    rejected = {
        row["id"]
        for row, clips, _ in found
        if row["id"] in clear and row["id"] in filled and barred(clips[0], row, args)
    }
    damaged = {uid for uid, clip in clear.items() if lib.DAMAGED in by_id[clip]["protections"]}
    clear = {uid: clip for uid, clip in clear.items() if uid not in rejected | damaged}
    taken = {clip for uid, clip in clear.items() if uid in filled}
    done, copies, others = {}, {}, []
    for row, clips, lost in found:
        if row["id"] in clear:
            continue
        if lost:
            reason = "not compared"
        elif row["id"] in rejected:
            reason = "rejected"
        elif row["id"] in damaged:
            reason = "damaged labels"
        elif clips:
            reason = "several matches" if len(clips) > 1 else "shared match"
        elif not row["sha256"]:
            reason = "no checksum"
        else:
            reason = "not connected" if row["bytes"] in elsewhere else "no match"
        entry = {
            **describe_row(row, args.private),
            "reason": reason,
            "candidates": [describe_clip(clip, row, args) for clip in clips],
        }
        if lost:
            entry["not_compared"] = lost
        if reason == "not connected":
            entry["not_connected"] = elsewhere[row["bytes"]]
        others.append(entry)
        # As long as a clip cannot be compared, the row stays in the list and names it.
        if row["id"] in filled and not lost:
            ready = [c for c in entry["candidates"] if c["has_labels"] and not c["hold_released"]]
            done[row["id"]] = ready
            if not clips or len(ready) < len(clips):
                copies[row["id"]] = [c["id"] for c in ready if c["id"] not in taken]
    # A row with its labels on every copy needs no copy of its own.
    for uid in copies.keys() - settled(copies):
        del done[uid]
    # Name the copies that have the labels of no row. They have no hold from this file.
    settling = taken.union(clip["id"] for clips in done.values() for clip in clips)
    unchanged = [
        {
            **{k: e[k] for k in (*SOURCE, "labels")},
            "clips": done[e["id"]],
            "other_copies": [c for c in e["candidates"] if c["id"] not in settling],
        }
        for e in others
        if e["id"] in done
    ]
    unclear = [e for e in others if e["id"] in filled and e["id"] not in done]
    unlabeled = [e for e in others if e["id"] not in filled]
    # The text can be cut, so name first what a person can decide, and then what blocks cleanup.
    order = list(UNCLEAR)
    unclear.sort(key=lambda row: (order.index(row["reason"]), "ranges" not in row["labels"]))
    # A partial import can be repeated. It touches only the clips that get a label.
    partial = bool(args.skip_unclear or args.row or unclear or unchanged)
    pairs = [
        (row, by_id[clear[row["id"]]])
        for row in rows
        if row["id"] in clear and (row["id"] in filled or not partial)
    ]
    counts = {
        "selected": len(rows),
        "matched": len(pairs),
        "unchanged": len(unchanged),
        "unclear": len(unclear),
        "unclear_with_ranges": sum("ranges" in row["labels"] for row in unclear),
        "without_labels": len(rows) - len(pairs) - len(unchanged) - len(unclear),
    }
    report = {
        "file_rows": counts,
        "unchanged": unchanged,
        "unclear": unclear,
        "unclear_without_labels": unlabeled,
    }
    return pairs, report, partial


def again(args, *options, row=None, clip=None, merge=None):
    """Return this import as a command to copy, or the same for one row and one clip."""
    name = "./" + args.input if args.input.startswith("-") else args.input
    values = [("--format", args.format), ("--merge", args.merge or merge)]
    if clip:
        values += [("--row", row), ("--clip", clip)]
    else:
        if args.skip_unclear:
            options = ("--skip-unclear", *options)
        values += [("--volume", args.volume), ("--collection", args.collection)]
        values += [("--clip", uid) for uid in args.clip or ()]
        values += [("--row", uid) for uid in args.row or ()]
    parts = [name, "--match-by-content", *(["--private"] if args.private else [])]
    parts += [word for key, value in values if value for word in option(key, value)]
    return command("tags", "import", *parts, *work_dir(args), *options)


def explain(args, lines):
    """Return what a person must know to use the commands in these lines."""
    text = []
    if any(line.startswith("    pyvidsort tags import") for line in lines):
        text.append(
            "Each import command for one clip shows a preview. Add --apply to save the labels there."
        )
    names = (args.input, *work_dir(args), args.volume, args.collection)
    unsafe = not all((name or "").isprintable() for name in names)
    if unsafe and any("pyvidsort " in line and "NAME" in line for line in lines):
        text.append(
            "NAME stands for a name with characters that are not safe to print. Rename the file or "
            "folder, or let the terminal complete its name with the Tab key. In place of a volume "
            "or a collection, use --clip with clip IDs."
        )
    return text


def carried(labels):
    """Say in one line which labels a row has."""
    parts = []
    for field, value in labels.items():
        if field == "keywords":
            parts.append(brief(", ".join(value), 80))
        elif field == "rating":
            parts.append(wording.count(value, "star"))
        elif field == "ranges":
            parts.append("1 saved range" if value == 1 else f"{value} saved ranges")
        else:
            parts.append(f"{field} {brief(value, 80)}")
    return " · ".join(parts or ["private fields"])


def cut(entries, limit, name):
    """Return the first entries, and a line that counts the others."""
    more = len(entries) - limit
    return entries[:limit], [f"{more} more {name}"] if more > 0 else []


def unread_lines(clips):
    shown, more = cut(clips, CANDIDATES, "clips")
    lines = [
        f"{c['id']} {brief(c['volume'])} {brief(c['path'])} · {brief(c['error'])}" for c in shown
    ]
    return ["  " + line for line in lines + more]


def hold_lines(clip, args):
    """Say why the saved ranges of a clip do not hold it, and what a person can do."""
    clip, lines = {**clip.get("data", {}), **clip}, []
    if clip["choice"] == "reject":
        lines.append(
            "A rejected clip cannot have the hold of saved ranges. To take back the reject first: "
            + command("decide", clip["id"], *work_dir(args), "--undecided")
        )
    if clip.get("hold_released"):
        add = ("tag", "add", clip["id"], *work_dir(args), "--in", "START", "--out", "END")
        lines.append(
            "The hold of its saved ranges was released, and an import does not bring it back. To "
            "hold the clip again, add a range: " + command(*add)
        )
    return lines


def clip_lines(clip, row, args, unclear):
    """Name one clip of a row, what it has of the labels, and what a person can do."""
    uid = clip["id"]
    choice = "" if clip["choice"] == "undecided" else " · " + clip["choice"]
    lines = [f"{uid} {brief(clip['volume'])} {brief(clip['path'])}{choice}"]
    if clip["choice"] == lib.UNKNOWN:
        return ["  " + line for line in [*lines, f"  Its labels are damaged. {lib.RESTORE} first."]]
    if "ranges" in row["labels"]:
        lines += ["  " + line for line in hold_lines(clip, args)]
    if clip["has_labels"] and unclear and not clip["hold_released"]:
        if row["reason"] == "not compared":
            end = " and the hold of its saved ranges." if "ranges" in row["labels"] else "."
        else:
            end = ", but one clip can count for one row only."
        lines.append("  It has these labels" + end)
    elif not clip["has_labels"] and not unclear:
        lines.append("  It keeps its own values where they differ, because of --merge keep-local.")
    if unclear and not clip["has_labels"]:
        # Such a clip needs a merge option. This one replaces nothing.
        merge = "keep-local" if clip["revision"] and not args.merge else None
        if merge:
            lines.append(
                "  This clip was changed before. With --merge keep-local, its own values win over "
                "the values of the file."
            )
        lines.append("  " + again(args, row=row["id"], clip=uid, merge=merge))
    return ["  " + line for line in lines]


def describe_rows(rows, args, unclear=False):
    """Name rows of the file with their clips. Add a command for each clip that needs a decision."""
    lines, short = [], False
    shown, more_rows = cut(rows, lib.LISTED, "rows")
    for row in shown:
        lines.append(f"{row['id']} {brief(row['volume'])} {brief(row['path'])}")
        clips = row["candidates" if unclear else "clips"]
        lists = [(clips, unclear)]
        if unclear:
            volumes = ", ".join(map(brief, row.get("not_connected", ())))
            end = f": {volumes}." if volumes else ":" if clips or "not_compared" in row else "."
            lines += ["  " + carried(row["labels"]), "  " + UNCLEAR[row["reason"]] + end]
            if "not_compared" in row:
                lines += unread_lines(row["not_compared"])
                lines += ["  These clips have the same content:"] if clips else []
                short = short or len(row["not_compared"]) > CANDIDATES
        elif row["other_copies"]:
            lists.append((row["other_copies"], True))
        for n, (clips, open_) in enumerate(lists):
            lines += ["  Other copies without these labels or their hold:"] if n else []
            clips, more = cut(clips, CANDIDATES, "clips")
            for clip in clips:
                lines += clip_lines(clip, row, args, open_)
            lines += ["  " + line for line in more]
            short = short or bool(more)
    lines += more_rows
    if short or more_rows:
        lines.append("To list all of them: " + again(args, "--json"))
    return lines


def describe_unclear(report, args):
    """Name the rows that need a decision, and say how to go on."""
    rows = report["unclear"]
    lines = describe_rows(rows, args, unclear=True)
    if any("not_compared" in row for row in rows):
        lines.append(RESCAN)
    if rows and report["file_rows"]["matched"] and not args.skip_unclear:
        lines.append(
            "To import only the rows with exactly one match: "
            + again(args, "--skip-unclear", "--apply")
        )
    return lines


def summary(report, end):
    """Say how many rows need a decision, and which protection is missing for that."""

    def rows(count):
        return "1 row" if count == 1 else f"{count} rows"

    unclear, total = report["unclear"], report["file_rows"]["selected"]
    reasons = Counter(row["reason"] for row in unclear)
    rejected, damaged = reasons["rejected"], reasons["damaged labels"]
    parts = []
    for count, one, many in (
        (
            len(unclear) - rejected - damaged,
            "does not match exactly one clip",
            "do not match exactly one clip",
        ),
        (rejected, "is for a rejected clip", "are for a rejected clip"),
        (damaged, "is for a clip with damaged labels", "are for a clip with damaged labels"),
    ):
        if count:
            who = f"{count} of {total} rows" if total > 1 else "The row"
            parts.append(f"{who} {one if count == 1 else many}")
    text = ", and ".join(parts) + end
    ranged = [row["candidates"] for row in unclear if "ranges" in row["labels"]]
    held = sum(any(c["has_labels"] and not c["hold_released"] for c in clips) for clips in ranged)
    if held < len(ranged):
        text += (
            " Saved ranges hold a clip against cleanup. This import gives no clip the hold of "
            f"{rows(len(ranged) - held)} with saved ranges."
        )
    if held:
        text += (
            f" For {rows(held)} with saved ranges, a clip already has the hold, but another copy "
            "can be without it."
        )
    return text + (
        " A tags file never contains Keep, Protected, Later, favorites or project holds. "
        "Set these yourself."
    )


def display(data, args):
    """Show an import: first the clips that match, then the rows that need a person."""
    undo = command("tag", "undo", "BATCH_ID", *work_dir(args), "--apply")
    if hidden := data.get("private_left_out"):
        print(private_note(hidden))
    counts = data.get("file_rows")
    if counts and not data["files"]:
        print("Nothing to import")
    else:
        library_cli.display(data)
    released = [item for item in data.get("items", []) if item.get("hold_released")]
    released, more = cut(released, lib.LISTED, "clips")
    lines = ["Clips with these ranges, but without their hold:"] if released else []
    for item in released:
        lines.append(f"{item['id']} {brief(item['volume'])} {brief(item['path'])}")
        lines += ["  " + line for line in hold_lines(item, args)]
    lines += more
    lines += merge_lines(data.get("not_taken"), args.merge)
    if counts:
        if counts["selected"] < counts["total"]:
            lines.append(f"Rows used from the file: {counts['selected']} of {counts['total']}")
        for field, text in (
            ("without_labels", "Rows left out because they have no labels to import"),
            ("hold_released", "Clips with saved ranges that do not hold them any more"),
            ("unchanged", "Rows whose clip needs no change"),
        ):
            if counts[field]:
                lines.append(f"{text}: {counts[field]}")
        # An import of every row has these clips in the list above.
        lines += describe_rows(data["unchanged"], args) if data["changed"] == data["files"] else []
        if data["unclear"]:
            lines.append("Not imported:" if data["applied"] else "Rows that need a decision:")
            lines += describe_unclear(data, args)
    for line in lines + explain(args, [*lines, undo] if data.get("files") else lines):
        print(line)


def merge_lines(entries, policy):
    """Name the values that a merge did not take."""
    if not entries:
        return []
    side = "file" if policy == "keep-local" else "clip"
    lines = [f"Values of the {side} that --merge {policy} does not take:"]
    verb = "stays" if policy == "keep-local" else "replaced by"
    shown, more = cut(entries, lib.LISTED, "values. --json lists all of them")

    def text(value):
        return brief(value, 80) if isinstance(value, str) else str(value)

    for e in shown:
        name = f"{e['id']} {brief(e['volume'])} {brief(e['path'])}"
        values = f"{text(e['not_taken'])}, {verb} {text(e['taken'])}"
        lines.append(f"  {name} · {e['field']}: {values}")
    return lines + ["  " + line for line in more]


@contextmanager
def naming(row, item=None):
    """Name the clip in a refusal of one row, or the row if no clip matches."""
    try:
        yield
    except (ValueError, OSError, TypeError, OverflowError, RecursionError) as exc:
        path = (item or row)["path"]
        text = "Invalid exchange data."
        if isinstance(exc, OSError):
            text = wording.clip(exc, step="Scan the volume again, then repeat the import.")
        elif isinstance(exc, ValueError):
            text = str(exc)
        if repr(path) in text or brief(path) in text:
            raise
        uid, volume = (item or row)["id"], brief((item or row)["volume"])
        what = "Clip" if item else "Row"
        # The text can have real lines, and + keeps them.
        text = f"Nothing was imported. {what} {uid} {volume} {brief(path)}: " + text
        if isinstance(exc, Blocked):
            raise type(exc)(text, **exc.details) from exc
        raise (Stale if isinstance(exc, (Stale, OSError)) else ValueError)(text) from exc


def unknown_row(index, row):
    """Say why no listed clip has the ID of a row. A damaged entry hides the ID."""
    volume, path = row["volume"], row["path"]
    sql = "SELECT * FROM clips WHERE root=? AND path=?"
    clip = index.execute(sql, (volume, path)).fetchone()
    if clip and catalog.DAMAGED in catalog.saved_clip(clip)[0]:
        return damaged_entry([path], volume)
    return f"Unknown, offline or changed recording {brief(path)} on volume {brief(volume)}."


def incoming_row(index, args, row, item, by_id, partial):
    """Check one row against its clip. Return the change, or None if a partial import needs none."""
    relink = bool(item) and item["id"] != row["id"]
    if not item or not relink and any(row[k] != item[k] for k in ("volume", "path")):
        raise Stale(unknown_row(index, row))
    lib.check_entry(item)
    lib.check_readable(item)
    if args.command == "decisions":
        if row["revision"] != item["revision"] or row["evidence"] != decision_row(item)["evidence"]:
            raise Stale("Revision or evidence changed. Export again.")
        d = copy.deepcopy(item["data"])
        if d["choice"] != row["choice"] and (
            d["choice"] in ("keep", "protected", "later") or row["choice"] == "reject"
        ):
            raise Stale("Release holds or reject a clip only through direct review.")
        d.update({k: row[k] for k in DECISIONS[:-1]})
        if d["choice"] != item["data"]["choice"] and d["reason"] == item["data"]["reason"]:
            # The file still has the reason of the earlier choice.
            d["reason"] = ""
    else:
        if (
            type(row["bytes"]) is not int
            or item["bytes"] != row["bytes"]
            or not isinstance(row["sha256"], str)
        ):
            raise ValueError("Invalid recording size or digest.")
        if by_id and row["sha256"] and row["sha256"] != digest(index, item):
            raise Stale(
                "Portable content check failed. The clip has other content than the file says."
            )
        if partial and merge(item, row, args.merge, args.private) == item["data"]:
            # A person can repeat a partial import. A new revision would block the undo of
            # the first one.
            return None
        if item["revision"] and row["revision"] != item["revision"] and not args.merge:
            raise Stale(
                "Divergent versions. The labels changed after the export. Choose --merge keep-local "
                "or prefer-incoming."
            )
        d = merge(item, row, args.merge, args.private)
        if barred(item, row, args):
            name = f"{item['id']} {brief(item['volume'])} {brief(item['path'])}"
            raise Stale(Lines(f"Nothing was imported. {name}", hold_lines(item, args)[0]))
    # The step that saves checks this again, but it does not name the clip.
    lib.checked(index, item)
    lib.validate(d, item["duration"])
    extra = {"source": {k: row[k] for k in SOURCE}} if relink else {}
    if args.command == "tags":
        extra["hold_released"] = describe_clip(item, row, args)["hold_released"]
    return (item, d), extra


def incoming(index, db, home, args, items, volume=None):
    by_id = {i["id"]: i for i in items}
    if args.operation == "inspect":
        item = by_id.get(args.input)
        if not item:
            raise ValueError("Specify one known online clip.")
        tags, rating = read_xmp(args.xmp) if args.xmp else embedded(index, item)
        origin = "xmp" if args.xmp else "embedded"
        if not tags and not rating:
            return {"files": 0, "items": [], "origin": origin}
        d = merge(item, {"keywords": tags, "rating": rating}, args.merge, False)
        return {
            **lib.save(index, home, db, [(item, d)], origin, apply=args.apply),
            "origin": origin,
        }
    if not args.input:
        raise ValueError("Supply an interchange file.")
    path = Path(args.input)
    fmt = args.format or catalog.suffix(path).lower().lstrip(".")
    if fmt not in ("json", "csv"):
        raise ValueError("Choose JSON or CSV. For XMP use tags inspect CLIP --xmp FILE.")
    rows = load(path, args.command, fmt)
    report, partial = None, False
    if args.command == "tags" and args.match_by_content:
        named = set(args.row or (row["id"] for row in rows))
        unknown = named.difference(row["id"] for row in rows)
        if unknown:
            raise ValueError("The file has no row " + ", ".join(map(brief, sorted(unknown))) + ".")
        total, rows = len(rows), [row for row in rows if row["id"] in named]
        pairs, report, partial = match(index, home, items, rows, args, volume)
        counts = report["file_rows"] = {"total": total, **report["file_rows"]}
        ready = pairs or counts["unchanged"]
        if args.apply and report["unclear"] and not (args.skip_unclear and ready):
            lines = [summary(report, ", so nothing was imported."), *describe_unclear(report, args)]
            raise Blocked(Lines(*lines, *explain(args, lines)), **report)
    else:
        pairs = [(row, by_id.get(row["id"])) for row in rows]
    batch, extra, same = [], [], []
    losing = []
    for row, item in pairs:
        with naming(row, item):
            change = incoming_row(index, args, row, item, report is None, partial)
        if args.command == "tags":
            losing += not_taken(item, row, args.merge, args.private)
        if change is None:
            same.append((row, item))
            continue
        batch.append(change[0])
        extra.append(change[1])
    # Each row is checked now.
    hidden = args.command == "tags" and not args.private and private_values(r for r, _ in pairs)
    if report is None or batch:
        result = lib.save(index, home, db, batch, args.command + " import", apply=args.apply)
    else:
        result = lib.outcome([], None)
    for entry, fields in zip(result["items"], extra):
        entry.update(fields)
    if args.command == "decisions":
        for item, data in batch:
            previous = item["data"]
            if not previous["reason"] or previous["reason"] == data["reason"]:
                continue
            if data["reason"]:
                field = "replaced_reasons"
            elif previous["choice"] == data["choice"]:
                field = "cleared_reasons"
            else:
                # lib.save already reported that the change of choice cleared the reason.
                continue
            result.setdefault(field, []).append(
                {"id": item["id"], "path": item["path"], "reason": previous["reason"]}
            )
    if args.command == "tags" and args.merge:
        result["not_taken"] = losing
    if hidden:
        result["private_left_out"] = hidden
    if report is None:
        return result
    if not partial:
        # An import of every row lists all clips. Count its rows in the same way.
        same = [pair for pair, saved in zip(pairs, result["items"]) if not saved["changed"]]
    for row, item in same:
        clips = [describe_clip(item, row, args)]
        report["unchanged"].append(
            {**describe_row(row, args.private), "clips": clips, "other_copies": []}
        )
    counts["matched"] -= len(same)
    counts["unchanged"] += len(same)
    # The text can be cut, so name first the clips that lost their hold.
    report["unchanged"].sort(
        key=lambda row: (
            not any(clip["hold_released"] for clip in row["clips"]),
            *(row[k] for k in ("volume", "path", "id")),
        )
    )
    clips = [clip for row in report["unchanged"] for clip in row["clips"]]
    clips += [item for item in result["items"] if item["changed"]]
    counts["hold_released"] = sum(clip["hold_released"] for clip in clips)
    if report["unclear"]:
        them = "it" if counts["unclear"] == 1 else "them"
        if args.apply:
            end = f". This import left {them} out."
        elif args.skip_unclear:
            end = f". --skip-unclear leaves {them} out."
        else:
            end = f". With --apply, nothing is imported unless --skip-unclear leaves {them} out."
        report["warnings"] = [summary(report, end)]
    return {**result, **report}


def selects_query(args):
    tags = lib.keywords(args.range_tag or [])
    if args.any_range_tag and not tags:
        raise ValueError("Use --any-range-tag with --range-tag.")
    search = ""
    if args.range_search is not None:
        search = lib.text(args.range_search)
        if not search:
            raise ValueError("Specify text for --range-search.")
    lengths = lib.range_length_filters(vars(args))
    status = getattr(args, "range_keyword_status", None)
    if tags or search or lengths or status:
        query = {"tag": tags, "any_tag": args.any_range_tag, "search": search, **lengths}
        if status:
            query["range_keyword_status"] = status
        return query
    return None


def execute(index, home, args):
    range_query = selects_query(args) if args.command == "export" else None
    if getattr(args, "row", None) or getattr(args, "skip_unclear", False):
        if args.operation != "import":
            raise ValueError("Use --row and --skip-unclear only with tags import.")
        if not args.match_by_content:
            raise ValueError("Use --row and --skip-unclear together with --match-by-content.")
    with lib.connect(home) as db:
        if args.operation == "embed":
            from . import embed

            return embed.execute(index, db, home, args)
        filters = collection(db, args.collection, args.volume) if args.collection else {}
        if args.volume:
            filters["volume"] = args.volume
        warnings = []
        if args.operation in ("import", "inspect"):
            # Every row names its clip. A clip that cannot be read refuses the import. A filter can
            # miss it, so name it then.
            damaged = []
            step = RECONNECT + ("" if searches.has_volume(args, filters) else OTHERS)
            items = lib.records(index, db, filters, args.clip, damaged=damaged, unanswered=step)
            shown = {(i["volume"], i["path"]) for i in items}
            missed = [clip for clip in damaged if clip[:2] not in shown]
            warnings = lib.describe_damaged(missed, lib.LEFT_OUT)
        else:
            # An export never replaces a file, and this run has already written one.
            step = lib.Step("then repeat this command with another file name for --output")
            items, warnings = lib.selection(index, db, filters, args.clip, step=step)
        if args.clip and len(items) != len(args.clip):
            hidden = lib.hidden_id(index, args.volume)
            raise Stale("Missing, duplicate or offline ID." + hidden)
        if args.operation in ("import", "inspect"):
            if args.output:
                raise ValueError("Import only changes the local catalog.")
            try:
                result = incoming(index, db, home, args, items, filters.get("volume"))
            except (csv.Error, RecursionError, OverflowError, TypeError) as exc:
                raise ValueError("Invalid exchange data.") from exc
            warnings += result.get("warnings", [])
            return {**result, **({"warnings": warnings} if warnings else {})}
        if args.input or getattr(args, "apply", False) or getattr(args, "preview", False):
            raise ValueError("Use --output with a new file for export.")
        kind = "selects" if args.command == "export" else args.command
        range_indices = None
        if range_query is not None:
            range_indices = {
                item["id"]: [
                    i for _, i in lib.same_range_matches(item["data"]["ranges"], range_query)
                ]
                for item in items
            }
            items = [item for item in items if range_indices[item["id"]]]
            if not items:
                if warnings:
                    raise Stale("No saved ranges matched the range filters. " + " ".join(warnings))
                raise ValueError("No saved ranges matched the range filters.")
        fmt = args.format or ("csv" if kind == "selects" else "json")
        if not args.output:
            raise ValueError("Specify --output FILE.")
        target = args.output.expanduser()
        for volume, folder in overlapping(
            index, target.resolve(), "Volume {} can contain the folder of the new file."
        ):
            if not (
                getattr(args, "adjacent", False)
                and len(items) == 1
                and items[0]["volume"] == volume
                and catalog.same_folder(target.resolve().parent, (folder / items[0]["path"]).parent)
                and target.name == Path(items[0]["path"]).name + ".pyvidsort." + fmt
            ):
                raise ValueError(
                    "Use a separate output directory or explicitly name one adjacent .pyvidsort sidecar."
                )
        if args.redact:
            content = json.dumps({"schema": 1, "kind": "summary", "files": len(items)}) + "\n"
            count = len(items)
        else:
            if kind == "decisions":
                rows = [decision_row(i) for i in items]
            elif kind == "tags":
                rows = [tag_row(index, i, args) for i in items]
            else:
                rows = list(selects(items, args.handles, range_indices=range_indices))
            count = len(rows)
            if warnings and not rows:
                raise Stale("Nothing else matched the selection. " + " ".join(warnings))
            content = dump(kind, rows, fmt)
        if getattr(args, "adjacent", False):
            if len(items) != 1 or not args.clip:
                raise ValueError("Choose a single --clip for an adjacent sidecar.")
            lib.checked(index, items[0])
        with os.fdopen(
            wording.new_file(target),
            "w",
            encoding="utf-8",
            newline="",
        ) as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        hidden = 0
        if kind == "tags" and fmt != "xmp" and not args.private:
            hidden = private_values(item["data"] for item in items)
        return {
            "files": count,
            "format": fmt,
            "output": str(target),
            "limitations": "Clip keywords and rating only. Ranges and private fields omitted."
            if fmt == "xmp"
            else "",
            **({"private_left_out": hidden} if hidden else {}),
            **({"warnings": warnings} if warnings else {}),
        }
