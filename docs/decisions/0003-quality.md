# 0003 · Score measured technical signals separately from creative value

Status — Accepted

## Context

Exposure, apparent sharpness and motion help prioritize review. An intentional
night shot or a motionless composition can trigger the same signals as a bad take.

## Decision

Make NumPy optional. Decode small grayscale windows with FFmpeg. Store measured
features and apply explicit versioned penalties at report time. Missing motion
evidence stays unknown. Reserve recording issues for probe failures or missing
media and expose decode failures separately. Keep the default short-window
mode fast. A denser timeline is an explicit choice.

## Alternatives and consequences

A learned score would add model installation and inference costs and make
individual deductions harder to explain. Hand-tuned thresholds are sensitive
to source format, dynamic range and scene content. Compare against originals
before editing. No scoring path changes a recording.

## Verification

[Quality tests](../../tests/test_quality.py) cover dark and bright frames, sharp and
soft edges, shake versus pans, missing measurements and preview reuse.
[Private scoring](../results/accuracy.md) counts technical false positives once
per labeled clip and flag. Unknown labels or unavailable measurements
cannot earn credit for a correct negative.
