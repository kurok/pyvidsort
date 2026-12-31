# 0030 · Verify clip and suggestion coverage before scoring tags

Status — Accepted

For runs with selective 31B review, [ADR 0042](0042-gemma-routing.md)
adds checks for each final producer and for costs across workers.
[ADR 0043](0043-gemma-coverage.md) keeps earlier trials scoreable and
requires each reason and fingerprint to match the recorded policy.
[ADR 0045](0045-gemma-evidence.md) binds the evidence policy to the
new prompt while preserving the two earlier auto combinations.
[ADR 0046](0046-gemma-terrain.md) adds a fourth pair and checks
individual search terms on disconnected copies.
[ADR 0047](0047-gemma-combined.md) checks v5 prompt provenance for
each moment and category counts per request.
[ADR 0071](0071-tag-review-outcomes.md) counts changes between the
original proposals and the final whole-clip export after validation.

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

Use the library's normalization rules to check each accepted or corrected
term against the whole-clip keywords for that clip in the assisted export.
Otherwise an export from before review can pass all identity checks.
Dismissal leaves independent manual labels intact. Require positive
wall times and allow the assisted duration to include inference plus
review and correction time. Report the signed difference, manual minus
assisted. A separate manual-only mode needs no model records and emits
no comparison.
[ADR 0076](0076-guided-manual-tagging.md) applies this rule to a
standalone manual pass in the guided browser trial.

For each reference term, compare the expected paths with the paths
that `find --tag` would return within the export. Use the library's
`tagset` to include keywords on saved ranges in `exact_retrievals`.
Treat an omitted `ranges` field as an empty list. Keep the original
whole-clip count as `whole_clip_exact_retrievals`. A range can change
search results without changing correct, wrong or missed keyword counts
or proving that a proposal was applied.
[ADR 0075](0075-offline-search-errors.md) breaks down the failed
searches for each pass using the same reference and clip sets.

### File identity in exported tag trials

Clip IDs, names and sizes alone can miss a replacement. Compare all
available SHA-256 values for each relative path across the private
worksheet and the manual and assisted JSON exports. A nonempty value
must be 64 hexadecimal characters. Compare without regard to case.
Reject conflicting values before computing a score, even if one of
the three inputs omits the digest.

Preserve ordinary and older exports where the field is empty or absent.
Report how many clips have matching values for each pair of inputs.
This measures the coverage of supplied evidence. The scorer does no
extra media I/O, cannot certify the current contents of the source,
and emits neither hashes nor paths. The guided trial still checks the
recordings directly.

[ADR 0064](0064-measuring-trial-passes.md) adds paired exact search counts
and optional per-pass resident memory measurements to the trial reports.

### Resource measurements before human review

A fresh, complete inference pass can establish cost before a creator
reviews anything. Share the clip roster, proposal ID, completion and
metric checks between this report and the full comparison. The cost
report cannot infer manual effort or accuracy from proposal counts.
Require MLX reports to confirm process group exit and include a positive
allocation peak within the configured limit in addition to the group RSS
check in [0034](0034-runtime-memory.md). These measurements may overlap.
Keep GPU utilization unknown when unavailable. Earlier Ollama reports
do not supply MLX fields. Preserve their existing validation.

Check the model and prompt together before reporting cost, even for a
pass with no proposals. Otherwise an unrecognized model could be
treated as a legacy Ollama report and omit the MLX memory and shutdown
checks. Use the same supported combinations for cost and paired review.
Accept the original MLX prompt only for the known MLX models. The
retrieval study keeps its current-prompt requirement. This checks
internal consistency without contacting the runtime or exposing model
identifiers.

### Guided browser comparison

For [#30](https://github.com/kurok/pyvidsort/issues/30), collect reference
words in an untimed library before either reviewer pass. Keep anonymous
filenames, checksums and words in a new private worksheet. Compare the
ordered checksums before starting either method. Never send the reference
to the model or the review windows. Each pass uses a new catalog and
browser context on the same numbered copies. Reuse the existing
library's proposal, keyword, preview, approval and undo actions.

Count a reference term absent from the original proposals as a miss
even if the reviewer later adds or corrects it. Compute final keyword
errors separately. Bind every clip confirmation to the exported
revision. Undoing a dismissal can reopen a suggestion without changing
that revision. After Undo and before finishing the assisted pass, use
the library's pending filter across the full trial roster. Withdraw
confirmation for any reopened clip and return to its suggestions.
Keep the timer running through corrections and retries. If the final
check fails, leave the pass open. The scorer independently rejects
unresolved proposals.

After the timed passes, move only the disposable folder offline
and compare the paths returned for each expected keyword with that
catalog's export. A disagreement invalidates the comparison.

The guided path limits copying to eight short files and 96 MiB total.
The organizer must keep the reference private and choose an independent
reviewer. Separate sessions help avoid leaking earlier answers, although
the same person can still remember clips between timed passes. Keep
scripted timing and accuracy out of the generated control report.
The report can include measured inference costs and search verification.
The private worksheet is the only new durable artifact. This adds no
production routes or database fields.

### Corrections and uncertain saves

The browser automation driver can dismiss native prompts before a
reviewer has a chance to respond. The guided trial uses a page dialog
and awaits the choice before requesting a preview. Check the selection
again after the dialog closes. Count a normalized unchanged term as an
acceptance. This avoids inflating the number of corrections.

Treat the write and the following refresh as separate outcomes. If a
reply is lost, disable confirmation and reload the roster on request.
Keep Retry available until both the roster and selected clip reopen.
Never automatically repeat a write. Invalidate stale preview and undo
identifiers when the write outcome is unknown. Recheck pending proposals
after Undo. Keep the timer running through recovery.

Reject duplicate reference content and ambiguous evidence before
publishing measurements. Each proposal must be unique by clip and
normalized term. Require a list of committed outcomes, reject repeated
JSON keys and check supplied schema and batch fields. Older comparison
reports can omit optional provenance fields. Suppress private argument
values in usage errors.

Share current prompt, vocabulary and frame validation between the
comparison and retrieval scorers. One inference pass uses a single
picture source per clip and at most three distinct frame times.
Each proposed term occurs once per sampled time within its category
limit. Do not apply model vocabulary restrictions to a human correction.
Only the earlier MLX prompt can omit current category evidence. An
unrecognized prompt requires explicit support before scoring.

## Agent references

For an agent simulation, freeze the reference independently of the
proposals and reviewer output. Give every condition the same frames
and vocabulary. Combine labels across frames within each annotator
first, then require agreement from at least two of three annotators
for each clip and tag. Score matched, extra and missed labels against
that reference and verify full result sets with offline keyword searches
on separately staged copies. Keep agent wall time, model inference
and local replay costs distinct. Related annotators and a single pass per
condition limit the conclusions to that sample. The independent creator
evaluation remains open. See the
[blind agent comparison](../results/tagging.md#blind-agent-tag-comparison).

## Source clip retrieval

Use a separate [aggregate scorer](../../tools/evaluate_tag_retrieval.py)
when independent labels are unavailable. Bind an unreviewed proposal
list to one completed run using the clip, proposal, model, digest and
prompt. Reject partial coverage. Each clip must supply terms at three
distinct LRF times. A sample with no terms leaves no timestamp in the
proposals. In that case report an unscorable trial and keep the roster
intact. Never drop the silent sample or substitute an easier clip.

Use the middle sample as the query and only the union of first and last
sample terms as each candidate. Rank by the size of the intersection
divided by the size of the union (Jaccard similarity). Compare exact
fractions. Zero overlap is a miss. A tie at first is separate from a
unique hit. For a top-three hit the worst tied rank must be at most three.
This tests whether a clip can be identified across samples. Stable but
incorrect words can succeed and accurate common words can tie. Keep the
independently labeled evaluation and the product's keyword search unchanged.

### Measure whole-clip accuracy

For [#30](https://github.com/kurok/pyvidsort/issues/30), compare
[three sets of terms](../results/tagging.md#compare-tagging-accuracy)
against the same reference. Use the normalized clip and keyword pairs
already checked by the scorer. Compute micro-averaged precision, recall
and F1 from pooled counts. Averaging per-clip rates would give a single
tag on one clip as much weight as many terms on another.

Keep original proposals separate from the reviewed export. Keep
range matches in the retrieval measures. Precision has no denominator
when the prediction set is empty. Return null in that case. The reference
must contain at least one term, so recall and the count-based F1 remain
defined. The [scorer tests](../../tests/test_tag_workflow.py) cover empty
predictions, normalization and edits. No pair identities enter the report.

### Summarize completed trials

Keep the [terminal summary](../results/tagging.md#read-the-tagging-summary)
opt-in for manual and paired sessions. Use the same validated totals
as the JSON report after source checks, cleanup and any requested
[private publication](0067-private-trial-reports.md). Print only
aggregates on standard error so tools can still parse standard output.
Do not expose reference terms or clip names. Exclude scripted checks
to keep rehearsals separate from observations.

Show gains and losses separately. An unchanged total can hide a
regression for a particular search. Compute cost differences in one
direction, assisted minus manual. Compare sampled peaks only if both
readings exist. A session-wide peak cannot stand in for either pass.
The [focused checks](../../tests/test_observe_tags.py) use synthetic
results and leave the trial evidence requirement unchanged.

## Alternatives and consequences

Inferring coverage from the number of labels would drop clips that
produced none. A permanent experiment table would add private state to
every catalog. A bounded private report suffices for the current trial.
Earlier reports lack the needed IDs. Operators must run a fresh comparison
to score that workflow. Consistent files do not authenticate runtime
behavior, label quality or a person's timing.

## Verification

[Retrieval tests](../../tests/test_tag_retrieval.py) cover ties, zero matches,
invalid inputs, privacy and the boundary between query and candidate.
See the [paired camera run](../results/tagging.md#can-tags-find-the-source-clip).

[Suggestion tests](../../tests/test_suggestions.py) use test responses and
generated media. Check omissions, duplicates, mixed trials, stale
exports, missing timestamps, malformed input, nonfinite metrics and a
completed clip with no proposals. The [private procedure](../development/testing.md#optional-local-vision-model)
describes what still needs a real runtime and human evaluation.
[The two-catalog test](../../tests/test_tag_workflow.py) compares retrieval
counts with offline searches using two same-named generated files,
scripted responses and fixed example times. It checks both a successful
search based on range keywords alone and an extra match on the wrong clip.
[Guided checks](../../tests/test_observe_tags.py) cover changed inputs, private
file creation, cancellation, blank references and a two-pass browser
trial. [Generated MLX runs](../results/test-history.md#guided-tagging-checks)
exercise the installed models separately from independent human evidence.

[ADR 0052](0052-tag-corrections.md) adds corrections to the guided passes and
refuses an empty reference set in every report.
