# 0072 · Show how marks cover labeled moments

Status — Accepted

## Context

[Issue #2](https://github.com/kurok/pyvidsort/issues/2) asks whether a
reviewer missed unique footage. The [timed review](0037-timed-review.md)
counts a moment as fully marked when a single saved interval covers
it. That leaves several cases together. A reviewer may have split a
moment into two adjacent selects, captured only part of it or saved
nothing in that interval.

## Decision

Keep the original single-mark score. For each labeled interval, look
only at marks on the same clip. Count a single covering mark first,
then complete coverage by several marks, then positive partial overlap.
Otherwise count no overlap. Adjacent marks leave no gap, but touching
a label at its start or end alone contributes no duration.

Return [aggregate counts](../development/creator-trial.md#check-coverage-of-important-moments)
for all labels and for those on clips outside every labeled exact group.
A set without labels has no breakdown. Do not expose clip names, IDs
or timestamps. Leave preflight, reviewed bytes, goal timing, rejection
counts and cleanup permissions unchanged.

### Moments in rescued clips

A change from Reject to a final Keep or Protected applies to a whole
clip. To [interpret a rescue](../development/creator-trial.md#check-what-a-rescued-clip-contains),
count labeled intervals on that clip and reuse their existing mark
classifications. Count all such intervals and the subset outside exact
groups separately. The validated rescue list already identifies the
clips. No new history or timestamps need to leave the scorer.

A scope without any labels yields unknown counts and coverage. With
labels in that scope, a pass with no relevant rescue yields zeros.
This avoids treating an unlabeled trial as evidence of no rescues.
Retain the original clip count, coverage scores and storage credit.
The [debrief checks](../../tests/test_observe_review.py) distinguish
missing labels from zero and keep the judgments with the reviewer.

## Alternatives and consequences

Changing the original score would make historical trials harder to
compare. Treating every overlap as a complete mark would hide gaps.
Reporting both views lets the reader distinguish a split selection
from a miss without inferring intent. A distinct recording can still
contain pictures seen elsewhere.

## Verification

The [scorer tests](../../tests/test_review_trial.py) use synthetic marks
to check the interval boundaries, exact groups and the existing score.
They provide no [independent creator evidence](0054-unverified-closure.md).
