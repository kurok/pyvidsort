"""Write commands that a person can copy from a report to a terminal."""

import os
import re
import shlex
from pathlib import Path


def option(name, value):
    # Without the equals sign, a value such as -b looks like another option.
    return [f"{name}={value}"] if value.startswith("-") else [name, value]


def history(volume, *words, place=()):
    """Return the command that lists the earlier versions of a volume."""
    # Without a name that a person can type, list those of all volumes.
    chosen = option("--volume", volume) if volume and volume.isprintable() else []
    return command("history", *words, *chosen, *place)


def work_dir(args):
    """Return the option that names the work folder if the person gave it.

    Without it, a copied command works on another catalog. The path is complete, because the
    person can be in another folder by then.
    """
    return ["--work-dir", str(args.work_dir.expanduser().resolve())] if args.work_dir_given else []


def default_home():
    return Path(os.getenv("PYVIDSORT_HOME", "~/.pyvidsort"))


def place(home):
    """Return the same option for code that knows only the work folder."""
    try:
        same = home.resolve() == default_home().expanduser().resolve()
    except RuntimeError:
        same = False
    return [] if same else ["--work-dir", str(home.resolve())]


def left_out(home):
    """Say once that the commands of a report leave out the work folder. Empty if none is needed."""
    text = "The commands in this report do not name your work directory. Add --work-dir to them."
    return text if place(home) else ""


def shell(parts):
    """Join words to one command line, or return None if one is not safe to print."""
    if not all(map(str.isprintable, parts)):
        return None
    line = []
    for part in parts:
        word = shlex.quote(part)
        # shlex knows only sh. The shell of macOS replaces =ls by the path of that program. With
        # one setting, it also does so after the = or : of a word such as a==ls.
        if word == part and re.search("(^|[=:])=", part):
            word = f"'{part}'"
        line.append(word)
    return " ".join(line)


def command(*parts):
    """Return a command to copy. A terminal could act on a control character in a name."""
    return shell(["pyvidsort", *(part if part.isprintable() else "NAME" for part in parts)])
