# 0014 · Archive only reviewed keepers through verified copies

Status — Accepted

## Context

[Issue #28](https://github.com/kurok/pyvidsort/issues/28) calls for
editor handoff and archival that preserves original paths and active
references. An interrupted transfer must never replace a destination
or count as an approved source removal.

## Decision

Require an explicit whole-recording Keep from [ADR 0012](0012-creator-library.md).
Select IDs or query a saved collection, check live source identity and
companions, reject unsupported card layouts, links, active files,
overlapping trees, name collisions and inadequate space. Keep the volume
name as the first path component. The web server pins the archive root
at startup. Browser selections use IDs and revisions. A five-minute
single-use ticket and COPY confirmation cover the previewed files.

Write to exclusively created temporary files on the destination. Record
identity and expected source stamp in a private SQLite transfer log.
Check interrupted prefixes in full before appending. Hash the source and
read the completed file back. Require verified contents, current volume
identity and the [exclusive move](0011-volume-capabilities.md) for
publication. Verify the published file again. Recheck tracked successes
on resume and stop at the first failure. Record the metadata revision
with each transfer, but do not compare it on resume. A tag or a note
does not change the file. Resume still needs a current Keep and the same
clip, paths, size and source stamp. Preserve a per-attempt private
manifest. After Ctrl-C, add the unfinished file to it and print its
path. No archive path can authorize quarantine or deletion.

## Alternatives and consequences

A plain recursive copy includes unreviewed recordings and risks replacing
editor assets. Re-encoding can lose audio or metadata. Full verification
costs additional reads. A failed transfer can leave verified earlier files
and incomplete staging files. A crash before the staging identity is
journaled requires manual inspection. The archive preserves file bytes
and supported companion names without promising Finder attributes,
permissions or timestamps. A content match on one drive still requires
an independent backup.

## Verification

[Archive tests](../../tests/test_archive.py) cover same-name sources, collisions,
low space, changed partial data, successful resume, LRF copying and failed
readback. [Browser checks](../../tools/check_web.py) cover CSV download,
cancellation, typed confirmation and byte comparison. See the
[archive workflow](../guide/batch-and-exchange.md#verified-keeper-archives).
