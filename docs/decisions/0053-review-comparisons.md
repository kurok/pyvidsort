# 0053 · Compare review workloads by group and count label conflicts

Status — Accepted

## Context

The [timed review](0037-timed-review.md) for
[#2](https://github.com/kurok/pyvidsort/issues/2) asks the reviewer to rate
each suggestion. The storage queue picks its own keeper, so it can propose
the copy that the organizer prefers. The reviewer cannot see the labels and
may rate that suggestion Useful. The report then showed no disagreement.

The scorer compared the number of exact groups, the total number of eligible
copies and two lower bounds. Groups of two and four copies passed as a match
for two groups of three. One keeper then justifies three rejections in the
first set and at most two in the second, which can favor one method.

## Decision

Report `exact_label_conflicts` for each timed pass. Count exact suggestions
whose candidate is a preferred keeper, a protected clip or a clip with a
marked moment. Use the same rule that decides which copies are eligible.
Leave the reviewer's rating, `suggestions_by_kind` and the count of wrong
suggestions unchanged. Report the count only, without names or clip IDs.

Report `eligible_copies_per_group` for each set, largest first. Include
groups with no eligible copy as zero. Require equal lists before timing and
before reporting time or resource differences. Keep the results of each pass
when existing exports do not match.

## Alternatives and consequences

Changing a Useful rating to Wrong would replace an observation with a label.
Showing the conflict during the review would reveal the labels.

Comparing group sizes alone would miss protected members, which leave fewer
eligible copies. The lists do not pair copy counts with byte lengths. The
byte total and both minimum counts in 0037 catch many of those differences,
but not all. Two sets can agree on every count while one offers a single
large copy and the other offers several that each reach the goal.
[0066](0066-review-goal-counts.md) adds counts for this case and for
sets with different numbers of groups that can meet the goal alone.

Some sets that matched earlier are now refused. The organizer finds this
after labeling, because holds decide which copies are eligible. No worksheet
or export format changes, and no media is read. Older reports lack both
fields. Reverting the change leaves private worksheets valid.

## Verification

Run `python -m unittest tests.test_observe_review tests.test_review_sets tests.test_review_trial`.
The tests use generated labels and clips. They cover each kind of conflict,
a conflicting suggestion from the real queue, groups of two and four against
two groups of three, and holds that make unequal groups comparable. The
review by an independent creator in #2 remains open.
