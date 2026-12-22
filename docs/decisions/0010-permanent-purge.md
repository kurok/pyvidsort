# 0010 · Verify survivors and confirm permanent removal separately

Status — Accepted

## Context

[Reversible cleanup](0009-reversible-cleanup.md) preserves the master
and may create a second file. Finalizing a choice requires surrendering
Undo, and a duration estimate cannot predict free space. This extends
the local journal for [#18](https://github.com/kurok/pyvidsort/issues/18)
and the browser in [#23](https://github.com/kurok/pyvidsort/issues/23).
[Physical drive validation](https://github.com/kurok/pyvidsort/issues/19)
remains open.

## Decision

Use one verifier for the interactive CLI and a dedicated loopback server.
Keep ordinary review, Apply and Restore unable to purge. Only accept
1–32 distinct operation IDs from the local journal for this volume. Derive
the permitted target paths from the operation layout. Never consume a
media-side manifest, an imported report, a directory selection or a score
as authority to delete. Never traverse or empty quarantine or system trash
recursively.

Check the live volume, scan generation, protection flags, current holds,
former path, expected file identity and full SHA-256 contents. Keep a
snapshot of the recording's mark revisions when quarantining an original.
Block removal when a mark changed, a Keep protects the recording or the
snapshot is missing. Older entries can still be restored. Before purging
a legacy original, restore, rescan, review and apply again.

| Journal state | Permitted target | Required survivor |
| --- | --- | --- |
| Applied whole-file quarantine | Original | A distinct, single-link, current catalog file on this volume with matching size and full digest |
| Applied trim | Original | The recorded live edit with matching identity and digest |
| Restored trim | Archived edit | The recorded live original with matching identity and digest |

A retained edit can lose source quality, metadata, streams and every cut
range. Show each loss and require a separate typed acknowledgment per
trimmed master. Never substitute a preview or visual match for an exact
survivor. There is no override for a lone whole recording.

A successful preview binds one five-minute, single-use approval to the
ordered records, verified files, survivors, goal and local session. The
user must type a fresh batch phrase. A blocked selection issues no
approval. A new preview replaces the previous one. A failed submission
consumes the approval. The terminal requires interactive input and output.
The browser requires authenticated same-origin requests. The optional
space goal cannot expand the selection or authorize a removal.

Under the catalog worker lock, re-read the journal and reverify each item
before acting. Save the prior state and random staging name as `purging`.
Use an exclusive rename in the pinned operation directory. Verify the
staged file again and recheck directory identity, holds and survivor and
target stamps immediately before descriptor-relative unlink. Sync the
directory and record `purged` with survivor and space measurements. Leave
other files, manifests and history in place. Stop on the first error,
log the failure when the journal is available and report unattempted items.
Earlier removals are permanent.

On restart, require exactly one verified target at the recorded or staged
name. Retry requires another preview and confirmation. An original still
present can instead be restored through Undo. An interruption between
unlink and journal completion may leave neither name. Block retry and
require inspection in this case or if both names exist. Never infer a
successful removal or credit its logical size from an absent file.

Before cancelling a staged purge for Undo, check the intended recovery
path under the same rules as the final restore. Honor an explicit
`--keep-both` destination. A late conflict must leave the pending
operation and staged name intact. Recheck the source stamp after the
destination check. Restore repeats its own checks and retains exclusive
moves because another writer can still race the operation.

After saving `purging`, recheck the volume, pinned quarantine folder
and move capability before staging the file. If the folder was replaced,
leave the original stored name intact. Recovering an interrupted purge
also requires the same archive before moving a staged file back. Keep
the final hold, identity and survivor checks before unlink. The
[archive replacement test](../../test_purge.py) requires a fresh approval
after the correct folder is back in place.

## Alternatives and consequences

A timed purge, a reusable approval file or a generic yes flag could
discard footage after a change in the survivor or the user's intent.
Full reads of the target and potential survivors cost I/O, especially
with many equal-size files. They avoid relying on stale hashes and need
no new media index. The journal gains fields without a catalog migration.
Complete pending operations and back up local state before downgrading.

Report logical bytes separately from before and after available space.
Subtract positive measured gains from the requested goal. Concurrent
filesystem writes, delayed reclamation and snapshots affect that reading.
Include the cost of the edit when measuring the full workflow.

Assume a trusted local work directory, private loopback session and
exclusive access to the volume. Filesystem operations and SQLite commits
cannot form one atomic transaction. Another writer could race a final
check. Use separate backups. Purge ends application recovery and provides
no secure erasure guarantee.

[ADR 0011](0011-volume-capabilities.md) also requires a verified macOS
exclusive rename capability before issuing or acting on purge approval.

## Verification

[Unit and service tests](../../test_purge.py) cover changed and missing
survivors, holds, links, interrupted staging, replay, unrelated files and
the post-unlink gap. The [Chromium check](../../tools/check_web.py)
exercises cancellation, both trim outcomes and explicit acknowledgment.
Repeat the [Docker benchmark](../../TESTING.md#measuring-recovery-and-purge)
to measure interrupted recovery, space and CPU on disposable media.

[Cross-queue checks](../../test_saved_holds.py) supplement the journal
snapshot with the latest saved intervals. An older journal may omit marks
from another ranking. Reject a purge when a Keep protects the target,
a removed range overlaps a saved reference, or the registered roots
are ambiguous. Recheck after staging and before unlink. When purging
an archived edit after Undo, evaluate the edit's own identity.
If a saved hold blocks removal of an original, Undo can still recover it.
