# 0049 · Reopen the chosen shot and measure repeated reviews

Status — Accepted

## Context

Issues [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31) need a reproducible
way to find a shot offline, verify playback and measure review costs.
The first search result can change when a drive returns. In
[#30](https://github.com/kurok/pyvidsort/issues/30), two trials using
the same model name can run different routing policies.

## Decision

Use the same ranking pass for the playback offset and the matching
range shown in browser results. Only a text or keyword hit earns a
match label. A default playback offset alone provides no such evidence.
Keep ordinary search independent of media playback. On explicit reconnect,
repeat the submitted filters with the temporary offline restriction removed.
Check the same session, volume, scan, clip, source stamp, metadata revision
and matching time. Locate the page containing that clip. Check the revision
again when opening media. Stop on any mismatch. Keep saved searches intact.

[0065](0065-offline-range-choice.md) lets a Library user choose another
saved range for playback while retaining the original match and its checks.

The guided lookup requires a clip-name click and a successful saved-frame
read for that selection. A failed refresh invalidates the preview.
Allow an unsuccessful lookup to finish. Use the library reconnect action
to verify the selected shot.

Record the effective auto policy returned by a validated inference pass.
Keep labels independent. For scripted storage reviews, rotate both sets
through both roles, both playback orders and both evidence modes in
separate work folders. Check the source roster throughout. Count each
set's verified duplicate bytes once and report preparation separately.

## Alternatives and consequences

Opening the first online hit risks playing a different shot. Saving an
extra collection for each attempt would change the library. An in-memory
selection expires with the session and requires another search if stale.

Eight pairs cost more than a single rehearsal. Cache reuse affects disk
reads and process high-water marks persist across passes. Report memory
once for the series. Keep human savings, judgment and corrections open
until a creator completes the comparison.

## Verification

Run the [guided lookup checks](../results/test-history.md#timed-offline-lookup),
[tagging checks](../results/test-history.md#guided-tagging-checks) and
[matched rehearsal](../development/creator-trial.md#compare-both-assignments-and-orders).
The [USB example](../results/walkthrough.md#eight-pairs-on-usb) uses generated
recordings. No trial authorizes cleanup.

## Handover

The [handover](../development/handover.md) explains how to resume the creator checks, which [0054](0054-unverified-closure.md) closed without verification. The distinction between scripted checks and creator evidence still applies. The handover grants no new media permissions.
