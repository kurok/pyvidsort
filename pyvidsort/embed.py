"""Optional keyword export for a narrow set of tested, non-camera derivatives."""

import hashlib
import json
import os
import re
import secrets
import selectors
import shutil
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from xml.etree import ElementTree as ET

from . import archive, catalog, library, media, needs
from . import quarantine as storage
from .review import Stale

SIDECAR = "Use tags export to a JSON or XMP sidecar."
EXIF = ["exiftool", "-config", ""]


def run(args, src=None, cwd=None):
    if src:
        src.seek(0)
    try:
        with (
            subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                pass_fds=(src.fileno(),) if src else (),
            ) as proc,
            selectors.DefaultSelector() as streams,
        ):
            streams.register(proc.stdout, selectors.EVENT_READ)
            streams.register(proc.stderr, selectors.EVENT_READ)
            result = bytearray()
            timer = threading.Timer(1800, proc.kill)
            timer.start()
            try:
                while streams.get_map():
                    for stream, _ in streams.select():
                        data = os.read(stream.fd, 65536)
                        if not data:
                            streams.unregister(stream.fd)
                        elif stream.fileobj is proc.stderr or len(result) + len(data) > 4 << 20:
                            raise Stale(
                                f"Unexpected {args[0]} diagnostics or excessive metadata. {SIDECAR}"
                            )
                        else:
                            result.extend(data)
                if proc.wait():
                    raise Stale(f"{args[0]} failed or timed out. {SIDECAR}")
                return bytes(result)
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stale(f"{args[0]} failed or timed out. {SIDECAR}") from exc


def probe(src, *options):
    return [
        "ffprobe",
        "-v",
        "error",
        *options,
        "-show_data_hash",
        "sha256",
        "-protocol_whitelist",
        "fd",
        "-fd",
        str(src.fileno()),
        "fd:",
    ]


def packets(src):
    """Hash packet boundaries, timing, flags and encoded payloads without a packet index."""
    src.seek(0)
    args = probe(
        src,
        "-show_packets",
        "-show_entries",
        "packet=stream_index,pts,dts,duration,size,flags,data_hash:packet_side_data=",
        "-of",
        "compact",
    )
    digest = hashlib.sha256()
    count = 0
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(src.fileno(),)
    ) as proc:
        timer = threading.Timer(1800, proc.kill)
        timer.start()
        try:
            for line in iter(lambda: proc.stdout.readline(4096), b""):
                if not line.startswith(b"packet|") or b"data_hash=SHA256:" not in line:
                    raise Stale("Invalid packet evidence.")
                count += 1
                digest.update(line)
            if proc.wait() or not count:
                raise Stale("Cannot verify encoded media.")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
    return count, digest.hexdigest()


def attributes(src, ext, expected):
    rows = json.loads(run([*EXIF, "-a", "-G1:4", "-n", "-j", f"/dev/fd/{src.fileno()}"], src))
    if len(rows) != 1 or rows[0].get("File:FileType") != ext.upper():
        raise Stale(f"File type differs from extension. {SIDECAR}")
    required = {}
    if expected:
        words = expected if len(expected) > 1 else expected[0]
        required = (
            {"Matroska:Keywords": expected}
            if ext == "mkv"
            else {"ItemList:Keyword": ",".join(expected), "XMP-dc:Subject": words}
        )
    evidence = []
    for key, value in rows[0].items():
        # ExifTool numbers repeated fields in encounter order, which may change on rewrite.
        name = re.sub(r":Copy[0-9]+:", ":", key)
        field = name.split(":")[-1].lower()
        if name in required and value == required[name]:
            del required[name]
            continue
        if field in {
            "make",
            "model",
            "warning",
            "error",
            "subject",
            "keyword",
            "keywords",
            "hierarchicalsubject",
        }:
            raise Stale(f"Camera metadata, diagnostics or conflicting keywords. {SIDECAR}")
        if name.startswith("System:") or name in {"SourceFile", "QuickTime:MediaDataOffset"}:
            continue
        if name == "QuickTime:HandlerType" and value == "mdir":
            continue
        if name == "XMP-x:XMPToolkit" and expected and str(value).startswith("Image::ExifTool "):
            continue
        evidence.append((name, json.dumps(value, sort_keys=True)))
    if required:
        raise Stale("ExifTool readback failed.")
    return sorted(evidence)


def matroska(src, expected):
    raw = run(["mkvextract", f"/dev/fd/{src.fileno()}", "tags"], src)
    try:
        tags = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise Stale(f"Unrecognized Matroska metadata. {SIDECAR}") from exc
    global_tags = [
        tag for tag in tags if tag.find("Targets") is not None and not len(tag.find("Targets"))
    ]
    if len(global_tags) != 1:
        raise Stale(f"Unsupported Matroska tag targets. {SIDECAR}")
    group = global_tags[0]
    if expected:
        matches = [t for t in group.findall("Simple") if t.findtext("Name") == "KEYWORDS"]
        if len(matches) != 1 or matches[0].findtext("String") != ",".join(expected):
            raise Stale("Matroska keyword readback failed.")
        group.remove(matches[0])
    # Global tags can be moved past track tags. Ignore only inter-tag whitespace.
    for tag in tags:
        ET.indent(tag)
        tag.tail = None
    return sorted(ET.tostring(t) for t in tags), group


def inspect(src, ext, expected=None):
    report = json.loads(
        run(probe(src, "-show_format", "-show_streams", "-show_chapters", "-of", "json"), src)
    )
    streams = report.get("streams", [])
    fmt = report.get("format", {})
    tags = fmt.get("tags", {})
    if expected and tags.pop("KEYWORDS" if ext == "mkv" else "keywords", None) != ",".join(
        expected
    ):
        raise Stale("ffprobe keyword readback failed.")
    if (
        [s.get("codec_name") for s in streams] not in (["h264"], ["h264", "aac"])
        or any(s.get("disposition", {}).get("attached_pic") for s in streams)
        or any(
            k.lower().split(".")[-1] in {"keywords", "keyword", "make", "model", "timecode"}
            for section in [fmt, *streams]
            for k in section.get("tags", {})
        )
        or not re.fullmatch(r"Lavf\d+\.\d+\.\d+", tags.get("encoder", tags.get("ENCODER", "")))
        or streams[0].get("pix_fmt") != "yuv420p"
        or streams[0].get("color_transfer") in {"smpte2084", "arib-std-b67"}
    ):
        raise Stale(
            f"Only tested SDR FFmpeg derivatives without conflicting metadata qualify. {SIDECAR}"
        )
    for field in ("filename", "size", "bit_rate"):
        fmt.pop(field, None)
    evidence = attributes(src, ext, expected)
    mkv, group = matroska(src, expected) if ext == "mkv" else (None, None)
    return (report, evidence, mkv), group


def same_metadata(before, after):
    """Allow a padded Matroska tag target to become visible in ExifTool."""
    if before == after:
        return True
    report, old, tags = before
    if not tags or tags != after[2] or report != after[0] or len(old) != len(after[1]):
        return False

    # ExifTool 13.25 treats this unsigned integer as a NUL-terminated string.
    # mkvpropedit removes leading zero bytes. Only a blank display may change,
    # and mkvextract must still report the exact same targets on the same tags.
    key = "Matroska:TagTrackUID"
    if (key, '""') not in old:
        return False
    prior = [field for field in old if field[0] != key]
    expected = prior.copy()
    for tag in tags:
        for target in ET.fromstring(tag).findall("Targets/TrackUID"):
            text = target.text or ""
            if not re.fullmatch(r"[0-9]{1,20}", text) or not 0 < int(text) < 2**64:
                return False
            raw = int(text).to_bytes(8, "big")
            display = raw.lstrip(b"\0").split(b"\0", 1)[0].hex()
            # Numeric-looking hex can appear as a JSON number in ExifTool output.
            if re.fullmatch(r"[1-9][0-9]*(?:e[0-9]+)?", display):
                display = json.loads(display)
            value = json.dumps(display)
            prior.append((key, '""' if raw.startswith(b"\0") else value))
            expected.append((key, value))
    return sorted(prior) == old and sorted(expected) == after[1]


def write_keywords(folder, name, words, group):
    joined = ",".join(words)
    if group is not None:
        label = ET.SubElement(group, "Simple")
        ET.SubElement(label, "Name").text = "KEYWORDS"
        ET.SubElement(label, "String").text = joined
        doc = ET.Element("Tags")
        doc.append(group)
        with (folder / "tags.xml").open("xb") as f:
            ET.ElementTree(doc).write(f, encoding="utf-8")
        run(
            ["mkvpropedit", name, "--disable-language-ietf", "--tags", "global:tags.xml"],
            cwd=folder,
        )
    else:
        run(
            [
                *EXIF,
                "-overwrite_original",
                "-ItemList:Keyword=" + joined,
                "-XMP-dc:Subject=" + words[0],
                *["-XMP-dc:Subject+=" + w for w in words[1:]],
                name,
            ],
            cwd=folder,
        )


@contextmanager
def staging(dest, fd, name):
    temp = ".pyvidsort-embed-" + secrets.token_hex(16)
    os.mkdir(temp, 0o700, dir_fd=fd)
    folder = dest.directory / temp
    with storage.directory(dest, temp) as child:
        try:
            yield folder, child
        finally:
            for owned in (name, name + "_exiftool_tmp", "tags.xml"):
                if storage.info_at(child, owned):
                    os.unlink(owned, dir_fd=child)
            current = storage.info_at(fd, temp)
            if current and os.path.samestat(os.fstat(child), current):
                os.rmdir(temp, dir_fd=fd)


def publish(index, item, dest, fd, target, src, ext, words, before, group):
    name = "copy." + ext
    with staging(dest, fd, name) as (folder, child):
        src.seek(0)
        with os.fdopen(
            os.open(name, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600, dir_fd=child), "r+b"
        ) as copy:
            source_proof = archive.copy_stream(src, copy, 0)
        payload = packets(src)
        if storage.available(fd) < item["bytes"] + (4 << 20) + storage.RESERVE:
            raise Stale(f"Staging space fell below the reserve. {SIDECAR}")
        if not os.path.samestat(os.fstat(child), folder.lstat()):
            raise Stale("Staging location changed.")
        write_keywords(folder, name, words, group)
        with os.fdopen(os.open(name, os.O_RDWR | os.O_NOFOLLOW, dir_fd=child), "r+b") as staged:
            os.fsync(staged.fileno())
            after, _ = inspect(staged, ext, words)
            if not same_metadata(before, after) or packets(staged) != payload:
                raise Stale(f"Metadata or encoded packets changed. {SIDECAR}")
            proof = storage.fingerprint(staged)
            if proof[-1] == source_proof[-1]:
                raise Stale("Tag export did not change the container.")
        library.checked(index, item)
        with storage.directory(dest) as current:
            if not os.path.samestat(os.fstat(current), os.fstat(fd)):
                raise Stale("Destination changed.")
            storage.verify(child, name, proof)
            storage.move(child, name, fd, target.name)
            storage.verify(fd, target.name, proof)
        return {
            "applied": True,
            "packets": payload[0],
            "output_bytes": proof[2],
            "sha256": proof[-1],
        }


def execute(index, db, home, args):
    if (
        not args.input
        or not args.output
        or args.clip
        or args.collection
        or args.format
        or args.adjacent
        or args.private
        or args.portable
        or args.xmp
        or args.merge
        or args.match_by_content
        or args.redact
    ):
        raise ValueError("Specify tags embed CLIP --output NEW_FILE and --preview or --apply.")
    items = library.records(index, db, {"volume": args.volume}, [args.input])
    if len(items) != 1:
        raise Stale("Choose one current online clip.")
    item = items[0]
    library.check_readable(item)
    words = library.keywords(item["data"]["keywords"])
    if (
        not words
        or any("," in w or ";" in w for w in words)
        or len(",".join(words).encode()) > 4096
    ):
        raise Stale(
            f"Supply approved clip keywords up to 4096 bytes without commas or semicolons. {SIDECAR}"
        )
    target = args.output.expanduser()
    ext = catalog.suffix(item["path"]).lower().lstrip(".")
    if (
        item["protections"]
        or ext not in ("mov", "mp4", "mkv")
        or catalog.suffix(target).lower() != "." + ext
    ):
        raise Stale(f"Choose a standalone derivative and the same extension. {SIDECAR}")
    for tool in ["exiftool", "ffprobe"] + (["mkvpropedit", "mkvextract"] if ext == "mkv" else []):
        if not shutil.which(tool):
            step = needs.program(tool) if tool == "ffprobe" else needs.optional(tool)
            advice = f"{SIDECAR} Or install the program. {step}"
            raise Stale(f"Missing {tool}. {advice}")
    dest = archive.destination(index, home, target.parent)
    root = library.checked(index, item)
    with (
        storage.directory(dest) as fd,
        media.open_checked(Path(root["path"]), item["path"], item["stamp"]) as src,
    ):
        needed = 2 * item["bytes"] + (4 << 20) + storage.RESERVE
        if storage.info_at(fd, target.name) or os.fstat(src.fileno()).st_nlink != 1:
            raise Stale("Destination exists or source is linked.")
        if storage.available(fd) < needed:
            raise Stale(f"Insufficient staging space including reserve. {SIDECAR}")
        before, group = inspect(src, ext)
        result = {
            "applied": False,
            "output": str(target),
            "keywords": words,
            "required_bytes": needed,
            "streams": [s["codec_name"] for s in before[0]["streams"]],
            "ranges_omitted": len(item["data"]["ranges"]),
        }
        if args.apply:
            result.update(publish(index, item, dest, fd, target, src, ext, words, before, group))
        return result
