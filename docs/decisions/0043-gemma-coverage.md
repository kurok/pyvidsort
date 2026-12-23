# 0043 · Recheck incomplete descriptions even when E4B agrees across frames

Status — Accepted

[ADR 0045](0045-gemma-evidence.md) uses these same rules with a
different prompt on both workers. The v2 combination described here
remains available for earlier catalogs and comparisons.

## Context

The [first selective review trial](../guide/local-tags.md#selective-review-results)
for [#30](https://github.com/kurok/pyvidsort/issues/30) left ten clips
with E4B. Their labels agreed across pictures, yet missed 30 of 85
reference pairs. Thirteen omissions concerned framing or viewpoint.
The model supplies no calibrated confidence value. We need to identify
likely gaps without adding speculative tags or decoding more frames.

## Decision

Default `gemma4-auto` jobs to `clip-coverage-v2`. Keep
`--auto-policy clip-disagreement-v1` available to reproduce earlier
results, reuse earlier completions and limit additional 31B work.
Preserve the four
[original checks](0042-gemma-routing.md) and their order. Only when
none fires, combine distinct E4B terms across the sampled pictures and
take the first matching check below.

1. `sparse_context` applies with at most five distinct terms and either
   at least one action or a setting list containing only `indoors`
   and/or `outdoors`. A specific setting can be sufficient for a quiet
   scene with few labels.
2. `motion_scale_only` applies when an action is walking, running,
   swimming, cycling, flying, sailing, driving, hiking, skiing or surfing
   and every shot term is `wide shot`, `medium shot` or `close up`.
   A scale describes how much of the scene is visible. The second
   opinion can also identify perspective.

These cues only select clips. Never infer that a cyclist implies a
visible bicycle or that motion implies a point-of-view shot. Retain
the entire final answer from one producer, including an empty one.
Keep the original prompts, limits, checked replay, shutdown order,
per-clip transactions and explicit keyword review from
[ADR 0042](0042-gemma-routing.md).

The policy forms part of the existing auto fingerprint. Changing it
invalidates earlier auto completions once, without evicting cached
pictures or changing single-model identities. The [trial scorers](0030-tag-trials.md)
recompute the fingerprint with the recorded policy and require matching
proposal evidence. Accept archived `clip-disagreement-v1` reports only
with their original reasons. A coverage reason must appear alone and
only in v2. A report can establish consistency without proving that
the model saw every relevant detail.

## Alternatives and consequences

Sending every stable scene to 31B would duplicate E4B work even on
detailed descriptions. Automatically adding related keywords could
create false matches. The two rules use the labels already in memory.
They can still miss detailed but incomplete descriptions and can prompt
unnecessary review. Every additional clip costs another pass over its
sampled pictures. Choose the standalone model when appropriate.

## Verification

Use [synthetic routing and archived-report tests](../development/testing.md#selective-gemma-checks)
to check the five-term boundary, precedence, cache migration, failed
handoff and invalid evidence. Freeze the rule before scoring new clips.
Report [the general comparison and the separate targeted check](../guide/local-tags.md#checking-stable-e4b-labels)
independently, including recovered and lost reference terms, extra
suggestions, exact offline queries, CPU, wall time and peak memory.
