# 0079 · Find a shot within one saved range

Status — Accepted

## Context

For [#31](https://github.com/kurok/pyvidsort/issues/31), a creator
needs to find a tagged moment while the original is offline. A clip
can match several terms even if each describes a different shot.
The default search remains useful when the goal is to find a file.

## Decision

Offer [a temporary filter](../guide/library.md#find-a-shot-within-one-saved-range)
in the library and `find`. Match the search text against the range name,
notes and keywords. Require all positive keywords in that same range,
or at least one in **Any** mode. With no text or positive keywords,
require a saved range. Preserve whole-clip exclusions and metadata
filters. Select the earliest matching range, using saved order for ties.

Apply this rule before counts, pagination and result limits. Keep a
single result per clip. Use the same query when [reconnecting](0065-offline-range-choice.md)
and verify the selected version and start as before. Refuse to save
the option as a collection. No change to ordinary searches or edits.

## All matching ranges

A creator looking for a repeated action needs to distinguish later
hits from unrelated ranges before bringing the drive back. In a
same-range search, return every matching index in `matching_ranges`,
sorted by start and then saved order. Keep `seek` at the first hit
and preserve the browser's existing `matched_range`. Ordinary searches
keep their previous response.

The indexes refer to the returned revision only. They allow the CLI
and the browser to share one match rule without duplicating range
metadata or counting the same file twice. A label on a later start
does not bypass [reconnect checks](0065-offline-range-choice.md).
Two hits at the same start share a playback position.

## Filter by shot duration

For [#31](https://github.com/kurok/pyvidsort/issues/31), two shots
with identical tags can differ in whether they fit the edit. Apply
[optional inclusive bounds](../guide/library.md#find-shots-by-duration)
to the duration of the same saved shot that satisfies the text and
keyword filters. Require finite, nonnegative seconds and refuse a
minimum above the maximum. Leave either bound open by omitting it.

Keep the existing recording length fields independent. A clip can
meet both kinds of limit when its duration qualifies and at least
one saved shot passes all range filters. Use that shot’s original
endpoints before adding [export handles](0013-batches-and-exchange.md#export-matching-ranges).
Compare the saved decimal timestamps so that a shot from 4.1 to 4.3
seconds meets an exact 0.2-second request. [Duration tests](../../tests/test_range_duration.py)
cover fractional boundaries, reconnect and filtered exports.
No saved collection format or catalog column changes.

## Check keywords on each shot

A clip-wide keyword can hide unfinished work on individual shots.
Offer [range keyword status](../guide/library.md#find-shots-without-keywords)
within a same-range query and a [filtered export](0013-batches-and-exchange.md#export-matching-ranges).
Use only the keywords saved on the candidate range. Names, notes,
model proposals and labels elsewhere do not supply a keyword.

Apply the predicate before ordering, pagination and export handles.
Intersect it with all other range predicates. A positive tag and
missing keywords therefore yield no matches. Leave collection storage,
whole-clip status and exclusions unchanged. [Focused checks](../../tests/test_range_keywords.py)
cover clips with a mixture of tagged and untagged ranges.

## Alternatives and consequences

Searching every saved range as a separate result could count one clip's
bytes several times and make bulk selections ambiguous. Filtering only
the displayed page could miss valid results. Checking the existing
range metadata needs no extra media reads, index or catalog migration.
Two nearby ranges still count separately, even if they overlap.

## Verification

Run the [focused search and reconnect checks](../development/testing.md#local-browser-review).
[CLI examples](../../tests/test_library.py) cover combined terms, empty
queries, exclusions and collections. [Web checks](../../tests/test_reconnect_selection.py)
cover offline selection and stale reconnects. The browser check uses
generated clips with keywords at different times.
