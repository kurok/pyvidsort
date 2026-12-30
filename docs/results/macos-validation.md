# macOS drive validation and recovery

If you need to recover files now, go to the [recovery runbook](#recovery-runbook).

## Summary

| Question | Answer |
| --- | --- |
| What was measured | Whether scan, quarantine, restore and permanent removal keep files intact after interruptions, low space, a changed mount and a pulled USB cable, and what each step costs. |
| On what | Generated clips on Apple silicon with macOS 27.2.1 and 27.3.1, using a local APFS folder, disposable 256 MiB APFS and exFAT images, a 32 GB FAT32 USB drive and an APFS image stored on that drive. |
| What it means | On APFS every tested recovery returned the original bytes, and a purge freed about the size of the removed files. On the tested exFAT and FAT32 drivers cleanup is blocked before anything is written. A cable pulled during a read-only scan lost no catalog record. |
| What it does not show | Power loss during a write, faults in the drive itself, other drivers or real footage. |

Cleanup is experimental. Keep a separate backup before you move or remove
anything.

## On this page

- Get help: [recovery runbook](#recovery-runbook) and
  [a missing private catalog](#when-the-private-catalog-is-missing)
- [USB recovery checks still open](#usb-recovery-checks-still-open) and
  [what passed on a USB-backed APFS image](#usb-backed-apfs-recovery-after-ejection)
- USB drive: [nearly full drive](#nearly-full-physical-usb-volume),
  [reconnect during recovery](#recovery-across-a-physical-usb-reconnect),
  [unplugged during a scan](#physical-usb-disconnect-during-inventory) and
  [recovery on an image](#usb-backed-recovery)
- Interruptions: [inventory](#interrupted-inventory),
  [late collision](#late-recovery-collision),
  [low space](#low-space-after-the-journal-commit) and
  [late hold](#late-hold-after-purge-staging)
- Costs: [scan and storage](#scan-and-storage-results),
  [profiles](#read-only-profile-comparison) and
  [paired previews](#paired-lrf-recovery)
- Later versions: [catalog upgrade](#catalog-upgrade-and-recovery),
  [read-only images](#read-only-keeper-images),
  [journal reader](#journal-reader-recheck),
  [saved marks](#saved-marks-across-queues) and
  [two previews](#two-previews-for-the-last-live-copy)
- [Repeat the checks](#repeat-the-native-checks)

## Scope and safety

The [#19 validation checklist](https://github.com/kurok/pyvidsort/issues/19)
passed for the scenarios documented here. **Cleanup remains experimental.**
The tested macOS exFAT and FAT32 drivers rejected exclusive rename. Use
these volumes for inventory, comparison and review. APFS tests used
disposable copies. Power loss during an active write remains untested.
Keep a separate backup.

## USB recovery checks still open

[Issue #162](https://github.com/kurok/pyvidsort/issues/162) covers changes made after the
physical tests below. The [scan comparison](#one-denied-read-and-a-disconnected-drive) passed on a
physical USB drive. The [APFS image trial](#usb-backed-apfs-recovery-after-ejection)
covered all four recovery paths. They still need a direct test on a physical
USB filesystem that supports exclusive moves. A separate [Finder
trial](#finder-trash-and-put-back-on-a-local-image) verified the desktop
steps on a local image. The FAT32 driver refused moves before cleanup.

On 30 December 2026 the [read-only USB check](../development/testing.md#check-a-usb-drive-before-recovery-trials)
refused the physical FAT32 drive on macOS 27.3.1 because its driver
lacked verified exclusive rename support. It also rejected a local APFS
image as a substitute for a physical USB mount. Neither check created a
trial folder or started a cleanup.

On 28 December 2026 the [device number check](../development/testing.md#check-a-changed-device-number)
passed on macOS 27.2.1 with two disposable 256 MiB APFS images and four generated files.
The first image returned at the same path with a different device number. A plain scan,
a scan with `--confirm-root` and a plain restore stopped. Restore with `--at-root` returned
the original bytes. The next scan succeeded. A plan through the parent stopped at the
nested volume and a plan outside that volume worked. This run did not use a USB cable.

Use only generated duplicates and a spare drive that supports
[exclusive moves](../guide/cleanup.md#supported-drives). Keep the work directory on the Mac.
Start each case with fresh copies. Record the macOS version, filesystem, whether the device
number changed, and the outcome for each step. Keep identifiers and paths private.

| Physical check still needed | What to verify |
| --- | --- |
| New device number | Quarantine one duplicate, eject normally, disconnect it, connect a second device first, then reconnect the test drive. Compare device numbers. If unchanged, record that this case was not exercised. Otherwise [restore with `--at-root`](../guide/cleanup.md#restore-after-the-device-number-changed) and compare all bytes. |
| Nested volume | Protect a clip in a separately cataloged subfolder. After reconnect, verify that cleanup through the parent refuses the clip and leaves it intact. |
| Interrupted purge | With an independent verified survivor, stop the test process immediately after removal and before the journal records completion. Reconnect at the original identity. [Preview closure](../guide/cleanup.md#close-a-purge-whose-file-is-missing), check the survivor, confirm closure and verify zero savings credit. |
| Finder Trash | In a separate interrupted purge, put the still-existing staged file in Finder Trash. Keep the Trash intact. The closure preview must refuse. Recover the file before ending the trial. |

Follow the [return and nested volume procedure](../development/testing.md#check-a-returned-drive-and-scan-errors)
for the first two cases. A refusal because the filesystem lacks exclusive moves
does not demonstrate nested protection.

The [interrupted purge helper](../development/testing.md#prepare-an-interrupted-purge-on-usb)
prepares the third and fourth cases without timing a process kill. On 30 December
2026 the two stop points were checked in local temporary folders with generated
files. The moved-file test simulated a positive macOS file-ID lookup outside the
scanned folder. Those local tests used neither a cable nor Finder.

Do not disconnect during a write. Stopping a process is different from losing power.
Power failure during a write and macOS privacy restrictions remain untested.

### One denied read and a disconnected drive

On 30 December 2026 at [`31f4917`](https://github.com/kurok/pyvidsort/commit/31f4917c527315c7c637d840bc1df50b140d49f6),
a Mac running macOS 27.3.1 scanned two generated copies of 108,590 bytes each
in separate folders on a physical 32 GB FAT32 USB drive. Each trial used a
private catalog on the Mac and a recursive light scan.

| Scan | Complete | Files seen | Errors | Elapsed seconds | CPU seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| One denied read | Yes | 2 | 1 | 0.2193 | 0.0682 |
| Read-only baseline with both copies readable | Yes | 2 | 0 | 0.2204 | 0.0943 |
| Physical removal during inventory | No | 1 | 2 | 30.4545 | 0.1062 |
| Forced light scan after reconnect | Yes | 2 | 0 | 0.1683 | 0.0959 |

**Denied read.** The test account could still read the generated file after
`chmod 000` on FAT32. We restored its mode and restricted the scanner process
with a temporary macOS sandbox rule denying `file-read-data` for that one
literal path. A separate read under the same rule returned `EPERM` while
the file's metadata and the other copy remained readable. The scanner
reported a permission error, protected the failed clip and probed the
other copy. It exited with status 1 even though inventory completed. This
tested an OS-enforced read denial. Finder permissions and macOS privacy
prompts remain untested.

**Physical removal.** We verified that the drive's only partition was
mounted read-only. After the baseline, a local wrapper paused the real
`os.fwalk` iterator after the first subfolder, before visiting the second.
The operator unplugged the drive. Traversal resumed only when both the
mount and physical disk had disappeared. Elapsed time includes 30.25
seconds waiting for removal. Both clip IDs were still searchable offline.

**Return.** We verified the volume identity, private marker and both files
against the local original. A busy media worker delayed the first rescan
attempt. The retry read both clips and retained both IDs. The drive was
writable again. We removed the generated trial folder and its sidecars.
No quarantine, restore or purge ran on this volume.

### USB-backed APFS recovery after ejection

On 30 December 2026 at [`0584f96`](https://github.com/kurok/pyvidsort/commit/0584f96bb0d1e8584f99e7c57b0b2d05f59ad12e),
macOS 27.3.1 stored a disposable 256 MiB APFS image in a new folder on the
32 GB FAT32 USB drive. The image supported exclusive moves. All recordings
were generated. The catalogs, journals and independent backup stayed on
the Mac. A local script supplied confirmation phrases for the generated
copies and used the [purge helper's](../../tools/prepare_usb_purge.py)
two stop points. A busy media worker interrupted setup once. The retry
used fresh copies for that case.

**Physical reconnect.** We detached the image, verified a byte-for-byte
backup and ejected the drive normally. After the operator unplugged and
reconnected it, we checked the volume identity, private marker and SHA-256
of the entire detached image against the backup. The APFS image mounted
with the same device number. That allowed both interrupted operations to
be checked against their original journals.

| Stop point | Observed result |
| --- | --- |
| After file removal, before the final journal update | The filesystem reported the original file ID absent. The closure check verified the exact survivor. Separate confirmation recorded `missing` and credited zero bytes. |
| Before removal, with the staged file still present | The macOS `FileManager.trashItem` API moved that file to the image's Trash. The closure check refused because the file still existed. We verified its ID and contents, returned it to its empty staging path with an exclusive move, then restored it. Both copies matched the original. |

**Changed device number.** In a separate step, we detached the image,
mounted a second local image first and reattached the USB-backed image
at the same path. This changed the APFS device number. A scan with
`--confirm-root` refused the pending quarantine. A plain restore preview
refused the new device number. [Restore with `--at-root`](../guide/cleanup.md#restore-after-the-device-number-changed)
reported the change and returned the original bytes. After the confirmed
parent rescan, a plan for a rejected copy in a separately protected
subfolder named the nested volume and refused to proceed. It wrote no plan.

We compared the seven expected remaining recordings with their generated
originals, detached the image and removed the trial folder. The host drive
remained writable. The cable cycle involved a closed image. The device
number changed only in the later remount. Direct recovery on a USB
filesystem, Finder's **Put Back** action and power loss during a write
were outside this trial.

### Finder Trash and Put Back on a local image

On 30 December 2026 at [`99c03b2`](https://github.com/kurok/pyvidsort/commit/99c03b2e7fad3f50d0ffffc3c3d01857c940ced2),
we tested Finder on macOS 27.3.1 with a disposable local APFS image and
two generated copies. The helper stopped just before removing the staged
copy. The script supplied confirmation phrases for the generated trial.
The operator used Finder for **Move to Trash** and **Put Back**.

The staged file was hidden. On the first attempt the recovery manifest
went to Trash while the video remained in place. We matched the manifest
to the journal, returned it to its empty location with an exclusive move
and verified it again. The [trial instructions](../development/testing.md#prepare-an-interrupted-purge-on-usb)
now call out the exact hidden filename and the manifest to leave in place.

With the staged video in Trash, its file ID and bytes matched the generated
copy. The missing-file check refused closure because the file still existed
elsewhere on the drive. We never applied closure. After **Put Back**, the
same file ID and bytes were present at the original staging path. Restore
completed and both recordings matched the generated source byte for byte.
We detached and removed the test image without emptying Trash.

This verifies Finder interaction on a local image. The direct USB case in
[#162](https://github.com/kurok/pyvidsort/issues/162) remains open.

## Nearly full physical USB volume

On macOS 27.2.1 arm64 at
[`d451497`](https://github.com/kurok/pyvidsort/commit/d4514979e370fc874c0ef78d8c26f58a06976527),
the test used a fresh folder on a 31,610,642,432-byte FAT32 USB volume.
All clips were generated. The catalog and journal stayed on internal
storage. The test reserved blocks in 24 exclusive temporary files,
checking actual available space after each allocation and retaining
at least 640 MiB. Reservations affect the whole volume. Use a disposable
drive for this test.

Free space fell from 25,835,077,632 to **674,103,296 bytes** (97.9% used).
Reserving 25,160,581,120 bytes took 28.317 seconds and 0.0244 CPU
seconds. These are preallocated blocks, so the time does not measure
video write throughput. Releasing the files returned free space to
exactly the starting value.

| FAT32 operation | Elapsed seconds | CPU seconds |
| --- | ---: | ---: |
| First light scan | 0.1169 | 0.1131 |
| Repeat light scan | 0.1127 | 0.1089 |
| Exact comparison | 0.0017 | 0.0017 |
| Cleanup preview | 0.00131 | 0.00101 |

Both scans probed three clips. The catalog occupied 24,576 bytes.
The comparison read 18,459,130 bytes, excluded the protected copy
and found one verified duplicate of 9,164,029 bytes. The
[exclusive rename check](../decisions/0011-volume-capabilities.md)
blocked the move. No journal entry or quarantine directory appeared.
The source files still matched their hashes. Cleanup freed **zero
bytes** on FAT32.

### Low space inside the USB-backed APFS image

After releasing the FAT32 reservations, the test created a separate
256 MiB APFS image in the same folder. With 11,030,528 bytes free,
preview blocked a trim and the earlier approval could not run. An
injected out-of-space error during rendering left no partial output.
In another pass the image had 11,812,864 bytes free just after the
journal commit. The move stopped and no edit was published. The
original stayed in place. This pass took 6.84227 seconds and 1.54062
CPU seconds including the fill. A fresh session verified the original
and reconciled the journal in 0.00954 seconds and 0.00945 CPU seconds.

## Recovery across a physical USB reconnect

This run combined a **software interruption after a rename** with a
**physical unplug during read-only inventory**. The test never pulled
power from a writable filesystem. The recovery files lived on the
USB-backed APFS image described above. The journal and an independent
backup stayed on the Mac.

1. Verify a generated duplicate by full comparison, exclude the
   protected copy and approve one quarantine move. Inject an interruption
   after the exclusive rename. Verify the stored bytes, the independent
   keeper and the protected recording. One entry remained `prepared`.
2. Detach the image cleanly, back it up and compare its SHA-256 digest.
   Run the [read-only physical disconnect test](#physical-usb-disconnect-during-inventory).
3. After reconnection verify the physical volume, test marker and full
   image digest before attaching it again. The image UUID, device and
   mount identity matched. Start a fresh restore session using the
   original private journal. Preview the prepared operation and approve
   restoration once.

The restored recording, keeper, protected recording and hold marker
matched their original bytes. The entry changed to `restored` with no
pending operations. No protected files were lost and the test observed
no unapproved writes to the fixtures. The backup remained independent of
the recovery session.

A **separate** master and LRF test interrupted the pair after the master
move. Recovery refused both an absent drive and a stale mount path.
After a verified remount at a new path, both files were restored byte
for byte. A new plan quarantined the pair. The test approved each purge
separately and verified both keeper files and the protected inputs.

| APFS image operation | Elapsed seconds | CPU seconds | Free space change, bytes |
| --- | ---: | ---: | ---: |
| Fresh restore after USB reconnect | 0.35690 | 0.24959 | −12,288 |
| Pair restore at a different mount | 0.01856 | 0.01813 | −16,384 |
| New pair quarantine | 0.05719 | 0.04753 | −8,192 |
| Master purge | 0.02728 | 0.02682 | +9,183,232 |
| LRF purge | 0.10601 | 0.02083 | +208,896 |

The pair yielded **9,383,936 bytes net inside the image** against
9,388,294 logical bytes projected. The outer FAT32 volume received
no cleanup credit. After verifying and removing the disposable files
and image, the test folder was absent and the writable mount restored.
The outer free-space reading was 25,881,034,752 bytes, 49,152 bytes
below the initial 25,881,083,904. The cause of that difference is
unknown. The test checked only its own files.

## Post-merge recovery check

At [`a388a23`](https://github.com/kurok/pyvidsort/commit/a388a23c847a6286feb2387ea16d27bb607452cb),
the local folder and two disposable disk images passed the native
rehearsal. On APFS the low-space edit stopped with 12,079,104 bytes free.
Recovery from interrupted apply used 0.00901 CPU seconds and recovery
from interrupted purge used 0.01302 CPU seconds.

The driver restored the master and LRF at a changed mount point and
verified their contents. A fresh quarantine and two separate purge
confirmations then yielded the following APFS measurements.

| Stage | Free space after stage, bytes | Change, bytes | CPU seconds |
| --- | ---: | ---: | ---: |
| Before quarantine | 199,503,872 | — | — |
| Quarantine pair | 199,491,584 | −12,288 | 0.04496 |
| Purge master | 208,674,816 | +9,183,232 | 0.02544 |
| Purge LRF | 208,883,712 | +208,896 | 0.01822 |

The logical estimate was 9,388,294 bytes. Net free space grew by
9,379,840 bytes from before quarantine through the final purge.
The exFAT driver blocked cleanup before a write and reclaimed zero.
Both read-only images preserved protected bytes and verified the
survivor. Disconnecting the keeper reduced credited savings to zero.
The disk images provide no physical USB traffic or power-loss evidence.

## Repeat the native checks

Follow the [installation guide](../guide/getting-started.md). Use a Mac with
Python 3.9+, FFmpeg and ffprobe with the fd protocol, H.264 and AAC, the
standard disk utilities and at least 1 GiB of temporary space. Run from the
checkout with the virtual environment active.

```sh
pyvidsort doctor
python -m unittest -q
python -m tools.benchmark_macos
```

The [driver](../../tools/benchmark_macos.py) accepts no paths. It generates
media in a private temporary directory, checks a local folder and creates
two 256 MiB disk images. It verifies image identity, filesystem, size and
mount location before low-space tests or unmount. It uses normal unmounts
and attaches both images read-only for a second check. Keep images and
logs private. On failure inspect the uniquely named temporary directory
and check mount status before removing any test data.

The initial runs used macOS 27.2.1 on ARM64 with Python 3.14.10.
The tables under [Scan and storage results](#scan-and-storage-results)
report the second run. Later trials cover
[catalog upgrades](#catalog-upgrade-and-recovery) and
[paired LRF recovery at a new mount point](#paired-lrf-recovery). Generated clips were 16 seconds of 720p
H.264/AAC. Only the test driver creates synthetic review decisions.
Scanning, comparison, validation, moves, confirmation checks and purge
use the application services. The browser workflow is tested separately.

## Changed device number

`benchmark_macos` keeps the virtual device, so its device number stays the
same. A separate command attaches two images in another order, so that the
first one returns with a new number:

```sh
python -m tools.check_device_number
```

The [testing guide](../development/testing.md#check-a-changed-device-number)
describes its five steps and the exit statuses.

On 24 December 2026, on macOS 27.2.1 and Apple silicon, eight complete
runs passed in 6 to 10 seconds each. The device number changed in every
one, and the restored clip had its original bytes. When a test left out
the second image, the first one returned with its old number, and the
command reported status 3.

Other runs were stopped, with Ctrl-C at 43 moments and with a termination
signal at 49 moments, spread over the whole run. No image and no folder was
left after any of them. When another program kept a file open on an image,
the command kept the folder and named the image and its device.

These are disk images. They are no evidence for a physical USB drive: they
show no cable pull, USB traffic, drive fault or power loss.

## Interrupted inventory

With the same prerequisites, run `python -m tools.benchmark_scan_disconnect`
from the checkout. The [driver](../../tools/benchmark_scan_disconnect.py)
takes no arguments. It creates two 256 MiB images. Only the local catalog
receives tags. Each image goes through two stages with separate catalogs.

**Changed recording.** During fixture setup the driver writes two copies
in different folders under the same filename, leaving the last byte off
the second copy. It inventories both, tags the shorter recording, then
appends the missing byte. The image remains writable for this stage.
The driver unmounts just before the first probe and remounts before the
error reaches the scanner. The partial report sees the new length. Offline
search returns the previous ID, length and tag. A full rescan probes both
recordings, publishes the changed version and leaves it untagged.

| Image | Interrupted CPU s | Rescan CPU s | Catalog bytes | Tags inherited |
| --- | ---: | ---: | ---: | ---: |
| APFS | 0.2148 | 0.0815 | 24,576 | 0 |
| exFAT | 0.2029 | 0.0841 | 24,576 | 0 |

CPU includes the completed helper processes, including unmount and
remount during the interrupted scan. Both files kept the same contents
and modification times from the end of fixture setup through the rescan.

**Read-only scans.** The driver detaches and reattaches each image
read-only. Both files now contain the same generated video. The driver
interrupts the scan at three points on each filesystem.

1. Unmount during enumeration so the scanner opens the empty host mount
   point. Restore the volume before the final path check.
2. Stop the walker after the first recording folder, close its descriptors
   and unmount and remount the image. The second folder remains unvisited.
3. Finish inventory, then unmount just before opening the first file for
   a light probe. Remount before the error reaches the scanner. Neither
   recording may be classified as damaged.

All six interrupted scans reported an error and stayed incomplete. Both recordings
were searchable offline, including the tagged clip in the second folder.
Exact comparison refused the incomplete inventory. Each full rescan
restored the same tagged ID online. A light scan after reconnect probed
both files successfully. Final byte comparison verified one
duplicate group per image. Source bytes and modification times matched
throughout. The duplicate represented 108,590 logical bytes per image.
The test reclaimed **0 bytes** and performed no cleanup.

| Read-only image | First scan wall / CPU ms | Repeat wall / CPU ms | CPU ms for rescans after cases 1 / 2 / 3 | Catalog bytes |
| --- | ---: | ---: | ---: | ---: |
| APFS | 1.7 / 1.5 | 1.7 / 1.5 | 1.7 / 1.7 / 1.2 | 24,576 |
| exFAT | 1.9 / 1.2 | 1.8 / 1.3 | 1.4 / 1.6 / 1.4 | 24,576 |

These single-run scanner measurements exclude setup, mounting, exact
comparison and independent content checks. Inventory measured zero video
bytes, probes and decoded frames. See the [larger timing comparison](test-history.md#interrupted-inventory).
The driver controls traversal and the first probe and uses normal unmounts.
See the [physical disconnect trial](#physical-usb-disconnect-during-inventory)
for a separate cable pull. Controller faults and power loss during writes
remain untested. The exFAT cleanup restriction still applies.

### Physical USB disconnect during inventory

For [#5](https://github.com/kurok/pyvidsort/issues/5), we tested a
physical 32 GB FAT32 USB drive on macOS 27.2.1 arm64. Two disposable
folders each held a generated recording with the same name. We tagged
one recording in a local catalog. The permissions check in the
[earlier trial](test-history.md#recording-holds-on-usb) used an injected
error. This run tested physical removal.

Before the pull we released the space reservations, detached the test
image and verified that the only USB partition was mounted read-only.
The recursive scan paused after processing the first subfolder with the
directory iterator still open. We physically unplugged the device.
The test confirmed both the disk and mount had disappeared before
resuming the iterator.

The scanner reported one file, two errors and an incomplete pass.
Online search returned no files. Both original records and the tag
remained searchable offline. Exact comparison refused to run. After
reconnecting, we checked the volume UUID, partition identity, private
marker and file hashes before rescanning. Both IDs and the tag survived.
Full byte comparison verified one duplicate of 9,164,029 bytes.

| Inventory phase | Elapsed seconds | CPU seconds |
| --- | ---: | ---: |
| First scan | 0.0022 | 0.0010 |
| Repeat scan | 0.0017 | 0.0010 |
| Interrupted scan including the wait | 465.1138 | 0.1811 |
| Rescan after reconnect | 0.0020 | 0.0013 |

The interruption included **465.007 seconds waiting for removal**.
Every inventory pass read zero video bytes and ran zero probes. The
catalog occupied 24,576 bytes both offline and after the rescan.
Identity and hash checks ran outside the scan timer. This trial
exercised an open traversal with no write in flight.

### Interrupted root changes

The read-only stage of `python -m tools.benchmark_scan_disconnect` also
remounts each image at a different path. It starts a confirmed light scan,
unmounts just before opening the first video and reconnects the image.
On `4859dbc` the APFS test lost the earlier tag in offline search.
In that earlier trial, both images retained the old ID, tag and mapping
during the interruption. An unconfirmed retry failed. Confirming again
published both files under new IDs with no inherited tags. Contents and
modification times were unchanged.

[ADR 0055](../decisions/0055-labels-and-versions.md) later changed how labels
follow a recording. The current check requires the old ID and tag to remain
searchable offline during the interruption. After a successful confirmed scan,
only the new ID of the same recording may carry the tag. A second copy with
identical bytes at another path must stay untagged. The separate replacement
check still requires a changed recording to start without the old tag.

On 28 December 2026 both disposable images passed the updated check on macOS
27.2.1. The old tag remained searchable offline. Confirmation moved it only to
the new ID of the tagged recording. Neither the bytes nor the modification time
of either recording changed. Each catalog occupied 36,864 bytes.

| Read-only image | Interrupted scan CPU seconds | Confirmed retry CPU seconds |
| --- | ---: | ---: |
| APFS | 0.1992 | 0.0937 |
| exFAT | 0.1724 | 0.0956 |

### Earlier physical remount trial

We repeated the interruption on a physical 32 GB FAT32 USB drive
mounted read-only. In a disposable catalog we first tagged one of
two generated copies. We then used the same volume name for a different
folder of eight generated recordings. The interrupted report listed
eight candidate files, while offline search still showed only the
two earlier entries and the original tag. A confirmed retry probed
all eight recordings. After restoring the writable mount, all 44
generated test files on the drive matched their original hashes.

| Source | Interrupted CPU seconds | Confirmed retry CPU seconds | Final catalog bytes |
| --- | ---: | ---: | ---: |
| APFS image | 0.2071 | 0.0862 | 24,576 |
| exFAT image | 0.1887 | 0.0823 | 24,576 |
| FAT32 USB | 0.2643 | 0.2128 | 32,768 |

The first column of timings includes the normal unmount and remount
helpers. No media was removed during these remap tests.

## Compatibility and safety checks

| Environment or format | Observed behavior |
| --- | --- |
| Local APFS folder | Exact verification, recovery, trim, purge and final video/audio decode passed |
| APFS disk image | Same workflow passed, including re-opening recovery after unmount and remount |
| exFAT disk image | Exact verification and read-only review passed. Exclusive renames unsupported. Cleanup and purge blocked |
| Read-only APFS and exFAT images | No cleanup approval issued. Original, protected clip and verified keeper remained byte-identical |
| MP4 with H.264/AAC | Source, retained derivative and restored bytes tested |
| Other recognized containers, camera structures, LRF and proprietary RAW | Inventory support varies. Camera structures and RAW are protected. Generated LRF pairs were tested separately below. No other format is certified for writes by this run |
| Physical USB, FAT32 | [Review only at 97.9% used](#nearly-full-physical-usb-volume). Cleanup stopped in preview |
| Physical removal during read-only traversal | [Retained both offline records and the tag](#physical-usb-disconnect-during-inventory) |
| Power failure during writes and other drivers | Untested. Use dedicated disposable hardware |

Before [ADR 0011](../decisions/0011-volume-capabilities.md), exFAT returned
error 45 on exclusive rename. A trial trim consumed 2,699,264 bytes and
1.36786 CPU seconds before it stopped. The master never moved. Undo
verified the files and reconciled the journal in 0.00529 CPU seconds.
An attempt to purge the archived edit stopped before unlink, used 0.00506
CPU seconds and freed **0 bytes**. Both files were verified present. With
the new guard, preflight took 0.00088 seconds elapsed and 0.00058 CPU
seconds. It created no quarantine or operation entry. A fresh purge preview
also rejected the earlier interrupted entry.

The test filled each image with bounded temporary data. At 12,226,560 bytes
free on exFAT the capability check still blocked cleanup. At 12,079,104 bytes
free on APFS the 64 MiB reserve blocked both planning and an earlier
approved trim. A separate simulated ENOSPC during rendering removed the
partial output, preserved the original and created no journal entry.

The offline simulation unmounted only the generated filesystem. A missing
volume and a different directory at the old path were refused. On APFS,
we injected an interruption immediately after each tested exclusive move,
closed the descriptors, unmounted, checked the offline state, remounted
and started a fresh recovery session. Original bytes matched after recovery
from both the source move and purge staging. Reusing an offline approval
failed. This tests restart logic, with no claim of crash-consistent hardware
writes during a cable pull.

## Scan and storage results

| Location | Cold wall / CPU s | Warm wall / CPU s | Exact wall / CPU s |
| --- | ---: | ---: | ---: |
| Local folder | 0.10876 / 0.10531 | 0.03991 / 0.03841 | 0.00392 / 0.00392 |
| exFAT image | 0.11028 / 0.10656 | 0.04038 / 0.03893 | 0.00395 / 0.00364 |
| APFS image | 0.10751 / 0.10545 | 0.03842 / 0.03725 | 0.00356 / 0.00356 |

Each set contained an original, an identical copy, a same-size file with
one changed middle byte and a locked copy. Each run found exactly the
expected pair and zero wrong matches. The lock excluded one file.
Inspection left input names, modification times and bytes unchanged.
Three cold probes charged 27,492,087 bytes. All three were reused on the
warm run in this earlier build. See
[Catalog upgrade and recovery](#catalog-upgrade-and-recovery) for the new
exFAT behavior. The exact comparison read 39,496,186 bytes through the application.
Physical USB reads were unavailable. Each catalog grew from absent to
24,576 bytes and stayed there on repeat. The preview cache used zero
bytes under its default 128 MiB cap.

| APFS image operation | Wall s | CPU s | % of one core | Free bytes gained |
| --- | ---: | ---: | ---: | ---: |
| Recover interrupted Apply after remount | 0.00852 | 0.00501 | 58.75 | −8,192 |
| Recover interrupted purge after remount | 0.01321 | 0.00940 | 71.19 | −12,288 |
| Quarantine duplicate | 0.00500 | 0.00490 | 97.92 | −4,096 |
| Verify duplicate | 0.00667 | 0.00667 | 100.04 | 0 |
| Purge duplicate | 0.01102 | 0.01089 | 98.81 | +9,183,232 |
| Render and quarantine | 1.04864 | 1.37959 | 131.56 | −2,686,976 |
| Verify edit | 0.00452 | 0.00452 | 100.03 | 0 |
| Purge original | 0.00894 | 0.00883 | 98.79 | +9,191,424 |

The duplicate contained 9,164,029 logical bytes. From before quarantine
to after purge the APFS image gained **9,179,136 bytes**. Removing seconds
2–12 predicted 5,727,518 bytes of savings. The retained six-second MP4 used
2,670,022 logical bytes and decoded with audio. Available space went from
220,987,392 to 227,491,840 bytes across the trim, a **6,504,448-byte net
gain**. The first run gained 5,627,904 bytes. The ordinary folder gained
9,166,848 bytes during duplicate purge and 6,696,960 net across the second
trim. Its restore and duplicate purge used 0.00394 and 0.01111 CPU seconds.

Available space includes filesystem metadata and delayed allocation.
The largest sampled free-space drop during rendering was 2,686,976 bytes
on the APFS image and 2,744,320 bytes locally. Sampling every 10 ms can
miss short peaks. CPU includes completed children and can exceed one core.
Fixture creation, drive mounting and final decode are outside these stages.
Image free space does not predict changes to host storage or USB throughput.

## Read-only profile comparison

The [native driver](../../tools/benchmark_macos.py) now also compares
the three profiles after each generated image is remounted read-only.
The four disposable recordings include one locked clip. Each profile
used its own fresh catalog outside the image. The table gives CPU
seconds including children on the same Mac as the earlier trials.

| Profile | exFAT first / repeat | APFS first / repeat | Repeat probes on exFAT / APFS |
| --- | ---: | ---: | ---: |
| Inventory | 0.0008 / 0.0009 | 0.0007 / 0.0009 | 0 / 0 |
| Light | 0.1150 / 0.1140 | 0.1123 / 0.0405 | 3 / 0 |
| Deep | 0.1143 / 0.1143 | 0.1149 / 0.0400 | 3 / 0 |

The two probing profiles examined three files each on the first pass.
Coarse timestamps triggered fresh checks on exFAT. APFS reused all
three probes. Each catalog stayed at 24,576 bytes. There were no
sampled frames, preview cache bytes or changes to source stamps.
The [disk counter](test-history.md#whole-disk-read-measurements) correctly
refused both images. Their host storage cannot measure USB activity.

In the same disposable rehearsal the APFS reserve rejected a trim at
12,079,104 free bytes. Injected ENOSPC left the original in place.
Recovery after interrupted apply and purge used 0.00808 and 0.01196
CPU seconds. Duplicate purge gained 9,183,232 bytes during removal
and the trim gained 6,541,312 bytes net. After remount, the master and
LRF pair gained **9,379,840 bytes net** against 9,388,294 projected.
Both read-only keeper checks withheld every byte of credit while
disconnected. exFAT rejected moves before staging and reclaimed zero.
This earlier rehearsal did not include a physical disconnect or power loss.

## Frozen CLI workflow on macOS

Two additional trials used the same driver and fresh disposable copies
after [ADR 0016](../decisions/0016-frozen-plans.md). Run
`python -m tools.benchmark_macos` to repeat. The harness supplies simulated
terminal responses only for the generated pair. The first pass scans,
compares, rejects one copy, freezes the plan and checks the saved document.
It then confirms and runs the approved job, verifies offline refusal on
the APFS image and restores the original byte for byte after remount.
The second pass rescans, reviews and freezes a new revision, quarantines
again and separately confirms purge. The survivor stayed byte-identical.
No incorrect exact matches or protected changes were observed.

| Location and stage | First wall / CPU s | Second wall / CPU s | Free bytes gained in second trial |
| --- | ---: | ---: | ---: |
| exFAT scan through plan refusal | 0.10177 / 0.09790 | 0.10347 / 0.09866 | 0 |
| APFS image, first scan through plan verification | 0.11591 / 0.11277 | 0.11629 / 0.11302 | 0 |
| APFS image, restore after remount | 0.01640 / 0.01501 | 0.02042 / 0.01485 | −16,384 |
| APFS image, second quarantine | 0.02889 / 0.02852 | 0.02903 / 0.02861 | −4,096 |
| APFS image, separate duplicate purge | 0.01828 / 0.01820 | 0.01858 / 0.01849 | 9,183,232 |
| Local APFS folder, duplicate purge | 0.01827 / 0.01817 | 0.01849 / 0.01839 | 9,166,848 |

Both APFS image trials estimated 9,164,029 bytes and gained 9,179,136
net from the second quarantine through purge. Restore overhead and free
space changes across remount are outside that interval. The second
purge averaged 99.54% of one CPU core for under 19 ms. The local work
directory was outside the images. The exFAT capability check alone used
0.00066 CPU seconds in the second trial. It prevented staging or moves.

In the second trial the injected apply and purge interruptions recovered
in 0.00851 and 0.01304 CPU seconds respectively. The separate 2–12 s trim
saved 6,766,592 bytes net. Rendering and quarantine cost 1.38348 CPU
seconds over 1.04516 seconds, or 132.37% of one core. Peak observed
additional usage was 2,686,976 bytes. The edit purge cost 0.00877 CPU
seconds. These samples illustrate filesystem variability.

Follow the [terminal walkthrough](../guide/cleanup.md) for interactive recovery
and a separately approved job. The browser procedure follows below.

## Walkthrough with disposable copies

Set `trial` to a disposable recording folder. Keep the private work
directory outside it. Use the same volume name, folder and work directory
throughout. Install the [optional analysis dependencies](../guide/getting-started.md)
for ranking. Inspect the exact report and play each proposed range and
its reference. Save Keep, Trim or Delete only after reviewing the sound.
Stop each web session before starting the next one.

```sh
pyvidsort scan "$trial" -r --volume Trial --profile light
pyvidsort duplicates --volume Trial --exact
pyvidsort web --volume Trial
pyvidsort plan --volume Trial
pyvidsort web --volume Trial --allow-cleanup
pyvidsort web --volume Trial --restore-only
```

Confirm one supported recording, inspect the output and Undo. Compare
the restored bytes to the backup. Rescan and repeat the review and plan
before applying again. Exact reports alone create no destructive decisions.
List the journal and replace the example IDs with distinct reviewed entries.
The batch preview is harmless. The final command asks for new approval
and permanently ends recovery for successfully removed files.

```sh
pyvidsort purge --volume Trial
pyvidsort purge RUN_ID_ONE RUN_ID_TWO --volume Trial --preview
pyvidsort purge RUN_ID_ONE RUN_ID_TWO --volume Trial --apply
```

## Late recovery collision

For [#19](https://github.com/kurok/pyvidsort/issues/19), the image
driver now creates an unrelated file at the original path after the
restore preview for an interrupted purge. On APFS the request failed
before the staged original moved. The new file, exact keeper and staged
original retained their bytes and the journal stayed in `purging`.
After clearing only the generated conflict, replay of the old ticket
failed. The fresh restore took 0.01220 seconds elapsed and 0.01202 CPU
seconds. The driver verified the restored bytes. The tested exFAT
driver blocked cleanup before staging. The separate
[reconnect trial](#recovery-across-a-physical-usb-reconnect) used a
cleanly detached APFS image.

## Low space after the journal commit

For [#19](https://github.com/kurok/pyvidsort/issues/19), the
[native driver](../../tools/benchmark_macos.py) now tests space loss
after a real trim has been encoded and the local journal has recorded
`prepared`. It fills only its own verified 256 MiB disk image. An
earlier low-space check and simulated encoder failure run separately.

On APFS the image had 11,722,752 bytes free after the late fill. Apply
stopped before moving the original. Its file stamp and bytes matched
the starting values and no edit was published. After the driver removed
its ballast, a new restore-only session checked the original in place.
The staged edit remained in the recovery folder. This operation
reclaimed zero bytes.

| Generated APFS operation | Wall seconds | CPU seconds | Free space change in bytes |
| --- | ---: | ---: | ---: |
| Reconcile the unmoved original | 0.00900 | 0.00884 | 0 |
| Recover after the source move | 0.01400 | 0.00851 | −16,384 |
| Recover after purge staging | 0.01118 | 0.01109 | 0 |
| Restore the master and LRF after a mount change | 0.01551 | 0.01537 | −16,384 |
| Quarantine the pair again | 0.04105 | 0.04054 | −8,192 |
| Purge master | 0.02297 | 0.02287 | +9,183,232 |
| Purge LRF | 0.01999 | 0.01576 | +208,896 |

The late-stop attempt took 1.33353 seconds elapsed and 1.48813 CPU
seconds including encoding and writing ballast. Its timing includes
the fault injection. In the separate paired test, free space increased
by 9,383,936 bytes from before quarantine through the two purges,
against 9,388,294 logical bytes. These are filesystem readings on a
disk image. The tested exFAT driver refused exclusive moves. Both
read-only mounts preserved protected recordings and verified survivors.
The measurements above used internal storage.

## USB-backed recovery

On a 32 GB USB drive the native FAT32 preview refused cleanup because
the driver lacked verified exclusive rename. The scan and exact check
completed. No journal operation or quarantine folder was created and
native cleanup freed zero bytes.

We repeated the APFS rehearsal in a temporary 256 MiB image stored on
that drive. Only the image received ballast. With 11,030,528 bytes
free the early check refused the edit. In a separate attempt free
space fell to 11,853,824 bytes after the journal commit. Apply left
the original in place and published no edit. That attempt took 8.31105
seconds elapsed and 1.54233 CPU seconds including the fill. Recovery
verified the original in 0.00874 CPU seconds.

| Generated APFS pair | Wall seconds | CPU seconds | Free space change in bytes |
| --- | ---: | ---: | ---: |
| Restore after remount at a different path | 0.01601 | 0.01584 | −16,384 |
| Quarantine again | 0.04971 | 0.04216 | −8,192 |
| Purge master | 0.02234 | 0.02222 | +9,183,232 |
| Purge LRF separately | 0.12815 | 0.01546 | +212,992 |

From before quarantine through both confirmations the image gained
9,388,032 bytes against 9,388,294 projected. Protected bytes and the
survivor verified. The image was detached and removed. The outer
drive had the same free space before and after the rehearsal.
The [later physical trial](#nearly-full-physical-usb-volume)
also measured native FAT32 behavior under space pressure.

## Late hold after purge staging

On macOS 27.2.1 the native driver added a `.keep` file to a generated
quarantine after the hold check and before final removal. The CLI had
already staged the approved 9,164,029-byte original. Both attempts
stopped before unlink. A new recovery session verified the original
byte for byte and left the marker intact. Neither attempt credited any
logical bytes. A separate, newly approved purge then succeeded.

| Test location | Stop wall / CPU seconds | Undo wall / CPU seconds |
| --- | ---: | ---: |
| Local APFS folder | 0.01933 / 0.01923 | 0.01598 / 0.01584 |
| Disposable APFS image | 0.02094 / 0.02086 | 0.01748 / 0.01735 |

The exFAT image still refused staging in preview. These are intentional
software interruptions on local storage. See the [fault matrix](test-history.md#changes-during-final-purge-checks)
and the separate [USB-backed run](#usb-backed-recovery).

## Recovery runbook

1. Stop all writers. Reconnect the same volume at its original location.
   Preserve the catalog, review and cleanup databases and quarantine tree.
   If the same volume remounted elsewhere or has a new device number, use
   [restore --at-root](../guide/cleanup.md#resolve-a-mount-change-or-name-conflict).
   Never use `--confirm-root` to bypass a recovery identity mismatch.
2. Open `pyvidsort web --volume Trial --restore-only`. Review the history
   and type `RESTORE` for one recoverable operation. A prepared entry whose
   original never moved can be reconciled after verification.
3. For an interrupted purge, restore the verified staged original if still
   present, or re-verify from a new purge session. Conflicting names
   require manual inspection. If the file is gone, inspect the drive and
   then [close the entry](../guide/cleanup.md#close-a-purge-whose-file-is-missing).
   A completed purge has no Undo.
4. If the volume lacks exclusive rename, keep all copies. Back up the
   complete tree separately and use the recovery manifest and SHA-256 to
   check any manual recovery into an empty destination. Never overwrite a
   collision. If the journal is lost the manifest is a manual reference only.
5. For low space, free room independently, reconnect and preview again.
   Rescan after verified restoration. Stop testing if a protected file
   changes, a keeper disappears or restored bytes differ. Record the
   failure against [#19](https://github.com/kurok/pyvidsort/issues/19).

### When the private catalog is missing

Keep a copy of the entire quarantine tree before inspecting files. If the
original work directory has a matching backup, restore it separately and
check its history against the media before any new operation. A fresh
scan cannot recreate operation IDs or approvals.

With no trusted journal, inspect each `recovery.json` as text. Treat its
paths as untrusted. In each operation directory look for the stored
original, a generated edit or a staged `.purge-…` file. For each candidate
check the byte length and SHA-256 against the third and fifth elements
of the corresponding `original` or `edited` array and compare against
independent backups where available. For example, on macOS use
`shasum -a 256 "$candidate"` on a manually selected regular file.
A master and its LRF have separate records. Inspect both live and
archived copies. Copy verified bytes into a new empty folder on a
separate drive and verify them again. Preserve conflicting or unidentified
files. A manifest on the same drive cannot authenticate its own contents
or authorize automated deletion.

## Shared batch execution recheck

After adding [browser batch review](../decisions/0021-browser-batches.md),
a third CLI trial used new generated copies and fresh disk images. Both
images blocked read-only writes. The expected exact pair, unchanged
protected recording and byte-identical survivor were verified. The
simulated offline and reused mount cases refused writes. No physical
drive was involved. The current Mac printed deprecation warnings for
`hdiutil` attach and detach. All images were detached before cleanup.

| Operation | Wall s | CPU s including children | Change in free bytes |
| --- | ---: | ---: | ---: |
| exFAT capability check alone | 0.00099 | 0.00063 | 0 |
| exFAT scan through plan refusal | 0.10178 | 0.09769 | 0 |
| APFS recovery after interrupted source move | 0.01201 | 0.00846 | −8,192 |
| APFS recovery after interrupted purge staging | 0.01339 | 0.01214 | −12,288 |
| APFS CLI restore after remount | 0.01572 | 0.01470 | −16,384 |
| APFS CLI second quarantine | 0.02997 | 0.02950 | −4,096 |
| APFS CLI duplicate purge | 0.01851 | 0.01838 | +9,183,232 |
| APFS render and quarantine | 1.04432 | 1.36563 | −2,686,976 |
| APFS purge original after trim | 0.00875 | 0.00866 | +9,453,568 |
| Ordinary APFS folder CLI duplicate purge | 0.01804 | 0.01792 | +9,166,848 |

The APFS image gained **9,179,136 bytes net** after quarantine and
duplicate purge against 9,164,029 estimated. Purge averaged 99.31% of
one core for 18.51 ms. The separate trim gained **6,766,592 bytes net**
against 5,727,518 estimated. Rendering averaged 130.77% of one core.
The observed peak staging cost was 2,686,976 bytes. At 12,079,104 bytes
free the APFS reserve still blocked cleanup. exFAT refused before staging
even with normal free space. The compatibility and recovery guidance
above remains in force.

## Catalog upgrade and recovery

The fourth CLI rehearsal used new disposable images, the same generated
source and [schema 3](../decisions/0024-catalog-refresh.md). In a local APFS
folder and on the APFS image, the harness recreated the previous root
table in the private test catalog after quarantining a copy. Upgrading
from schema 2 preserved every clip row. Restore returned the exact source
bytes, including after an unmount and remount on the image. A new plan
and separate purge confirmation were required for the second pass.

| Catalog upgrade trial | Wall s | CPU s | Change in free bytes |
| --- | ---: | ---: | ---: |
| exFAT exclusive rename check | 0.00097 | 0.00069 | 0 |
| exFAT CLI scan through plan refusal | 0.10984 | 0.10553 | 0 |
| APFS recovery after source move | 0.00924 | 0.00795 | −8,192 |
| APFS recovery after purge staging | 0.01505 | 0.01156 | −12,288 |
| APFS CLI restore after upgrade and remount | 0.01597 | 0.01487 | −16,384 |
| APFS CLI second quarantine | 0.03230 | 0.03192 | −4,096 |
| APFS CLI duplicate purge | 0.01962 | 0.01956 | +9,183,232 |
| APFS render and quarantine, removing 2–12 s | 1.13717 | 1.44970 | −3,452,928 |
| APFS purge of trimmed master | 0.00935 | 0.00928 | +9,191,424 |

Net available space increased by **9,179,136 bytes** for the duplicate
against 9,164,029 projected. Purge averaged 99.69% of one core. The
separate trim gained **5,738,496 bytes** against 5,727,518 projected.
The render averaged 127.48% of one core including children. Peak observed
extra usage was 3,452,928 bytes. Free space includes filesystem overhead
and varies between runs. The ordinary folder's duplicate purge alone
added 9,166,848 bytes and cost 0.01941 CPU seconds.

The new clock check repeated all three probes on exFAT. The cold and
warm scans took 0.11535 and 0.11292 CPU seconds. APFS took 0.11610 and
0.04265 CPU seconds and reused all three. Both catalogs stayed at 24,576
bytes with zero cached preview bytes. Each exact check read 39,496,186
application bytes and found only the expected pair. Physical I/O was
unmeasured. Both read-only checks, the low-space cases and the changed
mount path refused writes. The protected clip and survivor were intact.
Both images were detached and removed. This earlier rehearsal did not
include a physical cable pull or power loss.

## Paired LRF recovery

Two additional runs of `python -m tools.benchmark_macos` exercised
[paired moves](../decisions/0025-paired-recovery.md). Both used an independent
9,164,029-byte H.264/AAC copy and a generated 224,265-byte, 320 px-wide
H.264 LRF beside each master. The second run included the final survivor
and event checks. The harness stopped after the master move and before
the LRF move. Both IDs were already in the local journal.

The test unmounted the APFS image, kept its virtual device attached,
then mounted it at a new path. Default restore refused the absent old
path. `restore --at-root` verified the device, root inode and both files,
restored the moved master and reconciled the still-live LRF. Both masters
and both LRFs matched the generated bytes. A fresh plan and two separate
purge approvals then exercised permanent removal on the duplicate pair.

| Second run, APFS image | Wall s | CPU s | One core | Change in free bytes |
| --- | ---: | ---: | ---: | ---: |
| Injected stop after master move | 0.02946 | 0.02903 | 98.51% | −12,288 |
| Restore at new mount | 0.01490 | 0.01475 | 99.00% | −12,288 |
| New paired quarantine | 0.03706 | 0.03635 | 98.07% | −12,288 |
| Purge duplicate master | 0.02108 | 0.02096 | 99.43% | +9,183,232 |
| Separately purge duplicate LRF | 0.01862 | 0.01417 | 76.11% | +208,896 |

From just before the fresh quarantine through both purges, the image
gained **9,379,840 bytes net** against 9,388,294 projected. The first
trial measured the same net change. Both keeper files were verified
after each removal. The LRF stayed recoverable after master purge.
The timed stages exclude the earlier scan, plan generation and remount.
CPU includes child processes. Free-space readings can vary with filesystem
allocation. Do not combine this trial with the independent trim results.

In the second run the exFAT capability check cost 0.00085 CPU seconds,
and the CLI scan through refusal took 0.10529 CPU seconds. Both gained
zero bytes. At 12,226,560 free bytes exFAT still refused moves. At
12,079,104 free bytes APFS blocked cleanup. Both read-only checks passed.
The protected clip and verified keeper were unchanged. The test detached
both images and removed the temporary tree. Physical removal, a changed
device number and a real power fault remain outside this rehearsal. The
[device number check](#changed-device-number) covers the second one with
disk images.

## Read-only keeper images

The [named keeper check](../guide/duplicates.md#prefer-a-keeper-on-another-volume)
uses the local generated folder as the target. The driver attaches each
image read-only, scans it as a second volume and compares all eligible
files. Each side has two identical videos, one changed middle and one
protected recording with a lock file. The same change was made on both
sides, so the two altered videos form a separate exact group.

| Read-only keeper | Report wall s | CPU s | One core | Logical bytes on target | Free bytes gained on image |
| --- | ---: | ---: | ---: | ---: | ---: |
| exFAT | 0.00833 | 0.00834 | 100.02% | 27,492,087 | 0 |
| APFS | 0.00832 | 0.00832 | 100.02% | 27,492,087 | 0 |

Times include command setup and comparison. The reader counted 115,648,488
bytes per pass, including repeated comparisons on both roots. No video
decode was needed. After full comparison and before the final volume
check, the harness unmounted the keeper. Both interrupted reports had
zero groups, zero potential bytes and an error. A new comparison refused
the missing volume. Remount restored the original reports. The bytes
and modification times of all ten entries matched on each trial.

The same run repeated the independent cleanup checks. On APFS, restoring
the interrupted master and LRF after the mount changed took 0.01493 CPU
seconds. New quarantine followed by separately approved master and LRF
purges gained **9,379,840 bytes net**, against 9,388,294 projected. The
two purge steps used 0.02136 and 0.01434 CPU seconds. The low-space
guard blocked the edit at 12,079,104 free bytes and an injected ENOSPC
removed the partial edit. The exFAT preflight used 0.00067 CPU seconds,
blocked cleanup even with ample space and gained zero bytes. It also
blocked at 12,226,560 free bytes. Both images were detached.

This exercises a normal filesystem unmount and interruption of the
application. No physical USB cable was pulled. Do not infer USB transfer
rates, power-loss survival or write support on exFAT from these results.

## Journal reader recheck

After sharing the read-only journal reader with inventory, a fresh
`python -m tools.benchmark_macos` run repeated the trials on disposable
256 MiB images. It verified the retained master and LRF and restored
both original files byte for byte after the interrupted move. Both
read-only keeper reports dropped to zero during unmount and returned
the original groups after reconnect. All ten file checks passed in each
case. Both images were detached and the temporary directory removed.

| Trial | Elapsed s | CPU s | One core | Free bytes gained |
| --- | ---: | ---: | ---: | ---: |
| exFAT preflight refusal | 0.00102 | 0.00068 | 66.07% | 0 |
| exFAT CLI scan through refusal | 0.10464 | 0.10048 | 96.03% | 0 |
| APFS pair restoration at new mount | 0.01488 | 0.01466 | 98.50% | −12,288 |
| APFS fresh paired quarantine | 0.03700 | 0.03618 | 97.76% | −12,288 |
| APFS confirmed master purge | 0.02046 | 0.02036 | 99.52% | +9,183,232 |
| APFS separately confirmed LRF purge | 0.01801 | 0.01406 | 78.09% | +208,896 |

The fresh quarantine and both purges gained **9,379,840 bytes net**,
against **9,388,294 logical bytes**. An independent trim and purge
gained **6,766,592 bytes net** against 5,727,518 projected. Rendering
and quarantine took 1.04088 seconds elapsed and 1.37535 CPU seconds,
peaking at 2,686,976 extra bytes on the image. The separate preview
and purge took 0.00457 and 0.00892 CPU seconds. The retained output
decoded with both video and audio. These trials reuse a generated
fixture. Do not add their results together.

At 12,226,560 free bytes the exFAT capability check still blocked
cleanup. At 12,079,104 free bytes APFS denied a new edit. The simulated
ENOSPC during encoding left the original intact and removed the partial
output. A [separate rescan test](test-history.md#scan-after-a-generated-trim)
checks restoration after a catalog refresh. That run did not test
physical USB removal, controller faults or power loss.

## Saved marks across queues

On the Apple M5 Max with macOS 27.2.1, a generated whole-file preview
covered 0–16 s. A second review saved Keep at 1–3.5 s before applying
the preview. The application refused the earlier ticket and the next
preview offered no move. Both inputs retained their bytes and file
identities. No quarantine folder or journal entry appeared.

| Generated trial | Refusal wall / CPU ms | Restore CPU ms | Duplicate purge CPU ms | Duplicate purge free-space gain | Trim and purge net gain |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local folder | 0.54 / 0.55 | 7.41 | 11.94 | 9,166,848 B | 5,308,416 B |
| APFS image | 0.53 / 0.53 | 7.25 | 11.98 | 9,170,944 B | 5,718,016 B |
| ARM64 Docker volume | 0.50 / 0.50 | 6.84 | 11.00 | 9,166,848 B | 6,057,984 B |

Each refusal changed available space by zero bytes. Timings cover the
rejected submission only. The other columns follow explicit removal of
the generated mark and a new preview. The trial interrupted the first
rename, compared every restored byte, then separately confirmed duplicate
and trim purges. Duplicate gain covers the removal alone. Trim net
includes the cost of the new edit. The final audio and video decoded.
Each row represents one run. Other filesystem activity can affect deltas.

The independent APFS master and LRF rehearsal restored at a changed mount
point and gained 9,379,840 bytes net after fresh quarantine and two
confirmations, against 9,388,294 logical bytes. APFS refused staging at
12,079,104 available bytes. The exFAT image still lacked verified
exclusive rename support. It refused the move at normal space and with
12,226,560 bytes available. Both read-only image checks preserved the
protected clip and survivor. This run covered software interruptions
only. See [reproduction steps](test-history.md#saved-marks-across-queues).

## Two previews for the last live copy

The [generated rehearsal](test-history.md#two-previews-for-the-last-live-copy)
issued independent approvals for both 16-second H.264/AAC copies.
The first quarantine succeeded. Applying the second preview and
requesting a fresh one both failed safely. The remaining file matched
the original in quarantine byte for byte. No second directory or journal
entry appeared. Available space changed by zero bytes during the refusal.

| Storage | Refusal wall / CPU ms | Separate duplicate purge CPU ms | Duplicate purge free-space gain | Separate trim and purge net gain |
| --- | ---: | ---: | ---: | ---: |
| macOS local folder | 4.05 / 4.05 | 11.18 | 9,162,752 B | 6,746,112 B |
| APFS image | 4.10 / 4.10 | 11.94 | 9,183,232 B | 5,775,360 B |
| ARM64 Docker volume | 4.14 / 4.15 | 11.27 | 9,166,848 B | 6,062,080 B |

Refusal time covers the second submission and includes checking the
live recording against the first journal digest. Each row is one run.
The copies were 9,164,029 bytes each on macOS and 9,164,045 in Docker.
The later operations used fresh confirmations after the test withdrew
the conflicting mark. The trim total includes its new edit. Filesystem
activity and allocation can change both readings.

The APFS pair trial restored at a changed mount point, then gained
9,379,840 bytes net after a fresh paired move and separate master and
LRF purges. The APFS image also blocked staging with 12,079,104 bytes
free. The tested exFAT driver still refused cleanup, including with
12,226,560 bytes available. Both read-only images preserved the protected
file and exact survivor. No physical USB or power-loss test ran.
