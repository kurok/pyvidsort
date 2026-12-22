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
folder. A `.keep` or `.protect` marker excludes the master from exact
savings, even when its bytes and probe metadata are unchanged. Store
the reason and name in the existing catalog fields. Never open a
marker or infer approval from its absence. Cleanup must still check
live neighbors because the catalog may be stale.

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

## Alternatives and consequences

A stateless scan would repeat probing. Per-folder metadata files would write
into the source tree. SQLite enables checkpointing and reuse but the local
catalog contains private paths. POSIX descriptor and locking APIs limit
platform support. Coarse timestamps and ambiguous remounts require rechecks.
CPU throttling is cooperative. The directory checks cost one extra
descriptor stat per visited directory and temporary memory for pending
paths. They add no per-clip fields or media reads. They cannot detect
every concurrent edit within a directory.

## Verification

[Inventory tests](../../test_inventory.py) cover unsupported catalog versions,
cache pruning, root moves, links, read-only inputs and interrupted scans.
[Interruption tests](../../test_scan_disconnect.py) replace directories
temporarily, end traversal early and simulate device loss before and
during probing. They also distinguish a decoder deadline from a device
timeout. [Image trials](../macos-validation.md#interrupted-inventory)
repeat these checks with read-only filesystems and normal unmounts.
