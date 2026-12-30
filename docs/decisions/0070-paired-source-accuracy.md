# 0070 · Compare preview selection and originals on the same labels

Status — Accepted

## Context

[Issue #31](https://github.com/kurok/pyvidsort/issues/31) asks how often
visual matching misses a pair or technical analysis raises a false alarm,
and what detection costs. Two separate runs can have the same number of
hits on different clips. A preview can also lack the detail needed to
assess a condition that is measurable on the original.

## Decision

Offer `--compare-sources` on the [private accuracy evaluator](../results/accuracy.md#compare-previews-with-originals).
Bind one worksheet to one inventory. Check exact copies once. Run automatic
source selection and then originals only with the same sampling options
and separate temporary catalogs. Reject an incomplete pass or a changed
inventory. Keep the existing single-pass command as the default.

Count visual outcomes by unordered pair, excluding labeled byte copies.
Keep insufficient samples in the visual denominator. For each technical
condition, first report how many labeled clips are measurable by each pass.
Compare outcomes only on clips measurable by both. In each case split true
matches and false alarms by which pass reported them. Discard identities
before publication. An optional [private report](0067-private-trial-reports.md)
saves the completed aggregate. Exact errors still produce a failure exit.

Report automatic minus originals for CPU and elapsed seconds in each
analysis stage and for catalog and cache bytes. Keep the exact cost
separate. No result changes a label, a default or a cleanup decision.

[0073](0073-accuracy-stage-memory.md) adds optional sampled peaks for
each stage and differences for the two analysis stages.

## Alternatives and consequences

Subtracting totals would conceal a lost match canceled by a new hit.
Reusing cached analysis could bias the second pass. Fresh catalogs cost
additional temporary space and the OS may still cache file reads. Automatic
selection can fall back to originals, so report actual source counts.
Timing differences alone cannot establish an LRF advantage.

## Verification

Run the [paired counts tests](../../tests/test_accuracy_comparison.py)
and [evaluator tests](../../tests/test_accuracy.py) with generated media.
Check disagreements at equal totals, missing technical evidence, the
shared exact check and private publication. Leave the [creator criteria](0054-unverified-closure.md)
unchecked until an independent review supplies the observations.
