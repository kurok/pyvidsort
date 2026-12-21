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

[Worker tests](../../test_workers.py) start a second Python process on
a different catalog, release the first by interruption and terminate
a disposable lock holder. They also check unsafe lock paths, cache
reuse, a busy decoder, bounded admission, dropped clients and direct
byte reads. The [resource trial](../walkthrough.md#shared-worker-recheck)
repeats the private read-only measurements.
