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
from pathlib import Path
from xml.etree import ElementTree as ET

from . import catalog, media
from . import library as lib
from .library_cli import collection
from .review import Stale

COMMANDS = ("tags", "decisions", "export")
IDENTITY = ("id", "volume", "path", "revision")
TAG_FIELDS = ("keywords", "rating", "ranges", "project", "camera", "subject", "shot_type")
PRIVATE = ("notes", "client", "location")
DECISIONS = ("choice", "reason", "notes", "remind", "evidence")
MAX_FILE = 16 * 1024 * 1024
DC = "{http://purl.org/dc/elements/1.1/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
XMP = "{http://ns.adobe.com/xap/1.0/}"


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
        )
        p.add_argument("input", nargs="?", help="import file, or clip ID for inspect or embed")
        p.add_argument("--volume")
        p.add_argument("--clip", action="append")
        p.add_argument("--collection")
        p.add_argument("--output", type=Path)
        p.add_argument(
            "--format", choices=("csv", "json", "xmp") if name == "tags" else ("csv", "json")
        )
        if name == "tags":
            p.add_argument(
                "--private", action="store_true", help="include notes, location and client"
            )
            p.add_argument(
                "--portable",
                action="store_true",
                help="read the full content for portable identity",
            )
            p.add_argument("--match-by-content", action="store_true")
            p.add_argument("--merge", choices=("keep-local", "prefer-incoming"))
            p.add_argument("--adjacent", action="store_true")
            p.add_argument("--xmp", type=Path, help="inspect this XMP instead of embedded keywords")
        if name == "export":
            p.add_argument("--handles", type=float, default=0)
        else:
            mode = p.add_mutually_exclusive_group()
            mode.add_argument("--preview", action="store_true")
            mode.add_argument("--apply", action="store_true")


def digest(index, item):
    root = lib.checked(index, item)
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


def selects(items, handles):
    if not math.isfinite(handles) or handles < 0:
        raise ValueError("Handles must be finite and nonnegative.")
    for item in items:
        d = item["data"]
        for s in d["ranges"]:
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


def load(path, kind, fmt):
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(read_file(path), newline=""), strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Missing or duplicate CSV headings.")
        rows = []
        for item in reader:
            if item.pop("schema", None) != "1" or item.pop("kind", None) != kind or None in item:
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
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Expected a row object.")
        required = set(
            IDENTITY + (DECISIONS if kind == "decisions" else (*TAG_FIELDS, "bytes", "sha256"))
        )
        if set(row) != required and not (kind == "tags" and set(row) == required.union(PRIVATE)):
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
        **{k: source[k] for k in TAG_FIELDS + PRIVATE if k in source},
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


def incoming(index, db, home, args, items):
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
    fmt = args.format or path.suffix.lower().lstrip(".")
    if fmt not in ("json", "csv"):
        raise ValueError("Choose JSON or CSV. For XMP use tags inspect CLIP --xmp FILE.")
    rows = load(path, args.command, fmt)
    batch = []
    for row in rows:
        item = by_id.get(row["id"])
        relink = False
        if args.command == "tags" and not item and args.match_by_content and row["sha256"]:
            matches = [
                i for i in items if i["bytes"] == row["bytes"] and digest(index, i) == row["sha256"]
            ]
            if len(matches) != 1:
                raise Stale("No unique exact content match. Limit the destination selection.")
            item = matches[0]
            relink = True
        if not item or not relink and any(row[k] != item[k] for k in ("volume", "path")):
            raise Stale("Unknown, offline or changed recording.")
        if args.command == "decisions":
            if (
                row["revision"] != item["revision"]
                or row["evidence"] != decision_row(item)["evidence"]
            ):
                raise Stale("Revision or evidence changed. Export again.")
            d = copy.deepcopy(item["data"])
            if d["choice"] != row["choice"] and (
                d["choice"] in ("keep", "protected", "later") or row["choice"] == "reject"
            ):
                raise Stale("Release holds or reject a clip only through direct review.")
            d.update({k: row[k] for k in DECISIONS[:-1]})
        else:
            if (
                type(row["bytes"]) is not int
                or item["bytes"] != row["bytes"]
                or not isinstance(row["sha256"], str)
            ):
                raise ValueError("Invalid recording size or digest.")
            if row["sha256"] and not relink and row["sha256"] != digest(index, item):
                raise Stale("Portable content check failed.")
            if item["revision"] and row["revision"] != item["revision"] and not args.merge:
                raise Stale("Divergent versions. Choose an explicit merge policy.")
            d = merge(item, row, args.merge, args.private)
        batch.append((item, d))
    return lib.save(index, home, db, batch, args.command + " import", apply=args.apply)


def execute(index, home, args):
    with lib.connect(home) as db:
        if args.operation == "embed":
            from . import embed

            return embed.execute(index, db, home, args)
        filters = collection(db, args.collection) if args.collection else {}
        if args.volume:
            filters["volume"] = args.volume
        warnings = []
        if args.operation in ("import", "inspect"):
            # Every row names its clip. A clip that cannot be read refuses the import.
            items = lib.records(index, db, filters, args.clip)
        else:
            items, warnings = lib.selection(index, db, filters, args.clip)
        if args.clip and len(items) != len(args.clip):
            raise Stale("Missing, duplicate or offline ID.")
        if args.operation in ("import", "inspect"):
            if args.output:
                raise ValueError("Import only changes the local catalog.")
            try:
                return incoming(index, db, home, args, items)
            except (csv.Error, RecursionError, OverflowError, TypeError) as exc:
                raise ValueError("Invalid exchange data.") from exc
        if args.input or getattr(args, "apply", False) or getattr(args, "preview", False):
            raise ValueError("Use --output with a new file for export.")
        kind = "selects" if args.command == "export" else args.command
        fmt = args.format or ("csv" if kind == "selects" else "json")
        if not args.output:
            raise ValueError("Specify --output FILE.")
        target = args.output.expanduser()
        for volume in index.execute("SELECT name,path FROM roots"):
            if catalog.inside(target.resolve(), Path(volume["path"])) and not (
                getattr(args, "adjacent", False)
                and len(items) == 1
                and items[0]["volume"] == volume["name"]
                and catalog.same_folder(
                    target.resolve().parent, (Path(volume["path"]) / items[0]["path"]).parent
                )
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
                rows = list(selects(items, args.handles))
            count = len(rows)
            content = dump(kind, rows, fmt)
        if getattr(args, "adjacent", False):
            if len(items) != 1 or not args.clip:
                raise ValueError("Choose a single --clip for an adjacent sidecar.")
            lib.checked(index, items[0])
        with os.fdopen(
            os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
            "w",
            encoding="utf-8",
            newline="",
        ) as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        return {
            "files": count,
            "format": fmt,
            "output": str(target),
            "limitations": "Clip keywords and rating only. Ranges and private fields omitted."
            if fmt == "xmp"
            else "",
            **({"warnings": warnings} if warnings else {}),
        }
