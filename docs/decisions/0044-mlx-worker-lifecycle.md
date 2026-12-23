# 0044 · Reuse MLX setup and verify worker shutdown on macOS

Status — Accepted

[ADR 0047](0047-gemma-combined.md) updates the setup cache to hold two
rendered prompts. The shutdown and memory rules below still apply.

## Context

[Local tagging](0036-offline-mlx.md) repeats setup work on each image.
In [auto mode](0042-gemma-routing.md), both installations are checked
throughout the job. Repeatedly parsing weight indexes adds work even
when every file is unchanged. A separate problem affects
[#29](https://github.com/kurok/pyvidsort/issues/29) and
[#30](https://github.com/kurok/pyvidsort/issues/30). On macOS, a check
for the departing E4B process group can return a permission error just
before the group disappears. This can prevent 31B review.

## Decision

Validate both model descriptions and indexes at admission. Match the
open file to its scanned metadata before and after each bounded JSON
read. Keep the validated inventory read-only for that job. Repeat the
directory scan and check file type, device, inode, size, modification
time and change time at every existing checkpoint. Only an identical,
previously validated inventory can skip another parse. An added,
missing or changed model file still stops the job. The digest inputs
and the limitations of metadata checks in ADR 0036 still apply.

Keep one rendered prompt and a pristine grammar processor in the
private worker. Rebuild setup when the prompt or schema changes.
Clone a fresh constraint for each image, or construct it from scratch
when cloning is unavailable. Every picture receives a separate model
call. No decoded tokens, image features or predictions carry over.

For auto jobs with sufficient memory, set `MLX_MAX_MB_PER_BUFFER=128`
in each private worker's environment before MLX loads. This requests
a larger input threshold for Metal command submission on the tested
Mac. The [MLX encoder](https://github.com/ml-explore/mlx/blob/v0.33.0/mlx/backend/metal/device.cpp#L560-L565)
also has an operation limit. The setting cannot guarantee a particular
buffer size or a CPU saving. Leave that other limit unchanged.

Use the setting only when both the job limit and reported system
capacity reach 24,576 MiB and fit the larger bundle rounded up to MiB
plus 3,072 MiB. Reserve that working allowance in both estimates.
Otherwise keep the normal library setting and 1,536 MiB allowance.
Standalone jobs always use the library default. These are estimates.
The macOS capacity check reports physical memory and cannot establish
how much other applications are using. Continue to check group RSS
and the MLX allocation peak independently.

Require the MLX leader to have been reaped. Send the existing final
group kill at most once. If that last signal returns `EPERM` after the
leader exits, defer the decision to the group check. Use signal zero
to check for disappearance. Only `ESRCH` confirms release. If the group
is still present or the check returns `EPERM`, repeat only the check
at intervals of up to 10 ms, for at most 250 ms within the remaining
job deadline. Stop on other permission errors. Persistent uncertainty
leaves `runtime_released` false and blocks the next worker. Preserve
the original failure or cancellation if shutdown verification also
fails. No additional permissions are requested.

## Alternatives and consequences

Blindly accepting a permission error could overlap two large workers.
An unconditional pause would slow every handoff and still give no
evidence of release. The bounded check adds time only when needed.
It does not repair a missing installation or a sandbox denial at launch.
Increasing the Metal threshold can retain more temporary allocations.
The [field comparison](../guide/local-tags.md#worker-cpu-and-shutdown)
includes this cost. Scheduling changes leave the model, inputs and
decoding contract unchanged. Prior completions are still eligible.
[Memory monitoring](0034-runtime-memory.md), [routing](0043-gemma-coverage.md),
the job deadline and [explicit review](0018-local-proposals.md) still
apply. No catalog migration or new reuse key is required.

## Verification

Run the [worker tests](../development/testing.md#mlx-worker-regression-checks)
with generated inputs. Check transient and persistent denial, an
unreaped leader, live descendants, cancellation, inventory changes
and fresh grammar state. Compare [matched field runs](../guide/local-tags.md#worker-cpu-and-shutdown)
on identical cached frames. Keep interrupted jobs separate from
completed timings and report offline retrieval separately from human
review.
