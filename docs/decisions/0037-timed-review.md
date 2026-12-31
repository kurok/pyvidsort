# 0037 · Time matched reviews in temporary catalogs

Status — Accepted

## Context

For [#31](https://github.com/kurok/pyvidsort/issues/31), stopwatch
timings and hand-copied decisions can describe different stopping
points. An apparent win can result from excluding queue construction,
reusing footage or counting a rejection without its keeper.

## Decision

Use an optional checkout tool with two private folders and independent
labels. Apply the [matched-set checks](0002-comparison.md#independent-review-sets)
before timing. Start each pass from a separate copy of the same fresh
light catalog. Never use the creator's normal catalog. Serve only
short-lived checked URLs for original playback on loopback. Keep labels
and scoring in Python. Block nonlocal browser requests.

Start the monotonic clock after the start request and opening counter
sample, before building the queue or loading the first recording. Stop
when the observer receives the final choices. Include seeking, comparing,
marking and the storage monitor. Measure USB reads around this interval
only when requested and verified for both roots.

For [#2](https://github.com/kurok/pyvidsort/issues/2), allow the organizer
to opt into broader analysis in the assisted pass via `--evidence all`.
Use the existing review queue to sample additional visual and technical
evidence even when verified copies cover the storage goal. Default to
the queue's conditional `auto` analysis. Keep the manual pass blind and
award storage credit only for verified exact copies with retained
keepers. Report available, rated and wrong suggestions by kind and
count queue warnings. Keep individual suggestions, warning text and
decisions private.

Measure shared preflight USB reads separately around both light scans
and comparison. Count each whole disk once using its private lifetime
identifier. Retain only the number of disks and total read delta.
Do not charge shared preparation to the first reviewer. Cached footage
may cost zero extra disk reads during playback.
Each pass reports the cost of its opening and closing samples only.
Subtract the observer totals before rounding so neither the initial probe
nor shared preparation contributes to either pass's diagnostics.

For first preview latency, add the elapsed preparation inside the timer
to the first main-player frame's browser presentation time relative to
player setup. Match the selected source and selection sequence so that
switching away and back cannot credit an obsolete callback. Ignore the
comparison pane. Report null if the browser offers no frame callback or
the pass ends before a frame. This measures submission for composition.
The observer-to-player handoff and physical display latency are outside
the measurement.

Freeze [decision rows](0013-batches-and-exchange.md) in memory. Recheck
both source rosters and identities and require the scorer to match every
clip version and keeper. An incomplete pass retains its observations but
cannot produce a time advantage. Mark generated rehearsals as scripted
and withhold comparative deltas. Never authorize a move, edit or purge.

### Paired visual playback

For a visual version suggestion, carry both timestamps from the first
matched sample into the assisted player. Opening the reference at zero
could make a good match look wrong and add seek time to the trial.
Use the candidate time for the main clip and the reference time for
the other clip. Bind each seek to its current source and discard it on
replacement or close. Reuse the existing queue evidence without another
decode pass or catalog entry. Keep the manual pass blind and the two
players independently seekable.

### Incomplete reviews and distinct recordings

Retain unfinished In marks by clip in both the organizer and reviewer
players. A pending mark may be an attempted rescue. Show it after
navigation and block claiming the goal until the reviewer completes or
undoes it. Keep early stop and timeout available. Feed the same ending
reason to the export and player scorers. Neither a stop nor a timeout
earns paired savings. Older exports without a reason retain their
previous claim checks.

Match the number of labeled intervals on clips outside the worksheet's
exact groups in addition to the total interval count. An interval on
a copy has a potential survivor. An interval on a distinct recording
has no known exact survivor. Count omissions and rejections separately
for the latter, reporting untested outcomes as null. This adds no media
reads and makes no inference about visual similarity.

### Minimum keeper count

Two sets can offer the same number of eligible copies, the same total
bytes and the same minimum number of rejections while requiring a
different number of retained originals. Sum the eligible bytes attached
to each preferred keeper, excluding protected members. Take the largest
totals first to find the minimum number of keepers needed for the goal.
Treat this as a separate lower bound from the minimum rejection count.

Require equality for each count before timing or comparing time and
resource deltas. Byte tolerance applies only to total eligible bytes.
[ADR 0053](0053-review-comparisons.md) adds the eligible copies in each group.
Use the same calculation for exported results and preflight. It requires
no new media reads. Reject ambiguous fields using the [interchange
reader](0013-batches-and-exchange.md) before using any measurements.

### Worksheet versions

A trial could score the wrong moment after a distinct clip was replaced
between labeling and the first scan. The new clip could still match the
expected duration, byte count and format. For schema 2, require the
organizer's catalog ID at every relative path in both sets. Check it
against the complete media comparison before timing and again when
scoring. Retain the separate check against the decision export.

Use the existing [catalog identity](0001-local-catalog.md) without
another media index or full recording read. Keep versions in the private
worksheet and report only whether they were checked. Schema 1 without
versions remains available for older studies. Refuse partial upgrades
and exact-only evidence for schema 2. This check inherits the limits
of file stamps and cannot establish who supplied the labels.

### Independent organizer

Use a separate local player session for [independent labeling](../development/creator-trial.md#label-both-sets-in-the-browser).
Show exact group membership. Withhold ranking, preferred identities,
timings and arm names. Ask the organizer to choose each preferred copy
and mark important ranges. Require complete choices and revalidate them
against the comparison in Python before writing a schema 2 worksheet.
The timed reviewer receives fresh player sessions without the labels.

Keep the destination outside the source folders and checkout. Pin the
directory while the organizer watches. Write an exclusive owner-only
staging file, flush and sync it, then check the directory and file
identities before publishing with a hard link. A competing filename
blocks publication. Reject unsupported filesystems. An abrupt exit can
leave a private `.worksheet-*.tmp` file. Store no frames, app
decisions or cleanup approvals. A canceled pass produces no labels.
This workflow cannot verify that two different people used the device.

### Agent-selected ranges

[0072](0072-review-moment-coverage.md) separates combined coverage,
partial overlap and missing marks in the aggregate review report.

The [editorial simulation](../development/creator-trial.md#simulated-editorial-choices)
used an independent reference organizer and fresh reviewers for each
set and mode. Score full coverage of the reference ranges separately
from partial overlap and rejections of distinct recordings. All three
partial marks in this run overlapped their references, and both assisted
exact suggestions were rated useful. Keep wall time for contact-sheet
decisions separate from browser playback and creator timing. The
simulation carried no cleanup authority. The human study still needs
independent labeling and review in the player.

### Replaying the comparison

For automated verification, cross both set assignments with both
starting orders. Use a fresh work directory for each pair. Verify the
matched workload again after swapping. Charge queue preparation to the
assisted arm and report shared exact reads separately. Summarize by
mode. Replaying a copy never increases the amount of distinct storage
available. Keep creator times, independently rated mistakes and rescues
unknown when a script supplies the choices.

The [camera replay](../results/walkthrough.md#matched-playback-in-both-orders)
exercised playback and byte accounting with these controls. It leaves
the default queue, required human review and cleanup rules unchanged.

Provide a [separate rehearsal command](../development/creator-trial.md#rehearse-on-two-prepared-folders)
for prepared sets. Derive temporary control roles from the checked
preflight inventory inside the same USB measurement. Reuse the
version and workload checks. The scripted driver receives the roles
in Python. Keep them out of the browser configuration and never accept
an independent worksheet in this mode. This avoids a second scan and
prevents scripted choices from appearing in a creator's trial.

Follow the player's displayed order and verify playback advances after
seeking. Credit only verified copies with a retained original. Require
all clips to load and all control intervals to be covered. Withhold
the result on a shortfall, a protected rejection or incomplete playback.
Keep the generated smoke test separate from prepared folders.

### Preparation cost

The comparison budget starts after the light scans. Using its CPU
figure for all preparation would omit probing while the USB counter
still counted those reads. Measure elapsed and CPU time inside the
same preparation callback used by the USB counters. Start before the
first light scan and stop after validating the matched sets. Include
the rehearsal's temporary role assignment when enabled. Keep counter
sampling, setup of the two playback catalogs and the review passes
outside this interval. Report these totals with or without counters.
Preserve the narrower comparison metrics for diagnosing file reads.

### Replaying agent decisions

Measure browser playback of independently chosen agent decisions using
the scripted trial and a private Playwright callback. Freeze the
decisions for each set and mode before replay and reuse them across starting
orders. Start each pair with fresh scans and keep shared preparation
outside the playback timer. Include assisted queue construction and
confirm playback of the specified intervals before submitting the
choices. Use the agent's ratings when the replay presents suggestions.

Summarize replay wall time, first-frame latency and CPU by mode. Report
the largest measured single-process high-water mark, sampled working
space and catalog size. Keep the time spent deciding on contact sheets
separate. Leave the human time to goal, time savings and resource
deltas unset. Count each eligible exact copy once and grant no cleanup
authority. The [internal-storage replay](../results/walkthrough.md#browser-replay-of-agent-decisions)
exercises this protocol. Human review and creator USB measurements
remain open.

## Explain rejections without credit

A failed goal can mean the reviewer gave up a protected recording,
chose a clip outside the labeled groups or omitted a keeper.
[Report the reason](../development/creator-trial.md#explain-a-rejection-without-credit)
once per uncredited rejection, in that order. Protection includes
the organizer’s marked moments and preferred originals. This
precedence keeps overlapping holds from inflating the total.

Use the validated group membership and final choices already in the
scorer. Keep labels and individual identities private. Show counts
only after timing in the optional [debrief](0063-creator-trial-evidence.md#review-outcomes-before-feedback).
Existing reports without the breakdown retain their totals. Eligibility,
goal timing and the conditions for comparing passes stay unchanged.

## Alternatives and consequences

The existing [export protocol](../development/creator-trial.md#run-the-two-methods)
supports other players and longer studies. The timed tool gives both
methods the same player and consistent timing boundaries. It requires
compatible media, Playwright and enough temporary space for three small
catalogs. The study stores no frame index. [ADR 0064](0064-measuring-trial-passes.md)
adds optional sampling of live browser memory. CPU in a still-running browser,
unobserved brief storage peaks and the reviewer's attention remain outside
the measurement. Source stamps cannot detect every possible
concurrent change. Keep the test sets stable.

## Verification

[Player tests](../../tests/test_observe_review.py) exercise the two passes,
stops, rescues, explicit ratings, range validation, temporary locations
and missing USB counters. A generated case reaches the exact target
with one verified copy, then confirms that visual and technical cues
can be evaluated without crediting their bytes. [Matched-set tests](../../tests/test_review_sets.py)
check missing keepers, withheld comparisons and source replacement.
The exact-goal evidence case requires FFmpeg and FFprobe with the `fd`
protocol and FFmpeg's `libx264` and `aac` encoders.
Use the [generated check](../results/test-history.md#timed-browser-review) before a
private study. The [camera rehearsal](../results/walkthrough.md#timed-review-rehearsal)
records scripted costs only.
