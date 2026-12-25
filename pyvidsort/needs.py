"""Say what is missing, what needs it and which command installs it. This never installs anything."""

import os
import shutil
import sys
import sysconfig
from importlib.util import find_spec
from pathlib import Path

from .commands import shell

# The same requirements as in pyproject.toml. To install them by name works for every kind of
# installation: a folder, a wheel, an editable checkout or no installation at all.
EXTRAS = {
    "quality": {"numpy": "numpy>=1.24"},
    "audio": {"numpy": "numpy>=1.24", "silero_vad_lite": "silero-vad-lite>=0.4,<0.5"},
}
EXTRA_USES = {
    "quality": "quality, redundancy, compare, inspect and the technical checks of review",
    "audio": "rank, plan, the ranked browser review, Analyze segments and all sound checks",
}
FFMPEG = ("ffmpeg", "ffprobe")
FFMPEG_USES = {
    "ffmpeg": "every command that looks at pictures or sound, browser previews and trims",
    "ffprobe": "durations, tracks and codecs in a light or deep scan, and checks of trims",
}
# Programs for one task each: what needs them, then the package for Homebrew and for apt.
OPTIONAL = {
    "exiftool": ("tags embed", "exiftool", "libimage-exiftool-perl"),
    "mkvpropedit": ("tags embed for MKV files", "mkvtoolnix", "mkvtoolnix"),
    "mkvextract": ("tags embed for MKV files", "mkvtoolnix", "mkvtoolnix"),
}
OLLAMA = "suggest-tags with an Ollama model. MLX models do not need it"
GUIDE = "docs/guide/getting-started.md"
# A program can be installed although the PATH of this terminal does not name its folder.
FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin", "/usr/bin")


class Missing(ValueError):
    """A program or an extra is missing. The message holds no path of a clip."""


def executable(name):
    """Find a program that a person can start, also outside PATH."""
    return shutil.which(name) or shutil.which(name, path=os.pathsep.join(FOLDERS))


def install_program(name, mac, apt):
    """Return one sentence with the step that makes this program available."""
    known = executable(name)
    if known and not shutil.which(name):
        folder = shell([str(Path(known).parent)])
        step = f'export PATH="$PATH":{folder}'
        # A running program keeps the PATH that it started with.
        return (
            "It is installed, but PATH does not name its folder. If pyvidsort web is running, stop "
            "it first, and start it again in the same terminal after the command. "
            f"Run: {step}"
        )
    if sys.platform == "darwin":
        action = "reinstall" if known else "install"
        brew = executable("brew")
        if brew:
            return "Run: " + shell(["brew" if shutil.which("brew") else brew, action, mac])
        return f"Install Homebrew from https://brew.sh, then run: brew {action} {mac}"
    if executable("apt"):
        again = ["--reinstall"] if known else []
        return "Run: " + shell(["sudo", "apt", "install", *again, apt])
    return f"Install the package {mac} with the package manager of this system."


def optional(name):
    """Return the step that installs a program for one task."""
    _, mac, apt = OPTIONAL[name]
    return install_program(name, mac, apt)


def program(name, uses=""):
    """Say that FFmpeg or ffprobe does not start, and what to do. A command comes last."""
    label = "FFmpeg" if name == "ffmpeg" else name
    advice = install_program(name, "ffmpeg", "ffmpeg")
    return f"{label} is missing or does not start. {uses}{advice}"


def fd_input(name, uses=""):
    """Say that FFmpeg or ffprobe starts but cannot read an open file."""
    label = "FFmpeg" if name == "ffmpeg" else name
    return (
        f"This {label} cannot read a file that is already open, because it has no fd input "
        f"protocol. {uses}Install a newer or more complete FFmpeg build. See {GUIDE}."
    )


def explain(exc, other=None):
    """Return the text for an error. A program that could not start is not a missing clip."""
    if isinstance(exc, FileNotFoundError) and exc.filename in FFMPEG:
        return program(exc.filename)
    return str(exc) if other is None else other


def importable(module):
    try:
        return find_spec(module) is not None
    except ValueError:
        # A module that is already loaded can lack the details that find_spec wants.
        return True


def has_extra(name):
    return all(map(importable, EXTRAS[name]))


def supports_audio():
    """The voice detector has no packages for other versions of Python."""
    return (
        sys.implementation.name == "cpython"
        and (3, 10) <= sys.version_info[:2] <= (3, 14)
        and not sysconfig.get_config_var("Py_GIL_DISABLED")
    )


def managed():
    """Homebrew and Debian refuse pip in their own Python. It works in a virtual environment."""
    return (
        sys.prefix == sys.base_prefix
        and Path(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED").is_file()
    )


def venv_package():
    """Debian and Ubuntu keep a part of Python that venv and ensurepip need in its own package."""
    if executable("apt") and not importable("ensurepip"):
        return [shell(["sudo", "apt", "install", "python3-venv"])]
    return []


def install_extra(name):
    """Return one sentence with the step that installs an extra for this Python."""
    if name == "audio" and not supports_audio():
        version = ".".join(map(str, sys.version_info[:3]))
        return (
            "It needs standard CPython 3.10 to 3.14, and pyvidsort runs with "
            f"{sys.implementation.name} {version}. Install pyvidsort again with such a Python. "
            f"See {GUIDE}."
        )
    packages = list(EXTRAS[name].values())
    advice = f"Install {' and '.join(packages)} in the Python environment of pyvidsort."
    if not sys.executable:
        return advice
    pip = ["-m", "pip", "install", *packages]
    if managed():
        source = Path(__file__).resolve().parents[1]
        if not (source / "pyproject.toml").is_file():
            return f"Install pyvidsort in a virtual environment. See {GUIDE}."
        python = str(source / ".venv" / "bin" / "python")
        lines = [
            *venv_package(),
            shell([sys.executable, "-m", "venv", str(source / ".venv")]),
            shell([python, *pip]),
            shell(["cd", str(source)]),
        ]
        if None in lines:
            return advice
        return (
            "This Python accepts no packages, so use a virtual environment. Run the commands at "
            f"the end. Then start pyvidsort with {shell([python, '-m', 'pyvidsort'])} in that "
            f"folder: {' && '.join(lines)}"
        )
    if importable("pip"):
        line = shell([sys.executable, *pip])
    elif uv := executable("uv"):
        line = shell([uv, "pip", "install", "--python", sys.executable, *packages])
    else:
        # A virtual environment can lack pip. Python brings a copy of it.
        setup = shell([sys.executable, "-m", "ensurepip"])
        line = setup and " && ".join([*venv_package(), setup, shell([sys.executable, *pip])])
    return f"Run: {line}" if line else advice


def extra(name):
    """Say that a command needs an extra, and how to install it."""
    return f"This needs the {name} extra. {install_extra(name)}"


def ranking():
    """Say what Analyze segments lacks, or return an empty text."""
    if not has_extra("audio"):
        return "Analyze segments needs the audio extra. " + install_extra("audio")
    if not shutil.which("ffmpeg"):
        return "Analyze segments needs FFmpeg. " + program("ffmpeg")
    return ""


def report(available, fd):
    """List for doctor what is missing. Return the list and the warnings for the required parts."""
    missing, warnings = [], []
    for name in FFMPEG:
        if not available[name]:
            describe, label = program, name
        elif not fd[name]:
            describe, label = fd_input, f"{name} fd input"
        else:
            continue
        uses = FFMPEG_USES[name]
        missing.append({"name": label, "needed_for": uses, "install": describe(name)})
        warnings.append(describe(name, f"It is needed for {uses}. "))
    for name, uses in EXTRA_USES.items():
        if not has_extra(name):
            missing.append(
                {"name": f"{name} extra", "needed_for": uses, "install": install_extra(name)}
            )
    for name, (uses, _, _) in OPTIONAL.items():
        if not shutil.which(name):
            missing.append({"name": name, "needed_for": uses, "install": optional(name)})
    if not shutil.which("ollama"):
        missing.append({"name": "ollama", "needed_for": OLLAMA, "install": ollama()})
    return missing, warnings


def ollama():
    return "Install Ollama from https://ollama.com/download."


def public(missing):
    """Keep only fixed words of the doctor list, for a report that a person shares."""
    known = {**FFMPEG_USES, **{f"{name} fd input": uses for name, uses in FFMPEG_USES.items()}}
    known.update({f"{name} extra": uses for name, uses in EXTRA_USES.items()})
    known.update({name: uses for name, (uses, _, _) in OPTIONAL.items()}, ollama=OLLAMA)
    names = [entry.get("name") for entry in missing if isinstance(entry, dict)]
    return [{"name": name, "needed_for": known[name]} for name in known if name in names]
