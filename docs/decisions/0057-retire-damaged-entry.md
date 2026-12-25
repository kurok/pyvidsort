# 0057 · Let a person retire a damaged journal entry

Status — Accepted

## Context

pyvidsort never restores, purges or closes a journal entry that it cannot read. Such an entry
blocks new plans and purges on its volume, because its file can be in quarantine and other
files can depend on it. Until now, only a backup of the work directory could end the block, and
a backup older than the last cleanup loses other clips. See
[#216](https://github.com/kurok/pyvidsort/issues/216).

## Decision

`purge --volume NAME ID --retire` ends the block of one damaged entry. The program cannot know
where the file is, so a person has to say it.

- **Preview.** It shows what the entry still says, its events, the files in its quarantine folder,
  what is at the old path, the protections that can belong to the clip, and what changes. It
  writes nothing.
- **A clear act.** `--apply` works only in a terminal. It asks for a note and a typed phrase, and
  checks everything again after the answer. If the entry or the folder changed, it stops.
- **Damaged labels.** A clip whose saved labels cannot be read counts as protected. The preview
  names it if it can be the clip of the entry. A plan refuses it, also after the entry is retired.
- **Refusals.** A healthy entry cannot be retired. A damaged one cannot be retired while its
  quarantine folder has any file, also a hidden one, is missing or cannot be read, while a folder
  in quarantine that no entry names has a file, or while the clip or LRF that belongs to it is
  still in quarantine.
- **Record.** The table `retired` in `cleanup.sqlite` keeps a copy of the entry, the time and the
  note. The entry itself does not change. It counts as retired only while both are equal.
- **Afterwards.** Plans and purges on the volume need a new complete scan. That scan notes in
  `review.sqlite` the last change of the labels and the last revision of each mark. Only a
  decision after that counts. The check follows the recording through the change history and not
  by its clip ID, because a new path or device number changes the ID. A reject that an undo, an
  import or a scan brings back is not a new decision. An older copy of `review.sqlite` does not have
  the note, so it needs another scan and review. A file that was quarantined before can be
  restored but not purged.
- **A new path or device number.** `--at-root` names the folder of the same drive, as for a
  restore.
- **The right drive.** Another drive can have the same name, path, device number and folder number,
  and the file would then stay in quarantine on the real one. So the quarantine folder of the entry
  must be there with its own `recovery.json`, which has its ID, also without `--at-root`. A folder
  with the right name is not enough. The folder of a healthy entry proves nothing about another
  one, because two such drives can both have files in quarantine.
- **An entry without a folder name.** The events in the journal still have the ID of such an entry.
  pyvidsort collects each ID that has events but no entry any more. The folder of each must be on
  the drive with its own `recovery.json`, because nobody knows which one belongs to which entry. If
  there are fewer such IDs than entries without a readable ID, on all volumes together, nothing
  shows the drive, and pyvidsort refuses.

No file is moved or removed. The checks for the last copy and for protections stay as they were.
If the entry does not say which file it was about, a hold also counts for a file with the same
file number, size and modification time.

## Alternatives and consequences

Changing the state of the entry to a finished one would be simpler. Earlier versions would then
see it as finished and would skip the new scan and review, so the entry stays as it is. **An
earlier version on the same work directory still stops at it**, and has no way to end this.

Repairing the entry was rejected. The program would have to guess an identity, and a wrong guess
could remove a clip.

The program cannot check what the person says about the file. It cannot name a protection that
only the lost text could connect with the clip, so it tells the person to protect the clip again.
A file that was renamed inside another entry's folder is not found. A copy or clone of the drive
has the same `recovery.json`, so the guide says to disconnect it first.

If the quarantine folder with this `recovery.json` is gone, **the entry keeps blocking its volume**.
This is accepted, because the alternative is to trust numbers that two drives can share. Only a
backup of the journal helps then. [#160](https://github.com/kurok/pyvidsort/issues/160), a way to
retire a volume whose drive is gone, is still open. It has to say what happens to such an entry.

The first design saved the IDs of the old rejects with the entry. It was wrong: after a scan with
`--confirm-root` the same reject had another ID and counted as a new one. Clock times were
rejected too, because a clock can be set back.

Old decisions must be cleared one by one. This is more work, but the damaged entry could have
protected any of these clips.

## Verification

[test_retire.py](../../tests/test_retire.py) follows the printed commands from the refused plan to
a new purge. It covers each refusal, a change during the question, a run that stops before,
during and after the write, protected clips, the last copy, plans from before and the other
volumes.
