# 0050 · Connect sorting and cleanup in a drive workspace

Status — Accepted

## Context

A creator could search the library, inspect two clips and review ranked
segments in separate sessions. To find duplicate candidates for a space
goal they also needed a terminal report. A whole-clip rejection had no
browser batch preview until cleanup writes were enabled.

## Decision

Offer an explicit `web --workspace` mode. Bind it to one named volume.
Only the launcher can supply a recursive scan folder, an archive
destination and permission for reversible cleanup. Check the work
directory before creating it. Match the source path, device and inode
before starting a scan and when reopening the catalog. Refuse remaps.

Keep the [loopback session](0008-web-review.md) and the
[shared media worker](0026-shared-worker.md). Start scans and ranking
only on request. Exclude active review and playback requests during
a job. Refresh the media tokens, pending approvals and preview caches
when installing the result. Give library playback its own bounded
set of handles so browsing cannot evict ranked sources.

Sort the full filtered library before selecting a page. Use the existing
[storage queue](0017-storage-review.md) and [inspector](0020-browser-inspection.md).
Only exact matches count toward the goal. A reviewer chooses each clip
independently. No score or comparison grants permission to move it.

Extend [browser batches](0021-browser-batches.md) with a preview-only
workspace path. It accepts list, preview and cancel. It creates no
approval ticket and returns no confirmation revision. Rebuild and verify
a fresh plan in a write-enabled session before applying. Keep
[purge](0010-permanent-purge.md) in its own session.

For [keeper archives](0014-verified-archives.md), allow a validated
calendar date or the master video extension between the volume and
original relative path. Recompute the previewed names on confirmation.
Never accept browser-supplied directory names.

## Alternatives and consequences

Running full analysis during startup would add media reads to a simple
search. Reusing one playback cache could break existing review links.
Keeping the folder and permissions fixed means switching to another
drive or enabling writes requires starting another workspace. Existing
standalone modes and catalog formats remain compatible.

## Verification

See the [focused tests and generated browser walkthrough](../development/testing.md#local-browser-review).
The [workspace guide](../guide/library.md#drive-workspace) covers supported
operations and the distinction between projected and released space.
