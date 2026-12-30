# 0067 · Save completed creator trials without replacing a report

Status — Accepted

## Context

The lookup in [0063](0063-creator-trial-evidence.md) can save a result
privately. For timed reviews and tagging comparisons, redirecting stdout
to a file can erase a previous measurement before the reviewer starts.
A filename collision at the end should leave both results recoverable.

## Decision

Use one optional `--report PATH` for the three guided trials. The tagging
tool accepts it for comparison and scripted checks only. A tag worksheet
contains private answers and has its own separate creation step.
[0070](0070-paired-source-accuracy.md) extends the same publication
rules to aggregate accuracy scores.

Before opening a trial, check that the destination is new and outside the
checkout and the source folders. Keep its directory open. After temporary
cleanup and any optional debrief, verify the source folder paths and
identities again. Share the [organizer's exclusive publication procedure](0037-timed-review.md#independent-organizer)
across the three commands. Write the same aggregate JSON that goes to
stdout, with owner-only permissions requested. Retain scripted markers,
misses and incomplete goals.

Send the local server's generic request interruption message to stderr.
A late request can finish while the same process writes a JSON result.
Keep both the source path and session token out of diagnostics.

Canceling a trial publishes nothing. A publication error after completion
prints the aggregate to stdout and returns a failure status. No trial can
change labels, authorize cleanup or verify an
[independent observation](0054-unverified-closure.md) by saving a report.

## Alternatives and consequences

Always saving would retain results without consent. Replacing a previous
report could lose a unique observation. Staging and linking a new file
requires hard-link support. Keep reports private even though they contain
aggregate results. The reviewer still decides what to share.

## Verification

Run the [trial report tests](../../tests/test_trial_report.py) and the
[generated review](../development/creator-trial.md#save-a-private-trial-report).
The saved report must match stdout. Checks cover cancellation, a replaced
input directory, an occupied output name, skipped answers and completed
feedback. No model or physical drive is required for the review example.
