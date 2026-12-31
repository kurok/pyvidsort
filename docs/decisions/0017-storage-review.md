# 0017 · Keep storage goals separate from visual evidence

Status — Accepted

## Context

[Sampling](https://github.com/kurok/pyvidsort/issues/9), [visual matches](https://github.com/kurok/pyvidsort/issues/10)
and [storage goals](https://github.com/kurok/pyvidsort/issues/13) share a
limited read budget. A repeated keyframe is weak evidence of motion.
Images can match while sound, usable handles or camera provenance differ.

## Decision

Use the [separate evidence classes](0002-comparison.md). Spend the read
budget on exact copies first. Only exact logical bytes reduce an additional
space goal. Do not automatically select actions. Apply explicit exclusions,
resolve preferences independently of file size, and reserve references
before examining other candidates. Use the same rows for display, JSON
and CSV. The [cleanup planner](0016-frozen-plans.md) never accepts this
report as approval.

Version the probe cache for stream languages and color metadata and the
visual cache for coverage. Store decoded timestamps, sparse 256-bit
luminance comparisons and sample outcomes. Reuse these for sampling,
matching and whole-clip review. For repeated seeks or flat frames, try
at most two additional forward decodes per clip when the sync frame is
within four seconds. Each gets a three-second timeout and a separate byte
charge. Leave uncertain timestamps and decoder failures visible. Quality
and audio measurements keep their own sample requirements.

Compare consecutive directly matched frames. Count a transition only
when at least eight fingerprint bits change in each clip. With fewer than
two such transitions, leave the candidate alone. Never infer a match by
chaining through a third recording.

Comparison version 2 keeps two kinds of weak resemblance outside the
storage queue. Both use the existing 16 × 16 grid, without decoding more
frames or saving additional fingerprints.

* `disjoint_changes` keeps the original rule when no changed positions
  coincide in any informative transition.
* `separate_regions` allows incidental overlap. Sum shared changes across
  the transitions and divide by the sum of the smaller changed count
  from each transition. Require at most one eighth. Also require fewer
  than half the changes on **each** side of **every** such transition to
  fall on or next to a changed position in the other clip. Include the
  eight adjacent cells without wrapping at borders. Nearby motion can
  indicate a slight shift between encodes.

Return the reason, interval indices and counts with weak pairs.
[Batch resume](0013-batches-and-exchange.md) checks the report version
independently of the sampler.

## Locate the first row that covers the goal

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), a creator needs
to budget review time before inspecting a long queue. Record the
[first rank that covers a positive goal](../guide/library.md#how-many-copies-could-cover-the-goal)
while adding up verified bytes after the row limit. Retain the subtotal
and excess at that rank separately from the final queue total.
Leave coverage unknown when the goal is absent or out of reach.

Use the same result in CLI text, JSON and the browser. CSV already
has a running gap. Keep every returned row and its original order.
The browser jump only navigates. This avoids an extra scan and
preserves the [cleanup approval boundary](0016-frozen-plans.md).
The subtotal cannot establish a reviewer’s decisions or disk savings.

## Alternatives and consequences

Ranking solely by file size risks discarding unique audio and preferred
originals. Crediting predicted ranges against the verified target inflates
savings. Reserving both sides can omit other related takes from the short
queue. The full pair report remains available. A zero-overlap check
alone can promote different takes when just one edge coincides. The
expanded rule can demote reframed footage or miss motion in the same
area. Neither rule checks audio. The [generated trial](../results/test-history.md#labeled-visual-and-storage-review)
informed the rule and cannot estimate accuracy on unseen footage.

## Validation

See the [region trial](../results/accuracy.md#similar-backgrounds),
[tests/test_change_regions.py](../../tests/test_change_regions.py),
[tests/test_priority.py](../../tests/test_priority.py) and
[the generated trial](../../tools/benchmark_similarity.py) for low-detail
frames, sparse keyframes, variable frame rate, orientation, HDR markers,
sound conflicts, locked paths, queue overlap and report consistency.
