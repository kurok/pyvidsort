# 0082 · Edit the labels of one saved shot

Status — Accepted

## Context

For [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31), a creator may
notice the wrong keyword on one shot while looking for it offline.
Several shots can share that word or even start at the same second.
[Whole-clip corrections](0081-library-keyword-correction.md) leave
all range labels alone.

## Decision

Offer [Edit range labels](../guide/library.md#edit-the-labels-on-one-shot)
for one editable clip on the connected volume. Identify the shot by
its position in the saved list at a specific clip revision. A start
time alone cannot disambiguate two shots. Accept a name, keywords
and notes. Keep the original start, end, origin, position, hold and
other metadata on the server.

Show the change before saving it through the [versioned library](0012-creator-library.md).
Reject stale revisions, multiple targets and edits mixed with other
operations. Use the existing preview ticket and undo history. Leave
model decisions alone because they refer to the whole clip.

## Alternatives and consequences

Adding a new range would leave the wrong word searchable. Merging
spellings could change every shot in the clip. Editing one entry
keeps the saved order without a new identifier or schema change.
Changing the matching keyword can remove a clip from the results.
Clearing all labels never removes the range or releases a hold.

## Verification

Run the [library checks](../../tests/test_library.py) for range labels.
Follow the [local browser check](../development/testing.md#local-browser-review)
on a generated clip with two ranges. Save revised labels and undo
the change. Confirm a stale revision cannot overwrite another edit
and the saved times and protection stay unchanged.
