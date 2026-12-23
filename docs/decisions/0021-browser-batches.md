# 0021 · Confirm a frozen batch in one browser session

Status — Accepted. [ADR 0050](0050-drive-workspace.md) adds a workspace
preview without an approval ticket. Applying a batch still requires
a write-enabled session.

## Context

Issues #17 and #23 ask for visible progress, a safe pause and recovery
across a page reload. A browser may send duplicate requests or disappear
while the filesystem is being changed.

## Decision

Extend [0009](0009-reversible-cleanup.md) and reuse the verification and
execution from [0016](0016-frozen-plans.md). Only full-volume cleanup
sessions expose the batch endpoint. Generate random IDs for reviewed
decisions. Resolve them on the server under the catalog lock. Reject
unknown, repeated, stale, protected or conflicting selections. Require
a fresh frozen plan after any change. The browser receives relative
paths and the displayed revision. It cannot submit paths for execution.

Bind each possible last copy to a separate explicit acknowledgment in
addition to the new revision phrase. Consume the single in-memory plan
before checking the media. Rebuild and compare the complete snapshot
and expire it after five minutes. Keep scheduled CLI approvals separate.

Serialize with ordinary cleanup. Record progress and permit a pause
between recordings. Stop on the first failure. An HTTP disconnect does
not interrupt a confirmed filesystem transaction. The durable journal
and on-volume recovery records remain authoritative across refresh or
restart. A partial batch needs fresh review to continue. Purge remains
separate under [0010](0010-permanent-purge.md) and move capability
checks still apply under [0011](0011-volume-capabilities.md).

## Alternatives and consequences

Killing an active encoder or move on navigation risks stranding files.
Holding a lock while a reviewer reads the plan would block recovery.
Revalidating the selected files after approval adds I/O but permits
review without a long-held lock. One outstanding approval per session
means another tab can invalidate a preview.

## Verification

See [browser batch tests](../../tests/test_web_plans.py), the
[synthetic keyboard rehearsal](../../tools/check_web.py) and
[macOS results](../results/macos-validation.md#shared-batch-execution-recheck).
