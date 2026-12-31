"""Terminal adapters for local creator review, language-independent IDs and selects."""

import argparse
import sys
from collections import Counter
from pathlib import Path

from . import holds, label_file, marks, searches, versions
from . import library as lib
from .commands import command, place, work_dir
from .options import HELP
from .review import RECONNECT
from .searches import FILTERS, collection
from .wording import count, record, safe

COMMANDS = ("find", "review", "decide", "tag", "history", "collection")
UNCHANGED = " Nothing was changed."
OTHERS = " To change only the clips of another volume, use --volume with its name."


CHOICE_HELP = {
    "undecided": "take back the choice of the clip",
    "keep": "keep the clip. Cleanup leaves it alone",
    "protected": "protect the clip. Cleanup leaves it alone",
    "later": "decide later. Cleanup leaves the clip alone until you choose again",
    "reject": "mark the clip for cleanup, which moves nothing yet. Needs an exact copy on the volume "
    "that is not rejected, or --acknowledge-unique",
}


def add_range_length_options(parser, usage):
    for bound, qualifier in (("min", "least"), ("max", "most")):
        parser.add_argument(
            f"--{bound}-range-seconds",
            type=float,
            default=argparse.SUPPRESS,
            metavar="SECONDS",
            help=f"{usage}: require a saved shot lasting at {qualifier} this long",
        )


def add_range_keyword_option(parser, usage):
    parser.add_argument(
        "--range-keyword-status",
        choices=lib.RANGE_KEYWORD_STATUSES,
        default=argparse.SUPPRESS,
        help=f"{usage}: require a saved shot with or without its own keywords",
    )


def add_commands(commands, common):
    def sub(name, help, **settings):
        return commands.add_parser(
            name, parents=[common], help=help, allow_abbrev=False, **settings
        )

    for name in ("find", "review"):
        p = sub(name, "search clip metadata or review whole recordings")
        p.add_argument("--volume", help=HELP["only_volume"])
        p.add_argument("--path", help="only the clip with this exact path in the scanned folder")
        p.add_argument(
            "--include-offline",
            action="store_true",
            help="also show clips on drives that are not connected, as in the last scan",
        )
        p.add_argument(
            "--offline-only",
            action="store_true",
            help="only clips on drives that are not connected",
        )
        p.add_argument(
            "--tag",
            action="append",
            help="only clips with this keyword. Repeatable, and then a clip needs all of them",
        )
        p.add_argument(
            "--any-tag", action="store_true", help="with several --tag: one of them is enough"
        )
        p.add_argument(
            "--exclude-tag", action="append", help="leave out clips with this keyword. Repeatable"
        )
        p.add_argument(
            "--favorite", action="store_true", help="only clips that you marked as favorites"
        )
        p.add_argument(
            "--rating-min",
            type=int,
            choices=range(6),
            help="only clips with at least this rating, 0 to 5",
        )
        for side in ("width", "height"):
            p.add_argument(
                "--min-" + side,
                type=int,
                help=f"only clips with at least this picture {side} in pixels. {HELP['unknown']}",
            )
        for arg, bound in (("min-duration", "least"), ("max-duration", "most")):
            p.add_argument(
                "--" + arg,
                type=float,
                help=f"only clips with a duration of at {bound} this, in seconds. {HELP['unknown']}",
            )
        for arg in ("camera", "project", "client", "subject", "location", "shot-type"):
            name_of = arg.replace("-", " ")
            p.add_argument(
                "--" + arg,
                help=f"only clips whose {name_of} in your labels is this text. Upper and lower case "
                "do not matter",
            )
        for arg, bound in (("since", "or later"), ("until", "or earlier")):
            p.add_argument(
                "--" + arg,
                help=f"only clips recorded on this day {bound}, as YYYY-MM-DD. {HELP['unknown']}",
            )
        p.add_argument(
            "--search",
            help="only clips with this text in the path, keywords, notes, ranges or other labels",
        )
        p.add_argument(
            "--due", action="store_true", help="only clips with a reminder for today or earlier"
        )
        p.add_argument("--choice", choices=lib.CHOICES, help="only clips with this choice")
        p.add_argument("--save-as", metavar="NAME", help="save these filters under an unused name")
        p.add_argument(
            "--replace",
            action="store_true",
            help="with --save-as: change the filters of the saved search with this name",
        )
        p.add_argument(
            "--collection",
            metavar="NAME",
            help="use the filters of a saved search. A filter that you also give replaces the same "
            "saved one, and the other saved ones stay",
        )
        p.add_argument("--limit", type=int, default=0, help="maximum results, default 0 for all")
        if name == "find":
            p.add_argument(
                "--keyword-counts",
                action="store_true",
                help="show up to 20 saved keywords with counts across all matching clips",
            )
            p.add_argument(
                "--keyword-counts-containing",
                metavar="TEXT",
                help="show counts only for saved keywords containing this text",
            )
            p.add_argument(
                "--same-range",
                action="store_true",
                help="only clips with a saved range matching the text, keywords and shot length",
            )
            add_range_length_options(p, "with --same-range")
            add_range_keyword_option(p, "with --same-range")
            p.add_argument(
                "--keyword-status",
                choices=("present", "missing"),
                help="only clips with or without saved clip or range keywords",
            )
            p.add_argument(
                "--saved-frame",
                choices=("present", "missing"),
                help="filter by whether a saved frame is in the local preview cache",
            )
            p.add_argument(
                "--references", action="store_true", help="include paths to available cached JPEGs"
            )
            p.add_argument(
                "--origins",
                action="store_true",
                help="show the first source of each current clip keyword",
            )
        if name == "review":
            from .priority import arguments

            arguments(p)
            p.add_argument(
                "--interactive",
                action="store_true",
                help="ask in the terminal for a choice for each clip, and save it at once",
            )
            p.add_argument("--resume", action="store_true", help="show undecided clips only")
    p = sub("history", "list revisions of one clip, or earlier clip versions with labels")
    p.add_argument(
        "id",
        nargs="?",
        help=HELP["one_clip_id"] + ". Without it, list clip versions that are not in the list any "
        "more but still have labels, a choice or a hold",
    )
    p.add_argument("--volume", help="only earlier clip versions or marks of this volume")
    p.add_argument(
        "--marks",
        action="store_true",
        help="list the saved marks of the segment review, also those that it does not show",
    )
    decide = sub("decide", "record a whole-clip choice without moving media")
    choices = decide.add_mutually_exclusive_group(required=True)
    for c in lib.CHOICES:
        choices.add_argument(
            "--" + c, action="store_const", dest="choice", const=c, help=CHOICE_HELP[c]
        )
    choices.add_argument(
        "--protect",
        action="store_const",
        dest="choice",
        const="protected",
        help="the same as --protected",
    )
    decide.add_argument(
        "--acknowledge-unique",
        action="store_true",
        help="with --reject: allow it for a clip without an exact copy that stays. Cleanup can "
        "then quarantine the only copy",
    )
    decide.add_argument(
        "--only-undecided",
        action="store_true",
        help="leave clips that already have a choice as they are",
    )
    decide.add_argument(
        "--reason",
        help="save why you chose this. Without it, a new choice clears the earlier reason",
    )
    decide.add_argument(
        "--remind",
        metavar="YYYY-MM-DD",
        help="set a reminder for find --due, or clear it with an empty text",
    )
    tag = sub("tag", "edit local labels, mark reusable ranges or undo a batch", intermixed=True)
    tag.add_argument(
        "action",
        choices=("add", "merge", "release", "undo", "accept-loss"),
        help="add labels or a range, merge a keyword into another one, release a hold of saved "
        "ranges, an earlier version or a mark, undo one saved change, or accept-loss of a missing "
        "label file",
    )
    tag.add_argument(
        "--tag",
        action="append",
        default=[],
        help="with add: a keyword without a comma, for the clip or, with --in and --out, for the "
        "new range. Repeatable",
    )
    tag.add_argument(
        "--rename",
        nargs=2,
        metavar=("OLD", "NEW"),
        help="with merge: replace the keyword OLD by NEW on the clips and in their ranges",
    )
    tag.add_argument(
        "--in",
        dest="start",
        type=float,
        help="with add: start of a new range in seconds. A saved range keeps cleanup away",
    )
    tag.add_argument("--out", dest="end", type=float, help="with add: end of the range in seconds")
    tag.add_argument("--name", default="", help="with add: name of the new range")
    tag.add_argument(
        "--earlier",
        action="store_true",
        help="with release: end all holds of one clip version that is not in the list",
    )
    tag.add_argument(
        "--rating", type=int, choices=range(6), help="with add: rating of the clip, 0 to 5"
    )
    for p in (decide, tag):
        other = ". undo needs a batch ID, release also takes a mark ID, and accept-loss a code"
        p.add_argument(
            "ids",
            nargs="*",
            metavar="CLIP",
            help=HELP["one_clip_id"] + ", or several" + (other if p is tag else ""),
        )
        p.add_argument(
            "--volume",
            help=f"{HELP['only_volume']}. Needed with --paths-from. Alone it selects no clips. "
            + HELP["search_volume"],
        )
        p.add_argument(
            "--paths-from",
            type=Path,
            help="change the clips in this UTF-8 text file with editor paths, one per line",
        )
        p.add_argument("--collection", help=HELP["search"])
        for f in lib.FIELDS:
            if f != "reason":
                about = f"save this text as {f.replace('_', ' ')}. An empty text clears it"
                if f == "notes" and p is tag:
                    about += ". With --in and --out, it belongs to the new range"
                p.add_argument("--" + f.replace("_", "-"), help=about)
        p.add_argument(
            "--favorite",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="mark as a favorite, which keeps cleanup away, or remove the mark",
        )
        p.add_argument(
            "--project-hold",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="set a hold for a project, which keeps cleanup away, or remove it",
        )
        p.add_argument(
            "--revision",
            type=int,
            help="change one clip only if its labels still have this revision from find",
        )
        mode = p.add_mutually_exclusive_group()
        later = ". release, undo and accept-loss are saved only with --apply"
        mode.add_argument(
            "--preview",
            action="store_true",
            help="show the change and do not save it. Without --preview and --apply, a change to "
            "one given clip is saved at once" + (later if p is tag else ""),
        )
        needed = "Needed for several clips, --collection and --paths-from"
        mode.add_argument(
            "--apply",
            action="store_true",
            help=f"save the change. {needed}"
            + (", and for release, undo and accept-loss" if p is tag else ""),
        )
    searches.add_command(commands, common)


def query(args, db):
    if args.limit < 0:
        raise ValueError("Limit must be nonnegative.")
    if args.replace and args.save_as is None:
        raise ValueError("Use --replace together with --save-as NAME.")
    if args.replace and args.redact:
        raise ValueError("Use --replace without --redact. The report names the earlier filters.")
    filters = {
        k: getattr(args, k)
        for k in FILTERS
        if getattr(args, k) is not None and getattr(args, k) is not False
    }
    if args.collection:
        filters = {**collection(db, args.collection), **filters}
    if getattr(args, "resume", False):
        filters["choice"] = "undecided"
    return filters


def by_paths(catalog, db, args):
    root = catalog.execute("SELECT path FROM roots WHERE name=?", (args.volume,)).fetchone()
    if not root:
        raise ValueError("Choose a known --volume for editor paths.")
    items = lib.records(catalog, db, {"volume": args.volume})
    if not args.paths_from.is_file() or args.paths_from.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Expected a small text file with one editor path per line.")
    names = [(i, lib.catalog.name_key(i["path"])) for i in items]
    selected = {}
    errors = []
    for raw in args.paths_from.read_text(encoding="utf-8-sig").splitlines():
        if not raw.strip():
            continue
        # Editors and drives can spell the same accent in different Unicode forms.
        path = Path(lib.catalog.name_key(raw))
        base = lib.catalog.name_key(root[0])
        if path.is_absolute() and path.is_relative_to(base):
            path = path.relative_to(base)
        matches = [
            i
            for i, name in names
            if name == str(path) or (len(path.parts) == 1 and Path(name).name == str(path))
        ]
        # A bare name used by several recordings stays ambiguous.
        if len(matches) > 1 and len({lib.catalog.name_key(i["path"]) for i in matches}) == 1:
            exact = [i for i in matches if raw in (i["path"], str(Path(root[0], i["path"])))]
            matches = exact if len(exact) == 1 else matches
        if len(matches) != 1:
            errors.append({"path": raw, "error": "ambiguous" if matches else "unmatched"})
        elif lib.damage(matches[0]):
            errors.append({"volume": args.volume, "path": raw, "error": lib.damage(matches[0])[0]})
        else:
            selected[matches[0]["id"]] = matches[0]
    return list(selected.values()), errors


def damaged_revisions(db, uid, rows):
    """Say which entries of one history are damaged, and if the labels of the clip are."""
    warnings = []
    found = [str(row["revision"]) for row in rows if row["data"] is None]
    if found:
        what = "entry is" if len(found) == 1 else "entries are"
        warnings.append(
            f"{len(found)} history {what} damaged and shown without labels: revision "
            f"{', '.join(found)}. {lib.RESTORE} to read them."
        )
    clip = db.execute("SELECT volume,path,data FROM library WHERE id=?", (uid,)).fetchone()
    if clip and lib.saved_row(clip) is None:
        damaged = [(clip["volume"], lib.saved_path(clip["path"]), lib.DAMAGED)]
        warnings += lib.describe_damaged(damaged, "This list shows the earlier ones.")
    return warnings


def accept_loss(home, args):
    others = (args.collection, args.paths_from, args.volume, args.tag, args.rename, args.earlier)
    others += (args.name, args.start is not None, args.end is not None, args.revision is not None)
    fields = (*(f for f in lib.FIELDS if f != "reason"), "rating", "favorite", "project_hold")
    if any(others) or any(getattr(args, f) is not None for f in fields):
        raise ValueError("Use tag accept-loss without other changes.")
    return label_file.accept(home, args.ids, args.apply)


def execute(catalog, home, args):
    place = work_dir(args)
    if getattr(args, "action", None) == "accept-loss":
        return accept_loss(home, args)
    with lib.connect(home) as db:
        if args.command == "collection":
            return searches.execute(db, args, place)
        if args.command in ("find", "review"):
            fragment = getattr(args, "keyword_counts_containing", None)
            if fragment is not None:
                fragment = lib.keyword_count_fragment(fragment)
            availability = getattr(args, "saved_frame", None)
            if availability and args.save_as is not None:
                raise ValueError("Saved-frame availability is a temporary filter.")
            keyword_status = getattr(args, "keyword_status", None)
            if keyword_status and args.save_as is not None:
                raise ValueError("Saved keyword status is a temporary filter.")
            filters = query(args, db)
            if keyword_status:
                filters["keyword_status"] = keyword_status
            range_lengths = lib.range_length_filters(vars(args))
            range_keyword_status = getattr(args, "range_keyword_status", None)
            same_range = getattr(args, "same_range", False)
            if range_lengths and not same_range:
                raise ValueError("Saved-shot length options require --same-range.")
            if range_keyword_status and not same_range:
                raise ValueError("--range-keyword-status requires --same-range.")
            if same_range:
                if args.save_as is not None:
                    raise ValueError("Same-range search is a temporary filter.")
                filters["same_range"] = True
                filters.update(range_lengths)
                if range_keyword_status:
                    filters["range_keyword_status"] = range_keyword_status
            if args.command == "review":
                from . import priority

                if priority.requested(args):
                    return priority.run(catalog, db, home, args, filters)
            damaged, silent = [], []
            result = lib.records(catalog, db, filters, damaged=damaged, silent=silent)
            if availability:
                from .references import filter_saved

                result = filter_saved(home, result, availability)
            report = {"files": len(result)}
            if not getattr(args, "redact", False) and (
                fragment is not None or getattr(args, "keyword_counts", False)
            ):
                report["keyword_counts"] = lib.keyword_counts(result, containing=fragment)
            if args.save_as is not None:
                report["collection"] = searches.save(db, args.save_as, filters, args.replace, place)
            page = result[: args.limit or None]
            for item in page:
                item.pop("stamp")
                if getattr(args, "origins", False):
                    item["keyword_origins"] = lib.keyword_origins(db, item)
                if getattr(args, "references", False):
                    from .references import filename, read

                    if read(home, item["id"]):
                        item["reference"] = str(home / "previews" / filename(item["id"]))
            report["items"] = page
            warnings = lib.describe_silent(silent, filters.get("include_offline"))
            warnings += lib.describe_damaged(damaged)
            return {**report, "warnings": warnings} if warnings else report
        if args.command == "history" and args.marks:
            if args.id:
                raise ValueError("Use --marks without a clip ID.")
            return marks.overview(catalog, home, db, args.volume, place)
        if args.command == "history" and not args.id:
            return versions.overview(catalog, db, args.volume)
        if args.command == "history":
            if args.volume:
                raise ValueError("Use --volume without a clip ID.")
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT revision,batch,origin,data,created FROM changes WHERE id=? ORDER BY revision DESC",
                    (args.id,),
                )
            ]
            for row in rows:
                row["data"] = lib.saved_labels(row["data"])
            report = {"files": len(rows), "history": rows}
            warnings = damaged_revisions(db, args.id, rows)
            return {**report, "warnings": warnings} if warnings else report
        action = getattr(args, "action", None)
        fields = {
            f: getattr(args, f)
            for f in (*lib.FIELDS, "choice", "remind", "rating", "favorite", "project_hold")
            if getattr(args, f, None) is not None
        }
        others = ()
        if action:
            others = (args.collection, args.paths_from, args.volume, args.tag, args.rename)
            others += (fields, args.start is not None, args.end is not None, args.name)
        if action and any(uid.startswith(marks.PREFIX) for uid in args.ids):
            undo = action == "undo" and args.revision is None
            if not (undo or action == "release") or len(args.ids) != 1 or any(others):
                raise ValueError(
                    "Use tag release MARK or tag undo BATCH with one ID and no other changes. "
                    f"{command('history', '--marks')} lists the marks."
                )
            if args.earlier:
                raise ValueError("Use tag release MARK without --earlier.")
            options = {"apply": args.apply, "place": place}
            if undo:
                return marks.undo(catalog, home, db, args.ids[0], **options)
            return marks.release(catalog, home, db, args.ids[0], revision=args.revision, **options)
        if getattr(args, "earlier", False):
            if action != "release" or len(args.ids) != 1 or any(others):
                raise ValueError(
                    "Use tag release CLIP --earlier with one clip ID and no other changes. "
                    f"{command('history')} lists the IDs."
                )
            options = {"revision": args.revision, "apply": args.apply}
            return holds.release(catalog, home, db, args.ids[0], **options)
        if action == "undo":
            if len(args.ids) != 1 or args.collection or args.paths_from:
                raise ValueError("Provide a single change batch ID.")
            return lib.undo(catalog, home, db, args.ids[0], args.apply, place=place)
        if sum(map(bool, (args.ids, args.paths_from, args.collection))) != 1:
            raise ValueError("Select clip IDs, a collection or an editor path list.")
        warnings = []
        if args.paths_from:
            items, errors = by_paths(catalog, db, args)
            if errors:
                return {"files": 0, "errors": errors, "applied": False}
        elif args.collection:
            filters = collection(db, args.collection, args.volume)
            # A change must not leave out a clip because its volume did not answer.
            others = "" if searches.has_volume(args, filters) else OTHERS
            step = lib.Step(unanswered=RECONNECT + UNCHANGED + others)
            items, warnings = lib.selection(catalog, db, filters, step=step)
        else:
            items, _ = lib.selection(catalog, db, {"volume": args.volume}, args.ids)
            if len(items) != len(args.ids):
                raise ValueError(
                    "Unknown, repeated, changed or offline clip. Search again."
                    + (
                        holds.hint(catalog, db, args.ids, place)
                        or lib.hidden_id(catalog, args.volume)
                    )
                )
        if args.revision is not None and (len(items) != 1 or args.revision != items[0]["revision"]):
            raise ValueError("Refresh the stale revision.")
        opts = {}
        if action:
            if bool(args.rename) != (action == "merge"):
                raise ValueError("Use tag merge with --rename OLD NEW.")
            if action != "add" and (
                args.tag or fields or args.start is not None or args.end is not None or args.name
            ):
                raise ValueError("Use tag add to set fields or create a range.")
            if action == "add" and not (fields or args.tag or args.start is not None):
                raise ValueError("Specify metadata, a tag or a range.")
            opts = {
                "tags": args.tag,
                "start": args.start,
                "end": args.end,
                "name": args.name,
                "rename": args.rename,
                "release": action == "release",
            }
        bulk = bool(args.collection or args.paths_from or len(items) > 1 or action == "release")
        apply = args.apply or (not args.preview and not bulk)
        notes = {"warnings": warnings} if warnings else {}
        if getattr(args, "only_undecided", False):
            skipped = Counter(i["data"]["choice"] for i in items)
            del skipped["undecided"]
            items = [i for i in items if i["data"]["choice"] == "undecided"]
            if skipped or not items:
                notes["skipped_choices"] = dict(skipped)
            if not items:
                return {**lib.outcome([], None), **notes}
        changes = [(i, lib.edit(i, fields, **opts)) for i in items]
        if action == "release":
            notes.update(holds.range_quarantine(catalog, home, changes))
        result = lib.save(
            catalog,
            home,
            db,
            changes,
            lib.DECISION if args.command == "decide" else "manual",
            apply=apply,
            acknowledge=getattr(args, "acknowledge_unique", False),
        )
        return {**result, **notes}


def counted(choices):
    return ", ".join(f"{count} {choice}" for choice, count in sorted(choices.items()))


def display_cleared(data):
    """Name the reasons that a change of the choice clears."""
    cleared = data.get("cleared_reasons", [])
    if cleared:
        verb = "cleared" if data["applied"] else "will be cleared"
        it, choice = ("it", "choice") if len(cleared) == 1 else ("them", "choices")
        reasons = count(len(cleared), "reason")
        print(f"{reasons} of the earlier {choice} {verb}. history keeps {it}:")
        for clip in cleared[: lib.LISTED]:
            print(" ", clip["id"], holds.brief(clip["path"]), holds.brief(clip["reason"]))
        if len(cleared) > lib.LISTED:
            print(f"  {len(cleared) - lib.LISTED} more. --json lists all of them.")


def display_replaced_reasons(data):
    if reasons := data.get("replaced_reasons"):
        verb = "replaced" if data["applied"] else "will be replaced"
        it = "it" if len(reasons) == 1 else "them"
        print(f"{count(len(reasons), 'earlier reason')} {verb}. history keeps {it}:")
        for clip in reasons[: lib.LISTED]:
            print(" ", clip["id"], holds.brief(clip["path"]), holds.brief(clip["reason"]))
        if len(reasons) > lib.LISTED:
            print(f"  {len(reasons) - lib.LISTED} more. --json lists all of them.")


def display_choices(data):
    """Say after the list which choices a change replaces, and how to undo it."""
    total, shown = sum(data["replaced_choices"].values()), data["replaced"]
    # A release names the holds that it ends.
    if total and "earlier_hold" not in data:
        verb = "replaced" if data["applied"] else "will be replaced"
        clips = "existing choice" if total == 1 else "existing choices"
        print(f"{total} {clips} {verb}: {counted(data['replaced_choices'])}")
        # Each clip has its earlier choice in the list above. Repeat it only after a long list.
        if data["files"] > 10:
            for clip in shown:
                name = holds.brief(clip["path"])
                print(" ", clip["id"], name, clip["from"], "→", clip["to"])
            if total > len(shown):
                print(f"  {total - len(shown)} more")
    display_cleared(data)
    display_replaced_reasons(data)
    skipped = data.get("skipped_choices")
    if skipped:
        print(f"Left as they are, because they have a choice: {counted(skipped)}")
    for line in holds.describe_release(data) if "earlier_hold" in data else ():
        print(line)
    entries = data.get("quarantine", ())
    if entries:
        verb = "blocked" if data["applied"] else "also block"
        print(f"These saved-range holds {verb} the purge from quarantine of:")
        for entry in entries[: lib.LISTED]:
            kind = "Archived edit" if entry["state"] == "restored" else "Entry"
            print(
                f"  {kind} {entry['id']} · {holds.brief(entry['path'])} of {holds.brief(entry['volume'])}"
            )
        if len(entries) > lib.LISTED:
            print(f"  {len(entries) - lib.LISTED} more. --json lists all of them.")
    if data.get("quarantine_checked") is False:
        print(
            "A damaged recovery journal hides whether other clips in quarantine need these holds."
        )
    if data.get("earlier_hold", {}).get("action") == "undo":
        return
    same = data["files"] - data["changed"]
    if same:
        verb = "stays as it is" if same == 1 else "stay as they are"
        print(f"{same} of {data['files']} {verb}, without a new revision")
    undo = command("tag", "undo", "BATCH_ID", *place(), "--apply")
    if data["applied"]:
        print("To undo:", undo.replace("BATCH_ID", data["batch"], 1))
    elif data["changed"]:
        print("After you save it, you can undo it:", undo)


def display(data, *, keyword_counts_filtered=False):
    if data.get("action") in ("list", "rename", "delete"):
        return searches.display(data)
    if "accepted_loss" in data:
        print(label_file.describe(data))
        return
    if "applied" in data:
        print(
            "Saved batch " + data["batch"]
            if data["applied"]
            else "Nothing to change"
            if data.get("changed") == 0
            else "Preview only · no changes saved"
        )
    print(count(data.get("files", 0), "match", "matches"))
    if "keyword_counts" in data:
        keywords = data["keyword_counts"]
        label = "matching saved keyword" if keyword_counts_filtered else "saved keyword"
        total = count(keywords["total"], label)
        shown = len(keywords["items"])
        print(total + (f" · Showing {shown}" if shown < keywords["total"] else ""))
        for entry in keywords["items"]:
            print(f"  {entry['keyword']!r} · {count(entry['clips'], 'clip')}")
    for i in data.get("earlier", []):
        now = f"now {i['current_id']}" if i["current_id"] else "not in the list"
        held = "holds this path" if i["held"] else ""
        print(i["id"], repr(i["volume"]), repr(i["path"]), i["changed_utc"], now, held)
        d = i["data"]
        print(" ", d["choice"], count(d["rating"], "star"), repr(d["keywords"]), repr(d["reason"]))
        for field in ("favorite", "project_hold", "range_hold", "remind", *lib.FIELDS):
            if d[field] and field != "reason":
                print(" ", field, "" if d[field] is True else repr(d[field]))
        for r in d["ranges"]:
            print(" ", r["start"], "–", r["end"], repr(r["name"]), repr(r["keywords"]))
        for hold in i["holds"]:
            print("  Hold:", holds.told(hold))
        if i["release_id"]:
            print("  To look at it and end it:", holds.release_command(i["release_id"]))
    for i in data.get("rejects_to_review", []):
        print(i["id"], repr(i["volume"]), repr(i["path"]), "had a Reject that did not move")
    for i in data.get("items", []):
        d = i["data"]
        status = {False: "offline", None: "did not answer"}.get(i.get("online", True), "")
        if i.get("complete") is False:
            status = "scan incomplete"
        if i.get("changed") is False:
            status = "unchanged"
        if lib.DAMAGED in i.get("protections", ()):
            status = "damaged labels"
        print(
            i["id"],
            repr(i["volume"]),
            repr(i["path"]),
            status,
            "revision",
            i["revision"],
            "seek",
            i.get("seek", 0),
            "s",
        )
        if "source" in i:
            print("  Labels from", repr(i["source"]["volume"]), repr(i["source"]["path"]))
        print(
            " ",
            d["choice"],
            count(d["rating"], "star"),
            repr(d["project"]),
            repr(d["keywords"]),
            repr(d["reason"]),
        )
        if i.get("earlier_choice", d["choice"]) != d["choice"]:
            print(" ", i["earlier_choice"], "→", d["choice"])
        for entry in i.get("keyword_origins", []):
            revision = entry["revision"]
            suffix = f" · revision {revision}" if revision is not None else ""
            print(f"  {entry['keyword']!r} · {entry['origin']}{suffix}")
        if i.get("reference"):
            print("  Cached JPEG", repr(i["reference"]))
        for r in d["ranges"]:
            print(" ", r["start"], "–", r["end"], repr(r["name"]), repr(r["keywords"]))
    for row in data.get("history", []):
        print(record(row))
    marks.display(data)
    if "replaced" in data:
        display_choices(data)
    if "collection" in data:
        searches.display_saved(data["collection"])


def reject_question(item, rejected):
    """Ask before a Reject. Say that the clip may be unique only if no exact copy is known."""
    row = item.get("priority") or {}
    survivor = row.get("survivor")
    if row.get("kind") != "exact" or not survivor or survivor["id"] in rejected:
        return "This may be unique. Type REJECT to record the choice > "
    return (
        f"The full byte comparison found an exact copy, {survivor['path']!r}. Check that you keep "
        "that one. Type REJECT to record the choice > "
    )


def interactive(args, parser, run):
    if (
        args.json
        or args.redact
        or args.include_offline
        or args.offline_only
        or not sys.stdin.isatty()
    ):
        raise ValueError("Interactive review requires an online terminal session.")
    result = run(args)
    if "collection" in result:
        searches.display_saved(result["collection"])
    # Name what was not checked before the first question.
    for error in result.get("errors", []):
        if "path" in error:
            text = safe(error["error"])
            print("Not checked", repr(error["path"]), text, file=sys.stderr)
        else:
            print("Checks incomplete.", safe(error["error"]), file=sys.stderr)
    for warning in result.get("warnings", []):
        print(safe(warning), file=sys.stderr)
    status = int(bool(result.get("errors") or result.get("warnings")))
    rejected = set()
    for i in result["items"]:
        if not i["online"] or not i["complete"] or lib.DAMAGED in i["protections"]:
            continue
        if "priority" in i:
            from .priority import display_row

            display_row(i["priority"])
        else:
            display({"files": 1, "items": [i]})
        while True:
            try:
                cmd = (
                    input("Keep [k], protect [p], later [l], reject [r], skip [Enter], quit [q] > ")
                    .strip()
                    .lower()
                )
            except EOFError:
                return status
            if cmd == "q":
                return status
            if not cmd:
                break
            if cmd not in ("k", "p", "l", "r"):
                continue
            flag = {"k": "--keep", "p": "--protect", "l": "--later", "r": "--reject"}[cmd]
            options = [
                "decide",
                i["id"],
                flag,
                "--work-dir",
                str(args.work_dir),
                "--revision",
                str(i["revision"]),
            ]
            if cmd == "r":
                if input(reject_question(i, rejected)) != "REJECT":
                    continue
                options.append("--acknowledge-unique")
            # Without an answer the reason stays if the choice does.
            if reason := input("Reason (optional) > "):
                options.extend(["--reason", reason])
            display_cleared(run(parser().parse_args(options)))
            if cmd == "r":
                rejected.add(i["id"])
            break
    return status
