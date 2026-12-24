# Review and apply a frozen cleanup plan

Use a disposable copy on a supported volume and keep the private work
directory outside the footage. See [installation](../../README.md#quick-start)
and the [tested filesystems and recovery runbook](../results/macos-validation.md).
On the tested macOS exFAT driver, stop after review. Cleanup requires
same-volume exclusive moves. Never use your only copy for a trial.

## Select and inspect

```sh
pyvidsort scan "$trial" -r --volume Trial --profile light
pyvidsort duplicates --volume Trial --exact
pyvidsort web --volume Trial --library
pyvidsort find --volume Trial
```

Play both files. Stop the browser server when finished. Set `clip` to
the ID of the unwanted copy and choose an unused plan filename outside
the recording tree. A duplicate report cannot create a rejection.

```sh
pyvidsort decide "$clip" --reject --reason "Checked against the keeper"
pyvidsort plan --volume Trial --out cleanup.json --goal 20GiB
pyvidsort plan show cleanup.json
pyvidsort quarantine --plan cleanup.json --preview
```

Without `--out`, the original `plan --volume Trial` rebuilds a ranked
segment preview. With `--out`, the CLI freezes current whole-clip rejects
and reviewed segment cuts directly from local history. Use repeated
`--clip relative/path.mp4` options to select up to 32 pending recordings.
All Keep and reference holds still apply. Reopen the original ranked
review to associate older segment IDs before freezing. A mixed rejection
and segment decision on the same recording needs resolution first.

A single-recording preview checks saved Keep and reference intervals
from other queues without adding their Trim or Delete decisions. A
different queue cannot override a Keep. A disjoint cut can be previewed,
but a saved Keep still protects the original from purge. After an
interrupted operation or a conflict with an older journal, use Restore
and inspect the recovered recording. Do not discard review history to
clear a hold.

Use distinct source trees. Another name for the same folder, or an
overlapping registered folder covering the selected file, blocks quarantine
and purge. This also applies when the path is spelled differently. A sibling
folder outside the target path is fine. Restore stays available under the
original operation ID.

A drive can return with a new device number or at another path. An
overlapping folder is then recognized only while at least one of its
recordings is unchanged there. If you edited, replaced, moved or deleted all
of them, scan that folder again with `--confirm-root` before cleanup. If it
has a pending quarantine,
[restore that first](#restore-after-the-device-number-changed).

A copy of a drive can have the same file numbers and times as the original.
If both were scanned and cleanup of one is refused, connect the other drive
too and scan it again with `--confirm-root`. Keep both connected. Restore
or purge pending quarantines on a drive before you disconnect it.

An image clone also keeps the change times. If you connect the clone at the
old path of the original, scan every registered folder of the original again
before cleanup. Otherwise its protections can be missed.

The private JSON file contains relative paths, root location and identity,
generation, revision, decisions, reasons, source and reference checks,
LRF details, estimated staging, present free space and projected gain.
Keep it private. A changed or foreign file is rejected before interpreting
its contents. Recheck with the same work directory after reconnecting.
A rescan or changed decision requires a fresh revision and filename.

A new scan can protect a clip that you rejected before, such as a Sony clip
with its `C0001M01.XML` file. A plan for the whole volume then stops. Set that
clip to Undecided, or plan the other clips with `--clip` and their path.

A complete duplicate needs a distinct verified survivor on this volume.
Keep an independent backup. A unique rejection requires
`decide --reject --acknowledge-unique` after review. Its separate
`ISOLATE` prompt permits reversible quarantine only. It contributes zero
projected bytes and cannot be purged under this decision. The selected
members of an exact group cannot all be isolated as unique.

### When something blocks the plan

One blocked clip or operation stops the whole plan. In the three cases below,
the message names what blocks the plan and says what to do next. It shows up
to five entries and the total. Use `--json` for the full list. If you use
`--work-dir`, add it to a suggested command. Some other refusals do not name
the clip.

- **Protected since the review.** A clip got protection after your decision,
  such as a `.keep` file. It stays out of cleanup. Change the decision with
  the suggested command, or plan only other clips with `--clip`. To clear
  segment marks, open the workspace, choose **Preview cleanup**, close that
  window, select the segment and press **Clear**. A rescan helps only after
  the cause is gone.
- **Changed on disk since the scan.** Rescan, then review the clip again.
- **Recover interrupted operations first.** A move, restore or purge stopped
  early. The suggested command fits its state and only shows a preview. Then
  use `--apply` instead of `--preview`, and rescan. Review a restored clip
  again, or the next plan can leave it out. For an edited copy, `purge` with
  `--apply` permanently deletes that copy. If a file is missing,
  [look for it first](#close-a-purge-whose-file-is-missing). If the command is
  `restore --history`, the quarantine folder needs a
  [manual inspection](../results/macos-validation.md#recovery-runbook) first.

## Keep a live original

Suppose A and B are exact copies. You quarantine A with B as the
verified survivor. A later cleanup cannot trim B or move it to another
quarantine while the earlier operation needs it. A third copy does
not silently replace your chosen survivor. Use Recovery history to
restore A if you want to make a different choice. Rescan, review the
copies and generate a fresh preview. A separate LRF still awaiting
recovery or purge can continue to protect its master keeper.

Single-recording moves can leave an earlier quarantine without a named
survivor. When a new target has the same size, the planner compares
its full digest with the recorded original. Matching content requires
a separate verified live copy outside the selection. A different video
of the same size remains eligible for its own review. If the new target
is a trim, review both the retained edit and the verified exact original
before considering purge. An edit, preview or similar shot cannot serve
as the exact copy.

The checks use the journal in the current work directory. Keep one
catalog per drive, avoid concurrent external edits and make independent
backups. A separate catalog cannot see the first catalog's journal.

## Quarantine and restore

```sh
pyvidsort quarantine --plan cleanup.json --apply
pyvidsort restore --volume Trial
pyvidsort restore --volume Trial "$run" --preview
pyvidsort restore --volume Trial "$run" --apply
```

The first command displays the plan and asks for confirmation. Use a
returned operation ID for `run`. Supply multiple IDs for selected recovery
or use `--batch "$revision"` for all outstanding members of one plan.
Review the restore preview and type the confirmation in the terminal.
Restore verifies original bytes again after returning the file. It archives
a retained edit. A collision stops the operation. Inspect both files, keep
the interloper under a different unused name after backing it up, then
preview again. No recovery action overwrites a file.

If a new file occupies the destination after previewing Undo for an
interrupted purge, recovery leaves the staged original and its
`purging` state intact. Inspect the new file and request a fresh
preview. For one explicit operation, use `--keep-both` to retain both files.

The journal records each operation before the source moves. Processing
stops at the first failure. Earlier members can already be quarantined.
After interruption, stop writers. Run `pyvidsort restore --volume Trial --history`
to list recorded transitions and failures in UTC, even offline. The browser
includes this timeline in **Recovery history**. A full or unavailable
journal disk can prevent recording an error. Inspect the files as well.
If the private journal was lost, use the
[manual recovery procedure](../results/macos-validation.md#recovery-runbook).
The on-drive manifest cannot authorize moves.

### When a move stops after confirmation

An operation can be `prepared` while the original is still at its
normal path. After saving recovery information the app checks the
approved sources and survivors, holds, folders and 64 MiB reserve
again. A trim can also stop between moving the original and publishing
the edit. The staged edit can still occupy space.

1. Stop other writers. Keep both the recording folder and its quarantine
   tree intact. Inspect `pyvidsort restore --volume Trial --history`.
2. Reconnect the verified drive or resolve the location conflict. Leave
   Keep marks and protected files in place. For a space shortage, make
   room independently before attempting new cleanup.
3. Preview the affected operation ID and use Restore. If the original
   never moved, Restore can verify it in place. If it moved, Restore
   checks the stored original and requires a free destination.
4. Rescan before reviewing new work. The previous approval is spent.
   A missing or changed object requires [inspection](../results/macos-validation.md#recovery-runbook).

## Quarantine a duplicate and its LRF

By default the paired LRF stays in place. To include it, select only
reviewed whole-clip rejects. The proposed keeper must be a complete
byte-identical recording with its own byte-identical same-stem LRF.
The option rejects missing, unique, ambiguous or changed pairs. Other
sidecars and locks still block cleanup. Use two disposable pairs first.

```sh
pyvidsort plan --volume Trial --clip copies/take.mp4 --with-lrf --out pair.json
pyvidsort quarantine --plan pair.json --preview
pyvidsort quarantine --plan pair.json --apply
pyvidsort restore --volume Trial --history
```

In a write-enabled browser batch, select **Also move paired LRFs** before
verification. The checkbox starts clear. Check both surviving paths and
both destinations. Quarantine frees zero bytes. The two recovery IDs share
one plan revision. `restore --volume Trial --batch "$revision" --preview`
checks both, including a file that never moved during an interruption.
Replace `--preview` with `--apply` and confirm to recover the outstanding
entries. In the browser choose Undo separately for each entry.

If a keeper goes offline while the LRF is being checked, the master may
already be in quarantine. The LRF stays in place if the check fails
before its move. A failure during final verification can leave both
files in quarantine with both IDs still marked `prepared`. Stop other
writers and inspect both paths and the recovery history. If a source
name is occupied or a stored original has changed, preserve all copies
and [resolve the conflict](../results/macos-validation.md#recovery-runbook) before
previewing the batch restore. Quarantine never rolls back over a new file.

Master purge leaves the quarantined LRF untouched. Only after the master
is purged or closed as `missing` can you preview the separate LRF ID for
permanent removal. Its keeper must still match and the original decision
must still be valid.
If unsure, recover both before purging either file.

## Resolve a mount change or name conflict

Keep the original work directory and volume name. If the old folder
is absent, provide the new absolute path to the **same** scanned folder.

```sh
pyvidsort restore --volume Trial --at-root "$new_root" --batch "$revision" --preview
pyvidsort restore --volume Trial --at-root "$new_root" --batch "$revision" --apply
```

This checks the device, directory inode, catalog generation and file
contents. It refuses another folder, a symlink or a reused old path. The
temporary path is used only for this restore. Do not use
`scan --confirm-root` to bypass recovery. Rebinding is blocked while
operations are pending.

### Restore after the device number changed

macOS can give a drive a new device number when you connect it again.
Restore and purge then stop, and so does `scan --confirm-root` while a
quarantine is pending. Your files are safe. Pass the current path of the
scanned folder to `--at-root`, even if it is the old path:

```sh
pyvidsort restore --volume Trial --at-root "$root" --batch "$revision" --preview
pyvidsort restore --volume Trial --at-root "$root" --batch "$revision" --apply
pyvidsort scan "$root" -r --volume Trial --confirm-root
```

Repeat the other options of your first scan too, such as `--profile`.
Without `-r`, recordings in subfolders leave the catalog. The scan starts
a new journal for the volume. The history of earlier operations is then no
longer listed, and an archived `edit.mp4` of a restored trim can no longer
be purged by its ID. Save `restore --history` first if you need it.

The device number no longer identifies the drive, so the command checks
other evidence. The scanned folder must have the same inode number. Each
selected operation folder must hold a `recovery.json` that equals the
journal entry. Each file must have the recorded inode, size, time and
SHA-256. The phrase to type then starts with `SAME DRIVE`. Restore all
pending entries before you scan. Purge stays blocked until that scan and
a new review.

Without an ID or a revision, the command only lists the journal entries.
`recovery_folder_matches` then shows whether the connected drive has the
operation folder of each entry.

An image clone of the drive passes all these checks, and a file copy can
pass them by chance. If you restore on a clone or copy, the journal says
`restored` while the original drive still holds the file in quarantine.
Disconnect every clone and copy before you continue.

An interrupted purge can stay blocked. This applies if its file is gone,
or if it was removing an edit whose original you had already restored.
Restore cannot finish these entries. Reconnect the drive until the old
number returns, then finish the purge or
[close it as missing](#close-a-purge-whose-file-is-missing).

### Resolve a name conflict

When a regular file occupies the original filename, select **one** ID.
Inspect the generated sibling name first. Both files will remain.

```sh
pyvidsort restore --volume Trial "$run" --keep-both --preview
pyvidsort restore --volume Trial "$run" --keep-both --apply
```

The destination is `<stem>.recovered-<operation-id>.<extension>`.
Paired IDs use the master ID for the suffix. The command refuses a
linked occupant or a used destination. An interrupted restore remembers
the selected name. Verify both versions and any separately retained LRF
before rescanning. Neither option grants permission to purge.

## Apply a reviewed batch

For unattended execution of a specific plan, first approve it at a terminal.
Use the printed full revision for a single job in the next five minutes.

```sh
pyvidsort quarantine --plan next.json --approve
pyvidsort quarantine --plan next.json --apply --approved-revision "$revision" --json
```

An offline attempt consumes this approval. The revision by itself grants
no authority. Analysis jobs cannot approve a plan. Quarantine frees zero
bytes and a trim needs space for a new H.264/AAC copy plus the reserve.
A trim can lose audio streams, color information and metadata. Inspect it
before proceeding. Projected bytes are an estimate. Guaranteed gain is zero.

## Separate permanent removal

After the restore rehearsal, rescan and review the restored version again.
Freeze and confirm a new plan. Use its newly returned operation ID.
Review the survivor and the [permanent purge safeguards](../../README.md#permanently-remove-selected-quarantine-files)
before the last command.

```sh
pyvidsort purge --volume Trial "$run" --preview
pyvidsort purge --volume Trial "$run" --apply
```

The permanent command requires fresh interactive confirmation. Purging
a trimmed original requires individual loss acknowledgment. A completed
purge has no Undo. Check the measured free-space change on the drive.

A companion file at the old path of a recording also blocks purge. This
includes a Sony file such as `C0001M01.XML` for `C0001.MP4`. An earlier
version could quarantine the clip and leave that file behind. Restore the
clip to keep both files together.

A rejected recording cannot qualify as a keeper. When there is no
frozen keeper, preview can find another verified copy. Check its path.
An existing approval never transfers to a replacement.

If a hold, folder or paired file changes after staging, the operation
can remain in `purging`. Reconnect the original volume, inspect the
affected folders and run `pyvidsort restore --volume Trial --history`.
Preview recovery for the operation ID. Undo can return a verified
staged original while preserving a hold. Leave the staging name alone.
Inspect conflicting files manually. A new purge attempt
requires a new preview and confirmation.

### Close a purge whose file is missing

If the process stops right after the removal, the journal still says
`purging` but the file is gone. New plans, browser batches and
`--confirm-root` stay blocked, because nothing proves that purge removed
the file. Someone could also have moved it. First look in the operation
folder, in the Trash and in any place where you may have put the file.

```sh
pyvidsort purge --volume Trial "$run" --close-missing --preview
pyvidsort purge --volume Trial "$run" --close-missing --apply
```

The command never moves or removes a file. It reads the survivor in full
and compares the operation folder with the journal. On macOS it asks the
filesystem for the ID of the missing file, which also finds the file in
the Trash. Other systems search the scanned folder only. The preview
reports folders that could not be read. After you type the `MISSING …`
phrase, all checks run again. The entry then becomes `missing`. This ends
Undo, credits no space and lets you plan cleanup again after a rescan.

The entry stays blocked in these cases:

- The drive is offline, or its device or root folder has changed. Mount it
  at the old path again. If its device number changed, reconnect it until
  the number matches. A scan under a new volume name does not close this
  entry, and cleanup there stays blocked by the old volume.
- The operation folder is absent or replaced, its `recovery.json` differs
  from the journal, or the folder holds a marker or any other file.
- The file still exists under another name. Return it to the operation
  folder with its `original` or `.purge-…` name, then use Restore. Restore
  refuses a changed file. In that case, or if it is a newer copy, make
  and check another copy, then remove the reported file yourself.
- The survivor is absent, changed or rejected. For a whole recording,
  another cataloged exact copy is enough after a rescan. Return a
  retained edit, a restored original or an LRF to its recorded path.

## Review a batch in the browser

Run `pyvidsort web --volume Trial --allow-cleanup` on a supported
disposable volume. Use **Cleanup → Review batch and whole-clip rejects**.
This view includes saved decisions from the terminal and browser for
the whole volume. All checkboxes start clear. In the
[drive workspace](library.md#drive-workspace), **Preview cleanup**
also lets you verify a batch without enabling writes. It issues no
approval ticket. To proceed beyond preview, start a new session with
`--allow-cleanup` and repeat verification. Recovery-only and permanent
purge sessions cannot quarantine batches.

1. Select up to 32 reviewed recordings. Protected items and conflicting
   choices may be unavailable. Choose **Verify selected** to check media
   identities, decisions, references, companions, survivor contents,
   free space and the reserve. Full-file reads may take time. If a check
   fails, no batch authorization is issued.
2. Read each relative path, quarantine destination, retained range and
   proposed output. For an exact copy check the surviving path. A possible
   last copy requires its own `ISOLATE` phrase and can only be restored.
   Same-drive quarantine frees zero bytes. An edited copy takes extra space.
3. To abandon the review choose **Cancel batch**. To proceed type the
   displayed revision-specific `QUARANTINE` phrase within five minutes.
   The server consumes the approval before checking the volume again.
   A failed or repeated submission needs a fresh preview.
4. **Pause after current recording** lets an in-progress move and journal
   update finish. The next recording stays untouched. Reloading the page
   does not cancel an accepted operation. Reopen Cleanup to check progress,
   pause or review the recovery history. A failure stops the rest of the
   batch. Verify which recordings moved before taking further action.
5. Use **Undo cleanup** and `RESTORE` for each recoverable recording.
   Review the remaining selection from scratch when ready. Rescan after
   changes. Permanent removal always requires the independent purge session.

The browser holds one temporary approval in memory. A server restart
discards that approval. Completed actions and recovery instructions remain
in the same local journal as CLI operations. See
[ADR 0021](../decisions/0021-browser-batches.md).
