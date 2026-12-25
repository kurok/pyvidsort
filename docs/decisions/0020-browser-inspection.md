# 0020 · Review whole clips and both sides of a match

Status — Accepted

## Context

Issues #20–22 need evidence beyond the ranked interval. Original audio
or an unchecked ending can reverse a preference. Reviewers also need a
way to protect a complete recording while inspecting one segment.

## Decision

Extend [0008](0008-web-review.md) and [0012](0012-creator-library.md).
Share a full-recording dialog between the ranked queue and library.
Ranked pairs start linked. Arbitrary library pairs start independent.
Show the original time on each side. Make the active audio explicit.
Offer manual alignment and one moving side with a still on the other.
Offsets are local to playback and cannot rewrite mark identities.

The server resolves only session tokens or current library IDs. Full
context fallbacks get separate entries in the existing two-chunk memory
cache and read the original picture and first audio stream. A single
decoder checks connection and expiry while FFmpeg runs. Stop the child
on disconnection or timeout and remove temporary output. Never terminate
a cleanup operation just because a playback request was canceled.

Use the same revision, worker lock, online checks and held-path rules
as terminal decisions. A whole-clip rejection requires an explicit
last-copy warning and can never reject the final verified group member.
Recheck bytes on demand within a separate budget. No report from this
dialog is a purge ticket. Recovery and purge sessions cannot edit the
library through this service.

## Alternatives and consequences

Full-length transcodes would require substantial space. Small chunks
can pause on slow drives. Native browser support and the average frame
rate limit time precision. A frame step is a viewing aid. The queue
lists one ranked interval per row. Other passages may still match.

## Amendment · Verified copies

Since [#191](https://github.com/kurok/pyvidsort/issues/191), the last-copy warning is left
out for one case: a full byte comparison in the same tab matched the clip with another file.
The dialog names that file, and the server still refuses the Reject if no verified copy
would stay. The page forgets the match when a new check starts and after any error. A
result that is missing, visual or partial keeps the warning.

## Verification

See [browser checks](../results/test-history.md#whole-clip-browser-checks),
`tests/test_inspection.py` and `tools/check_web.py`. Changes require no
database migration.
