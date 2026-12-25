# Archive a finished project with verified copies

**Your situation.** The project Harbour is finished. The clips you want to keep are on `/Volumes/SHOOT`. You want copies on a second drive, `/Volumes/VAULT`, and you want to be sure that each copy is complete.

The archive command copies. It never moves or deletes the originals. After each copy it compares the content with the original.

## Before you start

- The second drive must have the format APFS on macOS. In Finder, select it and choose **File > Get Info**. exFAT and FAT32 are refused.
- Do not scan the archive folder, or the whole second drive, with the tool, neither before nor after. See [If it looks different](#if-it-looks-different).
- The second drive needs room for the copies plus 64 MiB.
- If you also want to look for exact copies on SHOOT, do [Free space on a USB drive](Free-space-on-a-USB-drive.md) first. Clips that you mark Keep never count as copies to remove there.

## 1. Mark the clips you want to keep

Mark every clip Keep. **An unmarked clip is left out of the archive, and no message tells you.** List the clips and copy the IDs, which are the long codes at the start of the lines:

```sh
pyvidsort find --volume SHOOT --search Camera
pyvidsort decide CLIP_ID OTHER_CLIP_ID --keep --project Harbour --preview
pyvidsort decide CLIP_ID OTHER_CLIP_ID --keep --project Harbour --apply
```

## 2. Save them as a collection

```sh
pyvidsort find --volume SHOOT --project Harbour --choice keep --save-as harbour-keepers
```

```text
3 matches
af40dbc5b627fdfd8b6f657f3a25a818 'SHOOT' 'Camera/boat.mp4' …
83c55988faca1795d9069311a805eef8 'SHOOT' 'Camera/clip.mp4' …
1fa68ae82e7eee89df2687094267111c 'SHOOT' 'Interview/take-1.mp4' …
Saved the collection 'harbour-keepers'
```

**Check that nothing is missing.** Compare the list with all clips that the tool knows on this drive:

```sh
pyvidsort find --volume SHOOT
```

A clip that is only in the second list is not marked Keep or has another project. It is not copied. Go back to step 1 for it.

A collection is a saved search. If you mark more clips later, it includes them too.

## 3. Create the folder and preview

```sh
mkdir -p /Volumes/VAULT/Keepers
pyvidsort archive --collection harbour-keepers --dest /Volumes/VAULT/Keepers --preview
```

```text
Archive '/Volumes/VAULT/Keepers' 112691924 bytes to copy 2138980352 available
new 'SHOOT/Camera/boat.mp4'
new 'SHOOT/Camera/clip.mp4'
new 'SHOOT/Interview/take-1.mp4'
```

The first number is what will be copied. The second is the free space. Nothing has been written yet, and nothing has been compared.

Small files that belong to a clip, such as `.LRF`, `.XMP`, `.SRT` or `.XML`, are copied with it. Check them for private data if somebody else gets the archive. Sony's `C0001M01.XML`, `C0001R01.BIM`, `C0001I01.PPN` and `C0001M02.KLV` go with `C0001.MP4`.

A file with only a similar name, such as `clip.en.srt`, is named, not copied, and the command ends with status 1. Not every file is found, so look at the folder yourself if you renamed or copied clips. The guide explains [what to do with such a file](../guide/batch-and-exchange.md#which-sidecar-files-are-copied).

## 4. Copy

Do not disconnect a drive until the command ends.

```sh
pyvidsort archive --collection harbour-keepers --dest /Volumes/VAULT/Keepers --apply
```

```text
verified 'SHOOT/Camera/boat.mp4'
verified 'SHOOT/Camera/clip.mp4'
verified 'SHOOT/Interview/take-1.mp4'
Private manifest '~/.pyvidsort/archive-4df99412709054223083d32a.jsonl'
```

Every clip must say `verified`. This means that the tool read the copy back and compared it. The computer can take this data from its memory and not from the drive, so do step 5 too. The copies are in `/Volumes/VAULT/Keepers/SHOOT/`, in the same folders as on the first drive. The manifest is the record of the run. It stays on your computer.

## 5. Check the archive again

Eject VAULT and connect it again. Now the computer must read the copies from the drive. Connect both drives and compare the copies with the originals:

```sh
pyvidsort archive --collection harbour-keepers --dest /Volumes/VAULT/Keepers --resume --apply
```

```text
reverified 'SHOOT/Camera/boat.mp4'
…
```

Every clip must say `reverified`. Also open one or two of the copies in a video player.

### If the tool does not know the archive any more

```text
An untracked archive destination exists: 'SHOOT/Camera/boat.mp4'.
```

macOS can give a drive a new device number when you connect it again. The tool then no longer recognizes its own copies, and this check stops working for this folder. Your copies are not damaged by this. The tool also says this if you use another work directory.

Compare the files without the tool instead. The first command reads the copies and the originals in full and counts the files that are the same. The second one counts the files in the archive:

```sh
diff -rqs -x '.*' /Volumes/VAULT/Keepers/SHOOT /Volumes/SHOOT | grep -c "identical$"
find /Volumes/VAULT/Keepers/SHOOT -name '.*' -prune -o -type f -print | wc -l
```

```text
3
       3
```

**Both numbers must be the same and not 0, there must be no error message, and the number must fit your list from step 2.** Files such as `.XMP` that belong to a clip count too. Files and folders whose names start with a dot are left out. If your list from step 2 has such a clip, this check says nothing about it, so do not delete its original. [Step 2 of the camera card page](Copy-a-camera-card-into-dated-folders.md#2-compare-the-whole-copy-with-the-card) has a command that names the files if the numbers differ. For it, enter `card='/Volumes/VAULT/Keepers/SHOOT'` and `copy='/Volumes/SHOOT'`. Do not delete the original of a file with `NOT`. Archive it again into a new, empty folder.

To archive more clips, choose a new, empty folder with `--dest`.

## If the copy is interrupted

If you press Ctrl-C, you see `Archive interrupted.` and the name of the manifest. Finished copies stay. **Leave VAULT connected until you have continued.** After a new connection, the tool may not know the unfinished archive any more. Then you must start again in a new, empty folder.

Run the same command with `--resume --preview` and then `--resume --apply`. The tool continues the unfinished file:

```text
resume 'SHOOT/Camera/clip.mp4'
```

An interruption by Ctrl-C was tested. Loss of power during the copy was not. If the power failed or a drive was pulled out, do the check in step 5 and play the copies. If the tool no longer knows the archive, use the full comparison there.

## If it looks different

- **`The collection 'harbour-keepers' already exists.`**: you saved a search under this name before. It did not change. To save the filters of step 2 under this name, add `--replace` to the command.
- **`Archive needs an explicit whole-clip Keep decision.`**: this clip is not marked Keep. Go back to step 1.
- **`An untracked archive destination exists`**: see [If the tool does not know the archive any more](#if-the-tool-does-not-know-the-archive-any-more).
- **`Tracked destination … Repeat the command with --resume to check or complete this copy and to add new clips.`**: these clips are already in the folder. Add `--resume`. The tool then checks them again and copies only the clips that are new in the collection.
- **`Tracked destination … Resume requires the original selection and sources.`**: the original is no longer the file that was copied, or SHOOT has a new device number. The tool leaves the copy as it is. To archive the present file, choose a new, empty folder with `--dest`.
- **`This volume lacks verified exclusive rename support. Review only.`**: the second drive is exFAT or FAT32. Use an APFS drive. Do not reformat a drive that holds files.
- **`The destination overlaps a scanned folder: volume 'VAULT' at …`**: the destination is inside a folder that you scanned with the tool, or the reverse. Your copies are not damaged by this. Choose a new folder outside every scanned folder. If you scanned the whole drive, use another drive. The guide says [what else you can do](../guide/batch-and-exchange.md#if-you-scanned-the-archive-folder).
- **`Archive and source or work folders must be separate.`**: the destination is inside the private work directory of the tool, or the reverse. Choose a folder on the second drive.
- **`Unsupported camera structure, recording lock or protected media.`**: the clip is protected, for example by a camera folder such as `DCIM`, a raw format or a `.lock` file. Repeat your scan with `--details` and look up the reason in [why a recording is protected](../guide/scanning.md#why-a-recording-is-protected). For a camera folder, copy the whole card. See [Copy a camera card into dated folders](Copy-a-camera-card-into-dated-folders.md).
- **`The folder … does not exist`** for the destination: create the folder as in step 3.

## How to undo

The originals are unchanged, so there is nothing to restore. If you do not want the copies, and the originals are still in their place, move the folder on the second drive to the Trash. Check first that you selected the folder on VAULT and not the one on SHOOT.

## What the tool does not do

- It does not delete the originals after the copy. **Before you delete an original yourself, you need two copies on two different drives, and a full comparison of both with the originals.** Use the two commands in step 5 for each copy. Then run the first one again without `| grep -c "identical$"`. **Delete only originals that it names as `identical`.** A line with `Only in /Volumes/SHOOT` names files that are not in the archive. A clip that opens and plays is not proof, because damage can be anywhere in the file.
- It does not copy your project files, music or graphics. Archive those with your editing program or by hand.
- It does not put your tags into the copies. Save them with `pyvidsort tags export --volume SHOOT --format csv --output ~/harbour-tags.csv` and keep the file with the archive.

Other folder layouts and the limits are in the [guide to verified keeper archives](../guide/batch-and-exchange.md#verified-keeper-archives).
