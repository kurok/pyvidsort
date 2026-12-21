# 0016 · Bind terminal cleanup to a local reviewed snapshot

Status — Accepted

## Context

[Planning](https://github.com/kurok/pyvidsort/issues/16) and
[recovery](https://github.com/kurok/pyvidsort/issues/17) need a terminal
workflow that can survive a restart without creating a reusable file
operation script. A person may also approve a short unattended batch.

## Decision

Use the existing review, hold, recovery and purge boundaries in 0008–0012.
Store the observed paths, identities and intervals with a saved decision
in `review.sqlite`. Associate old decisions only after reconstructing their
exact key in a ranked session. Whole-clip rejections remain independent.
Keep a digest of the exact private plan bytes and a single-use approval
state in `plans.sqlite`. Rebuild the reviewed selection under the worker
lock from the current catalog and decisions. Match the frozen root,
generation, evidence, decisions, file hashes, references and survivors.
Check free space live. The JSON file is a review artifact.

Require an interactive decision to apply or authorize one revision for
five minutes. Consume the saved approval before drive checks. A separate
last-copy confirmation permits isolation with no purge eligibility. Do
not allow mutually dependent survivors. Preserve LRFs in place as in
[0009](0009-reversible-cleanup.md). Adding a multi-file move protocol
for camera companions remains outside the supported operations.

Use the existing per-recording journal and recovery manifest with the
batch revision, companion relationship, frozen survivor and decision ID.
Stop on failure. Allow selected restore and whole-batch restore. Verify
the returned original. Purge checks the whole rejection revision and
pinned survivor where present and retains its own interactive approval.

## Alternatives and consequences

Trusting an imported plan could direct moves to a different drive.
A persistent generic job permission could approve later decisions.
The local approval ledger trades portability for exact binding. Planning
and application reread full files and can be expensive on slow drives.
Partial batches require reconciliation. A same-volume rename has zero
immediate savings. Estimated allocations can differ from free-space gains.

## Validation

See [test_plans.py](../../test_plans.py), [native rehearsals](../macos-validation.md)
and the [CLI walkthrough](../cleanup-cli.md). Hardware disconnects and
filesystem crash consistency need a separate physical test.

The shared [saved protections check](../../test_saved_holds.py)
also applies to the frozen selection. Check registered roots that
cover each actual target and resolve saved intervals before accepting
a new plan. A late Keep or ambiguous root invalidates the operation.
A sibling folder outside the target path does not block cleanup.
Restore uses the recorded identity independently of the active queue.
