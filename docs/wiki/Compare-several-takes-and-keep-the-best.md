# Compare several takes and keep the best

**Your situation.** You filmed the same scene three times. The files are in `Interview` on `/Volumes/SHOOT`. You want to see them side by side, pick the best one and be able to find it later.

> **Do you also want to remove copies from this drive?** Then do [Free space on a USB drive](Free-space-on-a-USB-drive.md) first. A clip that you mark Keep, Later or favorite never counts as a copy to remove.

You need FFmpeg and the quality extra. The [getting started guide](../guide/getting-started.md) shows how to install it.

## 1. Scan the drive

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

## 2. Ask which files look alike

Name the takes. Paths are relative to the drive.

```sh
pyvidsort duplicates --volume SHOOT --similar \
  --clip Interview/take-1.mp4 --clip Interview/take-2.mp4 --clip Interview/take-3.mp4
```

```text
94.6% fingerprint agreement: 'Interview/take-1.mp4' and 'Interview/take-3.mp4'
…
85.7% fingerprint agreement: 'Interview/take-1.mp4' and 'Interview/take-2.mp4'
…
3 candidate pairs. No storage savings inferred.
```

Leave out `--clip` to compare the whole drive. Do not rely on this list to find all takes. The tool only compares clips of almost the same length, up to 3% or 0.35 seconds apart. A shorter take is not found, and a different framing can hide a match. So also look at the file names and dates. For two takes of different length, [check which passages they share](../guide/duplicates.md#check-which-passages-two-recordings-share).

**A high number does not mean "the same take".** Takes 1 and 3 differ, but score 94.6% because the background matches. The tool compares a few still pictures. It does not compare sound, and it does not know which performance is better.

## 3. Check the technical quality

```sh
pyvidsort quality --volume SHOOT \
  --clip Interview/take-1.mp4 --clip Interview/take-2.mp4 --clip Interview/take-3.mp4
```

```text
 15/100 Interview/take-2.mp4 [original]
  1.68–2.24s  underexposure (-65), possible blur (-1), low contrast or detail (-4), static or frozen (-15)
…
 97/100 Interview/take-1.mp4 [original]
  1.68–2.24s  underexposure (-3)
…
 97/100 Interview/take-3.mp4 [original]
```

The lowest score comes first, because it needs a look most. Here take 2 is very dark. A score covers a few short samples only. A dark or still picture can be what you wanted.

## 4. Watch them side by side

```sh
pyvidsort web --volume SHOOT --library
```

The terminal prints a private link. Open the whole private link in [Chrome or Chromium](../guide/getting-started.md#which-browser-to-use) on the same computer. Leave the terminal open.

1. Type `Interview` in the search box and choose **Find**.
2. Check the boxes of two takes and choose **Compare two**.
3. In the playback menu, choose **Play A · hold B** or **Play B · hold A** to watch one after the other. In the sound menu, choose **A audio** or **B audio**.
4. To start both at the same moment, seek each player to that moment and choose **Align here**.
5. Choose **Keep A** or **Keep B**. You can keep both.

Press Ctrl-C in the terminal when you are done. Until then, the terminal is busy. For other commands, open a second window and activate the environment there too. The [library guide](../guide/library.md#inspect-two-recordings) explains the other buttons.

## 5. Save the decision in the terminal instead

If you prefer the terminal, get the clip IDs first. The ID is the long code at the start of each line.

```sh
pyvidsort find --volume SHOOT --search Interview
```

```text
1fa68ae82e7eee89df2687094267111c 'SHOOT' 'Interview/take-1.mp4'  revision 0 seek 0 s
  undecided 0 stars '' [] ''
…
```

```sh
pyvidsort decide CLIP_ID --keep --favorite --reason "best delivery"
pyvidsort tag add CLIP_ID --rating 5 --tag interview --project Harbour
```

For a take that may still be useful, use `--later`:

```sh
pyvidsort decide OTHER_CLIP_ID --later --reason "good alternative ending"
```

## 6. Find the best take again

```sh
pyvidsort find --volume SHOOT --tag interview --rating-min 4
```

```text
1 match
1fa68ae82e7eee89df2687094267111c 'SHOOT' 'Interview/take-1.mp4'  revision 2 seek 0 s
  keep 5 stars 'Harbour' ['interview'] 'best delivery'
```

## What to do with the other takes

Keep them if you have room. Each take is a different recording, so the tool treats it as unique:

```text
Error: Keep an exact survivor. A unique rejection needs explicit acknowledgment.
```

You can add `--acknowledge-unique` to mark a unique take as rejected. You can then move it to quarantine and back. After a restore, the next scan brings back its labels, but not the Reject. The tool refuses to purge it. The plan says `LAST COPY · reversible isolation only · no eligible purge`. The tool never deletes a unique take. If you want that, it is your own step outside the tool. **First make a copy on another drive and compare it in full with the original.** [Step 2 of the camera card page](Copy-a-camera-card-into-dated-folders.md#2-compare-the-whole-copy-with-the-card) shows the command. First enter the two names from the start of that page, with the folder of the takes as `card` and your copy as `copy`. Eject only the drive with the copy. The command must print one line with `SAME`. A line with `NOT` names a take that has no good copy, also if its name starts with a dot. Do not delete that take. A copy that opens and plays is not proof.

## If it looks different

- **`Weak resemblance … These may be separate takes`**: the background matches, but the movement does not. This is common for takes.
- **`insufficient frames`**: the clip is too short, too dark or too even, or the file has few complete pictures (keyframes). The report names the clip and the cause. If it suggests a command with `--aligned`, run that. Otherwise compare these clips by eye.
- **A take is missing from the list**: compare the lengths first. Then check the spelling with `find`, and scan again if you added files. The guide lists [what the comparison can miss](../guide/duplicates.md#what-the-comparison-can-miss-or-confuse).

## How to undo

In the browser, **Undo clip choice** takes back the last decision until you close the comparison. In the terminal, set a clip back with `pyvidsort decide CLIP_ID --undecided --no-favorite`. To reverse one saved change, see [Undo a cleanup or get files back](Undo-a-cleanup-or-get-files-back.md). No video file changes on this page.

## What the tool does not do

It does not pick the best take, compare performances or check that the sound is in sync. It only shows technical hints. Watch and listen before you decide. More options are in the [duplicates guide](../guide/duplicates.md).
