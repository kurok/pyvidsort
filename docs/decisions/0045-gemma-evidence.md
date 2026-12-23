# 0045 · Ask both Gemma workers for search terms supported by the picture

Status — Accepted

[ADR 0046](0046-gemma-terrain.md) extends prompt selection to v4.
Existing v3 reports and cached predictions retain their meaning.

## Context

In [the worker comparison](../guide/local-tags.md#worker-cpu-and-shutdown),
the same proposals reappeared across all successful runs. Some missed
the main subject or the scale of the shot. Other proposals inferred an
activity from its surroundings. Once accepted, an extra term can bring
the wrong clip into every matching search, even when every expected
clip is present.

## Decision

Make `clip-evidence-v3` the default for `gemma4-auto` in
[#30](https://github.com/kurok/pyvidsort/issues/30).
Both E4B and 31B use `visible-mlx-v3` for this policy. Keep the
[coverage rules](0043-gemma-coverage.md). Only the prompt changes what
the models are asked to look for. Different initial words can change
which clips receive a second pass.

Ask for visually supported, useful search terms. Inspect the foreground,
distance and edges. Prioritize recognizable people, vehicles and routes
over incidental detail. Distinguish an observed action from a plausible
one. A forward view of a road alone cannot establish driving. Identify
framing scale separately from a supported viewpoint. Keep the same
vocabulary, category limits, one-picture requests, untrusted-text
instructions and exclusions for identity, intent and sensitive traits.

Keep v1 disagreement and v2 coverage on their original `visible-mlx-v2`
prompt. Standalone MLX and Ollama prompts stay unchanged. Resolve the
policy before reporting a preview or an empty selection. Include the
matching prompt version and policy in the [existing digest](0042-gemma-routing.md).
Verify that exact pair in the [evaluation tools](0030-tag-trials.md).
Require evidence from the final producer for each clip. Switching the
policy reanalyzes eligible clips on apply. Existing cached JPEGs can
still be read. Prior pending proposals change only when a clip completes.
Reviewed decisions and manual keywords remain intact.

## Alternatives and consequences

Adding related words after generation can manufacture false positives.
Taking the union of the two workers' suggestions would also make the
source of a decision harder to inspect. Keep one producer and require
[explicit review](0018-local-proposals.md) before indexing. No catalog
migration or separate search index is required. The [MLX worker limits
and shutdown checks](0044-mlx-worker-lifecycle.md) remain in force.

A short prompt cannot establish that a person is moving or that a
vehicle is occupied. Examples can bias the model toward the pictured
activities. Two frames can miss a moment between samples. A better
aggregate score can hide a newly missed term for an individual clip.

## Verification

Run the [policy and evidence checks](../development/testing.md#gemma-evidence-checks).
Verify archived fingerprints, both workers' requests, mixed prompt
rejection, changes of policy and reuse. Compare [fresh and previously
examined clips](../guide/local-tags.md#evidence-prompt-comparison) separately.
Keep the agent reference distinct from a creator's own labels and timed
searches.
