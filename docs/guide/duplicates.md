# Find duplicates and other versions

Use this page to find exact copies, re-encoded or edited versions of a shot, and
passages that two recordings share. All commands here only read your footage and
report what they find. None of them deletes, moves or marks a file.

[Scan the drive](scanning.md) first. The [glossary](glossary.md) explains words
such as keeper, LRF and fingerprint.

| Question | Command | How sure is the answer? |
| --- | --- | --- |
| Which files are exact copies? | [`duplicates --exact`](#find-exact-copies) | Every byte was compared. |
| Is this drive already stored on another one? | [`duplicates --keeper-volume`](#prefer-a-keeper-on-another-volume) | Every byte was compared. |
| Which clips look like the same shot? | [`duplicates --similar`](#dji-previews-and-visual-comparison) | A few pictures matched. Check both clips. |
| Does one version have a different ending or an insert? | [`duplicates --similar --adaptive`](#check-for-a-short-edit) | More pictures were compared. Edits can still be missed. |
| Which part of A is also in B? | [`compare --overlap`](#check-which-passages-two-recordings-share) | Pictures matched in order. Times are approximate. |

## Find exact copies

This needs a completed scan with any profile. It does not need FFmpeg.

```sh
pyvidsort duplicates --volume SHOOT --exact
```

`--exact` is the default, so you can leave it out. The result for a small folder
of generated clips:

```text
Keep Backup/clip.mp4 (first path alphabetically)
  Identical: Camera/clip.mp4
1 verified group, 2 excluded, 793,839 potential bytes
  2 excluded: camera structure or possible span
Logical estimate only. Shared or compressed storage may free less.
Excluded clips never count as potential bytes, also if they have copies.
  With an identical copy on this volume: 0 of 2
  Without one: 2
To look for copies on another drive, scan it and add --keeper-volume with its name.
```

The first file in a group is the **keeper**, the copy the report suggests to
keep. The others are byte-for-byte identical to it.

"Potential bytes" is the size of the extra copies, without the keeper. The
command frees nothing. If the drive shares or compresses storage between copies,
you may gain less.

pyvidsort first compares file sizes, then short samples from the start and end of
each file, then every byte. It checks that no file changed in the meantime. Each
run reads the candidates again. An exact match does not tell you whether the video
plays.

**Excluded** files never count. These are [protected recordings](scanning.md#why-a-recording-is-protected),
clips you put on hold in the [library](library.md) and paths you name with
`--backup`. Everything inside a camera's `DCIM` folder is protected. The report
counts the clips for each reason. A clip can have more than one reason.

### Copies of a clip that you keep

A clip that you mark Keep, Protected, Later or favorite is excluded. It is never a
copy to remove, and its bytes never count. The report still shows its identical
copies, with your clip first:

```text
Keep 'Camera/clip.mp4' (excluded: creator hold)
  Identical: 'Backup/clip.mp4'
  Potential bytes count none of these files.
0 verified groups, 3 excluded, 0 potential bytes
  2 excluded: camera structure or possible span
  1 excluded: creator hold
```

Potential bytes compare only the files that are not excluded, and one of them always
stays. Here only `Backup/clip.mp4` is left, so nothing counts. To decide about that copy
yourself, look up its clip ID with the `find` command at the end of the report and use
[`decide`](library.md#terminal-review).

pyvidsort reads an excluded clip only if another file has the same size. This comes
after the normal comparison and counts toward `--max-bytes` and `--max-seconds`. If a
limit stops it, the groups stay valid, and the report says how many clips were not
compared. Clips that are empty or may still be recording, and paths of `--backup`, are
never compared. The same applies to a clip with a
[damaged catalog entry](troubleshooting.md#scanning) or
[damaged labels](troubleshooting.md#decisions-and-tags). The report names it, and it never
counts as a copy. If an excluded clip or its copy disappeared, changed since the scan or
cannot be read, the report names the file and ends with status 1. To save the reading, add
`--skip-excluded`. The report then says that excluded clips can have copies.

### Choose which copy to keep

Without your help the first path in the alphabet wins. In the example above that
is the backup. Tell pyvidsort which folder you prefer:

```sh
pyvidsort duplicates --volume SHOOT --prefer 'Camera/*'
```

To leave a backup folder out of the comparison, name it with `--backup`:

```sh
pyvidsort duplicates --volume SHOOT --prefer 'Camera/*' --backup 'Backup/*'
```

Now only copies outside `Backup` can form a group. In the example no group is
left, because the only other copy of `clip.mp4` is in the backup.

You can repeat both options. Patterns are relative to the scanned folder. Upper
and lower case matter, and `*` also matches across folders. An accented letter
matches however the drive stores it.

## Prefer a keeper on another volume

Use this to see how much of one drive you already have on another. Scan both
drives with the same work directory, then compare.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
pyvidsort scan /Volumes/VAULT -r --volume VAULT --profile light
pyvidsort duplicates --exact --volume SHOOT --keeper-volume VAULT
```

```text
Keep [VAULT] clip.mp4 (preferred volume, first path alphabetically)
  Identical: [SHOOT] Backup/clip.mp4
  Identical: [SHOOT] Camera/clip.mp4
Read-only estimate for [SHOOT] only. External keepers cannot authorize cleanup.
[VAULT] 0 excluded
1 verified group, 2 excluded, 1,587,678 potential bytes
  2 excluded: camera structure or possible span
...
```

The last lines count the videos on SHOOT that VAULT has too, and name the others. The
[card example](#check-the-clips-of-a-camera-card) explains them.

Both drives must be connected and completely scanned. The two folders must not
overlap. To name several drives, repeat `--keeper-volume` in order of preference.

If you make [verified keeper archives](batch-and-exchange.md#verified-keeper-archives) on the
second drive, scan both drives with a separate work directory instead. An archive
[cannot continue in a scanned folder](batch-and-exchange.md#if-you-scanned-the-archive-folder).

**A volume name stands for a folder, not a drive.** Two volumes can be on the
same drive and be lost together. Confirm that you have an independent backup
before you decide anything.

- Only copies on SHOOT count toward the potential bytes. If a group has no copy
  on another volume, one copy on SHOOT stays.
- The first keeper volume with a match wins. Within it, `--prefer` wins over the
  alphabet. `--backup` and protections apply on every volume.
- If you disconnect a drive during the comparison, the report is discarded.
  Reconnect it, check that it is the right drive and scan it again.
- A changed file or a time limit can leave a partial result. Check `status` and
  `errors` in the JSON report.

The report is for your information only. [Cleanup](cleanup.md), storage review
and [batch jobs](batch-and-exchange.md) look for the surviving copy inside the
selected volume. A copy on another drive never gives permission to remove the
last local one.

### Check the clips of a camera card

With `--keeper-volume`, the report covers every video of the volume in `--volume`. It
counts the videos that have an identical copy on the other volume, and names the ones
that have none. It makes no difference whether a clip is protected, as in `DCIM`, or not.
Put the card in `--volume`:

```sh
pyvidsort scan /Volumes/CARD -r --volume CARD
pyvidsort duplicates --exact --volume CARD --keeper-volume VAULT
```

```text
Keep [VAULT] 'clip.mp4' (preferred volume)
  Identical: [CARD] 'DCIM/clip.mp4' (excluded: camera structure or possible span)
  Potential bytes count none of these files.
...
Videos on [CARD] with an identical copy on [VAULT]: 1 of 3
  Without one: 2 · 'DCIM/new.mp4', 'loose.mp4'
  This covers only the videos in the last scan of [CARD], no photos or other files. It does not mean that you can erase a card.
  This says nothing about other videos on [VAULT].
  To check those on [VAULT]: pyvidsort duplicates --volume VAULT --keeper-volume CARD
```

- **`Without one`** names up to ten videos and counts the others. `--json` lists all of
  them.
- **`Not compared, so a copy is not certain`** names the videos for which the report has
  no answer, with the cause. For example, a file cannot be read or changed since the
  scan, a limit stopped the comparison, a clip may still be recording, or its
  [labels are damaged](troubleshooting.md#decisions-and-tags). Such a video
  never counts as copied. Remove the cause, scan again and repeat the command.
- **A file can change while the command compares others.** So at the end, the command
  opens a video again before it counts it as copied or names it under `Without one`, and
  it also opens the copy. If such a video or its only copy is no longer the same file,
  the video is under `Not compared`, and the command ends with status 1.
- **The report answers only for the volume in `--volume`.** With VAULT there and CARD in
  `--keeper-volume`, it says which videos on VAULT are also on the card. It does not say
  which videos exist only on the card.

**The report never permits cleanup, and it is not enough to erase a card.** It does not
look at photos, sidecar files or files that the scan did not list. To compare the whole
card, use [the steps in the
wiki](../wiki/Copy-a-camera-card-into-dated-folders.md#2-compare-the-whole-copy-with-the-card).

<details>
<summary>Read the JSON report</summary>

In each group, `keeper` is relative to `keeper_volume`, and `copies` are relative
to SHOOT. Other identical files outside SHOOT are listed under `retained`.
Excluded files are listed under `excluded` for SHOOT and `keeper_excluded` for
the other volumes. The total is in `logical_potential_bytes`. Use `--redact` for
totals without names.

`exclusions` counts the clips for each reason, and `keeper_exclusions` does this for the
other volumes. `excluded_copies` lists files that are identical to an excluded clip. Each
entry has `excluded`, with the reasons, and `identical` for the files that are not
excluded. `group_id` links it to a group. `same_file_as` marks a second path of one file,
which is no copy. No entry contains a saving.

`keeper_check` sorts every video on SHOOT into `with_copy`, `without_copy` and
`not_compared`, with the cause. Only a copy on another volume counts. Without
`--keeper-volume`, the field is `excluded_check` and sorts only the excluded clips.
`--skip-excluded` leaves out `excluded_copies` and `excluded_check`. In `keeper_check`, the
clips that it did not read are then under `not_compared`.

A report for one volume, made with `--exact --json`, also has a private
`member_ids` map in each group. It links each path to its clip ID. The
[creator trial](../development/creator-trial.md) uses these IDs to check that it
reviews the same versions. `--redact` leaves out paths and clip IDs.

</details>

## Review against a storage goal

To free a certain amount of space, ask for a list in the order that is most useful
to check.

```sh
pyvidsort review --volume SHOOT --goal 20GiB --list
```

Verified copies come first, then possible versions, then clips with technical
concerns. Only verified copies reduce the gap to your goal. The size of the other
clips is footage to look at, not space you will gain.
When the displayed copies cover the goal, the report shows
[how many to review first](library.md#how-many-copies-could-cover-the-goal)
and their combined logical size.

Add `--evidence exact` to skip the visual checks. The
[library guide](library.md#rank-a-storage-review) explains the other options and
how to save the list.

## DJI previews and visual comparison

Use visual comparison to find re-encodes, resized exports and repeated copies of
the same shot. It needs a light or deep scan and FFmpeg.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
pyvidsort duplicates --volume SHOOT --similar
```

DJI cameras can save a small LRF preview next to each recording. pyvidsort reads
that preview when it belongs to the recording, because it is much smaller. Add
`--originals` to read the recordings themselves.

One pair from the example folder looks like this. The lines with the technical
details are left out.

```text
99.6% fingerprint agreement: 'Camera/clip.mp4' and 'Exports/clip-small.mp4'
  Pictures that match, at seconds in the first and in the second clip:
    4.00 and 4.00 · 100.0%
    12.00 and 12.00 · 98.8%
    20.00 and 20.00 · 100.0%
  Different: width, height
  Only sampled pictures matched. Audio, edits between frames and unique endings are unverified.
```

Each line with a percentage has the time in the first clip, the time in the second
clip and how well the pictures agree. The line `Different` names what differs, here the
picture size.

**A match is a reason to look, not proof.** The percentage describes a few
pictures. It says nothing about the sound, the ending or the moments in between.
Play both recordings before you decide.

### Choose a comparison

| Command | Use it when | Cost |
| --- | --- | --- |
| `--similar` | You want a first look at a whole drive. | Lowest. Reads a few pictures per clip. |
| `--similar --aligned` | You think an export was missed. | More processor time. |
| `--similar --check-edits` | You want to check the start, middle and end of matching clips. | More again. |
| `--similar --adaptive` | You want to look for a short insert anywhere. | Highest. Reads the full length of matching clips. |

To check only the clips you suspect, repeat `--clip` with each path relative to
the scanned folder. Give at least two. Without `--clip` pyvidsort compares the
whole volume.

### Find a missed export

An export can store its pictures at different points in time than the original.
The normal comparison then looks at slightly different moments and can miss the
pair. `--aligned` moves forward to the same position in both clips.

```sh
pyvidsort duplicates --volume SHOOT --similar --aligned \
  --clip 'Camera/clip.mp4' --clip 'Exports/clip-edit.mp4'
```

Each kind of comparison saves its own measurements and reuses them next time.
See [accuracy and costs](../results/accuracy.md) and the matching
[batch stage](batch-and-exchange.md).

### Check for a short edit

`--check-edits` looks more closely at pairs that already match. It checks 16
pictures per second. A clip of up to eight seconds is checked in full. In a longer
clip it checks only the first two seconds, two seconds near the middle and the
last four.

```sh
pyvidsort duplicates --volume SHOOT --similar --check-edits \
  --clip 'Camera/clip.mp4' --clip 'Exports/clip-edit.mp4'
```

`--adaptive` covers the full length. It compares eight pictures per second, then
looks at 16 per second around each difference and at the start, middle, end and
section borders.

```sh
pyvidsort duplicates --volume SHOOT --similar --adaptive \
  --clip 'Camera/clip.mp4' --clip 'Exports/clip-edit.mp4'
```

The example shows the difference. `clip-edit.mp4` is a generated clip of 24
seconds with other pictures from 15.0 to 15.4 seconds. `--check-edits` reports no
change, because 15 seconds lies between its windows. `--adaptive` finds it:

```text
Possible visual edit ['Camera/clip.mp4', 'Exports/clip-edit.mp4']
  Screened 24.00 seconds
  Refinement windows 0.00–2.00s, 11.00–13.00s, 14.94–15.50s, 15.94–16.06s, 20.00–24.00s
  Changed range 15.00–15.38s
```

| Message | What to do |
| --- | --- |
| **Possible visual edit** | Play both originals at the listed times. The times are approximate. |
| **Edit check inconclusive** | One picture differed, or a part could not be checked. Compare the clips yourself. |
| No visual change detected in checked samples | Still watch the full clips. |

Both options include `--aligned` and read the same LRF preview or original that
the comparison used. They can miss edits that are very short or subtle, changes
that the LRF preview does not show, and every change in the sound. Repeat with
`--originals` to check the recordings themselves.

Reading long recordings takes time. Start with a few clips. Add `--duty 50` to
leave rest time or `--max-seconds 120` to limit the job. If the job stops at a
limit, the comparison is incomplete. pyvidsort reuses the last completed
`--adaptive` selection.

<details>
<summary>Read edit checks in the JSON report</summary>

Possible edits and inconclusive checks are listed under `weak_pairs`. Only pairs
with every requested picture matched and no change found stay in `pairs`. The
`edit_check` object of a pair contains `status`, `windows` and `ranges`. With
`--adaptive`, `screened_seconds` gives the length that was compared, `windows`
shows the closer checks and `ranges` lists suspected edits. Both lists show at
most eight entries and count the rest in `omitted_windows` and `omitted_ranges`.

</details>

Measured costs and limits are in the results for
[edit checks](../results/accuracy.md#bounded-edit-checks) and
[long recordings](../results/accuracy.md#adaptive-checks-on-long-recordings).

### What the comparison can miss or confuse

- **Too little evidence.** Short clips, still scenes, dark or flat pictures and files
  with few complete pictures (keyframes) can give too few usable samples. The report
  names these clips with the cause. If keyframes are the cause, it suggests `--aligned`,
  which also uses the pictures between them. For the other causes, compare the clips by
  eye. The exit status stays 0.
- **Different lengths.** Only clips of almost the same length are compared. The
  difference can be up to 3% or 0.35 seconds, whichever is larger. A shorter take or a
  trimmed version is not found. If you know both clips, use
  [`compare --overlap`](#check-which-passages-two-recordings-share). To search a whole
  volume for repeated passages, use
  [`redundancy`](finding-moments.md#find-repeated-footage-and-long-holds).
- **Missed matches.** Another framing, changes of speed and different storage of
  pictures can hide a match.
- **False matches.** Two takes in front of the same background can look alike. If
  the movement is in different places, the pair is listed as **Weak resemblance**
  and left out of the suggestions and the storage queue.
- **Skipped clips.** Files that could not be read or have no duration are skipped.
- **Large groups.** Each clip is compared with up to 64 others of similar length.
  If there are more, a warning names the clips that were not compared with all of them,
  and the command ends with status 1. The pairs in the report are still valid. To compare
  two clips directly, name both with `--clip`.

The figure for "LRF storage" is the size of the previews that were read. pyvidsort
never offers to remove them. Your camera or editor may need them for playback.

### A clip without a duration

A streamed or unfinished recording, such as an MKV written to a pipe, may store no
duration. Visual and quality checks skip it and name it, and a light or deep scan names it too.
Another scan cannot help unless the file has changed. Keep the original, write a copy to a new file and scan the
folder that holds the copy.

```sh
ffmpeg -n -i clip.mkv -map 0 -c copy clip-remuxed.mkv
```

The new file needs a format that stores a duration. Use `.mp4` for a raw `.m2v`
stream. Still images, such as DNG, have no duration and stay skipped. If you only
ran an inventory scan, scan again with `--profile light` instead.

### How comparison works

You do not need this section to use the command. It explains the numbers in the
JSON report.

- **Pairing previews.** An LRF belongs to a recording when the same folder has
  exactly one MP4 or MOV and one LRF with that name. Case does not matter. The
  tool never uses an unclear match or a symbolic link. It also checks the length:
  the difference may be up to 1% of the duration, but at least 0.15 and at most
  1 second. If a preview fails, pyvidsort reads the original and lists the clip
  under `fallbacks`.
- **Sampling.** pyvidsort reads three pictures per clip, spread over its length.
  Choose 4 or 5 with `--samples`. It stores the real times and a 256-bit
  fingerprint of each picture in the catalog. It saves no pictures by default. For
  a repeated or flat picture it can try again up to twice per clip, within four
  seconds.
- **Reuse.** Later runs use the saved fingerprints. `--force` measures again. Scan
  again after you change files.
- **Matching.** Two clips are compared when their lengths differ by no more than
  3% or 0.35 seconds, whichever is larger. A match needs at least three different
  pictures in the same order and at least 80% of the requested samples. Two
  pictures agree when at most 40 of the 256 bits differ. With `--check-edits` or
  `--adaptive`, one missing or different sample still gives a pair to review.
- **Differences.** `media` and `differences` show changes in codec, duration, frame
  rate, rotation, color and the layout or language of the sound. `change_evidence`
  in a weak pair links the changes to the
  [matched times](../results/accuracy.md#similar-backgrounds).
- **Coverage.** `insufficient`, `skipped`, `fallbacks` and `errors` are separate
  lists. Check all four.

To see which pictures were used, run `pyvidsort analyze --volume SHOOT`. It lists
the requested and the real times and says why a sample was not used: repeated
time, repeated picture, low detail or a decoder error. It shares its measurements
with `duplicates --similar`.

If you plan to use [optional local tags](local-tags.md), add
`--cache-samples --cache-mib 32` to the first `analyze` command. It also saves a
small picture for each usable time. It never starts a model. These pictures share
one size limit with saved reference frames, and never replace a frame.

## Check which passages two recordings share

Give two paths relative to the scanned folder. The first is A, the second is B.
This needs a light scan, FFmpeg and the
[quality extra](finding-moments.md#before-you-start). `--audio` and `--audition`
need the audio extra.

```sh
pyvidsort compare 'Camera/clip.mp4' 'Exports/clip-short.mp4' --volume SHOOT --overlap
```

The report reviews up to eight matching ranges per pair. If the warning says
more matches remain unchecked, watch both clips before trimming. A gap in the
report can still contain repeated footage.

The generated `clip-short.mp4` contains 14 seconds of `clip.mp4`, from 4 seconds
on:

```text
approximate visual overlap · visual observations only · no equality or cleanup decision
A 'Camera/clip.mp4' lrf 24.0 s
  Unchecked 0.000–4.000 s
  Unchecked 17.917–24.000 s
B 'Exports/clip-short.mp4' original 14.0 s
  Unchecked 13.917–14.000 s
A [4.0, 17.9167] · B [0.0, 13.9167] · B−A -4.000 s · 28 samples · 99.0%
```

- `A` and `B` in the last line give the matching passage in seconds. An offset of
  −4 s means that 4 s in A lines up with 0 s in B.
- **Unchecked** passages had no match. They can contain footage that exists only
  there. Watch them on both sides.
- A matching passage can still hold unique moments between the sampled pictures.
- **Inconclusive** means that the match is not clear, for example a shared intro,
  a short common passage or several possible offsets.

The command never recommends a cut and never says that two files are equal.

Add `--audio` to compare two seconds of the original sound at the strongest match.
Add `--audition` to hear those two seconds from A and then from B. It needs the
ffplay program from FFmpeg. Only the first audio track is checked, and it must be
mono or stereo. If pyvidsort warns about the sound, listen to both complete
recordings.

If an audio track ends early or cannot be read, the picture match stays. The result
names the side and the time, `--audition` plays nothing and the command exits with
status 1.

With `--audition`, a line such as `Playback · A played · B played` says what is known
about each sample:

| Text | Meaning |
| --- | --- |
| `played` | ffplay opened the sound output, ran to the end of the sample and reported no failure. pyvidsort cannot tell whether you heard it. The volume can be off, or the device can fail during the sample. |
| `stopped early` | You pressed Ctrl-C while the sample played. The report still appears, and the next sample is not played. This is not an error. |
| `failed` | You did not hear the sample, or not all of it. The error gives the reason if ffplay names one. |
| `not known` | ffplay reported no failure, but also did not show that it played the sample to its end. Play the clip yourself. |
| `not played` | pyvidsort did not start this sample, for example because a clip has no sound, no match was found or the first sample failed. |

The match also stays, with an error and exit status 1, in two other cases:

- ffplay is missing, cannot open the sound device or fails in another way. The two
  seconds of sound are still compared.
- The extra pictures near the start or end of the match cannot be read. The error
  names the clip and the time. That start or end is then less exact.

If a limit is reached, a file changes or the drive disconnects, the comparison does
not finish and reports no match.

The command stops after 90 seconds or 128 GiB of charged reading. Change this with
`--max-seconds` or `--max-bytes`. The [design decision](../decisions/0019-pair-overlap.md)
explains the method. To compare two clips side by side in the browser, see the
[library guide](library.md#inspect-two-recordings).

## Make comparisons faster

### Optional Rust acceleration

For large groups of clips with similar lengths, a small Rust extension speeds up
the comparison of fingerprints. FFmpeg still decodes the video, and that takes
most of the time on the first run. See the
[measured costs](../results/accuracy.md#rust-comparison-costs).

You need a current stable Rust toolchain. Run these commands in the pyvidsort
checkout, in the Python environment you use for pyvidsort.

```sh
python -m pip install ./native
python -m pyvidsort doctor --redact
python -m tools.benchmark_native
```

`native_visual` in the report is now `true`. The extension loads by itself.
Results, catalogs and limits stay the same. To switch it off for one command, set
`PYVIDSORT_NATIVE=0` in front of it. To remove it, run
`python -m pip uninstall pyvidsort-native`.

### Faster adaptive decoding on macOS

For a long `--adaptive` check you can ask FFmpeg to use Apple VideoToolbox. In our
[six-clip camera test](../results/accuracy.md#videotoolbox-on-macos) it used less
processor time and more memory.

```sh
PYVIDSORT_VIDEOTOOLBOX=1 pyvidsort duplicates --volume SHOOT --similar --adaptive
```

The setting applies only to the second, full-length pass of `--adaptive` on macOS.
It works with or without Rust. Whether it works for your files depends on the
FFmpeg build and the video format.

The report prints "Adaptive edit checks requested VideoToolbox decoding". In JSON,
check `edit_checks.decoder_request` and `errors`. If decoding fails, the affected
pairs stay inconclusive. Leave out the setting to use the normal decoder again.
Changing it can make pyvidsort read the clips again.

Compare the originals before you decide.

## What to do next

- Mark what to keep or reject in the [library](library.md) or the
  [browser review](browser-review.md).
- To remove copies, follow the [cleanup guide](cleanup.md). Cleanup is
  experimental, and power loss during a write is untested. Keep a separate backup.
- Look for [usable and weak sections](finding-moments.md) inside your recordings.
