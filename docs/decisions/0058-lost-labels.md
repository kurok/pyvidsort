# 0058 · Notice that the labels are lost

Status — Accepted

## Context

`review.sqlite` holds the choices, favorites, holds and marks of a person
([0008](0008-web-review.md), [0012](0012-creator-library.md)). SQLite makes a missing file
again, and an empty file has no holds. So after a loss, a protected clip looked like a free
one. It could be rejected again, quarantined and purged
([#271](https://github.com/kurok/pyvidsort/issues/271)). A damaged file
was refused already.

## Decision

`review.sqlite` has a random ID in its table `label_file`. A second database,
`label-record.sqlite`, lists the ID of the file in use. The labels are lost if the last ID in the
record is not the ID in `review.sqlite`, or if the record says that there are labels and the file
has none. This covers a file that is missing, empty, without tables, made again by an earlier
version, from another work directory, or from a backup that is older than the first label.

The first label takes four steps, and the drive stores each one before the next:

1. `review.sqlite` gets its ID.
2. The record gets this ID.
3. The label is saved.
4. The record says that this file has labels.

After a power loss between 1 and 2, there is no record and no label. Between 2 and 3, the
IDs match and there is no label. Between 3 and 4, the next command that opens the labels adds the
last step. None of these states refuses anything, and no label exists without the ID in the
record. pyvidsort never removes the last label or mark from the file, so a file without any is not
the right one after step 4.

If the ID cannot be saved or recorded, the label is not saved. If step 4 fails, the label is
saved, and the next command tries again. If the drive only does not confirm a step before the
label, the commit of the label reports it, as after
[#238](https://github.com/kurok/pyvidsort/issues/238). Such a drive can lose the ID in a power loss
and keep the record. Then pyvidsort refuses, although there was no label yet, and `tag accept-loss`
goes on.

A lost file refuses everything that must know the holds: the library, exact comparison, plans,
quarantine, purge, exports, archives and their pages. The check runs again for each file of a
cleanup, so a loss during a long command counts too. `restore` does not read labels and works. A
scan works, warns, and never makes the file or changes the record. `catalog stats` and
`cache prune` work too. A saved frame that does not name its clip then stays
([0029](0029-preview-eviction.md)).

Only `tag accept-loss` goes on. Its preview prints a code for the work directory, the latest record
and the content of `review.sqlite`. The command needs this code and `--apply`. It takes over what
`review.sqlite` has now, and adds the lost ID, the reason, the counts and the time to the record. It
does not replace a damaged file.

A work directory of an earlier version has no record. The first command that reads the
labels makes it. Without a record, a row in `plans.sqlite` or `cleanup.sqlite` counts as a
sign, because each plan and each quarantine needs a decision.

## Alternatives and consequences

- **A mark in `catalog.sqlite`.** The troubleshooting guide tells people to move a damaged
  catalog away and scan again. Then the mark would be gone. A long scan can also lock the catalog.
- **A mark in `cleanup.sqlite`.** It does not exist before the first quarantine, and a restore
  depends on it. Labels should not write to it.
- **A record without an ID.** It cannot tell a new empty file or the file of another work
  directory from the right one.
- **The record first, then the ID.** A power loss between them would refuse a new work directory
  that never had a label.
- **A count of all changes in the record.** It would notice an older backup, but each label would
  need a second stored write, and a loss of power between the two would look like a loss of labels.

| Situation | Result |
| --- | --- |
| Older backup of `review.sqlite` with the ID and any label | Accepted. Its newer changes are missing, and nothing says so |
| Backup with the ID, but from before the first label | Refused |
| Backup from an earlier version, without an ID | Refused. The preview counts its labels, and a person accepts it |
| Older or missing record with the right labels | The same ID, or the next command records it again |
| Record from before an accepted loss | Refused until a person accepts it again |
| Replaced catalog | No effect |
| Copied work directory | Both copies work, with the same ID. If the two files are swapped, nothing notices it |
| Damaged record | Refused, and the message names it. Restore works |
| Both files lost | Only a plan or a quarantine shows it |
| Earlier version, file lost and new labels saved before the update | Nothing notices it |

## Verification

`tests.test_lost_labels` runs the case of the issue up to the purge for five kinds of loss, and
checks each command, page and function, the order of the steps, a stop between them, the
accepted loss, copies, backups and work directories without a record. No real power loss was
tested.
