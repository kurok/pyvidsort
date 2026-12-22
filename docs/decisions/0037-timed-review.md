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

Freeze [decision rows](0013-batches-and-exchange.md) in memory. Recheck
both source rosters and identities and require the scorer to match every
clip version and keeper. An incomplete pass retains its observations but
cannot produce a time advantage. Mark generated rehearsals as scripted
and withhold comparative deltas. Never authorize a move, edit or purge.

## Alternatives and consequences

The existing [export protocol](../creator-trial.md#run-the-two-methods)
supports other players and longer studies. The timed tool gives both
methods the same player and consistent timing boundaries. It requires
compatible media, Playwright and enough temporary space for three small
catalogs. The study stores no frame index. Browser CPU and memory,
unobserved brief storage peaks and the reviewer's attention remain
outside the measurement. Source stamps cannot detect every possible
concurrent change. Keep the test sets stable.

## Verification

[Player tests](../../test_observe_review.py) exercise the two passes,
stops, rescues, explicit ratings, range validation, temporary locations
and missing USB counters. [Matched-set tests](../../test_review_sets.py)
check missing keepers, withheld comparisons and source replacement.
Use the [generated check](../../TESTING.md#timed-browser-review) before a
private study. The [camera rehearsal](../walkthrough.md#timed-review-rehearsal)
records scripted costs only.
