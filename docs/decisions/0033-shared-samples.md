# 0033 · Reuse checked color samples for local tag suggestions

Status — Accepted

## Context

[Visual sampling](https://github.com/kurok/pyvidsort/issues/9) and
[optional tagging](https://github.com/kurok/pyvidsort/issues/29) can
seek the same recording twice. A luminance fingerprint does not provide
a color image. Saving every image by default would consume space and
leave sensitive pictures on the computer. A JPEG chosen for offline
recall can refer to a completely different part of the recording.

## Decision

Keep default analysis free of retained pictures. Allow an explicit
`analyze --cache-samples` or `cache-samples` batch stage. Split the
same decoded frame into the existing 17 by 16 fingerprint grid and
a JPEG bounded to 320 pixels on the long side and 512 KiB. Keep only
distinct usable samples after the source checks. Preserve the limits
on original seeks, accurate retries and duty cycle in
[0017](0017-storage-review.md). A missing sample can trigger a new
bounded pass when the user requests caching. Batch resume rechecks
the cache even when the previous stage completed.

Under the existing worker lock, use one eviction order for the whole
job. Extend [0029](0029-preview-eviction.md) with the reserved name
`sample-<64 lowercase hex digits>.preview` for a JPEG identified by
its SHA-256 checksum. Prune before creating an exclusive private file.
Count interrupted writes under the same cap. Offline references from
[0023](0023-offline-reference.md) remain independently addressable.
They never substitute for an analysis sample. Since the
[amendment in 0029](0029-preview-eviction.md#amendment--saved-frames-stay),
samples no longer evict them.

Store an ordered list of JPEG checksums in a separate signature row
bound to the full visual cache key and serialized observations.
This includes source identity, LRF pairing, decoder version, measured
times and fingerprints. Forced or ambiguous rescans under
[0024](0024-catalog-refresh.md) invalidate those associations.
No schema change or image column is needed. Unreferenced pictures
age out under the cap or can be pruned explicitly.

Only [0018](0018-local-proposals.md) may start the model. Require
complete local-only startup tokens and reject conflicting cloud flags.
The tagging job checks current media descriptors even on a cache hit.
Check file type, links, length, JPEG boundaries and checksum before
using the corresponding recorded time. On a miss, charge and decode
only missing samples, validating the LRF before a new seek. Honor the
read budget and retain all Keep and human approval requirements.

## Alternatives and consequences

Always decoding on demand uses less storage and remains the default.
Storing all the checksums inline with the fingerprints added 16 KiB to
a four-clip SQLite catalog in the first trial. Smaller companion rows
reduced that growth to 8 KiB. Disk use varies with page occupancy.
The cap covers managed picture bytes. The catalog and filesystem
overhead are separate. A small cap can evict pictures from this job.

The checksum catches corruption or a substituted picture. The catalog
and work directory must remain private and trusted. This design does
not authenticate a catalog rewritten together with its images.

## Verification

[Integration tests](../../tests/test_shared_samples.py) use generated MP4
and LRF files, a disposable HTTP server, a zero media byte budget,
damaged and linked entries, replacement, eviction and batch restart.
[Benchmark results](../results/test-history.md#shared-sample-benchmark) compare
timestamps, charges, CPU and storage. Live Gemma and physical USB
measurements remain separate field checks.
