# 0029 · Limit eviction to managed preview files

Status — Accepted

## Context

Issues #6 and #25 require bounded local storage without losing user
files or search metadata. The cache formerly treated a filename suffix
as sufficient evidence to delete a file. Filesystems can also defer
access-time updates after a user opens an offline frame.

## Decision

Keep the offline JPEG format and 128 MiB default from
[0023](0023-offline-reference.md). Count and prune only regular files
with one link and the exact reference or interrupted-write name produced
by the application. Use the same rule for the sampled storage report.
Enumerate through a directory descriptor opened without following links.
Before unlinking, recheck identity, size, timestamps and link count
relative to that directory. Stop on changes. Application writers use
the catalog lock.

When a reference is successfully read, request a new access time on
the open image descriptor and preserve the modification time. If the
filesystem refuses the update, still return the frame. Evict in ascending
access time and then filename order. These timestamps belong to the
local cache. No source file is opened for a cache hit.

## Alternatives and consequences

A persistent last-view table would add writes to SQLite and require
reconciliation after manual removal. Filesystem timestamps can tie or
stay stale on a read-only filesystem. The cap measures managed bytes.
Unrelated entries can still occupy disk space. The two generated naming
patterns are reserved inside the private work directory. These checks
cannot coordinate arbitrary external writers. Keep that directory
private and avoid editing it during a job.

## Verification

See the [eviction checks](../results/test-history.md#offline-references-and-relinking)
for reuse, links, replaced files, interrupted staging, failed timestamp
updates and preservation of searchable selects.
