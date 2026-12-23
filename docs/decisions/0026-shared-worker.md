# 0026 · Share one media worker across local catalogs

Status — Accepted

## Context

[Issue #7](https://github.com/kurok/pyvidsort/issues/7) calls for one
media job overall. The [catalog lock](0001-local-catalog.md) serialized
activity in one work directory. Two terminals pointing at different
catalogs could still probe the same USB drive simultaneously. Each
[local web server](0008-web-review.md) also had its own decoder lock.

## Decision

Take an exclusive advisory lock on a single empty file in `/tmp` named
`.pyvidsort-worker-UID` for the current numeric user. Independent work
directories, working directories and virtual environments share the same
slot when they share that filesystem. Reject links, unexpected permissions,
unexpected contents and a changed inode. Never truncate or unlink the
file. Closing the descriptor releases the slot, including on process exit.
No path, PID, session token or clip information is stored.

Take the media lock before the catalog lock for commands that analyze,
verify, transform or copy media. Each batch stage uses the same command
entry point. An independent busy terminal gets a retryable explanation
and exit 2. An interrupted batch retains its stage checkpoint. Browser
library operations that read media, recovery operations and new preview
decodes allow up to one second for contention. Contention returns HTTP
409, with no queued destructive action. An already consumed ticket still
requires a fresh preview.

A browser session admits at most eight pending or active compatibility
preview and poster requests. One runs at a time. Release a queued request
when the client leaves, the session expires or the 12-second wait expires.
Check media identity even for an in-memory cache hit. Cache hits do not
take the global media slot. Direct browser byte ranges can overlap for
synchronized playback. Metadata lookup in a different catalog can also
continue while a job runs.

## Read-only measurement

Use the same media slot for the private trial's first JPEG. Taking
the slot before starting its budget avoids a second simultaneous
decode and excludes lock setup from preview latency.

Keep disk counters optional and confined to the private benchmark.
Sample before and after each measured stage. Check the source device
and inode and require a stable disk identity and nondecreasing counter.
An unavailable counter aborts a requested measurement. Never substitute
zero or an estimate. Emit only stage deltas, a connection category,
method and measurement overhead. Discard raw OS output and identifiers.

The [USB scan comparison](../results/walkthrough.md#usb-scan-comparison) requires
a USB connection before enumeration. A counter alone cannot establish
the transport. Check the exact set of paths with metadata across both
light and deep runs, and disclose only counts. Reject failed probes and
empty coverage so an inventory fallback cannot appear as a fast probe
result. Generic measurements still support other disks.

On macOS match the device number to the mounted filesystem. Resolve a
single APFS physical store or the parent of a direct partition. Reject
disk images, virtual disks and multiple stores. Match the whole medium
directly under one block storage driver in I/O Registry. Require both
registry entry IDs to stay unchanged. On Linux resolve the filesystem
device through sysfs, select the containing disk for a partition and
check the disk sequence number around each read. Convert the read
sector count using the [kernel statistics units](https://docs.kernel.org/block/stat.html).

The disk covers all users, other partitions, background work and read-ahead.
Filesystem caches can supply a full decode with no additional disk reads.
Keep this observation separate from the application's direct byte count
and conservative budget. Using it as a throttle could charge another
process's reads to a user or admit too much work with a warm cache.

## Alternatives and consequences

A drive-specific lock alone allows simultaneous jobs on other drives.
A persistent scheduling service would add another process to install
and recover. One local slot deliberately favors predictable load over
parallel throughput. The slot coordinates cooperating processes under
one OS account and one shared temporary filesystem. Other accounts,
isolated containers, native playback and unrelated applications can still
use disk and CPU. It provides no approval or file identity guarantee.
Existing catalog locks, pause markers, budgets, source checks, and
quarantine and purge checks remain in force. No schema migration is needed.

## Verification

[Worker tests](../../tests/test_workers.py) start a second Python process on
a different catalog, release the first by interruption and terminate
a disposable lock holder. They also check unsafe lock paths, cache
reuse, a busy decoder, bounded admission, dropped clients and direct
byte reads. The [resource trial](../results/walkthrough.md#shared-worker-recheck)
repeats the private read-only measurements. [Counter tests](../../tests/test_device_reads.py)
exercise identity changes, resets, missing measurements, a busy preview
and inventory without opening media. See the [two internal SSD passes](../results/walkthrough.md#whole-disk-reads)
and [image checks](../results/macos-validation.md#read-only-profile-comparison).
The [physical FAT32 run](../results/walkthrough.md#read-only-fat32-usb-results)
checks six scans on the same generated sample with a real USB counter.
Record catalog reuse separately from device reads. A repeat probe on
a coarse clock can read from the OS cache and leave that counter
unchanged. Keep checksum verification outside the timed inventory.
