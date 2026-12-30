# 0069 · Collect independent accuracy labels in a local player

Status — Accepted

## Context

[Issue #31](https://github.com/kurok/pyvidsort/issues/31) calls for separate
measurements of byte-copy errors, visual matching and technical false alarms.
The private worksheet supports all three. Editing JSON alongside a separate
player makes it easy to change a version token or label the wrong clip.

## Decision

Offer a local browser editor as a separate checkout command. Select 2–20
nonempty clips using the [benchmark sampling rule](0035-aligned-comparison.md#private-trial-inputs).
Scan the sample in a temporary catalog and play the originals. Use the
[restricted player](0037-timed-review.md) with a fixed local page and
short-lived media URLs. Do not show detector results or run a model.

Keep the pinned clip and its playback position in the page when the
reviewer switches clips. Each player can then seek independently.

The reviewer assigns exact and picture groups independently. Neither
visual agreement nor equal file sizes establish byte identity. Leave each
technical condition unknown until the reviewer marks it present or absent.
Require an explicit confirmation or skip for each clip and retain at least
two confirmed entries. A skipped clip contributes no pairs or flags.

Bind answers to the ordered sample on the server. Take paths, byte counts
and versions from the checked inventory. Validate the same schema as the
existing scorer and recheck the source roster before publishing a new
[private worksheet](0067-private-trial-reports.md). The worksheet contains
paths and labels. Keep it off GitHub. Scoring remains a separate command.
[0070](0070-paired-source-accuracy.md) uses that same worksheet to
compare preview selection with original decoding.
[0074](0074-firefox-creator-trials.md) adds Firefox as an optional player
for the same worksheet.
No label changes a library decision or authorizes a file operation.

## Alternatives and consequences

Prefilling detector guesses would influence the reference answers. Loading
a full library would expand the study and the number of live playback
URLs. The guided sample fits the benchmark limit. The manual worksheet
still supports up to 64 clips. Direct playback needs browser-compatible
originals. Skips can bias a comparison, so disclose them with any results.

## Verification

Follow the [generated rehearsal](../results/accuracy.md#label-clips-in-the-browser).
The browser check pins a reference, records all three flag states, skips a
clip and corrects a confirmed answer. The [session tests](../../tests/test_label_accuracy.py)
cover invalid groups, forged fields, changed inputs and cancellation.
Rehearsals supply no [independent creator evidence](0054-unverified-closure.md).
