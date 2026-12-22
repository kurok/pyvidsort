# 0030 · Verify clip and suggestion coverage before scoring tags

Status — Accepted

## Context

[#30](https://github.com/kurok/pyvidsort/issues/30) compares manual
and assisted searches on labeled footage. Filtering exports by filename
and checking only a model digest let incomplete trials produce scores.
The same model can run more than once. A clip can also produce no new
proposals after successful inference.

## Decision

Extend the private report from [0018](0018-local-proposals.md) with
the opaque ID of each completed clip and its newly inserted proposal
IDs. Add these entries after transaction commit, including an empty
proposal list where appropriate. Keep the existing limit of 100 clips.
Persist no additional database rows or images.

Use two fresh catalogs on the same unchanged named root. Require the
same labeled roster, clip identities and sizes in both exports. Match
the assisted report to a single complete pass with no reuse. Check
every proposal ID and its clip, terminal review state, model version,
prompt version and sampling evidence. Reject mixed or partial trials.
Validate numeric metrics before output. [0034](0034-runtime-memory.md)
adds a separate sampled peak for the runtime group. On malformed input, emit a
generic local error. Report aggregate counts and resource numbers only.

Check that every accepted or corrected term appears on the corresponding
clip in the assisted export using the library's normalization rules.
Otherwise an export from before review can pass all identity checks.
Dismissal leaves independent manual labels intact. Require positive
wall times and allow the assisted duration to include inference plus
review and correction time. Report the signed difference, manual minus
assisted. A separate manual-only mode needs no model records and emits
no comparison.

## Alternatives and consequences

Inferring coverage from the number of labels would drop clips that
produced none. A permanent experiment table would add private state to
every catalog. A bounded private report suffices for the current trial.
Earlier reports lack the needed IDs. Operators must run a fresh comparison
to score that workflow. Consistent files do not authenticate runtime
behavior, label quality or a person's timing.

## Verification

[Suggestion tests](../../test_suggestions.py) use test responses and
generated media. Check omissions, duplicates, mixed trials, stale
exports, missing timestamps, malformed input, nonfinite metrics and a
completed clip with no proposals. The [private procedure](../../TESTING.md#optional-local-vision-model)
describes what still needs a real runtime and human evaluation.
[The two-catalog test](../../test_tag_workflow.py) compares whole-clip
retrieval counts with offline searches using two same-named generated
files, scripted responses and fixed example times.
