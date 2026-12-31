# 0075 · Count missing and extra clips in offline keyword searches

Status — Accepted

## Context

[Issue #30](https://github.com/kurok/pyvidsort/issues/30) asks whether
reviewed tags help a creator retrieve footage. A single unexpected clip
and a completely empty result both fail an exact search. The
[paired comparison](0064-measuring-trial-passes.md) shows which pass
succeeded but gives no reason for an unsuccessful search.

## Decision

In each scored pass, compare the expected and searchable sets of clips
for each distinct normalized reference keyword. Use the [existing search
rules](0030-tag-trials.md), including saved ranges. Classify each failed
query once according to whether it lost expected matches, added unexpected
matches or did both. Sum the missing and extra keyword–clip pairs
separately. Keep the exact counts and whole-clip scores unchanged.

Publish only [aggregate counts](../results/tagging.md#why-an-offline-search-failed).
A manual baseline needs no assisted export. The scripted browser check
and inference-only report provide no measures of creator accuracy.

### Compare errors across passes

For a paired report, compare the identities of missing matches and
extra matches separately. Each identity consists of a normalized
reference keyword and the labeled clip path. Count the intersection
and each method's exclusive errors. A clip can contribute to several
keywords. Repeated hits on the same clip and keyword count once.

Only the [six totals](../results/tagging.md#compare-search-errors-across-passes)
leave the scorer for this comparison. The order of the two passes
does not affect which method owns an error. Keep this field out of
standalone, scripted and inference-only results. Older reports without
it cannot reveal the overlap from the per-pass totals alone.

### Measure the effect of range keywords

A creator can fix a name or keyword on a [single shot](0082-range-label-edits.md).
To measure the effect on retrieval for [#30](https://github.com/kurok/pyvidsort/issues/30),
compare each reference word’s whole-clip result with the result
that also includes ranges in the same export. Count only newly
returned clips, separating expected matches from extras. Also
count reference searches that become exact and those that cease
to be exact. A net difference alone would hide offsetting changes.

Keep [these four totals](../results/tagging.md#how-range-keywords-change-search-results)
separate for each scored pass. Clip identity and normalized words
stay inside the scorer. The comparison changes neither whole-clip
scores nor the guided trial’s existing offline checks. It requires
no model, extra catalog scan or second copy of the media.

### Measure offline search verification separately

A tagging comparison already checks the saved catalog with the
numbered copies offline. On request, [measure that batch](../results/tagging.md#measure-the-offline-search-check)
once per catalog, including result verification. Use the existing
resource budget counters and retain only the number of reference
queries, elapsed time and CPU seconds. Do not repeat searches or
store per-keyword traces.

Preserve the [review timing boundaries](0064-measuring-trial-passes.md).
A batch includes query setup and verification and cannot measure
a person's time to find a shot. A scripted check can report cost
without providing an accuracy judgment. Existing runs without
the option omit these fields.

## Alternatives and consequences

A change in result count alone would hide one clip replacing another.
Listing failures by name would reveal private tags and paths. Comparing
sets already built from the exports requires no additional catalog,
footage reads or inference. The result depends on the reference
vocabulary and covers only the labeled clips. The guided comparison
also verifies the actual offline result sets.

## Verification

Run the [tag workflow tests](../../tests/test_tag_workflow.py). Check
empty and mixed results, repeated range tags and the sum of exact and
failed searches. The [two-catalog fixture](../development/testing.md#choose-the-checks-for-your-change)
uses generated media and an extra match on a saved range.
