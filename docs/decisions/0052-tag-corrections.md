# 0052 · Correct one saved keyword in the guided tagging trial

Status — Accepted

## Context

In the [guided trial](0030-tag-trials.md) for
[#30](https://github.com/kurok/pyvidsort/issues/30), the editor only adds
words and Undo covers only the latest save. A wrong keyword on one clip
could not be fixed after a save on another clip. It then counted as an error
of the method under test.

The scorer requires each accepted word in the assisted export. Removing such
a word without changing its suggestion would invalidate the whole trial.

The scorer also accepted a reference set without any keyword. It then
reported a time difference with zero retrieval queries.

## Decision

Show **Correct** beside each saved keyword in all three passes. Replace or
remove one whole-clip keyword on the open clip. Use the library preview with
its single-use ticket and revision check. Refuse a correction that is mixed
with other edits or covers more than one clip.

In the same transaction, update the accepted or renamed suggestions on that
clip that supplied the word. A replacement becomes renamed, or accepted if it
matches the suggested label. A removal becomes dismissed. Leave pending
suggestions and other clips unchanged. Undo in the same session restores both
the keyword and the earlier decision, or stops if the decision has changed.

Require at least one keyword in the reference set for manual and paired
reports. Allow single clips without relevant words.

## Alternatives and consequences

Undoing an older batch would also remove correct words saved with the wrong
one. A direct edit of the export would skip the preview and the history.
**Merge keyword spellings** can replace a word but cannot remove one, and it
leaves the suggestion decision unchanged.

The original control was specific to the guided trial. [ADR 0081](0081-library-keyword-correction.md)
extends it to the regular library. Keywords on saved ranges remain
outside its scope. Undo from the command line restores the keyword only, as for a merge.
There is no schema change. Reverting the change leaves saved data valid.

## Verification

Run `python -m unittest tests.test_group_suggestions tests.test_observe_tags tests.test_tag_workflow tests.test_tag_retrieval`
with the [browser environment](../results/test-history.md#guided-tagging-checks). The
Chrome test corrects an earlier clip in the manual and assisted passes, then
checks the export and the offline searches. All inputs are generated. The
comparison by an independent creator in #30 remains open.
