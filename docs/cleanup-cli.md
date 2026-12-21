# Review and apply a frozen cleanup plan

Use a disposable copy on a supported volume and keep the private work
directory outside the footage. See [installation](../README.md#quick-start)
and the [tested filesystems and recovery runbook](macos-validation.md).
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

The private JSON file contains relative paths, root location and identity,
generation, revision, decisions, reasons, source and reference checks,
LRF details, estimated staging, present free space and projected gain.
Keep it private. A changed or foreign file is rejected before interpreting
its contents. Recheck with the same work directory after reconnecting.
A rescan or changed decision requires a fresh revision and filename.

A complete duplicate needs a distinct verified survivor on this volume.
Keep an independent backup. A unique rejection requires
`decide --reject --acknowledge-unique` after review. Its separate
`ISOLATE` prompt permits reversible quarantine only. It contributes zero
projected bytes and cannot be purged under this decision. The selected
members of an exact group cannot all be isolated as unique.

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

The journal records each operation before the source moves. Processing
stops at the first failure. Earlier members can already be quarantined.
After interruption, stop writers, reconnect at the same mount point and
list `restore` before starting another job. If the private journal was lost,
use the [manual recovery procedure](macos-validation.md#recovery-runbook).
The on-drive manifest cannot authorize moves. Paired LRFs remain in place.
Other companions and locks block this workflow.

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
Review the survivor and the [permanent purge safeguards](../README.md#permanently-remove-selected-quarantine-files)
before the last command.

```sh
pyvidsort purge --volume Trial "$run" --preview
pyvidsort purge --volume Trial "$run" --apply
```

The permanent command requires fresh interactive confirmation. Purging
a trimmed original requires individual loss acknowledgment. A completed
purge has no Undo. Check the measured free-space change on the drive.
