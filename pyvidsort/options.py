"""Describe the options that several commands share, and refuse one without a needed value.

A script passes an empty text if a variable is not set, for example --collection "$NAME". Without
the check, a command that selects clips, or names a folder or file, uses every clip or the current
folder, and does not say so.
"""

import argparse
import os
from pathlib import Path

from .commands import command

# The help of each option that several commands share. The parsers add what one command does
# differently. A default stands here if argparse does not know it, because the command sets it later.
HELP = {
    "volume": "name of the volume, as in the scan",
    "only_volume": "only clips of this volume",
    "search_volume": "With a saved search, this replaces the volume saved in it",
    "clip": "only this clip, by its path in the scanned folder. Repeatable",
    "clip_id": "only this clip, by its ID from find. Repeatable",
    "one_clip_id": "clip ID from find",
    "search": "only clips that the saved search with this name finds. --volume replaces the volume "
    "saved in it",
    "unknown": "Clips without this detail are left out, for example before a light scan",
    "originals": "read the recordings and not their LRF previews",
    "force": "measure again and replace the saved measurements",
    "samples": "pictures per clip, 3 to 5, default 3",
    "goal": "space that you want to free, in bytes or with KiB, MiB, GiB or TiB, for example 20GiB, "
    "default no goal",
    "prefer": "suggest keeping the copies whose path matches this pattern. Repeatable",
    "backup": "leave out the clips whose path matches this pattern, for example backups. They are "
    "not compared. Repeatable",
    "max_seconds": "stop after about this many seconds, default {}",
    "max_bytes": "stop before the job charges more than this many bytes, default {}. A probe or "
    "a picture charges the full size of the file",
    "duty": "percent of the time to work, 1 to 100, default 100. Below 100 the job rests after each "
    "read",
    "preview": "show what would happen and change nothing. This is the default",
}

# A command, and what it does.
VOLUMES = ("catalog", "stats"), "lists the volumes."
CLIPS = ("find",), "lists the clips."
KEYWORDS = ("find",), "shows the keywords of each clip."
SEARCHES = ("collection", "list"), "shows the saved searches."
EXCHANGE = "To export, leave it out and name the new file with --output."
OPEN = "To search without this filter, leave the option out."
PATTERN = "Give a pattern such as 'Backup/*', or leave the option out."

# What selects or protects clips or files in every command that has it, and how to find a value.
SELECT = {
    "volume": VOLUMES,
    "keeper_volume": VOLUMES,
    "clip": CLIPS,
    "id": CLIPS,
    "input": None,
    "collection": SEARCHES,
    "saved_search": SEARCHES,
    "batch": (("restore", "--volume", "NAME"), "lists the files with their batch."),
    **dict.fromkeys(("exclude", "prefer", "backup", "camera_original", "valuable_audio"), PATTERN),
}
# These are not options.
POSITIONAL = {"id": "The clip ID"}
INPUT = {
    "import": ("The import file", "Give the path to the JSON or CSV file to import."),
    "inspect": ("The clip ID", CLIPS),
    "embed": ("The clip ID", CLIPS),
    "export": ("The extra argument", EXCHANGE),
    "selects": ("The extra argument", EXCHANGE),
}
# What selects clips only in a search. Other commands save these texts, and an empty one clears
# the field of a clip.
FILTER = {
    **dict.fromkeys(("tag", "exclude_tag"), KEYWORDS),
    "path": CLIPS,
    **dict.fromkeys(("camera", "project", "client", "subject", "location", "shot_type"), OPEN),
    **dict.fromkeys(("since", "until", "search"), OPEN),
}
# A scan gives the volume its name, by default that of the folder, and checks a new name. The two
# paths of compare are not options, and it refuses an unknown one.
OTHER = {("scan", "volume"), ("compare", "clip")}


def blank(name, value, known=None):
    """Say whether a value has no text that could select a clip."""
    if value.strip():
        return False
    # A folder, and so a volume, can have a name of only spaces.
    return not (value and SELECT.get(name) == VOLUMES and (known is None or known(value)))


def state(value):
    return "has only spaces" if value else "is empty"


def place(value):
    """Read a folder or file from the command line. Path("") would be the current folder."""
    if not value.strip():
        raise argparse.ArgumentTypeError(
            f"the path {state(value)}, so the command did nothing. A dot means the current folder."
        )
    return Path(value)


def check(args, known=None):
    """Refuse an option without a value.

    A volume name of only spaces passes until the caller can say which volumes the catalog has.
    """
    home = os.getenv("PYVIDSORT_HOME", "~")
    if not (args.work_dir_given or home.strip()):
        raise ValueError(
            f"PYVIDSORT_HOME {state(home)}, so the command did nothing. Set it to the work "
            "directory, or remove it with unset PYVIDSORT_HOME to use ~/.pyvidsort."
        )
    names = {**SELECT, **FILTER} if args.command in ("find", "review") else SELECT
    for name, advice in names.items():
        values = getattr(args, name, None)
        if values is None or (args.command, name) in OTHER:
            continue
        for value in values if isinstance(values, list) else [values]:
            if blank(name, value, known):
                option = POSITIONAL.get(name, "--" + name.replace("_", "-"))
                if name == "input":
                    option, advice = INPUT[args.operation]
                if not isinstance(advice, str):
                    words, effect = advice
                    advice = f"{command(*words)} {effect}"
                raise ValueError(f"{option} {state(value)}, so the command did nothing. {advice}")
