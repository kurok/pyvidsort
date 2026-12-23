# 0042 · Ask 31B to recheck uncertain E4B clips

Status — Accepted

[ADR 0043](0043-gemma-coverage.md) extends the original rule with
checks for gaps in stable descriptions. The worker and review
boundaries in this record still apply.
[ADR 0044](0044-mlx-worker-lifecycle.md) defines the bounded macOS
shutdown check required before the second worker may start.

## Context

For [#30](https://github.com/kurok/pyvidsort/issues/30), running 31B
on every frame has a measurable cost. Our [first blind comparison](../guide/local-tags.md#blind-agent-tag-comparison)
also found that E4B missed more reference terms. The constrained
responses have no calibrated confidence field. We need an observable
rule for selecting clips and a way to check whether it helps retrieval.

## Decision

Offer `gemma4-auto` as an explicit option on Apple silicon. Keep
[manual review](0018-local-proposals.md) and the existing model choices.
Use the [offline MLX worker](0036-offline-mlx.md) and the same vocabulary
for both passes. Check the expected text width and layer count for
each configuration and reject overlapping weight files. These checks
help catch configuration errors. They cannot authenticate the weights.

Fix the [clip-disagreement-v1 rule](../guide/local-tags.md#e4b-first-with-selective-31b-review)
before opening evaluation labels. Look for missing visual categories,
multiple or changing actions, changing shot types and any pair of frames
whose tag intersection is less than half their union. Route whole clips
so every proposed word and timestamp on one clip has a single producer.
For flagged clips only the completed 31B answer is eligible for review.

Use one media slot, input budget and deadline. Admit both installations
before taking a picture. Verify the E4B process group has exited before
starting a 31B worker. If no new clip requires review, skip the second
process. Reuse [checked samples](0033-shared-samples.md) when possible.
Keep flagged JPEGs in one anonymous temporary file under the work
directory. Bound each read to the original length and verify the
checksum. At the maximum batch size this takes up to 300 × 512 KiB of
temporary space, independent of the optional persistent cache.

Check the source, paired preview, review revision, model identities
and [worker memory](0034-runtime-memory.md) during the job and before
committing each clip. In one transaction replace its pending suggestions
and completion records. Keep manual tags and resolved decisions.
On failure retain the previous state of the unfinished clip. A retry
can reuse earlier completions.

Bind reuse to the clip identity, both installation fingerprints, prompt,
policy, preview, frame count and current keywords. A generation token
ties pending rows to one completion even when undo restores a previous
run with identical inputs. A fresh single-model completion invalidates
auto reuse. Store the producer and routing reasons in the private report.
Never count a routed clip twice in the final proposal totals.

Extend [trial checks](0030-tag-trials.md) to match each proposal to
its final producer and validate routing, stage counts and shutdown.
Add memory sample counts across workers and take the larger RSS and
MLX peaks separately. Total bundle bytes describe installed files.
The redacted cost summary omits identities, reasons, tags and paths.

## Alternatives and consequences

Combining both lists would keep contradictions and inflate coverage.
Keeping both models loaded would make admission more expensive. Serial
review pays for a second startup and can take longer than 31B alone
when most clips trigger it. Steady but incorrect labels can escape
review and changing views can trigger unnecessary work. Raw agreement
and exact search can move independently. Keep the mode optional.

## Verification

Run the [synthetic checks](../development/testing.md#selective-gemma-checks)
for routing boundaries, forged reports, worker release, failed handoff,
anonymous replay and undo. The [separate camera comparison](../guide/local-tags.md#selective-review-results)
measures clip and tag agreement, resource use and exact offline results.
Creator timing and independent human labels remain open.
