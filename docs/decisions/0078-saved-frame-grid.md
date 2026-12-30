# 0078 · Browse saved frames in small groups

Status — Accepted

## Context

For [#31](https://github.com/kurok/pyvidsort/issues/31), a creator
may recognize a take by its subject even when filenames are similar.
Opening each picture separately makes comparison slow. Loading every
picture with each search would expose private images unnecessarily
and increase memory use on large result pages.

## Decision

Open the [grid](../guide/library.md#browse-saved-frames-together) only
on request in the regular library. Use the current result order and
include only clips marked as having a saved frame on that page. Request
one group at a time. Rapid navigation keeps only the latest pending
group, even across closing and reopening the grid. Competing requests
could otherwise fail on the catalog lock and hide valid pictures.
Accept one to nine distinct clip IDs and check
their current versions together in the local catalog. Never open source
files to assemble the grid.

Read the [existing JPEGs](0023-offline-reference.md) by ID. A stale ID,
missing file or unreadable picture leaves its tile unavailable without
hiding the other clips. Keep the clip label selectable. Close the grid
on selection and use the ordinary library selection and
[reconnect checks](0065-offline-range-choice.md). The guided trial
retains its own lookup controls.

## Alternatives and consequences

A separate thumbnail index would duplicate private data and require
invalidation. Reusing saved frames needs no migration. At the existing
512 KiB limit, nine JPEGs total at most 4.5 MiB before encoding.
The browser also needs space to decode them. Release bitmaps after
drawing, clear canvases on close and ignore late replies. Reading a
picture can refresh its access time for [pruning](0029-preview-eviction.md).
The saved picture may fall outside the matched range. A person must
verify the shot during playback.

## Verification

Run the [focused checks](../development/testing.md#local-browser-review)
with generated clips. The [server tests](../../tests/test_reconnect_selection.py)
exercise invalid groups and a picture left behind by a stale version.
The [browser check](../../tools/check_web.py) covers offline selection,
a missing frame, closing the grid and retaining a pinned comparison.
