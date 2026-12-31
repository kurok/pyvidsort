"""Rank whole recordings for a storage target. Evidence never grants write access."""

import csv
import json
import os
import shutil
from pathlib import Path

from . import catalog, evidence, library, media, needs, plans, visual, wording
from .commands import place
from .duplicates import duplicates, not_final
from .exchange import to_cell
from .options import HELP
from .resources import Budget
from .review import Stale, need, overlapping


def arguments(parser):
    parser.add_argument(
        "--list",
        action="store_true",
        help="rank candidates for storage review. Needs --volume. Each other option for this list "
        "turns it on too",
    )
    parser.add_argument("--goal", help=HELP["goal"])
    parser.add_argument(
        "--output",
        type=Path,
        help="new private .json or .csv file for this list, outside your scanned folders",
    )
    parser.add_argument(
        "--evidence",
        choices=("auto", "exact", "visual", "all"),
        help="what to check, default auto. exact compares bytes, visual also pictures, and all also "
        "picture quality. auto is like all, but only exact if this reaches the goal",
    )
    parser.add_argument("--max-bytes", type=int, help=HELP["max_bytes"].format("no limit"))
    parser.add_argument("--max-seconds", type=int, help=HELP["max_seconds"].format("no limit"))
    parser.add_argument(
        "--duty", type=int, choices=range(1, 101), metavar="1-100", help=HELP["duty"]
    )
    patterns = {
        "prefer": HELP["prefer"],
        "backup": HELP["backup"],
        "camera-original": "suggest keeping the camera originals whose path matches this pattern, "
        "before those of --prefer. Repeatable",
        "valuable-audio": "never suggest removing the clips whose path matches this pattern, "
        "because their sound matters. Repeatable",
    }
    for flag, about in patterns.items():
        parser.add_argument("--" + flag, action="append", default=[], metavar="GLOB", help=about)


def requested(args):
    return args.command == "review" and (
        args.list
        or args.goal is not None
        or args.output
        or args.evidence
        or args.prefer
        or args.backup
        or args.camera_original
        or args.valuable_audio
        or args.max_bytes is not None
        or args.max_seconds is not None
        or args.duty is not None
    )


def detail(item, data, args):
    audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    path = item["path"]
    return {
        "id": item["id"],
        "path": path,
        "bytes": item["bytes"],
        "width": item["width"],
        "height": item["height"],
        "fps": item["fps"],
        "duration": item["duration"],
        "created": item["created"],
        "camera": item["data"]["camera"],
        "rating": item["data"]["rating"],
        "choice": item["data"]["choice"],
        "container": data.get("container"),
        "audio_tracks": len(audio) if data.get("streams") else None,
        "audio_channels": [s.get("channels") for s in audio],
        "audio_languages": [s.get("tags", {}).get("language") for s in audio],
        "audio_codecs": [s.get("codec_name") for s in audio],
        "camera_original": catalog.matches(path, args.camera_original),
        "preferred": catalog.matches(path, args.prefer),
        "valuable_audio": catalog.matches(path, args.valuable_audio),
    }


AUDIO_HOLD = "user requested sound protection for this queue"


def preference(item):
    # Size and bitrate are deliberately absent. Same content can have many encodings.
    return (
        item["choice"] == "reject",
        not item["valuable_audio"],
        not item["camera_original"],
        not item["preferred"],
        -item["rating"],
        item["path"],
    )


def why(item):
    if item["valuable_audio"]:
        return "Keep the clip that you marked for valuable sound."
    if item["camera_original"]:
        return "Prefer the camera original you identified."
    if item["preferred"]:
        return "Prefer your selected folder or filename."
    if item["rating"]:
        return "The reference has a saved rating."
    return "Path order breaks a tie. Check which clip you want to keep."


def row(
    kind, item, keeper, reason, *, verified=0, review=0, evidence=None, seconds=0, conflict=False
):
    return {
        "kind": kind,
        "clip": item,
        "survivor": keeper,
        "reasons": reason,
        "verified_bytes": verified,
        "review_bytes": review,
        "evidence": evidence or [],
        "seek": seconds,
        "conflict": conflict,
    }


def arrange(assets, eligible, exact, pairs, technical, excluded):
    reserved = set()
    verified = []
    versions = []
    issues = []
    for group in exact:
        names = [group["keeper"], *group["copies"]]
        ordered = sorted([assets[n] for n in names], key=preference)
        keeper = ordered[0]
        reserved.update(names)
        if keeper["choice"] == "reject":
            for n in names:
                excluded[n] = ["unresolved keeper conflict"]
            continue
        for clip in ordered[1:]:
            if clip["path"] not in eligible or clip["valuable_audio"]:
                continue
            verified.append(
                row(
                    "exact",
                    clip,
                    keeper,
                    [
                        "Full byte comparison matched.",
                        why(keeper),
                        "Allocation and backup policy can change actual savings.",
                    ],
                    verified=clip["bytes"],
                )
            )
    for pair in sorted(pairs, key=lambda p: (-p["mean_similarity"], p["paths"])):
        paths = pair["paths"]
        if any(
            n in reserved or (n in excluded and excluded[n] != [AUDIO_HOLD]) or n not in assets
            for n in paths
        ):
            continue
        keeper, clip = sorted([assets[n] for n in paths], key=preference)
        if clip["path"] not in eligible or keeper["choice"] == "reject":
            continue
        col = paths.index(clip["path"])
        evidence = [
            {"at": x[col], "reference_at": x[1 - col], "agreement": x[2]} for x in pair["evidence"]
        ]
        reason = [
            f"{pair['matched']} sampled frames matched. Check both beginnings and endings.",
            why(keeper),
        ]
        conflict = False
        if (
            clip["audio_tracks"] != keeper["audio_tracks"]
            or clip["audio_channels"] != keeper["audio_channels"]
            or clip.get("audio_languages") != keeper.get("audio_languages")
            or clip.get("audio_codecs") != keeper.get("audio_codecs")
        ):
            conflict = True
            reason.append("Soundtrack layouts differ. Listen to all tracks before choosing.")
        if (clip["width"] or 0) * (clip["height"] or 0) > (keeper["width"] or 0) * (
            keeper["height"] or 0
        ):
            conflict = True
            reason.append("The proposed review copy has higher resolution. Compare fine detail.")
        if clip["duration"] != keeper["duration"] or clip["fps"] != keeper["fps"]:
            conflict = True
            reason.append("Duration or frame rate differs. Inspect unique content.")
        reason.append("Audio equivalence is unknown. Visual evidence cannot verify a survivor.")
        versions.append(
            row(
                "version",
                clip,
                keeper,
                reason,
                review=clip["bytes"],
                evidence=evidence,
                seconds=evidence[0]["at"],
                conflict=conflict,
            )
        )
        reserved.update(paths)
    for entry in technical:
        path = entry["path"]
        if path in reserved or path not in eligible or path in excluded or not entry["reasons"]:
            continue
        clip = assets[path]
        reason = [
            "Sampled picture concerns include " + ", ".join(entry["reasons"]) + ".",
            "Review the original sound and picture. A sample cannot justify whole-file removal.",
        ]
        issues.append(
            row(
                "technical",
                clip,
                None,
                reason,
                review=clip["bytes"],
                seconds=entry["worst_at"],
                evidence=[
                    {"at": entry["worst_at"], "score": entry["score"], "source": entry["source"]}
                ],
            )
        )
        reserved.add(path)
    key = lambda r: (-r["clip"]["bytes"], r["clip"]["path"])
    return sorted(verified, key=key) + sorted(versions, key=key) + sorted(issues, key=key)


def failures(errors):
    """Paths named in clip errors. None marks an error that ends the whole analysis."""
    return {error.get("path") for error in errors}


def compare_command(home, volume, excluded):
    """Name the command that compares the excluded clips, or None if it cannot compare any."""
    # The command has no --backup option, so it can compare a retained backup too.
    causes = (not_final(r for r in own if r != "retained backup") for own in excluded.values())
    return visual.command("duplicates", volume, *place(home)) if None in causes else None


def run(index, db, home, args, filters):
    if (
        not args.volume
        or args.offline_only
        or args.include_offline
        or args.save_as
        or args.redact
        or any(n is not None and n < 0 for n in (args.max_bytes, args.max_seconds))
    ):
        raise ValueError(
            "Use review --volume NAME --list with an online volume and nonnegative limits."
        )
    need(index, home, [args.volume], "This list needs volume {}.")
    goal = plans.size(args.goal if args.goal is not None else "0")
    budget = Budget(home, args.max_bytes, args.max_seconds, duty=args.duty or 100)
    mode = args.evidence or "auto"
    exact = duplicates(index, args.volume, budget, prefer=args.prefer, backups=args.backup)
    root = index.execute("SELECT * FROM roots WHERE name=?", (args.volume,)).fetchone()
    items = library.records(index, db, {"volume": args.volume})
    if not catalog.online(root):
        raise Stale("Volume disconnected.")
    by_path = {item["path"]: item for item in items}
    candidates = {i["path"] for i in library.records(index, db, filters)}
    excluded = dict(exact["excluded"])
    assets = {}
    untimed = {}
    for entry in index.execute(
        "SELECT path,metadata,failure FROM clips WHERE root=?", (args.volume,)
    ):
        path = entry["path"]
        item = by_path[path]
        metadata = catalog.saved_metadata(entry["metadata"]) or {}
        assets[path] = detail(item, metadata, args)
        if not assets[path]["duration"]:
            _, untimed[path] = media.missing_duration(metadata)
        for kind in library.damage(item):
            if kind not in excluded.get(path, []):
                excluded.setdefault(path, []).append(kind)
        if entry["failure"]:
            excluded.setdefault(path, []).append("unreadable media")
        if assets[path]["valuable_audio"]:
            excluded.setdefault(path, []).append(AUDIO_HOLD)
    eligible = candidates - set(excluded)
    groups = [
        g
        for g in exact["groups"]
        if not any("unreadable media" in excluded.get(p, []) for p in [g["keeper"], *g["copies"]])
    ]
    rows = arrange(assets, eligible, groups, [], [], excluded)
    verified = sum(r["verified_bytes"] for r in rows)
    target_missing = not goal or verified < goal
    pairs = []
    technical = []
    errors = exact["errors"]
    warnings = []
    reserved = {n for g in groups for n in [g["keeper"], *g["copies"]]}
    paths = sorted(
        n
        for n in assets
        if (n not in excluded or excluded[n] == [AUDIO_HOLD])
        and n not in reserved
        and assets[n]["duration"]
    )
    failed = failures(errors)
    usable = [n for n in paths if n not in failed]
    if (
        usable
        and None not in failed
        and (mode in {"visual", "all"} or mode == "auto" and target_missing)
    ):
        try:
            report = visual.similar(index, args.volume, budget, clips=usable)
            pairs = report["pairs"]
            errors.extend(report["errors"])
            warnings.extend(report["warnings"])
        except ValueError as exc:
            warnings.append(str(exc))
        matched = arrange(assets, eligible, groups, pairs, [], excluded)
        paired = {s["path"] for r in matched for s in (r["clip"], r["survivor"]) if s}
        failed = failures(errors)
        remaining = [n for n in usable if n in eligible and n not in (paired | failed)]
        if remaining and None not in failed and mode != "visual":
            try:
                from .quality import quality

                report = quality(index, args.volume, budget, samples=2, clips=remaining)
                technical = evidence.for_queue(db, by_path, report)
                errors.extend(report["errors"])
                warnings.extend(report["warnings"])
            except (ModuleNotFoundError, ValueError) as exc:
                numpy = getattr(exc, "name", None) == "numpy"
                reason = needs.extra("quality") if numpy else str(exc)
                warnings.append("Technical sampling unavailable. " + reason)
    if mode != "exact" and target_missing:
        reasons = [untimed[n] for n in eligible - reserved if n in untimed]
        for reason in sorted(set(reasons)):
            count = reasons.count(reason)
            clips = "1 clip" if count == 1 else f"{count} clips"
            warnings.append(f"No visual evidence for {clips}. {reason}")
    rows = arrange(assets, eligible, groups, pairs, technical, excluded)
    directory = Path(root["path"])
    for path in {side["path"] for r in rows for side in (r["clip"], r["survivor"]) if side}:
        with media.open_checked(directory, path, by_path[path]["stamp"]):
            pass
    if not catalog.online(root):
        raise Stale("Volume disconnected.")
    free = shutil.disk_usage(directory).free
    total_rows = len(rows)
    rows = rows[: args.limit or None]
    verified = 0
    goal_coverage = None
    for rank, r in enumerate(rows, 1):
        verified += r["verified_bytes"]
        if goal_coverage is None and 0 < goal <= verified:
            goal_coverage = {
                "rows": rank,
                "verified_bytes": verified,
                "excess_bytes": verified - goal,
            }
        r.update(
            rank=rank, free_bytes=free, goal_bytes=goal, remaining_bytes=max(0, goal - verified)
        )
    report = {
        "volume": args.volume,
        "goal_bytes": goal,
        "goal_coverage": goal_coverage,
        "free_bytes": free,
        "remaining_bytes": max(0, goal - verified),
        "verified_bytes": verified,
        "review_bytes": sum(r["review_bytes"] for r in rows),
        "queue": rows,
        "files": len(rows),
        "available_rows": total_rows,
        "excluded": excluded,
        # To compare them can need much reading, so the queue only says that it does not.
        "excluded_not_compared": len(exact["excluded"]),
        "compare_command": compare_command(home, args.volume, exact["excluded"]),
        "errors": errors,
        "warnings": warnings,
        "metrics": budget.metrics(),
        "shortfall": "Insufficient verified copies in the displayed selection. Review bytes cannot close the gap."
        if goal > verified
        else "",
    }
    if args.output:
        export(index, args.output, report)
    if args.interactive:
        report["items"] = [
            {**by_path[r["clip"]["path"]], "seek": r["seek"], "priority": r} for r in rows
        ]
    return report


def export(index, target, result):
    target = target.expanduser()
    parent = wording.real_folder(target.parent)
    if overlapping(index, parent, "Volume {} can contain the folder of the report."):
        raise Stale("Save review reports outside source roots.")
    extension = catalog.suffix(target).lower()
    if extension not in {".json", ".csv"}:
        raise ValueError("Choose a .csv or .json report.")
    with os.fdopen(
        wording.new_file(parent / target.name),
        "w",
        encoding="utf-8",
        newline="",
    ) as out:
        if extension == ".json":
            json.dump(result, out, ensure_ascii=False, allow_nan=False, indent=2)
        else:
            fields = [
                "rank",
                "kind",
                "clip",
                "survivor",
                "reasons",
                "verified_bytes",
                "review_bytes",
                "free_bytes",
                "goal_bytes",
                "remaining_bytes",
                "conflict",
                "seek",
                "evidence",
            ]
            writer = csv.DictWriter(out, fieldnames=fields)
            writer.writeheader()
            for r in result["queue"]:
                writer.writerow({k: to_cell(v) for k, v in r.items()})


def sound(clip):
    """Describe the sound of a clip. Without a light scan, nothing is known."""
    if clip["audio_tracks"] is None:
        return "sound unknown"
    tracks = [
        " ".join(
            [
                wording.count(channels, "channel") if channels else "channels unknown",
                *([wording.safe(language)] if language not in (None, "", "und") else []),
            ]
        )
        for channels, language in zip(clip["audio_channels"], clip["audio_languages"])
    ]
    return wording.count(clip["audio_tracks"], "audio track") + (
        f" ({', '.join(tracks)})" if tracks else ""
    )


def display_row(r):
    print(
        f"#{r['rank']} {wording.safe(r['kind'])} · verified {r['verified_bytes']:,} B · inspect {r['review_bytes']:,} B · gap {r['remaining_bytes']:,} B"
    )
    for label, i in (("Review", r["clip"]), ("Reference", r["survivor"])):
        if i:
            print(
                label,
                wording.safe(i["id"]),
                repr(i["path"]),
                i["bytes"],
                "B",
                i["width"],
                "×",
                i["height"],
                wording.safe(i["fps"]),
                "fps",
                i["duration"],
                "s",
                sound(i),
                repr(i["created"]),
                repr(i["camera"]),
                wording.count(i["rating"], "star"),
            )
    print("  Seek", r["seek"], "s", *map(wording.safe, r["reasons"]))


def display(data):
    print(data["free_bytes"], "bytes free · goal", data["goal_bytes"], "additional bytes")
    print(
        "Verified logical potential",
        data["verified_bytes"],
        "bytes · unverified footage to inspect",
        data["review_bytes"],
        "bytes",
    )
    if coverage := data.get("goal_coverage"):
        count = coverage["rows"]
        copies = (
            "The first exact copy totals"
            if count == 1
            else f"The first {count:,} exact copies total"
        )
        excess = coverage["excess_bytes"]
        margin = f"{excess:,} B above the goal" if excess else "meeting the goal exactly"
        print(
            f"{copies} {coverage['verified_bytes']:,} B of potential savings, "
            f"{margin}. Actual disk savings may differ."
        )
    for r in data["queue"]:
        display_row(r)
    if data["shortfall"]:
        print(data["shortfall"])
    for name, reasons in data["excluded"].items():
        print("Excluded", repr(name), ", ".join(map(wording.safe, reasons)))
    if count := data["excluded_not_compared"]:
        clips, them = ("clip was", "it") if count == 1 else ("clips were", "them")
        print(
            f"{count} excluded {clips} not compared with other files. "
            f"This list shows no copies of {them}."
        )
        if data["compare_command"]:
            print(f"To look for identical copies of {them}:", data["compare_command"])
