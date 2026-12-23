# 0004 · Estimate reviewable intervals from sparse timelines

Status — Accepted

## Context

A clip can start with a covered camera and end with a valuable shot. The
three-window quality score can miss the transition. Full-rate decoding and
a frame index for hours of 4K footage would be expensive on a small machine.

## Decision

Offer a separate `quality --segments` pass. Decode one source at a time using
the existing preview policy. Seek in 60-second chunks with one decoder thread.
Keep keyframes at least 450 ms apart, scale to 320 × 180 and read actual
presentation timestamps. Limit each chunk to 136 frames and a 45-second timeout.
Preserve timestamps across chunk boundaries. Discard images after measuring.

Calculate evidence in four-second bins. Split whenever the next observation
is more than 1.25 seconds away. Reuse the existing penalties and allow wider
intervals for coarse motion estimates. A single observation is unknown.
Merge adjacent bins of the same state only within the gap limit. Show a
frame-count-weighted score, worst bin and the union of reasons. Timeline
features use a versioned, separate cache namespace in schema 2.

Estimate edits only for review intervals spanning at least two seconds with
at least three observations and a separate good run of at least two seconds.
Reserve half a second at each end. Multiply remaining time by average original
bytes per second. Do not count hard links, entire low-scoring recordings,
gaps, preview bytes or exact duplicate savings. The estimate assumes
replacement of the original after a successful edit at comparable bitrate.
No edit or replacement is implemented here.

## Alternatives and consequences

Fixed full-rate analysis would detect faster motion and short events but
would consume more CPU. Sparse samples can miss brief action and cannot
identify precise edit boundaries. A clip with a long keyframe interval may
yield only unknown points. Changes in global motion between keyframes are
coarse evidence. Fast shake, sharp pans, water, fog and intentional darkness
require inspection. Thresholds rank technical signals only. Review the
original with sound and check the edit in context before acting.

Variable bitrate, cut alignment, re-encoding settings, audio, metadata and
filesystem allocation affect actual savings. A second export alongside
the original consumes space. Timeline scores are never deletion permissions.

## Verification

[Segment tests](../../tests/test_segments.py) cover timed black frames after the
minute boundary, LRF and original paths, warm runs, interruptions, estimate
arithmetic, sparse samples and unchanged inputs. Use [the testing guide](../development/testing.md)
to compare aggregate results across devices.
