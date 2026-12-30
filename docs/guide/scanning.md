# Scan a drive or folder

A scan makes a list of your recordings in a private catalog on your computer.
Every other command works from that list. Scanning only reads. It never
changes, moves or renames a recording.

New to pyvidsort? Follow [getting started](getting-started.md) first. The
[glossary](glossary.md) explains words such as volume, catalog and probe.

## Check your tools

```sh
pyvidsort doctor --redact
```

The report contains no paths or version numbers, so you can share it when you
ask for help.

| Field | What it tells you |
| --- | --- |
| `ffmpeg_available`, `ffprobe_available` | The program is installed and starts. |
| `ffprobe_fd_input` | Must be `true` before a scan can collect durations and codecs. |
| `ffmpeg_fd_input` | Must be `true` before any command can look at pictures or sound. |
| `video_decoders_count` | How many video formats your FFmpeg build lists. |
| `free_bytes` | Free space on the disk that holds the private work directory. |
| `missing` | The programs and extras that are not there, and what needs them. Without `--redact` it also says how to install each one. |
| `native_visual` | The [optional Rust extension](duplicates.md#optional-rust-acceleration) is active. |

If FFmpeg or ffprobe is missing or does not fit, `status` is `partial` and the exit status is
1. Missing extras, and programs for one task such as `exiftool`, do not change the status.

You can list files and find exact copies without FFmpeg. For everything else,
install it. On macOS run `brew install ffmpeg`.

If a program is available but its `fd_input` field is `false`, or `doctor` says
`Reads a file that is already open: no`, your build cannot
read a file that is already open. pyvidsort needs this to be sure that it reads
the same file it listed. Install a different or newer FFmpeg build.

`pyvidsort doctor --json` adds local paths, versions and decoder names. Keep
that version private.

pyvidsort runs on macOS and Linux with Python 3.9 or later. Native Windows is not
supported.

## Try your own footage

Practice on a few copies before you scan a real drive. Make a folder for them:

```sh
mkdir -p ~/pyvidsort-try
```

Put copies of a few clips there. Then scan it with a separate work directory:

```sh
export PYVIDSORT_HOME="$HOME/pyvidsort-try-catalog"
pyvidsort scan ~/pyvidsort-try -r --volume TRY
pyvidsort duplicates --volume TRY --exact
pyvidsort catalog stats
```

`PYVIDSORT_HOME` applies to this terminal window only. In a new window pyvidsort
uses its normal work directory again.

## Scan a USB drive

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

- `-r` includes the folders inside the drive. Without it the scan reads only the
  top folder.
- `--volume SHOOT` is the name you use for this drive in all later commands. If
  you leave it out, pyvidsort takes the folder name.
- `--profile light` also reads the duration, size, codec and audio tracks of
  each recording. It needs FFmpeg.

This is the result for a small folder of generated clips:

```text
SHOOT: 11 videos, 6,821,862 bytes, 3 protected, 0 reused probes
Free space: 967,234,584,576 bytes
LRF previews: 1/1 paired, 460,301 paired bytes (separate from duplicate savings)
  Recording issue: Camera/empty.mp4 (Empty)
  Recording issue: Camera/broken.mp4 (Unreadable or unsupported video)
  Backup: 703,870 bytes
  Camera: 4,229,007 bytes
  DCIM/100MEDIA: 311,287 bytes
  Exports: 1,577,698 bytes
  Protected Camera/empty.mp4: empty
  Protected DCIM/100MEDIA/walk.mp4: camera structure or possible span
  Protected Camera/broken.mp4: probe failed or changed
```

- **Protected** recordings stay in the catalog, but pyvidsort never counts them as
  space you could save. [See why a recording is protected](#why-a-recording-is-protected).
- **Recording issue** names a file pyvidsort could not read as video. This is a
  quick check of the streams. It does not prove that the other files are intact.
- **LRF previews** are the small copies that some DJI cameras save next to a
  recording. Their size is always listed separately.

Finish recording or copying before you scan. Then
[find duplicates](duplicates.md), [look for useful moments](finding-moments.md)
or [open the library](library.md).

A light or deep scan also names clips without a duration, for example a stream or an unfinished
recording:

```text
1 clip has no duration: 'live.mkv'. analyze, quality, redundancy, rank, compare, suggest-tags and duplicates --similar skip it. The file records no usable duration. Another scan cannot add it unless the file has changed. This is common for a streamed or unfinished recording. Keep the original, write a remuxed copy with ffmpeg -n -i INPUT -map 0 -c copy OUTPUT and scan the copy.
```

The exit status stays 0, because the list is complete. See
[a clip without a duration](duplicates.md#a-clip-without-a-duration). The text shows up to five
names and the total.

### Choose a profile

| Profile | What it does for each clip | Use it when |
| --- | --- | --- |
| `inventory` (default) | Reads file names, sizes and times. Opens no video, except [labeled clips that changed](#when-a-clip-gets-a-new-id). | You want a quick list or [exact copies](duplicates.md) only. |
| `light` | Runs ffprobe with a 512 KiB probe size, a 0.5-second analysis window and a 5-second timeout. | You want durations, playback, visual comparison or sorting by date. |
| `deep` | Runs ffprobe with an 8 MiB probe size, a 5-second analysis window and a 20-second timeout. | Light could not read a recording. |

The probe size and the window tell ffprobe how far to look. They do not limit
how much it reads from the drive.

A light scan stores the codec, dimensions, rotation, frame rate, duration,
creation time and audio tracks. Add `--details` to print them. A missing value
means unknown.

If FFmpeg is missing or cannot read open files, a light or deep scan still lists
the files. It prints a message and exits with status 1.

### Choose what to include

The scan looks for common video files, such as `.mp4`, `.mov`, `.mkv`, `.avi`,
`.mts` and `.webm`, and for camera raw formats, such as `.braw`, `.r3d`, `.mxf`
and `.dng`.

It skips symbolic links, other drives mounted inside the folder, trash folders,
the quarantine folder and [edits that pyvidsort made](#scan-after-a-trim).

It also leaves out the small helper files that macOS adds on drives such as exFAT, for
example `._clip.mp4`. It recognizes them by their name and their first 8 bytes. A real
video with such a name is listed. Give it a name without `._`: on these drives, macOS can
replace or delete `._clip.mp4` when it writes, moves or deletes `clip.mp4`. If the scan
cannot read such a file, it names the file and ends with status 1. Correct the access
rights, or leave the file out with `--exclude`, and scan again.

Leave out other folders with `--exclude`. You can repeat it.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --exclude 'Exports' --exclude '*/proxy/*'
```

Patterns are relative to the folder you scan. Upper and lower case matter, and
`*` also matches across folders. An accented letter matches however the drive
stores it. Put quotes around each pattern so that the terminal passes it on
unchanged.

## Why a recording is protected

A protected recording is never offered as a duplicate or as space to save. The
rules are cautious guesses from names and locations. They can protect a file
that you would be happy to delete.

| Reason in the report | What it means |
| --- | --- |
| `camera structure or possible span` | The clip is inside a folder of a camera card, such as `DCIM`, `AVCHD` or the Sony `M4ROOT`, or of an [exported Blu-ray disc](#exported-blu-ray-folders). Or it has an extension such as `.mts` that cameras use for split recordings. |
| `companion` | A file with the same name belongs to it, such as `.srt`, `.xmp`, `.xml`, `.thm` or `.wav`. The [Sony metadata files](#sony-metadata-files), such as `C0001M01.XML` and `C0001I01.PPN`, also belong to `C0001.MP4`. |
| `camera original` | It is a raw camera format, such as BRAW or R3D. |
| `hold marker` | You placed a [marker file](#hold-a-recording) next to it. |
| `possible active recording` | A `.lock`, `.tmp` or `.part` file suggests that it is still being written. |
| `ambiguous LRF` | More than one preview or recording has the same name, so pyvidsort cannot pair them. |
| `hard link` | The file has a second name on the same drive. Deleting one name frees nothing. |
| `same file as 'w/clip.mp4'` | The list shows one file under two paths, because a folder is [mounted twice](cleanup.md#a-folder-mounted-twice-in-one-volume). Deleting one removes both. |
| `empty` | The file contains no data. |
| `probe failed or changed` | ffprobe could not read it, and no light or deep scan has read it since. [What ends this](#a-clip-that-could-not-be-read). |
| `damaged catalog entry, scan again` | pyvidsort cannot read what it saved about the clip. The next scan [repairs this](troubleshooting.md#scanning). |
| `generated review edit` | pyvidsort made this file, and you used `--include-edits`. |

### A clip that could not be read

Only a light or deep scan that can read the clip ends this protection. It stays if you
change the access rights, rename the file or put another file in its place, because a
scan without a profile opens no video. The report then says:

```text
  Recording issue: clip.mp4 (Not checked since a scan could not read it. Scan with --profile light)
```

Repeat your scan command with `--profile light`. If light cannot read the clip, try
`--profile deep`. Both need ffprobe. No scan reads a clip while a `.lock`, `.tmp` or
`.part` file is beside it. Wait until the recording is finished and this file is gone. A
clip that no scan has tried to read is not protected for this reason.

A damaged catalog can show a zero size and old video details beside a read
error. When the saved file information shows a nonempty clip, a light scan
checks that conflicting result again. If it still fails, you cannot reject the
clip. After repairing the recording, add `--force` to repeat a cached failure.

### Camera cards

Everything inside a `DCIM` folder is protected. If you scan a
camera card, or a drive with a full copy of one, `duplicates` never counts the clips in
that folder as a saving. It only says [whether they have identical
copies](duplicates.md#check-the-clips-of-a-camera-card). [Visual comparison](duplicates.md#dji-previews-and-visual-comparison)
still includes those clips.

### Exported Blu-ray folders

Programs that make Blu-ray discs also create folders named `BDMV` and `CLIPINF`. From the
name alone, pyvidsort cannot tell such an export from a camera card. So it protects the clips
in it in the same way. A scan with `--details` names the reason:

```text
  Protected BDMV/STREAM/a.mp4: camera structure or possible span
```

The exact report leaves these clips out and you cannot reject them. An archive refuses them
with `Unsupported camera structure, recording lock or protected media.` No option turns this
off.

- **To keep the export**, copy the whole folder yourself. A disc needs all of its files.
- **To free its space**, first check that you still have the source clips and a backup. Then
  decide about the complete folder yourself, outside pyvidsort. Do not take single clips out
  of it.

### Sony metadata files

Sony cameras write the metadata of `C0001.MP4` to files with longer names. If these files
are in the same folder, pyvidsort treats them and the clip as one recording, also outside a
camera card folder. The clip is protected, and an
[archive](batch-and-exchange.md#verified-keeper-archives) copies all of them.

| Clip | Files that belong to it |
| --- | --- |
| `C0001.MP4` or `C0001.MXF` | `C0001M01.XML`, `C0001R01.BIM`, `C0001I01.PPN` and `C0001M02.KLV` |
| `C0001 2.MP4` | `C0001M01 2.XML`, `C0001R01 2.BIM`, `C0001I01 2.PPN` and `C0001M02 2.KLV` |
| `C0001 copy.MP4` | `C0001M01 copy.XML`, `C0001R01 copy.BIM`, `C0001I01 copy.PPN` and `C0001M02 copy.KLV` |
| `C0001 copy 2.MP4` | `C0001M01 copy 2.XML`, `C0001R01 copy 2.BIM`, `C0001I01 copy 2.PPN` and `C0001M02 copy 2.KLV` |

- The PPN file is called the picture pointer file, and the KLV file holds user metadata.
  pyvidsort does not read them. It only keeps them together with the clip.
- Upper and lower case do not matter. The letter and the number before the extension must be
  the same as in the table. `C0001I02.PPN` does not belong to `C0001.MP4` and is
  [only reported](#files-that-look-like-part-of-a-clip).
- An archive refuses MXF clips. Copy `C0001.MXF` and its files yourself.
- The last three rows are the names that Finder gives to copies when macOS runs in English.
  The ending must be the same: `C0001M01 2.XML` does not belong to `C0001.MP4`.
- Copies with other words, such as `C0001 Kopie.MP4` with `C0001M01 Kopie.XML`, or
  `C0001 (2).MP4` with `C0001M01 (2).XML`, are
  [only reported](#files-that-look-like-part-of-a-clip).
- If the folder also has a clip named `C0001M01.MP4`, the file `C0001M01.XML` protects both
  clips. The same is true for the other three types, for example for `C0001I01.MP4` and
  `C0001I01.PPN`.

**Did you scan such clips with an earlier version? Scan them again.** Earlier versions did not
know these names. The new scan can protect a clip that you
[rejected before](cleanup.md#why-a-plan-is-blocked). Until you scan again, `duplicates` can
still count the clip as space to save. A cleanup looks into the folder first. It then stops
with `Companion file or recording lock present` and the name of the file before it moves a file.

### Files that look like part of a clip

A sidecar file can have a name that is close to a clip but does not match it. pyvidsort then
cannot tell if it belongs to the clip, so it only reports the file:

```text
1 file looks like part of a clip, but its name does not match any clip. Only reported, not moved or copied: 'Camera/C0001M01 2.XML'.
```

This can happen if you renamed or copied only one of the two files, or if the copies have
names from Windows or from macOS in another language. If no other clip in the folder has the
matching name, these files are reported:

| Clip | Examples |
| --- | --- |
| `C0001.MP4` | `C0001M01 2.XML`, `C0001M02.XML`, `C0001I02.PPN`, `C0001 copy.xmp`, `C0001.en.srt`, `C0001.MP4.LRF` |
| `C0001 2.MP4` | `C0001M01.XML`, `C0001.xmp` |
| `C0001 Kopie.MP4`, `C0001 (2).MP4` or `C0001 beach.MP4` | `C0001M01.XML` and `C0001M01 Kopie.XML` |

**Not every file is found.** For example, `Copia de clip.xmp` next to `clip.mp4` is not
reported, and `clip.xmp` next to `clip Kopie.mp4` is not either. If you renamed or copied
clips, look at the other files in the folder yourself.

- The file does not protect the clip. But a file such as `C0001.MP4.LRF` stops a cleanup of
  `C0001.MP4` until you rename it to `C0001.LRF` or move it to a new empty folder. Rename it
  only if no file has the name `C0001.LRF` yet, because a rename can replace that file.
- A file that [`tags export --adjacent`](batch-and-exchange.md#export) wrote is not reported
  while its clip is in the folder. An example is `clip.mp4.pyvidsort.json` next to `clip.mp4`.
- A scan, a [cleanup plan](cleanup.md#step-2-plan) and an
  [archive](batch-and-exchange.md#verified-keeper-archives) name such files. The message
  shows up to five names and the total. `--json` lists all of them under `unmatched`.
- If the file belongs to the clip, give it the matching name and scan again. For
  `C0001 Kopie.MP4` this can be `C0001 Kopie.XML`. If you are not sure, open the file and
  compare it with the clip.
- An editing project can lose a file that you rename. Check your projects first.

### Hold a recording

To keep a recording out of every savings estimate, put an empty file next to it
and scan again. For `clip.mp4` you can use any of these names:

- `clip.keep` or `clip.protect`
- `clip.mp4.keep` or `clip.mp4.protect`
- `clip.LRF.keep` or `clip.LRF.protect`, if the clip has an LRF preview
- `clip.xmp.keep` or `clip.mp4.xmp.protect` to hold the clip through a sidecar name.
  The [matching rules](#sony-metadata-files) also apply to camera sidecars.
  The sidecar itself can be absent.

A file or folder named exactly `.keep` or `.protect` holds every clip directly in that
folder. The hold does not extend to subfolders. Names match regardless of letter case.
Cleanup checks again before moving a clip and before permanent removal, even when
the marker appeared after the last scan. Rescan to update the catalog and estimates.

The part before the last dot counts, also if it has only dots. So `..keep` protects `..mp4`.

```sh
touch /Volumes/SHOOT/Camera/clip.keep
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

pyvidsort reads only the name of the marker. If you delete the marker, scan again
to update the estimates. You can also protect a clip
[in the library](library.md) without writing to the drive.

## Scan again

Repeat the same command after you add, move or delete files. Unchanged clips keep
their saved results.

**Use the same folder, the same `-r` and the same `--exclude` options each time.**
Every completed scan replaces the list for that volume. Clips that it does not reach
leave the list, and `find` no longer shows them or their tags. Your files stay as they
are.

If you forget `-r`, the scan stops before it changes anything:

```text
Error: This scan has no -r, so 2 clips in subfolders would leave the list of 'SHOOT' (1 with labels or a choice). Nothing was changed. Add -r to scan the subfolders too, or --no-recursive to list only the top folder.
```

- To keep the subfolders, repeat the command with `-r`.
- To list only the top folder, add `--no-recursive`. You can keep this option in a
  script.

The scan stops only if listed clips in subfolders still exist and no `--exclude`
covers them.

A new `--exclude` applies at once. After every completed scan, pyvidsort says how many
clips left the list and why:

```text
1 clip left the list (1 with labels or a choice): covered by --exclude.
Labels and choices stay saved. Scan with the earlier options to list the clips that are still there.
```

| Text | In JSON | What it means |
| --- | --- | --- |
| `not found under the listed name` | `gone` | The scan found no such clip. You may have deleted, moved or renamed it, or it is in quarantine. |
| `probably listed under another name, folder or spelling` | `renamed` | A new clip in the list has the same file details, for example after you changed the letter case of a folder. [Check it and mark it again](#clips-with-another-name). |
| `not found ... in the folder that --confirm-root accepted` | `changed_root` | You confirmed another place for this volume name, and the clip is not there. It can still be in the earlier folder. |
| `in subfolders, which this scan did not read` | `subfolders` | You used `--no-recursive`. |
| `covered by --exclude` | `exclude` | A pattern matches the clip or its folder. |
| `edits made by pyvidsort` | `edits` | An earlier scan used `--include-edits`, and this one did not. |

Tags, ratings, ranges and choices of these clips stay saved, and their holds keep
blocking cleanup at the same file path. When a scan with the earlier options lists an
untouched file again, its labels are back.

The saved details of a clip that leaves the list are lost. A later light or deep scan
reads them again. On a large drive this takes time.

**Rescan drive** in the browser workspace reads all subfolders and does not know your
`--exclude` patterns, so it can add clips that your own scan leaves out. It leaves out
the [edits that pyvidsort made](#scan-after-a-trim).

FAT32 and exFAT drives can store file times in coarse steps. pyvidsort cannot be
sure that such a file is unchanged. A light or deep scan then reads the details
again each time, and later commands measure the pictures again.

If you suspect that a file changed but kept its size and time, add `--force`.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --force
```

This clears the saved details and measurements of that volume before the scan
starts. It also stops an old [batch report](batch-and-exchange.md) from being
used again. Use the light or deep profile here. An inventory scan cannot clear
the protection of [a clip that ffprobe failed to read](#a-clip-that-could-not-be-read).

### Clips with another name

The scan says `probably listed under another name` when a new clip in the list has the
file number, size and time of a clip that left it. It also says so for a clip of the same
size and name whose accents are stored in another form, for example after a copy to
another drive. It does not compare the pictures. A FAT32 drive can give the file
number of a deleted recording to a new one, so in rare cases this is another recording.

The report gives only the number of these clips. If another recording now has the earlier
name of a clip with labels, the scan gives both names:

```text
1 clip was probably listed under another name, which another recording has now: 'b.mp4' (earlier 'a.mp4'). Labels, choices and holds stay with the old path. Play the clip to check it, then mark it again.
```

Look for a recording that you renamed or moved:

1. Find it in the [library](library.md#offline-and-browser-search) and play it. Do this
   before you delete any other copy.
2. Mark it again. Labels, choices and holds stay with the old path, and the clip is
   `undecided`. Do not rely on an earlier choice to protect it from cleanup.
3. If the clip had a hold, set the same hold again. `pyvidsort history --volume SHOOT` lists
   the holds of the old path. They stay there, because the scan cannot check them any more.
   To take one back, [end the hold of the earlier file](library.md#end-a-hold-of-an-earlier-file).

### When a clip gets a new ID

A clip ID stands for one exact version of a file. At the next scan, a clip gets a new ID
if you restored it from quarantine, changed its permissions, gave it a Finder tag or
connected the drive at [another place or with another device
number](#when-a-drive-moves-or-looks-different).

The scan moves tags, ratings, ranges, notes, choices and holds to the new ID, but only if
the clip is the same recording. The path, file number, size and modification time must be
the same. In addition, one of these must be true:

- The change time is the same, and the drive has exact file times, as with APFS.
- A content sample is the same. It covers up to 256 KiB from four places in the file.
  pyvidsort reads it when you first label a clip version.

**The sample is not a comparison of the complete file.** If a program changes the file
between these places and puts back the modification time, the labels and a Keep still move.
A Reject does not.

```text
Labels and choices of 3 clips moved to a new clip ID. The file number, size and modification time match, and so does the change time or a content sample.
1 clip had a Reject that did not move. Check and decide again: 'day1/clip.mp4'
Labels and choices of 1 clip stay with an earlier version: the file at this path has changed or is another recording.
Their holds stay active: 'day2/clip.mp4'
To list these clips: pyvidsort history --volume SHOOT
```

**A Reject moves only if nothing about the file changed.** Otherwise the clip is
`undecided`, for example after a restore on an APFS drive.

If both the earlier and the listed version have labels, the scan joins them:

- **Holds:** the clip gets all holds that you did not take back. To end one, take back this
  same hold. If you release a passage, a hold on another passage stays.
- **Keywords and ranges:** the clip gets those of both versions. What you removed later stays
  removed.
- **Rating, choice, project, notes and other text:** your newest change counts, also if you
  cleared the value. But a Keep, Protected or Later decision and a project with a hold stay
  until you take them back.
- **Reject:** it does not return if you changed the clip later or if a hold is open.

A clip can show only one choice and one project. If two of them have a hold, both holds stay
active. Take back the one that you see and scan again. Then the clip shows the other one.

A [saved frame](library.md#save-a-private-reference-frame) does not move. Save it again. You can
then [delete the old one](library.md#delete-frames-that-no-clip-uses).

**Marks on passages do not move.** They stay with the exact file that you saw. The scan names
each mark that no longer fits, once, and the clips that it still protects. See
[end a mark of an earlier version](browser-review.md#end-a-mark-of-an-earlier-version).

The scan reports labels that stay with an earlier version once. If it could not read the
file, it tries again in the next scan.

| Text | In JSON | What to do |
| --- | --- | --- |
| `moved to a new clip ID` | `moved` | Nothing. |
| `had a Reject that did not move` | `rejects` | Look at the clip and decide again. |
| `the file at this path has changed or is another recording` | `changed` | Look at the new file and label it. |
| `could not check that this is the same recording` | `unchecked` | If the file could not be read, scan again. If you saved the labels with an earlier version of pyvidsort, there is no sample. Label the clip again. |
| `the listed clip shows another value` | `replaced` | A newer value or a hold replaced it. If you want the old value, set it again. |

`pyvidsort history --volume SHOOT` lists the labels that stayed with an earlier version,
also when the drive is not connected. It also lists all clips with a Reject that did not
move, until you decide again. To leave such a clip `undecided`, run
`pyvidsort decide CLIP_ID --undecided`.

**A hold that stayed with an earlier version keeps blocking cleanup at its path.** If you no
longer need it, [end the hold of the earlier file](library.md#end-a-hold-of-an-earlier-file).

A light or deep scan also takes the sample for labels that an earlier version of
pyvidsort saved. Do this once before you disconnect a FAT32, exFAT or HFS+ drive. These
drives have no exact file times.

### Scan after a trim

When pyvidsort trims a recording during [cleanup](cleanup.md), it writes a new
file and records it in a local journal. The next scan with the same work directory
and volume skips that file. It still takes up space on the drive.

The check compares the path, file identity, size and modification time with the
journal. It does not read the video. A file that only has a similar name still
appears in the scan.

The scan prints how many edits it skipped. In JSON, look for `excluded_edits`
and `excluded_edit_bytes`.

To list the edits, repeat your scan and add `--include-edits`.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --include-edits
```

They appear as protected recordings. pyvidsort cannot recognize an edit if you
use a new work directory, rename or change the file, or map the volume to another
folder. Check unfamiliar files yourself.

After any new scan, open review or recovery again before you restore something.
Permanent removal still checks the file that survives, even if the scan leaves
that edit out.

### When a drive moves or looks different

One volume name stands for one folder on one drive. The catalog remembers the
path, the device number and the folder's own number. If any of these change, the
scan stops:

```text
Error: 'SHOOT' changed location or identity. Check the drive, then use --confirm-root or choose a new --volume name. A scan with --confirm-root gives every clip a new ID. Labels and choices of 12 clips move to the new ID if the recording has not changed. The scan reports the others. A Reject can need a new decision.
```

1. Check that the right drive is connected. Drives can reuse these numbers, so
   look at the files too.
2. If the drive has files in quarantine, restore them first. If only the device
   number changed, see
   [restore after the device number changed](cleanup.md#restore-after-the-device-number-changed).
3. For a different drive, choose a new `--volume` name.
4. For the same drive in a new place, repeat your scan with `--confirm-root` and the
   same volume name. A second name for the same drive, or for a second mount of one of its
   folders, blocks [cleanup](cleanup.md#overlapping-folders-and-copied-drives) for both
   names.

After a confirmed move, the clips get new IDs. Labels, choices and holds
[move with each recording that has not changed](#when-a-clip-gets-a-new-id). Labels of
other files stay with the earlier version, and their holds keep blocking cleanup at the
same file path.

If you copied the files to another drive, they have other file numbers, and no labels move.
[Transfer the labels](library.md#copy-labels-to-another-drive) with a file instead.

**An image clone keeps the file numbers and times.** pyvidsort cannot tell it from the
original drive. If you scan a clone under the same volume name, all labels, holds and
Rejects move to it, and a cleanup then works on the clone. Use the same name only if the
clone replaces the original. Otherwise choose a new `--volume` name.

If the confirmed scan stops early, `pyvidsort find --offline-only` still shows the
earlier list with its tags. Check the drive and repeat the scan with
`--confirm-root`, or reconnect the original drive and scan it normally.

### When a scan stops early

A scan stays incomplete when a folder changes or cannot be reached, a file
disappears while pyvidsort reads it, the drive reports an error or you stop the
scan. Until a scan completes, comparisons refuse to run on that volume:

```text
Error: The last scan of volume 'SHOOT' is incomplete. This account has no access to 'day/locked'.
Allow access to it, then scan again: pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
Or leave it out. Its clips then leave the list: pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --exclude day/locked
```

The scan itself gives the same reason and the same commands. The commands repeat the folder
and the options of that scan, without its limits such as `--max-seconds`. They never contain
`--confirm-root`, also if that scan had it. Another drive can be at the same path now, so a
plain scan checks the drive first. Add `--confirm-root` yourself if it is the same drive.

- **No access.** Change the access rights of the folder. On a Mac, also check **Files and
  Folders** under **Privacy & Security** in the System Settings. If you use `--exclude`, no
  command looks at the recordings in that folder any more.
- **The scan stopped early.** The text says why, for example `Paused` or `Time budget reached`.
  The number of videos is then what the scan found before the stop, so `0 videos found in an
  incomplete scan` does not mean that the drive is empty. The line `The catalog lists 12 clips`
  counts the clips that pyvidsort still knows.
- **The drive was disconnected.** Reconnect it and repeat the same command.

What else to know:

- Your earlier list and tags stay searchable with `pyvidsort find --offline-only`.
- If a recording changed at the same path, the tags of the earlier version stay
  with that version. A complete scan lists the replacement as a new clip.
- One unsupported file, one file that holds only a thumbnail, one ffprobe timeout or
  one file without read access does not stop the scan. pyvidsort protects that clip
  and continues.

Never decide from an incomplete list which recordings are missing. The
[library guide](library.md#interrupted-scans) explains how to search after an
interrupted scan.

## Resource limits and recovery

You can stop a scan or an analysis at any time. Press Ctrl-C, then run the same
command again. Saved results are reused when the file, its times, the profile and the
FFmpeg tools are the same.

To pause from another window, create an empty file named `pause` in the work
directory:

```sh
touch ~/.pyvidsort/pause
```

To continue, delete the file and repeat your command:

```sh
rm ~/.pyvidsort/pause
```

These options work on `scan`, `analyze`, `duplicates`, `compare`, `quality`,
`redundancy`, `rank`, `inspect`, `reference`, `plan` and `web`.

| Option | Default | What it does |
| --- | --- | --- |
| `--max-seconds N` | no limit | Stops after about N seconds. |
| `--max-bytes N` | no limit | Stops when the job has charged N bytes. |
| `--duty 1-100` | `100` | Adds rest time. `50` rests about as long as it works. |
| `--min-free-mib N` | `0` | Stops when the work disk has less free space than this. |
| `--cache-mib N` | `128` | Sets the space for [saved pictures](#where-your-data-lives). Saved reference frames are kept above it. |

`compare` has its own defaults of 90 seconds and 128 GiB. In `web`, a list for a storage goal
stops after 120 seconds unless you set `--max-seconds`.

These limits are checked between steps. They keep a job in bounds, but the
operating system does not enforce them. The byte limit is deliberately high: it
charges the full length of a file for each probe, each visual seek and each piece
of sound, plus every read in a byte comparison. Listing files is free. The
reported `measured_read_bytes` covers byte comparisons only.

A scan also accepts `--threads 1` to `--threads 8`, with a default of 1. This is
a request to ffprobe. FFmpeg may still use extra helper threads.

### One media job at a time

Only one job reads media at a time for your user account, even with several work
directories. A second command stops with status 2:

```text
Error: Another media job is running. Wait and retry.
```

Wait for the first job, then repeat the command. Use `--resume` for a
[batch](batch-and-exchange.md) that finished in part. If a browser preview is
busy, try it again. Direct playback keeps working. A browser session accepts up
to eight preview requests and prepares one at a time.

The jobs coordinate through an empty file in `/tmp` whose name starts with
`.pyvidsort-worker`. Leave it in place. The lock ends when the program ends. The
[shared worker decision](../decisions/0026-shared-worker.md) has the details.

To measure what a scan costs on your own drive, see
[test a USB drive](../development/testing.md#test-a-usb-drive).
Earlier results are in the [walkthrough](../results/walkthrough.md) and the
[measurements from the README](../results/readme-measurements.md).

## Where your data lives

The catalog, your decisions and saved pictures live in one private work directory,
`~/.pyvidsort`. Choose another place with `--work-dir` or the `PYVIDSORT_HOME`
variable. Keep it outside the folders you scan. pyvidsort refuses to scan a folder
that contains the work directory or lies inside it.

```sh
pyvidsort catalog stats
```

This lists each volume with its state, `complete`, `incomplete`, `offline` or
`did not answer`, and the size of each database. The last one is a connected drive or network
share that does not react within 10 seconds. It says nothing about its files.

A scan saves no pictures. Only [saved reference frames](library.md#save-a-private-reference-frame) and
`analyze --cache-samples` keep small pictures for later. Browser review makes
temporary previews. When the saved pictures exceed `--cache-mib`, the temporary
samples you used least recently are deleted. Reference frames are kept, and a
message tells you if they alone need more space than the limit. `catalog stats`
shows their number and size. To delete
all saved pictures:

```sh
pyvidsort cache prune --max-mib 0
```

This removes saved reference frames too. It does not touch recordings, tags or
decisions. To delete only the frames of clips that changed or left the list, see
[delete frames that no clip uses](library.md#delete-frames-that-no-clip-uses).

## Use a scan in a script

Add `--json` for a full report with private paths, or `--redact` for counts and
totals only. Progress messages go to the error stream, so they do not mix with
the report. Every report contains `schema`, `command` and `status`.

The [exit status](commands.md#exit-status) tells a script how the command ended. A
light or deep scan can list every folder and still exit with status 1, because one
recording could not be read or holds only a thumbnail. The list is usable. In JSON,
`complete` is then `true`, and `errors` and `warnings` say what happened.

`unlisted` counts the clips that left the list, for each
[reason](#scan-again). `clips` is the number of clips, and `labeled` is how many of them
have labels, ranges or a choice. `remapped` is `true` if `--confirm-root` gave the volume
name another place. These counts alone do not change the exit status. If pyvidsort cannot
read the labels, `labeled` is `null` and the scan ends with status 1.

`unmatched` lists the [files that look like part of a clip](#files-that-look-like-part-of-a-clip).
They do not change the exit status of a scan.

`labels` counts the clips whose labels [moved to a new ID or stayed
behind](#when-a-clip-gets-a-new-id). `rejects_to_review` lists the paths of rejections that
did not move. `holds_to_review` lists the paths of holds that stay with an earlier version.
If pyvidsort could not read the labels, `labels` is `null`. It is also `null` if the scan is
not complete.

`marks_to_review` lists the marks on passages that fitted before this scan and do not fit any
more. `protects` has the paths of this volume that a mark still keeps out of cleanup, and
`no_longer_protects` those that it kept out before. If pyvidsort could not read the marks, `marks_to_review` is
`null`. It does not change the exit status.

`renamed_to_review` lists each clip whose earlier name [another recording has
now](#clips-with-another-name), as `path` and `earlier_path`. `without_duration` lists the paths
of clips without a usable duration. Neither changes the exit status.

If `complete` is `false`, `incomplete` says why: `stopped` is the reason of an early stop,
`unread` has up to five folders or files that could not be read, and `unread_count` their
number. `errors` names all of them. `files` then counts only what this scan found, and
`catalog_entries` all clips that the catalog lists.

A command that refuses such a volume ends with status 2. Its error has `volume` and a `cause`:
`unknown`, `offline` or `incomplete`.

A scan that stops because `-r` is missing ends with status 2. Its error has the fields
`cause`, `clips` and `labeled`. A scan that stops because the drive or folder is another
one has `cause`, `labeled` and `unchecked`, the number of clips whose labels cannot move.

`same_files` lists the paths of each file that the scan found under more than one path, for
example `[["v/clip.mp4", "w/clip.mp4"]]`. It does not change the exit status either.

See [all commands and options](commands.md).
