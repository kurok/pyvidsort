# 0066 · Match how often one copy or group can satisfy the storage goal

Status — Accepted

## Context

The review trial in [#2](https://github.com/kurok/pyvidsort/issues/2)
compares time to a storage goal. Consider three exact pairs per set, each
with one eligible copy. At a goal of 100 MiB, copies of 180, 60 and 60 MiB
give one way to finish with a single rejection. Copies of 110, 100 and
90 MiB give two. Each set offers 300 MiB and requires at least one copy and
one preferred original. Both pass the checks in
[0053](0053-review-comparisons.md).

## Decision

After excluding preferred originals, protected clips and clips with marked
moments, count eligible copies that reach the goal individually. Separately
count exact groups whose eligible bytes reach the goal in total. Include
equality at the threshold. Report the counts without clip identifiers.

Require both counts to match when checking possible holds, accepting labels
and starting a timed review. Apply the byte tolerance only to the overall
eligible totals. When scoring existing exports, keep each pass and list
the mismatched counts. Withhold paired time and resource differences.

[ADR 0080](0080-review-preflight.md) uses the same counts to check
whether a pair of folders can support a proposed goal before labeling.

## Alternatives and consequences

Matching every file size would rule out many comparable sets of camera
recordings. Counting only individual copies would miss several smaller
copies of the same original that together satisfy the goal. These two
counts still cannot measure how hard it is to recognize a shot or match all
combinations of multiple groups. Older worksheets remain readable. Scoring
them again may withhold a comparison that previously passed.

## Verification

Run `python -m unittest tests.test_label_review tests.test_review_sets tests.test_review_trial`.
Generated sets cover the example above and a 200-byte goal with two
eligible copies per group, where only the group counts differ. The checks
also cover matching holds, byte tolerance and retained per-pass results.
