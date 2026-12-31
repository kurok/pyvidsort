# 0065 · Choose a saved range before reconnecting a clip

Status — Accepted

## Context

A search can find the sea at 4 seconds in a clip that also shows the sun at
1 second. In [#31](https://github.com/kurok/pyvidsort/issues/31), someone
looking through an offline catalog may recognize the shot they want in a
different saved range. The search result should still explain why the clip
matched.

## Decision

Keep the search position as the default. In the Library, offer other saved
start times for the selected clip on the session volume. Choosing a time
uses the catalog alone. Keep the choice through an unsuccessful reconnect.
Reset it when the user selects a clip or loads a new page of results.

Keep the [reconnect checks in 0049](0049-creator-rehearsals.md), including
the original search time and metadata revision. An explicit choice adds the
saved range index and both boundaries. Check all three against the current
clip and verify that the range fits its duration. Only then return the
saved start as `resume_at` on that result. Open paused. Keep `seek` and
`matched_range` unchanged. The guided lookup still checks its assigned shot.

[ADR 0079](0079-same-range-search.md) adds an optional search within
one range. Its earliest match remains the search position when a
reviewer chooses another start.

## Show only matching shots

Offer a [temporary view](../guide/library.md#show-only-matching-shots)
of the current clip's matching shots. Use the indexes in
[playback order](0079-same-range-search.md#all-matching-ranges).
Recomputing matches from the form could use draft filters or a
different order from the search that populated the page.

Offline, a matching shot can select an existing reconnect option
when the menu allows it. Keep the default search position for
the first hit. Make reconnect an explicit action with the same
revision and boundary checks. Online, retain the range playback
controls. Changing the display alone must leave playback, checked
clips and [export selection](0013-batches-and-exchange.md#export-matching-ranges)
untouched. No additional catalog or video request is necessary.

## Pause after playing a saved range

A reviewer may want to check a short shot and hear its sound without
continuing into the next take. Provide an [optional pause at the
end](../guide/library.md#pause-after-a-saved-shot) for the library's
saved range buttons. Reconnecting still opens a paused player. Never
start playback or set a stop just because a search found a range.

Use the current player's media clock. Remove the stop after the
pause so normal playback can continue. Replace it on a new range
and discard it on a clip change or a seek outside the range. This
avoids decoding and storing separate previews. Browser event timing
can allow some playback past the end. The saved range, export times
and cleanup decisions stay untouched.

## Alternatives and consequences

Replacing the search time would make the result label misleading. Trusting
an arbitrary time would allow an obsolete selection to play after a range
edit. The temporary choice needs no database change and adds no media reads
while offline. Two ranges that start together lead to the same picture.

## Verification

Run `python -m unittest tests.test_reconnect_selection` and the
[generated browser check](../development/testing.md#local-browser-review).
The browser opens the same clip at 4 seconds by default and 1 second by
choice. The backend tests change the revision, index, boundaries and duration
and check that stale requests fail without editing the catalog or clip.

The [library browser test](../../tests/test_library.py) checks the
default, one pause, resuming, replacing the active range and clearing
a stale stop. Use the [generated playback check](../development/testing.md#local-browser-review)
to verify a real media clock.
