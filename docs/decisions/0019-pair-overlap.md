# 0019 · Inspect an ordered pair without choosing a keeper

Status — Accepted

## Context

Issue #11 asks which passages two edits share. A common slate, a short
excerpt and an alternate soundtrack can all look like a second copy.
Higher bitrate can reflect a different codec or export settings.

## Decision

Use the cached ordered observations from [0005](0005-redundancy.md).
The new opt-in pair command preserves A/B argument order and caps work
at 90 seconds and 128 GiB of charged input by default. It keeps up to
eight disjoint visual runs. Check the two strongest runs on the masters
with up to eight frames per side at each boundary. Allow extensions only
for matching samples within 650 ms of that boundary, with at most 55 ms
of timestamp disagreement after applying the offset. Report unchecked
heads, gaps and tails on both timelines. Preserve an inconclusive result
for conflicting offsets, shared openings, weak coverage or short common
passages. This command creates neither marks nor storage estimates.

An optional check reads two seconds from the first original audio track
on each side of the strongest run. Compare channel layout, very low
levels and the cosine similarity of spectral magnitudes. A value below
0.7 is a warning. Matching spectra cannot verify dialogue or continuity.
Audition sends decoded PCM to a local player in A/B order. Nothing is
saved to disk by the sample player.

For the existing redundancy report this supersedes only the reference
ordering in 0005. Prefer a protected source, then a source with sound,
then longer duration. Keep stable input order on ties. A reference is a
viewing aid. A change in order can change the review identity. Existing
marks stay tied to the old evidence. No cleanup permissions change.

## Alternatives and consequences

Decoding entire recordings could refine all cuts at substantially higher
cost. The two-run limit favors long passages. Long GOPs, inserts, slates,
speed changes and missing keyframes can hide other passages. A budget
failure returns an incomplete comparison without a partial claim. Even
fully aligned clips may contain unique frames. Only the exact comparison
service establishes byte equality.

## Verification

Use `python -m unittest tests.test_overlap tests.test_redundancy` for synthetic
timestamps, generated video, conflicts, budgets and redaction. See
[the measurement notes](../results/test-history.md#ordered-pair-review).
