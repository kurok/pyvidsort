# 0001 · Keep inventory local and source access read-only

Status — Accepted

## Context

A nearly full USB drive may be removed during a scan. A second library,
persistent proxy collection or a database written to the camera card would
consume space and complicate recovery.

## Decision

Run a Python CLI with one sequential worker per catalog. Store a SQLite
database on the computer. Track root identity and file stat fingerprints
under relative paths. Keep incomplete scans distinguishable from an empty
drive. Use explicit profiles for expensive probes and check limits between
operations. Separate source analysis from the original copy command.

Recognize recording holds from directory entries during every scan.
Use the same companion extensions as quarantine and purge. Match a
case-insensitive stem, full filename or paired LRF filename within one
folder. An XML file also matches the stem without a final `M01`, because
Sony writes the metadata of `C0001.MP4` to `C0001M01.XML`. A `.keep` or
`.protect` marker excludes the master from exact savings, even when its
bytes and probe metadata are unchanged. Store the reason and name in the
existing catalog fields. Never open a marker or infer approval from its
absence. Cleanup must still check live neighbors because the catalog may
be stale.

Check the directory actually opened during traversal. Remember each
selected child's device and inode until the walker visits it. Require the
same check on the root and an empty set of pending directories before
pruning unvisited rows. Exclusions are intentional. A return to the
expected mount path alone cannot establish that the scan was complete.

Keep the root incomplete if metadata probing loses a file, hits a device
I/O error or detects changed identity. Run the final descriptor and name
checks even when the decoder reports unsupported content. Only record a
clip-specific failure after those checks pass. Retry a decoder timeout
on the next metadata pass. An OS timeout still ends the scan.

If the account cannot open one file, check its name and stamp through the
open parent directory. An unchanged file is a clip-specific failure. Try it
again on every metadata pass, because access rights can change. A missing
or replaced file, a folder without access or a permission error from the
decoder still leaves the scan incomplete.

### Shareable capability checks

The redacted diagnostic previously reported only whether the command
ran. It gave the same response with and without FFmpeg. Return a
fixed set of booleans and counts for the work area, executable
availability, input protocols, decoder count and [native visual
backend](0040-native-visual.md). Keep paths, executable output and
decoder names private. Only check the advertised input protocols
when the matching version probe succeeds. An output protocol alone
cannot establish support for the read-only media path.

Route failures to expand or resolve the work directory through the
same error handler as filesystem errors. A redacted report can give
the error count without sending local paths to the terminal.

Keep these probes in `doctor`. Inventory still works without codecs,
an installed accelerator or access to the media library. An advertised
capability cannot guarantee successful decoding of a particular video.

### Sample selection in large folders

Build a temporary set of literal exclusions once per inventory.
Private measurements use `glob.escape` for the paths outside their
sample. Treat an escaped path as literal only when escaping its
decoded form reproduces the entire pattern. Pass every other pattern
to the existing case-sensitive matcher. Apply the same exclusion rules
to directories, LRF previews and masters. Count possible companion
files and ambiguous masters independently of sample membership.
Discard the set after traversal. Catalog structure and protection
rules stay unchanged.

### Replacements during a rescan

A checkpoint used to replace an earlier row as soon as a different
recording appeared at its path. If the scan stopped, the library could
no longer find the previous clip ID and its tags. Keep that earlier
row until the root passes its final identity and traversal checks.
Within one root mapping, stage only changed master identities and their
probe results in a temporary SQLite table. Publish them in the same
transaction as pruning absent rows and completing the generation.
Keep checkpointing new and unchanged files. The detailed scan report
describes observed rows. Offline search uses the persistent catalog.

### Confirmed root changes

The root path, device and inode contribute to every clip ID and identify
the recovery journal. Compare the observed candidate with the saved
mapping once. Block a change with pending quarantines on the saved
mapping. Use that same candidate for generated edit exclusions, the
opened directory check and the final identity check.

Mark the saved mapping incomplete and advance the generation before
traversal. [Cache invalidation](0024-catalog-refresh.md) and the refresh
counter update remain immediate. Stage every candidate row, including
new paths and unchanged file stamps. Publish the root identity together
with the staged rows, pruning and completion. A failed attempt leaves
the previous IDs searchable offline and a retry still needs confirmation.
A completed remap gives recordings new IDs without transferring tags.

## Alternatives and consequences

A stateless scan would repeat probing. Per-folder metadata files would write
into the source tree. SQLite enables checkpointing and reuse but the local
catalog contains private paths. POSIX descriptor and locking APIs limit
platform support. Coarse timestamps and ambiguous remounts require rechecks.
CPU throttling is cooperative. The directory checks cost one extra
descriptor stat per visited directory and temporary memory for pending
paths. They add no per-clip fields or media reads. They cannot detect
every concurrent edit within a directory.

Temporary space scales with the number of staged entries and their
probe metadata. For a remap this includes the entire candidate inventory.
An interrupted scan must repeat probes for staged recordings. Connection
loss discards their temporary rows. The permanent catalog schema and
media access requirements stay unchanged.

## Verification

[Inventory tests](../../tests/test_inventory.py) cover unsupported catalog versions,
cache pruning, root moves, links, read-only inputs and interrupted scans.
[Interruption tests](../../tests/test_scan_disconnect.py) replace directories
temporarily, end traversal early and simulate device loss before and
during probing. They also distinguish a decoder deadline from a device
timeout, exit a process after a checkpoint and abort the final update.
[Recovery tests](../../tests/test_plans.py) switch roots after the identity
check, restore a pending quarantine and check generated edit exclusions.
[Image trials](../results/macos-validation.md#interrupted-inventory) cover
normal unmounts during a rescan of a changed file and read-only scans.
The [physical USB test](../results/macos-validation.md#physical-usb-disconnect-during-inventory)
interrupted a live read-only traversal after one subfolder. The partial
pass left both prior IDs and a tag searchable offline. Exact comparison
remained blocked until a complete rescan.
