# 0027 · Audition numbered original soundtracks

Status — Accepted

## Context

[Local playback](https://github.com/kurok/pyvidsort/issues/20),
[ranked review](https://github.com/kurok/pyvidsort/issues/21) and
[comparison](https://github.com/kurok/pyvidsort/issues/22) need to
distinguish a camera microphone from a separate narration or music
track. A silent preview can accompany a master with several soundtracks.
Browser support for selecting native audio streams varies.

## Decision

Extend [ADR 0020](0020-browser-inspection.md). Use the same full recording
player for a single library entry or two selected takes. Preserve the
independent A/B sound switch. For recordings with multiple tracks add a
numbered selector showing available language, channel count and codec.

Store the count of original audio streams with each session token. The
optional suffix `/track/N` is valid only on a short clip or context
request. Validate the positive one-based ordinal against that count
before decoding. Map the matching audio stream on the checked original
descriptor explicitly. If a requested stream cannot be read, fail the
preview. Never silently substitute another track. Full context uses
the original picture. A ranked clip may use validated LRF pictures.

Use the existing [shared decoder](0026-shared-worker.md), 12-second
chunk limit, range handling, session checks and two-entry memory cache.
Include track, context, chunk number and source token in the key.
Recheck identity before serving even a cached track. No track selection
is persisted. Native playback uses the browser default. Compatible
playback without a selection still uses the first available audio track.

## Alternatives and consequences

Native track controls alone cannot guarantee the selected microphone
in every browser. Transcoding every soundtrack in advance would consume
CPU and storage before the reviewer listened. Explicit selection incurs
a short decode and may evict another preview. AAC playback can change
fidelity. Return to the master for final editorial decisions.

This choice affects playback only. The [audio detector](0006-audio.md)
still requires one supported mono or stereo track. It cannot credit an
unheard stream as silence. Selection does not change rankings, estimate
savings, configure exported soundtracks or authorize an edit. Existing
cleanup limitations on additional streams still apply.

## Verification

[HTTP tests](../../tests/test_web.py) measure the decoded frequencies of two
original tracks combined with a silent LRF. They reject invalid ordinals
and changed or unavailable media. [Browser checks](../../tools/check_web.py)
cover a solo recording, pairs, three related takes, timing, metadata
export and an intentionally dark example with useful sound.
