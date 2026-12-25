"""Print reports for a person that only --json gives to a script."""

from . import needs
from .commands import command, option
from .wording import count, safe

SOURCES = {"original": "original", "lrf": "LRF preview"}
FIELDS = {
    "avg_frame_rate": "frame rate",
    "audio": "sound",
    "codec_name": "video codec",
    "color_transfer": "color transfer",
    "color_primaries": "color primaries",
}


def sources(counts):
    """Say from which files the pictures come."""
    found = [count(number, SOURCES.get(name, safe(name))) for name, number in counts.items()]
    return "Sources: " + (", ".join(found) or "none")


def yes(value):
    return "yes" if value else "no"


def doctor(data):
    print("Work directory", repr(data["work_dir"]))
    print(f"  Writable: {yes(data['writable'])} · {data['free_bytes']:,} bytes free")
    for name, label in (("ffmpeg", "FFmpeg"), ("ffprobe", "ffprobe")):
        found = safe(data[name] or "missing or does not start")
        print(f"{label}: {found}")
        if data[f"{name}_available"]:
            print(f"  Reads a file that is already open: {yes(data[f'{name}_fd_input'])}")
    if data["ffmpeg_available"]:
        print(
            f"Video formats that FFmpeg can read: {data['video_decoders_count']}. --json lists them"
        )
    print("Faster visual matching with the Rust extension:", yes(data["native_visual"]))
    required = {*needs.FFMPEG, *(f"{name} fd input" for name in needs.FFMPEG)}
    for entry in data["missing"]:
        # The warnings at the end name the required programs.
        if entry["name"] not in required:
            print(
                f"Not installed: {safe(entry['name'])}. It is needed for {safe(entry['needed_for'])}."
            )
            # needs.py wrote this step, and its commands have no control characters.
            print("  " + entry["install"])


def catalog(data):
    print("Volumes:" if data["roots"] else "No volumes. Scan a folder first.")
    for root in data["roots"]:
        print(
            f"  {root['volume']!r} at {root['path']!r} · {safe(root['state'])} · "
            f"{count(root['catalog_entries'], 'clip')}, {root['logical_bytes']:,} bytes"
        )
    print("Files in the work directory:")
    for key, label in (
        ("database_bytes", "Catalog"),
        ("review_bytes", "Labels and decisions"),
        ("cleanup_bytes", "Recovery journal"),
        ("plan_bytes", "Cleanup plans"),
        ("batch_bytes", "Batch jobs"),
        ("archive_bytes", "Archives"),
        ("journal_bytes", "Database journals"),
        ("temp_bytes", "Temporary files"),
        ("cache_bytes", "Saved pictures"),
    ):
        print(f"  {label}: {data[key]:,} bytes")
    for key, label in (
        ("saved", "Saved reference frames"),
        ("unused", "Of these, frames that no listed clip uses"),
        ("unnamed", "Of these, frames whose clip is unknown"),
    ):
        if data[key + "_frames"] or key == "saved":
            print(f"{label}: {data[key + '_frames']}, {data[key + '_frame_bytes']:,} bytes")
    if data["unclear_frames"]:
        print("Of these, frames that may be in use:", data["unclear_frames"])


def quarantine(data):
    if "approved_revision" in data:
        print("Approved plan revision", safe(data["approved_revision"]))
        print(f"It is valid for {data['expires_in_seconds']} seconds. Nothing has moved yet.")
        return
    print("Plan revision", safe(data["revision"]))
    for entry in data["entries"]:
        print(safe(entry["id"]), safe(entry["state"]), repr(entry["path"]))
    if data.get("paused"):
        print("Paused. The other clips of the plan stay where they are.")
    if not data["entries"]:
        print("No operation was completed. See the reason below.")
        return
    print("This freed no space. Only a purge does.")
    print(
        "Scan the volume again. Until then, find still lists the moved clips at their old paths, "
        "and duplicates reports them as moved."
    )


def restore(data, args, place):
    entries = data["entries"]
    if args.history:
        print("Quarantine history ·", repr(data["volume"]))
    elif "applied" not in data:
        print(f"{count(len(entries), 'entry', 'entries')} that you can restore")
    else:
        done = "Nothing was restored" if args.apply else "Preview only · nothing was moved"
        print("Restored" if data["applied"] else done)
    if args.history and not entries:
        print("No entries.")
    for entry in entries:
        path = entry.get("path")
        if entry.get("damaged"):
            uid = safe(entry["id"] or "unknown ID")
            print(uid, safe(entry["state"]), repr(path or "unknown"))
            print(" ", safe(entry["damaged"]))
        else:
            print(safe(entry["id"]), safe(entry["state"]), repr(path))
        for key, label in (
            ("batch", "Plan revision"),
            ("output", "Edited copy"),
            ("archive", "Quarantine folder"),
            ("restore_target", "Restore as"),
            ("related_id", "Paired entry"),
            ("recovery_root", "Drive folder"),
        ):
            if entry.get(key):
                value = entry[key]
                print(f"  {label}", safe(value) if key in ("batch", "related_id") else repr(value))
        if entry.get("device_changed"):
            print("  The device number of the drive has changed.")
        if "recovery_folder_matches" in entry:
            fits = "matches" if entry["recovery_folder_matches"] else "does not match"
            print(f"  The recovery folder on this drive {fits} the entry.")
        for event in entry.get("events", ()):
            print(f"  {safe(event['created_utc'])} UTC {safe(event['state'])}")
    if entries and not args.history and "applied" not in data and args.at_root is None:
        words = ("restore", "ID", *option("--volume", args.volume), *place)
        print("To look at one first, put its ID in place of ID:", command(*words, "--preview"))


def suggestions(data, args, place):
    if "restored" in data:
        done = "Pending again" if data["applied"] else "Preview only · pending again after --apply"
        print(f"{done}: {count(data['restored'], 'suggestion')}")
        return
    if args.action == "clear":
        done = "Deleted" if data["applied"] else "Preview only · --apply would delete"
        print(f"{done} {count(data['proposals'], 'suggestion')} and their decisions")
        return
    rows = data["proposals"]
    if args.action != "list":
        print("Saved" if data["applied"] else "Preview only · nothing was saved")
    print(count(len(rows), "suggestion"))
    for row in rows:
        word = repr(row["label"])
        resolution = row.get("resolution", row["resolved"])
        if resolution and resolution != row["label"]:
            word += f" → {resolution!r}"
        print(safe(row["id"]), safe(row["state"]), word, repr(row["path"]))
        evidence = row["evidence"]
        if isinstance(evidence, dict) and evidence.get("model"):
            moments = ", ".join(f"{moment['at']:g}" for moment in evidence["moments"])
            print("  Model", safe(evidence["model"]), "· seen at", moments, "s")
    if data["applied"] and data.get("batch"):
        undo = command("suggestions", "undo", data["batch"], *place, "--apply")
        print("To undo:", undo)


def pair_names(paths):
    return " and ".join(map(repr, paths))


def picture(side):
    """Describe one clip of a similar pair in one line."""
    video = side["video"]
    parts = [f"{safe(side['duration'])} s"]
    if video.get("width") and video.get("height"):
        parts.append(f"{safe(video['width'])} × {safe(video['height'])}")
    if video.get("avg_frame_rate"):
        parts.append(f"{safe(video['avg_frame_rate'])} fps")
    parts += [safe(video["codec_name"])] if video.get("codec_name") else []
    if video.get("rotation"):
        parts.append(f"rotated {safe(video['rotation'])}°")
    colors = [safe(video[key]) for key in ("color_transfer", "color_primaries") if video.get(key)]
    parts += ["color " + "/".join(colors)] if colors else []
    sound = [
        " ".join(
            safe(part)
            for part in (
                track.get("codec"),
                count(track["channels"], "channel") if track.get("channels") else None,
                track.get("language") if track.get("language") != "und" else None,
            )
            if part
        )
        for track in side["audio"]
    ]
    parts.append("sound " + ", ".join(sound) if sound else "no sound")
    return " · ".join(parts)


def similar_match(pair):
    """Name two clips that look alike and the pictures that match."""
    print(f"{pair['mean_similarity']:.1%} fingerprint agreement: {pair_names(pair['paths'])}")
    print("  Pictures that match, at seconds in the first and in the second clip:")
    for first, second, agreement in pair["evidence"]:
        print(f"    {first:.2f} and {second:.2f} · {agreement:.1%}")


def similar_details(pair):
    """Describe both clips and say how they differ."""
    for path, side in zip(pair["paths"], pair["media"]):
        print(f"  {path!r}: {picture(side)}")
    differences = [FIELDS.get(field, safe(field)) for field in pair["differences"]]
    print("  Different:", ", ".join(differences) or "nothing in these details")
    print(" ", safe(pair["uncertainty"]))
