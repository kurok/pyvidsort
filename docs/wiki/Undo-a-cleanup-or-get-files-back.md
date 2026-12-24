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

The files come back **without** their tags, rating, notes and decision. You can only load these labels again if you [saved them before the cleanup](#keep-labels-across-a-cleanup).

If one of these commands says that the drive changed its device number, location or identity, stop. Do not use `--confirm-root`. Read [If it looks different](#if-it-looks-different) first.

1. Connect the drive and list what can be restored:

   ```sh
   pyvidsort restore --volume SHOOT
   ```

   ```text
   "id": "ac42925fbd1075bec9ef954f208a306b",
   "batch": "9ff5615137a4a62d1681358053a235b3",
   "state": "applied",
   "path": "Copies/clip.mp4",
   ```

   `id` is one file. `batch` is everything you moved together.

2. Preview, then restore **one file**. Use its `id` in place of `OPERATION_ID`:

   ```sh
   pyvidsort restore --volume SHOOT OPERATION_ID --preview
   pyvidsort restore --volume SHOOT OPERATION_ID --apply
   ```

   To restore **everything from one plan**, use the value of `batch` in place of `REVISION`:

   ```sh
   pyvidsort restore --volume SHOOT --batch REVISION --preview
   pyvidsort restore --volume SHOOT --batch REVISION --apply
   ```

3. Type the phrase that you see, for example `RESTORE 2`. The answer must show `"state": "restored"` and `"errors": []`.

4. Scan again, with the same options as your first scan:

   ```sh
   pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
   ```

The file is back under its old name, with the same content.

After the scan, it counts as a new clip with a new ID. If you saved the labels, load them now. See [Keep labels across a cleanup](#keep-labels-across-a-cleanup).

## Keep both files

If another file now has the old name, restore stops and changes nothing:

```text
Error: Original path occupied or missing. Resolve the conflict before Undo.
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

Undo stops if the clip changed again after that batch. In that case, set the right value with a new `tag add` or `decide` command. In the browser library, **Undo last edit** does the same for the last change of the session.

## Keep labels across a cleanup

Do this **before** you quarantine files. Save the labels of each clip that you tagged:

```sh
pyvidsort tags export --clip CLIP_ID --portable --private --output ~/clip-labels.json
```

Use a new file name for each clip. `--private` adds your notes, the client and the location. Keep these files to yourself.

After a restore and a new scan, find the new ID of the clip and load the labels:

```sh
pyvidsort find --volume SHOOT --path Copies/clip.mp4
pyvidsort tags import ~/clip-labels.json --volume SHOOT --clip NEW_CLIP_ID --match-by-content --private --preview
pyvidsort tags import ~/clip-labels.json --volume SHOOT --clip NEW_CLIP_ID --match-by-content --private --apply
```

This brings back keywords, rating, project, saved ranges, notes, client and location. **Notes, client and location need `--private` in the export and in the import.** If it is missing in one of them, they stay behind and no message tells you. To check, run `pyvidsort history NEW_CLIP_ID` and look for your notes in the first line.

Decisions such as Keep or Reject are never in this file. Decide again.

**Did you forget to save the labels?** If you still have the old clip ID, for example in the terminal window, `pyvidsort history OLD_CLIP_ID` shows the old labels. Enter them again by hand.

## If it looks different

- **The list is empty**: nothing is in quarantine for this name. Check the volume name with `pyvidsort catalog stats`. Look at earlier events with `pyvidsort restore --volume SHOOT --history`, which also works without the drive.
- **`Choose outstanding recovery IDs or a pending plan revision`**: the file was already restored or purged, or the ID has a typing error.
- **`The device number at this path changed.`** or, from a scan, **`changed location or identity`**, although the right drive is connected: macOS can give a drive a new number when you connect it again. Your files are safe. Follow [restore after the device number changed](../guide/cleanup.md#restore-after-the-device-number-changed). Do not use `scan --confirm-root` before that.
- **`Journal entry … is damaged`**: you can still restore all other files. Do not change anything in the folder `.pyvidsort-quarantine`. [A damaged journal entry](../guide/cleanup.md#a-damaged-journal-entry) says where the file of this entry can be.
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
