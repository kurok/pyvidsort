# 0009 · Confirm one recording and preserve the original for Undo

Status — Accepted

## Context

[Review marks](0008-web-review.md) describe timeline intervals. Treating a
segment delete as permission to remove a whole file could lose unique
material. Reviewers also need to see the space cost of keeping an original
available for recovery. This increment covers parts of
[#16](https://github.com/kurok/pyvidsort/issues/16),
[#17](https://github.com/kurok/pyvidsort/issues/17),
[#19](https://github.com/kurok/pyvidsort/issues/19) and
[#23](https://github.com/kurok/pyvidsort/issues/23).

## Decision

Build a shared CLI and web preview from current Trim and Delete decisions
on the ranked queue. Keep and reference intervals veto conflicting cuts.
Merge overlaps per original and compute the complement. A remaining
fragment below 100 ms blocks the recording for manual adjustment. The
preview uses logical bytes proportional to duration. Report estimated
additional space for derivative files separately. A same-drive rename
reclaims zero bytes. Skipped or blocked recordings contribute nothing.

Only a full-volume server started with `--allow-cleanup` can issue an
apply ticket. Each unguessable, session-local ticket covers a specific
recording and snapshot of decisions, expires after ten minutes and is
consumed on submission. Require same-origin authenticated JSON plus a
separate typed confirmation. The request contains no user-selected path.
Refresh after every action. Recovery-only sessions can issue restore
tickets independently of analysis. Neither session accepts purge requests.
[ADR 0010](0010-permanent-purge.md) adds a separate capability that
explicitly ends recovery for selected entries.

Use the existing catalog worker lock to serialize writes and scans.
Recheck volume, generation, marks, protection, companions, referenced
sources and space. Check again before moving. Use checked descriptors,
exclusive file creation and no-follow directory traversal. Keep a 64 MiB
safety reserve and cap the encoder's output against available space.
A preflight estimate is imperfect when bitrate or concurrent disk usage
changes. Each partial edit stages an MP4 made from the original, with
H.264 video and AAC if there is audio. Check FFmpeg success, playable
video, duration and audio presence. The resulting file uses a distinct
name, avoiding an accidental match to an old LRF. No cut is made in place.

Store SHA-256 and file identity for each object. Write recovery information
to the same-drive operation directory and commit the `prepared` state to
the local SQLite journal before moving the source. Use exclusive rename
on Darwin and Linux. Fail closed on unsupported filesystems. Move the
original first and then publish an edit if one exists. Record `applied`.
A full-range decision has no derivative. LRF companions stay untouched.
Each move is atomic but a pair of moves is not a transaction.

Undo checks the authoritative work-directory journal against both locations.
It verifies identity and content, refuses collisions, records `restoring`,
returns the original, archives any published edit and records `restored`.
Retry can finish a move interrupted on either side of a journal update.
The on-drive JSON is only a manual recovery aid. Never use it as executable
input. Restore requires the same volume identity and location. No catalog
schema migration is needed. Before downgrading, finish pending restores
and back up the work directory and quarantine with all jobs stopped.

### After the journal commit

The manifest and SQLite commit can take long enough for a drive or
folder to change. An open directory descriptor may still refer to the
old folder even after its name has been reused. Reopen both paths
from the pinned volume and compare the actual directories before
moving. Recheck move capability and require the reserve for Apply.
Recovery can still return a verified original without reserving room
for a new encode.

After recording `prepared`, check decisions, protections, references,
companions and the selected survivor again. Reopen dependencies against
their verified stamps without repeating a full read. For a paired move,
check both destinations and both survivors before moving the master.
Keep the checks between the two moves. Bind a staged edit to its checked
stamp before moving the source and again before publishing the edit.

A failed check leaves the journal available for inspection. Restore
can verify an unmoved original at its live name. This narrows the
interval for external changes. It cannot make multiple filesystem
operations atomic or protect against changes after the final check.
See [late space loss](../results/macos-validation.md#low-space-after-the-journal-commit).

## Alternatives and consequences

Permanent deletion cannot support Undo. File-level quarantine alone cannot
express a partial edit. Stream-copy cuts at arbitrary boundaries can depend
on earlier keyframes. Re-encoding costs CPU and may change color, quality,
metadata and timing. The original remains available. This assumes a trusted
local computer and exclusive access to the recordings during changes.
Concurrent external writers, failing storage and abrupt physical removal
can still require manual recovery. Journaled moves are no substitute for
a separate backup. [ADR 0011](0011-volume-capabilities.md) adds macOS volume checks.
The tested macOS exFAT and FAT32 drivers lack the required move.

## Verification

The [USB reconnect trial](../results/macos-validation.md#recovery-across-a-physical-usb-reconnect)
left a prepared operation after a successful rename. The test detached
the APFS image before physically removing the read-only USB drive.
After reconnection a fresh session restored the original from the
verified image and local journal. The image retained its device
identity. This result does not justify relaxing identity checks or
assuming durability during an active write.

[Cleanup tests](../../tests/test_cleanup.py) exercise conflicting marks, stale
tickets, volume replacement, read-only directories, companion locks,
insufficient space, interrupted moves, corruption, collisions, generated
H.264/AAC output and byte-identical restoration. The [browser check](../../tools/check_web.py)
covers cancellation, retained playback, confirmation, reload and Undo.
See [Docker Desktop](../development/testing.md#docker-desktop) for platform coverage.

[Saved mark tests](../../tests/test_saved_holds.py) verify that changing the
ranking cannot hide an earlier Keep or reference. A single-recording
preview considers the latest active decisions on the named root. It
uses relative path, device, inode, length and modification time to
recognize a protected source even when a move changed its status time.
A match can only veto an operation. Normal full identity checks still
govern authorization. The interval lookup lives for one locked preview.
Apply rebuilds it before staging and before moving. No new catalog
tables or retained media are needed.

An unresolved older decision or multiple registered roots for the same
target can block new actions. Reopen the original review to associate
legacy marks. Restore remains independent of these checks.
