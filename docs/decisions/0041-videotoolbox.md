# 0041 · Request VideoToolbox for adaptive edit screening on macOS

Status — Accepted

## Context

[Rust matching](0040-native-visual.md) reduced signature costs, but
decoding still dominated the [adaptive check](0039-adaptive-sampling.md)
on long camera recordings. We want to reduce CPU use for [#10](https://github.com/kurok/pyvidsort/issues/10)
while keeping evidence and resource measurements comparable for
[#31](https://github.com/kurok/pyvidsort/issues/31).

## Decision

Keep software decoding as the default. On macOS, the exact environment
setting `PYVIDSORT_VIDEOTOOLBOX=1` requests VideoToolbox. Capture it
once per adaptive check. Pass the fixed input option
`-hwaccel videotoolbox` to [FFmpeg](https://ffmpeg.org/ffmpeg.html#Video-Options)
for those slices. Never pass the environment value as a decoder name.
The setting leaves aligned anchors, fixed windows, scoring, player
decoding and cleanup untouched. The Rust extension is independent.

Use the same checked descriptor and selected source, one media worker,
seek and timestamp validation, output bounds, timeout and job budgets.
A failed slice leaves its dependent pairs inconclusive. Do not retry the
read automatically or replace a failed LRF with different evidence.
Include a hint to unset the option for a software retry. Unrelated pairs
can finish. Incomplete runs cannot replace the cache with partial reports.

Record `edit_checks.decoder_request` as `software` or `videotoolbox`.
This describes the option given to FFmpeg. The application does not
measure hardware utilization. Carry only recognized values into redacted
and private evaluation summaries. Distinguish requests in the adaptive
fingerprint and batch checkpoint. Legacy software keys stay valid.
Keep a single bounded report set per volume and reuse aligned anchors
across requests. No migration is required.

## Alternatives and consequences

Selecting hardware automatically could increase peak memory, change
decoder behavior or fail on an unsupported format. Starting a second
decoder process on every error would add seeks and complicate CPU and
byte accounting. Keep the feature opt-in. Reverting to software can
require a new second pass. FFmpeg and operating system support can
vary across machines. Visual results remain advisory.

## Verification

Run the [generated and cache checks](../development/testing.md#videotoolbox-checks).
The [measurements](../results/accuracy.md#videotoolbox-on-macos) cover sampled
byte equality, known copy decisions, repeat reads and memory costs.
