"""Bounded metadata probes. No thumbnail or proxy generation."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import needs, wording
from .catalog import stamp


def tool(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def require_ffmpeg():
    """Return the version line of a usable FFmpeg, or say what is missing."""
    version = tool("ffmpeg", "-version").partition("\n")[0]
    if not version:
        raise needs.Missing(needs.program("ffmpeg"))
    if "fd" not in tool("ffmpeg", "-hide_banner", "-protocols").split():
        raise needs.Missing(needs.fd_input("ffmpeg"))
    return version


def _advertises_fd_input(name):
    in_input = False
    for line in tool(name, "-hide_banner", "-protocols").splitlines():
        entry = line.strip()
        if entry == "Output:":
            break
        if entry == "Input:":
            in_input = True
        elif in_input and entry == "fd":
            return True
    return False


def doctor(home):
    from . import native

    wording.work_folder(home)
    with tempfile.TemporaryFile(dir=home):
        pass
    versions = {
        name: tool(name, "-version").partition("\n")[0] or None for name in ("ffprobe", "ffmpeg")
    }
    ffmpeg_available = versions["ffmpeg"] is not None
    ffprobe_available = versions["ffprobe"] is not None
    decoders = []
    if ffmpeg_available:
        for line in tool("ffmpeg", "-hide_banner", "-decoders").splitlines():
            fields = line.split()
            if len(fields) > 1 and fields[0].startswith("V") and fields[1] != "=":
                decoders.append(fields[1])
    available = {"ffmpeg": ffmpeg_available, "ffprobe": ffprobe_available}
    fd = {name: found and _advertises_fd_input(name) for name, found in available.items()}
    missing, warnings = needs.report(available, fd)
    return dict(
        work_dir=str(home),
        writable=True,
        free_bytes=shutil.disk_usage(home).free,
        video_decoders=decoders,
        video_decoders_count=len(decoders),
        ffmpeg_available=ffmpeg_available,
        ffprobe_available=ffprobe_available,
        ffmpeg_fd_input=fd["ffmpeg"],
        ffprobe_fd_input=fd["ffprobe"],
        native_visual=native.backend is not None,
        missing=missing,
        **({"warnings": warnings} if warnings else {}),
        **versions,
    )


def close_all(opened):
    """Close each descriptor in the list once, also if one fails, as after a lost drive."""
    canceled = isinstance(sys.exc_info()[1], KeyboardInterrupt)
    error = None
    while opened:
        try:
            os.close(opened.pop())
        except OSError as exc:
            error = exc
    # An error must not replace Ctrl-C, or the command goes on with the next file.
    if error and not canceled:
        raise error


@contextmanager
def open_checked(root, relative, expected):
    """Open a regular file beneath a root, rejecting symlinks and changed entries."""
    flags = os.O_RDONLY | os.O_NOFOLLOW
    parts = Path(relative).parts
    if not parts or ".." in parts or Path(relative).is_absolute():
        raise ValueError("Unsafe catalog path")
    # Every open descriptor is in this list until it is closed, so Ctrl-C can come at any line.
    opened = []
    try:
        opened.append(os.open(root, flags | os.O_DIRECTORY))
        for part in parts[:-1]:
            opened.append(os.open(part, flags | os.O_DIRECTORY, dir_fd=opened[-1]))
            os.close(opened.pop(0))
        (fd,) = opened
        try:
            opened.append(os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd))
        except PermissionError as exc:
            # A lost or replaced drive must not look like one file without access.
            if stamp(os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)) != expected:
                raise OSError("File changed since inventory") from exc
            raise Unreadable(exc.errno, exc.strerror, exc.filename) from exc
        with os.fdopen(opened[-1], "rb", buffering=0, closefd=False) as f:
            before = os.fstat(f.fileno())
            if not stat.S_ISREG(before.st_mode) or stamp(before) != expected:
                raise OSError("File changed since inventory")
            yield f
            if (
                stamp(os.fstat(f.fileno())) != expected
                or stamp(os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)) != expected
            ):
                raise OSError("File changed during read")
    except OSError as exc:
        # The error has only one part of the path. Keep the whole path for the message.
        gone = exc.errno in wording.GONE and exc.filename in parts
        if gone and not hasattr(exc, "clip_path"):
            exc.clip_path = str(relative)
        raise
    finally:
        close_all(opened)


NOT_PROBED = "Missing duration. Run scan --profile light"
# For messages that cannot tell the two cases apart.
DURATION_HELP = "Run a light scan. If the file records no duration, scan a remuxed copy."
NO_DURATION = (
    "The file records no usable duration. Another scan cannot add it unless the file has changed"
)
REMUX = (
    NO_DURATION + ". This is common for a streamed or unfinished recording. Keep the original, "
    "write a remuxed copy with ffmpeg -n -i INPUT -map 0 -c copy OUTPUT and scan the copy"
)


def missing_duration(metadata):
    """Give a short reason and the advice. A saved probe means that a rescan cannot help."""
    return (NO_DURATION, REMUX) if metadata else (NOT_PROBED, NOT_PROBED)


class Unreadable(PermissionError):
    """The file is still the one in the inventory, but this account cannot open it."""


class ProbeTimeout(TimeoutError):
    """The decoder reached its deadline. The drive itself may still be healthy."""


class UnsupportedMedia(OSError):
    """Stable probe failure, reusable until the file, profile or tool changes."""


def probe(file, profile, threads, budget, *, stream_duration=False):
    deep = profile == "deep"
    # Charge the entire source length since ffprobe can seek outside its probe window.
    budget.check(os.fstat(file.fileno()).st_size)
    budget.probes += 1
    args = [
        "ffprobe",
        "-v",
        "error",
        "-threads",
        str(threads),
        "-probesize",
        "8388608" if deep else "524288",
        "-analyzeduration",
        "5000000" if deep else "500000",
        "-max_probe_packets",
        "256" if deep else "32",
        "-show_entries",
        (
            "format=duration,format_name:format_tags=creation_time:"
            f"stream={'duration,' if stream_duration else ''}codec_type,codec_name,width,height,avg_frame_rate,channels,sample_rate,color_transfer,color_primaries:"
            "stream_disposition=attached_pic:stream_tags=creation_time,rotate,language:stream_side_data=rotation"
        ),
        "-of",
        "json",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(file.fileno()),
        "fd:",
    ]
    started = time.monotonic()
    try:
        result = subprocess.run(
            args,
            pass_fds=(file.fileno(),),
            capture_output=True,
            timeout=budget.timeout(20 if deep else 5),
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProbeTimeout("Probe timed out") from exc
    except subprocess.CalledProcessError as exc:
        raise UnsupportedMedia("Unreadable or unsupported video") from exc
    finally:
        budget.throttle(started)
    data = json.loads(result.stdout)
    streams = [s for s in data.get("streams", []) if s.get("codec_type") in ("video", "audio")]
    pictures = [s for s in streams if s.get("disposition", {}).get("attached_pic")]
    streams = [s for s in streams if s not in pictures]
    if pictures and not any(s.get("codec_type") == "video" for s in streams):
        raise UnsupportedMedia("Thumbnail only")
    if not any(s.get("codec_type") == "video" and s.get("codec_name") for s in streams):
        raise UnsupportedMedia("No recognized video stream")
    fmt = data.get("format", {})
    created = fmt.get("tags", {}).get("creation_time")
    origin = "format" if created else None
    for s in streams:
        if not created and s.get("tags", {}).get("creation_time"):
            created, origin = s["tags"]["creation_time"], "stream"
        if s.get("codec_type") == "video":
            s["rotation"] = next(
                (x["rotation"] for x in s.pop("side_data_list", []) if "rotation" in x),
                s.get("tags", {}).get("rotate"),
            )
    return {
        "duration": fmt.get("duration"),
        "container": fmt.get("format_name"),
        "created": created,
        "creation_source": origin,
        "streams": streams,
    }
