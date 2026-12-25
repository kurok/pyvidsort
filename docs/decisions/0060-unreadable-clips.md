# 0060 · Protect an unreadable clip until a scan reads it

Status — Accepted

## Context

A light or deep scan protects a clip that it cannot read. Only the entry of the
clip in the list said so. A scan without a profile opens no video. It took over
this entry only if the file was unchanged, so after `chmod` or a Finder tag the
clip looked like one that nobody had checked. It could then be rejected and moved
to quarantine as a possible last copy
([#241](https://github.com/kurok/pyvidsort/issues/241)).

The list alone cannot keep this knowledge. A clip leaves it with `--exclude` or
`--no-recursive`, and an interrupted scan does not publish its new entries
([0001](0001-local-catalog.md)).

## Decision

Only a light or deep scan that reads the clip ends the protection. Until then it
stays with:

- **the path**, also if another file is there now. Nobody has checked that file
  either. Accents in another form are the same path.
- **the file**, by its number, size and modification time, so also under a new name
  in the same volume.

A read ends only what it proves. It ends the protection of its path, because a
readable file is there now, and of exactly this file. Another file that failed at the
same path can be under a new name, perhaps in a folder that this scan leaves out. So its
own entry stays. A path that this scan did not read stays protected too, because a drive
can give the number, size and time of the failed file to another one.

The table `failures` in `catalog.sqlite` has separate entries for the path and for the
file. A scan saves each failure when it happens, so an interruption or a killed process
does not lose it. At its start, a scan also adds the
failures of the current list, which covers catalogs of earlier versions. An error
without the reason, or a finished probe without a result, counts as a failure too.

An error of the drive stops the scan and says nothing about the clip, so it adds no
failure. If a file changed while the scan read it, the protection starts when a
later scan sees that the file is really another one. A drive can show another folder for
a moment, and then the same file is back. If the probe had already failed by then, this
counts as a failure at once, also if only the details changed. If the path is gone at that
moment, it does not count, because a lost drive can be the cause.

A clip that no scan has tried to read is not protected. This is the normal state
after a scan without a profile. The report names the difference: a clip that has
changed since the failure has the issue `Not checked since a scan could not read it`,
with the option to use. If a `.lock`, `.tmp` or `.part` file is beside the clip, no scan
reads it, and the message says so. It also names a missing ffprobe.

## Alternatives and consequences

A saved mark in the entry of the clip would be smaller, but it would be lost with
the entry. A protection only for a file of the same size would give up a damaged
copy that somebody replaced by another damaged one. Protection for every clip
without a probe result would block cleanup after each plain scan.

The rule can protect a good file that took the path of a damaged one, also after the
damaged one was moved and read there. One light scan ends this.

The table has two short rows for each failed clip, and none for others. A scan of the
same state adds none. If a clip that still counts as failed changes, its next state adds
one. The row of a file that is gone, or of a state that it no longer has, can stay,
because no scan can prove that this file is not somewhere else. It protects only a file
with this exact number, size and time.

Each failure needs its own write to the disk. On a Mac this took about 12 ms.
A probe starts a program, and failures are rare.

The schema version stays 3. An earlier pyvidsort ignores the table. If it reads
the clip, the result in the list ends the protection here too.

Limits: pyvidsort does not know a clip again that was renamed and also got another
modification time, that was copied, or that is scanned under another volume name. If
an earlier version already dropped the protection, only a light scan finds the
problem again. If a drive gave the number, size and time of the failed clip to
another file, a read of that file leaves only the path of the failed clip protected.
A clip that is renamed during its failed probe is not known as failed until the next
light scan.

## Verification

[Tests](../../tests/test_failures.py) cover `chmod`, a new time, a replaced file of the
same and of another size, a new name, an empty file, a clip that leaves the list, a new
mount path and device number, interrupted scans, a file that changes during the read,
damaged entries and catalogs of earlier versions. They also cover files that swap names or
follow each other at one path, with scans of a part of the folder, and a killed process.

In 300 random histories of scans, renames, changes and rejects, the version before this
change and this one made 5,958 decisions each. The earlier one accepted 156 files whose last
probe had failed, and this one none. This one refused 281 more, each on a clip that no scan
had read since a failure or that had taken the path of such a clip. It accepted 2 that the
earlier one refused. There, the earlier one had already let an unreadable copy be rejected,
and one of two identical clips must stay.
