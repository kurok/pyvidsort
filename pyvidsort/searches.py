"""Saved searches, which the options and pages call collections.

A saved search is a name and the filters of find. It holds no clips, so a change here never touches
a clip, a label, a choice or a hold. The table has no history. Every change that loses filters
therefore reports them, with the command that saves them again.
"""

import json
import math
from collections import namedtuple

from . import commands, library
from .commands import exact, option
from .holds import brief
from .options import HELP, blank
from .review import Stale


def flag(value):
    return type(value) is bool


def text(value):
    return isinstance(value, str)


def words(value):
    return isinstance(value, list) and all(map(text, value))


def number(value):
    return type(value) in (int, float)


def pixels(value):
    # The page accepts a fraction, the terminal does not.
    return type(value) is int or type(value) is float and math.isfinite(value)


def rating(value):
    return type(value) is int and 0 <= value <= 5


def choice(value):
    return value in library.CHOICES


# Every filter that a search can save, with the check of a saved value. The option of find has the
# same name.
FILTERS = {
    "volume": text,
    "path": text,
    "include_offline": flag,
    "offline_only": flag,
    "due": flag,
    "tag": words,
    "exclude_tag": words,
    "any_tag": flag,
    "rating_min": rating,
    "min_width": pixels,
    "min_height": pixels,
    "min_duration": number,
    "max_duration": number,
    "since": text,
    "until": text,
    "favorite": flag,
    "choice": choice,
    "search": text,
    "camera": text,
    "project": text,
    "client": text,
    "subject": text,
    "location": text,
    "shot_type": text,
}
# An error message names this many saved searches.
LISTED = 5
# The filters are None if this version cannot use the saved text.
Saved = namedtuple("Saved", "rowid name text filters")


def add_command(commands, common):
    p = commands.add_parser(
        "collection", help="list, rename or delete saved searches", allow_abbrev=False
    )
    actions = p.add_subparsers(dest="action", metavar="ACTION", required=True)

    def sub(name, help, *names):
        action = actions.add_parser(
            name, parents=[common], help=help, description=help, allow_abbrev=False
        )
        for argument, about in names:
            action.add_argument(argument, metavar=argument.upper(), help=about)
        if names:
            mode = action.add_mutually_exclusive_group()
            mode.add_argument("--preview", action="store_true", help=HELP["preview"])
            mode.add_argument("--apply", action="store_true", help="save the change")

    sub("list", "show the saved searches with their filters")
    present = "name of the saved search"
    sub("rename", "give a saved search another name", ("old", present), ("new", "unused name"))
    sub("delete", "delete a saved search, never a clip or its labels", ("name", present))


def listing():
    return commands.command("collection", "list")


def correct(it):
    """Say how to end a saved search that nothing can use."""
    # Without FILTERS, a copied command would save a search that finds every clip.
    save = commands.command("find", "FILTERS", "--save-as", "NAME", "--replace")
    delete = commands.command("collection", "delete", "NAME")
    return (
        f"To save {it} again, use {save} with new filters in place of FILTERS. {delete} shows how "
        f"to delete {it}."
    )


def parse(saved):
    """Return the filters, or None if a part is unknown. Without it, a search finds too much."""
    try:
        filters = json.loads(saved)
    except (ValueError, RecursionError):
        return None
    if not isinstance(filters, dict):
        return None
    known = all(name in FILTERS and FILTERS[name](value) for name, value in filters.items())
    return filters if known else None


def load(db):
    """Read all saved searches, sorted by name. Damaged text must not hide the others."""
    rows = []
    for rowid, *saved in db.execute(
        "SELECT rowid,CAST(name AS BLOB),CAST(filters AS BLOB) FROM collections"
    ):
        name, filters = ((value or b"").decode("utf-8", "surrogateescape") for value in saved)
        rows.append(Saved(rowid, name, filters, parse(filters)))
    return sorted(rows, key=lambda row: row.name)


def lookup(rows, name):
    """Find a saved search by its name, or by the spelling that a list shows for it."""
    if not isinstance(name, str):
        return None
    for spelling in (
        lambda row: row.name == name,
        lambda row: row.name == library.key(name),
        # A list shows a control character as a code, for example \x7f.
        lambda row: repr(row.name)[1:-1] == name,
    ):
        for row in filter(spelling, rows):
            return row
    return None


def known(rows, name):
    row = lookup(rows, name)
    if row:
        return row
    if not rows:
        save = commands.command("find", "FILTERS", "--save-as", "NAME")
        saved = f"No collection is saved yet. To save one, use {save} with your filters in place "
        saved += "of FILTERS."
    else:
        names = ", ".join(brief(row.name, 60) for row in rows[:LISTED])
        more = f" and {len(rows) - LISTED} more" if len(rows) > LISTED else ""
        saved = f"Saved: {names}{more}. {listing()} shows their filters."
    raise Stale(f"Unknown collection {brief(name)}. {saved}")


def empty(filters):
    """Name the filters without a value. An older version saved them, and find refuses them."""
    return [
        "--" + name.replace("_", "-")
        for name, value in filters.items()
        if FILTERS[name] in (text, words)
        and any(blank(name, word) for word in ([value] if isinstance(value, str) else value))
    ]


def collection(db, name, volume=None):
    """Return the filters of a saved search, for one volume if it is given.

    Another volume than the saved one would select clips that the search never shows.
    """
    row = known(load(db), name)
    if row.filters is None:
        raise Stale(
            f"The filters of the collection {brief(row.name)} are damaged or unknown, so nothing "
            f"used them. {listing()} shows them. Replace or delete this collection."
        )
    names = empty(row.filters)
    if names:
        raise Stale(
            f"The collection {brief(row.name)} has no value for {' and '.join(names)}, so nothing "
            f"used it. {correct('it')}"
        )
    if not volume:
        return row.filters
    saved = row.filters.get("volume", volume)
    if saved != volume:
        raise Stale(
            f"The collection {brief(row.name)} is saved for the volume {brief(saved)}, not for "
            f"{brief(volume)}, so nothing used it. Leave out --volume, or use a collection that is "
            "saved without a volume."
        )
    return {**row.filters, "volume": volume}


def has_volume(args, filters):
    """Tell if --volume cannot choose another volume, because a saved search has one."""
    return bool(getattr(args, "saved_search", None) or args.collection) and "volume" in filters


def new_name(value):
    try:
        name = library.key(library.text(value))
        # The saved form can be longer than the typed one. It must be possible to type it too.
        library.text(name)
        name.encode()
    except ValueError as exc:
        raise Stale(
            "A collection name is one line of up to 250 characters, without control characters."
        ) from exc
    if not name:
        raise Stale("A collection needs a name.")
    return name


def unused(rows, value, advice):
    """Return the form in which a new name is saved. Refuse the name of another saved search."""
    name = new_name(value)
    if any(row.name == name for row in rows):
        raise Stale(f"The collection {brief(name)} already exists. It did not change. {advice}")
    return name


def command(filters, *more):
    """Write filters as a command, or None if it has text that find refuses or cannot be printed."""
    if empty(filters):
        return None
    parts = ["find"]
    for name, check in FILTERS.items():
        value, flags = filters.get(name), "--" + name.replace("_", "-")
        if value is None or value is False:
            continue
        if value is True:
            parts.append(flags)
            continue
        if check is pixels:
            # Sizes are whole numbers, so this finds the same clips.
            value = math.ceil(value)
        for word in value if isinstance(value, list) else [value]:
            parts += option(flags, str(word))
    return exact(*parts, *more)


def describe(row):
    """Report one saved search."""
    if row.filters is None:
        return {"name": row.name, "filters": None, "command": None, "damaged": row.text}
    return {"name": row.name, "filters": row.filters, "command": command(row.filters)}


def can_type(name):
    """Say whether a command with this name can be printed, and saves the same name again."""
    try:
        return name.isprintable() and new_name(name) == name
    except Stale:
        return False


def restore(row, *more):
    """Return the command that saves this search again, or None if nobody can type it."""
    if row.filters is None or not can_type(row.name):
        return None
    return command(row.filters, *option("--save-as", row.name), *more)


def rename_command(old, new, place=()):
    if not (can_type(old) and can_type(new)):
        return None
    # After the two dashes, a name such as -b is not an option.
    dash = "-" in (old[:1], new[:1])
    names = ["--apply", *place, "--", old, new] if dash else [old, new, "--apply", *place]
    return exact("collection", "rename", *names)


def save(db, name, filters, replace=False, place=()):
    """Save filters under an unused name, or replace the filters of an existing saved search.

    The place is the option that names the catalog, if a person gave it. Without it, the command
    that goes back would change a search with this name in another catalog.
    """
    with db:
        # Another program must not take the name between the check and the change.
        db.execute("BEGIN IMMEDIATE")
        rows, saved = load(db), json.dumps(filters)
        if not replace:
            advice = "Use another name, or repeat this in the terminal with --replace."
            # The command needs the new filters. Without them, the search would find every clip.
            if change := restore(Saved(None, new_name(name), saved, filters), "--replace", *place):
                advice = f"Use another name, or replace its filters with the new ones: {change}"
            name = unused(rows, name, advice)
            db.execute("INSERT INTO collections VALUES(?,?)", (name, saved))
            return {"name": name, "filters": filters, "command": command(filters)}
        row = known(rows, name)
        db.execute("UPDATE collections SET filters=? WHERE rowid=?", (saved, row.rowid))
    before = {**describe(row), "restore": restore(row, "--replace", *place)}
    del before["name"]
    return {
        "name": row.name,
        "filters": filters,
        "command": command(filters),
        "before": before,
    }


def rename(db, old, new, apply, place=()):
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = load(db)
        row = known(rows, old)
        if row.name == new_name(new):
            raise Stale(
                f"The collection {brief(row.name)} has this name already. Upper and lower case do "
                "not matter."
            )
        name = unused(rows, new, "Use another name.")
        if apply:
            db.execute("UPDATE collections SET name=? WHERE rowid=?", (name, row.rowid))
    return {
        "action": "rename",
        "applied": apply,
        "collection": {
            **describe(row),
            "new_name": name,
            "restore": rename_command(name, row.name, place),
        },
    }


def delete(db, name, apply, place=()):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = known(load(db), name)
        if apply:
            db.execute("DELETE FROM collections WHERE rowid=?", (row.rowid,))
    return {
        "action": "delete",
        "applied": apply,
        "collection": {**describe(row), "restore": restore(row, *place)},
    }


def execute(db, args, place=()):
    if args.action == "rename":
        return rename(db, args.old, args.new, args.apply, place)
    if args.action == "delete":
        if args.redact:
            raise ValueError(
                "Delete without --redact. The report says how to save the search again."
            )
        return delete(db, args.name, args.apply, place)
    rows = load(db)
    report = {"action": "list", "collections": [describe(row) for row in rows]}
    damaged = [brief(row.name, 60) for row in rows if row.filters is None]
    blanks = [brief(row.name, 60) for row in rows if row.filters and empty(row.filters)]
    warnings = []
    if damaged:
        warnings.append(
            f"The filters of {', '.join(damaged)} are damaged or unknown, so no command uses them. "
            + correct("them")
        )
    if blanks:
        warnings.append(
            f"A filter of {', '.join(blanks)} has no value, so no command uses it. {correct('it')}"
        )
    if warnings:
        report["warnings"] = warnings
    return report


def filters_line(entry, show=repr):
    """Say in one line what a saved search looks for.

    Damaged text is complete here, because nothing shows it again after the change.
    """
    if entry["filters"] is None:
        return "Cannot be used. Saved text: " + show(entry["damaged"])
    return entry["command"] or f"Filters: {entry['filters']!r}"


def display_saved(entry):
    """Say after the list of clips that the search was saved, and what it was before."""
    name, before = repr(entry["name"]), entry.get("before")
    if not before:
        print(f"Saved the collection {name}")
    elif before["restore"]:
        print(f"Replaced the collection {name}")
        print("To go back:", before["restore"])
    else:
        print(f"Replaced the collection {name}. Before:")
        print(" ", filters_line(before))


def display(data):
    if data["action"] == "list":
        entries = data["collections"]
        print("1 collection" if len(entries) == 1 else f"{len(entries)} collections")
        for entry in entries:
            print(repr(entry["name"]))
            print(" ", filters_line(entry, brief))
        return
    entry = data["collection"]
    name, applied = repr(entry["name"]), data["applied"]
    if not applied:
        print("Preview only · no changes saved")
    if data["action"] == "rename":
        verb = "Renamed" if applied else "Rename"
        print(f"{verb} the collection {name} to {entry['new_name']!r}")
        again = "To go back:"
    else:
        print(f"{'Deleted' if applied else 'Delete'} the collection {name}")
        if not (applied and entry["restore"]):
            print(" ", filters_line(entry))
        print("No clip, tag or choice", "changed" if applied else "changes")
        again = "To save it again:"
    if not applied:
        print("To do this, add --apply")
    elif entry["restore"]:
        print(again, entry["restore"])
