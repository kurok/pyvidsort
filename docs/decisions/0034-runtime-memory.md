# 0034 · Monitor resident memory across the private model process group

Status — Accepted

## Context

[#29](https://github.com/kurok/pyvidsort/issues/29) needs a usable memory
budget during local tagging. A model's installed size cannot predict every
allocation during inference. The resource report for [#30](https://github.com/kurok/pyvidsort/issues/30)
uses the largest process high-water mark. A server and several runners
can exceed the budget together while each remains under it.

## Decision

Keep the startup checks and size estimate in [0018](0018-local-proposals.md).
After admission, sample the dedicated server group before sending any
images, about every 250 ms during the job, before requests, inside each
clip transaction before commit and at normal completion. A separate
thread can interrupt a blocked generation request. Read resident bytes
from macOS libproc or Linux procfs for group members. Use no extra
process, persistent sampler, third-party dependency or per-PID history.

Stop the private group on an unreadable sample or a total above
`--max-mib`. Share the signal path with the deadline and cleanup.
After a successful group kill, repeating the signal on macOS sometimes
hid the stop reason behind a permission error. Serialize signals and
skip further signals after a kill. Preserve the specific failure when
a blocked HTTP request loses its connection. Check again before committing
suggestions and the completion marker together. Retain earlier commits.

Keep sample count, sampled peak and limit status in the private report.
Extend [0030](0030-tag-trials.md) to validate these figures and emit only
the count, peak and configured limit for complete trials. Older reports
use a null value for this measurement. There is no schema migration.

## Alternatives and consequences

A per-process address space limit would treat mappings as resident
memory and miss concurrent use by other workers. An OS container limit
can enforce a hard ceiling where available. Sampling can miss transient
peaks and double-count shared pages. It covers the server group after
admission and excludes unrelated processes, decoders, GPU allocations
and workers that leave the group. If the OS prevents measurement,
manual tagging remains available. Preview only measures the idle server.

## Verification

[Tests](../../tests/test_model_memory.py) exercise equal and exceeded limits,
unreadable counters, membership changes and interruption during a blocked
request. [CLI checks](../../tests/test_shared_samples.py) verify a refusal before
the first image. [Transaction tests](../../tests/test_suggestions.py) check rollback,
retry and malformed trial reports. The [generated benchmark](../results/test-history.md#model-memory-guard)
uses two disposable Python processes. The [release checks](../results/release-checks.md#verification-snapshot)
track trial reporting separately from model evaluation. The
[MLX trial](0036-offline-mlx.md) reports peak MLX allocations separately
from process group RSS. Human review time remains unmeasured.
