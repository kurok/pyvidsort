# 0056 · End the holds of one earlier clip version

Status — Accepted

## Context

A hold belongs to a path ([0012](0012-creator-library.md)). If another recording
takes this path, the hold stays with the earlier clip version
([0055](0055-labels-and-versions.md)). It blocked every cleanup there, but the
refusal did not name it and no command could end it
([#199](https://github.com/kurok/pyvidsort/issues/199)). The way out was to rename
the new file.

## Decision

Keep the strict rule that a hold at a path blocks cleanup. The refusal names up to
three earlier versions with a hold: the path, the kind of hold, the date and the
command. It counts the rest, and `history` lists all of them.

`tag release CLIP_ID --earlier` ends all holds of exactly one version. It shows a
preview, and only `--apply` saves. Everything that can fail comes before the save,
so a saved release always prints its undo command. It needs the drive and a
finished scan, and it refuses if:

- the version is the clip in the list, which has its own commands
- the file changed after the scan or cannot be read
- the file is still the same recording, because a scan then moves the hold to the
  clip in the list
- an entry of the volume in the list is damaged, because it could be the held file,
  and a scan repairs it
- another program uses the recovery journal, so the preview could not name quarantine

A version with a missing or damaged stamp or content sample can be released, because
no later scan can check it either. The preview says that pyvidsort cannot tell.

On a drive that ignores case, the old path also leads to a file whose name or folder
changed only in upper and lower case. No scan moves labels to another spelling. So
this file counts as renamed, and the release is possible after a scan lists it.

For the same reason, a hold counts for each spelling that the drive leads to the same
file. This is one rule for `decide --reject`, a plan, quarantine and purge. pyvidsort
asks each folder how it treats case and does not look for the file, which can be in
quarantine. If it cannot tell, the hold counts: a person can end a needless hold, but
nobody can undo a deletion. On a case-sensitive drive, the path `b.mp4` says nothing
about `B.MP4`.

A hold also names the state of the recording. A plan, quarantine and purge therefore
refuse a file at another path if a hold names exactly this file, for example after its
folder was renamed ([#225](https://github.com/kurok/pyvidsort/issues/225)). This is also
true for a new spelling of the folder on a case-sensitive drive. A new name of the file
itself changes the state on most drives, and then the hold does not count there. `decide
--reject` checks only the path, because it moves nothing. The refusals name the same
command.

The preview says what is at the path: nothing, another recording, or a file with the same
size and sample, which can be a copy. In each of these cases the held recording can come
back, so the preview warns that the hold no longer protects it. It names each quarantine
entry whose purge the hold blocks, at this path or as exactly this file at another one.
It uses the check of the purge, so both agree. Entries of other volumes are not included.
If an entry or a saved state is damaged, it says that it cannot tell. If the same file is
listed under another path, the preview does not promise that the hold protects it there.
Labels do not follow a rename (0055), and cleanup finds the hold of an old path only if
the state is still known. The preview prints the command that gives such a clip its own
hold.

A release is a change with its own origin in the history. **It says nothing about
other versions.** The join of 0055 ends a hold if a person took it back on any
version. A release is left out of this rule, so it never ends an equal hold of the
clip in the list, also if a later scan joins the two.

Undo brings the holds back, also without the drive, because this only protects
more. It stops if the version changed after the release.

## Alternatives and consequences

A hold that ends after a replacement or a scan would remove a protection that
nobody took back. A release by path could end several decisions at once. An option
that skips the check in `decide` or `plan` would hide which decision it ignores.

The browser has no control for this. It shows the refusal with the command. Marks
on passages are no holds of the library, and this command does not clear them.

If the clip is in quarantine, on another card or in a folder that is not mounted, a
release also ends its protection there. pyvidsort cannot know each place, so the
preview says it in general.

## Verification

[Tests](../../tests/test_holds.py) cover a replaced file, a reused name, a
returning device number, a folder that is mounted twice, a second card with the same
name, a renamed clip, a new case of a name, a copy, a clip in quarantine, each kind of
damage, each refusal and the undo. They were also run on case-sensitive APFS and on
Linux. For the version before the rule about case in quarantine, about 3,300 random
sequences of steps with releases were compared with a model, 1,000 of them on a Mac.
[Other tests](../../tests/test_purge_other_path.py) cover the hold on exactly this file at
another path, and the entries that the preview names.
