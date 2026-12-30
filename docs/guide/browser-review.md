# Review ranked passages in the browser

Use this page when you want to look at the passages that pyvidsort found most
worth checking: possible repeats, shots where little changes and technical
problems. You play each passage, compare it with its match and mark what to
keep, trim or delete. A mark is a note. It never changes a video file.

Do not use this view in these cases:

- You want to search, tag or rate clips. Use the [library](library.md).
- You only look for identical files. The [duplicates report](duplicates.md) is
  faster and needs no analysis of pictures or sound.
- The drive is not connected. Playback and ranking need the files. You can still
  [search the library offline](library.md#offline-and-browser-search).

A high score means "look at this first". It does not mean "delete this". A dark
or quiet shot can be intentional. See
[how the ranking score is made](finding-moments.md#how-the-ranking-score-is-made).

## Start the review

You need a light or deep scan of the drive, FFmpeg and the audio extra. See
[getting started](getting-started.md) for the installation.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
pyvidsort web --volume SHOOT
```

The second command builds the queue, or reuses the results of an earlier `rank`.
Then it prints a private link. Open the full link in Chrome or Chromium on the same
computer and leave the terminal open. The full review queue remains
[untested in Safari and Firefox](getting-started.md#which-browser-to-use).

- Press Ctrl-C in the terminal to stop. A session ends by itself after eight
  hours. Run the command again to continue, and also after a new scan.
- The server listens only on `127.0.0.1`, so other computers cannot reach it. It
  chooses a free port, or the one you set with `--port`.
- Keep the link private. It gives access to the recordings in the queue,
  including the full source files.

To look at two clips only, name both. Write the paths relative to the scanned
folder:

```sh
pyvidsort web --volume SHOOT --clip 'Camera/clip.mp4' --clip 'Exports/clip-edit.mp4'
```

You can also start from the [drive workspace](library.md#drive-workspace). Choose
**Analyze segments** there. The review opens when the analysis ends.

Limits such as `--max-seconds` and `--max-bytes` apply while the queue is built.
Playback, pictures in the list and compatible previews read more of the files.

## Choose what to look at

The list on the left starts with the highest score. Each entry shows the time
range, the kind of evidence and the score. The panel below the players explains the
score and gives an estimate of the size. The free space is the value from the start
of the session.

- Search by file name, or filter by **Matches**, **Low change**, **Quality
  issues** or **With speech**.
- The second menu filters by your mark, for example **Unmarked**.
- Open **Project, evidence and size** to filter by project or tag, reason, file
  size, visual agreement or the status of the whole clip.

The list covers one drive. To search several drives, use the library.

## Play and compare

A match opens with two players. **A** is the reference. **B** is the clip that you
review. Playback follows the time shift that pyvidsort detected.

1. Press Space to play.
2. Press C to hide or show the reference.
3. Choose **Review audio** or **Reference audio** to hear one side.
4. Click a colored part of the sound bar to jump there.

| Color in the sound bar | Meaning |
| --- | --- |
| Amber | Speech is likely |
| Purple | Other sound |
| Blue-gray | Background sound |
| Green | Almost silent |

The match percentage is about the picture only. It says nothing about the sound.
Two clips with the same picture can have different sound, so listen to both.

Press I to [inspect the full recordings](library.md#inspect-two-recordings) with
their own timelines.

### Check the original, not only the preview

The menu above the players sets what you watch. The label below each player shows
what is playing.

| Source | What you get |
| --- | --- |
| **Auto · prefer LRF** | The small LRF preview from the camera, if there is one. Its picture and sound can differ from the original. |
| **Original files** | The original recording, if your browser can play its format. |
| **Compatible preview** | Short H.264/AAC pieces that FFmpeg makes, with the original sound if there is one. The picture can come from the LRF. Expect a pause while it converts, most of all without an LRF. |

If the browser cannot play a file, the review can switch to the compatible
preview. To leave LRF files out of the whole session, start with `--originals`.

If a recording has several audio tracks, a numbered menu appears below its player.
A new choice pauses playback and prepares a short preview with that track. It
changes only what you hear, not the score or an edit. See
[decision record 0027](../decisions/0027-original-soundtracks.md).

The sound analysis needs one mono or stereo track. Clips with other sound can be
missing from the queue. Open them in the library with **Inspect clip**.

## Mark a passage

A mark belongs to clip B, the review side.

- **Keep** (K) protects this passage. It also blocks permanent removal of the
  original.
- **Trim** (T) records a part to remove. Type the start and end in seconds from
  the beginning of the file, or choose **Use playhead**.
- **Delete** (D) flags the whole passage.

Trim asks you to confirm with **Save trim**, and Delete with **Mark delete**.
**Clear** removes the current mark. **Undo** goes back one step in this tab.

**Export marks** saves a private JSON file with all current marks, also those that
a filter hides. It contains file names.

## Decide about the whole recording

The row below the marks is about the complete file. Each choice asks for
confirmation. Then the page names the clip and the choice that it saved, for example
`clip.mp4 is saved as Later.`

- **Protect**, **Keep clip** and **Later** hold the recording. Cleanup cannot touch
  it.
- **Reject clip** allows the recording in a cleanup plan. It moves nothing. The question
  says `It may be the only copy.` The page leaves this warning out only if **Verify
  bytes** found a copy with the same bytes since you opened the page. It then names
  that copy. After any error, the warning is back until you choose **Verify bytes** again.
- **Undo clip choice** takes back the last choice. Use it before you reload or leave
  the page.

**The browser cannot take back an older choice.** While a clip is held, **Reject clip**
is not available. After **Protect**, you cannot choose **Keep clip** or **Later**
either. To change it later, use `pyvidsort decide CLIP_ID --undecided` in the terminal,
see [what blocks cleanup](library.md#what-blocks-cleanup).

The library and the terminal use the same decisions. **Export marks** does not
include them.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| Space | Play or pause |
| ← → | Back or forward 5 seconds |
| ↑ ↓ | Previous or next passage |
| C | Show or hide the reference |
| I | Inspect the full recordings |
| K, T, D | Mark Keep, Trim or Delete |
| P, H, R | Protect, Later or Reject the whole clip |
| ⌘ Z or Ctrl Z | Undo the last mark |
| M | Sound on or off |
| L | Repeat the passage |
| F | Full screen |
| ? | Show the shortcuts |

## What is saved

Marks and decisions go to `review.sqlite` in your
[work directory](glossary.md). They stay there after you close the browser, and
the next session shows them again.

A mark belongs to one exact file and one detected passage. If the file, its match
or the passage changes, the old mark stays but does not move to the new passage.

### End a mark of an earlier version

**A Keep mark or the reference of a match can still block cleanup after the clip changed.**
This also happens after a change that leaves the content the same, for example new
permissions or a restore from quarantine. The review then does not show the mark, so
**Clear** cannot remove it. The refusal names the mark and the command for it:

```text
Error: 'clip.mp4' must stay. A saved Keep range protects this recording.
  'clip.mp4' · Keep 1.000–2.000 s, set 2026-12-24 21:31:38 UTC
    pyvidsort tag release mark-48b3904e0a5a78b812b1007c2c3ee0d8
The command shows the mark and changes nothing. With --apply, it ends the mark.
To list all marks: pyvidsort history --marks --volume SHOOT
```

1. Run the command from the message. It saves nothing. It shows the mark, why the review
   does not show it, which clips it protects and which clips in quarantine depend on it.
   If you used `--work-dir`, the command names that folder.
2. Run the command after `To end this mark:`. It ends with `--revision N --apply`.
3. To set the mark again, use the undo command that the result prints.

The command ends only this one mark. It also ends the cut of a Trim or Delete mark, and the
protection of its reference. All other marks and all holds stay. No video file changes.

`pyvidsort history --marks` lists all marks that nobody cleared, also with the drive offline.
Those that the review does not show come first. The list and the preview also name clips of
other volumes that the mark blocks, for example if a folder is mounted twice.

- **No mark ends by itself.** After a scan, pyvidsort names the marks that no longer fit the
  listed files, and says which clips they still protect. It names each one once.
- **A mark protects one state of a file.** If you write to the file, or if the drive gets a new
  device number, an old Keep mark no longer protects the clip. The scan names the clip. Look at
  it and mark it again.
- **An old Trim or Delete never cuts the changed file.** Mark the passage again if you still
  want the cut.
- **Marks do not move to the new clip ID,** other than
  [tags, choices and holds](scanning.md#when-a-clip-gets-a-new-id).
- **If a mark moved a clip to quarantine,** the preview says so. After you end this mark, you
  can only restore the clip, not purge it.

## Next: clean up

Choose **Cleanup** to see what your marks would remove. This session shows a
preview only. To move files, follow the
[five cleanup steps](cleanup.md#the-order-of-steps). Cleanup is experimental, and
you need a separate backup first.

More detail: [design of the local review](../decisions/0008-web-review.md) and the
[browser test on generated clips](../development/testing.md#local-browser-review).
