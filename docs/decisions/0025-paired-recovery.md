# 0025 · Recover paired previews and remounted volumes

Status — Accepted

## Context

[Issue #17](https://github.com/kurok/pyvidsort/issues/17) includes failure
between companion moves, a collision on restore and a changed mount path.
Moving a master alone can leave its LRF behind. A shared stem does not
prove that a second preview is disposable. A new mount path also cannot
establish a drive's identity.

## Decision

Keep the original single-recording behavior. An explicit paired batch
can include whole-clip rejects with a known adjacent LRF only when the
same independent keeper has matching master **and** LRF contents. Both
comparisons use full file digests, distinct identities and single-link
regular files. Preserve the default for trims, unknown sidecars and
possible last copies. A requested pair that cannot be verified stops the
plan. The client never supplies a source or destination path to the
browser service.

Create separate operation directories and recovery manifests, then save
both `prepared` records in one synchronous local transaction before moving
the master. Recheck live identities, holds, reserve and both keepers for
the second move. Verify both destinations before committing both
`applied` states. A failure can leave one live and one quarantined file.
Each operation remains recoverable by ID, or restore the entire revision.
The local journal records failures when writable. Preserve the last
recoverable state on error.

Reading the keeper LRF can take long enough for the verified master
keeper to disappear. After these reads and again after verifying the
stored LRF, reopen both keepers against their frozen file stamps.
Check that each moved source name is vacant and each stored file still
matches its stamp from verification after the rename. Recheck the
pinned folders too. These checks narrow the window for external changes
without locking out other writers. A mismatch leaves both records
`prepared` for explicit recovery, even if both renames succeeded.

The independent [purge process](0010-permanent-purge.md) verifies the
paired entries, original rejection and survivor files. Only a completed
master purge makes the LRF eligible for its own review. Each removal
requires a fresh approval. A missing keeper blocks that removal. Ordinary
cleanup never acquires authority over the LRF. An LRF never counts as a
master survivor.

A restore-only invocation can use a different canonical root if the old
path is absent and device and directory inode still match. Keep the
catalog, journal key and generation unchanged. Refuse a replacement root,
a reused old path, a symlink or changed file contents. Block rebinding a
volume name while its previous journal has a pending move or purge.
Changing a mount path does not authorize new cleanup or purge.

A separate single-ID `--keep-both` restore can resolve an occupied regular
filename. Derive a sibling name from the original stem, operation ID and
extension. Record it before moving. A retry must use that target, and
purging an archived edit must verify the actual restored file. Keep the
kernel's exclusive move on every path.

## Alternatives and consequences

Two filesystem renames cannot form one atomic move. Recording both first
makes each interruption visible and recoverable. Two purge confirmations
add a step and additional reads. They prevent one approval from silently
removing a second file. A restored LRF can be used independently of a
master and can contain different material. Always check the pair before
review. Other companion formats remain protected.

The alternate path check first failed whenever the OS assigned a new
device number. The amendment below replaces that rule. Existing rows without paired IDs retain single-file behavior.
No schema change is required. Complete outstanding recoveries before
downgrading to a version unaware of paired entries or alternate targets.

## Amendment · New device number

[Issue #129](https://github.com/kurok/pyvidsort/issues/129) showed that a
new device number left no way to restore. macOS assigns the number at
connection, so it can change without any change to the drive.

`restore --at-root` now accepts a new number, at the old or a new path. It
requires the same root inode, a recovery manifest that equals the journal
entry, and the recorded inode, size, time and SHA-256 of each file. It
repeats these checks after a separate `SAME DRIVE` phrase. The saved
device number is replaced only in memory. The journal keeps the original
identity, and the catalog changes only with a later confirmed scan.

The manifest is not a proof of authority. It shows that this folder tree
took part in the operation, and the journal still decides what is restored.
An image clone passes every check. A file copy can also pass if its files
happen to get the same inode numbers. The result is a restore on the wrong
drive, never a removal, so a warning and the typed phrase are enough.
Purge does not accept a new number, because the same mistake there would
remove a file. An interrupted purge that cannot be restored stays blocked
until the old number returns.

## Verification

[Terminal tests](../../tests/test_plans.py) exercise interrupted moves, changed
survivors, conflicting paths and interrupted restore. Generated pairs
also exercise keeper loss, archive replacement and reused source names
during LRF verification, followed by recovery of the original bytes.
[Browser tests](../../tools/check_web.py)
exercise cancellation, keyboard approval, four separate restores and
UTC history. See the [native APFS trial](../results/macos-validation.md#paired-lrf-recovery)
for an actual unmount and remount of a disposable image.
