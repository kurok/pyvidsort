# 0008 · Keep ranked playback and decision history local

Status — Accepted for standard review. [ADR 0009](0009-reversible-cleanup.md)
extends this model with separately enabled cleanup and recovery.

## Context

A high cleanup priority can identify a useful take, an intentional grade or
a quiet scene with valuable sound. Reviewers need to see the time range,
compare both timelines and hear the recording before making a decision.
The working disk may be small and the source drive may disconnect. This
addresses parts of [#14](https://github.com/kurok/pyvidsort/issues/14),
[#20](https://github.com/kurok/pyvidsort/issues/20),
[#21](https://github.com/kurok/pyvidsort/issues/21) and
[#22](https://github.com/kurok/pyvidsort/issues/22).

## Decision

Build one queue using [ADR 0007](0007-ranking.md) per session. The Python
standard library serves packaged HTML, CSS and JavaScript on IPv4 loopback
only. A random secret enters the browser via a fragment. The page removes
it from the address bar and retains it in tab session storage. JSON requests
use a private header. Each media URL carries its own random capability for
a queued recording. A capability permits access to the whole recording for
native seeking. No endpoint accepts an arbitrary filesystem path. Validate
Host, reject foreign origins and require same-origin JSON for writes. Send
no-store, same-origin resource and restrictive content security headers.
Expire new requests after eight hours. Serve no third-party assets.

Native video elements request byte ranges from checked descriptors. The
review playhead is authoritative. Subtract its detected start, add the
reference start and correct drift above 150 ms. Stop at the shorter matched
duration. Play only the selected side's audio. These are approximate visual
offsets. The comparison does not establish audio equivalence or exact edit
points.

Request posters near the visible queue and serialize FFmpeg jobs. A browser
that cannot play a file can request a 12-second H.264/AAC chunk. Prefer
the validated LRF for the picture and map the original's first audio track
if present. Recheck source identity even on a cache hit. Temporary outputs
live under the work directory while encoding. In-memory caches hold at most
64 posters and two playback chunks. Each output is checked against an 8 MiB
limit before caching. Analysis budgets cover queue construction. The user
controls subsequent playback and thumbnail reads separately.

A mark addresses one review interval. A trim describes the subrange proposed
for removal in absolute seconds. Reject invalid times and unknown keys.
Verify the root, active generation and current media before saving, including
the reference and selected proxies. Bind the key to volume identity, kind,
relative paths, original stamps and intervals on both sides. Do not depend
on queue position. A changed original or changed match gets a new key.
Serialize writes under the catalog lock. Compare the previous revision
inside a SQLite transaction to prevent stale tabs overwriting newer work.
A clear or undo adds another revision. Export current marks for this queue
only. No operation applies edits, changes file protection or frees space.

## Alternatives and consequences

Serving existing media avoids a second video library. Decoding and buffering
depend on the browser. A proxy may omit sound or color detail. Recheck the
original before relying on a decision. Short compatibility chunks can pause
at boundaries and require substantial CPU without a proxy. Prebuilding
full proxies would trade those delays for persistent storage and startup
cost. Loopback sessions assume a trusted local computer. Keep session URLs,
browser state and exports private. There is no LAN or multi-user mode.

A separate append-only `review.sqlite` avoids migrating catalog schema 2
and keeps human decisions independent of detector caches. History grows
with edits. Back it up while review is stopped. Older releases ignore it.
Rollback requires no catalog migration. Reopening a queue reconstructs
current marks, while the Undo stack lasts only for the active page.

## Verification

[HTTP and store tests](../../tests/test_web.py) check authorization, expiry,
ranges, stale revisions, changed media, rescans, protected targets and
original sound with a silent proxy. Run the [browser check](../development/testing.md#local-browser-review)
to compare shifted synthetic clips with distinct tones, switch tracks,
cross a compatibility chunk boundary, save and export marks and verify
unchanged source bytes.

For [browser tests](../development/testing.md#browser-and-audio-tests-in-ci),
wait for request handlers to finish before disposing of the catalog.
A closed page can still have a request in progress. This changes only
the test server's lifetime. The local review server keeps its existing
shutdown behavior.
