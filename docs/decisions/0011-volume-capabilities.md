# 0011 · Verify macOS exclusive rename support before staging

Status — Accepted

## Context

[Issue #19](https://github.com/kurok/pyvidsort/issues/19) requires testing
[recovery](0009-reversible-cleanup.md) and [purge](0010-permanent-purge.md)
on nearly full removable filesystems. On the tested macOS exFAT image,
ordinary renames succeeded but `renameatx_np(RENAME_EXCL)` returned
`ENOTSUP`. Discovering this after encoding consumed space and left a
prepared operation even though the original remained in place. A purge of
the archived derivative after Undo also stopped at its exclusive move.

## Decision

Keep read-only scanning and evidence available. Reject read-only mounts for
moves. On Darwin, use `fgetattrlist` on a pinned volume directory and read
`ATTR_VOL_CAPABILITIES`. Require the interface bit `VOL_CAP_INT_RENAME_EXCL`
in both the capability and validity masks. Fail closed on a missing API,
an incomplete reply, an error or an unknown flag. Check during plan creation
and execution before allocating a staging file. Check purge eligibility
before issuing approval and again during execution. Keep the kernel
exclusive rename on every actual move. Linux retains its no-replace syscall.

Before Undo moves a file, require the same capability. If all media are
already in the verified final locations, allow journal reconciliation
without a move. Never infer success from an absent object. A submitted
cleanup ticket is consumed even when checking the volume fails. Reconnect
and obtain a fresh preview before retrying. No schema migration is needed.

## Alternatives and consequences

A separate existence check followed by a replacing rename introduces a
race that can overwrite a new file. Copy and unlink needs extra space and
breaks the same-volume recovery protocol. A filesystem-name allowlist
would miss differences between drivers. Capability checking avoids those
assumptions but can conservatively block a driver that omits the flag.
An exFAT write workflow needs a separately reviewed recovery design.

## Verification

[Unit tests](../../tests/test_cleanup.py) exercise valid, unsupported, unknown
and failed queries, an offline approval and rejection before staging.
[Purge tests](../../tests/test_purge.py) check that a lost capability preserves
the recoverable state. [Native validation](../results/macos-validation.md) covers
ordinary local storage, read-only remounts, low space, interrupted APFS
moves and the exFAT limitation. A clean image unmount cannot establish
power-loss durability or behavior after a real USB disconnect.

On the [nearly full FAT32 volume](../results/macos-validation.md#nearly-full-physical-usb-volume)
the capability check blocked cleanup before staging even with a
verified duplicate. A separate USB-backed APFS image reached the
free-space checks both before and after journal commit. Keep the
capability and capacity checks separate. Available space alone
cannot authorize an exclusive move.
