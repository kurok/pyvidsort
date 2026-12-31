# 0013 · Separate resumable analysis from local metadata exchange

Status — Accepted

## Context

[Batch work](https://github.com/kurok/pyvidsort/issues/15) needs bounded
execution and restart. [Portable labels](https://github.com/kurok/pyvidsort/issues/26)
and [editor selects](https://github.com/kurok/pyvidsort/issues/28) must
travel without authorizing cleanup or replacing camera footage.

## Decision

Accept versioned analysis jobs with a strict allowlist of stages, root
options and budgets. Construct argument lists internally and use existing
services. Keep a job lock and checkpoint each root and stage independently
in local SQLite. Resume after inventory, matching a versioned job and
input snapshot. Reuse completed evidence only. Never resume a write.

Require a matching comparison version on visual reports. The same
fingerprints can lead to a different recommendation after an update to
[0017](0017-storage-review.md). Treat outdated or unversioned reports as
pending in status and resume. Leave unrelated checkpoints intact.

Apply metadata separately through the revision checks, protection rules
and atomic batches of [ADR 0012](0012-creator-library.md). Require explicit
application. Reject stale decisions, new imported rejections, releases of
held choices and ambiguous matches. Preserve manual keywords and selects.
Make expensive content matching optional. Keep notes and sensitive fields
out of shared tag exports by default. Use exclusive creation and require
opt-in for adjacent metadata.

Treat a private note on a saved range like any other private value. Fill
an empty note and require a merge choice when both sides have different
text. Compare notes only when the import opts in to private fields.

## Export matching ranges

Treat range keywords and text as selection options. Check each
value for empty or whitespace-only input before opening the catalog.
An unset script variable must never broaden a handoff. The
[option tests](../../tests/test_options.py) check this at the CLI boundary.

An editor may need only a few tagged shots from a long recording.
Keep the full export available. For [filtered exports](../guide/batch-and-exchange.md#export-only-matching-ranges)
in the terminal, narrow clips as before and apply [the same-range
rule](0079-same-range-search.md) to each saved range. Handles apply
after selection. Search can use a private note without copying it
to the output.

[Duration limits](0079-same-range-search.md#filter-by-shot-duration)
also apply when the creator supplies no text or keywords. A short
shot cannot qualify because the editor asked for extra handle time.

In the library, give matching shots a separate export action.
Send the indexes shown by the submitted search with the selected
clip IDs and revisions. Check that every selected clip has a nonempty
list of distinct, valid integer indexes. Refuse stale or incomplete
requests. Falling back to a full export could disclose unrelated
shots. Read timestamps and labels from the catalog, never from the
browser. Keep the existing CSV escaping and saved range order.

## Alternatives and consequences

Allowing shell fragments or serialized cleanup steps would give a job
file authority over original recordings. Automatic path relinking can
confuse renamed clips and backups. Full-content matching costs reads.
Private compressed checkpoints take extra local storage. CSV needs
formula handling. XMP support is deliberately limited to subject and
rating. Keep JSON for complete ranges.

## Verification

[Batch tests](../../tests/test_batch.py) cover interruption, offline drives,
budgets, repeated work, Unicode and invalid actions. [Exchange tests](../../tests/test_exchange.py)
cover multilingual sidecars, revision conflicts, changed paths, interrupted
imports, FFmpeg keywords, XMP and bounded handles. See the
[walkthrough](../guide/batch-and-exchange.md). The [matching export checks](../development/testing.md#local-browser-review)
also cover combined filters, malformed indexes and stale revisions.

Use the same bounded JSON reader for tag and decision interchange
and private review reports. Reject repeated field names in each object
after decoding escapes. Silently keeping the last value could override
a protection choice, label or elapsed time. This preserves the existing
schemas, file limits and CSV behavior.

For the [private trial](../development/creator-trial.md), match exact members in
[0002](0002-comparison.md) to existing decision IDs. Preserve the export
and import schemas. The external evaluator checks duplicate opportunities
before comparing times. Matching clip counts alone allowed a comparison
of 200 eligible bytes with two billion. The evaluator can still
report each review separately when the joint comparison is withheld.
Study results cannot be imported as approvals.

The [creator cost comparison](../development/creator-trial.md#record-the-cost-of-each-review)
checks the number of labeled moments as well. A mismatched pair can show
each method's totals but cannot produce a time saving or a cost delta.
Keep optional review observations separate from exact preflight metrics.
Unknown USB reads remain null and reviewed logical bytes confer no
cleanup permission. See [trial tests](../../tests/test_review_trial.py).

The optional [media comparison](../development/creator-trial.md#check-the-media)
binds the entire worksheet and both exports to the two prepared
rosters. Require agreement on clip versions even for recordings
outside duplicate groups. Withhold joint timing and resource changes
for reused recordings, different stream profiles or excessive duration
gaps. Preserve both individual observations. Earlier reports support
the narrower duplicate check and explicitly leave `media_checked`
false. The study file stays private and has no import path.
