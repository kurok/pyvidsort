"""Write commands that a person can copy from a report to a terminal."""

import os
import re
import shlex
import sys
from contextlib import contextmanager, redirect_stderr, redirect_stdout, suppress
from pathlib import Path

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
# The option for the work folder as shell() writes it. JSON adds the backslashes.
PLACE = r"""--work-dir (?:'[^']*'|\\?"'\\?"|[^\s'"\\])+"""
# A work folder that cannot be shown, and the start of its explanation.
HIDDEN = "--work-dir NAME"
EXPLAINED = "NAME stands for your work directory. Its path"
# The option for the work folder in all commands of this run. None outside of a run.
_chosen = None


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


@contextmanager
def naming(args):
    """Name the work folder in every printed command if the person gave it, but never in --redact.

    The threads of a server need it too. A run inside of another one, such as a stage of a batch,
    always gets the folder as an option, so only the outer run tells what the person typed.
    """
    global _chosen
    if _chosen is not None:
        yield
        return
    try:
        given = getattr(args, "work_dir_given", False) and not args.redact
        _chosen = work_dir(args) if given else []
    except (OSError, RuntimeError):
        # The command itself reports a home folder or a current folder that does not exist.
        _chosen = []
    try:
        yield
    finally:
        _chosen = None


def place(home=None):
    """Return the same option for code that does not know what the person typed.

    Outside of a run, only the work folder itself can tell whether a command needs the option.
    """
    if _chosen is not None or home is None:
        return list(_chosen or [])
    try:
        same = home.resolve() == default_home().expanduser().resolve()
    except RuntimeError:
        same = False
    return [] if same else ["--work-dir", str(home.resolve())]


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


def hide(text, folder, instead):
    """Replace the path of a folder in a text, but not in a command, which would not work then."""
    return re.sub(f"({PLACE})|{re.escape(folder)}", lambda found: found[1] or instead, text)


def with_place(parts):
    """Add the option for the work folder if the caller did not do that."""
    if "--work-dir" in parts:
        return parts
    # After two dashes, nothing is an option.
    end = parts.index("--") if "--" in parts else len(parts)
    return [*parts[:end], *place(), *parts[end:]]


def exact(*parts):
    """Return a command to copy, or None if a person cannot type a name in it.

    Every printed command comes from here or from command(), because they add the work folder.
    """
    return shell(["pyvidsort", *with_place(parts)])


def command(*parts):
    """Return the same with NAME for each such name. A terminal could act on a control character."""
    return exact(*(part if part.isprintable() else "NAME" for part in with_place(parts)))


def placeholder(place):
    """Explain the NAME in a command with this option. Empty if the command shows the folder."""
    if all(map(str.isprintable, place)):
        return ""
    return Lines(
        "",
        f"{EXPLAINED} has a character that is not safe to print: "
        f"{place[-1]!r}. Put the real path in place of NAME.",
    )


class Watched:
    """Pass a stream on, and note whether it showed a hidden work folder and explained it."""

    def __init__(self, stream):
        self.stream, self.seen = stream, set()

    def write(self, text):
        done = self.stream.write(text)
        self.seen.update(part for part in (HIDDEN, EXPLAINED) if part in text)
        return done

    def __getattr__(self, name):
        return getattr(self.stream, name)


@contextmanager
def explaining(args):
    """Explain the NAME of the work folder after a text with such a command, as an error does."""
    note = placeholder(place()).strip()
    if not note or args.json:
        yield
        return
    # A closed stream is None. print() then writes nothing, and that must stay so.
    out, err = (stream and Watched(stream) for stream in (sys.stdout, sys.stderr))
    with redirect_stdout(out), redirect_stderr(err):
        yield
    streams = [stream for stream in (out, err) if stream]
    if not any(EXPLAINED in stream.seen for stream in streams):
        for stream in streams:
            if HIDDEN in stream.seen:
                # The command has done its work. A reader that is gone, or a terminal that cannot
                # show a letter of the path, must not make it an error.
                with suppress(OSError, UnicodeError):
                    print(note, file=stream.stream)
                break
