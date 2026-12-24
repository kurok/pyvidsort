# 0018 · Run an optional local vision job and review labels independently

Status — Accepted for an opt-in experiment

## Context

[Issue #29](https://github.com/kurok/pyvidsort/issues/29) asks for local
vision suggestions. [Issue #30](https://github.com/kurok/pyvidsort/issues/30)
requires human review and a measured comparison with manual tagging.
A remote model shortcut or an opaque existing server could expose media.
A machine proposal must never become evidence for file removal.

## Decision

Require a separate CLI command, Keep choices and explicit application.
For MLX, [0036](0036-offline-mlx.md) uses a separate process without
network access. For Ollama, start a dedicated loopback process with cloud features, automatic
pruning and disk KV caching disabled. Verify the child's local-only log,
an exact installed model name and digest, sufficient estimated memory and
vision support. Refuse remote model markers and redirects. No pull,
web search, tools or external fallback. Terminate the process group on
completion, interruption or timeout. Use a trusted local installation.

A local model name can refer to a different installation during a job.
Bind the inspected name, size and digest to each clip. Recheck those
fields and remote markers via the local inventory before each image and
after the final reply, before writing proposals or a completed signature.
Use the existing deadline and memory guard for these requests. For two
images this adds three local inventory reads. No model weights are read
by the client, and the checks cannot prevent changes between requests.

A model request can outlast a USB connection. Check the original and
the sampled LRF against their catalog stamps before submitting each
picture and again before committing the clip. This also covers cached
JPEGs and an empty result. Once a request uses an LRF, a change ends
that clip's attempt. A fresh extraction can still fall back to the
master. Before crediting a completed run, verify both files bound to
its signature. These metadata checks do not lock the device or detect
an edit that preserves every recorded attribute.

Decode up to three bounded JPEGs per clip. Reuse the sample times in
[0017](0017-storage-review.md) when possible. Request a closed vocabulary
and validate it locally. Keep the proposed word, model version, prompt
revision, picture source and decoded time in separate private tables.
Only active, reviewed clip versions can be edited. A confirmed acceptance
and its [library revision](0012-creator-library.md) share one transaction.
Discarding the machine data preserves manually approved keywords.

Use a temporary pending filter in the browser. Keep unreviewed terms
out of saved searches. A group decision covers one word on up to 100
checked clips from the current page. Show only matching clips in the
preview with their individual sample sources, times and model details.
Recheck the media, clip revisions and proposal contents at confirmation.
Commit the group together through the existing review transaction.
Require the original dismissal set for browser undo.

## Alternatives and consequences

Reusing an existing model endpoint saves startup cost but cannot prove
its configuration. Free-form labels risk inventing identities and places.
A small vocabulary limits coverage and still permits incorrect labels.
[0034](0034-runtime-memory.md) supplements the admission estimate with
a sampled limit for the server and runners. Startup checks may be incompatible
with particular builds. Inference and human trial results are required
before recommending this feature on constrained machines.

## Validation

[Test cases](../../tests/test_suggestions.py) cover protocol restrictions, RAM,
timeouts, cancellation, unchanged work, real generated LRF decoding,
corrections, dismissals, undo, stale revisions and aggregate evaluation.
[Generated LRF tests](../../tests/test_shared_samples.py) replace the preview
between cached requests and remove it during the final request. In
both cases the next run can retry the clip.
[Shutdown tests](../../tests/test_model_runtime.py) reproduce a runner
surviving the server. Waiting for the server alone left the runner's
lock held after cancellation. Both the deadline and final cleanup
therefore target the private process group. The log reader can stop
without waiting for inherited pipe handles to close. This covers
members of the job's group. A process that independently starts a
new session is outside that boundary.

[Browser checks](../../tools/check_web.py) use a seeded proposal.
The Ollama preflight skipped on the test Mac. The [MLX trial](../results/test-history.md#live-mlx-check)
verified live Gemma inference and shutdown on generated footage.
Neither workflow has independent creator accuracy or time measurements.
