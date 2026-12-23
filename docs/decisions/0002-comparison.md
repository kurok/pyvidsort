# 0002 · Separate byte equality from visual evidence

Status — Accepted

## Context

Re-encodes and edits can share images while differing in sound, duration
or usable handles. DJI recordings often include a smaller LRF file.

## Decision

Use size and fingerprints to prune exact candidates, then compare bytes.
Keep aliases, protected entries and backups separate. For visual work,
pair one same-directory, same-stem LRF with one eligible original and
validate duration. Use the original if validation or reading fails. Store
timestamped features in a separate namespace for each analysis and mode.

## Alternatives and consequences

Comparing all frames or all pairs costs considerable CPU and storage.
Bounded matching can miss shifted edits, very short clips and repeated scenes.
A matching name and duration cannot prove preview provenance. An operator can
request originals explicitly. Visual similarity never authorizes deletion or
adds to exact-copy savings.

## Verification

[Aligned sampling](0035-aligned-comparison.md) adds an optional seek
strategy for exports whose keyframes land at different positions.
[Private scoring](../results/accuracy.md) counts byte errors separately from
same-picture candidates and records exclusions.

[Media tests](../../tests/test_inventory.py) include a changed middle byte, mixed
audio metadata, ambiguous previews, altered files, re-encodes and stale cache.

For [matched reviews](../development/creator-trial.md#check-both-sets-before-timing),
private single-volume JSON reports include the [library](0012-creator-library.md)
clip IDs of verified members. Derive them from the same root and scanned
stamps after the byte check. This adds no media reads or catalog state.
A file name, member length or path-based group ID alone cannot distinguish
a later replacement. The [study tests](../../tests/test_review_trial.py) check
that a new version fails to match the original decision export. Redacted
output still omits all identities.

### Independent review sets

Two folders can hold the same recordings under different clip IDs.
For the [private study](../development/creator-trial.md#check-the-media), verify
within-set byte groups first. Compare a single representative of each
verified group plus every singleton against equal lengths on the other
side. Use the existing candidate filter and full byte comparison.
A changed file, unavailable root or partial pass invalidates the check.
The [collision test](../../tests/test_review_sets.py) covers files with equal
edges and a different middle. No cross-set match grants cleanup credit.
