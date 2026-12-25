"""Refuse an option that selects clips, or names a folder or file, but has no value.

A script passes an empty text if a variable is not set, for example --collection "$NAME". Without
this check, the command uses every clip or the current folder, and does not say so.
"""

import argparse
import os
from pathlib import Path

from .commands import command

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
    "input": EXCHANGE,
    "collection": SEARCHES,
    "saved_search": SEARCHES,
    "batch": (("restore", "--volume", "NAME"), "lists the files with their batch."),
    **dict.fromkeys(("exclude", "prefer", "backup", "camera_original", "valuable_audio"), PATTERN),
}
# These are not options.
POSITIONAL = {"id": "The clip ID", "input": "The import file or clip ID"}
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
                if not isinstance(advice, str):
                    words, effect = advice
                    advice = f"{command(*words)} {effect}"
                option = POSITIONAL.get(name, "--" + name.replace("_", "-"))
                raise ValueError(f"{option} {state(value)}, so the command did nothing. {advice}")
