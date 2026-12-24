# 0055 · Move labels to the new ID of the same recording

Status — Accepted

## Context

A clip ID covers the path, device and number of the scanned folder, the path of
the file and its full stamp ([0012](0012-creator-library.md)). A restore, a
Finder tag, a permission change
([#180](https://github.com/kurok/pyvidsort/issues/180)) or a new device number
([#179](https://github.com/kurok/pyvidsort/issues/179)) changes the ID but not
the recording. Its labels then left search without a message, and its hold
stayed on an ID that no command could edit.

## Decision

Keep the ID strict. After a complete scan, move labels from an earlier version
to the current clip if both have the same relative path, file number, size and
modification time, and one of these holds:

- The change time is the same and the clock is not coarse. Each write sets this
  time.
- A content sample is the same: a SHA-256 of four parts of 64 KiB, spread over
  the file, or of the whole file up to 256 KiB. Take it with the first label of a
  clip version, and once in a light or deep scan for older labels.

The device number and the folder path are no evidence. Without evidence, move
nothing, and an old hold blocks its path until a person ends it
([0056](0056-release-earlier-holds.md)).

Join all versions of a recording on the listed clip. The join drops nothing:

- **Holds:** all open holds. A hold is one exact thing: a choice, the favorite
  mark, a project, or the start and end of a passage. It ends only when a person
  takes back this same hold, on any version, and no later change of a person
  still shows it. The passages of a clip share one hold flag, so a released
  passage is held again beside a held one.
- **Keywords and passages:** those of all versions, without the ones that a
  person later removed.
- **Single values** (rating, choice, project, notes and other text): the newest
  change of a person, also a clearing. An open hold keeps its choice or project.
- **Reject:** move it only with the same change time, without an open hold and
  without a newer change on another version. Otherwise set the clip to undecided
  and name it until the user decides again.

What the listed clip cannot show stays with an earlier version. The scan reports
it, and `history` lists it with the version that had it.

A folder can be mounted twice, so cleanup also looks for a hold of the same file
at other paths. A move gives a hold another ID, so it compares the clip ID or the
number of the scanned folder and the stamp without the device number.

The rules read the change history in `review.sqlite`. A move is no change of a
person, and an undo cancels the change before it. Write each join in one
transaction. Save stamps and samples in the additive table `versions`, so a
later scan can repair an interrupted move.

## Alternatives and consequences

An ID without the volatile fields would give labels to another file on FAT32 and
exFAT. A full digest would need a complete read for each label. A choice of the
newest version lost older holds and labels.

If a program changes a file between the parts of the sample and puts back the
modification time, the labels and a Keep still move. An image clone counts as
the original if the user confirms it under the same volume name. Labels do not
follow a rename, because a hold belongs to a path.

Labels from an earlier pyvidsort have no sample until the next light or deep
scan. If the device number of a FAT32, exFAT or HFS+ drive changes before that,
they stay with the earlier version. An earlier pyvidsort ignores the table. The
history does not show that a person set a label again that the clip still had.
In doubt a hold stays. For other labels, only a change without any difference
counts as setting them again. Each move adds about 2 KB per clip to the history.
Saved offline frames and open model suggestions stay with the earlier ID.

## Verification

[Tests](../../tests/test_versions.py) cover each rule and kind of evidence.
Random steps, also by an earlier pyvidsort, were compared with a model that
keeps every label and hold with its last change. APFS, HFS+, exFAT and FAT32
disk images were attached with another device number on macOS.
