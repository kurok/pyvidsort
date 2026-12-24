# 0028 · Prefer named keeper roots in exact reports

Status — Accepted

## Context

[#8](https://github.com/kurok/pyvidsort/issues/8) asks which bytes on
one volume have verified copies elsewhere. Paths are relative to each
catalog root. Two different recordings may have the same name. Two
catalog names may also refer to the same file.

## Decision

Opt in with repeatable `duplicates --exact --keeper-volume NAME`.
Require complete current scans, online identities and disjoint roots.
Reject repeated names, overlapping paths, identical root identities and
repeated device/inode pairs among eligible candidates. Apply protection,
creator holds and backup exclusions per root. A named folder makes no
claim about the physical independence of a drive.

Load the target first. Ignore unrelated sizes from keeper roots and
stop comparing a bucket when it has no remaining target. Extend
[0002](0002-comparison.md) with ordered keeper roots, then preferred
relative globs and alphabetical ties. Compare all bytes to a target
member. Reopen matched paths against their stamps after the last bucket,
then check every root again. Omit stale groups, report partial work and
discard all groups on a disconnected root.

Qualify cross-root group IDs by target and ordered volume/path pairs.
Report a single keeper and retain any further off-target matches.
Count only other target copies. Keep ordinary single-root group IDs
and JSON fields stable. This needs no persistent index or migration.

## Alternatives and consequences

Adding up all peers would inflate savings on a full travel drive.
Keeping external evidence as a cleanup credential would let removal
of that drive break a local recovery assumption. This report has no
write authority. Review, plans, recovery and purge keep their local
survivor checks under [0010](0010-permanent-purge.md) and
[0016](0016-frozen-plans.md). Rerun after any source or mount change.
The full comparison and final stamp checks cost extra reads. The
report is a point-in-time observation, with no lock on external writers.

## Verification

[Inventory tests](../../tests/test_inventory.py) exercise scope, priority,
stale files, protections, alias rejection and budget limits. Repeat
the [sparse trial](../results/test-history.md#inventory-and-comparison-at-scale)
and the [read-only image checks](../results/macos-validation.md#read-only-keeper-images)
to exercise a disconnected preferred root and restoration of visibility.
