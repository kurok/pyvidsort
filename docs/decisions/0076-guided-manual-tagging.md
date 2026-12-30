# 0076 · Time a standalone manual tagging pass without an inference runtime

Status — Accepted

## Context

[Issue #30](https://github.com/kurok/pyvidsort/issues/30) asks how well
a creator can find footage with and without model assistance. The
[export scorer](0030-tag-trials.md) accepts a manual baseline. Collecting
it previously required a separate timer and export or a guided session
with an installed model.

## Decision

Accept `--manual-only ANSWERS` as a separate mode of `tools.observe_tags`.
Use the same bounded, ordered copies and independently prepared answers
as the paired trial. Verify clip identities and labels before the timed
stage. Reject model, policy and order arguments. Run only the manual
player, with the same timer boundaries as a manual pass in a comparison.

Score the confirmed export against the reference. Hide the temporary
copies and compare the actual offline results with the expected results
from the export. Recheck the source files and copies before returning
aggregates. Keep the existing [private publication rules](0067-private-trial-reports.md)
and optional [memory sampling](0064-measuring-trial-passes.md).

## Alternatives and consequences

Stopping a comparison halfway would leave an unfinished trial. Combining
two separate sessions later could hide changes in inputs, timing or order.
The manual report stands alone. It contains no suggestions, paired
differences or claim of time saved. Someone who has already seen the
clips may remember the answers in a later trial. Reserve fresh material
for the comparison. The organizer's private worksheet remains necessary.

## Verification

Use the [guided tagging tests](../../tests/test_observe_tags.py) to
check invalid mode combinations, changed inputs, absence of inference
and consistency with offline search. Follow the [manual procedure](../results/tagging.md#time-manual-tagging-without-a-model)
for an independent baseline. Generated input cannot satisfy the
[creator criteria](0054-unverified-closure.md).
