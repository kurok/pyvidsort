# 0012 · Keep creator metadata versioned and independent of analysis

Status — Accepted

## Context

[Terminal review](https://github.com/kurok/pyvidsort/issues/14),
[selects](https://github.com/kurok/pyvidsort/issues/24) and
[offline search](https://github.com/kurok/pyvidsort/issues/25) need durable
human judgments that survive analysis and cache eviction.

## Decision

Use additive tables in the private review database for whole-clip state,
revision history, normalized keyword lookups and saved filter expressions.
Bind opaque IDs to the catalog volume identity, relative path and observed
file stamp. Retain changes under a batch ID. Resolve IDs from the catalog,
check revision and media identity, and commit an entire group in one
transaction under the worker lock. Undo appends a new revision and refuses
to clobber intervening changes.

Whole-clip keep, protection, deferral, favorite, project and range holds
block pending writes at the original relative path. Do not reuse the
metadata of a replaced file. Retain old path holds conservatively.
A whole-clip rejection never authorizes a cut, quarantine or purge.
Check same-size candidates directly before accepting rejection of an exact
copy. Keep an independent survivor. Require explicit unique-loss awareness
for a rejection without a verified peer.

Allow offline text queries and timestamps. Treat a reachable root with an
incomplete inventory as offline. Report completeness separately so a user
can distinguish an interrupted scan from a missing drive. In the dedicated
library browser, restrict playback and edits to the selected live volume
with a complete inventory. Bind a metadata
preview to exact records and revisions for five minutes. Use random
playback tokens, check the source on each read and never accept a browser
path. Do not register cleanup actions in this session.

[ADR 0082](0082-range-label-edits.md) applies these checks to the
labels of an existing range. A change to its labels cannot release
a hold or move either end of the range.

## Saved keyword availability

When preparing an offline library, a creator needs to find clips
that cannot yet be retrieved by keyword. Use the same scope as
keyword search. A saved keyword on the clip or any of its ranges
is enough. A note, filename, range name or unapproved suggestion
cannot establish availability. Treat unreadable catalog entries
and damaged labels as unknown and exclude them from both groups.

Apply the temporary [filter](../guide/library.md#find-clips-without-keywords)
before counting, paging and reconnecting. A separate tag counter
would have to track every edit, import and undo. Inspecting the saved
labels already in the result avoids that extra state. Do not change
collection storage or infer whether the words are correct.

## Keyword counts in search results

Creators may remember a scene without knowing the exact saved tag.
On request, [show the most common keywords](../guide/library.md#browse-keywords-in-search-results)
across the full filtered result. A page sample would make the counts
depend on sort order. Count each normalized word once per readable
clip, preserving a saved spelling for display. In a [same-range
query](0079-same-range-search.md#all-matching-ranges), consider only
the matching ranges. Otherwise use clip and range keywords together.

Return the distinct count and up to 20 words by descending frequency,
with normalized spelling breaking ties. The response stays small.
Temporary counting space grows with the vocabulary. Leave counting
off by default and out of saved collections. Browsing a word can
prepare a filter. Only the user submits the next search.

## Find a keyword by part of its name

A rare term can disappear from a list ranked by frequency.
Apply a literal substring check to normalized keyword text before
selecting the 20 most frequent words. Use the library’s existing
Unicode normalization and case folding. A browser-only filter
over the returned buttons would miss every word below the cutoff.

Classify `--keyword-counts-containing` as a display option in the
CLI option inventory. It cannot select or protect a recording.
Keep this option in the count request. Clip filters, range matches,
ordering, pagination and saved collections retain their meanings.
The distinct total describes the matching vocabulary. Redaction
continues to omit the whole summary. See the [offline example](../guide/library.md#find-a-less-common-keyword).

## Alternatives and consequences

File-adjacent metadata would require permission to modify removable
storage. Path-only IDs can attach private notes to an unrelated replacement.
Versioned identity costs a new review after a change. A restore, a new device
number or changed attributes keep the recording, so
[0055](0055-labels-and-versions.md) moves the labels to the new ID. Old path
holds may require manual reconciliation. Keyword lookup has an index,
while free-text filters currently scan catalog text. History consumes
local space. Back up `review.sqlite` and avoid older clients for cleanup
because they cannot enforce these additional holds.

## Verification

[Tests](../../tests/test_library.py) exercise revision conflicts, duplicate
survival, project references, Unicode, offline volumes and holds added
after preview. The [browser check](../../tools/check_web.py) covers
playback, range marking, matching seeks, preview, bulk editing and undo.
The [benchmark](../../tools/benchmark_library.py) queries two simulated
offline drives without opening a recording. An interrupted rescan also
exercises offline tags and ranges, refusal of an outstanding cleanup
preview and recovery of browser playback after a complete rescan.
[Keyword status tests](../../tests/test_keyword_status.py) cover both
interfaces, including missing, range-only and unreadable labels.
[Keyword count tests](../../tests/test_keyword_counts.py) check
normalization, clip counts and the scope of same-range results.
