# Undo a cleanup or get files back

**Your situation.** You moved files to quarantine and want one or all of them back. Or you changed a tag or a decision by mistake.

Until you run `purge`, nothing is deleted. Do not move or rename anything in the folder `.pyvidsort-quarantine` by hand, and do not delete `~/.pyvidsort`. That folder holds the list of what came from where.

| What happened | What to do |
| --- | --- |
| Files were moved with `quarantine` | [Bring files back](#bring-files-back) |
| A new file has the old name | [Keep both files](#keep-both-files) |
| You saved a wrong tag, rating or decision | [Undo a tag or decision](#undo-a-tag-or-decision) |
| Files were deleted with `purge` | Restore them from your backup. The tool cannot bring them back. |

## Bring files back

The files come back with their tags, rating, notes and saved passages after the next scan. A Reject usually does not come back, so the clip is `undecided`. See [Labels after a restore](#keep-labels-across-a-cleanup).

If one of these commands says that the drive changed its device number, location or identity, stop. Do not use `--confirm-root`. Read [If it looks different](#if-it-looks-different) first.

1. Connect the drive and list what can be restored:

   ```sh
   pyvidsort restore --volume SHOOT
   ```

   ```text
   1 entry that you can restore
   ac42925fbd1075bec9ef954f208a306b applied 'Copies/clip.mp4'
     Plan revision 9ff5615137a4a62d1681358053a235b3
   ```

   The code at the start of a line is the ID of one file. The plan revision stands for everything you moved together.

2. Preview, then restore **one file**. Use its ID in place of `OPERATION_ID`:

   ```sh
   pyvidsort restore --volume SHOOT OPERATION_ID --preview
   pyvidsort restore --volume SHOOT OPERATION_ID --apply
   ```

   To restore **everything from one plan**, use the plan revision in place of `REVISION`:

   ```sh
   pyvidsort restore --volume SHOOT --batch REVISION --preview
   pyvidsort restore --volume SHOOT --batch REVISION --apply
   ```

3. Type the phrase that you see, for example `RESTORE 2`. The answer must show `Restored`, and the word `restored` for each file.

4. Scan again, with the same options as your first scan:

   ```sh
   pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
   ```

The file is back under its old name, with the same content.

The clip can have a new ID. The scan moves the labels to it and says how many moved. See [Keep labels across a cleanup](#keep-labels-across-a-cleanup).

## Keep both files

If another file now has the old name, restore stops and changes nothing:

```text
Error: Original path occupied or missing. Resolve the conflict before Undo. Another file is at 'C0001.MP4'. To keep both files, look at the new name:
  pyvidsort restore --volume SHOOT OPERATION_ID --keep-both --preview
Then run the command with --apply instead of --preview.
```

Add `--keep-both` for this one file:

```sh
pyvidsort restore --volume SHOOT OPERATION_ID --keep-both --preview
pyvidsort restore --volume SHOOT OPERATION_ID --keep-both --apply
```

The restored file gets a longer name, and the other file stays as it is:

```text
Copies/boat copy.mp4
Copies/boat copy.recovered-3050b6bf12a55ce0201b1fad2ce5c16a.mp4
```

Play both files before you rename or remove either of them. The guide has more on [name conflicts](../guide/cleanup.md#resolve-a-name-conflict).

## Undo a tag or decision

Every change prints a batch ID:

```text
Saved batch 3ff7ca4c0b1550bdf35d88b0
```

Use it to preview the undo and then save it:

```sh
pyvidsort tag undo BATCH_ID --preview
pyvidsort tag undo BATCH_ID --apply
```

This works for `tag` and for `decide`. If you no longer see the ID, find the clip and list its changes. The newest is first:

```sh
pyvidsort find --volume SHOOT --path Camera/clip.mp4
pyvidsort history CLIP_ID
```

Undo stops if the clip changed again after that batch. It prints the command that takes the later change back, or says why that is not possible. Run that command first, or set the right value with a new `tag add` or `decide` command. If undo stops for another reason, see [Undo a change](../guide/library.md#undo-a-change). In the browser library, **Undo last edit** does the same for the last change of the session.

## Keep labels across a cleanup

You do not have to prepare anything. After a restore, scan the drive. The scan checks that the file is the same recording and moves its tags, rating, notes, saved passages and other decisions to the new clip ID. If it was rejected, decide again.

The scan also says which labels could not move and why. To see them, run:

```sh
pyvidsort history --volume SHOOT
```

This can happen if you saved the labels with an earlier version of the tool. To prevent it, scan the drive once with `--profile light` before the cleanup.

The labels do not move to the copy that stays on the drive. To give it the same labels, or to keep a second copy of them, use a [labels file](../guide/library.md#copy-labels-to-another-drive).

## If it looks different

- **The list is empty**: nothing is in quarantine for this name. Check the volume name with `pyvidsort catalog stats`. Look at earlier events with `pyvidsort restore --volume SHOOT --history`, which also works without the drive.
- **`The original folder of … is missing`**: the folder of the clip was deleted after the cleanup. Create the folder that the message names, then restore the clip again.
- **`Choose outstanding recovery IDs or a pending plan revision`**: the file was already restored or purged, or the ID has a typing error.
- **`The device number at this path changed.`** or, from a scan, **`changed location or identity`**, although the right drive is connected: macOS can give a drive a new number when you connect it again. Your files are safe. Follow [restore after the device number changed](../guide/cleanup.md#restore-after-the-device-number-changed). Do not use `scan --confirm-root` before that.
- **`Journal entry … is damaged`**: you can still restore all other files. Do not delete anything in the folder `.pyvidsort-quarantine`. [A damaged journal entry](../guide/cleanup.md#a-damaged-journal-entry) says where the file of this entry can be, how to get it out, and how to end the block of new cleanups.
- **The computer or drive stopped during a cleanup**: stop other programs that write to the drive. The next `plan` command names what did not finish and prints the command that fits:

  ```text
  Error: Recover interrupted operations first. This volume has 1.
    56fae2126f7cc128a5d7a7c72dddd102 'Copies/boat copy.mp4' · move to quarantine stopped
      pyvidsort restore --volume SHOOT 56fae2126f7cc128a5d7a7c72dddd102 --preview
  ```

  Run the printed command. It only shows a preview or the history. [Read the guide](../guide/cleanup.md#finish-an-interrupted-operation) before `--apply`. It can delete a file for good.

## What the tool does not do

- It cannot bring back purged files, or files that you deleted in Finder.
- It never overwrites a file to restore another one.
- Quarantine is on the same drive as the originals. If the drive fails, both are lost. Only a separate backup protects you.
