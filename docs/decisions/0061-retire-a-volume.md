# 0061 · Let a person retire a volume whose drive is gone

Status — Accepted

## Context

A volume stays in the catalog for good. Its folder and its list can block the cleanup of another
volume, because both could be the same drive ([0010](0010-permanent-purge.md)). If the drive was
sold, broken or got a second name, nothing could end this
([#160](https://github.com/kurok/pyvidsort/issues/160)). The only way was a scan of an empty folder
under the old name. It said nothing about the protections that this scan ended.

## Decision

`catalog retire --volume NAME` shows a preview. With `--apply`, it asks for a typed phrase in a
terminal, checks everything again, and takes the volume out of the catalog in one transaction. It
opens and moves no media file.

A saved volume acts on other volumes in these ways:

| What acts | After the volume is retired |
| --- | --- |
| Its folder, by path, file number or device number | Stops blocking. |
| A file that both lists have unchanged, without a protection | Stops blocking. |
| A hold: Keep, Protect, Later, favorite, project hold, saved range | Still protects the same file, by number, size and time, at any path. |
| A Keep mark, or the reference of a match | The same. |
| A hold on a file that differs now, in the list of another volume | The command refuses until the other clip has its own hold. |
| A hold of a volume that was retired earlier, on a clip of this one | Goes on. The preview names the clip. |
| A copy that a quarantine needs, or a damaged journal entry | The command refuses while the entry is open. |
| An unfinished archive copy from it | The command refuses. A finished copy stays as it is. |
| Its folder as a forbidden archive destination or place of a plan file | No longer applies. |
| Its saved plans | Are refused, because the volume is unknown. |
| Protections by its last scan, such as a `.keep` file or a camera card folder | End with the list. The preview counts them. |
| Labels, history and the record of the label file | Stay, and count again under the same name. |
| Failed reads of its clips | Stay, for a return of the drive. |

The new table `retired_volumes` keeps the name, the old folder with its numbers, the state of each
held clip and its LRF file, and the list of all clips as evidence. A cleanup of every volume reads
it, also of one that has the same name later. The rows stay if the
drive comes back. The generation of a returning volume continues from there, so an old page or plan
never fits the new list.

**No end by a name.** Names and folders can change after the retirement, and other volumes can be
retired too. So no rule asks for a volume name. A cleanup refuses a file in each of these cases:

- It has the number, size and time of a held file.
- The old folder is among its parents, by device and file number, and the path below it is a held one.
- An unchanged clip in both lists shows that its folder is the old one, and the name is a held one.
- It has the file number of a held file, and one of the rules above fits its folder, or the name and
  the device number are the same.

**The way back.** A file on another drive with the number, size and time of a held one can be its
copy, for example on an image clone. For a listed volume, such a copy is free while the original is
connected in its own place. For a retired one, a new list under its name is not enough. A cleanup
accepts the copy only if all these points are true:

- The volume with the retired name has the device and folder number of the retired folder, and this
  folder is connected now.
- A clip of the retired list is there with an unchanged change time. The next drive can get equal
  numbers, but copied files have a new change time.
- The new list has the protected clip itself, at a held path or in a held state. An equal LRF file is
  not enough. If a hold names the LRF file of the target too, that file must also be there.
- A look at the drive shows this file now, on the device of that volume.
- The target is on another device. On the same one, an equal number is the same file.

If one point cannot be shown, or the drive does not answer, the cleanup refuses. A drive that
returned with another device number cannot be told from a clone, so the protection stays then too.
The holds of the returned volume protect its own clips as before.

A retirement removes a list that can be the last one with the present state of a file. So it adds
these states, and its clips as evidence, to each earlier entry that fits, in the same transaction.
If the folder is away and its relation to an earlier entry is unknown, an equal name on the same
device counts as the same file.

The labels of a retired volume belong to its name. For another folder, `scan` refuses this name
without `--confirm-root` and then names the holds that have no clip in the new list.

**Refusals.** The folder is connected, does not answer or cannot be read. It has another number, but
still has clips of the volume. The volume has a file in quarantine, an unfinished purge, an
unfinished archive or a damaged journal entry. Any database, entry, label or mark that the answer
needs is damaged. Each refusal names the next step.

**A drive that does not answer.** The command looks at every folder with the time limit of the other
commands and waits once for all checks. No answer is a refusal, because the volume can still be
there. After the retirement, no command looks for the folder again, so the volume can never be
silent, unless its name gets a new list. Search, export, archive, the library page and
`catalog stats` do not list it.

**A second name.** A connected volume can be retired only if another complete volume has the same top
folder now. If one that could be it does not answer, the command says so and refuses. An unchanged
clip shows the same for a folder that is not connected.

**The scan time.** No scan saved its time before. A complete scan now does, in the table
`last_scans`. For an older scan, the preview says that the time is unknown.

## Alternatives and consequences

Copying each hold to the other clip was rejected. It would write decisions that nobody made, and an
undo of the original would not reach them.

Keeping the volume and only hiding it was rejected too. Its list is what blocks the cleanup of an
unprotected file. The saved copy of the list only compares folders.

A file with the number of a held clip can be on another card. If no recording is the same, the
preview names it and does not refuse, because two cards often look alike. If the folder number and
the path are the same too, the hold counts.

Limits:

- If a drive was lost with a file in quarantine, its volume cannot be retired. The same is true for
  a damaged entry that only a scan could repair.
- If a file was replaced or edited, and its drive has another device number, and no clip of its
  folder is unchanged, nothing shows that it is the held one. The hold does not count then.
- In doubt a hold protects too much. The message names the command that ends it.
- A subfolder that is connected and has its own name cannot be retired. The guide has a way for it.
- An image clone keeps all file numbers and times. If it also gets the device number of the retired
  drive and its old name, nothing shows that it is not that drive. The clip must still be on it.
- An earlier pyvidsort ignores the new tables, and so the protections of a retired volume.
  `catalog.sqlite` needs no new schema version.

## Verification

[test_retire_volume.py](../../tests/test_retire_volume.py) covers the case of the issue, each kind of
protection, each refusal, the return of the drive, a clone with the old name, a second name, a change
and a running job during the question, and a process that is killed at each statement of the last
step.
[test_retired_history.py](../../tests/test_retired_history.py) plays random histories with more than
one retirement, names that are used again, edited copies and new device numbers, and compares them
with a plain model.
