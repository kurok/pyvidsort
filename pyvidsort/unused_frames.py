"""Find and delete saved reference frames that no clip in the list uses.

A frame belongs to one clip ID. When a scan gives the clip another ID or takes it off the list,
nothing shows the frame any more. A frame is unused only if saved data proves which clip it shows
and that this clip changed or left its folder. In doubt a frame stays. The amendment in decision record 0029 has the reasons.
"""

import datetime
import hashlib
import json
import os
import re
import signal
import sqlite3
import threading
from collections import Counter, namedtuple
from contextlib import contextmanager, suppress

from . import catalog, label_file, library, previews, versions, wording
from .commands import command, work_dir
from .review import Stale

NAME = re.compile(r"reference-([0-9a-f]{32})\.preview")
MARK = b"pyvidsort clip "
FIELDS = (
    "unused_frames",
    "unused_frame_bytes",
    "unnamed_frames",
    "unnamed_frame_bytes",
    "unclear_frames",
)
NOT_OURS = "The file is not a picture that pyvidsort saved."
UNREAD = "The file could not be read. Check its access rights and repeat the command."
UNNAMED = (
    "They are from an earlier version of pyvidsort and do not say which clip they show. The clip "
    "can be on a drive that is not in the list."
)
OTHER = (
    "The volume {} led to another folder or drive when the frame was saved, or this is not known. "
    "So its list does not prove that the clip is gone."
)
MAYBE_ELSEWHERE = (
    "This clip can still exist: on another card or drive that was scanned under the same volume "
    "name, or in a folder that was scanned under another path. pyvidsort cannot tell. Then keep "
    "the frame. It works again after you scan that card or folder at its old path."
)
UNKNOWN = "The catalog does not know its volume {}. Scan that drive again."
RETIRED = (
    "You retired its volume {}, so no list proves that the clip is gone. If the drive comes back, "
    "scan it under the same name. Then run this command again."
)
NO_LABELS = "This frame does not name its clip, and the saved labels could not be read."
Frame = namedtuple("Frame", "name info digest volume path current same")
Kept = namedtuple("Kept", "name info reason")
# The folder is the file number of the scanned one, as in the table of clip versions.
# The other IDs are those of versions that a scan joined with this one when it moved labels.
Clip = namedtuple("Clip", "volume path folder stamp joined", defaults=(frozenset(),))


def segments(jpeg):
    """Yield the start, the kind and the content of each part before the picture data."""
    start = 2
    while jpeg[start : start + 1] == b"\xff" and jpeg[start + 1 : start + 2] not in b"\xda\xd9":
        size = int.from_bytes(jpeg[start + 2 : start + 4], "big")
        yield start, jpeg[start + 1], jpeg[start + 4 : start + 2 + size]
        start += 2 + size


def sign(jpeg, item, root):
    """Write into the picture which clip it shows. The name of the file has only the ID."""
    clip = {key: item[key] for key in ("id", "volume", "path", "stamp")}
    clip["folder"] = str(root["inode"])
    content = MARK + json.dumps(clip).encode()
    if len(content) > 65_533:
        return jpeg
    # The first part must stay the first one.
    first = next(
        ((start, content) for start, kind, content in segments(jpeg) if kind == 0xE0), None
    )
    place = first[0] + 4 + len(first[1]) if first else 2
    size = (len(content) + 2).to_bytes(2, "big")
    return jpeg[:place] + b"\xff\xfe" + size + content + jpeg[place:]


def signed(jpeg, uid):
    """Return the clip that a picture names, or None if it has none for this clip ID."""
    for _, kind, content in segments(jpeg):
        if kind == 0xFE and content.startswith(MARK):
            clip = catalog.saved(content[len(MARK) :].decode("ascii", "replace"))
            if isinstance(clip, dict) and clip.get("id") == uid:
                clip = Clip(*(clip.get(key) for key in ("volume", "path", "folder", "stamp")))
                if all(isinstance(part, str) for part in clip[:4]):
                    return clip
    return None


@contextmanager
def opened(home):
    """Open the folder with the pictures, or give None. A link in its place is not followed."""
    try:
        folder = os.open(home / "previews", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        if (home / "previews").is_dir() and not (home / "previews").is_symlink():
            raise
        folder = None
    try:
        yield folder
    finally:
        if folder is not None:
            os.close(folder)


def read(folder, name, info):
    """Return the picture and the state of its file, or None if pyvidsort did not save it."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as f:
        if catalog.stamp(os.fstat(fd)) != catalog.stamp(info):
            raise OSError("The file changed during the check.")
        data = f.read(previews.MAX_JPEG + 1)
        with suppress(OSError, NotImplementedError):
            # This is no view by a person, so it must not change what a prune deletes first.
            os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))
        return data if previews.valid(data) else None, os.fstat(fd)


def labels(home, uids):
    """Return the clip of each of these IDs that has labels, or None if they cannot be read."""
    try:
        if not versions.used(home):
            return {}
        with library.connect(home) as db:
            exists = "SELECT 1 FROM sqlite_master WHERE type='table' AND name='versions'"
            empty = "(SELECT NULL AS id,NULL AS folder,NULL AS stamp)"
            saved = "versions" if db.execute(exists).fetchall() else empty
            rows = db.execute(
                f"""SELECT l.id,l.volume,l.path,v.folder,v.stamp FROM library l
                LEFT JOIN {saved} v ON v.id=l.id"""
            ).fetchall()
            return {
                uid: Clip(*clip, frozenset(versions.history(db, [uid])[0]) - {uid})
                for uid, *clip in rows
                if uid in uids
            }
    except (sqlite3.Error, label_file.Lost):
        return None


def same_file(old, now):
    """Compare the file number, size and modification time. The device number can change."""
    old, now = catalog.saved_stamp(old), catalog.saved_stamp(now)
    return bool(old and now and old[1:4] == now[1:4])


def find(db, home, folder):
    """Return the frames that no listed clip uses, and those that stay because of a doubt."""
    entries = []
    for name in sorted(os.listdir(folder)) if folder is not None else ():
        match = NAME.fullmatch(name)
        info = match and os.stat(name, dir_fd=folder, follow_symlinks=False)
        if match and catalog.managed_preview(name, info):
            entries.append((match[1], name, info))
    if not entries:
        return [], []
    roots = {root["name"]: root for root in db.execute("SELECT * FROM roots")}
    listed = {}
    for volume, path, stamp in db.execute("SELECT root,path,stamp FROM clips"):
        listed[volume, path] = library.clip_id(roots[volume], path, stamp), stamp
    ids = {uid for uid, _ in listed.values()}
    entries = [entry for entry in entries if entry[0] not in ids]
    known = labels(home, {entry[0] for entry in entries}) if entries else {}

    def doubt(clip):
        """Say why the saved data does not prove that this clip changed or left its drive."""
        root = roots.get(clip.volume)
        if not root:
            if catalog.is_retired(db, clip.volume):
                return RETIRED.format(repr(clip.volume))
            return UNKNOWN.format(repr(clip.volume))
        if not root["complete"]:
            return f"The last scan of {clip.volume!r} did not finish. Scan it again."
        current, stamp = listed.get(clip[:2], (None, None))
        old = catalog.saved_stamp(clip.stamp)
        if stamp is not None and catalog.saved_stamp(stamp) is None:
            # The true ID is unknown until a scan repairs the entry.
            return f"The catalog entry of {clip.path!r} is damaged. Scan {clip.volume!r} again."
        if current in clip.joined:
            return None  # A scan moved the labels to exactly this listed version.
        if old and (clip.folder, old[0]) == (str(root["inode"]), root["device"]):
            # The list is a complete one of this folder, or of a card with the same numbers.
            return None
        if same_file(clip.stamp, stamp):
            return None  # The same file is listed, with another device number.
        return OTHER.format(repr(clip.volume))

    unused, kept = [], []
    for uid, name, info in entries:
        try:
            jpeg, info = read(folder, name, info)
        except OSError:
            # A report on the catalog must not fail because of one file.
            kept.append(Kept(name, info, UNREAD))
            continue
        clip = (signed(jpeg, uid) or (known or {}).get(uid)) if jpeg else None
        if not jpeg:
            reason = NOT_OURS
        elif not clip:
            reason = NO_LABELS if known is None else UNNAMED
        else:
            reason = doubt(clip)
        if reason:
            kept.append(Kept(name, info, reason))
        else:
            digest = hashlib.sha256(jpeg).hexdigest()
            current, stamp = listed.get(clip[:2], (None, None))
            same = current in clip.joined or same_file(clip.stamp, stamp)
            unused.append(Frame(name, info, digest, clip.volume, clip.path, current, same))
    return unused, kept


def totals(unused, kept):
    unnamed = [entry for entry in kept if entry.reason == UNNAMED]
    sizes = [sum(entry.info.st_size for entry in entries) for entries in (unused, unnamed)]
    counts = len(unused), sizes[0], len(unnamed), sizes[1], len(kept) - len(unnamed)
    return dict(zip(FIELDS, counts))


def count(db, home):
    """Count the frames for a report. This changes nothing."""
    with opened(home) as folder:
        return totals(*find(db, home, folder))


def revision(unused, only=False):
    """Identify exactly this preview: the files, their content, the warnings and the choice."""
    state = json.dumps([bool(only), [[frame.name, frame.digest, frame.same] for frame in unused]])
    return hashlib.sha256(state.encode()).hexdigest()[:16]


def delete(folder, frame):
    info = os.stat(frame.name, dir_fd=folder, follow_symlinks=False)
    # This finds a replaced file, a link and a second name for the same picture.
    if catalog.stamp(info) != catalog.stamp(frame.info):
        raise OSError("The file changed. It was not deleted.")
    os.unlink(frame.name, dir_fd=folder)


@contextmanager
def interrupts():
    """Collect Ctrl-C instead of stopping at once, so that the report names each deleted file."""
    pressed = []
    old = signal.getsignal(signal.SIGINT)
    # Another handler or an ignored signal stays as it is. Only the main thread can set one.
    if old is not signal.default_int_handler or (
        threading.current_thread() is not threading.main_thread()
    ):
        yield pressed
        return
    signal.signal(signal.SIGINT, lambda *_: pressed.append(True))
    try:
        yield pressed
    finally:
        signal.signal(signal.SIGINT, old)


def describe_frame(home, frame, place):
    saved = datetime.datetime.fromtimestamp(frame.info.st_mtime_ns // 10**9, datetime.timezone.utc)
    current = frame.current
    return {
        "file": str(home / "previews" / frame.name),
        "bytes": frame.info.st_size,
        "saved_utc": saved.isoformat(),
        "volume": frame.volume,
        "path": frame.path,
        "current_id": current,
        "same_recording": frame.same,
        "warning": None if frame.same else MAYBE_ELSEWHERE,
        "save_command": command("reference", current, *place) if current else None,
    }


def prune(db, home, args):
    """Show the unused frames, or delete exactly the ones that the person saw."""
    approved, place = args.approved_revision, work_dir(args)
    if bool(approved) != args.apply:
        raise ValueError("Use --apply together with the --approved-revision from the preview.")
    only = ["--same-recording"] if args.same_recording else []
    preview = ["cache", "prune", "--unused-frames", *only, *place]
    with opened(home) as folder, interrupts() as pressed:
        unused, kept = find(db, home, folder)
        left = [frame for frame in unused if only and not frame.same]
        unused = [frame for frame in unused if frame.same or not only]
        code = revision(unused, only)
        if approved and approved != code:
            raise Stale(
                "The unused frames or their warnings are not those of that preview. Nothing was deleted. "
                "Look at them again: " + command(*preview)
            )
        # Everything that can fail comes before the first deletion.
        frames = [describe_frame(home, frame, place) for frame in unused]
        others, errors, gone = len(left), [], []
        for frame, row in zip(unused, frames):
            if approved and not pressed:
                try:
                    delete(folder, frame)
                    row["deleted"] = True
                    gone.append(frame)
                    continue
                except OSError as exc:
                    errors.append({"path": row["file"], "error": wording.plain(exc)})
            if approved:
                row["deleted"] = False
            left.append(frame)
        result = {
            "applied": bool(approved),
            **totals(left, kept),
            "frames": frames,
            "not_shown": others,
            "kept": [
                {"file": str(home / "previews" / k.name), "bytes": k.info.st_size, "reason": k[2]}
                for k in kept
            ],
            "clear_command": command("cache", "prune", "--max-mib", "0", *place),
        }
        try:
            result.update(catalog.cache(home))
        except OSError as exc:
            errors.append(
                {"error": "Could not count the saved pictures that are left. " + wording.plain(exc)}
            )
        result["pruned_frames"] = len(gone)
        result["pruned_bytes"] = sum(frame.info.st_size for frame in gone)
        if unused and not approved:
            result["revision"] = code
            result["apply_command"] = command(*preview, "--apply", "--approved-revision", code)
        if pressed:
            result["interrupted"] = True
            verb = "is" if len(left) == 1 else "are"
            text = f"Interrupted. {wording.count(len(left), 'unused frame')} {verb} left."
            errors.append({"error": text})
        if errors:
            result["errors"] = errors
        return result


def describe(data):
    """Say which frames no clip uses, why others stay and what comes next."""
    frames = [frame for frame in data["frames"] if frame.get("deleted", True)]
    size = sum(frame["bytes"] for frame in frames)
    verb = "Deleted" if data["applied"] else "Found"
    found = wording.count(len(frames), "saved reference frame")
    lines = [f"{verb} {found} that no listed clip uses, {size:,} bytes"]
    for frame in frames:
        state = "not in the list"
        if frame["current_id"]:
            state = "now in the list with another ID"
        if frame["warning"] and frame["current_id"]:
            state = "another version or another clip is now in the list"
        if frame["warning"] and not data["applied"]:
            state += ". The clip can still exist, see the warning"
        lines.append(f"  {frame['path']!r} on {frame['volume']!r}: {state}")
        lines.append(
            f"    saved {frame['saved_utc'][:10]}, {frame['bytes']:,} bytes, {frame['file']!r}"
        )
        if frame["save_command"] and not data["applied"]:
            lines.append(f"    For a new frame: {frame['save_command']}")
    if data["not_shown"]:
        lines.append(
            "Not shown because of --same-recording: "
            + wording.count(data["not_shown"], "other unused frame")
        )
    reasons = Counter(entry["reason"] for entry in data["kept"])
    unnamed = reasons.pop(UNNAMED, 0)
    for reason, number in reasons.items():
        lines.append(
            f"Kept {wording.count(number, 'frame')}, because it is not clear if "
            f"{'it is' if number == 1 else 'they are'} unused. {reason}"
        )
    if unnamed:
        lines.append(
            f"Kept {wording.count(unnamed, 'frame')}, {data['unnamed_frame_bytes']:,} bytes. {UNNAMED}"
        )
        lines.append(
            "  To remove them, you can only delete all saved pictures, also the frames of listed "
            f"clips: {data['clear_command']}"
        )
    if data["applied"]:
        lines.append("No recording, label or mark changed.")
    elif frames:
        warned = [frame for frame in frames if frame["warning"]]
        if warned:
            lines.append(f"Warning for {len(warned)} of these frames: {MAYBE_ELSEWHERE}")
            lines.append(
                "  A clip that a scan left out, for example with --exclude, can come back too. "
                "Scan again first."
            )
            lines.append("  To leave out these frames, add --same-recording to the preview.")
        lines.append(f"Nothing was deleted. To delete exactly these: {data['apply_command']}")
    return lines
