# Free space on a USB drive

**Your situation.** The drive `/Volumes/SHOOT` is almost full. You think that some folders hold the same files twice. You want the space back without losing the only copy of anything.

This page removes **exact copies only**, and one file of each group always stays. An exact copy has the same content as the other file, byte for byte. Deletion is the last step, and you can stop before it.

> **Before you start**
>
> - Make a backup on a different drive. Cleanup is experimental, and power loss during a write has not been tested.
> - If you have never used the tool, do the [practice page](Try-it-safely-with-sample-clips.md) first.
> - Finish all copying to the drive and close programs that use it.
> - If you tagged or rated clips on this drive with an earlier version of the tool, scan it once with `--profile light` first. Then these labels [come back when you bring a file back](Undo-a-cleanup-or-get-files-back.md#keep-labels-across-a-cleanup).

## 1. Check the format of the drive

In Finder, select the drive and choose **File > Get Info**. Look at **Format**.

| Format | What works |
| --- | --- |
| APFS | All steps on this page |
| Mac OS Extended | All steps worked in one test with a small disk image. The guide does not list this format as tested. Start with one copy. |
| ExFAT or MS-DOS (FAT32) | Steps 2 and 3 only. The tool can show the copies, but cannot remove them. See [If the drive is exFAT or FAT32](#if-the-drive-is-exfat-or-fat32). |

Most new USB drives and camera cards use exFAT. Do not reformat a drive to change this. Reformatting deletes everything on it.

## 2. Scan the drive

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

```text
SHOOT: 6 videos, 276,040,033 bytes, 0 protected, 0 reused probes
Free space: 2,723,201,024 bytes
…
  Camera: 176,440,130 bytes
  Copies: 99,599,903 bytes
```

Scanning only reads. It shows how much each folder holds.

## 3. List the exact copies

```sh
pyvidsort duplicates --volume SHOOT --exact --prefer 'Camera/*'
```

```text
Keep Camera/clip.mp4 (preferred path)
  Identical: Copies/clip.mp4
Keep Camera/boat.mp4 (preferred path)
  Identical: Copies/boat copy.mp4
2 verified groups, 0 excluded, 99,599,903 potential bytes
Logical estimate only. Shared or compressed storage may free less.
```

Put the folder you want to keep in `--prefer`. The names are relative to the drive, so write `Camera/*` and not `/Volumes/SHOOT/Camera/*`.

If the total is lower than you expect, look at the lines with `excluded`. The tool never counts clips that you marked Keep, Protected or Later, favorites, and clips in camera folders such as `DCIM`. **If you already marked the good file Keep, the list still shows its copies, but one of them stays too.** With one other copy, nothing is left to count. So do this page first and mark keepers afterwards. The guide lists [more reasons](../guide/troubleshooting.md#a-copy-is-missing-from-the-exact-report).

## 4. Choose what may go

```sh
pyvidsort review --volume SHOOT --goal 100MiB --evidence exact --prefer 'Camera/*' --interactive
```

**If an editing project uses one of these files, close this step with `q` and look first.** A project that uses the file under **Review** loses its clip when the file moves. Skip such a file.

`--goal` is the space you want, for example `20GiB`. For each copy you see the file under **Review** and the exact copy that stays under **Reference**:

```text
Review 762c4c56d8ec6db67a726feabf9a3f20 'Copies/clip.mp4' 61245614 B …
Reference 83c55988faca1795d9069311a805eef8 'Camera/clip.mp4' 61245614 B …
  Seek 0 s Full byte comparison matched. …
Keep [k], protect [p], later [l], reject [r], skip [Enter], quit [q] >
```

Open both files in a video player if you are not sure. Then type `r`, `REJECT` and a reason, or press Enter to skip. This records your decision. No file moves.

After `r`, the tool names the exact copy that it found and asks for `REJECT`. Check that you keep that copy. If the tool knows no exact copy, or if you rejected it a moment ago, it says `This may be unique` instead.

## 5. Make a plan and read it

```sh
pyvidsort plan --volume SHOOT --out ~/cleanup.json --goal 100MiB
```

```text
ac42925fbd1075bec9ef954f208a306b 'Copies/clip.mp4' 61245614 bytes
  Quarantine '.pyvidsort-quarantine/ac42925fbd1075bec9ef954f208a306b/original.mp4'
  Reject 'Same file as Camera/clip.mp4'
  Verified survivor 'Camera/clip.mp4'
…
Quarantine frees 0 bytes. Estimated staging 0 bytes.
Projected after separate purge 99599903 bytes. Unmet goal 5257697 bytes. Guaranteed 0.
```

Every file must have a **Verified survivor** line. If you see **LAST COPY** instead, you rejected a file that exists only once. Stop and take the decision back. The code in the plan is not the clip ID, so look it up first:

```sh
pyvidsort find --volume SHOOT --choice reject
pyvidsort decide CLIP_ID --undecided
```

Then make a new plan with a new file name.

One clip can stop the whole plan. Nothing moves, and the message names the clip:

```text
Error: Changed on disk since the scan: 1 of 2 recordings in this plan.
  71e7056441553c4555617dcd07e52d79 'Copies/clip.mp4' · changed
```

- **`Changed on disk since the scan`**: scan again as in step 2. Then review the clip again as in step 4, because your decision was only valid for the old version.
- **`Protected since the review`**: A file beside the clip protects it. An older version may not have known its name. Run the printed command to cancel the reject.
- **`Recover interrupted operations first`**: an earlier cleanup did not finish. See [Undo a cleanup or get files back](Undo-a-cleanup-or-get-files-back.md#if-it-looks-different). If new plans stay blocked, read [a damaged journal entry](../guide/cleanup.md#a-damaged-journal-entry).

[Why a plan is blocked](../guide/cleanup.md#why-a-plan-is-blocked) explains the other cases.

This message does not stop the plan:

```text
1 file looks like part of a clip, but its name does not match any clip. Only reported, not moved or copied: 'Copies/clip.en.srt'.
```

The clip will move and this file will stay. If you need both together, do not use the plan. Read [files that look like part of a clip](../guide/scanning.md#files-that-look-like-part-of-a-clip) first.

## 6. Move the copies to quarantine

> **Leave the records alone.** Until you finish step 8, do not delete or change the hidden folder `.pyvidsort-quarantine` on the drive or the folder `~/.pyvidsort` on your computer. Without them, the tool cannot bring files back.
>
> The file that stays does not get the labels of the copy. If you need them there, use a [labels file](../guide/library.md#copy-labels-to-another-drive).

```sh
pyvidsort quarantine --plan ~/cleanup.json --apply
```

Type the phrase that the tool shows, for example `QUARANTINE 9ff56151`. Enter alone cancels. Do not unplug the drive until the command ends.

The answer shows each file with the word `applied` and no error below. It also reminds you to scan the volume again. The copies are now in the hidden folder `.pyvidsort-quarantine` on the same drive. **The drive has no more free space than before.** That is intended: you can still bring everything back.

Is this your first cleanup? Then bring one file back as a test before you ever delete one. [Undo a cleanup or get files back](Undo-a-cleanup-or-get-files-back.md) shows how. Afterwards, repeat steps 2 to 6 for this file, with a new plan name.

## 7. Check for a while

**Leave the drive connected during this time if you can.** See the end of this step.

Scan again, always with `-r`. Then use the drive as usual. Open your editing projects and look for missing clips.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

```text
2 clips left the list (2 with labels or a choice): not found under the listed name, for example after a deletion, move, rename or quarantine.
```

These are the clips that you moved to quarantine, so the number must fit. If something is missing in a project, go to [Undo a cleanup or get files back](Undo-a-cleanup-or-get-files-back.md). Take days for this step, not minutes.

**If you disconnect the drive**, macOS can give it a new device number when you connect it again. Then scan, restore and purge all stop. The scan says:

```text
Error: 'SHOOT' changed location or identity. Check the drive, then use --confirm-root or choose a new --volume name. A scan with --confirm-root gives every clip a new ID. Labels and choices of 12 clips move to the new ID if the recording has not changed. The scan reports the others. A Reject can need a new decision.
```

Restore and purge say `The device number at this path changed.` Your files are safe, also those in quarantine. **Do not use `--confirm-root` now.** Do this instead:

1. Eject the drive and connect it again. Sometimes the old number returns, and everything works as before.
2. If not, bring all files back with [restore after the device number changed](../guide/cleanup.md#restore-after-the-device-number-changed). That guide also tells you when to use `--confirm-root`. After you use it, [the scan moves the labels to the new clip IDs](Find-an-old-clip-with-the-drive-unplugged.md#when-the-connected-drive-is-not-recognized).
3. Start again with step 2 of this page. The tool does not purge anything before a new scan and a new review.

## 8. Delete for good

> **This cannot be undone.** Do it only if you have a separate backup, you brought back one file as a test, and step 7 showed no problem.

List the files in quarantine:

```sh
pyvidsort purge --volume SHOOT
```

```text
Quarantine history · 'SHOOT'
8daab9a9ff5d7535904839a69f520a41 applied 'Copies/clip.mp4'
3050b6bf12a55ce0201b1fad2ce5c16a applied 'Copies/boat copy.mp4'
```

Choose a line with the word `applied`. Lines with `restored` or `purged` are finished. Preview this one file, and use the code at the start of its line as `OPERATION_ID`:

```sh
pyvidsort purge --volume SHOOT OPERATION_ID --preview
```

```text
  Remove '.pyvidsort-quarantine/8daab9a9ff5d7535904839a69f520a41/original.mp4' · 61,245,614 bytes
  Verified exact copy · 'Camera/clip.mp4' · 61,245,614 bytes
```

The second line names the file that stays. Open it and watch a part of it. Then delete:

```sh
pyvidsort purge --volume SHOOT OPERATION_ID --apply
```

Type the phrase, for example `PURGE 3C115A17`. In the answer, `delta_bytes` is the space that the drive gained:

```text
"survivor": "Camera/clip.mp4",
"logical_bytes": 61245614,
"delta_bytes": 61231104
```

Scan again before you make another plan.

## If the drive is exFAT or FAT32

The tool cannot move files safely on these formats. Step 5 stops with this message, and nothing has moved:

```text
Error: This volume lacks verified exclusive rename support. Review only.
```

**Leave all files in place.** Do not repeat the step by hand in Finder, and do not reformat the drive. Without the tool, nothing checks that the last good copy stays.

You can still use the drive for searching, tagging and comparing. For more room, copy the clips that you want to keep to an APFS drive. [Archive a finished project with verified copies](Archive-a-finished-project-with-verified-copies.md) shows how. The guide lists the [supported drives](../guide/cleanup.md#supported-drives).

## If it looks different

- **`File changed since inventory`** or **`The file was moved, renamed, replaced or deleted since the last scan`**: the drive changed after the last scan. Scan again, then review the clip again.
- **`… already exists, and pyvidsort does not replace it`** for the plan: choose a new plan name. The tool does not overwrite plans.
- **`The phrase did not match, so nothing was removed`**: the phrase was mistyped. Each phrase works only once. Run the command again and type the new phrase.
- **`Purge approval missing, expired or already consumed`**: five minutes passed. Nothing was deleted. Run the command again and type the new phrase.
- **Another message**: look it up under [Cleanup in troubleshooting](../guide/troubleshooting.md#cleanup). A refusal means that the tool could not prove that a step is safe. Do not do the step by hand instead.
- **Less space than expected**: the figures count file sizes. macOS may free the space later.

## What the tool does not do

- It does not delete takes that only look alike. A file that exists once can be moved to quarantine and back, but not purged.
- It does not count a copy on another drive as a reason to delete the last file on this one.
- It does not delete preview files (`.LRF`) together with a clip unless you [ask for it](../guide/cleanup.md#quarantine-a-duplicate-and-its-lrf).
