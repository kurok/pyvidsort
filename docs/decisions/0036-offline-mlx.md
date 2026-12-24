# 0036 · Run Gemma 4 in an isolated MLX worker

Status — Accepted

[ADR 0042](0042-gemma-routing.md) adds a mode that uses both aliases
in sequence. Each worker still follows the isolation rules here.
[ADR 0044](0044-mlx-worker-lifecycle.md) clarifies how a worker reuses
validated setup and how the parent verifies group shutdown.

## Context

[#29](https://github.com/kurok/pyvidsort/issues/29) requires optional local
tagging, bounded work and verifiable shutdown. An Apple silicon user can
have MLX weights without Ollama. A persistent server can be shared with
unrelated clients. A tagging job cannot verify that server's network
policy or release its model without risking other work.

## Decision

Extend [0018](0018-local-proposals.md) with two explicit MLX aliases.
Use only a trusted existing Python environment and local Gemma 4 files.
Check the architecture, vision configuration, tokenizer, processor,
indexed weight files and vision and language tensor names. Reject
symlinks in model files. Fingerprint local file metadata and the
mlx-vlm version for reuse. Recheck the metadata before each picture
and after the last reply. An edit preserving every attribute can escape
detection. The client does not hash whole weight files on each request.

Start a job-owned interpreter with a temporary home and offline Hugging
Face settings. The macOS sandbox denies networking. The worker checks
that a loopback bind is denied before importing MLX. Missing isolation,
an incorrect startup reply or missing files stop the job. Existing
servers receive no requests. The worker loads weights lazily from the
local directory with remote code disabled.

Use a pipe with one outstanding picture, bounded messages and the
existing vocabulary. The first four-clip trial lost one result per
model to invalid output. In `visible-mlx-v2`, require mlx-vlm's schema
processor and its llguidance dependency at startup. Use the same JSON
schema as Ollama and create a fresh decoding constraint for every
picture. Keep validation in the parent. Malformed responses fail the
clip without a completion marker. No extra picture request or repair
of model text is necessary. The revision changes the reuse key while
retaining all existing review decisions.

Keep the sample checks from [0033](0033-shared-samples.md), the process
group RSS
monitor from [0034](0034-runtime-memory.md) and the shared timeout
and cancellation logic. Reject a response when its MLX allocation peak
exceeds the limit. Stop the group at exit and verify its disappearance.
Only the explicit [review workflow](0030-tag-trials.md) can accept a tag.

## Alternatives and consequences

Reusing a running server would save startup time and memory. The
dedicated worker adds both costs and avoids dependence on its endpoint
or lifecycle. A preview imports libraries. The first applied request
loads the weights. Apple GPU memory and process RSS can overlap, and
sampled checks cannot enforce a hard memory limit. The sandbox is an
additional platform requirement for this backend. Other commands and
the Ollama path remain independent of MLX. No catalog migration is needed.

## Verification

[Worker tests](../../tests/test_mlx_runtime.py) use disposable files and a
scripted child process. The [live trial](../results/test-history.md#live-mlx-check)
used two installed models with one generated camera preview. It checked
source stability, rejection under a low budget, cancellation, retry,
repeat reuse, worker exit and preservation of manual metadata. It
establishes no creator productivity or representative accuracy result.
[Four additional camera clips](../results/test-history.md#constrained-mlx-output)
exercised multiple requests in a worker. The generated pattern still
produced plausible but incorrect terms. Schema compliance gives no
assurance about factual accuracy.
