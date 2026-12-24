# 0005 · Detect repeated sequences with sparse visual fingerprints

Status — Accepted

## Context

A short edit can reuse only the middle of a longer take. Whole-clip duration
filters miss it. A long pause can also occupy significant space without
replaying anything. [Issue 11](https://github.com/kurok/pyvidsort/issues/11)
calls for approximate alignment and evidence about what remains outside it.
A creator working from removable media needs a small local catalog and a
way to check both recordings before making a decision.

## Decision

Make `redundancy` an opt-in pass using the selection and identity checks in
[0002](0002-comparison.md) and the sparse keyframe decoder in
[0004](0004-segments.md). Decode one source at a time. Divide each 320 × 180
luma image into 16 × 12 cells. Store 192 relative brightness bits and 356
horizontal and vertical edge signs. Reject low-contrast or textureless images.
Each usable observation costs 69 packed bytes, 92 base64 characters plus
timestamp and JSON framing. Persist no frames. Cache entries use
`redundancy:auto` or `redundancy:original` in schema 2, keyed by extraction
version, FFmpeg, chunk size, identity, preview information and duration.
Changing the matching policy requires no resampling or schema migration.

1. Use moving samples as anchors. Partition selected bits into ten 14-bit
   keys. Each in-memory bucket retains the latest 32 observations. Count
   evictions in `bucket_evictions`. Vote for a half-second offset when the
   full fingerprints differ by at most 13%. Require four votes. Verify up to
   128 offsets per input clip. Exceeding this limit produces a partial report
   with `dropped_offsets`. The buckets and votes are discarded after matching.
2. Align ordered observations within 360 ms of the proposed offset. Allow
   at most 16% bit disagreement per hit and 10% on average. Require seven
   hits over at least six seconds on both sides. Split at gaps above 1.25 s.
   Shifting the alignment by three samples in both directions must increase
   mean disagreement by at least five percentage points. This reduces false
   matches from a stationary camera. Within-file matches may never overlap.
3. Prefer longer, stronger matches. Reserve both sides of each accepted
   match and discard intersecting candidates. Show gaps outside these
   intervals, including unmatched heads and tails. The original reference
   ordering by protection, bitrate and duration was replaced by
   [0019](0019-pair-overlap.md). No reference is an automatic keeper.
4. Report low-change holds separately. Require at least ten seconds with
   at most 10% change between adjacent observations and 14% drift from the
   first. Omit holds overlapping either side of an accepted match.
5. Estimate only the review side at its own average byte rate after leaving
   0.5 s at each end of a repeat or 3 s at each end of a hold. Exclude
   protected targets and matches where only the review side has audio.
   Presence of an audio stream says nothing about its contents. Never
   change media or combine these totals with other commands.

## Alternatives and consequences

Comparing every frame pair would scale poorly. Storing thumbnails or dense
embeddings would increase the private catalog and require more decoding.
A sparse sequence tolerates many brightness changes and trims, but can miss
short shots, speed ramps, reframing, low-contrast scenes and small subjects.
Memory still grows with the selected observations. Bucket eviction and
greedy overlap suppression can hide valid matches, particularly a third
version of the same scene. Rerun with two explicit paths for focused review.

Repeated titles, shared backgrounds and intentionally locked-off shots need
human inspection. Agreement is a fraction of matching bits. It cannot prove
equality, identify the best version or preserve a grade, dialogue or music.
Byte estimates assume replacement at a similar bitrate. Keeping the source
and an additional export consumes more space.

## Verification

Use [the generated test cases](../../tests/test_redundancy.py) and the
[benchmark guide](../results/test-history.md#redundancy-detection) to check edited
offsets, unobserved gaps, budget stops, cache reuse and unchanged inputs.
Run the full suite to recheck whole-clip comparisons after changes to shared
feature collection.
