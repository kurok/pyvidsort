# 0080 · Check review sets before collecting labels

Status — Accepted

## Context

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), an organizer
needs two sets with similar opportunities to reach a storage goal.
The same total number of bytes can hide incompatible groups. Finding
out after setting up the player wastes preparation time.

## Decision

Offer [`--preflight`](../development/creator-trial.md#check-the-folders-before-labeling)
on the organizer command. Run the light scans and exact checks on
separate folders using temporary local state. Compare counts, formats,
durations and shared recordings. Check whether any possible holds
satisfy the [workload rules](0066-review-goal-counts.md) at the given
goal and tolerances.

Recheck the source versions and folder contents. On a completed
check, print aggregate counts and any mismatch reasons. Return a
nonzero status for unsuitable sets. If the check cannot complete,
withhold the report. Never identify a clip, choose a preferred
keeper or produce a worksheet in this mode.

## Alternatives and consequences

Saving a reusable pass would make old results easy to apply to
changed material. Labeling and review therefore repeat their own
checks. This costs another scan and can require reading full copies.
An organizer may skip this separate step. Technical suitability
cannot establish comparable subject matter, actual holds, review
speed or storage benefit. The command confers no cleanup authority.

## Verification

Run the [organizer tests](../../tests/test_label_review.py) with
`python -m unittest -k preflight tests.test_label_review`. Check
both suitable and unsuitable inputs, tolerance boundaries and failure
after a source change. No test requires a physical drive.
