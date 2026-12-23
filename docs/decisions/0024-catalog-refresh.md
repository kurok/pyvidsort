# 0024 · Invalidate analysis across scans and batch restarts

Status — Accepted

## Context

A metadata refresh could leave a prior recording's visual or sound
measurements usable after a replacement with the same file statistics.
Partial traversal could skip the changed file. A resumed batch could then
reuse a previous report even if its probe had run again. A coarse clock
on a paired LRF creates the same ambiguity for visual evidence.

## Decision

`scan --force` and a confirmed root identity change invalidate probes
and all signature modes for the named volume before enumeration.
In the same transaction, increment a per-root refresh counter and mark
the scan incomplete. Include that counter in the batch reuse key.

When modification and change timestamps both fall on 10 ms boundaries,
treat that file as potentially coarse. Invalidate the clip's measurements
on rescan and disable checkpoint reuse for that volume. Re-probe the
master when its own timestamps are coarse. A coarse preview alone leaves
the master probe reusable. A known failed probe stays protected during
stat-only and interrupted retries until a successful probe or new identity.

The automatic catalog migration from version 2 to 3 adds a single
integer per root. Existing values start at zero. The earlier version 1
migration runs first when required. Decisions, tags, explicit reference
frames and recovery journals have independent lifetimes. A refresh
does not grant write access or replace survivor verification.

## Alternatives and consequences

Full content hashing at every scan would increase drive traffic. The
clock heuristic trades extra probes for fewer stale reports. It can flag
precise files by coincidence and cannot detect every preserved timestamp.
Use an explicit refresh for suspected changes. The latest macOS exFAT
trial repeated three probes while the APFS image reused all three.
The counter also invalidates pre-upgrade batch keys on first resume.

Before upgrading, stop jobs and back up the complete private work
directory. Preserve any quarantine and reconcile pending operations.
For rollback use the previous version with a matching pre-upgrade backup
only if the media and journal still correspond. Never replace a current
recovery journal with an older snapshot after a move.

## Verification

[Inventory tests](../../tests/test_inventory.py) cover migration, interrupted
refresh, failure protection and coarse master and LRF clocks.
[Batch tests](../../tests/test_batch.py) check resumed reports.
[Native checks](../results/macos-validation.md#catalog-upgrade-and-recovery)
simulate a version 2 catalog with a generated recording in quarantine.
