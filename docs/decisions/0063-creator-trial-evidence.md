# 0063 · Keep creator feedback separate from timed measurements

Status — Accepted

## Context

Five criteria across #2, #30 and #31 still need independent observations.
A mismatched worksheet can waste the reviewer's time. One earlier lookup
ended without a report. The timed player measures work and resource use,
but those numbers cannot tell us whether a creator found the help worthwhile.

## Decision

Offer three independent options in the checkout tools. They work with local
copies, without a physical USB device or a change to the application catalog.

- Before a tagging session, `observe_tags --verify-labels` compares the
  numbered worksheet with the ordered clip contents. It checks the source
  stamps again after reading. It reports counts only. The actual comparison
  repeats its own checks under [0030](0030-tag-trials.md).
- After a lookup, `observe_lookup --report` saves the same aggregate JSON
  printed on stdout, including the scripted flag and unsuccessful choices.
  Keep the directory open across the trial and publish only after temporary
  cleanup succeeds. Reuse the [worksheet publication rules](0037-timed-review.md#independent-organizer)
  for exclusive creation outside the checkout and source folders. If the name
  becomes unavailable, preserve the finished observation on stdout and exit
  with an error.
- After both timed passes, `observe_review --debrief` shows the measured
  costs and asks the reviewer three optional questions. The terminal accepts
  fixed choices for value, surprises and the preferred default. Omit skipped
  answers. Keep the responses separate from ratings, verified goals, timings
  and resource differences. Scripted sessions cannot submit this feedback.

[0067](0067-private-trial-reports.md) extends private report saving to
timed review and tagging comparisons and rechecks source folder identities.

### Summarize a completed lookup

Closing the trial removes the browser result. On request,
[repeat the outcome in the terminal](../development/creator-trial.md#read-the-result-after-closing-the-window)
after the trial completes. Distinguish the wrong recording from
the right recording played outside the intended range. For the
current replay check, a measured delay means it observed a frame,
including when the rounded delay is zero. Without an observed
frame there is no evidence of a seek outside the range.

Use only the aggregate result and the fixed list of aids. Keep
search and replay times separate. Mark scripted rehearsals. Send
the optional summary to standard error. Preserve the JSON format,
explicit finish step and [private report rules](0067-private-trial-reports.md).

### Check keyword coverage

For [#30](https://github.com/kurok/pyvidsort/issues/30), an exact
retrieval can still leave the entire library in view. Let the organizer
[inspect coverage](../results/tagging.md#check-which-keywords-can-narrow-a-search)
during label verification. Count each normalized clip and keyword
pair once. Divide the vocabulary into terms present on one clip, on
several but fewer than all, and on every clip. Count clips with at
least one unique term separately. Several unique terms can identify
the same clip.

Count every clip whose full set matches another, including empty sets.
Omit identities, words, per-clip counts and hashes. Return the extra
counts only on request and after the usual source checks. Do not set
a minimum diversity threshold. Broad terms and empty clips are valid
test cases. [Verification tests](../../tests/test_observe_tags.py)
keep this diagnostic separate from the [trial scores](0030-tag-trials.md).

### Review outcomes before feedback

For [#2](https://github.com/kurok/pyvidsort/issues/2), show the outcomes
of each review next to its costs before asking whether assistance was
worthwhile. Use the scored aggregates after the [timed passes](0037-timed-review.md)
and the final source checks. Explain shortfalls and uncredited rejections
even when the total appears to meet the goal. Treat protected rejections
as a subset of uncredited ones. Distinguish partial marks from no overlap
using [the existing coverage rules](0072-review-moment-coverage.md).

Display only the differences the scorer supplies. An incomplete pass
cannot establish a time saving. Missing labels and unreadable counters
give no evidence of zero misses or zero reads. Avoid computing a winner
from these quantities. Only the reviewer can judge the trade-off.

Keep the summary on the terminal. Displaying it leaves the scored JSON
unchanged. No clip or label details enter the browser through this step
and no answer changes a result.

### Cost per reviewed GiB

Two reviews may identify different amounts of eligible footage. Report
[CPU and catalog costs per reviewed GiB](../development/creator-trial.md#compare-costs-per-reviewed-gib)
when a pass supplies resource measurements. Reuse the bytes credited
by the scorer, including partial progress. A target or a raw sum of
rejections would give credit for work the reviewer did not establish.
Leave both rates unknown with zero credit.

Retain raw totals and the existing comparison rules. Final catalog
size includes the initial catalog and cannot measure incremental
growth. The rates describe one pass. They cannot establish a time
saving, change a default or authorize a cleanup.

## Alternatives and consequences

Shell redirection can truncate an earlier result before a trial starts.
Exclusive publication needs a directory on a filesystem that supports hard
links. The report is optional. Checking labels costs one extra bounded read
of the selected clips and cannot establish that a person labeled them well.

Asking during playback would alter the measured time. Free text could expose
private details. Fixed choices limit nuance, so keep any extra notes private.
Missing USB counters remain unknown. Reviewed bytes are potential savings.
No response changes cleanup permission, defaults or the status of the
[unverified criteria](0054-unverified-closure.md).

## Verification

Use generated data in [the lookup tests](../../tests/test_lookup.py),
[the label checks](../../tests/test_observe_tags.py) and
[the debrief tests](../../tests/test_observe_review.py). Check a late
filename collision, a reordered set and a skipped response. Run
`python -m tools.observe_lookup --check --report "$trial/lookup.json"`
with a fresh name in a private directory and verify that the saved report
matches stdout and includes `scripted: true`.
For the terminal summary, use the [focused debrief checks](../development/testing.md#choose-the-checks-for-your-change)
with synthetic totals. Verify an incomplete goal and a missing counter.
