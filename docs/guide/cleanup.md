# Clean up a drive in five steps

Use this page when you have decided that a recording, or a part of one, can
leave a drive. You move files into a hidden quarantine folder first. You can
bring them back until you purge them.

Do not use cleanup in these cases:

- You have no separate backup of the footage, or this is your only copy.
- The drive uses FAT32 or exFAT and you work on macOS. Stop after the review.
  See [supported drives](#supported-drives).
- You have not watched and listened to the files yet. Start with
  [duplicates](duplicates.md), the [browser review](browser-review.md) or the
  [library](library.md).
- You only want to copy good clips to another place. Use
  [verified keeper archives](batch-and-exchange.md#verified-keeper-archives).

> **Cleanup is experimental.** Keep a separate backup on another drive and try
> every step on disposable copies first. Quarantine stays on the same drive, so
> it does not help if the drive fails. Power loss during a write is untested.

## The order of steps

Always work in this order. Each step needs its own command and its own
approval. No step starts the next one.

| Step | What it does to your files | What is checked | Way back |
| --- | --- | --- | --- |
| 1. [Review](#step-1-review) | Nothing. It saves a decision. | A reject needs another exact copy that you have not rejected, or your confirmation that the clip is unique. | Undo the decision |
| 2. [Plan](#step-2-plan) | Nothing. It writes a plan file. | Drive identity, complete scan, decisions, holds, references, sidecar files, free space and the full content of the surviving copy. | Ignore the plan |
| 3. [Quarantine](#step-3-quarantine) (reversible) | It moves the originals to a hidden folder on the same drive. It frees 0 bytes. | Everything from step 2 again, plus a phrase that you type. Holds, survivors and space are checked once more before the move. | Restore |
| 4. [Restore](#step-4-restore) | It moves the originals back. | Drive, folder, recovery record, size and SHA-256 of the file, and that the old name is free. | Review and plan again |
| 5. [Purge](#step-5-purge) (permanent) | It deletes the quarantined files. | The saved decision, new holds and the full content of the survivor, plus a new phrase. All of it runs again before each file. | **None** |

Step 4 is optional. Use it when you change your mind, and rehearse it once
before your first purge.

A **survivor** is the file that stays when another file goes. A **hold** is a
Keep, Protected or Later decision, a favorite, a project hold or a saved range.
Holds block cleanup. The [glossary](glossary.md) explains the other terms.

## Before you start

1. [Install pyvidsort](getting-started.md) and scan the drive with a volume
   name. Use the same volume name and the same work directory in every step.
2. Stop programs that write to the drive.
3. Close your editor project, or [protect the files that it
   uses](library.md#terminal-review).
4. Keep one catalog per drive. A second catalog cannot see the cleanup journal
   of the first one.

The examples use the volume name `SHOOT` for the drive `/Volumes/SHOOT`.
Replace words in capitals, such as `CLIP_ID`, with the value that a command
printed.

### Supported drives

Cleanup needs a drive that can move a file without ever replacing another one.
pyvidsort checks this before it moves anything.

| Drive on macOS | Scan, compare and review | Quarantine, restore and purge |
| --- | --- | --- |
| APFS | Yes | Yes, tested with generated files in a local folder and on disk images |
| Mac OS Extended (Journaled) | Yes | Yes, recovery tested with generated files on [one USB drive](../results/macos-validation.md#direct-usb-recovery-trials) |
| exFAT, FAT32 | Yes | No, the tested macOS drivers cannot guarantee the move |

Linux gets the same check. See the [Docker tests](../results/test-history.md#docker-desktop).
If a plan says **Review only**, leave all files in place. Do not use an
ordinary rename instead, and do not reformat the drive. See the
[macOS measurements](../results/macos-validation.md) and
[decision record 0011](../decisions/0011-volume-capabilities.md).

## Step 1: review

Find the clip that you do not need, and play both files.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
pyvidsort duplicates --volume SHOOT --exact
pyvidsort find --volume SHOOT
```

`find` prints an ID for each clip. Reject the unwanted copy by its ID:

```sh
pyvidsort decide CLIP_ID --reject --reason "Checked against the keeper"
```

This saves a decision at once and moves nothing. To take it back, use
`pyvidsort decide CLIP_ID --undecided`. A duplicate report never rejects a clip for you.

You can also mark parts of a clip in the [browser review](browser-review.md).
A saved mark has this meaning in a plan:

| Mark | What a plan does |
| --- | --- |
| Keep | It blocks every cut that touches this range. The reference side of a match has the same protection. |
| Trim | It removes only the range you chose, in seconds from the start of the original. |
| Delete | It removes the marked range. If the cuts cover the whole clip, the whole clip goes to quarantine without a new edit. |

## Step 2: plan

A plan freezes your rejects and marks in one file. Choose a new file name
outside the scanned folders.

```sh
pyvidsort plan --volume SHOOT --out ~/cleanup-1.json --goal 20GiB
pyvidsort plan show ~/cleanup-1.json
```

Read the list. For each clip it shows the file that leaves, its place in
quarantine, your reason and the verified survivor:

```text
Revision a44bc02b3c56881dbf50a0997414bc5d · volume 'SHOOT' · 966,184,550,400 bytes free
cf0ffcd12c94ce80d6ee6f60d82c24f8 'Copies/clip.mp4' 2103898 bytes
  Quarantine '.pyvidsort-quarantine/cf0ffcd12c94ce80d6ee6f60d82c24f8/original.mp4'
  Reject 'Same file as Camera/clip.mp4'
  Verified survivor 'Camera/clip.mp4'
Quarantine frees 0 bytes. Estimated staging 0 bytes.
Projected after separate purge 2103898 bytes. Unmet goal 0 bytes. Guaranteed 0.
```

The first line has the revision of the plan. The long number before the path is
the operation ID. You need it to restore or purge this file. `--goal` reports how
much of the space you want is still missing. It never adds files.

To plan only some clips, repeat `--clip Copies/clip.mp4`. A plan holds up to
32 recordings.

- `1 file looks like part of a clip` names a file that stays where it is when the clip
  leaves. If the file belongs to the clip, give it the
  [matching name](scanning.md#files-that-look-like-part-of-a-clip) and scan again. The clip
  is then protected. This message does not stop the plan.
- `plan show` checks the plan again. After a scan or a changed decision, make a
  new plan with a new file name.
- The file contains private paths, reasons and checksums. Keep it private. A
  changed file, or a file from another work directory, is refused.
- A clip with both a whole-clip reject and segment marks is refused. Remove one
  of the two first.
- A mark on a passage can stop the plan after its clip or the reference of its match changed.
  The message names the mark and [the command that ends
  it](browser-review.md#end-a-mark-of-an-earlier-version).

Without `--out`, `pyvidsort plan --volume SHOOT` writes no file. It rebuilds the
ranked queue, which needs the audio extra, and prints the marked cuts. Add
`--json` for a machine-readable list, or `--redact` to hide names.

### Read the numbers

Cuts that overlap count once. If you remove 10 to 30 s and 25 to 40 s from a
100 MB clip of 100 s, the plan shows 30 MB of possible savings and about 70 MB
for the new edit. These figures use the average byte rate of the original. The
new file may be larger.

**Quarantine frees 0 bytes.** A trimmed clip even takes extra space until you
purge the original. The projected number is an estimate for after the purge.
The guaranteed number is always 0.

### Why a plan is blocked

A new recording can reuse the path of an original still in quarantine. On a
drive that ignores case, changing only the capitalization still uses that
path. If you reject the replacement, the plan names the reserved path and the earlier
operation. Preview recovery first. Keep both files safe and never replace one
with the other. To work on unrelated clips, select them explicitly with
`--clip`. Scan and review the replacement again after resolving recovery.

One blocked clip or operation stops the whole plan file, and nothing moves. For three
causes, the message names what blocks the plan and prints the next step:

```text
Error: Protected since the review: 1 of 2 recordings in this plan.
  317ca7f1efb4542d4ccc060e6888246f 'Copies/clip.mp4' · protected: companion, hold marker
    pyvidsort decide 317ca7f1efb4542d4ccc060e6888246f --undecided
Change these decisions. Or plan only other recordings with --clip PATH. A rescan helps only after the cause of the protection is gone.
```

The message shows up to five entries and the total. `--json` lists all of them. If you
used `--work-dir`, the printed command names that folder, also on a page. A plan file that you
made earlier is refused with the same message. In the browser, a protected clip shows the
reason and the same command, and you can select the others. An interrupted operation, or a
change after the list was made, stops a batch with the same message.

- **Protected since the review.** After you rejected or marked the clip, a scan found a
  reason to [protect](scanning.md#why-a-recording-is-protected) it. This can be a new
  `.keep` file, or a Sony clip with a
  [file such as `C0001M01.XML` or `C0001I01.PPN`](scanning.md#sony-metadata-files).
  - For a rejected clip, run the printed `decide` command. It takes back the reject.
  - For segment marks, start the workspace with the printed `web` command. Choose
    **Preview cleanup**, close that window, select the segment and press **Clear**.
  - To leave these clips as they are, plan only the others with `--clip` and their path.
  - A new scan helps only after the cause is gone, for example a `.keep` file that you no
    longer need. Do not remove a file that belongs to the clip. For `probe failed or changed`,
    [scan with `--profile light`](scanning.md#a-clip-that-could-not-be-read).
- **Changed on disk since the scan.** The message says `changed`, or `missing or no access`.
  Scan again, then review the clip again. A decision is only valid for the version that you
  reviewed.
- **Recover interrupted operations first.** See
  [finish an interrupted operation](#finish-an-interrupted-operation).

Most other refusals name the clip, the file that causes them and a next step:

- **A file that you added after the last scan.** `Companion file or recording lock present:
  'C0001M01.XML'.` means that this sidecar or lock file is now next to a clip. The message
  names both files and says what you can do. A paired LRF alone does not block a plan.
- **A Keep mark or a reference.** A Keep at 1 to 3.5 s blocks a later request to
  remove 0 to 7 s, even if the review does not show the Keep. The message names the
  mark and [the command that ends it](browser-review.md#end-a-mark-of-an-earlier-version).
  Do not delete the review history to clear a hold.
- **A survivor.** An earlier quarantine depends on this recording. The message names the
  clips in quarantine and prints a restore command for each. See
  [Keep a live original](#keep-a-live-original).
- **Overlapping folders.** The same file is registered under two volume names, or it has
  two paths in one volume.
  See [Overlapping folders and copied drives](#overlapping-folders-and-copied-drives).
- **Not enough space.** A plan needs room for new edits plus a reserve of 64 MiB.

### Finish an interrupted operation

A quarantine, restore or purge that stopped early blocks new plans on that volume. In the
history it has the state `prepared`, `restoring` or `purging`. The message of the plan names
each operation, says where it stopped and prints a command that fits:

| The message says | Printed command | Before you use `--apply` |
| --- | --- | --- |
| `move to quarantine stopped`, `restore stopped` or `purge stopped, file still there` | `restore … --preview` | Restore checks the original. It moves it back, or leaves it if it never moved. See [when a move stops](#when-a-move-stops-after-confirmation) and [if a purge stops](#if-a-purge-stops). |
| `purge stopped, file missing` or `purge of its edited copy stopped, file missing` | `purge … --close-missing --preview` | First [look for the file](#close-a-purge-whose-file-is-missing). |
| `purge of its edited copy stopped. --apply permanently deletes that copy` | `purge … --preview` | The original is back in its place. **`--apply` permanently deletes the edited copy.** |
| `quarantine folder or journal entry not usable` or `two files claim this entry` | `restore … --history` | This only lists the history. Inspect the quarantine folder by hand first, with the [recovery runbook](../results/macos-validation.md#recovery-runbook). If the message also says that new plans stay blocked, see [a damaged journal entry](#a-damaged-journal-entry). |

1. Run the printed command. It is a preview or a list and changes nothing.
2. If it was a preview, read it. Then run the same command with `--apply` instead of
   `--preview`.
3. Scan again before you make a new plan. A restored clip can lose its Reject. Review it
   again, or the next plan can leave it out.

### A damaged journal entry

If pyvidsort cannot read an entry in its journal, it says `Journal entry … is damaged.`
and names the quarantine folder. It never restores, purges or closes that entry. You can
still scan, review and restore all other clips.

**New plans and purges on this volume stay blocked, unless the state of the entry is
`restored`, `purged`, `missing` or `retired`.** To end the block, first find the file, then
[retire the entry](#retire-the-entry). A second volume name for the same folder is refused
too. Do not use a second work directory for this drive, because it does not know what is in
quarantine.

**Plans and purges on your other drives can stop too.** pyvidsort checks there if the
damaged entry needs the same file, and some damage makes this impossible. The message is
then `Volume 'SHOOT' has a damaged recovery journal entry.` with the name of the volume
that has the damaged entry. You can still scan and restore clips on these drives.

The entry can also have lost only the name of the copy that must stay. The message is then
`Volume 'SHOOT' has a damaged recovery journal entry that no longer names the copy that must
stay.` with the name of your clip. This stops each clip with the same size as the clip in
that entry. Clips of another size are not affected. If the entry is on another drive, connect
that drive at its old place. If the message comes back, all clips there changed after the last
scan, so scan that drive too. If the clip is on the same drive, take back its rejection, or name
other clips with `--clip`.

First find the file. The place depends on the state that
`pyvidsort restore --volume SHOOT --history` shows for the entry:

| State | Where the file can be |
| --- | --- |
| `prepared` | Still at its old path, or in the quarantine folder as `original` with its old extension. |
| `applied` | In the quarantine folder as `original` with its old extension. |
| `restoring` | In the quarantine folder, back at its old path, or beside that path with `.recovered-` in its name. |
| `purging` | In the quarantine folder as `original` or `edit` with an extension, or as a hidden `.purge-…` file without one. If neither is there, the purge can have removed it already. If it was the purge of an edited copy, the original is at its old path, or beside it with `.recovered-` in its name. |
| `restored` | At its old path, or beside it with `.recovered-` in its name. An edited copy can be in the quarantine folder. |
| `purged` or `missing` | No longer in quarantine. |
| `null` or unknown | In any of these places. The last event in the history can show how far the operation went. |

If you cut the clip, its edited copy is `edit.mp4` in the quarantine folder, or a file with
`.review-` in its name beside the old path.

1. List all files in the quarantine folder. Finder and a plain `ls` do not show names that
   start with a dot.

   ```sh
   ls -lA /Volumes/SHOOT/.pyvidsort-quarantine/OPERATION_ID
   ```

2. Copy the file to another place. Give the copy of a `.purge-…` file its old extension, or
   a player may not open it. `recovery.json` in the same folder can show the old name.

   ```sh
   cp -n /Volumes/SHOOT/.pyvidsort-quarantine/OPERATION_ID/.purge-NAME ~/Videos/clip.mp4
   ```

3. Play the copy. Do not delete anything in the quarantine folder, and leave the journal
   unchanged.

#### Retire the entry

This ends the block. **pyvidsort can never restore the file of this entry after that**, so
first make sure that you have the file. No file is moved or removed by this command.

1. Preview before moving any file. It shows what pyvidsort still knows about the entry and what
   retiring changes. It changes nothing. For an entry without a readable ID, the message
   about the entry prints this command with a name such as `entry-7`.

   ```sh
   pyvidsort purge --volume SHOOT OPERATION_ID --retire --preview
   ```

   If another journal entry claims or names the same quarantine folder, stop.
   Leave both entries and their files in place. Check the
   [journal backup](#use-a-backup-of-the-journal) before trying to recover either one.
   A matching `recovery.json` alone cannot resolve this conflict.

   If it names damaged labels, first put back `review.sqlite` from your
   [backup](library.md#back-up-and-upgrade-the-catalog). Such a clip counts as protected.
   If it says `Not possible yet`, do what the text after it says. The reason can be a file in
   the folder, a missing or unreadable folder, a file in another folder that no entry names,
   a clip or LRF of the same recording that is still in quarantine, or a drive that can be
   another one.

2. Only when the preview asks you to move the remaining files, move them to a new
   empty folder outside quarantine.
   **Leave `recovery.json` in the folder**, because it shows that this is the right drive.
   With `-n`, `mv` does not replace another file. Then list the
   folder to see that the file is gone from there.

   ```sh
   mkdir /Volumes/SHOOT/Recovered && mv -n /Volumes/SHOOT/.pyvidsort-quarantine/OPERATION_ID/original.mp4 /Volumes/SHOOT/Recovered/clip.mp4
   ls -lA /Volumes/SHOOT/.pyvidsort-quarantine/OPERATION_ID
   ```

   Repeat the preview from step 1. Continue only when it lists no blockers.

3. Run the command with `--apply` in place of `--preview`. Type a note that says where the file
   is now, then the phrase that the command shows. The journal keeps your note, the time and
   the old text of the entry.
4. Scan the volume again. Only decisions from after this scan count.
5. **Protect the clip again if you want to keep it.** pyvidsort cannot tell all protections that
   it had. Find the file at its **current** path and use its ID in place of `CLIP_ID`.
   The old path might now name another file.

   ```sh
   pyvidsort find --volume SHOOT --path Recovered/clip.mp4
   pyvidsort decide CLIP_ID --protect
   ```

6. Review the clips again. A reject or a segment mark from before that scan does not count for
   cleanup. This is also so if the clip has a new ID, or if an undo or a new path brings the
   reject back. The next plan names each such clip and prints the command that helps. If you put
   back an older `review.sqlite` later, scan and review again.

Files that were already in quarantine can then only be restored, not purged. Restore them, scan
and review them again.

**If the same drive has another path or device number now**, add `--at-root` and its folder to
the preview and apply commands in steps 1 to 3. Disconnect a copy or clone of the drive first, because it can
look the same. [Restore the other clips](#restore-after-the-device-number-changed) in the same way,
then scan with `--confirm-root`.

```sh
pyvidsort purge --volume SHOOT OPERATION_ID --retire --at-root /Volumes/SHOOT-1 --preview
```

**`Nothing on this drive shows that it is the one of this entry`** means that another drive can
have the same name, path or device number. The file would then still be in quarantine on the real
drive, and nobody could restore it. Only the quarantine folder of the entry with its own
`recovery.json` shows the right drive. The folder of another clip does not. Connect the right
drive, or put this folder back. A new folder that you make by hand does not help.

If the entry has no readable ID, pyvidsort looks for the folder of each ID that the journal has
lost. All of them must be on this drive.

**If the folder with `recovery.json` is gone, you cannot retire the entry, and it keeps blocking
new plans and purges.** Then only a [backup of the journal](#use-a-backup-of-the-journal) ends the
block. You cannot [retire the volume](#retire-a-volume) either while it has this entry.

An earlier version of pyvidsort does not know retired entries. With the same work directory,
it still blocks new plans and purges on this volume.

#### Use a backup of the journal

If you cannot retire the entry, you can use a
[backup of the work directory](library.md#back-up-and-upgrade-the-catalog).
All volumes share one journal, the file `cleanup.sqlite`. So the backup must be newer than
the last quarantine, restore and purge on **any** of your drives. The history of each volume
shows the times in UTC.

**Never use an older backup.** pyvidsort cannot notice it and gives no warning. The old
journal does not know the clips that you quarantined later. `restore` can then no longer
bring them back, and a plan can pass that the current journal would stop.

1. Stop all pyvidsort commands and browser sessions.
2. Move `cleanup.sqlite` out of the work directory and keep it, together with
   `cleanup.sqlite-journal` if there is one.
3. Copy `cleanup.sqlite` from the backup into the work directory.

#### Finished entries

A damaged entry with the state `restored`, `purged` or `missing` in the history blocks
nothing, with one exception. If the LRF that belongs to it is still in quarantine, new plans
and purges stay blocked until you [restore that LRF](#step-4-restore). If the entry has lost
its own ID, the history shows no state for it, also after a finished purge. Then it blocks like
any other damaged entry, also on your other drives, until you [retire it](#retire-the-entry).

## Quarantine and restore

### Step 3: quarantine

Look at the plan once more, then apply it.

```sh
pyvidsort quarantine --plan ~/cleanup-1.json --preview
pyvidsort quarantine --plan ~/cleanup-1.json --apply
```

`--apply` prints the plan again and asks for a phrase, for example:

```text
Type QUARANTINE a44bc02b to confirm or press Enter to cancel >
```

You have five minutes. After you confirm, the plan is used up, even if a move then
fails. If you cancel, you can use the plan again.

- A whole clip moves to `.pyvidsort-quarantine/<operation>/original.<ext>` on the
  same drive.
- For a cut, FFmpeg first writes and checks a new file next to the original,
  `<name>.review-<id>.mp4`. Then the original moves to quarantine.
- A paired LRF stays where it is, unless you
  [include it](#quarantine-a-duplicate-and-its-lrf).
- Each operation has an ID. The list of operations is in the journal in your
  work directory. A copy of the recovery data, `recovery.json`, is next to the
  quarantined file.

A new edit is not equal to the original. It has 8-bit H.264 video and the first
audio track as AAC. Other audio tracks, subtitles, camera metadata, HDR and
exact color can be lost. Play the edit before you go on.

Processing stops at the first failure. Earlier clips of the plan can already be
in quarantine. Look at the history before you continue.

Scan again after you apply a plan. Until then, `pyvidsort find` still lists the moved clip
at its old path.

### Step 4: restore

List what is in quarantine, then preview and restore one entry.

```sh
pyvidsort restore --volume SHOOT
pyvidsort restore OPERATION_ID --volume SHOOT --preview
pyvidsort restore OPERATION_ID --volume SHOOT --apply
```

Type the phrase that the command shows, for example `RESTORE 1` for one file. You can
name several IDs. To restore everything from one plan, use the plan revision instead:

```sh
pyvidsort restore --batch REVISION --volume SHOOT --preview
pyvidsort restore --batch REVISION --volume SHOOT --apply
```

Restore checks the content of the original again after the move. If the clip was
trimmed, the edit moves into the operation folder as `edit.mp4`. It still uses
space there.

If you deleted the folder of the clip after the quarantine, the restore stops and names
the folder. Create it again, then repeat the restore.

Restore never overwrites a file. If another file has the old name, see
[Resolve a name conflict](#resolve-a-name-conflict). To read the history without
the drive, use:

```sh
pyvidsort restore --volume SHOOT --history
```

It lists each state with its time in UTC, and recorded failures. If the disk
with the journal was full or missing, a failure may not be recorded. Look at the
files too.

**Scan again after a restore.** The move can give the file a new clip ID. The scan
[moves tags, ratings, ranges and notes to it](scanning.md#when-a-clip-gets-a-new-id) and
says how many moved. On a drive with exact file times, such as APFS, a Reject does not
move, so the clip is `undecided`. Marks on passages do not move either. A Trim or Delete of
the earlier version no longer counts, but [a Keep still blocks
cleanup](browser-review.md#end-a-mark-of-an-earlier-version).

After a restore with `--keep-both`, the clip has another name. Its labels stay with the
old name.

### When a move stops after confirmation

After the recovery data is saved, pyvidsort checks the files, survivors, holds,
folders and the 64 MiB reserve again. If a check fails, the entry stays
`prepared` and the original can still be at its normal place. A trim can also
stop between moving the original and publishing the edit. The unfinished edit
can still use space.

1. Stop other programs that write to the drive. Keep the recordings and the
   quarantine folder as they are.
2. Look at `pyvidsort restore --volume SHOOT --history`. A new plan also names the
   operation and [prints the command that fits](#finish-an-interrupted-operation).
3. Connect the same drive again. If space is short, make room in another way.
   Leave Keep marks and protected files in place.
4. Preview and restore the entry by its ID. If the original never moved, restore
   checks it in place. If it moved, restore needs the old name to be free.
5. Scan again before you review new work. The old approval is used up.

If a file is missing or changed, follow the
[recovery runbook](../results/macos-validation.md#recovery-runbook).

Back up `catalog.sqlite`, `review.sqlite`, `label-record.sqlite`, `cleanup.sqlite` and the
quarantine folder together. If the journal is lost, `recovery.json` records the old path
and checksums for a check by hand. pyvidsort does not import that file. If
encoding stops before the journal entry exists, the original is still in place,
but temporary files may remain.

## Separate permanent removal

### Step 5: purge

> **Purge cannot be undone.** It deletes files for good. A verified edit can lack
> footage, audio tracks, metadata and original quality. A second copy on the same
> drive is lost if that drive fails. Check your separate backup, and play the
> surviving file yourself.

Before your first purge, restore one entry as a rehearsal. Then scan, review and
quarantine it again.

```sh
pyvidsort purge --volume SHOOT
pyvidsort purge OPERATION_ID --volume SHOOT --preview
pyvidsort purge OPERATION_ID --volume SHOOT --apply
```

1. The first command lists the history. The drive must be connected.
2. `--preview` reads the survivors in full and shows each file that goes and the
   file that stays. Large files take time. You can name up to 32 IDs. One blocked
   entry stops all of them.
3. `--apply` repeats the preview and asks for a new `PURGE` phrase. For each
   trimmed original you also type a `LOSE` phrase. Press Enter to cancel. The
   approval ends after five minutes.
4. Leave the drive connected until the result appears. Purge stops at the first
   failure. **Files that it already removed cannot come back.**
5. Scan again before you make another plan.

There is no purge without a person. `--apply` works only in an interactive
terminal. `--json` prints a preview with private paths, and it authorizes nothing.

The result shows the size of the removed files as `logical_bytes` and the measured
change of free space as `delta_bytes`. The two can differ because of snapshots,
shared blocks and other programs. To see the real gain of a trim, compare the free
space **before you created the edit** with the free space after the purge.
`--goal-bytes 104857600` adds the remaining gap to the report and changes nothing
else. Journal entries, recovery records and LRF files that you did not select stay
on the drive.

### Which file must survive

| File in quarantine | What must exist on the same volume |
| --- | --- |
| Whole recording | Another cataloged file with the same length and SHA-256. It must be a separate file, and you must not have rejected it. |
| Original after a cut | The edit that this cleanup made, unchanged. If the plan also recorded an exact copy, that copy must exist too. |
| Archived edit after a restore | The restored original, unchanged. Only the edit is removed. |
| Duplicate LRF that you included | Its own exact LRF copy next to the surviving recording. You can purge it only after the recording is purged or [closed as missing](#close-a-purge-whose-file-is-missing). |

An LRF, a similar picture or a score never counts as a survivor of a recording.
There is no override for a missing exact copy.

If the plan recorded no survivor, the preview can find another exact copy. Check
its path. An approval never moves to a different survivor.

These changes also block a purge: a changed decision, a Keep mark on the
original, a new lock or sidecar file, a linked file or a failed identity check.

**A sidecar file at the old path of the recording blocks its purge too.** This includes a
Sony file such as `C0001M01.XML` or `C0001R01.BIM` for `C0001.MP4`. An earlier version could
quarantine the clip and leave that file behind. Restore the clip to keep the files together.

Very old quarantine entries can lack the saved decision. Restore them, scan,
review and quarantine again.

### If a purge stops

If something changes after the last checks started, the entry can stay in
`purging`. The original can then have a temporary name in its operation folder.
Do not rename it.

1. Connect the original drive and look at the folders and at
   `pyvidsort restore --volume SHOOT --history`.
2. Preview a restore of the operation ID. It can bring back the checked original.
3. To purge after all, start with a new preview and a new approval.

If both the old and the temporary name exist, keep the journal and the folder,
and compare the files by hand.

### If a file is not in its quarantine folder any more

If you move a clip out of quarantine by hand, purge and restore stop. The purge message
names the new location if the last scan found it. **Never replace a file to recover another.**
If another file occupies the recovery path, back up both files and move the other file
to a new empty folder first. Return the missing file only when the destination is empty.
Then restore the operation ID. This checks the file and ends the entry.

### Close a purge whose file is missing

If the program stops right after the removal, the journal still says `purging`
but the file is gone. New plans, browser batches and `scan --confirm-root` stay
blocked, because nothing proves that purge removed the file. Someone could also
have moved it. First look in the operation folder, in the Trash and in any place
where you may have put the file.

```sh
pyvidsort purge OPERATION_ID --volume SHOOT --close-missing --preview
pyvidsort purge OPERATION_ID --volume SHOOT --close-missing --apply
```

The command never moves or removes a file. It reads the survivor in full and
compares the operation folder with the journal. On macOS it asks the filesystem
for the ID of the missing file, which also finds the file in the Trash. Other
systems search only the scanned folder. The preview reports folders that it
could not read.

Type the `MISSING` phrase to confirm. All checks then run again and the entry
becomes `missing`. This ends the way back and counts no saved space. You can plan
again after a new scan.

The entry stays blocked in these cases:

- **The drive is offline, or its device or root folder changed.** Mount it at the
  old path again. If its device number changed, reconnect it until the number
  matches. A scan under a new volume name does not close this entry, and cleanup
  there stays blocked by the old volume.
- **The operation folder is absent, replaced or different.** Its `recovery.json`
  does not equal the journal, or the folder holds a marker or any other file.
- **The file still exists under another name.** Return it to the operation folder
  with its `original` or `.purge-…` name, then restore. Restore refuses a changed
  file. In that case, or if it is a newer copy, make and check another copy, then
  remove the reported file yourself.
- **The survivor is absent, changed or rejected.** For a whole recording, another
  cataloged exact copy is enough after a scan. Return a retained edit, a restored
  original or an LRF to its recorded path.

## Do the same steps in the browser

The browser uses the same decisions and the same journal as the terminal. Each
kind of session can do only its own step:

| Command | What the session can do |
| --- | --- |
| `pyvidsort web --volume SHOOT` | Review and preview cuts |
| `pyvidsort web --volume SHOOT --allow-cleanup` | Quarantine and restore |
| `pyvidsort web --volume SHOOT --restore-only` | Restore only, without a new analysis |
| `pyvidsort web --volume SHOOT --allow-purge` | Purge only |

Stop one session with Ctrl-C before you start the next. Open the full private
link that the terminal prints in Chrome or Chromium. Cleanup confirmations
remain [untested in Safari and Firefox](getting-started.md#which-browser-to-use).
Use Chrome or Chromium for this step.
Closing the tab does not stop a job that already runs.

Two open tabs can each show a valid preview. When you apply the first one, the
second can become invalid. Refresh it.

### Cut or quarantine one recording

This needs the audio extra, a session for the whole volume and a complete ranking.

1. Start a session with `--allow-cleanup` and choose **Cleanup**. You see one card
   per recording. Marks that a filter hides are included. An empty plan means
   that no marked cut is ready.
2. Look at the bar. Green ranges stay. Pink ranges go. Click a cut to return to
   its segment, and use **Play retained ranges** to hear the result without
   making a file. The boundaries of this preview are approximate. Check sound,
   color and timing in the original.
3. Choose **Apply cuts** or **Quarantine clip** and type `APPLY`. Refresh a
   plan that is older than ten minutes. FFmpeg writes and checks the whole edit,
   which takes time for long clips. Leave the drive connected until the job ends.
4. To go back, find the entry under **Recovery history**, choose **Undo cleanup**
   and type `RESTORE`. The ordinary **Undo** button changes marks only.

The cards under **Recovery history** and the output of `restore --history` use different
words for the same state:

| On the page | In the terminal |
| --- | --- |
| Move not finished | `prepared` |
| In quarantine | `applied` |
| Restore not finished | `restoring` |
| Restored | `restored` |
| Purge not finished | `purging` |
| Permanently removed | `purged` |
| Missing | `missing` |

### Review a batch in the browser

Choose **Cleanup**, then **Review batch and whole-clip rejects**. The list has the
saved decisions of the whole volume, from the terminal and the browser. Nothing
is selected at the start. In the [drive workspace](library.md#drive-workspace),
**Preview cleanup** lets you verify a batch without permission to move files. To
apply it, start a session with `--allow-cleanup` and verify again. The button is then
called **Open cleanup**. The page counts rejected clips apart from cuts, and shows what is
in quarantine. That space becomes free only after a purge.

1. Select up to 32 recordings. You cannot select a clip that is protected, held, missing
   or changed since the scan, or that has conflicting decisions. The list shows the
   reason and the next step. If the last scan is incomplete, or if the page names a
   [damaged catalog entry](troubleshooting.md#scanning), scan again first. A clip with
   [damaged labels](troubleshooting.md#decisions-and-tags) is in the list, but you cannot
   select it. Then choose
   **Verify selected**. Full reads can take time. If one check fails, you get no
   approval. The page checks known survivor dependencies and overlapping volumes
   before selection. Finish interrupted recovery before starting a batch. A missing
   survivor or a change after the list opened can still stop verification.
2. Read each path, its place in quarantine, the ranges that stay and the
   surviving file. A possible last copy needs its own `ISOLATE` phrase and can
   only be restored later.
3. Type the `QUARANTINE` phrase within five minutes, or choose **Cancel batch**.
   The approval is used up before the drive is checked again. A failed or
   repeated attempt needs a new preview.
4. **Pause after current clip** finishes the current move and leaves the next
   recording alone. A reload does not stop the batch. Open **Cleanup** again to
   see the progress. A failure stops the rest of the batch.
5. Use **Undo cleanup** for each recording that you want back. Scan again after
   changes.

The approval exists only in the memory of the running server. A restart discards
it. Finished moves stay in the journal. See
[decision record 0021](../decisions/0021-browser-batches.md).

### Purge in the browser

> **This is permanent.** Read [Step 5](#step-5-purge) first.

1. Start a session with `--allow-purge`. Select 1 to 32 entries. Nothing is
   selected at the start. The space goal in MiB is for the report only.
2. Choose **Verify survivors**. Check each path that goes, each file that stays
   and the cut times. One blocked entry stops the whole preview.
3. Type the `LOSE` phrase for each trimmed original and the `PURGE` phrase for the
   batch, then confirm. Or choose **Cancel**. The approval ends after five minutes,
   and a new preview also ends it.
4. Wait for the result. A closed tab does not stop the job.

## Special cases

### Quarantine a duplicate and its LRF

DJI cameras can save a small `.LRF` preview next to a recording. It stays in place
unless you include it. The option accepts only whole rejected duplicates. The
surviving recording must be byte-identical and must have its own byte-identical
LRF with the same name. Try it with two disposable pairs first.

```sh
pyvidsort plan --volume SHOOT --clip Copies/clip.mp4 --with-lrf --out ~/pair-1.json
pyvidsort quarantine --plan ~/pair-1.json --apply
```

In a browser batch, select **Also move the LRF files** before you verify. Check both
surviving files and both destinations.

The recording and the LRF get separate IDs under one plan revision. Use
`restore --batch REVISION` to bring back both. In the browser, choose
**Undo cleanup** for each.

- If the LRF check fails before its move, the recording can already be in
  quarantine while the LRF is still in place. A failure in the last check can
  leave both files in quarantine with the state `prepared`. Look at both paths and
  the history, then preview a batch restore. If a name is taken or a file changed,
  keep all copies and use the
  [recovery runbook](../results/macos-validation.md#recovery-runbook).
- Purge of the recording leaves the LRF in quarantine. You can purge the LRF only
  after the recording is purged or closed as missing, and its own survivor must
  still match. If you are not sure, restore both first.

See [decision record 0025](../decisions/0025-paired-recovery.md).

### Quarantine a last copy

If a clip has no exact copy, a reject needs `--acknowledge-unique`:

```sh
pyvidsort decide CLIP_ID --reject --acknowledge-unique --reason "Test shot"
```

Quarantine then asks for a separate `ISOLATE` phrase. Such a clip counts 0 bytes
toward your goal, and you cannot purge it under this decision. You cannot use this
to isolate all copies of an exact group.

### Keep a live original

Suppose A and B are exact copies. You quarantine A, and B is the verified
survivor. Until you restore or purge A, a later cleanup cannot trim B or move it.
A third copy does not silently replace B.

To make a different choice, restore A, scan, review the copies and make a new
plan. An LRF that still waits for restore or purge can also keep protecting its
recording.

An older quarantine entry can have no recorded survivor. If a new target has the
same size, the plan compares its full checksum with that entry. If they match, you
need one more live copy outside the selection. A different video of the same size
is not affected. If the new target is a trim, check both the edit and the exact
original before you purge. An edit, a preview or a similar shot never counts as
the exact copy.

### Overlapping folders and copied drives

Use one volume name for each folder tree. If the same file belongs to two
registered folders, quarantine and purge stop and name the other volume and its folder:

```text
Error: Recording belongs to ambiguous volume roots. Volume 'INBOX' can hold or protect it too. Check it there. If the recording has moved, scan that volume again. If this message comes back, see 'Overlapping folders and copied drives' in the cleanup guide.
Volume 'INBOX' is the folder '/Volumes/CARD/DCIM/INBOX'.
To see this recording there:
  pyvidsort find --volume INBOX --path A001.MP4 --include-offline
To scan it again:
  pyvidsort scan /Volumes/CARD/DCIM/INBOX --volume INBOX
```

Both commands change none of your files. If the folder is not at this path now, or its drive
has another device number, or it does not answer, a sentence takes the place of the scan
command. The cleanup page in the browser shows the same text. With `--json`, a refused plan
or quarantine also has the fields `volume` and `folder`. `--redact` shows neither name nor
path.

Cleanup also stops when the path is spelled differently, or when a folder is mounted at a
second place, for example with a Linux bind mount or as a second mount of a container. macOS
does something similar with a few system folders, such as `/usr/local` (a firmlink). A
sibling folder is fine. Restore always works with the original operation ID.

Cleanup also stops if you protected the clip under the other name, even if the last scan
there no longer lists it. This counts Keep, Protected and Later decisions, favorites,
project holds, saved ranges, passages that you marked as Keep or that are the reference of
a match, and a copy that an unfinished quarantine needs.

**If a purge stops with this message, restore the clip first.** A scan does not see a clip
in quarantine. The other volume would forget the clip and its automatic protection as a
camera card file. Look at the protection there before you reject the clip again, because the
restore changes the clip and a mark on a passage can then stop counting.

**If you moved clips from one registered folder to another,** the old volume still lists
them. Scan the old folder again. If cleanup still stops, you probably moved a whole folder
with a clip that you had protected. On a Mac OS Extended drive, a single protected clip has
the same effect. If the message names a mark, [end this
mark](browser-review.md#end-a-mark-of-an-earlier-version) with its command. For a hold, follow
these steps with the folder or the clip:

1. Move it back to its old place and scan there again. If something new with the same name
   is there now, rename the new one first. Otherwise a folder can land inside the new one,
   and a clip can overwrite it.
2. [Take back the hold](library.md#what-blocks-cleanup).
3. Move it again and scan both places.

**If one registered folder is inside the other,** a new scan does not end the overlap, and
the message comes back. You cannot [retire a volume](#retire-a-volume) while its folder is
connected, so give the name an empty folder:

1. Look up the clips that you protected under the name that you give up, here `INBOX`.
   Protect them under the name that you keep.
2. If `INBOX` has files in quarantine, restore them.
3. Make an empty folder outside your registered folders and scan it under the old name:

   ```sh
   pyvidsort scan ~/empty-inbox -r --volume INBOX --confirm-root
   ```

The scan forgets all recordings of `INBOX`, and its holds and marks can stop counting. Do
step 1 first.

**If the other drive or folder is gone for good, or the same folder has two names,**
[retire that volume](#retire-a-volume).

**The check can miss an overlap in the cases below.** Holds in the other folder are then not
seen. Before cleanup, connect every registered folder of the drive and scan it again with
`-r`.

- **The other volume does not know the clip.** It has no recording of the clip and no
  protection for it. The automatic protection of camera card files is part of the
  recording.
- **The other folder is not at its old place, and the clip changed.** The folder can be
  disconnected, moved, renamed or replaced by a new one with the same name. A new Finder tag
  also counts as a change. So does a restore from quarantine, but not for a hold if this
  version moved the clip to quarantine. Cleanup can then recognize the overlap only from
  another unchanged file of the same folder that both volumes list. A mark on a passage never
  counts for a clip that you edited or replaced.
- **You scanned the other volume again with `--confirm-root`.** Its folder had a new path or
  number. A hold still counts if the scan moved it to the new clip ID. Holds that stayed
  with an earlier version can stop counting. So can marks on passages, also for a clip that
  did not change.
- **An earlier version moved the clip to quarantine,** and the other folder is not at its
  old place. Restore the clip, scan both folders and make a new plan.
- **You use a FAT32 or exFAT drive on Linux.** Files can get new numbers each time you mount
  it. Even an unchanged clip is then not recognized while the other folder is not mounted.
- **You connected one network share twice.** Both places can show different device numbers.
  Register only one of them.
- **A drive came back with a new device number or path.** An overlapping folder is
  recognized only while at least one of its recordings is unchanged. If you
  edited, replaced, moved or deleted all of them, scan that folder again with
  `--confirm-root` before cleanup. If it has a pending quarantine,
  [restore that first](#restore-after-the-device-number-changed).
- **You have a copy of the drive.** A copy can have the same file numbers and times
  as the original. If both were scanned and cleanup is refused, connect the other
  drive too and scan it again with `--confirm-root`. Keep both connected. Restore
  or purge pending entries on a drive before you disconnect it.
- **You have an image clone.** A clone also keeps the change times. If you connect
  the clone at the old path of the original, scan every registered folder of the
  original again before cleanup. Otherwise its protections can be missed.

### Retire a volume

If a drive is sold, broken or lost, its volume stays in the catalog and can block the cleanup of
another drive. The command below takes it out of the catalog. It opens, moves and deletes no
video file.

1. Look at the preview. It changes nothing.

   ```sh
   pyvidsort catalog retire --volume OLD
   ```

   It shows the folder, the last complete scan, the number of clips, how many are protected or
   marked Keep, and how many are possibly the last known copy. It also names the clips of other
   volumes that `OLD` still protects.
2. Run it again with `--apply` and type the phrase that it shows.

   ```sh
   pyvidsort catalog retire --volume OLD --apply
   ```

**What happens to your records:**

- **The list of clips is gone.** `find`, reports and offline search no longer show them. Saved
  plans for this volume no longer work.
- **Tags, choices, ranges and notes stay** in `review.sqlite`. `pyvidsort history --volume OLD`
  lists the clips with labels. If the drive comes back, scan it under the same name, and you find
  them again. At another place or with another number, this scan needs `--confirm-root`. Saved
  reference frames stay too.
- **Protections still count for the same file** on every other volume, also under another name. This
  covers Keep, Protect and Later, favorites, project holds, saved ranges, Keep marks and references.
  A cleanup that stops for this reason names the hold and the command that ends it.
- **Protections by the last scan end with the list,** for example for a `.keep` file next to the
  clip or a camera card folder. The preview counts them in `by the scan`. For the same clip in
  another volume, only the scan of that volume counts. To keep such a clip, protect it there.
- **They also count for the same place.** If a file was edited, pyvidsort looks at the folders above
  it, at the clips that both lists have, and at the file number. This works for any later volume
  name, for a parent folder and for a folder inside it.
- **An edited file on another drive can be another file.** If its number and place do not fit any
  more, nothing shows that it is the same one. Protect it under the name that stays before you
  edit it.
- **You can retire more than one volume.** The preview names the clips that an earlier retired
  volume protects. These protections go on.
- **The name keeps its labels and holds.** If you use it for another folder, the scan stops and asks
  for `--confirm-root`. After that it names the holds that are not on a clip of the new list. They
  still protect the same files. For another drive, better choose a new name.
- **A copy is free again only if the retired folder is back.** An equal file on another drive, as on
  an image clone, counts as the held one. This ends when you scan the retired folder again under its
  name. It must be connected with the same device and folder number, have a clip that has not
  changed since, and still have the held clip. A clone with the old name does not end it, and
  neither does the drive itself if it has another device number now. Then end the hold with the
  command from the message, if you no longer need it. This ends the protection of the original too.
  So clean up the clone, and then protect the original again.
- **A label change that includes such a clip cannot be undone** until its drive is back and you
  scan it under the same name.

**The command refuses** and names the next step in these cases:

| Reason | What to do |
| --- | --- |
| The folder is connected. | Keep the volume, or disconnect the drive if you really want to give it up. |
| The folder has another number, but still has clips of this volume. | It can be the same drive. Scan it again with `--confirm-root`. |
| The folder does not answer or cannot be read. | Connect the drive again or eject it, or check the access rights. |
| A clip is in quarantine, or a purge did not finish. | Connect the drive and [restore the clip](#step-4-restore). |
| A journal entry is damaged. | Follow [a damaged journal entry](#a-damaged-journal-entry). |
| A copy to an archive is not finished. | Finish it with `--resume`, or delete the part that the message names. |
| A hold of this volume protects a clip that has changed since then. | Protect that clip itself with the printed command. |
| Saved data is damaged, or the labels are lost. | Put back your [backup](library.md#back-up-and-upgrade-the-catalog). |

If a drive is lost with clips in quarantine, its volume cannot be retired.

**If the drive is connected at another place, do not retire its volume.** Scan it there under the
same name with `--confirm-root`.

**One folder with two names.** You can retire one of the names while the folder is connected. Scan
the folder completely under the name that you keep first. Both names must stand for the same top
folder. The holds of the retired name then also protect the clips at the same paths there. The
same is true if you retire the second name later too. For a folder inside another one, use the
steps in [overlapping folders](#overlapping-folders-and-copied-drives).

An earlier version of pyvidsort does not know retired volumes and would ignore their protections.
Do not use it with the same work directory.

### Other drives and network shares

You can register folders on other drives and on network shares too. Cleanup of a local drive
does not need them all. It leaves a volume alone if all these points are true:

- **Its folder is on another file system.** pyvidsort asks your computer for its list of
  mounted drives. The computer keeps this list itself, so no drive has to answer.
- **Its last scan saved another device number than your local drive has.** The computer can
  give the number of one drive to another one when you connect them again.
- **What pyvidsort saved about the volume names no file that can be this clip.** This covers
  its last scan, holds, marks and recovery journal. A file with the same number, size and time
  counts, and so does a damaged journal entry of a file with this size. Before a purge, a hold
  counts too if the last scan does not list its clip.
- **The last scans of both volumes list no file with the same number, size and time.**

pyvidsort does not read such a volume. A plan, quarantine or purge then continues while a
share does not answer. Restore needs no other volume.

In all other cases, cleanup has to look at the folder. After 2 seconds without an answer it
says so, for example `Waiting for volume 'NAS' at '/Volumes/NAS/footage'`. After about 10 seconds it
stops, because the share could have the only protection of the clip:

```text
Error: Volume 'NAS' can hold or protect this recording too. Its folder '/Volumes/NAS/footage' cannot be checked: no answer within 10 seconds. Connect it again, then repeat this step. If you can never connect it again, disconnect it from your computer, then take its volume out of the catalog. Its holds and marks still protect the same files then. See 'Other drives and network shares' in the cleanup guide.
To see what that changes:
  pyvidsort catalog retire --volume NAS --preview
```

Connect the share again and repeat the step. Each file is checked again right before it moves
or is removed, so a share that stops in between stops the cleanup too.

**If you can never connect the share again,** disconnect it from your computer, so that its folder
is gone. Then [retire its volume](#retire-a-volume). Its holds and marks still protect the same
files. While your computer still lists the share, the command waits for about 10 seconds too, and
then refuses, because the share can still come back. A retired volume never makes a command wait.

[Other commands](library.md#a-volume-that-does-not-answer) wait for about 10 seconds too.

This has limits:

- If you clean up the share itself, each step waits for it. So do other commands that read the
  files of their own volume there, for example `scan`, `analyze`, `duplicates` or `review` with `--volume NAS`.
- A drive can hang while the computer still lists it as part of the drive that you clean up.
  Then cleanup waits as before.
- A link can take the place of a registered folder on any other drive or share, and lead to
  the drive that you clean up. If all points above are true, cleanup does not see this, and it
  can remove a clip that you protected in the other volume. This happens for example if you
  copy the folder to your local drive and put a link in its old place, because the copies are
  new files. Scan the folder again with `--confirm-root` after such a change, and protect the
  clips again.

### A folder mounted twice in one volume

If a folder is mounted a second time below the folder that you scan, the scan lists each of
its clips under two paths. It says how many files this affects, and it protects both paths
with the reason `same file as 'w/clip.mp4'`. They are never counted as duplicates or as
space to save. The total size counts such a file once, but the number of videos, the folder
sizes and the LRF line count both paths.

Plan, quarantine and purge stop and name both paths, also with a catalog from before this
check. This includes a single clip that is mounted at a second place, and a clip that was
already in quarantine when you scanned its other path:

```text
Error: 'v/clip.mp4' and 'w/clip.mp4' are two paths of the same file. Leave one of them out with --exclude and scan again.
```

Keep the folder in which you made your decisions, and leave the other one out:

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --exclude 'w'
```

A clip that you protected under the path you left out stays protected. The message then says
`is the same file as` or `under its other path`. To clean it up, scan with the other folder
left out, [take back the hold](library.md#what-blocks-cleanup) or
[clear the mark](browser-review.md#mark-a-passage), and change the option back. If the folder
or clip is no longer mounted at the path that you left out, the message names the command that
[ends the hold](library.md#end-a-hold-of-an-earlier-file). For a mark on a passage, the message
always names [the command that ends it](browser-review.md#end-a-mark-of-an-earlier-version). After
a change, purge checks whether the other path still points to this file, even if its size
or modification time changed. A mark that matches the saved state when the file entered
quarantine can still stop purge after a later change to permissions or Finder tags.

**A renamed folder has the same effect.** pyvidsort cannot tell it from a mount that is
gone. If you protected a clip and then renamed its folder, the message names the hold under
the old path and the command that ends it. See [a hold of an earlier
file](library.md#end-a-hold-of-an-earlier-file). It does the same for a mark on a passage.

A hard link is a second name that the drive itself counts. It keeps its own reason,
`hard link`. If a drive does not count the names, a hard link there looks like a second
mount, and cleanup stops too.

**The check can miss the other path if the folder or clip is no longer mounted there** and
one of these things happened:

- The clip changed after you set a hold on it, and no later scan listed the other path. A new
  Finder tag also counts as a change. A restore does not, if this version moved the clip to
  quarantine. It does count if you set the hold while a quarantine or purge of the clip was
  interrupted, or after the clip had changed inside the quarantine folder.
- The clip changed after you marked a passage as Keep or as the reference of a match, and
  the journal has no matching state. A restore or a new Finder tag can cause this. A later scan does not help, because it
  moves holds to the changed clip, but not marks. If the clip still has the same size and
  modification time, the purge preview names the mark after `Check first.`
- An earlier version moved the clip to quarantine after you had protected it under the other
  path. Before you purge such a clip, mount the folder at both places again and scan.
- Only a sidecar file or the name of the folder protected the clip under the other path, and
  the last scan did not list that path. pyvidsort saves no decision for such a protection.
- The drive came back with a new device number, or you moved the scanned folder and used
  `--confirm-root`. A hold still counts, unless an earlier version saved it and no scan with
  this version has listed the other path. Marks on passages still count after a move of the
  folder, but not with a new device number.

A plan can also miss a single clip that is mounted under another file name, if you leave that
name out of the scan. A purge finds the protection there while the clip is still mounted, even
if the clip changed. After that, the list above applies to a purge too. On a drive that keeps
the change time of a moved file, such as Mac OS Extended, a purge then cannot find a protection
under another file name at all, because a renamed clip looks the same there.

**If a purge stops because of the other path, restore the clip first. Check it before you
reject it again.** After the restore, a mark of a path that is not mounted does not stop the
next plan and purge, so they can remove the clip. A hold still stops them, apart from the cases
in the list above. This is also true if you purged the edited copy of the clip in between.

**An interrupted purge checks the holds and marks of now before it continues.** If an earlier
version began the purge, the exact state of the file is not known. Then a hold can stop it that
a renamed clip left at its old path. You can restore the clip, or end the hold with the command
in the message.

Nothing can restore the archived edit of a clip that you already restored. If its purge stops,
the message names the quarantine folder. To keep the edit, copy `edit.mp4` from there to another
place. The entry blocks nothing, so the edit can also stay there. This is different if the purge
of the edit was interrupted. Until it ends, no clip can move to quarantine. Copy the file that
the message names if you want to keep it. Then end the hold and purge the entry again.

### Apply a plan without a prompt

Approve one exact plan in a terminal first. The approval is valid for five minutes
and for one attempt.

```sh
pyvidsort quarantine --plan ~/cleanup-1.json --approve
pyvidsort quarantine --plan ~/cleanup-1.json --apply --approved-revision REVISION --json
```

Use the full revision that `--approve` prints. An attempt with the drive offline
also uses up the approval. The revision alone gives no permission. Analysis jobs
cannot approve a plan, and there is no such option for purge.

### Resolve a mount change or name conflict

Keep the original work directory and volume name. If the old folder is absent,
pass the new path of the **same** scanned folder:

```sh
pyvidsort restore --at-root /Volumes/SHOOT-1 --batch REVISION --volume SHOOT --preview
pyvidsort restore --at-root /Volumes/SHOOT-1 --batch REVISION --volume SHOOT --apply
```

This checks the device, the folder number, the scan and the file contents. It
refuses another folder, a symbolic link and an old path that something else now
uses. The new path counts for this restore only. It gives no permission to purge. Do not use `scan --confirm-root`
to get around a recovery problem. It is blocked while an entry is pending.

### Restore after the device number changed

macOS can give a drive a new device number when you connect it again. Restore and
purge then stop, and so does `scan --confirm-root` while a quarantine is pending.
Your files are safe. Pass the current path of the scanned folder to `--at-root`,
even if it is the old path:

```sh
pyvidsort restore --at-root /Volumes/SHOOT --batch REVISION --volume SHOOT --preview
pyvidsort restore --at-root /Volumes/SHOOT --batch REVISION --volume SHOOT --apply
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --confirm-root
```

Give the scan the same options as your first scan. Without `-r`, it stops if listed
recordings in subfolders still exist and no `--exclude` covers them. Restore all pending
entries before you scan. Purge stays blocked until that scan and a new review.

The scan gives every clip a new ID and
[moves the labels of unchanged recordings](scanning.md#when-a-clip-gets-a-new-id) to it.

The scan also starts a new journal for the volume. The history of earlier operations is
then no longer listed, and an archived `edit.mp4` of a restored trim can no longer
be purged by its ID. Save the output of `restore --history` first if you need it.

The device number no longer identifies the drive, so the command checks other
evidence:

- The scanned folder must have the same inode number.
- Each operation folder must hold a `recovery.json` that equals the journal entry.
- Each file must have the recorded inode, size, time and SHA-256.

The phrase that you type then starts with `SAME DRIVE`. Without an ID or a
revision, the command only lists the entries. `recovery_folder_matches` shows
whether the connected drive has the folder of each entry.

**Disconnect every clone and copy of the drive before you continue.** An image
clone passes all these checks, and a file copy can pass them by chance. If you
restore on a clone, the journal says `restored` while the original drive still
holds the file in quarantine.

An interrupted purge can stay blocked if its file is gone, or if it was removing
an edit whose original you had already restored. Restore cannot finish these
entries. Reconnect the drive until the old number returns, then finish the purge
or [close it as missing](#close-a-purge-whose-file-is-missing).

### Resolve a name conflict

When another file has the original name, you can keep both. Select **one** ID and
look at the proposed name first.

```sh
pyvidsort restore OPERATION_ID --volume SHOOT --keep-both --preview
pyvidsort restore OPERATION_ID --volume SHOOT --keep-both --apply
```

The restored file becomes `<name>.recovered-<operation-id>.<ext>`. For a pair, the
suffix is the ID of the recording. The command refuses a linked file in the way
and a used destination. An interrupted restore remembers the chosen name. Check
both versions, and any LRF you kept, before you scan again. `--keep-both` gives no
permission to purge.

If a new file takes the name after you previewed the restore of an interrupted
purge, nothing moves and the entry stays `purging`. Look at the new file and
request a new preview.

## More detail

- [Recovery runbook](../results/macos-validation.md#recovery-runbook) for lost
  journals, missing files and conflicts
- Design records: [reversible cleanup](../decisions/0009-reversible-cleanup.md),
  [permanent purge](../decisions/0010-permanent-purge.md) and
  [frozen plans](../decisions/0016-frozen-plans.md)
- Measurements: [recovery and purge](../results/test-history.md#measuring-recovery-and-purge)
  and [cleanup on macOS drives](../results/macos-validation.md)
