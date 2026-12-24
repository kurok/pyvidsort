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

## Amendment · Saved frames stay

[Issue #200](https://github.com/kurok/pyvidsort/issues/200) showed that a
scan or a plan deleted frames that a person had saved for the time without
the drive. Frames and samples shared one eviction order, and each media
command applied its own cap before it started.

A `reference-` file is now evicted only by an explicit `cache prune`. The
cap of a media command evicts samples and interrupted writes. Within each
group the order above still applies, and `cache prune` takes the samples
first. Reports count both kinds. If frames alone exceed the cap, the command
says so and continues. A new frame that does not fit is refused. A sample that
does not fit is skipped and counted, because samples only save work later and
must not cost the results of an analysis. It also evicts no other sample.
A job that reuses samples renews their access time, so the samples of other
jobs go first. No message suggests a prune, because a higher cap is enough.
The names already separate both kinds, so older work directories need no
migration.

The cap is therefore no longer a hard limit on disk use. Frames are saved one
at a time by a person and are at most 512 KiB each. A frame of a clip that
changed or left the catalog also stays until it is pruned. This replaces the
eviction of frames in [0023](0023-offline-reference.md) and
[0033](0033-shared-samples.md). Evicting the oldest frame for a new one was
rejected, because the lost frame can need a drive that is away.

## Verification

See the [eviction checks](../results/test-history.md#offline-references-and-relinking)
for reuse, links, replaced files, interrupted staging, failed timestamp
updates and preservation of searchable selects.
