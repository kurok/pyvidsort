"""Read bounded luminance sequences for visual edit review."""

import math
import os
import re
import selectors
import subprocess
import sys
import time

RATE = 16
FRAME_BYTES = 8 * 8
MAX_WINDOW = 8
SLICE_SECONDS = 16
MAX_SOURCE_RATE = 240
DECODE_SECONDS = 6
SOFTWARE = "software"
VIDEOTOOLBOX = "videotoolbox"
VIDEOTOOLBOX_ENV = "PYVIDSORT_VIDEOTOOLBOX"
# A 16-second seek on a 4K master can take more than 12 seconds with
# one thread. The remaining job time still bounds each invocation.
SLICE_TIMEOUT = 24

TIME_BASE = re.compile(rb"Parsed_showinfo[^\n]+?config in time_base: (\d+)/(\d+)")
FRAME_TIME = re.compile(rb"Parsed_showinfo[^\n]+?\bpts:\s*(-?\d+)\s[^\n]*?\bduration:\s*(\d+)\s")


def adaptive_decoder_request():
    if sys.platform == "darwin" and os.environ.get(VIDEOTOOLBOX_ENV) == "1":
        return VIDEOTOOLBOX
    return SOFTWARE


def windows(duration):
    duration = float(duration)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid video duration")
    if duration <= MAX_WINDOW:
        return [(0.0, duration)]
    middle = min(duration / 2 - 1, duration - 6)
    return [(0.0, 2.0), (middle, middle + 2), (duration - 4, duration)]


def _read(args, fd, frame_limit, deadline, budget):
    # Check both pipes as the process runs. A diagnostic flood must not bypass
    # the memory limit or block the raw frames on the other pipe.
    with (
        subprocess.Popen(
            args,
            pass_fds=(fd,),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process,
        selectors.DefaultSelector() as selector,
    ):
        frames, diagnostics = bytearray(), bytearray()
        selector.register(process.stdout, selectors.EVENT_READ, (frames, frame_limit * FRAME_BYTES))
        selector.register(process.stderr, selectors.EVENT_READ, (diagnostics, frame_limit * 512))
        try:
            while selector.get_map():
                budget.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise OSError("Edit window decode timed out")
                for key, _ in selector.select(min(remaining, 0.1)):
                    output, limit = key.data
                    block = os.read(key.fd, min(65536, limit - len(output) + 1))
                    if not block:
                        selector.unregister(key.fileobj)
                    output.extend(block)
                    if len(output) > limit:
                        raise OSError("Edit window decode exceeded output limit")
            if process.wait(timeout=max(0, deadline - time.monotonic())):
                raise OSError("Edit window decode failed")
            budget.check()
        except BaseException:
            process.kill()
            raise
    return frames, diagnostics


def _resample(frames, diagnostics, start, end):
    base = TIME_BASE.search(diagnostics)
    if not base or not int(base[2]):
        raise OSError("Missing edit window timestamp scale")
    tick = int(base[1]) / int(base[2])
    timeline = [
        (int(pts) * tick, int(duration) * tick) for pts, duration in FRAME_TIME.findall(diagnostics)
    ]
    if not timeline or len(frames) != len(timeline) * FRAME_BYTES:
        raise OSError("Missing or incomplete edit window frames")

    # A new frame replaces the previous frame even if their intervals overlap.
    # Only its own duration can cover time until the next frame or window end.
    tolerance = 0.001
    covered = start
    previous = -math.inf
    for pts, duration in timeline:
        if duration <= 0 or pts <= previous:
            raise OSError("Invalid timestamps in edit window")
        previous = pts
        if pts >= end:
            continue
        if pts > max(start, covered) + tolerance:
            raise OSError("Gap in edit window")
        covered = pts + duration
    if covered <= start or covered < end - tolerance:
        raise OSError("Incomplete edit window")

    output = bytearray()
    index = 0
    count = max(1, math.ceil((end - start) * RATE - 1e-8))
    for sample in range(1, count + 1):
        boundary = min(end, start + sample / RATE)
        # Pick the last source frame in each interval so an edit at the tail
        # remains visible even if it starts between two 16 Hz timestamps.
        while index + 1 < len(timeline) and timeline[index + 1][0] < boundary - 1e-9:
            index += 1
        if timeline[index][0] >= boundary:
            raise OSError("Missing edit window frame")
        offset = index * FRAME_BYTES
        output.extend(frames[offset : offset + FRAME_BYTES])
    return bytes(output)


def decode(file, start, end, budget, *, adaptive=False, decoder_request=SOFTWARE):
    """Return consecutive 8-by-8 gray frames sampled at 16 Hz."""
    limit = SLICE_SECONDS if adaptive else MAX_WINDOW
    if not math.isfinite(end) or not 0 <= start < end or end - start > limit:
        raise ValueError("Invalid edit window")
    fd = file.fileno()
    budget.check(os.fstat(fd).st_size)
    file.seek(0)
    # Include a bounded preroll so a frame already on screen at the requested
    # start can contribute. FFmpeg's accurate seek rebases the output clock.
    seek = round(max(0.0, start - 1), 6)
    stop = end - seek
    frame_limit = math.ceil((stop + 0.125) * MAX_SOURCE_RATE)
    use_videotoolbox = adaptive and decoder_request == VIDEOTOOLBOX
    args = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        "-xerror",
        "-filter_threads",
        "1",
        "-ss",
        f"{seek:.6f}",
        "-threads",
        "1",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(fd),
        *(["-hwaccel", VIDEOTOOLBOX] if use_videotoolbox else []),
        "-i",
        "fd:",
        "-map",
        "0:V:0",
        "-vf",
        f"trim=end={stop:.6f},scale=8:8:flags=area,format=gray,showinfo=checksum=0",
        "-fps_mode",
        "passthrough",
        "-threads",
        "1",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    started = time.monotonic()
    try:
        deadline = started + budget.timeout(SLICE_TIMEOUT if adaptive else DECODE_SECONDS)
        frames, diagnostics = _read(args, fd, frame_limit, deadline, budget)
        output = _resample(frames, diagnostics, start - seek, stop)
        budget.sampled += len(output) // FRAME_BYTES
        return output
    except subprocess.SubprocessError as exc:
        message = "Edit window decode failed or timed out"
        if use_videotoolbox:
            message += f". To use software decoding, unset {VIDEOTOOLBOX_ENV} and rerun."
        raise OSError(message) from exc
    except OSError as exc:
        if use_videotoolbox:
            raise OSError(
                f"{exc}. To use software decoding, unset {VIDEOTOOLBOX_ENV} and rerun."
            ) from exc
        raise
    finally:
        budget.throttle(started)
