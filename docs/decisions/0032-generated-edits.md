# 0032 · Recognize generated edits from the local journal

Status — Accepted

## Context

Issue #5 requires excluding generated output from raw inventory. A
trimmed recording lives alongside other videos and can become the only
remaining copy after a purge. Name patterns alone can also match an
unrelated camera file.

## Decision

Read the [cleanup journal](0009-reversible-cleanup.md) for the same
catalog name, root path, device and root inode. Compare recorded output
paths and the device, inode, size and modification time saved before
publication. Skip matches before probing by default. Report their count
and logical size separately. Allow `scan --include-edits` and a boolean
`include_edits` per batch root to include them with a protection reason.
Use explicit globs for external export directories.

## Alternatives and consequences

This lookup needs no source markers, extra index, decoding or hashing.
A moved, replaced or externally changed edit can return to inventory.
A separately named root or another work directory may have no record.
File statistics can coincide. This filter is solely an inventory hint.
Never use it as recovery evidence or permission to delete. The full
verification rules in [0010](0010-permanent-purge.md) and
[0025](0025-paired-recovery.md) remain in force.

## Verification

The [trim and batch tests](../results/test-history.md#scan-after-a-generated-trim)
check zero media reads, a lookalike, a replacement, protection, stale
sessions and byte-identical restore. The [native image checks](../results/macos-validation.md#journal-reader-recheck)
repeat disconnect, space and purge scenarios with the shared reader.
