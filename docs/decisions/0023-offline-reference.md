# 0023 · Keep opt-in offline frames separate from searchable metadata

Status — Accepted

## Context

Issues #24 and #25 request offline visual recall, bulk label corrections
and dependable reconnect behavior while limiting local storage. Two
camera cards may have identical filenames.

## Decision

Keep [0012](0012-creator-library.md) as the source of searchable labels,
ratings and range times. Require an explicit save on a checked, online
original to create one JPEG per clip identity. Reuse the descriptor-based
frame decoder. Limit the image to 320 pixels on the longest edge and
512 KiB. Stage it with private permissions in the shared disposable cache.
Prune under the worker lock to make space before staging. Ignore linked
or malformed cache entries. Look up saved images by a current catalog ID
without opening media. The cache is independent of decisions.

A spelling merge previews only matching versions and uses the existing
review transaction and undo. For changed mount points reuse portable
metadata from [0013](0013-batches-and-exchange.md). Require one
content-verified target and human selection for ambiguous matches.
No stale-path remapping or transfer of destructive authority is allowed.

### Filter on local frame availability

For [offline lookup](../guide/library.md#find-clips-with-or-without-a-saved-frame),
apply the same presence rule as the library badge to matching catalog
IDs. A single-link regular file with the expected name counts. Skip
links and directories. No image content, playback or media decode is
needed for the filter. Reading a frame remains a separate operation.

Filter before computing totals, limiting results or locating a clip
for reconnect. A picture alone cannot satisfy reconnect checks. Use
a temporary view over any saved collection. Refuse to save the view
because local cache changes can alter membership without a label edit.
Saving a picture does not remove the selected row while the reviewer
is using it. A new search checks the cache again.

### Compare two saved frames in the library

The [library comparison](../guide/library.md#compare-two-saved-frames-offline)
uses one snapshot of a frame the reviewer has already opened. A result
can advertise a saved frame using the existing page metadata. That
label does not establish that the picture will still be readable.

Copy displayed pixels into a second canvas only on request. Keep the
drive and path with the snapshot when selection changes. The selected
clip remains the sole target for reconnect. Clear the snapshot and
its label on unpin. Do not write a bookmark, create another cache
entry, or open a video for the comparison. Replacing a file in the
cache cannot change pixels already displayed in a tab.

The guided lookup already supplies a fixed reference. Keep the pin
out of that task so the reference and scoring rules stay the same.

[ADR 0078](0078-saved-frame-grid.md) extends browsing to groups of
saved pictures. The pin remains a separate snapshot.

### Observing an offline lookup

The [private task](../development/creator-trial.md#try-an-offline-lookup-by-itself)
runs against a separate local library of bounded copies. The task
controls load only in a disposable Playwright session. The normal
library collects no timings or choices for this study. An explicit
start and stop separate search time from preparation, feedback,
reconnection and playback. Reject any media request while offline.
Capture the aids the reviewer chooses to report, without logging
search terms or inferring preferences from clicks. Verify a presented
frame on the selected clip after reconnection. Report a wrong clip,
a failed search and an unverified replay separately. A scripted run
always carries a marker and provides no evidence about a human.
[0074](0074-firefox-creator-trials.md) keeps these rules for the optional
Firefox session.

### Preview on explicit selection

A [previous lookup](../development/creator-trial.md#creator-lookup-result)
ended on the wrong clip and the creator reported uncertainty about
the steps. Offer a [local preference](../guide/library.md#preview-on-offline-selection)
to open a saved picture on an explicit offline clip or grid selection.
Start with it off. Searching or automatically displaying the first
result must never expose a picture. Read only the existing local
reference. Keep one read in flight and only the latest waiting
selection. Check the selection again before displaying a result.

Keep the [guided protocol](../development/creator-trial.md#open-the-picture-when-choosing-a-clip)
fixed within a trial. Record the option separately from the scripted
marker so organizers can compare like sessions. Require a fresh preview
and an explicit choice. A displayed picture alone supplies no evidence
of a match. A scripted run must still verify the unique rendered match
twice and check the actual replay position. The
[browser tests](../../tests/test_observe_lookup.py) use generated inputs.

### Progress in a guided lookup

During a [guided lookup](../development/creator-trial.md#keep-track-of-the-frames-you-viewed)
for [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), a reviewer may
lose track of similar recordings. Offer an optional progress count
and a way to open an unseen picture from the filtered results. Use
only the clips already listed and the saved preview path. Keep the
target image out of navigation and progress calculations.

Remember a clip only after its current preview succeeds. Count it
once across repeated views. A filter changes the visible count,
without clearing earlier marks. A previous mark never substitutes
for a fresh preview before confirmation. Do not prefetch pictures,
start playback, stop the timer or select an answer on the reviewer’s
behalf.

Keep the setting off by default and record it in the aggregate result
so organizers can identify different protocols. Discard the viewed
set with the tab. No extra catalog fields or activity log are needed.
Use the [generated browser checks](../../tests/test_observe_lookup.py)
to verify navigation, filtering and the existing replay requirement.

### Replay timing after reconnect

For [#31](https://github.com/kurok/pyvidsort/issues/31), start a separate
browser timer once the temporary folder or volume is back, just before
the library reconnects. Stop it at the first observed video frame callback.
The check registers the callback after `play()` resolves. A frame
may already have reached the display when observation begins.
Keep the frame's media position for range verification only. A clip can
start at four seconds and take a fraction of a second to appear.

Return the [elapsed seconds](../development/creator-trial.md#read-the-lookup-timings)
even when the selection is wrong. A missing frame or absent selection
gives a null delay. Do not add this delay to the offline search timer.
This reuses the verification playback and requires no second seek, extra
media request or persistent telemetry. Earlier reports remain usable
without the new field.

### Scripted lookup

In the scripted check, read the same keyword hint and saved frames a
reviewer can see. Use a unique pixel match at the reference dimensions
and confirm it a second time. Reserve the target ID for scoring.
When the disposable APFS filesystem is offline, its virtual device
can still be attached. Track attachment through the whole trial.
Preserve the working directory if detachment remains uncertain.

## Alternatives and consequences

Automatic thumbnails add decoder work, retain private pictures and grow
the catalog. The explicit cache leaves some entries text-only. Versions
can lose their preview on eviction. The
[amendment in 0029](0029-preview-eviction.md#amendment--saved-frames-stay)
now limits this to an explicit prune. A portable hash requires a prior
full recording read and cannot be recovered from an offline JPEG.

## Verification

See [reference tests](../../tests/test_references.py) and
[the library protocol](../guide/library.md#save-a-private-reference-frame).
Tests cover no-read offline retrieval, stale IDs, linked entries, cache
pressure, identical destinations and protected range recovery.

The [reconnect check](../results/test-history.md#offline-replay-in-a-browser)
opens the library while the volume is absent. A tag search must make
zero media requests. After remount, the same search must select the
matching range and present a video frame inside it. The
[disposable trial](../results/walkthrough.md#offline-replay-on-disposable-camera-previews)
verified this with a stable mount path on both APFS and exFAT. A different
mount path still requires verified relinking. Playback grants no cleanup
authority.

The first [creator lookup result](../development/creator-trial.md#creator-lookup-result)
recorded zero offline media requests and a wrong clip. This supports the
separation between lookup usability, offline isolation and replay
verification. It does not establish a replay engine failure or require a
design change.

[Lookup tests](../../tests/test_lookup.py) check timing and outcomes
separately. The [browser test](../../tests/test_observe_lookup.py)
exercises the first-frame measurement on generated clips.
