# 0046 · Choose terrain keywords from visible features and composition

Status — Accepted

[ADR 0047](0047-gemma-combined.md) also uses the v4 prompt to check
selected pictures from v3. The v4 policy remains available independently.

## Context

In the [v3 comparison](../guide/local-tags.md#evidence-prompt-comparison) for
[#30](https://github.com/kurok/pyvidsort/issues/30), a coastal boardwalk
lost its only `water` match and neither policy suggested `trail`. The
small worker agreed with itself across both pictures. It used all three
subject slots on other terms, including `bridge`. Several wide shots of
cyclists also acquired `landscape`. Offline retrieval faithfully returned
the accepted words, so the errors arose before indexing.

## Decision

Offer `clip-terrain-v4` with `visible-mlx-v4` in both MLX workers.
Keep `clip-evidence-v3` as the default. On the 20-clip comparison,
the optional policy improved agreement across the three target words
but reduced overall F1 and the number of exact searches.
Ask the model to check for a visible water surface near the horizon,
distinguish a recreational path from a vehicle road and recognize a
boardwalk as a trail. A bridge needs evidence of a crossing. Ask for
landscape when the scene shows an expansive vista and distinguish it
from a shot focused on people, traffic or buildings.

Keep the six [routing checks](0043-gemma-coverage.md), one final
producer, one picture per request, the existing vocabulary and at most
three terms per category. Different E4B terms can still change the
number of 31B calls. Keep the [earlier prompt identities](0045-gemma-evidence.md)
and standalone workers intact. Bind the new pair to both weight
identities in the existing fingerprint. A policy change reruns inference
on apply. It can replace pending suggestions for a successful clip.
Manual keywords and resolved decisions survive.

## Alternatives and consequences

Expanding a search for water to every coastal clip can return shots of
dry land. Mapping every bridge to a trail introduces the same problem.
Keep [keyword approval](0018-local-proposals.md) and exact offline
search unchanged. No new index, video seeks or additional model pass
are required by this policy.

An initial version required nature to be the main subject. On 12
known clips it removed every landscape suggestion, including four
correct matches. It still missed the boardwalk trail. We rejected it.
The selected prompt includes a boardwalk example. It recovered both
target subjects in the original problem clip, but the model also
suggested bicycles on unrelated scenes. A third draft without that
example missed both targets again. Measure false positives on ordinary
roads and lost matches on scenic shots separately.

## Verification

Run the [terrain checks](../development/testing.md#terrain-tag-checks). Verify
the prompt checksums, both producers, archived evidence, standalone
requests, policy switches and warm reuse. Compare [tag errors, resource
use and offline searches](../guide/local-tags.md#water-trail-and-landscape)
on the same pictures, keeping development examples separate. The
agent reference cannot establish human review time or creator intent.
