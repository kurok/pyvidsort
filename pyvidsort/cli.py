"""Terminal presentation. All media inspection commands are read-only."""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing, nullcontext
from pathlib import Path

from . import (
    __version__,
    archive,
    batch,
    catalog,
    exchange,
    flush,
    library,
    library_cli,
    media,
    needs,
    organize,
    plans,
    suggestions,
    summaries,
    unused_frames,
    visual,
    wording,
)
from .commands import EXPLAINED, HIDDEN, default_home, explaining, naming, placeholder, work_dir
from .duplicates import REASONS, check_copies, duplicates
from .edit_windows import SOFTWARE, VIDEOTOOLBOX
from .holds import brief
from .options import HELP, place
from .options import check as check_options
from .resources import BYTES_REACHED, TIME_REACHED, Budget, BudgetReached, catalog_job, media_job
from .scan import check_new_name, describe_unlisted, describe_unmatched, scan
from .visual import similar

# These accept relative paths with --clip. Library commands accept clip IDs.
PATH_COMMANDS = (
    "analyze",
    "compare",
    "duplicates",
    "plan",
    "quality",
    "rank",
    "redundancy",
    "web",
)


def number(value):
    n = int(value)
    if n < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return n


class WorkDir(argparse.Action):
    """Remember that the person gave the folder, so that a printed command can name it too."""

    def __call__(self, parser, namespace, values, option_string=None):
        namespace.work_dir = values
        namespace.work_dir_given = True


class Parser(argparse.ArgumentParser):
    """Validate paths and allow opted-in commands to intermix options and arguments."""

    def __init__(self, *args, intermixed=False, **settings):
        super().__init__(*args, **settings)
        self.intermixed = intermixed
        self.register("type", Path, place)

    def parse_known_args(self, args=None, namespace=None):
        if not self.intermixed:
            return super().parse_known_args(args, namespace)
        # Older argparse versions call parse_known_args again during intermixed parsing.
        self.intermixed = False
        try:
            return self.parse_known_intermixed_args(args, namespace)
        finally:
            self.intermixed = True

    def error(self, message):
        # A pattern of the shell can put the names of files here.
        super().error(wording.safe(message))


def limits(common, seconds="no limit", size="no limit"):
    """Return the options that limit a media job. A command with other defaults names them."""
    controls = argparse.ArgumentParser(add_help=False, parents=[common])
    controls.add_argument("--max-bytes", type=number, help=HELP["max_bytes"].format(size))
    controls.add_argument("--max-seconds", type=number, help=HELP["max_seconds"].format(seconds))
    controls.add_argument(
        "--min-free-mib",
        type=number,
        default=0,
        help="stop if the disk with the work directory has less free space than this, in MiB, "
        "default 0",
    )
    controls.add_argument(
        "--duty",
        type=int,
        choices=range(1, 101),
        metavar="1-100",
        default=100,
        help=HELP["duty"],
    )
    controls.add_argument(
        "--cache-mib",
        type=number,
        default=128,
        help="space for saved pictures in MiB, default 128. Temporary samples above it are "
        "deleted. Saved reference frames are kept",
    )
    return controls


def parser():
    cli = Parser(prog="pyvidsort", description=__doc__)
    cli.add_argument("--version", action="version", version=f"pyvidsort {__version__}")
    commands = cli.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--work-dir",
        action=WorkDir,
        type=Path,
        default=default_home(),
        help="private folder for the catalog, your labels and saved pictures, default "
        "PYVIDSORT_HOME or ~/.pyvidsort",
    )
    common.set_defaults(work_dir_given=False)
    output = common.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="machine-readable local report")
    output.add_argument(
        "--redact", action="store_true", help="aggregate JSON only, no paths or metadata"
    )
    library_cli.add_commands(commands, common)
    exchange.add_commands(commands, common)
    batch.add_command(commands, common)
    archive.add_command(commands, common)
    controls = limits(common)
    commands.add_parser("doctor", parents=[common], help="check local capabilities")
    inv = commands.add_parser("scan", parents=[controls], help="index a folder without changing it")
    inv.add_argument("root", type=Path, help="folder to scan, not a symlink")
    inv.add_argument(
        "--recursive",
        "-r",
        action=argparse.BooleanOptionalAction,
        help="include subfolders. Without it, the scan lists only the top folder, and stops if "
        "listed clips in subfolders would leave the list. --no-recursive lets them leave the list",
    )
    inv.add_argument("--volume", help="name for later commands, default the folder name")
    inv.add_argument(
        "--confirm-root",
        action="store_true",
        help="accept that a known volume name now has another folder or drive. This clears its "
        "saved details and measurements, and listed clips that are not in the new folder leave the "
        "list. For a drive with other clips, use a new --volume name instead",
    )
    inv.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="leave out files and folders whose path in the scanned folder matches this pattern. "
        "Listed clips there leave the list. Repeatable",
    )
    inv.add_argument(
        "--include-edits",
        action="store_true",
        help="include known pyvidsort trim outputs as protected recordings. By default they are "
        "left out",
    )
    inv.add_argument(
        "--profile",
        choices=["inventory", "light", "deep"],
        default="inventory",
        help="how much to read. inventory, the default, opens no video. light reads details such "
        "as the duration with ffprobe. deep lets ffprobe read more of each file",
    )
    inv.add_argument(
        "--threads",
        type=int,
        choices=range(1, 9),
        default=1,
        help="threads to request from ffprobe, 1 to 8, default 1",
    )
    inv.add_argument(
        "--jobs", type=int, choices=[1], default=1, help="workers. Only 1, the default, is possible"
    )
    inv.add_argument(
        "--force",
        action="store_true",
        help="clear the saved details, measurements and batch results of this volume first",
    )
    inv.add_argument(
        "--details", action="store_true", help="add a record for each file to the report"
    )
    sample = commands.add_parser(
        "analyze",
        parents=[controls],
        allow_abbrev=False,
        help="sample checked timestamps for visual comparison and review",
    )
    sample.add_argument("--volume", required=True, help=HELP["volume"])
    sample.add_argument(
        "--profile",
        choices=["light"],
        default="light",
        help="kind of analysis. Only light, the default, is possible",
    )
    sample.add_argument("--samples", type=int, choices=[3, 4, 5], default=3, help=HELP["samples"])
    sample.add_argument("--clip", action="append", default=[], help=HELP["clip"])
    sample.add_argument("--originals", action="store_true", help=HELP["originals"])
    sample.add_argument("--force", action="store_true", help=HELP["force"])
    sample.add_argument(
        "--cache-samples",
        action="store_true",
        help="save small color frames in the private preview cache for optional local tagging, "
        "within --cache-mib",
    )
    dup = commands.add_parser(
        "duplicates", parents=[controls], help="verify exact copies or flag visually similar clips"
    )
    dup.add_argument("--volume", required=True, help=HELP["volume"])
    match = dup.add_mutually_exclusive_group()
    match.add_argument(
        "--similar", action="store_true", help="compare pictures, not bytes. Needs a light scan"
    )
    dup.add_argument(
        "--originals", action="store_true", help=HELP["originals"] + ". Requires --similar"
    )
    dup.add_argument(
        "--samples",
        type=int,
        choices=[3, 4, 5],
        help=HELP["samples"] + ". Requires --similar",
    )
    dup.add_argument("--force", action="store_true", help=HELP["force"] + ". Requires --similar")
    dup.add_argument(
        "--aligned",
        action="store_true",
        help="decode to matching positions for --similar (higher CPU)",
    )
    dup.add_argument(
        "--check-edits",
        action="store_true",
        help="check visual candidates for short edits and unique endings (requires --similar)",
    )
    dup.add_argument(
        "--adaptive",
        action="store_true",
        help="screen visual candidates throughout each clip and refine possible edits (requires --similar)",
    )
    dup.add_argument(
        "--clip",
        action="append",
        default=[],
        help=HELP["clip"] + ". Requires --similar and at least two clips",
    )
    match.add_argument("--exact", action="store_true", help="compare all bytes (default)")
    dup.add_argument(
        "--keeper-volume",
        action="append",
        default=[],
        metavar="NAME",
        help="also compare with this other volume and suggest keeping the copy there. Repeatable, "
        "in order of preference. Not with --similar",
    )
    dup.add_argument(
        "--prefer",
        action="append",
        default=[],
        metavar="GLOB",
        help=HELP["prefer"] + ". Not with --similar",
    )
    dup.add_argument(
        "--backup",
        action="append",
        default=[],
        metavar="GLOB",
        help=HELP["backup"] + ". Not with --similar",
    )
    dup.add_argument(
        "--skip-excluded",
        action="store_true",
        help="do not read excluded clips to find identical copies of them. Not with --similar",
    )
    pair = commands.add_parser(
        "compare",
        parents=[limits(common, "90", "128 GiB")],
        allow_abbrev=False,
        help="inspect two catalog paths for approximate overlap and unchecked passages",
    )
    pair.add_argument(
        "clip", nargs=2, metavar="CLIP", help="path of a clip in the scanned folder, two of them"
    )
    pair.add_argument("--volume", required=True, help=HELP["volume"])
    pair.add_argument(
        "--overlap",
        action="store_true",
        required=True,
        help="find the passages that both clips share. Always needed, because it is the only check",
    )
    pair.add_argument(
        "--audio",
        action="store_true",
        help="compare two seconds of original sound in the first match",
    )
    pair.add_argument(
        "--audition",
        action="store_true",
        help="compare the same sound as --audio, and play it from both clips with ffplay",
    )
    pair.add_argument("--originals", action="store_true", help=HELP["originals"])
    pair.add_argument("--force", action="store_true", help=HELP["force"])
    reference = commands.add_parser(
        "reference",
        parents=[controls],
        allow_abbrev=False,
        help="save a private offline reference JPEG under the shared cache cap",
    )
    reference.add_argument("id", metavar="CLIP", help=HELP["one_clip_id"])
    reference.add_argument(
        "--at",
        type=float,
        help="seconds from the start of the clip, default the start of its earliest saved range, "
        "or 0",
    )
    detail = commands.add_parser(
        "inspect",
        parents=[controls],
        allow_abbrev=False,
        help="explain sampled concerns on one clip from find",
    )
    detail.add_argument("id", metavar="CLIP", help=HELP["one_clip_id"])
    detail.add_argument(
        "--evidence",
        action="store_true",
        required=True,
        help="show the technical flags with their measurements. Always needed",
    )
    detail.add_argument(
        "--audio",
        action="store_true",
        help="also check up to half a second of original sound at each sampled moment",
    )
    detail.add_argument("--originals", action="store_true", help=HELP["originals"])
    response = detail.add_mutually_exclusive_group()
    response.add_argument(
        "--dismiss",
        metavar="FLAG",
        help="hide the flag with this ID in the storage review. The measurement stays",
    )
    response.add_argument(
        "--restore", metavar="FLAG", help="show the dismissed flag with this ID again"
    )
    quality = commands.add_parser(
        "quality", parents=[controls], help="score sampled technical quality for review"
    )
    redundancy = commands.add_parser(
        "redundancy", parents=[controls], help="review repeated sequences and low-change shots"
    )
    redundancy.add_argument(
        "--audio",
        action="store_true",
        help="check original sound in low-change intervals and estimate only sustained near-silence",
    )
    mode = quality.add_mutually_exclusive_group()
    mode.add_argument(
        "--segments",
        action="store_true",
        help="review successive four-second bins across each recording",
    )
    mode.add_argument(
        "--samples",
        type=int,
        choices=range(1, 6),
        default=3,
        help="maximum short windows per clip, 1 to 5, default 3",
    )
    rank = commands.add_parser(
        "rank",
        parents=[controls],
        help="rank segments for cleanup review using visual and audio evidence",
    )
    rank.add_argument(
        "--limit",
        type=number,
        default=10,
        help="terminal rows, default 10, 0 for all (JSON always includes the full queue)",
    )
    purge = commands.add_parser(
        "purge",
        parents=[common],
        help="verify quarantined entries and separately confirm permanent removal",
        allow_abbrev=False,
    )
    purge.add_argument("--volume", required=True, help=HELP["volume"])
    purge.add_argument(
        "ids",
        metavar="RUN_ID",
        nargs="*",
        help="operation ID, up to 32. Without one, list the quarantine history with the IDs",
    )
    purge.add_argument(
        "--goal-bytes",
        type=number,
        default=0,
        help="space that you want to free, in bytes, default 0. The report after --apply says how "
        "much is missing",
    )
    purge.add_argument(
        "--close-missing",
        action="store_true",
        help="check one interrupted purge whose file is gone, and with --apply record its end, "
        "without removing anything",
    )
    purge.add_argument(
        "--retire",
        action="store_true",
        help="check one damaged journal entry whose quarantine folder is empty, and with --apply "
        "end it, without removing anything",
    )
    purge.add_argument(
        "--at-root",
        type=Path,
        help="with --retire: the same drive at a new mount path or with a new device number",
    )
    mode = purge.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="verify survivors only (default)")
    mode.add_argument(
        "--apply",
        action="store_true",
        help="delete the quarantined files of the given operations for good after you type a "
        "confirmation. Needs their IDs. There is no undo",
    )
    plan = commands.add_parser(
        "plan", parents=[controls], help="preview saved cleanup marks without applying them"
    )
    plans.commands(plan, commands, common)
    suggestions.add_commands(commands, common)
    web = commands.add_parser(
        "web",
        parents=[limits(common, "no limit, but 120 for a list for a storage goal")],
        allow_abbrev=False,
        help="local browser review with saved segment marks",
    )
    web.add_argument(
        "--port", type=number, default=0, help="loopback port, default 0 selects a free port"
    )
    web.add_argument(
        "--workspace",
        action="store_true",
        help="open a drive dashboard with library, storage review, segments and cleanup",
    )
    web.add_argument(
        "--scan-folder",
        type=Path,
        help="with --workspace: allow recursive scans of this fixed folder",
    )
    web.add_argument(
        "--archive-dest",
        type=Path,
        help="allow reviewed Keep copies to this directory in library or workspace mode",
    )
    access = web.add_mutually_exclusive_group()
    access.add_argument(
        "--library",
        action="store_true",
        help="search metadata across volumes and tag clips on the named drive",
    )
    access.add_argument(
        "--allow-cleanup",
        action="store_true",
        help="let the page cut clips and move files to quarantine after you confirm, with Undo",
    )
    access.add_argument(
        "--restore-only",
        action="store_true",
        help="let the page move quarantined originals back, without ranking or new edits",
    )
    access.add_argument(
        "--allow-purge",
        action="store_true",
        help="separate session to verify quarantined files and delete them for good after you "
        "confirm",
    )
    only = {web: ". Only for the ranked review", plan: ". Not with --out or show"}
    names = {
        web: ". With --workspace and --scan-folder it can be a new name",
        plan: ". Needed, but not allowed with show",
    }
    clips = {web: only[web] + ", and not with --allow-cleanup", plan: ". Not with show"}
    for command in (quality, redundancy, rank, web, plan):
        command.add_argument(
            "--volume",
            required=command is not plan,
            help=HELP["volume"] + names.get(command, ""),
        )
        command.add_argument(
            "--originals", action="store_true", help=HELP["originals"] + only.get(command, "")
        )
        command.add_argument(
            "--clip",
            action="append",
            default=[],
            help=HELP["clip"] + clips.get(command, ""),
        )
        command.add_argument(
            "--force", action="store_true", help=HELP["force"] + only.get(command, "")
        )
    stats = commands.add_parser(
        "catalog",
        parents=[common],
        help="catalog size and drive status, and the end of a volume whose drive is gone",
    )
    stats.add_argument(
        "operation",
        choices=["stats", "retire"],
        help="stats shows the volumes and sizes, retire takes a volume out of the catalog",
    )
    stats.add_argument("--volume", help="with retire, the volume to take out of the catalog")
    step = stats.add_mutually_exclusive_group()
    step.add_argument(
        "--preview",
        action="store_true",
        help="with retire, show what changes and what blocks it. This is the default",
    )
    step.add_argument(
        "--apply",
        action="store_true",
        help="with retire, show the preview, then ask for a phrase in the terminal. Labels, holds "
        "and media files stay",
    )
    cache = commands.add_parser(
        "cache", parents=[common], help="delete saved pictures above a limit"
    )
    cache.add_argument("operation", choices=["prune"], help="prune deletes saved pictures")
    which = cache.add_mutually_exclusive_group()
    which.add_argument(
        "--max-mib",
        type=number,
        default=128,
        help="space to keep in MiB, default 128. Temporary samples go first, then the "
        "reference frames that you viewed least recently. 0 deletes all",
    )
    which.add_argument(
        "--unused-frames",
        action="store_true",
        help="show only the saved reference frames that no clip in the list uses, and delete "
        "them with --apply",
    )
    cache.add_argument(
        "--same-recording",
        action="store_true",
        help="with --unused-frames, only frames without a warning. The listed file has the same "
        "file number, size and modification time, or a scan moved the labels to it",
    )
    mode = cache.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview", action="store_true", help="with --unused-frames, delete nothing (default)"
    )
    mode.add_argument(
        "--apply", action="store_true", help="with --unused-frames, delete the frames you saw"
    )
    cache.add_argument("--approved-revision", help="the revision from the preview, for --apply")
    copy = commands.add_parser("organize", help="preview or copy videos into folders")
    copy.add_argument(
        "source", type=Path, help="folder with the videos. Its subfolders are left out"
    )
    copy.add_argument("destination", type=Path, help="folder for the copies")
    copy.add_argument(
        "--by",
        choices=["date", "format"],
        default="date",
        help="how to sort into folders, default date. date uses the modification date of the file, "
        "and format its type",
    )
    copy.add_argument("--apply", action="store_true", help="copy files instead of previewing")
    return cli


def needs_media(args):
    # Interactive sessions take the slot for each operation, never while idle.
    if args.command == "web":
        return not (args.workspace or args.library or args.restore_only or args.allow_purge)
    if args.command == "review":
        from .priority import requested

        return requested(args)
    if args.command == "tags":
        return args.operation != "export" or args.portable
    return args.command in (
        "scan",
        "duplicates",
        "analyze",
        "quality",
        "compare",
        "rank",
        "redundancy",
        "inspect",
        "reference",
        "suggest-tags",
        "archive",
        "plan",
        "quarantine",
        "restore",
        "decide",
    )


def run(args):
    check_options(args)
    try:
        home = args.work_dir.expanduser().resolve()
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    if args.command == "plan" and not (args.operation or args.volume):
        raise ValueError("Use --volume NAME or plan show FILE.")
    if args.command == "batch":
        return batch.execute(args, home, parser, run)
    if args.command == "web" and (args.json or args.redact or args.port > 65535):
        raise ValueError("Use web with a valid port and without report flags. Use rank for JSON.")
    if args.command == "web" and args.scan_folder and not args.workspace:
        raise ValueError("Use --scan-folder with --workspace.")
    if (
        args.command == "web"
        and args.workspace
        and (args.library or args.restore_only or args.allow_purge or args.clip)
    ):
        raise ValueError("Use --workspace on a full volume, separately from other session modes.")
    if args.command == "web" and args.archive_dest and not (args.library or args.workspace):
        raise ValueError("Use --archive-dest with --library or --workspace.")
    if args.command == "web" and args.library and args.clip:
        raise ValueError("Library sessions use a named volume, without --clip.")
    if args.command == "web" and args.allow_cleanup and args.clip:
        raise ValueError("Use the full volume to check Keep marks before applying cleanup.")
    if args.command == "duplicates":
        if args.similar and (args.prefer or args.backup or args.keeper_volume):
            raise ValueError("--prefer, --backup and --keeper-volume apply only to exact copies")
        if args.similar and args.skip_excluded:
            raise ValueError("--skip-excluded applies only to exact copies")
        if args.adaptive and not args.similar:
            raise ValueError("--adaptive requires --similar")
        if args.check_edits and not args.similar:
            raise ValueError("--check-edits requires --similar")
        if not args.similar and (
            args.originals or args.samples or args.force or args.clip or args.aligned
        ):
            raise ValueError(
                "--originals, --samples, --clip, --aligned and --force require --similar"
            )
        if args.clip and len(set(args.clip)) < 2:
            raise ValueError("Compare at least two distinct --clip paths.")
    if args.command == "scan" or (args.command == "web" and args.scan_folder):
        folder = args.root if args.command == "scan" else args.scan_folder.expanduser()
        if folder.is_symlink():
            raise ValueError("Choose a real folder, not a symlink")
        root = folder.resolve(strict=True)
        if catalog.inside(home, root) or catalog.inside(root, home):
            raise ValueError("Choose separate, non-overlapping work and source folders")
    if args.command == "doctor":
        return media.doctor(home)
    if args.command == "catalog":
        if args.operation == "retire" and args.volume is None:
            raise ValueError("Name the volume to retire with --volume.")
        if args.operation == "stats" and (args.volume is not None or args.preview or args.apply):
            raise ValueError("Use --volume, --preview and --apply only with catalog retire.")
    if not (home / "catalog.sqlite").exists():
        # No volume is known yet, so a name of spaces is refused before the folder is created.
        check_options(args, lambda name: False)
        if args.command == "scan":
            check_new_name(args.volume or root.name or "/")
    wording.work_folder(home)
    with media_job(enabled=needs_media(args)), catalog_job(home, wait=1):
        for name in ("review.sqlite", "cleanup.sqlite"):
            flush.settle(home / name)
        if args.command == "cache" and args.unused_frames:
            with closing(catalog.connect(home)) as db:
                return unused_frames.prune(db, home, args)
        if args.command == "cache":
            if args.preview or args.apply or args.approved_revision or args.same_recording:
                raise ValueError(
                    "Use --preview, --apply, --approved-revision and --same-recording only with "
                    "--unused-frames."
                )
            return catalog.cache(home, args.max_mib << 20, frames=True)
        with closing(catalog.connect(home)) as db:
            known = "SELECT 1 FROM roots WHERE name=?"
            check_options(args, lambda name: db.execute(known, (name,)).fetchone())
            if getattr(args, "bound_session", None) is not None:
                args.bound_session.check_volume()
            if args.command in PATH_COMMANDS and getattr(args, "clip", None):
                args.clip = catalog.resolve_paths(db, args.volume, args.clip)
                if args.command == "duplicates" and len(set(args.clip)) < 2:
                    raise ValueError("Compare at least two distinct --clip paths.")
            if args.command == "web" and args.workspace:
                from .workspace import Workspace

                return Workspace(db, home, args)
            if (
                args.command in ("quarantine", "restore")
                or args.command == "plan"
                and (args.out or args.operation or args.goal != "0" or args.with_lrf)
            ):
                return plans.execute(db, home, args)
            if args.command in suggestions.COMMANDS:
                return suggestions.execute(db, home, args)
            if args.command == "archive":
                return archive.execute(db, home, args)
            if args.command in exchange.COMMANDS:
                return exchange.execute(db, home, args)
            if args.command in library_cli.COMMANDS:
                return library_cli.execute(db, home, args)
            if args.command == "purge" or (
                args.command == "web" and (args.restore_only or args.allow_purge or args.library)
            ):
                from .review import Session

                if args.command == "purge" and args.at_root is not None:
                    # The command connects it to that folder.
                    Session = plans.RemountedRecovery
                session = Session.recovery(
                    db, home, args.volume, marks=args.command == "purge" or not args.restore_only
                )
                if args.command == "web" and args.library:
                    from .workspace import configure_library

                    configure_library(session, args)
                if args.command == "web" and args.archive_dest:
                    session.archive_dest = archive.destination(db, home, args.archive_dest)
                return session
            if args.command == "catalog" and args.operation == "retire":
                return {}  # The preview and the question are in retire_volume.
            if args.command == "catalog":
                return {**catalog.stats(db, home), **unused_frames.count(db, home)}
            byte_limit, time_limit = args.max_bytes, args.max_seconds
            if args.command == "compare":
                if byte_limit is None:
                    byte_limit = 128 << 30
                if time_limit is None:
                    time_limit = 90
            budget = Budget(home, byte_limit, time_limit, args.min_free_mib << 20, args.duty)

            def progress(message):
                print(message, file=sys.stderr)

            if args.command == "reference":
                from . import references

                result = references.command(db, home, args, budget)
                result["metrics"] = budget.metrics()
                return result
            retain = args.command == "analyze" and args.cache_samples
            if retain and args.cache_mib == 0:
                raise ValueError("--cache-samples requires a positive --cache-mib limit.")
            if not retain:
                cache = catalog.cache(home, args.cache_mib << 20)
                if cache["cache_bytes"] > args.cache_mib << 20:
                    progress(
                        f"Saved reference frames use {cache['saved_frame_bytes']:,} bytes, more "
                        "than the limit for saved pictures. They are kept, and the job continues."
                    )
            if args.command == "inspect":
                from . import evidence

                with library.connect(home) as review:
                    data = evidence.inspect(
                        db,
                        review,
                        args.id,
                        budget,
                        audio=args.audio,
                        originals=args.originals,
                        dismiss=args.dismiss,
                        restore=args.restore,
                    )
            elif args.command == "scan":
                data = scan(
                    db,
                    root,
                    args.volume or root.name or "/",
                    budget,
                    recursive=args.recursive,
                    exclusions=args.exclude,
                    include_edits=args.include_edits,
                    profile=args.profile,
                    threads=args.threads,
                    force=args.force,
                    confirm=args.confirm_root,
                    expected_root=getattr(args, "expected_root", None),
                    details=args.details,
                    progress=progress,
                )
            elif args.command in ("quality", "redundancy", "rank", "web", "plan", "compare"):
                try:
                    if args.command == "compare":
                        from .overlap import compare as analyze

                        if args.audio or args.audition:
                            from . import audio  # noqa: F401 - fail before visual analysis
                        options = {"audio": args.audio, "audition": args.audition}
                    elif args.command == "quality":
                        from .quality import quality as analyze

                        options = {"samples": args.samples, "timeline": args.segments}
                    elif args.command in ("rank", "web", "plan"):
                        from .ranking import analyze

                        options = {}
                    else:
                        from .redundancy import analyze

                        options = {}
                        if args.audio:
                            from .audio import review as review_audio
                except ModuleNotFoundError as exc:
                    if exc.name == "silero_vad_lite" or (
                        exc.name == "numpy"
                        and (
                            args.command in ("rank", "web", "plan") or getattr(args, "audio", False)
                        )
                    ):
                        raise needs.Missing(needs.extra("audio")) from exc
                    if exc.name != "numpy":
                        raise
                    raise needs.Missing(needs.extra("quality")) from exc
                data = analyze(
                    db,
                    args.volume,
                    budget,
                    **options,
                    originals=args.originals,
                    force=args.force,
                    clips=args.clip,
                    progress=progress,
                )
                if args.command in ("web", "plan"):
                    from .cleanup import Cleanup
                    from .review import Session

                    session = Session(db, home, data)
                    session.place = work_dir(args)
                    session.redact = args.redact
                    if args.command == "web":
                        return session
                    preview = Cleanup(session).preview_locked(budget=budget)
                    preview["recordings"] = preview.pop("files")
                    preview["files"] = len(preview["recordings"])
                    preview.update(
                        {
                            key: data[key]
                            for key in (
                                "analyzed",
                                "reused",
                                "ranked",
                                "errors",
                                "warnings",
                                "complete",
                                "skipped",
                                "excluded",
                            )
                        }
                    )
                    if preview["blocked"]:
                        preview["warnings"] = [
                            *preview["warnings"],
                            "Some recordings were blocked. Review the plan.",
                        ]
                    preview["metrics"] = budget.metrics()
                    return preview
                if args.command == "redundancy" and args.audio:
                    review_audio(db, args.volume, data, budget, force=args.force)
            elif args.command == "analyze" or args.similar:
                from . import previews

                adaptive = args.command == "duplicates" and args.adaptive
                check_edits = args.command == "duplicates" and (args.check_edits or adaptive)
                edit_options = {"check_edits": True} if check_edits else {}
                if adaptive:
                    edit_options["adaptive"] = True
                context = previews.samples(home, args.cache_mib << 20) if retain else nullcontext()
                with context as store:
                    data = similar(
                        db,
                        args.volume,
                        budget,
                        samples=args.samples or 3,
                        sample_cache=store,
                        aligned=args.command == "duplicates" and (args.aligned or check_edits),
                        compare=args.command == "duplicates",
                        clips=getattr(args, "clip", ()),
                        originals=args.originals,
                        force=args.force,
                        progress=progress,
                        **edit_options,
                    )
                    if store is not None:
                        cache = store.report()
            else:
                data = duplicates(
                    db,
                    args.volume,
                    budget,
                    prefer=args.prefer,
                    backups=args.backup,
                    keeper_volumes=args.keeper_volume,
                    include_ids=args.json,
                    progress=progress,
                )
                check_copies(
                    db,
                    budget,
                    data,
                    excluded=not args.skip_excluded,
                    prefer=args.prefer,
                    progress=progress,
                )
            data.update(cache, metrics=budget.metrics())
            return data


def display_shortage(reasons):
    """Name the clips with too few usable pictures and say why."""
    for path, info in list(reasons.items())[: visual.NAMED]:
        causes = ", ".join(info["causes"])
        print(f"  {brief(path)} · {info['usable']} usable, {info['needed']} needed · {causes}")
    if len(reasons) > visual.NAMED:
        print(f"  {len(reasons) - visual.NAMED} more. --json lists all of them.")


def display_insufficient(args, reasons):
    """Suggest exact positions only for clips that can gain pictures from them."""
    few = {path: info for path, info in reasons.items() if info["aligned_can_help"]}
    rest = {path: info for path, info in reasons.items() if path not in few}
    if few:
        print("Not compared, because these clips have few complete pictures (keyframes):")
        display_shortage(few)
        print("  --aligned also uses the pictures between them. It needs more processor time.")
        words = ["--similar", "--aligned"]
        words += [f"--samples={args.samples}"] if args.samples else []
        words += ["--originals"] if args.originals else []
        if again := visual.command("duplicates", args.volume, *words, clips=args.clip):
            print("  " + again)
    if rest:
        print("Not compared, because these clips have too few different pictures:")
        display_shortage(rest)
        print("  Another option seldom finds more. Compare these clips yourself.")


def display_exact(args, data):
    """Print the groups."""
    peers = args.keeper_volume
    copies, others = data.get("excluded_copies", []), data.get("keeper_excluded", {})
    grouped = {entry["group_id"]: entry for entry in copies if "group_id" in entry}

    def within(volume):
        return f"[{wording.safe(volume)}] " if peers else ""

    def name(item):
        return within(item.get("volume")) + brief(item["path"])

    def why(item):
        return "excluded: " + ", ".join(map(wording.safe, item["reasons"]))

    def show(entry, group):
        def rank(item):
            return peers.index(item["volume"]) if item.get("volume") in peers else len(peers)

        # A copy on the volume that the person chose is the one to keep.
        files = [*entry["excluded"], *entry["identical"]]
        first = min(files, key=rank)
        notes = ["preferred volume"] if rank(first) < len(peers) else []
        notes += [why(first)] if "reasons" in first else []
        print(f"Keep {name(first)} ({', '.join(notes)})")
        for item in files:
            if item is first:
                continue
            same = item.get("same_file_as")
            label = f"Same file as {brief(same)}" if same else "Identical"
            kept = group and "reasons" not in item and group["keeper"] == item["path"]
            note = why(item) if "reasons" in item else f"kept, {group['reason']}" if kept else ""
            print(f"  {label}: {name(item)}" + (f" ({note})" if note else ""))
        counted = len(group["copies"]) if group else "none"
        print(f"  Potential bytes count {counted} of these files.")

    def show_reasons(exclusions):
        for reason, count in exclusions.items():
            print(f"  {count} excluded: {reason if reason in REASONS else brief(reason)}")

    for group in data["groups"]:
        entry = grouped.get(group["group_id"])
        if entry and group.get("keeper_volume") not in peers:
            show(entry, group)
            continue
        keeper = within(group.get("keeper_volume")) + wording.safe(group["keeper"])
        print(f"Keep {keeper} ({group['reason']})")
        for other in group.get("retained", ()):
            print(f"  Also retained {within(other['volume'])}{wording.safe(other['path'])}")
        for path in group["copies"]:
            print(f"  Identical: {within(args.volume)}{wording.safe(path)}")
        for item in entry["excluded"] if entry else ():
            print(f"  Also identical, not counted: {name(item)} ({why(item)})")
    for entry in copies:
        if "group_id" not in entry:
            show(entry, None)
    if peers:
        print(
            f"Read-only estimate for {within(args.volume)}only. "
            "External keepers cannot authorize cleanup."
        )
        for peer, excluded in others.items():
            print(f"{within(peer)}{len(excluded)} excluded")
            show_reasons(data["keeper_exclusions"][peer])
    print(
        f"{wording.count(len(data['groups']), 'verified group')}, {len(data['excluded'])} excluded, "
        f"{data['logical_potential_bytes']:,} potential bytes"
    )
    show_reasons(data["exclusions"])
    damaged = [
        (volume, path, kind)
        for volume, excluded in {args.volume: data["excluded"], **others}.items()
        for path, reasons in excluded.items()
        for kind in (catalog.DAMAGED, library.DAMAGED)
        if kind in reasons
    ]
    for line in library.describe_damaged(damaged, library.NO_COPY):
        print(line)
    print(data["allocation"])
    if data["excluded"]:
        print("Excluded clips never count as potential bytes, also if they have copies.")
    if peers:
        display_keeper_check(args, data["keeper_check"])
    elif data["excluded"]:
        display_excluded(args, data)
    if "possible active recording" in data["exclusions"]:
        print("To compare active recordings, finish recording or copying and scan again.")
    if "retained backup" in data["exclusions"]:
        print("To compare the clips of --backup too, leave out this option.")


def not_compared(unknown):
    """Count the clips that were not compared, and say why."""
    causes = Counter(unknown.values()).most_common()
    return f"{len(unknown)} ({', '.join(f'{cause}: {count}' for cause, count in causes)})"


def display_keeper_check(args, check):
    """Say for each video of the checked volume whether another chosen volume has it too."""
    target, peers = wording.safe(args.volume), args.keeper_volume
    found, missing, unknown = check["with_copy"], check["without_copy"], check["not_compared"]
    total = len(found) + len(missing) + len(unknown)
    where = " or ".join(f"[{wording.safe(name)}]" for name in peers)
    print(f"Videos on [{target}] with an identical copy on {where}: {len(found)} of {total}")
    if missing:
        print(f"  Without one: {len(missing)} · {visual.names(missing)}")
    if unknown:
        listed = visual.names(list(unknown))
        print(f"  Not compared, so a copy is not certain: {not_compared(unknown)} · {listed}")
    if max(len(missing), len(unknown)) > visual.NAMED:
        print("  --json lists all of them.")
    print(
        f"  This covers only the videos in the last scan of [{target}], no photos or other files. "
        "It does not mean that you can erase a card."
    )
    print(f"  This says nothing about other videos on {where}.")
    if again := visual.command(
        "duplicates", peers[0], *visual.option("--keeper-volume", args.volume)
    ):
        print(f"  To check those on [{peers[0]}]: {again}")


def display_excluded(args, data):
    """Say what is known about copies of the excluded clips, and what a person can do next."""
    if args.skip_excluded:
        print("  Not compared, because of --skip-excluded. They can have identical copies.")
        return
    check, excluded = data["excluded_check"], data["excluded"]
    found, missing, unknown = check["with_copy"], check["without_copy"], check["not_compared"]
    print(f"  With an identical copy on this volume: {len(found)} of {len(excluded)}")
    if missing:
        print(f"  Without one: {len(missing)}")
    if unknown:
        print(f"  Not compared, so they can have one: {not_compared(unknown)}")
    if any("camera structure or possible span" in excluded[path] for path in missing):
        print("To look for copies on another drive, scan it and add --keeper-volume with its name.")
    for entry in data["excluded_copies"]:
        # A copy of a clip that a person decided to keep is what they decide about next.
        if entry["identical"] and "creator hold" in entry["excluded"][0]["reasons"]:
            words = visual.option("--path", entry["identical"][0]["path"])
            if find := visual.command("find", args.volume, *words):
                print(f"To decide about a copy of a clip that you hold, look up its ID: {find}")
                return


def display_redundancy(data):
    def describe(item):
        a, b = item["interval"]
        flags = [item["source"]]
        if item["protected"]:
            flags.append("protected")
        if item["audio"]:
            flags.append("audio")
        return f"{wording.safe(item['path'])} [{', '.join(flags)}] {a:.2f}–{b:.2f}s"

    def estimate(item):
        if "excluded_reason" in item:
            print(f"    Excluded from savings · {item['excluded_reason']}")
        if "trim_range" in item:
            a, b = item["trim_range"]
            print(f"    Review {a:.2f}–{b:.2f}s · {item['potential_bytes']:,} potential bytes")

    metrics = data["metrics"]
    print(
        f"{data['analyzed']} analyzed, {data['reused']} cached, "
        f"{len(data.get('insufficient', []))} with too few observations. "
        f"{summaries.sources(data['sources'])}"
    )
    print(
        f"{metrics['cpu_seconds']:.3f} CPU seconds in {metrics['elapsed_seconds']:.3f} s, "
        f"{wording.count(metrics['sampled_frames'], 'frame')} decoded."
    )
    if "audio_summary" in data:
        print(
            "Original audio checked for low-change shots only. Repeated sequences are visual matches."
        )
    else:
        print("Visual evidence only. Check the original action, edits and audio before trimming.")
    if data.get("insufficient_reasons"):
        print("Not checked for repeats, because these clips have too few usable pictures:")
        display_shortage(data["insufficient_reasons"])
        print("  Another option seldom finds more. Watch these clips yourself.")
    for path, reason in data["skipped"].items():
        print(f"Skipped: {wording.safe(path)} — {reason}")
    for path, reason in data["fallbacks"].items():
        print(f"Using original: {wording.safe(path)} — {reason}")
    print(
        f"{wording.count(len(data['matches']), 'repeated sequence')} · "
        f"{data['matches_bytes']:,} potential bytes"
    )
    for item in data["matches"]:
        print(
            f"  {item['agreement']:.1%} fingerprint agreement across "
            + wording.count(item["hits"], "sample")
        )
        print(f"    Reference {describe(item['reference'])}")
        print(f"    Compare   {describe(item['review'])}")
        estimate(item)
    for path, gaps in data["unmatched"].items():
        if gaps:
            ranges = ", ".join(f"{a:.2f}–{b:.2f}s" for a, b in gaps)
            print(f"  Outside reported matches · {wording.safe(path)} {ranges}")
    if "audio_summary" in data:
        details = data["audio_summary"]
        print(
            f"{wording.count(len(data['holds']), 'low-change shot')} · {data['visual_holds_bytes']:,} visual-only bytes · "
            f"{data['holds_bytes']:,} potential bytes in sustained near-silence."
        )
        states = ", ".join(f"{state} {n}" for state, n in details["states"].items())
        print(
            f"Audio states: {states or 'none'} · {details['reused']} cached · {details['cpu_seconds']:.3f} CPU seconds"
        )
        print("Speech and sound labels are estimates. Check the original recording with audio.")
    else:
        print(
            f"{wording.count(len(data['holds']), 'low-change shot')} · {data['holds_bytes']:,} potential bytes "
            "if shortened. These may contain unique events."
        )
    for item in data["holds"]:
        print(f"  {describe(item)} · {item['adjacent_agreement']:.1%} adjacent agreement")
        estimate(item)
        if "audio_state" in item:
            print(f"    Original audio · {item['audio_state']}")
            for segment in item.get("audio_regions", []):
                label = segment.get("cue", segment["kind"])
                if label == "silence":
                    label = "near-silence"
                print(
                    f"    {segment['start']:.3f}–{segment['end']:.3f}s {label} · peak {segment['peak_dbfs']:.1f} dBFS · voice {segment['voice_score']:.2f}"
                )
            for a, b in item.get("quiet_ranges", []):
                print(f"    Quiet review {a:.3f}–{b:.3f}s")
            if item.get("quiet_ranges"):
                print(f"    {item['potential_bytes']:,} potential bytes")


def display_rank(data, limit):
    print(
        f"{data['ranked']} ranked, {len(data['excluded'])} excluded. Higher scores mean review first."
    )
    print(
        f"Quiet edits · {data['potential_bytes']:,} potential bytes. "
        f"Separate version comparisons · {data['version_bytes']:,} conditional bytes."
    )
    print("Check the originals. Neither figure is verified free space.")
    m = data["metrics"]
    print(
        f"{m['cpu_seconds']:.3f} CPU seconds in {m['elapsed_seconds']:.3f}s · {wording.count(data['reused'], 'cached visual')}"
    )
    for item in data["queue"][: limit or None]:
        a, b = item["interval"]
        print(
            f"#{item['rank']}  {item['score']}/100 · {item['action']} · {wording.safe(item['path'])} [{item['source']}] {a:.3f}–{b:.3f}s"
        )
        if "reference" in item:
            ref = item["reference"]
            c, d = ref["interval"]
            print(f"  Compare with {wording.safe(ref['path'])} {c:.3f}–{d:.3f}s")
        print("  " + " ".join(item["reasons"]))
        print("  " + " · ".join(f"{k} {v:+d}" for k, v in item["components"].items() if v))
        if item.get("audio_regions"):
            regions = item["audio_regions"]
            key = max(
                regions,
                key=lambda r: (
                    r["kind"] == "speech",
                    r.get("cue") in ("tone", "transient"),
                    r["end"] - r["start"],
                ),
            )
            label = key.get("cue", key["kind"])
            print(f"  Listen at {key['start']:.3f}–{key['end']:.3f}s · {label}")
        for c, d in item["quiet_ranges"]:
            print(f"  Check quiet range {c:.3f}–{d:.3f}s")
        print(
            f"  Quiet edits {item['potential_bytes']:,} bytes · versions {item['version_bytes']:,} bytes"
        )


def display_edit_windows(check, *, adaptive=False):
    if adaptive and "screened_seconds" in check:
        print(f"  Screened {check['screened_seconds']:.2f} seconds")
    if check.get("windows"):
        windows = ", ".join(f"{start:.2f}–{end:.2f}s" for start, end in check["windows"])
        label = "Refinement windows" if adaptive else "Edit-check windows"
        print(f"  {label} {windows}")
    if adaptive and check.get("omitted_windows"):
        print(
            f"  {wording.count(check['omitted_windows'], 'additional refinement window')} omitted."
        )


def display(args, data, status):
    if args.redact and args.command == "doctor":
        allowed = {
            "ffmpeg_available": bool,
            "ffprobe_available": bool,
            "ffmpeg_fd_input": bool,
            "ffprobe_fd_input": bool,
            "video_decoders_count": int,
            "writable": bool,
            "free_bytes": int,
            "native_visual": bool,
        }
        summary = {key: data[key] for key, kind in allowed.items() if type(data.get(key)) is kind}
        if isinstance(data.get("errors"), list):
            summary["errors_count"] = len(data["errors"])
        if isinstance(data.get("missing"), list):
            summary["missing"] = needs.public(data["missing"])
        data = summary
    elif args.redact:
        # Allow-list only aggregate values. Never include arbitrary filenames or errors.
        summary = {
            k: data[k]
            for k in (
                "files",
                "changed",
                "logical_bytes",
                "excluded_edits",
                "excluded_edit_bytes",
                "catalog_entries",
                "complete",
                "unlisted",
                "remapped",
                "labels",
                "replaced_choices",
                "skipped_choices",
                "file_rows",
                "logical_potential_bytes",
                "database_bytes",
                "review_bytes",
                "cleanup_bytes",
                "plan_bytes",
                "batch_bytes",
                "archive_bytes",
                "journal_bytes",
                "temp_bytes",
                *catalog.CACHE_FIELDS,
                *unused_frames.FIELDS,
                "metrics",
                "sources",
                "reused",
                "analyzed",
                "ranked",
                "actions",
                "visual_bytes",
                "version_bytes",
                "matches_bytes",
                "matches_seconds",
                "audio_summary",
                "visual_holds_bytes",
                "visual_holds_seconds",
                "holds_bytes",
                "holds_seconds",
                "bucket_evictions",
                "dropped_offsets",
                "eligible",
                "scored",
                "potential_bytes",
                "potential_seconds",
                "immediate_bytes",
                "extra_bytes",
                "removed_seconds",
                "segment_states",
                "flagged",
                "sampled_seconds",
                "scoring_version",
                "comparisons",
                "comparison_version",
                "aligned",
                "truncated",
                "lrf",
                "cached_samples",
                "missing_samples",
                "preview_bytes_used",
                "preview_review_bytes",
            )
            if k in data
        }
        if "edit_checks" in data:
            edits = data["edit_checks"]
            summary["edit_checks"] = {
                k: edits[k]
                for k in (
                    "candidate_clips",
                    "checked_clips",
                    "reused_clips",
                    "changed_pairs",
                    "inconclusive_pairs",
                    "adaptive",
                    "screen_hz",
                    "rate_hz",
                    "sampled_seconds",
                    "refined_seconds",
                )
                if k in edits
            }
            if edits.get("decoder_request") in (SOFTWARE, VIDEOTOOLBOX):
                summary["edit_checks"]["decoder_request"] = edits["decoder_request"]
            summary["edit_checks"]["sources"] = {
                k: edits["sources"][k] for k in ("lrf", "original") if k in edits["sources"]
            }
            if "fallbacks" in edits:
                summary["edit_checks"]["fallbacks_count"] = len(edits["fallbacks"])
        if "exclusions" in data:
            counts = Counter()
            for reason, count in data["exclusions"].items():
                counts[reason if reason in REASONS else "other"] += count
            summary["exclusions"] = dict(counts)
        for key in ("excluded_check", "keeper_check"):
            if key in data:
                summary[key] = {part: len(clips) for part, clips in data[key].items()}
        for key in (
            "protected",
            "blocked",
            "excluded",
            "excluded_copies",
            "groups",
            "pairs",
            "matches",
            "holds",
            "insufficient",
            "weak_pairs",
            "recording_issues",
            "without_duration",
            "renamed_to_review",
            "retired_holds",
            "fallbacks",
            "skipped",
            "errors",
            "warnings",
            "unmatched",
            "collections",
            "not_taken",
            "cleared_reasons",
            "replaced_reasons",
        ):
            if key in data:
                summary[key + "_count"] = len(data[key])
        for error in data.get("errors", []):
            # A refused import has its counts here. The rest of the entry names clips.
            if isinstance(error, dict) and isinstance(error.get("file_rows"), dict):
                summary["file_rows"] = error["file_rows"]
        data = summary
    if args.json or args.redact:
        print(json.dumps({"schema": 1, "command": args.command, "status": status, **data}))
        return
    if "recordings" in data and "snapshot" in data:
        plans.show(data)
    elif args.command == "archive":
        print(
            "Archive",
            repr(data["destination"]),
            data["required_bytes"],
            "bytes to copy",
            data["free_bytes"],
            "available",
        )
        for entry in data["members"]:
            print(entry.get("status", entry["action"]), repr(entry["output"]))
        if data.get("manifest"):
            print("Private manifest", repr(data["manifest"]))
        if data.get("unconfirmed"):
            print(data["unconfirmed"])
    elif args.command == "tags" and args.operation == "embed":
        print("Verified copy" if data["applied"] else "Preview only", repr(data["output"]))
        print("Required free bytes", data["required_bytes"], "Streams", ", ".join(data["streams"]))
        print("Keywords", repr(data["keywords"]), "Omitted ranges", data["ranges_omitted"])
    elif args.command in exchange.COMMANDS and "output" in data:
        print(wording.count(data["files"], "row"), "saved to", repr(data["output"]))
        if "private_left_out" in data:
            print(exchange.private_note(data["private_left_out"]))
        if data["limitations"]:
            print(data["limitations"])
    elif args.command == "tags":
        exchange.display(data, args)
    elif args.command == "review" and "queue" in data:
        from .priority import display as display_priority

        display_priority(data)
    elif args.command in (*library_cli.COMMANDS, *exchange.COMMANDS):
        library_cli.display(
            data,
            keyword_counts_filtered=getattr(args, "keyword_counts_containing", None) is not None,
        )
    elif args.command == "plan":
        print(
            f"Dry run · {wording.count(data['files'], 'pending recording')} · {data['removed_seconds']:.3f}s of cuts"
        )
        print(
            f"Potential savings {data['potential_bytes']:,} bytes · estimated extra space {data['extra_bytes']:,} bytes · 0 freed now"
        )
        print("Quarantine retains originals. Actual edit sizes may differ.")
        for item in data["recordings"]:
            print(
                repr(item["path"]),
                "→",
                repr(item["output"]) if item["output"] else "quarantine only",
            )
            for mark in item["marks"]:
                start, end = mark["range"]
                print(f"  {mark['choice']} {start:.3f}–{end:.3f}s")
            print("  Retain", item["retain"])
            if item.get("survivor"):
                print("  Verified survivor", repr(item["survivor"]))
        for item in data["blocked"]:
            print("Blocked", repr(item["path"]), item["reason"])
        print(
            f"{data['metrics']['cpu_seconds']:.4f} CPU seconds in {data['metrics']['elapsed_seconds']:.4f}s"
        )
    elif args.command == "scan":
        found = " found in an incomplete scan" if data["incomplete"] else ""
        print(
            f"{wording.safe(data['volume'])}: {wording.count(data['files'], 'video')}{found}, {data['logical_bytes']:,} bytes, "
            f"{len(data['protected'])} protected, {wording.count(data['reused_probes'], 'reused probe')}"
        )
        if "free_bytes" in data:
            print(f"Free space: {data['free_bytes']:,} bytes")
        if data["excluded_edits"]:
            print(
                f"Skipped {wording.count(data['excluded_edits'], 'generated edit')} "
                f"({data['excluded_edit_bytes']:,} bytes). Use --include-edits to see them."
            )
        lrf = data["lrf"]
        print(
            f"LRF previews: {lrf['paired']}/{lrf['files']} paired, {lrf['paired_bytes']:,} paired bytes (separate from duplicate savings)"
        )
        for path, reason in data["recording_issues"].items():
            print(f"  Recording issue: {wording.safe(path)} ({reason})")
        for path, size in data["folders"].items():
            print(f"  {wording.safe(path)}: {size:,} bytes")
        for path, reasons in data["protected"].items():
            print(f"  Protected {wording.safe(path)}: {', '.join(reasons)}")
        for clip in data.get("clips", []):
            print(wording.record(clip))
        for line in [
            *describe_unmatched(data["unmatched"]),
            *describe_unlisted(data, work_dir(args)),
        ]:
            print(line)
    elif args.command == "rank":
        display_rank(data, args.limit)
    elif args.command == "reference":
        print("Saved local JPEG at", data["at"], "s", repr(data["reference"]))
        print(data["cache_bytes"], "bytes in preview cache")
    elif args.command == "cache" and args.unused_frames:
        print("\n".join(unused_frames.describe(data)))
    elif args.command == "cache":
        print(
            f"Deleted {wording.count(data['pruned_frames'], 'saved reference frame')} and "
            f"{wording.count(data['pruned_samples'], 'temporary sample')}, {data['pruned_bytes']:,} bytes"
        )
        print(
            f"Kept {wording.count(data['saved_frames'], 'saved reference frame')}, "
            f"{data['saved_frame_bytes']:,} of {data['cache_bytes']:,} bytes in the preview cache"
        )
    elif args.command == "inspect":
        from .evidence import display as explain

        explain(data)
    elif args.command == "compare":
        from .overlap import display as show_pair

        show_pair(data)
    elif args.command == "redundancy":
        display_redundancy(data)
    elif args.command == "quality":
        found = summaries.sources(data["sources"])
        print(f"{data['scored']} scored, {data['reused']} cached. {found}")
        print("Sampled technical quality only. Review original video and audio before decisions.")
        metrics = data["metrics"]
        print(
            f"{metrics['cpu_seconds']:.3f} CPU seconds in {metrics['elapsed_seconds']:.3f} s, "
            f"{wording.count(metrics['sampled_frames'], 'frame')} decoded. "
            f"{wording.count(data['flagged'], 'clip')} with flags."
        )
        for path, reason in data["skipped"].items():
            print(f"Skipped: {wording.safe(path)} — {reason}")
        for path, reason in data["fallbacks"].items():
            print(f"Using original: {wording.safe(path)} — {reason}")
        for path, reason in data["recording_issues"].items():
            print(f"Unscored: {wording.safe(path)} — {wording.safe(reason)}")
        if args.segments:
            print(
                f"Potential original bytes after reviewed edits: {data['potential_bytes']:,} (estimate only)"
            )
        for item in data["clips"]:
            if args.segments:
                print(f"{wording.safe(item['path'])} [{item['source']}]")
                for part in item["segments"]:
                    rating = (
                        f"{part['score']}/100"
                        if part["score"] is not None
                        else "insufficient evidence"
                    )
                    motion = "" if part["motion_bins"] else " · motion unknown"
                    print(
                        f"  {part['start']:.2f}–{part['end']:.2f}s {part['state']} {rating} "
                        f"{', '.join(part['flags'])}{motion}"
                    )
                    if "trim_range" in part:
                        a, b = part["trim_range"]
                        print(
                            f"    Review {a:.2f}–{b:.2f}s · {part['potential_bytes']:,} potential bytes"
                        )
                continue
            print(f"{item['score']:3}/100 {wording.safe(item['path'])} [{item['source']}]")
            for window in item["windows"]:
                flags = (
                    ", ".join(f"{flag} (-{amount})" for flag, amount in window["penalties"].items())
                    or "no flags"
                )
                if window["shake"] is None:
                    flags += ", motion unknown"
                print(f"  {window['start']:.2f}–{window['end']:.2f}s  {flags}")
    elif args.command == "analyze":
        for path, info in data["coverage"].items():
            print(
                repr(path),
                info["source"],
                wording.count(info["usable"], "distinct sample"),
                "rotation",
                info["rotation"],
            )
            for sample in info["samples"]:
                print(
                    " ",
                    sample["target"],
                    "requested",
                    sample["time"],
                    "decoded",
                    sample["state"],
                    sample.get("retry_error", ""),
                )
        print(wording.count(data["reused"], "cached clip"))
        if "cached_samples" in data:
            print(
                wording.count(data["cached_samples"], "cached picture") + ",",
                data["cache_bytes"],
                "cache bytes",
            )
        if "samples_advice" in data:
            print(data["samples_advice"])
    elif args.command == "duplicates" and args.similar:
        print(
            f"{wording.count(data['eligible'], 'comparable clip')}, {len(data['insufficient'])} with insufficient frames, "
            f"{len(data['skipped'])} skipped, {data['reused']} cached"
        )
        if data.get("aligned"):
            print("Aligned timestamps · decoded forward from each seek")
        display_insufficient(args, data.get("insufficient_reasons", {}))
        found = summaries.sources(data["sources"])
        print(f"{found}. Visual candidates only. Audio is unverified.")
        adaptive = data.get("edit_checks", {}).get("adaptive", False)
        if "edit_checks" in data:
            checks = data["edit_checks"]
            print(
                f"Edit checks covered {checks['checked_clips']} of {checks['candidate_clips']} "
                f"candidate clips, totaling {checks['sampled_seconds']:.2f} seconds "
                f"with {wording.count(checks['reused_clips'], 'cached result')} reused."
            )
            if adaptive:
                if checks.get("decoder_request") == VIDEOTOOLBOX:
                    print("Adaptive edit checks requested VideoToolbox decoding.")
                print(
                    f"Adaptive checks screen the clip timeline at {checks['screen_hz']} Hz "
                    f"and refine flagged ranges at {checks['rate_hz']} Hz. "
                    f"Refined {checks['refined_seconds']:.2f} seconds across candidate clips. "
                    "Brief or subtle edits can be missed."
                )
            else:
                print(
                    f"Edit checks sample at {checks['rate_hz']} Hz across clips up to 8 seconds. "
                    "Longer clips have coverage gaps. Brief or subtle edits can be missed."
                )
            for path, reason in checks.get("fallbacks", {}).items():
                print(f"  Used original for edit check of {wording.safe(path)} ({reason})")
        if data["preview_review_bytes"]:
            print(
                f"LRF storage for separate review: up to {data['preview_review_bytes']:,} logical bytes. "
                "These previews may be needed by the camera or editor."
            )
        for path, why in data["fallbacks"].items():
            print(f"  Used original for {wording.safe(path)}: {why}")
        for pair in data["weak_pairs"]:
            names = summaries.pair_names(pair["paths"])
            if pair.get("weak_reason") in ("visual_edit", "edit_check_incomplete"):
                check = pair["edit_check"]
                if check["status"] == "changed":
                    print("Possible visual edit", names)
                else:
                    print("Edit check inconclusive", names, wording.safe(check.get("reason", "")))
                display_edit_windows(check, adaptive=adaptive)
                for span in check["ranges"]:
                    print(f"  Changed range {span['start']:.2f}–{span['end']:.2f}s")
                if check.get("omitted_ranges"):
                    print(
                        f"  {wording.count(check['omitted_ranges'], 'additional range')} omitted."
                    )
                continue
            print("Weak resemblance", names + ".", pair["uncertainty"])
            for change in pair["change_evidence"]:
                a, b = change["changed"]
                index = change["from_match"]
                start, end = pair["evidence"][index : index + 2]
                print(
                    f"  {start[0]:.2f}–{end[0]:.2f}s vs {start[1]:.2f}–{end[1]:.2f}s · "
                    f"Changed edges {a} and {b} · shared {change['shared']}"
                )
        for pair in data["pairs"]:
            summaries.similar_match(pair)
            check = pair.get("edit_check", {})
            if check.get("status") == "no_change_detected":
                print("  No visual change detected in checked samples.")
                display_edit_windows(check, adaptive=adaptive)
            summaries.similar_details(pair)
        print(
            f"{wording.count(len(data['pairs']), 'candidate pair')}. No storage savings inferred."
        )
    elif args.command == "duplicates":
        display_exact(args, data)
    elif args.command == "doctor":
        summaries.doctor(data)
    elif args.command == "catalog":
        summaries.catalog(data)
    elif args.command == "quarantine":
        summaries.quarantine(data)
    elif args.command == "restore":
        summaries.restore(data, args, work_dir(args))
    elif args.command == "suggestions":
        summaries.suggestions(data, args, work_dir(args))
    else:
        print(wording.record(data, indent=2))
    reason = data.get("skipped") if args.command == "suggest-tags" else None
    if reason and not data["errors"] and reason not in data.get("warnings", []):
        # A reason that is not a warning leaves the status at 0. A person must still see it.
        print(wording.safe(reason), file=sys.stderr)
    for warning in data.get("warnings", []):
        print(wording.safe(warning), file=sys.stderr)
    for error in data.get("errors", []):
        name = error.get("path") or error.get("clip") or error.get("id")
        # A terminal could act on a control character in a name.
        shown = [name, limit(error["error"])] if name else [limit(error["error"])]
        print(*map(wording.safe, shown), file=sys.stderr)


def limit(text):
    """Name the option behind a limit. Only a terminal has options, so a report leaves it out."""
    for reached, option in ((BYTES_REACHED, "--max-bytes"), (TIME_REACHED, "--max-seconds")):
        if text.startswith(reached):
            rest = text[len(reached) :].lstrip(". ")
            return " ".join(
                [
                    f"The limit of {option} is reached, so the result is not complete.",
                    *([rest] if rest else []),
                    f"Repeat the command with a higher {option}. ({reached})",
                ]
            )
    return text


def main(argv=None, legacy=False):
    if legacy:
        argv = ["organize", *argv]
    args = parser().parse_args(argv)
    with naming(args), explaining(args):
        return execute(args)


def execute(args):
    try:
        if args.command == "review" and args.interactive:
            return library_cli.interactive(args, parser, run)
        if args.command == "organize":
            with media_job():
                conflicts = organize(args.source, args.destination, args.by, args.apply)
            return int(bool(conflicts))
        data = run(args)
        if args.command == "batch":
            if args.json or args.redact:
                print(json.dumps(data))
            else:
                for step in data["stages"]:
                    print(
                        repr(step.get("volume", "")),
                        step["stage"],
                        step["state"],
                        "resumed" if step.get("resumed") else "",
                        repr(step.get("error", "")),
                    )
                    report = step.get("report", {})
                    # Name what concerns the whole work directory, not each clip.
                    for error in report.get("errors", []):
                        if isinstance(error, dict) and error.get("error") == flush.UNSTORED:
                            print(" ", flush.UNSTORED)
                    for line in describe_unmatched(report.get("unmatched", [])):
                        print(" ", line)
                    for line in describe_unlisted(report, work_dir(args)):
                        print(" ", line)
                    if "samples_advice" in step.get("report", {}):
                        print(" ", step["report"]["samples_advice"])
                print(data["cpu_seconds"], "CPU seconds")
            return int(bool(data["errors"]))
        if args.command == "purge":
            from .purge import terminal

            return terminal(data, args)
        if args.command == "catalog" and args.operation == "retire":
            from . import retire_volume

            return retire_volume.terminal(args)
        if args.command == "web":
            from .web import serve

            return serve(
                data,
                args.port,
                args.allow_cleanup,
                args.restore_only,
                args.allow_purge,
                args.library,
            )
        partial = bool(data.get("errors") or data.get("warnings"))
        display(args, data, "partial" if partial else "ok")
        if data.get("interrupted"):
            return 130
        return 1 if partial else 0
    except KeyboardInterrupt as exc:
        manifest = None if getattr(args, "redact", False) else getattr(exc, "manifest", None)
        print(
            "Interrupted. Check quarantine history before retrying."
            if args.command in ("purge", "quarantine", "restore")
            else f"Archive interrupted. Inspect manifest {str(manifest)!r} before using --resume."
            if manifest
            else "Archive interrupted. Preview with --resume before copying again."
            if args.command == "archive"
            else "Interrupted. Check batch status before resuming."
            if args.command == "batch"
            else "Interrupted. Check metadata history before retrying."
            if args.command in (*exchange.COMMANDS, *library_cli.COMMANDS, *suggestions.COMMANDS)
            else "Canceled. Rerun to copy the remaining files."
            if args.command == "organize"
            else "Interrupted. catalog stats shows whether the volume is still there."
            if args.command == "catalog"
            else "Interrupted. Some pictures can be deleted already. Check with catalog stats."
            if args.command == "cache"
            else "Canceled. Rerun to resume from saved probe results.",
            file=sys.stderr,
        )
        return 130
    except (OSError, ValueError, sqlite3.Error, BudgetReached) as exc:
        text = needs.explain(exc, flush.explain(exc, getattr(args, "work_dir", None)))
        if HIDDEN in text and EXPLAINED not in text:
            text += placeholder(work_dir(args))
        if getattr(args, "json", False) or getattr(args, "redact", False):
            details = getattr(exc, "details", {})
            display(args, {"errors": [{"error": text, **details}]}, "error")
        else:
            print(f"Error: {wording.safe(limit(text))}", file=sys.stderr)
        return 2
