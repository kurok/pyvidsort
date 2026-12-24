# Copy videos into folders by date or format

Use `organize` to copy the videos of one folder into subfolders, one per month or
one per file format. The originals stay where they are.

Do not use it in these cases:

- You want proof that each copy is identical, or you want to include LRF previews and
  sidecar files. Use [verified keeper
  archives](batch-and-exchange.md#verified-keeper-archives).
- You want to find duplicates or free space. Start with [duplicates](duplicates.md).
- You want a backup of a camera card. `organize` leaves out many camera files, see
  [what it copies](#what-it-copies).

`organize` works without FFmpeg and does not use your catalog.

## Preview, then copy

1. Preview the copy. Nothing is written.

   ```sh
   pyvidsort organize /Volumes/SHOOT/Clips ~/Videos/sorted
   ```

   ```text
   Would copy /Volumes/SHOOT/Clips/clip.mp4 -> /Users/you/Videos/sorted/2024/07/clip.mp4
   ```

2. Check the names and folders in the list.

3. Check that the destination has enough free space. `organize` does not check this
   for you.

4. Run the same command with `--apply`.

   ```sh
   pyvidsort organize /Volumes/SHOOT/Clips ~/Videos/sorted --apply
   ```

   ```text
   Copied /Volumes/SHOOT/Clips/clip.mp4 -> /Users/you/Videos/sorted/2024/07/clip.mp4
   Clips: 1. Copied: 1. Already there with the same content: 0.
   ```

You can run the command again later. Files that are already in place are
compared, then skipped if they are the same.

## Choose the folders

| Option | Folder for `clip.mp4` | Based on |
| --- | --- | --- |
| `--by date` (default) | `2024/07/clip.mp4` | The time the file was last changed, in the time zone of your computer |
| `--by format` | `mp4/clip.mp4` | The file extension in lower case |

The file date is not always the day you filmed. Some programs set a new date when
they copy or export a file. Look at the preview before you copy. The copy keeps the
file date of the original. FAT32 drives round it down by up to two seconds.

## What it copies

- **Only one folder.** Files in subfolders are not copied. Run the command once for
  each folder. `Nothing to copy.` means that the folder itself holds no video in a
  supported format. Its subfolders can still hold clips. The message says how many
  subfolders were not read, including hidden ones.
- **Only these formats:** `.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, `.m4v`, `.wmv`,
  `.flv`, `.mpg`, `.mpeg`, `.3gp`, `.mts` and `.m2ts`.
- **Not copied, and not mentioned:** other files, such as raw camera formats, LRF
  previews, subtitles and sidecar files, and symbolic links.
- **Left out and counted:** on some drives, such as exFAT and FAT32, macOS adds small
  hidden files such as `._clip.mp4`. They are not videos. `organize` recognizes them by
  their name and content, like [`scan`](scanning.md#choose-what-to-include), and says how
  many it left out. Older versions also copied them.
- **Copied, with one exception:** a real video whose name starts with `._`. On drives
  such as exFAT, macOS can replace or delete `._clip.mp4` when it writes, moves or
  deletes `clip.mp4`. So `organize` does not copy a video named `._clip.mp4` if
  `clip.mp4` is in the source folder or at the destination. It also does not copy
  `clip.mp4` if the destination has a video named `._clip.mp4`. Give `._clip.mp4`
  another name, then run the command again.

## When a file already exists

`organize` never overwrites a file. The preview does not compare content. With
`--apply`, it compares files of the same size byte by byte.

| What it finds at the destination | What happens |
| --- | --- |
| Preview: a file with the same name and size | `Would compare ... (same size, content not compared)` |
| `--apply`: the same content | `Skipping existing ... (same content)` |
| `--apply`: the same size, other content | `Not copied. ... exists with the same size but different content.` It is another clip, or one of the files is damaged. |
| `--apply`: a file that cannot be read or changes | `Not copied. ... exists but could not be compared (...)` Solve the named problem, then run the command again. |
| Another size, or something that is not a file, for example a link or a folder | `Not copied. ... exists with a different size or type.` Play or compare both files before you delete one. It can be another clip, or an incomplete copy from an old version of pyvidsort. |
| `clip.mp4` for a video named `._clip.mp4`, or the other way round | `Not copied. ... is not safe to copy.` See [What it copies](#what-it-copies). |
| The source file itself, for example through a linked folder | `Not copied. ... the drive reports it as the source file itself, not a second copy.` Deleting one can delete both. Choose a destination folder that does not contain the source folder or link to it. |

Equal files are read in full on every run. A rerun over large clips can take as long
as the first copy.

**A copy can have another file date than its source.** `The file date of ... is ...,
but ... has ...` appears if the dates differ by more than two seconds, also after a new
copy to a drive that cannot store the date. The content is the same, and the exit status
stays `0`. `organize` does not change the date of an existing file, because you could
have set it yourself. Common reasons:

- An older version of pyvidsort was stopped before it set the date.
- You or a program changed the date of one file.
- One drive uses FAT32. It stores no time zone, so its dates can shift when your computer
  changes to summer time or to another time zone.

To give the copy the date of its source, run:

```sh
touch -r /Volumes/SHOOT/Clips/clip.mp4 ~/Videos/sorted/2024/07/clip.mp4
```

**Cameras reuse file names.** Two different clips can both be called `clip.mp4`. The
second one is reported and not copied. Use a separate destination for each camera or
card, for example `~/Videos/sorted/camera-a`. If both clips are in the same source
folder and their names differ only in case, give one of them another name.

## Check the copies

`organize` checks that each copy has the full length. It does not read the copy again.

**Eject an external drive normally before you unplug it, also after a run without
errors.** After a line `Copied`, your computer can still be writing this clip to the
drive. Only at the end, `organize` asks the drive to store all clips, and then prints the
line that starts with `Clips:`. On Linux, the system waits for the drive to store each clip
and each folder. Some drives ignore such a request, on macOS and on Linux.

`pyvidsort could not confirm that the destination drive has stored every file.` means that
the drive or your system refused this request. The clips are copied, and the exit status
does not change.

**Do not erase a card or delete the source folder before you have compared everything.**
If the copies are on an external drive, eject it and connect it again first. Then your
computer reads the files from the drive and not from its memory. Scan both folders into a
temporary catalog, then compare them byte by byte.

```sh
pyvidsort scan /Volumes/SHOOT/Clips --volume CLIPS --work-dir ~/copy-check
pyvidsort scan ~/Videos/sorted -r --volume SORTED --work-dir ~/copy-check
pyvidsort duplicates --volume CLIPS --keeper-volume SORTED --exact --work-dir ~/copy-check
```

```text
Keep [SORTED] 2024/07/clip.mp4 (preferred volume, first path alphabetically)
  Identical: [CLIPS] clip.mp4
...
Videos on [CLIPS] with an identical copy on [SORTED]: 1 of 2
  Without one: 1 · 'new.mp4'
```

Look at the line that starts with `Videos on [CLIPS]`. Every video in the scan of the
source folder has a verified copy only if both numbers are the same. The next lines name
the videos `Without one` and those that were `Not compared`, with the cause. Do not delete
any of these source files before you have checked them in another way. [More about these
lines](duplicates.md#check-the-clips-of-a-camera-card).

**A group that starts with `Keep [CLIPS]` proves nothing about the copies.** It only
says that the source folder contains the same file twice. The report does not look at
photos or other files.

When you have read the result, delete the temporary catalog with
`rm -r ~/copy-check`. It keeps this check apart from your normal catalog. There, two
volume names for the same files would block [cleanup](cleanup.md#overlapping-folders-and-copied-drives).

A copy on the same drive is not a backup. Keep a second copy on another drive before
you erase the source.

## If the copy stops

A copy gets its final name only when it is complete. Run the same command again to
copy the remaining files.

If a problem stops the run, the message `The copy is not complete.` names the clip where
it stopped. Clips are copied in the order of their names.

**If the destination drive was lost, the last clips with a line `Copied` can be missing
too.** Your computer had not yet written them to the drive. Connect the drive and run the
same command again. It compares the clips that are there and copies what is missing.

- `The destination drive did not store all clips ...` The drive reported an error at the end
  of the run, or it was disconnected. Do the same as for a lost drive.
- `The last copied clips can be missing ...` The run had already stopped for another reason,
  which the next line names. The drive then did not confirm the clips that were copied
  before. Do the same as for a lost drive.
- `The source folder ... was disconnected, moved or replaced during the run.` The same
  message exists for the destination folder. Connect the right drive and run the command
  again. The run also stops if the same card comes back, because pyvidsort cannot tell it
  from another card.
- `Not copied. ... disappeared during the run.` or `... is no longer a file.` Only this
  clip is affected. The other clips are still copied. Look for the clip before you erase
  the source.
- `Not copied. ... could not be checked (Permission denied).` Your account cannot open the
  file or its folder. Change the access rights and run the command again.
- Ctrl-C removes the unfinished copy. If the destination drive is disconnected, the
  program is killed or the computer loses power, a hidden file such as
  `.pyvidsort-1a2b3c.part` can stay in the destination folder. You can delete it when no
  copy is running.
- Your computer refuses to eject a drive while `organize` uses it. Wait until the command
  has finished, then eject the drive.
- `... changed during the copy. Rerun to try again.` The source file changed. Wait
  until the recording or transfer is finished.
- `Another media job is running. Wait and retry.` Only one pyvidsort command can read
  media at a time.

In a script, use the exit status: `0` for success, `1` if at least one file was not
copied because it disappeared, could not be checked or is not safe to copy, or because the
existing file differs, could not be compared or is the source file itself, `2` if an error
stopped the run and `130` after Ctrl-C. A preview exits with `0` for separate files of
the same size, because it does not compare their content. `Nothing to copy.` also exits
with `0`.

## The older script

`pyvidsort.py` in the project folder does the same without an installation:

```sh
python3 pyvidsort.py /Volumes/SHOOT/Clips ~/Videos/sorted --by date --apply
```
