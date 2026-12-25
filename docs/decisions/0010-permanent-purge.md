# 0010 · Verify survivors and confirm permanent removal separately

Status — Accepted

## Context

[Reversible cleanup](0009-reversible-cleanup.md) preserves the master
and may create a second file. Finalizing a choice requires surrendering
Undo, and a duration estimate cannot predict free space. This extends
the local journal for [#18](https://github.com/kurok/pyvidsort/issues/18)
and the browser in [#23](https://github.com/kurok/pyvidsort/issues/23).
The [USB-backed pair trial](../results/macos-validation.md#recovery-across-a-physical-usb-reconnect)
for [#19](https://github.com/kurok/pyvidsort/issues/19) verified both
survivors after separate master and LRF approvals. Count measured free
space only on the filesystem that held the archived files.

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
A person can [close the entry](#a-file-that-is-missing-after-an-interruption)
after inspection.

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
[archive replacement test](../../tests/test_purge.py) requires a fresh approval
after the correct folder is back in place.

### Last checks before unlink

A pinned directory can still contain the verified bytes after another
process moves the directory away from its expected name. Paired checks
may read an entire second recording. Record the identity and timestamps
of the former live folder and both relevant recovery folders, along
with stamps of any verified companion, surviving pair and archived LRF.
Reopen those paths after the slower checks. Check archive holds again,
match the pinned directories to their live names and require the same
survivor and staged file before unlink. Use metadata for this short
recheck to avoid another full video read.

An exact survivor must have no current Reject decision. Apply this
rule when searching for a peer on demand as well as when verifying a
frozen keeper. A different valid candidate requires its own preview.
The LRF depends on the master keeper even after the master purge.
Recheck that decision after reading the surviving master.
On a late change preserve the staged file and recovery record. Consume
the approval and stop the batch without credit for that item.

Concurrent edits can invalidate a folder stamp even if they concern
unrelated files. A new preview is preferable to unlinking through an
unexpected folder. These checks narrow the interval for another writer.
They cannot prevent every change between verification and unlink.
Keep the drive idle and a separate backup.

See [fault and recovery tests](../results/test-history.md#changes-during-final-purge-checks)
and [native results](../results/macos-validation.md#late-hold-after-purge-staging).

### A file that is missing after an interruption

A `purging` entry without a file blocks later plans and a new root for
the volume. No evidence on the drive can show who removed the file. An
unlink by purge and a removal by another program leave the same folder.
Do not close such an entry automatically and never record it as `purged`.

`purge --close-missing` accepts one operation ID. It can only change the
journal, to the separate final state `missing`. It credits no space.
Require all of this evidence, a typed phrase in a terminal and a second
full check after the phrase:

| Evidence | What it excludes |
| --- | --- |
| The same root device and folder ID | An offline or replaced drive |
| The folder ID saved with the `purging` intent and a `recovery.json` equal to the journal | A replaced or emptied quarantine folder |
| Neither journaled name, no hold and no other file in that folder | A purge that stopped before unlink, a renamed file |
| No file with the recorded ID on the filesystem | A file moved to another folder or the Trash |
| A survivor with a fresh full digest | Closing the entry of a last copy |

macOS can look up a file ID through `/.vol`, also in folders that cannot
be listed. Permission errors count as an existing file. Other systems
walk the scanned folder and compare device, inode and size. A changed
modification time does not hide a moved file. A newer file of the same size
that reuses the inode also blocks. They cannot see a move outside that
folder, so the preview says so.
A copy or clone followed by a removal of the original is not detectable
anywhere. The typed confirmation covers this gap. Entries from earlier versions
have no saved folder ID and rely on the manifest. The manifest can block
this command. It never authorizes a move or a removal.

A keeper that moved can be replaced by another cataloged exact copy,
because nothing is removed here. Outside the quarantine folder, holds and
changed decisions on the lost file do not block closing. A paired LRF still
needs its own purge review, which reads the master keeper again. Sync the
folder before the journal write, so that a power loss does not return a file
recorded as missing.

A journal marker just before unlink was considered. It narrows the
interval but still precedes the unlink, so it proves nothing, and it adds
a slow write between the last checks and the removal.

## Alternatives and consequences

A timed purge, a reusable approval file or a generic yes flag could
discard footage after a change in the survivor or the user's intent.
Full reads of the target and potential survivors cost I/O, especially
with many equal-size files. They avoid relying on stale hashes and need
no new media index. The journal gains fields without a catalog migration.
Complete pending operations and back up local state before downgrading.
An earlier version treats a `missing` entry as pending. It blocks a new
root for that volume and the purge of a paired LRF. It also shows an Undo
button, which fails without a change.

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

A damaged journal entry blocks new plans and purges until a person
[retires it](0057-retire-damaged-entry.md).

## Verification

[Unit and service tests](../../tests/test_purge.py) cover changed and missing
survivors, holds, links, interrupted staging, replay, unrelated files and
the post-unlink gap. The [Chromium check](../../tools/check_web.py)
exercises cancellation, both trim outcomes and explicit acknowledgment.
Repeat the [Docker benchmark](../results/test-history.md#measuring-recovery-and-purge)
to measure interrupted recovery, space and CPU on disposable media.

[Cross-queue checks](../../tests/test_saved_holds.py) supplement the journal
snapshot with the latest saved intervals. An older journal may omit marks
from another ranking. Reject a purge when a Keep protects the target,
a removed range overlaps a saved reference, or the registered roots
are ambiguous. Recheck after staging and before unlink. When purging
an archived edit after Undo, evaluate the edit's own identity.
If a saved hold blocks removal of an original, Undo can still recover it.
