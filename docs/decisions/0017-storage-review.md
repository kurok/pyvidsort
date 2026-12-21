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

On directly aligned frames, compare which fingerprint positions change.
If at least two transitions change eight or more bits on each side and
none of those transitions share a changed bit, retain a weak resemblance
record only. Never infer a match by chaining through a third recording.

## Alternatives and consequences

Ranking solely by file size risks discarding unique audio and preferred
originals. Crediting predicted ranges against the verified target inflates
savings. Reserving both sides can omit other related takes from the short
queue. The full pair report remains available. The disjoint-change rule
can miss reframed footage. The [generated trial](../../TESTING.md#labeled-visual-and-storage-review)
informed the rule and cannot estimate accuracy on unseen footage.

## Validation

See [test_priority.py](../../test_priority.py) and
[the generated trial](../../tools/benchmark_similarity.py) for low-detail
frames, sparse keyframes, variable frame rate, orientation, HDR markers,
sound conflicts, locked paths, queue overlap and report consistency.
