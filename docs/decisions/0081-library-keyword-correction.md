# 0081 · Correct a whole-clip keyword in the library

Status — Accepted

## Context

A creator can notice a wrong tag after saving a different clip.
Undoing the most recent edit would affect the wrong clip, and merging
spellings would also change saved ranges. [ADR 0052](0052-tag-corrections.md)
already handles this case in the guided tagging trial for [#30](https://github.com/kurok/pyvidsort/issues/30).

## Decision

Use the same [correction control](../guide/library.md#correct-a-saved-keyword)
in the regular library and the guided trial. Offer it only for one
editable clip with no batch selection. Bind the preview to the clip revision. Show the old
word and replacement or removal separately from other edits. Show the resulting
keywords before the user commits the change. Keep the existing ticket
lifetime, version checks and single-use confirmation.

A correction changes the whole-clip word and any reviewed suggestion
that supplied it in one transaction. A removal dismisses that suggestion.
Browser undo checks the saved state and restores both together. Pending
suggestions, other clips, range labels and protections do not change.

## Alternatives and consequences

A second editor would need its own validation and undo logic. Sharing
the existing controls keeps trial and everyday corrections consistent.
Removing the whole-clip word can leave a match on a range. Terminal undo
still restores the keyword only. No model, media rewrite or database
migration is required.

## Verification

Use the [library browser checks](../development/testing.md#local-browser-review)
and [suggestion tests](../../tests/test_group_suggestions.py) to exercise
cancellation, replacement, removal, stale previews and undo. Repeat
the [guided trial check](../../tests/test_observe_tags.py) with generated
clips to verify its independent review controls.
