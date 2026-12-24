# 0038 · Check short edits on aligned visual candidates

Status — Accepted

## Context

In [the camera trial](../results/accuracy.md#changed-endings-on-camera-previews)
for [#31](https://github.com/kurok/pyvidsort/issues/31), an accurate
seek at 5.75 seconds missed edits confined to the last three frames of a
six-second video. Sampling every recording more often would increase
CPU cost and USB reads even when no two clips resemble one another.

## Decision

Make `duplicates --similar --check-edits` and the `check-edits` batch
stage opt-in. Reuse [aligned sampling](0035-aligned-comparison.md) and
its bounded duration neighborhood. An edit can disrupt one anchor,
including a blank frame. Allow one missing or different anchor to reach
the additional pass. Preserve weak motion matches in their existing
review group. Require every anchor to agree before retaining a strong
candidate. No visual result enters byte verification or permits cleanup.

Check each participating recording once. Pin the second pass to the
source selected for that recording. The first pass can fall back from
a missing or invalid LRF to the master. A failed second pass stays
inconclusive. Rerun with `--originals` to select masters explicitly.
Check the source and companion stamps on cache hits and fresh reads.

Use the moving video stream's duration when available. The container can
outlast its picture track on camera footage. Reject a discrepancy from
the catalog greater than one 62.5 ms sampling interval. Decode at most
eight seconds of windows per clip, plus bounded seek preroll. For longer
clips, use two seconds at the start, two near the middle and four at the
end. Shift the middle window to avoid overlap. Check timestamps and frame
durations before sampling. Keep the last real picture in each 16 Hz
interval. Reject gaps, incomplete tails and oversized output. Charge the
selected file size per probe and seek. Apply the existing pause, timeout,
reserve and duty controls, with a six-second ceiling per decode.

Summarize each 8×8 luminance grid by its mean, mean absolute deviation
and two 64-bit masks for cells more than five levels above or below
the mean. Use one step for a change to or from neutral and two for a
bright-to-dark reversal. Flag a sample at 24 steps, a mean shift of
20 levels or a contrast shift of 18 levels. These are review heuristics
on an eight-bit scale. Require consecutive differences within a single
window to report a possible edit. Isolated differences, incompatible
timelines and missing evidence remain inconclusive. Never bridge a gap.
Report up to eight ranges, retaining the final change and counting
omissions. Keep unverified audio explicit.

Use a separate versioned namespace in the existing signatures table.
Each participating clip has at most 128 samples of 18 bytes before
base64 and JSON. The key includes the source mode, file stamps, duration,
rate, feature revision and FFmpeg version. Store no decoded grids.
A forced scan invalidates existing signatures. No schema migration is
required. The new batch stage has an independent checkpoint.

## Alternatives and consequences

A single late probe has a blind interval. Exhaustive full-resolution
comparison is expensive on long footage. The bounded check spends more
CPU on plausible versions and leaves explicit gaps on long clips.
Fine detail, similar brightness patterns, fades, mismatched clocks,
unseen images and edits absent from a proxy can defeat it. Fast
movement can also produce false alarms. Review both originals before
acting. The default keyframe and aligned comparisons remain unchanged.

## Verification

[Generated controls](../results/test-history.md#aligned-comparison-and-private-accuracy)
exercise real FFmpeg decoding, LRF selection, localized edits, incomplete
evidence, redaction, caching and batch resume. The [camera measurements](../results/accuracy.md#bounded-edit-checks)
separate held-out trials from development results and record both first
and repeat costs.

[ADR 0039](0039-adaptive-sampling.md) adds a separate opt-in mode
for suspected edits between these windows. It retains the source,
timing and review safeguards described here.
