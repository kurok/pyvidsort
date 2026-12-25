"""Write commands that a person can copy from a report to a terminal."""

import os
import re
import shlex
from pathlib import Path

ADD_PLACE = "Add the --work-dir option that you use now to these commands."

ONLY_OTHERS = "Or plan only other recordings with --clip PATH."
NEW_PLAN = "Make a new plan with a new file name."
NO_LRF = "Make a new plan without --with-lrf."
# A person must know what an ended mark releases.
UNPROTECTED = "An ended Keep mark or reference no longer protects its footage."
ALL_IN_JSON = " --json lists all of them."
VOLUME_NAME = "NAME stands for the volume name. It has characters that cannot be shown."
# A page has no options, so it says these parts of a message in its own words.
PAGE_WORDS = {
    ONLY_OTHERS: "Or clean up only other recordings.",
    NEW_PLAN: "Make a new plan.",
    NO_LRF: "Make a new plan without 'Also move the LRF files'.",
    ALL_IN_JSON: "",
}


class Lines(str):
    """A message with real lines, for example one for each command.

    It prints as usual. A page shows only these lines as lines, and writes out each line break in
    a normal text, because that one can come from a file name. Join parts with +. An f-string
    returns a normal text, which is safe, but it is one line on the page.
    """

    def __new__(cls, *parts):
        lines = [line for part in parts for line in getattr(part, "lines", [part])]
        text = super().__new__(cls, "\n".join(lines))
        text.lines = lines
        return text

    def __str__(self):
        # str() of an exception keeps the lines too.
        return self

    def __add__(self, other):
        first, *rest = getattr(other, "lines", [other])
        return Lines(*self.lines[:-1], self.lines[-1] + first, *rest)

    def __radd__(self, other):
        return Lines(other + self.lines[0], *self.lines[1:])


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


def placeholder(place):
    """Explain the NAME in a command with this option. Empty if the command shows the folder."""
    if all(map(str.isprintable, place)):
        return ""
    return Lines(
        "",
        "NAME stands for your work directory. Its path has a character that is not safe to print: "
        f"{place[-1]!r}. Put the real path in place of NAME.",
    )
