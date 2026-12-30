# 0064 · Measure live memory and compare exact searches across passes

Status — Accepted

## Context

For #2, #30 and #31, a single process high-water mark can reflect a previous
pass and can miss a browser that is still running. Separately, two tagging
methods can give the same number of successful searches while returning
different clips for individual queries.

## Decision

Offer `--sample-memory` in the read-only benchmark, the timed review and the
guided tagging comparison. Load psutil only on request. Start a new observer
for each measured stage or pass. Read the Python process and its visible
descendants, including children in separate process groups. Take a reading
on entry and exit and wait 250 ms between background readings. Keep the
largest simultaneous sum observed, the interval and counts of successful
and missed readings. Retain no process names, paths or identifiers.

A child that has exited may disappear between enumeration and reading.
Discard a reading on other process access failures. An unavailable peak
is null. A failed sample must preserve the underlying stage result or error.
Keep the [existing timing boundaries](0037-timed-review.md) and CPU fields.
Leave disk counter commands, label collection, exports, offline checks and
the [review debrief](0063-creator-trial-evidence.md) outside the timed pass
memory windows. Measurements never change the model memory limit.

For paired tag reports, compare the sets of normalized reference terms
that retrieve exactly the expected clips. Count exact matches for both
methods, for either method alone and for neither. Include saved ranges
under the [existing search rule](0030-tag-trials.md). Keep the terms private.
A manual baseline alone provides no paired result. Scripted reports can
include resource measurements but cannot claim creator accuracy or savings.

## Alternatives and consequences

Summing individual lifetime peaks would combine readings from different
times. Sampling adds work and can miss brief peaks. Shared pages can count
more than once, and independent services are outside the process tree.
The default path keeps the earlier memory fields without the observer.
A difference between search totals would hide offsetting gains and losses.
The additional counts require no further model calls, scans or catalog data.

## Verification

[Sampler tests](../../tests/test_trial_memory.py) simulate an exited child,
a denied reading, an intervening peak and an exception on shutdown.
The [generated review](../results/test-history.md#sample-memory-for-each-stage)
also exercised Chrome. [Paired scoring tests](../../tests/test_tag_workflow.py)
cover two equal totals with different successes, including a saved range.
[Independent creator checks](0054-unverified-closure.md) remain unverified.
